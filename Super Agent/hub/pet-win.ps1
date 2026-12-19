# pet-win.ps1 — Super Agent 桌面小猫浮窗（D3 桌宠常驻壳最小可运行版）
# 只读轮询 Hub，不写业务状态；关闭浮窗不会影响 Hub。

param(
    [string]$Hub = "http://127.0.0.1:8770",
    [int]$IntervalSec = 10,
    [switch]$Mute
)

$Hub = $Hub.TrimEnd('/')
if ($IntervalSec -lt 1) { $IntervalSec = 10 }

Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName WindowsBase

$voiceState = @{
    Synth = $null
    Available = $false
    Muted = [bool]$Mute
}

try {
    Add-Type -AssemblyName System.Speech
    $speechSynth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $zhVoice = $null
    foreach ($installedVoice in $speechSynth.GetInstalledVoices()) {
        if (-not $installedVoice.Enabled) { continue }
        $voiceInfo = $installedVoice.VoiceInfo
        if ($null -ne $voiceInfo -and $null -ne $voiceInfo.Culture -and $voiceInfo.Culture.Name.StartsWith('zh', [System.StringComparison]::OrdinalIgnoreCase)) {
            $zhVoice = $voiceInfo.Name
            break
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($zhVoice)) {
        $speechSynth.SelectVoice($zhVoice)
    }
    $voiceState.Synth = $speechSynth
    $voiceState.Available = $true
}
catch {
    $voiceState.Synth = $null
    $voiceState.Available = $false
}

function Invoke-PetSpeak {
    param([string]$Text)

    if ($voiceState.Muted -or -not $voiceState.Available -or [string]::IsNullOrWhiteSpace($Text)) {
        return
    }

    try {
        [void]$voiceState.Synth.SpeakAsync($Text)
    }
    catch {
    }
}

$scriptDir = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($scriptDir)) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
$gifPath = Join-Path $scriptDir 'assets\cat.gif'

$window = New-Object System.Windows.Window
$window.Width = 180.0
$window.Height = 180.0
$window.WindowStyle = [System.Windows.WindowStyle]::None
$window.AllowsTransparency = $true
$window.Background = [System.Windows.Media.Brushes]::Transparent
$window.Topmost = $true
$window.ShowInTaskbar = $false
$window.ResizeMode = [System.Windows.ResizeMode]::NoResize
$window.Title = 'Super Agent 小猫'

$workArea = [System.Windows.SystemParameters]::WorkArea
$window.Left = $workArea.Right - $window.Width - 12.0
$window.Top = $workArea.Bottom - $window.Height - 12.0

$root = New-Object System.Windows.Controls.Grid
$root.Background = [System.Windows.Media.Brushes]::Transparent
$window.Content = $root

$statusBorder = New-Object System.Windows.Controls.Border
$statusBorder.Background = New-Object System.Windows.Media.SolidColorBrush -ArgumentList ([System.Windows.Media.Color]::FromArgb(178, 18, 18, 22))
$statusBorder.CornerRadius = New-Object System.Windows.CornerRadius -ArgumentList 9.0
$statusBorder.Padding = New-Object System.Windows.Thickness -ArgumentList 9.0, 3.0, 9.0, 4.0
$statusBorder.HorizontalAlignment = [System.Windows.HorizontalAlignment]::Center
$statusBorder.VerticalAlignment = [System.Windows.VerticalAlignment]::Bottom
$statusBorder.Margin = New-Object System.Windows.Thickness -ArgumentList 0.0, 0.0, 0.0, 7.0
$statusBorder.MaxWidth = 168.0

$statusText = New-Object System.Windows.Controls.TextBlock
$statusText.Text = '正在连接 Hub…'
$statusText.Foreground = [System.Windows.Media.Brushes]::White
$statusText.FontSize = 11.0
$statusText.TextAlignment = [System.Windows.TextAlignment]::Center
$statusText.TextTrimming = [System.Windows.TextTrimming]::CharacterEllipsis
$statusBorder.Child = $statusText

$bubbleBorder = New-Object System.Windows.Controls.Border
$bubbleBorder.Background = New-Object System.Windows.Media.SolidColorBrush -ArgumentList ([System.Windows.Media.Color]::FromArgb(238, 255, 255, 255))
$bubbleBorder.BorderBrush = New-Object System.Windows.Media.SolidColorBrush -ArgumentList ([System.Windows.Media.Color]::FromArgb(255, 214, 214, 214))
$bubbleBorder.BorderThickness = New-Object System.Windows.Thickness -ArgumentList 1.0
$bubbleBorder.CornerRadius = New-Object System.Windows.CornerRadius -ArgumentList 10.0
$bubbleBorder.Padding = New-Object System.Windows.Thickness -ArgumentList 10.0, 6.0, 10.0, 7.0
$bubbleBorder.Margin = New-Object System.Windows.Thickness -ArgumentList 8.0, 8.0, 8.0, 0.0
$bubbleBorder.HorizontalAlignment = [System.Windows.HorizontalAlignment]::Stretch
$bubbleBorder.VerticalAlignment = [System.Windows.VerticalAlignment]::Top
$bubbleBorder.MaxWidth = 164.0
$bubbleBorder.Visibility = [System.Windows.Visibility]::Collapsed

$bubbleText = New-Object System.Windows.Controls.TextBlock
$bubbleText.Foreground = New-Object System.Windows.Media.SolidColorBrush -ArgumentList ([System.Windows.Media.Color]::FromArgb(255, 30, 30, 30))
$bubbleText.FontSize = 11.0
$bubbleText.TextWrapping = [System.Windows.TextWrapping]::Wrap
$bubbleBorder.Child = $bubbleText

$catHost = $null
$animTimer = $null

if (Test-Path -LiteralPath $gifPath -PathType Leaf) {
    $catImage = New-Object System.Windows.Controls.Image
    $catImage.Width = 128.0
    $catImage.Height = 128.0
    $catImage.Stretch = [System.Windows.Media.Stretch]::Uniform
    $catImage.HorizontalAlignment = [System.Windows.HorizontalAlignment]::Center
    $catImage.VerticalAlignment = [System.Windows.VerticalAlignment]::Center
    $catImage.Margin = New-Object System.Windows.Thickness -ArgumentList 0.0, 14.0, 0.0, 25.0

    $gifUri = New-Object System.Uri -ArgumentList $gifPath
    $imageReady = $false

    try {
        $decoder = New-Object System.Windows.Media.Imaging.GifBitmapDecoder -ArgumentList `
            $gifUri, `
            ([System.Windows.Media.Imaging.BitmapCreateOptions]::PreservePixelFormat), `
            ([System.Windows.Media.Imaging.BitmapCacheOption]::OnLoad)

        $frames = @($decoder.Frames)
        if ($frames.Count -eq 0) {
            throw 'GIF 中没有可显示的帧。'
        }

        $catImage.Source = $frames[0]

        if ($frames.Count -gt 1) {
            $frameDelays = New-Object 'System.Collections.Generic.List[int]'

            foreach ($frame in $frames) {
                $delayCentiseconds = 10
                $metadata = $frame.Metadata

                if ($metadata -is [System.Windows.Media.Imaging.BitmapMetadata] -and $metadata.ContainsQuery('/grctlext/Delay')) {
                    $rawDelay = $metadata.GetQuery('/grctlext/Delay')
                    $parsedDelay = 0
                    if ([int]::TryParse([string]$rawDelay, [System.Globalization.NumberStyles]::Integer, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$parsedDelay) -and $parsedDelay -gt 0) {
                        $delayCentiseconds = $parsedDelay
                    }
                }

                [void]$frameDelays.Add($delayCentiseconds)
            }

            $animState = @{
                Index = 0
                Frames = $frames
                Delays = $frameDelays
            }

            $animTimer = New-Object System.Windows.Threading.DispatcherTimer
            $animTimer.Interval = [TimeSpan]::FromMilliseconds([Math]::Max(20, $frameDelays[0] * 10))
            $animTimer.Add_Tick({
                $animState.Index = ($animState.Index + 1) % $animState.Frames.Count
                $catImage.Source = $animState.Frames[$animState.Index]
                $nextDelay = [Math]::Max(20, $animState.Delays[$animState.Index] * 10)
                $animTimer.Interval = [TimeSpan]::FromMilliseconds($nextDelay)
            })
            $animTimer.Start()
        }

        $imageReady = $true
    }
    catch {
        try {
            $staticImage = New-Object System.Windows.Media.Imaging.BitmapImage
            $staticImage.BeginInit()
            $staticImage.CacheOption = [System.Windows.Media.Imaging.BitmapCacheOption]::OnLoad
            $staticImage.UriSource = $gifUri
            $staticImage.EndInit()
            $catImage.Source = $staticImage
            $imageReady = $true
        }
        catch {
            $imageReady = $false
        }
    }

    if ($imageReady) {
        $catHost = $catImage
    }
}

if ($null -eq $catHost) {
    $catEmoji = New-Object System.Windows.Controls.TextBlock
    $catEmoji.Text = [char]::ConvertFromUtf32(0x1F431)
    $catEmoji.FontFamily = New-Object System.Windows.Media.FontFamily -ArgumentList 'Segoe UI Emoji'
    $catEmoji.FontSize = 76.0
    $catEmoji.HorizontalAlignment = [System.Windows.HorizontalAlignment]::Center
    $catEmoji.VerticalAlignment = [System.Windows.VerticalAlignment]::Center
    $catEmoji.Margin = New-Object System.Windows.Thickness -ArgumentList 0.0, 10.0, 0.0, 24.0
    $catHost = $catEmoji
}

[void]$root.Children.Add($catHost)
[void]$root.Children.Add($statusBorder)
[void]$root.Children.Add($bubbleBorder)

$bubbleState = @{
    Queue = New-Object 'System.Collections.Generic.Queue[string]'
    Showing = $false
}

$bubbleTimer = New-Object System.Windows.Threading.DispatcherTimer
$bubbleTimer.Interval = [TimeSpan]::FromSeconds(4)
$bubbleTimer.Add_Tick({
    $bubbleTimer.Stop()
    $bubbleBorder.Visibility = [System.Windows.Visibility]::Collapsed
    $bubbleState.Showing = $false
    Show-NextBubble
})

function Show-NextBubble {
    if ($bubbleState.Showing -or $bubbleState.Queue.Count -eq 0) {
        return
    }

    $bubbleState.Showing = $true
    $bubbleText.Text = [string]$bubbleState.Queue.Dequeue()
    $bubbleBorder.Opacity = 1.0
    $bubbleBorder.Visibility = [System.Windows.Visibility]::Visible
    $bubbleTimer.Stop()
    $bubbleTimer.Start()
}

function Show-Bubble {
    param(
        [string]$Message,
        [string]$SpeakText
    )

    if ([string]::IsNullOrWhiteSpace($Message)) {
        return
    }

    $bubbleState.Queue.Enqueue($Message)
    Show-NextBubble

    if ([string]::IsNullOrWhiteSpace($SpeakText)) {
        $SpeakText = $Message
    }
    Invoke-PetSpeak -Text $SpeakText
}

function Open-Board {
    try {
        Start-Process -FilePath $Hub
    }
    catch {
    }
}

$menu = New-Object System.Windows.Controls.ContextMenu
$openMenuItem = New-Object System.Windows.Controls.MenuItem
$openMenuItem.Header = '打开看板'
$openMenuItem.Add_Click({ Open-Board })

$exitMenuItem = New-Object System.Windows.Controls.MenuItem
$exitMenuItem.Header = '退出'
$exitMenuItem.Add_Click({ $window.Close() })

$muteMenuItem = New-Object System.Windows.Controls.MenuItem
if ($Mute) {
    $muteMenuItem.Header = '恢复播报'
}
else {
    $muteMenuItem.Header = '静音播报'
}
$muteMenuItem.Add_Click({
    $voiceState.Muted = -not $voiceState.Muted
    if ($voiceState.Muted) {
        $muteMenuItem.Header = '恢复播报'
        if ($voiceState.Available) {
            try {
                $voiceState.Synth.SpeakAsyncCancelAll()
            }
            catch {
            }
        }
    }
    else {
        $muteMenuItem.Header = '静音播报'
    }
})

[void]$menu.Items.Add($openMenuItem)
[void]$menu.Items.Add($muteMenuItem)
[void]$menu.Items.Add($exitMenuItem)
$window.ContextMenu = $menu

$pollState = @{
    LastDelivered = -1
    LastRejected = -1
    Started = $false
}

function Get-Board {
    try {
        $response = Invoke-WebRequest -Uri "$Hub/api/tasks" -UseBasicParsing -TimeoutSec 8
        return ($response.Content | ConvertFrom-Json)
    }
    catch {
        return $null
    }
}

function Update-Hub {
    $board = Get-Board

    if ($null -eq $board) {
        $statusText.Text = 'Hub 离线'
        return
    }

    $tasks = @($board.tasks)
    $delivered = @($tasks | Where-Object { $_.state -eq '交付' })
    $rejected = @($tasks | Where-Object { $_.state -eq '打回' })
    $running = @($tasks | Where-Object { $_.state -eq '进行' })

    $statusText.Text = "交付 $($delivered.Count) · 进行 $($running.Count) · 打回 $($rejected.Count)"

    if ($pollState.LastDelivered -lt 0) {
        $pollState.LastDelivered = $delivered.Count
        $pollState.LastRejected = $rejected.Count
        return
    }

    if ($delivered.Count -gt $pollState.LastDelivered) {
        $latest = $delivered | Sort-Object -Property finished_at -Descending | Select-Object -First 1
        $label = '新任务'
        $speakProject = ''
        $speakTask = ''
        if ($null -ne $latest) {
            $speakProject = [string]$latest.project
            $speakTask = [string]$latest.task
            $candidate = "$speakProject $speakTask".Trim()
            if ($candidate) {
                $label = $candidate
            }
        }
        if (-not [string]::IsNullOrWhiteSpace($speakProject) -and -not [string]::IsNullOrWhiteSpace($speakTask)) {
            $speakText = "任务完成：$speakProject 的 $speakTask"
        }
        else {
            $speakText = "任务完成：$label"
        }
        Show-Bubble "交付完成：$label" -SpeakText $speakText
    }

    if ($rejected.Count -gt $pollState.LastRejected) {
        $latest = $rejected | Sort-Object -Property finished_at -Descending | Select-Object -First 1
        $label = '有任务'
        $speakProject = ''
        $speakTask = ''
        if ($null -ne $latest) {
            $speakProject = [string]$latest.project
            $speakTask = [string]$latest.task
            $candidate = "$speakProject $speakTask".Trim()
            if ($candidate) {
                $label = $candidate
            }
        }
        if (-not [string]::IsNullOrWhiteSpace($speakProject) -and -not [string]::IsNullOrWhiteSpace($speakTask)) {
            $speakText = "任务被打回：$speakProject 的 $speakTask"
        }
        else {
            $speakText = "任务被打回：$label"
        }
        Show-Bubble "被打回：$label" -SpeakText $speakText
    }

    $pollState.LastDelivered = $delivered.Count
    $pollState.LastRejected = $rejected.Count
}

$pollTimer = New-Object System.Windows.Threading.DispatcherTimer
$pollTimer.Interval = [TimeSpan]::FromSeconds($IntervalSec)
$pollTimer.Add_Tick({ Update-Hub })

$window.Add_MouseLeftButtonDown({
    param($sender, $eventArgs)
    try {
        $window.DragMove()
    }
    catch {
    }
})

$window.Add_MouseDoubleClick({ Open-Board })

$window.Add_ContentRendered({
    if (-not $pollState.Started) {
        $pollState.Started = $true
        Update-Hub
        $pollTimer.Start()
    }
})

$window.Add_Closed({
    if ($pollTimer) { $pollTimer.Stop() }
    if ($animTimer) { $animTimer.Stop() }
    if ($bubbleTimer) { $bubbleTimer.Stop() }
    if ($voiceState.Available) {
        try {
            $voiceState.Synth.SpeakAsyncCancelAll()
            $voiceState.Synth.Dispose()
        }
        catch {
        }
    }
})

[void]$window.ShowDialog()