"""The keyboard of Artemis: key names in plain Spanish/English, typing that lands exactly, editing a field.

Facts decide, not app names: a character the keyboard layout lacks is pasted (xdotool would remap a spare key and can
drop or swap it); a field that publishes EditableText is written through accessibility; whatever is written is read
back from the field. The clipboard is restored with ALL its contents (images, files, rich text), and a secret never
goes through it, nor through a command line (stdin only).
"""
from __future__ import annotations

import re
import subprocess
import threading
import time
import unicodedata

import gi

gi.require_version("Atspi", "2.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Atspi, Gdk, GLib, Gtk  # noqa: E402

import system_tools as st  # noqa: E402

MODS_ALL = ("ctrl", "shift", "alt", "super", "ISO_Level3_Shift")


def _plain(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


# ------------------------------------------------------------------ key names
_MODS = {"ctrl": "ctrl", "control": "ctrl", "ctl": "ctrl", "cntrl": "ctrl", "shift": "shift", "mayus": "shift",
         "mayuscula": "shift", "mayusculas": "shift", "may": "shift", "alt": "alt", "opcion": "alt",
         "altgr": "ISO_Level3_Shift", "super": "super", "win": "super", "windows": "super", "meta": "super",
         "cmd": "super", "comando": "super", "logo": "super"}
_KEYS = {"enter": "Return", "intro": "Return", "return": "Return", "retorno": "Return", "esc": "Escape",
         "escape": "Escape", "tab": "Tab", "tabulador": "Tab", "tabulacion": "Tab", "space": "space",
         "espacio": "space", "backspace": "BackSpace", "retroceso": "BackSpace", "atras": "BackSpace",
         "delete": "Delete", "del": "Delete", "supr": "Delete", "suprimir": "Delete", "home": "Home",
         "inicio": "Home", "end": "End", "fin": "End", "pageup": "Prior", "pgup": "Prior", "repag": "Prior",
         "pageup_": "Prior", "pagedown": "Next", "pgdn": "Next", "pgdown": "Next", "avpag": "Next",
         "up": "Up", "arriba": "Up", "down": "Down", "abajo": "Down", "left": "Left", "izquierda": "Left",
         "right": "Right", "derecha": "Right", "insert": "Insert", "ins": "Insert", "insertar": "Insert",
         "menu": "Menu", "print": "Print", "printscreen": "Print", "imprpant": "Print", "pause": "Pause",
         "pausa": "Pause", "capslock": "Caps_Lock", "bloqmayus": "Caps_Lock", "numlock": "Num_Lock",
         "bloqnum": "Num_Lock", "scrolllock": "Scroll_Lock", "plus": "plus", "mas": "plus", "minus": "minus",
         "menos": "minus", "guion": "minus", "comma": "comma", "coma": "comma", "period": "period",
         "punto": "period", "slash": "slash", "barra": "slash", "backslash": "backslash", "igual": "equal",
         "equal": "equal"}
_PHRASES = (("pagina arriba", "repag"), ("pagina abajo", "avpag"), ("page up", "pageup"), ("page down", "pagedown"),
            ("bloq mayus", "bloqmayus"), ("bloq num", "bloqnum"), ("caps lock", "capslock"),
            ("num lock", "numlock"), ("alt gr", "altgr"), ("barra espaciadora", "espacio"),
            ("imprimir pantalla", "imprpant"), ("print screen", "printscreen"), ("borrar atras", "retroceso"),
            ("tecla windows", "super"), ("scroll lock", "scrolllock"))
_FILLER = {"flecha", "tecla", "la", "el", "key", "arrow", "luego", "despues", "then", "and", "pulsa", "pulsar",
           "presiona", "press", "de", "teclas", "keys"}
VALID = ("ctrl, mayús, alt, super, intro, esc, tab, espacio, retroceso, supr, inicio, fin, repág, avpág, flechas "
         "(arriba, abajo, izquierda, derecha), F1-F24, letras, números y signos")


def _keyname(tok: str, orig: str):
    """xdotool name of one word, or None."""
    if tok in _KEYS:
        return _KEYS[tok]
    if re.fullmatch(r"f([1-9]|1\d|2[0-4])", tok):
        return tok.upper()
    if len(orig) == 1:
        if orig.isascii() and orig.isalnum():
            return orig.lower()
        kv = Gdk.unicode_to_keyval(ord(orig))
        return Gdk.keyval_name(kv) if kv else None
    for cand in (orig, orig.capitalize(), orig.upper(), orig.lower()):  # kp_enter, XF86AudioPlay, Page_Up...
        if Gdk.keyval_from_name(cand) not in (0, 0xFFFFFF):
            return cand
    return None


def parse_keys(text: str, limit: int = 60) -> tuple[list[str], str]:
    """«Ctrl + Mayús + N», «control t», «flecha abajo», «abajo 5 veces», «ctrl+c ctrl+v» -> (['ctrl+shift+n'], '').
    An unknown name gives ([], message with the valid ones): nothing is pressed."""
    # a sign after «+» is the key itself: ctrl++ (zoom in), ctrl+, (settings)
    text = re.sub(r"\+\s*([+,;])(?=\s|$|[+,;])", lambda m: "+" + {"+": "plus", ",": "comma", ";": "semicolon"}[m[1]], text)
    s = _plain(text)
    for a, b in _PHRASES:
        s = s.replace(a, b)
    s = re.sub(r"(\d+)\s*(?:veces|vez|times|time|x)\b", r" *\1 ", s)
    s = re.sub(r"\bx(\d+)\b", r" *\1 ", s)
    s = s.replace("+", " + ").replace(",", " , ").replace(";", " , ")
    origs = text.replace("+", " + ").replace(",", " , ").replace(";", " , ").split()
    toks = [t for t in s.split() if t not in _FILLER]
    seq: list[str] = []
    mods: list[str] = []
    pending = 0
    for i, tok in enumerate(toks):
        if tok in (",", "+"):
            continue
        if tok == "del" and i + 1 < len(toks) and toks[i + 1] not in ("+", ",") and not toks[i + 1].startswith("*"):
            continue  # «tecla del menú»; alone or at the end it is Del
        if tok.startswith("*") and tok[1:].isdigit():
            n = max(1, min(int(tok[1:]), 50))
            if seq and not mods:
                seq.extend([seq[-1]] * (n - 1))
            else:
                pending = n
            continue
        orig = next((o for o in origs if _plain(o) == tok), tok)
        if tok in _MODS:
            mods.append(_MODS[tok])
            continue
        name = _keyname(tok, orig)
        if name is None:
            return [], f"No conozco la tecla «{orig}»; no pulsé nada. Valen: {VALID}."
        seq.extend(["+".join([*dict.fromkeys(mods), name])] * (pending or 1))
        mods, pending = [], 0
    if mods:
        seq.append("+".join(dict.fromkeys(mods)))
    if not seq:
        return [], "No entendí qué teclas pulsar; no pulsé nada."
    for chord in seq:  # these end the whole session: never from a voice command
        parts = set(chord.split("+"))
        if parts in ({"ctrl", "alt", "Delete"}, {"ctrl", "alt", "BackSpace"}):
            return [], f"No pulso {chord}: cierra la sesión entera. No pulsé nada."
        if {"ctrl", "alt"} <= parts and any(re.fullmatch(r"F([1-9]|1[0-2])", x) for x in parts):
            return [], f"No pulso {chord}: cambia a una consola sin escritorio. No pulsé nada."
    if len(seq) > limit:
        return [], f"Son {len(seq)} pulsaciones; el máximo es {limit}."
    return seq, ""


# ------------------------------------------------------------------ what changed after a key
def windows_snapshot() -> tuple[dict, int]:
    """Main thread: {xid: title} of the windows and dialogs, and the active one."""
    from gi.repository import Wnck  # noqa: PLC0415
    ok = (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG)
    ws = {w.get_xid(): w.get_name() for w in st._screen().get_windows() if w.get_window_type() in ok}
    return ws, st.active_xid()


def what_changed(before: tuple, after: tuple, xid: int) -> str:
    b, ba = before
    a, aa = after
    out = [f"se abrió «{a[x][:50]}»" for x in a if x not in b]
    out += [f"se cerró «{b[x][:50]}»" for x in b if x not in a]
    if xid in a and xid in b and a[xid] != b[xid]:
        out.append(f"el título pasó a «{a[xid][:60]}»")
    if aa != ba and aa in a and aa not in (xid,) and not any("se abrió" in o for o in out):
        out.append(f"ahora está delante «{a[aa][:50]}»")
    return "; ".join(out)


def asegurar(pid: int | None = None) -> str:
    """If another program holds the whole keyboard, take it back (agarre.py). What happened, or ""."""
    try:
        import agarre
        return agarre.asegurar(pid)
    except Exception:  # noqa: BLE001
        return ""


def release_modifiers() -> None:
    st.xdo("keyup", "ctrl", "shift", "alt", "super", "ISO_Level3_Shift")


# ------------------------------------------------------------------ typing
def _slow_char(c: str) -> bool:
    return not (c.isascii() and c.isprintable())


def type_stdin(text: str, delay: int = 8) -> bool:
    """xdotool type with the text on stdin: nothing in `ps`, nothing to escape, a leading dash is just text."""
    if not text:
        return True
    try:
        st.manos.ceder()
        with st.manos.mias():
            return subprocess.run(["xdotool", "type", "--clearmodifiers", "--delay", str(delay), "--file", "-"],
                                  input=text.encode(), capture_output=True, timeout=10 + len(text) * 0.05).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def missing_chars(text: str) -> list[str]:
    """Characters this keyboard layout cannot type directly (main thread): xdotool would have to remap a spare key."""
    km = Gdk.Keymap.get_for_display(Gdk.Display.get_default())
    out = []
    for c in dict.fromkeys(text):
        if c in "\n\t":
            continue
        kv = Gdk.unicode_to_keyval(ord(c))
        found = km.get_entries_for_keyval(kv)
        if not kv or not (found[0] if isinstance(found, tuple) else found):
            out.append(c)
    return out


_SKIP_TARGETS = {"TARGETS", "MULTIPLE", "TIMESTAMP", "SAVE_TARGETS", "DELETE", "INSERT_PROPERTY",
                 "INSERT_SELECTION", "LENGTH", "DELETE", "NULL"}
last: dict = {}  # how the last text went in: paste | keys (for tests and logs)


def clip_save():
    """Main thread: every target of the clipboard -> (list, 'empty' | 'big' | None)."""
    cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    ok, atoms = cb.wait_for_targets()
    if not ok or not atoms:
        return [], "empty"
    data, total, end = [], 0, time.monotonic() + 0.8  # this is the window's thread: a slow owner cannot freeze it
    first = ("UTF8_STRING", "text/plain;charset=utf-8", "image/png", "text/uri-list", "text/html")
    for at in sorted(atoms, key=lambda x: first.index(x.name()) if x.name() in first else len(first)):
        if at.name() in _SKIP_TARGETS:
            continue
        if data and time.monotonic() > end:
            break
        sel = cb.wait_for_contents(at)
        if sel is None:
            continue
        raw = bytes(sel.get_data() or b"")
        total += len(raw)
        if total > 48_000_000:
            return [], "big"
        data.append((at.name(), sel.get_data_type(), sel.get_format(), raw))
    return data, None if data else "empty"


_owner: dict = {}


def _own(entries: list, served: threading.Event | None = None) -> None:
    """Main thread: become the owner of the clipboard offering these (target name, type atom, format, bytes).
    (Gtk.Clipboard.set_with_data is not reachable from Python: the widget-level selection API is.)"""
    w = _owner.get("w")
    if w is None:
        w = _owner["w"] = Gtk.Invisible()
        w.realize()
    if "h" in _owner:
        w.disconnect(_owner.pop("h"))
    clip, disp = Gdk.SELECTION_CLIPBOARD, Gdk.Display.get_default()
    Gtk.selection_clear_targets(w, clip)
    if not entries:
        Gtk.selection_owner_set_for_display(disp, None, clip, Gdk.CURRENT_TIME)
        return
    for i, e in enumerate(entries):
        Gtk.selection_add_target(w, clip, Gdk.Atom.intern(e[0], False), i)

    def get(_w, sd, info, _t):
        _n, typ, fmt, raw = entries[info]
        sd.set(typ, fmt, raw)
        if served is not None:
            served.set()

    _owner["h"] = w.connect("selection-get", get)
    Gtk.selection_owner_set_for_display(disp, w, clip, Gdk.CURRENT_TIME)


def clip_restore(saved: tuple) -> None:
    data, why = saved
    _own([] if why or not data else data)


def clip_own(text: str, served: threading.Event) -> None:
    utf8 = Gdk.Atom.intern("UTF8_STRING", False)
    raw = text.encode()
    _own([(n, utf8, 8, raw) for n in ("UTF8_STRING", "text/plain;charset=utf-8", "STRING", "TEXT", "text/plain")],
         served)


def paste(text: str, terminal: bool = False) -> bool:
    """Through the clipboard, which gets back everything it held. False = the app never asked for the text."""
    saved = st.on_main(clip_save)
    if saved[1] == "big":
        return False
    served = threading.Event()
    st.on_main(clip_own, text, served)
    time.sleep(0.08)  # a clipboard manager (CopyQ, Klipper) asks for the text at once: that is not the app's paste
    served.clear()
    ok = st.xdo("key", "--clearmodifiers", "--", "ctrl+shift+v" if terminal else "ctrl+v")
    served.wait(1.5)
    time.sleep(0.2)  # the manager may still be the one that asked
    st.on_main(clip_restore, saved)
    return ok and served.is_set()


def type_text(text: str, terminal: bool = False, secret: bool = False) -> bool:
    """Type into the focused window exactly: layout characters by keys, the rest pasted; a secret only by keys."""
    if not text:
        return True
    miss = st.on_main(missing_chars, text)
    if secret:
        last["via"] = "keys"
        return type_stdin(text, 40 if miss or any(_slow_char(c) for c in text) else 12)
    if not miss and "\n" not in text and "\t" not in text and len(text) <= 40:
        last["via"] = "keys"
        return type_stdin(text)
    if paste(text, terminal):
        last["via"] = "paste"
        return True
    last["via"] = "keys"
    return type_stdin(text, 30)  # the clipboard was not usable: keys, slowly, and the caller reads it back


# ------------------------------------------------------------------ editing a field
Role = Atspi.Role
TEXTY = (Role.ENTRY, Role.PASSWORD_TEXT, Role.TEXT, Role.SPIN_BUTTON, Role.DOCUMENT_TEXT, Role.DOCUMENT_WEB,
         Role.PARAGRAPH, Role.COMBO_BOX, Role.TERMINAL)


def parse_mode(v) -> tuple[str, str]:
    """reemplazar -> (mode, phrase): default | all | end | start | cursor | phrase."""
    s = str(v if v is not None else "").strip()
    low = _plain(s)
    if low == "":
        return "default", ""
    if low in ("si", "yes", "true", "1", "todo", "all"):
        return "all", ""
    if low in ("no", "false", "0", "final", "fin", "end", "append"):
        return "end", ""
    if low in ("inicio", "principio", "start"):
        return "start", ""
    if low in ("cursor", "aqui"):
        return "cursor", ""
    return "phrase", s


def enter_kind(v) -> str:
    low = _plain(str(v or ""))
    if low in ("shift", "salto", "nueva linea", "linea", "shift+return", "mayus"):
        return "shift+Return"
    return "Return" if low in ("1", "true", "si", "yes") else ""


def _focused_scan(info: dict) -> dict:
    """AT-SPI thread: the field with the keyboard focus in this window, and whether it has editable fields at all."""
    import desktop as d  # noqa: PLC0415
    app = d._app_of(info["pid"])
    frame = d._frame_of(app, info) if app is not None else None
    out = {"acc": None, "fields": 0, "activo": False}
    elegido = None
    stack, seen, end = [frame] if frame is not None else [], 0, time.monotonic() + 0.9
    while stack and seen < 5000 and time.monotonic() < end:
        node = stack.pop()
        seen += 1
        try:
            role = node.get_role()
            s = node.get_state_set()
            if role in TEXTY and (s.contains(Atspi.StateType.EDITABLE) or role == Role.PASSWORD_TEXT):
                out["fields"] += 1
                if s.contains(Atspi.StateType.FOCUSED) and s.contains(Atspi.StateType.SHOWING):
                    out["acc"] = node
            elif role in d.ELEGIBLES and s.contains(Atspi.StateType.FOCUSED) and s.contains(Atspi.StateType.SHOWING):
                elegido = node
        except GLib.Error:
            continue
        stack.extend(d._children(node))
    if out["acc"] is None and elegido is not None:
        out.update(acc=_campo_de(elegido), activo=True)
    return out


def _campo_de(opcion):
    """AT-SPI thread: a box with suggestions (a command palette, a search) says the focus is on the suggestion, but the
    keys go to its field: the nearest editable one around that suggestion."""
    import desktop as d  # noqa: PLC0415
    up, end = opcion, time.monotonic() + 0.8
    for _ in range(14):
        antes = up  # already searched: each level only looks at what is new
        try:
            up = up.get_parent()
            if up is None or up.get_role() in (Role.FRAME, Role.APPLICATION, *d.DOCS):
                return None
        except GLib.Error:
            return None
        stack, seen = [k for k in reversed(d._children(up, 60)) if k != antes], 0
        while stack and seen < 400 and time.monotonic() < end:
            n = stack.pop()
            seen += 1
            try:
                s = n.get_state_set()
                if n.get_role() in TEXTY and s.contains(Atspi.StateType.EDITABLE) and s.contains(Atspi.StateType.SHOWING):
                    return n
                if n.get_role() in d.ELEGIBLES:
                    continue  # another suggestion: nothing to write in there
            except GLib.Error:
                continue
            stack.extend(reversed(d._children(n, 60)))
    return None


def focused_field(info: dict) -> tuple[dict | None, int]:
    """(element record like those of `elementos`, number of editable fields seen). None = nothing has the cursor."""
    import desktop as d  # noqa: PLC0415
    got = st.atspi(_focused_scan, info) or {"acc": None, "fields": 0}
    acc = got["acc"]
    if acc is None:
        return None, got["fields"]

    def desc():
        return d._name(acc), acc.get_role()
    name, role = st.atspi(desc)
    return ({"acc": acc, "role": role, "name": name or "campo con el cursor", "xid": info["xid"], "pid": info["pid"],
             "geom": info["geom"], "client": info["client"], "title": info["title"], "browser": info["browser"],
             "terminal": info["terminal"], "t": time.monotonic(), "activo": got.get("activo", False)}, got["fields"])


def _paras(acc) -> list:
    """The paragraphs of the document this paragraph belongs to (Writer, Docs-like editors publish one node per
    paragraph); [acc] for anything else."""
    try:
        if acc.get_role() != Role.PARAGRAPH:
            return [acc]
        up = acc.get_parent()
        kids = [up.get_child_at_index(i) for i in range(min(up.get_child_count(), 600))] if up else []
        kids = [k for k in kids if k is not None and k.get_role() == Role.PARAGRAPH and "Text" in k.get_interfaces()]
        return kids if acc.get_index_in_parent() >= 0 and kids else [acc]
    except GLib.Error:
        return [acc]


def _doc_text(paras: list) -> str:
    return "\n".join((Atspi.Text.get_text(p, 0, Atspi.Text.get_character_count(p)) or "").replace("\ufffc", "")
                     for p in paras)


def probe(rec: dict) -> dict:
    """AT-SPI thread: what the field is and holds (text up to 100k characters)."""
    import desktop as d  # noqa: PLC0415
    acc = d._valid(rec)
    if acc is None:
        return {"stale": True}
    try:
        ifs = acc.get_interfaces()
        s = acc.get_state_set()
        out = {"edit": "EditableText" in ifs, "text": "Text" in ifs, "multi": s.contains(Atspi.StateType.MULTI_LINE),
               "n": -1, "before": None, "caret": -1}
        paras = _paras(acc)
        if out["text"] and (len(paras) > 1 or acc.get_role() == Role.PARAGRAPH):
            out["doc"], out["multi"] = True, True
            out["before"] = _doc_text(paras)
            out["n"] = len(out["before"])
            return out
        if out["text"]:
            n = Atspi.Text.get_character_count(acc)
            out["n"] = n
            out["caret"] = Atspi.Text.get_caret_offset(acc)
            if n <= 100_000:
                out["before"] = (Atspi.Text.get_text(acc, 0, n) or "").replace("\ufffc", "")
        return out
    except GLib.Error:
        return {"stale": True}


def effective_mode(mode: str, pr: dict) -> tuple[str, str]:
    """The default never erases a document: a multi-line field with text takes the new text where the cursor is."""
    if mode != "default":
        return mode, ""
    before = pr.get("before")
    if pr.get("doc") and before:
        return "cursor", (" Es un documento con texto: no lo borré, escribí donde estaba el cursor (para sustituirlo "
                          "todo: reemplazar=si).")
    big = pr.get("multi") and ((before is not None and (len(before) > 80 or "\n" in before)) or pr.get("n", 0) > 80)
    if big:
        return "cursor", (" El campo ya tenía texto y es de varias líneas: no lo borré, escribí donde estaba el "
                          "cursor (para sustituirlo todo: reemplazar=si).")
    return "all", ""


def _find(before: str, phrase: str) -> tuple[int, int]:
    """(index of the first match or -1, how many times it appears); case is ignored when the exact one is absent."""
    i = before.find(phrase)
    if i >= 0:
        return i, before.count(phrase)
    low = before.lower()
    j = low.find(phrase.lower())
    return (j, low.count(phrase.lower())) if len(low) == len(before) and j >= 0 else (-1, 0)


def ax_edit(rec: dict, text: str, mode: str, phrase: str) -> dict:
    """AT-SPI thread: write without the keyboard. {"ok"} or {"no": reason}; text selection only if text is empty."""
    import desktop as d  # noqa: PLC0415
    acc = d._valid(rec)
    if acc is None:
        return {"no": "stale"}
    try:
        paras = _paras(acc)
        if len(paras) > 1 or acc.get_role() == Role.PARAGRAPH:
            if mode == "all":
                return {"no": "doc"}  # the whole document is the keyboard's (ctrl+a), not one paragraph
            if mode in ("end", "start"):
                acc = paras[-1 if mode == "end" else 0]
        n = Atspi.Text.get_character_count(acc)
        raw = len(text.encode())
        if mode == "phrase":
            hits = [(p, *_find(Atspi.Text.get_text(p, 0, Atspi.Text.get_character_count(p)) or "", phrase))
                    for p in paras]
            hits = [h for h in hits if h[1] >= 0]
            if not hits:
                return {"no": "nofound"}
            acc, i, _c = hits[0]
            cnt = sum(h[2] for h in hits)
            if not text:
                sel = (Atspi.Text.set_selection(acc, 0, i, i + len(phrase)) if Atspi.Text.get_n_selections(acc)
                       else Atspi.Text.add_selection(acc, i, i + len(phrase)))
                return {"ok": sel, "found": cnt, "select": True}
            if "EditableText" not in acc.get_interfaces():
                return {"no": "ro"}
            Atspi.EditableText.delete_text(acc, i, i + len(phrase))
            return {"ok": Atspi.EditableText.insert_text(acc, i, text, raw), "found": cnt}
        if "EditableText" not in acc.get_interfaces():
            return {"no": "ro"}
        if mode == "all":
            return {"ok": Atspi.EditableText.set_text_contents(acc, text)}
        pos = {"end": n, "start": 0}.get(mode)
        if pos is None:
            pos = max(0, Atspi.Text.get_caret_offset(acc))
        ok = Atspi.EditableText.insert_text(acc, pos, text, raw)
        if ok and mode == "cursor":
            Atspi.Text.set_caret_offset(acc, pos + len(text))
        return {"ok": ok}
    except GLib.Error:
        return {"no": "error"}


def select_phrase(rec: dict, phrase: str) -> dict:
    return ax_edit(rec, "", "phrase", phrase)


def _norm(s: str) -> str:
    return s.replace("\r\n", "\n").replace("\ufffc", "").rstrip("\n")


def readback(rec: dict) -> tuple[str | None, int]:
    """AT-SPI thread: (text up to 100k characters or None, character count)."""
    import desktop as d  # noqa: PLC0415
    acc = d._valid(rec)
    if acc is None:
        return None, -1
    try:
        if "Text" not in acc.get_interfaces():
            return None, -1
        paras = _paras(acc)
        if len(paras) > 1 or acc.get_role() == Role.PARAGRAPH:
            doc = _doc_text(paras)
            return _norm(doc), len(doc)
        n = Atspi.Text.get_character_count(acc)
        return (_norm(Atspi.Text.get_text(acc, 0, n)) if n <= 100_000 else None), n
    except GLib.Error:
        return None, -1


def verify(pr: dict, got: tuple, text: str, mode: str, phrase: str, secret: bool) -> bool | None:
    """Does the field now hold what it should? None = cannot be told."""
    gtxt, gn = got
    if gn < 0:
        return None
    before, n = pr.get("before"), pr.get("n", -1)
    if secret:  # a mask hides the characters, never their number
        return gn == len(text) if mode == "all" else None
    if mode == "all" and gtxt is not None and gtxt != _norm(text):
        if before and gtxt in (_norm(before + text), _norm(text + before)):
            return False  # the old text was not replaced
        alnum = [re.sub(r"[\W_]+", "", x).lower() for x in (text, gtxt)]
        # the field completed it (youtube.com) or gave it its own format ((300) 123-4567)
        return gtxt.startswith(_norm(text)) or bool(alnum[0]) and alnum[0] == alnum[1]
    if mode == "all":
        return gtxt == _norm(text) if gtxt is not None else gn in (len(text), len(text.replace("\n", "\r\n")))
    if before is None or gtxt is None:
        if n < 0:
            return None
        return gn == n + len(text) - (len(phrase) if mode == "phrase" else 0)
    if mode == "end":
        return gtxt == _norm(before + text)
    if mode == "start":
        return gtxt == _norm(text + before)
    if mode == "phrase":
        i, _c = _find(before, phrase)
        return gtxt == _norm(before[:i] + text + before[i + len(phrase):])
    return len(gtxt) == len(_norm(before)) + len(text) and text.strip("\n") in gtxt
