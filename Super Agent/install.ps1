# 整栈安装：同步 Codex 权威副本 → 生成 lane → 自检 → 打印启动方式
# 幂等：可重复执行。S6 契约见 PMO/契约与验收.md。

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$source = Join-Path $root 'codex'
$target = Join-Path $env:USERPROFILE '.codex'

Write-Host '=== 1/5 同步 Codex 权威副本到运行时目录 ==='
if (-not (Test-Path $target)) { New-Item -ItemType Directory -Force -Path $target | Out-Null }
foreach ($f in @('AGENTS.md', 'doubao.config.toml', 'ark-warmup.js')) {
    $src = Join-Path $source $f
    if (Test-Path $src) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $target $f) -Force
        Write-Host "[ok] $f"
    } else {
        Write-Warning "缺少 $f，已跳过"
    }
}

Write-Host ''
Write-Host '=== 2/5 检查基础配置 model ==='
$configPath = Join-Path $target 'config.toml'
if (Test-Path $configPath) {
    $modelLine = Select-String -Path $configPath -Pattern '^model\s*=' | Select-Object -First 1
    if ($modelLine -and $modelLine.Line -notmatch 'doubao') {
        Write-Warning "基础配置 model 已被改写：$($modelLine.Line.Trim())"
        Write-Warning '通常是 Codex 桌面版覆盖所致。一律显式带 -p <lane>，不要裸跑 codex。'
    } else {
        Write-Host '[ok] 基础配置模型为 doubao'
    }
}

Write-Host ''
Write-Host '=== 3/5 生成 lane（每 lane 独立 CODEX_HOME 与凭据）==='
$genLanes = Join-Path $source 'gen_lanes.py'
if (Test-Path $genLanes) {
    & python $genLanes
    if ($LASTEXITCODE -ne 0) { Write-Warning 'lane 生成失败，检查 Harness AI/config/apis.json 与 .env' }
} else {
    Write-Warning "缺少 $genLanes"
}

Write-Host ''
Write-Host '=== 4/5 检查 Hub 依赖 ==='
$hubServer = Join-Path $root 'hub\server.py'
foreach ($cmd in @('python', 'node')) {
    $hit = Get-Command $cmd -ErrorAction SilentlyContinue
    if ($hit) { Write-Host "[ok] $cmd -> $($hit.Source)" } else { Write-Warning "未找到 $cmd（Hub 或 Codex 需要）" }
}
if (Test-Path $hubServer) { Write-Host "[ok] hub/server.py" } else { Write-Warning "缺少 $hubServer" }

Write-Host ''
Write-Host '=== 5/5 版本固定与漂移快照 ==='
$verFile = Join-Path $root 'lanes\versions.json'
$versions = @{
    installed_at = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    codex        = $(try { (& codex --version) -join '' } catch { 'missing' })
    python       = $(try { (& python --version) -join '' } catch { 'missing' })
    node         = $(try { (& node --version) -join '' } catch { 'missing' })
}
New-Item -ItemType Directory -Force -Path (Split-Path $verFile) | Out-Null
$versions | ConvertTo-Json | Set-Content -LiteralPath $verFile -Encoding utf8
Write-Host "[ok] $verFile"
$versions.GetEnumerator() | ForEach-Object { Write-Host ("     {0} = {1}" -f $_.Key, $_.Value) }

Write-Host ''
Write-Host '=== 安装完成 ==='
Write-Host '启动 Hub     :  Super Agent\hub\start.bat'
Write-Host '启动桌宠     :  powershell -ExecutionPolicy Bypass -File "Super Agent\hub\pet.ps1"'
Write-Host '跑一条任务   :  python "Harness AI\scripts\run_worker.py" --task T01 --adapter codex --lane doubao-lite --project PROJECT'
Write-Host '手动开窗     :  Super Agent\codex-doubao.cmd（会先预热，绕过方舟突发保护）'
