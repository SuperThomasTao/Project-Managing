@echo off
cd /d "%~dp0"
echo [bridge] 启动 Anthropic -> 火山方舟 协议桥（Ctrl+C 停止）
python ark_bridge.py --bind 127.0.0.1 --port 8788
pause
