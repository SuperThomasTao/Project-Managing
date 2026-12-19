# Super Agent · 计划与 Sprint

角色：IT PMO。项目循环 —— 计划 → 执行 → 日志 → 评估 → 更新计划（PDCA）。

- 需求基线：`Super Agent/需求文档.md`
- 技术评估：`Super Agent/Codex-CLI接入评估_20261218_0341.md`
- 实时状态：`Super Agent/PMO/STATUS.md`
- 项目日志：`Super Agent/PMO/LOG.md`
- 问题池：`Super Agent/PMO/ISSUES.md`

---

## Sprint 总表

| Sprint | 目标 | 主要交付物 | DoD（完成判定） | 依赖 | 状态 |
|---|---|---|---|---|---|
| S0 | 立项：需求与评估成文 | `需求文档.md`、`Codex-CLI接入评估_20261218_0341.md` | 两份文档可被执行方直接引用，非目标与风险显式 | - | 完成 |
| S1 | 契约与容量实测 | `PMO/契约与验收.md`、`probe/rate-probe.ps1`、`probe/RESULTS.md` | 有真实测量矩阵；多 Key 是否扩容有结论；安全并行度有数字与条件；schema 草案冻结 | S0 | 完成 |
| S2 | Codex 执行器闭环 | `run_worker.py` 的 `CodexAdapter`、`codex/gen_lanes.py`、`install.ps1` 分 lane | 单 lane 真实跑通一条任务，`runs/*.json` 含 usage / 退出码 / 尝试次数；两条 lane 可分别认证 | S1 | 完成 |
| S3 | 自建看板 | `hub/server.py`、`hub/index.html`、`hub/store.py` | 一条命令启动；接口返回真实数据无假数据；五列状态由 `runs/*.json` + 三件套归一 | S2 | 完成（2026-12-19 增轨迹回放与存储抽象） |
| S4 | 并行派工 | 令牌桶、429 退避、`--parallel N --lane`、跨进程锁 | 未隔离任务自动降串行；超容量排队；失败即停不丢任务 | S1、S2 | 完成（真双 lane 并行待验） |
| S5 | 桌宠与语音 | `hub/pet.ps1`、`hub/pet-win.ps1` | 托盘/浮窗常驻显示聚合状态；完成弹摘要；SAPI 播报可静音；关掉不影响 Hub | S3 | 完成（浮窗版已实跑 2026-12-19；语音待人耳验收；路线待 I-010 拍板） |
| S6 | 封装与云服 | `schema/*.json`、存储抽象、鉴权与 bind、整栈 `install.ps1` | 一条命令安装启动；未授权请求被拒；存储可切换 | S3、S4 | 完成（远端手操按 I-007 延后） |

## 关键决策（已定，不再讨论）

- 不引入 Vibe Kanban。看板自建。
- Harness 契约层（`SPEC/TASKS/PROGRESS`、`验收：` 门禁、四个可选字段）不改，只加执行器。
- 文本交付走豆包 API 直连，文件类任务才走 Codex CLI。
- lane 与 worktree 解耦：lane 管凭据与并发槽，worktree 管任务级文件隔离。
- schema 草案在 S1 冻结，S6 只做兼容扩展，不做第一版。
- "失败即停" = 停止领取新任务 + 失败任务不合并，不强杀 in-flight 进程。
- 云服形态：云 Hub + 本地 runner，不做单进程跨平台。

## 排期口径

不按日历排，按 Sprint 顺序与阻塞关系推进。每个 Sprint 结束必须留下：可复现证据（命令 + 退出码 / 文件路径 / 数字）+ LOG 条目 + STATUS 更新 + ISSUES 增删。
