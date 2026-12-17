# /harness_status — 盘点：待办 / 最近运行 / 花销（简写 `/hs_st`）

不派工、不花钱，只汇总。全部数据来自已有文件，不要新建统计脚本。

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **项目待办**：读 `Harness AI/config/projects.json`，对每个项目算：
   `docs/harness/TASKS.md` 里 `- [ ]`（未完成）与 `- [x]`（已完成）的条数。
3. **最近运行**：读 `Harness AI/runs/<项目目录名>/*.json`（按 `finished_at` 取最近 1~3 条），
   报：任务 / 状态 / 适配器 / 模式 / 执行者 / 评审者 / `usage.total_tokens` / `isolation.merged`。
4. **花销视图**（能算就报，算不准就不硬凑）：最近运行 token 合计；哪些任务落在双AI档（有 `reviewer` 字段）。
5. **输出一张表**：`项目 | 待办 | 最近一次 | 结果 | token`，再给三点结论：
   ① 下一步最该跑的 1~2 条任务 + 建议档位；
   ② 有失败现场（PROGRESS 里标"失败"）待处理的项目；
   ③ 是否有隔离分支/沙箱遗留未合并、未清理。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5；迁移按 Harness AI/modes/harness/PORTING.md 重建壳。
     若换的 agent 有更强统计能力（能跑 python），可自行聚合，但只读不写。 -->
