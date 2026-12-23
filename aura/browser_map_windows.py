"""One picture of every browser on Windows: browsers -> windows (normal / private, which is in front) -> tabs, with or
without Artemis's extension, and the hands for the windows the extension does not reach (UI Automation + keyboard).
Same functions, data and texts as browser_map_linux (see browser_map.py).

- Which browsers: the ones installed are those Windows lists as able to open https pages (StartMenuInternet with
  Capabilities\\URLAssociations\\https): their program, their name, nothing from a fixed list. A window is a browser's
  when its process runs one of those programs (or system_tools says so).
- mirar() / refrescar(): the picture. Cheap: the windows from EnumWindows; private or not is asked ONCE per window (it
  never changes) off the interface thread; tab counts from the extension, else from the accessible tab strip.
- Private is told without words of any language: Chromium gives assistive tech the window title plus « (Incognito)»
  in the browser's language (its BrowserRootView) while the window's own title lacks it; Edge also writes [InPrivate]
  in the title; Firefox puts a toolbar button whose class is private-browsing-indicator; else, a window the browser
  does not report to its extension.
- ax(): the actions of the tool `navegador` on such a window (aura_browser.navegador decides who does it).
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
import winreg
from pathlib import Path
from urllib.parse import urlsplit

import comtypes

import browser_host
import system_tools as st

_info: dict[int, dict] = {}  # hwnd -> {pid, priv, n, sig, t, fijo, app}
_wins: list[dict] = []  # the last look, front first
_lock = threading.Lock()
_busy = threading.Lock()
_apps: list = [0.0, []]
_exes: dict[str, str] = {}  # program of an installed browser (lowercase path) -> its kind
_EDAD = 12.0  # s a tab count is good for while nothing seems to have changed
SOLO = None  # tests: a predicate on a pid; only those browsers are seen (never his)


# ------------------------------------------------------------------ which browsers

def _kind_of(probe: str) -> str:
    probe = probe.lower()
    return next((name for key, name in browser_host.KINDS if key in probe), "")


def kind(pid: int) -> str:
    exe = st.proc_path(pid)
    if exe and exe.lower() in _exes:
        return _exes[exe.lower()]
    n = st.proc_name(pid)
    return _kind_of(n) or st.norm(n).split(" ")[0] or "navegador"


def es_navegador(pid: int) -> bool:
    if not pid or SOLO is not None and not SOLO(pid):
        return False
    instalados()
    exe = st.proc_path(pid)
    return bool(exe and exe.lower() in _exes) or st.is_browser_proc(pid)


def nombre(k: str) -> str:
    return next((x["name"] for x in _apps[1] if x["kind"] == k), "") or k.capitalize()


def corto(k: str) -> str:
    return k.split("#")[0].capitalize()


def _exe_de(cmd: str) -> str:
    m = re.match(r'\s*"([^"]+)"|\s*(\S+)', cmd or "")
    return os.path.expandvars((m.group(1) or m.group(2)) if m else "")


def _es_chromium(exe: str) -> bool:
    try:
        return st.chromium_dir(exe) is not None
    except Exception:  # noqa: BLE001
        return False


def _flag_privada(k: str, exe: str) -> str:
    import aura_browser as ab
    f = ab._private_flag(k)
    if f == "--incognito" and k not in ("chrome", "chromium", "brave", "vivaldi") and not _es_chromium(exe):
        return "--private-window"  # a browser of the Firefox family
    return f


def instalados() -> list[dict]:
    """Browsers Windows knows (any thread, ~2 ms, kept 5 min): [{kind, name, argv, priv, nueva}]. The ones that can
    open an https page; their private / new-window commands are their own program with its option."""
    if _apps[1] and time.monotonic() - _apps[0] < 300:
        return _apps[1]
    out: list[dict] = []
    for root, base in ((winreg.HKEY_CURRENT_USER, r"Software\Clients\StartMenuInternet"),
                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Clients\StartMenuInternet"),
                       (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Clients\StartMenuInternet")):
        try:
            with winreg.OpenKey(root, base) as k:
                subs = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
        except OSError:
            continue
        for sub in subs:
            try:
                with winreg.OpenKey(root, rf"{base}\{sub}\Capabilities\URLAssociations") as k:
                    winreg.QueryValueEx(k, "https")  # one that cannot open a web page is not a browser for him
                with winreg.OpenKey(root, rf"{base}\{sub}\shell\open\command") as k:
                    exe = _exe_de(winreg.QueryValueEx(k, "")[0])
                with winreg.OpenKey(root, rf"{base}\{sub}") as k:
                    try:
                        name = str(winreg.QueryValueEx(k, "")[0] or "")
                    except OSError:
                        name = ""
            except OSError:
                continue
            if not exe or not os.path.isfile(exe) or exe.lower() in _exes:
                continue
            kd = _kind_of(f"{os.path.basename(exe)} {sub}") or st.norm(Path(exe).stem).split(" ")[0]
            _exes[exe.lower()] = kd
            if any(x["kind"] == kd for x in out):
                continue
            out.append({"kind": kd, "name": name or sub, "argv": [exe], "priv": [exe, _flag_privada(kd, exe)],
                        "nueva": [exe, "--new-window"]})
    _apps[0], _apps[1] = time.monotonic(), out
    return out


def por_defecto() -> str:
    try:
        name, exe = st.default_browser()
    except Exception:  # noqa: BLE001
        name, exe = "", ""
    have = [x["kind"] for x in instalados()]
    k = _exes.get((exe or "").lower()) or _kind_of(f"{os.path.basename(exe or '')} {name}")
    return k if k in have else have[0] if have else k


# ------------------------------------------------------------------ windows

def ventanas() -> list[dict]:
    """Every browser window, front first: {xid, pid, kind, title, geom, front, priv, n, app}. Any thread, ~2 ms."""
    act = st.active_xid()
    out = []
    for w in st.windows():
        pid = w.get_pid()
        if not es_navegador(pid):
            continue
        i = _info.get(w.hwnd) or {}
        out.append({"xid": w.hwnd, "pid": pid, "title": w.get_name() or "", "front": w.hwnd == act,
                    "geom": tuple(w.get_geometry()), "client": tuple(w.get_client_window_geometry()),
                    "browser": True, "terminal": False, "app": bool(i.get("app")) if i.get("pid") == pid else False})
    out.sort(key=lambda w: not w["front"])
    for w in out:
        i = _info.get(w["xid"]) or {}
        same = i.get("pid") == w["pid"]
        w.update(kind=kind(w["pid"]), priv=i.get("priv") if same else None, n=i.get("n") if same else None)
    _wins[:] = out
    return out


def _limpio(s: str) -> str:
    return re.sub("[\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", s or "").strip()


_COLA = re.compile(r"[(（\[][^()（）\[\]]{1,40}[)）\]]$")


def _mirar_uia(hwnd: int, title: str, tabs: bool = True) -> dict:
    """UIA thread: {priv: True/False/None, app: a window without a tab strip, tabs: [element]} of one browser window,
    from its controls only (never its page: documents are not walked)."""
    auto, U = st.UIA()
    out: dict = {"priv": True if "[InPrivate]" in title else None, "app": False, "tabs": [], "chromium": False, "cierto": False}
    try:
        root = auto.ElementFromHandle(hwnd)
    except (comtypes.COMError, ValueError, OSError):
        return out
    walker = auto.ControlViewWalker
    todo, seen, strip = [(root, 0)], 0, False
    t = _limpio(title)
    while todo and seen < 900:
        e, d = todo.pop(0)
        seen += 1
        try:
            c = walker.GetFirstChildElement(e)
        except (comtypes.COMError, ValueError):
            continue
        k = 0
        while c and k < 120:  # a NULL element is falsy
            k += 1
            try:
                ct, cls, aid = c.CurrentControlType, c.CurrentClassName or "", c.CurrentAutomationId or ""
            except (comtypes.COMError, ValueError):
                break
            tag = f"{cls} {aid}"
            if cls == "BrowserRootView":  # Chromium: the title as it is told to assistive tech
                out["chromium"] = True
                try:
                    nombre = _limpio(c.CurrentName or "")
                except (comtypes.COMError, ValueError):
                    nombre = ""
                app = t.rsplit(" - ", 1)[1] if " - " in t else ""  # «Google Chrome»: the browser's own part
                i = nombre.rfind(app) if app else -1
                resto = nombre[i + len(app):].strip() if i >= 0 else ""
                if i >= 0:  # what follows the browser's name: «(Incógnito)»; a profile comes as « - Ana (x.com)»
                    out["priv"] = bool(_COLA.fullmatch(resto))  # 23/12: «- Jonathan David (linktic.com)» was taken
                else:  # for private, and every one of his windows was hidden from the history and opened elsewhere
                    m = _COLA.search(nombre)
                    out["priv"] = bool(m) and m.group(0) not in t  # it, not a page title with «[InPrivate]» in it
            if "private-browsing-indicator" in tag:
                out["priv"] = True
            if ct == U.UIA_TabControlTypeId or "TabStrip" in cls or "tabbrowser-tabs" in tag:
                strip = True
            if ct == U.UIA_TabItemControlTypeId:
                strip = True
                out["tabs"].append(c)
            elif ct != U.UIA_DocumentControlTypeId and d < 14 and (tabs or not strip or out["priv"] is None):
                todo.append((c, d + 1))
            try:
                c = walker.GetNextSiblingElement(c)
            except (comtypes.COMError, ValueError):
                break
    if strip and out["priv"] is None and not out["chromium"]:
        out["priv"] = False  # Firefox's tab strip without its private indicator
    # what the browser's own controls say never changes with the page: certain at once (a title alone is not)
    out["cierto"] = out["priv"] is not None and (out["chromium"] or strip)
    out["app"] = out["chromium"] and not strip  # a web app's own window, or a pop-up: no tabs
    return out


def _vista(hwnd: int, title: str) -> dict:
    """UIA thread: _mirar_uia without its elements (they stay on this thread)."""
    r = _mirar_uia(hwnd, title, tabs=False)
    return {"priv": r["priv"], "app": r["app"], "cierto": r["cierto"]}


def _parejas(wins: list[dict], rows: list[dict]) -> list[tuple[dict, dict]]:
    """Which row (a window as the extension tells it: name, geo, front, priv) is each window. One to one; the same
    title on two maximised windows is settled by focus, privacy and creation order."""
    ws = sorted(wins, key=lambda w: w["xid"])
    cand = []
    for i, w in enumerate(ws):
        wt = _limpio(w["title"])
        for j, r in enumerate(rows):
            if w.get("priv") is not None and r.get("priv") is not None and w["priv"] != r["priv"]:
                continue
            nm = _limpio(r["name"])
            hit = bool(nm) and (wt.startswith(nm.rstrip("…")) or nm.startswith(wt))
            s = 0 if hit else 500
            if r.get("geo"):
                s += min(300, min(sum(abs(a - b) for a, b in zip(r["geo"], w[g])) for g in ("geom", "client")))
            s += 200 if bool(r.get("front")) != bool(w["front"]) else 0
            cand.append((s, abs(i - j), i, j))
    out, ui, uj = [], set(), set()
    for s, _d, i, j in sorted(cand):
        if i not in ui and j not in uj:
            ui.add(i)
            uj.add(j)
            out.append((ws[i], {**rows[j], "score": s}))
    return out


def _ext_wins(h: dict) -> list[dict] | None:
    """The windows as the extension of that browser tells them (a 1.2.7 one does not know: worked out from its tabs)."""
    import aura_browser as ab
    r = ab.call("wins", {}, timeout=1.2, sock=h["sock"])
    if r.get("ok"):
        return [{"w": x["w"], "name": x.get("title") or "", "geo": x.get("geo"), "front": x.get("focused"),
                 "priv": bool(x.get("inc")), "n": x.get("n"), "tab": x.get("tab")} for x in r.get("data") or []]
    r = ab.call("tabs", {}, timeout=1.2, sock=h["sock"])
    if not r.get("ok"):
        return None
    by: dict = {}
    for t in r.get("data") or []:
        x = by.setdefault(t.get("w"), {"w": t.get("w"), "name": "", "n": 0, "tab": None, "front": None,
                                       "priv": t.get("inc")})
        x["n"] += 1
        if t.get("active"):
            x.update(name=t.get("title") or "", tab=t.get("id"))
    return list(by.values())


def hosts_de(pid: int) -> list[dict]:
    import aura_browser as ab
    return [h for h in ab.hosts() if pid == h["pid"] or pid in h["pids"]]


def por_extension(t: dict) -> tuple[dict, dict] | None:
    """(host, its window) when an extension reaches this very window now, else None."""
    mine = [w for w in _wins if w["pid"] == t["pid"]] or [t]
    best = None
    for h in hosts_de(t["pid"]):  # two profiles of one browser: one connection each, same process
        rows = _ext_wins(h) or []
        for w, r in _parejas(mine, rows):
            if w["xid"] == t["xid"] and (best is None or r["score"] < best[1]["score"]):
                best = (h, r)
    if best is None or (best[1]["score"] >= 500 and len(mine) > 1 and not best[1].get("front")):
        return None
    if t.get("priv") and not best[1].get("priv"):
        return None
    return best


def _seguro(xid: int) -> bool:
    return bool((_info.get(xid) or {}).get("fijo"))


_mudas: dict[int, float] = {}  # hwnd -> when it could not be told whether it is private


def asegurar() -> list[dict]:
    """Before acting: every window known for sure, private or normal (a new one costs a fraction of a second, once)."""
    ws = ventanas()
    now = time.monotonic()

    def falta():  # one that did not say it a moment ago will not say it now: not asked again on every action
        return [w for w in ws if not _seguro(w["xid"]) and not (now - _mudas.get(w["xid"], -99) < 30)]
    for i in range(4):
        if not falta():
            break
        refrescar(2.5)
        ws = ventanas()
        if falta():
            if i == 3:
                _mudas.update({w["xid"]: time.monotonic() for w in falta()})
            else:
                time.sleep(0.35)
    return ws


def _trabajo(ws: list[dict]) -> None:
    """Off the interface thread: fill in what is not known of these windows."""
    now = time.monotonic()
    for pid in {w["pid"] for w in ws}:
        mine = [w for w in ws if w["pid"] == pid]
        asked = [w for w in mine if not _seguro(w["xid"])]
        old = [w for w in mine if (_info.get(w["xid"]) or {}).get("sig") != w["title"]
               or now - (_info.get(w["xid"]) or {}).get("t", 0) > _EDAD]
        if not asked and not old:
            continue
        for w in asked:
            try:
                got = st.uia(_vista, w["xid"], w["title"], timeout=4) or {}
            except Exception:  # noqa: BLE001
                got = {}
            if got.get("priv") is not None:
                w["priv"], w["dicho"] = got["priv"], got.get("cierto")
            w["app"] = bool(got.get("app"))
        rows, seen = [], False
        for h in hosts_de(pid):
            x = _ext_wins(h)
            seen = seen or x is not None
            rows += x or []
        pares = {w["xid"]: r for w, r in _parejas(mine, rows)} if rows else {}
        for w in mine:
            r = pares.get(w["xid"])
            if r and (r["score"] < 500 or len(mine) == 1):
                w["n"] = r["n"]
                if w["priv"] is None and r.get("priv") is not None and r["score"] < 500:
                    w["priv"], w["dicho"] = r["priv"], True  # the browser itself says so
            elif seen and w["priv"] is None and len(rows) < len(mine) and not r:
                w["priv"] = True  # the browser does not tell its extension about it
            if not r or r["score"] >= 500:
                try:
                    w["n"] = len(pestanas_ax(w)) or None
                except Exception:  # noqa: BLE001
                    pass
            was = _info.get(w["xid"]) or {}
            # «private» is certain at once; «normal» only when two looks agree (a title that is changing can lack its mark)
            sure = w["priv"] is True or w["priv"] is False and (w.get("dicho") or was.get("fijo") or was.get("priv") is False and now - was["t"] > 0.3)
            _info[w["xid"]] = {"pid": pid, "priv": w["priv"], "n": w["n"], "sig": w["title"], "fijo": bool(sure),
                               "app": bool(w.get("app") or was.get("app")),
                               "t": was["t"] if was.get("priv") is False and w["priv"] is False and not sure else now}
    for x in [x for x in _info if len(_info) > 200]:
        _info.pop(x, None)


def refrescar(budget: float = 0.25, contar: bool = True) -> None:
    """Before a turn (never on the interface thread): look again if something changed; waits at most `budget`, the
    rest is ready for the next look."""
    ws = ventanas()
    now = time.monotonic()
    if not any(not _seguro(w["xid"]) or (_info.get(w["xid"]) or {}).get("sig") != w["title"]
               or contar and now - (_info.get(w["xid"]) or {}).get("t", 0) > _EDAD for w in ws) and _apps[1]:
        return

    def run():
        if not _busy.acquire(timeout=5):
            return
        try:
            instalados()
            _trabajo(ws)
        except Exception as exc:  # noqa: BLE001
            print(f"browser_map: {type(exc).__name__}: {exc}", flush=True)
        finally:
            _busy.release()

    th = threading.Thread(target=run, daemon=True, name="aura-navegadores")
    th.start()
    # which kind of window it is must be known now; a tab count may come with the next look
    th.join(budget if budget > 1 or any(w["priv"] is None for w in ws) else min(budget, 0.1))


def privada(xid: int) -> bool | None:
    """True / False / None = unknown yet. Memory only."""
    return (_info.get(xid) or {}).get("priv")


def resumen() -> str:
    """Any thread, memory only: one line for the desktop state."""
    out, open_ = [], set()
    ks: dict[str, list] = {}
    for w in st.windows():
        pid = w.get_pid()
        if es_navegador(pid):
            ks.setdefault(kind(pid), []).append(_info.get(w.hwnd) or {})
    for k, ws in ks.items():
        open_.add(k)
        p = sum(1 for w in ws if w.get("priv"))
        q = sum(1 for w in ws if w.get("priv") is None)
        n = sum(w.get("n") or 0 for w in ws)
        s = f"{corto(k)} {len(ws)} ventana{'s' * (len(ws) > 1)}"
        note = [f"{p} privada{'s' * (p > 1)}"] * bool(p) + [f"{q} sin saber si privada{'s' * (q > 1)}"] * bool(q)
        out.append(s + (f" ({', '.join(note)})" if note else "") + (f", {n} pestaña{'s' * (n > 1)}" if n else ""))
    cl = [x["name"] for x in _apps[1] if x["kind"] not in open_]
    if not out and not cl:
        return ""
    return "Navegadores: " + ("; ".join(out) or "ninguno abierto") + "." + (f" Cerrados: {', '.join(cl)}." if cl else "")


# ------------------------------------------------------------------ choosing the window

def _tipo(name: str) -> str:
    import aura_browser as ab
    n = str(name or "").strip().lower()
    if n in ab.ALIASES:
        return ab.ALIASES[n]
    for x in st.norm(n).split():
        if x in ab.ALIASES:
            return ab.ALIASES[x]
    instalados()
    hit = next((x["kind"] for x in _apps[1] if st.norm(n) and st.norm(n) in st.norm(x["name"])), "")
    return hit or _kind_of(n) or st.norm(n).split(" ")[0]


def elegir(nav: str = "", priv: bool | None = None, vent: str = "", tiras: bool = False) -> tuple[dict | None, str, list[dict]]:
    """-> (window, why not, all). The one in front, else the one she is working on, else the last used; never one
    that does not fit what he named."""
    import desktop
    for _ in range(5):  # while the focus is moving nobody is in front: not the moment to choose
        if st.active_xid():
            break
        time.sleep(0.1)
    ws = asegurar()

    def first(c):
        return (next((w for w in c if w["front"]), None) or next((w for w in c if w["xid"] == desktop._target_xid), None)
                or next((w for w in c if w["xid"] == _ultima[0]), None)
                or next((w for w in c if not w["priv"]), None) or (c[0] if c else None))

    if tiras:
        ws = [w for w in ws if not w["app"]]  # to open a tab, a web app's window does not serve
    cur = first(ws)
    c, m = ws, re.search(r"0x[0-9a-f]+", str(vent).lower())
    if m:
        c = [w for w in ws if w["xid"] == int(m.group(0), 16)]
        return (c[0], "", ws) if c else (None, f"No hay ningún navegador en la ventana {m.group(0)}.", ws)
    nav = str(nav or "").strip().lower()
    if nav.startswith("otr") and cur:
        c = [w for w in c if w["kind"] != cur["kind"]]
    elif nav:
        k, _, pid = nav.partition("#")
        c = [w for w in c if w["kind"] == _tipo(k) and (not pid.isdigit() or w["pid"] == int(pid))]
    if priv is not None:
        c = [w for w in c if bool(w["priv"]) == priv]
    if str(vent).lower().startswith("otr") and cur:
        c = [w for w in c if w["xid"] != cur["xid"]]
        if len(c) > 1:
            return None, "Hay varias; di cuál con ventana=xid: " + "; ".join(f"{donde(w, [])} {w['xid']:#x}" for w in c[:6]), ws
    w = first(c)
    if w is None:
        what = " ".join(x for x in ("privada" if priv else "normal" if priv is False else "", f"de {corto(_tipo(nav))}"
                                    if nav and not nav.startswith("otr") else "") if x)
        return None, f"No hay otra ventana {what}".rstrip() + " abierta." if vent or nav.startswith("otr") else \
            f"No hay ventana {what}".rstrip() + " abierta.", ws
    return w, "", ws


_ultima = [0]


def donde(t: dict, ws: list[dict] | None = None) -> str:
    s = f"ventana {'privada ' if t.get('priv') else ''}de {corto(t['kind'])}"
    twins = [w for w in (ws if ws is not None else _wins) if w["kind"] == t["kind"] and bool(w["priv"]) == bool(t.get("priv"))]
    return s + (f" {t['xid']:#x}" if len(twins) > 1 else "")


# ------------------------------------------------------------------ opening one

_lanzado: dict = {}  # (kind, private) -> (when, hwnds before): a retry waits for that window, it does not open another


def _popen(argv: list[str]) -> int:
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=0x00000008 | 0x00000200,  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                         env={k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", k, re.I)})
    return p.pid


def lanzar(k: str, priv: bool, url: str, nueva: bool = False) -> tuple[dict | None, str]:
    """A window of this browser through its own program, checked: -> (window, why not). Its profile is the one of the
    running process; a closed browser starts the way the Start menu does it."""
    import aura_browser as ab
    ws = ventanas()
    app = next((x for x in instalados() if x["kind"] == k), None)
    run = next((w for w in ws if w["kind"] == k), None)
    if run:
        got = ab._browser_cmd(run["pid"])
        if got is None:
            return None, "No encontré el programa de ese navegador."
        exe, cmdline = got
        keep = ab._profile_args(cmdline)
        if keep is None:
            return None, "Ese navegador usa un perfil propio que no pude leer: no abrí nada."
        argv = [exe, *keep]
    elif app:
        exe, argv = app["argv"][0], list(app["argv"])
    else:
        have = ", ".join(x["name"] for x in instalados())
        return None, f"{corto(k)} no está instalado. Hay: {have}."
    if run or priv or nueva:
        argv.append(_flag_privada(k, exe) if priv else "--new-window")
    key, now = (k, priv), time.monotonic()
    before = {w["xid"] for w in ws}
    prev = _lanzado.get(key)
    if prev and now - prev[0] < 20:
        before = prev[1]
    else:
        _lanzado[key] = (now, before)
        try:
            _popen(argv + ([url] if url else []))
        except OSError as exc:
            _lanzado.pop(key, None)
            return None, f"No pude abrirlo: {type(exc).__name__}"
    end = now + (10 if run else 18)
    while time.monotonic() < end:
        time.sleep(0.15)
        new = [w for w in ventanas() if w["xid"] not in before and w["kind"] == k]
        if not new:
            continue
        w = None
        for _ in range(12):
            refrescar(1.0)
            w = next((w for w in ventanas() if w["xid"] == new[0]["xid"]), None)
            if w is None or w["priv"] or w["priv"] is False and _seguro(w["xid"]):
                break
            time.sleep(0.2)
        _lanzado.pop(key, None)
        if w is None:
            continue
        st.activate_verified(w["xid"])
        if w["priv"] is not None and w["priv"] != priv:
            return None, f"Se abrió una ventana de {corto(k)}, pero {'normal' if priv else 'privada'}: no es la que pediste."
        return w, ""
    return None, f"Lancé {corto(k)} pero su ventana no aparece todavía: mira ventanas antes de repetir."


# ------------------------------------------------------------------ hands without the extension (UI Automation + keyboard)

_reg: dict[int, dict] = {}  # tab number -> {rid, xid, pid, el}
_sig = [0]
ctx: dict = {}  # the window of the last leer done here: its numbers are desktop's element ids


def _rid(e) -> tuple:
    try:
        return tuple(e.GetRuntimeId() or ())
    except (comtypes.COMError, ValueError, TypeError):
        return ()


def _tiras(t: dict) -> list:
    """UIA thread: the tab elements of this window, in the order of the strip."""
    return _mirar_uia(t["xid"], t.get("title") or "")["tabs"]


def _titulo(name: str) -> str:
    """Chromium adds « - Uso de memoria: 23.9 MB» (and the like) to a tab's accessible name."""
    s = re.sub(r"\s+", " ", name or "").strip()
    try:
        s = st._clean_tab(s)
    except Exception:  # noqa: BLE001
        pass
    return re.sub(r":[^:]{3,40}:\s*[\d.,]+\s*[KMGT]\S{0,2}$", "", s).strip()


def _seleccionada(e) -> bool:
    _auto, U = st.UIA()
    try:
        return bool(e.GetCurrentPropertyValue(U.UIA_SelectionItemIsSelectedPropertyId))
    except (comtypes.COMError, ValueError, TypeError):
        return False


def pestanas_ax(t: dict) -> list[dict]:
    """[{v, title, active}] in the order of the strip; v is stable while the tab lives."""
    def ax():
        out = []
        for x in _tiras(t):
            rid = _rid(x)
            v = next((n for n, r in _reg.items() if r["pid"] == t["pid"] and rid and r["rid"] == rid), None)
            if v is None:
                _sig[0] += 1
                v = _sig[0]
            _reg[v] = {"rid": rid, "pid": t["pid"], "xid": t["xid"], "el": x}
            try:
                name = x.CurrentName or ""
            except comtypes.COMError:
                name = ""
            out.append({"v": v, "title": _titulo(name), "active": _seleccionada(x)})
        live = {o["v"] for o in out}
        for n in [n for n, r in _reg.items() if r["xid"] == t["xid"] and n not in live]:
            del _reg[n]
        return out
    return st.uia(ax, timeout=8) or []


def ventana_de_tab(v: int) -> dict | None:
    r = _reg.get(v)
    return next((w for w in ventanas() if w["xid"] == r["xid"]), None) if r else None


def _docs(t: dict) -> list:
    """UIA thread: the pages on screen in this window, largest first (its accessibility is woken up if it sleeps); a
    window off the screen or minimised still has its page: the largest one then."""
    import desktop
    docs = desktop._find_docs(t["xid"], poke=True)
    if docs:
        return docs
    auto, U = st.UIA()
    try:
        arr = auto.ElementFromHandle(t["xid"]).FindAllBuildCache(U.TreeScope_Descendants, auto.CreatePropertyCondition(
            U.UIA_ControlTypePropertyId, U.UIA_DocumentControlTypeId), desktop._cr("element"))
    except (comtypes.COMError, ValueError):
        return []
    out = []
    for k in range(arr.Length if arr else 0):
        d = arr.GetElement(k)
        r = desktop._rect_of(d)
        out.append((r[2] * r[3], d))
    out.sort(key=lambda x: -x[0])
    return [d for _a, d in out]


def _url_de(doc) -> str:
    _auto, U = st.UIA()
    try:
        v = doc.GetCurrentPropertyValue(U.UIA_ValueValuePropertyId)
    except (comtypes.COMError, ValueError, TypeError):
        v = ""
    return str(v or "")


def pagina(t: dict) -> dict:
    """{url, title} of its active tab ({} = it does not say)."""
    def ax():
        docs = _docs(t)
        if not docs:
            return {}
        d = docs[0]
        try:
            name = d.CurrentName or ""
        except comtypes.COMError:
            name = ""
        return {"url": _url_de(d), "title": name}
    try:
        return st.uia(ax, timeout=8) or {}
    except TimeoutError:
        return {}


def _plano_info(t: dict) -> dict:
    import desktop
    return desktop._alive(t["xid"]) or {"xid": t["xid"], "pid": t["pid"], "title": t.get("title", ""), "geom": t["geom"],
                                       "client": t["client"], "browser": True, "terminal": False}


def _texto(t: dict, limit: int, secs: float, ids: bool) -> tuple | None:
    """UIA thread: (title, address, text, cut) of the page on screen."""
    import desktop
    docs = _docs(t)
    if not docs:
        return None
    try:
        doc = docs[0].BuildUpdatedCache(desktop._cr("subtree"))
    except comtypes.COMError:
        return None
    txt, cut = desktop._flatten_page(doc, _plano_info(t), limit, time.monotonic() + secs, ids)
    return desktop._clean(doc.CachedName), _url_de(docs[0]), txt, cut


def _estado(t: dict) -> tuple:
    """What a press may change: page, its text (without our numbers), tabs, windows."""
    try:
        r = st.uia(_texto, t, 3000, 1.0, False, timeout=6)
    except TimeoutError:
        r = None
    url, txt = (r[1], r[2]) if r else ("", "")
    return url, txt, len(pestanas_ax(t)), len(ventanas())


def _host(u: str) -> str:
    return (urlsplit(u).hostname or "").removeprefix("www.")


def cargada(t: dict, url: str, was: str = "", secs: float = 8.0) -> tuple[bool, str]:
    """Wait until the window shows a page; -> (it did, «title» | address)."""
    end, p = time.monotonic() + secs, {}
    while time.monotonic() < end:
        p = pagina(t)
        u = p.get("url") or ""
        if re.match(r"(chrome-error|edge-error|about:(net|cert)error)", u):
            return False, "el navegador muestra un error: la dirección no cargó"
        if re.match(r"https?://", u) and (u != was or u.rstrip("/") == url.rstrip("/")
                                          or _host(u) == _host(url) and time.monotonic() > end - secs * 0.6):
            if p.get("title") or time.monotonic() > end - secs / 2:
                break
        time.sleep(0.2)
    else:
        return False, "la página aún no ha cargado" if p else "no puedo ver si la página cargó"
    return True, f"«{(p.get('title') or '')[:60]}» | {p['url'][:90]}"


def _teclear_dir(t: dict, text: str) -> bool:
    """Address bar: ctrl+l is the same in every browser and language. Delete drops the browser's own completion."""
    if not st.send_keys(t["xid"], "ctrl+l"):
        return False
    time.sleep(0.12)
    if st.active_xid() != t["xid"] or not st.type_text(text):
        return False
    time.sleep(0.05)
    return st.active_xid() == t["xid"] and st.key_combo("Delete", "Return")


def _abierta(t: dict, tabs: list[dict], url: str) -> dict | None:
    """The tab of this window already at that address (the active one by its page, the rest where the tree says)."""
    p = pagina(t).get("url") or ""
    path = urlsplit(url).path.strip("/") + urlsplit(url).query
    if p and (p.rstrip("/") == url.rstrip("/") or (not path and _host(p) == _host(url))):
        return next((x for x in tabs if x["active"]), None)
    return next((x for x in tabs if _abiertas.get(x["v"]) == (url, x["title"])), None)


_abiertas: dict[int, tuple] = {}  # tab she opened here -> (address asked, its title): a retry goes back to it


def _elemento(v: int):
    """UIA thread: the tab element of number v as it is now (found again by its runtime id if it went stale)."""
    r = _reg.get(v)
    if r is None:
        return None
    try:
        r["el"].CurrentControlType  # noqa: B018  (still alive?)
        return r["el"]
    except (comtypes.COMError, ValueError):
        pass
    w = {"xid": r["xid"], "title": st._text(r["xid"])}
    return next((x for x in _tiras(w) if _rid(x) == r["rid"]), None)


def _accion(el, *quales: str) -> bool:
    """UIA thread: the element's own action (no keys, no mouse): its default action first (Invoke / Select may wait
    ~2 s when this process may not take the foreground)."""
    _auto, U = st.UIA()
    pats = {"Legacy": (U.UIA_LegacyIAccessiblePatternId, U.IUIAutomationLegacyIAccessiblePattern, "DoDefaultAction"),
            "Select": (U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern, "Select"),
            "Invoke": (U.UIA_InvokePatternId, U.IUIAutomationInvokePattern, "Invoke")}
    for q in quales:
        pid, iface, call = pats[q]
        try:
            pat = el.GetCurrentPattern(pid)
            if not pat:
                continue
            pat = pat.QueryInterface(iface)
            if call == "DoDefaultAction" and not pat.CurrentDefaultAction:
                continue
            getattr(pat, call)()
            return True
        except (comtypes.COMError, ValueError, AttributeError):
            continue
    return False


def _ir(t: dict, v: int) -> tuple[bool, str]:
    def press():
        el = _elemento(v)
        return el is not None and _accion(el, "Legacy", "Select", "Invoke")

    now = None
    for i in range(2):
        now = next((x for x in pestanas_ax(t) if x["v"] == v), None)
        if now is None:
            return False, "Esa pestaña ya no existe: mira pestañas."
        if now["active"]:
            return True, now["title"]
        if i == 0:
            st.uia(press, timeout=6)
            for _ in range(12):
                time.sleep(0.1)
                if any(x["v"] == v and x["active"] for x in pestanas_ax(t)):
                    return True, now["title"]
    return False, f"No pude ponerme en «{now['title'][:50]}»."


def _cerrar(t: dict, v: int) -> tuple[bool, str]:
    tabs = pestanas_ax(t)
    me = next((x for x in tabs if x["v"] == v), None)
    if me is None:
        return False, "Esa pestaña ya no existe: mira pestañas."

    url = _abiertas.get(v, ("",))[0] or (pagina(t).get("url") or "" if me["active"] else "")  # to open it again if he asks

    def press():
        auto, U = st.UIA()
        el = _elemento(v)
        if el is None:
            return False
        try:
            btn = el.FindFirst(U.TreeScope_Descendants, auto.CreatePropertyCondition(
                U.UIA_ControlTypePropertyId, U.UIA_ButtonControlTypeId))
        except comtypes.COMError:
            return False
        return bool(btn) and _accion(btn, "Legacy", "Invoke")

    def gone():
        for _ in range(12):
            time.sleep(0.1)
            if not any(w["xid"] == t["xid"] for w in ventanas()) or all(x["v"] != v for x in pestanas_ax(t)):
                return True
        return False

    ok = bool(st.uia(press, timeout=6)) and gone()
    if not ok and _ir(t, v)[0]:  # a narrow strip hides that button
        ok = st.send_keys(t["xid"], "ctrl+w") and gone()
    if not ok:
        return False, f"No pude cerrar «{me['title'][:50]}»."
    _abiertas.pop(v, None)
    import reabrir
    reabrir.apuntar({"k": "pestana", "quien": "ella", "titulo": me["title"], "url": url, "nav": t["kind"], "priv": bool(t.get("priv"))})
    return True, f"Cerrada «{me['title'][:50]}»" + (": era la última, se cerró la ventana." if len(tabs) == 1 else ".")


def _por_programa(t: dict, url: str) -> bool:
    """A new tab with this address in this browser (normal or private as t), through its own program on its profile:
    no keys and no focus needed. The browser puts it in its last used window of that kind."""
    import aura_browser as ab
    got = ab._browser_cmd(t["pid"])
    keep = ab._profile_args(got[1]) if got else None
    if got is None or keep is None:
        return False
    try:
        _popen([got[0], *keep, *([_flag_privada(t["kind"], got[0])] if t.get("priv") else []), url])
    except OSError:
        return False
    return True


def _donde_llego(t: dict, antes: dict[int, int], secs: float = 8.0) -> dict | None:
    """The window (this one, or another of the same browser and kind) whose tabs grew after _por_programa."""
    end = time.monotonic() + secs
    while time.monotonic() < end:
        time.sleep(0.2)
        for w in [t, *[w for w in ventanas() if w["kind"] == t["kind"] and w["xid"] != t["xid"]
                       and bool(privada(w["xid"])) == bool(t.get("priv"))]]:
            if w["xid"] in antes and len(pestanas_ax(w)) > antes[w["xid"]]:
                return {**w, "priv": t.get("priv")} if w["xid"] == t["xid"] else {**w, "priv": privada(w["xid"])}
    return None


def _boton_nueva(t: dict) -> bool:
    """UIA thread: press the strip's «new tab» button: the first button after the tabs, outside them (every browser
    puts it there), by its own action."""
    auto, U = st.UIA()
    try:
        root = auto.ElementFromHandle(t["xid"])
    except (comtypes.COMError, ValueError):
        return False
    walker, tabs_vistas, seen = auto.ControlViewWalker, [False], [0]

    def dfs(e, d) -> object | None:
        try:
            c = walker.GetFirstChildElement(e)
        except (comtypes.COMError, ValueError):
            return None
        while c and seen[0] < 900:
            seen[0] += 1
            try:
                ct = c.CurrentControlType
            except (comtypes.COMError, ValueError):
                return None
            if ct == U.UIA_TabItemControlTypeId:
                tabs_vistas[0] = True
            elif ct == U.UIA_ButtonControlTypeId and tabs_vistas[0]:
                return c
            elif ct != U.UIA_DocumentControlTypeId and d < 14:
                hit = dfs(c, d + 1)
                if hit is not None:
                    return hit
            try:
                c = walker.GetNextSiblingElement(c)
            except (comtypes.COMError, ValueError):
                return None
        return None

    btn = dfs(root, 0)
    return btn is not None and _accion(btn, "Legacy", "Invoke")


def _abrir(t: dict, a: dict, url: str, busca: bool) -> tuple[bool, str]:
    nueva = str(a.get("nueva") or "").strip().lower()
    tabs = pestanas_ax(t)
    if not url:
        n0 = len(tabs)
        if not st.uia(_boton_nueva, t, timeout=8) and not st.send_keys(t["xid"], "ctrl+t"):
            return False, "No pude poner delante la ventana."
        for _ in range(15):
            time.sleep(0.1)
            if len(pestanas_ax(t)) > n0:
                return True, "Abrí una pestaña nueva"
        return False, "No se abrió la pestaña nueva."
    same = None if busca or nueva in ("no", "false", "0") else _abierta(t, tabs, url)
    if same and nueva != "otra" and (not nueva or _hecho[1:] == [same["v"], url] and time.monotonic() - _hecho[0] < 20):
        ok, why = _ir(t, same["v"])
        st.activate_verified(t["xid"])
        return ok, f"Ya estaba abierta: fui a la pestaña «{why[:50]}»" if ok else why
    was = pagina(t).get("url") or ""
    blank = bool(was) and not re.match(r"(https?|file|data|blob|view-source):", was)
    new = nueva not in ("no", "false", "0") and not blank
    aqui, blank_v = "", None
    if busca or not new:  # the address bar, with the keys: a phrase to search, or this very tab
        if busca and new:
            n0 = len(tabs)
            if not (st.uia(_boton_nueva, t, timeout=8) or st.send_keys(t["xid"], "ctrl+t")) or not espera_tabs(t, n0):
                return False, "No se abrió la pestaña nueva."
            was = ""
        if _teclear_dir(t, url):
            ok, what = cargada(t, url, was)
            v, tit = next(((x["v"], x["title"]) for x in pestanas_ax(t) if x["active"]), (None, ""))
            if v is not None:
                _abiertas[v], _hecho[:] = (url, tit), [time.monotonic(), v, url]
            head = ("Busqué en una pestaña nueva" if new else "Busqué en esta pestaña") if busca else "Fui a la dirección en esta pestaña"
            return ok, f"{head}: {what}" + (f" | tab {t['kind']}:v{v}" if v is not None else "")
        if busca:
            return False, "No pude escribir la búsqueda: no pude poner delante la ventana."
        if blank:
            blank_v = next((x["v"] for x in tabs if x["active"]), None)
        else:
            aqui = " (en una pestaña nueva: no pude poner delante la ventana para usar su barra de direcciones)"
    mias = [t, *[w for w in _wins if w["kind"] == t["kind"] and w["xid"] != t["xid"] and bool(privada(w["xid"])) == bool(t.get("priv"))]]
    antes = {w["xid"]: (len(tabs) if w["xid"] == t["xid"] else len(pestanas_ax(w))) for w in mias}
    if not _por_programa(t, url):
        return False, "No encontré el programa de ese navegador: no abrí nada."
    t2 = _donde_llego(t, antes)
    if t2 is None:
        return False, "Le pedí la página al navegador, pero no veo la pestaña nueva todavía: mira pestañas antes de repetir."
    ok, what = cargada(t2, url, "")
    en_vez = blank_v is not None and t2["xid"] == t["xid"]
    if en_vez:
        _cerrar_quieta(t, blank_v)  # the empty tab it would have used
    v, tit = next(((x["v"], x["title"]) for x in pestanas_ax(t2) if x["active"]), (None, ""))
    if v is not None:
        _abiertas[v], _hecho[:] = (url, tit), [time.monotonic(), v, url]
    head = "Fui a la dirección en esta pestaña" if en_vez else "Abrí una pestaña nueva"
    otra = f" (en otra {donde(t2, [])})" if t2["xid"] != t["xid"] else ""
    return ok, f"{head}{otra}{aqui}: {what}" + (f" | tab {t2['kind']}:v{v}" if v is not None else "")


def espera_tabs(t: dict, n0: int, secs: float = 2.0) -> bool:
    end = time.monotonic() + secs
    while time.monotonic() < end:
        time.sleep(0.1)
        if len(pestanas_ax(t)) > n0:
            return True
    return False


def _cerrar_quieta(t: dict, v: int) -> None:
    """Close an empty tab she replaced, by its own button (nothing to remember of it)."""
    def press():
        auto, U = st.UIA()
        el = _elemento(v)
        try:
            btn = el.FindFirst(U.TreeScope_Descendants, auto.CreatePropertyCondition(
                U.UIA_ControlTypePropertyId, U.UIA_ButtonControlTypeId)) if el is not None else None
        except comtypes.COMError:
            return False
        return bool(btn) and _accion(btn, "Legacy", "Invoke")
    try:
        st.uia(press, timeout=5)
    except Exception:  # noqa: BLE001
        pass


_hecho: list = [0.0, 0, ""]  # the last address opened here: when, tab, address
KEYS = {"enter": "Return", "intro": "Return", "esc": "Escape", "escape": "Escape", "arrowright": "Right", "arrowleft": "Left",
        "arrowup": "Up", "arrowdown": "Down", "pagedown": "Next", "pageup": "Prior", "space": "space", " ": "space",
        "backspace": "BackSpace", "delete": "Delete", "tab": "Tab", "home": "Home", "end": "End", "control": "ctrl", "meta": "super"}


def leer(t: dict) -> tuple[bool, str]:
    r = None
    for _i in range(4):
        try:
            r = st.uia(_texto, t, 6000, 3.0, True, timeout=12)
        except TimeoutError:
            r = None
        if r and r[2]:
            break
        time.sleep(0.4)
    if not r:
        return False, "Esta ventana no enseña su página por accesibilidad. Prueba elementos o ver_pantalla."
    ctx.clear()
    ctx.update(xid=t["xid"])
    return True, f"«{r[0][:70]}» | {r[1][:90]}\n{r[2][:5600]}" + ("\n(sigue: desplazar y leer)" if r[3] or len(r[2]) > 5600 else "")


def _tras(t: dict, before: tuple, r: dict) -> tuple[bool, str]:
    """The result with what really changed after it."""
    if not r.get("ok"):
        return False, r["text"]
    url, n0 = before[0], before
    for _i in range(8):
        time.sleep(0.2)
        if not any(w["xid"] == t["xid"] for w in ventanas()):
            return True, r["text"] + " → cambió: se cerró la ventana"
        now = _estado(t)
        if now != before:
            if now[0] != url:
                _ok, what = cargada(t, now[0], url, 5)
                return True, r["text"] + f" → cambió: navegó a {what}"
            ch = "se abrió otra pestaña" if now[2] > n0[2] else "se abrió otra ventana" if now[3] > n0[3] else "el contenido cambió"
            return True, r["text"] + f" → cambió: {ch}"
    return True, r["text"] + " → sin cambios"


def _pulsar_ax(rec: dict) -> str | None:
    """UIA thread: press a page element by its own action (a link, a button, a box): what worked, None if nothing."""
    import desktop
    el = desktop._valid(rec)
    if el is None:
        return None
    order = ("Toggle", "LegacyIAccessible", "Invoke") if rec["role"] in ("checkbox", "toggle") else (
        "LegacyIAccessible", "Invoke", "Toggle", "SelectionItem", "ExpandCollapse")
    return next((w for w in order if desktop._act(el, w)), None)


def _valor_ax(rec: dict, text: str) -> str | None:
    """UIA thread: a page field set to the text by its value; what it says now (None: it has no value to set)."""
    import desktop
    if rec["role"] not in ("edit", "password", "combo", "spinner"):
        return None
    el = desktop._valid(rec)
    p = desktop._pattern(el, "Value") if el is not None else None
    if p is None:
        return None
    try:
        if p.CurrentIsReadOnly:
            return None
        p.SetValue(text)
        time.sleep(0.05)
        got = str(p.CurrentValue or "")
    except comtypes.COMError:
        return None
    return got if rec["role"] == "password" or got == text else None


def _foco_ax(rec: dict) -> None:
    import desktop
    el = desktop._valid(rec)
    try:
        if el is not None:
            el.SetFocus()
    except comtypes.COMError:
        pass


def _rec(n, t: dict) -> tuple[dict | None, str]:
    import desktop
    rec = desktop._elements.get(n)
    if rec is None or rec["xid"] != t["xid"]:
        return None, "Ese número no es de esta ventana: vuelve a leer."
    return rec, ""


def ax(acc: str, t: dict, a: dict, v: int | None = None, url: str = "", busca: bool = False) -> tuple[bool, str]:
    """One action of `navegador` on this window without the extension -> (ok, text)."""
    import desktop
    _ultima[0] = t["xid"]
    desktop.set_target(t["xid"])
    if v is not None and acc not in ("ir_pestana", "cerrar_pestana"):
        ok, why = _ir(t, v)
        if not ok:
            return False, why
    if acc in ("leer", "avisos"):
        return leer(t)
    if acc == "ir_pestana":
        if v is None:
            return False, "Falta tab: el id de la pestaña."
        ok, why = _ir(t, v)
        if ok and st._yes(a.get("al_frente")):
            st.activate_verified(t["xid"])
        return ok, f"pestaña activa | {why}" if ok else why
    if acc == "cerrar_pestana":
        v = v if v is not None else next((x["v"] for x in pestanas_ax(t) if x["active"]), None)  # «close this tab»
        return _cerrar(t, v) if v is not None else (False, "Falta tab: el id de la pestaña a cerrar.")
    if acc == "abrir":
        return _abrir(t, a, url, busca)
    if acc in ("pulsar", "escribir"):
        try:
            n = int(a.get("n"))
        except (TypeError, ValueError):
            return False, "Falta n: el número del elemento (de leer)."
        rec, why = _rec(n, t)
        if rec is None:
            return False, why
        before = _estado(t)
        if acc == "pulsar":
            how = None if st._yes(a.get("doble")) else st.uia(_pulsar_ax, rec, timeout=8)
            if how:  # its own action: no mouse, the window may stay where it is
                return _tras(t, before, {"ok": True, "text": f"Pulsé «{rec['name']}»"})
            return _tras(t, before, desktop.pulsar({"id": n, "doble": a.get("doble")}))
        text = str(a.get("texto") or "")
        got = st.uia(_valor_ax, rec, text, timeout=8)
        if got is not None:  # written into the field by its value (no keys): the page gets its input event
            r = {"ok": True, "text": f"Escribí «{text[:60]}» en «{rec['name']}»"}
            if not st._yes(a.get("enter")):
                return True, r["text"] + (f" (ahora dice «{got[:80]}»)." if rec["role"] != "password" else ".")
            st.uia(_foco_ax, rec, timeout=5)
            if not st.send_keys(t["xid"], "Return"):
                return False, r["text"] + ", pero no pude pulsar Intro: no pude poner delante la ventana."
            return _tras(t, before, {"ok": True, "text": r["text"] + " y pulsé Intro"})
        r = desktop.escribir({"id": n, "texto": text, "enter": a.get("enter")})
        return _tras(t, before, r) if st._yes(a.get("enter")) else (bool(r["ok"]), r["text"])
    if acc == "tecla":
        combo = "+".join(KEYS.get(k.strip().lower(), k.strip()) for k in str(a.get("tecla") or "").split("+"))
        before = _estado(t)
        ok = st.send_keys(t["xid"], combo)
        return _tras(t, before, {"ok": ok, "text": f"tecla {a.get('tecla')}" if ok else "No pude poner delante la ventana."})
    if acc == "desplazar":
        d = str(a.get("dir") or "abajo").lower()
        if d in ("inicio", "fin"):
            ok = st.send_keys(t["xid"], "ctrl+Home" if d == "inicio" else "ctrl+End")
            return ok, f"Fui al {d} de la página." if ok else "No pude poner delante la ventana."
        r = desktop.desplazar({"xid": hex(t["xid"]), "direccion": d, "cantidad": 7})
        return bool(r["ok"]), f"Desplacé {d}." if r["ok"] else r["text"]
    return False, (f"{acc} necesita mi extensión, que no entra en esta ventana" + (
        " (él puede permitirla en InPrivate / incógnito, en la página de extensiones)." if t.get("priv") else ".") + (
        " Para el vídeo: tecla (space, f) o la herramienta media." if acc == "media" else ""))
