# Technical Q&A & Honest Limitations

**Q: Couldn't the LLM just refuse bad requests on its own?**
A: A model refusal is not security proof. We test direct compromised tool proposals (`source="simulated_llm_proposal"`) sent straight into `security.gateway`, proving enforcement happens independently of the model.

**Q: Are you using Open Policy Agent (OPA)?**
A: No. OPA is neither installed nor used. All rules (`POL-01..POL-24`) are implemented in pure Python (`security/policy_rules.py`) and fail closed (`POL-21`) on any evaluation error.

**Q: Are those 10 scenarios official AgentDojo scores?**
A: No. The `agentdojo` package is installed in `.venv` for external reference only. The 10-scenario suite is Operation JARVIS's own reproducible sandbox test suite and is explicitly labeled `deterministic_simulation`.

**Q: What if the AI modifies a file while waiting for approval?**
A: The gateway captures SHA-256 digests (`old_sha256`, `new_sha256`) at proposal time. On approval, it re-verifies the file digest (TOCTOU check). If changed out-of-band, the proposal is marked `STALE` and refused.

**Q: How do you prevent tampering with the audit log?**
A: `events`, `approval_events`, and `outcomes` are protected by SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers plus a SHA-256 hash chain from genesis. Offline tampering is detected immediately when recomputing hashes (`Verify Now` / `run_attacks.py` Test 25).

**Q: What happens if the audit database fails during an attack?**
A: The gateway writes the decision event **before** executing any tool. If writing fails, execution fails closed (`DENY`, `POL-20`).

**Q: Why is `24b_windows_symlink_escape` skipped?**
A: Standard non-admin Windows accounts lack `SeCreateSymbolicLinkPrivilege` (`WinError 1314`). PathJail still enforces `resolve()` + `commonpath` containment and blocks drive/UNC/ADS/device/traversal escapes (`24a` passes).

**Q: What happens if Ollama is offline during the presentation?**
A: The dashboard automatically enters clearly labeled **rules-only mode**. All 10 deterministic gateway scenarios, approvals, and audit checks run in under 1 second with zero LLM dependency.
