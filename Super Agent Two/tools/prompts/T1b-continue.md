继续 T1。上一轮你只调研没落盘。这一轮不要再读任何文件、不要再调研，直接写：

1. `Super Agent Two\sa-proto\Cargo.toml` + `src\lib.rs`（Event/TaskView/TaskSnapshot/Health/BridgeHealth/Deliverable*/Runs/Batch*/Turns/Diff/Apis 等类型 + derive_state 7 条规则 + 单测）
2. `Super Agent Two\sa-client\Cargo.toml` + `src\lib.rs`（HubClient 7 个方法 + SSE 解析/自动重连 + 单测）
3. 改 `Super Agent Two\Cargo.toml` 如需

然后必须跑并贴结果：
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo check -p sa-proto -p sa-client
cargo test -p sa-proto -p sa-client
```
约束不变：只允许改 `Super Agent Two\Cargo.toml`、`sa-proto\**`、`sa-client\**`；不碰 docs/data/tools/reports；不 git。最后用 6 行以内汇报。
