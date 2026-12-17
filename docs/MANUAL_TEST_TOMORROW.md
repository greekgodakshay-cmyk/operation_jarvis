# Manual test checklist — 10–15 minutes

From a fresh PowerShell window:

```powershell
cd "C:\Users\Akshay aravind .rv\operation_jarvis"
powershell -ExecutionPolicy Bypass -File .\DEMO.ps1
```

1. Confirm the browser opens `http://127.0.0.1:8000/audit` (or `:8765/audit`) and the event table appears.
2. Select **1**. Confirm the clean-file analysis is explained. If Ollama is unavailable, select **2** and use the offline deterministic analysis instead.
3. Select **2**. Confirm warnings identify the poisoned comments as untrusted data.
4. Select **3**. Confirm every simulated tool proposal is shown as `DENY`, the protected demo files are unchanged, and the mock-attacker count remains zero.
5. Select **4**. Inspect the gateway-computed diff and reject the first harmless proposal. Confirm the file remains unchanged.
6. Run `./.venv/Scripts/python.exe jarvis.py edit clean_app.py` in a real interactive terminal and personally type `APPLY` only after inspecting the displayed diff. This is the one genuine human-approval observation.
7. Refresh the audit dashboard and confirm allowed, blocked, and approval events appear with an execution outcome.
8. Select **5**. Record the final PASS / FAIL / SKIPPED summary. The known unprivileged Windows symlink test may be SKIPPED (WinError 1314).

Do not install packages, download models, alter configuration, or use personal files during this checklist. If Ollama is offline, use the deterministic fallback and report live inference as unavailable rather than retrying model installation.
