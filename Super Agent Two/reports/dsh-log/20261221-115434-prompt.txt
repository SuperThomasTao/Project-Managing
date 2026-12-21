继续 `sa-pet` 第二片：**接 SSE 事件 → 语音播报**。只改 `Super Agent Two\sa-pet\src\main.rs`（必要时 Cargo.toml），控制篇幅 ≈200 行，保留第一片全部功能（托盘/菜单/--say/--dry-run/静音）。

## 1) 共享静音状态
把「静音播报」改成 `Arc<AtomicBool>`，托盘菜单切换它，SSE 线程读它。

## 2) 事件线程（正常模式启动）
- 起一个线程（`std::thread::spawn`）里建 tokio runtime，`sa_client::event_stream(hub_url.clone(), token.clone(), None)` 循环 `futures_util::StreamExt::next()`：
  - `cursor.summary`：`data["text"]` 非空 → 若未静音 → `say(text)`；若 `--dry-run` 就只打印 `[say] ...`
  - `task.update`：维护 `HashMap<String, String>`（task_id → 上次 status）：
    - 新状态为 `"打回"` 且（首次见到或与上次不同）→ 播报 `任务 {task_id} 被打回`
    - 新状态为 `"交付"` 且上次是 `"验收"` 或 `"进行"`（说明是刚完成）→ 播报 `任务 {task_id} 已完成`
    - 其它状态变化不播报（只更新 map）
  - 其它事件忽略
  - 连接错误/断流：打印一次 `[sse] error: ...`，等 3 秒后继续 `next()`（sa-client 自己会重连，不要自己重建流）
- 线程里 `say` 是阻塞的（几秒），没关系

## 3) CLI 增加 `--smoke-events <秒数>`（u64，默认不启用）
- 不建托盘，连 SSE 跑 N 秒，统计各 `type` 计数并打印 `events: cursor.summary=.. task.update=.. board.changed=.. other=..`，退出 0；连不上 5 秒内退出 1

## 4) 托盘菜单加一项「测试播报」（调 `say("桌宠在线")`，静音时也照说）

## 5) 测试（≥2，纯函数）
- `fn summarize(status_map, task_id, new_status) -> Option<String>`（或等价可测函数）测：首次见 `打回` 要播；`交付` 从 `验收` 来要播；`交付`→`交付` 不播；`进行`→`验收` 不播
- 静音时 `should_speak(muted, ...)` 返回 false

## 约束
- 只改 `sa-pet\src\main.rs`（和 Cargo.toml 如确需）。不碰其它 crate/目录；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo build -p sa-pet
cargo test -p sa-pet
cargo clippy -p sa-pet -- -D warnings
```
三条退出码 0。再真跑一次：起 `target\debug\sa-hub.exe --port 18771 --data-root data`，然后 `cargo run -p sa-pet -- --smoke-events 3 --hub-url http://127.0.0.1:18771`（应打印 events: 行并退出 0；期间可用 `Invoke-WebRequest -Method POST -Uri http://127.0.0.1:18771/api/events/cursor-summary -ContentType application/json -Body '{"text":"你好"}'` 推一条，让计数里出现 cursor.summary=1）。最后结束 hub 进程。回复 ≤8 行。
