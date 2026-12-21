继续看板小改（≈150 行）：**任务卡片/详情里加「运行任务」按钮**，直接调 hub 的 `POST /api/tasks/run`。只改 `Super Agent Two\sa-board\src\main.rs`。

1. 详情侧栏（右侧面板）加按钮「运行任务」：
   - 点击 → 后台线程 `HubClient::post_json("/api/tasks/run", {"project": .., "task": ..})`（用已有的 post_json）
   - 结果回传 `UiMsg::RunSubmitted(Result<String,String>)`：成功（202）把返回 JSON 里的 `run_id` 显示在一行绿色文字 `已提交: <run_id>`；失败显示红色 `提交失败: ...`
   - 点击后按钮显示「提交中…」直到回传
2. 卡片上不加按钮（避免误点）；只保留详情里的。
3. 提交成功后不主动刷新（SSE 的 `task.update`/`board.changed` 会带动刷新；若 3 秒内没事件也无所谓）。
4. 不改动其它页（交付物页/Agent 图页原样）。

约束：只改 `sa-board\src\main.rs`；不 git。

验收：
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo build -p sa-board
cargo clippy -p sa-board -- -D warnings
```
两条退出码 0。回复 ≤5 行。
