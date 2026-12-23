"""Linux: login forms outside the extension's reach: private windows, desktop apps, embedded pages (Electron, CEF),
through AT-SPI. `import formularios` gives this module on Linux (formularios_windows.py on Windows).

boveda.py uses it the way it uses the extension: `probar` looks and touches nothing; `rellenar` writes the values
through the keyboard into fields it has just checked (same window, same site, field with the cursor). Values never go
through the clipboard, a command line or a log.
"""
from __future__ import annotations

import re
import time
from urllib.parse import urlsplit

import desktop  # first: it loads the GTK/AT-SPI versions this module uses
import system_tools as st
<<<<<<< nuestro
from gi.repository import Atspi, GLib  # noqa: E402
=======
import teclado
>>>>>>> linux

Role = Atspi.Role
FIELDS = (Role.ENTRY, Role.PASSWORD_TEXT, Role.TEXT, Role.SPIN_BUTTON, Role.COMBO_BOX)
SEARCH = 5.0


def _attrs(acc) -> dict:
    try:
        return {str(k).lower(): str(v) for k, v in (acc.get_attributes() or {}).items()}
    except GLib.Error:
        return {}


def _url(doc) -> str:
    try:
        d = Atspi.Document.get_document_attributes(doc) or {}
    except GLib.Error:
        return ""
    return next((v for k, v in d.items() if k.lower() in ("uri", "docurl") and v), "")


def _fields(root, deadline: float) -> list[dict]:
    """AT-SPI thread: the editable fields on screen, in reading order of the tree, each with its page's address."""
    out, stack, seen = [], [(root, "")], 0
    while stack and seen < 12000 and time.monotonic() < deadline:
        node, url = stack.pop()
        seen += 1
        try:
            role = node.get_role()
            s = node.get_state_set()
        except GLib.Error:
            continue
        if role in desktop.DOCS:
            if not s.contains(Atspi.StateType.SHOWING):
                continue
            url = _url(node) or url
        if role in FIELDS and s.contains(Atspi.StateType.SHOWING) and (
                role == Role.PASSWORD_TEXT or s.contains(Atspi.StateType.EDITABLE)):
            x, y, w, h = desktop._ext(node)
            if w > 8 and h > 6:
                a = _attrs(node)
                out.append({"acc": node, "role": role, "url": url, "type": a.get("text-input-type", "").lower(),
                            "tag": f"{a.get('html-input-name', '')} {a.get('id', '')} {a.get('autocomplete', '')}".lower(),
                            "name": desktop._name(node), "xy": (x, y)})
            continue
        stack.extend((c, url) for c in reversed(desktop._children(node)))
    return out


def _login(fs: list[dict]) -> tuple[dict, str]:
    """{usuario, clave} -> field. Told by the field's kind and place, not by words."""
    pw = [f for f in fs if f["role"] == Role.PASSWORD_TEXT or f["type"] == "password"]
    if len(pw) > 1:
        return {}, "Ese formulario es para crear o cambiar una contraseña, no para entrar: no escribí nada."
    plain = [f for f in fs if f not in pw and f["role"] in (Role.ENTRY, Role.TEXT) and f["type"] != "search"]
    out: dict = {}
    if pw:
        out["clave"] = pw[0]
        before = [f for f in plain if f["url"] == pw[0]["url"] and fs.index(f) < fs.index(pw[0])]
        if before:
            out["usuario"] = before[-1]
        return out, ""
    mail = [f for f in plain if f["type"] in ("email", "tel") or re.search(r"\b(username|email|identifier)\b", f["tag"])]
    if len(mail) == 1:
        out["usuario"] = mail[0]
    elif len(plain) == 1 and plain[0]["url"]:
        out["usuario"] = plain[0]
    return out, ""


def _root(info: dict):
    app = desktop._app_of(info["pid"])
    return desktop._frame_of(app, info) if app is not None else None


def ventana_de(a: dict) -> dict | None:
    info, _err = desktop._resolve({k: a[k] for k in ("ventana", "xid") if a.get(k)})
    return info


def probar(info: dict) -> dict:
    """{"kinds": {usuario|clave: field}, "host", "secure", "app", "why"} of the form in this window."""
    def ax():
        root = _root(info)
        if root is None:
            return []
        for i in range(3):
            fs = _fields(root, time.monotonic() + SEARCH)
            if fs or i == 2:
                return fs
            desktop._poke(root)  # an embedded browser builds its page tree when it is touched
            time.sleep(0.5)
        return []

    fs = st.atspi(ax, timeout=18) or []
    kinds, why = _login(fs)
    urls = {f["url"] for f in kinds.values()}
    url = urls.pop() if len(urls) == 1 else ""
    p = urlsplit(url)
    web = p.scheme in ("http", "https")
    return {"kinds": kinds, "why": why, "host": (p.hostname or "").lower() if web else "",
            "secure": p.scheme == "https" or p.hostname in ("localhost", "127.0.0.1") if web else True,
            "app": st.proc_name(info["pid"]) or "la app", "web": web, "xid": info["xid"], "pid": info["pid"],
            "title": info["title"]}


def _type(value: str, ritmo: int = 12) -> bool:
    """Through stdin: a command line can be read by any program of the session."""
    return teclado.type_stdin(value, ritmo)


def _length(acc) -> int:
    try:
        return Atspi.Text.get_character_count(acc)
    except GLib.Error:
        return -1


def _llego(acc, largo: int) -> bool:
    """All its characters are there. A busy PC shows them late, one by one: while they come, it waits."""
    end, last = time.monotonic() + 1.2, None
    while time.monotonic() < end:
        time.sleep(0.06)
        n = st.atspi(_length, acc)
        if n in (largo, -1):  # an app that does not say its length: trust the keyboard
            return True
        if n != last:
            last, end = n, time.monotonic() + 1.2
    return False


def rellenar(plan: dict, values: dict) -> dict:
    """Write the values; each field is checked again right before. -> {"done": [...], "bad": [...], "error"}"""
    done, bad = [], []
    info = desktop._alive(plan["xid"])
    if info is None:
        return {"error": "la ventana ya no existe: no escribí nada", "done": [], "bad": []}
    now = probar(info)  # the page may have changed while he approved
    if now["host"] != plan["host"] or now["pid"] != plan["pid"]:
        return {"error": "la página cambió de sitio: no escribí nada", "done": [], "bad": []}
    for k in ("usuario", "clave"):
        v, f = values.get(k), now["kinds"].get(k)
        if not v or f is None or k not in plan["kinds"]:
            continue
        if not st.activate_verified(plan["xid"]):
            return {"error": "no pude poner delante la ventana", "done": done, "bad": bad}
        rec = {"acc": f["acc"], "role": f["role"], "name": desktop._name(f["acc"]), "browser": True, "t": time.monotonic(),
               "pid": plan["pid"], "xid": plan["xid"], "title": info["title"], "geom": info["geom"]}
        foc = {}
        end, i = time.monotonic() + 2.0, -1
        while time.monotonic() < end:  # a loaded PC takes its time to give the focus
            i += 1
            foc = st.atspi(desktop._focus_ax, rec) or {}
            if foc.get("focused"):
                break
            if foc.get("pt") and i in (1, 6):
                desktop._click(*foc["pt"])
            time.sleep(0.12)
        if not foc.get("focused") or st.on_main(st.active_xid) != plan["xid"]:
            bad.append(k)
            continue
        for ritmo in (12, 35, 80):  # a loaded PC loses a letter now and then: erased and typed again, slower
            st.xdo("key", "--clearmodifiers", "--", "ctrl+a")
            ok = _type(v, ritmo) and _llego(f["acc"], len(v))
            if ok or st.on_main(st.active_xid) != plan["xid"]:
                break
        (done if ok else bad).append(k)
        if not ok and st.on_main(st.active_xid) == plan["xid"]:  # never in the window that took its place
            st.xdo("key", "--clearmodifiers", "--", "ctrl+a")
            st.xdo("key", "--clearmodifiers", "--", "BackSpace")  # half a password is worse than none
    return {"done": done, "bad": bad, "error": ""}
