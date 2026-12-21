"""Windows: login forms outside the extension's reach (InPrivate / incognito windows, desktop apps, embedded pages)
through UI Automation. `import formularios` gives this module on Windows (formularios_linux.py elsewhere).

boveda.py uses it the way it uses the extension: `probar` looks and touches nothing; `rellenar` writes the values
into the fields it has just checked (same window, same site), first through the field's own Value pattern (no
keyboard, no focus change: it works while he uses another app), else by typing into the focused field. Values never
go through the clipboard, a command line or a log.
"""
from __future__ import annotations

import re
import time
from urllib.parse import urlsplit

import comtypes

import desktop
import system_tools as st

SEARCH = 5.0
CT_EDIT, CT_DOC = 50004, 50030
USER_ID = re.compile(r"user|e-?mail|identifier|login|account", re.I)  # the field's own id (HTML id / AutomationId)


def _fields(root, deadline: float) -> list[dict]:
    """UIA thread: the editable fields on screen in reading order, each with its page's address ('' in an app)."""
    out, stack, seen = [], [(root, "")], 0
    while stack and seen < 12000 and time.monotonic() < deadline:
        node, url = stack.pop()
        seen += 1
        try:
            ct = int(node.CachedControlType)
        except (comtypes.COMError, ValueError):
            continue
        if desktop._cv(node, "IsOffscreen", False) and ct != CT_DOC:
            continue
        if ct == CT_DOC:
            url = str(desktop._cv(node, "ValueValue", "") or "") or url  # Chromium/Edge: the page's address
        if ct == CT_EDIT:
            x, y, w, h = desktop._rect_of(node)
            if w > 8 and h > 6 and desktop._cv(node, "IsEnabled", True):
                out.append({"el": node, "pw": bool(desktop._cv(node, "IsPassword", False)), "url": url,
                            "aid": str(desktop._cv(node, "AutomationId", "") or ""),
                            "aria": str(desktop._cv(node, "AriaRole", "") or "").lower(),
                            "name": desktop._name_of(node), "xy": (x, y)})
            continue
        stack.extend((c, url) for c in reversed(desktop._kids(node)))
    return out


def _login(fs: list[dict]) -> tuple[dict, str]:
    """{usuario, clave} -> field. Told by the field's kind and place, not by words."""
    pw = [f for f in fs if f["pw"]]
    if len(pw) > 1:
        return {}, "Ese formulario es para crear o cambiar una contraseña, no para entrar: no escribí nada."
    plain = [f for f in fs if f not in pw and f["aria"] not in ("searchbox", "combobox", "spinbutton")]
    out: dict = {}
    if pw:
        out["clave"] = pw[0]
        before = [f for f in plain if f["url"] == pw[0]["url"] and fs.index(f) < fs.index(pw[0])]
        if before:
            out["usuario"] = before[-1]
        return out, ""
    mail = [f for f in plain if USER_ID.search(f["aid"])]
    if len(mail) == 1:
        out["usuario"] = mail[0]
    elif len(plain) == 1 and plain[0]["url"]:
        out["usuario"] = plain[0]
    return out, ""


def _scan(info: dict) -> list[dict]:
    """UIA thread: the fields of the window (a browser: of its page documents, building them if needed)."""
    t0 = time.monotonic()
    if info["browser"]:
        docs = desktop._find_docs(info["xid"], poke=True)
        out: list[dict] = []
        for d in docs[:3]:
            try:
                doc = d.BuildUpdatedCache(desktop._cr("subtree"))
            except comtypes.COMError:
                continue
            out += _fields(doc, t0 + SEARCH)
        return out
    try:
        root = desktop._root_cached(info["xid"])
    except comtypes.COMError:
        return []
    return _fields(root, t0 + SEARCH)


def ventana_de(a: dict) -> dict | None:
    info, _err = desktop._resolve({k: a[k] for k in ("ventana", "xid") if a.get(k)})
    return info


def probar(info: dict) -> dict:
    """{"kinds": {usuario|clave: field}, "host", "secure", "app", "why"} of the form in this window."""
    def ax():
        for i in range(3):
            fs = _scan(info)
            if fs or i == 2:
                return fs
            time.sleep(0.5)  # a page that is still building its accessibility tree
        return []

    fs = st.uia(ax, timeout=20) or []
    kinds, why = _login(fs)
    urls = {f["url"] for f in kinds.values()}
    url = urls.pop() if len(urls) == 1 else ""
    p = urlsplit(url)
    web = p.scheme in ("http", "https")
    return {"kinds": kinds, "why": why, "host": (p.hostname or "").lower() if web else "",
            "secure": p.scheme == "https" or p.hostname in ("localhost", "127.0.0.1") if web else True,
            "app": st.proc_name(info["pid"]) or "la app", "web": web, "xid": info["xid"], "pid": info["pid"],
            "title": info["title"]}


def _read(el, pw: bool) -> int | str | None:
    """UIA thread: what the field holds (its length for a password: Windows may show it masked); None = unknown."""
    txt = desktop._text_of(el)
    if txt is None or (pw and not txt):
        return None
    return len(txt) if pw else txt


def _set_value(el, value: str, pw: bool) -> bool | None:
    """UIA thread: the field's own Value pattern. True = it holds the value; False = it holds something else (cleared);
    None = no Value pattern or the app refused it (the keyboard may still work)."""
    p = desktop._pattern(el, "Value")
    if p is None:
        return None
    try:
        p.SetValue(value)
    except comtypes.COMError:
        return None
    for _ in range(10):
        got = _read(el, pw)
        if got is None or got == (len(value) if pw else value):
            return True  # a password whose length cannot be read: trust the pattern, like the keyboard
        time.sleep(0.05)
    try:
        p.SetValue("")  # half a password is worse than none
    except comtypes.COMError:
        pass
    return False


def _focus(el) -> bool:
    return desktop._give_focus(el)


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
        pw = f["pw"]
        ok = st.uia(_set_value, f["el"], v, pw, timeout=10)
        if ok is None:  # no pattern: by the keyboard, only into this window's field with the cursor
            ok = False
            if st.activate_verified(plan["xid"]) and st.uia(_focus, f["el"], timeout=5) \
                    and st.active_xid() == plan["xid"]:
                st.key_combo("ctrl+a")
                ok = st.type_text(v)
                for _ in range(8):
                    time.sleep(0.06)
                    got = st.uia(_read, f["el"], pw, timeout=5)
                    if got is None or got == (len(v) if pw else v):
                        break
                else:
                    ok = False
                if not ok:
                    st.key_combo("ctrl+a", "backspace")  # half a password is worse than none
        (done if ok else bad).append(k)
    return {"done": done, "bad": bad, "error": ""}
