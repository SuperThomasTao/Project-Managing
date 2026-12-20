# API Management — SPEC

## 目标
为 Harness AI 提供本机可视化管理页：管理 config/apis.json 里的多条 API（添加 / 重命名 / 删除 / 替换 Key / 设默认 / 启停）。
前端为单文件 `index.html`（原生 HTML + CSS + JS，无框架、无 CDN、无任何外部资源）；后端为 `server.py`（Python 标准库，已就绪）。

## 后端接口契约（同源，JSON，POST 均返回最新 state）
- GET  /api/state
  → `{ok, default, apis:[{id,name,aliases,model,base_url,api_key_env,has_inline_key,key_status,enabled,thinking,timeout,fallback,notes}], env_vars:[...]}`
- POST /api/add      `{name, base_url, model, api_key?, key_mode?:'env'|'inline', api_key_env?, thinking?, timeout?, fallback?, notes?}`
- POST /api/update   `{id, name?, aliases?, base_url?, model?, thinking?, timeout?, fallback?, enabled?, notes?, api_key_env?}`
  （改名时后端把旧名自动记入 aliases，旧引用不失效）
- POST /api/set-key  `{id, mode:'env'|'inline', value, api_key_env?}`（无感替换 Key）
- POST /api/delete   `{id}`（最后一条不可删）
- POST /api/set-default `{id}`
- POST /api/toggle   `{id, enabled}`
- 失败响应：`{ok:false, error:"..."}` → 界面需弹出可见的错误提示。

## key_status 含义
`inline`=Key 直接写在 apis.json；`env-ok`=环境变量已配置；`env-missing`=变量存在但缺值；`none`=未配置。
界面只显示状态徽章，绝不显示 Key 值。

## 设计约束
- 中文界面，现代简洁（圆角卡片、状态徽章、按钮分组），单文件可读。
- 所有操作成功后用接口返回的 state 直接重渲染，不再额外请求。
- 删除必须 confirm 确认。
