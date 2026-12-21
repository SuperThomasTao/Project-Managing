停一下，改成分片写，别一次写完。**本轮只写第一片**，控制在 200 行左右：

新建 `Super Agent Two\sa-client\src\lib.rs`，内容只有：
1. `use` 头部 + `crate`、`HubClient { base, token, http }`（`new`/`with_token`/`base`）
2. `SseError { message }`（Display + Error）
3. `pub fn parse_sse_block(block: &str) -> Option<Result<sa_proto::Event, SseError>>`
4. `pub fn backoff_ms(attempt: u32) -> u64`（1s,2s,4s,8s,16s,30s 上限）
5. `impl HubClient` 里 `health()` 一个方法（`tokio::time::timeout` 包住，连接 5s / 总 15s，非 2xx 返回 anyhow 错误带状态码+前 300 字）
6. `#[cfg(test)] mod tests`：parse_sse_block 的 5 个用例 + backoff_ms 的 2 个用例 + `HubClient::new("http://x:1//")` 去尾斜杠

**本轮不要写 EventStream / event_stream / 其它 HTTP 方法**，也不要改 sa-proto。写完只跑：
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-client
```
退出码 0 就回复，≤5 行，说明「第一片完成，等下一片」。
