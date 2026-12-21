# DSH 派发协议（本夜）

DSH 的 `dsh_call.py` 有两个坑：
1. 回复捕获不稳定（有时返回的是提示词回显），**结论以文件为准**，不认它打印的“回复”。
2. 它靠 bridge.log 里的 done 判断结束，可能提前返回（上一轮 done 的残留）。所以每次派发后要用 `wait_dsh_idle.py` 等 DSH 真正空闲。

标准流程：

```
python "Super Agent Two\tools\dsh_dispatch.py" --prompt-file "Super Agent Two\tools\prompts\<Tn>.md" --timeout 60
python "Super Agent Two\tools\wait_dsh_idle.py" --timeout 1800
python "Super Agent Two\tools\dsh_state.py" 60   # 读 DSH 最后回复
```

- 串行：同时只能有一个 DSH 任务在跑（dsh_call 会重启桥和 DSH 输入框）。
- 每个 prompt 必须自包含：绝对路径、允许改哪些文件、禁止事项、验收命令、交付文件。
- 主会话独立验收：`cargo check` / `cargo test` / 启动服务 `curl` / 自己读代码。
