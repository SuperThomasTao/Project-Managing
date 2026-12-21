# Super Agent Two (SA2) 进度报告

生成时间：2026-12-21。分支 `main`，本仓库最新提交见 `git log --oneline -20`。

## 1. 一句话现状

SA2 是一个**独立的 Rust workspace**（`Super Agent Two/`），已从零实现出可运行的后端 hub、桌面看板、托盘桌宠三件套，**读的是 `SA2/data/` 里的真实数据副本**（60 个 run/事件文件、20 个任务、7 个批次），全 workspace **87 个测试通过**、`clippy -D warnings` 干净。旧版 `Super Agent/`（Python + 旧看台）未被改动，随时可回退。

## 2. 交付物

| crate | 作用 | 测试 |
|---|---|---|
| `sa-proto` | 全部 12 类结构/事件/状态常量/`derive_state` 规则 | 17 |
| `sa-client` | 同步 HTTP 客户端 + SSE（断线重连、Last-Event-ID、指数退避）+ `post_json` | 12 |
| `sa-hub` | axum 后端：9 个 GET + 3 个 POST + SSE + 文件监视 + 执行队列 | 51 |
| `sa-board` | egui 桌面看板：五列任务卡 / 交付物页 / Agent 图页 / 详情侧栏 | 1（`--smoke` 可无 GUI 验证） |
| `sa-pet` | win32 托盘桌宠：菜单、静音、SAPI 语音播报、`--say/--smoke-events` | 6 |

文档：`docs/api-contract.md`（接口契约，含与旧后端的字段级对齐，本轮已补 §4 扩展接口）、`docs/MERGE-MANIFEST.md`（合并清单）、`docs/requirements-v2.0.md`（需求）。

## 3. 已验证（都是真跑过的）

```bash
cd "Super Agent Two"
cargo test --workspace        # 87 passed
cargo clippy --workspace -- -D warnings
python tools/sa2_hub_smoke.py # 端到端：token 鉴权、7 个端点、SSE 实时事件、Last-Event-ID 重放
```

- `tools/sa2_hub_smoke.py` 输出：`health ok / 401 无 token / tasks=20 runs_total=32 / runs=5 / batches=3 / turns exists / diff ../x → invalid / sse live events 21 (board.changed + task.update) / replay after 1 → [2,3,4,5,6] / SMOKE OK`
- `sa-board --smoke`：`tasks=20 交付=18 进行=0 验收=0 待派=0 打回=2 health.ok=true`
- `sa-pet --say "..."` 真播报成功（PowerShell `System.Speech`，`-EncodedCommand` 传脚本，30s 超时）
- `sa-pet --smoke-events 3` + POST `/api/events/cursor-summary` → `events: cursor.summary=1 ...`
- `POST /api/tasks/run`（mock lane）→ 写入真实 run 记录（`status=pass attempts=1 duration_ms=315`），验证后已删除
- `tools/start-sa2.ps1 -Port 18772 -NoBoard -NoPet` → `hub up: {"ok":true,...,"bridge":{"ok":true,"model":"deepseek-v4-1-flash-261214"}}`

## 4. 各端点（`sa-hub`，默认 127.0.0.1:8771）

`GET /api/health`（含 `bridge` 健康探测，1.5s 超时）、`/api/tasks`、`/api/deliverables`、`/api/runs`、`/api/batches`、`/api/turns`、`/api/diff`、`/api/events`（SSE，`Last-Event-ID` 重放 + 15s `: ping` 心跳）、`/api/agent-graph`、`GET /`（极简页）；
`POST /api/events/cursor-summary`、`/api/deliverables/feedback`（追加 `data/reports/feedback.jsonl`）、`/api/tasks/run`（202 + run_id）。

鉴权：`Authorization: Bearer <token>` 或 `?token=`；`/api/health` 与 `/` 公开；**非回环地址没 token 直接拒绝启动**。

## 5. 与旧后端的已知差异（都有意为之，或已记录）

1. 状态规则完全按旧 `derive_state` 逐条移植（7 条规则、17 个测试覆盖），未改语义。
2. `project_paths()` 第 3 步**收紧**：只接受 `data/` 根内的项目路径（旧版会把本机任意绝对路径的项目也拉进来）。副作用：`build_deliverables()` 在真实数据下为空（artifacts 指向的旧绝对路径不在副本里）。
3. `turns` 里非字符串 text 用 `serde_json::to_string`（无空格），旧版 `json.dumps` 带 `", "` 空格；`pass_count/fail_count` 负数夹到 0。
4. 新增接口（`agent-graph`、`feedback`、`cursor-summary`、`tasks/run`）是扩展，旧版没有。

## 6. 没做完 / 下一步建议

1. **真实 Codex lane**：目前 runner 只有 `mock` lane（本机没有 `codex` CLI，无法验证）。下一片需要：`codex exec --json --skip-git-repo-check -C <proj> <prompt>` 的事件捕获 + 验收命令执行 + 写 run 记录，并保留 mock 作为测试通路。
2. **并行队列的 lane 级别**：现在是全局信号量（`--max-parallel`）+ 单一 lane 熔断；需求里要的是「按 lane 并发 + 每 lane 退避/熔断 + 超时」。
3. **看板视觉与交互**：交付物页/Agent 图页只做了功能，未做视觉打磨；卡片拖拽分组、刷新动画、密度切换都还没做；`sa-board` 的 GUI 我只验证了「能起、不崩、数据对」，没有逐页点验。
4. **Agent 图真实数据**：现在由任务快照推导，`parent_agent_id` 需要 runner 真正记录父子关系后才有意义。
5. **桌宠**：托盘图标是代码生成的 16×16 色块，需要换成正式图标；缺「左键点击打开看板」「气泡通知」。
6. **token 分发与开机自启**：目前靠命令行传 token；建议加配置文件 + 计划任务自启（参考旧仓 `Super Agent/dsh/*` 的 watchdog 做法）。
7. **收尾清理**：workspace 里还剩几条 `unused_dependency` 清单警告（`thiserror`、`chrono` 等），不影响构建。

## 7. 怎么跑

```powershell
cd "Super Agent Two"
cargo build --workspace
powershell -ExecutionPolicy Bypass -File tools\start-sa2.ps1            # hub + board + pet
powershell -ExecutionPolicy Bypass -File tools\start-sa2.ps1 -NoBoard -NoPet   # 只起后端
Get-Process sa-hub,sa-board,sa-pet -ErrorAction SilentlyContinue | Stop-Process -Force
python tools\sa2_hub_smoke.py                                          # 端到端自检
```

## 8. 协作方式（DSH）

本轮全部代码由 DSH 在 `tools/dsh_dispatch.py` 驱动下分片产出，每片：一个人任务提示（`tools/prompts/T*.md`）→ DSH 实现 → 我独立复跑 `cargo test/clippy` + 必要时端到端脚本 → 提交。经验：
- DSH 单轮输出上限约 200~350 行，**超过就截断**，所以提示要写成「分片」并明确「本轮只做这些」。
- 让它自己跑验收命令、贴结果，但**必须由我复跑**（本轮复跑发现并修掉的偏差：`project_paths` 越界、`_mtime` 键泄漏、SSE 字段名 `type` 而非 `kind`）。
- 提示里带具体数据事实（如「非 batch json 共 33 个，其中 1 个在 runs 根下被忽略 → 32」）能显著减少它瞎猜。
