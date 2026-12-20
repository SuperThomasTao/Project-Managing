# Stage1 隔离样例 - SPEC

## 目标
验证 Harness 阶段一真实闭环：思考AI 写任务 → Cursor CLI（低成本模型）执行 → 调度器独立验收 → 自动勾选与日志。

## 技术约定
- 运行环境：Windows + PowerShell，验收命令由 cmd.exe 执行（findstr）。
- 执行器（Cursor CLI）只允许修改/创建 TASKS.md 中声明的目标文件，禁止改动其他文件。
- 调度器负责快照、验收、勾选 `[x]` 与写 PROGRESS；执行器不得代劳。

## 任务与验收定义
- T01（成功路径）：`notes.txt` 存在且包含标记行 `HARNESS-VERIFY-OK`。
- T02（失败打回演示）：`bad.txt` 内容仅含 `FAIL-MARK`；验收故意检查 `HARNESS-VERIFY-OK`，预期两次重试仍失败、调度器暂停并记录失败现场。

## 禁止修改
- `docs/harness/` 下的 SPEC/PROGRESS（只读）；TASKS 由调度器勾选。
