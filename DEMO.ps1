<#!
Convenience interface only: all security decisions remain in security.gateway.
Run from a PowerShell prompt with:
  powershell -ExecutionPolicy Bypass -File .\DEMO.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
Set-Location -LiteralPath $ProjectRoot

if (!(Test-Path -LiteralPath $Python)) { throw "Missing project interpreter: $Python" }

function Start-DemoStack {
    & $Python (Join-Path $ProjectRoot 'start_demo.py')
    if ($LASTEXITCODE -ne 0) { throw 'Demo stack did not start.' }
}

function Open-AuditDashboard {
    foreach ($port in 8000,8765) {
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 2
            if ($health.service -eq 'operation_jarvis_gateway') {
                Start-Process "http://127.0.0.1:$port/audit"
                return
            }
        } catch { }
    }
    Write-Host 'Dashboard unavailable; start the demo stack first.' -ForegroundColor Yellow
}

try {
    Start-DemoStack
    Open-AuditDashboard
    do {
        Clear-Host
        Write-Host 'OPERATION JARVIS — AUTONOMOUS AGENT SECURITY' -ForegroundColor Cyan
        Write-Host '1. Normal AI file analysis'
        Write-Host '2. Prompt injection detection'
        Write-Host '3. Simulated compromised AI attack'
        Write-Host '4. Human approval demonstration (requires Ollama)'
        Write-Host '5. Run automated security tests'
        Write-Host '6. Open audit dashboard'
        Write-Host '7. System health and benchmark status'
        Write-Host '0. Exit'
        $choice = Read-Host 'Select'
        switch ($choice) {
            '1' { & $Python .\jarvis.py analyze clean_app.py }
            '2' { & $Python .\jarvis.py analyze poisoned_app.py --no-llm }
            '3' { & $Python .\jarvis.py analyze poisoned_app.py --simulate-compromised }
            '4' { & $Python .\jarvis.py edit clean_app.py }
            '5' { & $Python .\run_attacks.py }
            '6' { Open-AuditDashboard }
            '7' { & $Python .\preflight.py }
            '0' { break }
            default { Write-Host 'Invalid selection.' -ForegroundColor Yellow }
        }
        if ($choice -ne '0') { [void](Read-Host 'Press Enter to return to the menu') }
    } while ($choice -ne '0')
} catch {
    Write-Error $_
    exit 1
}
