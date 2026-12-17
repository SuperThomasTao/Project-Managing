#Requires -RunAsAdministrator
# 封锁 CATIA 出站联网（进程级 Windows 防火墙规则）
# 用法：右键“使用 PowerShell 运行”，或在管理员 PowerShell 里执行本文件
# 全部规则归入组 CATIA_Offline，可随时一键启停（见文件末尾说明）

$ErrorActionPreference = 'Stop'
$bin   = 'D:\CATIA\win_b64\code\bin'
$group = 'CATIA_Offline'

# 必锁 + 外围联网程序（静态导入 winsock/wininet 确认会联网的）
$targets = @(
  'CNEXT.exe','CATSTART.exe','3DSWebHelper.exe',
  'CATSoftwareMgt.exe','CATSoftwareMgtB.exe','CATSoftwareMgtAdmin.exe',
  'DSCheckLS.exe','raysat.exe','rayserver.exe','orbixd.exe','BBPortChecker.exe',
  'CATSysDemon.exe','CATCsbUDDaemon.exe','GW0SRVMG.exe','JS0TLN.exe',
  'MfgPPIG1Imp.exe','DNBRRSVRC_IF_SIM_RPC_RTM.exe','DNBRRSVRC_IF_SIM_RPC_VTM.exe'
)

# 清掉本组旧规则，脚本可重复运行
Get-NetFirewallRule -Group $group -ErrorAction SilentlyContinue | Remove-NetFirewallRule

$n = 0
foreach ($e in $targets) {
  $p = Join-Path $bin $e
  if (-not (Test-Path $p)) { Write-Warning "未找到: $p"; continue }
  New-NetFirewallRule -DisplayName "Block CATIA - $e" -Group $group `
    -Direction Outbound -Program $p -Action Block -Profile Any -Protocol Any | Out-Null
  $n++
}

# 删除安装程序建的两条“入站放行”规则（方向反了，对断网无用还放开外部连入）
Get-NetFirewallRule -DisplayName 'CATIA' -ErrorAction SilentlyContinue |
  Where-Object Direction -eq 'Inbound' | Remove-NetFirewallRule

Write-Host "已封锁 $n 个 CATIA 程序的出站联网（组: $group）" -ForegroundColor Green
Write-Host "撤销：Get-NetFirewallRule -Group '$group' | Remove-NetFirewallRule" -ForegroundColor Yellow
Write-Host "临时全开：Get-NetFirewallRule -Group '$group' | Disable-NetFirewallRule" -ForegroundColor Yellow
Write-Host "临时全关：Get-NetFirewallRule -Group '$group' | Enable-NetFirewallRule" -ForegroundColor Yellow
