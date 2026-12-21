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

import base64
import glob
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import rutas  # noqa: E402

WINDOWS = sys.platform == "win32"
TIMEOUT = 3.0
LONG = 10.0  # commands that wait for the page to be ready (status complete + quiet DOM, up to 7 s)
CLICK = 24.0  # a click that starts a download: the extension waits up to 7 s for the page, then up to 15 s for the
#               file (Windows scans it before the browser says «complete»: seconds on a busy PC). With LONG Aura gave up
#               first and blamed the page («no respondió») while the file was still arriving (banco, 20/12).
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


def call(cmd: str, args: dict | None = None, timeout: float = TIMEOUT, sock: str | None = None) -> dict:
    """-> {"ok": bool, "data"?: ..., "error"?: str}. Never raises. sock = a host's socket (see hosts())."""
    if WINDOWS:
        return _call_tcp(cmd, args, timeout, sock)
    t0 = time.monotonic()
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        s.connect(sock or (hosts() or [{"sock": os.path.join(run_dir(), "none.sock")}])[0]["sock"])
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
        return {"ok": False, "error": f"sin conexión con el navegador ({type(exc).__name__})"}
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
            out.append({"sock": p, "browser": d.get("browser") or "browser", "pid": d.get("pid") or 0,
                        "pids": d.get("pids") or [], "host": d.get("host"), "since": d.get("since") or 0})
        elif "ConnectionRefused" in str(r.get("error")) or "FileNotFound" in str(r.get("error")):
            try:
                os.unlink(p)
            except OSError:
                pass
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
    return list(out)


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


def _fullscreen(base: dict, sock, tag: str) -> dict:
    """The video in full screen, as he would do it: the window in front (a full screen nobody sees is nothing,
    20/12 12:06), then the page's own way; a browser wants a REAL gesture for it, so if the page could not, the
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
        d = desktop.pantalla_completa_video({"ventana": title[:60]} if title else {})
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
           "librewolf": "librewolf"}
CLASSES = {"brave": "brave", "chrome": "google-chrome|chrome", "chromium": "chromium", "edge": "edge",
           "vivaldi": "vivaldi", "opera": "opera", "firefox": "firefox|navigator", "librewolf": "librewolf"}


def _x(*cmd: str) -> str:
    try:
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
    try:
        import system_tools as st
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
    if acc in ("pestanas", "leer", "avisos", "imagenes", "red", ""):
        return "lectura"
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
    label, role, fl = str(a.get("en") or ""), "", set()  # en= (by visible text): the extension refuses sensitive ones
    try:
        n = int(a.get("n"))
        label = _labels.get(n) or ""
        role, fl = _facts.get(n, ("", set()))
    except (TypeError, ValueError):
        pass
    if acc in ("pulsar", "escribir", "tecla"):
        if acc == "pulsar" and fl == {"login"} and _entrando():
            return "boveda_cuenta"  # «Entrar» right after she filled his saved account on this same site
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
    # what sounds and what is active first: with 100+ tabs the cut at 50 must never hide them (20/12 11:29: she
    # said one tab was playing, the second one was tab 80-something)
    playing = [t for t in rows if t.get("audible")]
    out.append(f"Total {len(rows)} pestañas; suenan ahora {len(playing)}"
               + (": " + "; ".join(f"«{(t.get('title') or '')[:50]}»" for t in playing) if playing else "") + ".")
    rows = sorted(rows, key=lambda t: (not t.get("audible"), not t.get("active")))
    for t in rows[:50]:
        out.append(f"{t['_b']}:{t['id']} {'*' if t.get('active') else ' '}{'♪' if t.get('audible') else ''} "
                   f"w{t.get('w')} {t.get('title')} | {t.get('url')}")
    if len(rows) > 50:
        out.append(f"(+{len(rows) - 50} más)")
    return "\n".join(out) or "Sin pestañas."


def _bare(err) -> str:
    """The error text without any 'FALLO:' prefix (the engine adds its own)."""
    return re.sub(r"^(\s*FALLO:\s*)+", "", str(err or "error"))


def _fail(text: str) -> dict:
    return {"text": _bare(text), "ok": False}


def navegador(a: dict) -> dict:
    acc = str(a.get("accion") or "").strip().lower().replace("ñ", "n")  # «pestañas» or «pestanas»
    tab = a.get("tab")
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
    if acc == "ir_pestana":
        r = call("activate", {"tab": tab, "al_frente": str(a.get("al_frente") or "")}, timeout=LONG, sock=sock)
    elif acc == "abrir":
        nv = str(a.get("nueva") or "").strip().lower()
        u = str(a.get("url") or "").strip()
        st = sys.modules.get("system_tools")  # her own site-name table ("netflix" -> netflix.com), when loaded
        if u and st and not re.search(r"[\s./:]", u) and getattr(st, "site_of", None):
            try:
                a = {**a, "url": "https://" + st.site_of(u)} if st.site_of(u) else a
            except Exception:  # noqa: BLE001
                pass
        r = call("open", {"url": a.get("url"), "nueva": "si" if nv in ("si", "sí", "true", "1", "yes") else
                          "no" if nv in ("no", "false", "0") else "", "al_frente": str(a.get("al_frente") or ""),
                          **base}, timeout=LONG, sock=sock)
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
    elif acc == "imagenes":
        r = call("images", base, sock=sock)
    elif acc == "media":
        op = str(a.get("op") or "estado").lower()
        if op == "pantalla_completa" and not re.fullmatch(r"(no|false|0|salir)", str(a.get("valor") or "").lower()):
            return _fullscreen(base, sock, f"[{h['label']}] " if len(hs) > 1 else "")
        r = call("media", {"op": op, "valor": a.get("valor"), **base}, sock=sock)
    elif acc == "red":
        r = call("red", {"tipo": str(a.get("tipo") or ""), **base}, sock=sock)
    elif acc == "descargar":
        if n is None and not a.get("url"):
            return _fail("Falta n (de imagenes/leer) o url.")
        r = call("download", {"n": n, "url": a.get("url"), "nombre": a.get("nombre"), "carpeta": a.get("carpeta"), "via": a.get("via"), **base}, timeout=30.0, sock=sock)
    elif acc == "recargar_extension":
        r = call("reload", sock=sock)
        if not r.get("ok"):
            return _fail("esta copia de la extensión no sabe recargarse: hay que pulsar recargar en la página de "
                         "extensiones del navegador una vez")
    elif acc == "desplazar":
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
        return _fail(err)
    d = r.get("data")
    tag = f"[{h['label']}] " if len(hs) > 1 else ""
    if isinstance(d, dict) and "text" in d:
        _learn(str(d["text"]))
        if acc in ("leer", "avisos", "imagenes", "red", "media"):
            return {"text": tag + d["text"], "ok": True}
        if d.get("path"):  # a download (descargar, or a click that downloaded): the file must really be there
            p = Path(str(d["path"]))
            if not (p.is_file() and p.stat().st_size > 0):
                return _fail(f"el navegador dijo que descargó {p.name} pero el archivo no está en {p.parent}")
        if acc == "descargar":
            return {"text": tag + d["text"] + (" | ruta " + d["path"] if d.get("path") else ""), "ok": True}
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
                  "Navegador del usuario (Edge, Chrome, Brave, Firefox…) por su extensión, sin capturas. leer: "
                  "página compacta, elementos numerados (n vale mientras la página siga; en=texto lo busca en toda la "
                  "página y espera a que aparezca). pulsar/escribir/subir/tecla/desplazar: por n o en=texto visible o "
                  "etiqueta. rellenar: varios campos a la vez. Cada acción dice qué cambió y qué apareció («ahora: …», "
                  "pestaña nueva, diálogo, descarga). Con un diálogo abierto el fondo no se pulsa. avisos: banners y "
                  "diálogos. media: el vídeo de la página (idempotente). descargar n=|url= a Descargas. imagenes/red: "
                  "medios y tráfico.",
                  None),
}


def register(desktop) -> None:
    """Add the tool to desktop's registry at startup (runs off GTK; approvals come from categoria).

    The tool is listed only while the extension is connected (a watcher adds/removes it), so the model never
    sees a spec it cannot use and keeps the AT-SPI tools otherwise."""
    P = getattr(desktop, "P", None)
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
    entry = (navegador, TOOLS["navegador"][1], params)
    getattr(desktop, "TOOL_CLASS", {})["navegador"] = "read"
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("navegador")

    LEGACY = ("pestanas", "leer_pagina", "abrir_web")  # AT-SPI/keyboard tools that overlap with navegador
    saved: dict = {}

    def sync() -> None:
        ok = available(fresh=True)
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
