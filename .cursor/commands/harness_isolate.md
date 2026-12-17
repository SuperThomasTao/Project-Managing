# /harness_isolate — 两个AI分别做，隔离沙箱各出一版，择优合并（简写 `/hs_iso`）

档位 C。**这是一套 brain 手工执行的步骤，不是新代码路径**：用现有 `git worktree` + `run_worker.py` 组合完成。

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **定位任务**：`config/projects.json` 解析项目别名 → 锁定一条 `- [ ] Txx`；记下 `<项目相对仓库根的路径>`。
3. **确认前置**：任务块若写了 `隔离：on`，本档要**临时说明并忽略**（否则会套娃建 worktree），
   并且任务块必须有 `交付物：<路径>`（`--adapter api` 的硬要求，缺了派工直接报错）；
   本档更适合"交付物是文件 + 验收命令客观"的任务；验收命令不可判定的别用本档。
4. **建两个沙箱**（各自独立分支，互不影响）：
   ```bash
   git -C "<仓库根>" worktree add -b harness/<Txx>_a_<时间戳> "<HARNESS>/worktrees/<项目名>/<Txx>_a" HEAD
   git -C "<仓库根>" worktree add -b harness/<Txx>_b_<时间戳> "<HARNESS>/worktrees/<项目名>/<Txx>_b" HEAD
   ```
5. **两个 worker 各做一版**（不同 `--api`，各自在自己的沙箱里落盘 + 验收）：
   ```bash
   python "<HARNESS>/scripts/run_worker.py" --task <Txx> --project "<沙箱A>/<项目相对仓库根的路径>" --adapter api --api <worker A>
   python "<HARNESS>/scripts/run_worker.py" --task <Txx> --project "<沙箱B>/<项目相对仓库根的路径>" --adapter api --api <worker B>
   ```
6. **比对择优**（brain 的活，不是模型的活）：
   - `git -C "<仓库根>" diff harness/<Txx>_a_<时间戳> harness/<Txx>_b_<时间戳> -- "<项目相对路径>"`
   - 两边的验收输出、改动量、可维护性、是否越界改文件 → 列一张 3~5 行对比表给用户。
   - 默认自己选优；两版各有长处时**先问用户**，别自作聪明做人工合并。
7. **合并与清理**：
   ```bash
   git -C "<仓库根>" merge --no-ff harness/<Txx>_<winner>_<时间戳>
   git -C "<仓库根>" worktree remove "<落选沙箱路径>"      # 落选分支保留待查，别删
   git -C "<仓库根>" worktree remove "<胜出沙箱路径>"
   ```
   合并后把 `[x]` 与 PROGRESS 记录补齐（注明"双AI隔离择优，胜出 <API>，落选 <API> 分支保留"）。
8. **回报**：按 MODE.md §6，额外给「两版对比表 + 胜出理由 + 落选分支名」。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5 与 §2 的 C 档；迁移按 Harness AI/modes/harness/PORTING.md 重建壳。
     若你所在 agent 没有 git worktree 能力，降级方案：复制两份项目目录到临时路径各跑一遍，同样比对择优。 -->
