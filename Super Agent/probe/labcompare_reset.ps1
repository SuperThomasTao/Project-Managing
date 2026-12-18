param([switch]$Reset)
$proj = Join-Path $PSScriptRoot "labcompare"
$c = Join-Path $proj "docs\harness\TASKS.md"
if ($Reset) {
    $t = [System.IO.File]::ReadAllText($c, [System.Text.Encoding]::UTF8)
    $t = $t -replace '- \[x\]', '- [ ]'
    [System.IO.File]::WriteAllText($c, $t, (New-Object System.Text.UTF8Encoding($false)))
    $ans = Join-Path $proj "out\answer.md"
    if (Test-Path $ans) { Remove-Item $ans -Force }
    "reset ok"
} else {
    "noop"
}
