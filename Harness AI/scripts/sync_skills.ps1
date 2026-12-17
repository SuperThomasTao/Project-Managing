# -*- coding: utf-8 -*-
<#
技能同步脚本：把 skills CLI 管理的全局技能（~/.agents/skills）镜像到 Cursor 自己的技能库。

为什么需要：
  `npx skills update -g` 更新的是 ~/.agents/skills（有锁文件、可回滚）。
  但 Cursor 实测是从 ~/.cursor/skills 读技能（不是 ~/.cursor/skills-cursor，那是内部技能目录），
  所以更新后必须镜像一次。

实测记录（2026-12-17）：
  放到 ~/.agents/skills 或 AgentStores\...\files\skills 都不触发；
  放到 ~/.cursor/skills 后，执行AI 会自动跑 xlsx 技能的 COM 重算（文件由 Excel 16.0 保存）。

用法：
  powershell -ExecutionPolicy Bypass -File "Harness AI\scripts\sync_skills.ps1"          # 同步
  powershell -ExecutionPolicy Bypass -File "Harness AI\scripts\sync_skills.ps1" -Check    # 只看差异
  powershell -ExecutionPolicy Bypass -File "Harness AI\scripts\sync_skills.ps1" -Prune    # 顺带删掉目标侧多余技能

日常两步：npx skills update -g -y  然后跑本脚本。
#>
param(
    [string]$Source = (Join-Path $env:USERPROFILE ".agents\skills"),
    [string]$Target = (Join-Path $env:USERPROFILE ".cursor\skills"),
    [switch]$Check,
    [switch]$Prune
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $Source)) { Write-Host "[错误] 源目录不存在：$Source" -ForegroundColor Red; exit 1 }
if (-not (Test-Path $Target)) { Write-Host "[错误] 目标目录不存在：$Target" -ForegroundColor Red; exit 1 }

# 受管技能 = 源目录下每个含 SKILL.md 的子目录；summd/summdcrt 这类手工技能不在源里，天然保留
$managed = Get-ChildItem $Source -Directory | Where-Object { Test-Path (Join-Path $_.FullName "SKILL.md") }

if (-not $managed) { Write-Host "[提示] 源目录没有任何技能（先跑 npx skills add -g）"; exit 0 }

Write-Host "源  ：$Source"
Write-Host "目标：$Target"
Write-Host ""

$copied = 0
$skipped = 0
foreach ($s in $managed) {
    $dest = Join-Path $Target $s.Name
    $srcSkill = Join-Path $s.FullName "SKILL.md"
    $dstSkill = Join-Path $dest "SKILL.md"

    $same = (Test-Path $dstSkill) -and
            ((Get-Item $srcSkill).LastWriteTimeUtc -le (Get-Item $dstSkill).LastWriteTimeUtc)

    if ($same) { $skipped++; continue }

    if ($Check) {
        Write-Host "  [待同步] $($s.Name)" -ForegroundColor Yellow
        continue
    }

    # robocopy /MIR：镜像，删除目标侧已不存在的文件（技能删了文件也能同步干净）
    $null = robocopy $s.FullName $dest /MIR /NFL /NDL /NJH /NJS /NP /R:1 /W:1
    if ($LASTEXITCODE -ge 8) { Write-Host "  [失败] $($s.Name)（robocopy 退出码 $LASTEXITCODE）" -ForegroundColor Red }
    else { Write-Host "  [已同步] $($s.Name)"; $copied++ }
}

if ($Prune -and -not $Check) {
    $names = $managed.Name
    Get-ChildItem $Target -Directory | Where-Object { $names -notcontains $_.Name } | ForEach-Object {
        $hasSkill = Test-Path (Join-Path $_.FullName "SKILL.md")
        if ($hasSkill) { Write-Host "  [清理] $($_.Name)（源侧已移除）" -ForegroundColor DarkYellow; Remove-Item $_.FullName -Recurse -Force }
        else { Write-Host "  [保留] $($_.Name)（手工技能，无 SKILL.md）" }
    }
}

Write-Host ""
if ($Check) { Write-Host "检查完成（未改动任何文件）" } else { Write-Host "同步完成：写入 $copied 个，跳过 $skipped 个（源 $($managed.Count) 个受管技能）" }
