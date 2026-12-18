# Operation JARVIS — Alpha Omega Human Gates

| Gate ID | Requirement(s) | Reason Required | Exact User Action |
|---|---|---|---|
| H1 | R38 (physical mic loop) | Synthetic Kokoro->Whisper WAV roundtrip is verified, but physical room microphone acoustic capture & speaker playback require human speech. | Start JARVIS (`JARVIS-START.ps1`), click Voice or run `.\.venv\Scripts\python.exe -c "from core.voice_session import voice_session; print(voice_session.start_session('workstation'))"`, speak a query, and confirm spoken reply. |
| H2 | R46 (storage cleanup) | College security demonstration is frozen until Monday, 21 Dec 2026 confirmation; permanent deletion requires explicit operator sign-off. | Review `docs/alpha_omega/evidence/storage_manifest.json` (`S-001`..`S-005`, 63.63 MiB) after the demo and approve specific IDs for deletion. |
| H3 | R33, R36 (live desktop multi-monitor) | Packaged `Opensky.exe` is running and 53 OpenSky tests pass, but physical multi-monitor drag across attached displays requires visual confirmation. | Drag the OpenSky command bar across displays, restart OpenSky (`OPENSKY-STOP.ps1` / `OPENSKY-START.ps1`), and confirm restored coordinates. |
| H4/H5 | R28 (Codex JARVIS MCP), R29 (ChatGPT) | Codex `.codex/config.toml` uses `local_memory` & `local_qwen`; ChatGPT Desktop app is not installed and remote ChatGPT MCP connectors require HTTPS/OAuth not exposed by loopback-only JARVIS. | Optionally register `operation-jarvis` in `.codex/config.toml` if desired; install ChatGPT Desktop (with local MCP) if ChatGPT integration is required. |
