# /harness_auto — 单条任务进自动档（简写 `/hs_auto`）

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`
   （读不到时按 `Harness AI/modes/harness/shells/cursor/SKILL.md` §001 的查找顺序找；仍找不到就停手报告，别凭记忆编规则）。
2. **锁定一条任务**：用 `config/projects.json` 把项目别名解析成路径，读 `<项目>/docs/harness/TASKS.md`，
   取**一条**未完成任务（`- [ ] Txx`）。用户没指定任务就列出待办让用户选，**不要自己升级成批量**。
3. **选档**：按 MODE.md §3 决策树定档（默认优先单AI），用一行说明：档位 + 一句话理由 + 预估 token 量级。
4. **先出计划**：`python "<HARNESS>/scripts/run_worker.py" --plan --task <Txx> --project "<项目绝对路径>"`
   把计划原样贴出来（模式/执行者/兜底链/评审者/隔离/验收）。用户说了"直接跑"可跳过等待。
5. **执行**：按档位用 MODE.md §4 对应命令；要评审就先往任务块写 `评审：<另一条 API>`，要隔离就写 `隔离：on`。
6. **回报**：按 MODE.md §6 给六件事（档位/任务与执行者/验收输出/改动文件/token/下一步建议）。

<!-- 给其他 AI：本文件只是 Cursor 的命令壳，语义以 MODE.md §5 的命令表为准。
     换 agent 时按 Harness AI/modes/harness/PORTING.md 重建壳，不要把规则正文抄进来。 -->
