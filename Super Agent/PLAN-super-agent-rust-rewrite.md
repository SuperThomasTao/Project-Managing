# Super Agent Rust 重写与 Harness 整合计划

版本：v1  
日期：2026-12-20  
状态：**仅为计划，未执行任何代码删除、改写或 Harness 目录清理**  
执行口径：绿地并行、旧系统保留回滚、契约先于代码、删除只在验证后进行。

---

## 0 总原则

1. **先写全新，再实装，旧系统并行运行。**  
   新 Rust 代码放在 `Super Agent/rust/` 下，与现有 `Super Agent/hub/`、`dsh/`、`codex/` 等 Python/PowerShell 代码并行，不覆盖、不改动现网运行系统。
2. **契约先于代码。**  
   先定义后端 HTTP/SSE 接口、事件信封、审计字段、前端数据契约；后端和前端再按契约实装。这样看板和桌宠可以先按旧接口继续运行，等新后端就绪后直接切换。
3. **不改 Harness 契约层。**  
   `SPEC.md` / `TASKS.md` / `PROGRESS.md` 三件套、`验收：` 门禁字段、模型 brain/worker 分工不做语义变更。合并 Harness 时只搬运定义性文件，不改协议语义。
4. **Cursor 新对话规则。**  
   在 Cursor 中为 Agent 建立新会话时，必须新开一个 Cursor 对话；不得在当前正在使用的已有对话里直接提问。新对话打开后，该 Agent 的后续对话可继续在该新对话中进行，避免旧上下文污染。
5. **Agent 使用优先级。**  
   优先使用 DSH 共同完成重写；可辅以 Cursor 内 Sub Agent 做审查或模块编写，但上述“新对话”规则对 Cursor 内 Agent 同样适用。
6. **Harness 删除时机。**  
   先把有用的定义性内容融合进 Super Agent，验证通过后再删除 `Harness AI/` 目录；删除前必须做 git/zip 备份。本计划文件本身不执行删除。

---

## 1 第一阶段：整合 Harness 定义性内容到 Super Agent

### 1.1 需要审计并融合的定义性内容（初版清单）

| 来源 | 类别 | 建议处置 | 目标位置（Super Agent 内） | 备注 |
|---|---|---|---|---|
| `Harness AI/README.md` | 项目说明与设计定调 | 并入，去重 | `docs/harness/README.md` | 保留跨项目协作定调，删除与 Super Agent 重复的 API 管理台描述或改为兼容说明 |
| `Harness AI/rules/harness.mdc` | Cursor 协作规范 | 并入 | `.cursor/rules/harness.mdc` 和 `docs/harness/rules/harness.mdc` | 作为项目与全局入口，保持 `@` 引用能力 |
| `Harness AI/modes/harness/MODE.md` | 协作契约层 | 原样移动，不改语义 | `docs/harness/modes/harness/MODE.md` | brain/worker 档位、命令表、硬护栏不变 |
| `Harness AI/modes/harness/PORTING.md` | 壳层迁移规范 | 原样移动 | `docs/harness/modes/harness/PORTING.md` | 给未来换 Cursor/Claude Code/Codex 用 |
| `Harness AI/modes/harness/shells/cursor/SKILL.md` | Cursor 模式壳源 | 部署并并入 | `~/.cursor/skills/harness/SKILL.md` + `docs/harness/shells/cursor/SKILL.md` | 跨工作区生效 |
| `Harness AI/.cursor/commands/harness_*.md` | 斜杠命令壳 | 并入并对齐 `apis.json` id | `.cursor/commands/harness_*.md` | 保留 `/hs_auto /hs_1 /hs_2 /hs_rev /hs_iso /hs_solo /hs_self /hs_all /hs_plan /hs_st /hs_exit` |
| `Harness AI/state/*.template.md` | 三件套模板 | 并入 | `docs/harness/state/` | 项目接入直接复用 |
| `Harness AI/skills/README.md` + `*.md` | 技能包 | 并入 | `docs/harness/skills/` | 项目级 `docs/harness/skills/` 优先于全局 |
| `Harness AI/config/apis.json` | 多 API 注册表 | 并入并去重 | `config/apis.json` | 保留 `id`、`name`、`aliases`、`fallback`、`enabled`；不迁移真实密钥值 |
| `Harness AI/config/projects.json` | 项目注册表 | 并入 | `config/projects.json` | 保留短别名到路径映射 |
| `Harness AI/config/.env.example` | 环境变量模板 | 并入 | `config/.env.example` | 只含模板，不含真实 Key |
| `Harness AI/config/mcp.json` | MCP 工具注册 | 并入 | `config/mcp.json` | 如 Super Agent 有现有 MCP 配置，合并不覆盖 |
| `Harness AI/scripts/run_worker.py` | 调度器 | 逐条评估是否并入 | `scripts/tools/harness-run-worker.py` 或改写为 Rust 后端逻辑 | 不直接覆盖 Super Agent 现有脚本，冲突以 Super Agent 契约为准 |
| `Harness AI/scripts/draft_tasks.py` | API 起草 TASKS 草稿 | 并入 | `scripts/tools/draft_tasks.py` | 只出草稿，不改 TASKS.md |
| `Harness AI/scripts/mcp_client.py` | 极简 MCP 客户端 | 并入 | `scripts/tools/mcp_client.py` | 零依赖，保留 |
| `Harness AI/scripts/verify.ps1` + smoke 脚本 | 校验/冒烟 | 并入 | `scripts/tools/verify.ps1` | 供 Windows 校验入口 |
| `Harness AI/API Management/` | 可视化 API 管理台 | 先并入 config/脚本；长期被 Rust 看板/设置取代 | `tools/api-management/`（过渡保留） | 删除 Harness 目录前确认 Rust 设置页能代替其核心功能 |
| `Harness AI/LESSONS.md` | 全局教训库 | 并入 | `docs/harness/LESSONS.md` | 自动注入执行 AI |
| `Harness AI/MD/*.md` | 需求/决策/复盘 | 并入为历史文档 | `docs/harness/md/` 或 `reports/harness-history/` | 不作为代码执行依据 |
| `Harness AI/runs/*.json`、`snapshots/`、`worktrees/` | 运行记录/快照 | 不合并为源码，归档 | `archive/harness-runs-20261220/` | 审计留痕，不参与新代码 |
| `Harness AI/lab/*` | 阶段样例 | 不合并，归档或删除后保留证据副本 | `archive/harness-lab-20261220/` | 避免混入生产代码 |

> 以上表为初版清单，执行 Phase 1 时先生成详细合并清单 `docs/harness/MERGE-MANIFEST.md`，逐条打勾。

### 1.2 合并规则

- 定义性文件优先：规则、模板、命令、技能、配置注册表、契约层 Markdown。
- 过程性/运行文件（`runs/`、`snapshots/`、`worktrees/`、`lab/`）不合并进源码，只归档。
- 冲突决策：Super Agent 现有契约优先；Harness 中更好的补充作为可选字段或配置，不新增强制协议字段。
- 密钥安全：只迁移模板和注册表结构，不迁移真实 `.env`、`auth.json`、Key 值；Hub 界面不回显 Key。
- 命令集保留：所有现有 `harness_*` 斜杠命令保留；新增 worker 时按 `apis.json` id 新增 `/harness_apiN` 和 `/hs_N`。

### 1.3 验收检查点（进入 Rust 重写前）

- `Super Agent/.cursor/commands/harness_*.md` 能被 Cursor 加载；`/harness_plan --task T01` 能打印派工计划且零成本。
- `config/apis.json`、`projects.json` 能被新旧脚本读取；`--list-apis` 输出正确。
- 三件套模板和 `验收：` 门禁字段可用；`docs/harness/SPEC.md|TASKS.md|PROGRESS.md` 语义未变。
- 制作备份：`archive/harness-before-delete-20261220.zip` 或 git 提交备份。
- **删除 `Harness AI/` 目录**（包括桥、API 通道、命令、技能）只在上述验收通过后作为单独任务执行；删除前保留备份，并确认 Super Agent 内已有所需副本。

---

## 2 第二阶段：Rust 后端重写（Super Agent 核心）

### 2.1 目标

- 轻量、低内存，Windows 优先，可打成单个或少数 `.exe`。
- 保留当前 HTTP/SSE 契约，提供兼容适配层，让旧看板/桌宠在过渡期可直接插上新后端。
- 外部 Codex CLI、DSH Desktop 仍作为子进程/WebSocket 调用，不试图把它们的能力内建进 Rust。
- 不引入常驻外部服务；Python 标准库只用于过渡期。

### 2.2 建议工作区结构

```
Super Agent/
├─ rust/
│  ├─ sa-proto/          # 共享协议：任务/运行/交付物/事件/lane JSON Schema 与 Serde 类型
│  ├─ sa-client/         # HTTP/SSE 客户端，供后端、看板、桌宠复用
│  ├─ sa-hub/            # 后端 axum/tokio：/api/*, SSE 事件流、runs 读取、lane 队位
│  ├─ sa-board/          # 看板 exe：eframe/egui 原生 GUI
│  ├─ sa-pet/            # 桌宠 exe：winit/egui + tray-icon + SAPI 语音
│  ├─ tools/             # install.ps1、codex-doubao.cmd 等过渡脚本
│  ├─ docs/              # API 契约、架构、Merge Manifest
│  └─ Cargo.toml         # workspace，两个 bin 目标 sa-board、sa-pet，后端 sa-hub
├─ hub/                  # 旧 Python 后端，保留并行运行
├─ dsh/                  # 旧 DSH 桥，保留并行运行
├─ codex/                # 旧 Codex 配置，保留
├─ docs/harness/         # Phase 1 合并后的 Harness 定义性内容
└─ PLAN-super-agent-rust-rewrite.md
```

### 2.3 建议 crate 选型（仅选型，不写实现）

| 用途 | 建议 crate | 替换现有 |
|---|---|---|
| HTTP 服务/路由/静态文件 | `axum` + `tower-http` | Python `http.server` |
| 异步运行时 | `tokio` | 线程 + 轮询 |
| 序列化 | `serde` + `serde_json` + `toml` | Python `json`/手写 TOML |
| HTTP 客户端/SSE | `reqwest` + `rustls` + 手写或 `eventsource-stream` | `urllib`/`EventSource` |
| 文件监听 | `notify`（带防抖）或保留 2s 轮询 | `mtime` 轮询 |
| git 操作 | 先保留 `std::process::Command` 调用 `git` | Python `git` 子进程 |
| 托盘图标 | `tray-icon` | PowerShell 托盘 |
| 原生 GUI 窗口 | `eframe` + `egui` | 旧 HTML/PowerShell/WPF |
| 图像/预览 | `image` | GIF 逐帧/预览渲染 |
| 打开链接 | `webbrowser` | Shell 打开浏览器 |
| 语音播报 | `windows` crate 调用 `ISpVoice`（SAPI）或 `tts` | `System.Speech` |
| CLI 参数 | `clap` | `argparse` |
| 日志/错误 | `tracing` + `thiserror`/`anyhow` | `print`/`LogSink` |

### 2.4 先写 API 契约（Phase 2 的第一个交付物）

在 `rust/docs/api-contract.md` 定义：

- 接口：`GET /api/health`、`/api/tasks`、`/api/deliverables`、`/api/runs`、`/api/batches`、`/api/turns`、`/api/events` SSE。
- SSE 信封：`{ seq, ts, type, data }`；`seq` 单调递增；重连带 `Last-Event-ID`，补发 `seq > Last-Event-ID`；至少保留最近 500 条事件。
- 事件类型：`task.update`、`run.started`、`run.finished`、`deliverable.added`、`log.append`、`queue.changed`，后续可加 `agent.graph`、`cursor.summary`。
- 任务 JSON Schema：`batch_id`, `task_id`, `project`, `title`, `executor`, `lane`, `acceptance_cmd`, `target_files`, `isolation`, `review`, `priority`, `deps`。
- 审计字段：沿用现有 `runs/*.json` 字段，只增不改，新增 `lane`、`attempts`、`duration_ms`、`verify_cmd`、`verify_rc`、`events_path`、`artifacts`、`error_kind`、`backoff_count`。
- 兼容层：新后端能响应旧前端请求，字段名与返回形状保持一致，旧看板和桌宠可零改动插上。

### 2.5 里程碑

| 里程碑 | 交付物 | 退出标准 |
|---|---|---|
| R1 契约文档 | `rust/docs/api-contract.md` | 前端、后端、测试都以此为准 |
| R2 工作区骨架 | `rust/` workspace，`Cargo.toml`，共享 `sa-proto`/`sa-client` | `cargo check` 通过 |
| R3 配置加载 | 读取 `config/apis.json`、`projects.json`；暴露 lane 和 API 列表 | `--list-apis` 等价输出 |
| R4 核心 HTTP/SSE | `sa-hub` 能启动，返回真实任务/运行/交付物，SSE 可连接重连 | `curl /api/tasks` 返回非假数据 |
| R5 Codex 通道与预热/退避 | 调用 `codex exec --json`，按 lane `CODEX_HOME` 隔离，429 指数退避 | 审计含 `usage`、`attempts`、`backoff_count` |
| R6 并行队列与 worktree | `--parallel N`，任务级 worktree 隔离，失败即停 | 两条任务独立分支并自动合并 |
| R7 审计与聚合 | `runs/*.json` 字段完整，Hub 能聚合 token 与耗时 | S1–S4 验收清单通过 |
| E1–E5 封装 | 一键安装、存储抽象、鉴权/绑定、远端手通道预留 | 干净环境一条命令启动 Hub；未授权请求 401 |

### 2.6 验收重点（用人话）

- 后端启动不依赖 Python；一个 `.exe` 就能提供 API。
- 五列任务状态来自真实 `runs/*.json` 和三件套，不硬编码假数据。
- SSE 断线重连不会丢事件。
- 429 出现时自动退避重试，任务不丢失。
- 空闲内存目标：先设为 < 100 MB，实际测试后再调整数字。

---

## 3 第三阶段：Rust 看板（`sa-board.exe`）

### 3.1 功能清单（对应用户需求 1–9）

| 序号 | 功能 | 数据依赖与实现要点 |
|---|---|---|
| 1 | 列出正在跑的每个 Agent | 从 `/api/tasks`、`/api/runs` 读取任务与运行状态；每个运行显示为一张卡片 |
| 2 | 显示模型名、对话名；子 Agent 框和带箭头连线 | 后端需提供 `agent.graph` 事件或从 `runs` 中解析 `parent_agent_id`、`child_agent_ids`、`model`、`conversation_name`；用 egui 画节点和箭头 |
| 3 | 双击卡片有交互 | 双击展开卡片详情、聚焦、打开设置或重试；交互由 `egui` 按钮/菜单实现 |
| 4 | 点击卡片进入 DeepSeek 对话界面 | 卡片保存 `conversation_url`；点击后用 `webbrowser` 在默认浏览器打开 |
| 5 | 悬停显示对话记录和实时 token 用量 | SSE 事件 `turn.completed.usage` 实时更新；悬停提示显示历史 `agent_message` 文本和 `input_tokens`/`output_tokens` |
| 6 | 交付物以预览形式展示在卡片旁边 | 从 `/api/deliverables` 或 `artifacts` 读取文件路径/种类/大小；文本直接显示，图片用 `image` 加载缩略图 |
| 7 | 预览处显示反馈给主 Cursor Agent 的线 | 卡片旁画一条连线到“Cursor 主 Agent”节点；按钮“发回 Cursor 主 Agent”，后端记录 `deliverable.feedback` 事件 |
| 8 | Cursor Agent 交付物列在 Cursor 对话旁边，悬停预览 | 需要 Cursor 侧导出/写入交付物事件，或由人工通过后端接口录入 `deliverable.added`；本计划标记为集成依赖，不承诺直接读取 Cursor 内存 |
| 9 | 看板可见桥/API 及 DSH 各 Agent 可选模型 | `/api/health` 显示桥状态；读取 `config/apis.json` 列出每个 Agent 可用模型和默认模型 |

### 3.2 技术选型

- GUI：`eframe` + `egui`，原生即时界面，无 Chromium，内存低。
- 网络：共享 `sa-client`，`reqwest` + SSE 手动解析或 `eventsource-stream`。
- 预览图片：`image` 加载并缩略。
- 打开对话：`webbrowser`。
- 打包：两个独立 exe 目标 `sa-board.exe`、`sa-pet.exe`，共享 `sa-core`/`sa-client`/`sa-proto`。

### 3.3 开发步骤

1. `sa-proto`：定义任务、运行、交付物、Agent 图、SSE 事件类型。
2. `sa-client`：HTTP 请求、SSE 事件监听、重连与 `Last-Event-ID`。
3. 看板主窗口：任务列表、五列状态、卡片。
4. Agent 图：节点、箭头、模型名、对话名。
5. 悬停与 token：实时 token 用量、历史对话提示。
6. 交付物预览与反馈线：预览区、“发回 Cursor 主 Agent”按钮。
7. Cursor 主 Agent 交付物列：依赖集成接口，先留占位。
8. 桥/DSH 模型面板：显示 API 状态与可选模型。
9. UI 占位：界面视觉设计后期再改，先保证功能可用。
10. 打包为 `sa-board.exe`；对新后端做 E2E 测试。

---

## 4 第四阶段：Rust 桌宠（`sa-pet.exe`）

### 4.1 功能需求

- 独立 `.exe`，可拖到 Windows 任务栏右下角；打开后出现在桌面；右键可隐藏窗口，但托盘图标保留。
- 双击任务栏图标弹出桌宠；右键托盘菜单显示“打开看板”、“隐藏桌宠”、“进入 Cursor”、“进入 DSH”、“退出”。
- 双击桌宠本身打开看板 `sa-board.exe`。
- 语音播报状态，优先用 Windows SAPI 中文语音；支持一键静音。
- 播报事件示例：
  - “Cursor 给 DSH 发送建立新 Agent 了”
  - “发消息了”
  - “DSH 回复做完了，并回复给 Cursor 了”
  - 任务结束后念出 Cursor 的一句话总结（由 Cursor Agent 把总结发给桌宠，后端发送 `cursor.summary` 事件，桌宠播报）
- 桌宠与看板可分开运行，也可共享后端事件流；代码共享网络客户端和协议类型。

### 4.2 技术选型

- 窗口/托盘：`winit` + `softbuffer` 或 `eframe/egui` 做小型浮窗；`tray-icon` 做任务栏图标和菜单。
- 语音：`windows` crate 调用 `ISpVoice`（SAPI）为第一选择；备选 `tts`。
- 网络：共享 `sa-client`，SSE 监听后端状态事件。
- 打包：`sa-pet.exe`，与 `sa-board.exe` 可由同一安装脚本一起安装。

### 4.3 开发步骤

1. 共享事件监听：订阅后端 SSE，解析状态和语音事件。
2. 托盘与隐藏/显示：图标、菜单、双击弹出、右键菜单。
3. 桌宠窗口：状态灯/气泡显示，双击打开看板。
4. 语音播报：SAPI 中文语音，事件映射到播报文本，静音开关。
5. Cursor 一句话总结：依赖后端 `cursor.summary` 事件，先留接口，后续对接 Cursor 导出。
6. 打包为 `sa-pet.exe`；对新后端做 E2E 测试。

---

## 5 第五阶段：并行运行与模拟测试

- 旧 Python/PowerShell 系统保持原样运行；新 Rust 后端使用不同端口或配置，避免冲突。
- 看板和桌宠先指向新后端，旧看板/桌宠仍可指向旧后端，作为对照组。
- 对相同任务分别派给旧和新系统，比对：任务状态、交付物、token 用量、SSE 事件顺序、验收结果。行为应等价，token 可因适配器实现略有差异。
- 模拟故障：429 限流、lane 失效、DSH 不可用、后端重启、SSE 断线。
- 验证 Cursor 新对话规则：在 Cursor 内创建 Agent 时是否新开对话；新对话后是否继续在该对话中。
- 仅当全部 E2E 通过且有“一键切回旧系统”的开关后，才允许切换默认流量。

---

## 6 第六阶段：切换与清理

- 将看板和桌宠默认指向 Rust 后端；旧代码保存为 `archive/super-agent-py-20261220/` 作为回滚。
- 删除 `Harness AI/` 目录（如果尚未删除）：仅在 Phase 1 合并验证、Rust 并行测试通过、备份完成后执行。
- 退役 `pet.ps1`、`pet-win.ps1`、`index.html` 等旧前端，仅在 Rust `sa-board.exe` 和 `sa-pet.exe` 稳定后。
- 更新 `AGENTS.md` 和文档，记录 Rust 启动命令、新对话规则、回滚方法。

---

## 7 交付物与里程碑汇总

| 阶段 | 主要交付物 | 退出标准 |
|---|---|---|
| Phase 1 | `docs/harness/` 合并内容、`.cursor/commands/harness_*.md`、`config/` 配合、`MERGE-MANIFEST.md`、备份 | 命令可加载、`--list-apis` 正常、验收门禁未变 |
| Phase 2 | `rust/` 工作区、`api-contract.md`、`sa-hub.exe` | `cargo check`、`curl /api/tasks` 真实数据、SSE 重连、审计字段完整 |
| Phase 3 | `sa-board.exe` | 运行 Agent 列表、子 Agent 图、模型/对话名、双击/点击/悬停、交付物预览、反馈线、桥/DSH 模型面板 |
| Phase 4 | `sa-pet.exe` | 托盘、隐藏/显示、双击打开看板、右键菜单、SAPI 播报、Cursor 一句话总结接口 |
| Phase 5 | 并行测试报告、差分对照结果 | 旧新系统行为等价，故障场景自动退避/回滚正常 |
| Phase 6 | 切换开关、存档旧代码、删除 Harness 目录（可选后续任务） | 默认流量切 Rust，旧系统可一键回滚 |

---

## 8 风险与缓解（人话版）

1. **新后端和旧前端对不上。**  
   缓解：先写 API 契约，新后端保留旧接口形状；过渡期旧前端可继续用旧后端，新前端用新后端。
2. **Rust 界面不如网页灵活。**  
   缓解：先用 `egui` 做功能原型，视觉设计后期再改；不追求一开始就好看。
3. **语音或托盘在 Windows 上有坑。**  
   缓解：桌宠先做文字状态，语音用 SAPI 先跑通单条播报，再做队列和静音。
4. **Cursor 无法直接提供对话内容。**  
   缓解：第 8 条功能标记为集成依赖，先通过文件导出或手工录入交付物，不阻断看板核心功能。
5. **删除 Harness 后找不回有用命令。**  
   缓解：合并前建立详细清单并备份；删除只是最后一步，不是 Phase 1 必须立即做。
6. **DSH 预览版不稳定。**  
   缓解：DSH 只作为第二通道候选，不进入主链路；Rust 后端不依赖 DSH 内部细节。

---

## 9 Agent 使用与 Cursor 新对话规则（执行约束）

- **优先 DSH**：Rust 模块编写、契约文档、测试用例优先由 DSH 协同完成。
- **Cursor Sub Agent**：可用于审查 Rust 代码、合并 PR、编写文档，但不是必须。
- **新对话规则**：在 Cursor 中为任何 Agent 建立会话时，必须新开一个 Cursor 对话；不得在当前已使用的对话里直接让 Agent 提问。新对话打开后，该 Agent 的后续对话可继续在该新对话中进行。
- **规则落地**：把上述规则写入 `Super Agent/AGENTS.md`，并在每个相关 Cursor 对话开始时确认。

---

## 10 粗略工作量估算（单人，含文档与测试，仅供参考）

- Phase 1 Harness 合并：3–5 人日
- Phase 2 Rust 契约 + 后端核心：10–14 人日
- Phase 3 Rust 看板：8–12 人日
- Phase 4 Rust 桌宠：5–8 人日
- Phase 5 并行测试与切换准备：5–8 人日
- 合计：约 31–47 人日；可按 DSH 并行拆分，缩短日历时间。

> 本计划不以 token 为执行单位；后续按人日与里程碑跟踪。

---

## 下一步建议

1. 确认此计划无误后，开始 Phase 1：生成 `docs/harness/MERGE-MANIFEST.md`，先把 Harness 定义性内容复制进 Super Agent，不要立即删除 `Harness AI/`。
2. 完成 Phase 1 验收后，开始 Phase 2：写 `rust/docs/api-contract.md`，再建立 `rust/` 工作区骨架。
3. 后端契约稳定后，同步开始 `sa-board.exe` 和 `sa-pet.exe` 原型；旧系统保留并行。
