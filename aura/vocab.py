"""What the user probably meant: names from THIS computer, matched by sound.

Speech-to-text mangles proper names ("Grok Bot" -> "rockbot", "Grogbot", "rock, bot").
No fixed catalogue: the vocabulary is rebuilt from what exists right now (installed apps,
taskbar, open windows, browser tabs) and each transcript is compared to it phonetically
(Spanish/English sound rules + edit distance). The engine gets the candidates as a hint
and decides with context; nothing in the transcript is replaced blindly.
"""

from __future__ import annotations

import re
import time
import unicodedata

_cache: dict = {"t": 0.0, "items": []}
TTL = 20.0


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def key(s: str) -> str:
    """A rough sound key: spelling differences that sound alike collapse to one form."""
    s = re.sub(r"[^a-z0-9ñ]", "", _plain(s))
    s = re.sub(r"(?:gu|hu|wh|w)(?=[aeiou])", "u", s)  # "guasap" ~ "whatsapp", "huevo" ~ "uevo"
    s = s.replace("ts", "s")
    for a, b in (("ph", "f"), ("ck", "k"), ("qu", "k"), ("sh", "x"), ("ch", "x"), ("ll", "y"), ("gue", "ge"),
                 ("gui", "gi"), ("ce", "se"), ("ci", "si"), ("ge", "je"), ("gi", "ji"), ("wh", "u"), ("ee", "i"),
                 ("oo", "u"), ("ou", "u")):
        s = s.replace(a, b)
    s = s.translate(str.maketrans({"c": "k", "q": "k", "g": "k", "z": "s", "v": "b", "w": "u", "y": "i",
                                   "j": "x", "ñ": "n", "p": "b", "d": "t"}))
    s = s.replace("h", "")
    return re.sub(r"(.)\1+", r"\1", s)  # double letters sound single


def _lev(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def similarity(a: str, b: str) -> float:
    ka, kb = key(a), key(b)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    return 1.0 - _lev(ka, kb) / max(len(ka), len(kb))


def _gather() -> list[tuple[str, str]]:
    """(name, kind) of everything the user might name right now."""
    import system_tools as st

    items: list[tuple[str, str]] = []
    try:
        if hasattr(st, "installed_apps"):  # Windows: the Start menu's own list
            items += [(a.name, "app instalada") for a in st.installed_apps() if getattr(a, "name", "")]
        else:
            from gi.repository import Gio

            for app in Gio.AppInfo.get_all():
                name = app.get_name() or ""
                if name and not re.search(r"-[a-p]{32}-", app.get_id() or ""):
                    items.append((name, "app instalada"))
    except Exception:  # noqa: BLE001
        pass
    try:
        import desktop

        for it in desktop._taskbar() or []:
            n = it.get("name") or it.get("app") or ""
            if n:
                items.append((n, "en la barra de tareas"))
    except Exception:  # noqa: BLE001
        pass
    try:
        for w in st.windows():
            items.append((st.window_app(w), "ventana abierta"))
            items.append((w.get_name() or "", "ventana abierta"))
    except Exception:  # noqa: BLE001
        pass
    try:
        for _b, _w, tabs, _a in st._session_windows():
            for t in tabs:
                items.append((t["title"], "pestaña del navegador"))
                items.append((st._host(t["url"]).split(".")[-2] if "." in st._host(t["url"]) else "",
                              "web abierta en una pestaña"))
    except Exception:  # noqa: BLE001
        pass
    # Long names are also said by their first word(s): "Minecraft" for "Minecraft Launcher".
    for name, kind in list(items):
        words = re.findall(r"[\w]+", name)
        if len(words) >= 2:
            items.append((words[0], kind))
            if len(words) >= 3:
                items.append((" ".join(words[:2]), kind))
    seen, out = set(), []
    for name, kind in items:
        name = re.sub(r"\s+", " ", name).strip()
        if len(name) < 3 or len(name) > 60 or (name.lower(), kind) in seen:
            continue
        seen.add((name.lower(), kind))
        out.append((name, kind))
    return out


def vocabulary() -> list[tuple[str, str]]:
    if time.monotonic() - _cache["t"] > TTL:
        _cache["items"] = _gather()
        _cache["t"] = time.monotonic()
    return _cache["items"]


COMMON = set("""abre abrir abreme abrime pon ponme cierra cierralo busca buscar escribe dime mira quiero puedes
podrias favor por para que como donde esta este esto eso ese esa una uno unos las los del con sin mas muy
ahora aqui alli ventana pestana navegador app aplicacion programa pantalla barra tareas terminal archivo carpeta
hola gracias bien vale dale okay bueno mira oye aura""".split())


def candidates(text: str, limit: int = 4, threshold: float = 0.78) -> list[tuple[str, str, str, float]]:
    """[(what was heard, name it sounds like, kind, score)] — only names that are not already literally there."""
    words = re.findall(r"[\wáéíóúñü]+", text.lower())
    grams = []
    for n in (1, 2, 3):
        for i in range(len(words) - n + 1):
            g = words[i:i + n]
            if n == 1 and (g[0] in COMMON or len(g[0]) < 4):
                continue
            if all(w in COMMON for w in g):
                continue
            grams.append(" ".join(g))
    if not grams:
        return []
    plain_text = re.sub(r"[^a-z0-9ñ]+", " ", _plain(text))
    best: dict[str, tuple] = {}
    for name, kind in vocabulary():
        if re.sub(r"[^a-z0-9ñ]+", " ", _plain(name)).strip() in plain_text:
            continue  # said literally: nothing to fix
        kn = key(name)
        if len(kn) < 4:
            continue
        for g in grams:
            kg = key(g)
            if abs(len(kg) - len(kn)) > max(2, len(kn) // 3):
                continue
            s = similarity(g, name)
            need = threshold if len(kn) > 5 else max(threshold, 0.9)  # short names need a closer sound
            if s >= need and s > best.get(name, (0,))[0]:
                best[name] = (s, g, kind)
    ranked = sorted(((v[1], k, v[2], round(v[0], 2)) for k, v in best.items()), key=lambda x: -x[3])
    return ranked[:limit]


def hint(text: str) -> str:
    """One line for the engine, or ''."""
    c = candidates(text)
    if not c:
        return ""
    parts = [f"«{heard}» suena como «{name}» ({kind})" for heard, name, kind, _s in c]
    return ("[La voz se transcribe con errores en nombres propios. Lo dicho se parece a: " + "; ".join(parts)
            + ". Si encaja con lo que pide, úsalo sin preguntar.]")


def best_app(query: str, threshold: float = 0.75):
    """Installed app whose name sounds like the query (fallback for find_app)."""
    from gi.repository import Gio

    best, score = None, threshold
    for app in Gio.AppInfo.get_all():
        name = app.get_name() or ""
        if not name or re.search(r"-[a-p]{32}-", app.get_id() or ""):
            continue
        s = similarity(query, name)
        if s > score:
            best, score = app, s
    return best
