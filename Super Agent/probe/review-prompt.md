你是独立评审。任务：评审 D:\My File\Cursor Project\Project Managing\Super Agent 下的两份文档（需求文档.md、Codex-CLI接入评估_20261218_0341.md），找出**缺口**。

背景：用户要用 CLI 驱动 Codex（火山方舟豆包后端）同时跑多条 AI 任务，要一个能看交付物、看对话、语音播报、带桌宠的看板，最终封装成 "Super Agent" 并可上云。已知限流墙：方舟按输入体积增长速度做突发保护（429 RequestBurstTooFast），另有账号级 TPM/RPM 配额。

只做三件事，不要复述文档内容：

1. 列出文档**没考虑到**的具体缺口（每条一句话，标明属于哪个域：容量/执行/可见性/封装云/工程）。
2. 列出文档里**判断可能有错**的地方（例如某个技术前提站不住）。
3. 给出 5 条以内最高优先级的优化建议。

约束：不要读 Harness AI 目录下的代码，只读上面两份 md。禁止使用 apply_patch，需要写文件时用 PowerShell（Set-Content -Encoding utf8）。

输出：把结果写到 Super Agent\probe\codex-review.md（纯 Markdown，不要代码块包裹全文）。最后在回复里用一句话汇报结论。
