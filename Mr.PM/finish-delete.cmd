@echo off
chcp 65001 >nul
cd /d "D:\My File\Cursor Project\Project Managing\Mr.PM"
echo 这个脚本会把上次没删完的残留删掉。
echo 运行前请确认 Cursor 已经完全退出（托盘也退了）。
echo.
python mrpm.py finish
echo.
pause
