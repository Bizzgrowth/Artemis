"""Artemis's hands and eyes on Windows: the desktop through the OS's own APIs, screenshots only as a last resort.

- windows: Win32 (EnumWindows, DWM, SetForegroundWindow verified, ShowWindow, SetWindowPos on the monitor's work
  area, WM_CLOSE); virtual desktops through IVirtualDesktopManager and the standard Win+Ctrl+arrow keys
- apps: the Start menu's list (shell:AppsFolder), launched with ShellExecuteW
- taskbar: UI Automation on the taskbar (Shell_TrayWnd): its buttons with their exact screen positions
- buttons, fields, tabs, page links, terminal text: UI Automation on one dedicated thread, with exact screen
  positions; acting through the element's own patterns (Invoke, Toggle, SelectionItem, ExpandCollapse, Value,
  LegacyIAccessible) when the app allows it, else SendInput at the element's centre (pointer put back)
- media: the media keys (SendInput) and Core Audio sessions (who is sounding); volume: IAudioEndpointVolume
- processes (Toolhelp32), files (the user's folders), clipboard (CF_UNICODETEXT), shell commands (PowerShell,
  stopped with everything they started through a Job Object)
- ver_pantalla: one downscaled screenshot (GDI) to a vision model, capped per task (last resort)
- dibujar: shapes on the overlay (overlay.py), on the interface thread

Same tools, arguments and result texts as desktop_linux (desktop_comun.SPECS); where Windows has no way to do
something the tool says so instead of pretending. Every tool may run off the interface thread (THREAD_SAFE).
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import os
import re
import sys
import threading
import time

import comtypes

import desktop_comun as comun
import browser_map  # every browser window: private or not, its tabs (browser_map_windows)
import manos
import sesiones_claude
import system_tools as st
import teclado_comun as tk
# P too: the late tools (navegador, medios, novedades, aura_interfaz) build their specs with desktop.P
from desktop_comun import ENV, P, R, ask_vision, buscar_archivos, gemini_key, vision_budget  # noqa: F401  (ENV: desktop.ENV)

uia = st.uia

# ------------------------------------------------------------------ roles (UI Automation control types)
CT = {50000: "button", 50002: "checkbox", 50003: "combo", 50004: "edit", 50005: "link", 50006: "image",
      50007: "listitem", 50008: "list", 50009: "menu", 50011: "menuitem", 50013: "radio", 50015: "slider",
      50016: "spinner", 50017: "status", 50018: "tablist", 50019: "tab", 50020: "text", 50023: "tree",
      50024: "treeitem", 50025: "custom", 50026: "group", 50028: "table", 50029: "cell", 50030: "document",
      50031: "button", 50032: "window", 50033: "pane", 50034: "header", 50035: "cell", 50036: "table",
      50037: "titlebar", 50021: "toolbar", 50010: "menubar", 50038: "separator", 50014: "scrollbar"}
INTERACTIVE = {"button", "toggle", "checkbox", "radio", "menuitem", "link", "edit", "password", "combo", "listitem",
               "tab", "slider", "spinner", "cell", "treeitem", "terminal", "document"}
CONTEXT = {"heading", "dialog", "alert", "status"}
LEAFY = {"button", "toggle", "link", "edit", "password", "menuitem", "tab", "terminal", "combo", "listitem",
         "treeitem"}  # a list row's children are its own columns (Explorer: Nombre, Fecha...)
ROLE_ES = {
    "button": "botón", "toggle": "interruptor", "checkbox": "casilla", "radio": "opción", "menuitem": "menú",
    "menu": "menú", "link": "enlace", "edit": "campo", "password": "contraseña", "text": "texto",
    "combo": "desplegable", "listitem": "elemento", "tab": "pestaña", "slider": "deslizador", "heading": "título",
    "cell": "celda", "treeitem": "elemento", "image": "icono", "terminal": "terminal", "document": "documento",
    "dialog": "diálogo", "alert": "alerta", "spinner": "número", "status": "estado",
}
BLOCK_ARIA = {"paragraph", "region", "article", "section", "list", "listitem", "table", "row", "form", "blockquote",
              "banner", "contentinfo", "navigation", "main", "complementary", "dialog", "figure", "group",
              "definition", "term", "caption", "header", "footer"}
BLOCK_CT = {"list", "listitem", "table", "header", "document", "toolbar", "menubar", "tree"}
TEXT_KINDS = {"text", "link", "listitem", "cell", "treeitem", "heading", "edit", "status"}
WALK_DEADLINE = 2.5  # seconds per UIA walk
_CHROME_NAMES = {"minimizar", "maximizar", "restaurar", "cerrar", "minimize", "maximize", "restore",
                 "close", "close window", "minimize window", "maximize window"}
_URL_ONLY = re.compile(r"^[a-z][\w+.-]*://\S+$", re.I)
STALE_S = 30  # element ids older than this are re-validated before use

# ------------------------------------------------------------------ state
_lock = threading.RLock()
_elements: dict[int, dict] = {}  # id -> {el, role, ct, name, raw, aid, xid, pid, geom, browser, terminal, t}
_next_id = 1
_target_xid = 0  # the window the conversation is about
_window_fs: set[int] = set()  # windows WE put in window fullscreen (F11), not video fullscreen
_boxes: dict[int, tuple] = {}  # ver_pantalla boxes: n -> (x, y, w, h, label)
_shots: list[dict] = []  # the last captures: whose window each point belonged to (see _shot_of)
SHOT_S = 180
OCR_FRESH_S = 8  # a text read this recently is pressed where it was; older ones are looked for again


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "si", "sí", "yes")


# ------------------------------------------------------------------ windows
def set_target(w) -> None:
    """The window being worked on (a window object or an xid/HWND)."""
    global _target_xid
    if w is None:
        return
    _target_xid = w if isinstance(w, int) else w.get_xid()


def target():
    """The window being worked on: the last one a tool touched, else the one in front (not Artemis's own)."""
    if _target_xid:
        w = st.by_xid(_target_xid)
        if w is not None:
            return w
    w = st._screen().get_active_window()
    return w if w is not None and w.get_pid() != os.getpid() and st.by_xid(w.get_xid()) is not None else None


def wdesc(w) -> str:
    """Says what KIND of window it is: a browser (and its active tab), a terminal or a desktop app, so a web page
    about X is never mistaken for the app X."""
    flags = []
    if w.is_minimized():
        flags.append("minimizada")
    if w.is_fullscreen():
        flags.append("pantalla completa")
    elif w.is_maximized():
        flags.append("maximizada")
    if getattr(w, "other_desktop", False):
        flags.append("en otro escritorio virtual")
    pid, title = w.get_pid(), w.get_name() or ""
    proc = st.proc_name(pid)
    ids = f"[{proc} pid {pid}, xid {w.get_xid():#x}]"
    if _es_nav(pid):
        b = browser_map._info.get(w.get_xid()) or {}
        n = f" (de {b['n']})" if (b.get("n") or 0) > 1 else ""
        if b.get("priv"):  # the title of a private one only when it is what he is looking at
            on = st.active_xid() == w.get_xid()
            head = (f"navegador {st.window_app(w) or proc}, ventana PRIVADA"
                    + (f" con la pestaña web «{st.strip_browser(title)}»" if on else "") + f"{n} {ids}")
        else:
            head = f"navegador {st.window_app(w) or proc} con la pestaña web «{st.strip_browser(title)}»{n} {ids}"
    elif st.is_terminal(w):
        head = f"terminal «{title}»{sesiones_claude.describir(title)} {ids}"
    else:
        app = st.window_app(w)
        if not app or app == title:
            app = proc
        head = f"app de escritorio {app} «{title}» {ids}"
    return head + (f" ({', '.join(flags)})" if flags else "")


def _es_nav(pid: int) -> bool:
    """A browser's process: by its name, or the program of a browser Windows has installed."""
    if st.is_browser_proc(pid):
        return True
    try:
        return browser_map.es_navegador(pid)
    except Exception:  # noqa: BLE001
        return False


def _info(w) -> dict:
    """Everything the tools need from a window, as plain data."""
    return {"xid": w.get_xid(), "pid": w.get_pid(), "title": w.get_name() or "", "desc": wdesc(w),
            "geom": tuple(w.get_geometry()), "client": tuple(w.get_client_window_geometry()),
            "fs": w.is_fullscreen(), "max": w.is_maximized(), "min": w.is_minimized(),
            "browser": _es_nav(w.get_pid()), "terminal": st.is_terminal(w)}


def snapshot() -> str:
    """What is on the desktop right now, in a few lines, for every turn (any thread)."""
    act = st._screen().get_active_window()
    lines = ["Ventanas abiertas (la primera es la de delante):"]
    wins = sorted(st.windows(), key=lambda w: 0 if act is not None and w.get_xid() == act.get_xid() else 1)
    for i, w in enumerate(wins[:14], 1):
        lines.append(f"{i}. {wdesc(w)}")
    t = target()
    if t is not None and (act is None or t.get_xid() != act.get_xid()):
        lines.append(f"Ventana en la que estábamos trabajando: {wdesc(t)}")
    if not _SHELL.warmed:
        _SHELL.warm()  # the session's PowerShell, ready before the first comando
    try:
        nav = browser_map.resumen()
    except Exception:  # noqa: BLE001
        nav = ""
    return "\n".join(lines + [nav] * bool(nav))


def _parse_xid(v) -> int:
    s = str(v or "").strip().lower()
    try:
        return int(s, 16) if s.startswith("0x") else int(s) if s.isdigit() else 0
    except ValueError:
        return 0


def _resolve(a: dict, named_only: bool = False) -> tuple[dict | None, str]:
    """The window a tool is about: xid > ventana/nombre (never a guess when several match) > the working one."""
    xid = _parse_xid(a.get("xid"))
    v = str(a.get("ventana") or "").strip().lower()
    if not xid and re.fullmatch(r"(xid\s*)?0x[0-9a-f]+", v):
        xid = _parse_xid(v.replace("xid", "").strip())
    if xid:
        w = st.by_xid(xid)
        return (_info(w), "") if w else (None, f"No existe la ventana xid {xid:#x}. " + snapshot())
    name = str(a.get("ventana") or a.get("nombre") or "").strip()
    if name:
        ws, fuzzy = st.find_windows_ex(name)
        if not ws:
            return None, (f"No hay ninguna ventana «{name}» abierta (si es una app, ábrela con abrir_app); "
                          "no hice nada. " + snapshot())
        if len(ws) > 1:
            mine = [w for w in ws if w.get_xid() == _target_xid]
            if not mine:
                rows = "\n".join(f"{i}) {wdesc(w)}" for i, w in enumerate(ws[:8], 1))
                return None, f"Hay {len(ws)} ventanas que encajan con «{name}»; no hice nada. Repite con xid:\n{rows}"
            ws = mine
        info = _info(ws[0])
        info["sure"] = fuzzy
        return info, ""
    if named_only:
        return None, "Dime en qué ventana (ventana=nombre o xid)."
    w = target()
    return (_info(w), "") if w else (None, "No hay ventana de trabajo. " + snapshot())


def _alive(xid: int) -> dict | None:
    w = st.by_xid(xid)
    return _info(w) if w else None


def _wait_state(xid: int, pred, timeout: float = 1.0) -> dict | None:
    """Poll the window until pred(info) holds; returns the last info."""
    t0, info = time.monotonic(), None
    while True:
        info = _alive(xid)
        if info is None or pred(info) or time.monotonic() - t0 > timeout:
            return info
        time.sleep(0.06)


def ventanas(_a: dict) -> dict:
    return R(snapshot())


def enfocar(a: dict) -> dict:
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    ok = st.activate_verified(info["xid"])
    set_target(info["xid"])
    cx, cy, cw, ch = info["client"]
    return R(f"Delante: {info['desc']}" if ok else st.front_failure(info["desc"]), ok,
             point=(cx + cw // 2, cy + ch // 2))


def _monitor_rect(info: dict | None, n=None) -> tuple:
    """Work area of monitor n (1-based) or of the monitor the window is on (the taskbar left out)."""
    mons = st.monitors()
    if n:
        try:
            return mons[max(0, min(int(n) - 1, len(mons) - 1))]["work"]
        except (ValueError, TypeError):
            pass
    if info is not None:
        return st.monitor_of(info["xid"])["work"]
    return (mons[0] if mons else {"work": (0, 0, 1280, 720)})["work"]


def _press_in(xid: int, *keys: str) -> bool:
    return st.send_keys(xid, *keys)


def ventana(a: dict) -> dict:
    """The WINDOW: maximizar, minimizar, restaurar, pantalla_completa (window, F11), salir_pantalla_completa,
    cerrar, mitad_izquierda, mitad_derecha, siempre_encima."""
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    act = (a.get("accion") or "").lower().strip().replace(" ", "_")
    xid = info["xid"]
    set_target(xid)
    if act in ("maximizar", "maximize"):
        if info["max"] and not info["min"]:
            return R(f"Ya estaba maximizada: {info['desc']}")
        st.show_window(xid, "max")
        got = _wait_state(xid, lambda i: i["max"])
        ok = bool(got and got["max"])
    elif act in ("minimizar", "minimize"):
        st.show_window(xid, "min")
        got = _wait_state(xid, lambda i: i["min"])
        ok = bool(got and got["min"])
    elif act in ("restaurar", "restore"):
        if info["fs"] and xid in _window_fs:
            _press_in(xid, "F11")
            _wait_state(xid, lambda i: not i["fs"], 1.2)
        _window_fs.discard(xid)
        st.show_window(xid, "restore")
        got = _wait_state(xid, lambda i: not i["min"] and not i["max"])
        ok = bool(got and not got["min"] and not got["max"])
        if ok and not st.activate_verified(xid):
            why = st.front_failure((got or info)["desc"])
            return R("La restauré, pero " + why[0].lower() + why[1:], False)
    elif act in ("pantalla_completa", "fullscreen"):
        if info["fs"]:
            return R(f"Ya estaba a pantalla completa (no la conmuté): {info['desc']}")
        if not _press_in(xid, "F11"):
            return R(st.front_failure(info["desc"], "no pulsé nada"), False)
        got = _wait_state(xid, lambda i: i["fs"], 1.5)
        ok = bool(got and got["fs"])
        if ok:
            _window_fs.add(xid)
        else:
            return R(f"Pulsé F11 una vez, pero {info['desc']} no se puso a pantalla completa: Windows no tiene una "
                     "orden general de pantalla completa y esta app no la hace con F11. No lo repito a ciegas.",
                     False)
    elif act in ("salir_pantalla_completa", "salir"):
        if not info["fs"]:
            return R(f"No estaba a pantalla completa: {info['desc']}")
        _press_in(xid, "F11" if xid in _window_fs else "Escape")
        got = _wait_state(xid, lambda i: not i["fs"], 1.2)
        if got and got["fs"] and xid not in _window_fs:
            _press_in(xid, "F11")
            got = _wait_state(xid, lambda i: not i["fs"], 1.2)
        ok = bool(got and not got["fs"])
        _window_fs.discard(xid)
    elif act in ("cerrar", "close"):
        if info.get("sure", 1.0) < st.EXACT_MIN:
            return R(f"Ninguna ventana se llama exactamente «{a.get('ventana') or a.get('nombre')}»; la más parecida es "
                     f"{info['desc']}. No la cerré: confírmalo con su nombre exacto o xid.", False)
        try:
            import reabrir  # noqa: PLC0415
            reabrir.antes(info)  # hers, and (a browser) its tabs with their addresses, to open it again if he asks
        except Exception:  # noqa: BLE001
            pass
        st.close_window(xid)  # WM_CLOSE: the app may ask first; never a kill
        gone = _wait_state(xid, lambda i: False, 0.8) is None
        return R(f"Cerrada: {info['desc']}.") if gone else _cerrando(info, 2.5)
    elif act in ("mitad_izquierda", "mitad_derecha"):
        mx, my, mw, mh = _monitor_rect(info)
        x = mx if act == "mitad_izquierda" else mx + mw // 2
        ok = st.place(xid, (x, my, mw // 2, mh))
        got = _alive(xid)
    elif act in ("siempre_encima",):
        st.set_topmost(xid, True)
        got = _alive(xid)
        w = st.by_xid(xid)
        ok = bool(w and w.is_above())
    else:
        return R(f"Acción de ventana desconocida: {act}", False)
    desc = (got or info)["desc"]
    return R(f"Hecho ({act}): {desc}" if ok else f"Lo pedí ({act}) pero no se aplicó: {desc}", ok)


# ------------------------------------------------------------------ what a window asks while closing
_preguntas: dict[int, dict] = {}  # id of a button that answers a question asked while closing -> that window


def _propias(xid: int) -> list[int]:
    """Visible windows owned by this one (its dialogs, also of another process of the app), front first."""
    out: list[int] = []

    @st.WNDENUMPROC
    def cb(h, _l):
        h = h or 0
        if h != xid and st.user32.IsWindowVisible(h):
            o, k = h, 0
            while k < 5:
                o = st.user32.GetWindow(o, st.GW_OWNER) or 0
                k += 1
                if not o or o == xid:
                    break
            if o == xid:
                out.append(h)
        return True

    st.user32.EnumWindows(cb, 0)
    return out


def _lo_que_pide(root, info: dict, main: dict) -> tuple[str, list[str]]:
    """UIA thread: the text and the buttons (registered as ids) of a dialog element; its own title bar left out."""
    try:
        root = root.BuildUpdatedCache(_cr("subtree"))
    except (comtypes.COMError, ValueError):
        return "", []
    says, ids, todo = [], [], [root]
    while todo and len(says) + len(ids) < 60:
        e = todo.pop(0)
        for c in _kids(e):
            try:
                ct, name = int(c.CachedControlType), _clean(c.CachedName)
            except (comtypes.COMError, ValueError):
                continue
            cls = str(_cv(c, "ClassName", "") or "")
            if ct in (CT_DOC, 50037) or cls.endswith("CaptionButton"):  # a page; the window's own title bar
                continue
            if ct == 50000:
                if name and not _cv(c, "IsOffscreen", False):
                    i = _register(c, "button", name[:80], info)
                    _preguntas[i] = main
                    ids.append(f"[{i}] botón «{name[:50]}»")
                continue
            if ct == 50020 and len(name) > 1 and not any(name in x for x in says):
                says.append(name)
            todo.append(c)
    return " ".join(says)[:240], ids


CT_DOC = 50030


def _pregunta(info: dict) -> str:
    """What a window asks instead of closing, with its buttons as ids; "" if nothing: a dialog it owns (save changes?
    leave the page?), or one drawn inside it (an app's own panel, a browser's tab-modal)."""
    def ax():
        for h in _propias(info["xid"]):
            try:
                w = st.Win(h)
                d = {**info, "xid": h, "title": w.get_name() or "", "geom": tuple(w.get_geometry()),
                     "client": tuple(w.get_client_window_geometry()), "browser": False}
                says, ids = _lo_que_pide(_U()[0].ElementFromHandle(h), d, info)
            except (comtypes.COMError, ValueError, OSError):
                continue
            if ids:
                return says or st._text(h), ids
        auto, U = _U()
        try:
            root = auto.ElementFromHandle(info["xid"])
        except (comtypes.COMError, ValueError):
            return "", []
        walker, todo, seen, end = auto.ControlViewWalker, [root], 0, time.monotonic() + 1.2
        while todo and seen < 2500 and time.monotonic() < end:
            e = todo.pop(0)
            seen += 1
            try:
                c = walker.GetFirstChildElement(e)
            except (comtypes.COMError, ValueError):
                continue
            k = 0
            while c and k < 200:
                k += 1
                try:
                    ct = c.CurrentControlType
                    dlg = ct == 50032 or bool(c.GetCurrentPropertyValue(getattr(U, "UIA_IsDialogPropertyId", 30174)))
                except (comtypes.COMError, ValueError):
                    break
                if dlg:
                    got = _lo_que_pide(c, {**info, "browser": False}, info)
                    if got[1]:
                        return got
                elif ct != CT_DOC:
                    todo.append(c)
                try:
                    c = walker.GetNextSiblingElement(c)
                except (comtypes.COMError, ValueError):
                    break
        return "", []

    try:
        says, ids = uia(ax, timeout=4)
    except TimeoutError:
        return ""
    return f"pregunta «{says}»: " + ", ".join(ids) if ids else ""


def _cerrando(info: dict, wait: float) -> dict:
    """After asking a window to close: gone, or what it asks."""
    xid, end, q = info["xid"], time.monotonic() + wait, ""
    while True:
        if _alive(xid) is None:
            return R(f"Cerrada: {info['desc']}.")
        q = _pregunta(info)
        if q:
            break
        if time.monotonic() > end:
            return R(f"Pedí cerrar {info['desc']}; sigue abierta y no veo que pregunte nada.", False)
        time.sleep(0.15)
    if _alive(xid) is None:
        return R(f"Cerrada: {info['desc']}.")
    return {**R(f"Aún NO se cerró {info['desc']}: {q}. " + (
        "Él ya pidió cerrarlo: pulsa el que lo cierra (puede preguntar más de una vez). Nunca mates el proceso."
        if info["browser"] else "Si se perdería algo sin guardar, pregúntale; si no, pulsa el que la cierra."), False), "pide": True}


def monitores(_a: dict) -> dict:
    rows = []
    for i, m in enumerate(st.monitors(), 1):
        x, y, w, h = m["rect"]
        wx, wy, ww, wh = m["work"]
        rows.append(f"{i}. {m['device'].lstrip(chr(92)).lstrip('.').lstrip(chr(92))}: {w}x{h} en ({x},{y}), escala "
                    f"{m['scale']:g}, área útil {ww}x{wh} en ({wx},{wy})" + (" (principal)" if m["primary"] else ""))
    return R("Monitores:\n" + "\n".join(rows))


def _size(v, total: int) -> int | None:
    s = str(v or "").strip().replace(" ", "")
    if not s:
        return None
    try:
        return int(total * float(s[:-1]) / 100) if s.endswith("%") else int(float(s))
    except ValueError:
        return None


def mover_ventana(a: dict) -> dict:
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    mx, my, mw, mh = _monitor_rect(info, a.get("monitor"))
    pos = st.norm(a.get("posicion") or "centro")
    w = _size(a.get("ancho"), mw)
    h = _size(a.get("alto"), mh)
    if pos.startswith("izq"):
        rect = (mx, my, w or mw // 2, h or mh)
    elif pos.startswith("der"):
        rect = (mx + mw - (w or mw // 2), my, w or mw // 2, h or mh)
    elif pos.startswith("arr"):
        rect = (mx, my, w or mw, h or mh // 2)
    elif pos.startswith("abaj"):
        rect = (mx, my + mh - (h or mh // 2), w or mw, h or mh // 2)
    elif pos.startswith(("compl", "todo", "llen")):
        rect = (mx, my, mw, mh)
    else:  # centro
        w, h = w or int(mw * 0.6), h or int(mh * 0.7)
        rect = (mx + (mw - w) // 2, my + (mh - h) // 2, w, h)
    set_target(info["xid"])
    ok = st.place(info["xid"], rect)
    got = _alive(info["xid"]) or info
    return R(f"Moví {got['desc']} a {pos} ({rect[2]}x{rect[3]} en {rect[0]},{rect[1]})." if ok else
             f"Pedí mover {got['desc']}, pero no quedó donde debía.", ok)


# ------------------------------------------------------------------ virtual desktops
def escritorios(_a: dict) -> dict:
    ids, cur = st.desktops()
    n = len(ids)
    per: dict[int, list[str]] = {}
    for w in st.windows():
        gid = st.window_desktop(w.get_xid()) if n > 1 else ""
        k = (ids.index(gid) + 1) if gid in ids else (cur if not w.other_desktop else 0)
        if k:
            per.setdefault(k, []).append(f"{w.get_name()[:50]} [{w.get_xid():#x}]")
    rows = [f"{i}{' (actual)' if i == cur else ''} «{st.desktop_name(ids[i - 1], i) if ids[i - 1] else 'Escritorio 1'}»: "
            + ("; ".join(per.get(i, [])[:6]) or "vacío") for i in range(1, n + 1)]
    return R(f"Escritorios virtuales: {n}, estás en el {cur}.\n" + "\n".join(rows))


def _desk_n(a: dict) -> int | None:
    try:
        return int(str(a.get("escritorio") or a.get("monitor") or "").strip())
    except ValueError:
        return None


def ir_escritorio(a: dict) -> dict:
    ids, cur = st.desktops()
    n = len(ids)
    k = _desk_n(a)
    if k is None and str(a.get("posicion") or "") in ("derecha", "izquierda"):
        k = cur + (1 if a["posicion"] == "derecha" else -1)
    if k is None or not 1 <= k <= n:
        return R(f"Dime el escritorio (1 a {n}).", False)
    if k == cur:
        return R(f"Ya estás en el escritorio {k}.")
    # Windows has no public call to switch desktops: the standard Win+Ctrl+arrow keys, one step at a time.
    key = "super+ctrl+Right" if k > cur else "super+ctrl+Left"
    for _ in range(abs(k - cur)):
        st.key_combo(key)
        time.sleep(0.3)
    t0 = time.monotonic()
    now = cur
    while time.monotonic() - t0 < 1.5:
        now = st.desktops()[1]
        if now == k:
            break
        time.sleep(0.1)
    return R(f"Ahora estás en el escritorio {now}." if now == k else f"No pude cambiar al escritorio {k} (sigues en el "
             f"{now}).", now == k)


def mover_escritorio(a: dict) -> dict:
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    ids, _cur = st.desktops()
    n = len(ids)
    k = _desk_n(a)
    if k is None or not 1 <= k <= n or not ids[k - 1]:
        return R(f"Dime a qué escritorio (1 a {n}).", False)
    ok, why = st.move_to_desktop(info["xid"], ids[k - 1])
    if ok and st.window_desktop(info["xid"]) == ids[k - 1]:
        return R(f"Moví {info['desc']} al escritorio {k}.")
    return R(f"No pude mover {info['desc']} al escritorio {k}: Windows solo deja mover así las ventanas de la propia "
             f"app ({why or 'no cambió'}). Se hace con Win+Tab, arrastrando la ventana.", False)


# ------------------------------------------------------------------ taskbar (UI Automation on Shell_TrayWnd)
def _ax_taskbar() -> list[dict]:
    auto, U = st.UIA()
    tray = st.user32.FindWindowW("Shell_TrayWnd", None)
    if not tray:
        return []
    cr = auto.CreateCacheRequest()
    for p in (U.UIA_NamePropertyId, U.UIA_AutomationIdPropertyId, U.UIA_BoundingRectanglePropertyId,
              U.UIA_ClassNamePropertyId, U.UIA_ControlTypePropertyId):
        cr.AddProperty(p)
    root = auto.ElementFromHandle(tray)
    items = root.FindAllBuildCache(U.TreeScope_Descendants, auto.CreatePropertyCondition(
        U.UIA_ClassNamePropertyId, "Taskbar.TaskListButtonAutomationPeer"), cr)
    if not items or not items.Length:  # Windows 10: the classic task list's buttons
        lst = next((c for c in st.child_windows(tray) if st.class_name(c) == "MSTaskListWClass"), 0)
        if lst:
            items = auto.ElementFromHandle(lst).FindAllBuildCache(U.TreeScope_Descendants, auto.CreatePropertyCondition(
                U.UIA_ControlTypePropertyId, U.UIA_ButtonControlTypeId), cr)
    out = []
    for k in range(items.Length if items else 0):
        e = items.GetElement(k)
        r = e.CachedBoundingRectangle
        out.append({"raw": e.CachedName or "", "aid": e.CachedAutomationId or "",
                    "x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top})
    return out


PINNED_RE = re.compile(r"\s*\b(anclad[oa]|pinned)\s*$", re.I)
COUNT_RE = re.compile(r"^(.*?)\s+-\s+(\d+)\s+\S.*$")


def _taskbar() -> list[dict] | None:
    """The taskbar's app buttons, left to right: {id, name, x, y, w, h, pinned, windows: [titles]} (None if the
    taskbar cannot be read)."""
    try:
        raw = uia(_ax_taskbar, timeout=6)
    except Exception:  # noqa: BLE001
        return None
    if raw is None:
        return None
    wins = [(w, st.proc_aumid(w.get_pid()), st.norm(st.window_app(w)), st.norm(st.proc_name(w.get_pid())))
            for w in st.windows()]
    out = []
    for it in sorted(raw, key=lambda r: (r["y"], r["x"])):
        name = it["raw"].strip()
        pinned = bool(PINNED_RE.search(name))
        base = PINNED_RE.sub("", name).strip()
        m = COUNT_RE.match(base)
        app = re.sub(r"\s*\(\d+\)$", "", m.group(1) if m else base).strip()
        appid = it["aid"].removeprefix("Appid: ").strip()
        an = st.norm(app)
        titles = [w.get_name() for w, aum, wa, pn in wins
                  if (appid and aum and aum == appid) or (an and (an == wa or an in wa or wa in an or an == pn))]
        out.append({"id": appid or app, "name": app, "x": it["x"], "y": it["y"], "w": it["w"], "h": it["h"],
                    "pinned": pinned, "windows": titles, "count": int(m.group(2)) if m else len(titles)})
    return out


def barra_tareas(_a: dict) -> dict:
    items = _taskbar()
    if items is None:
        return R("No pude leer la barra de tareas.", False)
    if not items:
        return R("La barra de tareas no muestra ningún botón de app (o está oculta).", False)
    rows = []
    for i, it in enumerate(items, 1):
        state = "anclada" if it["pinned"] else "no anclada"
        n = it["count"]
        wins = (f", {n} ventana(s)" + (": " + "; ".join(f"«{t}»" for t in it["windows"][:3]) if it["windows"]
                                       else "")) if n else ", cerrada"
        rows.append(f"{i}. {it['name']} ({state}{wins})")
    return R("Barra de tareas, de izquierda a derecha:\n" + "\n".join(rows))


def _taskbar_item(name: str, sim_min: float = st.FUZZY_MIN):
    """(item, items, similarity): similarity is None for a literal match, else how much it sounds alike."""
    q = st.norm(name)
    items = _taskbar() or []
    best = None
    for it in items:
        n = st.norm(it["name"])
        hay = st.norm(f"{it['name']} {it['id']}")
        exact = q == n
        if q and (exact or (len(q) >= 3 and (q in hay or n.startswith(q)))):
            if best is None or exact:
                best = it
    if best is None and q:
        words = set(re.findall(r"\w{4,}", q))
        count: dict = {}
        for it in items:
            for w in set(re.findall(r"\w{4,}", st.norm(it["name"]))):
                count[w] = count.get(w, 0) + 1
        scored = []
        for it in items:
            own = {w for w in re.findall(r"\w{4,}", st.norm(it["name"])) if count.get(w) == 1}
            hit = len(own & words)
            if hit:
                scored.append((hit, len(st.norm(it["name"])), it))
        if scored:
            scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
            if len(scored) == 1 or scored[0][0] > scored[1][0]:
                best = scored[0][2]
    if best is not None or not q:
        return best, items, None
    sims = [(st.sounds_like(name, [it["name"]]), it) for it in items]
    top = max(sims, key=lambda x: x[0], default=(0.0, None))
    return (top[1], items, top[0]) if top[0] >= sim_min else (None, items, None)


NO_PIN = ("Windows no ofrece a las apps ninguna forma de {0} iconos de la barra de tareas (solo el propio usuario, "
          "con clic derecho sobre el icono). No hice nada{1}.")


def anclar(a: dict) -> dict:
    app = st.find_app(a.get("app", ""))
    if app is None:
        return R(f"No encontré la app «{a.get('app', '')}».", False)
    it, _, _sim = _taskbar_item(app.get_name())
    if it is not None and it["pinned"]:
        return R(f"{app.get_name()} ya está anclada en la barra de tareas.")
    return R(NO_PIN.format("anclar", f": dile que haga clic derecho en {app.get_name()} (menú Inicio) > Anclar a la "
                           "barra de tareas"), False)


def desanclar(a: dict) -> dict:
    it, _, _sim = _taskbar_item(a.get("app", ""), st.EXACT_MIN)
    if it is None or not it["pinned"]:
        return R(f"«{a.get('app', '')}» no está anclada en la barra de tareas.", False)
    return R(NO_PIN.format("desanclar", f": clic derecho en {it['name']} > Desanclar de la barra de tareas"), False)


def mover_icono(a: dict) -> dict:
    it, _items, _sim = _taskbar_item(a.get("app", ""))
    if it is None or not it["pinned"]:
        return R(f"«{a.get('app', '')}» no está anclada en la barra de tareas.", False)
    return R(NO_PIN.format("reordenar", f": se arrastra {it['name']} con el ratón"), False)


# ------------------------------------------------------------------ UI Automation (all of this runs on st.uia's thread)
def _U():
    return st.UIA()


def _cr(scope: str = "subtree"):
    """UIA thread: the cache request (properties fetched in one trip), per scope."""
    state = st._UIA.state
    key = "cr_" + scope
    if key not in state:
        auto, U = _U()
        cr = auto.CreateCacheRequest()
        for name in ("Name", "ControlType", "BoundingRectangle", "IsEnabled", "HasKeyboardFocus", "IsOffscreen",
                     "AutomationId", "ClassName", "IsPassword", "HelpText", "AriaRole", "ValueValue",
                     "ToggleToggleState", "SelectionItemIsSelected", "IsTogglePatternAvailable",
                     "IsTextPatternAvailable", "IsValuePatternAvailable", "HeadingLevel", "IsDialog",
                     "LocalizedControlType", "ExpandCollapseExpandCollapseState"):
            pid = getattr(U, f"UIA_{name}PropertyId", None)
            if pid is not None:
                try:
                    cr.AddProperty(pid)
                except comtypes.COMError:
                    pass
        cr.TreeScope = U.TreeScope_Subtree if scope == "subtree" else U.TreeScope_Element
        cr.TreeFilter = auto.ControlViewCondition
        state[key] = cr
    return state[key]


def _cv(e, name: str, default=None):
    """A cached property by name (None/default if missing)."""
    _auto, U = _U()
    pid = getattr(U, f"UIA_{name}PropertyId", None)
    if pid is None:
        return default
    try:
        v = e.GetCachedPropertyValue(pid)
    except (comtypes.COMError, ValueError, TypeError):
        return default
    return default if v is None else v


def _kids(e) -> list:
    try:
        arr = e.GetCachedChildren()
    except comtypes.COMError:
        return []
    if not arr:
        return []
    return [arr.GetElement(k) for k in range(min(arr.Length, 600))]


def _rect_of(e, cached: bool = True) -> tuple[int, int, int, int]:
    try:
        r = e.CachedBoundingRectangle if cached else e.CurrentBoundingRectangle
        return r.left, r.top, r.right - r.left, r.bottom - r.top
    except (comtypes.COMError, ValueError):
        return 0, 0, 0, 0


def _clean(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _name_of(e, cached: bool = True) -> str:
    try:
        n = e.CachedName if cached else e.CurrentName
        if not _clean(n):
            n = _cv(e, "HelpText", "") if cached else e.CurrentHelpText
    except (comtypes.COMError, ValueError):
        n = ""
    return _clean(n)[:80]


def _heading_level(e) -> int:
    v = _cv(e, "HeadingLevel", 0) or 0
    try:
        v = int(v)
    except (TypeError, ValueError):
        return 0
    return v - 80050 if 80051 <= v <= 80059 else 0


def _kind(e, info: dict) -> str:
    """The element's role word (keys of ROLE_ES) from its control type, ARIA role and patterns (cached)."""
    try:
        ct = int(e.CachedControlType)
    except (comtypes.COMError, ValueError):
        return ""
    aria = str(_cv(e, "AriaRole", "") or "").lower()
    if aria == "heading" or _heading_level(e):
        return "heading"
    if aria in ("alert", "alertdialog"):
        return "alert"
    kind = CT.get(ct, "")
    if kind == "button" and _cv(e, "IsTogglePatternAvailable", False):
        return "toggle"
    if kind == "edit" and _cv(e, "IsPassword", False):
        return "password"
    if kind == "window" and (_cv(e, "IsDialog", False) or aria == "dialog"):
        return "dialog"
    if info.get("terminal") and kind in ("text", "document", "edit", "pane", "custom") and \
            (_cv(e, "ClassName", "") in ("TermControl", "TermControl2") or _cv(e, "IsTextPatternAvailable", False)):
        return "terminal"
    if kind == "document" and info.get("browser"):
        return "webdoc"
    return kind


def _value_of(e, kind: str) -> str:
    if kind not in ("edit", "password", "combo", "spinner"):
        return ""
    if kind == "password":
        return "••••"
    return _clean(_cv(e, "ValueValue", ""))[:60]


def _register(e, kind: str, name: str, info: dict, extra: dict | None = None) -> int:
    """UIA thread: give an element an id for pulsar/escribir/leer..."""
    global _next_id
    try:
        ct = int(e.CachedControlType)
        raw = e.CachedName or ""
        aid = e.CachedAutomationId or ""
    except (comtypes.COMError, ValueError, AttributeError):  # AttributeError: a text read from its picture
        ct, raw, aid = 0, name, ""
    with _lock:
        n = _next_id
        _next_id += 1
        _elements[n] = {"el": e, "role": kind, "ct": ct, "name": name, "raw": raw, "aid": aid, "xid": info["xid"],
                        "pid": info["pid"], "geom": info["geom"], "client": info["client"], "title": info["title"],
                        "browser": info["browser"], "terminal": info["terminal"], "t": time.monotonic(),
                        **(extra or {})}
        for k in [k for k in _elements if k < n - 1500]:
            del _elements[k]
    return n


def _ids_hint() -> str:
    """What does exist now, short (only said on a failure): the latest element ids and the open windows' xids."""
    with _lock:
        els = [f"[{n}] «{str(_elements[n].get('name') or '')[:24]}»" for n in sorted(_elements)[-8:]]
    try:
        wins = [f"{w.get_xid():#x} «{st.strip_browser(w.get_name() or '')[:30]}»" for w in st.windows()[:6]]
    except Exception:  # noqa: BLE001
        wins = []
    head = ("ids válidos: " + ", ".join(els)) if els else "no hay ids de elementos (llama a elementos)"
    return head + ("; o una ventana por xid: " + ", ".join(wins) if wins else "") + "."


def _element(a: dict, key: str = "id") -> tuple[int, dict | None, str]:
    try:
        n = int(str(a.get(key, "")).strip("[]# "))
    except ValueError:
        return 0, None, f"«{str(a.get(key))[:80]}» no es un id de elemento; {_ids_hint()}"
    with _lock:
        rec = _elements.get(n)
    if rec is None:
        return n, None, f"El id [{n}] no existe (vuelve a llamar a elementos); {_ids_hint()}"
    return n, rec, ""


_QUOTED = re.compile(r"[«\"“](.+?)[»\"”]")


def _window_named(what: str) -> tuple[dict | None, bool]:
    """(window, sure) named in a phrase: its xid (0x…) or its title in «…» (sure), else its name (sure = every
    word matched one window). 23/12: «terminal «◑ como vamos…»» marked the Terminal icon in the taskbar."""
    s = str(what or "").strip()
    m = re.search(r"\b0x[0-9a-fA-F]+\b", s)
    if m:
        w = st.by_xid(_parse_xid(m.group(0)))
        return (_info(w) if w else None), True
    def one(name: str):  # like _resolve, without building the error text (a snapshot) when nothing matches
        ws, cover = st.find_windows_ex(name)
        if len(ws) > 1:
            ws = [w for w in ws if w.get_xid() == _target_xid]
        return (_info(ws[0]), cover) if len(ws) == 1 else (None, 0.0)

    q = _QUOTED.search(s)
    if q and st.norm(q.group(1)):
        info, _c = one(q.group(1))
        if info is not None:
            return info, True
    if not st.norm(s):
        return None, False
    info, cover = one(s)
    return info, info is not None and cover >= 1.0


def _shown(info: dict | None) -> bool:
    return info is not None and not info["min"] and info["geom"][2] > 0 and info["geom"][3] > 0


def _target_rect(v) -> tuple[tuple | None, str]:
    """dibujar's «elemento»: an element id ([12]) or a window (xid 0x…, «título», its name) -> its screen rect
    (device px, on whichever monitor it is)."""
    s = str(v).strip()
    if re.fullmatch(r"\[?#?\s*\d+\s*\]?", s):
        n, rec, err = _element({"id": s})
        if rec is None:
            w = st.by_xid(n) if n > 0xFFFF else None  # an xid written in decimal
            if w is None:
                return None, err
            info = _info(w)
        else:
            e = _el_rect(rec)
            return (e, "") if e and e[2] > 0 else (None, f"el elemento [{n}] ya no está en pantalla")
    else:
        info, _sure = _window_named(s)
        if info is None:
            return None, f"«{s[:60]}» no es un id de elemento ni una ventana abierta; {_ids_hint()}"
    if not _shown(info):
        return None, f"la ventana {info['desc']} está minimizada: enfócala antes"
    return info["geom"], ""


def _valid(rec: dict):
    """UIA thread: the element if it is still there (and on screen, except web pages); else re-found by control
    type + name (+ automation id) in its window; else None."""
    if rec.get("ocr"):
        return None  # a text read from the window's picture: _ocr_place knows where it is
    auto, U = _U()
    el = rec["el"]
    try:
        good = int(el.CurrentControlType) == rec["ct"] and (rec["browser"] or not el.CurrentIsOffscreen)
        if good and (time.monotonic() - rec["t"] < STALE_S or _clean(el.CurrentName)[:80] == rec["name"]):
            return el
    except (comtypes.COMError, ValueError):
        pass
    if not st.user32.IsWindow(rec["xid"]) or not (rec["raw"] or rec["aid"]):
        return None
    try:
        root = auto.ElementFromHandle(rec["xid"])
        conds = [auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, rec["ct"])]
        if rec["raw"]:
            conds.append(auto.CreatePropertyCondition(U.UIA_NamePropertyId, rec["raw"]))
        if rec["aid"]:
            conds.append(auto.CreatePropertyCondition(U.UIA_AutomationIdPropertyId, rec["aid"]))
        cond = conds[0]
        for c in conds[1:]:
            cond = auto.CreateAndCondition(cond, c)
        found = root.FindFirst(U.TreeScope_Descendants, cond)
    except (comtypes.COMError, ValueError):
        return None
    if not found:
        return None
    rec["el"], rec["t"] = found, time.monotonic()
    return found


def _pattern(el, which: str):
    """UIA thread: the element's pattern interface by short name (Invoke, Toggle, Value...), or None."""
    _auto, U = _U()
    try:
        p = el.GetCurrentPattern(getattr(U, f"UIA_{which}PatternId"))
        if not p:
            return None
        return p.QueryInterface(getattr(U, f"IUIAutomation{which}Pattern"))
    except (comtypes.COMError, ValueError, AttributeError):
        return None


def _visible(rect, win) -> bool:
    x, y, w, h = rect
    wx, wy, ww, wh = win
    return w > 0 and h > 0 and x + w > wx and y + h > wy and x < wx + ww and y < wy + wh


def _is_caption(kind: str, rect, info: dict, chain: tuple, in_doc: bool, cls: str = "", aid: str = "") -> bool:
    """A window's own caption button (close / minimise / maximise), told by STRUCTURE, not by its name in any
    language: in the title bar, or a button outside any web page in the top strip of its window within its
    rightmost or leftmost edge (scaled to the monitor). 20/12: «ciérralo» meant an update notice and Artemis
    pressed the browser window's close."""
    if kind not in ("button", "toggle") or in_doc:
        return False
    if "titlebar" in chain or cls == "WindowsCaptionButton" or aid in ("Close", "Minimize", "Maximize", "Restore"):
        return True
    fx, fy, fw, fh = info["geom"]
    x, y, w, h = rect
    if fw <= 0 or w <= 0:
        return False
    s = info.get("scale") or 1.0
    top = y - fy <= 48 * s and h <= 60 * s
    edge = (fx + fw) - (x + w) <= 160 * s or x - fx <= 160 * s
    return top and edge


def _walk_items(root, info: dict, q: str, limit: int, deadline: float, skip_docs: bool, docs: list,
                chain0: tuple = (), in_doc: bool = False, mas: dict | None = None) -> list:
    """UIA thread: interactive/context elements under a cached root that are on screen inside the window. With a
    filter, the rows of a list scrolled out of view are looked at too («no se ve»); `mas` gets the lists and their
    number of rows."""
    out = []
    stack = [(root, chain0)]
    seen = 0
    win = info["geom"]
    mas = {} if mas is None else mas
    while stack and len(out) < limit and seen < 8000 and time.monotonic() < deadline:
        node, chain = stack.pop()
        seen += 1
        kind = _kind(node, info)
        if kind == "webdoc":
            if skip_docs:
                if _rect_of(node)[2] > 0:
                    docs.append(node)
                continue
            kind = "document_web"
        offscreen = bool(_cv(node, "IsOffscreen", False))
        away = bool(q) and offscreen and kind in ITEM_KINDS and not info["browser"]  # a row scrolled out of view
        if offscreen and not away and not (info["browser"] and in_doc) and kind not in ("window", "pane"):
            continue
        if kind == "titlebar":
            continue  # the system's own frame (system menu, minimise, maximise, close): not the app's controls
        if (kind in INTERACTIVE or kind in CONTEXT) and not (node is root and kind in ("dialog", "window")):
            rect = _rect_of(node)
            name = _name_of(node)
            if (away or _visible(rect, win)) and (name or kind in ("edit", "password", "terminal", "document")):
                hay = st.norm(f"{name} {ROLE_ES.get(kind, '')}")
                if not q or all(t in hay for t in q.split()):
                    extra = ["no se ve"] if away else []
                    v = _value_of(node, kind)
                    if v:
                        extra.append(f"valor «{v}»")
                    if _cv(node, "HasKeyboardFocus", False):
                        extra.append("enfocado")
                    if _cv(node, "SelectionItemIsSelected", False) or _cv(node, "ToggleToggleState", 0) == 1:
                        extra.append("marcado")
                    if not _cv(node, "IsEnabled", True) and kind != "heading":
                        extra.append("desactivado")
                    cap = _is_caption(kind, rect, info, chain, in_doc, _cv(node, "ClassName", ""),
                                      _cv(node, "AutomationId", ""))
                    out.append((node, kind, name, extra, cap))
            if kind in LEAFY:
                continue
        kids = _kids(node)
        if kind in LISTAS and not info["browser"]:
            _filas(node, kids, info, q, mas, out, deadline)
        sub = chain + (CT.get(int(_cv(node, "ControlType", 0) or 0), ""),)
        stack.extend((k, sub) for k in reversed(kids))
    return out


def _filas(node, kids: list, info: dict, q: str, mas: dict, out: list, deadline: float) -> None:
    """UIA thread: a list, tree or table: how many rows it has, and with a filter its rows out of view that match.
    A Grid knows them all (Qt tables and trees, Win32 lists); otherwise only what is published counts."""
    seen = [k for k in kids if CT.get(int(_cv(k, "ControlType", 0) or 0), "") in ITEM_KINDS + ("cell",)]
    g = _pattern(node, "Grid")
    try:
        total = int(g.CurrentRowCount) if g is not None else len(seen)
    except comtypes.COMError:
        g, total = None, len(seen)
    name = _name_of(node)
    if total > 3:
        mas.setdefault("listas", []).append((name, total))
    elif g is None and len(seen) >= 3:
        box, last = _rect_of(node), max((_rect_of(k) for k in seen), key=lambda r: r[1] + r[3])
        if last[1] + 2 * last[3] >= box[1] + box[3]:  # its rows reach its bottom: there may be more below
            mas.setdefault("sin_contar", []).append((name, box))
    if not q or g is None or total <= len(seen):
        return
    known = {_name_of(k) for k in seen}
    box = _rect_of(node)
    for r in range(min(total, 5000)):
        if time.monotonic() > deadline:
            break
        try:
            it = g.GetItem(r, 0)
            n = _clean(it.CurrentName)[:80] if it else ""
        except comtypes.COMError:
            continue
        if not n or n in known or not all(t in st.norm(n) for t in q.split()):
            continue
        try:
            it = it.BuildUpdatedCache(_cr("element"))
        except comtypes.COMError:
            continue
        rect = _rect_of(it)
        lejos = not (rect[3] > 0 and box[1] <= rect[1] + rect[3] // 2 <= box[1] + box[3])
        out.append((it, _kind(it, info) or "listitem", n, ["no se ve"] if lejos else [], False))
        if len(out) >= 40:
            break


def _root_cached(xid: int):
    auto, _U2 = _U()
    return auto.ElementFromHandleBuildCache(xid, _cr("subtree"))


def _find_docs(xid: int, poke: bool = False) -> list:
    """UIA thread: the web page documents shown in a browser window (largest first). poke: when none is exposed,
    touch the page's window the way a screen reader does (Chromium then builds its page accessibility)."""
    auto, U = _U()

    def find():
        try:
            root = auto.ElementFromHandle(xid)
            arr = root.FindAllBuildCache(U.TreeScope_Descendants, auto.CreatePropertyCondition(
                U.UIA_ControlTypePropertyId, U.UIA_DocumentControlTypeId), _cr("element"))
        except comtypes.COMError:
            return []
        docs = []
        for k in range(arr.Length if arr else 0):
            d = arr.GetElement(k)
            r = _rect_of(d)
            if r[2] > 0 and r[3] > 0 and not _cv(d, "IsOffscreen", False):
                docs.append(d)
        return _rank_docs(xid, docs)

    docs = find()
    if docs or not poke:
        return docs
    _poke(xid)
    time.sleep(0.6)
    return find()


def _rank_docs(xid: int, docs: list) -> list:
    """UIA thread: the tab's page first, then the largest. Chrome also publishes a nameless document as big as the
    page (23/12: on «(1) Linky» it went first and elementos listed none of the page's buttons)."""
    tab = st.norm(st.strip_browser(st._title_now(xid)))

    def key(d):
        r, name = _rect_of(d), st.norm(_name_of(d))
        return bool(name and tab and (name in tab or tab in name)), bool(name), r[2] * r[3]
    return sorted(docs, key=key, reverse=True)


def _poke(xid: int) -> None:
    """Ask a browser's page windows for their accessible object (WM_GETOBJECT): Chromium turns its page
    accessibility on for assistive clients that do this."""
    auto, _U2 = _U()
    for c in st.child_windows(xid):
        if st.class_name(c).startswith("Chrome_RenderWidgetHost") and st.user32.IsWindowVisible(c):
            st.accessible_object(c)
            try:
                auto.ElementFromHandle(c)
            except comtypes.COMError:
                pass


# ------------------------------------------------------------------ apps that publish nothing: read on this PC
OCR_NOTE = ("La app no publica sus botones; esto es lo que se lee en ella (leído aquí, gratis). pulsar(id) hace clic "
            "en ese texto")


IMAGE_NOTE = "(la página es una imagen: esto se lee en ella, aquí y gratis; pulsar(id) hace clic en ese texto)"


def _ocr_rows(info: dict) -> tuple[list, str]:
    """(texts on the window with their screen place, why not): read from its own picture (PrintWindow), on this PC
    with Windows' own OCR."""
    try:
        import vista  # noqa: PLC0415  (loads the reader only when it is needed)
        rows = vista.texto(info["xid"])
    except Exception as exc:  # noqa: BLE001
        return [], f"{type(exc).__name__}: {str(exc)[:120]}"
    return (rows, "") if rows is not None else ([], "la ventana está minimizada")


def _ocr_list(info: dict, q: str, limit: int, area: tuple | None = None) -> list[str]:
    """The texts read from the window's picture, with ids for pulsar; area: only those inside it (x, y, w, h)."""
    rows, _why = _ocr_rows(info)
    out = []
    now = _alive(info["xid"]) or info
    for r in rows:
        if q and not all(t in st.norm(r["text"]) for t in q.split()):
            continue
        if area and not _inside((r["x"] + r["w"] // 2, r["y"] + r["h"] // 2), area):
            continue
        n = _register(None, "text", r["text"][:80], now,
                      {"ocr": (r["x"] - now["geom"][0], r["y"] - now["geom"][1], r["w"], r["h"])})
        out.append(f"[{n}] «{r['text'][:80]}»")
        if len(out) >= limit:
            break
    return out


def _ocr_place(rec: dict) -> tuple | None:
    """Where that text is on screen now (x, y, w, h), or None if it is gone."""
    info = _alive(rec["xid"])
    if info is None:
        return None
    x, y, w, h = rec["ocr"]
    gx, gy = info["geom"][:2]
    if time.monotonic() - rec["t"] < OCR_FRESH_S and info["geom"][2:] == rec["geom"][2:]:
        return gx + x, gy + y, w, h
    from difflib import SequenceMatcher  # noqa: PLC0415
    want, best = st.norm(rec["name"]), None
    for r in _ocr_rows(info)[0]:
        if SequenceMatcher(None, st.norm(r["text"]), want).ratio() >= 0.8:
            d = abs(r["x"] - gx - x) + abs(r["y"] - gy - y)
            if best is None or d < best[0]:
                best = (d, (r["x"], r["y"], r["w"], r["h"]))
    return best[1] if best else None


def _el_rect(rec: dict) -> tuple | None:
    """Screen rectangle of an element, published by the app or read from its picture."""
    if rec.get("ocr"):
        return _ocr_place(rec)
    return uia(lambda: (lambda el: _rect_of(el, cached=False) if el is not None else None)(_valid(rec)))


def _ocr_click(n: int, rec: dict, double: bool = False) -> dict:
    p = _ocr_place(rec)
    if p is None:
        return R(f"«{rec['name']}» ya no está en la ventana. Vuelve a llamar a elementos.", False)
    pt = (p[0] + p[2] // 2, p[1] + p[3] // 2)
    if not st.activate_verified(rec["xid"]):
        return R(st.front_failure("su ventana", f"no pulsé «{rec['name']}»"), False)
    ok = _click(*pt, double=double)
    return R(f"Clic en «{rec['name']}» (míralo de nuevo con elementos si importa el resultado)." if ok
             else f"No pude hacer clic en «{rec['name']}».", ok, point=pt)


def _only_caption(rows: list[str]) -> bool:
    """Nothing but the window's own title-bar buttons."""
    for x in rows:
        m = re.match(r"\[(\d+)\]", x)
        with _lock:
            rec = _elements.get(int(m.group(1))) if m else None
        if rec is not None:
            if rec.get("caption") or st.norm(rec["name"]) in _CHROME_NAMES:
                continue
            return False
        m = re.search(r"«(.*)»", x)
        if m and st.norm(m.group(1)) not in _CHROME_NAMES:
            return False
    return True


def _elements_ax_any(info: dict) -> bool:
    """With a filter that found nothing: does the window publish anything of its own at all?"""
    r = uia(_elements_ax, info, "", "", 30, timeout=15)
    return not r.get("error") and not _only_caption(r["page"] + r["chrome"])


def _elements_ax(info: dict, q: str, zona: str, limit: int) -> dict:
    try:
        root = _root_cached(info["xid"])
    except comtypes.COMError:
        return {"error": "noframe"}
    t0 = time.monotonic()
    docs: list = []
    cap = limit if not info["browser"] else max(limit, 60)
    mas: dict = {}
    chrome = _walk_items(root, info, q, cap, t0 + (1.0 if info["browser"] else WALK_DEADLINE), True, docs, mas=mas)
    menu = []
    if not info["browser"]:  # an open menu or drop-down is another top-level of the app: it is what he is choosing from
        for h in _menus_de(info):
            try:
                pop = _info_de(h)
                menu += [(n, k, name, x, False) for n, k, name, x, _c in
                         _walk_items(_root_cached(h), pop, q, 40, t0 + WALK_DEADLINE, False, [])]
            except (comtypes.COMError, ValueError):
                continue
    if info["browser"] and not docs:
        docs = _find_docs(info["xid"], poke=True)
    elif len(docs) > 1:
        docs = _rank_docs(info["xid"], docs)
    page = []
    if docs and zona != "ventana":
        try:
            doc = docs[0].BuildUpdatedCache(_cr("subtree"))
            page = _walk_items(doc, info, q, limit, t0 + WALK_DEADLINE, False, [], ("document",), True)
        except comtypes.COMError:
            page = []
        chrome = [] if zona == "pagina" else chrome[:30]
    elif zona == "pagina":
        chrome = []
    else:
        chrome = chrome[:limit]

    def fmt(items):
        rows = []
        for node, kind, name, extra, capb in items:
            n = _register(node, kind, name, info, {"caption": capb})
            rows.append(f"[{n}] {ROLE_ES.get(kind, kind)} «{name}»" + (f" ({', '.join(extra)})" if extra else ""))
        return rows

    return {"page": fmt(page), "chrome": fmt(chrome), "docs": len(docs), "menu": fmt(menu), "mas": mas,
            "docrect": _rect_of(docs[0]) if docs else None,
            "late": time.monotonic() - t0 >= WALK_DEADLINE}


def _rodar_listas(info: dict, q: str, zona: str, limit: int, r: dict) -> dict:
    """A list that publishes only the rows on screen (Qt): the wheel over it, a few rows at a time, until a row that
    matches the filter is on screen (then it stays there, to be pressed) or the list ends."""
    if st.session_locked():
        return r
    for _name, (x, y, w, h) in r["mas"]["sin_contar"][:2]:
        cx, cy = x + w // 2, y + h // 2
        if not st.wheel_reaches(info["xid"], cx, cy) and not st.activate_verified(info["xid"]):
            return r
        antes, t0 = None, time.monotonic()
        while time.monotonic() - t0 < 6:
            st.wheel(cx, cy, 2, True)
            time.sleep(0.12)
            r2 = uia(_elements_ax, info, q, zona, limit, timeout=15)
            if r2.get("error"):
                return r
            if r2["chrome"]:
                return r2
            vistos = [re.sub(r"^\[\d+\] ", "", x_) for x_ in
                      uia(_elements_ax, info, "", zona, limit, timeout=15).get("chrome") or []]
            if vistos == antes:
                break  # the end of the list: nothing new comes
            antes = vistos
    return r


def _with_scale(info: dict) -> dict:
    try:
        info["scale"] = st.monitor_of(info["xid"])["scale"]
    except Exception:  # noqa: BLE001
        info["scale"] = 1.0
    return info


def elementos(a: dict) -> dict:
    """List the buttons, fields, links, tabs... of a window with ids for pulsar/escribir. A dialog in front of it goes
    first; if it blocks the window, only the dialog."""
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    dlg = None if info["browser"] else _dialogo(info)
    if dlg is not None:
        r = _elementos_de(dlg, a)
        if dlg["modal"] or not r["ok"]:
            if r["ok"]:
                r["text"] = f"Delante de «{info['title'][:50]}» hay un diálogo; hasta contestarlo, lo demás no responde.\n" + r["text"]
                return r
        else:
            back = _elementos_de(info, a)
            set_target(info["xid"])
            return {**back, "ok": True, "text": f"{r['text']}\n\nDetrás: {back['text']}"}
    return _elementos_de(info, a)


def _elementos_de(info: dict, a: dict) -> dict:
    set_target(info["xid"])
    _with_scale(info)
    q = st.norm(a.get("filtro", ""))
    zona = st.norm(a.get("zona", ""))
    zona = "pagina" if zona.startswith("pag") else "ventana" if zona.startswith("vent") else ""
    try:
        limit = max(5, min(int(a.get("max") or 80), 200))
    except ValueError:
        limit = 80
    r = uia(_elements_ax, info, q, zona, limit, timeout=15)
    if q and not r.get("error") and not (r["page"] or r["menu"] or r["chrome"]) and (r.get("mas") or {}).get("sin_contar"):
        r = _rodar_listas(info, q, zona, limit, r)
    if r.get("error") or (not r["docs"] and _only_caption(r["page"] + r["chrome"])
                             and not (q and _elements_ax_any(info))):
        # it publishes nothing of its own (a game, a custom toolkit): read its picture here, free
        got = _ocr_list(info, q, limit)
        if not got and q:
            got, q = _ocr_list(info, "", limit), ""  # the filter was a guess: what there really is
        if got:
            return R(f"{info['desc']}. {OCR_NOTE}.\n" + "\n".join(got))
    if r.get("error"):
        return R(f"{info['desc']} no expone sus elementos por accesibilidad. Usa teclas o ver_pantalla.", False)
    rows = ["Menú abierto:", *r["menu"], "Resto de la ventana:"] if r.get("menu") else []
    if info["browser"] and r.get("docrect") and zona != "ventana" and len(r["page"]) <= 2 and (
            not q or len(uia(_elements_ax, info, "", "pagina", 5, timeout=15).get("page") or []) <= 2):
        # a page that is one picture (a remote desktop, a canvas, a game): what it shows, read here, free
        seen = _ocr_list(info, q, limit, r["docrect"])
        if seen and (q or len(seen) > 2):
            r["page"] = [x for x in r["page"] if not q] + [IMAGE_NOTE, *seen]
    if r["page"]:
        rows += ["Página:", *r["page"]]
    if r["chrome"]:
        rows += (["Ventana (barra del navegador):"] if r["page"] else []) + r["chrome"]
    if not rows and q:
        r2 = uia(_elements_ax, info, "", "pagina" if r.get("docs") else zona, 50, timeout=15)
        alt = (r2.get("page") or r2.get("chrome") or []) if not r2.get("error") else []
        if alt:
            return R(f"Nada coincide con «{a.get('filtro')}» en {info['desc']}. Sus controles reales (elige por su "
                     "nombre tal como aparece, en el idioma que sea):\n" + "\n".join(alt))
    if not rows:
        hint = ""
        if info["browser"] and not r["docs"]:
            hint = (" El navegador no expone la página por accesibilidad (Chrome solo lo hace con la ventana visible); "
                    "prueba leer más tarde o ver_pantalla como último recurso.")
        return R(f"{info['desc']}: no encontré elementos{' con ese filtro' if q else ''}.{hint}", False)
    more = " (hay más: usa filtro o zona)" if (len(r["page"]) >= limit or len(r["chrome"]) >= limit or r["late"]) \
        else ""
    head = [f"Hay {n} filas en la lista" + (f" «{t[:40]}»" if t else "") + " (las que no se ven salen con filtro y también se pulsan)."
            for t, n in (r.get("mas", {}).get("listas") or [])[:4]]
    head += [f"La lista «{t[:40]}» tiene más filas de las que se ven: con filtro las busco bajando por ella."
             for t, _b in (r.get("mas", {}).get("sin_contar") or [])[:2] if not q]
    return R(f"Elementos de {info['desc']}{more}:\n" + "\n".join(head + rows))


# ------------------------------------------------------------------ pointer and keyboard
def _click(x: int, y: int, button: str = "1", double: bool = False) -> bool:
    """A real click at (x, y); the user's pointer is put back where it was."""
    return st.click(x, y, button, double)


def _inside(pt, rect) -> bool:
    x, y, w, h = rect
    return x <= pt[0] < x + w and y <= pt[1] < y + h


# A press is not done when the call returns: Qt answers Invoke with animateClick (the click lands ~100 ms later),
# other apps queue it. pulsar waits until the window shows the effect, or until the app has stopped working on it
# (_Antes.despues), so the next press counts on its own and a read right after sees the new value (banco 20/12:
# calc_multiplicar, form_contador).
SIG_SLOW_S = 0.12  # a window whose state takes longer than this to read is not watched (settle only)
ITEM_KINDS = ("listitem", "treeitem")
LISTAS = {"list", "tree", "table"}


CT_EDIT, CT_TEXT = 50004, 50020


def _snap(xid: int):
    """UIA thread: what a window shows now (names, values and states of its controls, not positions or focus), to
    see a press land and say what it changed. None if the window is gone."""
    try:
        root = _root_cached(xid)
    except (comtypes.COMError, ValueError):
        return None
    out, stack = [], [root]
    while stack and len(out) < 4000:
        n = stack.pop()
        out.append((_cv(n, "ControlType", 0), _cv(n, "Name", ""), _cv(n, "ValueValue", ""),
                    _cv(n, "ToggleToggleState", -1), _cv(n, "SelectionItemIsSelected", False),
                    _cv(n, "ExpandCollapseExpandCollapseState", -1), _cv(n, "IsEnabled", True),
                    _cv(n, "IsOffscreen", False)))
        stack.extend(_kids(n))
    return out


def _before(xid: int):
    """UIA thread: the window's state before a press (a _snap), or None when it is too big to watch cheaply."""
    t = time.monotonic()
    s = _snap(xid)
    return None if s is None or time.monotonic() - t > SIG_SLOW_S else s


PRESS_ROLES = {"button", "toggle", "checkbox", "radio", "link", "menuitem", "tab"}
SELFLAG_TAKEFOCUS, SELFLAG_TAKESELECTION, STATE_SYSTEM_SELECTED = 0x1, 0x2, 0x2


def _legacy_select(el) -> bool:
    """UIA thread: select a list/tree row through LegacyIAccessible (no wait); True if it shows selected."""
    p = _pattern(el, "LegacyIAccessible")
    if p is None:
        return False
    try:
        p.Select(SELFLAG_TAKESELECTION)
        for _ in range(3):
            if p.CurrentState & STATE_SYSTEM_SELECTED:
                return True
            time.sleep(0.015)
    except comtypes.COMError:
        pass
    return False


def _give_focus(el) -> bool:
    """UIA thread: keyboard focus to the element: LegacyIAccessible Select(TAKEFOCUS) first, UIA SetFocus if that
    did not take; True if it has the focus."""
    def has() -> bool:
        try:
            return bool(el.CurrentHasKeyboardFocus)
        except comtypes.COMError:
            return False

    if has():
        return True
    p = _pattern(el, "LegacyIAccessible")
    if p is not None:
        try:
            p.Select(SELFLAG_TAKEFOCUS)
            time.sleep(0.03)
            if has():
                return True
        except comtypes.COMError:
            pass
    try:
        el.SetFocus()
    except comtypes.COMError:
        pass
    time.sleep(0.08)
    return has()


def _act(el, which: str) -> bool:
    """UIA thread: use one pattern of the element (Invoke, Toggle, SelectionItem, ExpandCollapse, LegacyIAccessible =
    its default action, LegacySelect = select a row); True if it did something."""
    if which == "LegacySelect":
        return _legacy_select(el)
    p = _pattern(el, which)
    if p is None:
        return False
    try:
        if which == "Invoke":
            p.Invoke()
        elif which == "Toggle":
            p.Toggle()
        elif which == "SelectionItem":
            p.Select()
        elif which == "ExpandCollapse":
            if p.CurrentExpandCollapseState == 0:  # collapsed
                p.Expand()
            else:
                p.Collapse()
        elif which == "LegacyIAccessible":
            if not p.CurrentDefaultAction:
                return False
            p.DoDefaultAction()
        else:
            return False
        return True
    except comtypes.COMError:
        return False


# ------------------------------------------------------------------ what an action changed (Linux: efecto.py)
# Two witnesses, cheap and without a model: the windows (a dialog or a menu opened, the window closed, its title) and
# what the window publishes (UI Automation: states, values, texts, controls that came or went). A window too big to
# read whole in a moment, or an app that publishes nothing, is compared by its pixels. «Nothing changed» is only said
# once the app has stopped working on it (its CPU) or after NADA_S.
GWL_STYLE, WS_POPUP, WS_CAPTION, GA_ROOTOWNER_ = -16, 0x80000000, 0x00C00000, 3
ESPERA_S = 0.4
NADA_S = 1.2
QUIETA_S = 0.1  # an app that used no CPU for this long is not about to show anything
POCO = 45  # changed cells of the picture: under this it is «a detail»
st.user32.IsWindowEnabled.argtypes = [ctypes.c_void_p]


def _tops() -> dict[int, tuple]:
    """Every visible top-level window now, front to back: hwnd -> (pid, kind, title, rect, root owner); kind:
    ventana, menu (a menu, a drop-down list, a popover: a popup without a title bar) or globo (a tooltip)."""
    out: dict[int, tuple] = {}
    rc = ctypes.wintypes.RECT()

    @st.WNDENUMPROC
    def cb(h, _l):
        h = h or 0
        try:
            if not st.user32.IsWindowVisible(h) or not st.user32.GetWindowRect(h, ctypes.byref(rc)):
                return True
            w, hh = rc.right - rc.left, rc.bottom - rc.top
            if w <= 24 or hh <= 16:
                return True
            cls = st.class_name(h)
            if cls in st.SHELL_HOSTS or st.cloaked(h):
                return True
            style = st.user32.GetWindowLongPtrW(h, GWL_STYLE) & 0xFFFFFFFF
            ex = st.user32.GetWindowLongPtrW(h, st.GWL_EXSTYLE) & 0xFFFFFFFF
            title = st._text(h)
            if "tooltip" in cls.lower():
                kind = "globo"
            elif cls == "#32768" or (style & WS_POPUP and style & WS_CAPTION != WS_CAPTION and (
                    not title or ex & st.WS_EX_TOOLWINDOW or st.user32.GetWindow(h, 4))):
                kind = "menu"  # a popup without a title bar that is not an app's own window (those have a name)
            else:
                kind = "ventana"
            out[h] = (st._pid_of(h), kind, title, (rc.left, rc.top, w, hh), st.user32.GetAncestor(h, GA_ROOTOWNER_) or h)
        except Exception:  # noqa: BLE001  (a window that went away meanwhile)
            pass
        return True

    st.user32.EnumWindows(cb, 0)
    return out


def _info_de(h: int) -> dict:
    """_info of any top-level window, also an owned one (a dialog, a menu) that the window list leaves out."""
    return _with_scale({**_info(st.Win(h)), "dialog": bool(st.user32.GetWindow(h, 4))})


def _menus_de(info: dict) -> list[int]:
    """The open menus and drop-down lists of this window's app."""
    me = os.getpid()
    return [h for h, v in _tops().items() if v[1] == "menu" and v[0] != me and (v[0] == info["pid"] or v[4] == info["xid"])]


def _dialogo(info: dict) -> dict | None:
    """The dialog of this window that is in front of it (save as, confirm, notice…), with "modal"; else None."""
    xid = info["xid"]
    for h, v in _tops().items():  # front to back: what this window owns is always above it
        if h == xid:
            return None
        if v[1] == "ventana" and v[4] == xid and h != xid:
            d = _info_de(h)
            d["modal"] = not st.user32.IsWindowEnabled(xid)
            d["dialog"] = True
            return d
    return None


def _dice(xid: int, cap: int = 4) -> list[str]:
    """UIA thread: the texts a small window shows (what a dialog asks)."""
    try:
        root = _root_cached(xid)
    except (comtypes.COMError, ValueError):
        return []
    out, stack = [], [root]
    while stack and len(out) < cap:
        n = stack.pop()
        if CT.get(int(_cv(n, "ControlType", 0) or 0)) == "text" and not _cv(n, "IsOffscreen", False):
            t = _name_of(n)
            if t and t not in out:
                out.append(t)
        stack.extend(reversed(_kids(n)))
    return out


def _resumen(h: int, cap: int = 12) -> str:
    """A window that has just opened, in one line: what it says and its main controls with ids."""
    if not st.user32.IsWindow(h):
        return "se abrió una ventana"
    info = _info_de(h)
    kind = "el diálogo" if info["dialog"] else "la ventana"
    rows, t0 = [], time.monotonic()
    while not rows and time.monotonic() - t0 < 0.7:  # its controls are published a moment after it appears
        r = uia(_elements_ax, info, "", "", 40, timeout=15)
        rows = [x for x in r.get("chrome", []) if st.norm(x.split("«", 1)[-1].rstrip("»")) not in _CHROME_NAMES]
        if not rows:
            time.sleep(0.08)
    says = uia(_dice, h) if info["dialog"] else []
    set_target(h)
    title = f" «{info['title'][:60]}»" if info["title"] else ""
    text = " ".join(says)[:200]
    return f"se abrió {kind}{title}" + (f" que dice «{text}»" if text else "") + (
        ": " + ", ".join(rows[:cap]) + (", …" if len(rows) > cap else "") if rows else "")


def _menu_items(h: int) -> list[str]:
    """The options of a menu that just opened, with ids."""
    pop = _info_de(h)
    t0, rows = time.monotonic(), []
    while time.monotonic() - t0 < 0.9:
        def ax():
            try:
                items = _walk_items(_root_cached(h), pop, "", 40, time.monotonic() + 0.6, False, [])
            except (comtypes.COMError, ValueError):
                return []
            return [f"[{_register(n, k, name, pop)}] «{name[:50]}»" for n, k, name, _x, _c in items
                    if k in ("menuitem", "listitem", "treeitem", "checkbox", "radio", "button")]
        antes, rows = rows, uia(ax)
        if rows and len(rows) == len(antes):  # on screen before all its options are published
            break
        time.sleep(0.1)
    return rows[:24] + (["…"] if len(rows) > 24 else [])


def _pix(info: dict):
    """(rows of samples, w, h) of the window's pixels on screen: one blue value per 8x8 cell; None = not readable."""
    x, y, w, h = info["geom"]
    if w <= 0 or h <= 0 or w * h > 4_000_000:
        return None
    try:
        raw = st.grab_bgra((x, y, w, h))
    except Exception:  # noqa: BLE001
        return None
    rows = [bytes(raw[r * w * 4:(r + 1) * w * 4:32]) for r in range(0, h, 8)]
    return rows, w, h


def _pix_dif(a, b) -> int:
    """Cells that differ between two _pix; -1 = not comparable (other size)."""
    if a is None or b is None or a[1:] != b[1:]:
        return -1
    n = 0
    for ra, rb in zip(a[0], b[0]):
        if ra != rb:
            n += sum(1 for i, j in zip(ra, rb) if abs(i - j) > 8)
    return n


MARCAS = ((3, {1: "marcado", 0: "sin marcar"}), (4, {True: "seleccionado"}), (5, {1: "desplegado", 0: "plegado"}))


def _diferencias(antes: list, despues: list) -> list[str]:
    """What changed between two _snap of a window, in a few phrases: states, values, texts, controls."""
    def clave(snap):
        out, cnt = {}, {}
        for t in snap:
            k = (t[0], t[1])
            i = cnt.get(k, 0)
            cnt[k] = i + 1
            out[(k, i)] = t
        return out

    a, b = clave(antes), clave(despues)
    states, texts, nuevos, idos = [], [], [], []
    for k, t in b.items():
        o = a.get(k)
        kind = CT.get(t[0], "")
        name = t[1] or ROLE_ES.get(kind, "campo")
        if o is None:
            if t[7]:
                continue  # off screen
            if kind == "text" and t[1]:
                texts.append(t[1])
            elif kind in INTERACTIVE and t[1] and kind not in ITEM_KINDS:
                nuevos.append(f"{ROLE_ES.get(kind, kind)} «{t[1][:40]}»")
            continue
        for i, words in MARCAS:
            if o[i] != t[i] and t[i] in words and (i != 4 or t[i]):
                states.append(f"«{name[:50]}» {words[t[i]]}")
        if o[2] != t[2] and (o[2] or t[2]):
            states.append(f"«{name[:50]}» dice ahora «{str(t[2])[:60]}»" if kind == "edit" else f"«{name[:50]}» = «{str(t[2])[:60]}»")
    for k, t in a.items():
        if k not in b and not t[7] and t[1] and CT.get(t[0], "") in INTERACTIVE and CT.get(t[0]) not in ITEM_KINDS:
            idos.append(f"«{t[1][:40]}»")
    out = states[:4]
    if nuevos:
        out.append("aparece: " + ", ".join(nuevos[:6]))
    if idos and not nuevos:
        out.append("ya no está: " + ", ".join(idos[:4]))
    if texts:
        out.append("ahora dice " + ", ".join(f"«{x[:90]}»" for x in dict.fromkeys(texts[:4])))
    return out


def _propio_ax(rec: dict) -> tuple | None:
    """UIA thread: (toggle, selected, expanded) of one element, as in a _snap."""
    el = _valid(rec)
    if el is None:
        return None
    out = []
    for which, get in (("Toggle", lambda p: p.CurrentToggleState), ("SelectionItem", lambda p: bool(p.CurrentIsSelected)),
                       ("ExpandCollapse", lambda p: p.CurrentExpandCollapseState)):
        p = _pattern(el, which)
        try:
            out.append(get(p) if p is not None else (False if which == "SelectionItem" else -1))
        except comtypes.COMError:
            out.append(-1)
    return tuple(out)


def _cpu(pid: int) -> int:
    """CPU the app has used, in 100 ns units; -1 unknown."""
    t = st.process_times(pid)
    return t[1] if t else -1


def _ocupada(antes: int, ahora: int, segundos: float) -> bool:
    """It used at least a quarter of a core meanwhile: it is working on something (a short answer to a question of
    ours, counted in 15.6 ms ticks, is not that)."""
    return antes >= 0 and ahora - antes >= 0.25 * segundos * 1e7


class _Antes:
    """The window, its app's other windows and what it publishes, just before an action."""

    def __init__(self, info: dict, muda: bool = False, rec: dict | None = None):
        self.info, self.muda, self.rec = info, muda, rec
        self.espera_menu = False  # a right click: selecting the row is only the first half, its menu is the effect
        self.propio = uia(_propio_ax, rec) if rec is not None and not rec.get("ocr") else None
        self.tops = _tops()
        self.title = info["title"]
        self.snap = None if muda or info["browser"] else uia(_before, info["xid"])
        self.pix = _pix(info) if self.snap is None else None

    def _globo(self) -> str:
        """What the tooltip that appeared over the pointer says (its window's text; else the element's own help)."""
        def ax(h):
            try:
                e = st.UIA()[0].ElementFromHandle(h)
                return _clean(e.CurrentName) or _clean(st._text(h))
            except comtypes.COMError:
                return _clean(st._text(h))
        for h, v in _tops().items():
            if v[1] == "globo" and h not in self.tops and (t := uia(ax, h)) and st.norm(t) != st.norm(
                    st.proc_name(v[0]).rsplit(".", 1)[0]):  # (a toolkit may title it with the program's name)
                return f"su ayuda dice «{t[:120]}»"
        if self.rec is not None and not self.rec.get("ocr"):
            t = uia(lambda: _clean((lambda el: el.CurrentHelpText if el is not None else "")(_valid(self.rec))))
            if t:
                return f"su ayuda dice «{t[:120]}»"
        return ""

    def despues(self, espera: float = ESPERA_S, globo: bool = False, patron: bool = False) -> tuple[bool, str]:
        """patron: it was done through the app's own pattern, which returns once the app has taken it (a click is
        queued input instead): what it changes shows at once, so it is looked at right away and once its press has
        surely landed (~0.15 s in all, as before; the result says «no lo des por hecho»). A click is watched until
        something changes, or the app has stopped working on it (its CPU), or NADA_S."""
        xid, pid, me = self.info["xid"], self.info["pid"], os.getpid()
        t0 = time.monotonic()
        gasto, visto = _cpu(pid), t0
        medido = t0
        snap, dif, cambio, since, new, gone, tops = None, 0, False, None, {}, False, self.tops
        mirado = 0.0  # when the app was last asked what it shows (asking it makes it work: not counted as its own)

        def ventanas() -> bool:
            nonlocal tops, gone, new
            tops = _tops()
            fg = st.user32.GetForegroundWindow() or 0
            gone = not st.user32.IsWindow(xid) or (xid in self.tops and xid not in tops)
            new = {h: v for h, v in tops.items() if h not in self.tops and v[1] != "globo" and v[0] != me
                   and (v[0] == pid or v[4] == xid or h == fg)}
            menu_ya = any(v[1] == "menu" for v in new.values())
            return gone or bool(new and (menu_ya or not self.espera_menu or time.monotonic() - t0 > 1.2))

        def mirar() -> bool:
            nonlocal snap, dif, mirado
            mirado = time.monotonic()
            if self.snap is not None:
                snap = uia(_snap, xid)
                return snap is not None and snap != self.snap
            if self.pix is not None:
                dif = _pix_dif(self.pix, _pix(self.info))
                return dif > 3 or dif < 0
            return False

        rapido = patron and not globo and not self.espera_menu
        if rapido:  # a look at once (a selection), then windows only until a Qt button's click has landed (100 ms)
            for umbral in (0.03, 0.12):
                while time.monotonic() - t0 < umbral and not ventanas():
                    time.sleep(0.02)
                if gone or new:
                    break
                cambio = mirar()  # (asking it costs the app a few ms: under what counts as working on something)
                if cambio:
                    for _ in range(6 if snap is None and self.snap is not None else 1):  # it is going away
                        time.sleep(0.03)  # what follows at once (a dialog after a repaint) is still seen
                        if ventanas():
                            break
                    break
        while not rapido:
            now = time.monotonic()
            if ventanas():
                time.sleep(0.1)
                ventanas()
                break
            if now - mirado >= 0.1:
                cambio = mirar()
            if cambio and not self.espera_menu:
                since = since or now
                if now - since >= 0.1:  # what follows at once (a dialog after a repaint) is still seen
                    break
            if globo and now - t0 > 0.3 and (t := self._globo()):
                return True, t
            if now - t0 > espera and (not self.espera_menu or now - t0 > 1.2):
                if globo or cambio or now - t0 > NADA_S:
                    break
                g = _cpu(pid)
                if _ocupada(gasto, g, max(0.03, now - medido)):  # nothing to see yet, but it is working on it
                    visto = now
                gasto, medido = g, now
                if now - visto >= QUIETA_S:
                    break
            time.sleep(0.03)
        parts = []
        if not gone and self.title and not st._text(xid) and not st.user32.IsWindowVisible(xid):
            gone = True  # caught while it was being destroyed
        if gone:
            parts.append("se cerró el menú" if self.tops.get(xid, (0, ""))[1] == "menu" else
                         f"se cerró la ventana «{self.title[:60]}»")
        for h, v in list(new.items())[:2]:
            if v[1] == "menu":
                ops = _menu_items(h)
                parts.append("se abrió el menú: " + ", ".join(ops) if ops else "se abrió un menú; elementos lo lista")
            else:
                parts.append(_resumen(h))
        if not gone and not new:
            t = st._text(xid)
            if t != self.title and t:
                parts.append(f"la ventana ahora se titula «{t[:70]}»")
            if snap is not None and self.snap is not None and snap != self.snap:
                parts += _diferencias(self.snap, snap) or ["cambió lo que se ve en la ventana"]
            if not parts and self.propio is not None:  # itself: a row out of view, a cell of a big table
                ahora = uia(_propio_ax, self.rec)
                if ahora is not None and ahora != self.propio:
                    name = self.rec["name"][:50]
                    parts += [f"«{name}» {words[ahora[i - 3]]}" for i, words in MARCAS
                              if ahora[i - 3] != self.propio[i - 3] and ahora[i - 3] in words and (i != 4 or ahora[1])]
            left = [h for h, v in self.tops.items() if v[1] == "menu" and v[0] == pid and h not in tops]
            if left:
                parts.append("se cerró el menú")
            if not parts and (dif > 3 or dif < 0):
                parts.append("solo cambió un detalle de la imagen" if 0 < dif < POCO else "cambió la imagen de la ventana")
        return bool(parts), "; ".join(parts)


_nulas: dict = {}  # (xid, what) -> (times in a row it changed nothing, when)
NULA_S = 120
OTRA_VIA = ("prueba otra vía: teclas (Return, Tab, atajo del menú), pulsar con como=raton, el menú de la app, o elementos "
            "para ver qué hay delante")


def _con_efecto(info: dict, clave: str, hecho: str, hacer, pt=None, muda: bool = False, como: str = "",
                espera: float | None = None, rec: dict | None = None) -> dict:
    """Do it and say what it changed. hacer() -> "" or why it could not. The same thing without effect twice is not
    done a third time: the result asks for another way."""
    key = (info["xid"], clave)
    n, when = _nulas.get(key, (0, 0.0))
    if n >= 2 and time.monotonic() - when < NULA_S:
        return R(f"No lo repetí: ya van {n} veces sin que cambie nada. En vez de eso, {OTRA_VIA}.", False, sin_efecto=True)
    try:
        antes = _Antes(info, muda, rec)
        antes.espera_menu = como == "derecho"
    except Exception as exc:  # noqa: BLE001  (acting matters more than watching)
        print(f"efecto: {type(exc).__name__}: {exc}", file=sys.stderr)
        antes = None
    bad = hacer()
    if bad:
        return R(bad, False)
    if antes is None:
        return R(f"{hecho}; no pude comprobar qué cambió: míralo.", point=pt)
    encima = como == "encima"
    cambio, texto = antes.despues(1.1 if encima else espera if espera is not None else 0.7 if info["browser"] else ESPERA_S,
                                  encima, patron=espera is not None and espera < ESPERA_S)
    if cambio:
        for k in [k for k in _nulas if k[0] == info["xid"]]:
            del _nulas[k]
        return R(f"{hecho}: {texto}.", point=pt)
    if encima:
        return R(f"{hecho}: no enseña nada más.", point=pt)
    _nulas[key] = (n + 1, time.monotonic())
    if n:
        return R(f"{hecho}, y por segunda vez no cambió nada. No lo repitas: {OTRA_VIA}.", point=pt, sin_efecto=True)
    return R(f"{hecho}, pero no cambió nada a la vista. No lo des por hecho.", point=pt, sin_efecto=True)


# ------------------------------------------------------------------ the pointer, like a hand
def _como(a: dict) -> str:
    c = st.norm(a.get("como") or "")
    if _yes(a.get("doble")) or c.startswith("dob"):
        return "doble"
    if c.startswith(("der", "right")) or str(a.get("boton", "")).lower().startswith(("der", "right")):
        return "derecho"
    return next((v for k, v in (("enc", "encima"), ("hov", "encima"), ("arr", "arrastrar"), ("desm", "desmarcar"),
                                ("mar", "marcar"), ("rat", "raton")) if c.startswith(k)), "")


HECHO = {"doble": "Doble clic en", "derecho": "Clic derecho en", "encima": "Puse el puntero sobre", "raton": "Clic en",
         "arrastrar": "Arrastré"}
MOUSEEVENTF_MOVE = 0x1


def _mover(x: int, y: int) -> None:
    st.user32.SetCursorPos(int(x), int(y))
    st._send([st._mouse(MOUSEEVENTF_MOVE)])  # the app sees a movement, not only a pointer that is somewhere else


def _arrastrar(p: tuple, q: tuple) -> bool:
    """Press, move in small steps (toolkits start a drag only after some motion), pause over the target, release."""
    manos.ceder()
    before = st.pointer()
    ok = True
    try:
        _mover(*p)
        time.sleep(0.05)
        ok = st._send([st._mouse(st.MOUSEEVENTF_LEFTDOWN)])
        time.sleep(0.06)
        for k in range(1, 13):
            _mover(round(p[0] + (q[0] - p[0]) * k / 12), round(p[1] + (q[1] - p[1]) * k / 12))
            time.sleep(0.015)
        time.sleep(0.12)
        _mover(q[0] + 1, q[1])
        time.sleep(0.05)
    finally:
        ok = st._send([st._mouse(st.MOUSEEVENTF_LEFTUP)]) and ok
    if before is not None:
        time.sleep(0.05)
        st.user32.SetCursorPos(*before)
    return ok


def _puntero(pt: tuple, como: str, hasta: tuple | None = None) -> bool:
    if como == "arrastrar":
        return _arrastrar(pt, hasta)
    if como == "encima":  # stays there: leaving would close what it opened
        manos.ceder()
        _mover(pt[0] - 3, pt[1])
        time.sleep(0.03)
        _mover(*pt)
        return True
    return _click(*pt, button="3" if como == "derecho" else "1", double=como == "doble")


def _destino(v: str) -> tuple[tuple | None, str]:
    """Where a drag ends: another element's id or a screen point «x,y»."""
    m = re.fullmatch(r"\s*(-?\d+)\s*[,; ]\s*(-?\d+)\s*", v)
    if m:
        return (int(m.group(1)), int(m.group(2))), ""
    n, rec, _err = _element({"id": v})
    if rec is None:
        return None, "Para arrastrar, a= otro id de elementos o un punto x,y."
    p = _el_rect(rec)
    return ((p[0] + p[2] // 2, p[1] + p[3] // 2), "") if p and p[2] > 0 else (None, f"El destino [{n}] ya no está a la vista.")


def _parte(v: str) -> tuple | None:
    """«70%» or «90%,50%»: a spot inside the element."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*%?\s*(?:[,; ]\s*(\d+(?:\.\d+)?)\s*%)?\s*", v) if "%" in v else None
    return (min(100.0, float(m.group(1).replace(",", "."))) / 100, min(100.0, float(m.group(2) or 50)) / 100) if m else None


# ------------------------------------------------------------------ values and choices
def _poner_valor(rec: dict, v: str) -> dict | None:
    """UIA thread: a slider or number to a value or a %. None = it does not let itself be set this way."""
    el = _valid(rec)
    m = re.fullmatch(r"\s*(-?\d+(?:[.,]\d+)?)\s*(%?)\s*", v)
    if el is None or not m:
        return None
    p = _pattern(el, "RangeValue")
    if p is None:
        return None
    try:
        if p.CurrentIsReadOnly:
            return None
        lo, hi = p.CurrentMinimum, p.CurrentMaximum
        want = float(m.group(1).replace(",", "."))
        if m.group(2) and hi > lo:
            want = lo + (hi - lo) * want / 100
        want = max(lo, min(hi, want)) if hi > lo else want
        old = p.CurrentValue
        lp = _pattern(el, "LegacyIAccessible")  # no ~2 s wait (see PRESS_ROLES)
        for setter in ((lambda: lp.SetValue(f"{want:g}")) if lp is not None else None, lambda: p.SetValue(want)):
            if setter is None:
                continue
            try:
                setter()
            except comtypes.COMError:
                continue
            for _ in range(8):
                time.sleep(0.03)
                now = p.CurrentValue
                if abs(now - want) <= max(0.51, (hi - lo) * 0.02):
                    return {"old": old, "now": now}
    except comtypes.COMError:
        pass
    return None


def _opciones(el) -> list:
    """UIA thread: the options of a drop-down or a menu: [(element, name)], of what it publishes now."""
    auto, U = _U()
    try:
        cond = auto.CreateOrCondition(auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, 50007),
                                      auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, 50011))
        arr = el.FindAll(U.TreeScope_Descendants, cond)
    except comtypes.COMError:
        return []
    out = []
    for k in range(min(arr.Length if arr else 0, 300)):
        e = arr.GetElement(k)
        try:
            name = _clean(e.CurrentName)
        except comtypes.COMError:
            continue
        if name:
            out.append((e, name))
    return out


def _actual(el) -> str:
    """UIA thread: what a drop-down shows now."""
    p = _pattern(el, "Value")
    try:
        v = str(p.CurrentValue or "") if p is not None else ""
        return _clean(v or el.CurrentName)
    except comtypes.COMError:
        return ""


def _elegir(n: int, rec: dict, info: dict, want: str) -> dict:
    """A choice of a drop-down or of a menu, by its text, whatever the app: through the list it publishes (opening it
    if it shows its options only then), or pressing the option in the menu it opened."""
    w = st.norm(want)

    def pick(ops):
        exact = [o for o in ops if st.norm(o[1]) == w]
        part = [o for o in ops if w in st.norm(o[1])]
        return (exact or (part if len(part) == 1 else []))[:1]

    def ax():
        el = _valid(rec)
        if el is None:
            return {"stale": True}
        was = _actual(el)
        ops, opened = _opciones(el), False
        ec = _pattern(el, "ExpandCollapse")
        if not ops and ec is not None:
            try:
                if ec.CurrentExpandCollapseState == 0:
                    ec.Expand()
                    opened = True
                    time.sleep(0.15)
                    ops = _opciones(el) or [o for h in _menus_de(info)  # (Qt: its list is a window of its own)
                                            for o in _opciones(_U()[0].ElementFromHandle(h))]
            except comtypes.COMError:
                pass
        hit = pick(ops)
        if hit:
            e, name = hit[0]
            done = False
            si = _pattern(e, "SelectionItem")
            if si is not None:
                try:
                    si.Select()
                    done = True
                except comtypes.COMError:
                    pass
            if not done:
                done = _act(e, "LegacyIAccessible") or _act(e, "Invoke")
            time.sleep(0.1)
            try:
                if ec is not None and ec.CurrentExpandCollapseState == 1 and rec["role"] == "combo":
                    ec.Collapse()
            except comtypes.COMError:
                pass
            now = _actual(el)
            return {"now": now if done and (st.norm(name) in st.norm(now) or now != was) else "", "was": was,
                    "opcion": name}
        if opened and ec is not None:
            try:
                ec.Collapse()
            except comtypes.COMError:
                pass
        if ops:
            return {"ops": [o[1] for o in ops]}
        vp = _pattern(el, "Value")  # an editable drop-down without a published list takes the text itself
        try:
            if vp is not None and not vp.CurrentIsReadOnly and rec["role"] == "combo":
                vp.SetValue(want)
                time.sleep(0.05)
                now = _actual(el)
                if st.norm(want) in st.norm(now):
                    return {"now": now, "was": was, "opcion": want}
        except comtypes.COMError:
            pass
        return {"was": was}

    r = uia(ax, timeout=20)
    if r.get("stale"):
        return R(f"El elemento [{n}] ya no existe. Vuelve a llamar a elementos.", False)
    if r.get("ops"):
        return R(f"«{rec['name']}» no tiene «{want}». Tiene: {', '.join(r['ops'][:30])}.", False)
    if r.get("now"):
        same = st.norm(r["was"]) == st.norm(r["now"])
        return R(f"«{rec['name']}» ya estaba en «{r['now']}»." if same else f"Elegí «{r['now']}» (antes «{r['was']}»).")
    if r.get("opcion") and rec["role"] == "combo":
        # the list took the selection but the drop-down did not (Qt): with the cursor on it, every toolkit goes to the
        # option that starts with what is typed; Intro confirms it
        for keys in ((), ("Return",)):
            if not _teclas_en(rec, *keys, texto="" if keys else r["opcion"][:12]):
                break
            time.sleep(0.2)
            now = uia(lambda: _actual(_valid(rec)) if _valid(rec) is not None else "")
            if st.norm(r["opcion"]) in st.norm(now):
                return R(f"Elegí «{r['opcion']}» (antes «{r['was']}»).")
        why = " (la sesión está bloqueada)" if st.session_locked() else ""
        return R(f"No pude elegir «{r['opcion']}» en «{rec['name']}»: esta app solo lo cambia con el teclado y no "
                 f"pude usarlo{why}; sigue en «{r['was']}».", False)
    if r.get("opcion"):
        return R(f"Elegí «{r['opcion']}» en «{rec['name']}», pero no veo que haya cambiado (sigue en «{r['was']}»).", False)
    def en_menus():
        for h in _menus_de(info):
            k = uia(lambda h=h: next((_register(e.BuildUpdatedCache(_cr("element")), "menuitem", name, _info_de(h))
                                      for e, name in pick(_opciones(st.UIA()[0].ElementFromHandle(h)))), None))
            if k is not None:
                return k
        return None

    k = en_menus()  # its menu may be open already
    if k is None:
        opened = pulsar({"id": n, "_abrir": True})  # its options only exist once it is open (a menu, a custom list)
        if not opened["ok"]:
            return opened
        k = en_menus()
        if k is None:
            return R(f"Lo abrí, pero no vi «{want}». {opened['text']}", False)
    return pulsar({"id": k, "_abrir": True})


# ------------------------------------------------------------------ pulsar
_FILA = re.compile(r"^\[(\d+)\][^«\n]*«(.*?)»", re.M)


def _por_nombre(a: dict, nombre: str, traer: bool = False) -> tuple[int, dict | None]:
    """An element named in a window (nombre=, ventana=): the elementos call runs inside the tool instead of costing a
    model turn (~1 s and a whole prompt) before every click. (id, None) when one element matches, or one has that very
    name; else (0, what to give back: the candidates with their ids, as elementos lists them). traer (pulsar,
    escribir: they act on it anyway): a minimized window is brought back first, else it shows nothing to find."""
    def tiene(x: dict) -> bool:
        return x["ok"] and "Nada coincide con" not in x["text"] and bool(_FILA.search(x["text"]))

    def lista(xid: int) -> dict:
        if traer and st.user32.IsIconic(xid):
            st.show_window(xid, "restore")
            t0 = time.monotonic()
            while st.user32.IsIconic(xid) and time.monotonic() - t0 < 1.5:
                time.sleep(0.05)
            st.activate_verified(xid)
            time.sleep(0.25)  # its controls are laid out again
        r = elementos({"ventana": hex(xid), "filtro": nombre, "max": 12})
        # said another way than it is written («el buscador» for «Buscar un chat»): the start of each long word
        suelto = " ".join(w[:max(4, len(w) - 3)] if len(w) >= 6 else w for w in st.norm(nombre).split())
        if not tiene(r) and suelto != st.norm(nombre):
            r2 = elementos({"ventana": hex(xid), "filtro": suelto, "max": 12})
            return r2 if tiene(r2) else r
        return r

    if a.get("ventana"):
        info, err = _resolve({"ventana": a["ventana"]})
        r = lista(info["xid"]) if info is not None else R(err, False)
        if not tiene(r) and (info is None and err.startswith("Hay ") or info is not None and not _parse_xid(
                str(a["ventana"]).lower().replace("xid", "").strip())):
            # «chrome» with three Chrome windows open: the first, front to back, that has it
            q = st.norm(str(a["ventana"]))
            ws = [w for w in st.windows() if st._score(w, q)[0] > 0]  # every one it names, not only the best named
            r = next((x for x in (elementos({"ventana": hex(w.get_xid()), "filtro": nombre, "max": 12})
                                  for w in ws[:4] if not st.user32.IsIconic(w.get_xid())
                                  and (info is None or w.get_xid() != info["xid"])) if tiene(x)), r)
    else:
        w = target()
        r = lista(w.get_xid()) if w is not None else elementos({"filtro": nombre, "max": 12})
    if not r["ok"]:
        return 0, r
    partes = [p for p in r["text"].split("\n\nDetrás: ") if "Nada coincide con" not in p]  # its alternatives: not his
    filas = [(int(n), nm) for p in partes for n, nm in _FILA.findall(p)]
    if not filas:
        return 0, {**r, "ok": False}
    mismas = [n for n, nm in filas if st.norm(nm) == st.norm(nombre)]
    if len(mismas) == 1 or len(filas) == 1:
        return (mismas or [filas[0][0]])[0], None
    cand = mismas or [n for n, _nm in filas]
    with _lock:
        recs = [_elements.get(n) for n in cand]
    if all(recs) and len({(r["role"], st.norm(r["name"])) for r in recs}) == 1 \
            and len({_el_rect(r) for r in recs}) == 1:  # one control listed twice (an open menu: 23/12)
        return cand[0], None
    return 0, R(f"Hay {len(filas)} que encajan con «{nombre}»; elige por id. {r['text']}", False)


def pulsar(a: dict) -> dict:
    """Press an element by id (or by its name in a window: nombre=, ventana=) and say what changed. como= doble, derecho, encima, arrastrar, marcar/desmarcar, raton (a
    real click even if the app offers its own action). a= the choice of a drop-down, a slider's value, a spot inside it
    in %, or where a drag ends. Its own UI Automation pattern when it has one (no mouse), else a real click at its
    centre (web elements and list rows are scrolled into view first)."""
    if a.get("id") in (None, "") and str(a.get("nombre") or "").strip():
        n, bad = _por_nombre(a, str(a["nombre"]).strip(), traer=True)
        if bad is not None:
            return bad
        a = {**a, "id": str(n)}
    if a.get("id") in (None, ""):
        return R("Falta qué pulsar: id (de elementos) o nombre= del botón, la pestaña…; no pulsé nada.", False)
    n, rec, err = _element(a)
    if rec is None:
        return R(err, False)
    if n in _preguntas:  # the answer to «save changes?» / «leave?»: what counts is whether the window went, or what it asks next
        main = _preguntas.pop(n)
        r = pulsar(a)
        if not r["ok"]:
            return r
        time.sleep(0.5)
        r2 = _cerrando(main, 1.5)
        return r2 if r2["ok"] or r2.get("pide") else R(f"Pulsé «{rec['name']}»; la ventana sigue abierta.")
    como, dest = _como(a), str(a.get("a") or a.get("hasta") or "").strip()
    info = _alive(rec["xid"]) or (_info_de(rec["xid"]) if st.user32.IsWindow(rec["xid"]) else None)
    if info is None:
        return R("Su ventana ya no existe. Vuelve a llamar a elementos.", False)
    if not rec["browser"] and not a.get("_abrir") and (dlg := _dialogo(info)) is not None and dlg["modal"]:
        return R(f"No pulsé «{rec['name']}»: delante {_resumen(dlg['xid']).replace('se abrió', 'está', 1)}. "
                 "Contéstalo antes.", False)
    if dest and como != "arrastrar" and not rec.get("ocr"):
        if rec["role"] in ("slider", "spinner", "scrollbar"):
            r = uia(_poner_valor, rec, dest)
            if r is not None:
                return R(f"«{rec['name']}» en {r['now']:g} (antes {r['old']:g}).")
        elif rec["role"] in ("combo", "menuitem", "menu", "list", "tree", "button") and not _parte(dest):
            return _elegir(n, rec, info, dest)  # (a button: the option of the menu it opens)
    if rec.get("ocr"):
        place = _ocr_place(rec)
        if place is None:
            return R(f"«{rec['name']}» ya no está en la ventana. Vuelve a llamar a elementos.", False)
        r = {"name": rec["name"], "rect": place, "how": None, "on": None}
    else:
        r = uia(_pulsar_ax, rec, a, como, dest)
    if r.get("caption"):
        return R(f"No pulsé «{r['name']}»: es un botón de la barra de la propia ventana (cerrarla, minimizarla o "
                 "maximizarla), no del aviso o panel que buscas. Busca el botón dentro del aviso (elementos con otro "
                 "filtro) o usa teclas (Escape). Solo si él pidió cerrar/minimizar la VENTANA: ventana_entera=si.",
                 False)
    if r.get("stale"):
        return R(f"El elemento [{n}] ya no existe (la ventana o la página cambió). Vuelve a llamar a elementos.",
                 False)
    name, how = r["name"], r["how"]
    if r.get("off"):
        return R(f"No pulsé «{name}»: está desactivado. Falta algo antes (un campo, una selección).", False)
    if como in ("marcar", "desmarcar") and r.get("on") == (como == "marcar"):
        quedo = ("desplegado" if r["on"] else "plegado") if r.get("rama") else "marcado" if r["on"] else "sin marcar"
        return R(f"«{name}» ya estaba {quedo}; no lo toqué.")
    x, y, w, h = r.get("rect") or (0, 0, 0, 0)
    pt = (x + w // 2, y + h // 2) if w > 0 and h > 0 else None
    if how is None:  # a real pointer: the element must be on screen, inside its window
        if pt is None:
            return R(f"«{name}» no tiene posición en pantalla (está oculto).", False)
        if (part := _parte(dest)) is not None:
            pt = (int(x + (w - 1) * part[0]), int(y + (h - 1) * part[1]))
        if not rec.get("ocr") and rec["role"] not in ("menuitem",) and not _inside(pt, info["client"]) \
                and not _inside(pt, info["geom"]):
            return R(f"«{name}» está fuera de la parte visible de la ventana; usa desplazar con su id.", False)
    hasta = None
    if como == "arrastrar":
        hasta, bad = _destino(dest)
        if hasta is None:
            return R(bad, False)

    def hacer() -> str:
        if how in ("expand", "collapse"):
            uia(_hacer_ax, rec, how)
            if uia(_estado_ax, rec, True) != (how == "expand"):  # Qt trees: only the keyboard folds them
                _teclas_en(rec, "Right" if how == "expand" else "Left")
            return ""
        if how is not None:
            if not uia(_hacer_ax, rec, how):
                return f"No pude pulsar «{name}»."
            if rec["role"] == "menuitem":
                _cerrar_menu(info)
            return ""
        if rec["role"] != "menuitem" and not st.activate_verified(rec["xid"]):
            return st.front_failure(info["desc"], "no hice clic")
        return "" if _puntero(pt, como, hasta) else f"No pude hacer clic en «{name}»."

    verbo = {"select": "Seleccioné", "open": "Abrí", "expand": "Desplegué", "collapse": "Plegué"}.get(how or "")
    said = f"{HECHO.get(como) or verbo or ('Pulsé' if how is not None else 'Clic en')} «{name}»" + (
        f" hasta {hasta[0]},{hasta[1]}" if hasta else "")
    res = _con_efecto(info, f"{como}|{dest}|{rec['name']}|{x // 8},{y // 8}", said, hacer, pt, bool(rec.get("ocr")),
                      como, espera=0.15 if how is not None else None, rec=rec)
    if como in ("marcar", "desmarcar") and res["ok"] and not rec.get("ocr"):
        now = uia(_estado_ax, rec, bool(r.get("rama")))
        if now is not None and now != (como == "marcar"):
            quedo = ("desplegado" if como == "marcar" else "plegado") if r.get("rama") else \
                "marcado" if como == "marcar" else "sin marcar"
            por = ""
            if r.get("rama") and st.session_locked():
                por = " (esta app solo lo cambia con el teclado y la sesión está bloqueada)"
            return R(f"Pulsé «{name}», pero no quedó {quedo}{por}.", False, point=pt)
        if not r.get("rama"):
            quedo = f"«{name}» {'marcado' if como == 'marcar' else 'sin marcar'}"
            if quedo not in res["text"]:
                res["text"] = res["text"].rstrip(".") + f"; {quedo}."
    return res


def _estado_ax(rec: dict, rama: bool = False) -> bool | None:
    """UIA thread: is it checked / selected / unfolded (rama: a tree's branch) now? None = it has no such state."""
    el = _valid(rec)
    if el is None:
        return None
    if rama:
        p = _pattern(el, "ExpandCollapse")
        try:
            return None if p is None else p.CurrentExpandCollapseState == 1
        except comtypes.COMError:
            return None
    p = _pattern(el, "Toggle")
    try:
        if p is not None:
            return p.CurrentToggleState == 1
        p = _pattern(el, "SelectionItem")
        if p is not None:
            return bool(p.CurrentIsSelected)
        p = _pattern(el, "ExpandCollapse")
        if p is not None and p.CurrentExpandCollapseState != 3:
            return p.CurrentExpandCollapseState == 1
    except comtypes.COMError:
        pass
    return None


def _pulsar_ax(rec: dict, a: dict, como: str, dest: str) -> dict:
    """UIA thread: what the element is and how it will be pressed: how = a pattern to use, or None for the pointer."""
    el = _valid(rec)
    if el is None:
        return {"stale": True}
    name = _name_of(el, cached=False) or rec["name"]
    if not _yes(a.get("ventana_entera")) and rec.get("caption"):
        return {"caption": True, "name": name}
    item = rec["role"] in ITEM_KINDS or rec["role"] == "cell"  # one click selects a row or a cell, two open it
    try:
        off = not el.CurrentIsEnabled and not rec["browser"]
        hidden = bool(el.CurrentIsOffscreen)
    except comtypes.COMError:
        off, hidden = False, False
    if (rec["browser"] or (item and hidden)) and (p := _pattern(el, "ScrollItem")) is not None:
        try:  # a page element, or a row scrolled out of view: into view first
            p.ScrollIntoView()
            time.sleep(0.12)
        except comtypes.COMError:
            pass
    out = {"name": name, "rect": _rect_of(el, cached=False), "how": None, "off": off, "on": None}
    if como in ("marcar", "desmarcar"):
        tg, si, ec = _pattern(el, "Toggle"), _pattern(el, "SelectionItem"), _pattern(el, "ExpandCollapse")
        try:
            if item and ec is not None and ec.CurrentExpandCollapseState != 3:  # a branch: unfold / fold it
                on = ec.CurrentExpandCollapseState == 1
                out.update(on=on, rama=True, how="collapse" if on else "expand")
            elif tg is not None:
                out.update(on=tg.CurrentToggleState == 1, how="Toggle")
            elif si is not None:
                on = bool(si.CurrentIsSelected)
                out.update(on=on, how="unselect" if on else "select")
        except comtypes.COMError:
            pass
        return out
    if rec["browser"] or como in ("doble", "derecho", "encima", "arrastrar", "raton") or _parte(dest):
        if item and como == "doble" and not rec["browser"]:  # a row opens with its own default action (the double click)
            if _pattern(el, "LegacyIAccessible") is not None or _pattern(el, "Invoke") is not None:
                out["how"] = "open"
        elif item and como == "derecho" and not rec["browser"]:
            _act(el, "LegacySelect") or _act(el, "SelectionItem")  # its menu is about what is selected
        if out["rect"][2] <= 0 and como == "doble" and not item and _pattern(el, "Invoke") is not None:
            out["how"] = "Invoke"  # it gives no place, but says what it can do
        return out
    if item:
        # a row is chosen by selecting it (Invoke would open it)
        if _pattern(el, "LegacyIAccessible") is not None or _pattern(el, "SelectionItem") is not None:
            out["how"] = "select"
        return out
    order = ("Invoke", "Toggle", "SelectionItem", "ExpandCollapse", "LegacyIAccessible")
    if rec["role"] in PRESS_ROLES:
        order = ("LegacyIAccessible",) + order[:-1]
    for w in order:
        p = _pattern(el, w)
        if p is None:
            continue
        if w == "LegacyIAccessible":
            try:
                if not p.CurrentDefaultAction:
                    continue
            except comtypes.COMError:
                continue
        out["how"] = w
        break
    return out


WM_KEYDOWN, WM_KEYUP, VK_ESCAPE = 0x100, 0x101, 0x1B


def _cerrar_menu(info: dict) -> None:
    """An option chosen through accessibility does its job but leaves its menu open (Qt), where a click would have
    closed it: Escape to that menu's own window, nowhere else."""
    time.sleep(0.12)
    for h in _menus_de(info)[:1]:
        st.user32.PostMessageW(h, WM_KEYDOWN, VK_ESCAPE, 0x00010001)
        st.user32.PostMessageW(h, WM_KEYUP, VK_ESCAPE, 0xC0010001)


def _teclas_en(rec: dict, *keys: str, texto: str = "") -> bool:
    """For what an app only changes with the keyboard (a Qt drop-down or tree): its window in front, the cursor on the
    element, then the keys (or a text)."""
    if not st.activate_verified(rec["xid"]) or not uia(_focus_ax, rec).get("focused"):
        return False
    ok = st.type_text(texto) if texto else True
    return (st.key_combo(*keys) if keys else True) and ok


def _hacer_ax(rec: dict, how: str) -> bool:
    """UIA thread: press it through its own pattern."""
    el = _valid(rec)
    if el is None:
        return False
    if how == "select":
        return _act(el, "LegacySelect") or _act(el, "SelectionItem")
    if how == "unselect":
        p = _pattern(el, "SelectionItem")
        try:
            p.RemoveFromSelection()
            return True
        except (comtypes.COMError, AttributeError):
            return _act(el, "Toggle")
    if how == "open":
        _act(el, "LegacySelect") or _act(el, "SelectionItem")
        return _act(el, "LegacyIAccessible") or _act(el, "Invoke")
    if how in ("expand", "collapse"):
        p = _pattern(el, "ExpandCollapse")
        try:
            p.Expand() if how == "expand" else p.Collapse()
            return True
        except (comtypes.COMError, AttributeError):
            return False
    if how == "LegacyIAccessible" and _act(el, how):
        return True
    return _act(el, how) or (how == "LegacyIAccessible" and _act(el, "Invoke"))


def _window_at(x: int, y: int) -> dict | None:
    """The topmost app window under a screen point."""
    for w in st.windows():
        if w.is_minimized():
            continue
        if _inside((x, y), w.get_geometry()):
            return _info(w)
    return None


def _shot_of(x: int, y: int, xid: int = 0) -> dict | None:
    """The newest capture this point comes from (coordinates only make sense for the window they were seen in)."""
    now = time.monotonic()
    for s in reversed(_shots):
        if now - s["t"] > SHOT_S:
            break
        if _inside((x, y), s["rect"]) and (not xid or not s["xid"] or s["xid"] == xid):
            if s["xid"]:
                return {"xid": s["xid"], "geom": s["geom"]}
            hit = next(((w, g) for w, g in s["wins"] if _inside((x, y), g)), None)
            return {"xid": hit[0], "geom": hit[1]} if hit else None
    return None


def _shot_add(xid: int, geom, rect) -> None:
    """Remember a capture: of one window (xid), or of the screen with the windows it showed, front first."""
    wins = [] if xid else [(w.hwnd, tuple(w.get_geometry())) for w in st.windows()
                           if not w.other_desktop and not w.is_minimized()]
    _shots.append({"t": time.monotonic(), "xid": xid, "geom": tuple(geom or ()), "rect": tuple(rect), "wins": wins})
    del _shots[:-4]


def clic(a: dict) -> dict:
    """Click at screen coordinates (from ver_pantalla), or with the right button. The point belongs to the window
    it was SEEN in: that one is put in front (followed if it moved), never whatever is on top now. como= and a= as in
    pulsar (doble, derecho, encima, arrastrar hasta a=x,y)."""
    try:
        x, y = int(float(a["x"])), int(float(a["y"]))
    except (KeyError, ValueError, TypeError):
        return R("Faltan x e y.", False)
    if a.get("ventana") or a.get("xid"):
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
        if not _inside((x, y), info["geom"]):
            return R(f"({x}, {y}) está fuera de {info['desc']}; no hice clic.", False)
        seen = _shot_of(x, y, info["xid"])
    else:
        seen = _shot_of(x, y)
        info = _alive(seen["xid"]) if seen else _window_at(x, y)
        if seen and info is None:
            return R("La ventana donde viste ese punto ya se cerró; no hice clic. Vuelve a mirar.", False)
    if seen and seen["geom"] and info["geom"] != seen["geom"]:
        if info["geom"][2:] != seen["geom"][2:]:
            return R(f"{info['desc']} cambió de tamaño desde la captura; no hice clic. Vuelve a mirar.", False)
        x, y = x + info["geom"][0] - seen["geom"][0], y + info["geom"][1] - seen["geom"][1]
    if info is not None:
        if not st.activate_verified(info["xid"]):
            return R(st.front_failure(info["desc"], "no hice clic"), False)
        over = _window_at(x, y)
        if over is not None and over["xid"] != info["xid"] and over["pid"] != info["pid"]:
            return R(f"Ese punto lo tapa {over['desc']}, no es {info['desc']}; no hice clic.", False)
    como, hasta = _como(a), None
    if como == "arrastrar":
        hasta, bad = _destino(str(a.get("a") or ""))
        if hasta is None:
            return R(bad, False)
    said = f"{HECHO.get(como, 'Clic en')} ({x}, {y})" + (f" hasta {hasta[0]},{hasta[1]}" if hasta else "")
    if info is None:
        ok = _puntero((x, y), como, hasta)
        return R(f"{said}; ahí no hay ninguna ventana." if ok else "No pude mover el puntero.", ok, point=(x, y))
    return _con_efecto(info, f"{como}|{x // 8},{y // 8}", f"{said} en {info['desc']}",
                       lambda: "" if _puntero((x, y), como, hasta) else "No pude hacer clic.", (x, y), como=como)


def _needs_paste(text: str) -> bool:
    return "\n" in text or len(text) > 300


def _type_text(text: str, terminal: bool = False) -> bool:
    """Type into the focused window: Unicode key events (any language); long or multi-line text is pasted
    through the clipboard (kept out of its history, the previous text put back)."""
    if not text:
        return True
    if not _needs_paste(text):
        return st.type_text(text)
    old = st.clipboard_get()
    if old is None and st.clipboard_formats():
        return st.type_text(text)  # the clipboard holds something that is not text (an image...): do not lose it
    if not st.clipboard_set(text, history=False):
        return st.type_text(text)
    ok = st.key_combo("ctrl+v")
    time.sleep(0.35)
    if old is not None:
        st.clipboard_set(old, history=False)
    return ok


def _focus_ax(rec: dict) -> dict:
    """UIA thread: give the element keyboard focus."""
    el = _valid(rec)
    if el is None:
        return {"stale": True}
    try:
        if el.CurrentHasKeyboardFocus:
            return {"focused": True}
    except comtypes.COMError:
        pass
    focused = _give_focus(el)
    x, y, w, h = _rect_of(el, cached=False)
    return {"focused": focused, "pt": (x + w // 2, y + h // 2) if w > 0 and h > 0 else None}


def _text_of(el, limit: int = 2000) -> str | None:
    """UIA thread: an element's text: its Value, else its TextPattern."""
    p = _pattern(el, "Value")
    if p is not None:
        try:
            return str(p.CurrentValue or "")
        except comtypes.COMError:
            pass
    p = _pattern(el, "Text")
    if p is not None:
        try:
            return str(p.DocumentRange.GetText(limit) or "")
        except comtypes.COMError:
            pass
    return None


FIELD_CTS = (CT_EDIT, 50030, 50003)  # Edit, Document, ComboBox


def _focused_ax(pid: int):
    """UIA thread: the text field with the keyboard focus, if it is in this window's process: (element, name,
    single line) or None."""
    auto, _U2 = _U()
    try:
        el = auto.GetFocusedElement()
        if not el or el.CurrentProcessId != pid or el.CurrentControlType not in FIELD_CTS or el.CurrentIsPassword:
            return None
        txt = _text_of(el)
        if txt is None:
            return None
        return el, _clean(el.CurrentName)[:60], el.CurrentControlType == CT_EDIT and "\n" not in txt \
            and "\r" not in txt
    except comtypes.COMError:
        return None


# ------------------------------------------------------------------ writing (Linux: teclado.py + _escribir_campo)
def _ventanas_ahora() -> tuple[dict, int]:
    """({hwnd: title} of the windows and dialogs, the one in front), for teclado_comun.what_changed."""
    me = os.getpid()
    ws = {h: v[2] for h, v in _tops().items() if v[1] == "ventana" and v[0] != me}
    fg = st.user32.GetForegroundWindow() or 0
    return ws, (st.user32.GetAncestor(fg, GA_ROOTOWNER_) or fg) if fg and fg not in ws else fg


def _texto_entero(el, limit: int = 100_000) -> str | None:
    """UIA thread: everything a field holds: its Value, else its TextPattern."""
    p = _pattern(el, "Value")
    if p is not None:
        try:
            return str(p.CurrentValue or "")
        except comtypes.COMError:
            pass
    p = _pattern(el, "Text")
    if p is not None:
        try:
            return str(p.DocumentRange.GetText(limit) or "")
        except comtypes.COMError:
            pass
    return None


def _probe(rec: dict) -> dict:
    """UIA thread: what the field is and holds: value = its text can be set without keys; doc = a document (one text
    for many paragraphs); caret = where the cursor is (-1 unknown)."""
    el = _valid(rec)
    if el is None:
        return {"stale": True}
    try:
        ct = int(el.CurrentControlType)
    except comtypes.COMError:
        return {"stale": True}
    vp, tp = _pattern(el, "Value"), _pattern(el, "Text")
    out = {"value": False, "text": vp is not None or tp is not None, "doc": ct == 50030, "multi": False,
           "before": None, "n": -1, "caret": -1, "password": rec["role"] == "password"}
    try:
        out["value"] = vp is not None and not vp.CurrentIsReadOnly
    except comtypes.COMError:
        pass
    if out["password"]:
        return out  # its text is not readable: only its length after writing, if anything
    before = _texto_entero(el)
    if before is not None:
        out["before"], out["n"] = tk._norm(before), len(tk._norm(before))
    try:  # many lines: a document, or an edit with a TextPattern that holds line breaks
        out["multi"] = out["doc"] or (tp is not None and ct != 50004) or "\n" in (out["before"] or "")
        if ct == 50004 and tp is not None and not out["multi"]:
            out["multi"] = bool(st.user32.GetWindowLongPtrW(int(el.CurrentNativeWindowHandle or 0), GWL_STYLE) & 0x4)  # ES_MULTILINE
    except comtypes.COMError:
        pass
    if tp is not None and out["before"] is not None:
        try:
            sel = tp.GetSelection()
            if sel and sel.Length:
                r = tp.DocumentRange.Clone()
                r.MoveEndpointByRange(1, sel.GetElement(0), 0)  # End to the selection's Start
                out["caret"] = len(tk._norm(r.GetText(-1) or ""))
        except comtypes.COMError:
            pass
    return out


def _componer(before: str, text: str, mode: str, phrase: str, caret: int) -> str | None:
    """The field's new text, written without keys; None = not this way."""
    if mode == "all":
        return text
    if mode == "end":
        return before + text
    if mode == "start":
        return text + before
    if mode == "cursor":
        return before[:caret] + text + before[caret:] if 0 <= caret <= len(before) else None
    if mode == "phrase":
        i, _c = tk._find(before, phrase)
        return before[:i] + text + before[i + len(phrase):] if i >= 0 else None
    return None


def _poner_texto(rec: dict, want: str) -> bool:
    """UIA thread: the field's value set to `want` (LegacyIAccessible first: no ~2 s wait, see PRESS_ROLES)."""
    el = _valid(rec)
    if el is None:
        return False
    if rec["role"] == "combo":
        # an editable drop-down keeps its text in the field inside it (Qt: setting the drop-down's own value does
        # nothing, and UIA's SetValue on it waits 2 s for nothing)
        auto, U = _U()
        try:
            inner = el.FindFirst(U.TreeScope_Children, auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, CT_EDIT))
        except comtypes.COMError:
            inner = None
        el = inner or el
    p = _pattern(el, "Value")
    if p is None:
        return False
    try:
        if p.CurrentIsReadOnly:
            return False
        lp = _pattern(el, "LegacyIAccessible")
        if lp is not None:
            try:
                lp.SetValue(want)
                time.sleep(0.03)
                if tk._norm(str(p.CurrentValue or "")) == tk._norm(want):
                    return True
            except comtypes.COMError:
                pass
        p.SetValue(want)
        return True
    except comtypes.COMError:
        return False


def _leer_campo(rec: dict) -> tuple[str | None, int]:
    """UIA thread: (its text normalised or None, its length; -1 = unknown)."""
    el = _valid(rec)
    if el is None:
        return None, -1
    if rec["role"] == "combo":
        auto, U = _U()
        try:
            el = el.FindFirst(U.TreeScope_Children, auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, CT_EDIT)) or el
        except comtypes.COMError:
            pass
    if rec["role"] == "password":
        return None, -1  # Windows does not let anyone read it back, not even its length
    t = _texto_entero(el)
    if t is None:
        return None, -1
    return tk._norm(t), len(tk._norm(t))


def _seleccionar(rec: dict, phrase: str) -> dict:
    """UIA thread: select the first time the phrase appears in the field (case aside when exact is absent)."""
    el = _valid(rec)
    tp = _pattern(el, "Text") if el is not None else None
    if tp is None:
        return {"ok": False}
    try:
        whole = tk._norm(tp.DocumentRange.GetText(-1) or "")
        i, cnt = tk._find(whole, phrase)
        if i < 0:
            return {"ok": False}
        r = tp.DocumentRange.FindText(whole[i:i + len(phrase)], False, False)
        if not r:
            return {"ok": False}
        r.Select()
        return {"ok": True, "found": cnt}
    except comtypes.COMError:
        return {"ok": False}


def _campo_con_cursor(info: dict) -> tuple[dict | None, int]:
    """(element record of the field with the keyboard cursor in this window, number of fields it has)."""
    def ax():
        foc = _focused_ax(info["pid"])
        if foc is not None:
            el = foc[0]
            try:
                el = el.BuildUpdatedCache(_cr("element"))
                kind = "password" if el.CachedIsPassword else CT.get(int(el.CachedControlType), "edit")
            except (comtypes.COMError, ValueError):
                kind = "edit"
            return _register(el, kind, foc[1] or "campo con el cursor", info), 1
        auto, U = _U()
        try:
            arr = auto.ElementFromHandle(info["xid"]).FindAll(U.TreeScope_Descendants, auto.CreateAndCondition(
                auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, CT_EDIT),
                auto.CreatePropertyCondition(U.UIA_IsOffscreenPropertyId, False)))
            return None, arr.Length if arr else 0
        except comtypes.COMError:
            return None, 0

    n, fields = uia(ax)
    if n is None:
        return None, fields
    with _lock:
        return _elements.get(n), fields


def _caja_de_terminal(info: dict) -> dict | None:
    """A terminal's own text box with the cursor (renaming a tab, its search), not its console: written like any
    field. 23/12: «ponle Medicina Laboral a la pestaña» was refused as typing into a terminal, and teclas spelled it
    lowercase."""
    def ax():
        auto, _U2 = _U()
        try:
            el = auto.GetFocusedElement()
            if not el or el.CurrentProcessId != info["pid"] or el.CurrentControlType != CT_EDIT \
                    or "term" in (el.CurrentClassName or "").lower() or el.CurrentIsPassword:
                return None
            el = el.BuildUpdatedCache(_cr("element"))
            return _register(el, "edit", _clean(el.CachedName)[:60] or "campo", info)
        except comtypes.COMError:
            return None

    n = uia(ax)
    with _lock:
        return _elements.get(n) if n else None


def escribir(a: dict) -> dict:
    """Type text: into a field by id, or where the cursor is. reemplazar= si (everything) | no (at the end) | inicio |
    cursor | a phrase of the field (only that phrase changes; with texto="" it is selected); by default a single-line
    field is replaced and a document with text is written into where the cursor is, never erased. enter=si presses
    Intro, enter=shift a new line without sending. What the field holds is read back before Intro."""
    text = str(a.get("texto", ""))
    mode, phrase = tk.parse_mode(a.get("reemplazar"))
    enter = tk.enter_kind(a.get("enter"))
    if a.get("id") in (None, "") and str(a.get("nombre") or "").strip():  # the field by its name, in one call
        n, bad = _por_nombre(a, str(a["nombre"]).strip(), traer=True)
        if bad is not None:
            return bad
        a = {**a, "id": str(n)}
    if a.get("id") in (None, ""):
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
        if info["terminal"]:
            caja = _caja_de_terminal(info)
            if caja is None:
                return R("Eso es una terminal: no escribí. Una orden que el usuario pidió teclear va con "
                         "terminal_escribir; a quien te programa se le pide con canal (tipo=capacidad, en tu voz).",
                         False)
            set_target(info["xid"])
            return _escribir_campo(0, caja, text, mode, phrase, enter)
        if not st.activate_verified(info["xid"]):
            return R(st.front_failure(info["desc"], "no escribí nada"), False)
        set_target(info["xid"])
        rec, nfields = (None, 0) if info["browser"] else _campo_con_cursor(info)
        if rec is None and nfields:
            return R(f"Ningún campo de {info['desc']} tiene el cursor ({nfields} campos): elige uno con elementos y "
                     "dame su id; no escribí nada.", False)
        if rec is None:
            return _escribir_ciego(info, text, mode, enter)
        return _escribir_campo(0, rec, text, mode, phrase, enter)
    n, rec, err = _element(a)
    if rec is None:
        return R(err, False)
    if rec.get("ocr"):  # no fields published: click where that text is, then type at the cursor
        r = _ocr_click(n, rec)
        if not r["ok"]:
            return r
        time.sleep(0.15)
        ok = (mode != "all" or st.key_combo("ctrl+a")) and _type_text(text)
        if ok and enter:
            ok = st.key_combo(enter)
        return R(f"Escribí tras hacer clic en «{rec['name']}»; compruébalo con leer." if ok else "No pude escribir.", ok)
    if rec["terminal"] and rec["role"] not in ("edit", "password"):  # its own text box (a tab's name) is a field
        return R("Eso es una terminal: no escribí. Una orden que el usuario pidió teclear va con terminal_escribir.",
                 False)
    return _escribir_campo(n, rec, text, mode, phrase, enter)


def _escribir_campo(n: int, rec: dict, text: str, mode: str, phrase: str, enter: str) -> dict:
    """Write into one field and read it back: its value without keys when it takes one, else keys (or paste)."""
    label, shown = f"«{rec['name']}»", f"«{text[:60]}»"
    pr = uia(_probe, rec)
    if pr.get("stale"):
        return R(f"El elemento [{n}] ya no existe. Vuelve a llamar a elementos." if n else
                 "El campo ya no existe; no escribí nada.", False)
    secret = pr["password"]
    if secret:
        shown = "(oculto)"
    mode, note = tk.effective_mode(mode, pr)
    if mode == "phrase" and pr["before"] is not None and tk._find(pr["before"], phrase)[0] < 0:
        return R(f"No encontré «{phrase[:40]}» en {label}; no cambié nada.", False)

    def focus() -> str:
        if not st.activate_verified(rec["xid"]):
            return st.front_failure("su ventana", "no escribí nada")
        f = uia(_focus_ax, rec)
        if f.get("stale"):
            return "El campo ya no existe; no escribí nada."
        if not f.get("focused") and f.get("pt"):
            info = _alive(rec["xid"])
            if info and _inside(f["pt"], info["geom"]):
                _click(*f["pt"])
                time.sleep(0.1)
                f = uia(_focus_ax, rec)
        if not f.get("focused"):
            return f"No pude poner el cursor en {label}; no escribí nada."
        return ""

    def sees():
        got, v = (None, -1), None
        for _ in range(6):
            time.sleep(0.05)
            got = uia(_leer_campo, rec)
            v = tk.verify(pr, got, text, mode, phrase, secret)
            if v is not False:
                break
        if v is False and got[0] is not None and got[0] == (pr.get("before") or "") and text:
            for _ in range(6):  # unchanged, not wrong: an editor that draws its own text publishes it a moment later
                time.sleep(0.12)
                got = uia(_leer_campo, rec)
                v = tk.verify(pr, got, text, mode, phrase, secret)
                if v is not False:
                    break
        return got, v

    before_w = _ventanas_ahora() if enter else None
    done, got, v = False, (None, -1), None
    want = None
    if pr["value"] and not secret and not pr["doc"] and not rec["browser"] and pr["before"] is not None \
            and (text or mode in ("all", "phrase")) and not (mode == "phrase" and not text):
        want = _componer(pr["before"], text, mode, phrase, pr["caret"])
    if want is not None and uia(_poner_texto, rec, want):
        got, v = sees()
        done = v is not False
    if not done:
        e = focus()
        if e:
            return R(e, False)
        if mode == "phrase":
            r = uia(_seleccionar, rec, phrase)
            if not r.get("ok"):
                return R(f"No pude seleccionar «{phrase[:40]}» en {label}; no escribí nada.", False)
            if not text:
                return R(f"Seleccioné «{phrase[:40]}» en {label} ({r.get('found', 1)} vez/veces en el texto; la "
                         "primera). Ahora Supr la borra o escribir la sustituye.")
        elif mode in ("all", "end", "start"):
            st.key_combo({"all": "ctrl+a", "end": "ctrl+End", "start": "ctrl+Home"}[mode])
        ok = _type_text(text, rec["terminal"]) if text else (mode not in ("all", "phrase") or st.key_combo("BackSpace"))
        if not ok:
            return R("No pude escribir.", False)
        got, v = sees()
    gtxt, gn = got
    if enter:
        if v is False:  # Intro on a text that is not the one written would send the wrong thing
            return R(f"Escribí, pero {label} dice «{(gtxt or '')[:120]}», no lo esperado; no pulsé Intro.", False)
        e = focus() if done else ""  # written without the keyboard: the field must have the cursor for Intro
        if e or not st.key_combo(enter):
            return R(f"Escribí {shown} en {label}, pero no pude pulsar Intro" + (f": {e}" if e else "."), False)
        time.sleep(0.3)
        ch = tk.what_changed(before_w, _ventanas_ahora(), rec["xid"])
        return R(f"Escribí {shown} en {label} y pulsé {'Mayús+Intro' if 'shift' in enter else 'Intro'}"
                 + (f": {ch}." if ch else ".") + note)
    if v is False:
        return R(f"Escribí, pero {label} dice «{(gtxt or '')[:120]}», no lo esperado." if not secret else
                 f"Escribí, pero {label} no quedó con el largo esperado.", False)
    if v is None or secret:
        return R(f"Escribí {shown} en {label}" + ("" if secret else " (no pude comprobar lo que dice)") + "." + note)
    shown_now = f"ahora dice «{gtxt[:120]}»" if mode == "all" and gtxt is not None else f"quedó con {gn} caracteres"
    return R(f"Escribí {shown} en {label}" + (" (sin teclado)" if done else "") + f"; {shown_now}." + note)


def _escribir_ciego(info: dict, text: str, mode: str, enter: str) -> dict:
    """An app that publishes no field with the cursor (a page, a canvas, a game): type where the cursor is."""
    if mode in ("all", "end", "start"):
        st.key_combo({"all": "ctrl+a", "end": "ctrl+End", "start": "ctrl+Home"}[mode])
    if not _type_text(text, info["terminal"]):
        return R("No pude escribir.", False)
    if enter:
        time.sleep(0.05)
        if not st.key_combo(enter):
            return R(f"Escribí «{text[:60]}», pero no pude pulsar Intro.", False)
    return R(f"Escribí «{text[:60]}» en {info['desc']} donde estaba el cursor (la app no dice en qué campo)."
             + (" Pulsé Intro." if enter else ""))


# ------------------------------------------------------------------ keys
# xdotool's names (teclado_comun) that are signs on this keyboard: VkKeyScan finds them on any layout
_SIGNOS = {"slash": "/", "backslash": "\\", "equal": "=", "semicolon": ";", "iso_level3_shift": "altgr"}


def _keyname(orig: str) -> str | None:
    """teclado_comun.parse_keys: a sign or a raw key name this keyboard has, or None."""
    if len(orig) == 1:
        return orig if st.user32.VkKeyScanW(orig) != -1 else None
    return orig if orig.lower() in st.VK else None


def _combo(chord: str) -> str:
    """teclado_comun's chord ('ctrl+shift+Prior') -> what st.key_combo takes."""
    return "+".join(_SIGNOS.get(p.lower(), p) for p in chord.split("+"))


VIDEO_KEYS = {"f", "F11", "shift+F11"}


def teclas(a: dict) -> dict:
    """Key combos in the window being worked on, in natural names: 'ctrl+t', 'control t', 'flecha abajo', 'F11',
    'abajo 5 veces', 'ctrl+c ctrl+v'. Unknown names are refused; what changed is reported when it can be seen."""
    combo = (a.get("teclas") or "").strip()
    if not combo:
        return R("Faltan las teclas.", False)
    if tk._plain(combo).startswith(("soltar", "liberar")):  # a key stayed down, or a menu keeps the keys
        import agarre  # noqa: PLC0415
        ok, txt = agarre.soltar()
        return R(txt[:1].upper() + txt[1:] + "." if txt else "El teclado está libre: ninguna tecla atascada.", ok)
    seq, perr = tk.parse_keys(combo, _keyname)
    if perr:
        return R(perr, False)
    keys = [_combo(c) for c in seq]
    bad = next((c for c, k in zip(seq, keys) if st.parse_combo(k) is None), None)
    if bad:
        return R(f"No conozco la tecla «{bad}» en este teclado; no pulsé nada. Valen: {tk.VALID}.", False)
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    if info["terminal"] and not (a.get("ventana") or a.get("xid")):
        return R(f"{info['desc']} es una terminal que no nombraste: no pulsé nada. Dime su nombre (ventana=...).",
                 False)
    if info["browser"] and len(seq) == 1 and seq[0] in VIDEO_KEYS:
        return R("Para pantalla completa no uso teclas: pantalla_completa_video (el vídeo) o ventana "
                 "pantalla_completa (la ventana). No pulsé nada.", False)
    if not st.activate_verified(info["xid"]):
        return R(st.front_failure(info["desc"], "no pulsé nada"), False)
    set_target(info["xid"])
    before = _ventanas_ahora()
    ok = st.key_combo(*keys)
    if not ok:
        return R(f"No pude pulsar {combo}.", False)
    ch = ""
    for _ in range(6):  # as soon as something changes; 0.3 s when nothing visible does
        time.sleep(0.05)
        ch = tk.what_changed(before, _ventanas_ahora(), info["xid"])
        if ch:
            break
    if not ch:
        import agarre  # noqa: PLC0415
        if cogido := agarre.asegurar(info["pid"]):  # a menu of another app had the keys: closed, pressed again
            st.key_combo(*keys)
            time.sleep(0.15)
            ch = f"{cogido}; " + (tk.what_changed(before, _ventanas_ahora(), info["xid"]) or "las repetí con el teclado ya libre")
    return R(f"Pulsé {' '.join(seq)} en {info['desc']}: {ch}." if ch else
             f"Pulsé {' '.join(seq)} en {info['desc']}; no comprobé el efecto dentro de la ventana "
             "(ninguna ventana se abrió o cerró).")


def _ax_scroll(xid: int, down: bool, n: int) -> bool | None:
    """UIA thread: scroll the window's main scrollable area through its Scroll pattern (no mouse). None = it has
    none; else whether the position changed."""
    auto, U = _U()
    try:
        root = auto.ElementFromHandle(xid)
        el = root.FindFirst(U.TreeScope_Subtree, auto.CreatePropertyCondition(
            U.UIA_ScrollVerticallyScrollablePropertyId, True))
    except comtypes.COMError:
        return None
    if not el:
        return None
    p = _pattern(el, "Scroll")
    if p is None:
        return None
    try:
        before = p.CurrentVerticalScrollPercent
        for _ in range(n):
            p.Scroll(2, 4 if down else 1)  # NoAmount horizontally; SmallIncrement / SmallDecrement
        time.sleep(0.05)
        return p.CurrentVerticalScrollPercent != before
    except comtypes.COMError:
        return None


def desplazar(a: dict) -> dict:
    down = not str(a.get("direccion", "abajo")).lower().startswith(("arr", "up"))
    if a.get("id") not in (None, ""):
        n, rec, err = _element(a)
        if rec is None:
            return R(err, False)

        def ax():
            el = _valid(rec)
            if el is None:
                return None
            p = _pattern(el, "ScrollItem")
            if p is None:
                return False
            try:
                p.ScrollIntoView()
                return True
            except comtypes.COMError:
                return False

        r = uia(ax)
        if r is None:
            return R(f"El elemento [{n}] ya no existe. Vuelve a llamar a elementos.", False)
        if r:
            return R(f"Llevé «{rec['name']}» a la vista.")
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    try:
        n = max(1, min(int(a.get("cantidad") or 5), 30))
    except ValueError:
        n = 5
    r = uia(_ax_scroll, info["xid"], down, n * 3)
    if r:
        return R(f"Desplacé {'abajo' if down else 'arriba'} ({n}) en {info['desc']}.")
    if r is False:
        return R(f"No se movió: {info['desc']} ya está al {'final' if down else 'principio'}.", False)
    cx, cy, cw, ch = info["client"]
    mx, my, mw, mh = _monitor_rect(info)
    x = max(mx + 5, min(cx + cw // 2, mx + mw - 5))
    y = max(my + 5, min(cy + ch // 2, my + mh - 5))
    # the wheel scrolls the window under the pointer: bring it forward only when the wheel would not reach it
    if not st.wheel_reaches(info["xid"], x, y) and not st.activate_verified(info["xid"]):
        return R(st.front_failure(info["desc"], "no desplacé"), False)
    ok = st.wheel(x, y, n, down)
    return R(f"Desplacé {'abajo' if down else 'arriba'} ({n}) en {info['desc']}." if ok else "No pude desplazar.", ok)


# ------------------------------------------------------------------ reading
def _clean_terminal(txt: str) -> str:
    lines, out, blank = txt.replace("\ufffc", "").splitlines(), [], 0
    for ln in lines:
        ln = ln.rstrip()
        blank = blank + 1 if not ln else 0
        if blank <= 1:
            out.append(ln)
    return "\n".join(out).strip()


def _terminal_text(el) -> str:
    """UIA thread: a terminal's text: what is on screen (its visible ranges), else the end of its buffer."""
    p = _pattern(el, "Text")
    if p is None:
        return ""
    try:
        ranges = p.GetVisibleRanges()
        parts = [ranges.GetElement(k).GetText(-1) for k in range(ranges.Length if ranges else 0)]
        txt = "\n".join(x for x in parts if x)
        if txt.strip():
            return _clean_terminal(txt)
        return _clean_terminal((p.DocumentRange.GetText(-1) or "")[-30000:])
    except comtypes.COMError:
        return ""


def _flatten_page(doc, info: dict, limit: int, deadline: float, ids: bool) -> tuple[str, bool]:
    """UIA thread: a web page (cached Document subtree) as structured text: headings, paragraphs, list items,
    [enlace N] / [botón N] / [campo N] with ids when ids=True."""
    lines: list[str] = []
    cur: list[str] = []
    size = [0]
    cut = [False]

    def flush():
        s = re.sub(r"\s+", " ", " ".join(x for x in cur if x)).strip()
        s = re.sub(r"^(•\s*)+", "• ", s).strip()
        cur.clear()
        if s and s != "•" and (not lines or lines[-1] != s):
            lines.append(s)
            size[0] += len(s) + 1

    def tag(kind_es, node, kind, name):
        if not ids:
            return name
        return f"[{kind_es} {_register(node, kind, name, info)}] {name}"

    def plain(node, depth=0) -> str:
        n = _clean(node.CachedName)
        if n or depth > 3:
            return n
        return " ".join(plain(k, depth + 1) for k in _kids(node)[:20]).strip()

    def visit(node, depth):
        if size[0] > limit or depth > 120 or time.monotonic() > deadline:
            cut[0] = True
            return
        kind = _kind(node, info)
        ct = CT.get(int(_cv(node, "ControlType", 0) or 0), "")
        name = _clean(node.CachedName)
        if kind == "heading":
            flush()
            lvl = _heading_level(node)
            txt = name or plain(node)
            if txt:
                lines.append(f"[h{lvl or ''}] {txt}")
                size[0] += len(txt) + 6
            return
        if kind == "link":
            nm = name or plain(node)
            if nm:
                cur.append(tag("enlace", node, kind, nm[:100]))
            return
        if kind in ("button", "toggle"):
            nm = name or plain(node)
            if nm:
                cur.append(tag("botón", node, kind, nm[:80]))
            return
        if kind in ("edit", "password", "combo", "spinner", "checkbox", "radio"):
            v = _value_of(node, kind)
            ks = "casilla" if kind in ("checkbox", "radio") else "campo"
            cur.append(tag(ks, node, kind, (name or "sin nombre")[:80]) + (f" = «{v}»" if v else ""))
            return
        if kind == "image":
            if name:
                cur.append(f"[imagen: {name[:80]}]")
            return
        kids = _kids(node)
        aria = str(_cv(node, "AriaRole", "") or "").lower()
        block = ct in BLOCK_CT or aria in BLOCK_ARIA
        if block:
            flush()
            if ct == "listitem" or aria == "listitem":
                cur.append("•")
        if kids:
            for k in kids:
                visit(k, depth + 1)
        elif name and ct not in ("pane", "window", "separator", "scrollbar"):
            cur.append(name)  # a text leaf, or an item whose text is its own name (a list item without children)
        if block:
            flush()

    visit(doc, 0)
    flush()
    return "\n".join(lines), cut[0]


def _leer_ax(info: dict | None, rec: dict | None) -> dict:
    """UIA thread: the text of an element, or of a window (a browser's page, a terminal's screen...)."""
    deadline = time.monotonic() + WALK_DEADLINE
    if rec is not None:
        el = _valid(rec)
        if el is None:
            return {"error": "stale"}
        if rec["role"] == "terminal":
            return {"text": _terminal_text(el)[-6000:], "tail": True}
        t = _text_of(el, 6000)
        if t:
            return {"text": t}
        try:
            node = el.BuildUpdatedCache(_cr("subtree"))
        except comtypes.COMError:
            return {"text": _clean(el.CurrentName)}
        nodes = [node]
        info = {**rec, "geom": rec["geom"]}
    else:
        if info["browser"] or info.get("chromium"):  # a browser, or an Electron app (VS Code...): its page
            docs = _find_docs(info["xid"], poke=True)
            if docs:
                try:
                    text, _cut = _flatten_page(docs[0].BuildUpdatedCache(_cr("subtree")), info, 6000, deadline, False)
                    if text.strip() or info["browser"]:
                        return {"text": text}
                except comtypes.COMError:
                    pass
        try:
            nodes = [_root_cached(info["xid"])]
        except comtypes.COMError:
            return {"error": "noframe"}
    chunks, stack, seen, size, tail = [], list(nodes), 0, 0, False
    while stack and seen < 5000 and size < 6000 and time.monotonic() < deadline:
        node = stack.pop()
        seen += 1
        kind = _kind(node, info)
        if _cv(node, "IsOffscreen", False) and node not in nodes and kind not in ("window", "pane"):
            continue
        if kind == "terminal":
            try:
                t = _terminal_text(node)
            except comtypes.COMError:
                t = ""
            if t:
                chunks.append(t[-6000:])
                size += min(len(t), 6000)
                tail = True
            continue
        if kind in ("document",):
            t = _clean_terminal(_text_of(node, 6000) or "")
            if _URL_ONLY.match(t.strip()):  # a web view's Value is its address (vscode-file://…), not its text
                t = ""
            if t:
                chunks.append(t)
                size += len(t)
                continue
        if kind in TEXT_KINDS:
            t = _value_of(node, kind) if kind == "edit" else _clean(node.CachedName)
            if t and (not chunks or chunks[-1] != t):
                chunks.append(t)
                size += len(t)
            if kind in ("link", "heading", "text"):
                continue
        stack.extend(reversed(_kids(node)))
    return {"text": "\n".join(chunks), "tail": tail}


def _meaningful(text: str, title: str) -> str:
    """Drop the window title and the window's caption buttons. What remains is the window's own text."""
    title_n = st.norm(title)
    lines = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        n = st.norm(s)
        if n in _CHROME_NAMES or (title_n and n == title_n):
            continue
        lines.append(s)
    return "\n".join(lines)


def _editor_file(info: dict) -> str:
    """An editor built on Electron (VS Code and the like) never shows its editor's text to UI Automation (only to a
    screen reader): the file its title names, inside the project it has open, is on disk. That file, or the
    project's top level; '' when the title says neither (never a guess)."""
    try:
        return st.editor_window_text(info.get("title") or "", st.editor_workspaces(info.get("pid") or 0))
    except OSError:
        return ""


def leer(a: dict) -> dict:
    """The text of an element (by id) or of the window: a document or page from the top, a terminal's end."""
    info = None
    if a.get("id") not in (None, ""):
        n, rec, err = _element(a)
        if rec is None:
            return R(err, False)
        if rec.get("ocr"):
            return R(f"«{rec['name']}»")
        r = uia(_leer_ax, None, rec, timeout=15)
        where = f"«{rec['name']}»"
    else:
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
        info["chromium"] = not info["browser"] and st.is_chromium_window(info["xid"])
        r = uia(_leer_ax, info, None, timeout=15)
        where = info["desc"]
        if info["chromium"] and not _meaningful(r.get("text") or "", info["title"]):
            # Chromium builds its tree when someone first asks for it: right after opening it is still empty
            time.sleep(0.5)
            r = uia(_leer_ax, info, None, timeout=15) or r
    if r.get("error") == "stale":
        return R("Ese elemento ya no existe. Vuelve a llamar a elementos.", False)
    text = r.get("text") or ""
    if not r.get("tail") and info is not None:  # a terminal's screen is kept as it is
        text = _meaningful(text, info["title"])
    if info is not None and info.get("chromium"):
        alt = _editor_file(info)
        if alt.startswith("(archivo que muestra"):
            return R(alt[:6000] + ("\n\n(la ventana)\n" + text[:2000] if text else ""))
        if alt and (not text or "no lo leo" in alt):
            return R((text[:4000] + "\n\n" if text else "") + alt)
    if info is not None and info["browser"] and len(text.strip()) < 40 and not r.get("tail"):
        area = uia(lambda: (lambda d: _rect_of(d[0]) if d else None)(_find_docs(info["xid"])))
        rows = [x for x in _ocr_rows(info)[0] if area and _inside((x["x"] + x["w"] // 2, x["y"] + x["h"] // 2), area)]
        if len(rows) > 2:  # a page that is one picture (a remote desktop, a canvas): what it shows, read here
            import vista  # noqa: PLC0415
            return R(f"{where}: la página es una imagen; leído de ella, aquí (para pulsar: elementos)\n"
                     + vista.lineas(rows)[:6000])
    if not text and info is not None and not r.get("tail"):
        rows, _why = _ocr_rows(info)  # it publishes no text of its own: its picture, read here
        if rows:
            import vista  # noqa: PLC0415
            return R(f"{where} (leído de su imagen, aquí; para pulsar: elementos)\n" + vista.lineas(rows)[:6000])
    if r.get("error"):
        return R(f"{where} no expone su texto por accesibilidad.", False)
    if not text:
        return R(f"No encontré texto legible en {where}.", False)
    if r.get("tail"):
        return R(f"(final de {where})\n" + text[-6000:])
    return R(text[:6000] + ("\n(sigue…)" if len(text) > 6000 else ""))


def texto_terminal(xid: int) -> str:
    """What a terminal window shows (its screen through UI Automation), read only: nothing typed, no focus.
    For terminal_ia.ver (his own agent terminals). "" when it is gone or shows no text."""
    w = st.by_xid(int(xid))
    if w is None or not st.is_terminal(w):
        return ""
    info = {**_info(w), "chromium": False}
    r = uia(_leer_ax, info, None, timeout=8) or {}
    return str(r.get("text") or "")


def leer_pagina(a: dict) -> dict:
    """The page shown in a browser window, structured: headings, text, [enlace N]/[botón N]/[campo N] ids."""
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    try:
        limit = max(500, min(int(a.get("max") or 4000), 12000))
        start = max(0, int(a.get("desde") or 0))
    except ValueError:
        limit, start = 4000, 0

    def ax():
        deadline = time.monotonic() + WALK_DEADLINE + 1.0
        docs = _find_docs(info["xid"], poke=True)
        if not docs:
            return None
        try:
            doc = docs[0].BuildUpdatedCache(_cr("subtree"))
        except comtypes.COMError:
            return None
        text, cut = _flatten_page(doc, info, start + limit, deadline, True)
        return {"title": _clean(doc.CachedName), "text": text, "cut": cut}

    r = uia(ax, timeout=15)
    if r is None:
        return R(f"{info['desc']} no expone la página por accesibilidad (o no es un navegador). Prueba leer, o "
                 "ver_pantalla como último recurso.", False)
    set_target(info["xid"])
    body = r["text"][start:start + limit]
    more = len(r["text"]) > start + limit or r["cut"]
    return R(f"Página «{r['title'] or st.strip_browser(info['title'])}» ({info['desc']}):\n{body}"
             + (f"\n(sigue: leer_pagina desde={start + limit})" if more else ""))


def _mark(rect, label: str, small: bool) -> bool:
    """Draw the pointing mark on the overlay (id "senal" replaces the previous one)."""
    x, y, w, h = [int(v) for v in rect]
    pad = 8 if small else 4
    cmd = {"forma": "circulo" if small else "rect", "x": x - pad, "y": y - pad, "w": w + 2 * pad, "h": h + 2 * pad,
           "texto": label[:40], "id": "senal", "segundos": 7}
    try:
        st.on_main(lambda: _overlay().draw([cmd]))
        return True
    except Exception:  # noqa: BLE001  (overlay missing: the Drop still flies to the point)
        return False


def _pointed(text: str, rect, label: str, small: bool) -> dict:
    x, y, w, h = rect
    drawn = _mark(rect, label, small)
    return R(text + (" Lo marqué en pantalla." if drawn else " (no pude dibujar la marca)."),
             point=(x + w // 2, y + h // 2), rect=tuple(rect), label=label)


def senalar(a: dict) -> dict:
    """Point at something and mark it on screen: an element id, a window (xid, «título», name), a taskbar icon or
    an app. A window that is open and named for sure is marked itself (on its monitor), not its taskbar icon,
    unless the icon / the bar is what was asked for."""
    def at_window(info: dict) -> dict:
        return _pointed(f"Es la ventana {info['desc']}.", info["geom"], st.strip_browser(info["title"])[:40], False)

    if a.get("id") not in (None, ""):
        if str(a["id"]).strip().lower().startswith("0x"):
            a = {**a, "que": str(a["id"]).strip()}
        else:
            n, rec, err = _element(a)
            if rec is None:
                return R(err, False)
            e = _el_rect(rec)
            if not e or e[2] <= 0:
                return R(f"El elemento [{n}] ya no está en pantalla.", False)
            return _pointed(f"Señalé «{rec['name']}».", e, rec["name"], e[2] * e[3] < 200 * 200)
    what = str(a.get("que") or "").strip()
    bar = comun.yes(a.get("icono"))  # its taskbar icon only when that is what he asked for (by meaning: the model)
    suya, _e = _resolve({"ventana": a["ventana"]}) if a.get("ventana") else (None, "")
    if not what:
        if _shown(suya) and not bar:  # senalar(ventana=0x…): that window (23/12: it failed, then marked Chrome's icon)
            return at_window(suya)
        if suya is None:
            return R("Dime qué señalar (que=...) o un id.", False)
        what = st.strip_browser(suya["title"])
    info, sure = _window_named(what)
    dentro = None
    if a.get("ventana") and not (sure and _shown(info)):  # something inside that window, by name: a button, a row...
        n, dentro = _por_nombre(a, what)
        if dentro is None:
            return senalar({"id": str(n)})
        if _shown(suya) and not bar:  # not inside it: the window he named is what there is to show, never a guess
            return _pointed(f"No encontré «{what}» dentro; esta es la ventana {suya['desc']}.", suya["geom"],
                            st.strip_browser(suya["title"])[:40], False)
    if _shown(info) and sure and not bar:
        return at_window(info)
    if info is None and re.search(r"\b0x[0-9a-fA-F]+\b", what):
        return R(f"No hay ninguna ventana {re.search(r'0x[0-9a-fA-F]+', what).group(0)}; {_ids_hint()}", False)
    it, _, sim = _taskbar_item(what)
    if dentro is None and not bar and not (it is not None and sim is None) and not _shown(info):
        n, dentro = _por_nombre({}, what)  # a button, a field... of the window he is working in («el de enviar»)
        if dentro is None:
            return senalar({"id": str(n)})
    if it is not None:
        heard = f" (entendí «{what}»)" if sim is not None else ""
        return _pointed(f"«{it['name']}» está en la barra de tareas{heard}.", (it["x"], it["y"], it["w"], it["h"]),
                        it["name"], True)
    if _shown(info):
        return at_window(info)
    app = st.find_app(what)
    if app is not None:
        it, _, _sim = _taskbar_item(app.get_name() or "")
        if it is not None:
            return _pointed(f"«{it['name']}» está en la barra de tareas.", (it["x"], it["y"], it["w"], it["h"]),
                            it["name"], True)
        w = st.app_running(app)
        if w is not None:
            wi = _info(w)
            return _pointed(f"{app.get_name()} está abierta: {wi['desc']}.", wi["geom"], app.get_name(), False)
        return R(f"{app.get_name()} está instalada pero no está en la barra ni abierta. Puedo abrirla.")
    return dentro if dentro and "elige por id" in dentro["text"] else R(f"No encontré «{what}» en pantalla.", False)


# ------------------------------------------------------------------ waiting
def esperar(a: dict) -> dict:
    """Wait (polling every 150 ms) until a window, an element or a text shows up."""
    que = st.norm(a.get("que") or "ventana")
    val = st.norm(a.get("valor") or "")
    if not val:
        return R("Falta valor (qué esperar).", False)
    try:
        timeout = max(0.5, min(float(a.get("timeout") or 10), 30))
    except ValueError:
        timeout = 10.0
    t0 = time.monotonic()
    info = None
    if not que.startswith("vent"):
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
        _with_scale(info)

    def win_check():
        for w in st.windows():
            if val in st.norm(f"{st.window_app(w)} {w.get_name()}"):
                return _info(w)
        return None

    def el_check():
        try:
            root = _root_cached(info["xid"])
        except comtypes.COMError:
            return None
        items = _walk_items(root, info, val, 1, time.monotonic() + 0.8, False, [])
        if items:
            node, kind, name, _extra, capb = items[0]
            return f"[{_register(node, kind, name, info, {'caption': capb})}] {ROLE_ES.get(kind, kind)} «{name}»"
        return None

    mute = [False]  # the app publishes no text of its own: its picture is read instead (~0.1 s a look)

    def text_check():
        t = _leer_ax(info, None).get("text") or ""
        mute[0] = not _meaningful(t, info["title"])
        return val in st.norm(t)

    def seen_check():
        return mute[0] and any(val in st.norm(r["text"]) for r in _ocr_rows(info)[0])

    while True:
        if que.startswith("vent"):
            got = win_check()
            if got:
                set_target(got["xid"])
                return R(f"Apareció {got['desc']} ({time.monotonic() - t0:.1f} s).")
        elif que.startswith("elem"):
            got = uia(el_check)
            if not got and (mute[0] or uia(lambda: text_check() or mute[0])) and mute[0]:
                got = next(iter(_ocr_list(info, val, 1)), None)
            if got:
                return R(f"Apareció {got} ({time.monotonic() - t0:.1f} s).")
        else:
            title = (_alive(info["xid"]) or {}).get("title", "")
            if val in st.norm(title) or uia(text_check) or seen_check():
                return R(f"Apareció «{a.get('valor')}» en {info['desc']} ({time.monotonic() - t0:.1f} s).")
        if time.monotonic() - t0 > timeout:
            return R(f"Esperé {timeout:.0f} s y «{a.get('valor')}» no apareció.", False)
        time.sleep(0.15)


# ------------------------------------------------------------------ media (media keys + Core Audio), video fullscreen
SOUNDING = 0.001  # an audio session's peak above this = it is making sound now


def _audio_owner(pid: int, parents: dict) -> tuple[str, object | None]:
    """(app name, its window or None) for an audio session's process: browsers play from a child process, so
    walk up to the first ancestor that has a window."""
    wins = st.windows()
    by_pid: dict = {}
    for w in wins:
        by_pid.setdefault(w.get_pid(), w)
    cur, hops = pid, 0
    while cur and hops < 6:
        if cur in by_pid:
            w = by_pid[cur]
            return st.window_app(w) or st.proc_name(cur), w
        cur = parents.get(cur, 0)
        hops += 1
    return st.file_description(st.proc_path(pid)) or st.proc_name(pid) or f"pid {pid}", None


def _players() -> list[dict]:
    """The apps with an audio session: {pid, name, window, title, sounding, state}."""
    sess = st.audio_sessions()
    if not sess:
        return []
    parents = {p["pid"]: p["ppid"] for p in st.process_table()}
    out, seen = [], {}
    for s in sess:
        if s["pid"] not in parents:
            continue  # a session left behind by a process that has ended
        name, w = _audio_owner(s["pid"], parents)
        key = w.get_xid() if w is not None else name
        rec = seen.get(key)
        if rec is None:
            rec = {"pid": s["pid"], "name": name, "window": w, "title": w.get_name() if w is not None else "",
                   "sounding": False, "state": s["state"]}
            seen[key] = rec
            out.append(rec)
        rec["sounding"] = rec["sounding"] or s["peak"] > SOUNDING
        if s["state"] == "activa":
            rec["state"] = "activa"
    return out


def _pdesc(p: dict) -> str:
    what = f"«{st.strip_browser(p['title'])}»" if p["title"] else "(sin ventana)"
    status = "suena" if p["sounding"] else ("en pausa o en silencio" if p["state"] == "activa" else "parado")
    win = f", ventana xid {p['window'].get_xid():#x}" if p["window"] is not None else ""
    return f"{p['name']}: {what} ({status}{win})"


def reproduciendo(_a: dict) -> dict:
    ps = _players()
    if not ps:
        return R("No hay ningún reproductor con sesión de audio (nada suena ni está en pausa).")
    return R("Reproductores:\n" + "\n".join(f"{i}. {_pdesc(p)}" for i, p in enumerate(ps, 1)))


def _sounding(app_q: str = "") -> list[dict]:
    return [p for p in _players() if p["sounding"] and (not app_q or app_q in st.norm(f"{p['name']} {p['title']}"))]


def _wait_sound(want: bool, timeout: float, app_q: str = "") -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        time.sleep(0.15)
        if bool(_sounding(app_q)) == want:
            return True
    return False


def _site_key(tab_title: str, url: str) -> str:
    h = st._host(url) if url else ""
    if "youtube" in h or "youtube" in st.norm(tab_title):
        return "k"
    return "space"


def _match_title(a: str, b: str) -> bool:
    a, b = st.norm(a), st.norm(st.strip_browser(b))
    if not a or not b:
        return False
    return a == b or (len(a) >= 4 and a in b) or (len(b) >= 4 and b in a)


def _focus_page(xid: int) -> bool:
    """Keyboard focus on the web page (not the address bar), through UI Automation."""
    def ax():
        docs = _find_docs(xid)
        if not docs:
            return False
        return _give_focus(docs[0])

    try:
        return bool(uia(ax, timeout=3))
    except Exception:  # noqa: BLE001
        return False


def _media_keys_tab(q: str, acc: str) -> dict:
    """A tab named by the user: go to it, focus the page and press the site's play key; verify by its sound."""
    hit = st._find_tab(q)
    if hit is None or hit[2] is None:
        return R(f"No encontré ningún reproductor ni pestaña «{q}».", False)
    _s, _browser, w, tabs, active, i = hit
    title = tabs[i]["title"]
    bname = st.norm(st.window_app(st.Win(w["xid"])))
    sounding = _sounding(bname)
    if acc in ("pause", "stop") and not sounding:
        return R(f"En la pestaña «{title[:60]}» no suena nada.")
    if acc == "play" and sounding:
        return R(f"Ya suena algo en {sounding[0]['name']}: {_pdesc(sounding[0])}")
    if acc not in ("play", "pause", "stop", "toggle"):
        return R(f"Con la pestaña «{title[:60]}» solo puedo reproducir o pausar (tecla del sitio).", False)
    if not st._goto_tab(w, tabs, active, i):
        return R(f"No pude ponerme en la pestaña «{title[:60]}»; no pulsé nada.", False)
    focused = _focus_page(w["xid"])
    key = _site_key(title, tabs[i].get("url") or "")
    if not st.send_keys(w["xid"], key):
        return R("No pude pulsar la tecla del reproductor.", False)
    want = acc in ("play",) or (acc == "toggle" and not sounding)
    kname = "espacio" if key == "space" else key
    if _wait_sound(want, 2.0, bname):
        return R(f"Pulsé {kname} en la pestaña «{title[:60]}» y ya " + ("suena." if want else "no suena."))
    return R(f"Pulsé {kname} una vez en la pestaña «{title[:60]}», pero no veo que " + ("suene" if want else "pare")
             + ("" if focused else " (no pude comprobar que la página tuviera el foco)") + ". No lo repito a ciegas.",
             False)


STATUS_ES = {"Playing": "sonando", "Paused": "en pausa", "Stopped": "parado"}


def _sesion_media(acc: str, q: str, app_q: str, a: dict) -> dict | None:
    """next/prev/stop/seek, and what sonido could not place: the player's own media session (only that app, no keys,
    no focus). None = no session fits (the caller tries the keys)."""
    import sonido_win as sw
    ps = sw.players()
    if app_q:
        ps = [p for p in ps if app_q in st.norm(f"{p['identity']} {p['bus']}")]
    if q:
        ps = [p for p in ps if _match_title(q, p["title"]) or _match_title(q, p["identity"])]
    if not ps:
        return None
    if acc == "seek":
        return None
    want = {"play": "Paused"}.get(acc, "Playing")
    if len(ps) > 1:
        pref = [p for p in ps if p["status"] == want]
        if len(pref) != 1:
            rows = "\n".join(f"{i}. {p['identity']}: «{p['title']}» ({STATUS_ES.get(p['status'], p['status'])})"
                             for i, p in enumerate(ps, 1))
            return R(f"Hay {len(ps)} reproductores; no toqué ninguno. Dime cuál (que= o app=):\n{rows}", False)
        ps = pref
    p = ps[0]
    desc = f"{p['identity']}: «{p['title']}»" if p["title"] else p["identity"]
    method = {"play": "Play", "pause": "Pause", "toggle": "PlayPause", "stop": "Stop", "next": "Next",
              "prev": "Previous"}[acc]
    if not sw.player_call(p["bus"], method):
        return R(f"El reproductor no aceptó {method}: {desc}", False)
    time.sleep(0.4)
    after = next((x for x in sw.players() if x["bus"] == p["bus"]), p)
    now = f"{after['identity']}: «{after['title']}»" if after["title"] else after["identity"]
    return R(f"Hecho ({method}): {now} ({STATUS_ES.get(after['status'], after['status'])})")


def media(a: dict) -> dict:
    acc = st.norm(a.get("accion") or "estado")
    acc = {"reproducir": "play", "play": "play", "pausa": "pause", "pausar": "pause", "pause": "pause",
           "alternar": "toggle", "toggle": "toggle", "siguiente": "next", "next": "next", "anterior": "prev",
           "prev": "prev", "previous": "prev", "adelantar": "seek", "atrasar": "seek", "seek": "seek",
           "estado": "status", "status": "status", "parar": "stop", "stop": "stop", "mute": "mute", "silenciar": "mute",
           "silencio": "mute", "unmute": "unmute", "activar": "unmute", "volume": "volume", "volumen": "volume"}.get(acc.split(" ")[0], acc)
    import sonido  # every source of sound at once: apps (WASAPI sessions), tabs (extension), players (media sessions)
    if acc == "status":
        return sonido.texto(a)
    q = comun.alias("media", a).get("pestana") or a.get("titulo") or ""
    app_q = st.norm(a.get("app") or a.get("navegador") or "")
    if acc in ("pause", "play", "stop", "toggle", "mute", "unmute", "volume", "seek"):
        val = str(a.get("valor") or "").strip()
        if acc == "seek" and ":" not in val:
            m = re.search(r"-?\d+(?:[.,]\d+)?", val)
            val = float(m.group().replace(",", ".")) if m else 10.0
            val = f"{-abs(val) if st.norm(a.get('accion') or '').startswith('atras') else val:+g}"
        done = sonido.actuar("pause" if acc == "stop" else acc, q, app_q, val)
        if done is not None:
            return done
        if acc in ("mute", "unmute", "volume"):
            return R("No encuentro ese sonido: media estado dice qué suena.", False)
    if acc not in ("play", "pause", "toggle", "next", "prev", "stop", "seek"):
        return R("accion: estado, play, pause, toggle, next, prev, seek, stop, mute, unmute o volume.", False)
    done = _sesion_media(acc, q, app_q, a)
    if done is not None:
        return done
    if acc == "seek":
        return R("Ese reproductor no deja adelantar o atrasar desde fuera (solo las pestañas con la extensión). "
                 "Puedo poner delante su ventana.", False)
    if q:
        return _media_keys_tab(q, acc)
    before = _sounding(app_q)
    if acc == "pause" and not before:
        return R("Ya estaba en pausa: no suena nada." if not app_q else f"«{a.get('app')}» no está sonando.")
    if acc == "play" and _sounding():
        return R("Ya se estaba reproduciendo: " + "; ".join(_pdesc(p) for p in _sounding()))
    # The media keys go to the app Windows is showing in its media controls (the last one that played).
    key = {"play": "play_pause", "pause": "play_pause", "toggle": "play_pause", "next": "next", "prev": "prev",
           "stop": "stop"}[acc]
    if not st.media_key(key):
        return R("No pude pulsar la tecla multimedia.", False)
    if acc in ("pause", "stop") or (acc == "toggle" and before):
        ok = _wait_sound(False, 1.5)
        left = _sounding()
        return R("Hecho: ya no suena nada." if ok else "Pulsé la tecla de pausa una vez, pero sigue sonando: "
                 + "; ".join(_pdesc(p) for p in left), ok)
    if acc in ("play", "toggle"):
        ok = _wait_sound(True, 2.0)
        now = _sounding()
        return R(("Hecho: " + "; ".join(_pdesc(p) for p in now)) if ok else
                 "Pulsé reproducir una vez, pero no oigo nada todavía (quizá no había nada en pausa). No lo repito a "
                 "ciegas.", ok)
    time.sleep(1.0)
    now = _sounding()
    what = "siguiente" if acc == "next" else "anterior"
    return R(f"Pulsé la tecla de pista {what}. " + ("Ahora: " + "; ".join(_pdesc(p) for p in now) if now else
                                                    "No suena nada ahora mismo."))


def pantalla_completa_video(a: dict) -> dict:
    """The VIDEO in a web page to fullscreen (key f once, verified: the window covers its monitor), or out of it
    (salir=si: Escape once)."""
    salir = _yes(a.get("salir"))
    q = a.get("pestana") or a.get("titulo") or ""
    if q:
        hit = st._find_tab(q)
        if hit is None or hit[2] is None:
            return R(f"No encontré la pestaña «{q}».", False)
        _s, _b, w, tabs, active, i = hit
        if not st._goto_tab(w, tabs, active, i):
            return R(f"No pude ponerme en la pestaña «{tabs[i]['title'][:60]}»; no pulsé nada.", False)
        info = _alive(w["xid"])
    else:
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
    if info is None:
        return R("La ventana desapareció.", False)
    xid = info["xid"]
    set_target(xid)
    if salir:
        if not info["fs"]:
            return R(f"No estaba a pantalla completa: {info['desc']}")
        if not st.send_keys(xid, "Escape"):
            return R("No pude pulsar Escape.", False)
        got = _wait_state(xid, lambda i: not i["fs"], 1.2)
        if got and got["fs"] and xid in _window_fs:
            st.send_keys(xid, "F11")
            got = _wait_state(xid, lambda i: not i["fs"], 1.0)
        ok = bool(got and not got["fs"])
        if ok:
            _window_fs.discard(xid)
        return R("Salí de pantalla completa." if ok else "Pulsé Escape una vez pero sigue a pantalla completa.", ok)
    if info["fs"]:
        if xid not in _window_fs:
            return R(f"Ya está a pantalla completa ({info['desc']}); no pulsé nada para no quitarla. Si lo que está "
                     "así es la ventana y no el vídeo, usa primero salir=si.")
        st.send_keys(xid, "F11")  # we made the WINDOW fullscreen
        got = _wait_state(xid, lambda i: not i["fs"], 1.2)
        if not got or got["fs"]:
            return R("La ventana estaba a pantalla completa y no pude quitarla; no pulsé f.", False)
        _window_fs.discard(xid)
        time.sleep(0.2)
    if not st.activate_verified(xid):
        return R(st.front_failure(info["desc"], "no pulsé nada"), False)
    if info["browser"]:
        _focus_page(xid)
    key = str(a.get("tecla") or "f")
    if not st.send_keys(xid, key):
        return R(f"No pude pulsar {key}.", False)
    got = _wait_state(xid, lambda i: i["fs"], 1.5)
    if got and got["fs"]:
        return R(f"El vídeo está a pantalla completa ({got['desc']}).")
    return R(f"Pulsé {key} una vez pero no se puso a pantalla completa (quizá la página no tenía el foco o no hay "
             "vídeo). No lo repito a ciegas.", False)


# ------------------------------------------------------------------ volume, notifications
def volumen(a: dict) -> dict:
    acc = st.norm(a.get("accion") or "estado")
    cur, muted = st.volume_get()
    if cur is None:
        return R("No pude leer el volumen (no hay altavoces o salida de audio activa).", False)
    try:
        val = int(float(str(a.get("valor") or "").replace("%", "").replace(",", ".") or 0))
    except ValueError:
        val = 0
    if acc.startswith(("est", "como", "cuanto")):
        return R(f"Volumen {cur}%" + (" (silenciado)" if muted else "") + ".")
    if acc.startswith("silen"):
        ok = st.volume_set(mute=True)
    elif acc.startswith(("activ", "quitar", "desilen", "unmute")):
        ok = st.volume_set(mute=False)
    elif acc.startswith(("sub", "baj", "fij", "pon")):
        if acc.startswith("sub"):
            new = min(cur + (val or 10), 100)
        elif acc.startswith("baj"):
            new = max(0, cur - (val or 10))
        else:
            new = max(0, min(val, 100))
        ok = st.volume_set(percent=new, mute=False if muted and not acc.startswith("baj") else None)
    else:
        return R("accion: estado, subir, bajar, fijar, silenciar o activar.", False)
    now, muted2 = st.volume_get()
    return R(f"Volumen {now}%" + (" (silenciado)" if muted2 else "") + "." if ok else
             "Windows no aceptó el cambio de volumen.", ok)


def notificar(a: dict) -> dict:
    title = str(a.get("titulo") or "Artemis").strip()
    body = str(a.get("texto") or "").strip()
    urgent = st.norm(a.get("urgencia") or "") in ("alta", "critica", "critical")
    try:
        ok = st.notify(title, body, urgent)
    except Exception:  # noqa: BLE001
        ok = False
    return R(f"Notificación mostrada: «{title}»." if ok else "No pude mostrar la notificación.", ok)


# ------------------------------------------------------------------ vision (last resort)
def _grab(rect) -> tuple[bytes, tuple]:
    """One JPEG of a screen rectangle, at most 1280 px wide (GDI capture, encoded with Qt)."""
    x, y, w, h = [int(v) for v in rect]
    return _jpeg_bgra(st.grab_bgra((x, y, w, h)), w, h), (x, y, w, h)


def _jpeg_bgra(raw: bytes, w: int, h: int) -> bytes:
    """BGRA rows as one JPEG, at most 1280 px wide (encoded with Qt)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # noqa: PLC0415
    from PySide6.QtGui import QImage  # noqa: PLC0415

    img = QImage(raw, w, h, w * 4, QImage.Format.Format_RGB32).copy()
    if w > 1280:
        img = img.scaledToWidth(1280, Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(buf, "JPG", 70):
        raise RuntimeError("no pude codificar la captura")
    buf.close()
    return bytes(data.data())


def _own_picture(info: dict) -> tuple | None:
    """(Pic, x, y) of the window's own pixels (PrintWindow): what covers it (another app, my drop and bubbles) is
    not in it. A minimised window is put in front first. None = not possible (the caller grabs the screen with it
    in front)."""
    try:
        import vista  # noqa: PLC0415
        own = vista.ventana(info["xid"])
        if own is None and info.get("min") and st.activate_verified(info["xid"]):
            time.sleep(0.4)
            own = vista.ventana(info["xid"])
        return own
    except Exception:  # noqa: BLE001
        return None


def ver_pantalla(a: dict, task=None) -> dict:
    """Last resort: one downscaled screenshot to a vision model; boxes come back in screen pixels."""
    question = str(a.get("pregunta") or "¿Qué hay en pantalla y dónde están los controles?").strip()
    key = gemini_key()
    if not key:
        return R("No hay clave de Gemini para mirar la pantalla.", False)
    if a.get("ventana") or a.get("xid"):
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
        rect = info["geom"]
    else:
        info = None
        mons = st.monitors()
        rect = mons[0]["rect"] if mons else (0, 0, st.user32.GetSystemMetrics(0), st.user32.GetSystemMetrics(1))
    why = vision_budget(task)
    if why:
        return R(why + " Usa elementos/leer o díselo al usuario; no captures la pantalla por otra vía (comandos).", False)
    try:
        own = _own_picture(info) if info is not None else None
        if info is not None:
            info = _alive(info["xid"]) or info
        if own is not None:
            pic, ox, oy = own
            rect = (ox, oy, round(pic.w * pic.scale), round(pic.h * pic.scale))
            jpeg = _jpeg_bgra(pic.raw, pic.w, pic.h)
        else:
            if info is not None:  # its picture is not available: in front first, so the grab is of IT
                st.activate_verified(info["xid"])
                time.sleep(0.25)
                info = _alive(info["xid"]) or info
                rect = info["geom"]
            jpeg, rect = _grab(rect)
        rx, ry, rw, rh = rect
        _shot_add(info["xid"] if info else 0, info["geom"] if info else None, rect)
        out = ask_vision(jpeg, question, key, system="Windows")
    except Exception as exc:  # noqa: BLE001
        return R(f"No pude mirar la pantalla: {type(exc).__name__}: {str(exc)[:200]}", False)
    with _lock:
        rows = comun.vision_rows(out, (rx, ry, rw, rh), _boxes)
    where = info["desc"] if info else "la pantalla"
    return R(f"Vi {where}: {out.get('respuesta', '')}" + ("\n" + "\n".join(rows) if rows else "")
             + "\n(Coordenadas de pantalla: clic x,y o dibujar con caja=N.)")


# ------------------------------------------------------------------ drawing (overlay.py)
SHAPES = ("circulo", "rect", "resaltar", "flecha", "etiqueta", "paso", "nota", "linea")


def _overlay():
    from ui_qt import dibujo  # noqa: PLC0415  (the Qt drawing layer: transparent, click-through)

    return dibujo.get()


def dibujar(a: dict) -> dict:
    formas = a.get("formas")
    if isinstance(formas, str):
        try:
            formas = json.loads(formas)
        except ValueError:
            return R("formas debe ser una lista JSON.", False)
    if isinstance(formas, dict):
        formas = [formas]
    if not formas and a.get("forma"):
        formas = [{k: v for k, v in a.items() if k != "formas"}]
    if not isinstance(formas, list) or not formas:
        return R("Faltan formas.", False)
    cmds, notes = [], []
    for f in formas[:24]:
        if not isinstance(f, dict):
            continue
        c = {k: v for k, v in f.items() if k in ("forma", "x", "y", "w", "h", "desde", "hasta", "texto", "color",
                                                  "id", "fijo", "segundos", "n")}
        c["forma"] = st.norm(c.get("forma") or "rect").replace(" ", "_")
        if c["forma"] not in SHAPES:
            notes.append(f"forma desconocida «{c['forma']}»")
            continue
        rect = None
        if f.get("elemento") not in (None, ""):
            rect, err = _target_rect(f["elemento"])
            if rect is None:
                notes.append(err)
                continue
        elif f.get("caja") not in (None, ""):
            nums = re.findall(r"-?\d+(?:\.\d+)?", str(f["caja"]))
            b = None
            if len(nums) == 1:
                b = _boxes.get(int(float(nums[0])))
            elif len(nums) == 4:  # «x,y,w,h» given as a box: a rectangle of the screen
                b = tuple(int(float(v)) for v in nums)
            if b is None or b[2] <= 0 or b[3] <= 0:
                notes.append(f"no hay caja {f['caja']} (cajas de ver_pantalla: "
                             f"{', '.join(map(str, sorted(_boxes)[-12:])) or 'ninguna'}; o elemento=xid de la ventana)")
                continue
            rect = b[:4]
        elif f.get("ventana") or f.get("xid"):
            info, err = _resolve({"ventana": f.get("ventana"), "xid": f.get("xid")})
            if info is None:
                notes.append(err.split("\n")[0])
                continue
            if not _shown(info):
                notes.append(f"la ventana {info['desc']} está minimizada: enfócala antes")
                continue
            rect = info["geom"]
        if rect is not None:
            x, y, w, h = rect
            pad = 6 if c["forma"] in ("circulo", "rect", "resaltar") else 0
            c.update(x=x - pad, y=y - pad, w=w + 2 * pad, h=h + 2 * pad)
            if c["forma"] in ("flecha", "linea") and "hasta" not in c:
                c["hasta"] = [x + w // 2, y + h // 2]
                c.setdefault("desde", [x + w // 2 - 160, y + h // 2 - 120])
        for k in ("x", "y", "w", "h", "n"):
            if k in c:
                try:
                    c[k] = int(float(c[k]))
                except (TypeError, ValueError):
                    c.pop(k)
        if "fijo" in c:
            c["fijo"] = _yes(c["fijo"]) if not isinstance(c["fijo"], bool) else c["fijo"]
        if "segundos" in c:
            try:
                c["segundos"] = float(c["segundos"])
            except (TypeError, ValueError):
                c.pop("segundos")
        cmds.append(c)
    if not cmds:
        return R("No dibujé nada: " + "; ".join(notes), False)
    try:
        rid = st.on_main(lambda: _overlay().draw(cmds))
    except Exception as exc:  # noqa: BLE001  (no overlay on this system yet, or the interface did not answer)
        return R(f"Dibujo no disponible ({type(exc).__name__}).", False)
    first = cmds[0]
    pt = (first["x"] + first.get("w", 0) // 2, first["y"] + first.get("h", 0) // 2) if "x" in first else None
    rid = str(rid or "")
    msg = rid if " " in rid else f"Dibujé {len(cmds)} forma(s) (id {rid})."
    return R(msg + (f" Avisos: {'; '.join(notes)}" if notes else ""), point=pt)


def borrar_dibujos(a: dict) -> dict:
    try:
        st.on_main(lambda: _overlay().clear(a.get("id") or None))
    except Exception as exc:  # noqa: BLE001
        return R(f"Dibujo no disponible ({type(exc).__name__}).", False)
    return R("Borré " + (f"el dibujo {a['id']}." if a.get("id") else "los dibujos."))


# ------------------------------------------------------------------ apps, web, tabs (wrappers)
FAIL_RE = comun.FAIL_RE
_wrap = comun.wrap


def portapapeles(a: dict) -> dict:
    if a.get("texto"):
        ok = st.clipboard_set(str(a["texto"]))
        return R("Copiado al portapapeles." if ok else "No pude abrir el portapapeles (otra app lo tiene ocupado).",
                 ok)
    t = st.clipboard_get()
    if t is None and st.clipboard_formats():
        return R("El portapapeles tiene algo que no es texto (una imagen o archivos).")
    return R(f"Portapapeles: «{t[:2000]}»" if t else "El portapapeles está vacío.")


# ------------------------------------------------------------------ shell (PowerShell)
# Commands that run without asking: every piece of a pipeline must be a read-only cmdlet or program from these
# closed lists, with nothing that runs code (no $, ;, &, (), {}, [], @, %, backquote, redirection), and nothing
# in DENY (secrets, browser profiles, history, the environment, the registry, remote machines, writing flags).
SAFE_SOURCES = {
    "get-childitem", "gci", "ls", "dir", "get-location", "gl", "pwd", "get-content", "gc", "cat", "type",
    "select-string", "sls", "get-process", "gps", "ps", "get-date", "get-volume", "get-psdrive", "gdr", "get-disk",
    "get-partition", "get-physicaldisk", "get-netipaddress", "get-netadapter", "get-netipconfiguration",
    "get-service", "gsv", "get-uptime", "get-computerinfo", "get-ciminstance", "get-command", "gcm", "get-host",
    "get-culture", "get-timezone", "get-hotfix", "get-item", "gi", "test-path", "resolve-path", "rvpa",
    "split-path", "get-filehash", "measure-object", "measure", "whoami", "hostname", "ipconfig", "systeminfo",
    "tasklist", "netstat", "where.exe", "echo", "write-output", "write", "git", "get-winsystemlocale", "nproc",
    "get-psprovider", "get-module", "get-printer",
}
SAFE_FILTERS = {
    "select-object", "select", "sort-object", "sort", "measure-object", "measure", "format-table", "ft",
    "format-list", "fl", "format-wide", "fw", "out-string", "select-string", "sls", "where-object", "where",
    "group-object", "group", "convertto-json", "convertto-csv", "get-unique", "findstr",
}
SAFE = re.compile(r"^\s*(" + "|".join(re.escape(x) for x in sorted(SAFE_SOURCES | SAFE_FILTERS, key=len, reverse=True))
                  + r")(\.exe)?(\s|$)", re.I)
CIM_OK = re.compile(r"^win32_(operatingsystem|computersystem|processor|logicaldisk|videocontroller|battery|"
                    r"physicalmemory|bios|baseboard|diskdrive|networkadapter|sounddevice|desktopmonitor)$", re.I)
BANNED = re.compile(r"[;&<>$`(){}\[\]@%\r\n]|::|\|\|")
DENY = re.compile(
    # secrets and credentials
    r"\.env\b|\.ssh|id_rsa|id_ed25519|id_ecdsa|credential|secret|token|passw|\.netrc|\.pgpass|keyring|\.gnupg|"
    r"\.aws\b|\.kube\b|\.docker|\.git-credentials|\.pypirc|\.npmrc|wallet|\.kdbx|\\protect\\|\\vault\\|"
    # private data: shell histories (PSReadLine's ConsoleHost_history), browser profiles (cookies, logins...)
    r"histor|consolehost|cookie|login ?data|logins\.json|key[34]\.db|web ?data|places\.sqlite|user ?data|"
    r"mozilla|bravesoftware|google.chrome|microsoft.edge|vivaldi|opera software|librewolf|"
    # Artemis's own data, the environment, the registry, certificates, remote machines (UNC paths)
    r"appdata.(roaming|local).aura\b|\benv:|variable:|function:|hk(lm|cu|cr|u|cc):|registry::|cert:|wsman:|"
    r"\\\\|"
    # flags that write, run code, reach other machines or other credentials
    r"-(outfile|filepath|encodedcommand|enc|command|computername|cimsession|credential|session|asjob|query|"
    r"verb|argumentlist)\b|--output|--ext-diff|--exec\b|--pre\b|--textconv|"
    r"/release|/renew|/flushdns|/registerdns|/setclassid|(^|\s)/[spu](\s|$)", re.I)
SECRET = DENY  # old name


def _split_args(seg: str) -> list[str]:
    return re.findall(r"'[^']*'|\"[^\"]*\"|\S+", seg)


def _args_ok(head: str, args: list[str]) -> bool:
    low = [x.lower().strip("'\"") for x in args]
    if head == "git":
        if not low:
            return False
        sub, rest = low[0], low[1:]
        if sub == "remote":
            return rest == ["-v"]
        if sub == "branch":
            return all(x in ("-a", "-v", "-vv", "--list") for x in rest)
        return sub in ("status", "log", "diff", "show")
    if head == "ipconfig":
        return all(x == "/all" for x in low)
    if head == "netstat":
        return all(re.fullmatch(r"-[anobrsep]+", x) for x in low)
    if head == "get-ciminstance":
        names = [x for x in low if not x.startswith("-")]
        return bool(names) and all(CIM_OK.match(x) for x in names) and \
            all(x in ("-classname", "-class") for x in low if x.startswith("-"))
    return True


def is_safe(cmd: str) -> bool:
    """True if the PowerShell command only reads: run without asking. Anything else asks the user first."""
    cmd = (cmd or "").strip()
    if not cmd or len(cmd) > 500 or BANNED.search(cmd) or DENY.search(cmd):
        return False
    for k, seg in enumerate(cmd.split("|")):
        toks = _split_args(seg)
        if not toks:
            return False
        head = toks[0].lower()
        if head.endswith(".exe") and head != "where.exe":
            head = head[:-4]
        if "\\" in head or "/" in head:
            return False
        allowed = SAFE_SOURCES if k == 0 else SAFE_FILTERS
        if head not in allowed and not (k == 0 and head in SAFE_FILTERS and head in ("measure-object", "measure")):
            return False
        if not _args_ok(head, toks[1:]):
            return False
    return True


# Every Artemis PowerShell reads and writes UTF-8: its output, what it pipes to programs, and files (Windows
# PowerShell 5.1 reads a UTF-8 file without BOM as ANSI: «dÃ­a» for «día»). Only the file cmdlets get the default
# (a blanket *:Encoding breaks the cmdlets whose -Encoding is not a name, like Send-MailMessage).
PS_UTF8_CMDLETS = ("Get-Content", "Set-Content", "Add-Content", "Out-File", "Select-String", "Export-Csv",
                   "Import-Csv")
PS_PRELUDE = ("$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              "$OutputEncoding=[Text.Encoding]::UTF8;"
              + "".join(f"$PSDefaultParameterValues['{c}:Encoding']='UTF8';" for c in PS_UTF8_CMDLETS))
PS_ARGS = ["powershell.exe", "-NoProfile", "-NonInteractive"]
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW


def _kill(p) -> None:
    st.kill_tree(p.pid)


# The warm shell: starting powershell.exe costs ~1-1.5 s, so each Artemis session keeps one hidden PowerShell that
# runs the commands one after another. A command goes in as one line (folder and text in base64) over a pipe of
# its own (its stdin is NUL, like before: a program that reads stdin gets end-of-file); its output comes back
# as it is printed, then a line with the session's own mark and the exit code. Each command runs in its own
# scope from its folder; the environment variables it changes are put back. Stopping a command (_cancel or
# timeout) kills the shell and what the command started (not what earlier commands opened); a new shell is
# warmed for the next one. A command that arrives while another runs gets a shell of its own (started cold),
# closed when it ends.
#
# Surviving an Artemis restart (arrancar.py reiniciar = `taskkill /T /F` on her, a crash, an update): the shell is not
# her child. SHELL_HOST (below; written to rutas.RUN) starts it: Artemis runs the host through a launcher that exits at
# once, so the host's parent no longer exists and `taskkill /T` (which follows parent pids) does not reach it; it
# also breaks away from her Job Object when that job allows it. The host passes command lines in and output out as
# they come (two pipe hops, well under a millisecond: the warm shell stays as fast). If Artemis goes away while a
# command runs (her ends of the pipes close), the host keeps it running, writes its output to the routine's log
# and its exit code to the routine's .rc file (each command is a rutinas record: Manager.adopt, re-attached after
# the restart like any job, «para» included), stops it at its time limit, then ends with its PowerShell. An idle
# host whose Artemis went away just ends: nothing is left behind.
#
# Every shell starts with comando's environment (desktop_comun.comando_env): none of Artemis's keys, and git, its credential manager, pip
# and pagers never wait for a keyboard (-NonInteractive makes Read-Host fail at once).
PS_HOST = r"""$ErrorActionPreference='Continue'
__PRELUDE__
$__aura_in = New-Object IO.Pipes.AnonymousPipeClientStream('In', '__HANDLE__')
$__aura_in = New-Object IO.StreamReader($__aura_in, (New-Object Text.UTF8Encoding($false)))
$__aura_nl = [Environment]::NewLine
function __aura_text($b) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b)) }
[Console]::Out.Write('__MARK__-LISTA' + $__aura_nl)
[Console]::Out.Flush()
while ($true) {
  $__aura_l = $__aura_in.ReadLine()
  if ($null -eq $__aura_l) { break }
  $__aura_p = $__aura_l.Split(' ')
  $__aura_env = [Environment]::GetEnvironmentVariables()
  $global:__aura_ok = $false
  try {
    Set-Location -LiteralPath (__aura_text $__aura_p[0]) -ErrorAction SilentlyContinue
    [Environment]::CurrentDirectory = (Get-Location -PSProvider FileSystem).ProviderPath
    $global:LASTEXITCODE = 0
    $global:Error.Clear()
    $__aura_sb = [scriptblock]::Create((__aura_text $__aura_p[1]) + $__aura_nl + '$global:__aura_ok = $?')
    & $__aura_sb | Out-Default
    # a program cut short because the pipeline had enough (ipconfig | Select-Object -First 3) did not fail
    if (-not $global:__aura_ok -and $global:LASTEXITCODE -eq -1 -and $global:Error.Count -eq 0) {
      $global:__aura_ok = $true
    }
  } catch {
    $_ | Out-Default
    $global:__aura_ok = $false
  }
  try {
    $__aura_now = [Environment]::GetEnvironmentVariables()
    foreach ($k in @($__aura_now.Keys)) {
      if (-not $__aura_env.Contains($k)) { [Environment]::SetEnvironmentVariable($k, $null) }
    }
    foreach ($k in @($__aura_env.Keys)) {
      if ($__aura_now[$k] -cne $__aura_env[$k]) { [Environment]::SetEnvironmentVariable($k, $__aura_env[$k]) }
    }
  } catch { }
  [Console]::Out.Write($__aura_nl + '__MARK__ ' + $(if ($global:__aura_ok) { 0 } else { 1 }) + $__aura_nl)
  [Console]::Out.Flush()
}
"""


SHELL_HOST = r'''"""Artemis's warm-shell host. Written by desktop_windows.py (SHELL_HOST), which explains it: edit there.

    python -I -S aura_shell_host.py lanzar <aura dir> <mark> <PowerShell command line, base64 (with __HANDLE__)>

lanzar (builtins only: every cold start pays for it) starts the PowerShell and the host at the same time (the host's
Python starts while the PowerShell loads), hands them their pipes and exits: neither is anybody's child then.
anfitrion says "@@AURA-W <its pid> <its start> <PowerShell pid> <its start>" and relays: each line from Artemis
("<folder b64> <command b64> <meta b64 JSON>") goes to the PowerShell, its output goes to Artemis. meta: t (time
limit, s), since (FILETIME the command began), log / rc (the routine's files, written only if Artemis goes away).
"""
import os
import sys

NO_WINDOW, NEW_GROUP, BREAKAWAY = 0x08000000, 0x200, 0x01000000


class _Startup:  # what _winapi.CreateProcess reads (subprocess.STARTUPINFO without importing subprocess)
    dwFlags, wShowWindow = 0x100, 0  # STARTF_USESTDHANDLES

    def __init__(self, std, inherit):
        self.hStdInput, self.hStdOutput, self.hStdError = std
        self.lpAttributeList = {"handle_list": sorted(set(inherit) | set(std))}  # these handles, no others


def _cmdline(args) -> str:  # subprocess.list2cmdline
    out = []
    for a in args:
        if a and not any(c in a for c in ' \t"'):
            out.append(a)
            continue
        s, bs = '"', 0
        for c in a:
            if c == "\\":
                bs += 1
            elif c == '"':
                s, bs = s + "\\" * (bs * 2 + 1) + '"', 0
            else:
                s, bs = s + "\\" * bs + c, 0
        out.append(s + "\\" * (bs * 2) + '"')
    return " ".join(out)


def _create(app, line, si, flags):
    """CreateProcess, out of Artemis's Job Object when that job allows it. -> (process handle, pid)."""
    import _winapi
    err = None
    for f in (flags | BREAKAWAY, flags):
        try:
            hp, ht, pid, _tid = _winapi.CreateProcess(app, line, None, None, True, f, None, None, si)
            _winapi.CloseHandle(ht)
            return hp, pid
        except OSError as exc:
            err = exc
    raise err


def lanzar() -> int:
    import _winapi
    import binascii
    import msvcrt
    try:
        null = msvcrt.get_osfhandle(os.open(os.devnull, os.O_RDWR))
        cmd_r, cmd_w = _winapi.CreatePipe(None, 0)  # command lines to the PowerShell
        out_r, out_w = _winapi.CreatePipe(None, 0)  # its output
        aura_in, aura_out = msvcrt.get_osfhandle(0), msvcrt.get_osfhandle(1)
        for h in (null, cmd_r, cmd_w, out_r, out_w, aura_in, aura_out):
            os.set_handle_inheritable(h, True)
        line = binascii.a2b_base64(sys.argv[4]).decode("utf-8").replace("__HANDLE__", str(cmd_r))
        hp, ps = _create(None, line, _Startup((null, out_w, out_w), [cmd_r]), NO_WINDOW)
        os.set_handle_inheritable(hp, True)
        host = [sys.executable, "-I", "-S", sys.argv[0], "anfitrion", *sys.argv[2:4], str(cmd_w), str(out_r),
                str(hp), str(ps)]
        try:
            hh, _pid = _create(sys.executable, _cmdline(host),
                               _Startup((aura_in, aura_out, null), [cmd_w, out_r, hp]), NO_WINDOW | NEW_GROUP)
        except OSError:
            _winapi.TerminateProcess(hp, 1)
            raise
        _winapi.CloseHandle(hh)
        return 0
    except OSError as exc:
        os.write(1, f"@@AURA-W-ERROR {exc}\n".encode("utf-8", "replace"))
        return 1


def kill_tree(proc_win, root: int, since: int) -> None:
    """The PowerShell and what the current command started (younger than `since`), through a Job Object; looked at
    again until two looks in a row find nothing new (a child started between the snapshot and its parent's end)."""
    import time
    killed: set = set()
    calm = 0
    for _ in range(100):
        kids: dict = {}
        for pid, ppid, _exe in proc_win.processes():
            kids.setdefault(ppid, []).append(pid)
        tree, todo, born = [root], [root], {root: proc_win.start_time(root) or 0}
        while todo:
            cur = todo.pop()
            for k in kids.get(cur, []):
                kt = proc_win.start_time(k)
                if k in born or kt is None or kt < since or (born[cur] and kt < born[cur]):
                    continue
                born[k] = kt
                tree.append(k)
                todo.append(k)
        new = [q for q in tree if q not in killed]
        if not new:
            calm += 1
            if calm >= 2:
                return
            time.sleep(0.03)
            continue
        calm = 0
        job = proc_win.Job(below_normal=False)
        try:
            for pid in new:
                h = proc_win.k32.OpenProcess(0x0101, False, pid)  # PROCESS_TERMINATE | PROCESS_SET_QUOTA
                if not h:
                    continue
                try:
                    job.assign(h)
                except OSError:
                    proc_win.k32.TerminateProcess(h, 1)
                finally:
                    proc_win.k32.CloseHandle(h)
            job.terminate(1)
        finally:
            job.close()
        killed.update(new)
        time.sleep(0.03)


def anfitrion() -> int:
    import base64
    import json
    import msvcrt
    import re
    import threading
    import time
    import _winapi
    sys.path.insert(0, sys.argv[2])
    import proc_win
    for fd in (0, 1):  # bytes as they are (a text-mode fd would turn \n into \r\n)
        msvcrt.setmode(fd, os.O_BINARY)
    mark = sys.argv[3].encode()
    end = re.compile(rb"(?:\r?\n)?" + re.escape(mark) + rb" (-?\d+)\r?\n")
    w = msvcrt.open_osfhandle(int(sys.argv[4]), os.O_WRONLY | os.O_BINARY)
    ps_out = msvcrt.open_osfhandle(int(sys.argv[5]), os.O_RDONLY | os.O_BINARY)
    hp, ps_pid = int(sys.argv[6]), int(sys.argv[7])
    for h in (int(sys.argv[4]), int(sys.argv[5]), hp):  # ours only: not for the programs we might start
        os.set_handle_inheritable(h, False)
    me = os.getpid()
    os.write(1, f"@@AURA-W {me} {proc_win.start_time(me)} {ps_pid} {proc_win.start_time(ps_pid)}\n".encode())
    me_start, ps_start = proc_win.start_time(me), proc_win.start_time(ps_pid)
    ready = mark + b"-LISTA"
    lock = threading.Lock()
    s = {"cur": None, "gone": False, "w": w, "ready": None, "pre": b""}

    def close_cmd():  # the PowerShell reads end-of-file and ends (after the command it is running)
        if s["w"] >= 0:
            try:
                os.close(s["w"])
            except OSError:
                pass
            s["w"] = -1

    def unlink(path):
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass

    def record(c):
        """The routine record of this command, on disk before Artemis could need it: after a restart rutinas adopts
        every record it finds (pid + start, log, .rc, what to stop). Removed when the command ends with Artemis here."""
        m = c["meta"]
        if not m.get("rec") or c.get("done"):
            return
        rec = {"id": m.get("id"), "cmd": c["cmd"], "texto": c["cmd"][:200], "cwd": c["cwd"],
               "timeout": float(m.get("t") or 30), "started": time.time(), "pid": me, "start_ticks": me_start,
               "log": m.get("log"), "rc_path": m.get("rc"),
               "shell": {"ps": ps_pid, "ps_start": ps_start, "since": int(m.get("since") or 0)}}
        try:
            tmp = m["rec"] + ".tmp"
            with open(tmp, "w", encoding="utf-8") as g:
                json.dump(rec, g, ensure_ascii=False)
            os.replace(tmp, m["rec"])
        except OSError:
            pass
        with lock:
            late = c.get("done")
        if late:  # it ended (with Artemis here) while this was being written
            unlink(m["rec"])

    def to_log(c, data: bytes):
        if c["log"] is None:
            if not c["meta"].get("log"):
                return
            try:
                c["log"] = open(c["meta"]["log"], "ab")
            except OSError:
                c["meta"]["log"] = None
                return
        try:
            c["log"].write(data)
            c["log"].flush()
        except OSError:
            pass

    def finish(c, rc: int, tail: int = 0):  # the command ended with Artemis gone: its output and exit code on disk
        to_log(c, b"" if c["log"] is not None else bytes(c["buf"]))
        f, c["log"] = c["log"], None
        if f is not None:
            try:
                if tail:  # the end mark is not output
                    f.truncate(max(0, f.tell() - tail))
                f.close()
            except OSError:
                pass
        if c["meta"].get("rc"):
            try:
                tmp = c["meta"]["rc"] + ".tmp"
                with open(tmp, "w") as g:
                    g.write(f"{rc}\n")
                os.replace(tmp, c["meta"]["rc"])
            except OSError:
                pass

    def watchdog(c):  # the time limit holds without Artemis too (Linux: timeout -k 5); it counts from when the
        limit = float(c["meta"].get("t") or 30)  # PowerShell could start the command (loading it is not the command)
        while True:
            with lock:
                if s["cur"] is not c:
                    return
                begun = max(c["t0"], s["ready"]) if s["ready"] is not None else None
            left = (begun + limit - time.monotonic()) if begun is not None else 1.0
            if left <= 0:
                break
            time.sleep(min(left, 1.0))
        with lock:
            if s["cur"] is not c:
                return
            c["rc"] = 124
            to_log(c, f"\nTiempo agotado ({limit:g} s): lo paro.\n".encode())
        kill_tree(proc_win, ps_pid, int(c["meta"].get("since") or 0))

    def went_away():  # Artemis closed or died: finish the running command on our own, or end now
        with lock:
            if s["gone"]:
                return
            s["gone"] = True
            c = s["cur"]
            if c is None:
                close_cmd()
                return
            to_log(c, bytes(c["buf"]))
        threading.Thread(target=watchdog, args=(c,), daemon=True).start()

    def from_aura():
        pend = b""
        while True:
            try:
                chunk = os.read(0, 65536)
            except OSError:
                chunk = b""
            if not chunk:
                break
            pend += chunk
            while b"\n" in pend:
                line, pend = pend.split(b"\n", 1)
                f = line.strip().split(b" ")
                try:
                    meta = json.loads(base64.b64decode(f[2])) if len(f) > 2 else {}
                except ValueError:
                    meta = {}
                try:
                    cwd, cmd = (base64.b64decode(x).decode("utf-8", "replace") for x in (f[0], f[1]))
                except (ValueError, IndexError):
                    cwd, cmd = "", ""
                c = {"meta": meta, "buf": bytearray(), "t0": time.monotonic(), "log": None, "rc": None, "cmd": cmd,
                     "cwd": cwd}
                with lock:
                    s["cur"] = c
                    fd = s["w"]
                try:
                    os.write(fd, f[0] + b" " + (f[1] if len(f) > 1 else b"") + b"\n")
                except OSError:
                    pass  # the PowerShell is gone: its end of output tells Artemis
                record(c)  # after handing it over: the command does not wait for the disk
        went_away()

    def from_shell():
        while True:
            try:
                chunk = os.read(ps_out, 65536)
            except OSError:
                chunk = b""
            if not chunk:
                return
            out, done = chunk, None
            with lock:  # first our state (the command ended?), then Artemis: once she has the end, it is ended here
                if s["ready"] is None:  # the PowerShell's first line: it can run commands from now on
                    s["pre"] += chunk
                    i = s["pre"].find(ready)
                    if i < 0:
                        s["pre"] = s["pre"][-4096:]
                        chunk = b""
                    else:
                        s["ready"] = time.monotonic()
                        j = s["pre"].find(b"\n", i)
                        chunk = s["pre"][j + 1:] if j >= 0 else b""
                        s["pre"] = b""
                c = s["cur"]
                if c is not None and chunk:
                    c["buf"] += chunk
                    if s["gone"]:
                        to_log(c, chunk)
                    m = end.search(c["buf"], max(0, len(c["buf"]) - len(chunk) - len(mark) - 16))
                    if m is not None:
                        s["cur"] = None
                        if s["gone"]:
                            finish(c, int(m.group(1)), len(c["buf"]) - m.start())
                            close_cmd()
                        else:
                            c["done"] = True
                            done = (c, int(m.group(1)), m.start())
                    elif len(c["buf"]) > 400_000:
                        del c["buf"][:len(c["buf"]) - 200_000]
                gone = s["gone"]
            if not gone:
                try:
                    os.write(1, out)
                except OSError:
                    went_away()
                    if done is not None:  # Artemis went before she had its end: keep it for the next one
                        c, rc, at = done
                        with lock:
                            c["buf"], c["done"] = c["buf"][:at], False
                            finish(c, rc)
                        record(c)
                        done = None
            if done is not None:  # Artemis has its result: nothing to adopt after a restart
                unlink(done[0]["meta"].get("rec"))

    threading.Thread(target=from_aura, daemon=True).start()
    pump = threading.Thread(target=from_shell, daemon=True)
    pump.start()
    _winapi.WaitForSingleObject(hp, _winapi.INFINITE)
    code = _winapi.GetExitCodeProcess(hp)
    pump.join(0.5)  # its last output; a program the command left running may keep the pipe open: not waited for
    with lock:
        c, s["cur"] = s["cur"], None
        if c is not None and s["gone"]:  # the command ended the shell (exit N) or it was stopped
            finish(c, c["rc"] if c["rc"] is not None else code)
    return code


if __name__ == "__main__":
    sys.exit(lanzar() if sys.argv[1] == "lanzar" else anfitrion())
'''


def _host_python() -> str:
    """The interpreter itself (a venv's python.exe is a launcher that would put one more process in between), its
    console build (no window: CREATE_NO_WINDOW)."""
    from pathlib import Path
    base = Path(getattr(sys, "_base_executable", "") or sys.executable)
    exe = base.with_name("python.exe")
    return str(exe if exe.exists() else base)


def _host_file() -> str:
    import hashlib
    import rutas
    rutas.RUN.mkdir(parents=True, exist_ok=True)
    data = SHELL_HOST.encode("utf-8")
    # named by its content: two Auras of different versions (an update, the tests) never start each other's host
    path = rutas.RUN / f"aura_shell_host_{hashlib.sha256(data).hexdigest()[:12]}.py"
    try:
        same = path.read_bytes() == data
    except OSError:
        same = False
    if not same:
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    return str(path)


def _rutina_nueva() -> dict | None:
    """A routine record for the next command, when the routines reactor runs (the app; not tests or the bench): its
    id and the files the host writes if Artemis goes away while it runs."""
    rut = sys.modules.get("rutinas")
    mgr = getattr(rut, "_MGR", None) if rut is not None else None
    if mgr is None or not hasattr(mgr, "adopt_shells"):
        return None
    try:
        rid = mgr.new_id("c")
    except Exception:  # noqa: BLE001
        return None
    d = mgr.jobs_dir
    return {"id": rid, "log": str(d / f"{rid}.log"), "rc": str(d / f"{rid}.rc"), "rec": str(d / f"{rid}{SHELL_REC}")}


SHELL_REC = ".anfitrion.json"  # a command's record, written by its host (rutinas.Manager.adopt_shells reads them)


def _kill_command_tree(root: int, since: int) -> None:
    """Stop `root` (a shell) and what one command started (its descendants younger than `since`; not what earlier
    commands opened), deterministically: a process may start a child between the snapshot and its own end, so the
    tree is looked at again until two looks in a row find nothing new (already-stopped processes still dying on a
    loaded machine are not waited for). Each round stops its processes at once through a Job Object."""
    import proc_win
    killed: set = set()
    calm = 0
    for _ in range(100):
        kids: dict = {}
        for q in st.process_table():
            kids.setdefault(q["ppid"], []).append(q["pid"])
        tree, todo, born = [root], [root], {root: (st.process_times(root) or (0, 0))[0]}
        while todo:
            cur = todo.pop()
            for k in kids.get(cur, []):
                kt = st.process_times(k)
                if k in born or kt is None or kt[0] < since or (born[cur] and kt[0] < born[cur]):
                    continue  # started before this command (not its doing), or a reused pid
                born[k] = kt[0]
                tree.append(k)
                todo.append(k)
        new = [q for q in tree if q not in killed]
        if not new:
            calm += 1
            if calm >= 2:
                return
            time.sleep(0.03)
            continue
        calm = 0
        job = proc_win.Job(below_normal=False)
        try:
            for q in new:
                h = proc_win.k32.OpenProcess(proc_win.PROCESS_TERMINATE | proc_win.PROCESS_SET_QUOTA, False, q)
                if not h:
                    continue
                try:
                    job.assign(h)
                except OSError:
                    proc_win.k32.TerminateProcess(h, 1)
                finally:
                    proc_win.k32.CloseHandle(h)
            job.terminate(1)
        finally:
            job.close()
        killed.update(new)
        time.sleep(0.03)


def _rutina_fin(reg: dict | None) -> None:
    """Artemis stopped the command herself (or its shell ended): its files mean nothing after a restart."""
    if not reg:
        return
    for k in ("rec", "log", "rc"):
        try:
            os.unlink(reg[k])
        except (OSError, KeyError, TypeError):
            pass


class _Shell:
    """A warm PowerShell (see PS_HOST, SHELL_HOST). Thread-safe; one command at a time."""

    def __init__(self, keep_warm: bool = True):
        self.busy = threading.Lock()  # held while a command runs (another one meanwhile gets a shell of its own)
        # or, for a moment, while warm() starts the shell
        self.cond = threading.Condition()  # guards p, w, buf, live, eof, host, hh
        self.p = None  # the launcher (host mode; long gone, its pipes are ours) or the PowerShell itself (here)
        self.w = -1  # our end of the command pipe
        self.buf = bytearray()
        self.live = False  # a command is running: keep its output (between commands output is dropped)
        self.eof = False
        self.host = None  # host mode: (host pid, its start, PowerShell pid, its start)
        self.hh = None  # host mode: a handle to the host (alive?, exit code; its pid cannot be reused meanwhile)
        self.here = False  # the host could not start: the PowerShell is our own child (does not survive a restart)
        self.hello = bytearray()
        self.ready = None  # monotonic() when its PowerShell said it can run commands (PS_HOST's first line)
        self.pre = b""  # what came before that line
        self.last_end = 0  # filetime_now() when the last command ended
        self.starting = False  # warm() holds `busy` only while it starts the shell
        self.warmed = False  # warm() was called once (the first snapshot of the session does it)
        self.keep_warm = keep_warm  # warm again after a stop (the session's shell; not a one-off extra one)
        self.mark = "AURA-FIN-" + os.urandom(6).hex()
        self.end = re.compile(rb"(?:\r?\n)?" + self.mark.encode() + rb" (-?\d+)\r?\n")

    @property
    def ps_pid(self) -> int | None:
        """The PowerShell's pid (for tests and diagnostics)."""
        if self.host:
            return self.host[2]
        return self.p.pid if self.here and self.p is not None else None

    def _start(self, wait: bool = True) -> None:
        """wait=False (warm): the host's hello is awaited by the first command, not here (the shell is not held)."""
        try:
            self._start_host()
            if wait:
                self._ready()
        except OSError:
            self._start_here()

    def _ready(self) -> None:
        """Host mode: wait for the host's hello (it starts while its PowerShell loads). OSError if it does not come."""
        if self.here or self.host is not None:
            return
        # no short limit: on a loaded machine starting Python and PowerShell can take tens of seconds, and giving up
        # would run the command where it does not survive a restart. The pipe closes if the launcher or the host dies.
        limit = time.monotonic() + 300
        with self.cond:
            while self.host is None and not self.eof and time.monotonic() < limit:
                self.cond.wait(0.2)
            ok = self.host is not None
        if not ok:
            self._stop(None)
            raise OSError("el anfitrión de PowerShell no arrancó")

    def _start_host(self) -> None:
        import base64
        import subprocess
        from pathlib import Path
        script = PS_HOST.replace("__PRELUDE__", PS_PRELUDE).replace("__MARK__", self.mark)  # __HANDLE__: lanzar's
        args = base64.b64encode(subprocess.list2cmdline(PS_ARGS + ["-Command", script]).encode()).decode()
        r, w = os.pipe()
        try:
            p = subprocess.Popen([_host_python(), "-I", "-S", _host_file(), "lanzar",
                                  str(Path(__file__).resolve().parent), self.mark, args], cwd=os.path.expanduser("~"),
                                 stdin=r, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW,
                                 close_fds=True, env=comun.comando_env())  # the host passes it on to PowerShell
        except OSError:
            os.close(w)
            raise
        finally:
            os.close(r)
        with self.cond:
            self.p, self.w, self.eof, self.host, self.hh, self.here = p, w, False, None, None, False
            self.buf.clear()
            self.hello.clear()
            self.ready, self.pre = None, b""
        threading.Thread(target=self._pump, args=(p,), daemon=True, name="aura-powershell").start()

    def _start_here(self) -> None:
        import msvcrt
        import subprocess
        r, w = os.pipe()
        h = msvcrt.get_osfhandle(r)
        os.set_handle_inheritable(h, True)
        si = subprocess.STARTUPINFO()
        si.lpAttributeList = {"handle_list": [h]}
        script = PS_HOST.replace("__PRELUDE__", PS_PRELUDE).replace("__HANDLE__", str(h)).replace("__MARK__",
                                                                                                    self.mark)
        try:
            p = subprocess.Popen(PS_ARGS + ["-Command", script], cwd=os.path.expanduser("~"),
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 creationflags=NO_WINDOW, startupinfo=si, close_fds=True, env=comun.comando_env())
        except OSError:
            os.close(w)
            raise
        finally:
            os.close(r)
        with self.cond:
            self.p, self.w, self.eof, self.host, self.hh, self.here = p, w, False, None, None, True
            self.buf.clear()
            self.ready, self.pre = None, b""
        threading.Thread(target=self._pump, args=(p,), daemon=True, name="aura-powershell").start()

    def _hello(self, chunk: bytes) -> bytes:
        """Host mode, before its first line: read it (cond held). Returns what came after it."""
        import proc_win
        self.hello += chunk
        i = self.hello.find(b"\n")
        if i < 0:
            if len(self.hello) > 4096:
                self.eof = True
            return b""
        line, rest = bytes(self.hello[:i]).strip().split(), bytes(self.hello[i + 1:])
        try:
            wpid, wstart, ppid, pstart = (int(x) for x in line[1:5]) if line[:1] == [b"@@AURA-W"] else (0,) * 4
        except ValueError:
            wpid = 0
        h = proc_win.k32.OpenProcess(proc_win.SYNCHRONIZE | proc_win.PROCESS_QUERY_LIMITED_INFORMATION |
                                     proc_win.PROCESS_TERMINATE, False, wpid) if wpid else None
        if h and proc_win.start_time(wpid) == wstart:
            self.hh, self.host = h, (wpid, wstart, ppid, pstart)
        else:
            if h:
                proc_win.k32.CloseHandle(h)
            self.eof = True  # @@AURA-W-ERROR, or not the host: _start_host gives up
        self.cond.notify_all()
        return rest

    def _pump(self, p) -> None:
        while True:
            try:
                chunk = p.stdout.read1(65536)
            except (OSError, ValueError):
                chunk = b""
            with self.cond:
                if p is not self.p:
                    if not chunk:
                        return
                    continue
                if not chunk:
                    self.eof = True
                    self.cond.notify_all()
                    return
                if self.host is None and not self.here:
                    chunk = self._hello(chunk)
                if self.ready is None and chunk:  # until its PowerShell says it is ready, nothing is output
                    self.pre += chunk
                    i = self.pre.find(self.mark.encode() + b"-LISTA")
                    j = self.pre.find(b"\n", i) if i >= 0 else -1
                    if j < 0:
                        self.pre, chunk = self.pre[-4096:], b""
                    else:
                        self.ready, chunk, self.pre = time.monotonic(), self.pre[j + 1:], b""
                        self.cond.notify_all()
                if self.live and chunk:
                    self.buf.extend(chunk)
                    if len(self.buf) > 400_000:
                        del self.buf[:len(self.buf) - 200_000]
                    self.cond.notify_all()

    def _alive(self) -> bool:
        if self.here:
            return self.p is not None and self.p.poll() is None
        if not self.hh:  # being started: alive until its hello says otherwise (or never comes: _ready)
            return self.p is not None and self.host is None and not self.eof
        import proc_win
        return proc_win.k32.WaitForSingleObject(self.hh, 0) == proc_win.WAIT_TIMEOUT

    def _code(self) -> int:
        """The exit code of the shell that ended (a command that ran `exit N`)."""
        if self.here:
            try:
                return self.p.wait(1)
            except Exception:  # noqa: BLE001  (its output closed but it lingers)
                return 1
        import ctypes
        import proc_win
        code = ctypes.c_ulong(1)
        if self.hh and proc_win.k32.WaitForSingleObject(self.hh, 1000) != proc_win.WAIT_TIMEOUT:
            proc_win.k32.GetExitCodeProcess(self.hh, ctypes.byref(code))
            return int(code.value)
        return 1

    def _stop(self, since: int | None, files: dict | None = None) -> None:
        """Kill the shell and everything the current command started (younger than `since`), forget it. Host
        mode: the host is told to die first (it must not take this for Artemis gone and go on), the command's tree is
        stopped and checked again until nothing new appears (_kill_command_tree), and then, off this thread, once
        the host is really gone: our pipe end, its handle and the command's files (`files`, from _rutina_nueva).
        The caller has its result at once: process teardown on a loaded machine can take seconds."""
        with self.cond:
            p, w, hh, host, here = self.p, self.w, self.hh, self.host, self.here
            self.p, self.w, self.hh, self.host = None, -1, None, None
        if here:
            if p is not None and p.poll() is None:
                if since is None:
                    st.kill_tree(p.pid)
                else:
                    _kill_command_tree(p.pid, since)
        else:
            import proc_win
            if hh:
                proc_win.k32.TerminateProcess(hh, 1)
            if host and proc_win.alive(host[2], host[3]):
                if since is None:
                    proc_win.terminate(host[2], host[3], 1)
                else:
                    _kill_command_tree(host[2], since)

            def reap():
                if hh:
                    proc_win.k32.WaitForSingleObject(hh, 30000)  # gone for good: it writes no file after this
                    proc_win.k32.CloseHandle(hh)
                if w >= 0:
                    try:
                        os.close(w)
                    except OSError:
                        pass
                _rutina_fin(files)
            threading.Thread(target=reap, daemon=True, name="aura-powershell-fin").start()
            return
        if w >= 0:
            try:
                os.close(w)
            except OSError:
                pass
        _rutina_fin(files)
        if p is not None:
            try:
                p.wait(2)
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        """Let an idle shell go: the host reads end-of-file and ends with its PowerShell."""
        with self.cond:
            p, w, hh, here = self.p, self.w, self.hh, self.here
            self.p, self.w, self.hh, self.host = None, -1, None, None
        if w >= 0:
            try:
                os.close(w)
            except OSError:
                pass
        if hh:
            import proc_win
            proc_win.k32.CloseHandle(hh)
        if here and p is not None:
            try:
                p.wait(2)
            except Exception:  # noqa: BLE001
                st.kill_tree(p.pid)

    def warm(self) -> None:
        """Start the shell now (in the background) so the first command does not wait for it."""
        self.warmed = True

        def go():
            if self.busy.acquire(blocking=False):
                self.starting = True
                try:
                    if not self._alive():
                        self._stop(None)
                        self._start(wait=False)
                except OSError:
                    pass
                finally:
                    self.starting = False
                    self.busy.release()
        threading.Thread(target=go, daemon=True, name="aura-powershell-warm").start()

    def run(self, cmd: str, cwd: str, timeout: int, cancel=None, progress=None) -> dict | None:
        """Run one command; None if the shell is busy with another (the caller then uses another shell)."""
        import base64
        if not self.busy.acquire(blocking=False):
            if not self.starting or not self.busy.acquire(timeout=5):  # being started: a moment; else busy
                return None
        restart = False
        reg = None
        why, code, raw = "", None, b""
        ended = False  # its end mark came: the host removes its record itself
        try:
            folder = cwd if os.path.isdir(cwd) else os.path.expanduser("~")
            line = base64.b64encode(folder.encode()) + b" " + base64.b64encode(cmd.encode())
            # what this command starts is born from `since` on; what the one before started, before it (the clock
            # ticks every ~16 ms: wait for a tick after the last command ended)
            since = st.filetime_now()
            while since <= self.last_end:
                time.sleep(0.004)
                since = st.filetime_now()
            for attempt in (0, 1):
                if not self._alive():
                    self._stop(None)
                    self._start()
                else:
                    try:
                        self._ready()  # warmed: its host's hello
                    except OSError:
                        self._start_here()
                meta = b""
                if not self.here:  # the host finishes it on its own if Artemis goes away meanwhile, and writes its
                    reg = reg or _rutina_nueva()  # record (rutinas adopts it after a restart)
                    m = {"t": timeout, "since": since}
                    if reg:
                        m.update(reg)
                    meta = b" " + base64.b64encode(json.dumps(m).encode())
                with self.cond:
                    self.buf.clear()
                    self.live, self.eof = True, False
                try:
                    os.write(self.w, line + meta + b"\n")
                    break
                except OSError:
                    self._stop(None)
                    if attempt:
                        raise
            sent = time.monotonic()
            # its time limit counts from when the shell can run it: a cold PowerShell still loading (seconds on a
            # loaded machine) is not the command (without that line at all, after 120 s anyway)
            t0 = None
            next_prog = sent + 2.0
            while True:
                if t0 is None:
                    t0 = self.ready if self.ready is not None else (sent + 120 if time.monotonic() > sent + 120
                                                                    else None)
                with self.cond:
                    m = self.end.search(self.buf)
                    if m is None and not self.eof and self._alive():
                        self.cond.wait(0.15)
                        m = self.end.search(self.buf)
                    if m is not None:
                        code, raw, ended = int(m.group(1)), bytes(self.buf[:m.start()]), True
                        break
                    gone = self.eof or not self._alive()
                    tail = bytes(self.buf[-4000:])
                if gone:  # the command ended the shell itself (exit 5) or it died: its code is the shell's
                    code = self._code()
                    time.sleep(0.05)
                    with self.cond:
                        raw = bytes(self.buf)
                    self._stop(since, reg)
                    reg = None  # _stop removes its files
                    restart = True
                    break
                now = time.monotonic()
                if cancel is not None and cancel():
                    why = "Lo paré porque me lo pediste."
                elif t0 is not None and now - max(t0, sent) > timeout:
                    why = f"Tardó más de {timeout} s y lo paré (si debe durar más, sube timeout)."
                if why:
                    with self.cond:
                        raw = bytes(self.buf)
                    self._stop(since, reg)
                    reg = None  # _stop removes its files
                    restart = True
                    break
                if progress is not None and now >= next_prog:
                    next_prog = now + 2.0
                    try:
                        progress(now - sent, comun.last_line(tail))
                    except Exception:  # noqa: BLE001
                        pass
            with self.cond:
                self.live = False
                self.buf.clear()
            self.last_end = st.filetime_now()
        finally:
            if reg and not ended:  # stopped here, or its shell ended: nothing to adopt after a restart
                _rutina_fin(reg)
            self.busy.release()
        if restart and self.keep_warm:
            self.warm()
        return comun.shell_result(raw, code, why)


_SHELL = _Shell()


def _run_shell(cmd: str, cwd: str, timeout: int, cancel=None, progress=None) -> dict | None:
    """The session's warm shell; while it is busy, a shell of its own (started now, closed after: it survives an
    Artemis restart like the warm one)."""
    r = _SHELL.run(cmd, cwd, timeout, cancel, progress)
    if r is not None:
        return r
    extra = _Shell(keep_warm=False)
    try:
        return extra.run(cmd, cwd, timeout, cancel, progress)
    finally:
        extra.close()


def comando(a: dict, confirm=None) -> dict:
    cmd = (a.get("comando") or "").strip()
    if not cmd:
        return R("Falta el comando.", False)
    admin = comun.yes(a.get("admin"))
    if admin or not is_safe(cmd):
        what = "Ejecutar como administrador" if admin else "Ejecutar"
        if confirm is None or not confirm(f"{what}: {cmd[:80]}"):
            return R("El usuario no confirmó el comando; no lo ejecuté.", False)
    cwd = os.path.expandvars(os.path.expanduser(a.get("carpeta") or "~"))
    try:
        timeout = max(1, min(int(a.get("timeout") or 30), 600))
    except ValueError:
        timeout = 30
    if admin:
        return _comando_admin(cmd, cwd, timeout, a.get("_cancel"), a.get("_progress"))
    # Streamed: _progress(seconds, last output line) every 2 s; _cancel() stops it and everything it started.
    try:
        r = _run_shell(cmd, cwd, timeout, a.get("_cancel"), a.get("_progress"))
    except OSError:
        r = None
    if r is not None:
        return r
    argv = PS_ARGS + ["-Command", PS_PRELUDE + cmd]  # no shell could start: a short-lived PowerShell
    return comun.run_streamed(argv, cwd, timeout, a.get("_cancel"), a.get("_progress"), _kill,
                              creationflags=NO_WINDOW, env=comun.comando_env())


def _ps_env_lines() -> str:
    """PowerShell lines that give its process comando's environment (desktop_comun.comando_env): an elevated
    PowerShell does not inherit ours (it gets the user's and the system's variables afresh), so it drops what looks
    like a key, token, secret, password or credential and sets the never-prompt variables itself."""
    q = "'"
    lines = [f"Get-ChildItem env: | Where-Object {{ $_.Name -match '{comun.SECRET_ENV.pattern}' }} | "
             "ForEach-Object { Remove-Item -LiteralPath ('env:' + $_.Name) }"]
    for k, v in comun.comando_env({}).items():
        line = f"${{env:{k}}} = '{v.replace(q, q * 2)}'"
        lines.append(f"if (-not (Test-Path env:GIT_SSH_COMMAND) -and -not (Test-Path env:GIT_SSH)) {{ {line} }}"
                     if k == "GIT_SSH_COMMAND" else line)
    return "\n".join(lines) + "\n"


def _admin_script(cmd: str, folder: str, out, rc_f) -> str:
    """The script the elevated PowerShell runs: comando's environment, cmd from `folder`, all its output to `out`,
    its exit code to `rc_f`."""
    return (PS_PRELUDE + "\n" + _ps_env_lines()
            + f"Set-Location -LiteralPath '{folder.replace(chr(39), chr(39) * 2)}'\n"
            f"$code = 0\ntry {{\n& {{\n{cmd}\n}} *> '{out}'\nif ($LASTEXITCODE) {{ $code = $LASTEXITCODE }}\n}} "
            f"catch {{ $_ | Out-File -Append -Encoding utf8 '{out}'; $code = 1 }}\n"
            f"Set-Content -Encoding ascii '{rc_f}' $code\n")


def _comando_admin(cmd: str, cwd: str, timeout: int, cancel=None, progress=None) -> dict:
    """As administrator: Windows shows its own UAC prompt (the user approves or cancels it, never Artemis). The
    elevated PowerShell writes its output and exit code to files we read back (it cannot write into our pipe)."""
    import tempfile
    from pathlib import Path
    d = Path(tempfile.mkdtemp(prefix="aura-admin-"))
    out, rc_f, script = d / "salida.txt", d / "codigo.txt", d / "orden.ps1"
    folder = cwd if os.path.isdir(cwd) else str(Path.home())
    script.write_text(_admin_script(cmd, folder, out, rc_f), encoding="utf-8-sig")
    launch = (f"try {{ Start-Process powershell.exe -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList "
              f"'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File','\"{script}\"' -ErrorAction Stop }} "
              f"catch {{ Write-Output 'AURA_UAC_CANCELADO'; exit 2 }}")
    res = comun.run_streamed(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", launch], None, timeout,
                             cancel, progress, _kill, creationflags=0x08000000, env=comun.comando_env())
    text = ""
    try:
        text = comun.decode_output(out.read_bytes()).strip() if out.exists() else ""
        rc = int((rc_f.read_text(encoding="ascii", errors="ignore").strip() or "1")) if rc_f.exists() else None
    except (OSError, ValueError):
        rc = None
    finally:
        for f in (out, rc_f, script):
            try:
                f.unlink()
            except OSError:
                pass
        try:
            d.rmdir()
        except OSError:
            pass
    if "AURA_UAC_CANCELADO" in res.get("text", ""):
        return R("No se ejecutó: el aviso de administrador de Windows se canceló (o no lo aprobaste).", False)
    if rc is None:
        return R(res.get("text") or "No pude ejecutarlo como administrador.", False)
    return R(f"(código {rc}, como administrador)\n{text[-5000:]}" if text else f"(código {rc}, como administrador, "
             "sin salida)", rc == 0)


def _canal_en_vez_de_teclear(texto: str, dicho: str, titulo: str, task) -> dict | None:
    """A message for the agent who programs Artemis is not typed into a terminal. None = go ahead and type."""
    try:
        import canal
    except Exception:  # noqa: BLE001
        if str(texto).lstrip().lower().startswith(("(aura)", "(artemis)")):
            return R("No escribí: eso es para quien te programa y el canal no está disponible.", False)
        return None
    via = canal.destino_terminal(texto, dicho, titulo)
    if via == "teclear":
        return None
    if via == "no":
        return R("No escribí: esa terminal es de un agente y el usuario no pidió teclear ahí. "
                 "Si te falta una capacidad, canal(accion=escribir, tipo=capacidad, texto=lo que TÚ necesitas). "
                 "Una orden (/resume, /clear, /compact, /model, /cost) sí se teclea.", False)
    texto2, tipo = canal.preparar(texto, "capacidad" if canal.es_pedido_capacidad(texto) else "info")
    try:
        _m, status = canal.escribir(texto2, tipo, evento=task)
    except Exception as exc:  # noqa: BLE001
        return R(f"No escribí en la terminal y el canal falló ({exc}).", False)
    return R("No escribí en la terminal: se lo pedí a quien me programa por el canal, en mi voz "
             "(no como recado del usuario). " + status + " No leas la terminal para esperarlo: el canal avisa. "
             + texto2[:280], True, via="canal")


def terminales() -> list[tuple[int, str]]:
    """(xid, title) of every terminal window open (Windows Terminal: the title of the tab in front)."""
    return [(w.get_xid(), w.get_name() or "") for w in st.windows() if st.is_terminal(w)]


def terminal_escribir(a: dict) -> dict:
    """Type a line the user asked for in a terminal he named (Windows Terminal, PowerShell, cmd...). Messages to
    the programming agent go through canal."""
    dicho = str(a.pop("_dicho", "") or "")
    task = a.pop("_task", None)
    text = str(a.get("texto", ""))
    if text:
        early = _canal_en_vez_de_teclear(text, dicho, "", task)
        if early is not None:
            return early
    if not (a.get("ventana") or a.get("xid")):
        return R("Dime en qué terminal (ventana = parte de su título, o xid). Para empezar un agente usa "
                 "agente_terminal, que abre una terminal nueva.", False)
    info, err = _resolve(a, named_only=True)
    if info is None:
        return R(err, False)
    if not info["terminal"]:
        return R(f"{info['desc']} no es una terminal; no escribí nada.", False)
    if info.get("sure", 1.0) < st.EXACT_MIN:
        return R(f"Ninguna terminal se llama exactamente «{a.get('ventana')}»; la más parecida es {info['desc']}. No "
                 "escribí: confírmalo con su nombre exacto o xid.", False)
    redirected = _canal_en_vez_de_teclear(text, dicho, info.get("title") or "", task)
    if redirected is not None:
        return redirected
    if not st.activate_verified(info["xid"]):
        return R(st.front_failure(info["desc"], "no escribí nada"), False)
    set_target(info["xid"])
    ok = _type_text(text, terminal=True)
    if ok and str(a.get("enter", "si")).lower() not in ("no", "false", "0"):
        time.sleep(0.15)
        ok = st.key_combo("Return")
    import canal
    if ok and canal.es_agente(info.get("title") or "") and not text.lstrip().startswith(("!", "/")):
        return R(canal.ENTREGADO)  # the AI there has it: it is not read back nor typed again while it thinks
    return R(f"Escribí en la terminal {info['desc']}. Usa leer para ver la respuesta." if ok else
             "No pude escribir en la terminal.", ok)


# ------------------------------------------------------------------ accessibility switch
def enable_a11y(on: bool = True) -> dict:  # noqa: ARG001
    """Windows has UI Automation always on: nothing to switch. Starts the UIA thread now (the first call pays
    for loading it) and touches the open browsers' pages, so Chromium builds their accessibility."""
    status = {"IsEnabled": True, "sistema": "Windows (UI Automation siempre activa)"}
    try:
        uia(lambda: bool(st.UIA()), timeout=20)
        for w in st.browser_windows():
            uia(_poke, w["xid"], timeout=5)
        status["uia"] = True
    except Exception as exc:  # noqa: BLE001
        status["uia"] = False
        status["error"] = f"{type(exc).__name__}: {exc}"
    return status


# ------------------------------------------------------------------ window watcher (for rutinas)
def window_hook(pattern: str, on_match):
    """Call on_match(title) whenever a window comes to match `pattern` (regex, case-insensitive; plain text if it
    is not a valid regex): a new window with that title, or a title changing to it. Edge-triggered: windows that
    already match when the hook starts do not fire until they stop matching and match again. A light poll (0.4 s)
    on its own thread. Returns cancel() (idempotent, any thread). Contract: rutinas.init(window_hook=...)."""
    try:
        rx = re.compile(pattern, re.I)
    except (re.error, TypeError):
        rx = re.compile(re.escape(str(pattern)), re.I)
    stop = threading.Event()

    def loop():
        state: dict[int, bool] = {}
        first = True
        while not stop.is_set():
            try:
                seen = {}
                for w in st.windows():
                    title = w.get_name() or ""
                    now = bool(rx.search(title))
                    seen[w.get_xid()] = now
                    if now and not state.get(w.get_xid(), False) and not first:
                        try:
                            on_match(title)
                        except Exception as exc:  # noqa: BLE001
                            print(f"window_hook: on_match falló: {exc}", file=sys.stderr)
                state = seen
                first = False
            except Exception:  # noqa: BLE001
                pass
            stop.wait(0.4)

    threading.Thread(target=loop, name="aura-window-hook", daemon=True).start()
    return stop.set


# ------------------------------------------------------------------ merged tools (fewer specs = cheaper calls)
def ventana_tool(a: dict) -> dict:
    act = st.norm(a.get("accion") or "").replace(" ", "_")
    if act in ("enfocar", "delante", "activar", ""):
        return enfocar(a)
    if act in ("mover", "colocar"):
        return mover_ventana(a)
    if act.startswith("monitor"):
        return monitores(a)
    if act in ("escritorios", "areas", "areas_de_trabajo"):
        return escritorios(a)
    if act in ("ir_escritorio", "cambiar_escritorio"):
        return ir_escritorio(a)
    if act in ("mover_escritorio", "mover_a_escritorio"):
        return mover_escritorio(a)
    return ventana(a)


def pestanas_tool(a: dict) -> dict:
    act = st.norm(a.get("accion") or "listar")
    q = a.get("titulo") or a.get("filtro") or ""
    if act.startswith(("camb", "ir", "ve")):
        return _wrap(st.cambiar_pestana)({"titulo": q})
    if act.startswith("cerr"):
        return _wrap(st.cerrar_pestana)({"titulo": q})
    return _wrap(st.pestanas)({"filtro": q})


def barra_tool(a: dict) -> dict:
    act = st.norm(a.get("accion") or "listar")
    if act.startswith("ancl"):
        return anclar(a)
    if act.startswith("desan"):
        return desanclar(a)
    if act.startswith("mov"):
        return mover_icono(a)
    return barra_tareas(a)


def dibujar_tool(a: dict) -> dict:
    if st.norm(a.get("accion") or "").startswith("borr"):
        return borrar_dibujos(a)
    return dibujar(a)


def leer_tool(a: dict) -> dict:
    """leer: an element by id, else the window; a browser window gives the structured page (with ids)."""
    if a.get("id") in (None, ""):
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
        if info["browser"]:
            r = leer_pagina({**a, "xid": hex(info["xid"])})
            if r["ok"] and len(r["text"].partition("\n")[2].strip()) >= 40:
                return r
            if r["ok"]:  # (almost) no text: a page that is one picture (a remote desktop, a canvas) is read from it
                alt = leer(a)
                return alt if alt["ok"] and len(alt["text"]) > len(r["text"]) else r
    return leer(a)


def archivos(a: dict) -> dict:
    if a.get("abrir"):
        return _wrap(st.abrir_archivo)({"ruta": a["abrir"]})
    if a.get("buscar") or a.get("contiene"):
        return buscar_archivos(a, _wrap(st.buscar_archivos))  # her index: milliseconds, never a walk of the disk
    return R("Da buscar=palabras, contiene=texto o abrir=ruta.", False)


def _abrir_app(a: dict) -> dict:
    return _wrap(st.abrir_app)(a)


# what is read or done in a private (incognito / InPrivate) window never reaches the history (store.tool)
PRIVADAS = ("elementos", "leer", "leer_pagina", "pulsar", "escribir", "teclas", "clic", "ver_pantalla", "pestanas",
            "abrir_web")


def _privado(name: str, args: dict) -> bool:
    return name in PRIVADAS and bool(browser_map.privada(_target_xid))


# ------------------------------------------------------------------ registry (shared: desktop_comun.SPECS)
# The hands of Linux 2.1 here too: the same descriptions and parameters as desktop_linux.SPECS_LINUX.
W = comun.W
SPECS_MANOS = {
    "pulsar": ("Pulsa id y dice qué cambió. O por nombre=.",
               P(id="?", nombre="?", ventana=W, como="?doble|derecho|encima|arrastrar|marcar|desmarcar", a="?opción, valor, % o destino")),
    "escribir": ("Escribe en id o cursor; reemplazar=frase la cambia. No terminales. O en nombre=.",
                 P(texto="", id="?", nombre="?", reemplazar="?si|no|cursor|frase", enter="?si", ventana=W)),
    "teclas": ("Teclas (control t, abajo 5 veces).", P(teclas="", ventana=W)),
    "desplazar": ("Desplaza ventana o id.", P(direccion="?abajo|arriba", cantidad="?", id="?", ventana=W)),
    "senalar": ("Señala y marca algo; con ventana=, algo suyo.",
                P(que="?", id="?", icono="?si", ventana=W)),
    "clic": ("Clic en x,y.", P(x="", y="", como="?", a="?")),
}

comun.instalar(globals(), {
    "ventanas": ventanas, "ventana": ventana_tool, "abrir_app": _abrir_app, "abrir_web": _wrap(st.abrir_web),
    "pestanas": pestanas_tool, "media": media, "pantalla_completa_video": pantalla_completa_video,
    "volumen": volumen, "notificar": notificar, "barra_tareas": barra_tool, "elementos": elementos,
    "pulsar": pulsar, "escribir": escribir, "teclas": teclas, "desplazar": desplazar, "leer": leer_tool,
    "esperar": esperar, "senalar": senalar, "dibujar": dibujar_tool, "ver_pantalla": ver_pantalla, "clic": clic,
    "procesos": _wrap(st.procesos), "apps_instaladas": _wrap(st.apps_instaladas), "archivos": archivos,
    "portapapeles": portapapeles, "comando": comando, "terminal_escribir": terminal_escribir,
}, {
    # Older names (and parts of merged tools) still work through run(), outside the specs.
    "enfocar": enfocar, "mover_ventana": mover_ventana, "monitores": monitores, "reproduciendo": reproduciendo,
    "cambiar_pestana": _wrap(st.cambiar_pestana), "cerrar_pestana": _wrap(st.cerrar_pestana),
    "anclar": anclar, "desanclar": desanclar, "mover_icono": mover_icono, "leer_pagina": leer_pagina,
    "borrar_dibujos": borrar_dibujos,
    "buscar_archivos": _wrap(st.buscar_archivos), "abrir_archivo": _wrap(st.abrir_archivo),
}, st.norm, comando, ver_pantalla, overrides={
    "comando": "Comando de PowerShell; si cambia algo pide confirmación; admin=si como administrador.", **SPECS_MANOS},
    privado=_privado)
