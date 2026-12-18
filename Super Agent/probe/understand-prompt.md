你即将被要求执行一份计划。在动手之前，先回答「你怎么理解这份计划」。

可读文件（只读这两个，不要读代码）：
- D:\My File\Cursor Project\Project Managing\Super Agent\需求文档.md
- D:\My File\Cursor Project\Project Managing\Super Agent\Codex-CLI接入评估_20261218_0341.md

计划正文（六阶段）：
- M0 立项：需求文档 + 评估文档落盘（已完成）
- M1 容量实测：T-B1-1 双 Key 配额探针（区分账号级 vs Key 级限流），T-B1-2 1/2/3/4 lane 预热并发边界，给出安全并行度数字（初值 3）
- M2 执行器闭环：run_worker.py 加 CodexAdapter（codex exec --json -o -C -p），按 lane 生成 codex/<lane>.config.toml + 独立 CODEX_HOME，install.ps1 扩分 lane 安装
- M3 自建看板：Super Agent/hub/server.py 聚合 runs/*.json + SPEC/TASKS/PROGRESS，接口 /api/tasks、/api/deliverables、/api/runs、SSE；单文件 HTML 看板（待派/进行/验收/打回/交付 + diff 预览 + 成本）
- M4 并行派工：令牌桶 + 429 指数退避 + 按需预热，--parallel N --lane，worktree 隔离，失败即停，自动合并
- M5 桌宠与语音：托盘常驻壳 + 状态气泡，Windows SAPI TTS 播报，可静音
- M6 封装与云服：任务/事件 JSON schema 冻结、存储抽象（本地→对象存储）、token 鉴权 + bind 地址、install.ps1 整栈一键安装、远端手操（codex remote-control pair + --remote ws://）

约束：不引入 Vibe Kanban。Windows 优先。后端零依赖（Python 标准库）。

只回答四件事，不要复述计划原文：

1. 用你自己的话复述这份计划：六个阶段各自要产出什么？执行顺序和依赖是什么？每个阶段你判断「做到什么程度算完成」？
2. 这份计划里有哪几处你**读出了多种解读**？每处给出你倾向哪一种，并说明为什么。
3. 有哪几处你**会做得不一样**（技术选型或顺序）？一句话说明理由。
4. 最后回答：对执行者来说，这份计划现在是**太详细、太简略、还是刚好**？如果要让人一次做对，你认为还需要补哪三类信息？

禁止使用 apply_patch，写文件用 PowerShell（Set-Content -Encoding utf8）。
结果写到 Super Agent\probe\codex-understanding.md。回复里用一句话汇报结论。
