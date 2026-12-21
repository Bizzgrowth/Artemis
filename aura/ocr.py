"""Text on a window that publishes nothing by accessibility (games, custom toolkits), read on this PC: free, offline,
the picture never leaves the computer.

leer(raw, w, h, stride, ch) -> rows [{"text", "x", "y", "w", "h"}] in picture pixels, in reading order.
- Linux: RapidOCR (PP-OCR on the CPU) in the project .venv (ocr_worker.py; raw RGB(A) rows).
- Windows: Windows.Media.Ocr, built into Windows (ocr_worker_win.ps1 in a hidden PowerShell; raw BGRA rows).
The worker starts on first use and closes itself after IDLE_S without work; a stuck one is killed, never waited on.
"""
from __future__ import annotations

import atexit
import base64
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIN = sys.platform == "win32"
PY = Path(os.environ.get("AURA_OCR_PYTHON") or HERE.parent / ".venv" / "bin" / "python")  # Linux: the project venv
IDLE_S = 600 if WIN else 180  # Windows' worker is a light PowerShell (~60 MB); RapidOCR holds ~350 MB
UPSCALE_MAX_PX = 1_500_000  # Windows reads small letters much better twice as big (~60 ms either way)
START_S = 20.0
READ_S = 12.0
MIN_SCORE = 0.6
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW

_lock = threading.Lock()  # one picture at a time
_p: subprocess.Popen | None = None
_n = 0
_used = 0.0
lang = ""  # the recognizer's language (Windows)


def disponible() -> bool:
    if WIN:
        return (HERE / "ocr_worker_win.ps1").exists()
    return PY.exists() and any((PY.parent.parent / "lib").glob("python3*/site-packages/rapidocr"))


def _env() -> dict:
    """The worker needs nothing of ours: no API keys in its environment."""
    keep = ("HOME", "PATH", "LANG", "LC_ALL", "XDG_CACHE_HOME", "TMPDIR", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
            "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PSMODULEPATH", "COMSPEC", "PATHEXT", "NUMBER_OF_PROCESSORS",
            "PROCESSOR_ARCHITECTURE", "SYSTEMDRIVE", "PROGRAMDATA", "PROGRAMFILES", "USERNAME", "USERDOMAIN")
    return {k: v for k, v in os.environ.items() if k.upper() in keep}


def _line(p: subprocess.Popen, timeout: float) -> dict:
    """One reply, or kill the worker: a stuck one must not hang her."""
    t = threading.Timer(timeout, p.kill)
    t.start()
    try:
        s = p.stdout.readline()
    finally:
        t.cancel()
    if not s:
        raise RuntimeError("el lector local de texto no respondió")
    return json.loads(s)


def _cmd() -> list[str]:
    if WIN:
        script = (HERE / "ocr_worker_win.ps1").read_text(encoding="utf-8")
        enc = base64.b64encode(script.encode("utf-16-le")).decode()
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc]
    return [str(PY), "-u", str(HERE / "ocr_worker.py")]


def _start() -> subprocess.Popen:
    global _p, lang
    if _p is not None and _p.poll() is None:
        return _p
    if not disponible():
        raise RuntimeError("falta el lector local de texto" + ("" if WIN else " (rapidocr en .venv)"))
    kw = {"creationflags": NO_WINDOW | 0x00004000} if WIN else {}  # BELOW_NORMAL_PRIORITY_CLASS
    p = subprocess.Popen(_cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         env=_env(), **kw)
    hello = _line(p, START_S)
    if not hello.get("ready"):
        p.kill()
        raise RuntimeError(hello.get("error") or "el lector local de texto no arrancó")
    lang = hello.get("lang", "")
    _p = p
    threading.Thread(target=_reap, args=(p,), daemon=True, name="aura-ocr-reposo").start()
    return p


def _reap(p: subprocess.Popen) -> None:
    while p.poll() is None:
        time.sleep(15)
        if time.monotonic() - _used > IDLE_S and _lock.acquire(blocking=False):
            try:
                if _p is p:
                    parar()
            finally:
                _lock.release()
            return


def parar() -> None:
    global _p
    p, _p = _p, None
    if p is not None and p.poll() is None:
        p.kill()
        p.wait()


atexit.register(parar)


def _segments(words: list) -> list[dict]:
    """Windows gives lines of words; a line may run across separate things on one row (two buttons side by side):
    a gap wider than ~1.2 letter heights starts a new row, like the boxes RapidOCR gives on Linux."""
    out: list[dict] = []
    for t, x, y, w, h in words:
        if out:
            last = out[-1]
            gap = x - (last["x"] + last["w"])
            if -2 <= gap <= 1.2 * max(last["h"], h, 8):
                x0, y0 = min(last["x"], x), min(last["y"], y)
                last["w"] = max(last["x"] + last["w"], x + w) - x0
                last["h"] = max(last["y"] + last["h"], y + h) - y0
                last["x"], last["y"] = x0, y0
                last["text"] += " " + t
                continue
        out.append({"text": t, "x": x, "y": y, "w": w, "h": h})
    return out


def leer(raw: bytes, w: int, h: int, stride: int, ch: int) -> list[dict]:
    """Blocking (~0.2-1 s): never on the interface thread. Windows wants BGRA with stride w*4."""
    global _n, _used
    if WIN and (ch != 4 or stride != w * 4):
        raise ValueError("en Windows el lector espera BGRA sin relleno")
    f = 1
    if WIN and w * h <= UPSCALE_MAX_PX:
        try:
            import numpy as np  # noqa: PLC0415

            raw = np.frombuffer(raw, np.uint8).reshape(h, w, 4).repeat(2, 0).repeat(2, 1).tobytes()
            w, h, stride, f = w * 2, h * 2, w * 8, 2
        except ImportError:
            pass
    with _lock:
        _used = time.monotonic()
        try:
            p = _start()
            _n += 1
            head = {"id": _n, "w": w, "h": h, "size": len(raw)}
            if not WIN:
                head.update(stride=stride, ch=ch)
            p.stdin.write(json.dumps(head).encode() + b"\n" + raw)
            p.stdin.flush()
            r = _line(p, READ_S)
        except (OSError, ValueError) as exc:
            parar()
            raise RuntimeError(f"el lector local de texto falló: {type(exc).__name__}") from exc
        finally:
            _used = time.monotonic()
    if r.get("error"):
        raise RuntimeError(r["error"])
    if "lines" in r:
        rows = [s for ln in r["lines"] for s in _segments(ln) if s["text"].strip()]
        return ordenar([{"text": s["text"].strip(), "x": s["x"] // f, "y": s["y"] // f, "w": max(1, s["w"] // f),
                         "h": max(1, s["h"] // f)} for s in rows])
    rows = [{"text": t.strip(), "x": x, "y": y, "w": ww, "h": hh} for t, x, y, ww, hh, s in r["rows"]
            if s >= MIN_SCORE and t.strip()]
    return ordenar(rows)


def ordenar(rows: list[dict]) -> list[dict]:
    """Reading order: top to bottom, and left to right inside one line."""
    rest, out = sorted(rows, key=lambda r: r["y"]), []
    while rest:
        top = rest[0]
        mid = top["y"] + top["h"] / 2
        line = [r for r in rest if r["y"] <= mid <= r["y"] + r["h"]]
        out += sorted(line, key=lambda r: r["x"])
        rest = [r for r in rest if r not in line]
    return out
