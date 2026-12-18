<#
rate-probe.ps1 — 火山方舟配额维度探针（T-B1-1 / T-B1-2）· v2

回答两个问题：
  1) 方舟限流按「主账号」计还是按「API Key」计？多 Key 能否等效扩容？
  2) 多条 lane 同时预热会不会互相踩？安全并发数是多少？

用法：
  powershell -ExecutionPolicy Bypass -File .\rate-probe.ps1              # 全部
  powershell -ExecutionPolicy Bypass -File .\rate-probe.ps1 -Mode quota
  powershell -ExecutionPolicy Bypass -File .\rate-probe.ps1 -Mode warmup

产出：rate-probe.jsonl（每行一次请求）、RESULTS.md（矩阵 + 结论）

v2 修正：改用 Invoke-WebRequest 取状态码，改用 ArrayList 收集行，消除 PSObject 累加报错与状态串污染。
#>

param(
    [ValidateSet("all", "quota", "warmup")]
    [string]$Mode = "all",
    [int]$BigChars = 32000,
    [int]$SmallChars = 200,
    [int]$Repeat = 2,
    [int]$MaxWarmupLanes = 4
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$probeDir   = $PSScriptRoot
$superRoot  = Split-Path -Parent $probeDir
$repoRoot   = Split-Path -Parent $superRoot
$harnessDir = Join-Path $repoRoot "Harness AI"
$envFile    = Join-Path $harnessDir ".env"
$jsonl      = Join-Path $probeDir "rate-probe.jsonl"
$results    = Join-Path $probeDir "RESULTS.md"

$Url   = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
$Model = "doubao-seed-2-1-lite-260915"

# ---------------- Key 解析 ----------------
$cfg = @{}
if (Test-Path $envFile) {
    foreach ($line in Get-Content -LiteralPath $envFile -Encoding UTF8) {
        if ($line -match '^\s*([A-Za-z0-9_.\-]+)\s*=\s*(.*)$') {
            $cfg[$matches[1]] = ($matches[2] -replace '\s+#.*$', '').Trim()
        }
    }
}
function Get-Key([string]$name) {
    if ($cfg.ContainsKey($name) -and $cfg[$name]) { return $cfg[$name] }
    $v = [Environment]::GetEnvironmentVariable($name)
    if ($v) { return $v }
    return $null
}

$keyA = Get-Key "ARK_API_KEY_2.1LITE"
$keyB = Get-Key "ARK_API_KEY_2.2TURBO"
if (-not $keyA) { Write-Host "[错误] 找不到 ARK_API_KEY_2.1LITE"; exit 1 }

$keys = @([pscustomobject]@{ Label = "A(lite)"; Key = $keyA })
if ($keyB) { $keys += [pscustomobject]@{ Label = "B(turbo)"; Key = $keyB } }

# ---------------- 行收集 ----------------
$script:Rows = New-Object System.Collections.ArrayList

function Add-Row {
    param($Tag, $KeyLabel, [int]$Chars, $Status, $Ms, $Err, $Meta)
    $row = [pscustomobject]@{
        ts = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss")
        tag = $Tag; key = $KeyLabel; chars = $Chars
        est_tokens = [int]($Chars / 8)
        status = [string]$Status; ms = [int]$Ms
        err = [string]$Err; meta = [string]$Meta
    }
    $line = ($row | ConvertTo-Json -Compress)
    Add-Content -LiteralPath $jsonl -Value $line -Encoding UTF8
    [void]$script:Rows.Add($row)
    $isOk = $false
    if ($row.status -match '^(\d+)/(\d+)$') { $isOk = ($matches[1] -eq $matches[2]) }
    elseif ($row.status -eq "200") { $isOk = $true }
    $verdict = if ($isOk) { "PASS" } else { "FAIL($($row.status) $($row.err))" }
    Write-Host ("  {0,-16} {1,-9} chars={2,-6} {3,6}ms  {4}" -f $row.tag, $row.key, $row.chars, $row.ms, $verdict)
    return $row
}

function Build-Payload([int]$Chars, [char]$Fill) {
    $text = [string]::new($Fill, $Chars)
    return (@{
        model      = $Model
        max_tokens = 32
        messages   = @(@{ role = "user"; content = ("只回复 OK。素材：" + $text) })
        thinking   = @{ type = "disabled" }
    } | ConvertTo-Json -Depth 6 -Compress)
}

function Invoke-Ark {
    param([string]$Key, [string]$Payload)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $status = "ERR"; $raw = ""; $meta = ""
    try {
        $resp = Invoke-WebRequest -Uri $Url -Method Post -UseBasicParsing `
            -Headers @{ Authorization = "Bearer $Key" } `
            -ContentType "application/json; charset=utf-8" `
            -Body ([System.Text.Encoding]::UTF8.GetBytes($Payload)) `
            -TimeoutSec 180
        $status = [int]$resp.StatusCode
        $raw = [string]$resp.Content
        if ($resp.Headers["x-request-id"]) { $meta = "x-request-id=" + $resp.Headers["x-request-id"] }
    } catch {
        $sr = $null
        if ($_.Exception.Response) {
            $status = [int]$_.Exception.Response.StatusCode
            try {
                $sr = New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream())
                $raw = $sr.ReadToEnd()
            } catch { $raw = "" } finally { if ($sr) { $sr.Dispose() } }
        } else {
            $status = "ERR"
            $raw = [string]$_.Exception.Message
        }
    }
    $sw.Stop()
    $errCode = ""
    if ($raw -match '"code"\s*:\s*"([^"]+)"') { $errCode = $matches[1] }
    elseif ($raw -match '"code"\s*:\s*(-?\d+)') { $errCode = $matches[1] }
    elseif ($raw -match '"error"\s*:\s*\{[^}]*"message"\s*:\s*"([^"]{0,80})') { $errCode = $matches[1] }
    return [pscustomobject]@{ Status = $status; Ms = $sw.ElapsedMilliseconds; Err = $errCode; Meta = $meta }
}

# ---------------- T-B1-1 配额维度矩阵 ----------------
function Invoke-QuotaMatrix {
    Write-Host "`n=== T-B1-1 配额维度矩阵 ==="
    Write-Host "[1] 单 Key 顺序：小输入 → 大输入（无预热，测绝对体积门槛）"
    foreach ($i in 1..$Repeat) {
        $r = Invoke-Ark -Key $keys[0].Key -Payload (Build-Payload $SmallChars 'x')
        Add-Row -Tag "seq-small" -KeyLabel $keys[0].Label -Chars $SmallChars -Status $r.Status -Ms $r.Ms -Err $r.Err -Meta $r.Meta | Out-Null
        Start-Sleep -Milliseconds 500
        $r = Invoke-Ark -Key $keys[0].Key -Payload (Build-Payload $BigChars 'x')
        Add-Row -Tag "seq-big-cold" -KeyLabel $keys[0].Label -Chars $BigChars -Status $r.Status -Ms $r.Ms -Err $r.Err -Meta $r.Meta | Out-Null
        Start-Sleep -Milliseconds 1200
    }

    Write-Host "[2] 双 Key 顺序：各发一次大输入"
    foreach ($k in $keys) {
        $r = Invoke-Ark -Key $k.Key -Payload (Build-Payload $BigChars 'x')
        Add-Row -Tag "seq2-big" -KeyLabel $k.Label -Chars $BigChars -Status $r.Status -Ms $r.Ms -Err $r.Err -Meta $r.Meta | Out-Null
        Start-Sleep -Milliseconds 1200
    }

    if ($keys.Count -lt 2) {
        Write-Host "[跳过] 阶段 3 需要第二个 Key"
        return
    }

    Write-Host "[3] 双 Key 并发：同时发大输入（全成功=Key级独立；全429=账号级共享）"
    foreach ($i in 1..$Repeat) {
        $jobs = foreach ($k in $keys) {
            $payload = Build-Payload $BigChars 'y'
            Start-Job -ScriptBlock {
                param($Key, $Payload, $Url, $Label, $Chars)
                [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
                $sw = [System.Diagnostics.Stopwatch]::StartNew()
                $status = "ERR"; $raw = ""
                try {
                    $resp = Invoke-WebRequest -Uri $Url -Method Post -UseBasicParsing `
                        -Headers @{ Authorization = "Bearer $Key" } `
                        -ContentType "application/json; charset=utf-8" `
                        -Body ([System.Text.Encoding]::UTF8.GetBytes($Payload)) -TimeoutSec 180
                    $status = [int]$resp.StatusCode; $raw = [string]$resp.Content
                } catch {
                    if ($_.Exception.Response) {
                        $status = [int]$_.Exception.Response.StatusCode
                        try {
                            $sr = New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream())
                            $raw = $sr.ReadToEnd()
                        } catch { }
                    } else { $status = "ERR"; $raw = [string]$_.Exception.Message }
                }
                $sw.Stop()
                $ec = ""
                if ($raw -match '"code"\s*:\s*"([^"]+)"') { $ec = $matches[1] }
                [pscustomobject]@{ Label = $Label; Status = $status; Ms = $sw.ElapsedMilliseconds; Err = $ec; Chars = $Chars }
            } -ArgumentList $k.Key, $payload, $Url, $k.Label, $BigChars
        }
        $jobs | Wait-Job -Timeout 240 | Out-Null
        foreach ($j in $jobs) {
            $res = Receive-Job $j
            Remove-Job $j -Force
            if ($res) {
                Add-Row -Tag "par-big" -KeyLabel $res.Label -Chars $res.Chars -Status $res.Status -Ms $res.Ms -Err $res.Err -Meta "concurrent" | Out-Null
            }
        }
        Start-Sleep -Milliseconds 1500
    }
}

# ---------------- T-B1-2 预热并发边界 ----------------
function Invoke-WarmupBoundary {
    Write-Host "`n=== T-B1-2 预热并发边界 ==="
    $warmupJs = Join-Path $env:USERPROFILE ".codex\ark-warmup.js"
    if (-not (Test-Path $warmupJs)) { $warmupJs = Join-Path $superRoot "codex\ark-warmup.js" }
    if (-not (Test-Path $warmupJs)) { Write-Host "[跳过] 找不到 ark-warmup.js"; return }

    $node = (Get-Command node -ErrorAction SilentlyContinue).Source
    if (-not $node) { Write-Host "[跳过] 找不到 node"; return }

    foreach ($lanes in 1..$MaxWarmupLanes) {
        Write-Host "  并发 lane = $lanes"
        $jobs = foreach ($n in 1..$lanes) {
            Start-Job -ScriptBlock {
                param($js, $nodePath)
                $sw = [System.Diagnostics.Stopwatch]::StartNew()
                $out = & $nodePath $js 2>&1 | Out-String
                $code = $LASTEXITCODE
                $sw.Stop()
                $tail = (($out -split "`r?`n") | Where-Object { $_.Trim() } | Select-Object -Last 1)
                [pscustomobject]@{ Code = $code; Ms = $sw.ElapsedMilliseconds; Tail = $tail }
            } -ArgumentList $warmupJs, $node
        }
        $jobs | Wait-Job -Timeout 300 | Out-Null
        $okCount = 0; $bad = @(); $maxMs = 0
        foreach ($j in $jobs) {
            $res = Receive-Job $j
            Remove-Job $j -Force
            if ($res) {
                if ($res.Code -eq 0) { $okCount++ } else { $bad += [string]$res.Tail }
                if ($res.Ms -gt $maxMs) { $maxMs = $res.Ms }
            }
        }
        Add-Row -Tag "warmup-lanes-$lanes" -KeyLabel "A(lite)" -Chars 50073 -Status ("{0}/{1}" -f $okCount, $lanes) -Ms $maxMs -Err (($bad | Select-Object -First 1) -replace '\s+', ' ') -Meta "concurrent-warmup" | Out-Null
        Start-Sleep -Seconds 3
    }
}

# ---------------- 主流程 ----------------
if (-not (Test-Path $jsonl)) {
    "# rate-probe 原始记录（每行一次请求）" | Out-File -LiteralPath $jsonl -Encoding UTF8
}

if ($Mode -eq "all" -or $Mode -eq "quota")  { Invoke-QuotaMatrix }
if ($Mode -eq "all" -or $Mode -eq "warmup") { Invoke-WarmupBoundary }

# ---------------- 汇总 ----------------
function Read-Rows {
    $out = New-Object System.Collections.ArrayList
    foreach ($line in Get-Content -LiteralPath $jsonl -Encoding UTF8) {
        if ($line -match '^\s*\{') {
            try { [void]$out.Add(($line | ConvertFrom-Json)) } catch { }
        }
    }
    return $out
}

$rows = Read-Rows

$parRows = @($rows | Where-Object { $_.tag -eq 'par-big' })
$parOk = 0; $parBad = 0; $parErr = @()
foreach ($r in $parRows) {
    if ($r.status -eq "200") { $parOk++ } else { $parBad++; $parErr += $r.err }
}

if ($parRows.Count -eq 0) {
    $conclusion = "未执行并发矩阵（缺第二个 Key），配额维度未判定。"
} elseif ($parBad -eq 0) {
    $conclusion = "双 Key 并发大输入 $parOk/$($parRows.Count) 全部成功 → 配额表现为 **Key 级独立**，多 Key 可等效扩容（样本仍小，需加量复核）。"
} elseif ($parOk -eq 0) {
    $conclusion = "双 Key 并发大输入全部失败（$($parErr -join ', ')）→ 配额表现为 **账号级共享**，多 Key 不能扩容；只能提额 + 分流 + 限速。"
} else {
    $conclusion = "双 Key 并发部分成功（$parOk 成功 / $parBad 失败）→ 疑似 **账号级共享但有余量**；扩容收益有限，按账号级保守设计。"
}

$safeLanes = 0
foreach ($n in 1..$MaxWarmupLanes) {
    $w = @($rows | Where-Object { $_.tag -eq "warmup-lanes-$n" })
    if ($w.Count -eq 0) { break }
    if ($w[0].status -match '^(\d+)/(\d+)$' -and $matches[1] -eq $matches[2]) { $safeLanes = $n } else { break }
}

$bigRows = @($rows | Where-Object { $_.tag -in @('seq-big-cold', 'seq2-big') })
$bigOk = @($bigRows | Where-Object { $_.status -eq '200' }).Count

$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("# rate-probe 结果（自动生成）")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("- 生成时间：$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
[void]$sb.AppendLine("- 端点：$Url")
[void]$sb.AppendLine("- 模型：$Model（thinking=disabled，max_tokens=32）")
[void]$sb.AppendLine("- 大输入：$BigChars 字符；小输入：$SmallChars 字符；重复：$Repeat 次")
[void]$sb.AppendLine("- 无预热大输入通过率：$bigOk/$($bigRows.Count)")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("## 配额维度结论")
[void]$sb.AppendLine("")
[void]$sb.AppendLine($conclusion)
[void]$sb.AppendLine("")
[void]$sb.AppendLine("## 预热并发边界")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("- 全部成功的最大并发 lane 数：**$safeLanes**")
if ($safeLanes -gt 0) {
    [void]$sb.AppendLine("- 建议调度默认并行度：**$safeLanes**（留一档余量取 $([Math]::Max(1, $safeLanes - 1))）")
} else {
    [void]$sb.AppendLine("- 结论缺失：预热并发矩阵未跑或全部失败。")
}
[void]$sb.AppendLine("")
[void]$sb.AppendLine("## 明细")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("| tag | key | chars | status | ms | err |")
[void]$sb.AppendLine("|---|---|---|---|---|---|")
foreach ($r in $rows) {
    [void]$sb.AppendLine(("| {0} | {1} | {2} | {3} | {4} | {5} |" -f $r.tag, $r.key, $r.chars, $r.status, $r.ms, ($r.err -replace '\|', '/')))
}

$sb.ToString() | Out-File -LiteralPath $results -Encoding UTF8
Write-Host "`n[完成] 结果：$results"
Write-Host "[完成] 原始记录：$jsonl"
