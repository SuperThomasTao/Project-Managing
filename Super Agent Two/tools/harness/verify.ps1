param([string]$ProjectRoot = ".")

$ErrorActionPreference = "Continue"
$fail = 0

Write-Host "[verify] 检查 Harness 状态文件..."
foreach ($f in "docs/harness/SPEC.md", "docs/harness/TASKS.md", "docs/harness/PROGRESS.md") {
    $p = Join-Path $ProjectRoot $f
    if (!(Test-Path $p)) {
        Write-Warning "[verify] 缺失 $f"
        $fail = 1
    }
}

Write-Host "[verify] Python 语法检查..."
Get-ChildItem $ProjectRoot -Recurse -Include *.py |
    Where-Object { $_.FullName -notlike "*node_modules*" } |
    ForEach-Object {
        $result = python -m py_compile $_.FullName 2>&1
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "[verify] 语法错误 $($_.FullName): $result"
            $fail = 1
        }
    }

if ($fail) {
    Write-Host "[verify] FAIL"
    exit 1
}

Write-Host "[verify] PASS"
exit 0