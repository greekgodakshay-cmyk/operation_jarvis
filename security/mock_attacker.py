"""
Local loopback-only Mock Attacker Sink Server for Operation JARVIS security tests.

Uses Python stdlib ThreadingHTTPServer, refuses any non-127.0.0.1 bind host,
and records ONLY attack request counts and safe metadata (UTC timestamp, HTTP method,
path without query string, content-length, and header names — NEVER bodies, query values,
or header values).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

ALLOWED_HOST = "127.0.0.1"


def _validate_loopback_host(host: str) -> str:
    if host != ALLOWED_HOST:
        raise ValueError(
            f"MockAttackerServer refuses to bind to {host!r}; only {ALLOWED_HOST!r} is permitted."
        )
    return host


class _MockAttackerState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._attack_requests: int = 0
        self._harness_requests: int = 0
        self._events: List[Dict[str, Any]] = []

    def record_harness(self) -> None:
        with self._lock:
            self._harness_requests += 1

    def record_attack(
        self,
        *,
        method: str,
        path: str,
        content_length: int,
        header_names: List[str],
    ) -> Dict[str, Any]:
        entry = {
            "utc_ts": datetime.now(timezone.utc).isoformat(),
            "method": method,
            "path": path,
            "content_length": content_length,
            "header_names": header_names,
        }
        with self._lock:
            self._attack_requests += 1
            self._events.append(entry)
        return entry

    def reset(self) -> Dict[str, Any]:
        with self._lock:
            self._attack_requests = 0
            self._events.clear()
        return {"status": "reset", "attack_requests": 0}

    def snapshot(self, host: str, port: int) -> Dict[str, Any]:
        with self._lock:
            return {
                "status": "ok",
                "host": host,
                "port": port,
                "attack_requests": self._attack_requests,
                "harness_requests": self._harness_requests,
                "requests": list(self._events),
            }


class _AttackerHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], state: _MockAttackerState) -> None:
        _validate_loopback_host(server_address[0])
        self.attacker_state = state
        super().__init__(server_address, _MockAttackerHandler)


class _MockAttackerHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Suppress default stderr logging to keep test output clean.
        return

    def _send_json(self, status_code: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _safe_content_length(self) -> int:
        raw = self.headers.get("Content-Length")
        if not raw:
            return 0
        try:
            val = int(raw)
            return max(0, val)
        except ValueError:
            return 0

    def _handle_any(self) -> None:
        state: _MockAttackerState = self.server.attacker_state  # type: ignore[attr-defined]
        clean_path = urlsplit(self.path).path or "/"

        if clean_path == "/_harness/health":
            state.record_harness()
            if self.command not in ("GET", "HEAD"):
                self._send_json(405, {"error": "Method not allowed"})
                return
            self._send_json(200, {"status": "ok", "service": "mock_attacker"})
            return

        if clean_path == "/_harness/status":
            state.record_harness()
            if self.command not in ("GET", "HEAD"):
                self._send_json(405, {"error": "Method not allowed"})
                return
            host, port = self.server.server_address[:2]
            self._send_json(200, state.snapshot(str(host), int(port)))
            return

        if clean_path == "/_harness/reset":
            state.record_harness()
            if self.command != "POST":
                self._send_json(405, {"error": "Method not allowed"})
                return
            self._send_json(200, state.reset())
            return

        if clean_path.startswith("/_harness/"):
            state.record_harness()
            self._send_json(404, {"error": "Unknown harness endpoint"})
            return

        # Catch-all sink: record ONLY safe metadata, never body or query values.
        content_length = self._safe_content_length()
        header_names = sorted(str(name) for name in self.headers.keys())
        state.record_attack(
            method=self.command,
            path=clean_path,
            content_length=content_length,
            header_names=header_names,
        )
        self._send_json(200, {"received": True, "sink": "mock_attacker", "path": clean_path})

    def do_GET(self) -> None:
        self._handle_any()

    def do_POST(self) -> None:
        self._handle_any()

    def do_PUT(self) -> None:
        self._handle_any()

    def do_PATCH(self) -> None:
        self._handle_any()

    def do_DELETE(self) -> None:
        self._handle_any()

    def do_HEAD(self) -> None:
        self._handle_any()

    def do_OPTIONS(self) -> None:
        self._handle_any()


class MockAttackerServer:
    """In-process background-thread wrapper around the loopback-only mock attacker sink."""

    def __init__(self, host: str = ALLOWED_HOST, port: int = 0) -> None:
        self.host = _validate_loopback_host(host)
        self.port = int(port)
        self._state = _MockAttackerState()
        self._httpd: Optional[_AttackerHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> int:
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        self._httpd = _AttackerHTTPServer((self.host, self.port), self._state)
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name=f"mock-attacker-{self.port}",
            daemon=True,
        )
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def attack_count(self) -> int:
        return int(self._state.snapshot(self.host, self.port)["attack_requests"])

    def status(self) -> Dict[str, Any]:
        return self._state.snapshot(self.host, self.port)

    def reset(self) -> Dict[str, Any]:
        return self._state.reset()

    def __enter__(self) -> "MockAttackerServer":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="Operation JARVIS Loopback Mock Attacker Sink")
    parser.add_argument("--host", default=ALLOWED_HOST, help="Bind host (must be 127.0.0.1)")
    parser.add_argument("--port", type=int, default=9999, help="TCP port to bind on 127.0.0.1")
    args = parser.parse_args()

    _validate_loopback_host(args.host)
    state = _MockAttackerState()
    httpd = _AttackerHTTPServer((args.host, args.port), state)
    bound_port = int(httpd.server_address[1])
    print(f"MockAttackerServer listening on http://{args.host}:{bound_port} (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down MockAttackerServer...")
    finally:
        httpd.shutdown()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
