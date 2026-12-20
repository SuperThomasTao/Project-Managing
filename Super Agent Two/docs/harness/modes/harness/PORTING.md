<!--
=====================================================================
给 AI 的说明（换 agent / 迁移 / 重建经手人必读）
=====================================================================
这个目录把「harness 模式」拆成三层，目的是：**换 agent 只换壳，不重写规则，也不动调度代码。**

  契约层  modes/harness/MODE.md          纯 Markdown，agent 无关，唯一事实源（规则 + 档位 + 命令表）
  壳层    <各 agent 自己的位置>           把 MODE.md 注册成"模式"和"斜杠命令"，只做转发
  执行层  scripts/run_worker.py          唯一调度实现（--task/--plan/--api/--rollback），跨 agent 通用

迁移时请遵守：只重建壳层，不改契约层；壳层里不要复制规则正文，只写"去读 MODE.md"。
如果你的 agent 不支持"模式"，就用一条常驻规则（rules / AGENTS.md / CLAUDE.md）替代模式，
用"命令"或"提示词片段"替代斜杠命令——语义完全等价。
=====================================================================
-->

# PORTING — 把 harness 模式装到任意 agent

## 1. 三层的边界

| 层 | 文件 | 能不能改 | 换 agent 时要做什么 |
|---|---|---|---|
| 契约 | `modes/harness/MODE.md` | 可以改规则，但它是唯一事实源 | **不用改** |
| 壳 | Cursor：模式壳 `~/.cursor/skills/harness/SKILL.md`（源在 `Harness AI/modes/harness/shells/cursor/`）+ 命令壳 `.cursor/commands/harness_*.md`（工作区级）<br>其他 agent 见 §3 | 可以随时重建 | **全部重建**（薄转发） |
| 执行 | `scripts/run_worker.py`、`config/apis.json`、`config/projects.json`、`docs/harness/*` | 正常演进 | 不用改（只要还有 python） |

壳层的唯一职责：① 让 agent 知道"现在处于 harness 模式"；② 把 `/命令` 翻译成
"按 MODE.md 的某条档位执行"。**壳里不写规则细节**，否则换壳就会漂移。

## 2. 当前壳：Cursor

| 能力 | Cursor 的落法 | 位置 |
|---|---|---|
| 模式 | Agent Skill + 固定为模式（`/` 找 skill → `Alt+Enter`，或菜单 **Use as Mode**） | 源：`Harness AI/modes/harness/shells/cursor/SKILL.md`；部署：`~/.cursor/skills/harness/SKILL.md`（Cursor，实测生效）；Claude Code `~/.claude/skills/harness/`；Codex `~/.codex/skills/harness/` |
| 斜杠命令 | 一个命令一个 Markdown 文件，文件名即命令名 | `.cursor/commands/harness_*.md`（工作区内） |
| 常驻约束 | Rules | `Harness AI/rules/harness.mdc`（各项目入口 `@` 引用它） |

> **实测结论（2026-12-17）**：Cursor 的命令只索引**工作区内**的 `.cursor/commands/`；
> `~/.cursor/` 下的同名目录不参与扫描（最初只放全局目录时，`/` 菜单里什么都看不到）。
> 命令目录随仓库进版本库，换工作区时带过去即可；技能（模式）走用户级 `~/.cursor/skills/`，见 §2.1。

### 2.1 跨工作区怎么用（谁能"到处都有"，谁不能）

| 想要 | 放哪 | 生效方式 |
|---|---|---|
| **模式在任何工作区都能用** | 用户级技能目录 `~/.cursor/skills/harness/SKILL.md`（**实测生效**：Cursor 从用户级 skills 加载；Claude Code 用 `~/.claude/skills/`，Codex 用 `~/.codex/skills/`） | 装完 reload 一次，`/` 里就有 harness skill；固定为模式后每个工作区都生效 |
| **斜杠命令在任何工作区都能用** | 每个工作区的 `.cursor/commands/`（命令没有可靠的用户级目录） | 新工作区执行一行：`Copy-Item "<本仓库>/.cursor/commands" "<新工作区>/.cursor/" -Recurse -Force`，再 reload |
| **连命令都不想复制** | 触发语 + 绝对路径读契约 | 任何 agent 里说"用 harness 模式，按 solo 档做 T01"，AI 读 `MODE.md §5` 自行映射命令词表，完全不依赖索引 |

> 目录约定的观察结果（Cursor 本体代码里可见）：**技能**认 `.cursor/skills`、`.agents/skills`、`.claude/skills`、`.codex/skills`、`.grok/skills`（用户级与工作区级都算）；**命令**只认 `.cursor/commands`（工作区级）。
> 所以：**模式走全局、命令走工作区、语义走 Markdown** —— 三者解耦，任何一层失效都不会让工作停摆。

**改完规则必做一次同步**（否则 Cursor 加载的还是旧壳，2026-12-17 已踩过一次）：

```powershell
Copy-Item "D:\My File\Cursor Project\Project Managing\Harness AI\modes\harness\shells\cursor\SKILL.md" `
          "$env:USERPROFILE\.cursor\skills\harness\SKILL.md" -Force
```

然后 `Reload Window`，重新固定 harness 模式。命令壳在工作区内改完后同样要 reload 一次，`/` 菜单才会刷新。

命令壳清单（全名 + 简写，各一个文件）：

```
harness_auto.md / hs_auto.md        harness_solo.md / hs_solo.md
harness_review.md / hs_rev.md       harness_isolate.md / hs_iso.md
harness_self.md / hs_self.md        harness_all.md / hs_all.md
harness_plan.md / hs_plan.md        harness_status.md / hs_st.md
harness_api1.md / hs_1.md           harness_api2.md / hs_2.md
harness_exit.md / hs_exit.md
```

`harness_exit` 是唯一"不派工"的命令：只做语义退出（停止派工 + 收尾交代 + 提示用户把输入框左下角的模式芯片切回普通模式），不删任何文件。

新增 worker 就复制 `harness_api1.md` 改成 `harness_apiN.md`（N 对齐 `apis.json` 的 id），
再加一个简写 `hs_N.md`。`MODE.md §5` 的表要同步加一行。

## 3. 换到别的 agent：映射表

| 想迁移到 | 模式怎么做 | 斜杠命令怎么做 | 常驻约束怎么做 |
|---|---|---|---|
| **Claude Code** | `.claude/skills/harness/SKILL.md`（或全局 `~/.claude/skills/`），内容同 Cursor 版，去掉 Cursor 的 `icon`/`color` 字段 | 一个命令一个文件：`.claude/commands/harness_auto.md`（文件名即 `/harness_auto`），正文写"去读 MODE.md §5 的对应行并执行" | `CLAUDE.md` 或 `.claude/rules`，用一行 `@` 引用 `Harness AI/rules/harness.mdc` |
| **Codex** | 无独立"模式"概念：把 MODE.md 的 §0–§7 作为一段常驻说明写进 `AGENTS.md`（或 `~/.codex/AGENTS.md`），并声明"本节优先级高于一般指令" | 用提示词片段 / `~/.codex/prompts/harness_auto.md`（若你的版本支持）或直接让用户敲 `/harness_auto` 后由 AGENTS.md 解释该词 | 写进 `AGENTS.md` |
| **通用（任意能读文件的 agent）** | 项目根 `AGENTS.md` 加一节「harness 模式」：进入时读 `modes/harness/MODE.md` 并遵守 | 让用户用自然语言触发："用 harness 的 review 档做 T01"；模式文档 §5 的表就是命令词表 | `AGENTS.md` |

关键点：**任何 agent 只要会"读文件 + 跑命令"，harness 模式就能工作**，因为
所有语义都在 Markdown 里，所有执行都在 `run_worker.py` 里，没有任何一处依赖某个客户端的私有 API。

## 4. 迁移检查清单

1. 契约层能读到：目标 agent 能找到 `Harness AI/modes/harness/MODE.md`（用绝对路径最省事）。
2. 模式壳装好：用户级技能目录里有一份（Cursor 用 `~/.cursor/skills/harness/`），因此**换工作区也不用重装**；进入模式后第一句应承认"我是 brain，默认不自己写交付物"。
3. 命令壳装好：当前工作区 `.cursor/commands/` 里能敲 `/harness_plan` 拿到派工计划（零成本验证，不烧 token）；没有就按 §2.1 一行复制。
4. 执行层能跑：`python "<HARNESS>/scripts/run_worker.py" --list-apis` 有输出。
5. 注册表能用：`config/projects.json` 里的别名能解析到真实项目路径。
6. 常驻约束装好：新开对话不切模式时，至少还受 `rules/harness.mdc`（或 `AGENTS.md`）约束。
7. 断索引演练：假装没有任何命令壳，只说"用 harness 模式、solo 档、做 T01"，AI 仍应按 MODE.md §5 正确执行——这条过不了，说明你的方案还依赖客户端。

## 5. 反模式（会让迁移变痛）

- 把档位规则抄进命令壳文件 → 换壳后两份规则打架。
- 把 Cursor 专有工具名（Read/Shell/Write、`Alt+Enter`）写进 MODE.md → 别的 agent 读到会误解。
- 把模型名写死进规则 → 换模型就要改文档。
- 为某个档位新增专用脚本 → 档位变成代码分支，"改档"就得改代码；档位应始终是参数组合。
- 用 `harness.cmd` 这类单客户端入口承载语义（2026-12-17 已因此回滚一次）→ 语义必须留在 Markdown。
