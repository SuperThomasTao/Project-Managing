继续 `sa-hub` 第二片：**任务快照 + 交付物**。只改 `Super Agent Two\sa-hub\src\store.rs`（追加，不要重写第一片内容），必要时在 `lib.rs` 加 `pub mod`。控制篇幅 ≈300 行。

数据事实：`data/runs/*` 里没有任何 `artifacts` 字段（所以真实数据下交付物为空），测试要据此写。

在 `store.rs` 里追加：

## 1) `pub fn build_snapshot(&self) -> sa_proto::TaskSnapshot`
- `runs = self.load_runs()`
- `latest_by_task: BTreeMap<(String /*project_dir*/, String /*task*/), &RunRecord>`：runs 已按 `_mtime` 降序，取**每个 key 的第一条**
- `in_flight: BTreeSet<(String,String)>`：记录**没有** `status` 字段（或为 null）且 `events_path` 非空字符串的 key
- `projects = self.project_paths()`，按 alias **升序**遍历
- 对每个项目的 `load_tasks(path)`：为空则整项目跳过
  - `key = (path.file_name().to_string_lossy(), t.task.clone())`
  - `rec = latest_by_task.get(&key)`
  - 组装 `sa_proto::StateInput` 调 `sa_proto::derive_state`：
    - `run_status` = `rec["status"]` 若为字符串（保留原串，不转小写）
    - `checked` = `t.checked`
    - `has_events_path` = rec 有非空字符串 `events_path`
    - `verify_rc` = `rec["verify_rc"]` 若是整数 → `i64` 转 `i32`（溢出记 None）
    - `has_run` = `rec.is_some()`
  - `TaskView` 字段：`project`=alias，`project_dir`=目录名，`task`，`title`，`state`=derive_state 结果，`acceptance`=t.acceptance
  - 从 rec 取（不存在则 None）：`lane`(字符串)、`executor`(字符串)、`attempts`(u32)、`duration_ms`(u64)、`verify_rc`(i32)、`error_kind`(字符串)、`backoff_count`(u32)、`finished_at`(字符串)
  - usage 三件套：`input_tokens` ← `usage.input_tokens`(u64)、`cached_tokens` ← `usage.cached_input_tokens`(u64)、`output_tokens` ← `usage.output_tokens`(u64)
  - `artifacts` ← `rec["artifacts"]` 数组反序列化成 `Vec<sa_proto::Artifact>`，失败/缺失 → 空
  - 新增可选字段留空（None）
- 返回 `TaskSnapshot { generated_at: 本地时区 ISO8601 秒精度（chrono Local）, runs_total: runs.len(), tasks }`
- 抽一个 `fn now_iso() -> String` 放在 store.rs（`chrono::Local::now().to_rfc3339_opts(SecondsFormat::Secs, false)`）

## 2) `pub fn build_deliverables(&self) -> sa_proto::DeliverablesResponse`
- 基于 `build_snapshot().tasks`；对每个 task 的每个 artifact：
  - `preview` = 读 `projects[task.project]/<artifact.path>` 的前 **2000 字符**（按 UTF-8 字符截断，不要按字节切坏中文）；路径必须规范化后仍在项目目录内，否则空串；文件不存在 → 空串
  - 组装 `DeliverableItem { project, task, path, bytes, sha256, preview }`
- 返回 `DeliverablesResponse { generated_at: now_iso(), items }`

## 3) 测试（真实数据 + 临时目录）
1. `build_snapshot` 的 `runs_total == 32`，`tasks` 非空
2. 每个 task 的 `state` ∈ {待派,进行,验收,交付,打回}
3. 存在 `project=="stage1-sample" && task=="T02"` 且 `state=="打回"`
4. 存在 `project=="stage1-sample" && task=="T01"` 且 `state=="交付"` 且 `acceptance` 含 `HARNESS-VERIFY-OK`
5. 序列化 `serde_json::to_value(snapshot)` 后有键 `generated_at`/`tasks`/`runs_total`，且某 task 有键 `project`,`project_dir`,`task`,`title`,`state`,`artifacts`
6. 真实数据下 `build_deliverables().items` 为空
7. 用 `std::env::temp_dir()` 造一个假项目（`docs/harness/TASKS.md` 一条 T01 + 一个 `out/a.txt` 内容含中文），调私有 preview helper 断言中文没被切坏、越界路径（`../x`）返回空串。测完删临时目录。

## 约束
- 只改 `sa-hub\src\store.rs`、必要时 `sa-hub\src\lib.rs`。不碰其它 crate/目录；不 git；不 unwrap IO。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
```
两条退出码 0。回复 ≤8 行。
