#!/usr/bin/env python3
"""
Restricted stdio MCP Server connecting Antigravity to Operation JARVIS (127.0.0.1:8000).

Security properties:
- Communicates exclusively over stdio with Antigravity and HTTP loopback (127.0.0.1:8000) with JARVIS.
- Uses dedicated restricted MCP token (data/jarvis_mcp.token), never OpenSky's token.
- Never exposes raw shell access, full memory DB dumps, cookies, or secrets.
"""
import json
import os
from pathlib import Path
from typing import Any, Dict

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

JARVIS_BASE_URL = "http://127.0.0.1:8000/api/v1/mcp"
MCP_TOKEN_FILE = Path(__file__).resolve().parents[1] / "data" / "jarvis_mcp.token"

mcp = MCPServer("operation-jarvis")
READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)


def _get_token() -> str:
    env_tok = os.environ.get("JARVIS_MCP_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if MCP_TOKEN_FILE.exists():
        return MCP_TOKEN_FILE.read_text(encoding="utf-8").strip()
    raise RuntimeError("JARVIS MCP token missing. Start JARVIS backend or initialize jarvis_mcp.token.")


def _call_jarvis(method: str, path: str, payload: Dict[str, Any] | None = None, params: Dict[str, Any] | None = None) -> Dict[str, Any]:
    headers = {"Authorization": f"Bearer {_get_token()}"}
    url = f"{JARVIS_BASE_URL}{path}"
    with httpx.Client(timeout=120.0, trust_env=False, follow_redirects=False) as client:
        if method == "GET":
            resp = client.get(url, headers=headers, params=params)
        else:
            resp = client.post(url, headers=headers, json=payload or {})
    if resp.status_code >= 400:
        return {"ok": False, "status_code": resp.status_code, "error": resp.text}
    return resp.json()


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def jarvis_get_status() -> str:
    """Retrieve JARVIS workstation health, active models, GPU/VRAM state, and voice status."""
    return json.dumps(_call_jarvis("GET", "/status"), indent=2)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def jarvis_opensky_status() -> str:
    """Check local OpenSky installation, process and bridge readiness without starting it."""
    return json.dumps(_call_jarvis("GET", "/opensky/status"), indent=2)


@mcp.tool()
def jarvis_ask(prompt: str, include_memory: bool = True) -> str:
    """Send a question to the local JARVIS orchestrator and receive its response."""
    return json.dumps(_call_jarvis("POST", "/ask", {"prompt": prompt, "include_memory": include_memory}), indent=2)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def jarvis_memory_search(query: str, limit: int = 5) -> str:
    """Search authorized JARVIS local SQLite memory snippets without exposing the raw database."""
    return json.dumps(_call_jarvis("POST", "/memory/search", {"query": query, "limit": limit}), indent=2)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def jarvis_list_applications(filter_query: str = "", limit: int = 50) -> str:
    """List verified registered Windows applications discovered by JARVIS."""
    return json.dumps(_call_jarvis("GET", "/applications", params={"filter_query": filter_query, "limit": limit}), indent=2)


@mcp.tool()
def jarvis_open_application(app_name: str) -> str:
    """Request launch of a verified registered Windows application with JARVIS permission checks."""
    return json.dumps(_call_jarvis("POST", "/applications/open", {"app_name": app_name}), indent=2)


@mcp.tool()
def jarvis_observe_desktop(
    question: str = "Which application is open on the desktop?",
    allow_screenshot: bool = False,
) -> str:
    """Observe the desktop state. Set allow_screenshot=True only when explicitly authorized to inspect screen pixels."""
    return json.dumps(_call_jarvis("POST", "/desktop/observe", {"question": question, "allow_screenshot": allow_screenshot}), indent=2)


@mcp.tool()
def jarvis_execute_desktop_task(instruction: str, allow_screenshot: bool = False) -> str:
    """Submit a structured desktop task to JARVIS while retaining OpenSky reviewMode='all' safety."""
    return json.dumps(_call_jarvis("POST", "/desktop/task", {"instruction": instruction, "allow_screenshot": allow_screenshot}), indent=2)


@mcp.tool()
def jarvis_stop() -> str:
    """Trigger JARVIS emergency stop, cancelling active OpenSky and voice sessions."""
    return json.dumps(_call_jarvis("POST", "/stop"), indent=2)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
def jarvis_get_voice_status() -> str:
    """Return microphone, Faster-Whisper STT, Kokoro TTS, and active voice session status."""
    return json.dumps(_call_jarvis("GET", "/voice/status"), indent=2)


if __name__ == "__main__":
    mcp.run(transport="stdio")
