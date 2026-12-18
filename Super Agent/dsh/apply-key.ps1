# 把 API密钥.md 里的 Key 写入 DSH 凭据，并验证可用。

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$doc = Join-Path $here "API密钥.md"
$cred = Join-Path $env:APPDATA "dsh-desktop\harness\.credentials.yaml"

function Mask([string]$k) {
    if ($k.Length -le 12) { return "****" }
    return $k.Substring(0, 7) + "…" + $k.Substring($k.Length - 4)
}

if (-not (Test-Path $doc)) {
    Write-Host "[错误] 找不到 $doc"
    exit 1
}

$text = [System.IO.File]::ReadAllText($doc, [System.Text.Encoding]::UTF8)
$m = [regex]::Match($text, "ARK_API_KEY\s*=\s*([A-Za-z0-9\-]+)")
$key = if ($m.Success) { $m.Groups[1].Value.Trim() } else { "" }

if (-not $key) {
    Write-Host "[提示] API密钥.md 里 ARK_API_KEY= 后面还是空的，先填 Key 再运行。"
    exit 2
}
if ($key -notmatch '^ark-[0-9a-z\-]+$') {
    Write-Host "[错误] Key 格式不像方舟 Key（应以 ark- 开头）：$(Mask $key)"
    exit 3
}

Write-Host "[1/3] 校验 Key：$(Mask $key) 向方舟发一次 1 token 请求"
$body = '{"model":"doubao-seed-2-1-lite-260915","max_tokens":1,"messages":[{"role":"user","content":"hi"}],"thinking":{"type":"disabled"}}'
$ok = $false
$detail = ""
try {
    $r = Invoke-WebRequest -Uri "https://ark.cn-beijing.volces.com/api/v3/chat/completions" `
        -Method Post -UseBasicParsing -TimeoutSec 30 `
        -Headers @{ Authorization = "Bearer $key" } `
        -ContentType "application/json" `
        -Body ([Text.Encoding]::UTF8.GetBytes($body))
    $ok = ($r.StatusCode -eq 200)
    $detail = "HTTP $($r.StatusCode)"
} catch {
    $code = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 }
    $detail = if ($code -eq 401 -or $code -eq 403) { "HTTP $code 鉴权失败，Key 可能无效或已禁用" } else { $_.Exception.Message }
}

if (-not $ok) {
    Write-Host "[失败] 校验没通过：$detail"
    Write-Host "       现有凭据未改动。"
    exit 4
}
Write-Host "      通过（$detail）"

Write-Host "[2/3] 写入 $cred"
$yaml = "version: 1`nrefs:`n  DEEPSEEK_API_KEY: $key`n"
[System.IO.File]::WriteAllText($cred, $yaml, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "      已写入"

Write-Host "[3/3] 让桥接进程也用这把 Key"
$env:ARK_API_KEY = $key
$bridge = Join-Path $here "ark_bridge.py"
$listening = $false
try {
    $h = Invoke-WebRequest -Uri "http://127.0.0.1:8788/health" -UseBasicParsing -TimeoutSec 3
    $listening = ($h.StatusCode -eq 200)
} catch { $listening = $false }

if ($listening) {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -like "*ark_bridge.py*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    Write-Host "      已停掉旧桥接进程"
}

Start-Process -FilePath "python" -ArgumentList "`"$bridge`" --bind 127.0.0.1 --port 8788" `
    -WorkingDirectory $here -WindowStyle Hidden
Start-Sleep -Seconds 2
try {
    $h = Invoke-WebRequest -Uri "http://127.0.0.1:8788/health" -UseBasicParsing -TimeoutSec 5
    Write-Host "      桥接已就绪：$($h.Content)"
} catch {
    Write-Host "      [警告] 桥接没起来，手动运行 start-bridge.bat 看报错"
}

Write-Host ""
Write-Host "完成。重启 DSH Desktop 使新配置生效（托盘退出再打开）。"
