# TASKS — 原子派工单

项目：{{PROJECT_NAME}}
对应 SPEC 版本：{{SPEC_VERSION}}
更新日期：{{DATE}}

## 格式约定

每条任务是一个块，任务行必须以 `- [ ] T01 - 一句话标题` 开头（ID 紧跟复选框、**不加粗**）。
块内字段每行一个（两格缩进），全部可选，除非注明"必填"：

- `目标文件：` 本次任务允许修改的文件，超出范围禁止修改。
- `交付物：` 文本型 worker（`--adapter api`）的落盘路径 —— **api 适配器必填**，缺了会直接报错
  （API 只回文本，不自己写文件，由适配器按该路径落盘）。多个用 `、` 分隔。
- `执行器：` 指定用哪条 API（`apis.json` 的 id 或名称）；不写 = 用 default。
- `评审：` 双模型自评审的评审AI，**必须与执行者不同**；不写 = 不启用评审。
- `隔离：` `on` = 在独立分支 + worktree 执行，验收通过后自动合并回原分支。
- `步骤：` 给 worker 的指令正文（写清楚要什么，别让它猜）。
- `验收：` **必填**，必须能在 `cmd.exe` 下直接执行、退出码 0 才算通过（不要包反引号）。

## 任务列表

- [ ] T01 - 示例任务：写一份说明文件
  目标文件：docs/harness/NOTES.md
  交付物：docs/harness/NOTES.md
  执行器：doubao-lite
  步骤：创建 docs/harness/NOTES.md，内容只有一行：HARNESS-OK
  验收：findstr /C:"HARNESS-OK" docs\harness\NOTES.md
