开始 `sa-hub` 第九片：**执行队列（并行 + 重试 + 熔断）+ mock lane**。控制篇幅 ≈350 行。

说明：本机没有 `codex`/`dsh`/`claude` CLI，所以本轮只做 **mock lane**（真实 codex 适配下一片做命令模板，不用本机验证）。

## 1) 新建 `Super Agent Two\sa-hub\src\runner.rs`
```rust
pub struct Runner { store: Store, bus: Arc<EventBus>, sem: Arc<tokio::sync::Semaphore>, max_parallel: usize, lanes: Arc<tokio::sync::Mutex<LaneHealth>> }
pub struct LaneHealth { pub consecutive_failures: u32, pub paused_until: Option<std::time::Instant> }
impl Runner {
    pub fn new(store: Store, bus: Arc<EventBus>, max_parallel: usize) -> Arc<Self>;
    pub fn submit(self: &Arc<Self>, project: String, task: String) -> String;  // 返回 run_id，立即返回
}
```
`submit` 的行为（在 `tokio::spawn` 里）：
1. `let permit = self.sem.clone().acquire_owned().await`（这就是并行上限；`max_parallel` 至少 1）
2. 熔断：`lanes.paused_until` 在未来 → 直接把这次 run 记为失败记录（error_kind="lane_paused"），不等
3. mock 执行：`tokio::time::sleep(300ms)`；然后按 **确定性规则** 决定成败：task 在 `load_tasks` 里能找到且 `checked == true` → pass，否则 fail（这样测试可预测）
4. 写事件文件 `<data_root>/runs/<project_dir>/<task>_<YYYYMMDD_HHMMSS>.events.jsonl`（一行一个 JSON，至少 3 行：`{"type":"turn.started"}`、`{"type":"item.completed","item":{"type":"agent_message","text":"mock run <task>"}}`、`{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":5}}`）
5. 写 run 记录 `<同名>.json`：`{"task","project"(项目目录绝对路径),"status":"pass"|"fail","adapter":"mock","lane":"mock","executor":"mock","attempts":<实际尝试次数>,"duration_ms":<实际>,"finished_at":<now_iso>,"events_path":<事件文件绝对路径>,"error_kind":null}`
6. 推事件：`task.update`（同 watcher 的格式）与 `board.changed`（直接复用 watcher 里的构造逻辑——把那段抽成 `pub(crate) fn publish_snapshot(bus, store)` 放到 watcher.rs 里供两边调用）
7. 重试：失败时最多重试 2 次（共 3 次尝试），每次退避 `500ms * 2^(n-1)`（测试里可接受）；每次都写一份新的 run 记录/事件文件；`attempts` 字段如实记录
8. 熔断：同一条 lane 连续失败 3 次 → `paused_until = now + 60s`，并推 `hub.error` `{"message":"lane mock 熔断 60s"}`；成功后 `consecutive_failures = 0`

## 2) `api.rs`：`POST /api/tasks/run`
- `AppState` 加 `pub runner: Arc<Runner>`（已有测试构造处补 `runner: Arc::new(Runner::new(store.clone(), bus.clone(), 2))`）
- body `{"project":"stage1-sample","task":"T01"}`：缺任一 → 400 `{"error":"project 或 task 缺失"}`；project 不在 `project_paths()` → 404 `{"error":"project 未知"}`；否则 `runner.submit(...)` → 202 `{"accepted":true,"run_id":"..."}`
- 走 token 鉴权

## 3) `main.rs` 加 `--max-parallel <usize>`（默认 2）并构造 Runner 放进 AppState

## 4) 测试（用**临时 data 根**，不要写 `data/`）
- `runner.rs` 里 `#[tokio::test]`：造临时项目（`lab/p1/docs/harness/TASKS.md` 一条已勾选 T01 + 一条未勾选 T02），`projects.json` 指向它；`submit` 后等 2 秒：`runs/` 下出现 T01 的 run 记录且 `status=="pass"`；T02 记录 `status=="fail"` 且 `attempts==3`（重试两次）
- 并发上限：`max_parallel=1` 时连续 submit 3 个任务，全部完成（不卡死）
- 熔断：连续 3 次失败后第 4 次直接得到 `error_kind=="lane_paused"`
- `api.rs` 加 1 个测试：`POST /api/tasks/run` 缺参 → 400；未知 project → 404；正常 → 202 且 body 有 `run_id`

## 5) `lib.rs` 加 `pub mod runner;`

## 约束
- 只改 `sa-hub\src\{runner.rs(新), watcher.rs, api.rs, main.rs, lib.rs}`。不碰其它 crate/目录；不 git。
- 不要用 `unwrap` 处理 IO/网络；测试里可以 `expect`。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
cargo build -p sa-hub
```
三条退出码 0。回复 ≤10 行：测试数、`POST /api/tasks/run` 的手动实跑结果（起 hub 后 POST 一次，看 data/runs 下是否多出记录——**跑完把新文件删掉**）。
