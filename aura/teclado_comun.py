"""The keyboard's words and checks that every system shares (teclado.py on Linux, desktop_windows.py on Windows).

Key names in plain Spanish/English («control t», «abajo 5 veces», «ctrl++»), the modes of escribir (reemplazar=,
enter=), whether a field now holds what was written, and what a key changed among the windows. Nothing here talks
to a display: the one thing that depends on it (does this single word name a key of THIS keyboard?) is the
`keyname` function each system passes to parse_keys.
"""
from __future__ import annotations

import re
import unicodedata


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


def known_key(tok: str, orig: str, keyname) -> str | None:
    """The key name (xdotool's) of one word, or None. keyname(orig) answers for what this system's keyboard has:
    a sign («ñ», «@»), a raw name («Page_Up», «XF86AudioPlay»)."""
    if tok in _KEYS:
        return _KEYS[tok]
    if re.fullmatch(r"f([1-9]|1\d|2[0-4])", tok):
        return tok.upper()
    if len(orig) == 1 and orig.isascii() and orig.isalnum():
        return orig.lower()
    return keyname(orig)


def parse_keys(text: str, keyname, limit: int = 60) -> tuple[list[str], str]:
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
    usados: set = set()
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
        k = next((k for k, o in enumerate(origs) if k not in usados and _plain(o) == tok), None)  # this one, in order
        orig = tok if k is None else origs[k]
        usados.add(k)
        if tok in _MODS:
            mods.append(_MODS[tok])
            continue
        name = known_key(tok, orig, keyname)
        if name is None:
            texto = " Un texto se escribe con escribir." if len(orig) > 1 and orig.isalpha() else ""
            return [], f"No conozco la tecla «{orig}»; no pulsé nada.{texto} Valen: {VALID}."
        if len(orig) == 1 and orig.isalpha() and orig.isupper() and not mods and name == orig.lower():
            name = f"shift+{name}"  # «M e d i c i n a» spelled out keeps its capital (23/12: it came out lowercase)
        seq.extend(["+".join([*dict.fromkeys(mods), name])] * (pending or 1))
        mods, pending = [], 0
    if mods:
        seq.append("+".join(dict.fromkeys(mods)))
    if not seq:
        return [], "No entendí qué teclas pulsar; no pulsé nada."
    for chord in seq:  # these end or lock the whole session: never from a voice command
        parts = set(chord.split("+"))
        if parts in ({"ctrl", "alt", "Delete"}, {"ctrl", "alt", "BackSpace"}):
            return [], f"No pulso {chord}: cierra la sesión entera. No pulsé nada."
        if parts == {"super", "l"}:
            return [], f"No pulso {chord}: bloquea la sesión. No pulsé nada."
        if {"ctrl", "alt"} <= parts and any(re.fullmatch(r"F([1-9]|1[0-2])", x) for x in parts):
            return [], f"No pulso {chord}: cambia a una consola sin escritorio. No pulsé nada."
    if len(seq) > limit:
        return [], f"Son {len(seq)} pulsaciones; el máximo es {limit}."
    return seq, ""


# ------------------------------------------------------------------ what changed after a key
def what_changed(before: tuple, after: tuple, xid: int) -> str:
    """before/after: ({window id: title} of the windows and dialogs, the active one)."""
    b, ba = before
    a, aa = after
    out = [f"se abrió «{a[x][:50]}»" for x in a if x not in b]
    out += [f"se cerró «{b[x][:50]}»" for x in b if x not in a]
    if xid in a and xid in b and a[xid] != b[xid]:
        out.append(f"el título pasó a «{a[xid][:60]}»")
    if aa != ba and aa in a and aa not in (xid,) and not any("se abrió" in o for o in out):
        out.append(f"ahora está delante «{a[aa][:50]}»")
    return "; ".join(out)


# ------------------------------------------------------------------ writing into a field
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


def _norm(s: str) -> str:
    return s.replace("\r\n", "\n").replace("\r", "\n").replace("\ufffc", "").rstrip("\n")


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
    return len(gtxt) == len(_norm(before)) + len(_norm(text)) and _norm(text).strip("\n") in gtxt
