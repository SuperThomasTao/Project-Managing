继续。你的任务清单里 `sa-client\src\lib.rs` 还没落盘（现在 crate 只有 Cargo.toml，`cargo check` 会失败）。

现在按你上一轮已确定的设计，**一次性写出 `SA2\sa-client\src\lib.rs`**（含 `HubClient`、`parse_sse_block`、`backoff_ms`、`EventStream`、`event_stream` 和 ≥6 个单测），然后跑：

```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo check -p sa-proto -p sa-client
cargo test -p sa-client
cargo clippy -p sa-client -- -D warnings
```

约束不变：只改 `SA2\Cargo.toml` 和 `SA2\sa-client\**`。不要读其它文件、不要重新调研、不要写 sa-hub。三条命令都过再回复，≤8 行。
