# 启动/复用本机 Anthropic -> 火山方舟协议桥，并验证 /health。
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$bridge = Join-Path $here "ark_bridge.py"
$health = "http://127.0.0.1:8788/health"

function Get-BridgeProcess {
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like "*ark_bridge.py*" }
}

$existing = @(Get-BridgeProcess)
if ($existing.Count -gt 0) {
    Write-Host "[bridge] already running pid=$($existing[0].ProcessId)"
} else {
    Start-Process -FilePath "python" -ArgumentList "`"$bridge`" --bind 127.0.0.1 --port 8788" `
        -WorkingDirectory $here -WindowStyle Hidden
    Write-Host "[bridge] started"
}

for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $r = Invoke-WebRequest -Uri $health -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) {
            Write-Host "[bridge] health=$($r.Content)"
            exit 0
        }
    } catch {
    }
}

Write-Host "[bridge] health check failed; see bridge.err.log"
exit 1
