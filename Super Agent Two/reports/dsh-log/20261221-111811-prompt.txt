继续 `sa-hub` 第七片（最后一片）：**文件监视 watcher + 真正启动服务 + bridge 健康检查**。控制篇幅 ≈300 行。

必读：`Super Agent Two\docs\api-contract.md` 的 `GET /api/health` 字段（含 `bridge`）与 §3 事件类型。

## 1) 新建 `Super Agent Two\sa-hub\src\watcher.rs`
```rust
pub fn spawn(store: std::sync::Arc<crate::store::Store>, bus: std::sync::Arc<crate::events::EventBus>) -> tokio::task::JoinHandle<()>;
```
- 每 2 秒（`tokio::time::interval`）算一次签名 `fn signature(store: &Store) -> String`：
  - `runs/` 下每个子目录：`名字|json 文件数|最大 mtime 秒`
  - `project_paths()` 每个项目：`docs/harness/TASKS.md` 与 `docs/harness/PROGRESS.md` 的 mtime（不存在记 0）
  - 全部拼成一个字符串，目录名排序保证稳定
- 第一次只记录不发事件；之后签名变了才发：
  - 先 `let snap = store.build_snapshot();`
  - 推 `board.changed`，data = `{"counts": {"待派":n,"进行":n,"验收":n,"交付":n,"打回":n}, "tasks": 总数}`
  - 再对每个 task 推 `task.update`，data = `{"task_id": "<project>/<task>", "project", "status"(=state), "lane", "executor", "attempts", "finished_at"}`（None 用 null）
  - 签名计算/构建出错 → 推 `hub.error`，data = `{"message": "..."}`，不要让任务退出
- 测试（≥2）：`signature` 对同一份数据两次调用结果相同；在临时目录造一个 `runs/p1/a.json`，改动 mtime 后签名变化（用 `filetime`? 不需要——直接改文件内容再 `fs::write` 并 sleep 1.1s 让 mtime 变；或者写新文件 `b.json` 使文件数变化，**用后者更稳**）

## 2) 改 `sa-hub\src\api.rs` 的 `/api/health`
- `AppState` 加 `pub bridge_url: String`
- `/api/health` 返回加 `bridge` 字段：用 `reqwest::Client` 请求 `{bridge_url}/health`，超时 1.5s：
  - 成功且 JSON 可解析 → `{"ok": true, "model": <该 JSON 的 model 字段>, "key_present": <该 JSON 的 key_present 字段>}`（缺的字段用 null）
  - 失败 → `{"ok": false, "model": null, "key_present": null}`
- 已有测试构造 `AppState` 的地方补 `bridge_url: "http://127.0.0.1:1".into()`（这样测试里 bridge 必然是 false，不会真连网）

## 3) 重写 `sa-hub\src\main.rs`
用 `clap` 解析：
- `--data-root <PATH>` 默认：`CARGO_MANIFEST_DIR/../data`（`env!("CARGO_MANIFEST_DIR")` 拼接），命令行给的相对路径按当前工作目录解析
- `--bind <IP>` 默认 `127.0.0.1`
- `--port <u16>` 默认 `8771`
- `--token <STR>` 可选
- `--allow-insecure-no-token` 标志（默认 false）
- `--bridge-url <URL>` 默认 `http://127.0.0.1:8788`

启动逻辑（`#[tokio::main]`）：
1. 解析 bind 为 `IpAddr`；若**不是** loopback（`!ip.is_loopback()`）且 `token` 为 None 且没给 `--allow-insecure-no-token` → 打印错误并 `std::process::exit(2)`
2. 初始化 `tracing_subscriber`（`EnvFilter`，默认 info）
3. 构造 `Arc<AppState>`（store/token/bus/bridge_url），`watcher::spawn`
4. `tokio::net::TcpListener::bind((ip, port))`，绑定失败打印清晰错误（含端口）并 exit 1
5. 打印 `sa-hub listening on http://{ip}:{port}  data={data_root}  token={yes/no}`
6. `axum::serve(listener, router).await`
- `lib.rs` 加 `pub mod watcher;`

## 约束
- 只允许：新建 `sa-hub\src\watcher.rs`、改 `sa-hub\src\main.rs`、`sa-hub\src\api.rs`、`sa-hub\src\lib.rs`。不碰其它 crate/目录；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
cargo build -p sa-hub
```
三条退出码 0。另外**真跑一次**（后台起服务 5 秒，用 `curl.exe` 或 PowerShell `Invoke-WebRequest` 打 `/api/health` 与 `/api/tasks`，贴出 `/api/health` 的返回 JSON），然后结束该进程。回复 ≤10 行。
