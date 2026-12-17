# /harness_api1 — 用 api1 这条 worker 跑（简写 `/hs_1`）

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **确认 api1 可用**：`python "<HARNESS>/scripts/run_worker.py" --list-apis`
   —— `api1` 是 `config/apis.json` 里的稳定 id（当前 `api1` = `doubao-lite`，名称可能被改，**以 id 为准**）；
   若该条目被禁用或 Key 缺失，报告后停手，不要自动换别的 API 顶上。
3. **定位任务**：`config/projects.json` 解析项目别名 → 锁定一条 `- [ ] Txx`。
4. **计划 → 执行**（档位 A：单AI 执行 + 验收判定，显式指定 worker）：
   ```bash
   python "<HARNESS>/scripts/run_worker.py" --plan  --task <Txx> --project "<项目绝对路径>"
   python "<HARNESS>/scripts/run_worker.py" --task <Txx> --project "<项目绝对路径>" --adapter api --api api1
   ```
   注：任务块若写了 `执行器：`，`--api api1` 会覆盖它；来回都要在汇报里说清用的是哪个。
5. **回报**：按 MODE.md §6 回六件事，注明"worker = api1"。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5；新增 worker 就复制本文件成 harness_apiN.md 并把 api1 换成 apiN。
     迁移按 Harness AI/modes/harness/PORTING.md 重建壳。 -->
