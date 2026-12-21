继续 `sa-hub` 第六片：**事件总线 + `/api/events` SSE**。控制篇幅 ≈300 行。

必读：`Super Agent Two\docs\api-contract.md` 的 `GET /api/events` 整段。

## 1) 新建 `Super Agent Two\sa-hub\src\events.rs`
```rust
use std::collections::VecDeque;
use std::sync::Mutex;
use sa_proto::Event;

pub const RING_CAPACITY: usize = 500;

pub struct EventBus { /* Mutex<{seq: u64, ring: VecDeque<Event>}>, broadcast::Sender<Event> */ }

impl EventBus {
    pub fn new() -> Self;                                  // broadcast 容量 1024
    pub fn seq(&self) -> u64;
    pub fn push(&self, kind: &str, data: serde_json::Value) -> Event;
    //   seq += 1；ts = store::now_iso()；构造 sa_proto::Event；进 ring；超过 500 丢最旧；broadcast send（无订阅者忽略错误）
    pub fn replay_after(&self, last_id: u64) -> Vec<Event>; // ring 中 seq > last_id 的，按 seq 升序
    pub fn subscribe(&self) -> tokio::sync::broadcast::Receiver<Event>;
}
```
- `sa-hub/Cargo.toml` 加依赖：`tokio-stream = { version = "0.1", features = ["sync"] }`（用它做 `BroadcastStream`；若你想用别的实现方式也可以，但不要自己写轮询）
- 测试（≥5）：push 递增 seq 且 ts 非空；`replay_after(0)` 全量；push 510 条后 ring 只保留 500 条且最旧 seq == 11；`replay_after(n)` 只返回 > n；subscribe 后能收到 push 的事件（用 `#[tokio::test]`）

## 2) 改 `sa-hub\src\api.rs`
- `AppState` 加字段 `pub bus: Arc<EventBus>`（保持 `store`、`token` 不变）
- `/api/health` 的 `seq` 改成 `state.bus.seq()`
- 新增路由 `GET /api/events`（**需要 token**，和其它 /api 一样走鉴权）：
  - 取 `last_id`：请求头 `Last-Event-ID`（若可解析为 u64）与查询参数 `last_event_id`（若可解析）取**较大者**，默认 0
  - 先 `state.bus.subscribe()` 再取 `replay_after(last_id)`（顺序很重要，避免漏事件）
  - 响应 `axum::response::Sse`：`Content-Type: text/event-stream; charset=utf-8`（axum 自动给），每条事件用 `axum::response::sse::Event::default().id(ev.seq.to_string()).data(serde_json::to_string(&ev))`
  - 后续实时事件来自 `tokio_stream::wrappers::BroadcastStream::new(rx)`，`Lagged` 错误跳过继续（不要结束流）
  - 心跳：用 `Sse::keep_alive(axum::response::sse::KeepAlive::new().interval(Duration::from_secs(15)).text("ping"))`（axum 会发 `: ping` 注释行）；若 `KeepAlive::text` 不可用就用 `.comment_text(...)` 或默认
  - 流式响应：`stream::iter(replay.into_iter().map(Ok::<_, Infallible>)).chain(live_stream)`
- 已有 9 个测试里给 `AppState` 构造加 `bus: Arc::new(EventBus::new())`
- 新增 1 个测试：`/api/events` 的 handler 能编译并被路由注册（用 `oneshot` 发请求后只取响应头 status 200 和 content-type 含 `text/event-stream`，不要等 body 结束；若 oneshot 会挂住就改成直接断言 `state.bus.replay_after(0)` 非 panic，并注明原因）

## 3) `lib.rs` 加 `pub mod events;`

## 约束
- 只允许：新建 `sa-hub\src\events.rs`、改 `sa-hub\src\api.rs`、`sa-hub\src\lib.rs`、`sa-hub\Cargo.toml`（加依赖）。不碰 store/batch/turns/diff、其它 crate/目录；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
```
两条退出码 0。回复 ≤8 行；说明心跳的具体写法。
