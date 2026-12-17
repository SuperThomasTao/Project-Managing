# /hs_exit — `/harness_exit` 的简写

退出 harness 模式：等同于 `/harness_exit`，按下列顺序找到全名壳并完整执行其流程。

1. 本工作区：`.cursor/commands/harness_exit.md`
2. 绝对路径兜底：`D:/My File/Cursor Project/Project Managing/.cursor/commands/harness_exit.md`

两者都找不到也照样执行它的核心语义：停止派工、回到普通模式、交代未完成项、提示用户把输入框左下角的模式芯片切回普通模式。

<!-- 别名壳：与全名壳同源。换 agent / 换工作区时按 `Harness AI/modes/harness/PORTING.md` 一并重建，不要把规则正文抄进来。 -->
