# /harness_all — 批量跑完项目待办（简写 `/hs_all`）

档位 auto×N：**逐条串行，一条一次验收，失败即停**（不做"一次吞多个任务"）。

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **列出计划清单**：`config/projects.json` 解析项目别名 → 读 `docs/harness/TASKS.md`，
   把所有 `- [ ] Txx` 按文件顺序列出来（ID + 标题 + 验收命令），贴给用户确认。
   - 待办为 0 → 直接报告"没有未完成任务"，结束。
   - 待办超过 5 条，先问用户要不要只跑其中一段。
3. **逐条执行**：对每条任务走 `/harness_auto` 的 3→5 步（选档 → `--plan` → 执行）。
   - 一条通过 → 立刻继续下一条；一条失败 → **停止**，不再跑后面的，把失败现场（验收输出 + PROGRESS）报给用户。
4. **收尾**：给一张批量结果表（任务 / 档位 / 执行者 / 结果 / token），再给总 token 与耗时感受，
   并列出未执行的任务（失败中断导致）。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5「auto×N」；迁移按 Harness AI/modes/harness/PORTING.md 重建壳。 -->
