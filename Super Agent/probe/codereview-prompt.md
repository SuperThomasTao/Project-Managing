你是独立代码评审。只做缺陷检查，不做风格点评。

评审对象（只读这些文件，不要读别的）：
- Harness AI\scripts\run_worker.py  —— 重点只看四处新增：class CodexAdapter、class LaneGate、def run_parallel、def pending_task_ids、以及 main() 里新增的 --lane / --parallel 分支和 runs 记录新增字段
- Super Agent\hub\store.py
- Super Agent\hub\server.py
- Super Agent\codex\gen_lanes.py

已知设计约束（不要把它们当缺陷）：
- 零依赖，只用 Python 标准库
- lane = 凭据与并发槽；worktree = 任务级隔离，两者正交
- "失败即停" = 停止领取新任务，不强杀在跑的子进程
- Hub 只读聚合 Harness 的 runs/*.json 与项目 docs/harness 三件套，不写业务状态
- 看板状态由文件派生，不引入第二套任务库

只回答三件事：
1. 会导致崩溃 / 数据损坏 / 安全漏洞 的缺陷（每条：文件 + 行号 + 一句话症状 + 一句话修法）。按严重度排序，最多 8 条。
2. 会让功能静默出错（不报错但结果不对）的地方，最多 5 条。
3. 如果只能修 3 条，修哪 3 条。

禁止 apply_patch，写文件用 PowerShell（Set-Content -Encoding utf8）。
结果写到 Super Agent\probe\codex-code-review.md。回复里一句话汇报。
