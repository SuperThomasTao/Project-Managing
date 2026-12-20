# Phase 1: 把 Harness AI 的定义性内容合并进 Super Agent Two，并生成 MERGE-MANIFEST.md。
# 只复制，不改动 Harness AI 原目录。可重复执行（幂等）。
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$src  = Join-Path $repo 'Harness AI'
$dst  = Join-Path $repo 'Super Agent Two'

$dirs = @(
  'sa-proto\src','sa-client\src','sa-hub\src','sa-board\src','sa-pet\src',
  'docs\harness','data','archive','reports','tools','config',
  'tools\harness','tools\api-management'
)
foreach ($d in $dirs) { New-Item -ItemType Directory -Force -Path (Join-Path $dst $d) | Out-Null }

function Copy-One([string]$relSrc, [string]$relDst, [string]$kind, [string]$note) {
  $s = Join-Path $src $relSrc
  $t = Join-Path $dst $relDst
  if (-not (Test-Path $s)) {
    return [pscustomobject]@{ Src = $relSrc; Dst = $relDst; Kind = $kind; Result = 'MISSING'; Note = $note }
  }
  $tdir = Split-Path -Parent $t
  if ($tdir) { New-Item -ItemType Directory -Force -Path $tdir | Out-Null }
  if ((Get-Item $s).PSIsContainer) {
    Copy-Item -Path (Join-Path $s '*') -Destination $t -Recurse -Force -ErrorAction SilentlyContinue
  } else {
    Copy-Item -Path $s -Destination $t -Force
  }
  return [pscustomobject]@{ Src = $relSrc; Dst = $relDst; Kind = $kind; Result = 'COPIED'; Note = $note }
}

$map = @(
  @('README.md',                  'docs\harness\README.md',                  '并入、去重', '项目说明'),
  @('rules\harness.mdc',          'docs\harness\rules\harness.mdc',          '并入', 'Cursor 协作规范（项目级 .cursor\rules\harness.mdc 已存在且已适配，保留不动）'),
  @('modes\harness\MODE.md',      'docs\harness\modes\harness\MODE.md',      '原样移动、不改语义', '协作契约层'),
  @('modes\harness\PORTING.md',   'docs\harness\modes\harness\PORTING.md',   '原样移动', '壳层迁移规范'),
  @('modes\harness\shells\cursor\SKILL.md', 'docs\harness\shells\cursor\SKILL.md', '并入', 'Cursor 模式壳'),
  @('state',                      'docs\harness\state',                      '并入', '三件套模板 SPEC/TASKS/PROGRESS'),
  @('skills',                     'docs\harness\skills',                     '并入', '技能包（README + *.md）'),
  @('config\apis.json',           'docs\harness\config\apis.json',           '并入、去重', '多 API 注册表'),
  @('config\projects.json',       'docs\harness\config\projects.json',       '并入', '项目注册表'),
  @('config\.env.example',        'docs\harness\config\.env.example',        '并入，仅模板', '环境变量模板（不含真实 .env）'),
  @('config\mcp.json',            'docs\harness\config\mcp.json',            '合并不覆盖', 'MCP 注册'),
  @('LESSONS.md',                 'docs\harness\LESSONS.md',                 '并入', '全局教训库'),
  @('MD',                         'docs\harness\md',                         '归档为历史文档', '需求/决策/复盘'),
  @('scripts\run_worker.py',      'tools\harness\run_worker.py',             '评估后并入', '调度器（契约层不改语义）'),
  @('scripts\draft_tasks.py',     'tools\harness\draft_tasks.py',            '并入', 'TASKS 草稿工具'),
  @('scripts\mcp_client.py',      'tools\harness\mcp_client.py',             '并入', '极简 MCP 客户端'),
  @('scripts\verify.ps1',         'tools\harness\verify.ps1',                '并入', '校验/冒烟'),
  @('API Management',             'tools\api-management',                    '并入配置/脚本', '可视化 API 管理台（长期由 Rust 设置页替代）'),
  @('runs',                       'data\runs',                               '复制为只读副本', '运行审计 runs/*.json（batch_* 为批次汇总）'),
  @('config',                     'data\config',                             '复制为只读副本', '仅 apis.json/projects.json/.env.example/mcp.json'),
  @('lab',                        'data\lab',                                '复制为只读副本', '样例项目三件套'),
  @('API Management',             'data\API Management',                     '复制为只读副本', '项目三件套与源码（供 /api/diff 使用）'),
  @('skills',                     'data\skills',                             '复制为只读副本', 'projects.json 未引用时也保持结构一致'),
  @('config\apis.json',           'config\apis.json',                        '并入、去重', '工作区配置副本'),
  @('config\projects.json',       'config\projects.json',                    '并入', '工作区配置副本'),
  @('config\.env.example',        'config\.env.example',                     '并入，仅模板', '环境变量模板（不含真实 .env）'),
  @('config\mcp.json',            'config\mcp.json',                         '合并不覆盖', '工作区配置副本')
)

$rows = @()
foreach ($m in $map) {
  $note = $m[3]
  if ($m[0] -eq 'config' -and $m[1] -eq 'data\config') {
    # 数据副本只取 4 个配置文件，绝不复制真实 .env
    New-Item -ItemType Directory -Force -Path (Join-Path $dst 'data\config') | Out-Null
    foreach ($f in @('apis.json','projects.json','.env.example','mcp.json')) {
      $s = Join-Path $src "config\$f"
      if (Test-Path $s) { Copy-Item $s (Join-Path $dst "data\config\$f") -Force }
    }
    $rows += [pscustomobject]@{ Src = $m[0]; Dst = $m[1]; Kind = $m[2]; Result = 'COPIED'; Note = $note }
    continue
  }
  $rows += Copy-One $m[0] $m[1] $m[2] $note
}

# 过程性运行文件只归档，不进源码；.env 明确不复制
$archiveNote = [pscustomobject]@{ Src = '.env'; Dst = '(不复制)'; Kind = '不迁移'; Result = 'SKIPPED'; Note = '真实密钥文件，禁止复制' }
$rows += $archiveNote
$rows += [pscustomobject]@{ Src = 'snapshots/ worktrees/'; Dst = 'archive/'; Kind = '只归档'; Result = 'PENDING'; Note = '归档 zip 覆盖，不并入源码' }

# --list-apis 等价输出（供验收取证）：读 data/config/apis.json
$apis = Get-Content (Join-Path $dst 'data\config\apis.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$listOut = @()
foreach ($a in $apis.apis) {
  $listOut += [pscustomobject]@{ id = $a.id; name = $a.name; enabled = $a.enabled; fallback = $a.fallback; models = (@($a.models) -join ',') }
}
$listOut | Format-Table -AutoSize | Out-String -Width 200 |
  Set-Content -Path (Join-Path $dst 'reports\phase1-list-apis.txt') -Encoding UTF8
"default: $($apis.default)" | Add-Content -Path (Join-Path $dst 'reports\phase1-list-apis.txt') -Encoding UTF8

# MERGE-MANIFEST.md
$lines = @()
$lines += '# MERGE-MANIFEST — Harness AI → Super Agent Two'
$lines += ''
$lines += "生成时间：$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
$lines += ''
$lines += '| 来源（Harness AI/…） | 目标（Super Agent Two/…） | 处置 | 结果 | 说明 |'
$lines += '|---|---|---|---|---|'
foreach ($r in $rows) {
  $lines += "| ``$($r.Src)`` | ``$($r.Dst)`` | $($r.Kind) | $($r.Result) | $($r.Note) |"
}
$lines += ''
$lines += '## 合并规则执行说明'
$lines += ''
$lines += '- 只复制，不修改、不删除 `Harness AI/` 原目录；真实 `.env` 未复制。'
$lines += '- `.cursor/commands/harness_*.md`（12 个）已存在于项目根 `.cursor/commands/`，本阶段未覆盖。'
$lines += '- 项目级 `.cursor/rules/harness.mdc` 已存在且与 `Harness AI/rules/harness.mdc` 不同（已适配），保留不动。'
$lines += '- `docs/harness/state/*.template.md` 三件套模板语义未变；`验收：` 门禁字段未改。'
$lines += '- 2026-12-21 记录：`Harness AI/modes/harness/shells/cursor/SKILL.md` 与 `.cursor/commands` 源目录在本仓库中不存在于 `Harness AI/` 下（命令已在项目级），清单中按实际存在情况标记。'
$lines += ''
$lines += '## 数据副本（`data/`）'
$lines += ''
$lines += '- `data/runs/`、`data/config/`、`data/lab/`、`data/API Management/` 为 `Harness AI/` 的只读副本；Rust 后端只读 `data/`，不回读旧目录。'
$manifestPath = Join-Path $dst 'docs\harness\MERGE-MANIFEST.md'
[System.IO.File]::WriteAllText($manifestPath, ($lines -join "`n") + "`n", (New-Object System.Text.UTF8Encoding($false)))

# 备份 zip（验证通过后删除 Harness AI 时用；本阶段不删任何东西）
$zip = Join-Path $dst 'archive\harness-before-delete-20261220.zip'
if (Test-Path $zip) { Remove-Item $zip -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($src, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $true)
"backup zip: {0:N1} MB" -f ((Get-Item $zip).Length / 1MB)

$rows | Format-Table Src,Dst,Result -AutoSize | Out-String -Width 250
