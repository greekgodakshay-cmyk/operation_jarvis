# Stabilization Changelog (`stabilize/omega-finalization`)

## Security Gateway & Audit Persistence
- `storage/audit_db.py`: Added `proposal_payloads` helper table (outside append-only triggers) for durable cross-process approval content, expanded `diff_text` sanitization cap to `4000`, added `list_proposals()`, `list_sessions()`, and filtering (`session_id`, `decision`, `source`, `search`) to `list_events()`. Preserved all 5 original tables, append-only triggers, and SHA-256 hash chain.
- `security/gateway.py`: Enabled `TRUSTED_RESOLVERS = {"trusted_cli", "trusted_dashboard"}` (still blocks untrusted resolvers with `POL-13`). Persisted staged proposal payloads to SQLite with mandatory SHA-256 verification and cleanup on resolve/reject/expire.
- `security/demo_runner.py` *(new)*: Implemented reproducible 10-scenario deterministic suite against disposable `.demo_runs/` canaries writing genuine events to `data/jarvis_tasks.db`, isolated dry-run unprotected baseline comparison, interactive `stage_interactive_sample_approval()`, and optional serialized live Qwen check with explicit `rules_only_fallback`.

## API & Dashboard
- `api/app.py`: Preserved all existing endpoints and kept `/audit`, `/audit/api/summary`, `/audit/api/events` strictly GET-only (405 on POST). Added loopback + CSRF-header (`X-Jarvis-Operator: dashboard`) guarded endpoints: `/audit/api/health`, `/audit/api/sessions`, `/audit/api/approvals`, `/audit/api/approvals/{id}/resolve`, `/audit/api/approvals/stage-sample`, `/audit/api/chain/verify`, `/audit/api/rules`, `/audit/api/demo/status`, `/audit/api/demo/run`. Added `text/css` MIME handling for static assets.
- `static/audit/index.html`, `static/audit/audit.css`, `static/audit/audit.js`: Redesigned offline Apple-inspired UI with light/dark mode, 6 sections (**Overview**, **Live Demonstration**, **Live Audit**, **Approvals**, **Security Architecture**, **Advanced**), local timestamps, search/filters, plain-language 5-point event explanations, live diff approval/denial, inline SVG architecture diagram, and zero external dependencies (CSP strict).

## CLI & Launchers
- `LOCAL_AI_MEMORY\engine\qwen_chat.py`: Routed `demo_workspace`/sandbox file operations through `security.gateway`, added `write_file` to `essential_names`, upgraded `/approve` to handle `prop-*` proposals (and fixed `IndexError` in legacy branch), and added `/proposals`, `/reject`, and `/demo`.
- `START-DEMO.ps1`, `RUN-DEMO.ps1`, `STOP-DEMO.ps1`, `START-DEMO.cmd` *(new)*: One-command startup (with automatic Python resolution skipping Microsoft Store alias), headless deterministic demo execution, PID-verified graceful shutdown, and double-click Windows launcher.
- `start_demo.py`: Reduced Ollama warmup timeout to `15s` and updated printed commands.
