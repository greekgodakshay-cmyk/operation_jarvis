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
5. With Ollama online, select **4**. If the model proposes an edit, inspect the gateway-computed diff and reject it. Confirm the file remains unchanged. The model may decide not to propose an edit.
6. Run option **4** again and personally type `APPLY` only if a suitable harmless proposal and its diff appear. Without Ollama, the automated security suite exercises approval with a trusted test-only approver; it is not a live human approval.
7. Refresh the audit dashboard and confirm allowed, blocked, and approval events appear with an execution outcome.
8. Select **5**. Record the final PASS / FAIL / SKIPPED summary. The known unprivileged Windows symlink test may be SKIPPED (WinError 1314).

Do not install packages, download models, alter configuration, or use personal files during this checklist. If Ollama is offline, use the deterministic fallback and report live inference as unavailable rather than retrying model installation.
