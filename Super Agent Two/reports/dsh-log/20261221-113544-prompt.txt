继续 `sa-board` 第二片：**SSE 实时更新 + 任务详情侧栏**。只改 `Super Agent Two\sa-board\src\main.rs` 与 `sa-board\Cargo.toml`，控制篇幅 ≈300 行。不要重写第一片已有逻辑（五列/顶栏/字体/--smoke 保留）。

## 1) `sa-board\Cargo.toml` 加依赖：`webbrowser = "1"`（打开对话链接用）

## 2) 后台线程接 SSE
- 除现有的 2 秒轮询线程外，再起一个线程跑 tokio runtime：`sa_client::event_stream(hub_url, token, None)` 循环 `next()`：
  - `task.update` 事件 → `data` 里取 `project`/`task_id`/`status`，发 `UiMsg::TaskStatus { project, task_id, status }`
  - `board.changed` → 发 `UiMsg::BoardChanged`
  - 其它事件忽略
- UI 收到 `TaskStatus`：就地更新 `tasks` 里对应 `TaskView.state`（按 `project` + 末尾 task id 匹配）；收到 `BoardChanged` → 设 `dirty = true`，下一帧向轮询线程发一个 `Refresh` 信号（可用 `Arc<AtomicBool>`，轮询线程每 500ms 检查，为 true 就立刻拉一次并清零）
- 错误：SSE 断了由 sa-client 自己重连，UI 不额外处理

## 3) 详情侧栏
- 状态加 `selected: Option<(String /*project*/, String /*task*/)>`
- 点击卡片（`ui.add(Button::new(..).frame(false))` 或 `Sense::click()` 的 `Frame`）→ 设置 selected
- 右侧 `SidePanel::right("detail").default_width(360.0)`，仅当 selected 有值且该 task 还在快照里时显示：
  - 标题 `T02 失败打回演示`、`项目: stage1-sample`、状态（彩色）
  - `lane / executor / attempts / verify_rc / error_kind / finished_at`（有值才显示）
  - `tokens: in / cached / out`
  - `验收命令`：`acceptance` 原文（`ui.add(Label::new(...).wrap())`）
  - 按钮「打开对话」：`conversation_url` 有值才显示，点击调 `webbrowser::open(url)`
  - 「拉取对话」按钮：点击后向后台发请求 `HubClient::turns(project, task)`（后台线程用 `mpsc::Sender<UiMsg::Turns(serde_json::Value)>` 回传），侧栏用 `ScrollArea` 显示 `turns` 数组：`role: text`（reasoning 用斜体/灰色，tool 用等宽）
  - 「交付物」区：显示该 task 的 `artifacts`（path + bytes），若 `deliverables` 里有同 project+task 的 item 就显示 `preview` 前 400 字符（等宽）

## 4) `--smoke` 保持不变，新增 `--smoke-sse`（可选，不必做）：若实现，拉一次 SSE 等 5 秒打印收到的事件类型计数后退出。

## 约束
- 只改 `sa-board\src\main.rs`、`sa-board\Cargo.toml`。不碰其它 crate/目录；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo build -p sa-board
cargo clippy -p sa-board -- -D warnings
```
两条退出码 0。另外真跑一次 GUI 5 秒确认不崩（起 `target\debug\sa-hub.exe --port 18771 --data-root data` 再起 board，5 秒后结束两个进程；注意用 `cmd /c start ""` 或 `Start-Process`，不要在前台等 GUI 退出）。回复 ≤8 行。
