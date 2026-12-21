你是 DSH 编码助手，在 Windows 上做 Rust 开发。**只做本任务，不要做任务外的事。**

仓库：`D:\My File\Cursor Project\Project Managing`
工作区：`D:\My File\Cursor Project\Project Managing\Super Agent Two`（以下简称 SA2）
契约：先读 `SA2\docs\api-contract.md` 的 §1、§2、§3（这是唯一接口真源）。

## 任务 T1：搭好 Cargo workspace + `sa-proto` + `sa-client` 两个 crate

`SA2\Cargo.toml` 已有 workspace（members 目前是 `sa-proto`, `sa-client`，含 workspace.dependencies：serde, serde_json, tokio, reqwest(rustls, json, stream), futures-util, anyhow, thiserror, tracing, tracing-subscriber, clap, chrono 等），可以直接用，也可以按需微调。

### 1) `SA2\sa-proto\Cargo.toml` + `SA2\sa-proto\src\lib.rs`
Serde 类型，字段名必须与 api-contract 完全一致（camel/snake 都是 snake_case）：
- `Event { seq: u64, ts: String, #[serde(rename="type")] kind: String, data: serde_json::Value }`
- 事件类型常量（&str）：`task.update`, `run.started`, `run.finished`, `deliverable.added`, `log.append`, `queue.changed`, `board.changed`, `hub.error`, `agent.graph`, `turn.completed`, `cursor.summary`, `deliverable.feedback`
- `Health { ok: bool, seq: u64, storage: String, token: bool, #[serde(skip_serializing_if="Option::is_none")] version: Option<String>, #[serde(skip_serializing_if="Option::is_none")] bridge: Option<BridgeHealth> }`，`BridgeHealth { ok: bool, url: String, #[serde(default)] model: Option<String>, #[serde(default)] key_present: Option<bool> }`
- `TaskView`（`/api/tasks` 的 tasks 元素）所有字段：project, project_dir, task, title, state, lane, executor, attempts, duration_ms, verify_rc, error_kind, backoff_count, input_tokens, cached_tokens, output_tokens, artifacts (Vec<Artifact>), finished_at, acceptance，以及可选新增 started_at/priority/deps/isolation/review/batch_id（Option，skip_serializing_if 空）。`Artifact { path: String, bytes: Option<u64>, sha256: Option<String> }`
- `TaskSnapshot { generated_at: String, runs_total: usize, tasks: Vec<TaskView> }`
- `DeliverableItem / DeliverablesResponse`，`RunsResponse { generated_at, runs: Vec<serde_json::Value> }`，`Batch` 全字段 + `BatchesResponse`，`TurnsResponse`（用 serde_json::Value 兼容即可），`DiffResponse { path, kind, diff }`
- `ApiModel/ApiConfig/ApisFile`（读取 `data/config/apis.json`，保留未知字段：用 `#[serde(flatten)] extra: serde_json::Map<String,Value>`），`ProjectEntry / ProjectsFile`
- 中文状态常量：`STATE_TODO="待派"`, `STATE_RUNNING="进行"`, `STATE_VERIFY="验收"`, `STATE_DONE="交付"`, `STATE_REJECTED="打回"`
- 纯函数 `derive_state(...)`：按 api-contract `/api/tasks` 的 7 条规则派生状态（输入用枚举/小结构体，自己定，写单测覆盖 7 条）。
- 单测至少：derive_state 7 条、Event JSON 往返、TaskView 缺字段反序列化（Option 缺省）、apis.json 读取保留未知字段。

### 2) `SA2\sa-client\Cargo.toml` + `SA2\sa-client\src\lib.rs`
基于 `reqwest`（rustls，json，stream）+ `futures-util`：
- `HubClient { base: String, token: Option<String>, http: reqwest::Client }`，`HubClient::new(base)`、`.with_token(t)`。
- async 方法：`health()`, `tasks()`, `deliverables()`, `runs(limit)`, `batches(project: Option<&str>, limit)`, `turns(project, task)`, `diff(project, path)`，返回 `anyhow::Result<serde_json::Value>`（或强类型，自定），token 走 `Authorization: Bearer`。
- SSE：`pub fn event_stream(base, token, last_event_id: Option<u64>) -> impl futures_util::Stream<Item = Result<Event, SseError>>`（或返回连接对象），实现 SSE 解析：`id: N`、`data: {...}`、空行分隔、忽略 `:` 注释/心跳行；**断线自动重连**：记录最后收到的 seq，重连带 `Last-Event-ID: <seq>` 请求头，指数退避（1s→2s→4s→…上限 30s），不断流直到被 drop。
- 单测：给一个 mock SSE 文本样本，断言解析出 Event 且 seq 正确（不依赖网络）。

### 约束
- **禁止**修改 `SA2\docs\`、`SA2\data\`、`SA2\tools\`、`SA2\reports\`。只允许改 `SA2\Cargo.toml`（workspace 部分）、新增 `SA2\sa-proto\**`、`SA2\sa-client\**`。
- **禁止**创建 `sa-hub`、`sa-board`、`sa-pet` 目录（下一个任务做）。
- **禁止** `git` 命令（不要 commit）。
- 不要 `unwrap()` 在 IO/网络路径；代码 UTF-8 无 BOM。

### 验收（你必须自己跑并贴出结果）
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo check -p sa-proto -p sa-client
cargo test -p sa-proto -p sa-client
```
两条命令都退出码 0 才算完成。

### 最后回复
用 6 行以内：改了哪些文件、两条命令的结论、遗留问题。
