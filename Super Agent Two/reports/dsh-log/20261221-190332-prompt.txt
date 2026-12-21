你是 DSH 编码助手，Windows + Rust。任务：把 `sa-hub` runner 的 lane 参数从「codex 专用」改成通用 lane，并加 DSH 预设。

背景：本机 `codex` CLI 已删除，跑任务用 DSH（`Super Agent\dsh\dsh_call.py`）。本机 16 GB 内存，**所有 cargo 命令必须带 `-j 2`**。

只允许改 `Super Agent Two\sa-hub\src\main.rs` 和 `Super Agent Two\sa-hub\src\runner.rs`：
1. `--codex-cmd` / `--codex-args` 改名为 `--lane-cmd` / `--lane-args`，旧名保留为 clap alias。
2. 新增 `--dsh-cmd`（默认 python）与 `--dsh-args`（默认 `<dsh_call.py 绝对路径>|--timeout|600|{prompt}`）。`dsh_call.py` 路径由 `env!("CARGO_MANIFEST_DIR")` 拼 `../../Super Agent/dsh/dsh_call.py` 得到，不要写死盘符。
3. `--lanes` 里名叫 `dsh` 的 lane 用 `--dsh-cmd/--dsh-args`；其它非 `mock` lane 用 `--lane-cmd/--lane-args`（`{task}` 占位换 lane 名）。
4. 新增 ≥2 个测试：`--lanes "mock:2,dsh:1"` 下 `dsh` lane 的 program == `--dsh-cmd` 的值；`try_parse_from(["sa-hub","--codex-cmd","x"])` 仍能解析。

禁止：碰其它文件/crate/目录、git、写 `data/`。

验收（必须真跑并贴结果）：
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib -j 2
cargo clippy -p sa-hub -- -D warnings -j 2
cargo build -p sa-hub -j 2
```
三条退出码 0。回复 ≤6 行。