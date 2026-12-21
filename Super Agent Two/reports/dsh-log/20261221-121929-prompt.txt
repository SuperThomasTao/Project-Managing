继续 `sa-hub` 第十片：**真正的 lane 适配器（可执行命令 + JSONL 捕获 + 验收命令）+ 每 lane 并发**。控制篇幅 ≈350 行。

本机没有 `codex` CLI，所以用一个**假的 lane 可执行文件**做测试（临时目录里生成的 `.cmd`，输出 JSONL 后按指定退出码结束），真实 codex 只需换命令模板即可。

## 1) `sa-hub\src\runner.rs` 扩展
```rust
pub struct LaneConfig { pub name: String, pub program: String, pub args: Vec<String>, pub max_parallel: usize }
// args 里支持占位符：{prompt} {project_dir} {task} {task_id}
pub struct Runner { /* 现有字段 */ lanes_cfg: Vec<(LaneConfig, Arc<Semaphore>)> }
impl Runner {
    pub fn with_lanes(store: Store, bus: Arc<EventBus>, lanes: Vec<LaneConfig>) -> Arc<Self>;
    pub fn submit(self: &Arc<Self>, project: String, task: String) -> String;   // 签名不变
    pub fn submit_on(self: &Arc<Self>, lane: &str, project: String, task: String) -> String;
}
```
- 保留 `Runner::new(store, bus, max_parallel)`（= 全部用 `mock` lane、`max_parallel` 并发），现有调用/测试不要改坏
- 选择 lane：`submit` 用第一个 lane；`submit_on` 指定；未知 lane 名称 → 用第一个
- 每个 lane 自己的 `Semaphore(max_parallel)` + 自己的 `LaneHealth`（熔断/连续失败按 lane 独立）
- **mock lane**：`LaneConfig { program: "mock" }` 特殊处理，沿用现有确定性规则（已勾选 → pass）
- **真实 lane（程序执行）**：
  1. 从 `load_tasks(project_dir)` 找到该 task，组 prompt：
     ```
     任务 {task}: {title}
     项目目录: {project_dir}
     目标文件: {target_files}
     步骤: （TASKS.md 里该任务下的 `步骤` 字段原文）
     验收命令: {acceptance}
     完成后请确保验收命令能通过。
     ```
     （`步骤` 字段目前 `TaskDef` 没解析——**加 `pub steps: Option<String>`**，解析规则同 `目标文件`：字段名 `步骤`；`store.rs` 里 TASKS 解析同步加，别破坏现有测试）
  2. `tokio::process::Command` 起 lane 程序，`current_dir(project_dir)`，把 args 里占位符替换成实际值（`{project_dir}` 用绝对路径，`{prompt}` 整段作为一个 arg，不要拼进 shell 字符串）；`stdout` 逐行读取，原样写入事件文件 `<data_root>/runs/<project_dir>/<task>_<ts>.events.jsonl`（一行一条，非法 JSON 也照写）
  3. 等退出：`status.success()` → 基础结果 pass，否则 fail
  4. **验收**：若 `acceptance` 非空，跑 `cmd /C <acceptance>`（`current_dir(project_dir)`，超时 120s），得到 `verify_rc`；`status = pass` 当且仅当 `exit ok && verify_rc == 0`
  5. 写 run 记录（字段同现有 + `verify_rc`、`adapter`=lane 名、`executor`=program 文件名）
  6. 重试/熔断逻辑按 lane 独立沿用（最多 3 次尝试，退避 500ms/1s；连续 3 次失败 → 该 lane 暂停 60s）
  7. 超时：单次执行超过 `--task-timeout <秒>`（默认 1800）→ kill，记为 fail，`error_kind="timeout"`

## 2) `main.rs` 增加参数
- `--lanes "mock:2,codex:1"`（解析失败 → 打印错误退出 2；默认 `mock:2`）
- `--codex-cmd <PATH>`（默认 `codex`）、`--codex-args <TEMPLATE>`（默认 `exec --json --skip-git-repo-check -C {project_dir} {prompt}`，按空格切分，但 `{prompt}` 可能出现空格——**自己定规则**：允许用 `|` 分隔多段，例如 `--codex-args "exec|--json|-C|{project_dir}|{prompt}"`，并写进 `--help`）
- `--task-timeout <秒>` 默认 1800
- `POST /api/tasks/run` 支持可选 `"lane":"codex"` 字段（不传就用第一个 lane）

## 3) 测试（`runner.rs`，≥4；全部用临时目录）
1. 假 lane：写一个 `fake-lane.cmd`（内容：`@echo {"type":"item.completed","item":{"type":"agent_message","text":"hi"}}` + `@exit 0`），`LaneConfig{program: <该 cmd 绝对路径>, args: vec!["--task","{task}"]}`；submit 一个已勾选任务 → 等 3s → run 记录 `status=="pass"`、事件文件存在且有 1 行、`verify_rc` 为 null 或 0
2. 假 lane 退出码 1 → 重试到 3 次、`status=="fail"`、`attempts==3`
3. 假 lane + 验收命令 `findstr /C:NOPE nothing.txt`（必然 rc!=0）→ `status=="fail"` 且 `verify_rc!=0`
4. 每 lane 并发：`mock:1` + `mock:1` 两个 lane 各 submit 2 个 → 全部完成不卡死
5. `--lanes` 解析函数（抽成 `fn parse_lanes(s: &str) -> anyhow::Result<Vec<LaneConfig>>`）单测：`"mock:2,codex:1"` → 两 lane；`"bad"` → Err；`"mock:0"` → 夹到 1

## 4) `api.rs`：`/api/tasks/run` 接受 `lane` 可选字段，`200/202` 语义不变

## 约束
- 只改 `sa-hub\src\{runner.rs, store.rs（仅 TaskDef 加 steps 与解析）, api.rs, main.rs}`。不碰其它 crate/目录；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
cargo build -p sa-hub
```
三条退出码 0。回复 ≤10 行：测试数、假的 lane 用例是否真跑通（贴一条日志）、`--help` 里 lanes 相关参数的说明。
