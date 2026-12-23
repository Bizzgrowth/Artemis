"""Her name: the ONE place where it is written, and how it is recognised when somebody says it.

    NOMBRE            what she is called (screen, voice, prompts, notices)
    es_ella(text)     her name is anywhere in the text
    fin_llamada(text) it opens with her name (after «oye», «hey»…): where the rest starts, else -1
    sin_nombre(text)  the text without the call at the start
    al_oido(text)     a transcript with her name written right («arte mis, abre» -> «Artemis, abre»)

By SOUND, not by a list of spellings: the transcribers write «Arte mis», «Artemiss», «Artemi», «Artémis», «Artimis» for one
same sound, in any language. The name she had before still works, only written exactly (ANTES).
"""
from __future__ import annotations

import functools
import re
import unicodedata

NOMBRE = "Artemis"
ANTES = ("aura",)

_PAL = re.compile(r"[^\W\d_]+")


@functools.lru_cache(maxsize=4096)
def _clave(s: str) -> str:
    """Letters that sound alike in most languages, folded: s/z/ss, i/y, t/th, ph/f; no accents, no doubles."""
    s = "".join(c for c in unicodedata.normalize("NFD", s.lower()) if c.isalpha())
    for a, b in (("th", "t"), ("ph", "f"), ("sch", "s"), ("sh", "s"), ("ch", "s"), ("tz", "s"), ("h", "")):
        s = s.replace(a, b)
    s = s.translate(str.maketrans("zyßçcqwv", "siskkkbb"))
    return re.sub(r"(.)\1+", r"\1", s)


def _dist(a: str, b: str) -> int:
    fila = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        antes, fila[0] = fila[0], i
        for j, y in enumerate(b, 1):
            antes, fila[j] = fila[j], min(fila[j] + 1, fila[j - 1] + 1, antes + (x != y))
    return fila[-1]


YO = _clave(NOMBRE)


@functools.lru_cache(maxsize=1)
def _antes() -> tuple:
    """The old name, except where it is an everyday word («il aura», French)."""
    try:
        import idioma
        return () if idioma.main_language() == "fr" else ANTES
    except Exception:  # noqa: BLE001
        return ANTES


def _suena(palabras: list[str], margen: int) -> bool:
    k = _clave("".join(palabras))
    return abs(len(k) - len(YO)) <= margen and k[:1] in (YO[0], "e", "o", YO[1]) and _dist(k, YO) <= margen


def _busca(text: str, hasta: int | None, margen: int):
    """(start, end) of the first run of 1-3 words that sounds like her name, starting within the first «hasta» words."""
    ws = list(_PAL.finditer(text or ""))
    for i in range(len(ws) if hasta is None else min(hasta, len(ws))):
        if ws[i].group(0).lower() in _antes():
            return ws[i].start(), ws[i].end()
        for n in (1, 2, 3):
            r = ws[i:i + n]
            # in pieces («arte mis») it must be exact, unless it opens the sentence («il a remis» is not her)
            if len(r) == n and _suena([w.group(0) for w in r], margen if n == 1 else min(1, margen) if i == 0 else 0):
                if n > 1 and _suena([w.group(0) for w in r[1:]], 0):
                    continue  # «a arte mis»: the «a» is not hers
                return r[0].start(), r[-1].end()
    return None


def es_ella(text: str) -> bool:
    return _busca(text, None, 1) is not None or fin_llamada(text) >= 0


def fin_llamada(text: str) -> int:
    """Up to two short words before it («hola», «oye», «hey», «eh, dis»). Said first it may be further off (2 sounds)."""
    m = _busca(text, 1, 2)
    if m is None:
        m = _busca(text, 3, 1)
        if m is not None and any(len(w) > 5 for w in _PAL.findall(text[:m[0]])):
            m = None
    return -1 if m is None else m[1]


def sin_nombre(text: str) -> str:
    i = fin_llamada(text)
    t = (text or "") if i < 0 else text[i:].lstrip(" \t\n,.:;!¡¿?-–—") if not re.match(r"\W*[¿¡]", text[i:]) \
        else re.sub(r"^[^¿¡]*", "", text[i:])
    return t.strip() or (text or "").strip()


def al_oido(text: str) -> str:
    """Her name written right, in every place it sounds; the old name is left as it was said."""
    if not text:
        return text
    fuera, i = [], 0
    for _ in range(8):
        m = _busca(text[i:], None, 1)
        if m is None:
            break
        a, b = i + m[0], i + m[1]
        fuera.append(text[i:a] + (text[a:b] if text[a:b].lower() in _antes() else NOMBRE))
        i = b
    return "".join(fuera) + text[i:]
