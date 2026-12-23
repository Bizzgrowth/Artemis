"""reabrir on Windows: what each window is, noted while it is open, and how to open it again (see reabrir.py).

- vigilar(): a light look at the app windows every second (EnumWindows: a few system calls, no UI Automation): a new
  window is noted once it settled (program, its arguments, packaged app id, document, terminal folder), its title is
  followed, and one that is gone becomes «closed» (reabrir.apuntar), by her if she had just asked to close it.
- _abrir_app(e): the program again, with its document or in its folder; a packaged app through its app id.
- _navegador_cerrado(e): the whole browser again, with the pages it had when it knows how (Chromium).
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from pathlib import Path

import reabrir as rb
import system_tools as st

_PASO = 1.0  # s between looks
_hilo: list = [None]
_nuevas: dict[int, float] = {}  # hwnd -> when it was first seen (noted once it settled)


def _vivas_ahora() -> dict[int, str]:
    """hwnd -> title of every app window, also the ones on another virtual desktop (cloaked). ~1 ms."""
    out: dict[int, str] = {}

    @st.WNDENUMPROC
    def cb(h, _l):
        h = h or 0
        try:
            if st._is_app_window(h):
                out[h] = st._text(h)
        except OSError:
            pass
        return True

    st.user32.EnumWindows(cb, 0)
    return out


def _carpeta(titulo: str) -> str:
    """A terminal's folder, when its title shows it («C:\\Users\\x\\proyecto», «PS C:\\...>», «usuario@pc: ~/x»)."""
    m = re.search(r"([A-Za-z]:\\[^<>:\"|?*\n]*?)\s*>?\s*$", titulo or "")
    p = m.group(1).strip() if m else rb._carpeta(titulo)
    return p if p and os.path.isabs(p) and os.path.isdir(p) else ""


def _recientes() -> list[tuple[float, str, str]]:
    """COM thread: the files Windows lists as used lately: [(when, name, path)], newest first."""
    from comtypes.client import CreateObject
    from comtypes.persist import IPersistFile
    from comtypes.shelllink import IShellLinkW, ShellLink
    d = Path(os.environ.get("APPDATA") or "") / "Microsoft" / "Windows" / "Recent"
    try:
        lnks = sorted(((e.stat().st_mtime, e.path) for e in os.scandir(d) if e.name.lower().endswith(".lnk")), reverse=True)[:80]
    except OSError:
        return []
    out = []
    for t, p in lnks:
        try:
            link = CreateObject(ShellLink)
            link.QueryInterface(IPersistFile).Load(p, 0)
            target = link.QueryInterface(IShellLinkW).GetPath(2)[0]
        except Exception:  # noqa: BLE001
            continue
        if target:
            out.append((t, os.path.basename(target), target))
    return out


_rec_cache: list = [-99.0, []]


def _documento(titulo: str, argv: list[str]) -> str:
    """The file that window showed: its name is in the title; where it is, the program's own arguments or the files
    Windows lists as recent know."""
    t = (titulo or "").lower()
    for x in argv[1:]:
        if x.startswith(("-", "/")) and not re.match(r"[A-Za-z]:\\", x):
            continue
        p = Path(x)
        try:
            if p.name and p.name.lower() in t and p.is_file():
                return str(p)
        except OSError:
            continue
    if time.monotonic() - _rec_cache[0] > 5:  # one look at the list serves several windows closing together
        try:
            _rec_cache[:] = [time.monotonic(), st.com(_recientes, timeout=8) or []]
        except Exception:  # noqa: BLE001
            _rec_cache[:] = [time.monotonic(), []]
    rec = _rec_cache[1]
    for _t, name, path in rec:
        if len(name) > 2 and name.lower() in t and os.path.isfile(path):
            return path
    return ""


def _mirar(h: int, titulo: str) -> None:
    """Once per window: note what will be needed when it is gone."""
    try:
        pid = st.real_pid(h)
        if pid in (0, os.getpid()):
            return
        w = st.Win(h)
        exe = st.proc_path(pid)
        try:
            import browser_map as bm
            nav = bm.es_navegador(pid) or st.is_browser_proc(pid)
        except Exception:  # noqa: BLE001
            nav = st.is_browser_proc(pid)
        old = rb._vivas.get(h) or {}
        rb._vivas[h] = {**old, "titulos": [(0.0, titulo)], "pid": pid, "app": st.proc_aumid(pid), "nombre": st.window_app(w),
                        "argv": (st.proc_cmdline(pid) or ([exe] if exe else []))[:40], "cwd": "", "exe": exe, "nav": nav,
                        "term": st.is_terminal(w)}
    except Exception as exc:  # noqa: BLE001
        print(f"reabrir: {type(exc).__name__}: {exc}", flush=True)


def _al_cerrar(h: int, ahora: str) -> None:
    """A window is gone."""
    v = rb._vivas.pop(h, None)
    if v is None:
        return
    titulo = rb._titulo(v, ahora)
    quien = "ella" if time.monotonic() - rb._mia.pop(h, -99) < 30 else "él"
    e = {"titulo": titulo, "quien": quien, "app": v.get("app", ""), "nombre": v.get("nombre", ""), "argv": v.get("argv"),
         "cwd": v.get("cwd", ""), "exe": v.get("exe", "")}
    if v.get("nav"):
        import browser_map as bm
        priv = bool(v.get("priv") or bm.privada(h))
        exe = (v.get("exe") or "").lower()
        k = bm._exes.get(exe) or bm._kind_of(f"{os.path.basename(exe)} {v.get('nombre')}") or (
            bm.kind(v["pid"]) if v.get("pid") else "")
        e.update(k="ventana", nav=k, tabs=v.get("tabs") or [], priv=priv, titulo=st.strip_browser(titulo))
    elif v.get("term"):
        e.update(k="app", carpeta=_carpeta(titulo))
    else:
        e.update(k="app", doc=_documento(titulo, v.get("argv") or []))
    rb.apuntar(e)


def _ronda(antes: dict[int, str]) -> dict[int, str]:
    ahora = _vivas_ahora()
    t = time.monotonic()
    for h, tit in ahora.items():
        v = rb._vivas.get(h)
        if v is None or "pid" not in v:
            first = _nuevas.setdefault(h, t)
            if t - first >= 1.0 or not antes:  # its program and title settle first (at startup: at once)
                _nuevas.pop(h, None)
                _mirar(h, tit)
        elif tit != antes.get(h) and tit:
            v["titulos"] = [*v["titulos"][-3:], (t, tit)]
    for h in [h for h in antes if h not in ahora]:
        _nuevas.pop(h, None)
        if h in rb._vivas and "pid" in rb._vivas[h]:
            _al_cerrar(h, antes.get(h, ""))
        else:
            rb._vivas.pop(h, None)
    return ahora


def vigilar() -> None:
    """Any thread, once at startup: the closed list from the disk and the look at the windows, on its own thread."""
    if _hilo[0] is not None and _hilo[0].is_alive():
        return
    rb._cargar()

    def loop():
        antes: dict[int, str] = {}
        while True:
            try:
                antes = _ronda(antes)
            except Exception as exc:  # noqa: BLE001
                print(f"reabrir: {type(exc).__name__}: {exc}", flush=True)
            time.sleep(_PASO)

    _hilo[0] = threading.Thread(target=loop, name="aura-reabrir", daemon=True)
    _hilo[0].start()


# ------------------------------------------------------------------ bringing it back

def _lanzar(argv: list[str], cwd: str | None = None) -> int:
    p = subprocess.Popen(argv, cwd=cwd if cwd and os.path.isdir(cwd) else None, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=0x00000008 | 0x00000200, env=rb._entorno())  # DETACHED | NEW_PROCESS_GROUP
    threading.Thread(target=p.wait, daemon=True).start()
    return p.pid


def _esperar(e: dict, before: set[int], doc: str, secs: float = 12.0) -> int:
    """The window that came back: new, of that program (or that packaged app), or showing that document."""
    exe, aumid = (e.get("exe") or (e.get("argv") or [""])[0] or "").lower(), e.get("app") or ""
    name = os.path.basename(doc).lower() if doc else ""
    end = time.monotonic() + secs
    while time.monotonic() < end:
        for h, tit in _vivas_ahora().items():
            pid = st.real_pid(h)
            mine = (exe and st.proc_path(pid).lower() == exe) or (aumid and st.proc_aumid(pid) == aumid)
            if h not in before and mine or name and name in (tit or "").lower() and mine:
                return h
        time.sleep(0.2)
    return 0


def _abrir_app(e: dict) -> tuple[bool, str]:
    before = set(_vivas_ahora())
    argv = [x for x in (e.get("argv") or []) if x]
    exe = e.get("exe") or (argv[0] if argv else "")
    doc = e.get("doc") if e.get("doc") and os.path.isfile(e["doc"]) else ""
    carpeta = e.get("carpeta") if e.get("carpeta") and os.path.isdir(e["carpeta"]) else ""
    packaged = "\\windowsapps\\" in exe.lower()  # a packaged app's program cannot be started by its path
    try:
        con_doc = bool(doc) and any(os.path.normcase(x) == os.path.normcase(doc) for x in argv[1:])
        if carpeta and exe and not packaged:
            _lanzar([exe], carpeta)
        elif con_doc and os.path.isfile(argv[0]) and not packaged:  # it was started with it: the same command again
            _lanzar(argv, e.get("cwd") or None)
        elif doc and exe and os.path.isfile(exe) and not packaged:
            _lanzar([exe, doc])
        elif doc:
            ok, why = st.shell_open(doc)
            if not ok:
                return False, f"No pude abrir {os.path.basename(doc)}: {why}"
        elif e.get("app"):
            ok, why = st.shell_open("shell:AppsFolder\\" + e["app"])
            if not ok:
                return False, f"No pude abrirla: {why}"
        elif argv and os.path.isfile(argv[0]) and not packaged:
            _lanzar(argv, e.get("cwd") or None)
        else:
            return False, "No sé con qué programa se abría."
    except OSError as exc:
        return False, f"No pude abrirla: {exc.strerror or exc}"
    h = _esperar(e, before, doc)
    if not h:
        return False, "La lancé, pero su ventana no aparece todavía."
    st.activate_verified(h)
    return True, (f"con {os.path.basename(doc)}" if doc else f"en {carpeta}" if carpeta else "")


def _navegador_cerrado(e: dict) -> tuple[bool, str]:
    """The whole browser was closed: start it again with the pages it had, if it knows how."""
    import browser_map as bm
    app = next((x for x in bm.instalados() if x["kind"] == e.get("nav")), None)
    if app is None:
        return False, f"{str(e.get('nav')).capitalize()} no está instalado."
    before = {w["xid"] for w in bm.ventanas()}
    exe = app["argv"][0]
    keep = [x for x in (e.get("argv") or [])[1:] if x.startswith(("--user-data-dir", "--profile-directory"))]
    again = ["--restore-last-session"] if bm._es_chromium(exe) else []
    bm._popen([exe, *keep, *again])
    for _ in range(80):
        time.sleep(0.2)
        if any(w["xid"] not in before and w["kind"] == e.get("nav") for w in bm.ventanas()):
            return True, "con las páginas que tenía" if again else "sus pestañas: menú Historial, Restaurar sesión anterior"
    return False, "Lo lancé, pero su ventana no aparece todavía."
