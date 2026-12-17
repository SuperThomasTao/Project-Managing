# /harness_api2 — 用 api2 这条 worker 跑（简写 `/hs_2`）

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **确认 api2 可用**：`python "<HARNESS>/scripts/run_worker.py" --list-apis`
   —— `api2` 是 `config/apis.json` 里的稳定 id（当前 `api2` = `doubao-turbo`，名称可被改，**以 id 为准**）；
   若被禁用或 Key 缺失，报告后停手，不要自动降级到别的 API。
3. **定位任务**：`config/projects.json` 解析项目别名 → 锁定一条 `- [ ] Txx`。
4. **计划 → 执行**（档位 A，显式指定 worker）：
   ```bash
   python "<HARNESS>/scripts/run_worker.py" --plan  --task <Txx> --project "<项目绝对路径>"
   python "<HARNESS>/scripts/run_worker.py" --task <Txx> --project "<项目绝对路径>" --adapter api --api api2
   ```
5. **回报**：按 MODE.md §6 回六件事，注明"worker = api2"。
   如需"api2 做、另一条 API 验"，改用 `/harness_review`（任务块写 `评审：`）。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5；迁移按 Harness AI/modes/harness/PORTING.md 重建壳。 -->
