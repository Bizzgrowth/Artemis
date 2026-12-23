"""Aura's fast browser bridge: the tool `navegador` (extension + native host, see browser_ext/README.md).

One socket per connected browser: $AURA_BROWSER_DIR (default $XDG_RUNTIME_DIR)/aura-browser-<browser>-<pid>.sock,
served by browser_host.py, which each browser starts for its extension. One JSON line per request/answer, at most
TIMEOUT s per command. Several browsers at once: the command goes to the one named (navegador=firefox, or a tab
like "brave:12"), else the one whose window is in front, else the last used. available() is False when no
extension is connected: then she keeps using the AT-SPI tools.
Windows: the host listens on 127.0.0.1 and leaves aura-browser-<browser>-<pid>.port ({port, token}, readable only by
this user) in %LOCALAPPDATA%\\Aura\\run; every request carries the token (see browser_host.py).
"""

from __future__ import annotations

<<<<<<< nuestro
import base64
=======
import contextlib
>>>>>>> linux
import glob
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
<<<<<<< nuestro
import uuid
from pathlib import Path

import rutas  # noqa: E402

WINDOWS = sys.platform == "win32"
TIMEOUT = 3.0
LONG = 10.0  # commands that wait for the page to be ready (status complete + quiet DOM, up to 7 s)
CLICK = 24.0  # a click that starts a download: the extension waits up to 7 s for the page, then up to 15 s for the
#               file (Windows scans it before the browser says «complete»: seconds on a busy PC). With LONG Aura gave up
#               first and blamed the page («no respondió») while the file was still arriving (banco, 20/12).
=======
import unicodedata
from pathlib import Path

import manos

TIMEOUT = 3.0
LONG = 16.0  # commands that wait for the page to be ready (status complete + quiet DOM, up to 7 s) and look at it
>>>>>>> linux
_AV_TTL = 2.0
_av = [0.0, False]
_labels: dict[int, str] = {}  # element number -> its name, from what the pages said (for the approvals)
_facts: dict[int, tuple] = {}  # element number -> (role, {pw, otp, pago, login}) from what the pages said
UPLOAD_MAX = 25 << 20  # subir: biggest file handed to a page
CHUNK = 700_000  # base64 characters per piece (a native message to the browser is at most 1 MB)
_lock = threading.Lock()
_last = [""]  # sock of the browser used last (fallback when no window tells which one is in front)
_H_TTL = 1.5
_hosts: list = [0.0, []]


def run_dir() -> str:
    d = os.environ.get("AURA_BROWSER_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    return d if d and os.path.isdir(d) else str(rutas.RUN)


def _call_tcp(cmd: str, args: dict | None, timeout: float, sock: str | None) -> dict:
    """Windows: call() over 127.0.0.1; `sock` is the host's .port file (port + token)."""
    t0 = time.monotonic()
    s = None
    try:
        info_path = sock or (hosts() or [{"sock": os.path.join(run_dir(), "none.port")}])[0]["sock"]
        with open(info_path, encoding="utf-8") as f:
            info = json.load(f)
        s = socket.create_connection(("127.0.0.1", int(info["port"])), timeout=timeout)
        s.sendall((json.dumps({"token": str(info.get("token") or ""), "cmd": cmd, "args": args or {},
                               "timeout": max(timeout - 0.4, 1.0)}, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf:
            left = timeout - (time.monotonic() - t0)
            if left <= 0:
                raise TimeoutError
            s.settimeout(left)
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
    except (OSError, ValueError, TimeoutError, KeyError, TypeError) as exc:
        return {"ok": False, "error": f"sin conexión con el navegador ({type(exc).__name__})"}
    finally:
        if s is not None:
            s.close()


REPETIBLES = {"tabs", "images", "read", "avisos", "seen", "red", "ping", "find", "download", "dlstate"}  # doing them twice harms nothing
_pid_de: dict[str, int] = {}  # a host's socket -> its browser's process


def _vuelve(sock: str, secs: float = 5.0) -> str:
    """The new socket of the browser that had this one: its extension died and comes back (content.js «hilo»), or ""."""
    pid, end = _pid_de.get(sock) or 0, time.monotonic() + secs
    while pid and time.monotonic() < end:
        new = next((h["sock"] for h in hosts(True) if h["pid"] == pid and h["sock"] != sock), "")
        if new:
            return new
        if os.path.isdir("/proc/self") and not os.path.exists(f"/proc/{pid}"):  # the browser itself was closed
            break
        time.sleep(0.1)
    return ""


def call(cmd: str, args: dict | None = None, timeout: float = TIMEOUT, sock: str | None = None) -> dict:
<<<<<<< nuestro
    """-> {"ok": bool, "data"?: ..., "error"?: str}. Never raises. sock = a host's socket (see hosts())."""
    if WINDOWS:
        return _call_tcp(cmd, args, timeout, sock)
=======
    """-> {"ok": bool, "data"?: ..., "error"?: str}. Never raises. sock = a host's socket (see hosts()). If the extension
    dies in between it is waited for: what was not sent, or can be done twice, is asked again; the rest is told."""
    if cmd == "host_ping":
        return _call(cmd, args, timeout, sock)
    sock = sock or (hosts() or [{"sock": os.path.join(run_dir(), "none.sock")}])[0]["sock"]
    r = _call(cmd, args, timeout, sock)
    corte = r.pop("corte", "")
    if not corte or not (new := _vuelve(sock)):
        return r
    if corte == "antes" or cmd in REPETIBLES or cmd == "media" and str((args or {}).get("op")) in ("estado", "pause", "play"):
        r = _call(cmd, args, timeout, new)
        r.pop("corte", None)
        return r
    return {"ok": False, "error": "la extensión del navegador se reinició a mitad: mira si llegó a hacerse antes de repetirlo"}


def _call(cmd: str, args: dict | None, timeout: float, sock: str | None) -> dict:
>>>>>>> linux
    t0 = time.monotonic()
    s, corte = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM), "antes"
    try:
        s.settimeout(timeout)
        s.connect(sock)
        corte = "durante"
        s.sendall((json.dumps({"cmd": cmd, "args": args or {}, "timeout": max(timeout - 0.4, 1.0)}, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf:
            left = timeout - (time.monotonic() - t0)
            if left <= 0:
                raise TimeoutError
            s.settimeout(left)
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
    except (OSError, ValueError, TimeoutError) as exc:
        return {"ok": False, "error": f"sin conexión con el navegador ({type(exc).__name__})", "corte": "" if isinstance(exc, TimeoutError) else corte}
    finally:
        s.close()


def hosts(fresh: bool = False) -> list[dict]:
    """Every connected browser: [{sock, browser, label, pid, pids, host, since}], cached 1.5 s. A socket nobody
    answers on (the browser died) is deleted. label = browser name, plus #pid when two have the same name."""
    now = time.monotonic()
    with _lock:
        if not fresh and now - _hosts[0] < _H_TTL:
            return list(_hosts[1])
    out = []
    legacy = os.path.join(run_dir(), "aura-browser.sock")  # a host from before the multi-browser layout
    pattern = "aura-browser-*-*.port" if WINDOWS else "aura-browser-*-*.sock"  # Windows: port + token files
    for p in sorted(glob.glob(os.path.join(run_dir(), pattern))) + ([legacy] if os.path.exists(legacy) else []):
        try:
            if not WINDOWS and os.stat(p).st_uid != os.getuid():  # Windows: the file's DACL is this user's only
                continue
        except OSError:
            continue
        if WINDOWS and not _host_alive(p):  # its host is gone (the port may belong to someone else by now)
            try:
                os.unlink(p)
            except OSError:
                pass
            continue
        r = call("host_ping", timeout=0.6, sock=p)
        if not r.get("ok") and "Timeout" in str(r.get("error")):  # a busy machine, not a dead host: ask once more
            r = call("host_ping", timeout=2.0, sock=p)
        if r.get("ok") and isinstance(r.get("data"), dict):
            d = r["data"]
            _pid_de[p] = d.get("pid") or 0
            out.append({"sock": p, "browser": d.get("browser") or "browser", "pid": d.get("pid") or 0,
                        "pids": d.get("pids") or [], "host": d.get("host"), "since": d.get("since") or 0})
        elif "ConnectionRefused" in str(r.get("error")) or "FileNotFound" in str(r.get("error")):
            try:
                os.unlink(p)
            except OSError:
                pass
        elif "Timeout" in str(r.get("error")):  # it is there and slow (the whole machine is busy): not gone
            out += [{k: v for k, v in h.items() if k != "label"} for h in _hosts[1] if h["sock"] == p]
    for h in out:
        if h["sock"] not in _checked:
            _checked.add(h["sock"])
            threading.Thread(target=_auto_update, args=(h["sock"], h["browser"]), daemon=True).start()
    cnt: dict[str, int] = {}
    for h in out:
        cnt[h["browser"]] = cnt.get(h["browser"], 0) + 1
    for h in out:
        h["label"] = h["browser"] if cnt[h["browser"]] == 1 else f"{h['browser']}#{h['pid']}"
    with _lock:
        _hosts[0], _hosts[1] = now, out
        _vistos.update({h["pid"]: now for h in out if h["pid"]})
    return list(out)


_vistos: dict[int, float] = {}  # a browser's process -> when its extension last answered


def _volviendo() -> None:
    """A browser that is open and whose extension answered moments ago is coming back (it died: 22/12, Brave): half a
    second of waiting, not the slow reading without extension. Once: if it does not come, it was removed."""
    hs = {h["pid"] for h in hosts()}
    for pid in [p for p in list(_vistos) if p not in hs]:
        if time.monotonic() - _vistos[pid] < 12 and os.path.exists(f"/proc/{pid}"):
            end = time.monotonic() + 3
            while time.monotonic() < end and not any(h["pid"] == pid for h in hosts(True)):
                time.sleep(0.1)
        if not any(h["pid"] == pid for h in hosts()):
            _vistos.pop(pid, None)


_checked: set = set()
_reloaded: set = set()  # (browser, version) already told to reload: a store copy comes back with the same version


def _host_alive(port_file: str) -> bool:
    """Windows: is the host that wrote this .port file still running? (unreadable = let call() decide)"""
    try:
        with open(port_file, encoding="utf-8") as f:
            pid = int(json.load(f).get("pid") or 0)
        import proc_win
        return not pid or proc_win.alive(pid)
    except (OSError, ValueError, TypeError, AttributeError):
        return True


def disk_version() -> str:
    try:
        return json.loads((Path(__file__).resolve().parent / "browser_ext" / "manifest.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        return ""


def _vt(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3])


def _auto_update(sock: str, browser: str = "") -> None:
    """A browser runs an older copy of the extension than the one on disk: it reloads itself (no
    brave://extensions click). A copy too old to know «reload» is only logged: reload it once by hand.
    Once per browser and version: a copy installed from a store reloads into the same version (the store updates it),
    and asking again on every reconnection would reload it forever."""
    want = disk_version()
    r = call("ping", timeout=2.0, sock=sock)
    have = str((r.get("data") or {}).get("v") or "") if r.get("ok") else ""
    if not want or not have or _vt(have) >= _vt(want) or (browser, have) in _reloaded:
        return
    _reloaded.add((browser, have))
    rr = call("reload", timeout=2.0, sock=sock)
    print(f"navegador: extensión {have} → {want}: " + ("recargada sola" if rr.get("ok") else
          "es demasiado vieja para recargarse sola; recárgala una vez a mano"), file=sys.stderr, flush=True)


def st_activa(title: str) -> int:
    """The window in front, when it is the one just brought there (its name carries the tab's title)."""
    import system_tools as st
    try:
        return st.on_main(lambda: (lambda x: x if x and title[:40] in (st.by_xid(x).get_name() or "") else 0)(st.active_xid())) or 0
    except Exception:  # noqa: BLE001
        return 0


def video(xid: int, op: str = "estado") -> str:
    """What the extension says of the video in the tab this very window shows («vídeo: sonando 2:37…», with «pantalla
    completa» when it is), or "" (no extension there, no video). op=armar: the next real key puts it in full screen."""
    try:
        import browser_map as bm
        t = next((w for w in bm.ventanas() if w["xid"] == xid), None)
        e = bm.por_extension(t) if t else None
        if not e or e[1].get("tab") is None:
            return ""
        r = call("media", {"op": op, "tab": e[1]["tab"]}, sock=e[0]["sock"], timeout=2.0)
    except Exception:  # noqa: BLE001
        return ""
    s = str((r.get("data") or {}).get("text") or "") if r.get("ok") else ""
    return s if s.startswith("vídeo") else ""


def _fullscreen(base: dict, sock, tag: str) -> dict:
    """The video in full screen, as he would do it: the window in front (a full screen nobody sees is nothing,
    20/12), then the page's own way; a browser wants a REAL gesture for it, so if the page could not, the
    player's key (f) is pressed for real on that window and the result is checked, never assumed."""
    act = call("activate", {**base, "al_frente": "si"}, sock=sock)
    if not act.get("ok"):
        return _fail(act.get("error"))
    title = str((act.get("data") or {}).get("title") or "")
    r = call("media", {"op": "pantalla_completa", "valor": "si", **base}, sock=sock)
    if r.get("ok"):
        return {"text": tag + str((r.get("data") or {}).get("text") or ""), "ok": True}
    if "gesto" not in str(r.get("error")):
        return _fail(r.get("error"))
    try:
        import desktop
        x = st_activa(title)
        d = desktop.pantalla_completa_video({"ventana": hex(x)} if x else {"ventana": title[:60]} if title else {})
    except Exception as exc:  # noqa: BLE001
        return _fail(f"no pude pulsar la tecla de pantalla completa: {exc}")
    st = call("media", {"op": "estado", **base}, sock=sock)
    line = str((st.get("data") or {}).get("text") or "")
    ok = bool(d.get("ok"))
    return {"text": tag + str(d.get("text") or "") + (f" → {line}" if line else ""), "ok": ok}


def available(fresh: bool = False) -> bool:
    """True when at least one browser's extension is connected (cached: cheap to ask on every model call)."""
    now = time.monotonic()
    with _lock:
        if not fresh and now - _av[0] < _AV_TTL:
            return bool(_av[1])
    ok = bool(hosts(fresh=True))
    with _lock:
        _av[0], _av[1] = now, ok
    return ok


# ------------------------------------------------------------------ which browser

ALIASES = {"chrome": "chrome", "google-chrome": "chrome", "googlechrome": "chrome", "brave": "brave",
           "brave-browser": "brave", "firefox": "firefox", "ff": "firefox", "mozilla": "firefox", "edge": "edge",
           "msedge": "edge", "microsoft-edge": "edge", "chromium": "chromium", "vivaldi": "vivaldi", "opera": "opera",
           "librewolf": "librewolf", "safari": "safari"}
CLASSES = {"brave": "brave", "chrome": "google-chrome|chrome", "chromium": "chromium", "edge": "edge",
           "vivaldi": "vivaldi", "opera": "opera", "firefox": "firefox|navigator", "librewolf": "librewolf"}


def _x(*cmd: str) -> str:
    try:
        with manos.mias() if cmd[1:2] in (("mousemove",), ("click",)) else contextlib.nullcontext():
            return subprocess.run(cmd, capture_output=True, text=True, timeout=0.6).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def front_window() -> tuple[int, str]:
    """(pid, WM_CLASS lowercased) of the window in front on this DISPLAY; (0, "") if unknown. Read only.
    Windows: (pid, its executable name lowercased: chrome.exe, msedge.exe, brave.exe, firefox.exe...)."""
    if WINDOWS:
        try:
            import proc_win
            pid = proc_win.foreground_pid()
            exe = next((e for p, _pp, e in proc_win.processes() if p == pid), "") if pid else ""
            return pid, exe.lower()
        except Exception:  # noqa: BLE001
            return 0, ""
    win = ""
    m = re.search(r"(0x[0-9a-f]+)", _x("xprop", "-root", "_NET_ACTIVE_WINDOW"))
    if m and m.group(1) != "0x0":
        win = m.group(1)
    else:  # no window manager asking: the focused window
        m = re.search(r"(\d+)", _x("xdotool", "getwindowfocus"))
        win = hex(int(m.group(1))) if m else ""
    for _ in range(6):  # a focused child window: climb to the one that has the pid
        if not win:
            break
        out = _x("xprop", "-id", win, "_NET_WM_PID", "WM_CLASS")
        pid = re.search(r"_NET_WM_PID\(CARDINAL\) = (\d+)", out)
        cls = re.search(r"WM_CLASS\(STRING\) = (.*)", out)
        if pid:
            return int(pid.group(1)), (cls.group(1).lower() if cls else "")
        par = re.search(r"Parent window id: (0x[0-9a-f]+)", _x("xwininfo", "-id", win, "-tree"))
        win = par.group(1) if par and par.group(1) != "0x0" else ""
    return 0, ""


_clic_real_no = [""]  # why the last click was not the real mouse's (tests, logs)


def _al_frente(h: dict, tab, hs: list[dict]) -> bool:
    """The window of that tab in front, checked. The extension asks for it; a browser the window manager does not listen
    to (Firefox) is brought by the window manager itself."""
    r = call("mostrar", {"tab": tab}, sock=h["sock"])
    if not shutil.which("xdotool"):
        return bool(r.get("ok"))

    def ya(s: float) -> bool:
        end = time.monotonic() + s
        while time.monotonic() < end:
            if (_front_host(hs) or {}).get("sock") == h["sock"]:
                return True
            time.sleep(0.06)
        return False
    if ya(0.35):
        return True
    title = str((r.get("data") or {}).get("title") or "").strip()
    for pid in [h.get("pid"), *(h.get("pids") or [])]:
        wins = _x("xdotool", "search", "--onlyvisible", "--pid", str(pid)).split() if pid else []
        names = {w: _x("xdotool", "getwindowname", w).strip() for w in wins[:12]}
        best = next((w for w, nm in names.items() if title and title in nm), None) or next((w for w, nm in names.items() if nm), None)
        if best:
            _x("xdotool", "windowactivate", best)
            return ya(0.6)
    return False


def _clic_real(n: int, a: dict, base: dict, sock: str, h: dict, hs: list[dict]) -> dict | None:
    """A click with the real mouse on element n, when its browser is the window in front: the pointer goes to the
    element, the page confirms (with a trusted pointer event) that it is over THAT element, and only then it clicks.
    The pointer goes back where it was. None: not possible here (browser behind, no X, element not under the pointer):
    the caller clicks with page events, as always. AURA_CLIC_REAL=0 turns it off."""
    def no(why: str) -> None:
        _clic_real_no[0] = why
        return None

    if os.environ.get("AURA_CLIC_REAL", "1") == "0" or not shutil.which("xdotool"):
        return no("apagado o sin xdotool")
    if n >= 1000:  # inside a page of the page: its place on screen is not known here
        return no("está en un marco")
    fh = _front_host(hs)
    if not fh or fh.get("sock") != h.get("sock"):
        return no(f"delante está otra ventana ({fh and fh.get('browser')})")  # behind: a real click would bring it forward (never steal the front)
    r = call("aim", {"n": n, **_esp(n), **base}, sock=sock)
    d = r.get("data") or {}
    if not r.get("ok") or not d.get("visible"):
        return no(f"aim: {r.get('error') or d}")
    g = dict(re.findall(r"(\w+)=(\d+)", _x("xdotool", "getactivewindow", "getwindowgeometry", "--shell")))
    if not all(k in g for k in ("X", "Y", "WIDTH", "HEIGHT")):
        return no("sin geometría de la ventana")
    dpr = float(d.get("dpr") or 1)
    # the page is the bottom-right block of the window (tabs and toolbar above, an optional side bar at the left)
    left = int(g["X"]) + int(g["WIDTH"]) - round(float(d["iw"]) * dpr)
    top = int(g["Y"]) + int(g["HEIGHT"]) - round(float(d["ih"]) * dpr)
    if isinstance(d.get("mx"), (int, float)) and isinstance(d.get("my"), (int, float)):  # Firefox says where its page is
        left, top = round(d["mx"] * dpr), round(d["my"] * dpr)
    sx, sy = left + round(float(d["x"]) * dpr), top + round(float(d["y"]) * dpr)
    manos.ceder()  # he is using the mouse: not while his hand moves
    was = dict(re.findall(r"(\w+)=(\d+)", _x("xdotool", "getmouselocation", "--shell")))
    try:
        _x("xdotool", "mousemove", "--sync", str(sx - 1), str(sy), "mousemove", "--sync", str(sx), str(sy))
        time.sleep(0.03)
        u = call("under", {"n": n, **_esp(n), **base}, sock=sock)
        if not (u.get("ok") and (u.get("data") or {}).get("on")):
            return no(f"el puntero en {sx},{sy} no quedó sobre el elemento (ventana {g}, página {d})")
        since = int(time.time() * 1000) - 20
        modo = str(a.get("modo") or "")
        if modo == "encima":
            time.sleep(0.4)
        elif modo == "derecho":
            _x("xdotool", "click", "3")
        elif _is_true(a.get("doble")):
            _x("xdotool", "click", "--repeat", "2", "--delay", "80", "1")
        else:
            _x("xdotool", "click", "1")
        r = call("landed", {"n": n, "doble": str(a.get("doble") or ""), "modo": modo, "since": since,
                            "vista": str(a.get("vista") or ""), **base}, timeout=LONG, sock=sock)
        _clic_real_no[0] = ""
        if r.get("ok") and isinstance(r.get("data"), dict):
            r["data"]["real"] = True
        return r
    finally:
        if "X" in was and "Y" in was and time.monotonic() - manos.raton_at > manos.QUIETO_S:
            with contextlib.suppress(OSError), manos.mias():  # back where it was, without waiting for it
                subprocess.Popen(["xdotool", "mousemove", was["X"], was["Y"]], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)


def _front_host(hs: list[dict]) -> dict | None:
    pid, cls = front_window()
    if not pid and not cls:
        return None
    for h in hs:
        if pid and (pid == h["pid"] or pid in h["pids"]):
            return h
    for h in hs:
        if cls and re.search(CLASSES.get(h["browser"], re.escape(h["browser"])), cls):
            return h
    return None


# ------------------------------------------------------------------ private windows (incognito / InPrivate)
SAFE_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", re.I)  # never handed to a program she starts


def _private_flag(browser: str) -> str:
    return {"firefox": "--private-window", "librewolf": "--private-window", "edge": "--inprivate",
            "opera": "--private"}.get(browser, "--incognito")


def _profile_args(cmdline: str) -> list[str] | None:
    """The options that say which profile a running browser uses; None = it uses one of its own and it cannot be read.
    Without them the window would open in ANOTHER browser session. cmdline: its arguments joined by NUL (Linux
    /proc/N/cmdline; Windows CommandLineToArgvW); Chromium on Linux rewrites it as one string joined by spaces."""
    parts = [x for x in cmdline.split("\0") if x]
    keep: list[str] = []
    for key in ("--user-data-dir", "--profile-directory"):
        for x in parts:
            if len(parts) > 1:
                if x.startswith(key + "="):
                    keep.append(x)
                continue
            m = re.search(re.escape(key) + r"=(.*?)(?= --[a-z]|\s*$)", x)
            if not m:
                continue
            v = m.group(1).strip()
            while key == "--user-data-dir" and v and not os.path.isdir(v):  # an address may follow it
                v = v.rpartition(" ")[0]
            if not v:
                return None
            keep.append(f"{key}={v}")
    for i, x in enumerate(parts[:-1]):
        if x in ("-profile", "--profile", "-P"):
            keep += [x, parts[i + 1]]
    return keep


<<<<<<< nuestro
def _browser_cmd(pid: int) -> tuple[str, str] | None:
    """(its program, its arguments joined by NUL) of a running browser, read only; None if it cannot be read."""
    if WINDOWS:
        import proc_win
        argv, exe = proc_win.cmdline(pid), proc_win.exe_path(pid)
        return (exe, "\0".join(argv)) if argv is not None and exe else None
    try:
        return (os.path.realpath(f"/proc/{pid}/exe"),
                open(f"/proc/{pid}/cmdline", encoding="utf-8", errors="replace").read())
    except OSError:
        return None


def _abrir_privada(h: dict, url: str) -> dict:
    """A private window of that browser (the way its own menu does it: its program with the private option, on the
    same profile). The extension does not enter it: from there on, elementos / pulsar / escribir / leer / boveda."""
    import desktop
    import system_tools as st
    got = _browser_cmd(int(h.get("pid") or 0))
    if got is None:
        return _fail("No encontré el programa de ese navegador.")
    exe, cmdline = got
    keep = _profile_args(cmdline)
    if keep is None:
        return _fail("Ese navegador usa un perfil propio que no pude leer: no abrí nada.")
    if url and not re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", url, re.I):  # «tienda.com», «localhost:8080/x»
        url = ("http://" if re.match(r"(localhost|127(\.\d+){3})(:|/|$)", url, re.I) else "https://") + url
    if url and not re.match(r"https?://", url, re.I):
        return _fail("Solo abro direcciones http o https.")

    def wins():
        return {w.get_xid(): w.get_name() for w in st.windows() if st.is_browser_proc(w.get_pid())}

    before = st.on_main(wins) or {}
    env = {k: v for k, v in os.environ.items() if not SAFE_ENV.search(k)}
    try:
        if WINDOWS:
            subprocess.Popen([exe, *keep, _private_flag(h["browser"]), *([url] if url else [])], env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        else:
            subprocess.Popen([exe, *keep, _private_flag(h["browser"]), *([url] if url else [])], env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    except OSError as exc:
        return _fail(f"No pude abrirla: {type(exc).__name__}")
    t0 = time.monotonic()
    while time.monotonic() < t0 + 8:
        time.sleep(0.15)
        now = st.on_main(wins) or {}
        new = {x: n for x, n in now.items() if x not in before}
        # a private window of this browser already open: the browser puts the page in it as a new tab
        old = [x for x in now if x in _privadas and x in before and (now[x] != before[x] or not url)]
        if new or (old and time.monotonic() - t0 > 1.0):
            xid = next(iter(new)) if new else old[0]
            desktop.set_target(xid)
            st.activate_verified(xid)
            _privadas.add(xid)
            what = "Abrí una ventana privada" if new else "Abrí una pestaña en la ventana privada que ya estaba"
            return {"text": f"{what} de {h['browser']} (xid {xid:#x})" + (f" en {url}" if url else "")
                    + ". Ahí no entra navegador: usa elementos, pulsar, escribir, leer y boveda con ventana="
                    + hex(xid) + ".", "ok": True}
    return _fail("Lancé la ventana privada pero no la veo todavía: mira ventanas.")


_privadas: set[int] = set()  # private windows she opened: their window ids


def privada(xid: int = 0) -> bool:
    """Is this browser window (default: the one in front) one the extension cannot see: a private one?
    The front window belongs to the browser, and the browser says none of the windows it lets us see has the focus."""
=======
def privada(xid: int = 0) -> bool:
    """Is this browser window (default: the one in front) a private one?"""
>>>>>>> linux
    try:
        import browser_map as bm
        import system_tools as st
<<<<<<< nuestro
        act = st.on_main(st.active_xid)
        xid = xid or act
        if xid in _privadas:
            return True
        if not xid or xid != act:
            return False
        pid = st.on_main(lambda: (lambda w: w.get_pid() if w is not None else 0)(st.by_xid(xid)))
    except Exception:  # noqa: BLE001
        return False
    h = next((x for x in hosts() if pid and (pid == x["pid"] or pid in x["pids"])), None)
    if h is None:
        return False
    r = call("front", {}, timeout=1.0, sock=h["sock"])
    d = r.get("data")
    if r.get("ok") and isinstance(d, dict) and d.get("focused") is False:
        time.sleep(0.15)  # the browser learns of a focus change a moment later than the system
        r = call("front", {}, timeout=1.0, sock=h["sock"])
        return bool(r.get("ok") and (r.get("data") or {}).get("focused") is False)
    return False
=======
        xid = xid or st.on_main(st.active_xid)
        bm.asegurar()
        return bool(bm.privada(xid))
    except Exception:  # noqa: BLE001
        return False
>>>>>>> linux


def pick(browser: str = "", tab=None) -> tuple[dict | None, str, list[dict]]:
    """-> (host, error, all hosts). Order: the browser named (navegador=... or 'brave:12' in tab), the one whose
    window is in front, the last one used, the newest connection."""
    hs = hosts()
    if not hs:
        return None, "ningún navegador conectado (¿extensión instalada y navegador abierto?)", hs
    want = str(browser or "").strip().lower()
    if not want and isinstance(tab, str) and ":" in tab:
        want = tab.rsplit(":", 1)[0].lower()
    if want:
        w = ALIASES.get(want, want)
        for h in hs:
            if want == h["label"].lower() or w == h["browser"] or want == h["browser"]:
                _last[0] = h["sock"]
                return h, "", hs
        return None, f"el navegador '{want}' no está conectado. Conectados: {', '.join(h['label'] for h in hs)}", hs
    if len(hs) == 1:
        _last[0] = hs[0]["sock"]
        return hs[0], "", hs
    h = _front_host(hs) or next((x for x in hs if x["sock"] == _last[0]), None) or max(hs, key=lambda x: x["since"])
    _last[0] = h["sock"]
    return h, "", hs


def _tab_id(tab):
    """'brave:12' -> '12'."""
    return tab.rsplit(":", 1)[1] if isinstance(tab, str) and ":" in tab else tab


# ------------------------------------------------------------------ approvals

def _is_true(v) -> bool:
    return str(v or "").strip().lower() in ("si", "sí", "true", "1", "yes")


def categoria(args: dict) -> str:
    """Approval category of one navegador call. The risk comes from DOM facts that `leer` marks on the element
    ([pw] [otp] secret field, [pago] card field, [login]/[pago] on a submit of such a form), never from label words
    alone: a link called "Página del Pin" asks nothing. Send/delete labels still decide through tasks.classify."""
    a = args or {}
    acc = str(a.get("accion") or "leer").strip().lower().replace("ñ", "n")
    if acc in ("pestanas", "leer", "avisos", "imagenes", "red", "esperar", ""):
        return "lectura"
    if acc == "pasos":  # the most delicate of its steps decides
        import tasks
        cs = [categoria(p) for p in _lista_pasos(a)[0]] or ["interfaz"]
        return max(cs, key=lambda c: tasks.CATEGORIES.get(c, tasks.CATEGORIES["desconocida"])[1:4][::-1])
    if acc == "cerrar_pestana":
        return "apps"
    if acc == "descargar":
        return "descarga"
    if acc == "subir":  # one of his files goes to the site
        return "enviar"
    if acc == "rellenar":  # passwords/cards are refused there (they go through escribir n=, with their facts)
        return "enviar" if _is_true(a.get("enter")) else "escribir"
    if acc == "media":
        return "lectura" if str(a.get("op") or "estado").lower() in ("estado", "") else "media"
<<<<<<< nuestro
    label, role, fl = str(a.get("en") or ""), "", set()  # en= (by visible text): the extension refuses sensitive ones
    try:
        n = int(a.get("n"))
        label = _labels.get(n) or ""
=======
    label, role, fl = "", "", set()
    n = _numero(a.get("n"))
    if n is None and a.get("n") not in (None, ""):
        n, label = _por_nombre(str(a.get("n")), acc), str(a.get("n"))
    if n is not None:
        label = _labels.get(n) or label
>>>>>>> linux
        role, fl = _facts.get(n, ("", set()))
    if acc in ("pulsar", "escribir", "tecla"):
<<<<<<< nuestro
        if acc == "pulsar" and fl == {"login"} and _entrando():
            return "boveda_cuenta"  # «Entrar» right after she filled his saved account on this same site
=======
        if _leido[0] == "ax" and acc != "tecla":  # read by accessibility: the same rules as desktop's own tools
            try:
                import desktop
                import tasks
                rec = desktop._elements.get(n) or {}
                if str(getattr(rec.get("role"), "value_nick", "")) == "password-text":
                    return "credenciales"
                return tasks.classify(acc, {"id": n, "enter": a.get("enter")}, rec.get("name") or "")
            except Exception:  # noqa: BLE001
                return "desconocida"
>>>>>>> linux
        if acc != "tecla":
            if fl & {"pago"}:
                return "dinero"
            if fl & {"pw", "otp", "login"}:
                return "credenciales"
            if acc == "pulsar" and role == "link":
                return "interfaz"  # plain links never ask
        try:
            import tasks
            if acc == "pulsar":
                cat = tasks.classify("pulsar", a, label)
            elif acc == "escribir":
                cat = tasks.classify("escribir", {"enter": a.get("enter")}, label)
            else:
                cat = tasks.classify("teclas", {"teclas": a.get("tecla")}, label)
            # money / credentials are decided by facts above, not by the label words
            return "interfaz" if cat in ("dinero", "credenciales") else cat
        except Exception:  # noqa: BLE001
            return "escribir" if acc == "escribir" else "interfaz"
    return "interfaz"  # ir_pestana, abrir, desplazar


def _entrando() -> bool:
    try:
        import boveda
        return boveda.entrando(_page[0])
    except Exception:  # noqa: BLE001
        return False


# ------------------------------------------------------------------ the tool

_page = [""]  # host of the page the numbers of the last leer belong to
_ROLES = {"input", "select", "checkbox", "radio", "file", "textbox", "searchbox", "combobox", "spinbutton", "slider",
          "switch", "button", "link"}


<<<<<<< nuestro
def _learn(text: str) -> None:
    """Element numbers are stable while a page lives: what each one is named and its DOM facts are remembered from
    every reply that lists elements (read, search, ambiguity, refusals), not only from the last read."""
    if len(_labels) > 5000:
        _labels.clear()
        _facts.clear()
    m = re.match(r".* \| ([^\s/|:]+)(?::\d+)?(?:/[^|]*)? \| scroll \d+%", text.split("\n", 1)[0])
    if m:
        _page[0] = m.group(1).lower()
    for m in re.finditer(r'(?m)(?:^|; |botones: |[✓✗] )(\d+)(?: \[\w+\])? (?:[\w:]+ )?"([^"]*)"', text):
=======
MODO = ["normal"]  # manual | normal | auto: the engine writes it before each call (the steps of `pasos` obey it)
_tab_de = [""]     # "browser:id" of the tab the last action ended in


def _numero(v) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _plano(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", s).split())


CAMPO = {"input", "select", "textbox", "combobox", "searchbox"}


def _por_nombre(q: str, acc: str) -> int | None:
    """The number of the element with that visible name in what was read last; None: none, or several."""
    w = _plano(q)
    hit = [n for n, lb in _labels.items() if w and _plano(lb) == w
           and (acc != "escribir" or _facts.get(n, ("input",))[0] in CAMPO)]
    return hit[0] if len(hit) == 1 else None


def _esp(n: int) -> dict:
    """What element n was when it was read: the page checks it is still that one."""
    return {"esp": _labels[n]} if _labels.get(n) else {}


def _lista_pasos(a: dict) -> tuple[list[dict], str]:
    """The steps of accion=pasos: a list or its JSON text -> (steps, why not)."""
    ps = a.get("pasos")
    if isinstance(ps, str):
        try:
            ps = json.loads(ps)
        except ValueError:
            return [], "pasos debe ser una lista JSON: [{\"accion\":\"escribir\",\"n\":\"Buscar\",\"texto\":\"…\",\"enter\":\"si\"},…]"
    if not isinstance(ps, list) or not ps or not all(isinstance(p, dict) for p in ps):
        return [], "Falta pasos: una lista de acciones."
    out = []
    for p in ps[:15]:
        p = {**{k: a[k] for k in ("tab", "navegador", "privada", "ventana") if a.get(k) not in (None, "")}, **p}
        p.setdefault("accion", "escribir" if "texto" in p else "tecla" if "tecla" in p else "abrir" if "url" in p else "pulsar")
        out.append(p)
    if any(str(p["accion"]).lower() == "pasos" for p in out):
        return [], "Un paso no puede tener pasos."
    return out, ""


def _pasos(a: dict) -> dict:
    """Several actions in one call: they stop at the first one that fails, or that needs his permission and did not
    have it when the whole was approved."""
    import tasks
    ps, why = _lista_pasos(a)
    if why:
        return _fail(why)
    dada = categoria(a)  # what the approval of this call covered
    hechos, r = [], {}
    for i, p in enumerate(ps, 1):
        if i > 1 and _tab_de[0] and p.get("tab") in (None, "") and str(p["accion"]).lower() != "abrir" and _leido[0] != "ax":
            p["tab"] = _tab_de[0]  # he may look at another tab meanwhile: the steps go on where they began
        cat = categoria(p)
        row = tasks.CATEGORIES.get(cat, tasks.CATEGORIES["desconocida"])
        if cat != dada and row[1 + tasks.MODES.index(MODO[0] if MODO[0] in tasks.MODES else "manual")]:
            r = _fail(f"este paso necesita permiso ({row[0]}): hazlo aparte, en su propia llamada")
        else:
            r = navegador({**p, "vista": "" if i == len(ps) else "no"})
        if not r["ok"]:
            antes = "; ".join(hechos)
            return {**r, "text": f"Hice {i - 1} de {len(ps)} pasos{': ' + antes if antes else ''}. Falló el {i}: {r['text']}"}
        hechos.append(r["text"].split("\n", 1)[0][:110])
    return {**r, "text": f"Hice los {len(ps)} pasos: " + "; ".join(hechos[:-1]) + ("; " if hechos[:-1] else "") + r["text"]}


def _learn(text: str, todo: bool = True) -> None:
    """The numbers just told. todo=False: they are added to the ones already known (only what changed)."""
    m = re.match(r"(?:\[[^\]]*\] )?.* \| ([^\s/|:]+)(?::\d+)?(?:/[^|]*)? \| scroll \d+%", text.split("\n", 1)[0])
    if todo:
        _labels.clear()
        _facts.clear()
        _page[0] = m.group(1).lower() if m else ""
    for m in re.finditer(r'(?m)(?:^|; |botones: )(\d+)(?: \[\w+\])? (?:\w+ )?"([^"]*)"', text):
>>>>>>> linux
        _labels[int(m.group(1))] = m.group(2)
    for ln in text.splitlines():  # element lines: "<n> <role>[:type] "name" ... [pw]" (never a line of page text)
        m = re.match(r'(?:[✓✗] )?(\d+) ([a-z]+)(?::\w+)?( "[^"]*")?(.*)$', ln)
        if m and (m.group(3) or m.group(2) in _ROLES):
            tail = m.group(4).split(" =", 1)[0]
            _facts[int(m.group(1))] = (m.group(2), set(re.findall(r"\[(pw|otp|pago|login)\]", tail)))


def _guard(n) -> dict:
    """What Aura knows of element n, for the extension to check it is still that element (and that a sensitive one
    was known, so its approval was asked): _lab, _role, _known."""
    if n is None:
        return {}
    out: dict = {}
    if n in _labels:
        out["_lab"] = _labels[n]
    if n in _facts:
        role, fl = _facts[n]
        out["_role"] = role
        out["_known"] = ",".join(sorted(fl))
    return out


def _campos(v) -> list:
    """rellenar campos: {etiqueta: valor} (dict or JSON), or «Nombre=Ana; País: México» -> [[label, value], ...]."""
    if isinstance(v, str):
        t = v.strip()
        try:
            v = json.loads(t)
        except ValueError:
            v = [re.split(r"\s*[=:]\s*", x.strip(), maxsplit=1) for x in re.split(r"[;\n]", t) if x.strip()]
    items = v.items() if isinstance(v, dict) else v if isinstance(v, list) else []
    out = []
    for it in items:
        if isinstance(it, (list, tuple)) and len(it) == 2:
            k, x = it
        elif isinstance(it, dict) and len(it) == 1:
            k, x = next(iter(it.items()))
        else:
            continue
        x = "si" if x is True else "no" if x is False else "" if x is None else str(x)
        if str(k).strip():
            out.append([str(k).strip(), x])
    return out


def _upload(a: dict, base: dict, n, sock: str) -> dict:
    """subir: the file's bytes go to the extension in pieces, then into the page's file field."""
    path = Path(os.path.expandvars(os.path.expanduser(str(a.get("archivo") or "").strip().strip('"'))))
    if not str(a.get("archivo") or "").strip():
        return {"ok": False, "error": "Falta archivo: la ruta del archivo a subir."}
    if not path.is_file():
        return {"ok": False, "error": f"no existe el archivo {path}"}
    size = path.stat().st_size
    if size > UPLOAD_MAX:
        return {"ok": False, "error": f"{path.name} pesa {size >> 20} MB: subo hasta {UPLOAD_MAX >> 20} MB por aquí"}
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    uid = uuid.uuid4().hex[:12]
    parts = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [""]
    for i, part in enumerate(parts):
        r = call("upchunk", {"id": uid, "i": i, "data": part}, timeout=8.0, sock=sock)
        if not r.get("ok"):
            return r
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return call("upload", {"id": uid, "parts": len(parts), "name": path.name, "mime": mime, "n": n,
                           "en": a.get("en"), **_guard(n), **base}, timeout=LONG + 10, sock=sock)


def _tabs_text(rows: list, front: str = "") -> str:
    out = []
    if front and len({r["_b"] for r in rows}) > 1:
        out.append(f"(al frente: {front}; usa tab=navegador:id)")
    # what sounds and what is active first: with 100+ tabs the cut at 50 must never hide them (she
    # said one tab was playing, the second one was tab 80-something)
    playing = [t for t in rows if t.get("audible") and not t.get("muted")]
    out.append(f"Total {len(rows)} pestañas; suenan ahora {len(playing)}"
               + (": " + "; ".join(f"«{(t.get('title') or '')[:50]}»" for t in playing) if playing else "") + ".")
    rows = sorted(rows, key=lambda t: (not t.get("audible"), not t.get("active")))
    for t in rows[:50]:
        out.append(f"{t['_b']}:{t['id']} {'*' if t.get('active') else ' '}{'(silenciada) ' if t.get('muted') else '♪' if t.get('audible') else ''} "
                   f"w{t.get('w')} {'[privada] ' if t.get('inc') else ''}{t.get('title')} | {t.get('url')}")
    if len(rows) > 50:
        out.append(f"(+{len(rows) - 50} más)")
    return "\n".join(out) or "Sin pestañas."


def _bare(err) -> str:
    """The error text without any 'FALLO:' prefix (the engine adds its own)."""
    return re.sub(r"^(\s*FALLO:\s*)+", "", str(err or "error"))


def _fail(text: str) -> dict:
    return {"text": _bare(text), "ok": False}


_leido = [""]  # who gave the numbers of the last leer: "ext" or "ax" (browser_map.py)


def _quien(v) -> bool | None:
    s = str(v or "").strip().lower()
    return True if _is_true(s) else False if s in ("no", "false", "0") else None


_VACIA = re.compile(r"(about:(blank|newtab|home|privatebrowsing)|[a-z-]+://(newtab|new-tab-page|startpage)/?)$", re.I)


def _por_titulo(q: str, a: dict) -> tuple[str, str]:
    """A tab named by its title or site instead of its id -> (id, why not)."""
    import system_tools as st
    rows = _filas(a)[0]
    toks = st.norm(q).split()
    hit = [r for r in rows if st.norm(r.get("title") or "") == st.norm(q)] or [r for r in rows if toks and all(
        f" {x}" in f" {st.norm(str(r.get('title')) + ' ' + re.sub(r'^[a-z]+://|:[0-9]+', ' ', str(r.get('url'))))}" for x in toks)]
    if len(hit) == 1:
        return f"{hit[0]['_b']}:{hit[0]['id']}", ""
    return "", (f"Hay {len(hit)} pestañas así, di cuál (tab=id):\n" if hit else f"Ninguna pestaña coincide con «{q}». Están:\n") + _tabs_text(hit or rows)


def _pestanas(a: dict) -> dict:
    rows, errs, front, bad = _filas(a)
    if bad:
        return _fail(bad)
    return {"text": _tabs_text(rows, front) + ("\n(sin respuesta: " + "; ".join(errs) + ")" if errs else ""), "ok": True,
            **({"privado": True} if any(r.get("inc") for r in rows) else {})}


def _filas(a: dict) -> tuple[list, list, str, str]:
    """Every tab of every browser window: the extension's, and by accessibility the windows it does not reach."""
    import browser_map as bm
    try:
        ws = bm.asegurar()
    except Exception:  # noqa: BLE001  (no display)
        ws = []
    want, hs = str(a.get("navegador") or "").strip(), hosts()
    if want:
        k = bm._tipo(want.partition("#")[0])
        ws = [w for w in ws if w["kind"] == k]
        hs = [h for h in hs if h["browser"] == k and want.lower() in (h["label"].lower(), *([want.lower()] if "#" not in want else []))]
    pv = _quien(a.get("privada"))
    if not hs and not ws:
        return [], [], "", pick(want)[1]
    fh = _front_host(hs) if len(hs) > 1 else None
    res: dict = {}

    def one(h):
        res[h["sock"]] = call("tabs", sock=h["sock"])
    ths = [threading.Thread(target=one, args=(h,)) for h in hs]
    [t.start() for t in ths]
    [t.join(TIMEOUT) for t in ths]
    rows, errs = [], []
    for h in ([fh] if fh else []) + [x for x in hs if x is not fh]:
        r = res.get(h["sock"]) or {}
        if r.get("ok"):
            rows += [{**t, "_b": h["label"]} for t in (r.get("data") or [])]
        else:
            errs.append(f"{h['label']}: {_bare(r.get('error'))}")
    for t in ws:
        if not t["priv"] and any(res.get(h["sock"], {}).get("ok") for h in bm.hosts_de(t["pid"])):
            if t["priv"] is False and len(bm.hosts_de(t["pid"])) == 1 or bm.por_extension(t):
                continue  # the extension already told them
        elif t["priv"] and bm.por_extension(t):
            continue
        tabs = bm.pestanas_ax(t)
        u = bm.pagina(t).get("url") if t["priv"] or t["front"] else ""
        rows += [{"id": f"v{x['v']}", "_b": t["kind"], "w": hex(t["xid"]), "title": x["title"], "active": x["active"],
                  "url": (u or "") if x["active"] else "", "inc": t["priv"]} for x in tabs]
        if not tabs:
            errs.append(f"{bm.donde(t)}: solo veo «{t['title'][:50]}»")
    if pv is not None:
        rows = [r for r in rows if bool(r.get("inc")) == pv]
    return rows, errs, fh["label"] if fh else "", ""


def _destino(acc: str, a: dict, url: str) -> dict:
    """Which window this call is about -> {"t": window, "ext": (host, its window)} | {} (no windows to see: the
    extension decides) | a result (done without the extension, or impossible)."""
    import browser_map as bm
    pv, vent, nav = _quien(a.get("privada")), str(a.get("ventana") or "").strip().lower(), str(a.get("navegador") or "").strip()
    nueva_v = vent.startswith("nuev")
    if a.get("n") not in (None, "") and _leido[0] == "ax" and not nav and not vent and pv is None:
        t = next((w for w in bm.ventanas() if w["xid"] == bm.ctx.get("xid")), None)
        if t is None:
            return _fail("La ventana que leíste ya no está: vuelve a leer.")
        return _fuera(acc, t, a)  # a number belongs to what was read
    try:
        t, err, ws = bm.elegir(nav, pv, "" if nueva_v else vent, acc == "abrir")
    except Exception:  # noqa: BLE001  (no display)
        return {}
    if not ws and not (acc == "abrir" and (nav or pv is not None or not hosts())):
        return {} if hosts() else _fail("No hay ningún navegador abierto: abrir (con navegador= si nombró uno) lo abre.")
    if acc == "abrir" and (nueva_v or t is None):
        if vent and not nueva_v or nav.lower().startswith("otr") and not ws:
            return _fail(err)
        if nav.lower().startswith("otr") and t is None:
            k = next((x["kind"] for x in bm.instalados() if x["kind"] not in {w["kind"] for w in ws}), "")
            if not k:
                return _fail("No hay otro navegador instalado.")
        else:
            k = bm._tipo(nav) if nav else (t or (bm.elegir()[0] if ws else None) or {}).get("kind") or bm.por_defecto()
        cur = t or next((w for w in ws if w["kind"] == k), None)
        if nueva_v and not pv and cur is not None and not cur["priv"] and (e := bm.por_extension(cur)):
            return {"t": cur, "ext": e}  # windows.create of its own extension: its profile for sure
        dst, priv = _direccion(url), bool(pv) if pv is not None or not (t or {}).get("priv") else True
        # with an address, a browser adds a tab to the private window it already has; a phrase is not an address
        luego = dst[1] or priv and any(w["kind"] == k and w["priv"] for w in ws)
        t2, why = bm.lanzar(k, priv, "" if luego else dst[0], nueva_v)
        if t2 is None:
            return _fail(why)
        bm._ultima[0] = t2["xid"]
        import desktop
        desktop.set_target(t2["xid"])
        head, ok, what = f"Abrí una {bm.donde(t2, [])} (xid {t2['xid']:#x})", True, ""
        if dst[0] and luego:
            ok, what = bm.ax("abrir", t2, {"nueva": "no"}, None, *dst)
        elif dst[0]:
            ok, what = bm.cargada(t2, dst[0], secs=10)
        if t2["priv"] is None:
            head += ", que no puedo saber si es privada"
        return {"text": head + (f": {what}" if what else "") + ".", "ok": ok, **({"privado": True} if t2["priv"] else {})}
    if t is None:
        if nav and not any(w["kind"] == bm._tipo(nav) for w in ws):
            err = pick(nav)[1] if hosts() else err
            if any(x["kind"] == bm._tipo(nav) for x in bm.instalados()):
                err = err.rstrip(".") + f". Está instalado pero cerrado: abrir navegador={nav} lo abre"
        return _fail(err)
    bm._ultima[0] = t["xid"]
    if acc == "abrir" and pv is not None:  # he named the private (or the normal) one: he wants to see it
        import system_tools as st
        st.activate_verified(t["xid"])
        if not url and _quien(a.get("nueva")) is None:
            return {"text": f"Ya había una {bm.donde(t, ws)}: la puse delante. (Otra más: ventana=nueva)", "ok": True}
    if acc == "abrir" and not url and _quien(a.get("nueva")) is None:
        import system_tools as st
        ok = st.activate_verified(t["xid"])
        return {"text": f"Ya estaba abierto: puse delante la {bm.donde(t, ws)}." if ok else "No pude poner delante su ventana.", "ok": ok}
    e = bm.por_extension(t)
    if e:
        return {"t": t, "ext": e}
    if not t["priv"] and len(bm.hosts_de(t["pid"])) == 1 and sum(w["pid"] == t["pid"] for w in ws) == 1:
        return {"t": t, "ext": (bm.hosts_de(t["pid"])[0], {"w": None, "tab": None})}  # its only window: no doubt
    return _fuera(acc, t, a)


def _direccion(u: str) -> tuple[str, bool]:
    """(what goes into the address bar, is it a search?): "netflix" -> its address; a phrase stays a search."""
    u = u.strip()
    if not u:
        return "", False
    if re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", u, re.I):
        return u, False
    if not re.search(r"\s", u) and re.search(r"\.|^localhost(:|/|$)", u):
        return "https://" + u, False
    import system_tools as st
    s = st.site_of(u) if not re.search(r"\s", u) else None
    return ("https://" + s, False) if s else (u, True)


def _aprende_ax(text: str) -> None:
    _leido[0] = "ax"
    _labels.clear()
    _facts.clear()  # the extension's numbers are no longer the last ones
    _page[0] = ""
    for m in re.finditer(r"\[(enlace|botón|casilla|campo) (\d+)\] ([^\[\n]*)", text):
        _labels[int(m.group(2))] = m.group(3).strip()
        _facts[int(m.group(2))] = ({"enlace": "link", "botón": "button", "casilla": "checkbox"}.get(m.group(1), "input"), set())


HIST = {"atras": "alt+Left", "adelante": "alt+Right", "recargar": "F5"}


def _fuera(acc: str, t: dict, a: dict, v: int | None = None) -> dict:
    """The same action on a window the extension does not reach (private, or a browser without it)."""
    import browser_map as bm
    if acc == "media" and str(a.get("op") or "estado").lower() != "pantalla_completa":
        import sonido
        op = str(a.get("op") or "estado").lower()
        suyo = lambda f: f["tipo"] == "navegador" and f["pid"] == t["pid"]  # noqa: E731
        op = {"silencio": "unmute" if _quien(a.get("valor")) is False else "mute", "volumen": "volume"}.get(op, op)
        if op == "estado":
            m = sonido.mirar()
            hay = [f for f in m["fuentes"] if suyo(f)]
            nada = m["flujos_ok"] and not any(f["suena"] and f["pid"] == t["pid"] for f in m["fuentes"])  # nothing of that browser sounds
            r = {"text": "; ".join(sonido._di(f, False) + (": suena" if f["suena"] else f": {f['por']}") for f in hay) or (
                "no suena nada ahí." if nada else "mi extensión no entra en esta ventana: no puedo saber si suena algo en ella."), "ok": bool(hay or nada)}
        else:
            r = sonido.actuar(op, "", "", a.get("valor"), solo=suyo) or _fail("no veo ningún reproductor suyo que pueda manejar desde aquí")
        return {**r, "text": f"[{bm.donde(t)}] {r['text']}", **({"privado": True} if t.get("priv") else {})}
    if acc == "descargar" and (a.get("url") or str(a.get("tipo") or "").startswith("v")):  # by its address: no session, but no extension needed
        import medios
        pag = str(bm.pagina(t).get("url") or "")
        if a.get("url"):
            path, why = medios.directo(str(a["url"]), pag, a, str(a.get("nombre") or "")) if str(a["url"]).startswith("http") else ("", "solo http(s)")
            ok, what = medios.comprobar(path, False) if path else (False, why)
            r = {"text": f"descargado: {os.path.basename(path)} ({what}) | ruta {path}" if ok else f"No lo pude guardar: {what}.", "ok": ok}
        else:
            r = medios.descargar({**a, "url": pag, "tipo": "video"})
        return {**r, "text": f"[{bm.donde(t)}] {r['text']}", **({"privado": True} if t.get("priv") else {})}
    if acc in HIST:  # the browser's own shortcuts, the same in all of them
        acc, a = "tecla", {**a, "tecla": HIST[acc]}
    elif acc == "tecla" and (why := _atajo(a)):
        return _fail(why)
    if acc in ("pulsar", "escribir") and _numero(a.get("n")) is None:
        return _fail(f"No veo «{a.get('n')}» en lo leído: lee la página y usa su número." if a.get("n") else "Falta n: el número del elemento (de leer).")
    if acc == "esperar":
        q, end = _plano(a.get("texto")), time.monotonic() + min(max(_numero(a.get("valor")) or 12, 1), 20)
        while q and time.monotonic() < end:
            if q in _plano((bm._estado(t) or ("", ""))[1]):
                return {"text": f"[{bm.donde(t)}] apareció «{a['texto']}».", "ok": True, **({"privado": True} if t.get("priv") else {})}
            time.sleep(0.5)
        return _fail(f"«{a.get('texto')}» no apareció.")
    u, busca = _direccion(str(a.get("url") or "")) if acc == "abrir" else ("", False)
    ok, text = bm.ax(acc, t, a, v, u, busca)
    if acc in ("leer", "avisos") and ok:
        _aprende_ax(text)
    if ok and str(a.get("vista") or "") != "no" and acc not in ("leer", "avisos", "cerrar_pestana") and (
            acc in ("abrir", "ir_pestana", "desplazar") or "→ cambió" in text):  # how it is now, in the same answer
        ok2, now = bm.ax("leer", t, {})
        if ok2:
            text += "\nLa página ahora:\n" + now[:3000]
            _aprende_ax(now[:3000])
    return {"text": f"[{bm.donde(t)}] {text}", "ok": ok, **({"privado": True} if t.get("priv") else {})}


def _atajo(a: dict) -> str:
    if not a.get("tecla"):
        return "Falta tecla (Enter, Escape, ArrowRight, ctrl+a…)."
    if re.fullmatch(r"(ctrl|control)\+(shift\+)?[ntwp]", str(a.get("tecla")).lower().replace(" ", "")):
        return ("Eso es un atajo del navegador, no de la página: aquí no hace nada. Pestaña nueva: abrir nueva=si; "
                "ventana nueva: abrir ventana=nueva; incógnito: abrir privada=si; cerrar: cerrar_pestaña.")
    return ""


def clase(a: dict) -> str:
    """"hands" when this call needs the keyboard (a window without the extension, a new window), else "read"."""
    acc = str((a or {}).get("accion") or "").strip().lower().replace("ñ", "n")
    if acc == "pasos":
        cs = [clase(p) for p in _lista_pasos(a)[0]]
        return "hands" if "hands" in cs else "read"
    if acc not in ("abrir", "pulsar", "escribir", "tecla", "desplazar", "ir_pestana", "cerrar_pestana", "atras", "adelante", "recargar"):
        return "read"
    if acc == "abrir" and (_quien(a.get("privada")) or a.get("ventana")) or re.search(r"(^|:)v\d+$", str(a.get("tab") or "")):
        return "hands"
    if a.get("tab") not in (None, ""):
        return "read"
    try:
        import browser_map as bm
        ws = bm._wins
        if a.get("navegador"):
            ws = [w for w in ws if w["kind"] == bm._tipo(a["navegador"])]
        t = next((w for w in ws if w["front"]), None) or (ws[0] if ws else None)
        return "hands" if t is None and a.get("navegador") or t is not None and (
            bm.privada(t["xid"]) or not bm.hosts_de(t["pid"])) else "read"
    except Exception:  # noqa: BLE001
        return "read"


def navegador(a: dict) -> dict:
    acc = str(a.get("accion") or "").strip().lower().replace("ñ", "n")  # «pestañas» or «pestanas»
    if acc == "pasos":
        return _pasos(a)
    _volviendo()
    tab = a.get("tab")
<<<<<<< nuestro
    try:
        n = int(a.get("n")) if a.get("n") not in (None, "") else None
    except (TypeError, ValueError):
        return _fail("n debe ser el número del elemento.")
    if acc == "pestanas":  # every connected browser, labelled
        hs = hosts()
        if not hs:
            return _fail("ningún navegador conectado")
        want = str(a.get("navegador") or "").strip()
        if want:
            h, err, _ = pick(want)
            if not h:
                return _fail(err)
            hs = [h]
        fh = _front_host(hs) if len(hs) > 1 else None
        res: dict = {}

        def one(h):
            res[h["sock"]] = call("tabs", sock=h["sock"])
        ths = [threading.Thread(target=one, args=(h,)) for h in hs]
        [t.start() for t in ths]
        [t.join(TIMEOUT) for t in ths]
        rows, errs = [], []
        for h in ([fh] if fh else []) + [x for x in hs if x is not fh]:
            r = res.get(h["sock"]) or {}
            if r.get("ok"):
                rows += [{**t, "_b": h["label"]} for t in (r.get("data") or [])]
            else:
                errs.append(f"{h['label']}: {_bare(r.get('error'))}")
        txt = _tabs_text(rows, fh["label"] if fh else "")
        return {"text": txt + ("\n(sin respuesta: " + "; ".join(errs) + ")" if errs else ""), "ok": True}
    h, err, hs = pick(a.get("navegador"), tab)
    if not h:
        return _fail(err)
    if acc == "abrir" and _is_true(a.get("privada")):
        return _abrir_privada(h, str(a.get("url") or "").strip())
    if tab in (None, "") and not a.get("navegador") and acc in ("leer", "avisos", "pulsar", "escribir", "rellenar",
                                                                "subir", "tecla", "desplazar", "imagenes") and privada():
        # 20/12 23:29 (Linux): he had the private window in front and she read the normal one: «you are already
        # logged in»
        return _fail("La ventana de delante es privada (incógnito): navegador no entra en ella. Usa elementos, pulsar, "
                     "escribir, leer y boveda, sin tab. Si hablas de otra pestaña, da su tab.")
    if acc == "tecla" and re.fullmatch(r"(ctrl|control)\+(shift\+)?[ntwp]",
                                       str(a.get("tecla") or "").lower().replace(" ", "")):
        return _fail("Eso es un atajo del navegador, no de la página: aquí no hace nada. Pestaña nueva: abrir nueva=si; "
                     "incógnito: abrir privada=si; cerrar: cerrar_pestaña.")
    tab = _tab_id(tab)
    base = {"tab": tab} if tab not in (None, "") else {}
    sock = h["sock"]
=======
    n, nombre = _numero(a.get("n")), ""
    if n is None and a.get("n") not in (None, ""):  # he or the model named it by what it says on screen
        nombre = str(a["n"]).strip()
        if acc == "descargar" and re.fullmatch(r"todas|todos|\d+(\s*[, ]\s*\d+)+", nombre.lower()):
            nombre = ""  # several at once: _descargar
        n = _por_nombre(nombre, acc) if nombre else None
        if n is not None:
            a, nombre = {**a, "n": n}, ""
    if acc == "pestanas":
        return _pestanas(a)
    if tab not in (None, "") and not re.fullmatch(r"([\w#.-]*:)?v?\d+", str(tab).strip()):
        tab, why = _por_titulo(str(tab), a)
        if why:
            return _fail(why)
        a = {**a, "tab": tab}
    if acc == "abrir" and _VACIA.match(str(a.get("url") or "").strip()):
        a = {**a, "url": ""}  # the new-tab page has no address of its own: it is just an empty tab or the browser itself
    mio = re.fullmatch(r"(?:[\w#-]*:)?v(\d+)", str(tab or "").strip())  # a tab of a window the extension does not reach
    url = str(a.get("url") or "").strip()
    if acc == "abrir" and re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", url, re.I) and not re.match(r"(https?:|about:blank$)", url, re.I):
        return _fail("Solo abro direcciones http o https.")
    t, w = None, None
    if mio:
        import browser_map as bm
        t = bm.ventana_de_tab(int(mio.group(1)))
        if t is None:
            return _fail("Esa pestaña ya no existe: mira pestañas.")
        return _fuera(acc, t, a, int(mio.group(1)))
    if tab in (None, "") and acc not in ("recargar_extension", ""):
        got = _destino(acc, a, url)
        if "text" in got:
            return got
        t, w = got.get("t"), got.get("ext")
    if w:
        h, err, hs = w[0], "", hosts()
        _last[0] = h["sock"]
    else:
        h, err, hs = pick(a.get("navegador"), tab)
    if not h:
        return _fail(err)
    if n is not None and acc in ("pulsar", "escribir", "descargar") and _leido[0] == "ax":
        return _fail("Ese número es de otra ventana (la última que leíste): vuelve a leer.")
    tab = _tab_id(tab)
    if w and acc not in ("abrir", "ir_pestana") and (acc != "cerrar_pestana" or tab in (None, "")):  # «close this tab»: the one on screen
        tab = w[1].get("tab")
    base = {"tab": tab} if tab not in (None, "") else {}
    sock = h["sock"]
    vista = {"vista": str(a.get("vista") or "")}
    if nombre and acc in ("pulsar", "escribir", "descargar"):
        r = call("find", {"q": nombre, "para": acc, "espera": 2500, **base}, timeout=LONG, sock=sock)
        if not r.get("ok"):
            return _fail(r.get("error"))
        d = r.get("data") or {}
        lineas = [d["line"]] if d.get("n") else d.get("cands") or []
        for ln in lineas:
            _learn(ln, False)
        if not d.get("n"):
            return _fail(f"Hay varios «{nombre}», di cuál por su número:\n" + "\n".join(lineas) if lineas
                         else f"No veo «{nombre}» en la página: léela o desplaza.")
        n = int(d["n"])
        if d.get("opcion") and acc == "pulsar":  # «Colombia» of a closed list: choosing it is writing it there
            acc, a = "escribir", {**a, "accion": "escribir", "texto": d["opcion"], "enter": ""}
        import tasks
        cat = categoria({**a, "accion": acc, "n": n})
        if cat != categoria(a) and tasks.CATEGORIES.get(cat, tasks.CATEGORIES["desconocida"])[
                1 + tasks.MODES.index(MODO[0] if MODO[0] in tasks.MODES else "manual")]:
            return _fail(f"«{nombre}» es el {d['line']}: {tasks.risk_text(cat)}. Repítelo con n={n} para pedir el permiso.")
>>>>>>> linux
    if acc == "ir_pestana":
        r = call("activate", {**vista, "tab": tab, "al_frente": str(a.get("al_frente") or "")}, timeout=LONG, sock=sock)
        if r.get("ok") and _is_true(a.get("al_frente")):
            _al_frente(h, (r.get("data") or {}).get("id"), hs)
    elif acc == "abrir":
        nv = str(a.get("nueva") or "").strip().lower()
        u = str(a.get("url") or "").strip()
        st = sys.modules.get("system_tools")  # her own site-name table ("netflix" -> netflix.com), when loaded
        if u and st and not re.search(r"[\s./:]", u) and getattr(st, "site_of", None):
            try:
                a = {**a, "url": "https://" + st.site_of(u)} if st.site_of(u) else a
            except Exception:  # noqa: BLE001
                pass
        vn = str(a.get("ventana") or "").strip().lower().startswith("nuev")
        frente = str(a.get("al_frente") or "").strip().lower()
        ocupado, mirando = [False], None
        if not frente and not vn:  # what he asks to open comes to the front, unless he is writing in another window
            import raton
            mirando = threading.Thread(target=lambda: ocupado.__setitem__(0, raton.tecleando()), daemon=True, name="aura-teclea")
            mirando.start()
        r = call("open", {**vista, "url": a.get("url"), **({"w": w[1]["w"]} if w else {}), **({"ventana": "si"} if vn else {}), "nueva": "si" if nv in ("si", "sí", "true", "1", "yes") else
                          "no" if nv in ("no", "false", "0") else "otra" if nv == "otra" else "", "al_frente": str(a.get("al_frente") or ""),
                          **base}, timeout=LONG, sock=sock)
        if mirando is not None and r.get("ok") and isinstance(r.get("data"), dict):
            mirando.join(1.0)
            if not ocupado[0]:
                _al_frente(h, r["data"].get("id"), hs)
            elif isinstance(r["data"].get("text"), str) and (_front_host(hs) or {}).get("sock") != sock:
                r["data"]["text"] += " (detrás: él está escribiendo en otra ventana)"
        elif r.get("ok") and _is_true(frente):
            _al_frente(h, (r.get("data") or {}).get("id"), hs)
    elif acc == "cerrar_pestana":
        if tab in (None, ""):
            return _fail("Falta tab: el id de la pestaña a cerrar.")
        r = call("close", {"tab": tab}, sock=sock)
    elif acc == "leer":  # en=: find it anywhere on the page, waiting up to 8 s for it to appear
        en = str(a.get("en") or a.get("buscar") or "").strip()
        r = call("read", {"en": en, **base} if en else base, timeout=LONG if en else TIMEOUT, sock=sock)
    elif acc == "avisos":
        r = call("avisos", base, sock=sock)
    elif acc in ("pulsar", "escribir"):
        en = str(a.get("en") or "").strip()
        if n is None and not en:
            return _fail("Falta n (número de leer) o en (texto visible o etiqueta).")
        tgt = {"n": n, **_guard(n)} if n is not None else {"en": en}
        if acc == "pulsar":
<<<<<<< nuestro
            r = call("click", {**tgt, "doble": str(a.get("doble") or ""), "dialogo": str(a.get("dialogo") or ""), **base},
                     timeout=CLICK, sock=sock)
        else:
            r = call("type", {**tgt, "text": str(a.get("texto") if a.get("texto") is not None else ""),
                              "enter": _is_true(a.get("enter")), "dialogo": str(a.get("dialogo") or ""), **base},
                     timeout=LONG, sock=sock)
    elif acc == "rellenar":
        campos = _campos(a.get("campos"))
        if not campos:
            return _fail("Falta campos: {etiqueta: valor, ...}.")
        r = call("fill", {"campos": campos, "enter": _is_true(a.get("enter")), "dialogo": str(a.get("dialogo") or ""),
                          **base}, timeout=LONG + 2 * len(campos), sock=sock)
    elif acc == "subir":
        r = _upload(a, base, n, sock)
    elif acc == "tecla":
        if not a.get("tecla"):
            return _fail("Falta tecla (Enter, Escape, ArrowRight, ctrl+a…).")
        en = str(a.get("en") or "").strip()
        tgt = {"n": n, **_guard(n)} if n is not None else {"en": en} if en else {}
        r = call("key", {"key": str(a.get("tecla")), "dialogo": str(a.get("dialogo") or ""), **tgt, **base},
                 timeout=LONG if "enter" in str(a.get("tecla")).lower() or tgt else TIMEOUT, sock=sock)
=======
            r = _clic_real(n, a, base, sock, h, hs) or \
                call("click", {"n": n, **_esp(n), "doble": str(a.get("doble") or ""), "modo": str(a.get("modo") or ""), **vista, **base},
                     timeout=LONG, sock=sock)
        else:
            if "pw" in _facts.get(n, ("", set()))[1]:  # a password he dictated: out of the log, before and after
                import store
                store.olvidar(str(a.get("texto") or ""))
            r = call("type", {"n": n, **_esp(n), "text": str(a.get("texto") or ""), "enter": _is_true(a.get("enter")),
                              "agregar": str(a.get("agregar") or ""), **vista, **base}, timeout=LONG, sock=sock)
    elif acc == "tecla":
        if why := _atajo(a):
            return _fail(why)
        r = call("key", {"key": str(a.get("tecla")), **vista, **base}, timeout=LONG, sock=sock)
    elif acc in ("atras", "adelante", "recargar"):
        r = call("hist", {"op": acc, **vista, **base}, timeout=LONG, sock=sock)
    elif acc == "esperar":
        q, secs = str(a.get("texto") or "").strip(), min(max(_numero(a.get("valor")) or 12, 1), 20)
        if not q:
            return _fail("Falta texto: lo que tiene que aparecer en la página.")
        t0 = time.monotonic()
        r = call("seen", {"q": q, "espera": secs * 1000, "mirar": 1, **base}, timeout=secs + 5, sock=sock)
        if r.get("ok"):
            d = r["data"]
            if not d.get("yes"):
                return _fail(f"«{q}» no apareció en {secs} s." + (f"\nNuevo en la página:\n{d['view']}" if d.get("view") else ""))
            d["text"] = f"apareció «{q}» a los {time.monotonic() - t0:.1f} s"
>>>>>>> linux
    elif acc == "imagenes":
        r = call("images", base, sock=sock)
    elif acc == "media":
        op = str(a.get("op") or "estado").lower()
        if op == "pantalla_completa" and not re.fullmatch(r"(no|false|0|salir)", str(a.get("valor") or "").lower()):
            return _fullscreen(base, sock, f"[{h['label']}] " if len(hs) > 1 else "")
        r = call("media", {"op": op, "valor": a.get("valor"), **base}, timeout=9.0, sock=sock)
        o = {"pause": "pause", "pausa": "pause", "volumen": "volume", "silencio": "unmute" if _quien(a.get("valor")) is False else "mute"}.get(op)
        if not r.get("ok") and o and base:  # the page could not: the other ways to that same tab
            import sonido
            q = f"{h['label']}:{tab}"
            r2 = sonido.actuar(o, q, "", a.get("valor"), solo=lambda f: f.get("tab") is not None and f"{f['app']}:{f['tab']}" == q)
            if r2 and r2["ok"]:
                return r2
    elif acc == "red":
        r = call("red", {"tipo": str(a.get("tipo") or ""), **base}, sock=sock)
    elif acc == "descargar":
        res = _descargar(a, n, base, sock)
        if len(hs) > 1:
            res["text"] = f"[{h['label']}] {res['text']}"
        return {**res, "privado": True} if t is not None and t.get("priv") else res
    elif acc == "recargar_extension":
        r = call("reload", sock=sock)
        if not r.get("ok"):
            return _fail("esta copia de la extensión no sabe recargarse: hay que pulsar recargar en la página de "
                         "extensiones del navegador una vez")
    elif acc == "desplazar":
<<<<<<< nuestro
        en = str(a.get("en") or "").strip()
        tgt = {"n": n} if n is not None else {"en": en} if en else {}
        r = call("scroll", {"dir": str(a.get("dir") or "abajo").lower(), **tgt, **base}, sock=sock)
    else:
        return _fail("accion: pestanas|ir_pestana|abrir|cerrar_pestana|leer|pulsar|escribir|rellenar|subir|tecla|desplazar|avisos|imagenes|descargar|red|media|recargar_extension")
    if not r.get("ok"):
        err = str(r.get("error") or "")
        _learn(err)  # a refusal or an ambiguity lists the elements (and their facts) by number
        if err == "el navegador no respondió" and acc not in ("descargar", "subir"):
            err += (" (la página no contesta: puede tener abierto un aviso propio que espera respuesta, o estar colgada;"
                    " mira pestanas y, si sigue, ventana o ver_pantalla)")
=======
        r = call("scroll", {"dir": str(a.get("dir") or "abajo").lower(), **vista, **base}, timeout=LONG, sock=sock)
    else:
        return _fail("accion: pestanas|ir_pestana|abrir|atras|adelante|recargar|cerrar_pestana|leer|pulsar|escribir|tecla|desplazar|esperar|pasos|avisos|imagenes|descargar|red|media|recargar_extension")
    if not r.get("ok"):
        err = _bare(r.get("error"))
        head, sep, ahora = err.partition("La página ahora:\n")
        if sep:
            _learn(ahora)
            _leido[0] = "ext"
>>>>>>> linux
        return _fail(err)
    d = r.get("data")
    if isinstance(d, dict) and (d.get("tab") or d.get("id")):
        _tab_de[0] = f"{h['label']}:{d.get('tab') or d['id']}"
    tag = f"[{h['label']}] " if len(hs) > 1 else ""
    if t is None and isinstance(d, dict) and d.get("inc"):
        tag, r["privado"] = f"[ventana privada de {h['label'].capitalize()}] ", True
    if t is not None:
        import browser_map as bm
        if t.get("priv") or len(bm._wins) > 1:
            tag = f"[{bm.donde(t)}] "
        if t.get("priv"):
            r["privado"] = True
    res = _respuesta(acc, d, tag, h)
    return {**res, "privado": True} if r.get("privado") else res


def _descargar(a: dict, n: int | None, base: dict, sock: str) -> dict:
    """One file, or several (n = "3,5,8" | "todas"), each checked on the disk before it is told."""
    import medios
    varios, tipo = str(a.get("n") or "").strip().lower(), str(a.get("tipo") or "").lower()
    comun = {"carpeta": a.get("carpeta"), "via": a.get("via"), "tipo": tipo, **base}
    if n is None and not varios and not a.get("url") and not tipo:
        return _fail("Falta n (de imagenes/leer; varios: 3,5,8 o todas), url, o tipo=video|imagen (lo principal de la página).")
    vid = tipo.startswith("v")

    mal = [""]

    def grandes() -> list[dict]:
        r = call("images", {"max": 200, **base}, timeout=6.0, sock=sock)
        mal[0] = "" if r.get("ok") else str(r.get("error") or "la página no respondió")
        return [{"url": x["u"], "otra": x.get("otra") or "", "tipo": "video" if vid else "imagen"} for x in (r.get("data") or {}).get("items") or []
                if (x["k"] == "video") == vid and x["k"] not in ("poster", "red") and not x.get("mini") and (vid or x["k"] == "og" or x["w"] >= 200 and x["h"] >= 150)]

    def por_puesto(ns: list[int], res: list[dict]) -> list[dict]:
        """«Las tres primeras» without having listed them: 1,2,3 are then buttons, or nothing, and he meant places. Only for a
        list that counts from one: any other number is that element, and if it is not a picture it is said."""
        if len(ns) < 2 or ns != [*range(1, len(ns) + 1)] or any(r["ok"] or not re.search("no es una imagen|desconocido: usa imagenes", r["text"]) for r in res):
            return []
        its = grandes()
        return [its[k - 1] for k in ns] if its and all(0 < k <= len(its) for k in ns) else []
    if n is not None or not varios:
        return _una({**comun, "n": n, "url": a.get("url"), "nombre": a.get("nombre")}, a, sock)
    if varios.startswith("tod"):
        todo = grandes()
        if mal[0]:  # not «there are none»: it could not be looked at
            return _fail(mal[0])
    else:
        todo = [{"n": int(x)} for x in re.findall(r"\d+", varios)]
    if not todo:
        return _fail("No hay imágenes grandes en esta página (mira imagenes)." if varios.startswith("tod") else "Falta n.")
    lim = min(max(_numero(a.get("valor")) or 20, 1), 60)
    from concurrent.futures import ThreadPoolExecutor
    puesto = ""
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda x: _una({**comun, **x}, a, sock), todo[:lim]))
        if (otra := por_puesto([x["n"] for x in todo[:lim]], res) if "n" in todo[0] else []):
            res, puesto = list(ex.map(lambda x: _una({**comun, **x}, a, sock), otra)), " Son las primeras de mayor a menor."
    good, bad = [r for r in res if r["ok"] and r.get("path")], [r for r in res if not r["ok"]]
    rest = [r for r in res if r["ok"] and not r.get("path")]
    out = f"Guardé {len(good)} de {len(todo)}" + (f" ({medios.peso(sum(r['size'] for r in good))}) en {' y '.join(dict.fromkeys(os.path.dirname(r['path']) for r in good))}: " +
                                                   ", ".join(os.path.basename(r["path"]) for r in good[:6]) + ("…" if len(good) > 6 else "") if good else "") + "."
    out += puesto
    if len(todo) > lim:
        out += f" Paré en {lim}; más: valor=60."
    out += f" En camino: {len(rest)}, aviso al acabar." if rest else ""
    out += f" Fallaron {len(bad)}: " + "; ".join(dict.fromkeys(r["text"][:90] for r in bad[:3])) if bad else ""
    return {"text": out, "ok": bool(good or rest)}


def _una(args: dict, a: dict, sock: str) -> dict:
    """One download by the extension (his session), then the other ways, and what is really on the disk."""
    import medios
    r = call("download", args, timeout=45.0, sock=sock)
    if not r.get("ok"):
        return _fail(r.get("error"))
    d = r.get("data") or {}
    if d.get("drm"):
        return _fail("Ese vídeo está protegido (DRM): no se puede guardar.")
    if d.get("stream"):  # pieces, not a file: yt-dlp puts them together
        urls = [u for u in (d.get("page"), d.get("frame"), *(d.get("lists") or [])) if str(u or "").startswith("http")]
        if a.get("url") or args.get("n") is not None and d.get("lists") and not d.get("frame"):
            urls = [*(d.get("lists") or []), *urls[:1]]  # he pointed at that very stream
        m = medios.descargar({"url": urls[0], "alternas": urls[1:], "titulo": d.get("title"), "nombre": a.get("nombre"), "tipo": "video", "calidad": a.get("calidad"), "carpeta": a.get("carpeta"), "_task": a.get("_task")}) if urls else _fail("no sé su dirección")
        return {"text": "Es un vídeo en streaming, no un archivo; lo bajo con medios. " + m["text"], "ok": m["ok"]}
    if d.get("going") is not None:
        threading.Thread(target=_vigilar, args=(d["going"], sock, a.get("_task")), daemon=True, name="aura-descarga").start()
        return {"text": f"bajando {os.path.basename(d['path'])}: {medios.peso(d['size'])}" + (f" de {medios.peso(d['total'])}" if d.get("total") else "") + "; te aviso al acabar.", "ok": True}
    if d.get("fail") is not None:
        path, why = medios.directo(str(d["url"]), str(d.get("page") or ""), {"carpeta": a.get("carpeta")}, str(d.get("name") or "")) if str(d["url"]).startswith("http") else ("", "")
        if not path:
            return _fail("No la pude guardar: " + "; ".join(x for x in (d["fail"], why) if x) + ".")
        d = {**d, "path": path}
    ok, what = medios.comprobar(d["path"], bool(d.get("media")))
    if not ok:
        return _fail(what)
    return {"text": f"descargado: {os.path.basename(d['path'])} ({what}) | ruta {d['path']}", "ok": True, "path": d["path"], "size": os.path.getsize(d["path"])}


def _vigilar(did, sock: str, task) -> None:
    """A big file that goes on by itself in the browser: he is told when it is really there."""
    import medios
    d, end, fallos = {}, time.monotonic() + 4 * 3600, 0
    while time.monotonic() < end and fallos < 5:
        r = call("dlstate", {"id": did}, sock=sock)
        d, fallos = (r.get("data") or {}, 0) if r.get("ok") else (d, fallos + 1)
        if d.get("state") in ("complete", "interrupted"):
            break
        time.sleep(1.5)
    ok, what = medios.comprobar(d.get("path") or "", False) if d.get("state") == "complete" else (False, d.get("error") or "el navegador dejó de responder")
    medios._notify("done" if ok else "failed", f"Descarga lista: {os.path.basename(d['path'])} ({what}) en {os.path.dirname(d['path'])}." if ok
                   else f"La descarga no terminó: {what}.", task)


def _respuesta(acc: str, d, tag: str, h: dict) -> dict:
    if isinstance(d, dict) and d.get("view"):  # what the action left on the page: no need to read it again
        v, full = d.pop("view"), bool(d.pop("full", False))
        res = _respuesta(acc, d, tag, h)
        _learn(v, full)
        _leido[0] = "ext"
        return {**res, "text": res["text"] + ("\nLa página ahora:\n" if full else "\nNuevo en la página:\n") + v}
    if isinstance(d, dict) and "text" in d:
<<<<<<< nuestro
        _learn(str(d["text"]))
        if acc in ("leer", "avisos", "imagenes", "red", "media"):
            return {"text": tag + d["text"], "ok": True}
        if d.get("path"):  # a download (descargar, or a click that downloaded): the file must really be there
            p = Path(str(d["path"]))
            if not (p.is_file() and p.stat().st_size > 0):
                return _fail(f"el navegador dijo que descargó {p.name} pero el archivo no está en {p.parent}")
        if acc == "descargar":
            return {"text": tag + d["text"] + (" | ruta " + d["path"] if d.get("path") else ""), "ok": True}
=======
        if acc in ("leer", "avisos"):
            _learn(d["text"])
            _leido[0] = "ext"
            return {"text": tag + d["text"], "ok": True}
        if acc in ("imagenes", "red", "media"):
            return {"text": tag + d["text"], "ok": True}
>>>>>>> linux
        extra = f" | {d.get('url') or ''} | tab {h['label']}:{d['id']}" if acc in ("abrir", "ir_pestana") and d.get("id") is not None else ""
        if d.get("nuevo") is not None:
            extra += f" | pestaña nueva tab {h['label']}:{d['nuevo']}"
        if d.get("path") and acc != "descargar":
            extra += " | ruta " + str(d["path"])
        ok = not (acc == "rellenar" and d.get("bad"))
        return {"text": tag + d["text"] + (" | " + str(d["title"]) if d.get("title") else "") + extra, "ok": ok}
    if isinstance(d, dict) and d.get("id") is not None:
        d = {**d, "id": f"{h['label']}:{d['id']}"}
    return {"text": tag + "Hecho: " + json.dumps(d, ensure_ascii=False), "ok": True}


TOOLS = {
    "navegador": (navegador,
<<<<<<< nuestro
                  "Navegador del usuario (Edge, Chrome, Brave, Firefox…) por su extensión, sin capturas. leer: "
                  "página compacta, elementos numerados (n vale mientras la página siga; en=texto lo busca en toda la "
                  "página y espera a que aparezca). pulsar/escribir/subir/tecla/desplazar: por n o en=texto visible o "
                  "etiqueta. rellenar: varios campos a la vez. Cada acción dice qué cambió y qué apareció («ahora: …», "
                  "pestaña nueva, diálogo, descarga). Con un diálogo abierto el fondo no se pulsa. avisos: banners y "
                  "diálogos. media: el vídeo de la página (idempotente). descargar n=|url= a Descargas. imagenes/red: "
                  "medios y tráfico.",
=======
                  "Los navegadores del usuario (Brave, Chrome, Firefox...), ventanas normales y privadas. leer da elementos numerados; "
                  "n = ese número o el texto visible del elemento. Cada acción ya devuelve cómo queda la página: no vuelvas a leer. "
                  "pasos: varias acciones seguidas en una llamada (lista de {accion,n,texto,enter,tecla,url…}), úsalo cuando ya sabes lo que sigue. "
                  "Actúa en la ventana de delante; otra: navegador=, privada=si|no, ventana=. abrir: "
                  "nueva=si pestaña nueva ahí mismo; ventana=nueva otra ventana; privada=si incógnito (usa la privada ya abierta); "
                  "navegador=X lo abre si está cerrado. atras/adelante/recargar la pestaña. esperar texto= hasta que aparezca. "
                  "Con un diálogo abierto, el fondo no se puede pulsar. imagenes: imágenes/vídeos de la página (mayor primero); "
                  "media op=… controla el sonido de esa pestaña sin ir a ella (qué suena en todo el PC: herramienta media); descargar n=|url=, n=3,5,8|todas, o tipo=video|imagen (lo principal) guarda en Descargas lo que sea, también Drive y streaming; red: tráfico multimedia/json visto.",
>>>>>>> linux
                  None),
}


def register(desktop) -> None:
    """Add the tool to desktop's registry at startup (runs off GTK; approvals come from categoria).

    The tool is listed only while the extension is connected (a watcher adds/removes it), so the model never
    sees a spec it cannot use and keeps the AT-SPI tools otherwise."""
    P = getattr(desktop, "P", None)
<<<<<<< nuestro
    params = P(accion="pestañas|ir_pestaña|abrir|cerrar_pestaña|leer|pulsar|escribir|rellenar|subir|tecla|desplazar|"
                       "avisos|imagenes|descargar|red|media|recargar_extension",
               tab="?navegador:id", n="?número de leer", en="?texto visible o etiqueta (en vez de n)",
               texto="?", campos="?{etiqueta: valor}", enter="?si: enviar (escribir/rellenar)",
               archivo="?ruta (subir)", dialogo="?aceptar|cancelar|texto (si la página pregunta)", url="?",
               nueva="?si: pestaña nueva", privada="?si: ventana de incógnito (abrir)", al_frente="?si", doble="?si",
               tecla="?Enter|Escape|ctrl+a…", dir="?abajo|arriba|inicio|fin",
               op="?estado|play|pause|seek|volumen|silencio|pantalla_completa", valor="?s|+-s|0-100|si|no",
               nombre="?", carpeta="?solo si la pide", via="?menu (Drive)",
               tipo="?imagen|video|json", navegador="?edge|chrome|firefox…") if P else None
=======
    params = P(accion="pestañas|ir_pestaña|abrir|atras|adelante|recargar|cerrar_pestaña|leer|pulsar|escribir|tecla|desplazar|esperar|pasos|avisos|imagenes|descargar|red|media|recargar_extension",
               tab="?id de pestaña (navegador:id de pestanas)", nueva="?si: pestaña nueva|no: en esta", privada="?si: la de incógnito|no: la normal", ventana="?nueva|otra|xid", op="?estado|play|pause|seek|volumen|silencio|pantalla_completa (media)", valor="?segundos/+-s/0-100/si|no (media)", doble="?si: doble clic (abre filas/archivos)", al_frente="?si: traer la ventana al frente (si él lo va a ver: «vamos a ver», una serie, un vídeo)", nombre="?nombre del archivo (descargar)", carpeta="?subcarpeta de Descargas (solo si el usuario la pide)", via="?menu: usar el Descargar del propio menú de la página (carpetas de Drive)", tipo="?imagen|video|json (red, descargar)", navegador="?brave|chrome|firefox|edge…|otro", url="?", n="?número o texto visible (descargar: varios 3,5,8 o todas)", texto="?", enter="?si", agregar="?si: añadir sin borrar lo escrito", modo="?derecho|encima (clic derecho, solo pasar el puntero)", pasos="?lista JSON",
               tecla="?Enter|Escape|ArrowRight|…", dir="?abajo|arriba|inicio|fin") if P else None
    if params:
        params["properties"]["pasos"] = {"type": "array", "items": {"type": "object"}, "description": "[{accion,n,texto,enter,tecla,url}] (accion=pasos)"}
>>>>>>> linux
    entry = (navegador, TOOLS["navegador"][1], params)
    getattr(desktop, "TOOL_CLASS", {})["navegador"] = "read"
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("navegador")

    LEGACY = ("pestanas", "leer_pagina", "abrir_web")  # AT-SPI/keyboard tools that overlap with navegador
    saved: dict = {}

    def sync() -> None:
        ok = available(fresh=True)
        if hasattr(desktop, "snapshot"):  # the real desktop: also the browsers without the extension, open or closed
            try:
                import browser_map as bm
                bm.refrescar(2.0, contar=False)
                ok = ok or bool(bm._wins or bm._apps[1])
            except Exception:  # noqa: BLE001
                pass
        if ok and "navegador" not in desktop.TOOLS:
            desktop.TOOLS["navegador"] = entry
        elif not ok and "navegador" in desktop.TOOLS:
            desktop.TOOLS.pop("navegador", None)
            if hasattr(desktop, "EXTRA"):  # a call already in flight still finds its function
                desktop.EXTRA.setdefault("navegador", navegador)
        for name in LEGACY:  # while a browser is connected the model must not reach for the slow overlapping tools
            if ok and name in desktop.TOOLS:
                saved[name] = desktop.TOOLS.pop(name)
                if hasattr(desktop, "EXTRA"):
                    desktop.EXTRA.setdefault(name, saved[name][0] if isinstance(saved[name], tuple) else saved[name])
            elif not ok and name in saved:
                desktop.TOOLS[name] = saved.pop(name)

    def loop() -> None:
        while True:
            try:
                sync()
            except Exception:  # noqa: BLE001
                pass
            time.sleep(3.0)

    sync()
    threading.Thread(target=loop, daemon=True, name="aura-browser-watch").start()
