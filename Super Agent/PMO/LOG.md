# 项目日志 LOG

格式：每条 = 时间 + 做了什么 + 走到哪 + 还差什么 + 新问题。只追加，不改旧条目（更正写新条目并注明"更正"）。

---

## 2026-12-19 17:05 · I-010 定案 + 桥重启 + 语音实测链路

- 用户拍板：桌宠定 WPF 浮窗版（`pet-win.ps1`）。Case B 作废；Rust 重写评估过（内存省约 10 倍，114MB vs 15–40MB），成本 1–2 天 + 工具链依赖，弃用。
- DSH 关闭后重启 8788 桥（新代码生效，429 透传上线）；/health ok。
- 语音链路实测：起一条 mock 交付任务触发桌宠气泡+播报；SAPI 单句直测命令已给用户。音色主观验收留用户。
- 问题池：I-010 关闭；剩 E4（刻意延后）与存量小项。

---

## 2026-12-19 16:50 · P2 推进：C2 DshAdapter 落地（含深度评审回合）、Hub 三小口子、D4 语音

- 派发矩阵生效后首轮实战：执行全部走 `-p doubao`（high），代码评审走 `-p deepseek`（max）。
- C2 DshAdapter（完成）：`run_worker.py` 新增 text-only `DshAdapter`（Anthropic Messages → 直连桥，`POST /v1/messages`，交付物落盘模式，与 api 适配器同口径），注册进 `ADAPTER_REGISTRY`，支持 `--adapter dsh` 与任务字段「执行器：dsh」。实测：假文任务经桥→deepseek-v4-1，usage 195/160、163/108、153/89 三轮全通。
- 深度评审回合（DeepSeek V4.1 max）：对 DshAdapter 独立评审，首行判 FAIL，给出 8 条问题；核实 6 条属实（桥把所有上游错误压成 502 导致 429 重试死代码、客户端 300s < 桥 600s、usage 残留、Timeout 误报为"桥未启动"、stop_reason=max_tokens 截断当成功、围栏剥离前判空）。全部修复（T9）：桥对 429 透传状态码与 Retry-After；适配器重试生效、超时对齐 600s、状态入口重置、异常分类收口、截断拒收、目录交付物防御；桩测 a/b/c 三场景通过 + 真桥回归通过。**注意：429 透传要等桥进程重启才生效**（当前 8788 桥为旧代码，未擅动用户 DSH 会话）。
- Hub 三小口子（完成）：`GET /api/batches` + 看板「批次」折叠区（7 条批次可用）；启动打印 pid、端口占用退 3 并给排查命令；`--log-file` 5MB 轮转（.1/.2/.3）。8770 已切新代码。
- D4 语音（代码完成，音色待人耳）：`pet-win.ps1` 加 SAPI 异步播报 + 右键静音切换 + `-Mute` 参数；本会话无音频引擎，静默降级验证通过；新实例已替换运行中旧桌宠。
- I-013 追加：`WindowsApps\python.exe` 是转发 stub，会再拉起真 python 子进程——杀父不杀子，需按 CommandLine 找真身。
- 走到哪：P2 = C2 完成 / D4 完成（人耳尾巴）/ E4 未做（刻意）；全局 28 条：完成 27、未做 1，≈96%。

---

## 2026-12-19 16:20 · 深度思考默认拉满（派发侧）

- 用户偏好落地：执行类任务用 doubao-2.2-turbo + `model_reasoning_effort="high"`（写入 `~/.codex/doubao.config.toml`）；深度推理/评审类用新增的 `-p deepseek`（DeepSeek-V4.1，`model_reasoning_effort="max"`，`~/.codex/deepseek.config.toml`）。
- lane 同步：`lanes/doubao-turbo` = high、`lanes/doubao-lite` = medium。
- 实测：预热后两 profile 各跑一条 codex exec 探针，doubao 回 `OK-DOUBAO-HIGH`（带 reasoning 轨迹）、deepseek 回 `OK-DEEPSEEK-MAX`（reasoning tokens 24），均 exit 0。deepseek 在 codex 侧走方舟 responses 接口，会出现 "Model metadata not found" 警告，无功能影响。
- sa-subagent skill 已更新派发矩阵：执行→doubao/high，评审与疑难→deepseek/max；机械任务可临时 `-c model_reasoning_effort="medium"` 降档省 token。

---

## 2026-12-19 16:00 · P1 清零：对话回放、存储抽象、桌宠浮窗、I-008 收口

- 模式：Cursor 作调度与验收（sa-subagent），实现全部派给 Codex 侧 doubao-2.2-turbo（`codex exec -p doubao --json`，四轮派发均有 JSONL 审计），本侧独立复核后才算数。
- D5 对话查看与回放（完成）：排查发现 `/api/turns` 后端其实早已落盘（`turns.py` + 路由，收官文档信息滞后），真正缺的只有前端。给 `index.html` 详情面板加「详情/轨迹」双 tab：assistant 气泡、可折叠思考过程、工具调用等宽块+exit 徽章、usage 与未知事件计数、加载/失败/无事件三态。实测 labcompare·T01 渲染 10 条轨迹（tool/reasoning/assistant 混排，usage 输入 47,614 / 输出 600）。
- E2 存储抽象（完成）：`store.py` 新增 `StorageBackend` ABC，`FileStore` 继承；新增启动快照式 `MemoryStore` 与 `create_storage('file'|'memory')`；`server.py` 加 `--storage`（非法值退出码 2）。实测 file/memory 两种后端 `/api/tasks` 数据一致（23 任务 / 32 runs / 逐元素相等）。`run_worker.py` 加 `ADAPTER_REGISTRY` + `register_adapter()`，`ADAPTERS` 保留为别名，报错可选列表改动态。
- I-008 运行中状态（关闭）：worker 启动即原子写 `*_running.json`（try/finally 保证清理），store 把 running 最高优先级映射「进行」。独立复测状态轨迹 `absent → 进行 → 交付`，零残留。
- D3 桌宠常驻壳（完成最小版）：新增 `hub/pet-win.ps1`（WPF 置顶透明小猫浮窗，`assets/cat.gif` 逐帧动画 + 静态帧/emoji 兜底，可拖动，10s 轮询 Hub，交付/打回气泡队列，双击开看板）。实跑验证：窗口 180x180 可见，pid 8044 每 10s 建立一次 TCP 连接。方案冲突 I-010 转为占位决策（见 ISSUES）。
- 事故与陷阱：8770 被 14:08 的陈旧 Hub 进程占用且静默拒绝新实例，`/api/turns` 看似 404——实为旧代码在服务；已停旧进程重启并记 I-013。
- 走到哪：P1 8/8 = 100%（D3 为最小版）；全局 28 条：完成 25 / 部分 2（C2、D4）/ 未做 1（E4）= 93%。
- 还差什么：P2 三条（C2 直连桥 provider 只需 `register_adapter("dsh", ...)` 加一个类；D4 语音人耳验收；E4 刻意延后）。看板 `batch_*.json` 无入口、Hub 无日志轮转仍挂账。
- 派发成本：T2（run_worker+store 改造）单轮 input 204.9 万 token（cached 197.6 万、output 3.3 万），深度会话时留意重读开销。

---

## 2026-12-19 05:50 · DeepSeek-V4.1 深度思考默认拉满

- 做了什么：桥改为默认开思考（`ARK_BRIDGE_THINKING` 默认 `on`）、默认档位 `max`（`ARK_REASONING_EFFORT`）、缺省 `max_tokens` 抬到 32768（`ARK_MAX_TOKENS`），并把 `reasoning_content` 默认透传成 Anthropic `thinking` 块（含流式 `thinking_delta`，可用 `ARK_BRIDGE_REASONING=none` 关闭）。DSH 配置 `thinking: disabled → enabled`，备份 `dsh/backup/cordis.patch.yml.20261219-thinking.bak`。
- 实测参数：`reasoning_effort` 取值受方舟校验，合法集为 `minimal/low/medium/high/max`，非法值返回 400；`thinking.budget_tokens` 传 1024/8192/32768/65535 无差异，判定被忽略。
- 档位对比（12 球天平题，`max_tokens=4096`）：`low` 推理 2,858 token、`high` 3,238、`max` 4,096（吃满预算、正文为空）。结论：`max` 必须配足 `max_tokens`。
- 透传验证：非流式 `[thinking(155 字), text]`；流式 `thinking_delta` 42 次 → `text_delta` 9 次，块序正确；DSH 界面实测答出 `391`（`用量 44.9K tok`）。
- 顺带修：客户端请求头里的占位凭据（如调试脚本的 `x-api-key: local`）原先会被当 Key 发上游，报误导性的 401；现在只采信 `ark-` 开头的值，否则回落本机配置。
- 遗留：`dsh_call.py` 抽取器对极短答案（纯数字）会漏，界面已显示但 CLI 判失败；`max` 档遇到难题会吃满预算导致正文为空。
- 风险：DSH 会话实测累计 899K token（含历史重发），默认拉满后单轮成本上升，长会话需留意。

---

## 2026-12-19 05:10 · DSH 通道实测结论 + 仓库公开

- DSH 桥（`Super Agent/dsh/ark_bridge.py`）实测可用：`_bridge_test.py` 非流式 / 流式 / 工具调用全过（`tool_use` + `input_json_delta`，`stop_reason=tool_use`）；直连桥 `17×23` → 1s、10 input tokens、答案 391。
- 走 DSH 界面的 `dsh_call.py` 不好用：两次分别 155s / 185s，单次输入 44,488 / 44,734 tokens（每轮重发 52–54 条消息 + 59 个工具定义）；第一次答案已到但撞默认 timeout，第二次 `out=1` 后客户端断开、桥抛 `ConnectionResetError` 且进程归零需重启。
- 结论：C2 只做「直连桥作为第 4 个 provider」，不把 UI 驱动通道接进调度循环。
- 发布：`Super Agent/` 与 `.gitignore` 白名单改动已推送到 `SuperThomasTao/Project-Managing`（PUBLIC，commit `25379aa`，46 个文件）。已排除且远端复核 404：`dsh/API密钥.md`、`dsh/backup/`、`lanes/`、`probe/*.jsonl`、`probe/lab*`、日志与截图。
- 网络备注：`github.com:443` 的 git 传输当时连续超时（`curl` 20s 0 字节），`api.github.com` 与 SSH 22 正常；重试第三次成功。为此生成过一把本地 SSH 密钥 `~/.ssh/id_ed25519_github`，未注册到 GitHub，可删。
- 新问题：仓库为 PUBLIC，PMO 文档与需求文档随之上公开；如需私有需另建仓库后转移。

---

## 2026-12-19 03:55 · DSH 走 DeepSeek + CLI 通道打通

- 做了什么：
  - 桥默认模型改 `deepseek-v4-1-flash-261214`（DeepSeek-V4.1-Flash）；`/api/v3/models` 证实该模型在本 Key 上 200 可用。
  - 桥加模型解析：请求里的 `model` 命中白名单（doubao-2.2-turbo / doubao-2.1-lite / deepseek-v4-1-flash / coze-2-2-turbo）就用它，否则回落默认；`deepseek-flash` 等旧 id 走别名。这样 DSH 界面选哪个就是哪个。
  - 新写 `dsh_call.py`：命令行调 DSH 一次对话。自带启动桥、带 `--remote-debugging-port=9222` 拉起 DSH、CDP 点输入框 → 写文本 → 点「发送消息」→ 等 `bridge.log` 出现 `done` → 抽取回复打印。
  - 开机自启：`Startuprk-bridge.lnk`（pythonw 跑桥，默认 DeepSeek）。
- 关键证据：
  - `python dsh_call.py "只回答：3 加 4 等于几？"` → `3 加 4 等于 7。`
  - 桥日志：`stream model=deepseek-v4-1-flash-261214 msgs=12 tools=59` → `done stream ... in=22309 out=10`
  - 直连桥指定 `doubao-seed-2-2-turbo-261215` → 200 且返回该模型，说明按请求选模型生效。
- 踩过的坑（都写在 `dsh/README.md`）：CDP 要 `suppress_origin`；回车不发送、要点 `button[aria-label*="发送"]`；界面卡在插件市场要用 `Page.navigate` 回 `dsh-app://app/`；判定结束看桥日志而不是页面稳定性。
- 还差什么：C2 尚未接进 `run_worker.py` 适配器层；D5 对话回放、E4 远端手操。

---

## 2026-12-19 01:15 · DSH 接火山方舟：本机协议桥打通（C1 完成）

- 背景：DSH Desktop 已装（`D:\Deepseek Harness\DSH Desktop`，Electron + Cordis 插件体系）。它的 `llm-deepseek` 插件只认 Anthropic Messages。
- 实测：方舟 `/api/v3/messages` 与 `/api/v3/anthropic/v1/messages` 均 404 → 必须本机转协议。
- 做了什么：
  - 新写 `Super Agent/dsh/ark_bridge.py`（零依赖，`127.0.0.1:8788`）：Anthropic Messages → 方舟 OpenAI；含 SSE 事件翻译（`message_start` / `content_block_delta` / `tool_use` 的 `input_json_delta`）、tools / tool_result / tool_choice、图片 base64 内联。
  - 改写 DSH 的 `profiles/desktop/cordis.patch.yml`：`baseURL: http://127.0.0.1:8788`、模型换成豆包、`thinking: disabled`、`maxTokens: 32768`。原配置备份到 `Super Agent/dsh/backup/`。
  - 新增 `API密钥.md`（你填 Key）+ `apply-key.ps1`（校验 → 写 `.credentials.yaml` → 重启桥）+ `start-bridge.bat`。
- 关键证据：
  - 非流式：`200`，`content:[{type:text,text:"桥接成功"}]`，usage 51/3。
  - 流式：`200`，10 个 Anthropic 事件按序出现。
  - 流式工具调用：`tool_use` 块 + `input_json_delta` 拼出 `{"city": "北京"}`，`stop_reason=tool_use`。
  - `apply-key.ps1` 实跑：校验 `HTTP 200` → 写凭据 → 桥重启 → `/health` `key_present: true`。
- 走到哪：C1 完成；全局 28 条 → 完成 22 / 部分 3 / 未做 3 = 84%。
- 还差什么：等你在 `Super Agent/dsh/API密钥.md` 填 Key；C2（DshAdapter 进 Harness）仍未做；D5 对话回放、E4 远端手操。
- 新问题：I-012（协议不兼容，已用桥规避；桥无鉴权、thinking 丢弃、图片内联）。

---
---

## 2026-12-19 00:43 · P0 收官：B3 真双 lane 并行 + D2 diff 预览

- 做了什么：
  - 建独立 git 仓库 `probe/labpargit`（不碰主仓库），两条 `隔离：on` 任务分别跑在 `doubao-lite` / `doubao-turbo` 两个 lane。
  - 修 `run_parallel` 把 `.env` 的 `WORKER_BACKEND=api` 强推给子进程的缺陷：父进程不再替子进程指定执行器。
  - 修隔离任务产物丢失：`collect_artifacts` 原先在 `finalize_isolation`（已删 worktree）之后调用，改为清理前采集。
  - D2：`/api/diff` + 看板「文件 / diff」tab，diff 按增删着色；补窄屏断点。
- 走到哪：**P0 11 项全完成 = 100%**；全局 28 条：完成 21 / 部分 3 / 未做 4 = 80%。
- 关键证据：
  - `runs/labpargit/batch_20261219_003726.json`：`workers=2`，`T01 lane=doubao-lite pass`、`T02 lane=doubao-turbo pass`，两条独立 worktree，`merged=true` 两次，产物 `p1.txt=P1`、`p2.txt=P2`，merge `dd84b5a`。
  - 复跑 `runs/labpargit/T01_20261219_004201.json`：`artifacts` 带 `out/p1.txt`（7 B，sha `f9587ec159af82f0`）。
  - diff 实测：`@@ -1 +1,2 @@` 与 `+P1-extra-line`，看板同屏着色。
- 新问题：无新增。

---
---

## 2026-12-18 23:55 · A3 按需预热落地（P0 就绪 82% → 91%）

- 做了什么：新增 `ArkWarmup`，在 Codex 派发前按几何阶梯喂体积。目标 = Codex 基线 `HARNESS_CODEX_BASELINE_TOKENS`（默认 20,000）+ 估计输入（2 字符/token）；同 lane 10 分钟内复用热窗口（`lanes/<lane>/.warmup` 标记，`HARNESS_WARMUP_TTL`）；`HARNESS_WARMUP=off/always` 可开关。预热失败不阻塞派发。
- 走到哪：P0 完成 9 / 部分 2 / 剩 0 → 91%。
- 关键证据：
  - 冷窗口直跑 `runs/labcodex/T02_20261218_235515.json`：`[warmup] 8 档 / 8 次，目标 40,616 字符，末档 200，耗时 11,881ms` → 紧接着 `codex exit=0`，`input 19,396 / cached 11,888`，无 429，未跑任何人工预热。
  - 审计新增 `warmup_requests=8`、`warmup_tokens=20,357`。
  - TTL 复验：第二次调用输出「窗口还热（30s 前预热过，TTL 600s），跳过」。
- 顺带修掉：lane 缺省值取 `lanes.json` 中第一个启用的 lane，不再是硬编码 `doubao`。
- 新问题：无。

---
---

## 2026-12-18 23:25 · P0 续做：A6 分流落地

- 做了什么：实现 `route_adapter()`，按任务是否声明 `目标文件`／`工具`／`隔离：on` 分流：文本走 `api`，文件类走 `codex`；`--adapter` 显式指定优先；`HARNESS_ROUTE=off` 可退回旧行为。审计新增 `routed_by` 字段。
- 走到哪：P0 就绪 73% → 82%（P0 完成 8 / 部分 2 / 剩 1）。
- 关键证据：
  - `--plan` 验证：T01（无目标文件）→ `api`；T02（有目标文件）→ `codex`。
  - 真跑 `runs/labroute/T01_20261218_232255.json`：走 `api`，`prompt 170 / completion 54 / total 224`，`verify_rc=0`。
  - 对照：同规模任务走 codex 单次输入 19,533 token。分流后文本任务 token 降约 87 倍。
- 还差什么：A3 按需预热（1 天）、B3 真双 lane 并行实跑（0.5 天）、D2 diff 预览（0.5 天）。
- 新问题：I-010（桌宠有两套方案并存）、I-011（分流改变默认行为，`api` 适配器要求 `交付物：`）。

---
---

## 2026-12-18 23:10 · 上下文复核（用户要求）

- 重读 `Super Agent/` 与 `MD/Super Agent/` 两棵树，共 4 份 MD 与 20 个实现文件。
- 发现：`MD/Super Agent/Codex桌宠调研与自定义方案_20261218_1812.md` 已定案「Case B：独立 Electron 浮窗 + Codex 原生 hooks（`Stop`/`SubagentStop`）触发 + 历史面板 + TTS」，与我写的 `hub/pet.ps1`（轮询 Hub）是两条不同路线。记为 I-010。
- 确认：`Harness AI/.env` 里已有第二把 Key `ARK_API_KEY_2.2TURBO`，探针 4/4 成功，无需再补。
- 确认：DSH 未安装不影响 P0，C1/C2 属 P1/P2。

---
---

## 2026-12-18 21:10 · S2–S6 一次性推进 + 独立评审闭环

- 做了什么：S2 执行器、S3 看板、S4 并行闸门、S5 桌宠、S6 封装全部落地；派 Codex 对新增代码做独立缺陷评审，逐条自查后修掉 11 条。
- 走到哪：S1–S4 完成，S5 90%，S6 85%。
- 关键证据：
  - `codex exec -p doubao` 真实任务 `T01` 通过，`runs/labcodex/T01_20261218_204046.json`：`exit=0`、`input 19,533`、`output 287`、`verify_rc=0`、产物 sha256 `bfbdba283258eb42`。
  - 第二条 lane 独立认证：`CODEX_HOME=lanes/doubao-turbo` + `-p doubao-turbo` 返回「你好」（8,187 tokens）。
  - Hub `/api/tasks` 返回 15 条真实任务、`runs_total=22`；`/api/deliverables` 能读到 `out/probe_ok.txt`。
  - 并行：`--parallel 3` 遇未隔离任务自动降串行并告警；`labparallel2` 三条任务全通过，批次 `batch_20261218_210821.json`。
  - `install.ps1` 五步全过，`lanes/versions.json` 记录 codex-cli 0.178.0 / Python 3.15.2 / Node v26.13.0。
- 修掉的缺陷（Codex 评审 → 自查确认 → 逐条修）：
  1. 并行勾选互相覆盖 → `tick_task` 加跨进程 `file_lock`。
  2. 未隔离任务并行共用工作树 → `run_parallel` 检测到未隔离自动降为串行。
  3. lane 未注入 `CODEX_HOME` 且 `--api` 覆盖 `--lane` → 注入 lane 家目录，显式 `--lane` 优先。
  4. `gen_lanes` lane 名可路径穿越 → 白名单正则 + 拒绝 `..`。
  5. Hub 非回环无 token 暴露 → 拒绝启动（exit 2）。
  6. token 写入访问日志 → 日志只记 path。
  7. 非对象 JSON 打挂聚合 → `isinstance` 过滤。
  8. `limit=abc` 中断请求 → 兜底 100 并夹在 1..1000。
  9. `--parallel N` 实际串行 → 每 lane 并发槽默认取 N。
  10. 批次记录混进 runs → 跳过 `batch_*.json`。
  11. `.env` 值含 `#` 被截断 → 只在空白后的 `#` 处截断。
- 新问题：I-008（运行中任务显示为待派）、I-009（TASKS.md 带 BOM 首行任务丢失，已修）。

---
---

## 2026-12-18 20:52 · S4 先决：BOM 与脚本编码坑

- 现象：`powershell -File` 执行含中文的 `.ps1` 报解析错误（按 ANSI 读）；`Set-Content -Encoding utf8` 写出的 TASKS.md 带 BOM，导致首行任务匹配不到。
- 处置：三个 `.ps1` 统一加 UTF-8 BOM；`read_text()` 改 `utf-8-sig`。
- 结论：Windows 下"UTF-8 无 BOM"的约定只管 Python 侧，PowerShell 5.1 必须带 BOM，两者要分开处理。

---
---

## 2026-12-18 20:40 · S1 启动

- 做了什么：建 PMO 骨架（计划/Sprint、STATUS、LOG、ISSUES）；确认 `Super Agent/PMO` 此前为空目录。
- 走到哪：S1 进度 40%。
- 还差什么：探针重跑、容量结论、契约与验收文档。
- 新问题：I-001（探针 PowerShell 累加 bug）、I-004（缺数据契约样例）。

---
---

## 2026-12-18 20:20 · S0 收尾 + 计划理解复核

- 做了什么：派 Codex 读六阶段计划并复述；逐条比对读法。
- 走到哪：S0 完成。
- 关键发现：Codex 一次读出 8 处多解、6 处它会做得不一样。裁定 4 条我错它对：
  1. lane 不该与 Key/profile/CODEX_HOME/worktree 绑定（→ I-003）
  2. schema 应在 S1 冻草案，不是 S6 才冻结（→ I-002）
  3. 探针应用临时隔离 `CODEX_HOME`，不污染日常
  4. "失败即停" = 停止领取新任务，不强杀 in-flight
- 还差什么：把四条裁定回填到文档。
- 证据：`probe/codex-understanding.md`、`probe/codex-understanding-events.jsonl`，`codex exec -p doubao` 退出码 0。

---
---

## 2026-12-18 19:00 · 对标与规模评估

- 做了什么：查 Vibe Kanban 官网与实际界面截图、DSH 文档、`codex agents` / `remote-control` 能力；估算工程量与内存占用。
- 结论：看板重合度 80%，但 Vibe Kanban 2026 日落；用户决定自建。规模 2,500–4,000 行；Hub 常驻 40–80 MB；磁盘大头是 worktree 仓库副本。
- 新问题：DSH Python SDK 不支持 Windows，S5 之后 C1 验证只能走 CLI 无头。

---
---

## 2026-12-18 18:30 · 独立评审派工

- 做了什么：派 Codex 独立评审两份文档，产出 40 条缺口。
- 采纳 8 条，否掉 2 条（"sqlite 争锁"证据不足被它自己纠正；"预热可能是错觉"降级为待验证）。
- 证据：`probe/codex-review.md`，用量 input 114,494 / cached 51,624 / output 12,546。

---
---

## 2026-12-18 18:00 · S0 立项完成

- 产出 `Super Agent/需求文档.md`（25 条需求，六域 A–F）与 `Super Agent/Codex-CLI接入评估_20261218_0341.md`（限流双墙、三方案效力、能力盘点、DSH 结论、云服 8 条接口预留）。
