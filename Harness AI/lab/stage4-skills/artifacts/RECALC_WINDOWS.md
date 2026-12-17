# RECALC_WINDOWS

## 选型说明
本方案不使用LibreOffice完成xlsx公式重算：本机未部署LibreOffice，原Anthropic沙箱环境内置的soffice仅适配Linux沙箱运行场景；Windows本地已安装原生Excel，直接通过COM接口调用完成重算，计算结果与桌面端手动重算完全一致，无需额外引入跨平台办公组件依赖。

## 前提条件
- 固定Python解释器路径：`C:\Users\woshi\AppData\Local\Python\pythoncore-3.15-64\python.exe`
- 已安装pywin32依赖，可正常导入win32com相关模块
- 本机安装Excel 16.0及以上版本，可正常响应COM唤起请求

## 基础用法
1.  正常重算示例：调用固定Python解释器执行`recalc_excel.py`，传入待处理xlsx文件的绝对路径，脚本将自动完成全表公式重算并覆盖保存
2.  预检测示例：在重算命令后追加`--dry-run`参数，脚本仅检测COM连接可用性、文件权限与可读性，不实际修改文件内容
3.  退出码约定：0代表重算全流程成功，1代表路径/参数错误，2代表Excel COM唤起失败，3代表文件权限不足无法写入，4代表重算后检测到单元格公式错误值

## 接入xlsx技能
将`recalc_excel.py`文件放置到xlsx技能目录的`scripts/`子文件夹下，修改xlsx技能`SKILL.md`中原有的soffice重算步骤，替换为调用本地`recalc_excel.py`的命令逻辑，保留原有参数透传与结果校验规则即可完成接入。

## 常见排错
1.  提示COM组件唤起失败：检查本机是否正确安装Excel 16.0，未安装的环境无法使用该COM重算通道
2.  运行后出现残留EXCEL.EXE进程：在终端执行`taskkill /F /IM EXCEL.EXE`清理僵尸进程，避免目标文件被进程锁定
3.  重算时提示文件只读无法写入：检查文件是否被Excel受保护视图拦截，手动将目标文件加入Excel受信任位置后重试
