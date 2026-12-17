# TASKS — 原子派工单

项目：{{PROJECT_NAME}}
对应 SPEC 版本：{{SPEC_VERSION}}
更新日期：{{DATE}}

## 格式约定
每条任务一行，独立可执行：
`- [ ] T01 | 目标文件：docs/xxx.md | 步骤：... | 验收：powershell -ExecutionPolicy Bypass -File "Harness AI\scripts\verify.ps1" -ProjectRoot .`

- `T01`：唯一 ID，按顺序编号。
- `[ ]`：未完成；执行器通过验收后由调度器自动改为 `[x]`，思考AI 不得手动跳过。
- 目标文件：本次任务允许修改的文件，超出范围禁止修改。
- 验收：必须成功退出码为 0 的命令。

## 任务列表
- [ ] T01 | 目标文件：无 | 步骤：阶段一骨架验收 | 验收：powershell -ExecutionPolicy Bypass -File "Harness AI\scripts\verify.ps1" -ProjectRoot .