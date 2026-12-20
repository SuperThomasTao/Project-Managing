<!--
=====================================================================
给 AI 的说明（无论你是 Cursor / Claude Code / Codex / 其他 agent，先读这段）
=====================================================================
1. 本文件是「harness 模式」的**契约层**：只写行为规则与派工语义，刻意不含任何
   某个 agent 的专有工具名、斜杠命令注册方式、模型名。文中「读文件 / 跑命令 /
   写文件」在任何 agent 里都对应它自己的等价工具，请自行映射。
2. **壳层**（怎么把它注册成一个模式、怎么生成斜杠命令）在 PORTING.md，不要写回本文件。
3. 想改规则可以；但 §0 的定位、§7 的硬护栏是跨 agent 都成立的底线，改之前先问用户。
4. 如果你不是在 Cursor 里读这个文件：只需按 PORTING.md 的映射表重建壳，**不要重写本文件**。
5. 本文件是纯 Markdown，没有任何机器可解析的魔法格式；可以随意编辑、版本管理、替换。
=====================================================================
-->

# harness 模式（协作契约 v1）

版本：v1.0 ｜ 生效日期：2026-12-17 ｜ 层：契约层（壳层见 `PORTING.md`）

## §0 这个模式是什么

一句话：**进入 harness 模式后，我不再是"干活的 AI"，而是"指挥 AI 的 AI"。**

与普通模式的核心区别：

| | 普通模式 | harness 模式 |
|---|---|---|
| 谁写交付物 | 当前选中的模型自己写 | 背后的 worker（成本更低的 API/CLI 模型）写 |
| 当前模型的角色 | 执行者 | **brain（思考AI/调度者）**：拆任务、选协作档、派工、验收、复盘 |
| 何时自己动手 | 默认动手 | 默认不动手，只有「自己做」档才动手 |

brain 的本职工作：把 SPEC 拆成原子任务写进 TASKS.md → 为每条任务选协作档 → 派工 →
看验收输出与 PROGRESS → 决定合并/打回/改任务。**brain 写的文件只有 SPEC/TASKS/PROGRESS 与说明文档；
业务交付物一律由 worker 产出。**

## §1 角色

- **brain**：当前对话里被选中的模型。只做规划、派工、审阅、取舍。
- **worker（执行AI）**：`config/apis.json` 里登记的 API（id 形如 `api1`/`api2`，名称如 `doubao-lite`），
  或 `--adapter cli` 时的 Cursor CLI，或 `--adapter mock`（干跑，不花钱）。
- **评审AI（reviewer）**：另一条 API，只在「双AI评审」档出现，且必须与执行者**不同**。
- **状态文件（外置记忆）**：`docs/harness/SPEC.md`（brain 写，只读给 worker）、`TASKS.md`（brain 拆，
  调度器勾选）、`PROGRESS.md`（调度器/执行者追加）。

## §2 协作档（五种）

| 档位 | 名字 | 谁做 | 谁验 | 成本 | 用在 |
|---|---|---|---|---|---|
| A | **单AI**（默认） | 一个 worker | 验收命令（确定性） | 1x | 绝大多数机械任务：加个字段、改文案、补测试、写文档 |
| B | **双AI评审** | worker A | worker B（另一条 API 独立复审，首行 `PASS` / `FAIL: 原因`） | 2x | 质量主观或易出幻觉：UI/文案/提示词/命名/对外结论 |
| C | **双AI隔离（沙箱）** | worker A 与 worker B **各做一版**，各在自己的 git worktree | brain 比对两版（diff + 验收输出）择优合并 | 3x+ | 有多个合理解法、需要比较、改动不可逆、风险高 |
| D | **自己做** | brain 本人 | 验收命令 | 0（但最贵的是 brain 自己的 token） | 任务太小不值派工、或只有 brain 手里有上下文 |
| E | **只计划** | 无人执行 | — | ~0 | 用户还没确认方案，或想先看派工预览 |

> 档位不是代码分支，而是**同一套调度器的不同参数组合**：
> A = `--api <某条>`；B = `--api A` + 任务块 `评审：B`；C = 两次 `--api` + 两个 worktree；
> D = 不调调度器；E = `--plan`。所以档位随时可改，**不存在锁死的底层逻辑**。

## §3 自动档（auto）的决策顺序

进入 `/harness_auto` 或用户没说档位时，按顺序判断，**命中即停**：

1. 用户点名了档位 / 命令自带档位 → **照办**，不再判断。
2. 任务块里已经写了 `评审：` 或 `隔离：on` → **照任务字段执行**（任务级声明优先于默认策略）。
3. 机械、客观、单文件、验收命令能一票判定（`findstr` / `py_compile` / 单测） → **A 单AI**。
4. 交付物质量主观（文案/UI/提示词/命名/对外结论），或错一次的返工成本 > 2 倍派工成本 → **B 双AI评审**。
5. 需求有多种合理解法、或改动不可逆/影响面大、或用户明确说"给我两个方案" → **C 双AI隔离**。
6. 改动小于约 10 行、或需要只有 brain 才掌握的上下文（刚读过的代码、用户口头约束） → **D 自己做**。
7. 说不清验收标准、或用户方案未定 → **E 只计划**，先贴计划问用户。
8. 仍然不确定 → **A 单AI**（省钱、可回滚；失败再升级到 B）。

成本纪律：思考默认全开，同任务 token 可涨约一个量级；B 档 ≥ 2 倍、C 档 ≥ 3 倍。
**选 B/C 必须在回复里给出一句话理由**，并写进 PROGRESS 备注。

## §4 派工手册（怎么真正把活派出去）

变量：`<HARNESS>` = Harness AI 根目录绝对路径；`<PROJ>` = 项目绝对路径；
`<Txx>` = 任务 ID；`<API>` = `apis.json` 里的 id 或名称/别名。

项目定位：读 `config/projects.json`（`alias → path`，path 相对 `<HARNESS>`，也允许绝对路径）。

```bash
# 干跑/预览：只打印派工计划（模式、执行者、兜底链、评审者、隔离、验收），零成本
python "<HARNESS>/scripts/run_worker.py" --plan --task T01 --project "<PROJ>"

# A 档：单 AI 执行（--api 省略时用 apis.json 的 default）
python "<HARNESS>/scripts/run_worker.py" --task T01 --project "<PROJ>" --adapter api --api doubao-lite

# B 档：先把 评审：<另一条 API> 写进任务块，再用 A 档命令执行（验收通过后自动交评审AI 复审）
#   评审 AI 判 FAIL 时，原因自动回灌给执行者重跑（最多 2 次）

# C 档：两个沙箱各做一版（brain 手工三步）
git -C "<PROJ>" worktree add -b harness/<Txx>_a_<时间戳> "<HARNESS>/worktrees/<项目名>/<Txx>_a" HEAD
git -C "<PROJ>" worktree add -b harness/<Txx>_b_<时间戳> "<HARNESS>/worktrees/<项目名>/<Txx>_b" HEAD
# 分别在两个沙箱里用不同 --api 跑同一任务；然后 brain diff 两版交付物 + 对验收输出，择优合并：
#   git merge --no-ff harness/<Txx>_a_<时间戳>（或 _b_），落选分支保留待查，最后清理 worktree

# 批量：逐条串行，**遇失败即停**（不做"一次吞多个任务"）
#   对 TASKS.md 里每一条 `- [ ] Txx` 重复上面的执行命令，直到失败或跑完

# 兜底与诊断
python "<HARNESS>/scripts/run_worker.py" --list-apis                      # 看所有 worker 与兜底链
python "<HARNESS>/scripts/run_worker.py" --rollback T01 --project "<PROJ>"  # 回滚该任务最新快照
```

环境：Windows + PowerShell，建议先 `chcp 65001`（UTF-8）；`验收` 命令由 cmd.exe 执行，
必须能在 cmd 下直接跑通（`findstr` / `if exist ... (exit 0) else (exit 1)` / `python -c "..."`）。

写 TASKS.md 的硬要求：任务行 `- [ ] T01 - 标题`（ID 紧跟复选框、不加粗）；必填 `验收：`（不包反引号）；
`--adapter api` 派工时**必填 `交付物：<路径>`**（API 只回文本、不写文件，适配器按该路径落盘；缺了直接报错）；
其余可选：`执行器：` / `评审：` / `隔离：on` / `目标文件：` / `步骤：`。

## §5 斜杠命令表

命令即"档位 + 作用范围"的快捷键。左为全名，右为简写（两者等价）。

| 命令 | 简写 | 档位 | 语义 |
|---|---|---|---|
| `/harness_auto` | `/hs_auto` | auto | 单条任务进自动档：按 §3 决策树选档，先给计划再执行 |
| `/harness_solo` | `/hs_solo` | A | 强制单AI（忽略任务块的 `评审：`，但要说明为什么忽略） |
| `/harness_review` | `/hs_rev` | B | 一个AI做、另一个AI验：补 `评审：<B>` 后派工 |
| `/harness_isolate` | `/hs_iso` | C | 两个AI分别做：双 sandbox 各出一版，brain 比对择优合并 |
| `/harness_self` | `/hs_self` | D | brain 自己做（仍受验收门禁约束，仍要写 PROGRESS） |
| `/harness_api1` | `/hs_1` | A | 指定用 `api1` 这条 worker 跑（默认档，不启用评审） |
| `/harness_api2` | `/hs_2` | A | 指定用 `api2` 这条 worker 跑 |
| `/harness_all` | `/hs_all` | auto×N | 批量：项目全部待办逐条 auto，失败即停 |
| `/harness_plan` | `/hs_plan` | E | 只出派工计划，不执行、不花钱 |
| `/harness_status` | `/hs_st` | — | 盘点：各项目待办数、最近运行、token 花销 |
| `/harness_exit` | `/hs_exit` | — | **退出模式**：停止派工、恢复普通模式、交代未完成项、提示用户把输入框左下角的模式芯片切回普通模式 |

扩展规则：新增 worker 就加一条 `/harness_apiN`（N 与 `apis.json` 的 id 对齐），简写 `/hs_N`；
新增档位就加一行本表 + 在 PORTING.md 补一条壳层说明。**表是唯一事实源**，各 agent 的命令壳只做转发。

不属本模式的运维命令：`/harness_apim`（起 API 管理台，与本模式无关，历史入口）。

## §6 每次派工后必须回报的六件事

1. 档位与理由（例：`A 单AI——机械改动，验收可一票判定`）
2. 项目别名 / 任务 ID / 执行者（+ 评审者，若有）
3. 验收命令原文与结果（通过/失败 + 关键输出行）
4. 改动文件清单（来自审计 JSON 或 `git status`）
5. token 花销（来自 `runs/<项目目录名>/<任务>_<时间>.json` 的 `usage`——**只存末次尝试**；重试过就从终端输出把每次的 `total_tokens` 累加，别只报末次）
6. 下一步建议：合并 / 打回 / 升级档位 / 补 SPEC

## §7 硬护栏（不可协商）

1. **验收门禁**：`验收` 命令未通过，任何人不得把任务勾成 `[x]`。
2. **角色分离**：B 档的执行者与评审者必须是两条不同 API；brain 不得替 worker 改交付物（D 档除外）。
3. **一次一任务**：派工永远是单任务单验收；批量=逐条串行，失败即停。
4. **先计划后执行**：任何派工前先跑一次 `--plan` 并把计划贴给用户；用户说"别废话直接跑"可跳过。
5. **失败两次即停**：worker 连续 2 次验收不过就停手，回到 brain：改 SPEC/TASKS、降档、或转 D 档。
6. **密钥不进任务文件**：Key 只放 `.env` 或 `apis.json`，绝不写进 TASKS/PROGRESS/提示词。
7. **不静默烧钱**：进入 B/C 档、或估算 token 明显上涨（如 >5 万），先告知用户再跑。

## §8 怎么改、怎么替换（防锁死）

**可以自由改**：§3 的阈值与顺序、§5 的命令集合、§6 的汇报格式、各档的成本提示。

**改完要同步**（否则文档互相打架）：`Harness AI/README.md` 的「协作入口」一节、
`Harness AI/rules/harness.mdc` 的同名小节、`PORTING.md` 的映射表。

**改完还要重新部署一次技能壳**（只改源文件不复制，Cursor 加载的还是旧壳——2026-12-17 踩过一次）：

```powershell
Copy-Item "<HARNESS>/modes/harness/shells/cursor/SKILL.md" "$env:USERPROFILE\.cursor\skills\harness\SKILL.md" -Force
```

然后 reload + 重新固定模式；命令壳在工作区 `.cursor/commands/` 内改完，reload 一次即可。

**不要做**：
- 不把某个模型名/版本写死成规则（模型会换，档位不会）；
- 不把 agent 专有工具名写进 §0–§7（会绑定到某个客户端）；
- 不把调度逻辑复制进本文件（逻辑只有一份，在 `scripts/run_worker.py`）；
- 不让本文件成为唯一入口：它是契约，壳层可随时重建（见 `PORTING.md`）。
