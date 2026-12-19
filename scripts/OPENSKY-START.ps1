# ==============================================================================
# OPERATION JARVIS x OPENSKY — Coordinated Local-First Launch Script
# ==============================================================================
# Starts (detached, loopback-only, unprivileged):
#   1. JARVIS Workstation (Ollama 11434 + FastAPI 127.0.0.1:8000) if offline
#   2. JARVIS Faster-Whisper Local Adapter (127.0.0.1:8178, CPU INT8, 0 VRAM)
#   3. OpenSky Desktop Engine (isolated user_data, bound to JARVIS CustomGateway)
# ==============================================================================

$ErrorActionPreference = "Stop"

$jarvisRoot = "C:\Users\Akshay aravind .rv\operation_jarvis"
$jarvisStart = Join-Path $jarvisRoot "JARVIS-START.ps1"
$jarvisPython = Join-Path $jarvisRoot ".venv\Scripts\python.exe"
$voicePython = "C:\Users\Akshay aravind .rv\LOCAL_AI_MEMORY\.venv_voice\Scripts\python.exe"
$whisperScript = Join-Path $jarvisRoot "scripts\whisper_server.py"
$openskyExe = "C:\AI\Opensky\bin\Opensky.exe"
$openskyData = "C:\AI\Opensky\user_data"
$tokenFile = Join-Path $jarvisRoot "data\opensky_bridge.token"

$launchMutex = [Threading.Mutex]::new($false, "Local\OperationJarvisOpenSkyStart")
try {
    try { $locked = $launchMutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) { throw "OpenSky launch already in progress." }
Write-Host "======================================================" -ForegroundColor Cyan
Write-Host "     OPERATION JARVIS x OPENSKY — LOCAL WORKSTATION   " -ForegroundColor Cyan
Write-Host "======================================================" -ForegroundColor Cyan

# 1. Ensure JARVIS FastAPI (8000) and Ollama (11434) are online
$ports = @(8000, 11434)
$active = @(Get-NetTCPConnection -LocalPort $ports -State Listen -ErrorAction SilentlyContinue)
if ($active | Where-Object { $_.LocalAddress -notin @("127.0.0.1", "::1") }) {
    throw "JARVIS and Ollama must listen on loopback."
}
if (@($active.LocalPort | Select-Object -Unique).Count -lt $ports.Count) {
    & $jarvisStart -NonInteractive -SkipTailscale
}
$health = Invoke-RestMethod "http://127.0.0.1:8000/health" -TimeoutSec 3
if ($health.service -ne "operation_jarvis_gateway") { throw "Unexpected service on port 8000." }
$tags = Invoke-RestMethod "http://127.0.0.1:11434/api/tags" -TimeoutSec 5
if ($tags.models.name -notcontains "qwen-text:latest") { throw "Local qwen-text:latest model missing." }

# 2. Ensure JARVIS Faster-Whisper Adapter (127.0.0.1:8178) is online
$whisperListening = Get-NetTCPConnection -LocalPort 8178 -State Listen -ErrorAction SilentlyContinue
if (-not $whisperListening) {
    Write-Host "[2/4] Starting local Faster-Whisper adapter (127.0.0.1:8178)..." -ForegroundColor Yellow
    if (-not (Test-Path $voicePython)) { throw "Voice Python runtime missing: $voicePython" }
    $startupWhisper = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 }
    $wCmd = "`"$voicePython`" `"$whisperScript`""
    $wRes = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = $wCmd
        CurrentDirectory = $jarvisRoot
        ProcessStartupInformation = $startupWhisper
    }
    if ($wRes.ReturnValue -ne 0) { throw "Failed to start Faster-Whisper adapter (code $($wRes.ReturnValue))." }
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $h = Invoke-RestMethod -Uri "http://127.0.0.1:8178/health" -TimeoutSec 2 -ErrorAction Stop
            if ($h.status -eq "ok" -and $h.engine -eq "faster-whisper") { $ready = $true; break }
        } catch {}
    }
    if (-not $ready) { throw "Faster-Whisper adapter did not become healthy on 127.0.0.1:8178." }
    Write-Host "      [OK] Faster-Whisper local STT ready (CPU INT8, 0 MiB VRAM)." -ForegroundColor Green
} else {
    $whisper = Invoke-RestMethod "http://127.0.0.1:8178/health" -TimeoutSec 3
    if ($whisper.engine -ne "faster-whisper") { throw "Unexpected service on port 8178." }
    Write-Host "[2/4] Faster-Whisper local adapter already online (127.0.0.1:8178)." -ForegroundColor Green
}

# 3. Ensure Bridge Token exists (never echoed to console)
Write-Host "[3/4] Initializing authenticated loopback bridge token..." -NoNewline
if (-not (Test-Path $tokenFile)) {
    & $jarvisPython -c "import sys; sys.path.insert(0, r'$jarvisRoot'); from core.opensky_bridge import get_or_create_bridge_token; get_or_create_bridge_token()"
}
$bridgeToken = (Get-Content -LiteralPath $tokenFile -Raw).Trim()
if ($bridgeToken.Length -lt 32) { throw "Invalid bridge token." }
Write-Host " OK." -ForegroundColor Green

# 4. Launch OpenSky in isolated user_data bound strictly to JARVIS CustomGateway
Write-Host "[4/4] Launching OpenSky Desktop Engine (isolated profile)..." -ForegroundColor Cyan
if (-not (Test-Path $openskyExe)) { throw "OpenSky binary not found at $openskyExe" }
New-Item -ItemType Directory -Path $openskyData -Force | Out-Null

# Electron owns preferences and enforces the managed provider at runtime.
$profilePattern = '--user-data-dir="?'+ [regex]::Escape($openskyData) + '"?(?:\s|$)'
$existingOpensky = Get-CimInstance Win32_Process -Filter "Name='Opensky.exe'" |
    Where-Object { $_.ExecutablePath -eq $openskyExe -and $_.CommandLine -match $profilePattern -and $_.CommandLine -notmatch '--type=' }
if (-not $existingOpensky) {
    $envTable = @{}
    foreach ($entry in [Environment]::GetEnvironmentVariables().GetEnumerator()) {
        $envTable[$entry.Key] = $entry.Value
    }
    $envTable["OPENSKY_CUSTOM_BASE_URL"] = "http://127.0.0.1:8000/api/v1/opensky/v1"
    $envTable["OPENSKY_CUSTOM_API_KEY"] = $bridgeToken
    $envList = [string[]]@($envTable.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" })

    $startupOpensky = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{
        EnvironmentVariables = $envList
    }
    $osCmd = "`"$openskyExe`" --user-data-dir=`"$openskyData`""
    $osRes = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = $osCmd
        CurrentDirectory = (Split-Path $openskyExe)
        ProcessStartupInformation = $startupOpensky
    }
    if ($osRes.ReturnValue -ne 0) { throw "Failed to launch OpenSky (code $($osRes.ReturnValue))." }
    Start-Sleep -Seconds 2
    if (-not (Get-Process -Id $osRes.ProcessId -ErrorAction SilentlyContinue)) { throw "OpenSky exited during launch." }
} else {
    Write-Host "      OpenSky already running." -ForegroundColor Green
}

Write-Host "[OK] OpenSky launched (Ask-for-every-action enabled, Local-First)." -ForegroundColor Green

} finally {
    if ($locked) { $launchMutex.ReleaseMutex() }
    $launchMutex.Dispose()
}
