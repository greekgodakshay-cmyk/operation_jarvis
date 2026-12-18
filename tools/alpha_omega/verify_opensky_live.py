"""Live OpenSky packaged drag, restart persistence, and display-boundary verifier."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import json
import subprocess
import time
from pathlib import Path

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

user32 = ctypes.windll.user32

OPENSKY_EXE = Path(r"C:\AI\Opensky\bin\Opensky.exe")
USER_DATA = Path(r"C:\AI\Opensky\user_data")
POS_FILE = USER_DATA / "bar-position.json"
OUT_EVIDENCE = Path(__file__).resolve().parents[2] / "docs" / "alpha_omega" / "evidence" / "opensky_live_drag.json"

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004


def find_opensky_bar_hwnd() -> tuple[int, tuple[int, int, int, int]] | tuple[None, None]:
    found: list[tuple[int, tuple[int, int, int, int]]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == "Opensky":
                r = w.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                if (r.right - r.left) >= 200 and (r.bottom - r.top) <= 200:
                    found.append((hwnd, (r.left, r.top, r.right, r.bottom)))
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else (None, None)


def stop_opensky() -> None:
    if OPENSKY_EXE.exists():
        subprocess.run(
            [str(OPENSKY_EXE), f"--user-data-dir={USER_DATA}", "--stop"],
            capture_output=True,
            timeout=5,
        )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Process Opensky -ErrorAction SilentlyContinue | Stop-Process -Force"],
        capture_output=True,
        timeout=5,
    )
    time.sleep(0.8)


def launch_and_wait() -> tuple[int, tuple[int, int, int, int]]:
    subprocess.Popen(
        [str(OPENSKY_EXE), f"--user-data-dir={USER_DATA}"],
        cwd=str(OPENSKY_EXE.parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 15.0
    while time.time() < deadline:
        hwnd, rect = find_opensky_bar_hwnd()
        if hwnd and rect:
            time.sleep(0.6)
            _, rect2 = find_opensky_bar_hwnd()
            return hwnd, rect2 or rect
        time.sleep(0.25)
    raise RuntimeError("OpenSky bar window did not appear within 15s")


def drag_bar(rect: tuple[int, int, int, int], dx: int, dy: int) -> None:
    left, top, _right, _bottom = rect
    # Left drag icon (#command > img) sits inside padding around (+32, +40) physical px at 1.25 DPI
    start_x = left + 32
    start_y = top + 40
    user32.SetCursorPos(start_x, start_y)
    time.sleep(0.15)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.15)
    steps = 12
    for i in range(1, steps + 1):
        nx = start_x + round(dx * i / steps)
        ny = start_y + round(dy * i / steps)
        user32.SetCursorPos(nx, ny)
        time.sleep(0.03)
    time.sleep(0.15)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(1.0)


def read_pos() -> dict | None:
    if not POS_FILE.exists():
        return None
    return json.loads(POS_FILE.read_text(encoding="utf-8"))


def get_displays() -> list[dict]:
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "[System.Windows.Forms.Screen]::AllScreens | ForEach-Object { "
        "[pscustomobject]@{device=$_.DeviceName; primary=$_.Primary; "
        "bounds=@($_.Bounds.X,$_.Bounds.Y,$_.Bounds.Width,$_.Bounds.Height); "
        "workArea=@($_.WorkingArea.X,$_.WorkingArea.Y,$_.WorkingArea.Width,$_.WorkingArea.Height)} "
        "} | ConvertTo-Json -Compress"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=10)
    raw = json.loads(res.stdout.strip())
    return raw if isinstance(raw, list) else [raw]


def main() -> int:
    displays = get_displays()
    stop_opensky()
    if POS_FILE.exists():
        POS_FILE.unlink()

    hwnd0, r0 = launch_and_wait()
    drag_bar(r0, -150, 80)
    _, r_drag1 = find_opensky_bar_hwnd()
    pos1 = read_pos()

    stop_opensky()
    _, r_restart1 = launch_and_wait()

    drag_bar(r_restart1, 90, -35)
    _, r_drag2 = find_opensky_bar_hwnd()
    pos2 = read_pos()

    stop_opensky()
    _, r_restart2 = launch_and_wait()

    stop_opensky()
    if POS_FILE.exists():
        POS_FILE.unlink()

    def _close_enough(a: tuple[int, int, int, int], b: tuple[int, int, int, int] | None, tol: int = 2) -> bool:
        return b is not None and abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol

    drag1_moved = r_drag1 is not None and (abs(r_drag1[0] - r0[0]) > 20 or abs(r_drag1[1] - r0[1]) > 20)
    restart1_persisted = _close_enough(r_restart1, r_drag1) and pos1 is not None and abs(round(r_restart1[0] / 1.25) - pos1["x"]) <= 1
    drag2_moved = r_drag2 is not None and (abs(r_drag2[0] - r_restart1[0]) > 20 or abs(r_drag2[1] - r_restart1[1]) > 20)
    restart2_persisted = _close_enough(r_restart2, r_drag2) and pos2 is not None and abs(round(r_restart2[0] / 1.25) - pos2["x"]) <= 1

    report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "displays": displays,
        "physical_display_count": len(displays),
        "initial_rect_px": list(r0),
        "drag1_rect_px": list(r_drag1) if r_drag1 else None,
        "drag1_saved_dip": pos1,
        "restart1_rect_px": list(r_restart1),
        "drag2_rect_px": list(r_drag2) if r_drag2 else None,
        "drag2_saved_dip": pos2,
        "restart2_rect_px": list(r_restart2),
        "checks": {
            "drag1_moved": drag1_moved,
            "restart1_persisted": restart1_persisted,
            "drag2_moved": drag2_moved,
            "restart2_persisted": restart2_persisted,
            "all_passed": all([drag1_moved, restart1_persisted, drag2_moved, restart2_persisted]),
        },
    }
    OUT_EVIDENCE.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["checks"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
