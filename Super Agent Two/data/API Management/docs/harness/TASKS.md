# API Management — TASKS

---

- [x] T01 - 生成 API 管理页 index.html
  交付物：index.html
  步骤：生成完整的单文件 HTML 页面（内嵌 CSS 和 JS，禁止任何外部资源、禁止框架和 CDN），实现 Harness AI 的 API 管理界面：
  1) 顶部：标题「Harness AI · API 管理」、刷新按钮、「＋ 添加 API」按钮；
  2) 主区渲染 GET /api/state 的 apis 列表（卡片式）：每条显示 名称、id、别名、model、base_url、Key 状态徽章（inline / env-ok / env-missing / none 四种颜色区分）、fallback、enabled 开关、默认标记（default 那条高亮显示「默认」）；每张卡片有按钮：设为默认、重命名、替换 Key、编辑、删除、启用/停用；
  3) 添加/编辑弹窗表单字段：name、base_url、model、api_key（添加时）、key_mode 下拉（env=写入 .env 变量 / inline=直接写在 apis.json）、thinking（disabled/enabled/auto）、timeout、fallback（下拉选其他 API 或留空）、notes；
  4) 重命名弹窗：输入新名称，POST /api/update {id, name}，界面提示「旧名称会自动保留为别名」；
  5) 替换 Key 弹窗：输入新 Key + 模式选择（env/inline），POST /api/set-key；
  6) 删除：confirm 确认后 POST /api/delete；成功后刷新列表；
  7) 启停：POST /api/toggle；设默认：POST /api/set-default；
  8) 所有 POST 成功后直接用响应里的 state 重渲染；响应急 ok:false 时显示醒目的错误提示条（含 error 文本）；
  9) 页面加载时自动 GET /api/state 并渲染；网络失败也要提示。
  界面全中文、现代简洁风（浅色为主，圆角卡片，徽章配色清晰）。代码保持紧凑（总长 300~600 行）。
  只输出 index.html 的完整源码，不要输出任何解释或 Markdown 代码块围栏。
  验收：python check_ui.py
