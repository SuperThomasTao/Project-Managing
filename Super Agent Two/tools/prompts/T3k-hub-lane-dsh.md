你是 DSH 编码助手，Windows + Rust。任务：把 `sa-hub` runner 的 lane 参数从「codex 专用」改为通用 lane，并增加 DSH 预设。

背景：本机 `codex` CLI 已删除，团队改用 DSH（入口 `Super Agent/dsh/dsh_call.py`）；本机 16 GB 内存，**所有 cargo 命令必须带 `-j 2`**。

## 改动（只允许改 `Super Agent Two\sa-hub\src\main.rs` 与 `Super Agent Two\sa-hub\src\runner.rs`）
1. `main.rs`
   - `--codex-cmd` / `--codex-args` 更名为 `--lane-cmd` / `--lane-args`；旧名保留为 clap `alias`。
   - 新增 `--dsh-cmd <PATH>`（默认 `python`）、`--dsh-args <TEMPLATE>`（默认 `<dsh_call.py 绝对路径>|--timeout|600|{prompt}`）。
   - `dsh_call.py` 路径：`env!("CARGO_MANIFEST_DIR")` 拼 `../../Super Agent/dsh/dsh_call.py`，`fs::canonicalize` 成功用结果，失败退化拼接路径；不要写死 `D:\`。
   - 规则：`--lanes` 中的 `dsh` lane 用 `--dsh-cmd/--dsh-args`；其它非 `mock` lane 用 `--lane-cmd/--lane-args`（`{task}` 占位换 lane 名）。
   - `--help` 写清占位符 `{prompt}` `{project_dir}` `{task}` `{task_id}` 与 args 用 `|` 分段。
2. `runner.rs`：按上面规则构造 `LaneConfig`。
3. 测试（≥2，放已有 `tests` 模块）：
   - `--lanes "mock:2,dsh:1"` 解析出的 `dsh` lane，其 program == 传入的 `--dsh-cmd` 值；
   - `try_parse_from(["sa-hub","--codex-cmd","x"])` 能成功解析（alias 生效）。

## 约束
不碰其它文件/crate/目录；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib -j 2
cargo clippy -p sa-hub -- -D warnings -j 2
cargo build -p sa-hub -j 2
```
三条退出码 0。回复 ≤6 行。
