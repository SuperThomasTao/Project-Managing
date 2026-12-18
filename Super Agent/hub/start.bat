@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [Super Agent Hub] 启动 127.0.0.1:8770
python server.py --bind 127.0.0.1 --port 8770
if errorlevel 1 (
  echo.
  echo 启动失败。确认已安装 Python 并加入 PATH。
  pause
)
