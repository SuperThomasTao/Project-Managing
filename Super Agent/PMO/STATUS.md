# STATUS · 当前状态快照

最后更新：2026-12-18 23:25 (+08)

## Sprint 进度

| Sprint | 状态 | 进度 | 证据 |
|---|---|---|---|
| S0 立项 | 完成 | 100% | `需求文档.md`、`Codex-CLI接入评估_20261218_0341.md` |
| S1 契约与容量实测 | 完成 | 100% | `PMO/契约与验收.md`、`probe/RESULTS.md`、`probe/rate-probe.jsonl` |
| S2 Codex 执行器 | 完成 | 100% | `run_worker.py` 的 `CodexAdapter`；`runs/labcodex/T01_20261218_204046.json` |
| S3 自建看板 | 完成 | 100% | `hub/server.py`、`hub/index.html`、`hub/store.py`；`/api/tasks` 返回 15 条真实任务 |
| S4 并行派工 | 完成 | 100% | `LaneGate` + `--parallel`；`runs/labparallel2/batch_20261218_210821.json` |
| S5 桌宠与语音 | 完成 | 90% | `hub/pet.ps1`（语法通过；托盘需交互会话，未做端到端人眼验收） |
| S6 封装与云服 | 完成 | 85% | `schema/*.json`、`install.ps1` 五步全跑通、`lanes/versions.json`；远端手操按 I-007 延后 |

## 关键实测数字

- 无预热 32,000 字符大输入：4/4 通过。
- 50,073 字符（28,664 token）预热阶梯：1/2/3/4 lane 全成功 → 默认并行度取 3，上限 4。
- 双 Key 并发 32,000 字符：4/4 成功 → 多 Key 表现为 Key 级独立。
- CodexAdapter 真实任务：`exit=0`，`input 19,533 / cached 0 / output 287`，验收 `verify_rc=0`，产物 21 B。
- 评审派工用量：`input 114,494 / cached 51,624 / output 12,546`。
- A6 分流实测：同一验收下文本任务走 api 总 token 224（prompt 170 / completion 54）；codex 单次输入 19,533。差约 87 倍。

## 代码盘点

| 文件 | 行数 | 作用 |
|---|---|---|
| `Harness AI/scripts/run_worker.py` | ~1,750 | 新增 `CodexAdapter`、`LaneGate`、`run_parallel`、`file_lock`、`collect_artifacts` |
| `Super Agent/hub/server.py` | ~290 | Hub 后端：任务/交付物/runs/SSE + 鉴权 + bind |
| `Super Agent/hub/store.py` | ~230 | 存储抽象（FileStore）+ 状态归一 |
| `Super Agent/hub/index.html` | ~230 | 五列看板 + 详情面板 + SSE |
| `Super Agent/hub/pet.ps1` | ~130 | 托盘桌宠 + SAPI 播报 |
| `Super Agent/codex/gen_lanes.py` | ~180 | 按 lane 生成配置与独立 CODEX_HOME |
| `Super Agent/probe/rate-probe.ps1` | ~300 | 容量探针 |

## 当前焦点（A6 已完成，P0 就绪 82%）

已收口到可运行状态。下一步候选（按价值排序）：

1. 修 I-008（运行中任务在看板显示为「待派」直到结束）。
2. `lane-*` 与 `apis.json` 的 lane 池联动，跑一次真实双 lane 并行 Codex 任务（当前只验过 mock 与单 lane 真跑）。
3. 远端手操最小验证（I-007），默认仍不对外开放。

## 阻塞

无。
