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

## I-008 运行中任务在看板显示为「待派」 · Open

- 发现 2026-12-18 21:05（Codex 评审第 4 条，自查确认）
- 原因：worker 只在任务结束时写 run JSON，Hub 派生逻辑看不到 in-flight 状态。
- 影响：看板不能实时反映「进行中」，只能结束后跳变。
- 处置建议：worker 启动时先原子写一条 `status=running` 记录，结束时覆盖同文件；`store` 把 `running` 映射为「进行」。

## I-009 TASKS.md 带 BOM 导致首行任务丢失 · 已关闭

- 发现 2026-12-18 20:52 · 关闭 2026-12-18 21:08
- 原因：`Set-Content -Encoding utf8`（PS 5.1）写 BOM，`^-\s*\[` 匹配不到首行。
- 处置：`read_text()` 改 `utf-8-sig`；`.ps1` 脚本反向要求带 BOM（否则按 ANSI 读中文报错）。

## I-010 桌宠有两套方案并存 · Open

- 发现 2026-12-18 23:10
- 现状：`MD/Super Agent/Codex桌宠调研与自定义方案_20261218_1812.md` 已定案 Case B（独立 Electron 浮窗 + Codex 原生 hooks `Stop`/`SubagentStop` 触发 + 历史面板 + TTS，不依赖桌面端）；而我实现的是 `hub/pet.ps1`（轮询 Hub `/api/tasks`）。
- 差异：我的方案读 Hub 聚合状态，覆盖面广（任何执行器、任何任务），但不是"和 codex 一样"的原生触发；方案 B 直连 hook，能拿到 `last_assistant_message` 原文，但只覆盖 codex 会话。
- 影响：D3/D4 属 P1/P2，不阻塞 P0；但两条路线不能都留，否则维护两套。
- 处置建议：P0 收官后再定。若坚持"和 codex 一样"，改为 hooks 桥接 + 保留 Hub 作为兜底数据源。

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
