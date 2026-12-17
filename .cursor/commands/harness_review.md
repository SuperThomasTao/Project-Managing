# /harness_review — 一个AI做、另一个AI验（简写 `/hs_rev`）

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **定位任务**：`config/projects.json` 解析项目别名 → 锁定一条 `- [ ] Txx`。
3. **选两个不同模型**：执行者与评审者必须是 `apis.json` 里两条**不同**的 API（例：`doubao-lite` 做、`doubao-turbo` 验）。
   查清单：`python "<HARNESS>/scripts/run_worker.py" --list-apis`。
4. **改任务块**（只补字段，不改步骤）：在 `<Txx>` 块内加/改
   ```
   执行器：<执行者 API 名>
   评审：<评审者 API 名>
   ```
5. **计划 → 执行**：
   ```bash
   python "<HARNESS>/scripts/run_worker.py" --plan  --task <Txx> --project "<项目绝对路径>"
   python "<HARNESS>/scripts/run_worker.py" --task <Txx> --project "<项目绝对路径>" --adapter api --api <执行者>
   ```
   链路是"验收命令通过 → 自动交评审AI 复审（首行 `PASS` / `FAIL: 原因`）→ FAIL 则原因回灌执行者重跑"，最多 2 次。
6. **回报**：按 MODE.md §6，并分开列出「执行者产出」与「评审者裁决」；FAIL 且两次仍不过就停手，把原因写进 PROGRESS 后交回用户决策。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5；迁移按 Harness AI/modes/harness/PORTING.md 重建壳。 -->
