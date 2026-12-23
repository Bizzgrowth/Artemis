"""Is he in a call? Another app (a browser with Meet, Zoom, Discord, OBS...) is capturing a real microphone. Then what
he says without her real name is usually for the people in the call, not for Artemis (on a Meet with
another person, «Ahora, cliquean en iniciar grabación» was taken as her name and as an order, and she wrote in the
call's chat on her own).

Generic: it asks the sound server (PulseAudio / PipeWire) which apps record from a microphone; Artemis's own streams
(her ear, her filter, her virtual devices) and monitors of the speakers do not count. Windows: the system's own record of
who uses the microphone (the privacy settings' «recently used»: an app with a start and no stop has it now); Artemis's own
programs (her ear) do not count, nor a record left by a program that is no longer running. A background thread
refreshes it every few seconds: lookups never wait."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time

WINDOWS = sys.platform == "win32"

EVERY_S = 3.0
_state = {"apps": (), "t": 0.0}
_lock = threading.Lock()
_started = False


def _own_pids() -> set[int]:
    """Artemis's process and everything it started (ear, filter, players)."""
    me, out = os.getpid(), set()
    try:
        kids: dict[int, list[int]] = {}
        if WINDOWS:
            import proc_win
            for pid, ppid, _exe in proc_win.processes():
                if pid != ppid:
                    kids.setdefault(ppid, []).append(pid)
        for d in ([] if WINDOWS else os.listdir("/proc")):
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
    """The apps (names) recording from a real microphone right now, Artemis's own left out. data: pactl's answer (tests)."""
    if WINDOWS and data is None:
        return leer_windows()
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


# ------------------------------------------------------------------ Windows
CONSENT = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


def _registro() -> list[dict]:
    """Every app Windows has seen use the microphone: [{clave, start, stop, empaquetada}] (read only)."""
    import winreg
    rows = []
    for emp, path in ((True, CONSENT), (False, CONSENT + "\\NonPackaged")):
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            continue
        with k:
            i = 0
            while True:
                try:
                    n = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if emp and n == "NonPackaged":
                    continue
                try:
                    with winreg.OpenKey(k, n) as sk:
                        v = {}
                        for name in ("LastUsedTimeStart", "LastUsedTimeStop"):
                            try:
                                v[name] = int(winreg.QueryValueEx(sk, name)[0] or 0)
                            except (OSError, ValueError, TypeError):
                                v[name] = 0
                except OSError:
                    continue
                rows.append({"clave": n, "start": v["LastUsedTimeStart"], "stop": v["LastUsedTimeStop"], "empaquetada": emp})
    return rows


def _rutas(pids) -> set[str]:
    import proc_win
    return {p.lower() for p in (proc_win.exe_path(x) for x in pids) if p}


def _nombre_win(r: dict) -> str:
    if r["empaquetada"]:  # Publisher.App_hash -> App
        return r["clave"].split("_")[0].rsplit(".", 1)[-1]
    path = r["clave"].replace("#", "\\")
    try:
        import system_tools_windows as st
        desc = st.file_description(path)
    except Exception:  # noqa: BLE001
        desc = ""
    base = os.path.basename(path)
    return desc or (base[:-4] if base.lower().endswith(".exe") else base)


def leer_windows(own: set[str] | None = None, rows: list[dict] | None = None, vivos: set[str] | None = None) -> tuple[str, ...]:
    """The apps using a microphone right now by the system's record: started and not stopped. own: exe paths of Artemis's
    own processes (lowercase); vivos: exe paths running now (a record of a program that is gone is stale)."""
    rows = _registro() if rows is None else rows
    now = [r for r in rows if r["start"] and not r["stop"]]
    if not now:
        return ()
    if any(not r["empaquetada"] for r in now):
        if own is None:
            own = _rutas(_own_pids())
        if vivos is None:
            import proc_win
            bases = {os.path.basename(r["clave"].replace("#", "\\")).lower() for r in now if not r["empaquetada"]}
            vivos = _rutas(p for p, _pp, exe in proc_win.processes() if exe.lower() in bases)
    apps = []
    for r in now:
        if not r["empaquetada"]:
            path = r["clave"].replace("#", "\\").lower()
            if path in (own or set()) or path not in (vivos or set()):
                continue
        name = _nombre_win(r)
        if name and name not in apps:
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
