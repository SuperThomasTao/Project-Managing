# Harness AI — 跨项目全局 AI 协作框架

> 阶段一：骨架搭建（Stage 1 Scaffold）。本目录是全局 Harness 的**唯一事实来源**。任何 Cursor 项目接入只需把模板复制进项目的 `docs/harness/`，并加一条 `.cursor/rules/harness.mdc` 引用即可；无需在每个项目重复写规则。

## 设计定调（不得违背）

0. **术语（统一使用，勿再混用旧称）**：中文「思考AI」「执行AI」，英文 **brain** / **worker**。思考AI（brain）= 负责需求拆解、写 SPEC/TASKS、审查验收的模型；执行AI（worker）= 被派工、实际干活产出的模型（Mock / API / CLI 适配器背后的一切执行者）。
1. **跨项目优先**：所有规则、脚本、模板都写在这里（`Harness AI/`），不绑定任何单一项目业务代码。
2. **文件即外置记忆**：思考AI 与执行器通过 `SPEC.md` / `TASKS.md` / `PROGRESS.md` 交接，不依赖聊天上下文，切模型或开新对话不丢状态。
3. **思考AI 只做设计与拆解**：SPEC 是图纸、TASKS 是派工单，由思考AI（如 Gemini / Opus）编写；执行器（WorkBuddy / Mock）只读 SPEC、只改 TASKS 勾选状态、只写 PROGRESS。
4. **硬验证门禁**：每条 TASKS 任务必须声明 `验收` 命令；未通过验收前禁止将任务标记 `[x]`。
5. **可插拔执行器**：当前用 `Mock` 跑通闭环；拿到 WorkBuddy 的 API 或 CLI 后，只需在 `scripts/run_worker.py` 补全对应适配器，填入 `config/.env` 凭证，切换 `--adapter api|cli` 即可上线，流程零变更。
6. **失败可回滚**：执行器改动文件前自动做快照（`Harness AI/snapshots/`），出问题可 `--rollback` 还原。

## 文件树（阶段一）

```
Harness AI/
├── README.md             # 本说明：定调、阶段、接入步骤
├── .gitignore            # 全局忽略（.env、snapshots、缓存等）
├── config/
│   ├── .env.example      # 执行器后端配置模板（不放真实 Key）
│   ├── apis.json         # 多 API 注册表（本机私有）：命名/别名/模型/Key/兜底链
│   ├── projects.json     # 项目注册表：短别名 → 项目路径（模式与斜杠命令用）
│   └── mcp.json          # MCP 工具服务器登记（本机私有）
├── API Management/       # 可视化 API 管理台（浏览器界面，start.bat 一键启动）
├── LESSONS.md            # 全局教训库（自动注入给执行 AI）
├── modes/
│   └── harness/          # 协作模式契约层（agent 无关）：MODE.md + PORTING.md
├── skills/               # 全局技能包目录（*.md，见 skills/README.md）
├── rules/
│   └── harness.mdc       # Cursor 规则全文（源文件，全局与项目入口均引用此文件）
├── scripts/
│   ├── run_worker.py     # 可插拔调度器：Mock / HttpApi / Cli 三种适配器
│   ├── draft_tasks.py    # 思考AI 辅轨：API 起草 TASKS 草稿（只出草稿）
│   ├── mcp_client.py     # 极简 MCP（stdio JSON-RPC）客户端，零依赖
│   └── verify.ps1        # 统一校验入口（Windows PowerShell）
├── snapshots/            # 执行器文件快照回滚区（Git 不可用时的兜底）
├── state/                # 项目状态模板（每个项目复用）
│   ├── SPEC.template.md
│   ├── TASKS.template.md
│   └── PROGRESS.template.md
└── runs/                 # Mock/执行器运行记录审计日志
```

接入新项目（在任意 Cursor 项目中）：
1. 把 `state/*.template.md` 复制为 `<项目>/docs/harness/SPEC.md|TASKS.md|PROGRESS.md`。
2. 在 `<项目>/.cursor/rules/harness.mdc` 写入一条引用：`@<绝对路径>/Harness AI/rules/harness.mdc`。
3. 把 `config/.env.example` 复制为 `<项目>/.env`，按需填写 WorkBuddy 凭证。
4.（可选）在 `<项目>/docs/harness/skills/` 放项目级技能包、在项目根放 `AGENTS.md` 规则文件、在 `docs/harness/LESSONS.md` 记项目教训——均会被自动或按字段注入给执行 AI。

## 多 API 注册表（思考AI brain + 多个执行AI worker）

`config/apis.json` 登记全部「执行AI（worker）」API，每条包含：

- `id`：稳定机器键（`api1`、`api2`…，创建后不动）；
- `name`：默认名称，可随时重命名；旧名放进 `aliases` 后旧任务引用不失效；
- `base_url` / `model`：OpenAI 兼容端点、模型名；
- `api_key` 或 `api_key_env`（二选一）：Key 直接写在条目里，或填环境变量名（Key 放 `.env`）；两者都有时 `api_key` 优先；
- `fallback`：调用失败时的兜底 API 名（沿链自动降级，实现无感替换）；
- `enabled`：一键禁用；
- 可选输出约束：`temperature`、`max_tokens`、`stop`（数组，最多 4 个）、`response_format`（`json`/`text`）。
- `thinking`：`enabled`（**默认，思考全开**，2026-12-17 决策）/ `disabled`（省钱；同题实测输出 token 可差一个量级）/ `auto`（部分模型不支持，doubao-turbo 实测报 HTTP 400）。

派工派给哪个执行AI（worker）：`--api <名称>` ＞ 任务块字段 `执行器：<名称>` ＞ `default`。任何名称找不到时自动回落到默认 API。查看清单：`python run_worker.py --list-apis`；只看派工计划（不执行）：`python run_worker.py --plan [--task T01] [--project <项目>]`（打印模式/执行者/兜底链/评审者/隔离/验收）。

常见操作：
- **加一个执行AI（worker）**：在 `apis.json` 末尾追加条目（新 `id`），填好 `api_key` 即可，代码零改动。
- **重命名**：改 `name`，把旧 `name` 追加进 `aliases`。
- **无感替换**：换厂家只改 `base_url`/`model`/`api_key` 三个字段；或让旧条目 `enabled=false` 并把 `fallback` 指向新条目。
- **不想手改 JSON**：用 `API Management/` 可视化界面（见下节）。

## API Management（可视化 API 管理台）

`API Management/` 是一个本机小网页面板（Python 标准库后端 + 单文件前端，零依赖）：

- **启动**：双击 `API Management/start.bat`（或 `python server.py`），自动打开 `http://127.0.0.1:8765`；
- **能做什么**：查看全部 API 与 Key 状态徽章、添加 API、重命名（旧名自动进别名）、无感替换 Key（写 `.env` 变量或直接内联）、删除、设默认、启用/停用；
- **不碰业务任务**：所有操作只改 `config/apis.json` 和 `.env`，任务文件里引用的 API 名字一直有效（改名自动保别名）；
- 界面不回显任何 Key 值，只显示「已配置 / 缺失」；只监听本机回环地址。

## 项目注册表（`config/projects.json`，P2 保留项）

短别名 → 项目路径，供 Cursor Mode `harness` 与斜杠命令定位项目，避免每次写长路径：

| 别名 | 项目 |
|---|---|
| `stage1` | `lab/stage1-sample` |
| `stage2` | `lab/stage2-api` |
| `stage3` | `lab/stage3-review` |
| `stage4` | `lab/stage4-skills` |
| `apim` | `API Management` |

- `path` 相对 `Harness AI/`；也接受绝对路径（项目不在本目录树内时）。
- 别名唯一、不区分大小写；找不到时按前缀/项目名模糊匹配，命中多个要求写全。
- 新增项目：手工追加一条条目即可（无需改代码）。
- **单条 / 批量双粒度**（P2 决策）：派工永远是"一条任务一次校验"，批量只是逐条串行 + 遇失败即停，不做"一次吞多个任务"。

> 2026-12-17 回滚记录：曾实现命令行入口 `harness.cmd` + `scripts/harness.py`（菜单/子命令/摘要），用户判定不要该调用层，已删除。协作入口改由 **Cursor Mode `harness` + 斜杠命令** 承载，见下节。

## 协作入口：Cursor Mode `harness` + 斜杠命令（P2）

进入 `harness` 模式后，Cursor 里选中的模型只做 **brain（思考AI/调度者）**：它按规则派工给背后的 worker，而不是自己动手写交付物。

- **模式定义（可移植，agent 无关）**：`modes/harness/MODE.md` + `modes/harness/PORTING.md`
- **Cursor 适配层（薄壳，只做组装）**：模式壳源文件在 `modes/harness/shells/cursor/SKILL.md`，部署到用户级 `~/.cursor/skills/harness/SKILL.md`（**跨工作区生效**）；命令壳在各工作区 `.cursor/commands/harness_*.md`（Cursor 只索引工作区内的命令目录，新工作区一行复制即可）
- **斜杠命令**：`/harness_auto`（`/hs_auto`，自动选协作档，优先单AI）、`/harness_api1`（`/hs_1`）、`/harness_api2`（`/hs_2`）、`/harness_review`（`/hs_rev`，一个做一个验）、`/harness_isolate`（`/hs_iso`，两个AI隔离沙箱各做一版）、`/harness_solo`（`/hs_solo`）、`/harness_self`（`/hs_self`，brain 自己做）、`/harness_plan`（`/hs_plan`）、`/harness_all`（`/hs_all`，批量）、`/harness_status`（`/hs_st`）、`/harness_exit`（`/hs_exit`，退出模式）
- **底线不变**：worker 仍然只经 `scripts/run_worker.py` 派工，`验收：` 门禁、`评审：`、`隔离：` 三个既有字段就是协作档的开关，不新增协议。

## 执行 AI 增强交接（任务字段一览）

TASKS.md 的任务块里可用以下可选字段，api / cli 两个适配器都会生效（mock 会打印预览）：

| 字段 | 作用 | 例子 |
|---|---|---|
| `正例：` | 给执行 AI 的范本（项目内文件路径，或直接写文字；多个用 `、` 分隔） | `正例：examples/good.md、直接写一句示例` |
| `反例：` | 禁止照抄的坏样例（写法同上） | `反例：examples/bad.md` |
| `技能：` | 注入技能包全文。查找：`<项目>/docs/harness/skills/<名>.md` → `Harness AI/skills/<名>.md` | `技能：周报写作` |
| `停止词：` | API stop 停止词（逗号分隔，与 apis.json 的 stop 合并，最多 4 个） | `停止词：END,###` |
| `输出格式：` | `json` 或 `text`；json 会同时启用 response_format 并在提示词里加硬约束 | `输出格式：json` |
| `工具：` | 挂载 MCP 工具（见下节）：`on` 或服务器名（多个用 `、` 分隔） | `工具：on` |
| `执行器：` | 指定这条任务用哪条 API | `执行器：doubao-turbo` |
| `评审：` | 双模型自评审：验收通过后交给该 API 复审（首行 `PASS` 或 `FAIL: 原因`）；FAIL 的原因回灌执行AI 重跑。不写则不启用评审 | `评审：doubao-turbo` |
| `隔离：` | `on` 时在独立分支 `harness/<任务>_<时间戳>` + worktree（`Harness AI/worktrees/<项目>/`，已 gitignore）里落盘与验收；通过后**自动合并**回原分支并清理现场（merge commit 写入审计）；未通过保留分支待查 | `隔离：on` |

另有四个**自动注入**（无需任务字段）：
- 项目根目录的 `AGENTS.md`（若存在，全文节选注入）；
- 全局教训库 `Harness AI/LESSONS.md` 与项目教训库 `<项目>/docs/harness/LESSONS.md`（HTML 注释不注入，正文前 1200 字）；
- **验收失败回灌**：第 1 次验收不过时，验收命令的退出码与输出尾部会自动附给第 2 次尝试（api/cli 均支持）。

## 思考AI 双轨：API 起草 TASKS 草稿（P1-4）

思考AI 的来源有两条：Cursor 对话（主轨）+ API 直调（辅轨）。`scripts/draft_tasks.py` 让 API 模型按 Harness 任务块格式**起草**任务清单：

- `python scripts/draft_tasks.py --req 需求.md --project <项目>` 或 `--text "需求描述"`：调用起草 API（默认 `doubao-turbo`，可 `--api` 换），读取项目 SPEC 作上下文，产出 `<项目>/docs/harness/TASKS.draft.md`；
- **只出草稿，不动 TASKS.md**：草稿带 HTML 注释头标注来源与时间，确认后由思考AI/人工手工并入；
- 生成后自动格式自检（任务行可解析 / 必须含 `验收：` / 有无产物声明），不自检过不了；
- `--check <草稿文件>`：只校验已有草稿，不调 API、零成本。

## MCP 工具（Model Context Protocol）

`config/mcp.json` 登记外部工具服务器（stdio 方式，零依赖客户端在 `scripts/mcp_client.py`）：

- 配置示例见文件内 `notes`；`enabled: false` 不启动；`command`/`args`/`env` 按需填，`cwd` 固定为任务项目根目录；
- 任务块写 `工具：on`（全部已启用服务器）或 `工具：filesystem、其他名`（指定服务器）才会挂载；
- api 适配器会把 MCP 工具转成 OpenAI function calling 交给模型循环调用（最多 8 轮），工具返回内容作为 tool 消息回给模型，最终由模型给出 `交付物` 全文；
- 不需要工具的任务不受影响（默认不启动任何 MCP 进程）。

## 阶段划分

- 阶段一（已完成，Mock 干跑闭环）：骨架搭建 + T01 Mock 干跑闭环（目录、模板、规则、调度器、校验入口、环境模板）。
- 阶段一·真实联调（2026-12-15 完成）：安装并登录 Cursor CLI（`agent` v2026.12.10），`CliAdapter` 接入调度器（node 直调避免 cmd 解析问题；`--force --trust` 无人值守；JSON 回执含 `usage` Token 用量并写入 `runs/*.json`）；在 `lab/stage1-sample/` 隔离样例中跑通「CLI 真实写文件 → 独立验收 → 自动勾选 → PROGRESS/审计落盘 → 快照回滚」全链路，并演示了失败任务两次重试后暂停。实测结论：免费账号仅可用 `auto`（固定设置）；Haiku 级便宜模型（`claude-haiku-5-5-low` 等）需 Pro 订阅，已在 `.env` 中把 `HARNESS_CLI_MODEL` 留为可配置。
- 阶段一·API 真实联调（2026-12-16 打通，2026-12-17 全链路验收）：真实验证了「火山方舟按量付费 API + PowerShell 直连」通路（`https://ark.cn-beijing.volces.com/api/v3/chat/completions`，OpenAI 兼容）。主力模型 `doubao-seed-2-1-lite-260915`（备选 `doubao-seed-2-2-turbo-261215`），请求体加 `"thinking": {"type": "disabled"}` 为默认省钱配方（同任务 token 2,426 → 107）。已完成「思考AI（brain）只写指令 → 脚本传输 → 豆包（worker）独立产出并落盘」实证；`lab/stage2-api/` 已配 Key 实测通过（T01 验收 `HARNESS-API-VERIFY-OK`，审计记录见 `runs/stage2-api/`）。**结论：豆包的官方 API 是权限、成本、可控性三方面都满足的“执行AI（worker）”，且不依赖 Cursor 权限与 Vibe 进程。** `HttpApiAdapter` 已补全（写回包到任务声明的「交付物」）。
- P1 启动（2026-12-17）：**双模型自评审**落地——任务字段 `评审：<API名>`（不设全局默认，任务里写才启用），验收通过后再交独立评审AI 复审（首行 `PASS` / `FAIL: 原因`），FAIL 原因回灌执行AI 重跑；`--plan` 打印派工计划（单模型/双模型/指定模型、执行者、兜底链、评审者、隔离、验收）；`.env` 默认通道切到 `api`。实测 `lab/stage3-review` T01：lite 生成（635 tokens）→ 验收 → turbo 评审 PASS（901 tokens，thinking=enabled），审计 `runs/stage3-review/T01_20261217_111039.json`。发现并修复：turbo 模型不支持 `thinking:"auto"`（HTTP 400），`apis.json` 改 `enabled`。
- P1 决策（2026-12-17）：**思考默认全开**（`thinking: enabled`）——`apis.json` 两条目、调度器/管理台缺省值、`.env.example` 均已改为 `enabled`；仅在需要省钱的临时任务里显式改 `disabled`。
- P1-2/P1-4/P1-7（2026-12-17）：**worktree 隔离**（`隔离：on`，独立分支 + worktree，通过后自动合并）、**API 起草 TASKS 草稿**（`scripts/draft_tasks.py`，默认 doubao-turbo，只出草稿不改 TASKS.md）、git 安装（2.56.1）。
- **P1 收官（2026-12-17）**，新路线：**P2 手动调用指令** → **P2.A 技能库补全**（anthropics skills 补依赖/验证 Cursor 读取/自建业务技能）→ **P3 真实 MCP + 豆包 function calling、技能/教训库实战、diff 审阅视图、并行执行AI、多项目演练** → **P4 编排审计**（PROGRESS/runs 补模式/执行者/评审者/隔离/次数/耗时）→ **P5 管理台升级·中控塔**（任务列 + worktree + 日志 + diff 审批 + 成本统计；参考 Vibe Kanban / Langfuse / Kiro）。预算帽已剔除。
- P2（2026-12-17）：**手动调用指令 → 改为 Cursor Mode `harness` + 斜杠命令**。保留两项决策：项目注册表 `config/projects.json`（别名→路径）、单条/批量双粒度；曾实现的命令行入口 `harness.cmd` + `scripts/harness.py` 已按用户要求回滚删除。模式定义放 `modes/harness/`（agent 无关）；Cursor 侧薄壳：模式壳源在 `modes/harness/shells/cursor/SKILL.md`，部署到用户级 `~/.cursor/skills/harness/SKILL.md`（跨工作区）；命令壳在各工作区 `.cursor/commands/harness_*.md`。
- P1-2 worktree 隔离（2026-12-17，Git 由用户安装 2.56.1）：任务字段 `隔离：on` 时自动建分支 `harness/<任务>_<时间戳>` + worktree（`Harness AI/worktrees/<项目>/`，已 gitignore），落盘/验收全在隔离区，通过后**自动合并**回原分支（merge commit 入审计）并清理现场；未通过保留分支待查；无 git 时报错提示。实测 `lab/stage3-review` T02：lite 生成 935 tokens → 隔离区验收 → 自动合并 `465f85b`，审计 `runs/stage3-review/T02_20261217_183248.json`。
- 阶段二：接入外部低成本执行器（豆包/方舟 API）——补全 `HttpApiAdapter`，用真实任务替换 Mock 干跑。
- 阶段三：多项目接入演练（在第二、第三个项目上复制模板与入口规则，确认跨项目复用无摩擦）。
- 阶段四：可选，把 `scripts/run_worker.py` 封装为 `.cursor/mcp.json` 工具，让思考AI 在对话里直接派活。

- P2 版本落地清单（2026-12-18）：把「手动调用指令」真正落地为 Mode + 斜杠命令，并连带 P2.A 技能库收尾、worktree 隔离代码合并进调度器；逐条需求与证据见 `MD/01-需求与决策/P2版本需求与落地清单_20261218.md`。
- P2.A 修正（2026-12-18）：`scripts/sync_skills.ps1` 已删除。原前提「Cursor 只从 `~/.cursor/skills` 读技能」被证伪——`~/.agents/skills` 可直接读取；镜像只会制造同名副本，导致 `/` 菜单出现重复项。`~/.cursor/skills` 已清空。

> 注：Git 2.56.1 已由用户安装（2026-12-17），worktree 隔离与自动合并可用；`Harness AI/snapshots/` 快照仍作为二次回滚兜底保留。