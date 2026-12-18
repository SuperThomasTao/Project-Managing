# 全局环境约定（Windows）

## 文件读写：不要用 apply_patch

本机 `apply_patch` 是一个 `.bat` 包装，`cmd.exe` 转发 `%*` 时会破坏多行参数，导致
`Invalid patch: The last line of the patch must be '*** End Patch'` 反复失败。

创建、修改、删除文件一律使用 PowerShell 原生方式，不要调用 `apply_patch`：

```powershell
# 写文件（无 BOM，避免中文乱码）
[System.IO.File]::WriteAllText("$PWD\name.txt", $content, (New-Object System.Text.UTF8Encoding($false)))

# 读文件（必须显式指定 UTF8，否则中文会被按 ANSI 解析）
[System.IO.File]::ReadAllText("$PWD\name.txt", [System.Text.Encoding]::UTF8)
```

多行内容用 here-string 赋值给变量再写入，不要用 `Set-Content` 拼接多行字符串。

## 编码

- 所有命令输出的中文按 UTF-8 处理；核对内容时用 `[System.IO.File]::ReadAllText(..., [System.Text.Encoding]::UTF8)`。
- 写文件固定用 `UTF8Encoding($false)`（无 BOM）。

## 路径

- 工作区路径含空格与中文（`D:\My File\...`），拼路径一律用双引号包裹。
- 不要把工作区路径写死进脚本，用 `$PWD` 或相对路径。

## 汇报

- 完成任务后直接用中文给结论，不要复述每一步推理。
- 执行过的命令只在有诊断价值时列举，不要把所有尝试逐条列出。
