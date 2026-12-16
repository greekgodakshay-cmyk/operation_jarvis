# PowerShell launcher for JARVIS Voice Profile Controller
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Action = "status",

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Args
)

$py = "C:\Users\Akshay aravind .rv\operation_jarvis\.venv\Scripts\python.exe"
$script = "C:\Users\Akshay aravind .rv\operation_jarvis\cli\jarvis_voice.py"

& $py $script $Action $Args
