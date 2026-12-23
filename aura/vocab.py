"""What the user probably meant: names from THIS computer, matched by sound.

Speech-to-text mangles proper names ("Grok Bot" -> "rockbot", "Grogbot", "rock, bot").
No fixed catalogue: the vocabulary is rebuilt from what exists right now (installed apps,
taskbar, open windows, browser tabs) and each transcript is compared to it phonetically
(Spanish/English sound rules + edit distance). The engine gets the candidates as a hint
and decides with context; nothing in the transcript is replaced blindly.
"""

from __future__ import annotations

import functools
import re
<<<<<<< nuestro
import sys
=======
>>>>>>> linux
import threading
import time
import unicodedata

_cache: dict = {"t": 0.0, "items": [], "gente": []}
TTL = 20.0
LINUX = sys.platform.startswith("linux")
_resto: dict = {"items": [], "t": 0.0}  # Linux: the last apps / taskbar / tabs gathered by the worker
_worker = threading.Lock()  # Linux: one worker at a time (a second refresh while one runs just waits for it)
stats: dict = {}  # last build: ms on the interface thread (ventanas_ms), ms of the worker (resto_ms), counts


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


@functools.lru_cache(maxsize=16384)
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
    return _sim_keys(key(a), key(b))


def _lev_within(a: str, b: str, k: int) -> int:
    """Edit distance, or k+1 as soon as it must exceed k (a banded row: almost every pair stops at once)."""
    if abs(len(a) - len(b)) > k:
        return k + 1
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        lo, hi = max(1, i - k), min(len(b), i + k)
        if lo > 1:
            cur[lo - 1] = k + 1
        best = cur[0] if lo == 1 else k + 1
        for j in range(lo, hi + 1):
            v = min(prev[j] + 1 if j <= len(b) else k + 1, cur[j - 1] + 1, prev[j - 1] + (ca != b[j - 1]))
            cur[j] = v
            if v < best:
                best = v
        for j in range(hi + 1, len(b) + 1):
            cur[j] = k + 1
        if best > k:
            return k + 1
        prev = cur
    return prev[-1] if prev[-1] <= k else k + 1


def _sim_keys(ka: str, kb: str) -> float:
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    return 1.0 - _lev(ka, kb) / max(len(ka), len(kb))


@functools.lru_cache(maxsize=16384)
def _plain_name(name: str) -> str:
    return re.sub(r"[^a-z0-9ñ]+", " ", _plain(name)).strip()


def _windows_now() -> list[tuple[str, str]]:
    """The open windows: app and title of each. Linux: Wnck, so only on the interface (GTK) thread; it reads what
    Wnck already has (and /proc for a window without an app name): a few ms even with many windows."""
    import system_tools as st

    items: list[tuple[str, str]] = []
    try:
        for w in st.windows():
            items.append((st.window_app(w), "ventana abierta"))
            items.append((w.get_name() or "", "ventana abierta"))
    except Exception:  # noqa: BLE001
        pass
    return items


def _rest_now() -> list[tuple[str, str]]:
    """Installed apps, taskbar and browser tabs. Any thread: Gio's app list, a gdbus call to Cinnamon (the taskbar,
    up to 4 s), the browsers' session files (their windows are asked on the interface thread, a short hop)."""
    import system_tools as st

    items: list[tuple[str, str]] = []
    try:
        if not LINUX and hasattr(st, "installed_apps"):  # Windows: the Start menu's own list
            items += [(a.name, "app instalada") for a in st.installed_apps() if getattr(a, "name", "")]
        else:  # Linux: Gio's list (st.installed_apps() gives Gio.AppInfo, which has no .name: it gave no apps)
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
<<<<<<< nuestro
=======
        for app, title in st.on_main(lambda: [(st.window_app(w), w.get_name() or "") for w in st.windows()]):
            items.append((app, "ventana abierta"))
            items.append((title, "ventana abierta"))
    except Exception:  # noqa: BLE001
        pass
    try:
>>>>>>> linux
        for _b, _w, tabs, _a in st._session_windows():
            for t in tabs:
                items.append((t["title"], "pestaña del navegador"))
                items.append((st._host(t["url"]).split(".")[-2] if "." in st._host(t["url"]) else "",
                              "web abierta en una pestaña"))
    except Exception:  # noqa: BLE001
        pass
    return items


def _finish(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Long names also by their first word(s) ("Minecraft" for "Minecraft Launcher"); clean and dedupe."""
    items = list(items)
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


<<<<<<< nuestro
def _on_ui_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def _rest_worker(wins: list[tuple[str, str]]) -> None:
    """Linux, off the interface: the slow part, then the whole list replaces the cache."""
    try:
        t0 = time.perf_counter()
        rest = _rest_now()
        full = _finish(wins + rest)
        _resto.update(items=rest, t=time.monotonic())
        _cache.update(items=full, t=time.monotonic())
        stats.update(resto_ms=round((time.perf_counter() - t0) * 1000, 1), items=len(full),
                     hilo_resto=threading.current_thread().name)
    except Exception:  # noqa: BLE001
        pass
    finally:
        _worker.release()


def _gather() -> list[tuple[str, str]]:
    """(name, kind) of everything the user might name right now.

    Linux on the interface thread (the engine refreshes it there because Wnck lives there): only the window list
    is read here (< 20 ms); the rest (installed apps, taskbar, browser tabs, first-word names) is built by a worker
    thread that then replaces the cache. Until it does, the fresh windows go with the last apps/tabs it gathered.
    Linux on any other thread: the windows through a short hop to the interface thread, the rest right here."""
    if not LINUX:
        t0 = time.perf_counter()
        out = _finish(_rest_now() + _windows_now())
        stats.update(ventanas_ms=None, resto_ms=round((time.perf_counter() - t0) * 1000, 1), items=len(out))
        return out
    if _on_ui_thread():
        t0 = time.perf_counter()
        wins = _windows_now()
        out = _finish(wins + list(_resto["items"]))
        stats.update(ventanas_ms=round((time.perf_counter() - t0) * 1000, 2), ventanas=len(wins) // 2)
        if _worker.acquire(blocking=False):
            try:
                threading.Thread(target=_rest_worker, args=(wins,), daemon=True, name="aura-vocab-resto").start()
            except RuntimeError:
                _worker.release()
        return out
    import system_tools as st
    try:
        wins = st.on_main(_windows_now) if hasattr(st, "on_main") else _windows_now()
    except Exception:  # noqa: BLE001  (interface busy or gone: the windows of the last build)
        wins = [it for it in _cache["items"] if it[1] == "ventana abierta"]
    rest = _rest_now()
    _resto.update(items=rest, t=time.monotonic())
    return _finish(wins + rest)


def wait_rest(timeout: float = 10.0) -> bool:
    """Linux: wait for a running worker (tests, startup). True when none is running."""
    if _worker.acquire(timeout=timeout):
        _worker.release()
        return True
    return False


def vocabulary() -> list[tuple[str, str]]:
    if time.monotonic() - _cache["t"] > TTL:
=======
_busy = threading.Lock()


def _refresh() -> None:
    if not _busy.acquire(blocking=False):
        return
    try:
        try:
            import perfil
            _cache["gente"] = [p for p in perfil.nombres() + [perfil.load().get("empresa") or ""] if p]
        except Exception:  # noqa: BLE001
            pass
>>>>>>> linux
        _cache["items"] = _gather()
        _cache["t"] = time.monotonic()
    finally:
        _busy.release()


def vocabulary() -> list[tuple[str, str]]:
    """The names, never older than needed. The interface thread never gathers them (Gio.AppInfo.get_all stopped it
    0.6 s): it gets the last list and a worker brings the new one."""
    if time.monotonic() - _cache["t"] > TTL:
        if _cache["items"] or threading.current_thread() is threading.main_thread():  # nobody waits for the new list
            if not _busy.locked():
                threading.Thread(target=_refresh, daemon=True, name="aura-vocab").start()
        else:
            _refresh()
    return _cache["items"]


def listo() -> bool:
    """The names have been gathered at least once."""
    return _cache["t"] > 0


def gente() -> list[str]:
    """People and company names as of the last refresh: never reads the disk (a stat() of perfil.json on the
    interface thread, with the disk busy, stopped the pointer 0.8 s)."""
    return list(_cache["gente"])


COMMON = set("""abre abrir abreme abrime pon ponme cierra cierralo busca buscar escribe dime mira quiero puedes
podrias favor por para que como donde esta este esto eso ese esa una uno unos las los del con sin mas muy
ahora aqui alli ventana pestana navegador app aplicacion programa pantalla barra tareas terminal archivo carpeta
hola gracias bien vale dale okay bueno mira oye aura""".split())


<<<<<<< nuestro
=======
MAX_WORDS = 60  # an order names its apps early; a pasted page is not an order


@functools.lru_cache(maxsize=4096)
def _plain_name(name: str) -> str:
    return re.sub(r"[^a-z0-9ñ]+", " ", _plain(name)).strip()


>>>>>>> linux
def candidates(text: str, limit: int = 4, threshold: float = 0.78) -> list[tuple[str, str, str, float]]:
    """[(what was heard, name it sounds like, kind, score)] — only names that are not already literally there."""
    words = re.findall(r"[\wáéíóúñü]+", text.lower())[:MAX_WORDS]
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
<<<<<<< nuestro
    gkeys = [(g, key(g)) for g in grams]  # once per sentence, not once per name (Linux 20/12: 0.74 s per sentence)
=======
    gkeys = [(g, key(g)) for g in grams]  # once per sentence, not once per name (0.74 s on the UI thread)
>>>>>>> linux
    for name, kind in vocabulary():
        if _plain_name(name) in plain_text:
            continue  # said literally: nothing to fix
        kn = key(name)
        if len(kn) < 4:
            continue
        for g, kg in gkeys:
            if abs(len(kg) - len(kn)) > max(2, len(kn) // 3):
                continue
            need = threshold if len(kn) > 5 else max(threshold, 0.9)  # short names need a closer sound
            m = max(len(kg), len(kn))
            s = 1.0 - _lev_within(kg, kn, int((1 - need) * m + 1e-9)) / m  # stops as soon as it cannot reach need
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
