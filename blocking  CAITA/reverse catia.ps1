# CATIA 联网封锁 —— 撤销脚本（对应 block-catia-internet.ps1）
# 作用：
#   1) 删除防火墙组 CATIA_Offline 下所有出站阻止规则
#   2) 清理按显示名 "Block CATIA - *" 创建的遗留规则
#   3) 恢复被封锁脚本删掉的 "CATIA" 入站放行规则（可选，见 -KeepInbound）
#   4) 输出当前防火墙状态，确认 CATIA 已恢复联网
#
# 用法：右键本文件 →「使用 PowerShell 运行」，脚本会自动申请管理员权限
# 参数：
#   -KeepInbound   不恢复入站放行规则（更安全，CATIA 功能不受影响）
#   -Preview       只列出将被删除的规则，不实际执行

[CmdletBinding()]
param(
    [switch]$KeepInbound,
    [switch]$Preview
)

# ---------- 自动提权 ----------
$principal = New-Object Security.Principal.WindowsPrincipal(
    [Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    if ($KeepInbound) { $argList += '-KeepInbound' }
    if ($Preview)     { $argList += '-Preview' }
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $argList
    return
}

$ErrorActionPreference = 'Stop'
$group = 'CATIA_Offline'
$bin   = 'D:\CATIA\win_b64\code\bin'

Write-Host ''
Write-Host '=== CATIA 联网封锁 - 撤销 ===' -ForegroundColor Cyan
if ($Preview) { Write-Host '[预览模式] 只显示，不修改' -ForegroundColor Magenta }
Write-Host ''

# ---------- 1. 收集待删除规则 ----------
$groupRules = @(Get-NetFirewallRule -Group $group -ErrorAction SilentlyContinue)
$nameRules  = @(Get-NetFirewallRule -DisplayName 'Block CATIA - *' -ErrorAction SilentlyContinue)

$toRemove = @($groupRules) + @($nameRules) |
            Where-Object { $_ } |
            Sort-Object Name -Unique

if ($toRemove.Count -eq 0) {
    Write-Host '没有找到任何封锁规则，无需撤销。' -ForegroundColor Yellow
    if (-not $Preview -and -not $KeepInbound) {
        Write-Host '继续检查入站放行规则…' -ForegroundColor DarkGray
    }
} else {
    Write-Host "找到 $($toRemove.Count) 条封锁规则：" -ForegroundColor White
    $toRemove | ForEach-Object {
        '  - {0}  ({1})' -f $_.DisplayName, $_.Direction
    }
    if ($Preview) {
        Write-Host ''
        Write-Host '[预览] 未实际删除。去掉 -Preview 参数即可执行。' -ForegroundColor Magenta
    } else {
        $toRemove | Remove-NetFirewallRule
        Write-Host ''
        Write-Host "已删除 $($toRemove.Count) 条封锁规则。" -ForegroundColor Green
    }
}

# ---------- 2. 恢复入站放行规则 ----------
if ($Preview) {
    # 预览模式不做任何修改
} elseif ($KeepInbound) {
    Write-Host '已指定 -KeepInbound，跳过恢复入站规则。' -ForegroundColor Yellow
} else {
    $cnext = Join-Path $bin 'cnext.exe'
    $exist = @(Get-NetFirewallRule -DisplayName 'CATIA' -ErrorAction SilentlyContinue |
               Where-Object Direction -eq 'Inbound')

    if ($exist.Count -gt 0) {
        Write-Host "入站放行规则已存在（$($exist.Count) 条），无需恢复。" -ForegroundColor Yellow
    } elseif (Test-Path $cnext) {
        New-NetFirewallRule -DisplayName 'CATIA' -Direction Inbound -Program $cnext `
            -Action Allow -Profile Public | Out-Null
        Write-Host '已恢复入站放行规则（CATIA / cnext.exe / Public）。' -ForegroundColor Green
        Write-Host '  提示：该规则允许局域网其他机器连入 CATIA，单机使用不需要；' -ForegroundColor DarkYellow
        Write-Host '        不想要就加 -KeepInbound 参数，不影响 CATIA 任何功能。' -ForegroundColor DarkYellow
    } else {
        Write-Warning "找不到 $cnext，跳过入站规则恢复。"
    }
}

# ---------- 3. 验证 ----------
Write-Host ''
Write-Host '=== 当前状态 ===' -ForegroundColor Cyan
$left = @(Get-NetFirewallRule -Group $group -ErrorAction SilentlyContinue)
Write-Host ("CATIA_Offline 组剩余规则: {0}" -f $left.Count)

Get-NetFirewallProfile | Select-Object Name, Enabled, DefaultOutboundAction |
    Format-Table -AutoSize | Out-String -Width 120 | Write-Host

$catiaRules = @(Get-NetFirewallRule -DisplayName '*CATIA*' -ErrorAction SilentlyContinue)
if ($catiaRules.Count -gt 0) {
    Write-Host '当前 CATIA 相关规则：'
    $catiaRules | ForEach-Object {
        $prog = ($_ | Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue).Program
        '  {0,-22} {1,-9} {2,-6} {3}' -f $_.DisplayName, $_.Direction, $_.Action, $prog
    }
} else {
    Write-Host '当前没有任何 CATIA 相关防火墙规则。' -ForegroundColor Yellow
}

Write-Host ''
if ($left.Count -eq 0) {
    Write-Host '[完成] 出站封锁已全部解除，CATIA 恢复正常联网。' -ForegroundColor Green
    Write-Host '  若 CATIA 之前异常，请完全退出后重新启动（任务管理器确认没有残留的 CNEXT.exe）。' -ForegroundColor DarkGray
} else {
    Write-Host '[注意] 仍有出站规则残留，请手动检查。' -ForegroundColor Red
}
Write-Host ''
Read-Host '按 Enter 关闭'
