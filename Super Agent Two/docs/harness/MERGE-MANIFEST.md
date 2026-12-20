# MERGE-MANIFEST — Harness AI → Super Agent Two

生成时间：2026-12-21 03:34:57

| 来源（Harness AI/…） | 目标（Super Agent Two/…） | 处置 | 结果 | 说明 |
|---|---|---|---|---|
| `README.md` | `docs\harness\README.md` | 并入、去重 | COPIED | 项目说明 |
| `rules\harness.mdc` | `docs\harness\rules\harness.mdc` | 并入 | COPIED | Cursor 协作规范（项目级 .cursor\rules\harness.mdc 已存在且已适配，保留不动） |
| `modes\harness\MODE.md` | `docs\harness\modes\harness\MODE.md` | 原样移动、不改语义 | COPIED | 协作契约层 |
| `modes\harness\PORTING.md` | `docs\harness\modes\harness\PORTING.md` | 原样移动 | COPIED | 壳层迁移规范 |
| `modes\harness\shells\cursor\SKILL.md` | `docs\harness\shells\cursor\SKILL.md` | 并入 | COPIED | Cursor 模式壳 |
| `state` | `docs\harness\state` | 并入 | COPIED | 三件套模板 SPEC/TASKS/PROGRESS |
| `skills` | `docs\harness\skills` | 并入 | COPIED | 技能包（README + *.md） |
| `config\apis.json` | `docs\harness\config\apis.json` | 并入、去重 | COPIED | 多 API 注册表 |
| `config\projects.json` | `docs\harness\config\projects.json` | 并入 | COPIED | 项目注册表 |
| `config\.env.example` | `docs\harness\config\.env.example` | 并入，仅模板 | COPIED | 环境变量模板（不含真实 .env） |
| `config\mcp.json` | `docs\harness\config\mcp.json` | 合并不覆盖 | COPIED | MCP 注册 |
| `LESSONS.md` | `docs\harness\LESSONS.md` | 并入 | COPIED | 全局教训库 |
| `MD` | `docs\harness\md` | 归档为历史文档 | COPIED | 需求/决策/复盘 |
| `scripts\run_worker.py` | `tools\harness\run_worker.py` | 评估后并入 | COPIED | 调度器（契约层不改语义） |
| `scripts\draft_tasks.py` | `tools\harness\draft_tasks.py` | 并入 | COPIED | TASKS 草稿工具 |
| `scripts\mcp_client.py` | `tools\harness\mcp_client.py` | 并入 | COPIED | 极简 MCP 客户端 |
| `scripts\verify.ps1` | `tools\harness\verify.ps1` | 并入 | COPIED | 校验/冒烟 |
| `API Management` | `tools\api-management` | 并入配置/脚本 | COPIED | 可视化 API 管理台（长期由 Rust 设置页替代） |
| `runs` | `data\runs` | 复制为只读副本 | COPIED | 运行审计 runs/*.json（batch_* 为批次汇总） |
| `config` | `data\config` | 复制为只读副本 | COPIED | 仅 apis.json/projects.json/.env.example/mcp.json |
| `lab` | `data\lab` | 复制为只读副本 | COPIED | 样例项目三件套 |
| `API Management` | `data\API Management` | 复制为只读副本 | COPIED | 项目三件套与源码（供 /api/diff 使用） |
| `skills` | `data\skills` | 复制为只读副本 | COPIED | projects.json 未引用时也保持结构一致 |
| `config\apis.json` | `config\apis.json` | 并入、去重 | COPIED | 工作区配置副本 |
| `config\projects.json` | `config\projects.json` | 并入 | COPIED | 工作区配置副本 |
| `config\.env.example` | `config\.env.example` | 并入，仅模板 | COPIED | 环境变量模板（不含真实 .env） |
| `config\mcp.json` | `config\mcp.json` | 合并不覆盖 | COPIED | 工作区配置副本 |
| `.env` | `(不复制)` | 不迁移 | SKIPPED | 真实密钥文件，禁止复制 |
| `snapshots/ worktrees/` | `archive/` | 只归档 | PENDING | 归档 zip 覆盖，不并入源码 |

## 合并规则执行说明

- 只复制，不修改、不删除 `Harness AI/` 原目录；真实 `.env` 未复制。
- `.cursor/commands/harness_*.md`（12 个）已存在于项目根 `.cursor/commands/`，本阶段未覆盖。
- 项目级 `.cursor/rules/harness.mdc` 已存在且与 `Harness AI/rules/harness.mdc` 不同（已适配），保留不动。
- `docs/harness/state/*.template.md` 三件套模板语义未变；`验收：` 门禁字段未改。
- 2026-12-21 记录：`Harness AI/modes/harness/shells/cursor/SKILL.md` 与 `.cursor/commands` 源目录在本仓库中不存在于 `Harness AI/` 下（命令已在项目级），清单中按实际存在情况标记。

## 数据副本（`data/`）

- `data/runs/`、`data/config/`、`data/lab/`、`data/API Management/` 为 `Harness AI/` 的只读副本；Rust 后端只读 `data/`，不回读旧目录。
