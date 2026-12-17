# Backup & Rollback Instructions

**Backup Timestamp:** 20261217_195000
**Backup Location:** `C:\Users\Akshay aravind .rv\operation_jarvis\.jarvis_backup\20261217_195000`

## Backed-up Files
- `api/app.py` (31396 bytes)
- `security/path_jail.py` (2576 bytes)
- `security/policy_engine.py` (7818 bytes)
- `security/injection_guard.py` (2294 bytes)
- `registry/capability_registry.py` (84902 bytes)
- `core/code_engine.py` (12312 bytes)
- `core/llm_client.py` (20021 bytes)
- `cli/jarvis_cli.py` (23577 bytes)
- `storage/task_db.py` (13413 bytes)

## Exact Restore Procedure (PowerShell)
```powershell
$root = "C:\Users\Akshay aravind .rv\operation_jarvis"
$bak = "C:\Users\Akshay aravind .rv\operation_jarvis\.jarvis_backup\20261217_195000"
$files = @("api/app.py", "security/path_jail.py", "security/policy_engine.py", "security/injection_guard.py", "registry/capability_registry.py", "core/code_engine.py", "core/llm_client.py", "cli/jarvis_cli.py", "storage/task_db.py")
foreach ($f in $files) {
    Copy-Item -Path (Join-Path $bak $f) -Destination (Join-Path $root $f) -Force
}
```
