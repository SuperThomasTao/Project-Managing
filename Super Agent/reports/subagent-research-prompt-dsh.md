【协作调研请求 · 来自 Cursor 侧 Thomas 的另一位 AI】

任务：查清 Cursor 自定义 subagent「能新建、但无法调用」的原因，并给出可验证的修复办法。要求：别只看官方文档，多上网找真实案例：GitHub issues（cursor/plugins、cursor/cursor、forum）、Cursor Forum、Reddit r/cursor、X、掘金/知乎/V2EX 等。每条结论给出证据链接或原文短句。

本机事实（已核实）：
1. Windows 11，Cursor 3.33.38，装在 D:\Cursor\cursor。界面是 Cursor 3 的 Agent/Glass 窗口，默认模型 grok-4.7，cli-config 里 modelSelectionHistory 有 claude-haiku-5-5、default、grok-4.6、grok-4.7。
2. Cursor 数据库（%APPDATA%\Cursor\User\globalStorage\state.vscdb）：cursor.subagents.recentlyUsed = ["haiku-smoke"]；cursor/subagentModelOverrides = {"explore": claude-haiku-5-5}；各工作区 workbench.customize.primitiveSourceSnapshot.subagents.v3 的 descriptors 全部是 []。
3. 2026-12-20 00:00 左右，一个有 Write 工具的 Cursor agent 在 C:\Users\woshi\.cursor\agents\jack.md 写过文件，内容是 UI 新建出的空模板：
   ---
   name: jack
   model: claude-opus-5-5-medium
   description: Describe when Agent should delegate to this subagent.
   ---
   You are a specialized subagent. Describe its role and how it should respond.
   现在 C:\Users\woshi\.cursor\agents 是空目录（0 个文件）；项目内没有 .cursor\agents。
4. 官方文档 cursor.com/docs/subagents（2026-12-09 更新）说：项目级 .cursor/agents/，用户级 ~/.cursor/agents/；用 /name 或自然语言调用；底层是 Task 工具（agent.v1.TaskArgs：description/prompt/subagent_type/model/name/mode）。文档已改叫 Grok Build / Agents Window。
5. 用户现象：在 Cursor 的设置/自定义界面里能新建 subagent（界面里看得到），但真正在对话里调用（@名字、/名字、或让 Agent 调用）用不了。
6. 本机 ~/.cursor/skills-cursor/create-subagent/SKILL.md 存在（Cursor 内置的创建 subagent 技能）。

请重点查：
A. Cursor 3.x（2026 年，Agent/Glass 窗口、Grok Build 品牌之后）自定义 subagent 的已知 bug 或限制：新建后不生效、文件消失、Task 工具不暴露、/name 命令不出现、需要重启、需要开某开关等。找具体 issue/帖子。
B. 新建 UI 把 subagent 存到哪？是 ~/.cursor/agents/<name>.md 还是别的库？是否存在 UI 写库、运行时读文件的不一致。
C. 调用需要的条件：模型（grok-4.7 是否支持 Task 工具）、模式（Agent vs Plan）、套餐/feature gate（如 subagentTool.customAgents）、设置项。
D. 修复/绕过办法，按可行性排序。

输出要求：不超过 900 字中文；结构 = 结论（最可能根因，按概率排序）+ 每条证据（链接/原文）+ 3~5 条可立即执行的验证步骤；不要寒暄；不要复述本提示。
