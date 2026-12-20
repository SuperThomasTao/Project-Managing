# Super Agent Two — API 契约（V1，兼容旧 Hub）

依据：`Super Agent/hub/server.py`、`hub/store.py`、`hub/turns.py`；`需求文档 V2.0.md` 5.2。
数据根：`Super Agent Two/data/`（只读副本，Rust 不读旧目录）。
- `data/runs/<project_dir>/*.json` — 单任务 run（`batch_*.json` 是批次汇总，不进 runs）
- `data/config/projects.json`、`data/config/apis.json`
- 各项目三件套：`<project>/docs/harness/TASKS.md|PROGRESS.md|SPEC.md`

## 1. 通用

- 默认监听 `127.0.0.1:8771`（旧 Hub 是 8770，新后端用 8771 并行，避免冲突）。
- 认证：`--token`（可选）。带 token 时接受 `?token=` 或 `Authorization: Bearer <token>`。
  `/api/health` 与 `/` 不需要认证。绑定非回环地址且无 token 时拒绝启动（除非 `--allow-insecure-no-token`）。
- 响应 `Content-Type: application/json; charset=utf-8`，`Cache-Control: no-store`，UTF-8 无 BOM。
- 错误形状：`{"error": "<message>"}`，404 可带 `path`。
- 时间字符串：本地时区 ISO-8601，秒精度，形如 `2026-12-21T01:02:03+08:00`。

## 2. 端点

### GET /api/health
```json
{"ok": true, "seq": 0, "storage": "file", "token": false}
```
另增字段（只增不改）：`"version": "..."`, `"bridge": {"ok": true, "url": "http://127.0.0.1:8788/health", "model": "...", "key_present": true}`（桥不可达时 `ok:false`，不得让 health 失败）。

### GET /api/tasks
返回任务快照（`store.build_snapshot`）：
```json
{"generated_at": "...", "runs_total": 40, "tasks": [{
  "project": "stage1-sample", "project_dir": "stage1-sample", "task": "T01", "title": "...",
  "state": "待派|进行|验收|交付|打回",
  "lane": null, "executor": null, "attempts": null, "duration_ms": null, "verify_rc": null,
  "error_kind": null, "backoff_count": null,
  "input_tokens": null, "cached_tokens": null, "output_tokens": null,
  "artifacts": [], "finished_at": null, "acceptance": "..."
}]}
```
只增字段：允许追加 `batch_id`、`priority`、`deps`、`isolation`、`review`、`started_at`，不得改名/改类型/改顺序。

状态派生（按序）：
1. run 记录 `status == "running"` → `进行`
2. TASKS.md 勾选 `[x]` 或 run `status == "pass"` → `交付`
3. run `status == "fail"` → `打回`
4. run `status == "queued"` → `进行`
5. run 无 status 但有 `events_path`（in-flight）→ `进行`
6. run `verify_rc == 0` 且 status != "pass" → `验收`
7. 否则 → `待派`

数据规则：
- `load_runs`：遍历 `<runs>/*/` 下非 `batch_` 前缀 `*.json`，跳过非对象/坏 JSON；注入 `_project`（目录名）、`_file`、`_mtime`；按 `_mtime` 降序（同 mtime 保持稳定顺序）。`/api/runs` 输出时删掉 `_mtime`，保留 `_project`/`_file`。
- 每个任务取最新一条 run（按 `_mtime` 降序第一条）。任务 key 是 `(project_dir, task)`。
- `acceptance` 取 TASKS 字段 `验收` 或 `验收命令`；`target_files` 取 `目标文件`。
- TASKS.md 行格式：`- [ ] T01 标题` / `- [x] T02 标题`，任务字段行 `  验收：xxx`、`  目标文件：xxx`。
- `project_paths`：`projects.json` 的 `alias→path`（相对路径相对数据根），再按 runs 目录名匹配 `data/lab/<name>`，再按 run 记录里的 `project` 绝对路径（存在时）。返回 `alias → 绝对路径`。
- 只返回有 TASKS.md 任务行的项目。
- `usage` 映射：`input_tokens`←`usage.input_tokens`，`cached_tokens`←`usage.cached_input_tokens`，`output_tokens`←`usage.output_tokens`。

### GET /api/deliverables
```json
{"generated_at": "...", "items": [{"project": "stage1-sample", "task": "T01", "path": "out/a.txt", "bytes": 12, "sha256": "...", "preview": "前 2000 字符"}]}
```
来源：每条任务视图的 `artifacts[]`（`art.path/bytes/sha256`）；`preview` = 该项目目录下该路径文件前 2000 字符，越界/不存在返回空串。

### GET /api/runs?limit=100
`limit` 默认 100，夹到 `[1,1000]`，非法值按默认。返回 `{"generated_at": "...", "runs": [...]}`（各 run 去掉 `_mtime`）。

### GET /api/batches?project=&limit=50
`limit` 默认 50，夹到 `[1,500]`。`project` 只允许 `runs/` 下已存在目录。
返回 `{"generated_at": "...", "batches": [...]}`，每项：
```json
{"project": "...", "file": "batch_x.json", "batch_id": "x", "generated_at": null,
 "adapter": null, "workers": null, "lanes": [], "tasks": [{"task": "T01", "status": "pass", "lane": null}],
 "pass_count": 1, "fail_count": 0, "raw_path": "<绝对路径>"}
```
归一化规则对齐 `store._normalize_batch`：tasks 取 `results|tasks|items`（list 或 dict.values）；task id 取 `task|task_id|id|name`；status 取 `status|state|result` 转小写；lane 取 `lane|worker|channel`；lanes 缺失时由任务 lane 去重排序；generated_at 取首个非空的时间键，数字按秒/毫秒转 ISO；batch_id 取 `batch_id|batch|id|run_id`，缺失取文件名 `batch_` 之后部分；pass_count/fail_count 从 `raw`、`summary`、`stats`、`counts` 中按同义键取整数，否则按 tasks status 统计。

### GET /api/turns?project=&task=
缺任一 → 400 `{"error": "project 或 task 缺失"}`。找不到 run → 404 `{"error": "run record not found"}`。
返回 `turns.load_turns(record)`（默认 limit=500）：解析 `events_path` 指向的 JSONL，按 `agent_message` / `reasoning` / `command_execution` / `error` 归并成 turns。字段保持旧实现一致，只增不改。

### GET /api/diff?project=<alias>&path=<rel>
缺参/未知 alias → 400 `{"error": "project 或 path 缺失/未知"}`。
返回 `{"path": "...", "kind": "diff|new|same|missing|invalid|error", "diff": "..."}`：
- 路径越界 → `kind:"invalid"`, `diff:"路径越界，已拒绝"`（**必须**用 project 根做前缀校验，拒绝 `..`、绝对路径、盘符）
- 文件不存在 → `missing` / `"文件不存在"`
- `git -C <root> diff HEAD -- <rel>` 有输出 → `diff`（截断 20000 字符）
- git 失败（rc 非 0/1）→ `error`
- 未跟踪文件 → `new`，diff 为 `--- /dev/null\n+++ b/<rel>\n+行...`（整份新增）
- 已跟踪无改动 → `same` / `"与 HEAD 一致，无改动"`

### GET /api/events （SSE）
- `Content-Type: text/event-stream; charset=utf-8`，`Cache-Control: no-cache`，`Connection: keep-alive`
- 每条事件：`id: <seq>\ndata: <单行 JSON>\n\n`；JSON 为 `{"seq":1,"ts":"...","type":"task.update","data":{...}}`
- `seq` 从 1 单调递增，全局唯一。
- 环形缓冲保留最近 **500** 条事件。
- 重连补发：取 `?last_event_id=` 与请求头 `Last-Event-ID` 较大者，补发 `seq > last_id` 的全部缓冲事件。
- 心跳：空闲约 **15s** 写 `: ping\n\n`。
- 缓冲内事件类型至少：`task.update`、`run.started`、`run.finished`、`deliverable.added`、`log.append`、`queue.changed`、`board.changed`、`hub.error`；可扩展 `agent.graph`、`turn.completed`、`cursor.summary`、`deliverable.feedback`。
- 监看（轮询即可，需防抖）：每 2s 比较 `runs/*/*.json` 与各项目 `TASKS.md|PROGRESS.md` 的 mtime 签名；变化时推 `board.changed`（`{counts:{状态:数量}, tasks:总数}`），并对每个任务推 `task.update`：
  `{"task_id","project","status","lane","executor","attempts","finished_at"}`（`status` 是中文派生状态）。
- 单次监看异常只推 `hub.error` `{"message": "..."}`，线程不得退出。

### GET /（旧看台）
托管 `hub/index.html` 兼容页（若存在）；不存在返回 404 JSON。新实现可返回内置的极简状态页。

## 3. 审计字段（runs/*.json，只增不改）

既有字段（示例）：`task`, `project`, `status`, `lane`, `executor`, `attempts`, `duration_ms`, `verify_rc`, `error_kind`, `backoff_count`, `usage{input_tokens,cached_input_tokens,output_tokens}`, `artifacts[{path,bytes,sha256}]`, `finished_at`, `events_path`。Rust 写入新 run 时只能追加字段，不得修改既有字段语义。

## 4. 新后端新增接口（扩展，可不做）

- `GET /api/agent-graph` — 运行中 Agent 图：`{nodes:[{id,parent_agent_id,kind,model,conversation_name,status}], edges:[{from,to}]}`
- `POST /api/deliverables/feedback` — body `{project,task,path,message}`，记录并入 SSE 推 `deliverable.feedback`
- `POST /api/events/cursor-summary` — body `{text}`，推 `cursor.summary{text}`（桌宠播报用）

## 5. 验收

- `cargo check` / `cargo build` 通过
- `sa-hub` 独立启动，`curl /api/tasks|/deliverables|/runs|/batches|/turns|/diff` 返回与旧后端等价的数据（同输入同输出，允许新增字段）
- SSE：断线重连带 `Last-Event-ID` 不丢事件；心跳；500 条缓冲
- 坏 JSON、缺失文件、路径越界不 panic；单次监看异常不退出
