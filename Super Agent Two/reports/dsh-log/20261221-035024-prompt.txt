你是 DSH 编码助手，Windows + Rust。这是新会话，**只做这一件事**：创建 `sa-proto` crate。不要调研、不要读旧 Python 代码、不要写别的 crate。

仓库根：`D:\My File\Cursor Project\Project Managing`
工作区：`D:\My File\Cursor Project\Project Managing\Super Agent Two`
必读：`Super Agent Two\docs\api-contract.md` 的 §1、§2（/api/tasks 的字段和状态派生 7 条）、§3。只读这一个文件。

## 交付：`Super Agent Two\sa-proto\Cargo.toml` + `Super Agent Two\sa-proto\src\lib.rs`

用 workspace 依赖（写在 `[dependencies]` 里写 `serde = { workspace = true }` 等）：serde, serde_json, chrono（若用）。

1. `Event { seq: u64, ts: String, #[serde(rename="type")] kind: String, data: serde_json::Value }`
2. 事件类型常量 `pub const EV_TASK_UPDATE: &str = "task.update";` 等：`task.update`, `run.started`, `run.finished`, `deliverable.added`, `log.append`, `queue.changed`, `board.changed`, `hub.error`, `agent.graph`, `turn.completed`, `cursor.summary`, `deliverable.feedback`
3. `BridgeHealth { ok: bool, url: String, model: Option<String>, key_present: Option<bool> }`，`Health { ok, seq, storage: String, token: bool, version: Option<String>, bridge: Option<BridgeHealth> }`（Option 字段 skip_serializing_if=None）
4. `Artifact { path: String, bytes: Option<u64>, sha256: Option<String> }`
5. `TaskView { project: String, project_dir: String, task: String, title: String, state: String, lane: Option<String>, executor: Option<String>, attempts: Option<u32>, duration_ms: Option<u64>, verify_rc: Option<i32>, error_kind: Option<String>, backoff_count: Option<u32>, input_tokens: Option<u64>, cached_tokens: Option<u64>, output_tokens: Option<u64>, artifacts: Vec<Artifact>, finished_at: Option<String>, acceptance: Option<String>, started_at: Option<String>, priority: Option<serde_json::Value>, deps: Option<Vec<String>>, isolation: Option<String>, review: Option<serde_json::Value>, batch_id: Option<String> }`
   用 `#[serde(default)]` 让缺字段能反序列化；`#[serde(skip_serializing_if = "Option::is_none")]` 用于新增可选字段。数值类型拿不准就用 `Option<serde_json::Value>`，但语义要对。
6. `TaskSnapshot { generated_at: String, runs_total: usize, tasks: Vec<TaskView> }`
7. `DeliverableItem { project, task, path: String, bytes: Option<u64>, sha256: Option<String>, preview: String }`，`DeliverablesResponse { generated_at: String, items: Vec<DeliverableItem> }`
8. `RunsResponse { generated_at: String, runs: Vec<serde_json::Value> }`
9. `Batch { project: String, file: String, batch_id: String, generated_at: Option<String>, adapter: Option<serde_json::Value>, workers: Option<serde_json::Value>, lanes: Vec<serde_json::Value>, tasks: Vec<BatchTask>, pass_count: u64, fail_count: u64, raw_path: String }`，`BatchTask { task: Option<String>, status: Option<String>, lane: Option<serde_json::Value> }`，`BatchesResponse { generated_at: String, batches: Vec<Batch> }`
10. `DiffResponse { path: String, kind: String, diff: String }`
11. 状态常量 + `derive_state`：`STATE_TODO="待派"`, `STATE_RUNNING="进行"`, `STATE_VERIFY="验收"`, `STATE_DONE="交付"`, `STATE_REJECTED="打回"`。
    `pub struct StateInput { pub run_status: Option<String>, pub checked: bool, pub has_events_path: bool, pub verify_rc: Option<i32>, pub has_run: bool }`（run_status 是“最新一条 run”的 status）；
    `pub fn derive_state(i: &StateInput) -> &'static str`，规则按顺序：
    a) run_status == Some("running") → 进行
    b) checked || run_status == Some("pass") → 交付
    c) run_status == Some("fail") → 打回
    d) run_status == Some("queued") → 进行
    e) run_status == None && has_events_path → 进行
    f) verify_rc == Some(0) && run_status != Some("pass") → 验收
    g) 否则 → 待派
12. `ApisFile` / `ApiEntry`（读取 `data/config/apis.json`：顶栏有 `default` 与 `apis` 数组，条目有 id, name, aliases, enabled, fallback, thinking 等；用 `#[serde(flatten)] extra: serde_json::Map<String, serde_json::Value>` 保留未知字段）与 `ProjectEntry { alias, name, path }` / `ProjectsFile { projects: Vec<ProjectEntry> }`。

## 单测（`#[cfg(test)] mod tests`，至少 12 个）
- derive_state 覆盖 a–g 七条（含 checked=true 覆盖 pass 情况、has_run=false 时）
- Event JSON 往返：`{"seq":3,"ts":"t","type":"task.update","data":{"a":1}}` 序列化再反序列化
- TaskView 只给必填字段（其余缺省）也能反序列化；artifacts 缺省为空
- apis.json 读 `Super Agent Two\data\config\apis.json`（用 `include_str!` 或路径读取）能解析出 2 个 api 且保留未知字段（如 thinking）
- Health / Batch 各一次往返

## 约束
- 只允许新建/修改：`Super Agent Two\sa-proto\**`、`Super Agent Two\Cargo.toml`（仅在需要时加依赖）。
- 不碰 docs/data/tools/reports/sa-client；不用 git；UTF-8 无 BOM。

## 验收（必须真跑并把结果贴到回复里）
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo check -p sa-proto
cargo test -p sa-proto
```
两条都退出码 0。若 cargo 拉不到依赖，把报错原文贴出来。

最后回复 ≤10 行：文件清单、两条命令结果、遗留问题。
