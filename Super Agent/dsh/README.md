# DSH 接火山方舟（协议桥）

## 为什么需要桥

DSH Desktop 的 `llm-deepseek` 插件只会说 Anthropic Messages 协议：

- 请求：`POST {baseURL}/v1/messages`，header `anthropic-version: 2023-06-01` + `x-api-key`
- 响应：SSE 事件流（`message_start` / `content_block_delta` / `tool_use` …）

火山方舟只提供 OpenAI 兼容接口。实测 `POST /api/v3/messages` 与
`POST /api/v3/anthropic/v1/messages` 均返回 404，所以本机加一层转换。

```
DSH Desktop ──Anthropic Messages──▶ 127.0.0.1:8788 ──OpenAI chat/completions──▶ ark.cn-beijing.volces.com
            (ark_bridge.py)
```

## 文件

| 文件 | 作用 |
|---|---|
| `ark_bridge.py` | 协议桥，零依赖，默认 `127.0.0.1:8788` |
| `start-bridge.bat` | 前台启动桥（看日志用） |
| `apply-key.ps1` | 读 `API密钥.md` → 校验 → 写 DSH 凭据 → 重启桥 |
| `API密钥.md` | 你粘 Key 的地方（不入库） |
| `backup/` | 改动前的 DSH 原配置备份 |

DSH 侧改的是 `%APPDATA%\dsh-desktop\harness\profiles\desktop\cordis.patch.yml`：
`baseURL` 指向桥，模型换成豆包，`apiKeyEnv` 仍是 `DEEPSEEK_API_KEY`（值是方舟 Key）。

## 使用顺序

1. 在 `API密钥.md` 里填 `ARK_API_KEY=ark-...`
2. `powershell -ExecutionPolicy Bypass -File apply-key.ps1`
3. 重启 DSH Desktop（托盘退出再打开）

桥没起来时 DSH 的错误会是连接被拒（`ECONNREFUSED 127.0.0.1:8788`），先跑 `start-bridge.bat`。

## 已验证

| 场景 | 结果 |
|---|---|
| 非流式文本 | `200`，`content:[{type:text,text:"桥接成功"}]`，usage 51/3 |
| 流式文本 | `200`，10 个 Anthropic 事件：`message_start → content_block_delta ×5 → content_block_stop → message_delta → message_stop` |
| 流式工具调用 | `200`，`tool_use` 块 + `input_json_delta` 拼出 `{"city": "北京"}`，`stop_reason=tool_use` |
| `apply-key.ps1` | 校验 `HTTP 200` → 写凭据 → 桥重启 → `/health` 返回 `key_present: true` |

## 可调参数

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `ARK_BRIDGE_MODEL` | `doubao-seed-2-2-turbo-261215` | 所有请求统一转发到该模型 |
| `ARK_BRIDGE_PORT` | `8788` | 监听端口 |
| `ARK_BRIDGE_THINKING` | `on` | 默认开思考；设 `off` 后只有客户端显式 `thinking.type=enabled` 才开 |
| `ARK_REASONING_EFFORT` | `max` | 思考档位，方舟校验取值 `minimal` / `low` / `medium` / `high` / `max`；客户端显式传 `reasoning_effort` 时以客户端为准 |
| `ARK_MAX_TOKENS` | `32768` | 客户端没给 `max_tokens` 时的上限。`max` 档会把给到的预算吃满做推理，务必留出答案余量 |
| `ARK_BRIDGE_REASONING` | `thinking` | 把 `reasoning_content` 作为 Anthropic `thinking` 块（含流式 `thinking_delta`）回给客户端；设 `none` 则丢弃 |

## 深度思考默认值（2026-12-19 实测后调整）

- 思考默认开、档位 `max`，且 `reasoning_content` 默认透传为 `thinking` 块；DSH 配置里同为 `thinking: enabled`、`maxTokens: 32768`。
- 档位实测（12 球天平题，`max_tokens=4096`）：`low` 推理 2858 token、`high` 3238、`max` **4096（预算吃满，正文为空）**。即 `max` 会用光预算，长任务要把 `max_tokens` 留足。
- `reasoning_effort` 传非法值返回 400（`InvalidParameter`），可据此确认参数真的生效；`thinking.budget_tokens` 传 1024/8192/32768/65535 均无差别，判断为被忽略。
- 透传验证：非流式返回 `[thinking(116 字), text("391")]`；流式出现 `thinking_delta` 42 次后接 `text_delta` 9 次，块序正确。

## 已知限制

1. 图片走 base64 内联，未做 Ark 文件上传；超大图会被截断。
2. `thinking` 块没有真实签名（`signature` 为空串）。DSH 能正常显示，但把该块回传上游时签名不会被校验；若某客户端强校验签名会失败，可用 `ARK_BRIDGE_REASONING=none` 退回丢弃。
3. `reasoning_effort=max` 会吃满 `max_tokens` 预算，遇到难题时正文可能为空，需要抬高预算或降档。
4. 桥没有鉴权，只听 `127.0.0.1`；改 `--bind 0.0.0.0` 前必须自己加 token。客户端请求头里的凭据只有 `ark-` 开头才会被采信，否则回落本机配置。
5. 未做流式断线重连：上游中断时向 DSH 发一条 `error` 事件。
6. `dsh_call.py` 的回复抽取对极短答案（如纯数字 `391`）会漏，界面上其实已显示；CLI 通道慢且脆，不建议进调度。

## 这把 Key 到底能调什么（2026-12-19 实测）

Key：`ark-27f…952e`，属方舟账号 `2111161920`，是**平台级 Key**，不绑单一模型。

`GET /api/v3/models` 列出 55 个模型（含 `api_supported.messages=true`），但**列表不等于有权限**。逐模型实调结果：

| 模型 | 实调 | 结论 |
|---|---|---|
| `doubao-seed-2-2-turbo-261215` | 200 | 已开通，DSH 当前用它 |
| `doubao-seed-2-1-lite-260915` | 200 | 已开通 |
| `deepseek-v4-1-flash-261214` | 200 | 已开通 |
| `coze-2-2-turbo-261215` | 200 | 已开通 |
| `doubao-seed-2-1-pro-260915` / `glm-5-4-261123` / `kimi-k3-1-pro-261024` / `deepseek-v4-pro-ga-260813` | 404 | "Your account 2111161920 has not activated the model ..."，需在方舟控制台开通 |

另：尝试了 7 条 Anthropic Messages 路径（`/api/v3/messages`、`/api/v3/v1/messages`、`/api/anthropic/...` 等），全部 404（仅带 `x-api-key` 时网关回 401，是鉴权前置报错，不是路由存在）。所以桥必须保留。

另：2026-12-19 换用新 Key `ark-5ed…fe25`，同属账号 `2111161920`，可用模型与旧 Key 完全一致（turbo / lite / deepseek-v4-1-flash / coze-2-2-turbo），说明账号级开通，换 Key 不改变可用范围。


## CLI 通道（2026-12-19）

`dsh_call.py`：命令行调 DSH 一次对话，只打印回复正文。

```
python dsh_call.py "问题"
python dsh_call.py --model doubao-seed-2-2-turbo-261215 "问题"
python dsh_call.py --timeout 240 "问题"
```

它自己会：重启桥（默认模型 `deepseek-v4-1-flash-261214`，即 DeepSeek-V4.1-Flash）→ 确保 DSH 带 `--remote-debugging-port=9222` → 用 CDP 点输入框、写文字、点「发送消息」→ 等桥日志出现 `done` → 从页面抽出回复并打印。

关键实现点（踩过的坑）：

| 坑 | 现象 | 解法 |
|---|---|---|
| CDP WebSocket 被拒 | `403 Handshake ... Rejected an incoming WebSocket connection` | 连接时 `suppress_origin=True`，不带 Origin |
| 回车不发送 | 有效文本进了输入框但请求没发 | 不按回车，点 `button[aria-label*="发送"]` |
| 界面停在插件市场 | `没找到输入框` | `Page.navigate` 回 `dsh-app://app/` |
| 判断回复结束 | 页面有 tok/s 抖动，稳定性检测永远不成立 | 改看 `bridge.log` 里新增 `done stream` 行 |
| 回复抽取 | 抽到侧栏/工具条文字 | 以问题文本定位，找不到就取页面尾部，再按停用词截断 |

首次验证：`python dsh_call.py "只回答一句：24 的平方等于多少？"` → `24 的平方等于 576。`，桥日志 `model=deepseek-v4-1-flash-261214 ... in=22037 out=8`。

开机自启：`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ark-bridge.lnk` 已在，删掉即取消。
