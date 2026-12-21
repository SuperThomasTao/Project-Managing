继续 `sa-hub` 第四片：**diff + 收紧项目路径边界**。控制篇幅 ≈300 行。

## 1) 新建 `Super Agent Two\sa-hub\src\diff.rs`
```rust
use std::path::Path;
pub fn git_diff(project_path: &Path, rel: &str, limit: usize) -> sa_proto::DiffResponse;
```
对齐 `Super Agent\hub\store.py::git_diff` 的语义（只读参考）：
1. `root` = `project_path` 的规范化绝对路径（`fs::canonicalize`，失败就用 `project_path.to_path_buf()`）。
2. 词法规范化 `root.join(rel)`（逐组件处理 `.` 与 `..`，不需要文件存在）；若 `rel` 是绝对路径/带盘符，或规范化后不是 `root` 的子路径 → `DiffResponse{ path: rel, kind: "invalid", diff: "路径越界，已拒绝" }`。
3. 规范化后的路径不是文件 → `kind: "missing"`, `diff: "文件不存在"`。
4. `relposix` = 该路径相对 root 的 POSIX 形式（`\` → `/`）。
5. 跑 `git -C <root> diff HEAD -- <relposix>`（用 `std::process::Command`，别用 shell 字符串拼接；git 不存在 → 视作 rc=127 → error）：
   - rc == 0 且 stdout 非空 → `kind:"diff"`，diff = stdout 截断到 `limit` **字符**（按 char，不切坏中文）
   - rc 不是 0/1 → `kind:"error"`，diff = (stdout+stderr) 截断到 limit
6. 否则跑 `git -C <root> ls-files --error-unmatch -- <relposix>`：rc != 0（未跟踪）→ 读文件内容，`kind:"new"`，`diff = "--- /dev/null\n+++ b/<relposix>\n" + 每行前缀 '+'`，整体截断 limit；rc == 0 → `kind:"same"`, `diff:"与 HEAD 一致，无改动"`。

## 2) 改 `sa-hub\src\store.rs` 的 `project_paths()` 第 3 步（收紧边界）
- 现在第 3 步会把 run 记录里 `project` 指向的**任意绝对路径**（比如 `Super Agent\probe\*` 这种 data 根外的本机目录）也收录进来。
- 改成：只有该路径**规范化后位于 `<data_root>` 之内**才收录（`data_root` 也规范化）。data 根外的一律忽略。
- 新增/修改测试：`project_paths().values()` 全部 `starts_with(canonical(data_root))`；并且仍然包含 `stage1-sample`、`API Management` 等（已有测试保留）。

## 3) `lib.rs` 加 `pub mod diff;`

## 4) diff 测试（用 `std::env::temp_dir()` 新建临时 git 仓库，测完删；git 命令都加 `-c user.email=t@t -c user.name=t`）
1. `invalid`：`rel = "../x"`；以及一个绝对路径
2. `missing`：仓库里不存在的文件
3. `same`：已提交且未改动的文件
4. `diff`：已提交后修改的文件，`diff` 里含 `+` 行
5. `new`：未跟踪的新文件，`kind=="new"` 且 `diff` 以 `--- /dev/null` 开头、含 `+++ b/...`
6. limit 截断：`limit = 10` 时 `diff.chars().count() <= 10`

## 约束
- 只允许：新建 `sa-hub\src\diff.rs`、改 `sa-hub\src\store.rs`（仅 project_paths 与相关测试）、改 `sa-hub\src\lib.rs`。不碰其它 crate/目录；不 git（不要自己 commit）。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
```
两条退出码 0。回复 ≤8 行；列出与旧实现差异（若有）。
