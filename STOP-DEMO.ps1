<#
.SYNOPSIS
    Gracefully stops only Operation JARVIS demo-owned processes.
    Preserves audit databases, personal memory, reports, and unrelated applications.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectRoot

function Resolve-JarvisPython {
    $candidates = @(
        (Join-Path $ProjectRoot '.venv\Scripts\python.exe'),
        (Join-Path (Split-Path -Parent $ProjectRoot) '.venv-qwen-probe\Scripts\python.exe')
    )
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath $c) { return $c }
    }
    $allPy = Get-Command python -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch 'WindowsApps' }
    if ($allPy) { return ($allPy | Select-Object -First 1).Source }
    throw 'No working Python interpreter found.'
}

$Python = Resolve-JarvisPython
Write-Host 'Stopping Operation JARVIS demo-owned processes...' -ForegroundColor Yellow
& $Python (Join-Path $ProjectRoot 'stop_demo.py')
$code = $LASTEXITCODE

if ($code -eq 0) {
    Write-Host 'Done. Audit database, personal memory, and reports preserved.' -ForegroundColor Green
} else {
    Write-Host "Completed with warnings (exit $code). Check .jarvis_run\ for details." -ForegroundColor Yellow
}
exit $code
