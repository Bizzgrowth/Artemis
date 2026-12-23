"""Aura's hands and eyes: the desktop through the OS's own APIs, screenshots only as a last resort.

- windows: Wnck (EWMH), the window manager's own list and controls; activation is verified
- apps: Gio.AppInfo (.desktop entries), launched the way the menu does
- taskbar: Cinnamon's D-Bus Eval into the window-list applet (pins, order, icon positions)
- buttons, fields, tabs, page links, terminal text: AT-SPI (accessibility), with exact
  screen positions; acting through accessibility actions when the app allows it,
  else XTest (xdotool) at the element's exact centre (pointer put back afterwards)
- media: MPRIS over D-Bus (which player is which browser tab); volume: pactl
- processes (/proc via ps), files (find), clipboard (GTK), shell commands (subprocess)
- ver_pantalla: one downscaled screenshot to a vision model, capped per task (last resort)
- dibujar: shapes on the overlay (overlay.py)

Threads: every tool may run off the GTK main thread (see THREAD_SAFE): Wnck/Gdk/Gtk calls go
through `st.on_main`, AT-SPI through `st.atspi` (one dedicated thread). Called on the main
thread they still work (the helpers then run inline).

Each tool returns a dict: {"text": short result for the model, "point": (x, y) optional, "ok": bool}.
"""

from __future__ import annotations

import base64
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Wnck", "3.0")
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gdk, GdkPixbuf, Gio, GLib, Gtk, Wnck  # noqa: E402

import browser_map  # noqa: E402
import sesiones_claude  # noqa: E402
import prioridad  # noqa: E402
import system_tools as st  # noqa: E402
import teclado  # noqa: E402
from system_tools import atspi, on_main  # noqa: E402
import desktop_comun as comun  # noqa: E402
from shlex import quote as shlex_quote  # noqa: E402
# P too: the late tools (navegador, medios, novedades, aura_interfaz) build their specs with desktop.P
from desktop_comun import ENV, P, R, ask_vision, buscar_archivos, gemini_key, vision_budget  # noqa: E402,F401

HERE = Path(__file__).resolve().parent

Role = Atspi.Role
INTERACTIVE = {
    Role.PUSH_BUTTON, Role.TOGGLE_BUTTON, Role.CHECK_BOX, Role.RADIO_BUTTON,
    Role.MENU_ITEM, Role.CHECK_MENU_ITEM, Role.RADIO_MENU_ITEM, Role.MENU,
    Role.LINK, Role.ENTRY, Role.PASSWORD_TEXT, Role.TEXT, Role.COMBO_BOX,
    Role.LIST_ITEM, Role.PAGE_TAB, Role.SLIDER, Role.SPIN_BUTTON,
    Role.TABLE_CELL, Role.TREE_ITEM, Role.ICON, Role.TERMINAL,
    Role.DOCUMENT_TEXT, Role.EDITBAR,
}
CONTEXT = {Role.HEADING, Role.DIALOG, Role.ALERT, Role.STATUS_BAR}
LEAFY = {Role.PUSH_BUTTON, Role.LINK, Role.ENTRY, Role.MENU_ITEM, Role.PAGE_TAB, Role.TERMINAL}
DOCS = {Role.DOCUMENT_WEB, Role.DOCUMENT_FRAME}
DE_MENU = {Role.MENU_ITEM, Role.CHECK_MENU_ITEM, Role.RADIO_MENU_ITEM, Role.MENU, Role.SEPARATOR, Role.POPUP_MENU}
MARCABLES = {Role.CHECK_BOX, Role.TOGGLE_BUTTON, Role.RADIO_BUTTON, Role.CHECK_MENU_ITEM, Role.RADIO_MENU_ITEM,
             Role.SWITCH} if hasattr(Role, "SWITCH") else {Role.CHECK_BOX, Role.TOGGLE_BUTTON, Role.RADIO_BUTTON,
                                                           Role.CHECK_MENU_ITEM, Role.RADIO_MENU_ITEM}
INTERACTIVE |= MARCABLES
CON_VALOR = {Role.SLIDER, Role.SPIN_BUTTON, Role.SCROLL_BAR, Role.PROGRESS_BAR, Role.DIAL}
LISTAS = {Role.LIST, Role.LIST_BOX, Role.TABLE, Role.TREE, Role.TREE_TABLE}
FILAS = {Role.LIST_ITEM, Role.TABLE_ROW, Role.TREE_ITEM}
ROTULOS = {Role.LABEL, Role.STATIC, Role.HEADING, Role.CAPTION}
# controls worth listing even when the app gives them no name: they are told by what is next to them
SIN_NOMBRE = MARCABLES | {Role.PUSH_BUTTON, Role.COMBO_BOX, Role.SLIDER, Role.SPIN_BUTTON, Role.LIST_ITEM,
                          Role.TREE_ITEM, Role.LINK, Role.ENTRY, Role.TEXT, Role.PASSWORD_TEXT}
LIENZOS = {Role.DRAWING_AREA, Role.CANVAS, Role.PANEL, Role.FILLER, Role.UNKNOWN, Role.IMAGE, Role.ICON,
           Role.LAYERED_PANE, Role.VIEWPORT, Role.SECTION, Role.HTML_CONTAINER}
PRESS_ACTIONS = ("click", "press", "activate", "jump", "toggle", "open", "select", "switch")
ELEGIBLES = {Role.TABLE_CELL, Role.LIST_ITEM, Role.TREE_ITEM, Role.ICON, Role.TABLE_ROW}  # one click selects, two open
TEXT_ROLES = {Role.TERMINAL, Role.DOCUMENT_TEXT, Role.TEXT, Role.PARAGRAPH, Role.HEADING, Role.LABEL,
              Role.STATIC, Role.LINK, Role.LIST_ITEM, Role.TABLE_CELL, Role.ENTRY, Role.SECTION}
NAMED_TEXT = {Role.LABEL, Role.STATIC, Role.HEADING, Role.LINK, Role.LIST_ITEM, Role.TABLE_CELL, Role.PARAGRAPH}
WALK_DEADLINE = 2.5  # seconds per AT-SPI walk
_CHROME_NAMES = {"minimizar", "maximizar", "restaurar", "cerrar", "minimize", "maximize", "restore",
                 "close", "close window", "minimize window", "maximize window"}
REOPEN_A11Y = (" Esta app (Chromium/Electron) se abrió sin accesibilidad: así no publica botones ni texto y solo "
               "quedan capturas. Reábrela tú: ventana accion=cerrar y luego abrir_app, que la abre con "
               "accesibilidad; después elementos/leer funcionan. No copies con ctrl+a/ctrl+c ni adivines "
               "coordenadas antes.")
STALE_S = 30  # element ids older than this are re-validated before use

ROLE_ES = {
    Role.PUSH_BUTTON: "botón", Role.TOGGLE_BUTTON: "interruptor", Role.CHECK_BOX: "casilla",
    Role.RADIO_BUTTON: "opción", Role.MENU_ITEM: "menú", Role.MENU: "menú",
    Role.LINK: "enlace", Role.ENTRY: "campo", Role.PASSWORD_TEXT: "contraseña",
    Role.TEXT: "texto", Role.COMBO_BOX: "desplegable", Role.LIST_ITEM: "elemento",
    Role.PAGE_TAB: "pestaña", Role.SLIDER: "deslizador", Role.HEADING: "título",
    Role.TABLE_CELL: "celda", Role.TREE_ITEM: "elemento", Role.ICON: "icono",
    Role.TERMINAL: "terminal", Role.DOCUMENT_TEXT: "documento", Role.DIALOG: "diálogo",
    Role.ALERT: "alerta", Role.SPIN_BUTTON: "número", Role.CHECK_MENU_ITEM: "menú",
    Role.RADIO_MENU_ITEM: "menú", Role.STATUS_BAR: "estado", Role.EDITBAR: "campo",
    **({Role.SWITCH: "interruptor"} if hasattr(Role, "SWITCH") else {}),
}

# ------------------------------------------------------------------ state
_lock = threading.RLock()
_elements: dict[int, dict] = {}  # id -> {acc, role, name, xid, pid, geom, browser, t}
_ids: dict = {}  # accessible -> its id
_next_id = 1
_target_xid = 0  # the window the conversation is about
_window_fs: set[int] = set()  # windows WE put in window fullscreen (F11-like), not video fullscreen
_boxes: dict[int, tuple] = {}  # ver_pantalla boxes: n -> (x, y, w, h, label)
_shots: list[dict] = []  # the last captures: whose window each point belonged to (see _shot_of)
SHOT_S = 180
OCR_FRESH_S = 8  # a text read this recently is pressed where it was; older ones are looked for again


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "si", "sí", "yes")


# ------------------------------------------------------------------ windows (main-thread parts)
def set_target(w) -> None:
    """The window being worked on (a Wnck.Window or an xid)."""
    global _target_xid
    if w is None:
        return
    _target_xid = w if isinstance(w, int) else w.get_xid()


def target() -> Wnck.Window | None:
    """Main thread: the window being worked on: the last one a tool touched, else the active one."""
    if _target_xid:
        w = st.by_xid(_target_xid)
        if w is not None:
            return w
    w = st._screen().get_active_window()
    return w if w is not None and w.get_pid() != os.getpid() else None


def wdesc(w: Wnck.Window) -> str:
    """Main thread. Says what KIND of window it is: a browser (and its active tab), a terminal or a desktop app,
    so a web page about X is never mistaken for the app X."""
    flags = []
    if w.is_minimized():
        flags.append("minimizada")
    if w.is_fullscreen():
        flags.append("pantalla completa")
    elif w.is_maximized():
        flags.append("maximizada")
    pid, title = w.get_pid(), w.get_name() or ""
    proc = st.proc_name(pid)
    ids = f"[{proc} pid {pid}, xid {w.get_xid():#x}]"
    if st.is_browser_proc(pid):
        cls, b = w.get_class_group_name() or proc, browser_map._info.get(w.get_xid()) or {}
        n = f" (de {b['n']})" if (b.get("n") or 0) > 1 else ""
        if b.get("priv"):  # the title of a private one only when it is what he is looking at
            act = st._screen().get_active_window()
            on = act is not None and act.get_xid() == w.get_xid()
            head = f"navegador {cls}, ventana PRIVADA" + (f" con la pestaña web «{st.strip_browser(title)}»" if on else "") + f"{n} {ids}"
        else:
            head = f"navegador {cls} con la pestaña web «{st.strip_browser(title)}»{n} {ids}"
    elif st.is_terminal(w):
        head = f"terminal «{title}»{sesiones_claude.describir(title)} {ids}"
    else:
        app = st.window_app(w)
        if not app or app == title:
            app = w.get_class_group_name() or proc
        head = f"app de escritorio {app} «{title}» {ids}"
    return head + (f" ({', '.join(flags)})" if flags else "")


def _info(w: Wnck.Window) -> dict:
    """Main thread: everything the tools need from a window, as plain data."""
    return {"xid": w.get_xid(), "pid": w.get_pid(), "title": w.get_name() or "", "desc": wdesc(w),
            "geom": tuple(w.get_geometry()), "client": tuple(w.get_client_window_geometry()),
            "fs": w.is_fullscreen(), "max": w.is_maximized(), "min": w.is_minimized(),
            "browser": st.is_browser_proc(w.get_pid()), "terminal": st.is_terminal(w),
            "dialog": w.get_window_type() == Wnck.WindowType.DIALOG}


def snapshot() -> str:
    """What is on the desktop right now, in a few lines, for every turn (any thread)."""

    def main():
        act = st._screen().get_active_window()
        lines = ["Ventanas abiertas (la primera es la de delante):"]
        wins = sorted(st.windows(), key=lambda w: 0 if act is not None and w.get_xid() == act.get_xid() else 1)
        for i, w in enumerate(wins[:14], 1):
            lines.append(f"{i}. {wdesc(w)}")
        t = target()
        if t is not None and (act is None or t.get_xid() != act.get_xid()):
            lines.append(f"Ventana en la que estábamos trabajando: {wdesc(t)}")
        nav = browser_map.resumen()
        return "\n".join(lines + [nav] * bool(nav))

    return on_main(main)


def _parse_xid(v) -> int:
    s = str(v or "").strip().lower()
    try:
        return int(s, 16) if s.startswith("0x") else int(s) if s.isdigit() else 0
    except ValueError:
        return 0


def _resolve(a: dict, named_only: bool = False) -> tuple[dict | None, str]:
    """The window a tool is about: xid > ventana/nombre (never a guess when several match) > the working one."""

    def main():
        xid = _parse_xid(a.get("xid"))
        v = str(a.get("ventana") or "").strip().lower()
        if not xid and re.fullmatch(r"(xid\s*)?0x[0-9a-f]+", v):  # ventana="0x4a00004": the snapshot's xid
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
            info["sure"] = fuzzy  # 1.0 = every word of the name matched; less = partial or sound-alike
            return info, ""
        if named_only:
            return None, "Dime en qué ventana (ventana=nombre o xid)."
        w = target()
        return (_info(w), "") if w else (None, "No hay ventana de trabajo. " + snapshot())

    return on_main(main)


def _alive(xid: int) -> dict | None:
    return on_main(lambda: (lambda w: _info(w) if w else None)(st.by_xid(xid)))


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
    return R(f"Delante: {info['desc']}" if ok else f"No pude poner delante {info['desc']}.", ok,
             point=(cx + cw // 2, cy + ch // 2))


def _monitor_rect(info: dict | None, n=None) -> tuple:
    """Main thread: workarea of monitor n (1-based) or of the monitor the window is on."""
    disp = Gdk.Display.get_default()
    if n:
        mon = disp.get_monitor(max(0, min(int(n) - 1, disp.get_n_monitors() - 1)))
    elif info is not None:
        x, y, w, h = info["geom"]
        mon = disp.get_monitor_at_point(x + w // 2, y + h // 2)
    else:
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
    r = mon.get_workarea()
    return r.x, r.y, r.width, r.height


def _place(info: dict, rect: tuple) -> bool:
    """Un-maximize, then (after the WM has done it) move/resize so the FRAME fills rect; verified."""
    xid = info["xid"]

    def unmax():
        w = st.by_xid(xid)
        if w is None:
            return False
        if w.is_minimized():
            w.unminimize(st.xtime())
        w.set_fullscreen(False)
        w.unmaximize()
        return True

    if not on_main(unmax):
        return False
    _wait_state(xid, lambda i: not i["max"] and not i["fs"], 0.6)
    time.sleep(0.15)  # the WM applies the un-maximize asynchronously; geometry set too early is dropped
    x, y, w, h = rect

    def setgeo():
        win = st.by_xid(xid)
        if win is None:
            return False
        fx, fy, fw, fh = win.get_geometry()
        cx, cy, cw, ch = win.get_client_window_geometry()
        dw, dh = max(0, fw - cw), max(0, fh - ch)  # decorations
        mask = (Wnck.WindowMoveResizeMask.X | Wnck.WindowMoveResizeMask.Y | Wnck.WindowMoveResizeMask.WIDTH
                | Wnck.WindowMoveResizeMask.HEIGHT)
        win.set_geometry(Wnck.WindowGravity.NORTHWEST, mask, x, y, max(50, w - dw), max(50, h - dh))
        return True

    for _ in range(2):
        if not on_main(setgeo):
            return False
        got = _wait_state(xid, lambda i: abs(i["geom"][0] - x) < 40 and abs(i["geom"][1] - y) < 40
                          and abs(i["geom"][2] - w) < 60, 0.8)
        if got and abs(got["geom"][0] - x) < 40 and abs(got["geom"][1] - y) < 40 and abs(got["geom"][2] - w) < 60:
            return True
        time.sleep(0.15)
    return False


def ventana(a: dict) -> dict:
    """The WINDOW: maximizar, minimizar, restaurar, pantalla_completa (window, F11-like), salir_pantalla_completa,
    cerrar, mitad_izquierda, mitad_derecha, siempre_encima."""
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    act = (a.get("accion") or "").lower().strip().replace(" ", "_")
    xid = info["xid"]
    set_target(xid)

    def do(fn):
        return on_main(lambda: (lambda w: fn(w) if w else None)(st.by_xid(xid)))

    if act in ("pantalla_completa", "fullscreen") and info["browser"] and not _yes(a.get("ventana_sola")):
        import aura_browser  # noqa: PLC0415
        if (est := aura_browser.video(xid)).startswith(("vídeo: sonando", "vídeo: reproduciendo")):  # what he is watching, not the frame around it (a series)
            if "pantalla completa" in est:
                return R(f"El vídeo ya estaba a pantalla completa ({info['desc']}).")
            return pantalla_completa_video({"ventana": hex(xid)})
    if act in ("maximizar", "maximize"):
        if info["max"] and not info["min"]:
            return R(f"Ya estaba maximizada: {info['desc']}")
        do(lambda w: (w.unminimize(st.xtime()), w.maximize()))
        got = _wait_state(xid, lambda i: i["max"])
        ok = bool(got and got["max"])
    elif act in ("minimizar", "minimize"):
        do(lambda w: w.minimize())
        got = _wait_state(xid, lambda i: i["min"])
        ok = bool(got and got["min"])
    elif act in ("restaurar", "restore"):
        do(lambda w: (w.unminimize(st.xtime()), w.unmaximize(), w.set_fullscreen(False)))
        _window_fs.discard(xid)
        got = _wait_state(xid, lambda i: not i["min"] and not i["max"] and not i["fs"])
        ok = bool(got and not got["min"] and not got["fs"]) and st.activate_verified(xid)
    elif act in ("pantalla_completa", "fullscreen"):
        if info["fs"]:
            return R(f"Ya estaba a pantalla completa (no la conmuté): {info['desc']}")
        st.activate_verified(xid)
        do(lambda w: w.set_fullscreen(True))
        got = _wait_state(xid, lambda i: i["fs"])
        ok = bool(got and got["fs"])
        if ok:
            _window_fs.add(xid)
    elif act in ("salir_pantalla_completa", "salir"):
        if not info["fs"]:
            return R(f"No estaba a pantalla completa: {info['desc']}")
        do(lambda w: w.set_fullscreen(False))
        got = _wait_state(xid, lambda i: not i["fs"])
        ok = bool(got and not got["fs"])
        _window_fs.discard(xid)
    elif act in ("cerrar", "close"):
        if info.get("sure", 1.0) < st.EXACT_MIN:
            return R(f"Ninguna ventana se llama exactamente «{a.get('ventana') or a.get('nombre')}»; la más parecida es "
                     f"{info['desc']}. No la cerré: confírmalo con su nombre exacto o xid.", False)
        import reabrir  # noqa: PLC0415
        reabrir.antes(info)
        do(lambda w: w.close(st.xtime()))
        gone = _wait_state(xid, lambda i: False, 0.8) is None
        return R(f"Cerrada: {info['desc']}.") if gone else _cerrando(info, 2.5)
    elif act in ("mitad_izquierda", "mitad_derecha"):
        mx, my, mw, mh = on_main(_monitor_rect, info)
        x = mx if act == "mitad_izquierda" else mx + mw // 2
        ok = _place(info, (x, my, mw // 2, mh))
        got = _alive(xid)
    elif act in ("siempre_encima",):
        do(lambda w: w.make_above())
        got = _wait_state(xid, lambda i: True, 0)
        ok = True
    else:
        return R(f"Acción de ventana desconocida: {act}", False)
    desc = (got or info)["desc"] if act != "cerrar" else info["desc"]
    return R(f"Hecho ({act}): {desc}" if ok else f"Lo pedí ({act}) pero no se aplicó: {desc}", ok)


def monitores(_a: dict) -> dict:
    def main():
        disp = Gdk.Display.get_default()
        rows = []
        for i in range(disp.get_n_monitors()):
            m = disp.get_monitor(i)
            g, wa = m.get_geometry(), m.get_workarea()
            rows.append(f"{i + 1}. {m.get_manufacturer() or ''} {m.get_model() or ''}".strip()
                        + f": {g.width}x{g.height} en ({g.x},{g.y}), escala {m.get_scale_factor()}, área útil "
                          f"{wa.width}x{wa.height} en ({wa.x},{wa.y})" + (" (principal)" if m.is_primary() else ""))
        return "\n".join(rows)

    return R("Monitores:\n" + on_main(main))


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
    mx, my, mw, mh = on_main(_monitor_rect, info, a.get("monitor"))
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
    ok = _place(info, rect)
    got = _alive(info["xid"]) or info
    return R(f"Moví {got['desc']} a {pos} ({rect[2]}x{rect[3]} en {rect[0]},{rect[1]})." if ok else
             f"Pedí mover {got['desc']}, pero no quedó donde debía.", ok)


# ------------------------------------------------------------------ taskbar (Cinnamon)
def _cinnamon(js: str):
    try:
        out = subprocess.run(
            ["gdbus", "call", "--session", "--dest", "org.Cinnamon", "--object-path", "/org/Cinnamon",
             "--method", "org.Cinnamon.Eval", js], capture_output=True, text=True, timeout=4).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.match(r"^\((true|false), '(.*)'\)$", out, re.S)
    if not m or m.group(1) != "true":
        return None
    raw = m.group(2).encode().decode("unicode_escape").encode("latin-1").decode("utf-8")
    try:
        val = json.loads(raw)
        return json.loads(val) if isinstance(val, str) else val
    except ValueError:
        return raw


GWL = ("(function(){let a=imports.ui.appletManager.getRunningInstancesForUuid('grouped-window-list@cinnamon.org')[0];"
       "if(!a)return JSON.stringify(null);%s})()")


def _taskbar() -> list[dict] | None:
    js = GWL % ("let ws=a.workspaces[global.workspace_manager.get_active_workspace_index()]||a.workspaces[0];"
                "let o=[];for(let g of ws.appGroups){let [x,y]=g.actor.get_transformed_position();"
                "let [w,h]=g.actor.get_transformed_size();let s=g.groupState;o.push({id:s.appId,"
                "name:s.app?s.app.get_name():s.appId,x:Math.round(x),y:Math.round(y),w:Math.round(w),"
                "h:Math.round(h),pinned:!!s.isFavoriteApp,windows:(s.metaWindows||[]).map(m=>m.get_title())});}"
                "return JSON.stringify(o);")
    v = _cinnamon(js)
    return v if isinstance(v, list) else None


def barra_tareas(_a: dict) -> dict:
    items = _taskbar()
    if items is None:
        return R("No pude leer la barra de tareas (solo funciona en Cinnamon por ahora).", False)
    rows = []
    for i, it in enumerate(items, 1):
        state = "anclada" if it["pinned"] else "no anclada"
        wins = f", {len(it['windows'])} ventana(s): " + "; ".join(f"«{t}»" for t in it["windows"][:3]) if it[
            "windows"] else ", cerrada"
        rows.append(f"{i}. {it['name']} ({state}{wins})")
    return R("Barra de tareas (escritorio actual), de izquierda a derecha:\n" + "\n".join(rows))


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
        # the name inside a longer phrase («Brave Web Browser en la barra de tareas», 20/12: it fell
        # through to the maximised window and marked the whole screen): the longest name the phrase contains
        # (or one of its words: «icono de Brave en la barra» → «Brave Web Browser», 12:37). The item whose words
        # the phrase holds most; a word two items share (e.g. «Web») decides nothing.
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


def anclar(a: dict) -> dict:
    app = st.find_app(a.get("app", ""))
    if app is None:
        return R(f"No encontré la app «{a.get('app', '')}».", False)
    pos = a.get("posicion")
    pos = int(pos) - 1 if str(pos or "").strip().lstrip("-").isdigit() else -1
    js = GWL % (f"let ok=a.pinnedFavorites.addFavorite({{appId:{json.dumps(app.get_id())},pos:{pos}}});"
                "return JSON.stringify(!!ok);")
    _cinnamon(js)
    it, _, _sim = _taskbar_item(app.get_name())
    ok = bool(it and it["pinned"])
    return R(f"Anclé {app.get_name()} a la barra de tareas." if ok else f"No pude anclar {app.get_name()}.", ok)


def desanclar(a: dict) -> dict:
    it, _, _sim = _taskbar_item(a.get("app", ""), st.EXACT_MIN)
    if it is None or not it["pinned"]:
        return R(f"«{a.get('app', '')}» no está anclada en la barra de tareas.", False)
    js = GWL % f"a.pinnedFavorites.removeFavorite({json.dumps(it['id'])});return JSON.stringify(true);"
    res = _cinnamon(js)
    after = next((x for x in (_taskbar() or []) if x["id"] == it["id"]), None)
    ok = res is not None and (after is None or not after["pinned"])
    return R(f"Quité {it['name']} de la barra de tareas." if ok else f"No pude quitar {it['name']}.", ok)


def mover_icono(a: dict) -> dict:
    it, items, _sim = _taskbar_item(a.get("app", ""))
    if it is None or not it["pinned"]:
        return R(f"«{a.get('app', '')}» no está anclada en la barra de tareas.", False)
    try:
        pos = max(1, min(int(a.get("posicion") or 1), len(items)))
    except ValueError:
        return R("La posición debe ser un número.", False)
    js = GWL % (f"a.pinnedFavorites.moveFavoriteToPos({{appId:{json.dumps(it['id'])},pos:{pos - 1}}});"
                "return JSON.stringify(true);")
    res = _cinnamon(js)
    after = [x["id"] for x in (_taskbar() or [])]
    ok = res is not None and it["id"] in after and after.index(it["id"]) == pos - 1
    return R(f"Moví {it['name']} a la posición {pos}." if ok else
             f"Lo intenté, pero {it['name']} está en la posición "
             f"{after.index(it['id']) + 1 if it['id'] in after else '?'}.", ok)


# ------------------------------------------------------------------ AT-SPI (all of this runs on st.atspi's thread)
def _children(node, cap: int = 500) -> list:
    try:
        n = node.get_child_count()
    except GLib.Error:
        return []
    out = []
    for j in range(min(n, cap)):
        try:
            c = node.get_child_at_index(j)
        except GLib.Error:
            c = None
        if c is not None:
            out.append(c)
    return out


def _app_of(pid: int):
    """One process can publish two apps (a Qt program with the GTK theme): the one that has windows."""
    first = None
    for acc in _children(Atspi.get_desktop(0), 400):
        try:
            if acc.get_process_id() == pid:
                if acc.get_child_count() > 0:
                    return acc
                acc.clear_cache()  # maybe remembered from before it opened its window
                if acc.get_child_count() > 0:
                    return acc
                first = first or acc
        except GLib.Error:
            continue
    return first


def _ext(acc) -> tuple:
    try:
        e = acc.get_extents(Atspi.CoordType.SCREEN)
        return e.x, e.y, e.width, e.height
    except GLib.Error:
        return 0, 0, 0, 0


def _frame_of(app, info: dict):
    """The accessible top-level frame that is this window: by geometry (several windows can share one
    process, e.g. gnome-terminal), title as tie-break."""
    twin = browser_map.marco(app, info) if info.get("browser") else None  # two windows, same title and place
    if twin is not None:
        return twin
    best, bscore = None, None
    gx, gy, gw, gh = info["geom"]
    cx, cy, cw, ch = info["client"]
    title = info["title"]
    for f in _children(app, 60):
        try:
            name = f.get_name() or ""
            states = f.get_state_set()
        except GLib.Error:
            continue
        x, y, w, h = _ext(f)
        d = min(abs(x - gx) + abs(y - gy) + abs(w - gw) + abs(h - gh),
                abs(x - cx) + abs(y - cy) + abs(w - cw) + abs(h - ch)) if w > 0 else 10000
        score = d + (0 if name and (name == title or name in title or title in name) else 300) \
            + (0 if states.contains(Atspi.StateType.SHOWING) else 500)
        if bscore is None or score < bscore:
            best, bscore = f, score
    return best


def _name(acc) -> str:
    try:
        n = (acc.get_name() or "").strip()
        if not n:
            n = (acc.get_description() or "").strip()
    except GLib.Error:
        n = ""
    return re.sub(r"\s+", " ", n)[:80]


LABELLED = (Role.COMBO_BOX, Role.ENTRY, Role.TEXT, Role.PASSWORD_TEXT, Role.SPIN_BUTTON, Role.SLIDER)


def _labelled_by(acc) -> str:
    """The name of the visible label tied to a control (LABELLED_BY: a form's «Ciudad» before its box)."""
    try:
        for rel in acc.get_relation_set() or []:
            if rel.get_relation_type() != Atspi.RelationType.LABELLED_BY:
                continue
            for k in range(rel.get_n_targets()):
                t = rel.get_target(k)
                n = _name(t) if t is not None else ""
                if n:
                    return n.rstrip(":").strip()
    except GLib.Error:
        pass
    return ""


def _label(acc, role) -> str:
    """The name to show for an element. A drop-down (Qt on Linux names it after its current text: «Bogotá») or a
    field without a name takes the label tied to it («Ciudad»); its value is shown apart (_value)."""
    name = _name(acc)
    if role not in LABELLED or (name and role != Role.COMBO_BOX):
        return name
    return _labelled_by(acc) or name


def _text(acc, limit: int = 1500) -> str:
    try:
        if "Text" not in acc.get_interfaces():
            return ""
        n = Atspi.Text.get_character_count(acc)
        return Atspi.Text.get_text(acc, 0, min(n, limit)) or ""
    except GLib.Error:
        return ""


def _value(acc, role) -> str:
    if role == Role.TEXT:  # Qt's line edits are TEXT: their value when editable, like an ENTRY
        s = _states(acc)
        if s is None or not s.contains(Atspi.StateType.EDITABLE):
            return ""
    elif role not in (Role.ENTRY, Role.PASSWORD_TEXT, Role.COMBO_BOX, Role.SPIN_BUTTON, Role.EDITBAR):
        return ""
    if role == Role.PASSWORD_TEXT:
        return "••••"
    v = _text(acc, 60).replace("\ufffc", "").strip()
    if not v and role == Role.COMBO_BOX:  # its current choice is its accessible name (Qt, GTK)
        v = _name(acc) if _label(acc, role) != _name(acc) else ""
    return v


def _role(acc):
    try:
        return acc.get_role()
    except GLib.Error:
        return None


def _states(acc):
    try:
        return acc.get_state_set()
    except GLib.Error:
        return None


def _register(acc, role, name: str, info: dict) -> int:
    global _next_id
    with _lock:
        n = _ids.get(acc) if acc is not None else None  # the same control keeps its id between looks
        if n is None or n not in _elements or _elements[n]["role"] != role:
            n = _next_id
            _next_id += 1
        _elements[n] = {**(_datos.pop(acc, None) or {}), "acc": acc, "role": role, "name": name, "xid": info["xid"], "pid": info["pid"],
                        "geom": info["geom"], "client": info["client"], "title": info["title"],
                        "browser": info["browser"], "terminal": info["terminal"], "t": time.monotonic()}
        if acc is not None:
            _ids[acc] = n
        for k in [k for k in _elements if k < _next_id - 1500]:
            _ids.pop(_elements.pop(k)["acc"], None)
    return n


def _element(a: dict, key: str = "id") -> tuple[int, dict | None, str]:
    try:
        n = int(str(a.get(key, "")).strip("[]# "))
    except ValueError:
        return 0, None, f"«{a.get(key)}» no es un id de elemento."
    with _lock:
        rec = _elements.get(n)
    if rec is None:
        return n, None, f"El id [{n}] no existe: vuelve a llamar a elementos."
    return n, rec, ""


def _valid(rec: dict):
    """The element's accessible if it is still there and showing; else re-found by role+name in its
    window; else None (AT-SPI thread)."""
    acc = rec["acc"]
    if acc is None:
        return None  # a text read from the window's picture: _ocr_place knows where it is
    s = _states(acc)
    try:
        good = (s is not None and not s.contains(Atspi.StateType.DEFUNCT) and acc.get_role() == rec["role"]
                and (s.contains(Atspi.StateType.SHOWING) or rec["browser"] or rec.get("lejos")))  # web: off-screen is fine
    except GLib.Error:
        good = False
<<<<<<< nuestro
    if good and (time.monotonic() - rec["t"] < STALE_S or _label(acc, rec["role"]) == rec["name"]):
=======
    if good and (time.monotonic() - rec["t"] < STALE_S or _name(acc) == rec.get("raw", rec["name"])):
>>>>>>> linux
        return acc
    if not rec["name"]:
        return None
    app = _app_of(rec["pid"])
    frame = _frame_of(app, rec) if app is not None else None
    if frame is None:
        return None
    t0, stack, seen, same = time.monotonic(), [(frame, None)], 0, []
    while stack and seen < 5000 and time.monotonic() - t0 < 1.5:
        node, row = stack.pop()
        seen += 1
        try:
            role = node.get_role()
            s = node.get_state_set()
        except GLib.Error:
            continue
        if not s.contains(Atspi.StateType.SHOWING) and role not in (Role.FRAME, Role.APPLICATION) \
                and not rec["browser"]:
            continue
<<<<<<< nuestro
        if role == rec["role"] and _label(node, role) == rec["name"]:
            rec["acc"], rec["t"] = node, time.monotonic()
            return node
        stack.extend(reversed(_children(node)))
    return None
=======
        if role == rec["role"] and _name(node) == rec.get("raw", rec["name"]):
            same.append((node, row))
            if rec["browser"]:
                break
        row = node if role in FILAS else row
        stack.extend((c, row) for c in reversed(_children(node)))
    # repeated names (a «Borrar» in every row): only the one of the same row, never another
    if rec.get("fila"):
        same = [(n, r) for n, r in same if r is not None and _texto_fila(r, rec["name"]) == rec["fila"]]
    if len(same) > 1 or (len(same) == 1 and not rec.get("raw", "x")):
        x0, y0 = rec.get("rect", (0, 0))[:2]
        near = sorted(same, key=lambda p: abs(_ext(p[0])[0] - x0) + abs(_ext(p[0])[1] - y0))
        same = near[:1] if rec.get("rect") and abs(_ext(near[0][0])[0] - x0) + abs(_ext(near[0][0])[1] - y0) < 12 else []
    if not same:
        return None
    node = same[0][0]
    rec["acc"], rec["t"] = node, time.monotonic()
    _ids[node] = next((k for k, v in _elements.items() if v is rec), 0)
    return node


# ------------------------------------------------------------------ what a control is called, says and belongs to
def _valor(acc, role) -> str:
    """What it holds now: a field's text, a slider's number. A password never."""
    if role in CON_VALOR:
        try:
            v = Atspi.Value.get_current_value(acc) if "Value" in acc.get_interfaces() else None
        except GLib.Error:
            v = None
        if v is not None:
            return f"{v:g}"
    if role in (Role.TEXT, Role.DOCUMENT_TEXT, Role.PARAGRAPH):
        return _text(acc, 200).replace("\ufffc", "").strip()
    return _value(acc, role)


def _rotulo(acc, role) -> str:
    """Its name; else the label tied to it, its placeholder, or (a row) the text inside it."""
    try:
        n = re.sub(r"\s+", " ", (acc.get_name() or "").strip())[:80]
    except GLib.Error:
        return ""
    if n:
        return n
    n = (_elements.get(_ids.get(acc, 0)) or {}).get("name")
    if n:
        return n
    try:
        for rel in acc.get_relation_set() or []:
            if rel.get_relation_type() == Atspi.RelationType.LABELLED_BY and rel.get_n_targets():
                n = _name(rel.get_target(0))
                if n:
                    return n.rstrip(": ")
        at = acc.get_attributes() or {}
        n = _name(acc) or at.get("placeholder-text") or at.get("tooltip-text") or ""
    except GLib.Error:
        n = ""
    return n[:80] or (_texto_fila(acc) if role in FILAS or role == Role.TABLE_CELL else "")
>>>>>>> linux


def _texto_fila(row, own: str = "") -> str:
    """The first texts inside a row: what tells it from the others."""
    out, stack, seen = [], list(reversed(_children(row, 30))), 0
    if own and (n := _name(row)):
        return n
    while stack and seen < 40 and len(out) < 2:
        node = stack.pop()
        seen += 1
        r = _role(node)
        if r in ROTULOS or r in (Role.TEXT, Role.TABLE_CELL, Role.LINK, Role.PARAGRAPH):
            t = _name(node) or _text(node, 80).replace("\ufffc", "").strip()
            if t and t != own and t not in out:
                out.append(t)
        if r not in LEAFY:
            stack.extend(reversed(_children(node, 30)))
    return " · ".join(out)[:80]


def _opciones(combo) -> list:
    """The choices of a drop-down, open or not: [(accessible, name)]."""
    out, stack, seen = [], [combo], 0
    while stack and seen < 300:
        node = stack.pop()
        seen += 1
        r = _role(node)
        if r in (Role.MENU_ITEM, Role.LIST_ITEM, Role.CHECK_MENU_ITEM, Role.RADIO_MENU_ITEM) and node != combo:
            n = _rotulo(node, r)
            if n:
                out.append((node, n))
            continue
        stack.extend(reversed(_children(node, 100)))
    return out


def _donde(rect, info: dict) -> str:
    """Part of the window, in words: how he would point at a control that has no name."""
    gx, gy, gw, gh = info["geom"]
    cx, cy = (rect[0] + rect[2] / 2 - gx) / max(1, gw), (rect[1] + rect[3] / 2 - gy) / max(1, gh)
    v = "arriba" if cy < 0.33 else "abajo" if cy > 0.67 else ""
    h = "a la izquierda" if cx < 0.33 else "a la derecha" if cx > 0.67 else ""
    return " ".join(x for x in (v, h) if x) or "en el centro"


def _vecino(rect, labels: list, line: bool = False) -> str:
    """The text beside it (same line first, then just above)."""
    x, y, w, h = rect
    best = None
    for t, (lx, ly, lw, lh) in labels:
        same = ly < y + h and ly + lh > y
        if same:
            d = min(abs(x - lx - lw), abs(lx - x - w)) + (0 if lx < x else 40)
        elif not line and ly + lh <= y and y - ly - lh < 40 and lx < x + w and lx + lw > x:
            d = 60 + y - ly - lh
        else:
            continue
        if d < 500 and (best is None or d < best[0]):
            best = (d, t)
    return best[1] if best else ""


def _inter(a, b) -> tuple:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    return x0, y0, max(0, min(a[0] + a[2], b[0] + b[2]) - x0), max(0, min(a[1] + a[3], b[1] + b[3]) - y0)


def _extras(node, role, states, info: dict) -> list[str]:
    """What else to know before choosing it."""
    S, out = Atspi.StateType, []
    v = _valor(node, role) if role in CON_VALOR else _value(node, role)
    if role == Role.SLIDER:
        try:
            v = f"{v} de {Atspi.Value.get_minimum_value(node):g} a {Atspi.Value.get_maximum_value(node):g}"
        except GLib.Error:
            pass
    if role == Role.COMBO_BOX and not info["browser"]:
        ops = [n for _a, n in _opciones(node)]
        if ops:
            out.append("opciones: " + ", ".join(ops[:8]) + (f"… ({len(ops)})" if len(ops) > 8 else ""))
        if v == _name(node):
            v = ""
    if role in (Role.TEXT, Role.TABLE_CELL) and not info["browser"]:
        v = _text(node, 60).replace("\ufffc", "").strip()
    if v and v != _name(node):
        out.append(f"valor «{v}»")
    if states.contains(S.FOCUSED):
        out.append("enfocado")
    if states.contains(S.SELECTED) or states.contains(S.CHECKED):
        out.append("marcado")
    elif role in MARCABLES and not info["browser"] and (role != Role.TOGGLE_BUTTON or states.contains(S.CHECKABLE)):
        out.append("sin marcar")
    if role in (Role.TREE_ITEM, Role.TABLE_CELL, Role.LIST_ITEM) and states.contains(S.EXPANDABLE):
        out.append("desplegado" if states.contains(S.EXPANDED) else "plegado: como=marcar lo despliega")
    if not states.contains(S.ENABLED) and role != Role.HEADING and (states.contains(S.SHOWING) or role != Role.ICON):
        out.append("desactivado")
    return out


def _walk_items(root, info: dict, q: str, limit: int, deadline: float, skip_docs: bool, docs: list,
                mas: dict | None = None) -> list:
    """Interactive/context elements under root that are on screen inside the window: (node, role, name, extra).
    Outside a browser it also names what has no name, tells repeated names apart and (in `mas`) counts the lists and
    finds the areas the app draws by itself."""
    out, stack, seen, direct = [], [(root, None, tuple(info["geom"]))], 0, 0
    rich, labels, says, dup = not info["browser"], [], [], {}
    mas = {} if mas is None else mas
    area = max(1, info["geom"][2] * info["geom"][3])
    while stack and direct < limit and len(out) < 1500 and seen < 8000 and time.monotonic() < deadline:
        node, row, clip, *open_menu = stack.pop()
        layered = len(open_menu) > 1
        open_menu = open_menu[0] if open_menu else None
        seen += 1
        try:
            role = node.get_role()
            states = node.get_state_set()
        except GLib.Error:
            continue
        if role in DOCS and skip_docs:
            if states.contains(Atspi.StateType.SHOWING):
                docs.append(node)
            continue
        lost = rich and role == Role.ICON and layered and _ext(node)[2] <= 0  # an icon view that gives no places
        shown = lost or states.contains(Atspi.StateType.SHOWING) or (rich and role in DE_MENU and open_menu is not None)
        if not shown and role not in (Role.FRAME, Role.APPLICATION, *DOCS) and not (
                q and rich and (row is not None or role in FILAS) and states.contains(Atspi.StateType.VISIBLE)):
            continue  # (with a filter, the rows of a list scrolled out of view are looked at too)
        kids = None
        if role in INTERACTIVE or role in CONTEXT:
<<<<<<< nuestro
            x, y, ew, eh = _ext(node)
            visible = ew > 0 and eh > 0 and x + ew > wx and y + eh > wy and x < wx + ww and y < wy + wh
            name = _label(node, role)
            if visible and (name or role in (Role.ENTRY, Role.TERMINAL, Role.DOCUMENT_TEXT, Role.TEXT,
                                             Role.PASSWORD_TEXT)):
                hay = st.norm(f"{name} {ROLE_ES.get(role, '')}")
                if not q or all(t in hay for t in q.split()):
                    extra = []
                    v = _value(node, role)
                    if v:
                        extra.append(f"valor «{v}»")
                    if states.contains(Atspi.StateType.FOCUSED):
                        extra.append("enfocado")
                    if states.contains(Atspi.StateType.SELECTED) or states.contains(Atspi.StateType.CHECKED):
                        extra.append("marcado")
                    if not states.contains(Atspi.StateType.ENABLED) and role != Role.HEADING:
                        extra.append("desactivado")
                    out.append((node, role, name, extra))
            if role in LEAFY:
=======
            rect = _ext(node)
            on = rect[2] > 0 and rect[3] > 0
            part = _inter(rect, clip)
            visible = lost or shown and on and part[2] > 0 and part[3] > 0 or (open_menu is not None and on)
            away = rich and not visible and (on or not shown)
            name = _name(node)
            if role in (Role.DIALOG, Role.ALERT) and node == root:
                name = ""  # the window itself: already said
            elif rich and name and role not in LEAFY and not (node.get_name() or "").strip():
                name = _rotulo(node, role)  # its label before its long description
            if rich and role in CON_VALOR and re.fullmatch(r"-?[\d.,]+ ?%?", name):
                name = ""  # its value, not what it is
            if (visible or (away and q)) and (name or (rich and (role in SIN_NOMBRE or role == Role.TABLE_CELL)) or role in (
                    Role.ENTRY, Role.TERMINAL, Role.DOCUMENT_TEXT, Role.TEXT, Role.PASSWORD_TEXT)):
                hit = not q or all(t in st.norm(f"{name} {ROLE_ES.get(role, '')}") for t in q.split())
                twins = dup.setdefault((role, name), [])
                if rich and visible and any((o := _inter(rect, t))[2] * o[3] * 2 > rect[2] * rect[3] for t in twins):
                    hit, name = False, "·"  # some apps publish the same control twice, one over the other
                if visible:
                    twins.append(rect)
                if name != "·" and (hit or (rich and (not name or row is not None))):
                    direct += hit
                    out.append([node, role, name, states, rect, row, away])
            if role in LEAFY and not (rich and role == Role.PAGE_TAB):  # (in GTK and LibreOffice a tab holds its page)
>>>>>>> linux
                continue  # their children are labels
        elif rich and role in ROTULOS:
            t, rect = _name(node), _ext(node)
            if t and rect[2] > 0:
                labels.append((t, rect))
                if row is None:
                    says.append(t)
        elif rich and role in (Role.SCROLL_PANE, Role.VIEWPORT):
            rect = _ext(node)
            if rect[2] > 0 and rect[3] > 0:
                clip = _inter(clip, rect)
        if role == Role.COMBO_BOX and rich and not states.contains(Atspi.StateType.EXPANDED):
            continue
        big = rich and _enorme(node, role)
        kids = _celdas(node, clip) if big else _children(node)
        if big and not q:  # a sheet: what is written in it, not its empty cells
            mas["hoja"] = True
            kids = [c for c in kids if _text(c, 20).strip() or ((z := _states(c)) and z.contains(Atspi.StateType.FOCUSED))]
        if rich and role in LISTAS and kids and not big:
            total = _n_filas(node, role, len(kids))
            if total > 3:
                mas.setdefault("listas", []).append((_rotulo(node, role), total))
        if rich and not kids and role in LIENZOS:
            r = _inter(_ext(node), clip)
            if r[2] * r[3] > 0.2 * area and not _name(node) and not _text(node, 20).strip():
                mas.setdefault("lienzos", []).append(r)
        if role in FILAS:
            row = node
        layered = role == Role.LAYERED_PANE
        if layered and rich:
            stack.extend((c, row, clip, None, True) for c in reversed(kids))
            continue
        if rich and role in (Role.MENU, Role.MENU_ITEM) and states.contains(Atspi.StateType.SELECTED) and kids:
            stack.extend((c, row, clip, node) for c in reversed(kids))  # an open menu: its items, wherever they are drawn
            continue
        if rich and role == Role.MENU and open_menu is not None:
            continue  # a submenu still closed
        stack.extend((c, row, clip) for c in reversed(kids))
    named = {it[2] for it in out}
    mas["rotulos"] = [t for t in says if " " in t.strip() and t.strip(": ") not in named
                      and not t.rstrip().endswith(":")]
    if not rich:
        return [(n, r, name, _extras(n, r, s, info)) for n, r, name, s, *_ in out[:limit]]
    final, count, anon = [], {}, {}
    for it in out:
        node, role, name, states, rect, row, away = it
        if not name and role != Role.TABLE_CELL:
            name = _rotulo(node, role)
            if not name:
                near = _vecino(rect, labels)
                if role in FILAS or (role == Role.TEXT and not near):
                    if role in FILAS:
                        continue  # an empty row says nothing
                else:
                    kid = next((k for c in _children(node, 4) if (k := _name(c))), "")
                    name = near if near and role not in (Role.PUSH_BUTTON, Role.MENU) else \
                        (kid or f"sin nombre {anon.setdefault(role, []).append(1) or len(anon[role])}") + (
                            f", junto a «{near}»" if near else "") + ", " + _donde(rect, info)
            it[2] = name
        count[(role, it[2])] = count.get((role, it[2]), 0) + 1
    for node, role, name, states, rect, row, away in out:
        if not name and (role in FILAS or (role == Role.TABLE_CELL and not _casilla_de_tabla(node))):
            continue
        fila = ""
        if count.get((role, name), 0) > 1 and role not in FILAS:
            fila = _texto_fila(row, name) if row is not None else ""
        where = fila or (_vecino(rect, [x for x in labels if x[0] != name], True)
                         if count.get((role, name), 0) > 1 and name and role != Role.TABLE_CELL else "")
        if q and not all(t in st.norm(f"{name} {where} {ROLE_ES.get(role, '')}") for t in q.split()):
            continue
        tick = _casilla_de_tabla(node) if role == Role.TABLE_CELL and not name else ""
        if tick:
            name = tick
            r0 = next((it for it in reversed(final) if it[1] == role and it[2] != tick), None)
            fila = r0[2] if r0 and abs(_datos.get(r0[0], {}).get("rect", (0, -99))[1] - rect[1]) < 4 else ""
            extra = ([f"en «{fila}»"] if fila else []) + (
                ["marcado"] if states.contains(Atspi.StateType.CHECKED) else ["sin marcar"])
            if q and not all(t in st.norm(f"{name} {fila}") for t in q.split()):
                continue
            _datos[node] = {"raw": "", "fila": fila, "rect": rect, "lejos": away}
            final.append((node, role, name, extra))
            continue
        if role == Role.TABLE_CELL and not q and final and final[-1][1] == role and not mas.get("hoja"):
            k = next((i for i in range(len(final) - 1, -1, -1) if final[i][1] == role and _datos.get(final[i][0], {}).get("raw")),
                     len(final) - 1)  # (a tick between them does not start another row)
            r0 = _datos.get(final[k][0], {}).get("rect", (0, 0, 0, 0))
            if abs(r0[1] - rect[1]) < 4 and rect[0] > r0[0]:  # the other columns of the same row: only their text
                if name and len(final[k][3]) < 5:
                    final[k][3].append(name)
                continue
        if role == Role.COMBO_BOX and not where and name not in {t for t, _r in labels} and (
                near := _vecino(rect, labels, True)):
            where = near  # its name is often what it has chosen now: what it is for is written beside it
        extra = ([f"en «{where}»"] if where else []) + _extras(node, role, states, info)
        if away:
            extra.append("no se ve")
        _datos[node] = {"raw": _name(node), "fila": fila, "rect": rect, "lejos": away or (role == Role.ICON and rect[2] <= 0)}
        final.append((node, role, name, extra))
        if len(final) >= limit:
            break
    return final


_datos: dict = {}  # accessible -> what tells it from others of the same name (taken by _register)


HUGE = 500  # a table with more cells than this is looked at only where it is on screen


def _celdas(table, clip: tuple, cap: int = 400) -> list:
    """The cells on screen of a table too big to walk (a spreadsheet publishes millions), by the points it covers."""
    x, y, w, h = _inter(_ext(table), clip)
    try:
        if w <= 0 or h <= 0 or "Table" not in table.get_interfaces():
            return []
        ends = []
        for side in (1, -1):
            for k in range(1, 12):
                px, py = (x + 14 * k, y + 8 * k) if side > 0 else (x + w - 14 * k, y + h - 8 * k)
                c = table.get_accessible_at_point(px, py, Atspi.CoordType.SCREEN)
                if c is not None and c.get_role() == Role.TABLE_CELL:
                    i = c.get_index_in_parent()
                    ends.append((Atspi.Table.get_row_at_index(table, i), Atspi.Table.get_column_at_index(table, i)))
                    break
        if len(ends) < 2:
            return []
        (r0, c0), (r1, c1) = ends
        out = []
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                if len(out) >= cap:
                    return out
                cell = Atspi.Table.get_accessible_at(table, r, c)
                if cell is not None:
                    out.append(cell)
        return out
    except (GLib.Error, AttributeError):
        return []


def _enorme(node, role) -> bool:
    try:
        return role in (Role.TABLE, Role.TREE_TABLE) and node.get_child_count() > HUGE
    except GLib.Error:
        return False


def _n_filas(node, role, kids: int) -> int:
    if role in (Role.TABLE, Role.TREE_TABLE):
        try:
            if "Table" in node.get_interfaces():
                return Atspi.Table.get_n_rows(node)
        except GLib.Error:
            pass
    return kids


def _casilla_de_tabla(cell) -> str:
    """The name of a tick inside a table (its column's title), or "" if the cell is not one."""
    try:
        ai = cell.get_action_iface()
        if not ai or "toggle" not in [(ai.get_action_name(k) or "").lower() for k in range(ai.get_n_actions())]:
            return ""
        t = cell.get_parent()
        h = Atspi.Table.get_column_header(t, Atspi.Table.get_column_at_index(t, cell.get_index_in_parent()))
        return (_name(h) if h is not None else "") or "casilla"
    except (GLib.Error, AttributeError):
        return ""


def _fila_corta(items: list, info: dict, cap: int) -> list[str]:
    """AT-SPI thread: a few controls with their ids, for a result line."""
    out = []
    for node, role in items:
        name = _rotulo(node, role)
        rect = _ext(node)
        if not name or rect[2] <= 0 or (st.norm(name) in _CHROME_NAMES and _caption_button(node, info)):
            continue
        _datos[node] = {"raw": _name(node), "fila": "", "rect": rect}
        out.append(f"[{_register(node, role, name, info)}] {'' if role in DE_MENU else ROLE_ES.get(role, '') + ' '}«{name[:50]}»")
        if len(out) >= cap:
            out.append("…")
            break
    return out


def _dialogo(info: dict) -> dict | None:
    """The dialog of this window that is in front of it (save as, confirm, notice…), with "modal"; else None."""
    def main():
        for w in reversed(st._screen().get_windows_stacked() or []):
            if w.get_xid() == info["xid"]:
                return None
            if w.is_minimized() or w.get_window_type() not in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG):
                continue
            up = w.get_transient()
            for _ in range(5):
                if up is None or up.get_xid() == info["xid"]:
                    break
                up = up.get_transient()
            if up is not None or (w.get_window_type() == Wnck.WindowType.DIALOG and w.get_pid() == info["pid"]
                                  and w.get_transient() is None):
                return _info(w)
        return None

    d = on_main(main)
    if d is not None:
        import efecto  # noqa: PLC0415
        d["modal"] = efecto.es_modal(d["xid"])
    return d


_preguntas: set[int] = set()  # ids of the buttons that answer a question asked while closing


def _pregunta(info: dict, otra: bool = False) -> str:
    """What a window asks instead of closing, with its buttons as ids; "" if nothing. A browser draws it inside itself
    (close all the tabs? leave the page?), where no window list shows it (Brave ended up killed)."""
    if not info["browser"] and (dlg := _dialogo(info)) is not None:
        return _resumen(dlg["xid"]).replace("se abrió", "delante está", 1)

    def ax():
        def lo_que_pide(d):
            says, btns, todo = [], [], [d]
            while todo and len(says) + len(btns) < 40:
                n = todo.pop(0)
                try:
                    role, s = n.get_role(), _states(n)
                    name = (n.get_name() or "").strip()
                except GLib.Error:
                    continue
                if role in (Role.DOCUMENT_WEB, Role.DOCUMENT_FRAME):
                    continue
                if role == Role.PUSH_BUTTON:
                    if name and s is not None and s.contains(Atspi.StateType.SHOWING):
                        btns.append((n, name))
                elif role in (Role.LABEL, Role.STATIC, Role.HEADING) and len(name) > 1 and not any(name in x for x in says):
                    says.append(name)
                todo = _children(n, 40) + todo
            ids = []
            for n, name in btns:
                i = _register(n, Role.PUSH_BUTTON, name, info)
                _preguntas.add(int(i))
                ids.append(f"[{i}] botón «{name[:50]}»")
            return " ".join(says)[:240], ids

        app = _app_of(info["pid"])
        frame = _frame_of(app, info) if app is not None else None
        end = time.monotonic() + 1.2
        for root in [x for x in (frame, app) if x is not None]:
            if otra:  # what was remembered of this window may be from before the question appeared
                root.clear_cache()
            todo, seen = [root], 0
            while todo and seen < 2500 and time.monotonic() < end:
                n = todo.pop()
                seen += 1
                try:
                    role = n.get_role()
                except GLib.Error:
                    continue
                if role in (Role.DOCUMENT_WEB, Role.DOCUMENT_FRAME):
                    continue
                # Firefox sometimes publishes it without saying it is a dialog: a frame that holds buttons and no page
                if role in (Role.DIALOG, Role.ALERT, Role.INTERNAL_FRAME) and n is not root:
                    got = lo_que_pide(n)
                    if got[1]:
                        return got
                todo += _children(n, 80)
        return "", []

    says, ids = atspi(ax, timeout=4)
    return f"pregunta «{says}»: " + ", ".join(ids) if ids else ""


def _cerrando(info: dict, wait: float) -> dict:
    """After asking a window to close: gone, or what it asks."""
    xid, end, q, vez = info["xid"], time.monotonic() + wait, "", 0
    while True:
        if _alive(xid) is None:
            return R(f"Cerrada: {info['desc']}.")
        try:
            q = _pregunta(info, vez > 0)
            vez += 1
        except TimeoutError:
            q = ""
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


def _resumen(xid: int, cap: int = 12) -> str:
    """A window that has just opened, in one line: its text and its main controls with ids."""
    info, t0 = None, time.monotonic()
    while info is None and time.monotonic() - t0 < 0.3:
        info = _alive(xid)
        if info is None:
            time.sleep(0.03)
    if info is None:
        return "se abrió una ventana"
    kind = "el diálogo" if info.get("dialog") else "la ventana"

    botones = [0]

    def ax():
        app = _app_of(info["pid"])
        frame = _frame_of(app, info) if app is not None else None
        if frame is None:
            return [], []
        mas: dict = {}
        items = _walk_items(frame, info, "", 300, time.monotonic() + 0.4, False, [], mas)
        if info.get("dialog") and items and not any(it[1] == Role.PUSH_BUTTON and not _caption_button(it[0], info) for it in items):
            mas = {}  # a big one on a busy PC: its answers (Save, Cancel) come last, and they are what matters
            items = _walk_items(frame, info, "", 600, time.monotonic() + 1.6, False, [], mas)
        botones[0] = sum(it[1] == Role.PUSH_BUTTON and not _caption_button(it[0], info) for it in items)
        # its buttons first: what can be answered
        items.sort(key=lambda it: 0 if it[1] in (Role.ENTRY, Role.TEXT) else 1 if it[1] == Role.PUSH_BUTTON and
                   it[3] != ["desactivado"] else 2)
        items = [it for it in items if it[1] != Role.ICON and not (st.norm(it[2]) in _CHROME_NAMES and _caption_button(it[0], info))]
        return mas.get("rotulos") or [], [f"[{_register(n, r, name, info)}] {ROLE_ES.get(r, '')} «{name[:50]}»"
                                          for n, r, name, _x in items[:cap]] + (["…"] if len(items) > cap else [])

    says, rows = [], []
    while not rows and time.monotonic() - t0 < 0.7:
        says, rows = atspi(ax)
        if not rows:
            time.sleep(0.08)
    # one answer alone may be a dialog half published («No» without «Yes»): until two reads agree
    vistos = 0
    while rows and info.get("dialog") and botones[0] < 2 and botones[0] != vistos and time.monotonic() - t0 < 1.6:
        vistos = botones[0]
        time.sleep(0.1)
        says, rows = atspi(ax)
    if not rows:
        rows = _ocr_list(info, "", cap)
    set_target(xid)
    text = " ".join(says[:4])[:200] if info.get("dialog") else ""
    title = f" «{info['title'][:60]}»" if on_main(lambda: (w := st.by_xid(xid)) is not None and w.has_name()) else ""
    return f"se abrió {kind}{title}" + (f" que dice «{text}»" if text else "") + (
        ": " + ", ".join(rows) if rows else "")


# ------------------------------------------------------------------ apps that publish nothing: read on this PC
<<<<<<< nuestro
OCR_NOTE = ("La app no publica sus botones; esto es lo que se lee en ella (leído aquí, gratis). pulsar(id) hace clic "
            "en ese texto")


def _ocr_rows(info: dict) -> tuple[list, str]:
    """(texts on the window with their screen place, why not): read from its own picture, on this PC."""
=======
def _ocr_rows(info: dict, zona: tuple | None = None) -> tuple[list, str]:
    """(texts on the window, or only in that screen rectangle, with their screen place; why not)."""
>>>>>>> linux
    try:
        import vista  # noqa: PLC0415  (loads the reader only when it is needed)
        rows = vista.texto(info["xid"], zona)
    except Exception as exc:  # noqa: BLE001
        return [], f"{type(exc).__name__}: {str(exc)[:120]}"
    return (rows, "") if rows is not None else ([], "la ventana está minimizada")


def _sin_atajos(rows: list, menus: list) -> list:
    """The texts read in open menus without what stands at the right of an option on its same line: its shortcut
    («Ctrl+E»), which took the place of real options in the list. Each menu on its own: a submenu is beside its parent."""
    def en(r):
        return next((k for k, m in enumerate(menus) if m[0] <= r["x"] + r["w"] / 2 <= m[0] + m[2] and
                     m[1] <= r["y"] + r["h"] / 2 <= m[1] + m[3]), -1)
    sitio = [(en(r), r["y"] + r["h"] / 2, r) for r in rows]
    return [r for k, y, r in sitio if k < 0 or not any(
        o is not r and k2 == k and o["x"] + o["w"] <= r["x"] + 2 and abs(y2 - y) < min(o["h"], r["h"]) / 2 for k2, y2, o in sitio)]


def _ocr_list(info: dict, q: str, limit: int, zona: tuple | None = None, salvo: set = frozenset(), menus: list = ()) -> list[str]:
    rows, _why = _ocr_rows(info, zona)
    if menus:
        rows = _sin_atajos(rows, menus)
    out = []
    now = _alive(info["xid"]) or info
    for r in rows:
        if (q and not all(t in st.norm(r["text"]) for t in q.split())) or st.norm(r["text"]) in salvo:
            continue
        n = _register(None, Role.LABEL, r["text"][:80], now)
        with _lock:
            _elements[n]["ocr"] = (r["x"] - now["geom"][0], r["y"] - now["geom"][1], r["w"], r["h"])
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


<<<<<<< nuestro
def _el_rect(rec: dict) -> tuple | None:
=======
def _rect_of(rec: dict) -> tuple | None:
>>>>>>> linux
    """Screen rectangle of an element, published by the app or read from its picture."""
    if rec.get("ocr"):
        return _ocr_place(rec)
    r = atspi(lambda: (lambda acc: _ext(acc) if acc is not None else None)(_valid(rec)))
    return _por_nombre(rec) if r and (r[2] <= 0 or r[3] <= 0) else r


def _por_nombre(rec: dict) -> tuple | None:
    """The app names it but gives no place (icon views): its name is looked for in the window's picture."""
    return _ocr_place({**rec, "ocr": (0, 0, 0, 0), "t": 0.0}) if rec["name"] else None


def _ocr_click(n: int, rec: dict, double: bool = False) -> dict:
    p = _ocr_place(rec)
    if p is None:
        return R(f"«{rec['name']}» ya no está en la ventana. Vuelve a llamar a elementos.", False)
    pt = (p[0] + p[2] // 2, p[1] + p[3] // 2)
    if not st.activate_verified(rec["xid"]):
        return R(f"No pude poner delante su ventana; no pulsé «{rec['name']}».", False)
    ok = _click(*pt, double=double)
    return R(f"Clic en «{rec['name']}» (míralo de nuevo con elementos si importa el resultado)." if ok
             else f"No pude hacer clic en «{rec['name']}».", ok, point=pt)


<<<<<<< nuestro
=======
def _mute_hint(info: dict) -> str:
    """Why a window showed nothing, and the next step. Minimised goes first: any app looks empty then, and closing it
    to open it again would cost him what he had in it."""
    if info["min"]:
        return " Está minimizada y así no muestra nada: ventana accion=enfocar y vuelve a mirar (no la cierres)."
    if st.renderer_a11y_off(info["pid"]):
        return (" Esta app (Chromium/Electron) se abrió sin accesibilidad: así no publica botones ni texto y solo quedan "
                "capturas. Reábrela tú: ventana accion=cerrar y luego abrir_app, que la abre con accesibilidad; después "
                "elementos/leer funcionan. No copies con ctrl+a/ctrl+c ni adivines coordenadas antes.")
    return ""


def _embedded_retry(info: dict, q: str, zona: str, limit: int) -> dict:
    """An app with an embedded browser (Electron, CEF) builds or rebuilds its tree a moment after it is touched, and
    right after its page changes it is empty for a while: look again before saying it publishes nothing."""
    r: dict = {}
    fin = time.monotonic() + (1.3 if st.renderer_a11y_off(info["pid"]) else 5.0)  # it is coming, and reading the picture takes longer
    while time.monotonic() < fin:
        time.sleep(0.4)

        def again():
            app = _app_of(info["pid"])
            frame = _frame_of(app, info) if app is not None else None
            if frame is not None:
                _poke(frame)
            return _elements_ax(info, q, zona, limit)

        r = atspi(again, timeout=8) or {}
        if r.get("page") or (q and r.get("docs")):  # its document comes first, still empty: that is not an answer
            break
    return r


>>>>>>> linux
def _only_caption(rows: list[str]) -> bool:
    """Nothing but the window's own title-bar buttons."""
    return all((m := re.search(r"«(.*)»", x)) is None or st.norm(m.group(1)) in _CHROME_NAMES for x in rows)


<<<<<<< nuestro
def _elements_ax_any(info: dict) -> bool:
    """With a filter that found nothing: does the window publish anything of its own at all?"""
    r = atspi(_elements_ax, info, "", "", 30)
    return not r.get("error") and not _only_caption(r["page"] + r["chrome"])
=======
def _en_barra(acc) -> bool:
    """A title of the menu bar (Qt calls them menu items too), not a choice of an open menu."""
    try:
        return acc.get_parent().get_role() == Role.MENU_BAR
    except (GLib.Error, AttributeError):
        return False
>>>>>>> linux


def _elements_ax(info: dict, q: str, zona: str, limit: int) -> dict:
    app = _app_of(info["pid"])
    if app is None:
        return {"error": "noapp"}
    frame = _frame_of(app, info)
    if frame is None:
        return {"error": "noframe"}
    if info["browser"] and not _children(frame, 2):
        _poke(frame)
        time.sleep(0.6)
    t0 = time.monotonic()
    docs: list = []
    chrome = []
    # the chrome walk also finds the page documents (it does not go into them)
    cap = limit if not info["browser"] else max(limit, 60)
    mas: dict = {}
    if info.get("dialog"):
        cap = 300
    chrome = _walk_items(frame, info, q, cap, t0 + (1.0 if info["browser"] else WALK_DEADLINE), True, docs, mas)
    menu = []
    if not info["browser"]:  # an open menu or popover is another top-level of the app: it is what he is choosing from
        import efecto  # noqa: PLC0415
        for r in efecto.raices(info):
            if r != frame and _role(r) in (Role.WINDOW, Role.MENU, Role.POPUP_MENU, Role.UNKNOWN, Role.PANEL):
                menu += _walk_items(r, {**info, "geom": _ext(r)}, q, 40, t0 + WALK_DEADLINE, False, [])
    page = []
    if docs and zona != "ventana":
        doc = next((d for d in docs if _ext(d)[2] > 0), docs[0])
        page = _walk_items(doc, info, q, limit, t0 + WALK_DEADLINE, False, [], mas)
        chrome = [] if zona == "pagina" else chrome[:30]
    elif zona == "pagina":
        chrome = []
    else:
        chrome = chrome[:cap]

    def fmt(items):
        rows, last = [], ""
        for node, role, name, extra in items:
            n = _register(node, role, name, info)
            if extra and last and extra[0] == f"en «{last}»":  # the controls of a row, on its line
                rows[-1] += f" · [{n}] {ROLE_ES.get(role, role.value_nick)} «{name}»" + (
                    f" ({', '.join(extra[1:])})" if extra[1:] else "")
                continue
            last = name if role in FILAS or role == Role.TABLE_CELL else ""
            rows.append(f"[{n}] {ROLE_ES.get(role, role.value_nick)} «{name}»"
                        + (f" ({', '.join(extra)})" if extra else ""))
        return rows

    if not info["browser"]:
        inner = [it for it in chrome if not (st.norm(it[2]) in _CHROME_NAMES and _caption_button(it[0], info))]
        if info.get("dialog"):  # what can be filled in and answered, before the rows of its lists
            inner.sort(key=lambda it: it[1] in FILAS or it[1] in (Role.TABLE_CELL, Role.ICON))
        chrome = inner or chrome  # the title bar's own buttons are noise: «ventana» does that
        opened = [it for it in chrome if it[1] in DE_MENU and it[1] != Role.MENU and not _en_barra(it[0])]
        if opened:  # items of an open menu first
            menu, chrome = menu + opened, [it for it in chrome if it not in opened]
        chrome = chrome[:limit]
    return {"page": fmt(page), "chrome": fmt(chrome), "docs": len(docs), "menu": fmt(menu), "mas": mas,
            "late": time.monotonic() - t0 >= WALK_DEADLINE}


<<<<<<< nuestro
def _embedded_retry(info: dict, q: str, zona: str, limit: int) -> dict:
    """An app with an embedded browser (Electron, CEF) builds or rebuilds its tree a moment after it is touched, and
    right after its page changes it is empty for a while: look again before saying it publishes nothing."""
    r: dict = {}
    for _ in range(3):
        time.sleep(0.45)

        def again():
            app = _app_of(info["pid"])
            frame = _frame_of(app, info) if app is not None else None
            if frame is not None:
                _poke(frame)
            return _elements_ax(info, q, zona, limit)

        r = atspi(again, timeout=8) or {}
        if r.get("page") or r.get("docs"):
            break
    return r
=======
def _elements_ax_any(info: dict) -> bool:
    """With a filter that found nothing: does the window publish anything of its own at all?"""
    r = atspi(_elements_ax, info, "", "", 30)
    return not r.get("error") and not _only_caption(r["page"] + r["chrome"] + r.get("menu", []))
>>>>>>> linux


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


def _dibujado(info: dict, r: dict, q: str, limit: int) -> list[str]:
    """Texts in the areas a normal app draws by itself (a board, a map, a chart), without repeating what it publishes."""
    areas = (r.get("mas") or {}).get("lienzos") or []
    if not areas or (q and (r["page"] or r["chrome"] or r["menu"])):
        return []
    known = {st.norm(m.group(1)) for x in r["page"] + r["chrome"] if (m := re.search(r"«(.*?)»", x))}
    out = []
    for z in sorted(set(areas), key=lambda z: -z[2] * z[3])[:2]:
        out += _ocr_list(info, q, limit, z, known)
    return out


def _elementos_de(info: dict, a: dict) -> dict:
    set_target(info["xid"])
    q = st.norm(a.get("filtro", ""))
    zona = st.norm(a.get("zona", ""))
    zona = "pagina" if zona.startswith("pag") else "ventana" if zona.startswith("vent") else ""
    try:
        limit = max(5, min(int(a.get("max") or 80), 200))
    except ValueError:
        limit = 80
    r = atspi(_elements_ax, info, q, zona, limit)
<<<<<<< nuestro
    if not info["browser"] and not r.get("docs") and st.chromium_argv(info["pid"]) is not None:
=======
    embedded = st.chromium_argv(info["pid"]) is not None
    if embedded and not info["browser"] and not info["min"] and not (r.get("page") or (q and r.get("docs"))):
>>>>>>> linux
        r2 = _embedded_retry(info, q, zona, limit)
        r = r2 if r2.get("page") or r2.get("docs") or r.get("error") else r
    r = {"menu": [], "mas": {}, **r}
    if r.get("error") or (not (info["browser"] and r["docs"]) and _only_caption(r["page"] + r["chrome"] + r["menu"])
                             and not (q and _elements_ax_any(info))):
        # it publishes nothing of its own (a game, a custom toolkit): read its picture here, free
        got = _ocr_list(info, q, limit)
        if not got and q:
            got, q = _ocr_list(info, "", limit), ""  # the filter was a guess: what there really is
        if got:
            more = (" Si te falta algo, ciérrala y ábrela con abrir_app: así publica sus botones."
                    if st.renderer_a11y_off(info["pid"]) else "")
            return R(f"{info['desc']}. {OCR_NOTE}.{more}\n" + "\n".join(got))
<<<<<<< nuestro
    if r.get("error"):
        hint = REOPEN_A11Y if st.renderer_a11y_off(info["pid"]) else " Usa teclas; ver_pantalla si hay que reconocer dibujos."
        return R(f"{info['desc']} no publica botones ni tiene texto legible.{hint}", False)
    rows = []
=======
        if r.get("error"):
            return R(f"{info['desc']} no publica botones ni tiene texto legible."
                     + (_mute_hint(info) or " Usa teclas; ver_pantalla si hay que reconocer dibujos."), False)
        if not a.get("filtro"):
            r["chrome"] = []  # only the title bar's own buttons: an «ok» with those hides that nothing was read
    rows = ["Menú abierto:", *r["menu"], "Resto de la ventana:"] if r["menu"] else []
    drawn = _dibujado(info, r, q, limit)
>>>>>>> linux
    if r["page"]:
        rows += ["Página:", *r["page"]]
    if r["chrome"]:
        rows += (["Ventana (barra del navegador):"] if r["page"] else []) + r["chrome"]
    if drawn:
        rows += ["En la zona que dibuja la app (leído de su imagen):", *drawn]
    if not rows and q:
        # The filter is a guess at a label in some language ("anterior" vs "Volver" / "Go back"): show the real
        # controls of the page instead of a bare failure, so the next step picks by the actual name.
        r2 = atspi(_elements_ax, info, "", "pagina" if r.get("docs") else zona, 50)
        r = {**r, "mas": {}}
        alt = (r2.get("page") or r2.get("chrome") or []) if not r2.get("error") else []
        if alt:
            return R(f"Nada coincide con «{a.get('filtro')}» en {info['desc']}. Sus controles reales (elige por su "
                     "nombre tal como aparece, en el idioma que sea):\n" + "\n".join(alt))
    if not rows:
        hint = ""
        if info["browser"] and not r["docs"] and not info["min"]:
            hint = (" El navegador no expone la página por accesibilidad; prueba leer_pagina más tarde o "
                    "ver_pantalla como último recurso.")
<<<<<<< nuestro
        elif st.renderer_a11y_off(info["pid"]):
            hint = REOPEN_A11Y
=======
        else:
            hint = _mute_hint(info)
>>>>>>> linux
        return R(f"{info['desc']}: no encontré elementos{' con ese filtro' if q else ''}.{hint}", False)
    more = " (hay más: usa filtro o zona)" if (len(r["page"]) >= limit or len(r["chrome"]) >= limit or r["late"]) \
        else ""
    says = (r["mas"].get("rotulos") or [])[:4] if info.get("dialog") else []
    head = [f"Dice: «{' '.join(says)[:250]}»"] if says else []
    head += [f"Hay {n} filas en la lista" + (f" «{t[:40]}»" if t else "") + " (las que no se ven salen con filtro y también se pulsan)."
             for t, n in (r["mas"].get("listas") or [])[:4]]
    if r["mas"].get("hoja"):
        head.append("Hoja de cálculo: salen las celdas escritas; una vacía a la vista, con filtro=B2.")
    return R(f"Elementos de {info['desc']}{more}:\n" + "\n".join(head + rows))


# ------------------------------------------------------------------ pointer and keyboard
def _click(x: int, y: int, button: str = "1", double: bool = False) -> bool:
    """A real click at (x, y); the user's pointer is put back where it was."""
    before = st.pointer_turn()
    # no --sync: xdotool then waits for a movement, and hangs when the pointer is already there
    ok = st.xdo("mousemove", str(x), str(y), "sleep", "0.02", "click", *(["--repeat", "2", "--delay", "80"] if double
                                                                   else []), button)
    if before is not None:
        time.sleep(0.05)
        st.pointer_back(before)
    return ok


def _inside(pt, rect) -> bool:
    x, y, w, h = rect
    return x <= pt[0] < x + w and y <= pt[1] < y + h


def _nombres_ventana() -> set:
    """What GTK calls the title bar's buttons in this PC's language."""
    if not _titulos:
        _titulos.update(_CHROME_NAMES)
        _titulos.update(st.norm(GLib.dgettext("gtk30", t)) for t in ("Close", "Minimize", "Maximize", "Restore"))
    return _titulos


_titulos: set = set()


def _caption_button(acc, info: dict) -> bool:
    """A window's own caption button (close / minimise / maximise), told by STRUCTURE, not by its name in any
    language: a push button outside any web page, in the top strip (<= 48 px) of its frame, within its rightmost or
    leftmost 160 px. 20/12: «ciérralo» meant an update notice and Aura pressed Brave's window close."""
    try:
        if acc.get_role() != Atspi.Role.PUSH_BUTTON:
            return False
        if not info["browser"]:
            # the window manager draws the title bar: whatever the app publishes there is its own («Guardar» of
            # LibreOffice was refused as if it closed the window). In a header bar («Abrir», «Deshacer»…) the name tells.
            if info["client"][1] - info["geom"][1] >= 10 or st.norm(_name(acc)) not in _nombres_ventana():
                return False
        node, frame = acc, None
        for _ in range(60):
            node = node.get_parent()
            if node is None:
                break
            r = node.get_role()
            if r in (Atspi.Role.DOCUMENT_WEB, Atspi.Role.DOCUMENT_FRAME):
                return False
            if r in (Atspi.Role.FRAME, Atspi.Role.WINDOW):
                frame = node
                break
        if frame is None:
            return False
        fx, fy, fw, fh = _ext(frame)
        x, y, w, h = _ext(acc)
        if fw <= 0 or w <= 0:
            return False
        top = -8 <= y - fy <= 48 and h <= 60
        edge = (fx + fw) - (x + w) <= 160 or x - fx <= 160
        return top and edge
    except GLib.Error:
        return False


<<<<<<< nuestro
# A press is not done when the action returns: Qt answers it with animateClick (the click lands ~100 ms later,
# the button shows PRESSED meanwhile), other toolkits queue it. pulsar waits until the press shows: the button is
# released, or the window changed, or SETTLE_S when nothing visible changes; so the next press counts on its own
# and a read right after sees the new value (banco 20/12: calc_multiplicar, form_contador).
SETTLE_S = 0.15
SIG_SLOW_S = 0.12  # a window whose state takes longer than this to read is not watched (settle only)
PRESSED_MAX_S = 1.0
FRAME_ROLES = (Role.FRAME, Role.WINDOW, Role.DIALOG)


def _top_of(rec: dict, acc):
    """AT-SPI thread: the element's top-level window (frame/dialog), remembered in its record."""
    top = rec.get("top")
    if top is not None:
        return top
    node = acc
    for _ in range(60):
        try:
            parent = node.get_parent()
        except GLib.Error:
            return None
        if parent is None or _role(parent) == Role.APPLICATION:
            break
        node = parent
        if _role(node) in FRAME_ROLES:
            break
    rec["top"] = node
    return node


SHOWN_ROLES = (Role.TEXT, Role.ENTRY, Role.LABEL, Role.SPIN_BUTTON)


def _snap(top):
    """AT-SPI thread: what a window shows now (names, texts, checked/selected/enabled states), to see a press land
    and say what it changed; None if it cannot be read quickly."""
    t0, out, stack = time.monotonic(), [], [top]
    while stack:
        if len(out) > 800 or time.monotonic() - t0 > SIG_SLOW_S:
            return None
        node = stack.pop()
        s = _states(node)
        role = _role(node)
        if s is None or (not s.contains(Atspi.StateType.SHOWING) and node is not top):
            continue
        text = _text(node, 200) if role in SHOWN_ROLES else ""
        out.append((role, _name(node), text, s.contains(Atspi.StateType.CHECKED),
                    s.contains(Atspi.StateType.SELECTED), s.contains(Atspi.StateType.ENABLED)))
        stack.extend(_children(node, 200))
    return out


def _sig(top):
    s = _snap(top)
    return None if s is None else hash(tuple(s))


def _shown(snap) -> list | None:
    """The fields and labels of a _snap, as comun.cambio_visible wants them."""
    if snap is None:
        return None
    return [(role != Role.LABEL, name, text) for role, name, text, *_ in snap if role in SHOWN_ROLES]


def _settle(acc, top, before, t0: float) -> None:
    """AT-SPI thread: after a press that returned at t0, wait until it shows (see SETTLE_S)."""
    s = _states(acc)
    if s is not None and s.contains(Atspi.StateType.PRESSED):  # Qt: down until its click lands
        while time.monotonic() - t0 < PRESSED_MAX_S:
            time.sleep(0.015)
            s = _states(acc)
            if s is None or not s.contains(Atspi.StateType.PRESSED):
                return
        return
    while True:
        left = SETTLE_S - (time.monotonic() - t0)
        if before is None or top is None:
            if left > 0:
                time.sleep(left)
            return
        time.sleep(min(0.015, max(left, 0)))
        if _sig(top) != before or time.monotonic() - t0 >= SETTLE_S:
            return


def _effect(top, snap) -> str:
    """AT-SPI thread: what the press changed in the window's fields/labels (comun.cambio_visible), or ''."""
    if top is None or snap is None:
        return ""
    return comun.cambio_visible(_shown(snap), _shown(_snap(top)))


def pulsar(a: dict) -> dict:
    """Press/click an element by id: its accessibility action if it has one (no mouse), else a real click at
    its exact centre (web elements are scrolled into view first). Returns once the press shows (see SETTLE_S)."""
    n, rec, err = _element(a)
=======
_nulas: dict = {}  # (xid, what) -> (times in a row it changed nothing, when)
NULA_S = 120
OTRA_VIA = ("prueba otra vía: teclas (Return, Tab, atajo del menú), pulsar con como=raton, el menú de la app, o elementos "
            "para ver qué hay delante")


def _con_efecto(info: dict, rect, clave: str, hecho: str, hacer, pt=None, muda: bool = False, acc=None) -> dict:
    """Do it and say what it changed. hacer() -> "" or why it could not. The same thing without effect twice is not
    done a third time: the result asks for another way."""
    import efecto  # noqa: PLC0415
    key = (info["xid"], clave)
    n, when = _nulas.get(key, (0, 0.0))
    if n >= 2 and time.monotonic() - when < NULA_S:
        return R(f"No lo repetí: ya van {n} veces sin que cambie nada. En vez de eso, {OTRA_VIA}.", False, sin_efecto=True)
    try:
        antes = efecto.Antes(info, rect, muda, acc)
    except Exception as exc:  # noqa: BLE001  (acting matters more than watching)
        print(f"efecto: {type(exc).__name__}: {exc}", file=sys.stderr)
        antes = None
    if antes is not None:
        antes.espera_menu = clave.startswith("derecho")
    bad = hacer()
    if bad:
        if antes is not None:
            antes.cerrar()
        return R(bad, False)
    if antes is None:
        return R(f"{hecho}; no pude comprobar qué cambió: míralo.", point=pt)
    encima = clave.startswith("encima")
    c = antes.despues(1.1 if encima else 0.7 if info["browser"] else efecto.ESPERA_S, encima)
    if c.cambio or c.propio:
        for k in [k for k in _nulas if k[0] == info["xid"]]:
            del _nulas[k]
        return R(f"{hecho}: {c.texto or 'solo cambió su propio aspecto (quizá quedó marcado)'}.", point=pt)
    if encima:
        return R(f"{hecho}: no enseña nada más.", point=pt)
    _nulas[key] = (n + 1, time.monotonic())
    if n:
        return R(f"{hecho}, y por segunda vez no cambió nada. No lo repitas: {OTRA_VIA}.", point=pt, sin_efecto=True)
    return R(f"{hecho}, pero no cambió nada a la vista. No lo des por hecho.", point=pt, sin_efecto=True)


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


def _arrastrar(p: tuple, q: tuple) -> bool:
    """Press, move in small steps (toolkits start a drag only after some motion), pause over the target, release."""
    before = st.pointer_turn()
    steps = []
    for k in range(1, 13):
        steps += ["mousemove", str(round(p[0] + (q[0] - p[0]) * k / 12)), str(round(p[1] + (q[1] - p[1]) * k / 12)),
                  "sleep", "0.015"]
    ok = st.xdo("mousemove", str(p[0]), str(p[1]), "sleep", "0.05", "mousedown", "1", "sleep", "0.06", *steps,
                "sleep", "0.12", "mousemove", str(q[0] + 1), str(q[1]), "sleep", "0.05", "mouseup", "1")
    if not ok:
        st.xdo("mouseup", "1")
    if before is not None:
        time.sleep(0.05)
        st.pointer_back(before)
    return ok


def _puntero(pt: tuple, como: str, hasta: tuple | None = None) -> bool:
    if como == "arrastrar":
        return _arrastrar(pt, hasta)
    if como == "encima":  # stays there: leaving would close what it opened
        st.manos.ceder()
        return st.xdo("mousemove", str(pt[0] - 3), str(pt[1]), "sleep", "0.03", "mousemove", str(pt[0]), str(pt[1]))
    return _click(*pt, button="3" if como == "derecho" else "1", double=como == "doble")


def _destino(v: str) -> tuple[tuple | None, str]:
    """Where a drag ends: another element's id or a screen point «x,y»."""
    m = re.fullmatch(r"\s*(-?\d+)\s*[,; ]\s*(-?\d+)\s*", v)
    if m:
        return (int(m.group(1)), int(m.group(2))), ""
    n, rec, err = _element({"id": v})
>>>>>>> linux
    if rec is None:
        return None, "Para arrastrar, a= otro id de elementos o un punto x,y."
    p = _rect_of(rec)
    return ((p[0] + p[2] // 2, p[1] + p[3] // 2), "") if p and p[2] > 0 else (None, f"El destino [{n}] ya no está a la vista.")


def _parte(v: str) -> tuple | None:
    """«70%» or «90%,50%»: a spot inside the element."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*%?\s*(?:[,; ]\s*(\d+(?:\.\d+)?)\s*%)?\s*", v) if "%" in v else None
    return (min(100.0, float(m.group(1).replace(",", "."))) / 100, min(100.0, float(m.group(2) or 50)) / 100) if m else None


def _poner_valor(rec: dict, v: str) -> dict | None:
    """AT-SPI thread: a slider or number to a value or a %. None = it does not let itself be set this way."""
    acc = _valid(rec)
    m = re.fullmatch(r"\s*(-?\d+(?:[.,]\d+)?)\s*(%?)\s*", v)
    if acc is None or not m:
        return None
    try:
        if "Value" not in acc.get_interfaces():
            return None
        lo, hi = Atspi.Value.get_minimum_value(acc), Atspi.Value.get_maximum_value(acc)
        want = float(m.group(1).replace(",", "."))
        if m.group(2) and hi > lo:
            want = lo + (hi - lo) * want / 100
        want = max(lo, min(hi, want)) if hi > lo else want
        old = Atspi.Value.get_current_value(acc)
        Atspi.Value.set_current_value(acc, want)
        for _ in range(8):
            time.sleep(0.04)
            now = Atspi.Value.get_current_value(acc)
            if abs(now - want) <= max(0.51, (hi - lo) * 0.02):
                return {"old": old, "now": now}
    except GLib.Error:
        pass
    return None


def _elegir(n: int, rec: dict, info: dict, want: str) -> dict:
    """A choice of a drop-down or of a menu, by its text, whatever the app: through the list it publishes, or opening
    it and pressing the choice."""
    w = st.norm(want)

    def pick(ops):
        exact = [o for o in ops if st.norm(o[1]) == w]
        part = [o for o in ops if w in st.norm(o[1])]
        return (exact or (part if len(part) == 1 else []))[:1]

    def ax():
        acc = _valid(rec)
        if acc is None:
            return {"stale": True}
<<<<<<< nuestro
        name = _label(acc, rec["role"]) or rec["name"]
        if not _yes(a.get("ventana_entera")) and _caption_button(acc):
            return {"caption": True, "name": name}
        top = None if rec["browser"] else _top_of(rec, acc)
        snap = _snap(top) if top is not None else None
        before = None if snap is None else hash(tuple(snap))
        if not double and not rec["browser"]:
            try:
                ai = acc.get_action_iface()
                names = [ai.get_action_name(k).lower() for k in range(ai.get_n_actions())] if ai else []
                for want in PRESS_ACTIONS:
                    if want in names:
                        if ai.do_action(names.index(want)):
                            _settle(acc, top, before, time.monotonic())
                            x, y, w, h = _ext(acc)
                            return {"done": True, "name": name, "pt": (x + w // 2, y + h // 2) if w else None,
                                    "efecto": _effect(top, snap)}
                        break
            except GLib.Error:
                pass
        if rec["browser"]:
            try:
                acc.scroll_to(Atspi.ScrollType.ANYWHERE)
                time.sleep(0.15)
            except (GLib.Error, AttributeError):
                pass
        x, y, w, h = _ext(acc)
        return {"name": name, "pt": (x + w // 2, y + h // 2) if w > 0 and h > 0 else None, "before": before,
                "snap": snap}
=======
        ops, was = _opciones(acc), _rotulo(acc, rec["role"])
        hit = pick(ops)
        if ops and not hit:
            return {"ops": [o[1] for o in ops]}
        for holder in ([acc, *_children(acc, 3)] if hit and rec["role"] == Role.COMBO_BOX else []):
            try:
                if "Selection" in holder.get_interfaces():
                    names = [st.norm(_rotulo(c, _role(c))) for c in _children(holder, 200)]
                    k = names.index(st.norm(hit[0][1])) if st.norm(hit[0][1]) in names else ops.index(hit[0])
                    Atspi.Selection.select_child(holder, k)
                    time.sleep(0.12)
                    now = _name(acc) or _text(acc, 80)
                    if st.norm(hit[0][1]) in st.norm(now) or now != was:
                        return {"now": now, "was": was}
            except (GLib.Error, ValueError):
                continue
        return {"was": was, "opcion": hit[0][1] if hit else ""}

    def tecleando(name: str, was: str) -> dict | None:
        """With the focus on it, every toolkit goes to the choice that starts with what is typed."""
        if rec["role"] != Role.COMBO_BOX or not st.activate_verified(rec["xid"]) or not atspi(_focus_ax, rec).get("focused"):
            return None
        st.xdo("type", "--delay", "15", "--", name[:12])
        for key in ("", "Return"):
            if key:
                st.xdo("key", "--clearmodifiers", "--", key)
            time.sleep(0.2)
            now = atspi(lambda: (lambda acc: acc and (_text(acc, 80) or _name(acc)))(_valid(rec))) or ""
            if st.norm(name) in st.norm(now):
                return R(f"Elegí «{name}» (antes «{was}»).")
            sel = atspi(lambda: [n for o, n in _opciones(rec["acc"]) if (z := _states(o)) and z.contains(Atspi.StateType.SELECTED)])
            if sel == [name]:
                return R(f"Elegí «{name}» (antes «{was}»).")
        return None
>>>>>>> linux

    r = atspi(ax)
    if r.get("stale"):
<<<<<<< nuestro
        return R(f"El elemento [{n}] ya no existe (la ventana o la página cambió). Vuelve a llamar a elementos.",
                 False)
    if r.get("done"):
        return R(f"Pulsé «{r['name']}»{r['efecto']}.", point=r["pt"])
    pt = r["pt"]
    if pt is None:
        return R(f"«{r['name']}» no tiene posición en pantalla (está oculto).", False)
    info = _alive(rec["xid"])
    if info is None:
        return R("Su ventana ya no existe. Vuelve a llamar a elementos.", False)
    if not _inside(pt, info["client"]):
        return R(f"«{r['name']}» está fuera de la parte visible de la ventana; usa desplazar con su id.", False)
    if not st.activate_verified(rec["xid"]):
        return R(f"No pude poner delante {info['desc']}; no hice clic.", False)
    ok = _click(*pt, double=double)
    efecto = ""
    if ok and not rec["browser"]:
        t0 = time.monotonic()

        def settled():
            _settle(rec["acc"], rec.get("top"), r.get("before"), t0)
            return _effect(rec.get("top"), r.get("snap"))

        efecto = atspi(settled)
    return R(f"Clic en «{r['name']}»{efecto}." if ok else f"No pude hacer clic en «{r['name']}».", ok, point=pt)
=======
        return R(f"El elemento [{n}] ya no existe. Vuelve a llamar a elementos.", False)
    if r.get("ops"):
        return R(f"«{rec['name']}» no tiene «{want}». Tiene: {', '.join(r['ops'][:30])}.", False)
    if r.get("now"):
        same = st.norm(r["was"]) == st.norm(r["now"])
        return R(f"«{rec['name']}» ya estaba en «{r['now']}»." if same else f"Elegí «{r['now']}» (antes «{r['was']}»).")
    opened = pulsar({"id": n, "_abrir": True})
    if not opened["ok"]:
        return opened

    def find():
        import efecto  # noqa: PLC0415
        ops = []
        for root in efecto.raices(info):
            ops += [o for o in _opciones(root) if (s := _states(o[0])) and s.contains(Atspi.StateType.SHOWING)]
        hit = pick(ops)
        return _register(hit[0][0], _role(hit[0][0]), hit[0][1], info) if hit else None

    k = atspi(find)
    if k is None:
        k = next((int(x[1:x.index("]")]) for x in _ocr_list(info, w, 1)), None)
    if k is None:
        return (tecleando(r["opcion"], r["was"]) if r.get("opcion") else None) or \
            R(f"Lo abrí, pero no vi «{want}». {opened['text']}", False)
    return pulsar({"id": k, "_abrir": True})


def _traer(rec: dict) -> tuple | None:
    """Bring an element of a list or page into view; its screen rectangle, or None. First the app's own scroll, then
    the wheel over the area that holds it."""
    def ax(scroll: bool):
        acc = _valid(rec)
        if acc is None:
            return None
        box, node, side = None, acc, 0
        try:
            if scroll:
                try:
                    acc.scroll_to(Atspi.ScrollType.ANYWHERE)
                    time.sleep(0.12)
                except (GLib.Error, AttributeError):
                    pass
            if not acc.get_state_set().contains(Atspi.StateType.SHOWING):  # GTK gives no place to what is scrolled out
                for _ in range(8):
                    if node.get_role() in FILAS or node.get_parent() is None:
                        break
                    node = node.get_parent()
                fila = node
                if scroll:
                    fila.grab_focus()  # moving the focus to a row makes its list show it
                    time.sleep(0.12)
                if not acc.get_state_set().contains(Atspi.StateType.SHOWING):
                    sib = _children(fila.get_parent())
                    seen = [k for k, c in enumerate(sib) if (s := _states(c)) and s.contains(Atspi.StateType.SHOWING)]
                    side = 1 if not seen or (sib.index(fila) if fila in sib else 0) > seen[-1] else -1
                else:
                    side = 0
            else:
                side = 0
            for _ in range(40):
                node = node.get_parent()
                if node is None:
                    break
                if node.get_role() in (Role.SCROLL_PANE, Role.VIEWPORT) and _ext(node)[3] > 0:
                    box = _ext(node)
                    break
        except (GLib.Error, AttributeError):
            pass
        x, y, w, h = _ext(acc)
        if side and box:  # below or above what is seen, not known how far
            y, h = (box[1] + 2 * box[3] if side > 0 else box[1] - box[3]), 1
        return (x, y, w, h), box

    got = atspi(ax, True)
    if got is None:
        return None
    rect, box = got
    info = _alive(rec["xid"])
    if info is None:
        return None
    box = _inter(box, info["client"]) if box else info["client"]
    inside = lambda r: r[3] > 0 and box[1] <= r[1] + r[3] / 2 <= box[1] + box[3]  # noqa: E731
    if inside(rect) or not st.activate_verified(rec["xid"]):
        return rect
    before = st.pointer_turn()
    st.xdo("mousemove", str(box[0] + box[2] // 2), str(box[1] + box[3] // 2))
    step, stuck = 1, 0
    for _ in range(40):
        down = rect[1] + rect[3] / 2 > box[1] + box[3] / 2
        y = rect[1]
        far = abs(rect[1] + rect[3] / 2 - box[1] - box[3] / 2)
        st.xdo("click", "--repeat", str(max(1, min(20, int(far / step / 1.6) if step > 1 else 1))), "--delay", "8", "5" if down else "4")
        time.sleep(0.1)
        got = atspi(ax, False)
        if got is None:
            break
        rect = got[0]
        if inside(rect):
            break
        stuck = stuck + 1 if rect[1] == y else 0
        if stuck > 12:
            break
        step = max(step, abs(rect[1] - y)) if step == 1 else step
    if before is not None:
        st.pointer_back(before)
    return rect


def pulsar(a: dict) -> dict:
    """Press an element by id and say what changed. como= doble, derecho, encima, arrastrar, marcar/desmarcar, raton (a
    real click even if the app offers its own action). a= the choice of a drop-down, a slider's value, a spot inside it
    in %, or where a drag ends."""
    n, rec, err = _element(a)
    if rec is None:
        return R(err, False)
    como, dest = _como(a), str(a.get("a") or a.get("hasta") or "").strip()
    info = _alive(rec["xid"])
    if info is None:
        return R("Su ventana ya no existe. Vuelve a llamar a elementos.", False)
    if n in _preguntas:  # the answer to «close all?»: what counts is whether the window went, or what it asks next
        _preguntas.discard(n)
        r = pulsar(a)
        if not r["ok"]:
            return r
        time.sleep(0.5)
        r2 = _cerrando(info, 1.5)
        return r2 if r2["ok"] or r2.get("pide") else R(f"Pulsé «{rec['name']}»; la ventana sigue abierta.")
    if not rec["browser"] and (dlg := _dialogo(info)) is not None and dlg["modal"]:
        return R(f"No pulsé «{rec['name']}»: delante {_resumen(dlg['xid']).replace('se abrió', 'está', 1)}. Contéstalo antes.", False)
    if dest and como != "arrastrar" and not rec.get("ocr"):
        if rec["role"] in (Role.COMBO_BOX, Role.MENU):
            return _elegir(n, rec, info, dest)
        if rec["role"] in CON_VALOR:
            r = atspi(_poner_valor, rec, dest)
            if r is not None:
                return R(f"«{rec['name']}» en {r['now']:g} (antes {r['old']:g}).")
    if rec.get("ocr"):
        rect, name, acts = _ocr_place(rec), rec["name"], None
        if rect is None:
            return R(f"«{rec['name']}» ya no está en la ventana. Vuelve a llamar a elementos.", False)
    else:
        def ax():
            acc = _valid(rec)
            if acc is None:
                return {"stale": True}
            name = rec["name"] or _name(acc)
            if not _yes(a.get("ventana_entera")) and _caption_button(acc, info):
                return {"caption": True, "name": name}
            s = _states(acc)
            on = bool(s and (s.contains(Atspi.StateType.CHECKED) or s.contains(Atspi.StateType.SELECTED)
                             or s.contains(Atspi.StateType.PRESSED)))
            act = None
            if not como.startswith(("dob", "der", "enc", "arr", "rat")) and not rec["browser"] and not _parte(dest):
                try:
                    ai = acc.get_action_iface()
                    names = [(ai.get_action_name(k) or "").lower() for k in range(ai.get_n_actions())] if ai else []
                    want = ("click", "press", "select") if rec["role"] in ELEGIBLES else PRESS_ACTIONS
                    act = next((names.index(w) for w in want if w in names), None)
                except GLib.Error:
                    pass
            if _ext(acc)[2] <= 0 and como.startswith(("dob", "der")):  # it gives no place, but says what it can do
                try:
                    ai = acc.get_action_iface()
                    names = [(ai.get_action_name(k) or "").lower() for k in range(ai.get_n_actions())] if ai else []
                    act = next((names.index(w) for w in (("open", "activate") if como.startswith("dob") else ("menu", "showmenu")) if w in names), None)
                except GLib.Error:
                    pass
            return {"name": name, "rect": _ext(acc), "act": act, "on": on,
                    "off": bool(s and s.contains(Atspi.StateType.SHOWING) and not rec["browser"]
                                and not s.contains(Atspi.StateType.ENABLED))} if (rama := expandir(acc, s)) is None else rama

        def expandir(acc, s):
            """A branch of a tree: marcar unfolds it, desmarcar folds it."""
            if como not in ("marcar", "desmarcar") or s is None or not s.contains(Atspi.StateType.EXPANDABLE):
                return None
            try:
                ai = acc.get_action_iface()
                k = next((k for k in range(ai.get_n_actions()) if "expand" in (ai.get_action_name(k) or "").lower()), None)  # gtk-thread-ok: only ax() calls expandir, on the AT-SPI thread
            except (GLib.Error, AttributeError):
                k = None
            return None if k is None else {"name": rec["name"], "rect": _ext(acc), "act": k, "off": False,
                                           "on": s.contains(Atspi.StateType.EXPANDED), "rama": True}

        r = atspi(ax)
        if r.get("caption"):
            return R(f"No pulsé «{r['name']}»: es un botón de la barra de la propia ventana (cerrarla, minimizarla o "
                     "maximizarla), no del aviso o panel que buscas. Busca el botón dentro del aviso (elementos con otro "
                     "filtro) o usa teclas (Escape). Solo si él pidió cerrar/minimizar la VENTANA: herramienta ventana.",
                     False)
        if r.get("stale"):
            return R(f"El elemento [{n}] ya no existe (la ventana o la página cambió). Vuelve a llamar a elementos.",
                     False)
        name, rect, acts = r["name"], r["rect"], r["act"]
        if r["off"]:
            return R(f"No pulsé «{name}»: está desactivado. Falta algo antes (un campo, una selección).", False)
        if como in ("marcar", "desmarcar"):
            if r["on"] == (como == "marcar"):
                return R(f"«{name}» ya estaba {('des' if r['on'] else '') + 'plegado' if r.get('rama') else 'marcado' if r['on'] else 'sin marcar'}; no lo toqué.")
    x, y, w, h = rect
    pt = (x + w // 2, y + h // 2) if w > 0 and h > 0 else None
    if acts is None:
        inside = pt is not None and (_inside(pt, info["client"]) or rec["role"] in DE_MENU)
        if not rec.get("ocr") and (rec["browser"] or not inside or rec["role"] in FILAS | {Role.TABLE_CELL}):
            rect = _traer(rec) or (0, 0, 0, 0)
            x, y, w, h = rect
            pt = (x + w // 2, y + h // 2) if w > 0 and h > 0 else None
            info = _alive(rec["xid"]) or info
        if pt is None:  # the app names it but does not say where it is: its name is looked for in the picture
            place = _por_nombre(rec)
            if place is None:
                return R(f"«{name}» no tiene posición en pantalla (está oculto).", False)
            rect = x, y, w, h = place
            pt = (x + w // 2, y + h // 2)
        if (part := _parte(dest)) is not None:
            pt = (int(x + (w - 1) * part[0]), int(y + (h - 1) * part[1]))
        if not rec.get("ocr") and rec["role"] not in DE_MENU and not _inside(pt, info["client"]):
            return R(f"«{name}» está fuera de la parte visible de la ventana y no pude traerlo.", False)
    hasta = None
    if como == "arrastrar":
        hasta, bad = _destino(dest)
        if hasta is None:
            return R(bad, False)

    def hacer() -> str:
        if acts is not None:
            def go():
                try:
                    acc = _valid(rec)
                    if acc is not None and como.startswith("der"):  # its menu is about what is selected
                        sel = acc.get_parent().get_selection_iface()
                        if sel is None or not sel.select_child(acc.get_index_in_parent()):
                            return False
                    return bool(acc is not None and acc.get_action_iface().do_action(acts))
                except (GLib.Error, AttributeError):
                    return False
            if atspi(go):
                return ""
            if pt is None:
                return f"No pude pulsar «{name}»."
        if rec["role"] not in DE_MENU and not st.activate_verified(rec["xid"]):
            return f"No pude poner delante {info['desc']}; no hice clic."
        return "" if _puntero(pt, como, hasta) else f"No pude hacer clic en «{name}»."

    said = f"{HECHO.get(como) or ('Pulsé' if acts is not None else 'Clic en')} «{name}»" + (f" hasta {hasta[0]},{hasta[1]}" if hasta else "")
    res = _con_efecto(info, None if como == "arrastrar" else rect, f"{como}|{dest}|{rec['name']}|{x // 8},{y // 8}", said,
                      hacer, pt, bool(rec.get("ocr")), rec["acc"])
    if como in ("marcar", "desmarcar") and not rec.get("ocr") and res["ok"] and not r.get("rama"):
        def quedo():
            s = _states(rec["acc"])
            return bool(s and any(s.contains(k) for k in (Atspi.StateType.CHECKED, Atspi.StateType.SELECTED, Atspi.StateType.PRESSED)))
        if atspi(quedo) != (como == "marcar"):
            return R(f"Pulsé «{name}», pero no quedó {'marcado' if como == 'marcar' else 'sin marcar'}.", False, point=pt)
        quedo_ = f"«{name}» {'marcado' if como == 'marcar' else 'sin marcar'}"
        if quedo_ not in res["text"]:
            res["text"] = res["text"].rstrip(".") + f"; {quedo_}."
    return res
>>>>>>> linux


def _window_at(x: int, y: int) -> dict | None:
    """Main thread: the topmost normal window under a screen point."""
    scr = st._screen()
    for w in reversed(scr.get_windows_stacked() or []):
        if w.get_window_type() not in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG, Wnck.WindowType.UTILITY) \
                or w.is_minimized() or w.get_pid() == os.getpid():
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
    def wins():
<<<<<<< nuestro
        scr = st._screen()
        ws = scr.get_active_workspace()
        return [(w.get_xid(), tuple(w.get_geometry())) for w in reversed(scr.get_windows_stacked() or [])
                if w.get_window_type() == Wnck.WindowType.NORMAL and not w.is_minimized()
                and w.is_visible_on_workspace(ws or w.get_workspace())]
=======
        return [(w.get_xid(), tuple(w.get_geometry())) for w in reversed(st._screen().get_windows_stacked() or [])
                if w.get_window_type() in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG) and not w.is_minimized()
                and w.is_visible_on_workspace(st._screen().get_active_workspace() or w.get_workspace())]
>>>>>>> linux

    _shots.append({"t": time.monotonic(), "xid": xid, "geom": tuple(geom or ()), "rect": tuple(rect),
                   "wins": [] if xid else on_main(wins)})
    del _shots[:-4]


def clic(a: dict) -> dict:
    """Click at screen coordinates (from ver_pantalla), or with the right button. The point belongs to the window
    it was SEEN in: that one is put in front (followed if it moved), never whatever is on top now."""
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
<<<<<<< nuestro
        # 20/12 23:11: boxes of a login window were clicked on the browser, and on a terminal, that had come in
        # front meanwhile
=======
        # the point belongs to the window it was SEEN in, not to whatever is on top now (boxes of a login
        # window were clicked on the browser, and on a terminal, that had come in front meanwhile)
>>>>>>> linux
        seen = _shot_of(x, y)
        info = _alive(seen["xid"]) if seen else on_main(_window_at, x, y)
        if seen and info is None:
            return R("La ventana donde viste ese punto ya se cerró; no hice clic. Vuelve a mirar.", False)
    if seen and seen["geom"] and info["geom"] != seen["geom"]:
        if info["geom"][2:] != seen["geom"][2:]:
            return R(f"{info['desc']} cambió de tamaño desde la captura; no hice clic. Vuelve a mirar.", False)
        x, y = x + info["geom"][0] - seen["geom"][0], y + info["geom"][1] - seen["geom"][1]
    if info is not None:
        if not st.activate_verified(info["xid"]):
            return R(f"No pude poner delante {info['desc']}; no hice clic.", False)
        over = on_main(_window_at, x, y)
        if over is not None and over["xid"] != info["xid"] and (over["pid"] != info["pid"] or over.get("dialog")):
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
    return _con_efecto(info, None if hasta else (x - 60, y - 16, 120, 32), f"{como}|{x // 8},{y // 8}", f"{said} en {info['desc']}",
                       lambda: "" if _puntero((x, y), como, hasta) else "No pude hacer clic.", (x, y))


def _clipboard_text():
    cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    return cb.wait_for_text()


def _clipboard_set(text: str, store: bool = False) -> None:
    cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    cb.set_text(text, -1)
    if store:
        cb.store()


def _needs_paste(text: str) -> bool:
    return len(text) > 20 or "\n" in text or any(ord(c) > 126 for c in text)


def _type_text(text: str, terminal: bool = False, secret: bool = False) -> bool:
    """Type into the focused window exactly (teclado.type_text): layout keys, else paste with the clipboard restored."""
    if teclado.asegurar(on_main(_pid_activa)) and agarrado():
        return False
    return teclado.type_text(text, terminal, secret)


def _pid_activa() -> int | None:
    w = Wnck.Screen.get_default().get_active_window()
    return w.get_pid() if w else None


def _focus_ax(rec: dict) -> dict:
    """Give the element keyboard focus through accessibility (AT-SPI thread)."""
    acc = _valid(rec)
    if acc is None:
        return {"stale": True}
    s = _states(acc)
    if s is not None and s.contains(Atspi.StateType.FOCUSED):
        return {"focused": True}
    try:
        acc.grab_focus()
    except (GLib.Error, AttributeError):
        pass
    time.sleep(0.08)
    s = _states(acc)
    x, y, w, h = _ext(acc)
    return {"focused": bool(s and s.contains(Atspi.StateType.FOCUSED)),
            "pt": (x + w // 2, y + h // 2) if w > 0 and h > 0 else None}


def _readback_ax(rec: dict) -> str | None:
    acc = _valid(rec)
    if acc is None:
        return None
    try:
        if "Text" not in acc.get_interfaces():
            return None
        n = Atspi.Text.get_character_count(acc)
        return (Atspi.Text.get_text(acc, 0, min(n, 2000)) or "").replace("\ufffc", "")
    except GLib.Error:
        return None


FIELD_ROLES = (Role.TEXT, Role.ENTRY, Role.SPIN_BUTTON, Role.EDITBAR, Role.DOCUMENT_TEXT, Role.COMBO_BOX)


def _field_text(acc) -> str | None:
    """AT-SPI thread: a field's whole text (None if it has no text interface)."""
    try:
        if acc is None or "Text" not in acc.get_interfaces():
            return None
        n = Atspi.Text.get_character_count(acc)
        return (Atspi.Text.get_text(acc, 0, min(n, 2000)) or "").replace("\ufffc", "")
    except GLib.Error:
        return None


def _focused_ax(info: dict):
    """AT-SPI thread: the text field with the keyboard focus in a window: (acc, name, single line) or None."""
    app = _app_of(info["pid"])
    frame = _frame_of(app, info) if app is not None else None
    t0, stack, seen = time.monotonic(), ([frame] if frame is not None else []), 0
    while stack and seen < 3000 and time.monotonic() - t0 < 0.3:
        node = stack.pop()
        seen += 1
        s = _states(node)
        if s is None or (not s.contains(Atspi.StateType.SHOWING) and node is not frame):
            continue
        if s.contains(Atspi.StateType.FOCUSED) and node is not frame:
            role = _role(node)
            if role not in FIELD_ROLES or _field_text(node) is None:
                return None
            # one line: Qt's line edits say neither SINGLE_LINE nor MULTI_LINE; text views say MULTI_LINE
            return node, _label(node, role), role != Role.DOCUMENT_TEXT and not s.contains(Atspi.StateType.MULTI_LINE)
        stack.extend(reversed(_children(node)))
<<<<<<< nuestro
    return None
=======
    found.sort(key=lambda f: f[0][0])
    at = next((i for i, f in enumerate(found) if abs(f[0][0] - x) <= 2), -1)
    if at < 0 or len(found) < 4:
        return [], 0
    lo = hi = at  # only the boxes next to each other
    while lo > 0 and found[lo][0][0] - (found[lo - 1][0][0] + w) <= 2 * w:
        lo -= 1
    while hi + 1 < len(found) and found[hi + 1][0][0] - (found[hi][0][0] + w) <= 2 * w:
        hi += 1
    run = [f[1] for f in found[lo:hi + 1]]
    return (run, at - lo) if len(run) >= 4 else ([], 0)


def _escribir_codigo(rec: dict, text: str, boxes: list, at: int) -> dict:
    """One character per box, each one checked to have the cursor first. A code as long as the row starts at its
    first box, whichever box was given."""
    i0 = 0 if len(text) == len(boxes) else at

    def cursor(i):
        try:
            s = boxes[i].get_state_set()
            if s.contains(Atspi.StateType.FOCUSED):
                return True
            boxes[i].get_component_iface().grab_focus()
        except (GLib.Error, AttributeError):
            pass
        return False

    def value(i):
        try:
            n = Atspi.Text.get_character_count(boxes[i])
            return (Atspi.Text.get_text(boxes[i], 0, n) or "").replace("\ufffc", "")
        except GLib.Error:
            return ""

    for k, ch in enumerate(text):
        i = i0 + k
        for t in range(12):
            if atspi(cursor, i):
                break
            time.sleep(0.03)
            if t == 6:
                e = atspi(_ext, boxes[i])
                _click(e[0] + e[2] // 2, e[1] + e[3] // 2)
        else:
            return R(f"No pude poner el cursor en la casilla {i + 1} de {len(boxes)}; escribí {k}.", False)
        if atspi(value, i):  # an old digit: replaced, not pushed to the next box
            st.xdo("key", "--clearmodifiers", "--", "ctrl+a")
        if not teclado.type_stdin(ch, 12):  # a code is a secret too: not on a command line
            return R("No pude escribir.", False)
        for _ in range(15):  # the box shows its character before the next one is touched
            time.sleep(0.03)
            if atspi(value, i):
                break
    time.sleep(0.15)
    got = [atspi(value, i) for i in range(len(boxes))]
    want = list(text)
    ok = got[i0:i0 + len(text)] == want
    if ok or all(len(g) == 1 for g in got[i0:i0 + len(text)]):  # masked boxes show a dot
        return R(f"Escribí el código en sus {len(text)} casillas, una por carácter.")
    full = sum(1 for g in got if g)
    return R(f"Escribí el código pero quedaron {full} de {len(boxes)} casillas llenas: míralo antes de seguir (puede "
             "que la página ya lo haya enviado).", full == 0)


def campo_secreto(a: dict) -> bool:
    """Is this text going into a password field? (what is typed there is never shown, said or logged)"""
    try:
        with _lock:
            rec = _elements.get(int(str(a.get("id") or 0).strip("[]# ") or 0))
    except ValueError:
        return False
    if rec is not None:
        return rec["role"] == Role.PASSWORD_TEXT
    if a.get("id") not in (None, "", 0):
        return False
    info, _err = _resolve(a)
    if info is None or info["terminal"]:
        return False
>>>>>>> linux


def _await_text(acc, want: str, start: bool = False, limit: float = 0.5) -> str | None:
    """AT-SPI thread: the field's text once it shows what was typed (keys land a moment after xdotool returns),
    or whatever it shows after `limit` seconds."""
    t0 = time.monotonic()
    while True:
        got = _field_text(acc)
        if got is None or comun.texto_ok(want, got, start) or time.monotonic() - t0 > limit:
            return got
        time.sleep(0.03)


def _after_enter(el, mid: str | None, limit: float = 0.3) -> str | None:
    """AT-SPI thread: the field's text once Intro shows in it (it changes), or after `limit` seconds."""
    t0 = time.monotonic()
    while True:
        time.sleep(0.03)
        got = None if el is None else _field_text(el)
        if got is None or mid is None or got != mid or time.monotonic() - t0 > limit:
            return got


def escribir(a: dict) -> dict:
<<<<<<< nuestro
    """Type text: into a field by id (replacing or appending), or where the cursor is. Reads the field back before
    Intro: what it shows is said, and Intro is not pressed on a text that is not the one typed."""
=======
    """Type text: into a field by id (replacing or appending), or where the cursor is."""
    if campo_secreto(a):
        text = str(a.get("texto", ""))
        _olvidar(text)
        r = _escribir({**a, "_secreto": True})
        return {**r, "text": r["text"].replace(text[:60], "(oculto)").replace(text, "(oculto)") if text else r["text"]}
    return _escribir(a)


def _escribir(a: dict) -> dict:
>>>>>>> linux
    text = str(a.get("texto", ""))
    mode, phrase = teclado.parse_mode(a.get("reemplazar"))
    enter = teclado.enter_kind(a.get("enter"))
    secret = bool(a.get("_secreto"))
    if a.get("id") in (None, ""):
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
        if info["terminal"]:
            return R("Eso es una terminal: no escribí. Una orden que el usuario pidió teclear va con "
                     "terminal_escribir; a quien te programa se le pide con canal (tipo=capacidad, en tu voz).",
                     False)
        if not st.activate_verified(info["xid"]):
            return R(f"No pude poner delante {info['desc']}; no escribí nada.", False)
<<<<<<< nuestro
        foc = None if info["browser"] else atspi(_focused_ax, info)
        prev = atspi(_field_text, foc[0]) if foc else None
        ok = _type_text(text, info["terminal"])
        if not ok:
            return R("No pude escribir.", False)
        where = f"«{foc[1]}»" if foc and foc[1] else "el campo con el cursor"
        if foc:
            mid = atspi(_await_text, foc[0], text)
            if mid and not comun.texto_ok(text, mid):
                return R(f"Escribí «{text[:60]}», pero {where} dice «{mid[:120]}»: faltan o sobran letras"
                         + ("; no pulsé Intro." if enter else "."), False)
            if enter and foc[2] and prev and prev.strip() and mid is not None and not mid.startswith(text):
                # typed after what the field already had (a calculator's «0»: «05+9» → Error, 20/12 17:17)
                return R(f"{where[0].upper()}{where[1:]} ya tenía «{prev[:40]}»: ahora dice «{mid[:80]}», no "
                         f"«{text[:60]}»; no pulsé Intro. Para que diga solo lo tuyo: escribir con su id "
                         "(reemplaza lo que tenga).", False)
        if enter:
            time.sleep(0.05)
            if not st.xdo("key", "--clearmodifiers", "--", "Return"):
                return R(f"Escribí «{text[:60]}», pero no pude pulsar Intro.", False)
        got = None
        if foc:
            got = atspi(_after_enter, foc[0], mid if enter else None)
        if got is None:
            return R(f"Escribí «{text[:60]}» en {info['desc']}" + (" y pulsé Intro." if enter else "."))
        now = "sigue diciendo" if enter and got == mid else "ahora dice"
        return R(f"Escribí «{text[:60]}» en {where}" + (" y pulsé Intro" if enter else "")
                 + f" ({now} «{got[:80]}»).")
=======
        set_target(info["xid"])
        rec, nfields = teclado.focused_field(info)
        if rec is None and nfields:
            return R(f"Ningún campo de {info['desc']} tiene el cursor ({nfields} campos): elige uno con elementos y "
                     "dame su id; no escribí nada.", False)
        if rec is None:
            return _escribir_ciego(info, text, mode, enter, secret)
        return _escribir_campo(0, rec, text, mode, phrase, enter, secret)
>>>>>>> linux
    n, rec, err = _element(a)
    if rec is None:
        return R(err, False)
    if rec.get("ocr"):  # no fields published: click where that text is, then type at the cursor
        r = _ocr_click(n, rec)
        if not r["ok"]:
            return r
        time.sleep(0.15)
        ok = (mode != "all" or st.xdo("key", "--clearmodifiers", "--", "ctrl+a")) and _type_text(text, secret=secret)
        if ok and enter:
            ok = st.xdo("key", "--clearmodifiers", "--", enter)
        return R(f"Escribí tras hacer clic en «{rec['name']}»; compruébalo con leer." if ok else "No pude escribir.", ok)
<<<<<<< nuestro
    if not rec["browser"] and not enter:
        def ax_set():
            acc = _valid(rec)
            if acc is None:
                return "stale"
            try:
                if "EditableText" not in acc.get_interfaces():
                    return None
                if replace:
                    ok = Atspi.EditableText.set_text_contents(acc, text)
                else:
                    pos = Atspi.Text.get_character_count(acc)
                    ok = Atspi.EditableText.insert_text(acc, pos, text, len(text.encode()))
                got = Atspi.Text.get_text(acc, 0, -1)
                return got if ok else None
            except GLib.Error:
                return None
=======
    code = re.sub(r"[\s-]", "", text)
    if 4 <= len(code) <= 10 and code.isalnum() and code.isascii():
        boxes, at = atspi(_code_boxes, rec) or ([], 0)
        if boxes and len(code) <= len(boxes) - (0 if len(code) == len(boxes) else at):
            if not st.activate_verified(rec["xid"]):
                return R("No pude poner delante su ventana; no escribí nada.", False)
            r = _escribir_codigo(rec, code, boxes, at)
            if r["ok"] and enter:
                st.xdo("key", "--clearmodifiers", "--", enter)
            return r
    return _escribir_campo(n, rec, text, mode, phrase, enter, secret)
>>>>>>> linux


def _escribir_campo(n: int, rec: dict, text: str, mode: str, phrase: str, enter: str, secret: bool) -> dict:
    """Write into one field and read it back: accessibility when the field takes it, else keys (or paste)."""
    label = "el campo" if secret else f"«{rec['name']}»"
    shown = "(oculto)" if secret else f"«{text[:60]}»"
    if not st.activate_verified(rec["xid"]):
        return R("No pude poner delante su ventana; no escribí nada.", False)
<<<<<<< nuestro
    f = atspi(_focus_ax, rec)
    if f.get("stale"):
        return R(f"El elemento [{n}] ya no existe. Vuelve a llamar a elementos.", False)
    if not f.get("focused") and f.get("pt"):
        info = _alive(rec["xid"])
        if info and _inside(f["pt"], info["client"]):
            _click(*f["pt"])
            time.sleep(0.1)
            f = atspi(_focus_ax, rec)
    if not f.get("focused"):
        return R(f"No pude poner el cursor en «{rec['name']}»; no escribí nada.", False)
    ok = True
    if replace:
        ok = st.xdo("key", "--clearmodifiers", "--", "ctrl+a")
    ok = ok and _type_text(text, rec["terminal"])
    mid = None
    if ok and not rec["terminal"] and not rec["browser"] and rec["role"] != Role.PASSWORD_TEXT:
        mid = atspi(lambda: _await_text(_valid(rec), text, replace))
        if mid and not comun.texto_ok(text, mid, replace):
            return R(f"Escribí «{text[:60]}», pero «{rec['name']}» dice «{mid[:120]}»: faltan o sobran letras"
                     + ("; no pulsé Intro." if enter else "."), False)
    if ok and enter:
        time.sleep(0.05)
        ok = st.xdo("key", "--clearmodifiers", "--", "Return")
    if not ok:
        return R("No pude escribir.", False)
    if enter and mid is not None:
        got = atspi(lambda: _after_enter(_valid(rec), mid))
    else:
        time.sleep(0.12)
        got = atspi(_readback_ax, rec)
    if got is None or rec["role"] == Role.PASSWORD_TEXT:
        return R(f"Escribí «{text[:60]}» en «{rec['name']}»" + (" y pulsé Intro." if enter else "."))
    if enter:
        now = "sigue diciendo" if got == mid else "dice ahora"
        return R(f"Escribí «{text[:60]}» en «{rec['name']}» y pulsé Intro (el campo {now} «{got[:80]}»).")
    good = text in got
    return R((f"Escribí en «{rec['name']}»; ahora dice «{got[:120]}»." if good else
              f"Escribí, pero «{rec['name']}» dice «{got[:120]}», no lo esperado."), good)
=======
    pr = atspi(teclado.probe, rec) or {"stale": True}
    if pr.get("stale"):
        return R(f"El elemento [{n}] ya no existe. Vuelve a llamar a elementos." if n else
                 "El campo ya no existe; no escribí nada.", False)
    mode, note = teclado.effective_mode(mode, pr)
    if mode == "phrase" and pr["before"] is not None and teclado._find(pr["before"], phrase)[0] < 0:
        return R(f"No encontré «{phrase[:40]}» en {label}; no cambié nada.", False)

    def focus() -> str:
        if rec.get("activo"):  # the keys already go to it, though the app puts the focus on its list of suggestions
            return "" if on_main(st.active_xid) == rec["xid"] else "Otra ventana tomó el foco; no escribí nada."
        f = atspi(_focus_ax, rec) or {}
        if f.get("stale"):
            return "El campo ya no existe; no escribí nada."
        if not f.get("focused") and f.get("pt"):
            info = _alive(rec["xid"])
            if info and _inside(f["pt"], info["client"]):
                _click(*f["pt"])
                time.sleep(0.1)
                f = atspi(_focus_ax, rec) or {}
        if not f.get("focused"):
            return f"No pude poner el cursor en {label}; no escribí nada."
        if on_main(st.active_xid) != rec["xid"]:
            return "Otra ventana tomó el foco; no escribí nada."
        return ""

    def sees():
        for _ in range(6):
            time.sleep(0.08)
            got = atspi(teclado.readback, rec) or (None, -1)
            v = teclado.verify(pr, got, text, mode, phrase, secret)
            if v is not False:
                break
        if v is False and got[0] is not None and got[0] == teclado._norm(pr.get("before") or "") and text:
            # not wrong: unchanged. An editor that draws its own text publishes the new one a moment later
            for _ in range(8):
                time.sleep(0.15)
                got = atspi(teclado.readback, rec) or (None, -1)
                v = teclado.verify(pr, got, text, mode, phrase, secret)
                if v is not False:
                    break
            else:
                if (_alive(rec["xid"]) or {}).get("title") != titulo:  # «●»: the document changed, whatever it publishes
                    v = None
        return got, v

    before_w = on_main(teclado.windows_snapshot) if enter else None
    titulo = (_alive(rec["xid"]) or {}).get("title")
    ax_done = False
    direct = not rec["browser"] and not rec["terminal"] and pr["edit"] and (text or mode in ("all", "phrase"))
    if direct and not (mode == "phrase" and not text):
        r = atspi(teclado.ax_edit, rec, text, mode, phrase) or {}
        if r.get("ok"):
            got, v = sees()
            ax_done = v is not False
            if not ax_done and mode != "all":
                return R(f"Escribí, pero {label} no quedó como esperaba; míralo antes de seguir.", False)
    if not ax_done:
        e = focus()
        if e:
            return R(e, False)
        if mode == "phrase":
            r = atspi(teclado.select_phrase, rec, phrase) or {}
            if not r.get("ok"):
                return R(f"No pude seleccionar «{phrase[:40]}» en {label}; no escribí nada.", False)
            if not text:
                return R(f"Seleccioné «{phrase[:40]}» en {label} ({r.get('found', 1)} vez/veces en el texto; la "
                         "primera). Ahora Supr la borra o escribir la sustituye.")
        elif mode == "all":
            st.xdo("key", "--clearmodifiers", "--", "ctrl+a")
        elif mode == "end":
            st.xdo("key", "--clearmodifiers", "--", "ctrl+End")
        elif mode == "start":
            st.xdo("key", "--clearmodifiers", "--", "ctrl+Home")
        if on_main(st.active_xid) != rec["xid"]:
            return R("Otra ventana tomó el foco; no escribí nada.", False)
        ok = _type_text(text, rec["terminal"], secret) if text else (
            mode not in ("all", "phrase") or st.xdo("key", "--clearmodifiers", "--", "BackSpace"))
        if not ok:
            return R("No pude escribir.", False)
        got, v = sees()
        if v is False and mode == "all" and pr["edit"] and not rec["browser"]:
            if (atspi(teclado.ax_edit, rec, text, mode, phrase) or {}).get("ok"):
                got, v = sees()
    if enter:
        e = focus() if ax_done else ""  # written without the keyboard: the field must have the cursor for Intro
        if e or on_main(st.active_xid) != rec["xid"] or not st.xdo("key", "--clearmodifiers", "--", enter):
            return R(f"Escribí {shown} en {label}, pero no pude pulsar Intro (otra ventana tiene el foco).", False)
        time.sleep(0.3)
        ch = teclado.what_changed(before_w, on_main(teclado.windows_snapshot), rec["xid"])
        return R(f"Escribí {shown} en {label} y pulsé {'Mayús+Intro' if 'shift' in enter else 'Intro'}"
                 + (f": {ch}." if ch else ".") + note)
    gtxt, gn = got
    if v is False:
        return R(f"Escribí, pero {label} dice «{(gtxt or '')[:120]}», no lo esperado." if not secret else
                 f"Escribí, pero {label} no quedó con el largo esperado.", False)
    if v is None or secret:
        return R(f"Escribí {shown} en {label}" + ("" if secret else " (no pude comprobar lo que dice)") + "." + note)
    shown_now = f"ahora dice «{gtxt[:120]}»" if mode == "all" and gtxt is not None else f"quedó con {gn} caracteres"
    return R(f"Escribí {shown} en {label}; {shown_now}." + note)


def _escribir_ciego(info: dict, text: str, mode: str, enter: str, secret: bool) -> dict:
    """An app that publishes no fields (canvas, game): type where the cursor is, then look at the picture."""
    if mode == "all":
        st.xdo("key", "--clearmodifiers", "--", "ctrl+a")
    elif mode == "end":
        st.xdo("key", "--clearmodifiers", "--", "ctrl+End")
    elif mode == "start":
        st.xdo("key", "--clearmodifiers", "--", "ctrl+Home")
    if not _type_text(text, secret=secret):
        return R("No pude escribir.", False)
    if enter:
        time.sleep(0.05)
        st.xdo("key", "--clearmodifiers", "--", enter)
    seen = ""
    if not secret and 2 <= len(text) <= 60 and "\n" not in text:
        time.sleep(0.25)
        try:
            import vista  # noqa: PLC0415
            rows = vista.texto(info["xid"])
        except Exception:  # noqa: BLE001
            rows = None
        if rows is not None:
            flat = teclado._plain(vista.lineas(rows))
            seen = " Lo veo en la imagen." if teclado._plain(text) in flat else \
                " No lo veo en la imagen: compruébalo con leer o ver_pantalla."
    return R(f"Escribí {'(oculto)' if secret else '«' + text[:60] + '»'} en {info['desc']} donde estaba el cursor "
             "(la app no publica campos, no pude saber en cuál)." + seen + (" Pulsé Intro." if enter else ""))
>>>>>>> linux


VIDEO_KEYS = {"f", "F11", "shift+F11"}


def teclas(a: dict) -> dict:
    """Key combos in the window being worked on, in natural names: 'ctrl+t', 'control t', 'flecha abajo', 'F11',
    'abajo 5 veces', 'ctrl+c ctrl+v'. Unknown names are refused; what changed is reported when it can be seen."""
    combo = (a.get("teclas") or "").strip()
    if not combo:
        return R("Faltan las teclas.", False)
    if teclado._plain(combo).startswith(("soltar", "liberar")):  # the keyboard is held by a program, or a key stayed down
        import agarre
        ok, txt = agarre.soltar()
        return R(txt[:1].upper() + txt[1:] + "." if txt else "El teclado está libre: ningún programa lo tiene cogido.", ok)
    seq, perr = teclado.parse_keys(combo)  # gtk-thread-ok: keysym tables only, no display
    if perr:
        return R(perr, False)
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    if info["terminal"] and not (a.get("ventana") or a.get("xid")):
        return R(f"{info['desc']} es una terminal que no nombraste: no pulsé nada. Dime su nombre (ventana=...).",
                 False)
    if info["browser"] and len(seq) == 1 and seq[0] in VIDEO_KEYS:
        return R("Para pantalla completa no uso teclas: pantalla_completa_video (el vídeo) o ventana "
                 "pantalla_completa (la ventana). No pulsé nada.", False)
    front = on_main(st.active_xid) == info["xid"]
    if not st.activate_verified(info["xid"]):
        return R(f"No pude poner delante {info['desc']}; no pulsé nada.", False)
    set_target(info["xid"])
    if not front:
        time.sleep(0.1)  # the window manager says "active" a moment before the keyboard focus is there
    before = on_main(teclado.windows_snapshot)
    if before[1] != info["xid"]:
        return R(f"{info['desc']} perdió el foco antes de pulsar; no pulsé nada.", False)
    ok = st.xdo("key", "--clearmodifiers", "--delay", "40", "--", *seq, timeout=10 + len(seq))
    teclado.release_modifiers()
    if not ok:
        return R(f"No pude pulsar {combo}.", False)
    ch = ""
    for _ in range(6):  # as soon as something changes; 0.3 s when nothing visible does
        time.sleep(0.05)
        ch = teclado.what_changed(before, on_main(teclado.windows_snapshot), info["xid"])
        if ch:
            break
    if not ch and (cogido := teclado.asegurar(info["pid"])):  # the keys went to whoever held the keyboard
        if not agarrado(cogido):
            st.xdo("key", "--clearmodifiers", "--delay", "40", "--", *seq, timeout=10 + len(seq))
            time.sleep(0.15)
            ch = teclado.what_changed(before, on_main(teclado.windows_snapshot), info["xid"]) or "las repetí con el teclado ya libre"
            ch = f"{cogido}; {ch}"
        else:
            return R(f"Mis teclas no llegan a {info['desc']}: {cogido}.", False)
    return R(f"Pulsé {' '.join(seq)} en {info['desc']}: {ch}." if ch else
             f"Pulsé {' '.join(seq)} en {info['desc']}; no comprobé el efecto dentro de la ventana "
             "(ninguna ventana se abrió o cerró).")


def agarrado(_why: str = "") -> bool:
    import agarre
    return agarre.mirar()["tomado"]


def desplazar(a: dict) -> dict:
    centro = None
    down = not str(a.get("direccion", "abajo")).lower().startswith(("arr", "up"))
    if a.get("id") not in (None, ""):
        n, rec, err = _element(a)
        if rec is None:
            return R(err, False)

        p = _traer(rec) if not rec.get("ocr") else _ocr_place(rec)
        if p is None:
            return R(f"El elemento [{n}] ya no existe. Vuelve a llamar a elementos.", False)
        info = _alive(rec["xid"])
        if info and p[2] > 0 and _inside((p[0] + p[2] // 2, p[1] + p[3] // 2), info["client"]):
            if a.get("direccion") in (None, ""):
                return R(f"«{rec['name']}» está a la vista.", point=(p[0] + p[2] // 2, p[1] + p[3] // 2))
            centro = (p[0] + p[2] // 2, p[1] + p[3] // 2)  # with a direction: the wheel turns over that element's list
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    try:
        n = max(1, min(int(a.get("cantidad") or 5), 30))
    except ValueError:
        n = 5
    if not st.activate_verified(info["xid"]):
        return R(f"No pude poner delante {info['desc']}; no desplacé.", False)
    cx, cy, cw, ch = info["client"]
    mx, my, mw, mh = on_main(_monitor_rect, info)
    x = max(mx + 5, min(cx + cw // 2, mx + mw - 5))
    y = max(my + 5, min(cy + ch // 2, my + mh - 5))
    x, y = centro or (x, y)
    import efecto  # noqa: PLC0415
    f0 = efecto._foto(info["xid"])
    before = st.pointer_turn()
    ok = st.xdo("mousemove", str(x), str(y), "sleep", "0.02", "click", "--repeat", str(n), "--delay", "15",
                "5" if down else "4")
    if before is not None:
        st.pointer_back(before)
    if not ok:
        return R("No pude desplazar.", False)
    where = "abajo" if down else "arriba"
    for _ in range(8):  # a smooth scroll starts a moment later
        time.sleep(0.05)
        if len(efecto._dif(f0, efecto._foto(info["xid"])) or ()) > 6:
            return R(f"Desplacé {where} ({n}) en {info['desc']}.")
    return R(f"No se movió nada hacia {where} en {info['desc']}: ya está al final, o la lista es otra (da el id de uno de "
             "sus elementos con direccion).", False)


# ------------------------------------------------------------------ reading
def _clean_terminal(txt: str) -> str:
    lines, out, blank = txt.replace("\ufffc", "").splitlines(), [], 0
    for ln in lines:
        ln = ln.rstrip()
        blank = blank + 1 if not ln else 0
        if blank <= 1:
            out.append(ln)
    return "\n".join(out).strip()


def _poke(frame) -> None:
    """Touch a browser frame the way a screen reader does: Chromium turns its page accessibility on when an
    assistive client uses its tree."""
    try:
        frame.get_extents(Atspi.CoordType.SCREEN)
        frame.get_state_set()
        frame.get_interfaces()
        frame.get_attributes()
        for c in _children(frame, 10):
            c.get_role()
            c.get_state_set()
    except GLib.Error:
        pass


def _find_docs(frame, deadline: float, poke: bool = False) -> list:
    if poke:
        docs = _find_docs(frame, deadline)
        if docs:
            return docs
        _poke(frame)
        time.sleep(0.6)
    docs, stack, seen = [], [frame], 0
    while stack and seen < 3000 and time.monotonic() < deadline:
        node = stack.pop()
        seen += 1
        try:
            role = node.get_role()
        except GLib.Error:
            continue
        if role in DOCS:
            s = _states(node)
            if s is not None and s.contains(Atspi.StateType.SHOWING):
                docs.append(node)
            continue
        stack.extend(reversed(_children(node)))
    return docs


def _plain(node, depth: int = 0) -> str:
    """A node's text with its embedded children (\\ufffc) expanded."""
    t = _text(node, 600)
    kids = _children(node, 60) if "\ufffc" in t or not t else []
    if not t:
        return _name(node) if depth else " ".join(_plain(k, depth + 1) for k in kids[:20] if depth < 3)
    if "\ufffc" in t and depth < 3:
        parts = t.split("\ufffc")
        out = []
        for k, part in enumerate(parts):
            out.append(part)
            if k < len(kids):
                out.append(_plain(kids[k], depth + 1) or _name(kids[k]))
        t = "".join(out)
    return re.sub(r"\s+", " ", t).strip()


BLOCK = {Role.PARAGRAPH, Role.HEADING, Role.LIST_ITEM, Role.SECTION, Role.TABLE_ROW, Role.ARTICLE, Role.FORM,
         Role.LIST, Role.TABLE, Role.BLOCK_QUOTE, Role.FOOTER, Role.HEADER, Role.LANDMARK, Role.DESCRIPTION_LIST,
         Role.DESCRIPTION_TERM, Role.DESCRIPTION_VALUE, Role.CAPTION, Role.DIALOG}


def _flatten_page(doc, info: dict, limit: int, deadline: float, ids: bool) -> tuple[str, bool]:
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

    def tag(kind, node, role, name):
        if not ids:
            return name
        return f"[{kind} {_register(node, role, name, info)}] {name}"

    def visit(node, depth):
        if size[0] > limit or depth > 120 or time.monotonic() > deadline:
            cut[0] = True
            return
        try:
            role = node.get_role()
        except GLib.Error:
            return
        if role == Role.HEADING:
            flush()
            try:
                lvl = (node.get_attributes() or {}).get("level", "")
            except GLib.Error:
                lvl = ""
            txt = _plain(node) or _name(node)
            if txt:
                lines.append(f"[h{lvl}] {txt}")
                size[0] += len(txt) + 6
            return
        if role == Role.LINK:
            name = _name(node) or _plain(node)
            if name:
                cur.append(tag("enlace", node, role, name[:100]))
            return
        if role in (Role.PUSH_BUTTON, Role.TOGGLE_BUTTON):
            name = _name(node) or _plain(node)
            if name:
                cur.append(tag("botón", node, role, name[:80]))
            return
        if role in (Role.ENTRY, Role.PASSWORD_TEXT, Role.COMBO_BOX, Role.SPIN_BUTTON, Role.CHECK_BOX,
                    Role.RADIO_BUTTON):
            name = _name(node)
            v = _value(node, role)
            kind = "casilla" if role in (Role.CHECK_BOX, Role.RADIO_BUTTON) else "campo"
            cur.append(tag(kind, node, role, (name or "sin nombre")[:80]) + (f" = «{v}»" if v else ""))
            return
        if role in (Role.IMAGE, Role.IMAGE_MAP):
            name = _name(node)
            if name:
                cur.append(f"[imagen: {name[:80]}]")
            return
        block = role in BLOCK
        if block:
            flush()
            if role == Role.LIST_ITEM:
                cur.append("•")
        kids = _children(node, 400)
        t = _text(node, 4000)
        emb = kids
        if t and "\ufffc" in t and t.count("\ufffc") != len(kids):
            emb = [k for k in kids if _role(k) not in (Role.STATIC, Role.TEXT)]  # text leaves are inline
        if t and "\ufffc" in t and t.count("\ufffc") == len(emb):
            for k, part in enumerate(t.split("\ufffc")):
                cur.append(part)
                if k < len(emb):
                    visit(emb[k], depth + 1)
        elif t and "\ufffc" in t:  # cannot line them up: the children carry the text
            for c in kids:
                visit(c, depth + 1)
        else:
            if t:
                cur.append(t.replace("\ufffc", " "))
            for c in kids:
                if t and "\ufffc" not in t:
                    try:  # plain text leaves repeat the parent's text (Chromium exposes them as "static")
                        if c.get_role() in (Role.STATIC, Role.TEXT, Role.LABEL):
                            continue
                    except GLib.Error:
                        continue
                visit(c, depth + 1)
        if block:
            flush()

    visit(doc, 0)
    flush()
    return "\n".join(lines), cut[0]


def _leer_ax(info: dict | None, rec: dict | None) -> dict:
    deadline = time.monotonic() + WALK_DEADLINE
    if rec is not None:
        acc = _valid(rec)
        if acc is None:
            return {"error": "stale"}
        if rec["role"] == Role.TERMINAL:
            n = Atspi.Text.get_character_count(acc)
            return {"text": _clean_terminal(Atspi.Text.get_text(acc, max(0, n - 30000), n))[-6000:], "tail": True}
        nodes = [acc]
    else:
        app = _app_of(info["pid"])
        frame = _frame_of(app, info) if app is not None else None
        if frame is None:
            return {"error": "noframe"}
        if info["browser"]:
            docs = _find_docs(frame, deadline, poke=True)
            if docs:
                text, _cut = _flatten_page(docs[0], info, 6000, deadline, False)
                return {"text": text}
        nodes = [frame]
    chunks, stack, seen, size, tail = [], list(nodes), 0, 0, False
    while stack and seen < 5000 and size < 6000 and time.monotonic() < deadline:
        node = stack.pop()
        seen += 1
        try:
            role = node.get_role()
            s = node.get_state_set()
        except GLib.Error:
            continue
        if not s.contains(Atspi.StateType.SHOWING) and role not in (Role.FRAME, Role.APPLICATION) \
                and node not in nodes:
            continue
        if role == Role.TERMINAL:
            try:
                n = Atspi.Text.get_character_count(node)
                t = _clean_terminal(Atspi.Text.get_text(node, max(0, n - 30000), n))
            except GLib.Error:
                t = ""
            if t:
                chunks.append(t[-6000:])
                size += min(len(t), 6000)
                tail = True
            continue
        if role in TEXT_ROLES or role == Role.COMBO_BOX:
            if role == Role.COMBO_BOX:
                t = _value(node, role)
            else:
                t = re.sub(r"[ \t]+", " ", _text(node, 1500).replace("\ufffc", " ")).strip()
                if not t and role in NAMED_TEXT:  # Qt labels and list rows have no text interface: their name
                    t = _name(node)
            if t and (not chunks or chunks[-1] != t):
                chunks.append(t)
                size += len(t)
            if role in (Role.PARAGRAPH, Role.LINK, Role.HEADING, Role.LABEL, Role.LIST_ITEM):
                continue
            if role == Role.COMBO_BOX and not s.contains(Atspi.StateType.EDITABLE):
                continue  # its list of choices is not what it shows
        stack.extend(reversed(_children(node, 400)))
    return {"text": "\n".join(chunks), "tail": tail}


def _meaningful(text: str, title: str) -> str:
    """Drop the window title and the window-manager buttons. What remains is the window's own text."""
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


def _editor_fallback(info: dict) -> str:
    """Chromium/Electron publishes an empty frame unless it was started with the renderer flag.
    The open file (or the project) is still on disk: read that, no cloud and no full-disk search."""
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
        r = atspi(_leer_ax, None, rec)
        where = f"«{rec['name']}»"
    else:
        info, err = _resolve(a)
        if info is None:
            return R(err, False)
        dlg = None if info["browser"] or a.get("_sin_dialogo") else _dialogo(info)
        if dlg is not None:  # what is in front is read first
            top, back = leer({"xid": hex(dlg["xid"])}), leer({"xid": hex(info["xid"]), "_sin_dialogo": True})
            if top["ok"]:
                return R(f"Diálogo delante, «{dlg['title'][:60]}»:\n{top['text'][:2500]}"
                         + (f"\n\nDetrás:\n{back['text']}" if back["ok"] else ""))
            return back
        r = atspi(_leer_ax, info, None)
        where = info["desc"]
        # With the flag, Chromium builds the tree on the first touch. Without it, touching does
        # nothing: don't wait. One retry, then stop.
        # (CEF apps such as game launchers lose the flag on the way and still publish: the retry is for both)
        if not _meaningful(r.get("text") or "", info["title"]) and st.chromium_argv(info["pid"]) is not None:
            def again():
                app = _app_of(info["pid"])
                frame = _frame_of(app, info) if app is not None else None
                if frame is not None:
                    _poke(frame)
                    time.sleep(0.35)
                return _leer_ax(info, None)

            r2 = atspi(again, timeout=8)
            if r2:
                r = r2
    if r.get("error") == "stale":
        return R("Ese elemento ya no existe. Vuelve a llamar a elementos.", False)
    text = r.get("text") or ""
    if not r.get("tail"):  # a terminal's screen is kept as it is
        text = _meaningful(text, (info or {}).get("title") or "")
    if not text and info is not None and not r.get("tail"):
        alt = _editor_fallback(info)
        if alt:
            return R(alt)
        rows, _why = _ocr_rows(info)
        if rows:
            import vista  # noqa: PLC0415
            return R(f"{where} (leído de su imagen, aquí; para pulsar: elementos)\n" + vista.lineas(rows)[:6000])
    if r.get("error"):
<<<<<<< nuestro
        hint = REOPEN_A11Y if info is not None and st.renderer_a11y_off(info["pid"]) else ""
        return R(f"{where} no expone su texto por accesibilidad.{hint}", False)
    if not text:
        hint = REOPEN_A11Y if info is not None and st.renderer_a11y_off(info["pid"]) else ""
=======
        return R(f"{where} no expone su texto por accesibilidad.{_mute_hint(info) if info is not None else ''}", False)
    if not text:
        hint = _mute_hint(info) if info is not None else ""
>>>>>>> linux
        return R(f"No encontré texto legible en {where}.{hint}", False)
    if r.get("tail"):
        return R(f"(final de {where})\n" + text[-6000:])
    return R(text[:6000] + ("\n(sigue…)" if len(text) > 6000 else ""))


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
        app = _app_of(info["pid"])
        frame = _frame_of(app, info) if app is not None else None
        if frame is None:
            return None
        deadline = time.monotonic() + WALK_DEADLINE + 1.0
        docs = _find_docs(frame, deadline, poke=True)
        if not docs:
            return None
        doc = next((d for d in docs if _ext(d)[2] > 0), docs[0])
        text, cut = _flatten_page(doc, info, start + limit, deadline, True)
        return {"title": _name(doc), "text": text, "cut": cut}

    r = atspi(ax, timeout=12)
    if r is None:
        return R(f"{info['desc']} no expone la página por accesibilidad (o no es un navegador). Prueba leer, o "
                 "ver_pantalla como último recurso.", False)
    set_target(info["xid"])
    body = r["text"][start:start + limit]
    more = len(r["text"]) > start + limit or r["cut"]
    return R(f"Página «{r['title']}» ({info['desc']}):\n{body}"
             + (f"\n(sigue: leer_pagina desde={start + limit})" if more else ""))


def _mark(rect, label: str, small: bool) -> bool:
    """Draw the pointing mark on the overlay (id "senal" replaces the previous one)."""
    x, y, w, h = [int(v) for v in rect]
    pad = 8 if small else 4
    cmd = {"forma": "circulo" if small else "rect", "x": x - pad, "y": y - pad, "w": w + 2 * pad, "h": h + 2 * pad,
           "texto": label[:40], "id": "senal", "segundos": 7}
    try:
        on_main(lambda: _overlay().draw([cmd]))
        return True
    except Exception:  # noqa: BLE001  (overlay missing: the Drop still flies to the point)
        return False


def _pointed(text: str, rect, label: str, small: bool) -> dict:
    x, y, w, h = rect
    drawn = _mark(rect, label, small)
    return R(text + (" Lo marqué en pantalla." if drawn else " (no pude dibujar la marca)."),
             point=(x + w // 2, y + h // 2), rect=tuple(rect), label=label)


def senalar(a: dict) -> dict:
    """Point at something and mark it on screen: an element id, a taskbar icon, a window or an app."""
    if a.get("id") not in (None, ""):
        n, rec, err = _element(a)
        if rec is None:
            return R(err, False)
<<<<<<< nuestro
        e = _el_rect(rec)
=======
        e = _rect_of(rec)
>>>>>>> linux
        if not e or e[2] <= 0:
            return R(f"El elemento [{n}] ya no está en pantalla.", False)
        return _pointed(f"Señalé «{rec['name']}».", e, rec["name"], e[2] * e[3] < 200 * 200)
    what = str(a.get("que") or "").strip()
    if not what:
        return R("Dime qué señalar (que=...) o un id.", False)
    it, _, sim = _taskbar_item(what)
    if it is not None:
        heard = f" (entendí «{what}»)" if sim is not None else ""
        return _pointed(f"«{it['name']}» está en la barra de tareas{heard}.", (it["x"], it["y"], it["w"], it["h"]),
                        it["name"], True)
    info, _err = _resolve({"ventana": what})
    if info is not None:
        return _pointed(f"Es la ventana {info['desc']}.", info["geom"], st.strip_browser(info["title"])[:40], False)
    app = st.find_app(what)
    if app is not None:
        it, _, _sim = _taskbar_item(app.get_name() or "")
        if it is not None:
            return _pointed(f"«{it['name']}» está en la barra de tareas.", (it["x"], it["y"], it["w"], it["h"]),
                            it["name"], True)
        w = on_main(lambda: (lambda x: _info(x) if x else None)(st.app_running(app)))
        if w is not None:
            return _pointed(f"{app.get_name()} está abierta: {w['desc']}.", w["geom"], app.get_name(), False)
        return R(f"{app.get_name()} está instalada pero no está en la barra ni abierta. Puedo abrirla o anclarla.")
    return R(f"No encontré «{what}» en pantalla.", False)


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

    def win_check():
        for w in st.windows():
            if val in st.norm(f"{st.window_app(w)} {w.get_name()}"):
                return _info(w)
        return None

    def el_check():
        app = _app_of(info["pid"])
        frame = _frame_of(app, info) if app is not None else None
        if frame is None:
            return None
        items = []
        import efecto  # noqa: PLC0415
        for root in efecto.raices(info) or [frame]:  # its dialogs and menus too
            items = items or _walk_items(root, {**info, "geom": _ext(root)}, val, 1, time.monotonic() + 0.8, False, [])
        if items:
            node, role, name, _extra = items[0]
            return f"[{_register(node, role, name, info)}] {ROLE_ES.get(role, role.value_nick)} «{name}»"
        return None

    mute = [False]  # the app publishes no text of its own: its picture is read instead (~0.1-1 s a look)

    def text_check():
        t = _leer_ax(info, None).get("text") or ""
        mute[0] = not _meaningful(t, info["title"])
        return val in st.norm(t)

    def seen_check():
        return mute[0] and any(val in st.norm(r["text"]) for r in _ocr_rows(info)[0])

    while True:
        if que.startswith("vent"):
            got = on_main(win_check)
            if got:
                set_target(got["xid"])
                return R(f"Apareció {got['desc']} ({time.monotonic() - t0:.1f} s).")
        elif que.startswith("elem"):
            got = atspi(el_check)
            if not got and (mute[0] or atspi(lambda: text_check() or mute[0])) and mute[0]:
                got = next(iter(_ocr_list(info, val, 1)), None)
            if got:
                return R(f"Apareció {got} ({time.monotonic() - t0:.1f} s).")
        else:
            title = (_alive(info["xid"]) or {}).get("title", "")
            if val in st.norm(title) or atspi(text_check) or seen_check():
                return R(f"Apareció «{a.get('valor')}» en {info['desc']} ({time.monotonic() - t0:.1f} s).")
        if time.monotonic() - t0 > timeout:
            return R(f"Esperé {timeout:.0f} s y «{a.get('valor')}» no apareció.", False)
        time.sleep(0.15)


# ------------------------------------------------------------------ media (MPRIS), video fullscreen
def _match_title(a: str, b: str) -> bool:
    a, b = st.norm(a), st.norm(st.strip_browser(b))
    if not a or not b:
        return False
    return a == b or (len(a) >= 4 and a in b) or (len(b) >= 4 and b in a)


def _players_with_tabs() -> list[dict]:
    """MPRIS players, each with the browser tab it belongs to (by title/URL and browser process)."""
    ps = st.players()
    try:
        sess = st._session_windows()
    except Exception:  # noqa: BLE001
        sess = []
    for p in ps:
        p["tab"] = None
        for browser, w, tabs, active in sess:
            if not (browser in p["proc"] or (w and w["pid"] == p["pid"])):
                continue
            hits = [i for i, t in enumerate(tabs)
                    if (p["url"] and p["url"] == t["url"]) or _match_title(p["title"], t["title"])]
            if hits:
                i = active if active in hits else hits[0]
                p["tab"] = {"browser": browser, "window": w, "tabs": tabs, "active": active, "i": i,
                            "title": tabs[i]["title"]}
                break
    return ps


STATUS_ES = {"Playing": "reproduciendo", "Paused": "en pausa", "Stopped": "parado"}


def _pdesc(p: dict) -> str:
    what = f"«{p['title']}»" + (f" de {p['artist']}" if p["artist"] else "") if p["title"] else "(sin título)"
    tab = ""
    if p.get("tab"):
        t = p["tab"]
        win = f" de la ventana xid {t['window']['xid']:#x}" if t["window"] else ""
        tab = f", pestaña {t['i'] + 1} «{t['title'][:50]}»{win}"
    return f"{p['identity']}: {what} ({STATUS_ES.get(p['status'], p['status'])}{tab})"


def reproduciendo(_a: dict) -> dict:
    ps = _players_with_tabs()
    if not ps:
        return R("No hay ningún reproductor con sesión de medios (nada suena ni está en pausa).")
    return R("Reproductores:\n" + "\n".join(f"{i}. {_pdesc(p)}" for i, p in enumerate(ps, 1)))


def _site_key(tab_title: str, url: str) -> str:
    h = st._host(url) if url else ""
    if "youtube" in h or "youtube" in st.norm(tab_title):
        return "k"
    return "space"


def _focus_page(xid: int, info: dict) -> bool:
    """Keyboard focus on the web page (not the address bar), through accessibility when available."""

    def ax():
        app = _app_of(info["pid"])
        frame = _frame_of(app, info) if app is not None else None
        docs = _find_docs(frame, time.monotonic() + 1.0) if frame is not None else []
        if not docs:
            return None
        try:
            docs[0].grab_focus()
        except (GLib.Error, AttributeError):
            return False
        return True

    try:
        return bool(atspi(ax, timeout=3))
    except TimeoutError:
        return False


def _wait_player(pred, timeout: float = 1.5):
    t0 = time.monotonic()
    while True:
        ps = _players_with_tabs()
        hit = next((p for p in ps if pred(p)), None)
        if hit or time.monotonic() - t0 > timeout:
            return hit
        time.sleep(0.15)


def media(a: dict) -> dict:
    acc = st.norm(a.get("accion") or "estado")
    acc = {"reproducir": "play", "play": "play", "pausa": "pause", "pausar": "pause", "pause": "pause",
           "alternar": "toggle", "toggle": "toggle", "siguiente": "next", "next": "next", "anterior": "prev",
           "prev": "prev", "previous": "prev", "adelantar": "seek", "atrasar": "seek", "seek": "seek",
           "estado": "status", "status": "status", "parar": "stop", "stop": "stop", "mute": "mute", "silenciar": "mute",
           "silencio": "mute", "unmute": "unmute", "activar": "unmute", "volume": "volume", "volumen": "volume"}.get(acc.split(" ")[0], acc)
    import sonido  # every source of sound at once: apps, tabs, players
    if acc == "status":
        return sonido.texto(a)
    q = alias("media", a).get("pestana") or a.get("titulo") or ""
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
    ps = _players_with_tabs()
    if app_q:
        ps = [p for p in ps if app_q in st.norm(f"{p['identity']} {p['proc']} {p['bus']}")]
    if q:
        mine = [p for p in ps if _match_title(q, p["title"]) or (p.get("tab") and (
            _match_title(q, p["tab"]["title"]) or st.norm(q) in st.norm(p["tab"]["tabs"][p["tab"]["i"]]["url"])))]
        if not mine:
            return _media_keys(q, acc)
        ps = mine
    if not ps:
        return R("No hay ningún reproductor con sesión de medios" + (f" de «{app_q}»" if app_q else "") + ".", False)
    if len(ps) > 1:
        want = {"pause": "Playing", "toggle": "Playing", "stop": "Playing", "next": "Playing", "prev": "Playing",
                "seek": "Playing", "play": "Paused"}[acc]
        pref = [p for p in ps if p["status"] == want]
        if len(pref) == 1:
            ps = pref
        else:
            rows = "\n".join(f"{i}. {_pdesc(p)}" for i, p in enumerate(ps, 1))
            return R(f"Hay {len(ps)} reproductores; no toqué ninguno. Dime cuál (pestana o app):\n{rows}", False)
    p = ps[0]
    before = p["status"]
    if acc == "pause" and before != "Playing":
        return R(f"Ya estaba en pausa: {_pdesc(p)}", contar=True)
    if acc == "play" and before == "Playing":
        return R(f"Ya se estaba reproduciendo: {_pdesc(p)}", contar=True)
    method, args, expect = {
        "play": ("Play", None, "Playing"), "pause": ("Pause", None, "Paused"),
        "toggle": ("PlayPause", None, "Paused" if before == "Playing" else "Playing"),
        "stop": ("Stop", None, None), "next": ("Next", None, None), "prev": ("Previous", None, None),
        "seek": ("Seek", None, None)}[acc]
    if acc == "seek":
        try:
            secs = float(str(a.get("valor") or "10").replace(",", "."))
        except ValueError:
            secs = 10.0
        if st.norm(a.get("accion") or "").startswith("atras"):
            secs = -abs(secs)
        args = GLib.Variant("(x)", (int(secs * 1_000_000),))
    if not st.player_call(p["bus"], method, args):
        return R(f"El reproductor no aceptó {method}: {_pdesc(p)}", False)
    if expect:
        t0 = time.monotonic()
        status = before
        while time.monotonic() - t0 < 1.5:
            time.sleep(0.1)
            status = st.player_status(p["bus"])
            if status == expect:
                break
        p["status"] = status
        ok = status == expect
        return R((f"Hecho: {_pdesc(p)}" if ok else f"Lo pedí ({method}) pero sigue {STATUS_ES.get(status, status)}: "
                  f"{_pdesc(p)}"), ok)
    time.sleep(0.3)
    after = next((x for x in st.players() if x["bus"] == p["bus"]), p)
    after["tab"] = p.get("tab")
    return R(f"Hecho ({method}): {_pdesc(after)}")


def _media_keys(q: str, acc: str) -> dict:
    """The tab has no media session: go to it, focus the page and press the site's play key; verify by MPRIS."""
    hit = st._find_tab(q)
    if hit is None or hit[2] is None:
        return R(f"No encontré ningún reproductor ni pestaña «{q}».", False)
    _s, browser, w, tabs, active, i = hit
    if acc in ("pause", "stop"):
        return R(f"En la pestaña «{tabs[i]['title'][:60]}» no suena nada (no tiene sesión de medios).")
    if acc not in ("play", "toggle"):
        return R(f"La pestaña «{tabs[i]['title'][:60]}» no tiene sesión de medios; solo puedo intentar reproducir.",
                 False)
    if not st._goto_tab(w, tabs, active, i):
        return R(f"No pude ponerme en la pestaña «{tabs[i]['title'][:60]}»; no pulsé nada.", False)
    info = _alive(w["xid"])
    if info is None:
        return R("La ventana del navegador desapareció.", False)
    focused = _focus_page(w["xid"], info)
    key = _site_key(tabs[i]["title"], tabs[i]["url"])
    if not st.send_keys(w["xid"], key):
        return R("No pude pulsar la tecla de reproducir.", False)
    p = _wait_player(lambda p: p["status"] == "Playing" and p.get("tab") and p["tab"]["window"]
                     and p["tab"]["window"]["xid"] == w["xid"] and _match_title(p["tab"]["title"], tabs[i]["title"]),
                     2.0)
    kname = "espacio" if key == "space" else key
    if p:
        return R(f"Pulsé {kname} en la pestaña «{tabs[i]['title'][:60]}» y ya suena: {_pdesc(p)}")
    return R(f"Pulsé {kname} una vez en la pestaña «{tabs[i]['title'][:60]}», pero no veo que se reproduzca"
             + ("" if focused else " (no pude comprobar que la página tuviera el foco)")
             + ". No lo repito a ciegas.", False)


def pantalla_completa_video(a: dict) -> dict:
    """The VIDEO in a web page to fullscreen (key f once, verified), or out of it (salir=si: Escape once)."""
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
            on_main(lambda: (lambda w: w and w.set_fullscreen(False))(st.by_xid(xid)))
            got = _wait_state(xid, lambda i: not i["fs"], 1.0)
        ok = bool(got and not got["fs"])
        if ok:
            _window_fs.discard(xid)
        return R("Salí de pantalla completa." if ok else "Pulsé Escape una vez pero sigue a pantalla completa.", ok)
    def dice(op: str = "estado") -> str:
        import aura_browser  # noqa: PLC0415
        return aura_browser.video(xid, op) if info["browser"] else ""

    est = dice()
    if info["fs"]:
        if "pantalla completa" in est:
            return R(f"El vídeo ya estaba a pantalla completa ({info['desc']}).")
        if xid not in _window_fs and not est:
            return R(f"Ya está a pantalla completa ({info['desc']}); no pulsé nada para no quitarla. Si lo que está "
                     "así es la ventana y no el vídeo, usa primero salir=si.")
        on_main(lambda: (lambda w: w and w.set_fullscreen(False))(st.by_xid(xid)))  # we made the WINDOW fullscreen
        got = _wait_state(xid, lambda i: not i["fs"], 1.2)
        if not got or got["fs"]:
            return R("La ventana estaba a pantalla completa y no pude quitarla; no pulsé f.", False)
        _window_fs.discard(xid)
        time.sleep(0.2)
    if info["browser"]:
        _focus_page(xid, info)
    dice("armar")  # with the extension, that real key is enough: it does not depend on what the page does with «f»
    key = str(a.get("tecla") or "f")
    if not st.send_keys(xid, key):
        return R(f"No pude pulsar {key}.", False)
    got = _wait_state(xid, lambda i: i["fs"], 1.5)
    if got and got["fs"]:
        return R(f"El vídeo está a pantalla completa ({got['desc']}).")
    return R(f"Pulsé {key} una vez pero no se puso a pantalla completa (quizá la página no tenía el foco o no hay "
             "vídeo). No lo repito a ciegas.", False)


# ------------------------------------------------------------------ volume, notifications
def _pactl(*args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=4)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def _vol_now() -> tuple[int | None, bool | None]:
    _rc, out = _pactl("get-sink-volume", "@DEFAULT_SINK@")
    m = re.search(r"(\d+)%", out)
    _rc, mute = _pactl("get-sink-mute", "@DEFAULT_SINK@")
    muted = None if not mute else bool(re.search(r":\s*(yes|sí|si)\b", mute, re.I))
    return (int(m.group(1)) if m else None), muted


def volumen(a: dict) -> dict:
    acc = st.norm(a.get("accion") or "estado")
    cur, muted = _vol_now()
    if cur is None:
        return R("No pude leer el volumen (pactl).", False)
    try:
        val = int(float(str(a.get("valor") or "").replace("%", "").replace(",", ".") or 0))
    except ValueError:
        val = 0
    if acc.startswith(("est", "como", "cuanto")):
        return R(f"Volumen {cur}%" + (" (silenciado)" if muted else "") + ".")
    if acc.startswith("silen"):
        rc, _ = _pactl("set-sink-mute", "@DEFAULT_SINK@", "1")
    elif acc.startswith(("activ", "quitar", "desilen", "unmute")):
        rc, _ = _pactl("set-sink-mute", "@DEFAULT_SINK@", "0")
    elif acc.startswith(("sub", "baj", "fij", "pon")):
        if acc.startswith("sub"):
            new = cur + (val or 10)
            new = min(new, max(cur, 100))
        elif acc.startswith("baj"):
            new = max(0, cur - (val or 10))
        else:
            new = max(0, min(val, 150))
        rc, _ = _pactl("set-sink-volume", "@DEFAULT_SINK@", f"{new}%")
        if rc == 0 and muted and not acc.startswith("baj"):
            _pactl("set-sink-mute", "@DEFAULT_SINK@", "0")
    else:
        return R("accion: estado, subir, bajar, fijar, silenciar o activar.", False)
    now, muted2 = _vol_now()
    return R(f"Volumen {now}%" + (" (silenciado)" if muted2 else "") + "." if rc == 0 else
             "pactl no aceptó el cambio.", rc == 0)


def notificar(a: dict) -> dict:
    title = str(a.get("titulo") or "Aura").strip()
    body = str(a.get("texto") or "").strip()
    args = ["notify-send", "-a", "Aura"]
    if st.norm(a.get("urgencia") or "") in ("alta", "critica", "critical"):
        args += ["-u", "critical"]
    try:
        rc = subprocess.run([*args, "--", title, body], capture_output=True, timeout=5).returncode
    except (OSError, subprocess.TimeoutExpired):
        rc = 1
    return R(f"Notificación mostrada: «{title}»." if rc == 0 else "No pude mostrar la notificación.", rc == 0)


# ------------------------------------------------------------------ vision (last resort)
def _grab(rect) -> tuple[bytes, tuple]:
    """Main thread: one JPEG of a screen rectangle, at most 1280 px wide."""
    root = Gdk.get_default_root_window()
    x, y, w, h = rect
    pb = Gdk.pixbuf_get_from_window(root, x, y, w, h)
    if pb is None:
        raise RuntimeError("no pude capturar la pantalla")
    return _jpeg(pb), (x, y, w, h)


def _jpeg(pb) -> bytes:
    """Main thread: a pixbuf as JPEG, at most 1280 px wide."""
    w, h = pb.get_width(), pb.get_height()
    s = min(1.0, 1280 / max(1, w))
    if s < 1.0:
        pb = pb.scale_simple(max(1, int(w * s)), max(1, int(h * s)), GdkPixbuf.InterpType.BILINEAR)
    _ok, buf = pb.save_to_bufferv("jpeg", ["quality"], ["70"])
    return bytes(buf)


def _own_picture(info: dict) -> tuple | None:
    """(Pic, x, y) of the window's own pixels: what covers it (another app, my drop and bubbles) is not in it.
    A minimised window is put in front first. None = not possible (the caller grabs the screen with it in front)."""
    try:
        import vista  # noqa: PLC0415
        own = vista.ventana(info["xid"])
        if own is None and st.activate_verified(info["xid"]):
            time.sleep(0.4)
            own = vista.ventana(info["xid"])
        return own
    except Exception:  # noqa: BLE001  (no X picture here: the screen grab below)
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
        rect = on_main(lambda: (lambda d: (lambda m: (m.x, m.y, m.width, m.height))(
            (d.get_primary_monitor() or d.get_monitor(0)).get_geometry()))(Gdk.Display.get_default()))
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
            jpeg = on_main(_jpeg, pic.pixbuf)
        else:
            if info is not None:  # its picture is not available: in front first, so the grab is of IT
                st.activate_verified(info["xid"])
                time.sleep(0.25)
                info = _alive(info["xid"]) or info
                rect = info["geom"]
            jpeg, rect = on_main(_grab, rect)
        rx, ry, rw, rh = rect
        _shot_add(info["xid"] if info else 0, info["geom"] if info else None, rect)
        out = ask_vision(jpeg, question, key)
    except Exception as exc:  # noqa: BLE001
        return R(f"No pude mirar la pantalla: {type(exc).__name__}: {str(exc)[:200]}", False)
    rows = []
    with _lock:
        _boxes.clear()
        for k, el in enumerate((out.get("elementos") or [])[:12], 1):
            try:
                y0, x0, y1, x1 = [float(v) for v in el.get("box_2d")]
            except (TypeError, ValueError):
                continue
            x, y = rx + int(x0 / 1000 * rw), ry + int(y0 / 1000 * rh)
            w, h = max(1, int((x1 - x0) / 1000 * rw)), max(1, int((y1 - y0) / 1000 * rh))
            label = str(el.get("etiqueta") or "")[:60]
            _boxes[k] = (x, y, w, h, label)
            rows.append(f"[caja {k}] «{label}» en x={x}, y={y}, {w}x{h} (centro {x + w // 2}, {y + h // 2})")
    where = info["desc"] if info else "la pantalla"
    return R(f"Vi {where}: {out.get('respuesta', '')}" + ("\n" + "\n".join(rows) if rows else "")
             + "\n(Coordenadas de pantalla: clic x,y o dibujar con caja=N.)")


# ------------------------------------------------------------------ drawing (overlay.py)
SHAPES = ("circulo", "rect", "resaltar", "flecha", "etiqueta", "paso", "nota", "linea")


def _overlay():
    """The drawing layer of the running interface: Qt's (ui_qt/dibujo.py) or GTK's (overlay.py)."""
    import bucle  # noqa: PLC0415

    if bucle.nombre() == "qt":
        from ui_qt import dibujo  # noqa: PLC0415  (transparent, click-through)

        return dibujo.get()
    import overlay  # noqa: PLC0415  (DIBUJO's module; may not exist yet)

    return overlay.get()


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
        if c["forma"] == "circulo" or c["forma"] in SHAPES:
            pass
        else:
            notes.append(f"forma desconocida «{c['forma']}»")
            continue
        rect = None
        if f.get("elemento") not in (None, ""):
            n, rec, err = _element({"id": f["elemento"]})
            if rec is None:
                notes.append(err)
                continue
<<<<<<< nuestro
            e = _el_rect(rec)
=======
            e = _rect_of(rec)
>>>>>>> linux
            if not e or e[2] <= 0:
                notes.append(f"el elemento [{n}] ya no está en pantalla")
                continue
            rect = e
        elif f.get("caja") not in (None, ""):
            try:
                b = _boxes.get(int(f["caja"]))
            except ValueError:
                b = None
            if b is None:
                notes.append(f"no hay caja {f['caja']}")
                continue
            rect = b[:4]
        elif f.get("ventana") or f.get("xid"):
            info, err = _resolve({"ventana": f.get("ventana"), "xid": f.get("xid")})
            if info is None:
                notes.append(err.split("\n")[0])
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
        rid = on_main(lambda: _overlay().draw(cmds))
    except (ImportError, AttributeError) as exc:
        return R(f"Dibujo no disponible ({type(exc).__name__}).", False)
    first = cmds[0]
    pt = (first["x"] + first.get("w", 0) // 2, first["y"] + first.get("h", 0) // 2) if "x" in first else None
    rid = str(rid or "")
    msg = rid if " " in rid else f"Dibujé {len(cmds)} forma(s) (id {rid})."
    return R(msg + (f" Avisos: {'; '.join(notes)}" if notes else ""), point=pt)


def borrar_dibujos(a: dict) -> dict:
    try:
        on_main(lambda: _overlay().clear(a.get("id") or None))
    except (ImportError, AttributeError) as exc:
        return R(f"Dibujo no disponible ({type(exc).__name__}).", False)
    return R("Borré " + (f"el dibujo {a['id']}." if a.get("id") else "los dibujos."))


# ------------------------------------------------------------------ apps, web, tabs (wrappers)
FAIL_RE = comun.FAIL_RE
_wrap = comun.wrap


def portapapeles(a: dict) -> dict:
    if a.get("texto"):
        on_main(_clipboard_set, str(a["texto"]), True)
        return R("Copiado al portapapeles.")
    t = on_main(_clipboard_text)
    return R(f"Portapapeles: «{t[:2000]}»" if t else "El portapapeles está vacío.")


# ------------------------------------------------------------------ shell
# Commands that run without asking. Three layers, all must agree: (1) SAFE, a closed list of read-only
# commands with their safe forms; (2) DENY, things that change the system, show the environment or read private
# data, whatever the command; (3) rutinas.is_readonly() when available (its own read-only parser), except for
# the X11/desktop queries it does not know, which SAFE pins down exactly.
SAFE = re.compile(r"^\s*(ls|pwd|head|tail|grep|rg|which|whereis|ps|df|du|free|uptime|uname|whoami|date|"
                  r"echo|wc|file|stat|lsblk|nproc|lscpu|ip -?br? a(ddr)?|ip a(ddr)?( show)?( dev [\w.-]+)?\s*$|"
                  r"git (status|log|diff|show|remote -v)|"
                  r"git branch( -a| -v| -vv| --list)?\s*$|wmctrl -l\s*$|xdotool getmouselocation\s*$|"
                  r"xdotool getactivewindow( getwindowname)?\s*$|pactl (info|list)|systemctl --user status|"
                  r"journalctl --user -n)\b[^;&|`$><\n\r\\]*$")
DESKTOP_QUERY = re.compile(r"^\s*(wmctrl -l|xdotool getmouselocation|xdotool getactivewindow( getwindowname)?)\s*$")
DENY = re.compile(
    # secrets and credentials
    r"\.env\b|\.ssh|id_rsa|id_ed25519|credential|secret|token|passw|\.netrc|\.pgpass|keyring|\.gnupg|shadow|"
    # private data: shell/app histories, browser profiles (cookies, logins, history)
    r"histor|\.lesshst|cookie|login ?data|logins\.json|key[34]\.db|web ?data|places\.sqlite|\.mozilla|"
    r"bravesoftware|google-chrome|chromium|vivaldi|microsoft-edge|librewolf|"
    # the environment of processes (/proc/N/environ; ps e/eww/auxe is checked in _ps_env)
    r"environ|"
    # changing things: date/ip/journalctl/git extras/grep preprocessors/output files
    r"--set\b|\bdate\b.*\s-s\b|--vacuum|--rotate|--flush|--setup-keys|\bip\b.*\b(add|del|flush|change|"
    r"replace|set|link set|route add)\b|--pre\b|--output\b|--ext-diff|--exec\b", re.I)
SECRET = DENY  # old name


PS_ARG_OPTS = {"-o", "-O", "-C", "-p", "-q", "-u", "-U", "-g", "-G", "-t", "-s", "--sort", "--pid", "--ppid",
               "--user", "--group", "--format", "-k", "--cols", "--rows", "-w"}


def _ps_env(cmd: str) -> bool:
    """ps with the BSD "e" option (ps e, ps eww, ps auxe): prints every process's environment variables."""
    words = cmd.split()
    if not words or os.path.basename(words[0]) != "ps":
        return False
    for i, w in enumerate(words[1:], 1):
        if w.startswith("-") or words[i - 1] in PS_ARG_OPTS:
            continue
        if re.fullmatch(r"[a-zA-Z]+", w) and "e" in w:
            return True
    return False


def is_safe(cmd: str) -> bool:
    cmd = cmd or ""
    if not SAFE.match(cmd) or DENY.search(cmd) or _ps_env(cmd):
        return False
    if DESKTOP_QUERY.match(cmd):
        return True
    try:
        import rutinas
    except Exception:  # noqa: BLE001  (without rutinas, SAFE + DENY alone decide)
        return True
    try:
        return bool(rutinas.is_readonly(cmd))
    except Exception:  # noqa: BLE001
        return False


<<<<<<< nuestro
=======
ASKPASS = Path.home() / ".local/share/aura/askpass.sh"


def _askpass(dada: bool = False) -> str:
    """sudo's password asked by the SYSTEM's own dialog (zenity): it goes from the dialog to sudo, never through
    Aura (she neither sees nor stores it). '' when there is no dialog program."""
    if dada:  # he already told her: the script only repeats what is in the environment of that one command
        f = ASKPASS.with_name("askpass-dada.sh")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('#!/bin/sh\nprintf "%s\\n" "$AURA_SUDO"\n')
        f.chmod(0o700)
        return str(f)
    if not shutil.which("zenity"):
        return ""
    body = ('#!/bin/sh\nexec zenity --password --title="Aura: contraseña de administrador" '
            '--timeout=120 2>/dev/null\n')
    try:
        if not ASKPASS.exists() or ASKPASS.read_text() != body:
            ASKPASS.parent.mkdir(parents=True, exist_ok=True)
            ASKPASS.write_text(body)
            ASKPASS.chmod(0o700)
        return str(ASKPASS)
    except OSError:
        return ""


def _comando_env(cmd: str, clave: str = "") -> tuple[dict, str]:
    """A command never waits for a keyboard nobody is at (pager, «[Y/n]», git asking a password) and never sees
    Aura's own keys (`env` would have sent them to the model). `sudo` asks with the system dialog (sudo -A)."""
    env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", k, re.I)}
    env.update({"PAGER": "cat", "GIT_PAGER": "cat", "SYSTEMD_PAGER": "", "MANPAGER": "cat", "LESS": "-FRX",
                "GIT_TERMINAL_PROMPT": "0", "DEBIAN_FRONTEND": "noninteractive", "PIP_NO_INPUT": "1",
                "PYTHONUNBUFFERED": "1", "TERM": "dumb", "NO_COLOR": "1"})
    if re.search(r"(^|[;&|(]\s*|\s)sudo\s", cmd):
        cmd = re.sub(r"\bsudo\s+(-n|--non-interactive)\b", "sudo", cmd)  # -n would never ask anybody
        if clave:  # he gave it for this: it lives in this command's environment only, never on disk or in `ps`
            env["AURA_SUDO"] = clave
            env["SUDO_ASKPASS"] = _askpass(True)
            return env, re.sub(r"(^|[;&|(]\s*|\s)sudo\s+(?!-A\b)", r"\1sudo -A ", cmd)
        ap = _askpass()
        if ap:
            env["SUDO_ASKPASS"] = ap
            cmd = re.sub(r"(^|[;&|(]\s*|\s)sudo\s+(?!-A\b)", r"\1sudo -A ", cmd)
    return env, cmd


>>>>>>> linux
def comando(a: dict, confirm=None) -> dict:
    cmd = (a.get("comando") or "").strip()
    if not cmd:
        return R("Falta el comando.", False)
    admin = comun.yes(a.get("admin"))
    if admin or not is_safe(cmd):
        what = "Ejecutar como administrador" if admin else "Ejecutar"
        if confirm is None or not confirm(f"{what}: {cmd[:80]}"):
            return R("El usuario no confirmó el comando; no lo ejecuté.", False)
    cwd = os.path.expanduser(a.get("carpeta") or "~")
    cwd = cwd if os.path.isdir(cwd) else os.path.expanduser("~")
    try:
        espera = max(1, min(int(a.get("timeout") or a.get("espera") or FONDO_S), 300))
    except ValueError:
        espera = FONDO_S
    # Its output goes to a file, not to a pipe of ours: a command that takes longer than `espera` is not killed, it
    # goes on in the background as it is (a job of rutinas.py: it survives a restart and tells how it ended).
    # Meanwhile _progress(seconds, last output line) every 2 s; _cancel() kills its process group.
    cancel, progress = a.get("_cancel"), a.get("_progress")
<<<<<<< nuestro
    # no keys of Aura, no pager or prompt (desktop_comun.comando_env); sudo asks with the system's dialog (sudo -A)
    env = comun.comando_env()
    if not admin:
        cmd, extra = comun.sudo_askpass(cmd)
        env.update(extra)
    argv = ["pkexec", "bash", "-c", f"cd {shlex_quote(cwd)} 2>/dev/null; {cmd}"] if admin else ["bash", "-lc", cmd]
    p = subprocess.Popen(argv, cwd=cwd if os.path.isdir(cwd) else None, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, env=env)
    buf = bytearray()

    def pump():
        while True:
            chunk = p.stdout.read1(65536)
            if not chunk:
                return
            buf.extend(chunk)
            if len(buf) > 400_000:
                del buf[:len(buf) - 200_000]

    reader = threading.Thread(target=pump, daemon=True, name="aura-comando")
    reader.start()
    t0 = time.monotonic()
    next_prog = t0 + 2.0
    why = ""
=======
    clave = str(a.get("clave_sudo") or "")
    if clave:
        _olvidar(clave)
    env, cmd = _comando_env(cmd, clave)
    base = Path(os.environ.get("AURA_RUTINAS_DIR") or Path.home() / ".local/share/aura") / "jobs"
    base.mkdir(parents=True, exist_ok=True)
    fd, log = tempfile.mkstemp(prefix="cmd-", suffix=".log", dir=base)
    rcp = log[:-4] + ".rc"
    t0, started = time.monotonic(), time.time()
    try:
        p = subprocess.Popen(["bash", "-c", 'bash -lc "$1"; rc=$?; echo $rc > "$0"; exit $rc', rcp, cmd], cwd=cwd,
                             stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.STDOUT, start_new_session=True, env=env)
        prioridad.suelta(p.pid)
    finally:
        os.close(fd)

    def tail(n: int) -> bytes:
        with open(log, "rb") as f:
            f.seek(max(0, os.path.getsize(log) - n))
            return f.read()

    next_prog, paso = t0 + 2.0, 0.02
>>>>>>> linux
    while p.poll() is None:
        time.sleep(paso)
        paso = min(paso * 1.5, 0.15)
        now = time.monotonic()
        if cancel is not None and cancel():
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(2)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            break
        if now - t0 > espera:
            last = _last_line(tail(4000))
            try:
                import rutinas
                rid = rutinas.adopt(p, a.get("comando").strip(), log, rcp, cwd, started, task=a.get("_task"))
            except Exception as exc:  # noqa: BLE001
                print(f"comando: no pude pasarlo a segundo plano: {exc}", flush=True)
                espera += 60
                continue
            return R(f"Sigue en marcha en segundo plano ({rid}) tras {espera} s: no ha terminado ni fallado. No lo repitas "
                     f"ni lo esperes: aviso solo cuando acabe." + (f" Última línea: {last[:200]}" if last else " Aún sin salida.")
                     + f" Si hace falta: rutina(accion=estado|parar, id={rid}).", True, fondo=rid)
        if progress is not None and now >= next_prog:
            next_prog = now + 2.0
            try:
                progress(now - t0, _last_line(tail(4000)))
            except Exception:  # noqa: BLE001
                pass
    out = tail(200_000).decode(errors="ignore").replace("\r\n", "\n")
    for f in (log, rcp):
        try:
            os.unlink(f)
        except OSError:
            pass
    out = "\n".join(ln.split("\r")[-1] for ln in out.split("\n")).strip()  # progress bars: their last state
<<<<<<< nuestro
    if why:
        return R(f"{why} Salida parcial: {out[-1500:]}", False)
    if admin and p.returncode in (126, 127):  # pkexec: the user cancelled or was not authorised
        return R("No se ejecutó: el aviso de administrador se canceló o no se autorizó.", False)
=======
    if cancel is not None and p.returncode != 0 and cancel():
        return R(f"Lo paré porque me lo pediste. Salida parcial: {out[-1500:]}", False)
    if clave:
        out = out.replace(clave, "(oculto)")
    elif p.returncode and "sudo" in cmd and re.search(r"(?i)password|contraseña|askpass", out):
        out += ("\n[No hubo contraseña de administrador. Si el usuario te la da o ya te la dio, repite el comando con clave_sudo: "
                "solo se usa en esa orden y no se guarda.]")
>>>>>>> linux
    return R(f"(código {p.returncode})\n{out[-5000:]}" if out else f"(código {p.returncode}, sin salida)",
             p.returncode == 0)


FONDO_S = 15  # seconds a command may keep her waiting before it goes on by itself


def _last_line(raw: bytes) -> str:
    """The last non-empty line of a command's output; a progress bar redraws with \\r, so its newest state."""
    for ln in reversed(re.split(r"[\r\n]+", raw.decode(errors="ignore"))):
        ln = " ".join(ln.split())
        if ln:
            return ln[:90]
    return ""


def _canal_en_vez_de_teclear(texto: str, dicho: str, titulo: str, task) -> dict | None:
    """A message for the agent who programs Aura is not typed into a terminal. None = go ahead and type."""
    try:
        import canal
    except Exception:  # noqa: BLE001
        if str(texto).lstrip().lower().startswith("(aura)"):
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


def terminal_escribir(a: dict) -> dict:
    """Type a line the user asked for in a terminal he named. Messages to the programming agent go through canal."""
    dicho = str(a.pop("_dicho", "") or "")
    task = a.pop("_task", None)
    text = str(a.get("texto", ""))
    # A need of hers does not require a window: asking «which terminal?» made her pick the user's.
    if text:
        early = _canal_en_vez_de_teclear(text, dicho, "", task)
        if early is not None:  # already sent on the canal, or refused; do not type it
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
        return R(f"Ninguna terminal se llama exactamente «{a.get('ventana')}»; la más parecida es {info['desc']}. No escribí: "
                 "confírmalo con su nombre exacto o xid.", False)
    redirected = _canal_en_vez_de_teclear(text, dicho, info.get("title") or "", task)
    if redirected is not None:
        return redirected
    if not st.activate_verified(info["xid"]):
        return R(f"No pude poner delante {info['desc']}; no escribí nada.", False)
    set_target(info["xid"])
    text = str(a.get("texto", ""))
    cogido = teclado.asegurar(info["pid"])
    if cogido and agarrado():
        return R(f"No escribí: {cogido}.", False)
    ok = _type_text(text, terminal=True)
    if ok and str(a.get("enter", "si")).lower() not in ("no", "false", "0"):
        time.sleep(0.15)
        ok = st.xdo("key", "--clearmodifiers", "--", "Return")
    return R(f"Escribí en la terminal {info['desc']}. Usa leer para ver la respuesta." if ok else
             "No pude escribir en la terminal.", ok)


# ------------------------------------------------------------------ accessibility switch
def enable_a11y(on: bool = True) -> dict:
    """Tell apps that assistive technology is on (org.a11y.Status on the session's a11y bus), so Chromium-family
    browsers and Firefox expose their pages. Call once at startup. Returns the resulting status."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    # Only IsEnabled. NEVER ScreenReaderEnabled: the desktop then starts the Orca screen reader, which reads
    # everything aloud with a robotic voice (real bug 2026-12-20). If it was left on, switch it off.
    for prop, val in (("IsEnabled", on), ("ScreenReaderEnabled", False)):
        try:
            bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                          GLib.Variant("(ssv)", ("org.a11y.Status", prop, GLib.Variant("b", val))), None,
                          Gio.DBusCallFlags.NONE, 1500, None)
        except GLib.Error:
            pass
    if on:
        def poke_all():
            for app in st._browser_apps():
                for f in _children(app, 20):
                    _poke(f)
        try:
            atspi(poke_all, timeout=5)
        except Exception:  # noqa: BLE001
            pass
    try:
        v = bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "GetAll",
                          GLib.Variant("(s)", ("org.a11y.Status",)), None, Gio.DBusCallFlags.NONE, 1500,
                          None).unpack()[0]
        return dict(v)
    except GLib.Error:
        return {}


# ------------------------------------------------------------------ window watcher (for rutinas)
def window_hook(pattern: str, on_match):
    """Call on_match(title) whenever a window comes to match `pattern` (regex, case-insensitive; plain text if it
    is not a valid regex): a new window opening with that title, or a title changing to it (a browser switching
    to that tab). Edge-triggered: windows that already match when the hook starts do not fire until they stop
    matching and match again. Wnck signals are connected on the GTK thread. Returns cancel() (idempotent, any
    thread). Contract: rutinas.init(window_hook=desktop.window_hook)."""
    try:
        rx = re.compile(pattern, re.I)
    except (re.error, TypeError):
        rx = re.compile(re.escape(str(pattern)), re.I)
    state = {"screen": None, "sids": [], "wins": {}, "match": {}, "dead": False}

    def fire(title: str) -> None:
        try:
            on_match(title)
        except Exception as exc:  # noqa: BLE001
            print(f"window_hook: on_match falló: {exc}", file=sys.stderr)

    def check(w, initial: bool = False) -> None:
        if state["dead"]:
            return
        try:
            if w.get_window_type() != Wnck.WindowType.NORMAL:
                return
            title = w.get_name() or ""
            xid = w.get_xid()
        except Exception:  # noqa: BLE001
            return
        now = bool(rx.search(title))
        before = state["match"].get(xid, False)
        state["match"][xid] = now
        if now and not before and not initial:
            fire(title)

    def watch(w, initial: bool = False) -> None:
        xid = w.get_xid()
        if xid not in state["wins"]:
            state["wins"][xid] = (w, w.connect("name-changed", lambda win: check(win)))
        check(w, initial)

    def opened(_screen, w):
        watch(w)

    def closed(_screen, w):
        xid = w.get_xid()
        ent = state["wins"].pop(xid, None)
        state["match"].pop(xid, None)
        if ent:
            try:
                ent[0].disconnect(ent[1])
            except Exception:  # noqa: BLE001
                pass

    def arm():
        if state["dead"]:
            return False
        scr = st._screen()
        state["screen"] = scr
        for w in scr.get_windows():
            watch(w, initial=True)
        state["sids"] = [scr.connect("window-opened", opened), scr.connect("window-closed", closed)]
        return False

    def disarm():
        for sid in state["sids"]:
            try:
                state["screen"].disconnect(sid)
            except Exception:  # noqa: BLE001
                pass
        for w, hid in state["wins"].values():
            try:
                w.disconnect(hid)
            except Exception:  # noqa: BLE001
                pass
        state["sids"], state["wins"] = [], {}
        return False

    def cancel() -> None:
        if state["dead"]:
            return
        state["dead"] = True
        if threading.current_thread() is st.MAIN:
            disarm()
        else:
            GLib.idle_add(disarm)

    if threading.current_thread() is st.MAIN:
        arm()
    else:
        GLib.idle_add(arm)
    return cancel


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


def _wmctrl(*args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["wmctrl", *args], capture_output=True, text=True, timeout=3)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def _desktops() -> tuple[int, int]:
    """(current 1-based, count) of the virtual desktops (workspaces), from the window manager (EWMH)."""
    rc, out = _wmctrl("-d")
    rows = [ln.split() for ln in out.splitlines() if ln.strip()] if rc == 0 else []
    cur = next((int(r[0]) + 1 for r in rows if len(r) > 1 and r[1] == "*"), 1)
    return cur, len(rows)


def escritorios(_a: dict) -> dict:
    cur, n = _desktops()
    if not n:
        return R("No pude leer los escritorios virtuales (falta wmctrl o el gestor no los expone).", False)
    rc, out = _wmctrl("-l")
    per: dict[int, list[str]] = {}
    for ln in out.splitlines() if rc == 0 else []:
        p = ln.split(None, 3)
        if len(p) >= 4 and p[1].lstrip("-").isdigit() and int(p[1]) >= 0:
            per.setdefault(int(p[1]) + 1, []).append(f"{p[3][:50]} [{p[0]}]")
    rows = [f"{i}{' (actual)' if i == cur else ''}: " + ("; ".join(per.get(i, [])[:6]) or "vacío")
            for i in range(1, n + 1)]
    return R(f"Escritorios virtuales: {n}, estás en el {cur}.\n" + "\n".join(rows))


def _desk_n(a: dict) -> int | None:
    try:
        return int(str(a.get("escritorio") or a.get("monitor") or "").strip())
    except ValueError:
        return None


def ir_escritorio(a: dict) -> dict:
    cur, n = _desktops()
    k = _desk_n(a)
    if k is None and str(a.get("posicion") or "") in ("derecha", "izquierda"):
        k = cur + (1 if a["posicion"] == "derecha" else -1)
    if not n or k is None or not 1 <= k <= n:
        return R(f"Dime el escritorio (1 a {n or '?'}).", False)
    _wmctrl("-s", str(k - 1))
    time.sleep(0.15)
    now, _ = _desktops()
    return R(f"Ahora estás en el escritorio {now}." if now == k else f"No pude cambiar al escritorio {k}.", now == k)


def mover_escritorio(a: dict) -> dict:
    info, err = _resolve(a)
    if info is None:
        return R(err, False)
    _cur, n = _desktops()
    k = _desk_n(a)
    if not n or k is None or not 1 <= k <= n:
        return R(f"Dime a qué escritorio (1 a {n or '?'}).", False)
    rc, out = _wmctrl("-i", "-r", hex(info["xid"]), "-t", str(k - 1))
    return R(f"Moví {info['desc']} al escritorio {k}." if rc == 0 else f"No pude moverla: {out[:120]}", rc == 0)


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
            if r["ok"]:
                return r
    return leer(a)


def archivos(a: dict) -> dict:
    if a.get("abrir"):
        return _wrap(st.abrir_archivo)({"ruta": a["abrir"]})
    if a.get("buscar") or a.get("contiene"):
        return buscar_archivos(a, _wrap(st.buscar_archivos))  # her index: milliseconds, never a walk of the disk
    return R("Da buscar=palabras, contiene=texto o abrir=ruta.", False)


def _abrir_app(a: dict) -> dict:
    return _wrap(st.abrir_app)(a)


<<<<<<< nuestro
# ------------------------------------------------------------------ registry (shared: desktop_comun.SPECS)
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
=======
# ------------------------------------------------------------------ registry (OpenAI tool format)
def P(**props):
    """Parameters: every value is a short description; "?" first = optional; "" = no description."""
    req = [k for k, v in props.items() if not v.startswith("?")]
    out = {}
    for k, v in props.items():
        d = v.lstrip("?")
        out[k] = {"type": "string", "description": d} if d else {"type": "string"}
    sch = {"type": "object", "properties": out}
    if req:
        sch["required"] = req
    return sch


W = "?"  # window: app, title or xid (the snapshot lists xids)
DRAW_SCHEMA = {
    "type": "object",
    "properties": {
        "formas": {"type": "array", "items": {"type": "object"},
                   "description": "[{forma: circulo|rect|resaltar|flecha|etiqueta|paso|nota|linea, elemento (id)|caja|x,y,w,h, texto?}]"},
        "accion": {"type": "string", "description": "borrar"}}}

# The specs the model sees (kept small: every token here is paid on every call).
TOOLS = {
    "ventanas": (ventanas, "Lista ventanas con xid (vale como ventana=).", P()),
    "ventana": (ventana_tool, "enfocar, maximizar, minimizar, restaurar, pantalla_completa (no vídeo), "
                              "salir_pantalla_completa, cerrar, mitad_izquierda|derecha, mover, monitores, "
                              "escritorios, ir_escritorio, mover_escritorio.",
                P(accion="", ventana=W, posicion="?izquierda|derecha|arriba|abajo|centro|completa",
                  monitor="?", escritorio="?n", ancho="?px o %", alto="?")),
    "abrir_app": (_abrir_app, "Abre o trae delante una app de escritorio (no webs).", P(nombre="", nueva="?si")),
    "abrir_web": (_wrap(st.abrir_web), "Abre web o búsqueda; si ya está abierta, va a su pestaña.", P(url_o_busqueda="", nueva="?si", navegador="?")),
    "pestanas": (pestanas_tool, "Pestañas del navegador.",
                 P(accion="?listar|cambiar|cerrar", titulo="?")),
    "media": (media, "Sonido de apps y pestañas: estado, play, pause, next, prev, seek, mute, unmute, volume.", P(accion="", que="?app o título|actual|pestañas|todo|-X=todo menos X", valor="?")),
    "pantalla_completa_video": (pantalla_completa_video, "Vídeo web a pantalla completa.",
                                P(pestana="?", ventana=W, salir="?si")),
    "volumen": (volumen, "Volumen general: estado, subir, bajar, fijar, silenciar, activar.", P(accion="", valor="?%")),
    "notificar": (notificar, "Notificación.", P(titulo="", texto="?")),
    "barra_tareas": (barra_tool, "Barra de tareas: listar, anclar, desanclar, mover.",
                     P(accion="?", app="?", posicion="?1=primera")),
    "elementos": (elementos, "Botones, campos y textos con id de toda app o juego.", P(ventana=W, filtro="?",
                                                                             zona="?pagina|ventana")),
    "pulsar": (pulsar, "Pulsa id y dice qué cambió.",
               P(id="", como="?doble|derecho|encima|arrastrar|marcar|desmarcar",
                 a="?opción, valor, % o destino")),
    "escribir": (escribir, "Escribe en id o cursor; reemplazar=frase la cambia. No terminales.",
                 P(texto="", id="?", reemplazar="?si|no|cursor|frase", enter="?si", ventana=W)),
    "teclas": (teclas, "Teclas (control t, abajo 5 veces).",
               P(teclas="", ventana=W)),
    "desplazar": (desplazar, "Desplaza ventana o id.",
                  P(direccion="?abajo|arriba", cantidad="?", id="?", ventana=W)),
    "leer": (leer_tool, "Lee id o ventana (web: estructurada, con ids).",
             P(id="?", ventana=W, desde="?")),
    "esperar": (esperar, "Espera ventana, elemento o texto.", P(que="ventana|elemento|texto", valor="",
                                                               timeout="?s", ventana=W)),
    "senalar": (senalar, "Señala algo en pantalla.", P(que="?", id="?")),
    "dibujar": (dibujar_tool, "Dibuja sobre la pantalla; accion=borrar las quita.", DRAW_SCHEMA),
    "ver_pantalla": (ver_pantalla, "ÚLTIMO RECURSO, de pago: solo dibujos o fotos.",
                     P(pregunta="", ventana=W)),
    "clic": (clic, "Clic en x,y.", P(x="", y="", como="?", a="?")),
    "procesos": (_wrap(st.procesos), "Procesos por CPU.", P(filtro="?")),
    "apps_instaladas": (_wrap(st.apps_instaladas), "Apps instaladas.", P(filtro="?")),
    "archivos": (archivos, "Rutas: buscar=palabras o contiene=texto (al instante); abrir=ruta.",
                 P(buscar="?", contiene="?", abrir="?")),
    "portapapeles": (portapapeles, "Lee o copia el portapapeles.", P(texto="?")),
    "comando": (comando, "Comando bash; si tarda, sigue solo y avisa.", P(comando="", carpeta="?", clave_sudo="?",
                                                                              espera="?s (15)")),
    "terminal_escribir": (terminal_escribir, "Teclea una orden en la terminal que él nombró; no mensajes a quien te programa.",
                          P(texto="", ventana="", enter="?no")),
}

# Older names (and parts of merged tools) still work through run(), outside the specs.
EXTRA = {
>>>>>>> linux
    "enfocar": enfocar, "mover_ventana": mover_ventana, "monitores": monitores, "reproduciendo": reproduciendo,
    "cambiar_pestana": _wrap(st.cambiar_pestana), "cerrar_pestana": _wrap(st.cerrar_pestana),
    "anclar": anclar, "desanclar": desanclar, "mover_icono": mover_icono, "leer_pagina": leer_pagina,
    "borrar_dibujos": borrar_dibujos,
    "buscar_archivos": _wrap(st.buscar_archivos), "abrir_archivo": _wrap(st.abrir_archivo),
<<<<<<< nuestro
}, st.norm, comando, ver_pantalla)
=======
}

import self_tools  # noqa: E402

TOOLS.update(self_tools.TOOLS)
EXTRA.update(getattr(self_tools, "EXTRA", {}))
try:  # long-term memory and self-improvement (frente MEMORIA); Aura still starts without them
    import memory  # noqa: E402

    TOOLS.update(memory.TOOLS)
except Exception as _exc:  # noqa: BLE001
    print(f"desktop: memoria no disponible: {_exc}", file=sys.stderr)
try:
    import mejoras  # noqa: E402

    TOOLS.update(mejoras.TOOLS)
except Exception as _exc:  # noqa: BLE001
    print(f"desktop: mejoras no disponible: {_exc}", file=sys.stderr)
try:  # background routines, downloads, installs (frente RUTINAS)
    import rutinas  # noqa: E402

    TOOLS.update(rutinas.TOOLS)
    _RUTINAS_CLASS = dict(getattr(rutinas, "TOOL_CLASS", {}))
except Exception as _exc:  # noqa: BLE001
    _RUTINAS_CLASS = {}
    print(f"desktop: rutinas no disponible: {_exc}", file=sys.stderr)

# For the scheduler: "hands" = needs the keyboard/mouse/focus (one task at a time); "read" = can run in
# parallel with anything (no keyboard, mouse or focus; may still change something, e.g. volume or media);
# "net" = a paid/remote call. tool_class(name, args) refines it per action.
TOOL_CLASS: dict[str, str] = {
    **{n: "read" for n in (
        "ventanas", "monitores", "reproduciendo", "volumen", "notificar", "elementos", "leer", "leer_pagina",
        "esperar", "senalar", "dibujar", "borrar_dibujos", "procesos", "apps_instaladas", "buscar_archivos",
        "aura_diagnostico", "memoria", "mejora", "uso_membresia", "encargo")},
    **{n: "hands" for n in (
        "ventana", "enfocar", "mover_ventana", "abrir_app", "abrir_web", "pestanas", "cambiar_pestana",
        "cerrar_pestana", "media", "pantalla_completa_video", "barra_tareas", "anclar", "desanclar", "mover_icono",
        "pulsar", "escribir", "teclas", "desplazar", "clic", "archivos", "abrir_archivo", "portapapeles",
        "terminal_escribir", "agente_terminal", "aura_mejorar", "aura_reiniciar")},
    # a shell command never touches the keyboard or mouse: holding the hands made every other request wait
    # behind a 40 s ffmpeg
    "comando": "read",
    "ver_pantalla": "net",
}
TOOL_CLASS.update(_RUTINAS_CLASS)

READ_ACTIONS = {"ventana": ("monitores", "escritorios"), "pestanas": ("listar", ""), "barra_tareas": ("listar", ""),
                "media": ("estado", "status", ""), "archivos": (), "mejora": ("estado", "lista", "")}


def alias(name: str, args: dict) -> dict:
    """The name she is given for an argument -> the one the code uses. media: «pestana=todo» read as «every tab» silenced
    Spotify too, so she sees «que»; inside it stays «pestana», which the history already treats as private."""
    if name == "media" and isinstance(args, dict) and args.get("que") not in (None, ""):
        args = {**{k: v for k, v in args.items() if k != "que"}, "pestana": args["que"]}
    return args


def tool_class(name: str, args: dict | None = None) -> str:
    """TOOL_CLASS refined by the action: e.g. pestanas(listar) or media(estado) only read."""
    args = args or {}
    if name == "navegador" and "aura_browser" in sys.modules:  # with the extension it needs no keyboard
        return sys.modules["aura_browser"].clase(args)
    if name == "agente_terminal" and st.norm(args.get("modo") or "") in ("ver", "decir", "responder"):
        return "read"  # it talks to that terminal from inside: no keyboard, no focus
    acts = READ_ACTIONS.get(name)
    if acts is not None:
        act = st.norm(args.get("accion") or "")
        if act in acts or (name == "archivos" and args.get("buscar") and not args.get("abrir")):
            return "read"
        if name == "media" and not args.get("pestana"):
            return "read"  # pure D-Bus: no keyboard needed unless it must go to a tab
    return TOOL_CLASS.get(name, "hands")


# Every tool can run off the GTK main thread: Wnck/Gdk/Gtk go through st.on_main, AT-SPI through st.atspi.
THREAD_SAFE: set[str] = set(TOOLS) | set(EXTRA)


# Tool specs are part of the cached prompt prefix: their order must not depend on who registered when (GUI startup
# order, optional modules). Core tools keep their definition order; later ones (canal, aura_interfaz, navegador...)
# follow in a fixed order, unknown ones last by name, so a new tool never moves the others.
CORE_ORDER = tuple(TOOLS)
LATE_ORDER = ("canal", "aura_interfaz", "navegador")


def spec_order() -> list[str]:
    core = [n for n in CORE_ORDER if n in TOOLS]
    late = [n for n in LATE_ORDER if n in TOOLS and n not in core]
    rest = sorted(n for n in TOOLS if n not in core and n not in late)
    return core + late + rest


def specs() -> list[dict]:
    return [{"type": "function", "function": {"name": n, "description": TOOLS[n][1], "parameters": TOOLS[n][2]}}
            for n in spec_order()]


def windows_for(name: str, args: dict) -> set[str]:
    """Which windows a call will touch (for the scheduler's conflict check): xids as hex strings, or app names."""
    out = set()
    if args.get("xid"):
        out.add(str(args["xid"]).lower())
    for k in ("ventana", "nombre", "pestana", "titulo", "app"):
        if args.get(k):
            out.add(st.norm(str(args[k])))
    if not out and TOOL_CLASS.get(name) == "hands" and _target_xid:
        out.add(f"{_target_xid:#x}")
    return out


PRIVADAS = ("elementos", "leer", "leer_pagina", "pulsar", "escribir", "teclas", "clic", "ver_pantalla", "pestanas", "abrir_web")


def run(name: str, args: dict, confirm=None, task=None) -> dict:
    fn = TOOLS[name][0] if name in TOOLS else EXTRA.get(name)
    if fn is None:
        return R(f"Herramienta desconocida: {name}", False)
    try:
        if name == "comando":
            res = comando(args or {}, confirm)
        elif name == "ver_pantalla":
            res = ver_pantalla(args or {}, task)
        else:
            res = fn(args or {})
    except Exception as exc:  # noqa: BLE001
        return R(f"Falló {name}: {type(exc).__name__}: {exc}", False)
    opened = name in ("abrir_app", "abrir_web", "abrir_archivo", "cambiar_pestana") or (
        name == "pestanas" and st.norm((args or {}).get("accion") or "").startswith("camb")) or (
        name == "archivos" and (args or {}).get("abrir"))
    if opened and res.get("ok", True):
        res["settle"] = True  # a window is coming: wait for it before the next step
    res["text"] = res["text"][:6000]
    if name in PRIVADAS and browser_map.privada(_target_xid):
        res["privado"] = True  # store.tool keeps neither its text nor its arguments
    return res
>>>>>>> linux
