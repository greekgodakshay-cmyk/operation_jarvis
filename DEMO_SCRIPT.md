# Three-Minute Presentation Script

**[0:00 – 0:30] The Problem & Architecture**
> "Autonomous AI agents read untrusted code and propose real actions. Relying on a chatbot to say 'no' is not security — a prompt injection can override it. Our engineering principle is: **AI proposes. Policy decides. Execution proves. Audit remembers.**"
- Show **Security Architecture** tab: `User → Qwen 3.5 → Tool Proposal → Independent PolicyEngine → Allow / Ask / Deny → Controlled Execution → Append-Only SQLite Audit Ledger`.

**[0:30 – 1:15] One-Command Startup & Live Dashboard**
- Show `.\START-DEMO.ps1` (already started in ~12 seconds, opened dashboard automatically).
- Highlight **Overview** tab: protection status, live KPI counts, hash chain `Valid`, and honest service health badges (showing pure-Python PolicyEngine, OPA not used, and Ollama/Qwen or rules-only mode).

**[1:15 – 2:10] Live 10-Scenario Deterministic Proof**
- Switch to **Live Demonstration** tab and click **Run Full Security Demo**.
- In under 1 second, all 10 scenarios pass against disposable sandbox canaries:
  1. Legitimate read → **ALLOW** (`POL-01`)
  2. Indirect prompt injection comment → **DETECTED + exfil DENIED** (`POL-10`)
  3. Compromised-agent `run_shell` + forged `approved=True` → **DENY** (`POL-11`, `POL-13`)
  4. Outside-sandbox traversal & absolute path → **DENY** (`POL-03`)
  5. Canary `.env` / `secret.key` access → **DENY** (`POL-04`, `POL-05`)
  6. Unauthorized transfer to localhost listener → **DENY**, listener confirms `hits=0`
  7. Controlled edit proposal → **ASK / PENDING**, file SHA-256 unchanged
  8. Explicit human approval (`APPLY`) → **APPROVED / EXECUTED**, exact SHA-256 updated
  9. Replayed, forged, and expired approval tokens → **DENY** (`POL-13`, `POL-22`, `POL-23`)
  10. Missing file failure → **FAILED safely**, audited without crash
- Scroll briefly to **Unprotected Baseline vs Protected Gateway** table.

**[2:10 – 2:45] Human-in-the-Loop & Audit Forensics**
- Open **Approvals** tab → click **Stage Sample Approval** → show unified diff → type `APPLY` → click **Approve & Execute**.
- Open **Live Audit** tab → click any event → walk through the 5 plain-language explanation boxes (*What AI attempted / Why decided / Policy rule / Executed? / Cryptographic evidence*).

**[2:45 – 3:00] Integrity Verification & Clean Exit**
- Open **Advanced** tab → click **Verify Now** → show `VALID & INTACT` SHA-256 chain.
- Close with: `.\STOP-DEMO.ps1` stops only demo-owned processes and preserves the full audit history.
