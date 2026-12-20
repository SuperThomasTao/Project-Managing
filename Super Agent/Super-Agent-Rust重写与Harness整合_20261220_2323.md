# Super Agent Rust 重写与 Harness 整合 — 对话整理

整理日期：2026-12-20 23:23  
工作区：`D:\My File\Cursor Project\Project Managing`

---

## 1. 用户目标

1. **整合并清理 Harness AI**
   - 把 `Harness AI/` 里所有定义性文件中，Sub Agent / Super Agent 做不了的内容，以及好但尚未装进 Super Agent 的命令，全部融合进 Super Agent。
   - 融合完成后，彻底删除 `Harness AI/` 的其他内容，包括已搭建的桥、API 通道、设计的 command 和 skill。
   - Harness AI 只保留其价值，不再保留目录本体。

2. **用 Rust 重写 Super Agent**
   - 目标：特别轻量、占用内存特别少。
   - 采用绿地重写：先写一个全新的实现，不改现有 Super Agent；新旧并行运行，模拟测试通过后再切换。

3. **同步重写前端**
   - 看台改成轻量 `.exe`，用 Rust 编写。
   - 桌宠改成轻量 `.exe`，用 Rust 编写。
   - 看台和桌宠都放在 Windows 右下角托盘，可隐藏、可弹出。

4. **Agent 使用**
   - 优先用 DSH 一起完成重写。
   - 可建立 Cursor 内 Sub Agent，但不是首选。
   - Cursor 建立 Agent 时必须新开对话，不能在当前正在使用的对话里直接提问；新对话打开后，后续对话可继续在该新对话里进行。

5. **工作方式**
   - 先把整个计划写成 Markdown。
   - 先做全新实现，再实装；旧系统保留回滚。

---

## 2. 背景与现状

### 2.1 现有项目结构

- `Super Agent/`：现有实现，包含：
  - `hub/server.py`、`store.py`、`turns.py`：任务看板后端、文件聚合、SSE。
  - `hub/index.html`：看台前端。
  - `hub/pet.ps1`、`hub/pet-win.ps1`：桌宠 / 托盘 PowerShell 实现。
  - `dsh/ark_bridge.py`、`dsh/dsh_call.py`：DSH 桥与 CDP 调用。
  - `codex/`：Codex 配置、预热脚本、lane 生成。
  - `install.ps1`、`codex-doubao.cmd`、`start.bat`：安装与启动。
  - `PMO/`、`schema/`、`reports/`、`需求文档.md`：项目管理、契约、审计与需求文档。

- `Harness AI/`：跨项目 Harness 框架，包含：
  - `rules/harness.mdc`：Cursor 协作规范。
  - `modes/harness/MODE.md`、`PORTING.md`：协作模式契约层。
  - `modes/harness/shells/cursor/SKILL.md`：Cursor 模式壳。
  - `.cursor/commands/harness_*.md`：斜杠命令。
  - `state/*.template.md`：`SPEC/TASKS/PROGRESS` 三件套模板。
  - `skills/`：技能包。
  - `config/apis.json`、`projects.json`、`.env.example`、`mcp.json`：多 API、项目、MCP 注册表。
  - `scripts/run_worker.py`、`draft_tasks.py`、`mcp_client.py`、`verify.ps1`：调度与工具。
  - `API Management/`：API 管理台。
  - `runs/`、`snapshots/`、`worktrees/`、`lab/`：运行记录、快照、隔离区、阶段样例。
  - `README.md`、`LESSONS.md`、`MD/`：说明、教训库、历史决策文档。

### 2.2 代码规模实测

口径：当前文件字节 ÷ 3.6–4 估算 token；含空行；不含 `lanes/*/skills/.system`、`probe`、`dsh/_*`。

| 目标 | 行数 | 字节 | 估算 token |
|---|---:|---:|---:|
| Super Agent 全量 | 3161 | 123,943 B | 31–34k |
| Super Agent A+B（宠物 + Hub + 前端 + 桥） | 2864 | 112,460 B | 28–31k |
| Super Agent 核心（Hub 后端 + 桥） | 1922 | 74,356 B | 18.6–20.6k |
| Super Agent A（桌宠） | 567 | 19,361 B | 4.8–5.4k |
| Harness AI 全量 | 3657 | 155,896 B | 39–43k |
| 两者合计 | 6818 | 279,839 B | 70–78k |

### 2.3 已有评估报告

- `Super Agent/reports/rust-rewrite-assessment-2026-12-20.md`
- 结论摘要：推荐先改桌宠，其次 Hub + 桥；不建议 Harness AI 全量重写；桥的协议等价是最大风险。

---

## 3. 已给出的评估结论

### 3.1 重写量

| 目标 | 占本项目 | 说明 |
|---|---:|---|
| Super Agent 全量 | 100% | 生产面全部重写 |
| Super Agent 推荐 A+B | 90.6% | 桌宠 + Hub 后端 + 前端静态托管 + 桥；前端逻辑不重写 |
| Super Agent 核心 Hub+桥 | 60.8% | 真正有逻辑密度的部分 |
| Super Agent A 桌宠 | 17.9% | 只改桌宠 |
| Harness AI 全量 | 100% 代码 | 违反契约冻结，不建议 |

### 3.2 Token 预算

| 范围 | 读旧码 | 新写 Rust/测试 | 合计 |
|---|---:|---:|---:|
| Super Agent A 桌宠 | 4.8–5.4k | 6–9k | 13–17k |
| Super Agent B Hub+桥 | 18.6–20.6k | 24–35k | 45–60k |
| Super Agent A+B | 28–31k | 32–45k | 65–85k |
| Super Agent 全量 | 31–34k | 35–50k | 70–95k |
| Harness AI 全量 | 39–43k | 45–60k | 90–120k，不建议 |

结论：
- 两者全量直译约 150–190k token。
- 推荐 A+B 约 65–85k token。
- 先写全新、让 DSH 按模块生成，可减少重复读旧码；输入侧预计省 30–50%。

### 3.3 影响

- 运行时：桌宠可去掉 PowerShell；Hub + 桥可打成 axum 单二进制，减少 Python / Node / websocket-client 依赖。
- 外部依赖不变：仍调用 Codex CLI、DSH Desktop；Rust 只换外壳，不换外部进程。
- 契约不变：`runs/*.json`、`SPEC/TASKS/PROGRESS`、`验收：`、SSE 前端语义必须原样保留。
- 分发：单二进制、自启、版本管理更简单。
- 若改 Harness：契约漂移，看板 / 审计 / PMO 返工，收益低。

### 3.4 风险

1. **桥协议等价**：图像块保留、`effort → reasoning_effort`、429 `Retry-After` 双分支、`ark-` 凭据前缀、`tool_calls` 索引、`thinking`。编译通过不等于行为等价，必须做真实回归矩阵。
2. **平台行为等价**：透明置顶 + GIF 逐帧、SAPI 中文音色、DPI / 多屏 / 托盘；`git2` vs `git` 子进程的未跟踪文件 / 越界拒绝；`notify` 事件风暴；SSE `seq` / `Last-Event-ID` / 15s ping。
3. **外部不稳定**：DSH 预览版 CDP / UI 变更、Codex 版本；`dsh_call` 保持外壳，不应 Rust 化。
4. **双实现 / 契约**：Rust 与 Python 并存期，`runs/*.json` 字段来源难追；触碰 `SPEC/TASKS/PROGRESS` 或 `验收：` 违反 NG1。
5. **DSH 生成质量**：能写快，但可能“考试及格、干活不行”；必须人工验收，不能只看能编译。

---

## 4. 前端 / 后端关系的结论

用户问：如果继续在当前方案上改前端，等改完后端后还能直接插上吗？

结论：**能，但有条件。**

- 桌宠、看台是前端；Super Agent 不全是后端，它里面既有后端（看台背后的服务器），也有前端（看台页面、桌宠）；Harness AI 主要是后端大脑，也带一个小看板。
- 只要新后端保留现有接口形状：
  - 接口地址不变；
  - 返回字段名、状态词、数据顺序不变；
  - SSE 事件格式、重连、补发、心跳不变；
  - 端口、认证方式不变；
  - 旧看台和桌宠可以零改动插上。
- 如果接口变了：
  - 不一定要全部重写看台和桌宠；
  - 通常只改“连网络、解析数据”的部分；
  - 如果删掉 Harness AI 导致数据模型变化很大，看台要改不少，桌宠通常只改读数部分。
- 建议：先定接口合同，后端做兼容层，把新数据伪装成旧格式给前端；这样旧前端可以先不动。
- 如果不想做兼容层，当前前端可以扔掉，等新后端接口定好后再重新写。

---

## 5. 用户明确的前端需求

### 5.1 看台（`sa-board.exe`）

1. 显示每一个正在跑的 Agent。
2. 如果该 Agent 管理或调用了 Super Agent（DeepSeek 那边），显示以下内容：
   - 本来是什么模型、对话名是什么。
   - 调用了几个 DeepSeek Agent，就连几根线和几个框；每个框写 DeepSeek 子 Agent 的模型。
   - 中间用带箭头的线连起来。
3. 鼠标双击每个卡片（DeepSeek 子 Agent）有相应交互。
4. 点击卡片可直接进入 DeepSeek 对话界面。
5. 鼠标悬停卡片时，显示对话记录和实时 token 消耗。
6. 三个 Agent 生成交付物后（文字或文件），以预览形式展示在卡片旁边。
7. 预览处显示一根线，把交付物反馈给主 Agent（Cursor 里的 Agent）。
8. 最终跟 Cursor Agent 对话交付的所有内容，列在 Cursor 对话旁边；悬停时预览。
9. 看板还能看到搭的桥（API），以及 DSH 目前每个 Agent 可选用什么模型。

### 5.2 桌宠（`sa-pet.exe`）

- 主要用来弹出状态。
- 双击桌宠进入看台；桌宠相当于看台的延伸。
- 语音播报状态，例如：
  - “Cursor 给 DSH 发送建立新 Agent 了”
  - “发消息了”
  - “DSH 回复做完了，并回复给 Cursor 了”
- 任务结束后，播报 Cursor 的一句话总结；Cursor Agent 需要把总结发给桌宠，由桌宠念出来。
- 桌宠和看台都是独立 `.exe`，可拖到 Windows 右下角任务栏。
- 打开后存在于桌面；右键可隐藏，但仍保留任务栏右下角图标。
- 双击任务栏图标弹出桌宠。
- 右键任务栏图标弹出菜单：“打开看板”、“隐藏桌宠”、“进入 Cursor”、“进入 DSH”等。
- 桌宠和看台本质上是一套东西，分开打包。

---

## 6. 已写入的计划文件

已创建：

`Super Agent/PLAN-super-agent-rust-rewrite.md`

计划包含：
- Phase 1：Harness AI 定义性内容审计、合并、验收、备份与删除检查点。
- Phase 2：Rust 后端重写，API 契约、workspace、`sa-hub`、Codex 通道、lane/worktree、审计。
- Phase 3：Rust 看台 `sa-board.exe`，按 1–9 条功能实装。
- Phase 4：Rust 桌宠 `sa-pet.exe`，托盘、隐藏/显示、语音、双击打开看板、Cursor 总结。
- Phase 5：新旧并行、模拟测试、差分对照、切换开关。
- Phase 6：切换、旧代码归档、Harness 删除、旧前端退役。
- 风险、Agent 使用、Cursor 新对话规则、粗略工作量 31–47 人日。

**本次未执行任何代码删除、改写或 Harness 目录清理。**

---

## 7. 技术选型建议（计划中列出，非最终确认）

| 用途 | 建议 |
|---|---|
| Rust HTTP 服务 | `axum` + `tower-http` |
| 异步运行时 | `tokio` |
| 序列化 | `serde` + `serde_json` + `toml` |
| HTTP / SSE 客户端 | `reqwest` + `rustls`，或 `eventsource-stream` |
| 文件监听 | `notify`（带防抖）或保留 2s 轮询 |
| git 操作 | 先保留 `git` 子进程，避免 `git2` 输出差异 |
| 看台 GUI | `eframe` + `egui`，原生、无 Chromium |
| 桌宠窗口 | `winit` + `softbuffer` 或 `eframe/egui` |
| 托盘 | `tray-icon` |
| 图像预览 | `image` |
| 打开浏览器 | `webbrowser` |
| 语音 | `windows` crate 调 SAPI `ISpVoice`，备选 `tts` |
| CLI | `clap` |
| 日志 / 错误 | `tracing` + `thiserror` / `anyhow` |

计划中的 Rust 工作区：

```
Super Agent/rust/
├─ sa-proto/
├─ sa-client/
├─ sa-hub/
├─ sa-board/
├─ sa-pet/
├─ tools/
├─ docs/
└─ Cargo.toml
```

API 契约先定义：
- `GET /api/health`
- `GET /api/tasks`
- `GET /api/deliverables`
- `GET /api/runs`
- `GET /api/batches`
- `GET /api/turns`
- `GET /api/events` SSE

SSE 事件信封：`{ seq, ts, type, data }`；支持 `Last-Event-ID` 补发；保留最近 500 条。
兼容层目标：旧看台和桌宠可临时零改动接上新后端。

---

## 8. 已完成事项

- [x] 对 Super Agent 与 Harness AI 做过代码规模统计与 Rust 重写评估。
- [x] 用大白话解释过风险与结论。
- [x] 回答过“前端改完后端后能否直接插上”的问题：接口不变则可，接口变则需适配层或重写前端。
- [x] 写出完整计划文件：`Super Agent/PLAN-super-agent-rust-rewrite.md`。
- [x] 明确本次只写计划，未删除 Harness、未改代码。

---

## 9. 待确认事项

1. **Harness 删除时机**：用户原话是“整合后彻底删除”；计划建议在合并验收和 Rust 并行测试通过后再删除。需要确认是“合并后立即删”还是“验证后删”。
2. **看台 UI 框架**：计划推荐 `egui` 原生 GUI；用户尚未确认是否接受，还是想用 WebView / 其他方案。
3. **Cursor 交付物如何进入看台**：第 8 条“Cursor 对话交付物列在 Cursor 对话旁边”需要 Cursor 导出接口或人工录入；直接读取 Cursor 对话内容的能力待确认。
4. **旧前端是否保留**：计划建议旧看台/桌宠保留到 Rust 版本稳定；用户尚未最终确认。
5. **端口与并行运行方式**：新旧后端端口、数据目录是否共享、如何一键切回，待定。
6. **桌宠语音细节**：SAPI 中文音色、播报队列、静音开关、是否所有事件都念，待定。
7. **实际 UI 设计**：用户明确 UI 后期再改；当前只做功能原型。

---

## 10. 后续行动建议

1. 确认计划后，先做 **Phase 1**：生成 `MERGE-MANIFEST.md`，把 Harness 定义性内容复制进 Super Agent，不立即删除 `Harness AI/`。
2. Phase 1 验收通过后，开始 **Phase 2**：写 `rust/docs/api-contract.md`，建立 Rust workspace 骨架。
3. 后端契约稳定后，同步开发 `sa-board.exe` 与 `sa-pet.exe` 原型。
4. 新旧系统并行测试；429、断线、DSH 不可用、Cursor 新对话规则都要实测。
5. 全部通过后，再切换默认流量、归档旧代码、执行 Harness 删除。

---

## 11. 关键文件路径

- 新计划：`Super Agent/PLAN-super-agent-rust-rewrite.md`
- 既有评估：`Super Agent/reports/rust-rewrite-assessment-2026-12-20.md`
- Super Agent 需求：`Super Agent/需求文档.md`
- Super Agent 契约：`Super Agent/PMO/契约与验收.md`
- Harness 规则源：`Harness AI/rules/harness.mdc`
- 项目入口规则：`.cursor/rules/harness.mdc`
- Harness 合并候选：`Harness AI/README.md`、`Harness AI/modes/harness/`、`Harness AI/state/`、`Harness AI/skills/`、`Harness AI/config/`、`Harness AI/scripts/`

---

## 12. 一句话结论

**换外面的壳，不换大脑；先合并 Harness 有用定义，再绿地重写 Rust 后端，最后用 Rust 看台和桌宠替换旧前端。Harness 目录的彻底删除放在验证和备份之后；Cursor 建立 Agent 必须新开对话；DSH 优先，旧系统留作回滚。**
