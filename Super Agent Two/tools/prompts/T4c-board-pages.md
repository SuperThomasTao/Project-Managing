继续看板：**`sa-client` 加 POST 能力 + `sa-board` 第三片（交付物页 / Agent 图页 / 反馈提交）**。控制篇幅 ≈300 行。

## 1) `sa-client\src\lib.rs`（小改）
- 加 `pub async fn post_json(&self, path: &str, body: &serde_json::Value) -> anyhow::Result<serde_json::Value>`：POST 到 `{base}{path}`，`Content-Type: application/json`，带 token（有则加 `Authorization: Bearer`），超时同现有（总 15s），非 2xx 返回带状态码 + body 前 300 字的 anyhow 错误（复用现有 helper，别重复实现）
- 加一个离线测试：`build_url` 之外的（如已有 helper 就只加一个 `post` 的 URL 拼装测试，或断言 `post_json` 在无网络时返回 Err 不 panic —— 用 `127.0.0.1:1` 这种必然拒绝的地址 + `#[tokio::test]`，断言 Err）

## 2) `sa-board\src\main.rs` 第三片
加顶部标签页状态 `Tab { Board, Deliverables, Graph }`（`ui.selectable_value` 三个按钮放在顶栏右侧），按 tab 渲染主体；`Board` 就是现有五列+侧栏（保持不变）。

### 2.1 交付物页
- 轮询线程同时拉 `deliverables()`（或进入该页时拉一次 + 每 5 秒）→ `UiMsg::Deliverables(serde_json::Value)`
- 列表：每条 `project / task / path / bytes`，展开显示 `preview`（等宽字体、`ScrollArea`）
- 每条右侧「反馈」按钮 → 打开一个输入框（`String` 状态，单行），回车或点「提交」→ 后台调 `post_json("/api/deliverables/feedback", {"project","task","path","message"})` → 成功后清空输入框并显示一行绿色 `已提交`
- 空列表显示「暂无交付物」

### 2.2 Agent 图页
- 轮询线程拉 `agent-graph` → `UiMsg::Graph(serde_json::Value)`
- 用 `egui::Painter` 画：`nodes` 按 `kind` 分两行（`agent` 在上、`task` 在下），水平均匀分布；节点是圆角矩形（`Rect` + `painter.rect_filled` + 文本），`edges` 用 `painter.line_segment` 连线（带箭头可省）
- 空数据显示「当前没有运行中的 Agent」
- 画布用 `ui.allocate_painter(ui.available_size(), Sense::hover())`

### 2.3 新增 `UiMsg` 变体与轮询逻辑
- 轮询线程每 2 秒拉 tasks+health；另外每 5 秒拉 deliverables + agent-graph（失败不清空旧数据，错误走现有 error 字段）
- 所有新代码不要 `unwrap` 网络结果

## 约束
- 只改 `sa-client\src\lib.rs`、`sa-board\src\main.rs`。不碰 sa-hub/sa-proto/docs/data/tools；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-client
cargo clippy -p sa-client -p sa-board -- -D warnings
cargo build -p sa-board
```
三条退出码 0。再跑一次 `--smoke`（起 hub 18771）确认没破坏：`cargo run -p sa-board -- --smoke --hub-url http://127.0.0.1:18771`。回复 ≤8 行。
