# /harness_solo — 强制单AI 档（简写 `/hs_solo`）

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **定位任务**：`config/projects.json` 解析项目别名 → 读 `docs/harness/TASKS.md`，锁定一条 `- [ ] Txx`。
3. **档位 A**：一个 worker 执行 + 验收命令判定，不启用评审。
   - 若任务块已写 `评审：`，**忽略它**，并用一句话说明"用户点名 solo，故跳过评审"。
   - 若任务块写了 `隔离：on`，保留隔离（隔离与评审是两件事）。
4. **计划 → 执行**：
   ```bash
   python "<HARNESS>/scripts/run_worker.py" --plan  --task <Txx> --project "<项目绝对路径>"
   python "<HARNESS>/scripts/run_worker.py" --task <Txx> --project "<项目绝对路径>" --adapter api --api <worker 名>
   ```
   worker 默认取 `apis.json` 的 default；用户点名了就 `--api <那条>`。
5. **回报**：按 MODE.md §6 回六件事，并注明"本条为 solo 档，未做独立评审"。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5；迁移按 Harness AI/modes/harness/PORTING.md 重建壳。 -->
