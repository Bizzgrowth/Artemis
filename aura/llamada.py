"""Is he in a call? Another app (a browser with Meet, Zoom, Discord, OBS...) is capturing a real microphone. Then what
he says without her real name is usually for the people in the call, not for Artemis (on a Meet with
another person, «Ahora, cliquean en iniciar grabación» was taken as her name and as an order, and she wrote in the
call's chat on her own).

Generic: it asks the sound server (PulseAudio / PipeWire) which apps record from a microphone; Artemis's own streams
(her ear, her filter, her virtual devices) and monitors of the speakers do not count. A background thread refreshes it
every few seconds: lookups never wait."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time

EVERY_S = 3.0
_state = {"apps": (), "t": 0.0}
_lock = threading.Lock()
_started = False


def _own_pids() -> set[int]:
    """Artemis's process and everything it started (ear, filter, players)."""
    me, out = os.getpid(), set()
    try:
        kids: dict[int, list[int]] = {}
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    with open(f"/proc/{d}/stat", "rb") as f:
                        ppid = int(f.read().rsplit(b")", 1)[1].split()[1])
                    kids.setdefault(ppid, []).append(int(d))
                except (OSError, ValueError, IndexError):
                    pass
        todo = [me]
        while todo:
            p = todo.pop()
            if p not in out:
                out.add(p)
                todo += kids.get(p, [])
    except OSError:
        out.add(me)
    return out


def leer(own: set[int] | None = None, data: str | None = None) -> tuple[str, ...]:
    """The apps (names) recording from a real microphone right now, Artemis's own left out."""
    if data is None:
        if not shutil.which("pactl"):
            return ()
        try:
            outs = subprocess.run(["pactl", "-f", "json", "list", "source-outputs"], capture_output=True, text=True,
                                  timeout=2).stdout
            srcs = subprocess.run(["pactl", "-f", "json", "list", "sources"], capture_output=True, text=True,
                                  timeout=2).stdout
        except (OSError, subprocess.SubprocessError):
            return ()
    else:
        outs, srcs = data.split("\n\x00\n", 1)
    try:
        outs_j, srcs_j = json.loads(outs or "[]"), json.loads(srcs or "[]")
    except ValueError:
        return ()
    real = set()
    for s in srcs_j:
        p = s.get("properties") or {}
        name = str(s.get("name") or "")
        if p.get("device.class") == "monitor" or name.endswith(".monitor") or name.startswith("aura"):
            continue
        real.add(s.get("index"))
    own = _own_pids() if own is None else own
    apps = []
    for o in outs_j:
        p = o.get("properties") or {}
        if o.get("source") not in real or o.get("corked"):
            continue
        try:
            pid = int(p.get("application.process.id") or 0)
        except ValueError:
            pid = 0
        name = p.get("application.name") or p.get("application.process.binary") or ""
        if not pid or pid in own or not name or name == "(null)":
            continue  # no app behind it (an echo canceller of the sound server) or one of Artemis's own
        name = name.removesuffix(" input")
        if name not in apps:
            apps.append(name)
    return tuple(apps)


def _loop() -> None:
    while True:
        try:
            apps = leer()
        except Exception:  # noqa: BLE001
            apps = ()
        with _lock:
            _state.update(apps=apps, t=time.monotonic())
        time.sleep(EVERY_S)


def en_llamada() -> tuple[str, ...]:
    """Apps that have the microphone too (empty: not in a call). Never blocks; starts the watcher on first use."""
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, name="aura-llamada", daemon=True).start()
    with _lock:
        fresh = time.monotonic() - _state["t"] < EVERY_S * 4
        return _state["apps"] if fresh else ()


if __name__ == "__main__":
    print(leer())
