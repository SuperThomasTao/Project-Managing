继续 `sa-hub` 第五片：**HTTP 路由（不含 SSE）**。控制篇幅 ≈350 行。

必读：`Super Agent Two\docs\api-contract.md` §1、§2（health/tasks/deliverables/runs/batches/turns/diff）。

## 1) 新建 `Super Agent Two\sa-hub\src\api.rs`
```rust
use crate::store::Store;
use std::sync::Arc;

#[derive(Clone)]
pub struct AppState { pub store: Store, pub token: Option<String> }
pub fn router(state: Arc<AppState>) -> axum::Router;
```
（后面还会往 AppState 加事件总线字段，本轮先保持这两个字段）

路由（axum 0.8 路径语法用 `{param}` 不要用 `:param`）：
- `GET /api/health`（**不需要 token**）→ `{"ok":true,"seq":0,"storage":"file","token":<bool>,"version":"<CARGO_PKG_VERSION>"}`
- `GET /`（不需要 token）→ 内置极简 HTML（`text/html; charset=utf-8`，一段 `<h1>Super Agent Two Hub</h1>` + 当前任务数），不要读文件
- `GET /api/tasks` → `store.build_snapshot()` 的 JSON
- `GET /api/deliverables` → `store.build_deliverables()` 的 JSON
- `GET /api/runs?limit=` → limit 默认 100，非法/缺失按 100，夹到 `1..=1000`；返回 `{"generated_at": now_iso, "runs": [...]}`，每条**删掉 `_mtime`**，保留 `_project`/`_file`
- `GET /api/batches?project=&limit=` → limit 默认 50，夹 `1..=500`；返回 `{"generated_at":..., "batches": [...]}`
- `GET /api/turns?project=&task=` → 缺任一 → 400 `{"error":"project 或 task 缺失"}`；在 `load_runs()` 里找 `_project==project && task==task` 的第一条 → 找不到 404 `{"error":"run record not found"}`；找到 → `turns::load_turns(&rec, turns::DEFAULT_LIMIT)`
- `GET /api/diff?project=&path=` → 缺参或 project 不在 `project_paths()` → 400 `{"error":"project 或 path 缺失/未知"}`；否则 `diff::git_diff(&proj_path, path, 20000)` → 200
- 其它路径 → 404 `{"error":"not found","path":"..."}`

通用：
- 所有 JSON 响应加 `Cache-Control: no-store`、`Content-Type: application/json; charset=utf-8`
- token 鉴权：`state.token` 为 `Some(t)` 时，除 `/api/health` 与 `/` 外都要通过：`Authorization: Bearer <t>` 或查询参数 `?token=<t>`；否则 401 `{"error":"unauthorized"}`
- `now_iso()` 用 store 里的（如果它是私有的就改成 `pub(crate)`，允许改 store.rs 的这一行）

## 2) 测试（`#[cfg(test)]`，用 `tower::ServiceExt::oneshot`，**不启端口**）
`sa-hub/Cargo.toml` 的 `[dev-dependencies]` 加：`tower = { version = "0.5", features = ["util"] }`、`http-body-util = "0.1"`（版本以实际编译通过为准）。

1. `/api/health` 200，`ok==true`，`token==false`
2. `/api/tasks` 200，`tasks` 非空，`runs_total == 32`
3. `/api/runs?limit=5` 的 `runs` 长度 == 5，且没有 `_mtime` 键
4. `/api/turns` 缺参 → 400 且 `error` 含「project」
5. `/api/turns?project=stage1-sample&task=T02` → 200 且含 `turns` 数组（`exists` 字段存在）
6. `/api/diff?project=stage1-sample&path=../x` → 200 且 `kind=="invalid"`
7. `/api/diff?project=no-such&path=a` → 400
8. 带 token 的 router：无凭证 `/api/tasks` → 401；`?token=secret` → 200；`Authorization: Bearer secret` → 200；`/api/health` 仍 200
9. `/api/batches?limit=3` → `batches` 长度 == 3

## 3) `lib.rs` 加 `pub mod api;`；`main.rs` 暂时保持 CLI 打印（下一片再启动服务）

## 约束
- 只允许：新建 `sa-hub\src\api.rs`、改 `sa-hub\src\lib.rs`、`sa-hub\Cargo.toml`（dev-deps）、`sa-hub\src\store.rs`（仅把 `now_iso` 改 `pub(crate)` 或等价可见性）。不碰其它 crate/目录；不 git。

## 验收
```
cd "D:\My File\Cursor Project\Project Managing\Super Agent Two"
cargo test -p sa-hub --lib
cargo clippy -p sa-hub -- -D warnings
```
两条退出码 0。回复 ≤8 行。
