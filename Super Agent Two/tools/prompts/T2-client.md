你是 DSH 编码助手，Windows + Rust。上一轮你已完成 `sa-proto`（17 个测试通过）。本轮**只做 `sa-client` crate**，不要动 sa-proto，不要写 hub。

仓库根：`D:\My File\Cursor Project\Project Managing`
工作区：`Super Agent Two`（下称 SA2）
必读：`SA2\docs\api-contract.md` 的 §1（通用/token）、§2（各端点形状）、`/api/events` 那段。

## 交付

1. `SA2\Cargo.toml`：把 workspace `members` 改成 `["sa-proto", "sa-client"]`。顺手清掉 workspace.dependencies 里本轮和上轮都没用到的条目吗？**不要清**，保持现状避免影响后续；只允许加 `members` 与必要依赖。
2. `SA2\sa-client\Cargo.toml`（`[dependencies]` 用 workspace 依赖）：`sa-proto`(path)、serde、serde_json、reqwest、futures-util、tokio、anyhow、thiserror、tracing。
3. `SA2\sa-client\src\lib.rs`：
   - `pub struct HubClient { base: String, token: Option<String>, http: reqwest::Client }`
     - `pub fn new(base: impl Into<String>) -> Self`（trim 掉尾部 `/`）
     - `pub fn with_token(mut self, token: impl Into<String>) -> Self`
     - `pub fn base(&self) -> &str`
   - async 方法（都返回 `anyhow::Result<serde_json::Value>`，非 2xx 返回 Err 且带状态码与响应体前 300 字）：
     `health()`, `tasks()`, `deliverables()`, `runs(limit: usize)`, `batches(project: Option<&str>, limit: usize)`, `turns(project: &str, task: &str)`, `diff(project: &str, path: &str)`
     - token 走 `Authorization: Bearer <token>`；`turns`/`diff`/`batches` 的查询参数要正确 URL 编码（用 `reqwest::Url` 的 query_pairs，不要手拼）。
     - 加超时（连接 5s、总 15s）。
   - SSE：
     - `pub struct SseError { pub message: String }`（实现 Display + Error）
     - `pub fn parse_sse_block(block: &str) -> Option<Result<sa_proto::Event, SseError>>` —— 纯函数，方便测：
       处理 `id: N`、`data: {...}`、多个 `data:` 行用 `\n` 拼接、忽略 `:` 开头的注释与空行；`data` 解析成 `sa_proto::Event`。
     - `pub struct EventStream`：实现 `futures_util::Stream<Item = Result<sa_proto::Event, SseError>>`，内部：
       请求 `GET {base}/api/events`，带 `Accept: text/event-stream`；若给了 `last_event_id` 带 `Last-Event-ID` 头；
       按行读取（`bytes_stream` + 缓冲区按 `\n\n` 切块），解析出事件后**记住最大 seq**；
       连接结束或出错 → 指数退避 `1s,2s,4s,...,30s` 上限，重连时用记住的 seq 作 `Last-Event-ID`；`tokio::time::sleep` 期间要能响应 drop（用 `tokio::select!` 或直接 sleep，不强求）。
     - `pub fn event_stream(base: impl Into<String>, token: Option<String>, last_event_id: Option<u64>) -> EventStream`
   - 单测（`#[cfg(test)]`，不需要网络）至少 6 个：
     - 解析带 `id:` + `data:` 的单事件块；多个 `data:` 行拼接；注释/心跳行（`: ping`）返回 None；坏 JSON 返回 Err；空块 None；
     - `HubClient::new("http://x:1/")` 的 base 去尾斜杠、`with_token` 生效；
     - `EventStream` 的退避计算函数（把它抽成 `fn backoff_ms(attempt: u32) -> u64` 并测 1s/2s/4s/…/30s 上限）。

## 约束
- 只允许改：`SA2\Cargo.toml`（members/依赖）、新建 `SA2\sa-client\**`。
- 不碰 `sa-proto`、docs、data、tools、reports；不 git；UTF-8 无 BOM；网络/IO 路径不要 unwrap。

## 验收（必须真跑并贴结果）
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo check -p sa-proto -p sa-client
cargo test -p sa-client
cargo clippy -p sa-client -- -D warnings
```
三条都退出码 0（clippy 若因既有代码风格差异有 warning，逐条修掉而不是加 allow）。

最后回复 ≤8 行：改了哪些文件、三条命令结果、遗留问题。
