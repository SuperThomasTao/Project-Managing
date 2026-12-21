继续 `sa-hub` 第三片：**批次汇总 + turns 解析**。新增两个文件，控制篇幅 ≈300 行。

必读：`Super Agent Two\docs\api-contract.md` 的 `GET /api/batches`、`GET /api/turns` 两段（已经把旧实现语义写进去了）。
参照语义来源：`Super Agent\hub\store.py` 的 `load_batches`/`_normalize_batch` 与 `Super Agent\hub\turns.py`（**只读参考，不要照抄结构**）。

## 1) 新建 `Super Agent Two\sa-hub\src\batch.rs`
```rust
use crate::store::Store;
use std::path::{Path, PathBuf};
use serde_json::Value;

pub fn load_batches(store: &Store, project: Option<&str>, limit: usize) -> Vec<sa_proto::Batch>;
pub fn normalize_batch(project: &str, file: &Path, raw: &Value) -> sa_proto::Batch;
```
- `load_batches`：
  - 项目过滤：`project` 必须是 `runs/` 下**直接**存在的子目录名（否则返回空 vec；`..`、绝对路径一律空）
  - 目录内 `batch_*.json`，文件名升序读取；解析失败/非对象 → 用空对象继续（旧实现如此）
  - 收集 `(mtime, Batch)` 后按 mtime **降序**，再截断到 `limit`
- `normalize_batch` 逐条对齐旧实现：
  - `tasks`：取 `results` → `tasks` → `items` 第一个存在的容器；若是对象取其 values；每项：
    - 非对象 → `{task: 该项的字符串, status: None, lane: None}`
    - 对象 → `task` 取 `task|task_id|id|name` 第一个非空；`status` 取 `status|state|result` 转小写；`lane` 取 `lane|worker|channel`（保留原 JSON 值）
  - `lanes`：`raw.lanes` 是数组就用；否则由 tasks 的 lane 去重后按字符串排序
  - `generated_at`：取 `generated_at|finished_at|completed_at|created_at|started_at|time|timestamp` 第一个非空；若是数字：>1e10 视为毫秒除以 1000，用 `chrono::Local` 转 `%Y-%m-%dT%H:%M:%S%:z`（秒精度，与 `now_iso` 同格式）；其它非字符串 → `to_string()`
  - `workers`：`workers|worker_count|concurrency|parallel`；字符串纯数字转数字
  - `batch_id`：`batch_id|batch|id|run_id` 第一个非空，否则去掉文件名前缀 `batch_` 与扩展名
  - `adapter`：`adapter|executor|engine|runner`
  - `pass_count` / `fail_count`：在 `raw`、`raw.summary`、`raw.stats`、`raw.counts` 里依次找同义键（pass: `pass_count|passed_count|passed|pass|ok_count|success_count|succeeded`；fail: `fail_count|failed_count|failed|fail|error_count|errors`），取第一个数字（跳过 bool，纯数字字符串可转）；都找不到则按 tasks.status 属于 {pass,passed,ok,success,succeeded} / {fail,failed,error,errored} 计数
  - `raw_path` = 该 batch 文件的绝对路径字符串
- `sa_proto::Batch` 现有字段类型：`adapter: Option<Value>`, `workers: Option<Value>`, `lanes: Vec<Value>`, `tasks: Vec<sa_proto::BatchTask>`, `pass_count: u64`, `fail_count: u64` —— 用法要与之匹配（workers 数字就写成 `Value::from(n)`）。

## 2) 新建 `Super Agent Two\sa-hub\src\turns.rs`
```rust
pub const DEFAULT_LIMIT: usize = 500;
pub fn load_turns(record: &serde_json::Map<String, Value>, limit: usize) -> Value;
```
返回 JSON（`serde_json::json!`）形状严格等于旧实现：
`{ "task", "project", "events_path", "exists": bool, "turns": [ {"role","text","exit_code"} ], "unknown_count": n, "usage": value|null }`
- `events_path` 空/缺失或文件不存在 → `exists=false`，turns 空，未知计数 0，直接返回（不读文件）
- 逐行读 JSONL：
  - 解析失败或不是对象 → `unknown_count += 1`
  - `type == "turn.completed"`：若含 `usage` 字段就记住（最后一个生效），**不产生 turn**
  - `type != "item.completed"` → 跳过（不计数）
  - `item` 不是对象 → `unknown_count += 1`
  - `item.type`：
    - `agent_message` → `{role:"assistant", text: text(item.text), exit_code: null}`
    - `reasoning` → `{role:"reasoning", text: 前 2000 字符, exit_code: null}`
    - `command_execution` → `{role:"tool", text: item.command 非空则用它，否则原始行前 200 字符, exit_code: 整数或 null}`
    - `error` → `{role:"tool", text: item.message, exit_code: null}`
    - 其它 item.type → 什么都不加（也不计数，与旧实现一致）
  - `text(value)` 规则：null→""；字符串原样；其它 → `serde_json::to_string`（不转义中文，用 `serde_json::to_string` 即可，其输出是 UTF-8 原文）
- 截断：`limit > 0` 时保留**最后** `limit` 条；`limit == 0` → 空 vec

## 3) `lib.rs` 加 `pub mod batch; pub mod turns;`

## 4) 测试
batch.rs：
1. 真实数据 `load_batches(&store, None, 50)` 长度 == **7**，且 mtime 降序（用 `raw_path` 的 mtime 比较或直接比较相邻 `generated_at` 不要求）
2. 每个 batch 字段齐全（`project/file/batch_id/lanes/tasks/pass_count/fail_count/raw_path` 可读），`raw_path` 以 `.json` 结尾
3. `load_batches(Some("labduo"), 50)` 全部 `project=="labduo"` 且非空
4. `load_batches(Some("no-such-project"))` 和 `load_batches(Some(".."))` 都为空
5. `normalize_batch` 单测：手写一个 `json!`（含 `summary.passed=2`、`results` 数组含非对象元素、`lanes` 缺失、`generated_at` 为毫秒时间戳）断言 batch_id/pass_count/lanes/时间字符串

turns.rs（用 `std::env::temp_dir()` 造 JSONL 文件，测完删）：
6. 完整用例：2 个 `item.completed`（agent_message + command_execution，带 exit_code）+ 1 个 `turn.completed`（带 usage）+ 1 行坏 JSON + 1 行 `{"type":"other"}` → turns 长度 2、unknown_count==1、usage 非空
7. `limit=1` 只留最后一条；`limit=0` 为空
8. `events_path` 不存在 → `exists==false`

## 约束
- 只允许新建 `sa-hub\src\batch.rs`、`sa-hub\src\turns.rs`，修改 `sa-hub\src\lib.rs`（加 mod）。不碰 store.rs（本轮）、其它 crate、其它目录；不 git；不 unwrap IO。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
```
两条退出码 0。回复 ≤8 行；如果有与旧实现不一致的地方，明确列出。
