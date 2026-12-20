# Super Agent 全栈 Rust 改写评估（含 Harness AI 全量重写边界）

- 日期：2026-12-20
- 性质：只读调研，未改动任何代码
- 目标：评估把 Super Agent 全栈改用 Rust 的难度，并给出 Harness AI 全量重写的粗略边界
- 结论口径：本文所有工时都是「单人、熟悉 Rust 且已读过现有代码」的粗估；每条估算都写明假设；**「能编译」一律不等同「能替代」**

---

## 0. 方法说明

1. 用 `Get-ChildItem + Measure-Object -Line` 逐文件统计行数（`lanes/` 下 vendored skills、`probe/` 与 `dsh/_*.py` 实验脚本单列，不计入生产面）。
2. 逐文件阅读后端与脚本，标注模块边界、运行时依赖、硬编码平台假设。
3. 阅读 `需求文档.md`、`PMO/00-计划与Sprint.md`、`PMO/STATUS.md`、`PMO/契约与验收.md`、`Harness AI/scripts/run_worker.py`，确认契约边界。
4. 以「行为等价」而非「语言等价」作为工作量基准——重点是那些用注释记录下来的踩坑修复，重写时极易丢失。

---

## 1. 代码规模与模块边界

### 1.1 生产面文件清单（逐文件行数）

| 层 | 文件 | 行数 | 运行时/依赖 |
|---|---|---|---|
| Hub 后端 | `Super Agent/hub/server.py` | 335 | Python stdlib（http.server / SSE / 线程） |
| Hub 后端 | `Super Agent/hub/store.py` | 445 | Python stdlib + `git` 子进程 |
| Hub 后端 | `Super Agent/hub/turns.py` | 113 | Python stdlib（JSONL 解析） |
| Hub 前端 | `Super Agent/hub/index.html` | 352 | 原生 JS / EventSource |
| 桌宠 | `Super Agent/hub/pet.ps1` | 109 | PowerShell + WinForms + System.Speech(SAPI) |
| 桌宠 | `Super Agent/hub/pet-win.ps1` | 373 | PowerShell + WPF + GIF 逐帧 + SAPI |
| DSH 桥 | `Super Agent/dsh/ark_bridge.py` | 551 | Python stdlib（Anthropic↔OpenAI 协议 + SSE） |
| DSH 桥 | `Super Agent/dsh/dsh_call.py` | 231 | Python + `websocket-client` + CDP 驱动 DSH 桌面 |
| Codex 脚本 | `Super Agent/codex/ark-warmup.js` | 49 | Node（预热阶梯，`fetch`） |
| Codex 脚本 | `Super Agent/codex/gen_lanes.py` | 118 | Python stdlib（生成 TOML/auth.json） |
| Codex 脚本 | `Super Agent/codex-doubao.cmd` | 12 | CMD 封装 |
| 安装/启动 | `Super Agent/install.ps1` | 65 | PowerShell（同步 + 生成 + 自检） |
| 安装/启动 | `Super Agent/hub/start.bat` | 10 | CMD |
| **合计** | | **2763** | |

### 1.2 分层汇总

| 模块 | 行数 | 备注 |
|---|---|---|
| Hub 后端（server+store+turns） | 893 | 纯 HTTP/文件聚合，无外部服务 |
| Hub 前端（index.html） | 352 | 单文件，可原样保留由 axum 静态托管 |
| 桌宠（pet.ps1+pet-win.ps1） | 482 | 平台强相关：WinForms/WPF/SAPI |
| DSH 桥（ark_bridge+dsh_call） | 782 | 协议翻译 + UI 自动化，最脆 |
| Codex 脚本（warmup+gen_lanes+cmd） | 179 | 薄封装，逻辑不重 |
| 安装/启动 | 75 | 平台编排 |

> 结论：真正有「逻辑密度」的是 **Hub 后端 893 + DSH 桥 782**（合计 1675 行），占生产面 61%。桌宠 482 行里绝大多数是 UI 样板。

### 1.3 未计入生产面的部分（不建议进改写范围）

| 类别 | 位置 | 规模 | 处置 |
|---|---|---|---|
| vendored skills | `Super Agent/lanes/*/skills/.system/**` | ~6000 行（两 lane 各一份） | 第三方资产，随 Codex 更新，绝不手改/重写 |
| 探针脚本 | `Super Agent/probe/*.py/.ps1` | ~390 行 | 一次性实验，用完即弃 |
| DSH 实验脚本 | `Super Agent/dsh/_*.py` | ~450 行 | CDP 调试残留，非生产 |

### 1.4 依赖边界（改写必须绕不开的外部物）

| 外部依赖 | 被谁调用 | 是否可 Rust 化 | 说明 |
|---|---|---|---|
| **Harness AI/scripts/run_worker.py**（2036 行） | 调度/契约层，Hub 读它的 `runs/*.json` 与三件套 | **不应改**（见 §4） | 契约冻结：`SPEC/TASKS/PROGRESS`、`验收：` 门禁、`runs` 字段 |
| **Codex CLI**（`codex exec --json`） | `CodexAdapter` | 不可改 | 外部进程，Rust 只能继续 `Command` 调用 |
| **DSH Desktop**（`@deepseek-ai/dsh`，预览版） | `dsh_call.py` 走 CDP 驱动 UI；`ark_bridge.py` 做协议桥 | 不可改 | 预览版破坏性变更频繁（需求 R5/NG3） |
| Python / Node / PowerShell+.NET / websocket-client | 当前运行时 | 改写后可消减 | 这是「改 Rust」唯一实打实的收益：单二进制、少运行时 |

### 1.5 关键平台假设（改写时容易踩的隐雷）

- **Windows 优先**（F2）：路径、UTF-8 无 BOM、`apply_patch` 禁用、WPF 透明置顶窗、SAPI 中文音色选择。
- **SSE 语义**（`server.py`）：`seq` 单调、`Last-Event-ID` 补发、15s ping、500 条环形缓冲。
- **桥的隐性修复**（`ark_bridge.py` 注释里写明，重写最易丢）：
  - 图像块必须转 `image_url` 保留，否则 `read_image`/CUA 截屏被静默丢弃；
  - `output_config.effort` 映射到 `reasoning_effort`（UI 选 High 才生效）；
  - 429 透传 `Retry-After`（同步/流式双分支）；
  - 只采信 `ark-` 前缀凭据，避免占位串误报 401。
- **文件监听**（`server.py`）：用 `mtime+数量` 做 `snapshot_signature` 轻量变更检测，2s 轮询。

---

## 2. 三种改法的工作量与风险

> 通用假设：单人；已通读现有代码；目标平台 Win32；要求**行为等价**（同一份 `runs/*.json`、同一 SSE 契约、同一桥协议行为）；不含写单元测试之外的重构。人日按 5 天/周折算。

### 方案 A｜只改桌宠（pet.ps1 / pet-win.ps1 → Rust）

- **范围**：482 行 PowerShell（WinForms 托盘版 + WPF 浮窗版）→ Rust 单二进制。轮询 `GET /api/tasks`、状态灯/气泡、GIF 逐帧动画、置顶透明窗、SAPI 中文播报、右键菜单（打开看板/静音/退出）。Hub 与其余全部不动。
- **工作量**：**约 1 周（5–7 人日）**
  - 窗口+托盘+GIF 逐帧：2–3 人日（WPF 的 `GifBitmapDecoder` 逐帧要换成 `gif`+`image` 手动解码 + 定时换帧）
  - 轮询+状态派生+气泡队列：1 人日
  - SAPI 中文播报（`tts` 或 `windows` crate 调 `ISpVoice`，含静音开关）：1–2 人日
  - 打包/自启/边界（DPI、多屏、GIF 缺失回退 emoji）：1 人日
- **风险**：
  - GIF 逐帧动画 + 透明置顶窗在纯 Rust 里是体力活，`winit`/`tao` + `softbuffer` 或 `egui` 都有坑；**「窗口能弹出」≠「动画/透明/置顶行为与 WPF 一致」**。
  - SAPI 中文音色枚举与 `SelectVoice` 的等价实现需要验证，否则「能发声」但音色不对。
  - 低风险、可回滚：桌宠是只读薄客户端，坏了不影响 Hub。
- **收益**：去掉桌宠对 PowerShell 执行策略的依赖，能做成开机自启单文件。

### 方案 B｜改 Hub + 桥（server/store/turns/index/ark_bridge → Rust）

- **范围**：893 行 Hub 后端 + 551 行桥 = 1444 行核心逻辑；`index.html`（352 行）**建议原样保留**由 axum 静态托管，不重写。
- **工作量**：**约 3 周（14–18 人日）**
  - Hub 后端（axum 重写 store/snapshot/batches/SSE/auth/git diff/日志轮转/内存存储）：6–8 人日
  - 桥（Anthropic↔OpenAI 双向、流式 SSE 增量翻译、图像块、tool_calls 索引映射、thinking、429 透传）：6–8 人日
  - 前端静态托管 + 端到端对齐（SSE 重连、`Last-Event-ID`、批次折叠）：2 人日
- **风险**：
  - **桥是最大风险点**：`ark_bridge.py` 的注释记录了一串已修复的静默丢数据 bug（图像块、effort 映射、429）。重写后「happy path 能通」不代表「图像/思考/工具调用/429 都等价」，需要真实回归矩阵（`dsh_call` + `probe/` 场景）。
  - `git_diff` 用 `git2` 与现网 `git` 子进程的输出要对齐（未跟踪文件「整份新增」的拼装、越界拒绝）。
  - 文件监听：用 `notify` 替换 2s 轮询要保证变更不漏、事件不风暴；否则看板状态会漂移。
  - SSE 契约（`seq` 单调、补发、ping）必须逐条复刻，前端不改也能跑。
  - 桥要保留 Windows 凭据路径（`%APPDATA%\dsh-desktop\...`）与 `ark-` 前缀采信规则。
- **收益**：Hub + 桥可打成一个静态二进制（前端内嵌），显著降低「Python + websocket-client」运行时负担，利于上云/分发。

### 方案 C｜Super Agent 全栈改 Rust

- **范围**：A + B 全部，再加 `gen_lanes.py`(118)、`ark-warmup.js`(49)、`dsh_call.py`(231)、`install.ps1`(65)、`codex-doubao.cmd`(12)、`start.bat`(10)，即生产面 2763 行全量。
- **工作量**：**约 5–6 周（25–30 人日）**，且**其中约 30% 属于「不该用 Rust 做」的部分**：
  - A（桌宠）+ B（Hub+桥）：4 周
  - `gen_lanes`（写 TOML/auth.json）：1–2 人日（可留 Python）
  - `ark-warmup`（预热阶梯 HTTP）：1 人日（可并入桥或留 Node）
  - `dsh_call`（CDP 驱动 DSH 桌面 UI，websocket + 点击/输入/抓屏）：2–3 人日，**强烈不建议 Rust 化**——它本质是对第三方预览版 UI 的脆弱自动化，价值低、维护成本高
  - `install.ps1`（Windows 安装编排、版本快照、自检）：**不建议 Rust 化**，PowerShell 是这块的原生工具
- **风险**（叠加 A、B 全部风险，外加）：
  - 用 Rust 重写 `install.ps1`/`dsh_call` 是纯负收益：把「平台原生脚本 + 第三方 UI 自动化」塞进二进制，编译通过也难维护。
  - 工作量与收益严重不成比例：真正难的是桥的协议等价与 Harness 契约，而非语言。
  - 一旦中途引入双实现（Rust 与 Python 并存），审计 `runs/*.json` 的字段来源会更难追。

### 附｜Harness AI 全量重写边界（粗估，且不建议）

- **范围**：`Harness AI/scripts/run_worker.py`(2036) + `API Management/server.py`(387) + `index.html`(404) + `check_ui.py`(46) + `mcp_client.py`(138) + `draft_tasks.py`(148) + `verify.ps1`(27) + 两个 `_smoke_*.py`(56) ≈ **3242 行代码**，再加 config/templates/modes 约 388 行配置文档。
- **内容密度**：适配器注册表（mock/api/cli/codex/dsh）、双模型评审、worktree 隔离（`git worktree` 建/合并/清理）、跨进程文件锁、按 lane 令牌桶 `LaneGate`、预热阶梯 `ArkWarmup`、注入分片 `shard()`（自动续传不丢内容）、env 加载、`--plan`、`--parallel` 失败即停。
- **粗估工时**：**约 8–10 周（40–50 人日）**。假设：行为完全等价、保留全部环境变量开关、保留 worktree/锁/令牌桶/预热/分片语义。
- **为什么不该做**：
  - 违反需求 `NG1`（不改 Harness 契约层）与 Sprint「关键决策：只加执行器，不改协议」。
  - `run_worker.py` 是**编排胶水**：它的价值在契约与流程，不在语言；Rust 化换不来性能（瓶颈在外部 CLI/HTTP）。
  - 契约一旦漂移，所有 `runs/*.json`、看板、审计、PMO 状态全部返工。

---

## 3. Rust crate 建议（仅选型，不写实现）

| 模块 | 建议 crate | 替换现有 |
|---|---|---|
| HTTP 服务/路由 | `axum` + `tower-http` | `http.server` 路由、静态托管 index.html、CORS |
| 异步运行时 | `tokio`（+ `tokio-stream`/`async-stream`） | 线程 + 轮询 SSE |
| 序列化 | `serde` + `serde_json`（+ `toml` 写 lane 配置） | `json`/手写 TOML 字符串 |
| HTTP 客户端 | `reqwest`（+ `rustls`） | `urllib.request` |
| SSE 编码/解码 | `axum::response::sse` + `eventsource-stream` 或手写 | 手写 `event:/data:` 分帧 |
| 文件监听 | `notify` | `mtime` 轮询 `snapshot_signature` |
| git diff | `git2`（或保留 `git` 子进程） | `subprocess git diff` |
| 桌面窗口/托盘 | `tray-icon` + `winit`/`tao`（透明置顶窗） | WPF/WinForms |
| 图像/GIF 逐帧 | `image` + `gif`（逐帧定时换帧） | `GifBitmapDecoder` |
| 语音播报 | `tts` 或 `windows` crate 直调 `ISpVoice`（SAPI） | `System.Speech` |
| 音频播放（若用 edge-tts 产 WAV） | `rodio` | `SpeakAsync` |
| CLI/参数 | `clap` | `argparse` |
| 日志/错误 | `tracing` + `thiserror`/`anyhow` | `print`/`LogSink` |
| 字节/HTTP 基础 | `bytes`、`http`、`mime` | 内建 |

> 说明：`rodio` 适合「播放已生成的音频文件」；若仍用系统 SAPI，则用 `tts`/`windows` 更直接。`notify` 换轮询要配套防抖，否则事件风暴。`git2` 换 `git` 子进程要补「未跟踪文件整份新增」「越界拒绝」两处现网特判。

---

## 4. 明确不值得改的部分

1. **调用 Codex / DSH 的外部进程**
   `codex exec --json`、`dsh_call.py` 的 CDP 驱动，本质是与外部进程/第三方 UI 交互。Rust 只能继续 `Command`/WebSocket 调用，改写不产生价值，反而丢失「已在 Python 侧调通的进程/超时/退避细节」。→ 保持外壳，用 Rust 只做「调用 + 解析回执」。

2. **Harness 契约层（`run_worker.py` 及其 `SPEC/TASKS/PROGRESS`、`验收：` 门禁、`runs/*.json` 字段、四个可选字段语义）**
   这是被 `需求文档` `NG1`、`契约与验收.md`、Sprint 关键决策三重冻结的边界。任何语言重写只要动到语义就是违约。→ **不碰**。

3. **DSH 预览版本身（`@deepseek-ai/dsh`）**
   需求 `R5`/`NG3` 明确只作候选通道、不进主链路。桥可以换语言，但**不要试图把 DSH 的能力内建进 Rust**，也不要把 `dsh_call` 的 UI 自动化当成稳定契约去重写。

4. **`lanes/*/skills/.system/**` 的 vendored 技能包**
   第三方资产，随 Codex 升级覆盖；重写=制造维护债。→ 原样保留。

5. **`install.ps1` 与 `*.cmd`/`*.bat` 启动脚本**
   Windows 安装编排的原生工具就是 PowerShell/CMD；用 Rust 重写是纯负收益。

---

## 5. 结论

### 5.1 推荐方案

- **首选：方案 A（只改桌宠）。** 唯一「改 Rust 有明显净收益且风险可控」的目标：桌宠是只读薄客户端（482 行，多为 UI 样板），改成单二进制后彻底摆脱 PowerShell 执行策略与多运行时依赖，坏了也不影响 Hub/桥/契约。
- **次选（有明确上云/分发需求时）：方案 B（Hub + 桥）。** 前提是先为桥建立「图像/思考/工具调用/429」回归矩阵，并把 `index.html` 原样静态托管，不重写前端。桥的协议等价是成败关键。
- **桥优先复用现网行为**：把 `ark_bridge.py` 注释里记录的每个修复都当作必须通过的测试用例，而非「编译过了就行」。

### 5.2 不建议方案

- **方案 C（Super Agent 全栈 Rust）—— 不建议。** 其中 `dsh_call`（CDP UI 自动化）、`install.ps1`、`*.cmd` 属于「不该用 Rust 做」，强行纳入是负收益；整体 5–6 周换来的是与 B 近乎相同的收益，却多背 30% 的无效重写。
- **Harness AI 全量重写 —— 明确不建议。** 违反 `NG1`，8–10 周投入换不到性能（瓶颈在外部），且一旦契约漂移，看板/审计/PMO 全线返工。

### 5.3 单人估算周数（汇总）

| 方案 | 单人估算 | 说明 |
|---|---|---|
| A 只改桌宠 | **≈1 周**（5–7 人日） | 单二进制桌宠，风险低 |
| B 改 Hub+桥 | **≈3 周**（14–18 人日） | 桥协议等价是主成本 |
| C Super Agent 全栈 | **≈5–6 周**（25–30 人日） | 含约 30% 不该 Rust 化的部分 |
| 附：Harness 全量重写 | **≈8–10 周**（40–50 人日） | 不建议；违反契约冻结 |

### 5.4 最大三个风险

1. **桥的协议等价（方案 B/C 的核心风险）。** `ark_bridge.py` 的静默丢数据修复（图像块、`output_config.effort`、429 透传、凭据前缀）在重写时极易丢失；「能编译、happy path 能通」不代表「图像/思考/工具调用/限流全等价」，必须用真实回归矩阵验收。
2. **平台行为等价（方案 A/B）。** WPF 透明置顶窗 + GIF 逐帧、SAPI 中文音色、`git diff` 未跟踪文件特判、SSE `seq`/补发/`ping` 语义——这些是「行为」而非「语法」，Rust 侧逐条复刻成本高、易被低估。
3. **契约漂移与双实现失控（方案 C/ Harness）。** 全栈改写期内容易出现 Rust 与 Python 双写，`runs/*.json` 字段来源难追；一旦触碰 `SPEC/TASKS/PROGRESS` 或 `验收：` 语义，看板/审计/PMO 全线返工。**守住契约层不动**是硬约束。

---

## 6. 验收自检

- [x] 报告含文件清单与行数依据（§1.1 逐文件行数，§1.2 分层汇总）。
- [x] 三种改法均给工作量与风险（§2 A/B/C）。
- [x] 附 Harness AI 全量重写边界粗估（§2 末）。
- [x] Rust crate 建议（§3，仅选型不写实现）。
- [x] 明确不值得改的部分（§4）。
- [x] 结论含推荐方案、不建议方案、单人估算周数、最大三个风险（§5）。
- [x] 每个估算都写明假设，且明确「能编译 ≠ 能替代」（§0、§2、§5.4）。
