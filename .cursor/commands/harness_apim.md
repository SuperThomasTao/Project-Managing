# /harness_apim — 启动 Harness API 管理台（本工作区命令）

请按以下步骤启动「Harness AI · API 管理」本地可视化界面。

## 1. 定位 Harness AI

按以下顺序查找包含 `API Management/server.py` 的 Harness AI 目录：

1. 当前工作区内的 `Harness AI/`（例：`<workspace>/Harness AI/API Management/server.py`）——适用于把 Harness AI 复制进各项目使用的情况；
2. 如果当前工作区没有，则使用全局主目录：
   `d:\My File\Cursor Project\Project Managing\Harness AI\API Management\server.py`

找到后记住其绝对路径，记为 `<APP>`（即 `.../API Management`）。

## 2. 启动服务器

在后台启动（默认端口 8765，启动后自动打开浏览器）：

```
python "<APP>/server.py"
```

如果 8765 端口被占用，改用：

```
python "<APP>/server.py" --port 9000
```

如果 `<APP>/index.html` 缺失，报告错误并停止。

## 3. 向用户报告

- 访问地址（如 http://127.0.0.1:8765/）
- 本次管理的是哪个 Harness AI 实例（用的是工作区副本还是全局主目录，附绝对路径）
- 停止方式：让 AI 停掉该 python 进程即可

## 4. 失败处理

把报错原文贴给用户，并提示可先运行 `python -m py_compile "<APP>/server.py"` 自检。
