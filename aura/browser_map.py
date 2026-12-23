"""One picture of every browser: browsers -> windows (normal / private, which is in front) -> tabs, with or without
Artemis's extension, and the hands for the windows the extension does not reach (AT-SPI + keyboard).

- mirar() / refrescar(): the picture. Cheap: X windows from Wnck; private or not is asked ONCE per window (it never
  changes) off the GTK thread; tab counts from the extension, else from the accessible tab strip. wdesc()/snapshot() of
  desktop.py read it from memory.
- Private is told without words of any language: Chromium gives assistive tech the window title plus « (Incognito)» in
  the browser's language (checked in es, en, de, fr, ja, zh, ar) while the X title lacks it; Firefox puts a toolbar
  item with the id/class private-browsing-indicator; else, a window the browser does not report to its extension.
- ax(): the actions of the tool `navegador` on such a window (aura_browser.navegador decides who does it).
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from urllib.parse import urlsplit

from gi.repository import Atspi, Gio, GLib, Wnck

import browser_host
import prioridad
import system_tools as st

Role, State = Atspi.Role, Atspi.StateType
_info: dict[int, dict] = {}  # xid -> {pid, priv, n, sig, t, tries}
_wins: list[dict] = []  # the last look, front first
_lock = threading.Lock()
_busy = threading.Lock()
_apps: list = [0.0, []]
_EDAD = 12.0  # s a tab count is good for while nothing seems to have changed


# ------------------------------------------------------------------ which browsers

def _kind_of(probe: str) -> str:
    probe = probe.lower()
    return next((name for key, name in browser_host.KINDS if key in probe), "")


def kind(pid: int) -> str:
    n = st.proc_name(pid)
    return _kind_of(n) or st.norm(n).split(" ")[0] or "navegador"


def nombre(k: str) -> str:
    return next((x["name"] for x in _apps[1] if x["kind"] == k), "") or k.capitalize()


def corto(k: str) -> str:
    return k.split("#")[0].capitalize()


def instalados() -> list[dict]:
    """Browsers of the menu (never on the GTK thread): [{kind, name, argv, priv, nueva}]. The private / new-window
    commands are the menu's own actions of each browser: no table of flags to keep."""
    if _apps[1] and time.monotonic() - _apps[0] < 300:
        return _apps[1]
    out: list[dict] = []
    for app in Gio.AppInfo.get_all():
        try:
            if "WebBrowser" not in (app.get_categories() or "").split(";") or not app.should_show():
                continue
            argv = st.command_argv(app.get_commandline() or "")
            if not argv:
                continue
            k = _kind_of(f"{os.path.basename(argv[0])} {app.get_id()}") or st.norm(os.path.basename(argv[0])).split(" ")[0]
            if any(x["kind"] == k for x in out):
                continue
            row = {"kind": k, "name": app.get_name() or k, "argv": argv, "priv": None, "nueva": None}
            kf = GLib.KeyFile()
            kf.load_from_file(app.get_filename(), GLib.KeyFileFlags.NONE)
            for act in app.list_actions():
                try:
                    cmd = st.command_argv(kf.get_string(f"Desktop Action {act}", "Exec"))
                except GLib.Error:
                    continue
                if re.search(r"private|incognito", act, re.I):
                    row["priv"] = row["priv"] or cmd
                elif re.search(r"new.?window", act, re.I):
                    row["nueva"] = row["nueva"] or cmd
            out.append(row)
            exe = st.norm(os.path.basename(os.path.realpath(argv[0])))
            if exe not in ("flatpak", "snap", "env", "sh", "bash"):
                st.MORE_BROWSERS.add(exe)
        except (GLib.Error, AttributeError, TypeError):
            continue
    _apps[0], _apps[1] = time.monotonic(), out
    return out


def por_defecto() -> str:
    app = Gio.AppInfo.get_default_for_uri_scheme("https")
    k = _kind_of(f"{app.get_executable()} {app.get_id()}") if app else ""
    have = [x["kind"] for x in instalados()]
    return k if k in have else have[0] if have else k


# ------------------------------------------------------------------ windows

def ventanas() -> list[dict]:
    """Every browser window, front first: {xid, pid, kind, title, geom, front, priv, n}. Any thread, ~1 ms."""
    def main():
        scr = st._screen()
        act = scr.get_active_window()
        up = act.get_transient() if act is not None and act.get_window_type() != Wnck.WindowType.NORMAL else None
        ax = (up or act).get_xid() if act is not None else 0  # a bubble or dialog of the browser: its window is the one
        out = []
        for w in reversed(scr.get_windows_stacked() or []):
            if w.get_window_type() == Wnck.WindowType.NORMAL and not w.is_skip_tasklist() and st.is_browser_proc(w.get_pid()):
                out.append({"xid": w.get_xid(), "pid": w.get_pid(), "title": w.get_name() or "", "front": w.get_xid() == ax,
                            "geom": tuple(w.get_geometry()), "client": tuple(w.get_client_window_geometry()),
                            "browser": True, "terminal": False, "app": w.get_role() == "pop-up"})  # a web app's own window: no tabs
        out.sort(key=lambda w: not w["front"])
        return out

    ws = st.on_main(main)
    for w in ws:
        i = _info.get(w["xid"]) or {}
        same = i.get("pid") == w["pid"]
        w.update(kind=kind(w["pid"]), priv=i.get("priv") if same else None, n=i.get("n") if same else None)
    _wins[:] = ws
    return ws


def _limpio(s: str) -> str:
    return re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", s or "").strip()


def _cola(name: str, title: str) -> str | None:
    """What the browser adds to the window title for assistive tech; None = the two cannot be compared."""
    n, t = _limpio(name), _limpio(title)
    if t and n.startswith(t):
        return n[len(t):].strip()
    prod = re.split(r" [-–—] ", t)[-1]  # the page's name changed between the two looks: compare from the product on
    if prod != t and prod in n:
        return n.rpartition(prod)[2].strip()
    return None


def _priv_frame(frame, title: str) -> bool | None:
    """AT-SPI thread: is this top-level a private window? None = it does not say."""
    import desktop
    if "[InPrivate]" in title:  # Edge's own mark, the same in every language
        return True
    c = _cola(frame.get_name() or "", title)
    if c and c[0] in "(（[":
        return True
    try:
        at = {str(k).lower(): str(v) for k, v in (frame.get_attributes() or {}).items()}
    except GLib.Error:
        return None
    if "BrowserRootView" in at.get("class", "") and c is not None:
        return False
    bars = [b for b in desktop._children(frame) if desktop._role(b) == Role.TOOL_BAR]
    strip = False
    for b in bars:
        for x in desktop._children(b):
            try:
                a = x.get_attributes() or {}
            except GLib.Error:
                continue
            tag = f"{a.get('id', '')} {a.get('class', '')}"
            if "private-browsing-indicator" in tag:
                return True
            strip = strip or "tabbrowser-tabs" in tag
    return False if strip else None


def _parejas(wins: list[dict], rows: list[dict]) -> list[tuple[dict, dict]]:
    """Which row (an accessible frame, or a window as the extension tells it: name, geo, front, priv) is each X
    window. One to one; the same title on two maximised windows is settled by focus, privacy and creation order."""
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


def _frames(app) -> list[dict]:
    """AT-SPI thread: the named top-levels of an app (Chromium also lists its own unnamed popups)."""
    import desktop
    out = []
    for f in desktop._children(app, 60):
        try:
            f.clear_cache_single()  # its name as it is now, not as it was
            nm, ss = f.get_name() or "", f.get_state_set()
        except GLib.Error:
            continue
        if nm:
            out.append({"acc": f, "name": nm, "geo": desktop._ext(f), "front": ss.contains(State.ACTIVE)})
    return out


def marco(app, info: dict):
    """AT-SPI thread: the accessible frame of this window, None when the usual way (title and place) is enough."""
    mine = [w for w in _wins if w["pid"] == info["pid"]]
    if len(mine) < 2 or all(w["xid"] != info["xid"] for w in mine):
        return None
    fr = _frames(app)
    tit = {w["xid"]: w["title"] for w in mine}
    for r in fr:
        t = next((t for t in tit.values() if _cola(r["name"], t) is not None), "")
        c = _cola(r["name"], t) if t else None
        r["priv"] = True if c and c[0] in "(（[" else None
    return next((r["acc"] for w, r in _parejas(mine, fr) if w["xid"] == info["xid"]), None)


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


def asegurar() -> list[dict]:
    """Before acting: every window known for sure, private or normal (a new normal one costs a third of a second, once)."""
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


_mudas: dict[int, float] = {}  # xid -> when it could not be told whether it is private


def _trabajo(ws: list[dict]) -> None:
    """Off the GTK thread: fill in what is not known of these windows."""
    now = time.monotonic()
    for pid in {w["pid"] for w in ws}:
        mine = [w for w in ws if w["pid"] == pid]
        asked = [w for w in mine if not _seguro(w["xid"])]
        old = [w for w in mine if (_info.get(w["xid"]) or {}).get("sig") != w["title"]
               or now - (_info.get(w["xid"]) or {}).get("t", 0) > _EDAD]
        if not asked and not old:
            continue
        if asked:
            def ax():
                import desktop
                app = desktop._app_of(pid)
                return {} if app is None else {w["xid"]: _priv_frame(r["acc"], w["title"])
                                               for w, r in _parejas(mine, _frames(app))}
            try:
                got = st.atspi(ax, timeout=4) or {}
            except Exception:  # noqa: BLE001
                got = {}
            for w in asked:
                if got.get(w["xid"]) is not None:
                    w["priv"] = got[w["xid"]]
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
                    w["n"] = st.atspi(lambda w=w: len(_tiras(w)[1]), timeout=3) or None
                except Exception:  # noqa: BLE001
                    pass
            was = _info.get(w["xid"]) or {}
            # «private» is certain at once; «normal» only when two looks agree (a title that is changing can lack its mark)
            sure = w["priv"] is True or w["priv"] is False and (w.get("dicho") or was.get("fijo") or was.get("priv") is False and now - was["t"] > 0.3)
            _info[w["xid"]] = {"pid": pid, "priv": w["priv"], "n": w["n"], "sig": w["title"], "fijo": bool(sure),
                               "t": was["t"] if was.get("priv") is False and w["priv"] is False and not sure else now}
    for x in [x for x in _info if len(_info) > 200]:
        _info.pop(x, None)


def refrescar(budget: float = 0.25, contar: bool = True) -> None:
    """Before a turn (never on the GTK thread): look again if something changed; waits at most `budget`, the rest is
    ready for the next look."""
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
    """GTK thread, memory only: one line for the desktop state."""
    out, open_ = [], set()
    ks: dict[str, list] = {}
    for w in st.windows():
        if st.is_browser_proc(w.get_pid()):
            ks.setdefault(kind(w.get_pid()), []).append(_info.get(w.get_xid()) or {})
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
    return _kind_of(n) or st.norm(n).split(" ")[0]


def elegir(nav: str = "", priv: bool | None = None, vent: str = "", tiras: bool = False) -> tuple[dict | None, str, list[dict]]:
    """-> (window, why not, all). The one in front, else the one she is working on, else the last used; never one
    that does not fit what he named."""
    import desktop
    for _ in range(5):  # while the focus is moving nobody is in front: not the moment to choose
        if st.on_main(st.active_xid):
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

_lanzado: dict = {}  # (kind, private) -> (when, xids before): a retry waits for that window, it does not open another


def _popen(argv: list[str]) -> None:
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         env={k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", k, re.I)})
    prioridad.suelta(p.pid)


def lanzar(k: str, priv: bool, url: str, nueva: bool = False) -> tuple[dict | None, str]:
    """A window of this browser through its own command, checked: -> (window, why not). Its profile is the one of the
    running process; a closed browser starts the way the menu does it, with page accessibility on."""
    import aura_browser as ab
    ws = ventanas()
    app = next((x for x in instalados() if x["kind"] == k), None)
    run = next((w for w in ws if w["kind"] == k), None)
    flag = next((x for x in reversed((app or {}).get("priv" if priv else "nueva") or []) if x.startswith("-")),
                ab._private_flag(k) if priv else "--new-window")
    if run:
        try:
            exe = os.path.realpath(f"/proc/{run['pid']}/exe")
            with open(f"/proc/{run['pid']}/cmdline", encoding="utf-8", errors="replace") as f:
                keep = ab._profile_args(f.read())
        except OSError:
            return None, "No encontré el programa de ese navegador."
        if keep is None:
            return None, "Ese navegador usa un perfil propio que no pude leer: no abrí nada."
        box = app and re.search(r"flatpak|/snap/|^snap ", " ".join(app["argv"]))
        argv = [*(app["argv"] if box or not os.path.exists(exe) and app else [exe]), *keep]
    elif app:
        argv = st.a11y_launch_argv(" ".join(app["argv"])) or list(app["argv"])
    else:
        have = ", ".join(x["name"] for x in instalados())
        return None, f"{corto(k)} no está instalado. Hay: {have}."
    if run or priv or nueva:
        argv.append(flag)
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


# ------------------------------------------------------------------ hands without the extension (AT-SPI + keyboard)

_reg: dict[int, dict] = {}  # tab number -> {path, xid, pid, acc}
_sig = [0]
ctx: dict = {}  # the window of the last leer done here: its numbers are desktop's element ids


def _marco_de(t: dict):
    import desktop
    app = desktop._app_of(t["pid"])
    return desktop._frame_of(app, t) if app is not None else None


def _tiras(t: dict) -> tuple:
    """AT-SPI thread: (frame, [tab]) of this window; its tree is woken up if it sleeps."""
    import desktop
    fr = _marco_de(t)
    if fr is None:
        return None, []
    for i in range(4):
        tabs = st._tabs(fr)
        if tabs or i == 3:
            return fr, tabs
        desktop._poke(fr)
        time.sleep(0.15 * (i + 1))
    return fr, []


def _titulo(name: str) -> str:
    """Chromium adds «: memory use: 23.9 MB» to a tab's accessible name."""
    return re.sub(r":[^:]{3,40}:\s*[\d.,]+\s*[KMGT]\S{0,2}$", "", re.sub(r"\s+", " ", name or "")).strip()


def pestanas_ax(t: dict) -> list[dict]:
    """[{v, title, active}] in the order of the strip; v is stable while the tab lives."""
    def ax():
        out = []
        for x in _tiras(t)[1]:
            v = next((n for n, r in _reg.items() if r["pid"] == t["pid"] and r["path"] == x.path), None)
            if v is None:
                _sig[0] += 1
                v = _sig[0]
            _reg[v] = {"path": x.path, "pid": t["pid"], "xid": t["xid"], "acc": x}
            out.append({"v": v, "title": _titulo(x.get_name()), "active": st._selected(x)})
        live = {o["v"] for o in out}
        for n in [n for n, r in _reg.items() if r["xid"] == t["xid"] and n not in live]:
            del _reg[n]
        return out
    return st.atspi(ax, timeout=8) or []


def ventana_de_tab(v: int) -> dict | None:
    r = _reg.get(v)
    return next((w for w in ventanas() if w["xid"] == r["xid"]), None) if r else None


def _doc(t: dict):
    """AT-SPI thread: the page on screen in this window."""
    import desktop
    fr = _marco_de(t)
    docs = desktop._find_docs(fr, time.monotonic() + 2.0, poke=True) if fr is not None else []
    return max(docs, key=lambda d: desktop._ext(d)[2] * desktop._ext(d)[3], default=None)


def pagina(t: dict) -> dict:
    """{url, title} of its active tab ({} = it does not say)."""
    def ax():
        import desktop
        import formularios
        d = _doc(t)
        return {} if d is None else {"url": formularios._url(d), "title": desktop._name(d)}
    try:
        return st.atspi(ax, timeout=8) or {}
    except TimeoutError:
        return {}


def _estado(t: dict) -> tuple:
    """What a press may change: page, its text (without our numbers), tabs, windows."""
    def ax():
        import desktop
        d = _doc(t)
        if d is None:
            return "", ""
        import formularios
        txt = desktop._flatten_page(d, t, 3000, time.monotonic() + 1.0, False)[0]
        return formularios._url(d), txt
    try:
        url, txt = st.atspi(ax, timeout=6)
    except TimeoutError:
        url, txt = "", ""
    return url, txt, len(pestanas_ax(t)), len(ventanas())


def _host(u: str) -> str:
    return (urlsplit(u).hostname or "").removeprefix("www.")


def cargada(t: dict, url: str, was: str = "", secs: float = 8.0) -> tuple[bool, str]:
    """Wait until the window shows a page; -> (it did, «title» | address)."""
    end, p = time.monotonic() + secs, {}
    while time.monotonic() < end:
        p = pagina(t)
        u = p.get("url") or ""
        if re.match(r"(chrome-error|about:(net|cert)error)", u):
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
    import formularios
    if not st.send_keys(t["xid"], "ctrl+l"):
        return False
    time.sleep(0.12)
    if st.on_main(st.active_xid) != t["xid"] or not formularios._type(text):
        return False
    time.sleep(0.05)
    return st.on_main(st.active_xid) == t["xid"] and st.xdo("key", "--clearmodifiers", "--delay", "30", "--", "Delete", "Return")


def _abierta(t: dict, tabs: list[dict], url: str) -> dict | None:
    """The tab of this window already at that address (the active one by its page, the rest where the tree says)."""
    p = pagina(t).get("url") or ""
    path = urlsplit(url).path.strip("/") + urlsplit(url).query
    if p and (p.rstrip("/") == url.rstrip("/") or (not path and _host(p) == _host(url))):
        return next((x for x in tabs if x["active"]), None)
    return next((x for x in tabs if _abiertas.get(x["v"]) == (url, x["title"])), None)


_abiertas: dict[int, tuple] = {}  # tab she opened here -> (address asked, its title): a retry goes back to it


def _ir(t: dict, v: int) -> tuple[bool, str]:
    def press():
        x = _reg[v]["acc"]
        ai = x.get_action_iface()
        for k in range(ai.get_n_actions() if ai else 0):
            if "menu" not in ai.get_action_name(k).lower():
                return bool(ai.do_action(k))
        return False

    for i in range(2):
        now = next((x for x in pestanas_ax(t) if x["v"] == v), None)
        if now is None:
            return False, "Esa pestaña ya no existe: mira pestañas."
        if now["active"]:
            return True, now["title"]
        if i == 0:
            st.atspi(press, timeout=5)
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
        import desktop
        for c in desktop._children(_reg[v]["acc"]):
            if desktop._role(c) == Role.PUSH_BUTTON and "close" in (c.get_attributes() or {}).get("class", "").lower():
                ai = c.get_action_iface()
                return bool(ai and ai.do_action(0))
        return False

    def gone():
        for _ in range(12):
            time.sleep(0.1)
            if not any(w["xid"] == t["xid"] for w in ventanas()) or all(x["v"] != v for x in pestanas_ax(t)):
                return True
        return False

    ok = bool(st.atspi(press, timeout=5)) and gone()
    if not ok and _ir(t, v)[0]:  # a narrow strip hides that button
        ok = st.send_keys(t["xid"], "ctrl+w") and gone()
    if not ok:
        return False, f"No pude cerrar «{me['title'][:50]}»."
    _abiertas.pop(v, None)
    import reabrir
    reabrir.apuntar({"k": "pestana", "quien": "ella", "titulo": me["title"], "url": url, "nav": t["kind"], "priv": bool(t.get("priv"))})
    return True, f"Cerrada «{me['title'][:50]}»" + (": era la última, se cerró la ventana." if len(tabs) == 1 else ".")


def _abrir(t: dict, a: dict, url: str, busca: bool) -> tuple[bool, str]:
    nueva = str(a.get("nueva") or "").strip().lower()
    tabs = pestanas_ax(t)
    if not url:
        n0 = len(tabs)
        if not st.send_keys(t["xid"], "ctrl+t"):
            return False, "No pude poner delante la ventana."
        time.sleep(0.4)
        return (True, "Abrí una pestaña nueva") if len(pestanas_ax(t)) > n0 else (False, "No se abrió la pestaña nueva.")
    same = None if busca or nueva in ("no", "false", "0") else _abierta(t, tabs, url)
    if same and nueva != "otra" and (not nueva or _hecho[1:] == [same["v"], url] and time.monotonic() - _hecho[0] < 20):
        ok, why = _ir(t, same["v"])
        st.activate_verified(t["xid"])
        return ok, f"Ya estaba abierta: fui a la pestaña «{why[:50]}»" if ok else why
    was = pagina(t).get("url") or ""
    blank = bool(was) and not re.match(r"(https?|file|data|blob|view-source):", was)
    new = nueva not in ("no", "false", "0") and not blank
    if new:
        if not st.send_keys(t["xid"], "ctrl+t"):
            return False, "No pude poner delante la ventana: no abrí nada."
        for _ in range(20):
            time.sleep(0.1)
            now = pestanas_ax(t)
            if len(now) > len(tabs):
                break
        else:
            if tabs:
                return False, "No se abrió la pestaña nueva."
        was = ""
    if not _teclear_dir(t, url):
        return False, "No pude escribir la dirección: la ventana perdió el foco."
    ok, what = cargada(t, url, was)
    v, tit = next(((x["v"], x["title"]) for x in pestanas_ax(t) if x["active"]), (None, ""))
    if v is not None:
        _abiertas[v], _hecho[:] = (url, tit), [time.monotonic(), v, url]
    head = "Busqué en una pestaña nueva" if busca else "Abrí una pestaña nueva" if new else "Fui a la dirección en esta pestaña"
    return ok, f"{head}: {what}" + (f" | tab {t['kind']}:v{v}" if v is not None else "")


_hecho: list = [0.0, 0, ""]  # the last address opened here: when, tab, address
KEYS = {"enter": "Return", "intro": "Return", "esc": "Escape", "escape": "Escape", "arrowright": "Right", "arrowleft": "Left",
        "arrowup": "Up", "arrowdown": "Down", "pagedown": "Next", "pageup": "Prior", "space": "space", " ": "space",
        "backspace": "BackSpace", "delete": "Delete", "tab": "Tab", "home": "Home", "end": "End", "control": "ctrl", "meta": "super"}


def leer(t: dict) -> tuple[bool, str]:
    import desktop
    import formularios

    def ax():
        d = _doc(t)
        if d is None:
            return None
        txt, cut = desktop._flatten_page(d, t, 6000, time.monotonic() + 3.0, True)
        return desktop._name(d), formularios._url(d), txt, cut

    r = None
    for i in range(4):
        r = st.atspi(ax, timeout=12)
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
    for i in range(8):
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
            return _tras(t, before, desktop.pulsar({"id": n, "doble": a.get("doble")}))
        r = desktop.escribir({"id": n, "texto": str(a.get("texto") or ""), "enter": a.get("enter")})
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
        " (él puede permitirla en incógnito, en la página de extensiones)." if t.get("priv") else ".") + (
        " Para el vídeo: tecla (space, f) o la herramienta media." if acc == "media" else ""))
