# 进度小结 · P0 就绪 82%

生成时间：2026-12-18 23:25 (+08)
数据源：`需求文档.md`（28 条需求）、`PMO/契约与验收.md`、`PMO/STATUS.md`、`PMO/ISSUES.md`

口径：完成 = 1，部分完成 = 0.5，未开始 = 0。百分比 = 加权得分 / 条目数。

---

## 一、总体

| 档位 | 条目 | 已完成 | 部分 | 未开始 | 加权 |
|---|---|---|---|---|---|
| P0 | 11 | 11 | 0 | 0 | **100%** |
| P1 | 8 | 5 | 3 | 0 | 81% |
| P2 | 3 | 0 | 1 | 2 | 17% |
| F 非功能 | 6 | 6 | 0 | 0 | 100% |
| 合计 | 28 | 22 | 4 | 2 | 86% |

P0 是本期唯一的收官目标。P1、P2 未完成不阻塞收官。

## 二、P0 明细（11 条）

| 需求 | 内容 | 状态 | 证据 |
|---|---|---|---|
| A1 | 配额维度实测 | 完成 | `probe/RESULTS.md`：双 Key 并发 32,000 字符 4/4 成功，判定为 Key 级独立 |
| A2 | 预热并发边界 | 完成 | 50,073 字符阶梯下 1/2/3/4 lane 全部成功，默认并行度取 3 |
| A3 | 按需爬坡预热 | 完成 | `ArkWarmup`：目标体积 = Codex 基线 20,000 token + 估计输入；同 lane 10 分钟内复用热窗口。实测 8 档 / 8 次、目标 40,616 字符、11.9s，随后 codex exit=0（input 19,396 / cached 11,888） |
| A4 | 令牌桶与 lane 排队 | 完成 | `LaneGate`（`run_worker.py`），rpm/burst/并发槽可配 |
| A5 | 429 自动退避重试 | 完成 | `CodexAdapter` 内指数退避，次数写入审计 `backoff_count` |
| A6 | 分流策略落地 | 完成 | `route_adapter()`：文本走 api、文件类走 codex；审计新增 `routed_by`。实测同一验收下文本任务 api 总 token 224，codex 单次输入 19,533 |
| B1 | CodexAdapter | 完成 | `runs/labcodex/T01_20261218_204046.json`：exit=0、input 19,533、verify_rc=0 |
| B2 | 多 lane 配置生成 | 完成 | `codex/gen_lanes.py` + 独立 `CODEX_HOME`；两 lane 分别认证成功 |
| B3 | 并行派工 | 完成 | 双 lane 真跑：`runs/labpargit/batch_20261219_003726.json`，T01 `doubao-lite` / T02 `doubao-turbo` 并行，各自 worktree，验收后自动合并（merge dd84b5a），产物 p1.txt=P1、p2.txt=P2 |
| D1 | Hub 后端 | 完成 | `/api/tasks` 返回 15 条真实任务、`runs_total=22`、SSE 带 seq 与补发 |
| D2 | 看板前端 | 完成 | 五列看板 + 详情面板 + 成本；新增 `/api/diff`，交付物面板「文件 / diff」tab 切换，diff 按增删着色（实测 p1.txt 出现 +P1-extra-line） |

## 三、P1 / P2 明细

| 需求 | 内容 | 状态 |
|---|---|---|
| B4 | 结构化回执与成本审计 | 完成（usage 落审计并在看板聚合） |
| C1 | DSH 可行性验证 | 完成 | 走桌面端 + 本机协议桥 `Super Agent/dsh/ark_bridge.py`（Anthropic Messages → 方舟 OpenAI）。实测非流式、流式、流式工具调用三场景全 200；DSH 配置改 `cordis.patch.yml` 指向 `127.0.0.1:8788` |
| D3 | 桌宠常驻壳 | 部分（`hub/pet.ps1` 已写，托盘需人眼验收） |
| D5 | 对话查看与回放 | 未开始（事件文件已落盘，缺回放映射与接口） |
| E1 | 契约冻结 | 完成（`PMO/契约与验收.md` + `schema/*.json`） |
| E2 | 存储抽象 | 部分（`FileStore` 接口就位，仅一种实现） |
| E3 | 鉴权与绑定配置 | 完成（token 鉴权；非回环无 token 拒绝启动） |
| E5 | 一键打包安装 | 完成（`install.ps1` 五步全通过） |
| C2 | DshAdapter（桌面端为宿主） | 部分 | CLI 通道已通：`Super Agent/dsh/dsh_call.py` 用 CDP 驱动 DSH 一次对话并取回正文（实测「3 加 4 等于 7。」，桥日志 `model=deepseek-v4-1-flash-261214`）；尚未接进 `run_worker.py` 适配器层 |
| D4 | 语音播报 | 部分（SAPI 代码就位，可静音，未听验） |
| E4 | 远端手操通道 | 未开始（按 I-007 有意延后，默认不对外开放） |

## 四、离 P0 收官还差 3 项

| 顺序 | 项 | 内容 | 估时 | 收益 |
|---|---|---|---|---|
| 1 | A3 | 把预热收进调度：仅当预计输入超阈值时触发阶梯预热，多 lane 各自独立 | 1 天 | 并行可无人值守 |
| 2 | B3 | 跑一次真实双 lane 并行 Codex 任务，验证排队、退避、worktree 与合并 | 0.5 天 | 把"部分"补成"完成" |
| 3 | D2 | 看板加 git diff 预览（交付物现在只有文本预览） | 0.5 天 | 验收效率 |

合计约 2 个工作日。

## 五、风险与注意事项

1. **多 Key 扩容的样本仍小。** 结论是"Key 级独立"，但只有 4 次并发请求支撑；加量后若翻盘，A3/A4 的参数需要重调。
2. **lane 的 `auth.json` 明文落盘。** `Super Agent/lanes/<lane>/auth.json` 含 API Key，F3 只覆盖"不入库、不回显"，未覆盖磁盘加密。
3. **运行中状态在看板显示为"待派"**（I-008）。worker 只在结束时写审计，in-flight 不可见。
4. **`--parallel` 的隔离护栏会降级。** 未声明 `隔离：on` 的任务被强制串行，这是有意行为，不是缺陷。
5. **分流规则改变了默认行为。** 未显式指定 `--adapter` 且未声明 `目标文件`／`工具`／`隔离：on` 的任务会自动走 `api` 适配器，而 `api` 适配器要求任务声明 `交付物：<相对路径>`，否则直接报错。要恢复旧行为设 `HARNESS_ROUTE=off`。
6. **BOM 与编码两侧要求相反。** Python 侧读 `utf-8-sig`；PowerShell 脚本自身必须是 UTF-8 带 BOM，否则 PowerShell 5.1 按 ANSI 解析中文报错。

## 六、可复现命令

```
python "Harness AI\scripts\run_worker.py" --task T01 --adapter codex --lane doubao-lite --project <项目>
python "Harness AI\scripts\run_worker.py" --task T01 --project <项目>          # 走 auto 分流
python "Harness AI\scripts\run_worker.py" --parallel 3 --adapter mock --project <项目>
python "Super Agent\hub\server.py" --port 8770
powershell -ExecutionPolicy Bypass -File "Super Agent\install.ps1"
powershell -ExecutionPolicy Bypass -File "Super Agent\probe\rate-probe.ps1"
```
