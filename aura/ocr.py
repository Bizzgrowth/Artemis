"""Text on a window that publishes nothing by accessibility (Java games, custom toolkits), read on this PC.

leer(pixels...) -> rows [{"text", "x", "y", "w", "h"}] in picture pixels, in reading order. The worker (ocr_worker.py,
.venv) starts on first use and closes itself after IDLE_S without work: it holds ~350 MB only while it is useful.
"""
from __future__ import annotations

import atexit
import json
import os
import subprocess
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = HERE.parent / ".venv" / "bin" / "python"
IDLE_S = 180
START_S = 20.0
READ_S = 12.0
MIN_SCORE = 0.6

_lock = threading.Lock()  # one picture at a time
_p: subprocess.Popen | None = None
_n = 0
_used = 0.0
LOG = lambda *a: None  # noqa: E731


def disponible() -> bool:
    return PY.exists() and any((HERE.parent / ".venv" / "lib").glob("python3*/site-packages/rapidocr"))


def _env() -> dict:
    """The worker needs nothing of ours: no API keys in its environment."""
    keep = ("HOME", "PATH", "LANG", "LC_ALL", "XDG_CACHE_HOME", "TMPDIR")
    return {k: v for k, v in os.environ.items() if k in keep}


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


def _start() -> subprocess.Popen:
    global _p
    if _p is not None and _p.poll() is None:
        return _p
    if not disponible():
        raise RuntimeError("falta el lector local de texto (rapidocr en .venv)")
    p = subprocess.Popen([str(PY), "-u", str(HERE / "ocr_worker.py")], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, env=_env())
    _line(p, START_S)
    _p = p
    threading.Thread(target=_reap, args=(p,), daemon=True, name="aura-ocr-reposo").start()
    return p


def _reap(p: subprocess.Popen) -> None:
    while p.poll() is None:
        time.sleep(15)
        if time.monotonic() - _used > IDLE_S and _lock.acquire(blocking=False):
            try:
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


def leer(raw: bytes, w: int, h: int, stride: int, ch: int) -> list[dict]:
    """Blocking (~1 s): never on the GTK thread."""
    global _n, _used
    with _lock:
        _used = time.monotonic()
        try:
            p = _start()
            _n += 1
            p.stdin.write(json.dumps({"id": _n, "w": w, "h": h, "stride": stride, "ch": ch,
                                      "size": len(raw)}).encode() + b"\n" + raw)
            p.stdin.flush()
            r = _line(p, READ_S)
        except (OSError, ValueError) as exc:
            parar()
            raise RuntimeError(f"el lector local de texto falló: {type(exc).__name__}") from exc
        finally:
            _used = time.monotonic()
    if r.get("error"):
        raise RuntimeError(r["error"])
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
