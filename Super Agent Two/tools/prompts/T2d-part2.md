继续写第二片，仍然控制规模（≈250 行）。只改 `Super Agent Two\sa-client\src\lib.rs`（在第一片基础上追加/补充），不要重写第一片已有的内容。

补上：
1. `impl HubClient` 其余方法，都要 `Authorization: Bearer`（有 token 时）和超时（连接 5s / 总 15s），非 2xx 返回 anyhow 错误（状态码 + body 前 300 字）：
   - `tasks()`, `deliverables()`, `runs(limit: usize)`, `batches(project: Option<&str>, limit: usize)`, `turns(project: &str, task: &str)`, `diff(project: &str, path: &str)`
   - 查询参数用 `reqwest::Url` + `query_pairs_mut()` 编码（禁止手拼字符串）
   - 返回 `anyhow::Result<serde_json::Value>`
   
   **为了控制篇幅，把这 6 个方法写成 1 个私有 helper + 6 个小函数**，例如：
   `async fn get_json(&self, path: &str, query: &[(&str, String)]) -> anyhow::Result<serde_json::Value>`，其余都调它。
2. `pub struct EventStream` + `impl Stream for EventStream`：
   - 用 `reqwest::Response::bytes_stream()` + 内部 `String` 缓冲按 `\n\n` 切块 → `parse_sse_block`
   - 记住最大 `seq`；EOF/错误后 `tokio::time::sleep(backoff_ms(attempt))` 重连，重连带 `Last-Event-ID: <seq>`
   - 连接层错误以 `Err(SseError)` 产生一次后继续重连（不要结束 stream）
   - `pub fn event_stream(base: impl Into<String>, token: Option<String>, last_event_id: Option<u64>) -> EventStream`
3. 新增 ≥3 个单测（纯离线）：`get_json` 的 URL 拼装用纯函数 `fn build_url(base: &str, path: &str, query: &[(&str, String)]) -> String` 测（含中文/空格/斜杠编码）、`EventStream::new` 初始 seq、`parse_sse_block` 对 `id` 与 `data` 顺序颠倒也能解析。

然后跑：
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo check -p sa-proto -p sa-client
cargo test -p sa-client
cargo clippy -p sa-client -- -D warnings
```
三条退出码都要 0。若 clippy 报错，直接改代码（不许 `#[allow]`）。回复 ≤6 行。
