param(
    [string]$PromptFile = "",
    [string]$Prompt = "",
    [string]$Workspace = "d:\My File\Cursor Project\Project Managing",
    [string]$LogPath = "",
    [string]$Replay = ""
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
try { $OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
try { $Host.UI.RawUI.WindowTitle = "Jack subagent watch - Cursor CLI" } catch {}
if (-not $LogPath) { $LogPath = Join-Path $env:TEMP "jack-watch.log" }

function Out-Log([string]$s) {
    try { Add-Content -Path $LogPath -Value $s -Encoding UTF8 } catch {}
}

function Show-Line([string]$line) {
    $t = $line.Trim()
    if (-not $t.StartsWith("{")) { return }
    try { $o = $t | ConvertFrom-Json } catch { return }
    switch ($o.type) {
        "system" {
            if ($o.subtype -eq "init") {
                Write-Host ("[init] model=" + $o.model + "  session=" + $o.session_id) -ForegroundColor DarkGray
            }
        }
        "assistant" {
            $txt = (@($o.message.content) | Where-Object { $_.type -eq "text" } | ForEach-Object { $_.text }) -join "`n"
            if ($txt) {
                Write-Host ""
                Write-Host "[parent agent] " -ForegroundColor Cyan -NoNewline
                Write-Host $txt
                Out-Log ("[parent] " + $txt)
            }
        }
        "tool_call" {
            $tc = $o.tool_call
            if ($tc.taskToolCall) {
                if ($o.subtype -eq "started") {
                    $a = $tc.taskToolCall.args
                    $st = ($a.subagentType | ConvertTo-Json -Compress -Depth 6)
                    $head = "[TASK -> subagent]  subagentType=" + $st + "  model=" + $a.model
                    Write-Host ""
                    Write-Host $head -ForegroundColor Yellow
                    Write-Host ("    prompt: " + $a.prompt) -ForegroundColor DarkYellow
                    Out-Log $head
                    Out-Log ("    prompt: " + $a.prompt)
                }
                elseif ($o.subtype -eq "completed") {
                    $res = $tc.taskToolCall.result.success
                    $txt = (@($res.conversationSteps) | ForEach-Object { $_.assistantMessage.text }) -join "`n"
                    Write-Host ""
                    Write-Host ("[TASK <- subagent]  agentId=" + $res.agentId + "  durationMs=" + $res.durationMs) -ForegroundColor Green
                    Write-Host $txt
                    Out-Log ("[subagent reply] agentId=" + $res.agentId + " durationMs=" + $res.durationMs)
                    Out-Log $txt
                }
            }
            elseif ($o.subtype -eq "started" -or $o.subtype -eq "completed") {
                $name = ""
                foreach ($p in $tc.PSObject.Properties) { $name = $p.Name; break }
                if ($name -ne "taskToolCall") {
                    Write-Host ("[tool " + $o.subtype + "] " + $name) -ForegroundColor DarkGray
                }
            }
        }
        "result" {
            Write-Host ""
            Write-Host "[final] " -ForegroundColor Magenta -NoNewline
            Write-Host ([string]$o.result)
            Out-Log ("[final] " + [string]$o.result)
        }
    }
}

Write-Host ("log: " + $LogPath) -ForegroundColor DarkGray
Set-Content -Path $LogPath -Value ("log start " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss")) -Encoding UTF8

if ($Replay) {
    Get-Content -Path $Replay -Encoding UTF8 | ForEach-Object { Show-Line $_ }
    return
}

if ($PromptFile) { $Prompt = (Get-Content -Path $PromptFile -Raw -Encoding UTF8).Trim() }
if (-not $Prompt) { Write-Host "no prompt" -ForegroundColor Red; return }

$cli = Join-Path $env:USERPROFILE ".local\bin\agent.cmd"
$ws = $Workspace.TrimEnd("\")
$args = '-p --force --trust --workspace "' + $ws + '" --output-format stream-json "' + ($Prompt -replace '"', '\"') + '"'

Write-Host ""
Write-Host ("$ " + $cli + " " + $args) -ForegroundColor White
Write-Host ""

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $cli
$psi.Arguments = $args
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
$psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
$psi.WorkingDirectory = $ws

$proc = New-Object System.Diagnostics.Process
$proc.StartInfo = $psi
[void]$proc.Start()

while (-not $proc.StandardOutput.EndOfStream) {
    $line = $proc.StandardOutput.ReadLine()
    if ($null -ne $line) { Show-Line $line }
}
$err = $proc.StandardError.ReadToEnd()
$proc.WaitForExit()
if ($err -and $err.Trim()) {
    Write-Host "[stderr] " -ForegroundColor DarkRed -NoNewline
    Write-Host $err
}
Write-Host ""
Write-Host ("[exit] " + $proc.ExitCode) -ForegroundColor DarkGray
Write-Host "Press Enter to close this window."
[void](Read-Host)
