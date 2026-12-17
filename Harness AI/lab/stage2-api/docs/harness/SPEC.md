# Stage2 API 隔离样例 - SPEC

## 目标
验证 `run_worker.py` 的 `HttpApiAdapter`（火山方舟 / 豆包 API）能作为 Harness 的「文本型执行器」接入调度闭环：
任务声明「交付物」→ 豆包生成内容 → 调度器写入交付物 → 验收命令通过 → 自动勾选 `[x]` 并记录 `usage`。

## 约束
- 豆包 API 是文本型执行器：只回文字，不写文件；落盘由 `HttpApiAdapter` 完成。
- 每个任务只允许写入自己声明的「交付物」路径，不得修改其他文件。
- 默认配方：`doubao-seed-2-1-lite-260915` + `"thinking": {"type": "disabled"}`（省钱开关）。
- 禁止执行器修改 `TASKS.md` / `PROGRESS.md`（由调度器写）。
- API Key 只存在于 `Harness AI/.env`，不得出现在任务、日志、交付物中。

## 验收定义
每条任务必须有 `验收：` 命令；未通过前禁止勾选 `[x]`。
