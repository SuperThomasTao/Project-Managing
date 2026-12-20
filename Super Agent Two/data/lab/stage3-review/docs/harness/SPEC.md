# Stage3 双模型自评审样例 - SPEC

## 目标
验证 P1-1 双模型自评审：任务块声明 `评审：<API名>` 后，调度器在「验收命令通过」之后
把交付物交给评审AI 复审（回包首行 `PASS` 或 `FAIL: 原因`）——PASS 才勾选 `[x]`；
FAIL 则把评审原因回灌给执行AI 重跑（最多 2 次）。
本样例：执行AI = doubao-lite（worker），评审AI = doubao-turbo（reviewer），两个不同模型。

## 约束
- 豆包 API 是文本型执行器：只回文字，不写文件；落盘由 HttpApiAdapter 完成。
- 每个任务只允许写入自己声明的「交付物」路径，不得修改其他文件。
- 评审AI 只裁决，不修改文件；裁决首行必须为 PASS 或 `FAIL: 原因`。
- 禁止执行器修改 TASKS.md / PROGRESS.md（由调度器写）。
- API Key 只存在于 Harness AI/.env，不得出现在任务、日志、交付物中。

## 验收定义
每条任务必须有 `验收：` 命令；未通过前禁止勾选 `[x]`。
