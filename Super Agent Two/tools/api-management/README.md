# API Management — Harness AI 的可视化 API 管理台

在本机浏览器里管理 `Harness AI/config/apis.json` 的多条 API（对外暴露的都是「无感」操作：任务文件不需要改）：

- 查看所有 API（名称/别名/模型/Key 状态/兜底链/启停）
- 添加 API（自动分配 id，Key 可选写入 `.env` 或直接写在条目里）
- 重命名（旧名自动保留为别名，历史任务引用不失效）
- 无感替换 Key（换 key / 轮换 key，接口名不变）
- 删除 API（最后一条禁止删除）、设默认、启用/停用

## 启动

双击 `start.bat`，或命令行：

```
python server.py                 # 默认 http://127.0.0.1:8765，自动开浏览器
python server.py --port 9000 --no-browser
```

只监听本机回环地址 127.0.0.1，不对外网开放；界面不回显任何 Key 值，只显示「已配置/缺失」状态。

## 文件说明

| 文件 | 作用 |
|---|---|
| `server.py` | 后端（Python 标准库，零依赖）：静态页 + JSON 接口 |
| `index.html` | 前端单文件页面（原生 HTML/CSS/JS，由豆包生成并经 harness 验收） |
| `check_ui.py` | 前端验收脚本（T01 的验收命令） |
| `start.bat` | 一键启动 |
| `docs/harness/` | 本应用自身作为 harness 项目的 SPEC/TASKS/PROGRESS |

## 接口一览（供二次开发）

- `GET  /api/state` — 全量状态
- `POST /api/add` `{name, base_url, model, api_key?, key_mode?, api_key_env?, thinking?, timeout?, fallback?, notes?}`
- `POST /api/update` `{id, name?, aliases?, base_url?, model?, thinking?, timeout?, fallback?, enabled?, notes?, api_key_env?}`
- `POST /api/set-key` `{id, mode:'env'|'inline', value, api_key_env?}`
- `POST /api/delete` `{id}`
- `POST /api/set-default` `{id}`
- `POST /api/toggle` `{id, enabled}`

所有 POST 成功时直接返回最新 state；失败返回 `{ok:false, error}`。

