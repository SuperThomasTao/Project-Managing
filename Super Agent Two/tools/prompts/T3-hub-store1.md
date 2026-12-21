你是 DSH 编码助手，Windows + Rust。已完成 `sa-proto`(17 tests)、`sa-client`(11 tests)。本轮做 **`sa-hub` crate 的第一片：骨架 + 数据层 store 第一部分**，控制篇幅（≈300 行，含测试）。

必读：`Super Agent Two\docs\api-contract.md` 的 §2 里 `GET /api/tasks`、`GET /api/runs` 两段的数据规则（其余端点下一轮做）。

## 1) `Super Agent Two\Cargo.toml`
workspace `members` 改成 `["sa-proto", "sa-client", "sa-hub"]`。

## 2) `Super Agent Two\sa-hub\Cargo.toml`
依赖用 workspace：`sa-proto`, `axum`, `tokio`, `tower-http`, `serde`, `serde_json`, `clap`, `tracing`, `tracing-subscriber`, `chrono`, `anyhow`, `thiserror`, `futures-util`, `reqwest`。二进制名 `sa-hub`。

## 3) `Super Agent Two\sa-hub\src\lib.rs`
```rust
pub mod store;
```
（后面几片会加 diff/sse/watcher/api）

## 4) `Super Agent Two\sa-hub\src\main.rs`
暂时只做最小可跑：用 `clap` 解析 `--data-root <path>`（默认 `../data` 相对 CARGO_MANIFEST_DIR）、`--bind`、`--port`、`--token`；打印 `sa-hub` 版本和数据根目录后退出 0。**本轮不写 HTTP**。

## 5) `Super Agent Two\sa-hub\src\store.rs`（本轮重点）

数据根 = `<data_root>`，其下有 `runs/`（`<data_root>/runs/<project_dir>/*.json`）、`config/projects.json`、`lab/*`、`API Management/`。

- `pub struct Store { data_root: PathBuf }`
  - `pub fn new(data_root: impl Into<PathBuf>) -> Self`
  - `pub fn data_root(&self) -> &Path`
  - `pub fn runs_dir(&self) -> PathBuf` = `<root>/runs`
  - `pub fn projects_json_path(&self) -> PathBuf` = `<root>/config/projects.json`
- `pub type RunRecord = serde_json::Map<String, serde_json::Value>;`
- `pub fn load_runs(&self) -> Vec<RunRecord>`：
  - 只遍历 `runs/` 的**子目录**（`runs/` 根下直接放的 json 忽略，这与旧实现一致）
  - 跳过 `batch_*` 前缀文件、非 `.json`、解析失败、非 JSON 对象
  - 每条注入 `_project`（子目录名）、`_file`（文件名）、`_mtime`（文件 mtime 的 Unix 秒，f64）
  - 排序：`_mtime` **降序**；相同 mtime 时按 `(_project, _file)` 升序保证稳定
- `pub fn project_paths(&self) -> BTreeMap<String, PathBuf>`（值必须是**存在的目录**才算数）：
  1. 读 `config/projects.json` 的 `projects[]`：`alias` → `path`；相对路径相对 `<data_root>`；解析为绝对路径
  2. 对 `runs/` 每个子目录名 `<name>`，若 `<data_root>/lab/<name>` 是目录且未被收录，则收录 `<name>` → 该目录
  3. 再扫一遍 `load_runs()`，若记录里的 `project` 字段是绝对路径且**存在**、且（路径末段名或其原名）未被收录，则用路径末段名做别名收录
- `pub struct TaskDef { pub task: String, pub title: String, pub checked: bool, pub acceptance: Option<String>, pub target_files: Option<String> }`
- `pub fn load_tasks(&self, project_dir: &Path) -> Vec<TaskDef>`：
  - 读 `<project_dir>/docs/harness/TASKS.md`（不存在或空 → 空 vec）
  - 任务行：正则 `^-\s*\[([ x])\]\s*(T\d+)\b(.*)$`（对每行先 trim）；标题 = 第 3 组去掉首尾的 `-`, `—`, 空白
  - 紧随其后的字段行：`^\s*([^\s:：]+)\s*[:：]\s*(.*)$`，`验收` 或 `验收命令` → acceptance，`目标文件` → target_files
  - 字段只在当前任务之后、下一个任务行之前生效

## 6) 测试（`#[cfg(test)]`，用真实数据目录，路径 = `Path::new(env!("CARGO_MANIFEST_DIR")).join("../data")`）
1. `load_runs` 长度 == **32**（33 个非 batch json，其中 1 个在 runs/ 根下被忽略）
2. 没有任何记录 `_file` 以 `batch_` 开头；没有 `_project == "runs"`
3. `_mtime` 单调不增
4. `project_paths` 至少包含 `stage1-sample`,`stage2-api`,`stage3-review`,`stage4-skills`,`API Management`，且每个值 `is_dir()`
5. `load_tasks(data/lab/stage1-sample)` 正好 2 条：T01 checked=true 且 acceptance 含 `HARNESS-VERIFY-OK`；T02 checked=false 且 target_files == `bad.txt`
6. 不存在的项目目录 → 空 vec

## 约束
- 只允许改：`Super Agent Two\Cargo.toml`（members）、新建 `Super Agent Two\sa-hub\**`。
- 不碰 sa-proto / sa-client / docs / data / tools / reports；不 git；UTF-8 无 BOM；IO 路径不要 unwrap（用 anyhow）。

## 验收（真跑并贴结果）
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo check -p sa-hub
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
```
三条退出码 0。回复 ≤8 行：文件、三条命令结果、遗留问题。
