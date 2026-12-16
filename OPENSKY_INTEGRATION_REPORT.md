# OPERATION JARVIS x OPENSKY — INTEGRATION & SECURITY REPORT

**Date:** 2026-12-16  
**OpenSky Version:** `v0.8.0`  
**Pinned Commit:** `5bace4ef359b3053426c58c8bf9392be1a407154`  
**Official Repository:** `https://github.com/saadkamal/opensky`  
**Security Gate Verdict:** **PASS** (with host Defender & residual-uncertainty caveats documented below)

---

## 1. Installed Paths & Preserved Baselines

- **Baseline Backup Snapshot:** `C:\AI\Backups\jarvis_baseline_20261216` (online SQLite backups of `memory.db`, `jarvis_tasks.db`, `jarvis_schedules.db`, `document_index.db`, plus `settings.py`, `active_model.json`, `voice_profile.json`, `voice_config.py`, `STORAGE_CONFIG.json`, `JARVIS-START.ps1`, `JARVIS-STOP.ps1`).
- **OpenSky Audited Source (Read-Only Reference):** `C:\AI\Opensky\src`
- **OpenSky Verified Release Archive & Checksums:** `C:\AI\Opensky\downloads`
- **OpenSky Portable x64 Installation:** `C:\AI\Opensky\bin\Opensky.exe`
- **OpenSky Isolated Profile (`--user-data-dir`):** `C:\AI\Opensky\user_data`
- **Coordinated Launch / Stop Scripts:**
  - `C:\AI\Opensky\OPENSKY-START.ps1`
  - `C:\AI\Opensky\OPENSKY-STOP.ps1`
- **JARVIS Bridge & Integration Modules:**
  - `C:\Users\Akshay aravind .rv\operation_jarvis\core\opensky_bridge.py`
  - `C:\Users\Akshay aravind .rv\operation_jarvis\api\opensky_router.py`
  - `C:\Users\Akshay aravind .rv\operation_jarvis\registry\opensky_adapter.py`
  - `C:\Users\Akshay aravind .rv\operation_jarvis\scripts\whisper_server.py`
  - `C:\Users\Akshay aravind .rv\operation_jarvis\tests\test_opensky_integration.py`

---

## 2. Architecture & Security Controls

```
JARVIS FastAPI Orchestrator (127.0.0.1:8000)
   ├── /api/v1/opensky/v1/chat/completions  <── Loopback-only + Bearer Token + Proxy/Tailscale Header Rejection
   ├── GPUInferenceQueue + ModelLifecycleController (Single-Model VRAM Mutual Exclusion)
   │     ├── Qwen 3.5 9B (127.0.0.1:11434, default vision + desktop actions, JARVIS bm_george voice)
   │     └── Ternary Bonsai 2-27B (127.0.0.1:8080, on-demand deep reasoning/vision, ULTRON voice)
   ├── Read-Only SQLite Memory Context (memory.db owned exclusively by JARVIS)
   ├── Prompt Injection Guard + Desktop Action Policy Validator + Audit Logger
   └── Faster-Whisper Local STT Adapter (127.0.0.1:8178, CPU INT8, 0 MiB VRAM)
          ▲
          │
OpenSky v0.8.0 Desktop Engine (C:\AI\Opensky\bin\Opensky.exe --user-data-dir=C:\AI\Opensky\user_data)
   └── reviewMode="all" (Ask for every action), autoListen=false, automaticUpdates=false, startAtLogin=false
```

---

## 3. Controlled Update Strategy

When a new OpenSky release becomes available:
1. Inspect release notes, diff against `5bace4ef359b3053426c58c8bf9392be1a407154`, and run `npm ci --ignore-scripts && npm run audit:deps`.
2. Download the official release ZIP and `SHA256SUMS`; verify SHA-256 checksum, Authenticode signatures + timestamps, and ASAR source match (`scripts/verify-sources.js`).
3. Back up `C:\AI\Opensky\bin` and `C:\AI\Opensky\user_data` before replacing binaries.
4. Test in a separate folder with `tests\test_opensky_integration.py` and Phase 9 checks before promoting.
5. Never enable automatic updates or unverified pre-releases.
