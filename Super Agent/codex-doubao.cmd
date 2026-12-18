@echo off
setlocal
rem 一键启动：先用豆包 profile，并在启动前预热以绕过火山方舟的突发保护 (RequestBurstTooFast)
rem 用法: codex-doubao.cmd            交互式
rem       codex-doubao.cmd exec "..." 非交互（参数原样透传给 codex）
rem 非交互模式下 codex 会拒绝审批请求，需追加 -c approval_policy="never"

echo [Super Agent] 正在预热火山方舟，避免 429 突发保护...
node "%USERPROFILE%\.codex\ark-warmup.js"
if errorlevel 1 echo [warn] 预热未完全成功，仍尝试启动 codex

echo [Super Agent] 启动 codex (model = doubao-seed-2-2-turbo-261215)
codex -p doubao %*
endlocal
