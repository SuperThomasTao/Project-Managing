# 问题池 ISSUES

状态：Open / 处理中 / 已关闭。每条带发现时间、影响、处置。

---

## I-001 探针脚本 PowerShell 累加报错 · 已关闭

- 发现 2026-12-18 20:35 · 关闭 2026-12-18 20:34（v2 重写后重跑通过）
- 原因：`+=` 收到 PSObject；`curl -w "%{http_code}"` 把响应体混进状态。
- 处置：改 `Invoke-WebRequest` + `ArrayList`。结果见 `probe/RESULTS.md`。

## I-002 计划与自评审结论矛盾（schema 冻结时机）· 已关闭

- 发现 2026-12-18 20:20 · 关闭 2026-12-18 20:44
- 处置：S1 先出 `PMO/契约与验收.md` 冻结草案，S6 只做兼容扩展；`schema/*.json` 已落盘。

## I-003 lane 与 worktree 绑定过强 · 已关闭

- 发现 2026-12-18 20:20 · 关闭 2026-12-18 21:00
- 处置：lane = 凭据 + 并发槽；worktree = 任务级隔离。`_lane_pool()` 轮转分配，`run_parallel` 用隔离声明决定并发度。

## I-004 缺可直接实现的数据契约 · 已关闭

- 发现 2026-12-18 20:20 · 关闭 2026-12-18 20:44
- 处置：`PMO/契约与验收.md` 六节 + `schema/{task,event,run}.schema.json`。

## I-005 探针会真实消耗方舟配额 · 已关闭

- 发现 2026-12-18 20:35 · 关闭 2026-12-18 20:34
- 实际用量：14 次请求（含 8 次预热阶梯），全部 200，未触发限流。`max_tokens=32`、`thinking=disabled` 生效。

## I-006 DSH Python SDK 不支持 Windows · 已关闭（改走桌面端 + 协议桥）

- 发现 2026-12-18 19:00
- 处置：DSH 验证只走 CLI 无头 + Web UI 接管，不用 SDK。未进主链路。

## I-007 远端手操暴露面 · Open（有意延后）

- 发现 2026-12-18 19:00
- 现状：Hub 已有 token 鉴权与 bind 守卫（非回环无 token 拒绝启动），但 `codex remote-control pair` 的代理层未做。
- 处置：默认不对外开放；要做时先补 TLS 与操作审计。

## I-008 运行中任务在看板显示为「待派」 · 已关闭

- 发现 2026-12-18 21:05（Codex 评审第 4 条，自查确认）· 关闭 2026-12-19 15:35
- 原因：worker 只在任务结束时写 run JSON，Hub 派生逻辑看不到 in-flight 状态。
- 处置：（1）`run_worker.py` 在尝试循环开始前原子写 `<task>_<stamp>_running.json`（status=running），try/finally 保证无论正式记录写出还是 HarnessError 提前退出都删除临时文件；（2）`store.build_snapshot` 把 status=running 最高优先级映射为「进行」。
- 验证：独立复测（Hub + mock 任务 + 6 秒验收窗口轮询）状态轨迹 `absent → 进行 → 交付`，结束后 running 文件零残留。

## I-009 TASKS.md 带 BOM 导致首行任务丢失 · 已关闭

- 发现 2026-12-18 20:52 · 关闭 2026-12-18 21:08
- 原因：`Set-Content -Encoding utf8`（PS 5.1）写 BOM，`^-\s*\[` 匹配不到首行。
- 处置：`read_text()` 改 `utf-8-sig`；`.ps1` 脚本反向要求带 BOM（否则按 ANSI 读中文报错）。

## I-010 桌宠方案定案 · 已关闭（WPF 浮窗版）

- 发现 2026-12-18 23:10 · 临时处置 2026-12-19 15:55 · **定案 2026-12-19 17:05（用户拍板）**
- **定案**：`hub/pet-win.ps1`（WPF 置顶浮窗 + Hub 轮询）为正式方案。覆盖所有执行器、零新依赖、已跑通。Case B（Electron+hooks）作废；Rust 重写讨论过（省约 10 倍内存），因成本 1–2 天 + 工具链依赖弃用，如未来在意常驻占用再议。
- 实测基线留档：WPF 版内存 工作集 114MB / 私有 339MB / 空闲 CPU 0 / 34 线程；Rust 预估 15–40MB。
- 遗产处置：`pet.ps1`（托盘版）保留不动；日常用 `pet-win.ps1`。
- 已知差距（可后续打磨）：气泡只报"项目+任务号"，无交付物摘要；双击开看板根而非对应任务。
## I-011 分流改变默认行为 · Open

- 发现 2026-12-18 23:20
- 现象：未显式 `--adapter` 且未声明 `目标文件`／`工具`／`隔离：on` 的任务现在默认走 `api`；而 `api` 适配器要求任务声明 `交付物：<相对路径>`，否则直接报错退出。
- 影响：存量任务若没写 `交付物`，跑起来会失败，且原因看起来像配置错误。
- 处置：报错信息已明确指向缺失字段；需要恢复旧行为时设 `HARNESS_ROUTE=off`。后续可在 TASKS 校验阶段提前提示。

## I-012 DSH 只会说 Anthropic Messages · Open（已用桥规避）

- 发现 2026-12-19 01:10
- 事实：llm-deepseek 插件请求 `{baseURL}/v1/messages`（header `anthropic-version: 2023-06-01`），属 Anthropic Messages 协议；火山方舟只给 OpenAI 兼容 `/api/v3/chat/completions`，实测 `/api/v3/messages` 与 `/api/v3/anthropic/v1/messages` 均 404。
- 处置：本机桥 `Super Agent/dsh/ark_bridge.py` 做协议转换，DSH 的 `cordis.patch.yml` 指向 `127.0.0.1:8788`。
- 遗留风险：桥无鉴权（只听回环）、thinking 过程默认丢弃、图片仅 base64 内联。

## I-013 陈旧 Hub 进程占用端口、服务旧代码 · Open（今日再次踩中）

- 发现 2026-12-19 15:38（再次踩中；与 P0 收官 3.5 节的"路由丢失"事故同类根因）
- 现象：「代码在磁盘上是新的，但 8770 上跑的 Hub 是几小时前启动的旧进程」，`/api/turns` 在磁盘代码里存在、请求却 404；新实例绑定端口失败且静默退出。
- 影响：验收前若不复核端口占用，会把"旧进程"误判成"新代码回归"。
- 处置：已停旧进程（pid 9788，14:08 启动）并以新代码重启 8770。长期建议：`server.py` 启动时打印 pid；启动脚本先检测端口已被占用并提示"发现已有 Hub（pid N），如需换代码请先结束"。
- 惯例（临时）：重启 Hub 一律 `Stop-Process` 旧 listener → 起新进程 → `/api/health` 校 seq=0 与 storage 名。
- 追加（2026-12-19 16:17）：`WindowsApps\python.exe` 只是转发 stub，会再拉起 `AppData\Local\Python\pythoncore-*/python.exe` 真身；只杀 stub 会留下子进程继续占端口。用 `Get-CimInstance Win32_Process -Filter "Name='python.exe'"` 看 CommandLine 找真身，一并结束。

## I-014 DshAdapter 独立评审问题 · 已关闭

- 发现 2026-12-19 16:30（DeepSeek V4.1 max 评审，首行 FAIL，8 条问题；核实 6 条属实）
- 高：桥把所有上游 HTTPError 压成 502 → 适配器 429 分支成死代码。中：桥超时 600s 与客户端 300s 不一致；last_usage/last_api 不在 run 入口重置会残留旧值；socket.timeout 被误报为"桥未启动"；stop_reason=max_tokens 时截断内容按成功落盘；交付物指向目录时 OSError 穿透 main。
- 处置（当日修复）：桥对 429 透传状态码 + Retry-After（非流式/流式两分支）；适配器 429 重试尊重 Retry-After（上限 60s）；默认超时改 600s 对齐；入口重置状态；usage 收到即记；异常按超时/拒绝/畸形地址/读断分类；max_tokens 截断拒收并提示调参；围栏剥离后再判空；目录交付物拒绝。
- 验证：桩桥三场景（429→1s 重试成功 / 空围栏拒收 / max_tokens 拒收）+ 真桥回归，全通过。
- 遗留：429 透传需桥进程重启后生效（8788 当前为旧进程，用户 DSH 会话在用，未擅动）。
