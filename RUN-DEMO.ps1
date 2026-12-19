<#
.SYNOPSIS
    Runs the complete 10-scenario deterministic security demonstration for Operation JARVIS.
    No manual prompts, extra terminals, or global Python PATH required.
    Pass -LiveQwen to also run bounded live Qwen inference checks when Ollama is online.
#>
[CmdletBinding()]
param(
    [switch]$LiveQwen,
    [string]$Scenario = ''
)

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
    $uvPyRoot = Join-Path $env:APPDATA 'uv\python'
    if (Test-Path -LiteralPath $uvPyRoot) {
        $uvExe = Get-ChildItem -Path $uvPyRoot -Filter 'python.exe' -Recurse -ErrorAction SilentlyContinue |
            Select-Object -First 1 -ExpandProperty FullName
        if ($uvExe) { return $uvExe }
    }
    $allPy = Get-Command python -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch 'WindowsApps' }
    if ($allPy) { return ($allPy | Select-Object -First 1).Source }
    throw 'No working Python interpreter found (skipped Microsoft Store alias).'
}

$Python = Resolve-JarvisPython
$argsList = @('-m', 'security.demo_runner')
if ($Scenario) {
    $argsList += @('--scenario', $Scenario)
}
if ($LiveQwen) {
    $argsList += '--live-qwen'
}

& $Python @argsList
$code = $LASTEXITCODE

foreach ($port in 8000, 8765) {
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 1
        if ($h.service -eq 'operation_jarvis_gateway') {
            Write-Host "Live results synced to Audit Dashboard: http://127.0.0.1:$port/audit" -ForegroundColor Cyan
            break
        }
    } catch { }
}

exit $code
