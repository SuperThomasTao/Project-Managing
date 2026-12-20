# 恢复 DSH：启动协议桥、重启 DSH Desktop，并跑一条最小对话验证。
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent (Split-Path -Parent $here)

& (Join-Path $here "start-bridge-hidden.ps1")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$dshExe = "D:\Deepseek Harness\DSH Desktop\DSH Desktop.exe"
if (-not (Test-Path -LiteralPath $dshExe)) {
    Write-Host "[dsh] executable not found: $dshExe"
    exit 1
}

Write-Host "[dsh] restarting DSH Desktop to reload profile"
Get-Process -Name "DSH Desktop" -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2
Start-Process -FilePath $dshExe
Start-Sleep -Seconds 12

$dshCall = Join-Path $here "dsh_call.py"
& "python" $dshCall --timeout 120 "只回答一句：桥接恢复成功"
if ($LASTEXITCODE -ne 0) {
    Write-Host "[dsh] minimal conversation failed; see logs and bridge.err.log"
    exit $LASTEXITCODE
}

Write-Host "[dsh] minimal conversation passed"
