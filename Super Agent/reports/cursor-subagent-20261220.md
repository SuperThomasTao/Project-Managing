# Cursor 自定义 subagent「能新建、不能调用」排查结论

2026-12-20 · 本机 Cursor 3.33.38（D:\Cursor\cursor，update.mode=none）· Windows 11
协作方：DSH Desktop（DeepSeek-V4.1-Flash，16 分 11 秒 / 95 步 / 16.7M tok，独立查文档与论坛）

## 结论（按证据强度排序）

1. 桌面会话没绑定 Task 工具（主因，已证实）。在本工作区多个会话里，Agent 的工具清单里没有 Task/subagent 委派接口；2026-12-15 用项目内 haiku-smoke 做的实验，主代理原话：「当前会话暴露的可用工具中不存在原生 Subagent 委派接口」。这是 Cursor 的已知 bug，员工在论坛确认：即使注入了 subagent 上下文，Task 也没有绑定到 Agent。
2. 用户级 `~/.cursor/agents/` 不被运行时加载（次因，本机实测）。只放用户级 jack.md 时，CLI 的 Task 工具里没有 jack；同一文件放项目级 `.cursor/agents/` 后被识别，调用成功。UI 的「New subagent」恰好只写用户级目录。
3. UI 能显示不代表能调用。新建函数（3.33.38 前端 `vwk`）写 `~/.cursor/agents/<name>.md` 后只调一次 refresh；Customize 列表读的是 workspaceStorage 快照，所以文件不在也能残留旧条目。
4. 正文为空会被静默丢弃。Cursor 员工确认：frontmatter 合法但 `---` 后面没有正文的 subagent 文件，会被直接从 Task 的 subagent_type 枚举里丢掉，无日志无提示。
5. Auto 模式下工具面随模型变化。员工原话：GPT 系模型看到的是「Subagent」，其他模型看到的是「Task」；Auto 每轮换模型，名字和可用性跟着变。另有 BYOK 场景下 Task 参数被剥成 `{}` 的已知 bug。

## 本机实测

| 测试 | 结果 |
|---|---|
| 项目级 `.cursor/agents/jack.md` + Cursor CLI 调用 | 成功。Task 调用 `subagentType: {custom: {name: "jack"}}`，55 秒返回，模型 grok-4.7-medium |
| 仅用户级 `~/.cursor/agents/jack.md` + CLI 询问枚举 | 失败。主代理原话：「没有。subagent_type 是普通 string，schema 里没有 enum，jack 不在可选值里。」 |
| 桌面会话直接调用 subagent（12-15 与今天） | 失败。会话工具清单里没有 Task |

CLI 复现命令：

```
agent -p --force --trust --workspace "d:\My File\Cursor Project\Project Managing" \
  --output-format stream-json "用 jack 这个 subagent 评审：..."
```

## 现在能用的做法

1. Jack 已留在本仓库：`.cursor/agents/jack.md`（项目级，已验证可调用）。
2. 桌面端想用原生委派：换一个具体模型（不要 Auto）新开会话再试；仍不行的就是上面第 1 条 bug，等版本修复。
3. 升级 Cursor：3.33.38 是冻结版本（settings 里 update.mode=none），论坛 12-17 已经出现 3.34.14 / 3.35.4，subagent 相关修复在持续发。
4. 要跨项目用 Jack：把 `jack.md` 复制到目标项目的 `.cursor/agents/`，不要放 `~/.cursor/agents/`（本机运行时不读）。
5. 新建 subagent 后自检：文件正文非空、`name` 小写连字符、需要固定模型就写 `model:`，否则用 `inherit`。

## 证据

- 论坛 149987 / 149771：Task 工具不可用；员工回复「Task tool isn't bound to the agent」
- 论坛 166135：「no prompt body」的文件被 silently dropped from the Task subagent_type enum
- 论坛 176252：员工 Colin，GPT 看到 Subagent、其他模型看到 Task，Auto 每轮换模型
- 论坛 180885：Cloud Agent 自定义 subagent 仅首轮可 spawn
- 论坛 176230：Task 参数被剥成 `{}`（BYOK）
- 文档：docs.grok.com/build/agents-window/subagents.md（原 cursor.com/docs/subagents，2026-12-09 更新）
