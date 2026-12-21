开始 `sa-board`（egui 看板）第一片：**能开窗 + 拉真实数据 + 五列任务卡**。控制篇幅 ≈350 行。

必读：`Super Agent Two\docs\api-contract.md` 的 `/api/tasks`、`/api/health` 两段。需求要点（来自需求文档 7.x）：运行 Agent 卡片按状态列排布、卡片显示任务/项目/模型/对话名/token，顶部有桥/模型健康面板。视觉后置，功能优先。

## 1) `Super Agent Two\Cargo.toml`
members 加 `sa-board`。

## 2) `Super Agent Two\sa-board\Cargo.toml`
依赖：`sa-client`(path)、`sa-proto`(path)、`eframe`（用当前能编译通过的最新版本，`default-features = false, features = ["default_fonts", "glow"]`；中文显示用系统字体见下）、`egui_extras` 可选、`clap`、`tokio`(features full)、`serde_json`、`chrono`、`anyhow`。

## 3) `Super Agent Two\sa-board\src\main.rs`（单片即可，先不要拆模块）
- `clap` 参数：`--hub-url`（默认 `http://127.0.0.1:8771`）、`--token`（可选）、`--smoke`（布尔：拉一次数据打印统计后退出，用于无 GUI 验证）
- `--smoke` 模式：`#[tokio::main]` 建 `sa_client::HubClient`，拉 `tasks()` 与 `health()`，打印 `tasks=N 交付=x 进行=y 验收=z 待派=a 打回=b  health.ok=..  bridge.ok=..`，退出 0；拉不到就打印错误退出 1。**这条路径必须能用 cargo run 直接跑通**。
- GUI 模式（无 `--smoke`）：
  - 后台线程建 tokio runtime，每 2 秒 `HubClient::tasks()` / `health()` 拉一次，通过 `std::sync::mpsc::Sender<Snapshot>` 发给 UI；UI 每帧 `try_recv` 拿最新快照，并 `ctx.request_repaint_after(Duration::from_millis(500))`
  - `Snapshot { tasks: Vec<sa_proto::TaskView>, runs_total: usize, health: Option<sa_proto::Health>, error: Option<String> }`
  - `eframe::App`：
    - 顶部横栏：`sa-board` 标题、hub 地址、`health.ok`、bridge `ok/model`、`runs_total`、五种状态计数（用彩色小方块 + 数字）
    - 主体：5 列 `ui.columns(5)` 或 `SidePanel+CentralPanel` 组合，列头分别为 `待派/进行/验收/交付/打回`，每列内滚动区（`ScrollArea::vertical()`）渲染卡片
    - 卡片：标题行 `T02 失败打回演示`，第二行 `项目 · lane/executor`，第三行 `tokens in/ out`（有值才显示），背景色按状态区分（egui `Frame::group` + `fill`）
    - 拉取失败：顶部红色提示条显示错误字符串，不清空已有数据
  - 关闭窗口即退出
- 中文字体：`egui` 默认字体不含中文，启动时尝试从 `C:\Windows\Fonts\msyh.ttc`（不存在则 `simhei.ttf`、`simsun.ttc`）读入 `FontDefinitions` 并 `insert` 到 `Proportional`；读不到就跳过（不 panic）
- 不做 SSE（下一片做），不做点击详情（下一片）

## 约束
- 只允许：改 `Super Agent Two\Cargo.toml`、新建 `Super Agent Two\sa-board\**`。不碰 sa-proto/sa-client/sa-hub/docs/data/tools；不 git。
- `eframe` 版本自己挑能编译的；如果某个版本编译失败，就降到上一个可用版本并在回复里说明最终用的版本。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo build -p sa-board
```
另外必须跑通（先在后台起 hub，或者用 DSH 之前起的 18771；若没有 hub 就自己起一个 `cargo run -p sa-hub -- --port 18771` 再跑 board）：
```
cargo run -p sa-board -- --smoke --hub-url http://127.0.0.1:18771
```
把 smoke 那行输出贴出来。回复 ≤10 行，说明 eframe 版本、字体处理、smoke 输出。
