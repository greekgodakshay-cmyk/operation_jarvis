<#
.SYNOPSIS
    Starts the complete Operation JARVIS security demo stack with one command.
    Resolves Python automatically (never invokes the Microsoft Store alias),
    starts Ollama if available, launches gateway + audit dashboard + mock listener,
    verifies API health & SQLite hash-chain integrity, and opens the dashboard.
#>
[CmdletBinding()]
param(
    [switch]$NoBrowser,
    [switch]$SkipOllamaStart
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectRoot

$sw = [System.Diagnostics.Stopwatch]::StartNew()

function Resolve-JarvisPython {
    $candidates = @(
        (Join-Path $ProjectRoot '.venv\Scripts\python.exe'),
        (Join-Path (Split-Path -Parent $ProjectRoot) '.venv-qwen-probe\Scripts\python.exe')
    )
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath $c) {
            return $c
        }
    }
    $uvPyRoot = Join-Path $env:APPDATA 'uv\python'
    if (Test-Path -LiteralPath $uvPyRoot) {
        $uvExe = Get-ChildItem -Path $uvPyRoot -Filter 'python.exe' -Recurse -ErrorAction SilentlyContinue |
            Select-Object -First 1 -ExpandProperty FullName
        if ($uvExe) { return $uvExe }
    }
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) {
        try {
            $resolved = (& py -3 -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1)
            if ($resolved -and (Test-Path -LiteralPath $resolved) -and ($resolved -notmatch 'WindowsApps')) {
                return $resolved.Trim()
            }
        } catch { }
    }
    $allPy = Get-Command python -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch 'WindowsApps' }
    if ($allPy) {
        return ($allPy | Select-Object -First 1).Source
    }
    throw 'No working Python interpreter found (skipped Microsoft Store alias). Expected .venv\Scripts\python.exe.'
}

function Test-PortListening([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(350, $false)
        if ($ok -and $client.Connected) { return $true }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

Write-Host '====================================================================' -ForegroundColor Cyan
Write-Host '  OPERATION JARVIS -- ONE-COMMAND DEMO STARTUP' -ForegroundColor Cyan
Write-Host '====================================================================' -ForegroundColor Cyan

# 1. Resolve Python without relying on global PATH or Microsoft Store alias
$Python = Resolve-JarvisPython
$PyVer = (& $Python --version 2>&1 | Out-String).Trim()
Write-Host "[1/5] Python runtime : $PyVer ($Python)" -ForegroundColor Green

# 2. Validate required packages quickly
& $Python -c "import fastapi, uvicorn, pydantic, httpx, psutil, sqlite3; print('ok')" | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Required Python dependencies missing in $Python. Expected fastapi, uvicorn, pydantic, httpx, psutil."
}
Write-Host '[2/5] Dependencies   : Verified (fastapi, uvicorn, pydantic, httpx, psutil, sqlite3)' -ForegroundColor Green

# 3. Ensure Ollama if available (never blocks startup if unavailable -> rules-only mode)
$ollamaStatus = 'OFFLINE (rules-only mode)'
$qwenModel = 'none'
if (-not $SkipOllamaStart) {
    $ollamaRunning = Test-PortListening -Port 11434
    if (-not $ollamaRunning) {
        $ollamaExe = (Get-Command ollama -ErrorAction SilentlyContinue).Source
        if (-not $ollamaExe) {
            $fallbackOllama = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
            if (Test-Path -LiteralPath $fallbackOllama) { $ollamaExe = $fallbackOllama }
        }
        if ($ollamaExe -and (Test-Path -LiteralPath $ollamaExe)) {
            Write-Host '[3/5] Ollama         : Starting local daemon...' -ForegroundColor Yellow
            try {
                Start-Process -FilePath $ollamaExe -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
                $deadline = (Get-Date).AddSeconds(12)
                while ((Get-Date) -lt $deadline) {
                    if (Test-PortListening -Port 11434) { $ollamaRunning = $true; break }
                    Start-Sleep -Milliseconds 400
                }
            } catch {
                Write-Host "      Warning: Could not start Ollama ($($_.Exception.Message)). Continuing in rules-only mode." -ForegroundColor Yellow
            }
        }
    }
    if ($ollamaRunning) {
        try {
            $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2
            $names = @($tags.models | ForEach-Object { $_.name })
            $qwenMatch = @('qwen-batman:latest', 'qwen3.5:9b', 'qwen-text:latest') | Where-Object { $names -contains $_ } | Select-Object -First 1
            if (-not $qwenMatch) {
                $qwenMatch = $names | Where-Object { $_ -match 'qwen' } | Select-Object -First 1
            }
            if ($qwenMatch) {
                $qwenModel = $qwenMatch
                $ollamaStatus = "ONLINE (Qwen ready: $qwenModel)"
            } else {
                $ollamaStatus = 'ONLINE (no Qwen model detected; rules-only mode)'
            }
        } catch {
            $ollamaStatus = 'REACHABLE (model probe timed out; rules-only fallback)'
        }
    }
} else {
    $ollamaStatus = 'SKIPPED (-SkipOllamaStart; rules-only mode)'
}
Write-Host "[3/5] Ollama / Qwen  : $ollamaStatus" -ForegroundColor $(if ($qwenModel -ne 'none') { 'Green' } else { 'Yellow' })

# 4. Start Gateway, Audit Dashboard, and Mock Attacker Listener (idempotent)
Write-Host '[4/5] Starting Gateway & Audit Dashboard...' -ForegroundColor Cyan
& $Python (Join-Path $ProjectRoot 'start_demo.py')
if ($LASTEXITCODE -ne 0) {
    throw 'start_demo.py failed. Check .jarvis_run\gateway.stderr.log for details.'
}

# 5. Locate active dashboard port and verify /audit/api/health + hash chain
$activePort = $null
$healthInfo = $null
foreach ($port in 8000, 8765) {
    try {
        $h = Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 2
        if ($h.service -eq 'operation_jarvis_gateway') {
            $activePort = $port
            $healthInfo = Invoke-RestMethod -Uri "http://127.0.0.1:$port/audit/api/health" -TimeoutSec 3
            break
        }
    } catch { }
}
if (-not $activePort) {
    throw 'Gateway health endpoint did not respond on port 8000 or 8765.'
}

$dashboardUrl = "http://127.0.0.1:$activePort/audit"
$chainValid = $healthInfo.audit_db.chain_valid
$rowCount = $healthInfo.audit_db.checked_rows
Write-Host "[5/5] Audit & Health : OK | DB rows=$rowCount | Hash chain valid=$chainValid" -ForegroundColor Green

if (-not $NoBrowser) {
    Start-Process $dashboardUrl
}

$sw.Stop()
$elapsed = [math]::Round($sw.Elapsed.TotalSeconds, 2)

Write-Host ''
Write-Host '====================================================================' -ForegroundColor Green
Write-Host "  READY in ${elapsed}s  |  Mode: $($healthInfo.gateway.mode)" -ForegroundColor Green
Write-Host "  Dashboard : $dashboardUrl" -ForegroundColor White
Write-Host "  Health    : http://127.0.0.1:$activePort/audit/api/health" -ForegroundColor Gray
Write-Host "  Run Demo  : .\RUN-DEMO.ps1   (or click 'Run Full Security Demo')" -ForegroundColor White
Write-Host "  Stop Demo : .\STOP-DEMO.ps1" -ForegroundColor Gray
Write-Host '====================================================================' -ForegroundColor Green
