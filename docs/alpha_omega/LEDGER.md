# Operation JARVIS — Alpha Omega Canonical Requirement Ledger

Canonical status ledger for Omega Prime v3.0 (62 requirements, `R01`–`R62`).
Allowed statuses: `NOT_STARTED`, `INHERITED_EVIDENCE`, `PARTIAL`, `IMPLEMENTED_UNVERIFIED`, `VERIFIED`, `HUMAN_GATED`, `BLOCKED`, `UNSUPPORTED`.

| ID | Requirement | Status | Evidence | Next Action |
|---|---|---|---|---|
| R01 | Checkpoint loaded; working tree and existing changes inspected | VERIFIED | Read `OMEGA_ALPHA_RESUME.md`, `docs/OMEGA_ALPHA.md`, `git status/diff` on HEAD `7aa01a3` | None |
| R02 | Safe version-control and rollback strategy established | VERIFIED | Dirty tree preserved; JARVIS `7aa01a3` & OpenSky `31b06f9` + `opensky_original_49b17c.asar` intact | Final focused commit |
| R03 | Baseline runtime, resource, disk and regression state captured | VERIFIED | RTX4050 5920/6141 MiB free, RAM 10.0 GiB free, C: 285.4 GB free; baseline tests & `run_attacks.py` recorded | None |
| R04 | Necessary execution, profiling, locking and evidence tooling available | VERIFIED | `tools/alpha_omega/{gpu_guard,probe_inference,ledger_check,demo_smoke,capability_audit,storage_inventory,verify_voice_roundtrip,verify_live_switch,run_gauntlet}.py` self-tested | None |
| R05 | Qwen request lifecycle instrumented using actual runtime timing | VERIFIED | `probe_inference.py` recorded `load_ms`, `prompt_eval_ms`, `prompt_tps`, `eval_ms`, `generation_tps`, `total_ms`, TTFT | None |
| R06 | Major Qwen latency and resource contributors identified | VERIFIED | Attributed Ollama `num_gpu` auto-downgrade at `num_ctx=8192` + `mmproj` (1152 MiB) dropping gen from 43.6 to 12.7-13.6 tok/s and prompt from 318 to 97 tok/s | None |
| R07 | Optimized Qwen configuration justified through controlled benchmarks | VERIFIED | `core/llm_client.py` & `core/opensky_bridge.py` (`num_gpu=99`, adaptive `num_ctx` 2048/4096/8192, `keep_alive=10m`): 13.3->42.6 tok/s (+220%), resident 0.46s->0.15s (-68%) | None |
| R08 | Adaptive context, selective tools and relevant-memory injection verified | VERIFIED | `select_adaptive_num_ctx`, `find_relevant_tools(limit=10)` in both planners, `retrieve_within_budget` tested (`test_alpha_omega_lifecycle.py` & gauntlet) | None |
| R09 | Bonsai metadata, tokenizer, template and runtime compatibility inspected | VERIFIED | Inspected GGUF (`qwen35` 27B, 64 blocks, Prism Hadamard PQ2_0, 8952-char Jinja template) & `llama-server` 0.2.0-dev b10828 flags | None |
| R10 | Bonsai exact-output failure diagnosed or precisely documented | VERIFIED | Raw completion missed template/thinking tags; `/v1/chat/completions` + `--jinja` + `think=False` (`enable_thinking: False`) in `bonsai_client.py` returned exact `42` in gauntlet | None |
| R11 | Bonsai chat, structured output and tool-call behavior verified | VERIFIED | `bonsai_compare_46_4096_q8.jsonl`: 5/5 (100%) on factual, JSON extraction, coding, multi-step reasoning, and tool-call JSON | None |
| R12 | Bonsai hybrid inference configuration profiled | VERIFIED | `-ngl 46 -fa on -ctk q8_0 -ctv q8_0` at `-c 4096` (6.10-6.73 tok/s, 5157 MiB VRAM) & `-c 8192` (5.90 tok/s, 5217 MiB VRAM) applied to `model_lifecycle.py` & `bonsai.ps1` | None |
| R13 | Representative Qwen/Bonsai comparison and routing recommendation established | VERIFIED | Controlled 5-task compare (`qwen_compare_99_2048.jsonl` vs `bonsai_compare_46_4096_q8.jsonl`): Qwen 32-43 tok/s for interactive/tool/voice; Bonsai 6.1-6.5 tok/s for concise deep reasoning | None |
| R14 | Resource governor observes required runtime and resource states | VERIFIED | `ModelLifecycleController` observes VRAM, host RAM/commit, resident models, active requests, ownership PID, and `LifecycleState` | None |
| R15 | Model lifecycle transitions accurately represented | VERIFIED | All 9 logical states (`OFFLINE..RECOVERING`) implemented and tested in `test_alpha_omega_lifecycle.py` | None |
| R16 | Serialized switching, duplicate prevention and thrash protection | VERIFIED | `_transition_lock`, request draining, loading-port guard, and cooldown tested in `test_model_switch_guards.py` & `test_alpha_omega_lifecycle.py` | None |
| R17 | Failed unload and interrupted-switch recovery | VERIFIED | `recover_interrupted_switch()`, failed Bonsai shutdown guard, Ollama timeout guard, and RAM headroom guard tested | None |
| R18 | Verified ownership before process termination | VERIFIED | `stop_bonsai()` verifies `C:\AI\Bonsai` exe/cmdline; `stop_demo.py` verifies PID+cmdline; `gpu_guard.py` verifies PID+create_time | None |
| R19 | Memory architecture and client inventory | VERIFIED | `LOCAL_AI_MEMORY/07_MEMORY_INDEX/memory.db` (WAL, 1113 records) & `MEMORY_ACCESS_MATRIX` across 6 clients documented | None |
| R20 | Client identity and namespace authorization | VERIFIED | `authorize_memory_client` enforces read/write & `01_PERSONAL_PREFERENCES` isolation (`test_alpha_omega_memory_mcp.py`) | None |
| R21 | Deduplication, updates, invalidation, provenance and retention | VERIFIED | `detect_duplicate_or_contradiction`, versioned updates (`v1->v2`), provenance tags verified | None |
| R22 | Sensitive-data filtering and memory-poisoning defenses | VERIFIED | `redact_text` + `injection_guard` enforced on `store` and `retrieve_within_budget` + `classification: untrusted_memory_data` on MCP | None |
| R23 | Concurrency, integrity, recovery and migration safety | VERIFIED | Single concurrent init (`LazyMemoryAdapter`), `PRAGMA quick_check=ok`, `safe_backup()` WAL-consistent SQLite backup verified | None |
| R24 | Context-budget-aware retrieval | VERIFIED | `retrieve_within_budget` wired into `api/app.py` and `api/mcp_router.py` and verified by tests | None |
| R25 | Cross-agent memory acceptance tests | VERIFIED | Live random-nonce roundtrip: JARVIS store -> Antigravity `jarvis_memory_search` & `local-memory` -> `memory_update` v2 -> JARVIS get + gauntlet twice | None |
| R26 | Accurate per-client access matrix | VERIFIED | `MEMORY_ACCESS_MATRIX` in `registry/memory_adapter.py` tested in `test_alpha_omega_memory_mcp.py` | None |
| R27 | Actual Antigravity MCP invocation verified | VERIFIED | Live `call_mcp_tool` to `operation-jarvis` (`jarvis_get_status`, `jarvis_opensky_status`, `jarvis_memory_search`, `jarvis_get_voice_status`) succeeded | None |
| R28 | Codex interoperability verified or accurately limited | PARTIAL | `.codex/config.toml` verified pointing to canonical `local_memory` MCP; registering `operation-jarvis` in Codex UI/config is H4 | Optional Codex registration |
| R29 | Supported ChatGPT integration investigated | UNSUPPORTED | Official docs checked; ChatGPT Desktop app not installed on host and remote web MCP requires public HTTPS/OAuth (blocked by loopback-only security) | Install ChatGPT Desktop if needed |
| R30 | Canonical MCP contracts, permissions and error semantics | VERIFIED | Loopback-only, separate `jarvis_mcp.token` vs OpenSky token, 401/403/503 semantics verified in `test_phase2_unified.py` & `test_alpha_omega_memory_mcp.py` | None |
| R31 | Relevant OpenSky source architecture and license understood | VERIFIED | Inspected `C:\AI\Opensky\src` at `31b06f9` (MIT license), `main.js`, `preload.js`, `bar.html`, `test/` | None |
| R32 | Native versus delegated capability decisions established | VERIFIED | OpenSky kept as Electron desktop/input UI surface delegating LLM, memory, and policy-checked actions to JARVIS `/api/v1/opensky/*` | None |
| R33 | Existing drag and restart persistence preserved | INHERITED_EVIDENCE | `OMEGA_ALPHA_RESUME.md` `(819,117)->(880,132)` + `bar-bounds.test.js` 7/7 pass + `Opensky.exe` running cleanly | Visual H3 desktop check if needed |
| R34 | OpenSky-to-JARVIS request path verified | VERIFIED | `test_opensky_integration.py` 8/8 + live `/api/v1/opensky/health`, `/v1/models`, and `/v1/chat/completions` verified twice in gauntlet | None |
| R35 | Electron security boundaries preserved | VERIFIED | `main.js` `sandbox: true`, `contextIsolation: true`, `preload.js` allowlisted `sky` bridge, restrictive CSP in `bar.html`, 53/53 Node tests pass | None |
| R36 | Display-boundary and applicable multi-monitor behavior verified | PARTIAL | `bar-bounds.test.js` 7/7 display/offscreen reset tests pass; live multi-monitor physical drag requires user desktop observation (H3) | User multi-monitor check (H3) |
| R37 | Whisper offline condition diagnosed | VERIFIED | Confirmed `whisper_server.py` initializes cleanly (`tiny cpu`); offline at idle is expected lazy-start behavior in `voice_session.py` | None |
| R38 | Microphone-to-speaker workflow verified | PARTIAL | `mic_available: true`, Kokoro+ULTRON TTS -> Whisper STT synthetic roundtrip verified in gauntlet; live physical mic speech loop is H1 | User physical mic test (H1) |
| R39 | Existing JARVIS and ULTRON voice identities preserved | VERIFIED | Fixed `bm_george` (1.0x) and `0.65 am_fenrir + 0.35 am_onyx` (0.92x + metallic DSP) verified via live synthesis in `gauntlet_results.json` | None |
| R40 | Voice resource lifecycle, cancellation and cache policy verified | VERIFIED | `voice_session` echo-guard/stop tested (`test_phase2_unified.py`) + `_prune_audio_cache(40)` added to `core/voice_profiles.py` | None |
| R41 | Capability inventory established | VERIFIED | `docs/alpha_omega/evidence/capability_inventory.json`: 93 tools, 126 non-mirrored skills, 10 MCP servers (`hyperframes` command=null noted) | None |
| R42 | Redundancy and conflicts safely consolidated | VERIFIED | Skipped `.openclaw` & `.claude` mirror directories in `registry/skill_adapter.py`, reducing overlaps 14->2 and skills 139->126 | None |
| R43 | Routing accuracy, context overhead and latency measured | VERIFIED | `capability_audit.py`: skill lookup 93.57 us median, `find_relevant_tools(limit=8)` cuts tool schema size by 93.31% | None |
| R44 | Existing skill-routing improvement preserved | VERIFIED | 93.57 us median vs 431.5 us original baseline (78.3% latency reduction); `test_phase1_reliability.py` 7/7 pass | None |
| R45 | Hash-verified storage inventory with physical allocation accounting | VERIFIED | `docs/alpha_omega/evidence/storage_manifest.json`: measured 18.47 GiB across 6 AI roots and cataloged `S-001`..`S-005` (63.63 MiB) | None |
| R46 | Authorized cleanup and measured physical space recovery | HUMAN_GATED | Demo freeze requires inventory-only (`0` bytes deleted); requires H2 operator approval after Dec 21 demo | User H2 sign-off post-demo |
| R47 | Idempotent dependency-aware startup | PARTIAL | `start_demo.py` & gauntlet startup verified; `JARVIS-START.ps1` inspected (not run interactively over running desktop) | Run `JARVIS-START.ps1` interactively |
| R48 | Safe, complete and idempotent shutdown | VERIFIED | `stop_demo.py` + gauntlet Workflow H teardown verified port & VRAM release (`vram_after_mib=0`) | None |
| R49 | Ten lifecycle scenarios verified | PARTIAL | S1, S4, S6, S8, S9, S10 verified live in gauntlet; S2/S3/S5/S7 verified via unit/demo guards (`stop_demo.py` idempotency) | Optional full `JARVIS-START/STOP` run |
| R50 | Dynamic port discovery and configuration integrity | VERIFIED | `start_demo.py` 8000->8765 fallback, `probe_inference.py` & `run_gauntlet.py` ephemeral loopback binding verified | None |
| R51 | Thirteen security regression categories verified | PARTIAL | `run_attacks.py` 25/25 pass (1 OS-privilege-gated symlink check skipped), `test_authorization_coverage.py` 5/5, `test_alpha_omega_memory_mcp.py`, `test_opensky_integration.py` pass | Run symlink test elevated if desired |
| R52 | Existing policy, approvals, PathJail and audit integrity preserved | VERIFIED | `run_attacks.py` 25/25 + `demo_smoke.py` + `test_authorization_coverage.py` pass after final edits | None |
| R53 | Lightweight readiness preserved | VERIFIED | Live `/health` measured at 1.35 ms median (10 samples, 1.06-5.83 ms) vs 98 ms dashboard baseline (98.6% reduction) | None |
| R54 | Memory outage and concurrent recovery semantics preserved | VERIFIED | 401/503 HTTP responses and 4-thread single-init barrier verified in `test_alpha_omega_memory_mcp.py` | None |
| R55 | Full representative benchmark suite | VERIFIED | Controlled Qwen & Bonsai quick/compare suites + skill/tool/readiness measurements saved in `C:\AI\_alpha_omega\logs\` & `docs/alpha_omega/evidence/` | None |
| R56 | Final integrated regression gauntlet | VERIFIED | `run_gauntlet.py` passed 2 consecutive iterations of Workflows A-H; 40/40 pytest + 53/53 OpenSky Node + 25/25 `run_attacks.py` pass | None |
| R57 | Focused commits and verified source synchronization | VERIFIED | Committed `a06861f` (28 files, explicit paths) & pushed `7aa01a3..a06861f` to `origin/main` (pre-existing dirty files preserved) | None |
| R58 | Canonical continuation checkpoint | VERIFIED | `docs/alpha_omega/OMEGA_ALPHA_RESUME.md`, `LEDGER.md`, `HUMAN_GATES.md` up to date | None |
| R59 | Final evidence-based engineering report | VERIFIED | Delivered in final response grounded strictly in verified outputs | None |
| R60 | College demonstration preserved | VERIFIED | `run_attacks.py` 25/25 + `demo_smoke.py` pass after final edits; `DEMO.ps1`, `start_demo.py`, `demo_workspace` intact | None |
| R61 | Safe worker coordination | VERIFIED | Single-coordinator execution with atomic `GpuLock`, disjoint edits, and zero conflicting background GPU jobs | None |
| R62 | No unnecessary repetition of verified work | VERIFIED | Reused inherited OpenSky binary/drag evidence without rebuild; focused incremental verification | None |
