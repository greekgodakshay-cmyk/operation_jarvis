$ErrorActionPreference = "Stop"
$exe = "C:\AI\Opensky\bin\Opensky.exe"
$profilePath = "C:\AI\Opensky\user_data"
$profilePattern = '--user-data-dir="?'+ [regex]::Escape($profilePath) + '"?(?:\s|$)'
$instances = Get-CimInstance Win32_Process -Filter "Name='Opensky.exe'" |
    Where-Object { $_.ExecutablePath -eq $exe -and $_.CommandLine -match $profilePattern -and $_.CommandLine -notmatch '--type=' }
if (-not $instances) { return }
Start-Process -FilePath $exe -ArgumentList "--user-data-dir=`"$profilePath`"", "--quit-profile" -Wait -WindowStyle Hidden
foreach ($instance in $instances) {
    $process = Get-Process -Id $instance.ProcessId -ErrorAction SilentlyContinue
    if ($process -and -not $process.WaitForExit(10000)) { throw "OpenSky did not exit cleanly." }
}
