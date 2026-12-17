# workspaceId 改签实验 —— 安全审计

日期：2026-11-08
对象：把 wsA 的一条对话改签到 wsB 的 workspaceId，观察历史列表是否出现。

## 一、实验结论

| 现象 | 结果 |
|---|---|
| 只改 `composerHeaders.workspaceId` 列 | wsA 消失，wsB **不出现** —— 两边都没有 |
| 同时改 head JSON 里的 `workspaceIdentifier` | 两处一致后，wsB 正常出现 |

**核心机制：归属是双份存储，必须同时改。**
`composerHeaders` 行的 `workspaceId` 列 + 同一行 `value` JSON 里的 `workspaceIdentifier`。
两者不一致时，对话在两个工作区里都不可见，且不报错、不提示。

新版 Cursor 的 `composerData` 里已不再写 `workspaceIdentifier`（只有老对话才有那份冗余副本）。

## 二、安全证据

1. `pragma integrity_check`：当前库、两份备份，全部 `ok`。
2. 逐行 diff（实验前备份 → 当前库）：
   - `composerHeaders` 修改 3 行：`e4895306`（本次操作）、`83201a5c`、`9fe9ed99`（Cursor 自身在别的窗口正常写入）
   - `cursorDiskKV` 删除 2 行，均为 `inlineDiff:` 缓存，由 Cursor 自行回收（工具只做 UPDATE，无 DELETE 语句）
   - 其余 565 新增 / 35 修改，全部是 Cursor 运行时产生的正常数据（UI 状态、新对话、transcript 高度等）
3. **旧工作区 `a0ff0e8e` 的 13 条对话：802 个气泡、13 份 composerData，字节级未变。**
4. 改签后该行两处归属已自洽（列 = head JSON = wsB）。
5. 备份是完整 `state.vscdb`（含全部气泡正文 2292 条 / 29.7 MB），可脱离 Cursor 恢复。

## 三、残余风险清单

| # | 风险 | 严重度 | 状态 |
|---|---|---|---|
| 1 | 双份归属不一致 → 对话在两处都消失（已实测） | 高 | 工具已强制同时改，并校验一致性 |
| 2 | 在 Cursor 运行时写库 | 低 | 实测 2 次无损害；失败模式是「没生效」而非「别的不见」；正确的做法仍是退出 Cursor 再写 |
| 3 | `inlineDiff:<ws>:<id>` / `slashMenuItems/v7/local.glass.<ws>` 等卫星键仍挂旧 workspaceId | 低 | 后果是迁移过去的对话看不到历史 diff 高亮，不是内容丢失 |
| 4 | `conversation-search.db` 的 `root_fingerprint` 仍是旧值（sha256，非路径哈希，无法复现算法） | 低 | 搜索/项目分组可能归错，不是丢失 |
| 5 | Cursor 升级时 `composerHeaders` 可能被版本迁移重新推导 | 中 | 存在 `composer.composerHeaders.version` 键，说明该表会迁移；后果是改签被回滚，而非数据丢失 |
| 6 | 备份不含 `conversation-search.db` / `workspaceStorage` / `~/.cursor/projects` | 低 | 搜索索引可重建；正文在 state.vscdb 内，已含 |
| 7 | 还原命令需要 Cursor 完全退出 | 中 | 已改为自动检测进程并默认拒绝，加 `--force` 才强行覆盖 |

## 四、这类操作的通用纪律

1. 改归属必须同步改「列 + head JSON」两处，改完立刻回读校验。
2. 操作前自动全库备份，备份必须含 `-wal`/`-shm`。
3. 用路径沙箱护栏拒绝一切落在测试目录之外的改动。
4. 还原前必须退出 Cursor，否则覆盖会被 WAL 盖回去。
5. 每次改完都做一次 `pragma integrity_check` + 逐行 diff，而不是只看 UI 对不对。
---

## 五、重跑结论（补记：副本已改名并移动）

副本 `D:\My File\Cursor Project\Cursor` 被改名为 `D:\My File\Cursor Project\Job\LD_RG4F1`。

复核结果：

1. `workspaceStorage` 里**不存在** `Cursor Project\Cursor` 或 `Job\LD_RG4F1` 的条目 —— 该副本从未被打开成工作区，
   没有 workspaceId、没有对话挂在它名下。故改名/移动的数据库影响为 **零**。
2. `D:\My File\Cursor` 的 13 条对话完好（该路径未被改动，hash 仍是 `a0ff0e8e0c5586c50708dc1e69d395e1`）。
3. “1st MVP build” 对话位于 `59c11aa3…` = `…\Cursor Project\Project Managing`，不在副本内。
4. 两份目录内容一致（各 961 个文件），互为完整副本。

由此确认的机制：

- workspaceId 是**路径的纯函数**，由 Cursor 打开文件夹时现算，不存储、不可推算
  （md5 / sha1 / sha256 × 约 40 种路径写法均无法复现）。
- 因此路径一变，工作区身份必然更换，旧对话不会跟随。
- 反过来：**保持路径不变**（目录联接）是唯一不需要写数据库、且不受 Cursor 升级迁移影响的方案。

待办/风险提示：

- 当前不能随意改名或移动的两个路径：`D:\My File\Cursor`（13 条对话）、
  `…\Cursor Project\Project Managing`（11 条对话）。改名即静默切断归属。
- 两份 961 文件重复并存，存在“改错一份”的实际风险；归并方案待定（用户选择暂缓）。
