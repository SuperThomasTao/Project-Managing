# /harness_plan — 只出派工计划，不执行（简写 `/hs_plan`）

档位 E：零成本预览。核查"要派给谁、怎么验、会不会建隔离区"。

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **定位项目与任务**：`config/projects.json` 解析别名；任务可指定（`Txx`）也可不指定（除已完成外全部列出）。
3. **打计划**：
   ```bash
   python "<HARNESS>/scripts/run_worker.py" --plan --task <Txx> --project "<项目绝对路径>"
   python "<HARNESS>/scripts/run_worker.py" --plan --project "<项目绝对路径>"          # 不带 --task 看全部
   ```
4. **补一条 brain 判断**：按 MODE.md §3 给出「建议档位 + 一句话理由」（`--plan` 只有调度器视角，不含档位建议）。
5. **停在这里**：不派工、不写文件、不烧 worker token。用户说"那就跑"再转 `/harness_auto`。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5；迁移按 Harness AI/modes/harness/PORTING.md 重建壳。 -->
