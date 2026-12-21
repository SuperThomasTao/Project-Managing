# Starts Super Agent Two: hub (+ optional board + pet).
# Usage: powershell -ExecutionPolicy Bypass -File tools\start-sa2.ps1 [-Port 8771] [-Token xxx] [-NoBoard] [-NoPet]

param(
    [int]$Port = 8771,
    [string]$Token = "",
    [switch]$NoBoard,
    [switch]$NoPet
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root "target\debug"

foreach ($name in @("sa-hub.exe", "sa-board.exe", "sa-pet.exe")) {
    if (-not (Test-Path (Join-Path $exe $name))) {
        Write-Host "missing $name - run: cargo build --workspace (in $root)" -ForegroundColor Yellow
        exit 1
    }
}

$dataRoot = "data"
$hubArgs = @("--port", "$Port", "--data-root", $dataRoot)
if ($Token -ne "") { $hubArgs += @("--token", "`"$Token`"") }

$reports = Join-Path $root "reports"
New-Item -ItemType Directory -Force -Path $reports | Out-Null
Start-Process -FilePath (Join-Path $exe "sa-hub.exe") -ArgumentList $hubArgs -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $reports "hub.out.log") -RedirectStandardError (Join-Path $reports "hub.err.log")
$health = "http://127.0.0.1:$Port/api/health"
$up = $false
for ($i = 0; $i -lt 40; $i++) {
    try {
        $r = Invoke-WebRequest -Uri $health -TimeoutSec 2 -UseBasicParsing
        if ($r.StatusCode -eq 200) { $up = $true; Write-Host "hub up: $($r.Content)"; break }
    } catch { Start-Sleep -Milliseconds 250 }
}
if (-not $up) { Write-Host "hub did not start on port $Port" -ForegroundColor Red; exit 1 }

if (-not $NoBoard) {
    $bArgs = @("--hub-url", "http://127.0.0.1:$Port")
    if ($Token -ne "") { $bArgs += @("--token", $Token) }
    Start-Process -FilePath (Join-Path $exe "sa-board.exe") -ArgumentList $bArgs -WorkingDirectory $root -RedirectStandardOutput (Join-Path $reports "board.out.log") -RedirectStandardError (Join-Path $reports "board.err.log")
}

if (-not $NoPet) {
    $pArgs = @("--hub-url", "http://127.0.0.1:$Port", "--board", "`"$(Join-Path $exe 'sa-board.exe')`"")
    if ($Token -ne "") { $pArgs += @("--token", $Token) }
    Start-Process -FilePath (Join-Path $exe "sa-pet.exe") -ArgumentList $pArgs -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $reports "pet.out.log") -RedirectStandardError (Join-Path $reports "pet.err.log")
}

Write-Host "started. stop with: Get-Process sa-hub,sa-board,sa-pet -ErrorAction SilentlyContinue | Stop-Process -Force"
