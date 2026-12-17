# /harness_self — brain 自己做，不派工（简写 `/hs_self`）

档位 D。**唯一允许 brain 直接改业务文件的档位**，但验收门禁照样有效。

1. **先读契约**：`D:/My File/Cursor Project/Project Managing/Harness AI/modes/harness/MODE.md`。
2. **定位任务**：`config/projects.json` 解析项目别名 → 锁定一条 `- [ ] Txx`，读它的 `步骤` / `目标文件` / `验收`。
3. **说明为什么自己做**（一行）：任务太小不值派工 / 上下文只有 brain 有 / 用户点名。
4. **自己动手**：只改任务声明的范围，不越界；改完**亲自运行**任务块里的 `验收` 命令。
5. **补齐账本**：验收通过 → 把 `[x]` 勾上，并在 `docs/harness/PROGRESS.md` 追加一条
   （时间 / 任务 ID / 状态 / 改动文件 / 校验输出 / 备注：`档位 D，brain 自己做`）。
   验收不通过 → 照样写 PROGRESS 记录失败与报错，**不许勾 `[x]`**。
6. **回报**：按 MODE.md §6 回六件事，token 一栏写"无 worker 消耗（brain 自做）"。

<!-- 给其他 AI：命令壳，语义见 MODE.md §5；迁移按 Harness AI/modes/harness/PORTING.md 重建壳。 -->
