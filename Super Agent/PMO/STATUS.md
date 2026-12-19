# STATUS · 当前状态快照

最后更新：2026-12-19 16:55 (+08)

## Sprint 进度

| Sprint | 状态 | 进度 | 证据 |
|---|---|---|---|
| S0 立项 | 完成 | 100% | `需求文档.md`、`Codex-CLI接入评估_20261218_0341.md` |
| S1 契约与容量实测 | 完成 | 100% | `PMO/契约与验收.md`、`probe/RESULTS.md`、`probe/rate-probe.jsonl` |
| S2 Codex 执行器 | 完成 | 100% | `run_worker.py` 的 `CodexAdapter`；`runs/labcodex/T01_20261218_204046.json` |
| S3 自建看板 | 完成 | 100% | `hub/server.py`、`hub/index.html`（含轨迹回放 tab）、`hub/store.py`（含 `StorageBackend` 抽象） |
| S4 并行派工 | 完成 | 100% | `LaneGate` + `--parallel`；`runs/labparallel2/batch_20261218_210821.json` |
| S5 桌宠与语音 | 完成 | 100% | `hub/pet.ps1`（托盘+语音）、`hub/pet-win.ps1`（置顶浮窗 + SAPI + 静音开关，已实跑）|
| S6 封装与云服 | 完成 | 85% | `schema/*.json`、`install.ps1` 五步全跑通、`lanes/versions.json`；`--adapter dsh` 第 4 通道已通；远端手操按 I-007 延后 |

## P1 / P2 剩余

- P1：**8/8 = 100%**（D3 为最小可运行版，完整形态等 I-010 拍板）。
- P2：C2 DshAdapter **完成**（直连桥接入注册表，三轮真跑通过）｜D4 语音播报 **完成（人耳尾巴）**（pet-win.ps1 已带 SAPI + 静音开关）｜E4 远端手操 未做（按 I-007 刻意延后）。
- 全局 28 条：完成 27 / 未做 1 = 96%。

## 本轮关键实测数字（2026-12-19 P1）

- D5 轨迹回放：labcompare·T01 渲染 10 条轨迹（tool/reasoning/assistant），usage 输入 47,614 / 输出 600。
- E2 存储抽象：`--storage file|memory` 两后端 `/api/tasks` 数据一致（23 任务 / 32 runs）；非法值退出码 2。
- I-008：状态轨迹 `absent → 进行 → 交付`，running 临时记录零残留。
- D3 浮窗：180x180 窗口可见，每 10s 轮询 Hub 一次（TCP 实测）。

## 本轮关键实测数字（2026-12-19 P2）

- C2 dsh 通道：桥→deepseek-v4-1 三轮真跑（usage 195/160、163/108、153/89），验收水位全通。
- DeepSeek 评审：8 条问题、核实 6 条属实，当日修复；桩桥三场景 + 真桥回归全通过。
- Hub：`/api/batches` 7 条批次；端口占用退出码 3；日志轮转 .1/.2/.3 实测触发。
- D4：SAPI 代码就位，无音频环境静默降级验证通过；音色待人耳。

## 代码盘点（增量）

| 文件 | 变化 |
|---|---|
| `Harness AI/scripts/run_worker.py` | running 临时记录（try/finally）；`ADAPTER_REGISTRY`；**`DshAdapter`（第 4 通道）** + 429/超时/截断硬化 |
| `Super Agent/hub/store.py` | `StorageBackend` ABC、`MemoryStore`、`create_storage()`；running→「进行」；`load_batches()` |
| `Super Agent/hub/server.py` | `--storage`；`/api/batches`；启动 pid、端口占用退出码 3；`--log-file` 5MB 轮转 |
| `Super Agent/hub/index.html` | 「详情/轨迹」双 tab 回放；「批次」折叠区 |
| `Super Agent/hub/pet-win.ps1` | WPF 置顶小猫浮窗（逐帧 GIF、气泡、轮询、SAPI、静音） |
| `Super Agent/dsh/ark_bridge.py` | 429 透传（状态码 + Retry-After，双分支） |

## 当前焦点（P1/P2 实质收口）

下一步候选（按价值排序）：

1. E4 远端手操（需用户确认对外暴露范围后才动）。
2. D4 音色人耳确认（代码全就位，SAPI 直测命令见 LOG）。
3. 桌宠细节打磨：气泡带交付物摘要、双击直达对应任务。

## 阻塞

无（I-010 为占位决策，不阻塞开发）。
