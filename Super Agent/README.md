# Super Agent

把 Codex CLI 接到火山方舟的豆包模型，并让它可以被稳定地驱动。

整理日期：2026-12-18

## 结构

| 文件 | 类型 | 作用 |
|---|---|---|
| `codex/AGENTS.md` | 定义文件 | Codex 全局行为约定。核心是禁用 `apply_patch`（Windows 下 `.bat` 转发多行参数会坏），改用 PowerShell 原生写文件；统一 UTF-8 无 BOM |
| `codex/doubao.config.toml` | 定义文件 | 豆包模型 profile，固定 `model` 与 `model_provider`。用 `-p doubao` 加载，不受基础配置被改写的影响 |
| `codex/ark-warmup.js` | 过程文件 | 火山方舟突发保护预热脚本。用几何递增的小请求把流量窗口喂热，避免大 prompt 触发 429 |
| `install.ps1` | 工具 | 把 `codex/` 下的权威副本同步到运行时目录 `~/.codex` |
| `codex-doubao.cmd` | 工具 | 一键启动：预热 + 以豆包 profile 运行 codex |

## 为什么需要同步而不是直接搬走

Codex 只从 `CODEX_HOME`（默认 `~/.codex`）读取 `AGENTS.md` 和 `<name>.config.toml`。
所以本目录是**权威副本**，运行时目录是**生效副本**，两者由 `install.ps1` 保持一致：

```powershell
powershell -ExecutionPolicy Bypass -File ".\install.ps1"
```

## 使用

```powershell
# 交互式（推荐，会先预热）
.\codex-doubao.cmd

# 非交互，参数原样透传
.\codex-doubao.cmd exec "用一句话自我介绍"

# 窗口已热时可以直接用（基础配置的 model 已是豆包）
codex
codex exec "用一句话自我介绍"
```

## 已知故障与对策

### 404：模型名被换成 OpenAI 的模型

症状：

```
404 Not Found: The model or endpoint gpt-6.3-astra does not exist or you do not have access to it
```

原因：`~/.codex/config.toml` 被 Codex **桌面版**共用并在启动时改写，`model` 从豆包被换成
`gpt-5.6-sol`，而 `model_provider` 仍是 `volcengine`，于是 OpenAI 的模型名被发到火山方舟。

对策：加 `-p doubao` 即可不受影响；若希望裸跑 `codex` 也用豆包，把该行改回
`model = "doubao-seed-2-2-turbo-261215"`。`install.ps1` 会检测并提示。

### 429：RequestBurstTooFast

症状：

```
429 RequestBurstTooFast
System protection triggered by request burst. Please slow down traffic growth
```

原因：方舟对**输入体积突增**的限流。实测维度——小请求（52 token）通过、长输出（8192 max_tokens）
通过、大输入（5 万字符）被拒。Codex 每次开场就是两万多 token 的系统提示词，一步跳上去即被判为突发。

对策：先跑 `codex/ark-warmup.js` 预热。实测可稳定爬到 28664 input tokens 后通过。
若预热也被拒，说明账号配额过紧，需到火山方舟控制台申请提额——配置层面无法解决。

## 环境基线

- Codex CLI `0.178.0`，npm 全局安装于 `D:\My File\Cursor Project\Material\node\global`
- provider `volcengine`，endpoint `https://ark.cn-beijing.volces.com/api/v3`
- 模型 `doubao-seed-2-2-turbo-261215`
- 认证：`~/.codex/auth.json` 中 `OPENAI_API_KEY`（明文，勿提交仓库）
- 无害告警：`Model metadata for doubao-... not found`，豆包不在 OpenAI 模型目录，用兜底元数据，不影响使用
