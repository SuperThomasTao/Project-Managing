<#
pet.ps1 — Super Agent 桌宠（S5）

定位：只读的薄客户端。轮询 Hub 的 /api/tasks，桌面托盘显示状态灯，任务交付时气泡提示 + SAPI 语音播报。
不写业务状态、不影响调度；关掉不影响 Hub。

用法：
  powershell -ExecutionPolicy Bypass -File .\pet.ps1
  powershell -ExecutionPolicy Bypass -File .\pet.ps1 -Hub http://127.0.0.1:8770 -Mute

托盘右键菜单：打开看板 / 静音切换 / 退出。
#>

param(
    [string]$Hub = "http://127.0.0.1:8770",
    [int]$IntervalSec = 10,
    [switch]$Mute,
    [string]$Token = $env:HUB_TOKEN
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Speech

$state = @{
    Muted   = [bool]$Mute
    LastDelivered = -1
    LastFail = -1
    LastError = ""
}

$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$chinese = $synth.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'zh*' } | Select-Object -First 1
if ($chinese) { $synth.SelectVoice($chinese.VoiceInfo.Name) }
$synth.Rate = 1

$notify = New-Object System.Windows.Forms.NotifyIcon
$notify.Icon = [System.Drawing.SystemIcons]::Information
$notify.Text = "Super Agent"
$notify.Visible = $true

$menu = New-Object System.Windows.Forms.ContextMenuStrip

$itemOpen = New-Object System.Windows.Forms.ToolStripMenuItem("打开看板")
$itemOpen.add_Click({ Start-Process $Hub })
$menu.Items.Add($itemOpen) | Out-Null

$itemMute = New-Object System.Windows.Forms.ToolStripMenuItem("静音播报")
$itemMute.add_Click({
    $state.Muted = -not $state.Muted
    $itemMute.Text = if ($state.Muted) { "开启播报" } else { "静音播报" }
    $notify.Text = "Super Agent（$(if ($state.Muted) { '静音' } else { '播报开' })）"
})
$menu.Items.Add($itemMute) | Out-Null

$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator)) | Out-Null

$itemExit = New-Object System.Windows.Forms.ToolStripMenuItem("退出")
$itemExit.add_Click({
    $notify.Visible = $false
    $notify.Dispose()
    [System.Windows.Forms.Application]::Exit()
})
$menu.Items.Add($itemExit) | Out-Null

$notify.ContextMenuStrip = $menu

function Get-Board {
    $url = "$Hub/api/tasks"
    if ($Token) { $url += "?token=$Token" }
    try {
        $resp = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 8
        return ($resp.Content | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Say-It([string]$text) {
    if ($state.Muted -or -not $text) { return }
    try { $synth.SpeakAsync($text) | Out-Null } catch { }
}

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = $IntervalSec * 1000
$timer.add_Tick({
    $board = Get-Board
    if ($null -eq $board) {
        $notify.Text = "Super Agent（Hub 离线）"
        if ($state.LastError -ne "offline") {
            $state.LastError = "offline"
            $notify.ShowBalloonTip(3000, "Super Agent", "Hub 失联：$Hub", [System.Windows.Forms.ToolTipIcon]::Warning)
        }
        return
    }
    $state.LastError = ""

    $tasks = @($board.tasks)
    $done = @($tasks | Where-Object { $_.state -eq '交付' })
    $fail = @($tasks | Where-Object { $_.state -eq '打回' })
    $running = @($tasks | Where-Object { $_.state -eq '进行' })
    $pending = @($tasks | Where-Object { $_.state -eq '待派' })

    $notify.Text = "Super Agent｜交付 $($done.Count)｜进行 $($running.Count)｜打回 $($fail.Count)｜待派 $($pending.Count)"

    if ($state.LastDelivered -lt 0) {
        $state.LastDelivered = $done.Count
        $state.LastFail = $fail.Count
        return
    }

    if ($done.Count -gt $state.LastDelivered) {
        $newOnes = $done | Sort-Object finished_at -Descending | Select-Object -First 1
        $label = if ($newOnes) { "$($newOnes.project) $($newOnes.task)" } else { "新任务" }
        $title = if ($newOnes) { " $($newOnes.title)" } else { "" }
        $notify.ShowBalloonTip(4000, "交付完成：$label", "$title", [System.Windows.Forms.ToolTipIcon]::Info)
        Say-It("交付完成，$label。$title")
    }
    if ($fail.Count -gt $state.LastFail) {
        $bad = $fail | Sort-Object finished_at -Descending | Select-Object -First 1
        $label = if ($bad) { "$($bad.project) $($bad.task)" } else { "有任务" }
        $notify.ShowBalloonTip(4000, "被打回：$label", "去看板查看失败原因", [System.Windows.Forms.ToolTipIcon]::Warning)
        Say-It("注意，$label 被打回。")
    }

    $state.LastDelivered = $done.Count
    $state.LastFail = $fail.Count
})

$timer.Start()
$notify.ShowBalloonTip(2500, "Super Agent", "桌宠已启动，监视 $Hub", [System.Windows.Forms.ToolTipIcon]::Info)
[System.Windows.Forms.Application]::Run()
