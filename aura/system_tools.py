"""What Artemis can do on any Linux desktop without looking at the screen: the low-level layer.

Everything here uses freedesktop standards, nothing learned from one PC:
installed apps from the .desktop entries (Gio.AppInfo), open windows from the
window manager (Wnck/EWMH), browser tabs from the browsers' session files (and
AT-SPI as a fallback), media players over MPRIS (D-Bus), processes from /proc (ps),
files with `find` under the home folder, and links with the default browser (xdg).

Threads: Wnck/Gdk/Gtk live on the GTK main thread; `on_main(fn)` runs fn there (directly
if already there). AT-SPI runs on ONE dedicated thread with its own main context
(`atspi(fn)`), so walks never block the GTK loop and libatspi is never used from two
threads at once. Every function that is called from desktop.py's tools is safe from any
thread unless its docstring says "main thread".

The tools here return `Msg` (a str with an `ok` flag), so plain-text callers keep working.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote_plus, unquote, urlparse

import manos
import prioridad

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("Wnck", "3.0")
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gdk, GdkX11, Gio, GLib, Gtk, Wnck  # noqa: E402

BROWSERS = ("brave", "chrome", "chromium", "firefox", "vivaldi", "opera", "edge", "librewolf", "epiphany")
MORE_BROWSERS: set[str] = set()  # programs of the other browsers in his menu (browser_map.instalados)
TERMINALS = ("terminal", "konsole", "tilix", "kitty", "alacritty", "terminator", "xterm", "urxvt", "wezterm",
             "foot", "guake", "tilda", "sakura", "lxterminal", "qterminal")
# Common words people use for an app, in Spanish and English -> categories / names.
ALIASES = {
    "navegador": "WebBrowser", "browser": "WebBrowser", "internet": "WebBrowser",
    "terminal": "TerminalEmulator", "consola": "TerminalEmulator",
    "archivos": "FileManager", "carpetas": "FileManager", "explorador": "FileManager", "files": "FileManager",
    "editor de texto": "TextEditor", "bloc de notas": "TextEditor", "notas": "TextEditor",
    "calculadora": "Calculator", "correo": "Email", "email": "Email", "música": "Audio", "musica": "Audio",
    "video": "Video", "vídeo": "Video", "configuración": "Settings", "ajustes": "Settings",
}


class Msg(str):
    """A tool result text that also says whether it worked."""

    ok: bool = True

    def __new__(cls, text: str, ok: bool = True):
        m = super().__new__(cls, text)
        m.ok = ok
        return m


def fail(text: str) -> Msg:
    return Msg(text, False)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


def proc_name(pid: int) -> str:
    try:
        return os.path.basename(os.readlink(f"/proc/{pid}/exe"))
    except OSError:
        try:
            return Path(f"/proc/{pid}/comm").read_text().strip()
        except OSError:
            return ""


def is_browser_proc(pid: int) -> bool:
    n = norm(proc_name(pid))
    return any(b in n for b in BROWSERS) or n in MORE_BROWSERS


# ------------------------------------------------------------------ threads
MAIN = threading.main_thread()


def on_main(fn, *args, timeout: float = 6.0):
    """Run fn on the GTK main thread and return its result (directly if already there)."""
    if threading.current_thread() is MAIN:
        return fn(*args)
    box: dict = {}
    done = threading.Event()

    def run():
        try:
            box["v"] = fn(*args)
        except BaseException as exc:  # noqa: BLE001
            box["e"] = exc
        finally:
            done.set()
        return False

    GLib.idle_add(run, priority=GLib.PRIORITY_DEFAULT)
    if not done.wait(timeout):
        raise TimeoutError("el hilo de la interfaz no respondió")
    if "e" in box:
        raise box["e"]
    return box.get("v")


def wait(seconds: float) -> None:
    """Sleep; on the main thread keep the GTK loop turning (so we can serve the clipboard)."""
    end = time.monotonic() + seconds
    if threading.current_thread() is not MAIN:
        time.sleep(seconds)
        return
    ctx = GLib.MainContext.default()
    while time.monotonic() < end:
        if not ctx.iteration(False):
            time.sleep(0.01)


_ax_ctx: GLib.MainContext | None = None
_ax_thread: threading.Thread | None = None
_ax_lock = threading.Lock()


def _got_slot(lib_re: str, symbol: str) -> tuple[int, str] | None:
    """(address of the GOT slot that `lib_re` (a mapped shared library) uses for `symbol`, its /proc perms) or None.
    Reads the library's ELF relocation tables; x86-64 only."""
    import re
    import struct

    base = path = None
    with open("/proc/self/maps") as f:
        maps = f.read().splitlines()
    for ln in maps:
        m = re.match(r"([0-9a-f]+)-[0-9a-f]+ \S+ ([0-9a-f]+) \S+ \S+\s+(/\S*" + lib_re + r"\S*)", ln)
        if m and int(m.group(2), 16) == 0:
            base, path = int(m.group(1), 16), m.group(3)
            break
    if base is None:
        return None
    d = Path(path).read_bytes()
    if d[:4] != b"\x7fELF" or d[4] != 2 or struct.unpack_from("<H", d, 0x12)[0] != 62:
        return None
    shoff, = struct.unpack_from("<Q", d, 0x28)
    shentsize, shnum = struct.unpack_from("<HH", d, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + i * shentsize) for i in range(shnum)]
    dynsym = next(s for s in secs if s[1] == 11)  # SHT_DYNSYM
    strtab = secs[dynsym[6]]

    def sym(idx: int) -> str:
        n, = struct.unpack_from("<I", d, dynsym[4] + idx * 24)
        return d[strtab[4] + n:d.index(b"\0", strtab[4] + n)].decode()

    for _n, typ, _f, _a, off, size, _l, _i, _al, _e in secs:
        if typ != 4:  # SHT_RELA
            continue
        for o in range(off, off + size, 24):
            r_off, r_info, _add = struct.unpack_from("<QQq", d, o)
            if (r_info & 0xFFFFFFFF) in (6, 7) and sym(r_info >> 32) == symbol:  # GLOB_DAT, JUMP_SLOT
                addr = base + r_off
                for ln in maps:
                    m = re.match(r"([0-9a-f]+)-([0-9a-f]+) (\S+)", ln)
                    if m and int(m.group(1), 16) <= addr < int(m.group(2), 16):
                        return addr, m.group(3)
    return None


def _atspi_pin_context() -> bool:
    """libatspi opens a direct (P2P) connection to every app that offers one and attaches it to
    g_main_context_default() -- hard-coded, `Atspi.set_main_context` does not apply (at-spi2-core 2.52, the reply
    handler of GetApplicationBusAddress). That is the GTK main context: Gtk.main dispatched libatspi's D-Bus
    watches/timeouts on the GUI thread while the AT-SPI thread used the same connections: two threads in one
    non-thread-safe library (heap corruption: segfaults in Gtk.main, `g_source_unref: assertion 'source != NULL'`).
    Point libatspi's own import of g_main_context_default at g_main_context_get_thread_default: on the AT-SPI
    thread (which pushed its context) that is its context; on any other thread it is NULL, which GLib reads as
    the default context again (the old behaviour). Native function, no Python callback. Only libatspi's GOT
    slot changes. AURA_ATSPI_PIN=0 disables it. Call once, after the first Atspi call mapped the library and
    before libatspi connects."""
    import ctypes

    if os.environ.get("AURA_ATSPI_PIN", "1") == "0":
        return False
    try:
        got = _got_slot(r"libatspi\.so\.0", "g_main_context_default")
        if got is None:
            return False
        slot, perms = got
        glib = ctypes.CDLL("libglib-2.0.so.0")
        libc = ctypes.CDLL(None, use_errno=True)
        libc.mprotect.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
        want = ctypes.cast(glib.g_main_context_get_thread_default, ctypes.c_void_p).value
        page = slot & ~0xFFF
        orig = (1 if "r" in perms else 0) | (2 if "w" in perms else 0) | (4 if "x" in perms else 0)
        if libc.mprotect(page, 4096, 3) != 0:
            return False
        try:
            ctypes.c_void_p.from_address(slot).value = want
        finally:
            libc.mprotect(page, 4096, orig)
        return ctypes.c_void_p.from_address(slot).value == want
    except Exception:  # noqa: BLE001  never break the AT-SPI reader because of this hardening
        return False


def _ax_start() -> None:
    global _ax_ctx, _ax_thread
    with _ax_lock:
        if _ax_thread is not None:
            return
        ctx = GLib.MainContext.new()
        ready = threading.Event()
        Atspi.get_version()  # maps libatspi (no connection yet) so its import table can be pinned
        print(f"atspi: contexto fijado={_atspi_pin_context()}", file=sys.stderr, flush=True)

        def loop():
            ctx.push_thread_default()
            Atspi.set_main_context(ctx)  # gtk-thread-ok: this IS the AT-SPI thread; D-Bus is dispatched here
            Atspi.set_timeout(700, 3000)  # gtk-thread-ok: same
            ready.set()
            GLib.MainLoop(ctx).run()

        _ax_ctx = ctx
        _ax_thread = threading.Thread(target=loop, name="aura-atspi", daemon=True)
        _ax_thread.start()
        ready.wait(3)


def atspi(fn, *args, timeout: float = 10.0):
    """Run fn on the AT-SPI thread (every libatspi call must go through here)."""
    _ax_start()
    if threading.current_thread() is _ax_thread:
        return fn(*args)
    box: dict = {}
    done = threading.Event()

    def run(*_a):
        try:
            box["v"] = fn(*args)
        except BaseException as exc:  # noqa: BLE001
            # The traceback's frames hold AT-SPI objects: drop them HERE, never on the caller's thread
            # (libatspi objects must be finalised on this thread only).
            box["e"] = exc.with_traceback(None)
            exc.__context__ = exc.__cause__ = None
        finally:
            done.set()
        return False

    src = GLib.Idle()
    src.set_callback(run)
    src.attach(_ax_ctx)
    if not done.wait(timeout):
        raise TimeoutError("la accesibilidad no respondió a tiempo")
    if "e" in box:
        raise box["e"]
    return box.get("v")


# ------------------------------------------------------------------ input (xdotool, any thread)
def xdo(*args: str, timeout: float = 10) -> bool:
    try:
        if args and args[0] in ("key", "type"):
            manos.ceder()
        with manos.mias():
            return subprocess.run(["xdotool", *args], timeout=timeout, capture_output=True).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def pointer_turn() -> tuple[int, int] | None:
    """Before using his mouse: wait until his hand is still, and where the pointer has to go back to."""
    manos.ceder()
    return pointer()


def pointer_back(before: tuple[int, int] | None) -> None:
    """The pointer where it was, unless he has already moved it himself."""
    if before is not None and time.monotonic() - manos.raton_at > manos.QUIETO_S:
        xdo("mousemove", str(before[0]), str(before[1]))


def pointer() -> tuple[int, int] | None:
    try:
        out = subprocess.run(["xdotool", "getmouselocation", "--shell"], capture_output=True, text=True,
                             timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    v = dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln)
    try:
        return int(v["X"]), int(v["Y"])
    except (KeyError, ValueError):
        return None


# ------------------------------------------------------------------ windows (main thread unless noted)
_CERRADOS: list = []  # every window/app libwnck closed, kept for good (see _screen)
_vigilada = False


def _screen() -> Wnck.Screen:
    """The screen, up to date. A closed window is never freed: tools hold Wnck.Window wrappers in worker threads,
    and the last reference dropped there (or late, on this thread) finalised libwnck objects whose tables were
    already gone: SIGSEGV in g_hash_table_remove, twice on 21/12. A few KB per closed window is the price."""
    global _vigilada
    s = Wnck.Screen.get_default()
    if not _vigilada:
        _vigilada = True
        for sig in ("window-closed", "application-closed", "class-group-closed"):
            s.connect(sig, lambda _s, obj: _CERRADOS.append(obj))
    s.force_update()
    return s


def windows() -> list[Wnck.Window]:
    # dialogs too (a password prompt, a file chooser): the keyboard must reach them
    return [w for w in _screen().get_windows()
            if w.get_window_type() in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG) and not w.is_skip_tasklist()]


def todas() -> list[Wnck.Window]:
    """windows() and also the dialogs and palettes the taskbar does not show (save as, confirm, preferences…)."""
    return [w for w in _screen().get_windows() if w.get_window_type() in (
        Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG, Wnck.WindowType.UTILITY) and w.get_pid() != os.getpid()]


def by_xid(xid: int) -> Wnck.Window | None:
    return next((w for w in _screen().get_windows() if w.get_xid() == xid and w.get_window_type() in (
        Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG, Wnck.WindowType.UTILITY)), None)


def active_xid() -> int:
    w = _screen().get_active_window()
    return w.get_xid() if w is not None else 0


def window_app(w: Wnck.Window) -> str:
    app = w.get_application()
    return (app.get_name() if app else "") or proc_name(w.get_pid())


def is_terminal(w: Wnck.Window) -> bool:
    hay = norm(f"{proc_name(w.get_pid())} {window_app(w)} {w.get_class_group_name() or ''}")
    return any(t in hay for t in TERMINALS)


def sounds_like(query: str, names) -> float:
    """Best phonetic similarity (vocab.py) of the query to any of the names, or to their first 1-3 words."""
    try:
        import vocab  # noqa: PLC0415  (orchestrator's module; imports us)
    except ImportError:
        return 0.0
    best = 0.0
    for name in names:
        words = re.findall(r"\w+", name or "")
        for cand in {name, *(" ".join(words[:k]) for k in (1, 2, 3) if len(words) >= k)}:
            if cand and len(cand) >= 3:
                best = max(best, vocab.similarity(query, cand))
    return best


FUZZY_MIN = 0.8  # a sound-alike match is accepted from here; destructive actions need EXACT_MIN
EXACT_MIN = 0.9


STOP = {"la", "el", "de", "del", "en", "y", "a", "mi", "una", "un", "con", "que", "ventana", "the", "of"}


def _tok_hit(t: str, words: list[str]) -> bool:
    """A query word matches a whole word, or the start of one (3+ letters)."""
    return any(w == t or (len(t) >= 3 and w.startswith(t)) for w in words)


def _score(w: Wnck.Window, q: str) -> tuple[int, float]:
    """(score, coverage): coverage = share of the query words found (1.0 = all of them)."""
    title = norm(w.get_name())
    hay = norm(f"{window_app(w)} {proc_name(w.get_pid())} {w.get_class_group_name() or ''} {w.get_name()}")
    words, twords = hay.split(), title.split()
    toks = [t for t in q.split() if t not in STOP] or q.split()
    hits = [t for t in toks if _tok_hit(t, words)]
    s = len(hits) + sum(1 for t in toks if _tok_hit(t, twords))
    whole = f" {q} " in f" {hay} "
    if whole:
        s += 5
    if q == title:
        s += 4
    cover = 1.0 if whole else len(hits) / max(1, len(toks))
    return s, cover


def find_windows_ex(query: str) -> tuple[list[Wnck.Window], float]:
    """Every window tied for the best match (more than one = ambiguous), and how sure the match is:
    1.0 = every word of the query is in the window's name/app; less = only some words, or only a
    phonetic sound-alike (speech-to-text mangles names). Destructive actions need >= EXACT_MIN."""
    q = norm(query)
    m = re.fullmatch(r"\s*(?:xid\s*)?(0x[0-9a-fA-F]+)\s*", query or "")
    if m:
        w = by_xid(int(m.group(1), 16))
        return ([w] if w else []), 1.0
    if not q:
        return [], 0.0
    wins = windows()
    scored = [(*_score(w, q), w) for w in wins]
    best = max((s for s, _c, _w in scored), default=0)
    # a dialog named by its own title («Guardar como») beats the app window that only shares some words
    dlg = [w for w in todas() if w not in wins and norm(w.get_name()) and (
        q == norm(w.get_name()) or (best <= 0 and f" {q} " in f" {norm(w.get_name())} "))]
    if dlg:
        return dlg, 1.0
    if best > 0:
        top = [(c, w) for s, c, w in scored if s == best]
        return [w for _c, w in top], min(c for c, _w in top)
    sims = [(sounds_like(query, [window_app(w), w.get_name() or ""]), w) for w in wins]
    top = max((x for x, _ in sims), default=0.0)
    if top < FUZZY_MIN:
        return [], 0.0
    return [w for x, w in sims if x >= top - 0.02], top


def find_windows(query: str) -> list[Wnck.Window]:
    return find_windows_ex(query)[0]


def find_window(query: str) -> Wnck.Window | None:
    ws = find_windows(query)
    return ws[0] if ws else None


_inv: Gtk.Invisible | None = None


def xtime() -> int:
    """The X server's current time (main thread): what the window manager wants on activations."""
    global _inv
    try:
        if _inv is None:
            _inv = Gtk.Invisible()
            _inv.realize()
            gw = _inv.get_window()
            gw.set_events(gw.get_events() | Gdk.EventMask.PROPERTY_CHANGE_MASK)
        return GdkX11.x11_get_server_time(_inv.get_window())
    except Exception:  # noqa: BLE001
        return Gtk.get_current_event_time() or 0


def activate(w: Wnck.Window) -> None:
    """Ask the window manager to bring w to the front (main thread; not verified)."""
    t = xtime()
    ws = w.get_workspace()
    if ws is not None and ws != _screen().get_active_workspace():
        ws.activate(t)
    if w.is_minimized():
        w.unminimize(t)
    w.activate(t)


def activate_verified(xid: int, timeout: float = 1.2) -> bool:
    """Bring the window to the front and check that it really is the active one (any thread). If he is typing in
    another one, his sentence is not cut: it waits for a pause."""
    if manos.tecla_at and on_main(active_xid) != xid:
        manos.ceder()

    def go():
        w = by_xid(xid)
        if w is None:
            return None
        if active_xid() == xid:
            return True
        activate(w)
        return False

    r = on_main(go)
    if r is not False:
        return bool(r)
    t0, again = time.monotonic(), False
    while time.monotonic() - t0 < timeout:
        time.sleep(0.05)
        if on_main(active_xid) == xid:
            return True
        if not again and time.monotonic() - t0 > timeout / 2:
            again = True
            on_main(lambda: (lambda w: w and activate(w))(by_xid(xid)))
    return False


def send_keys(xid: int, *keys: str, delay: int = 40) -> bool:
    """Key combos to exactly this window: only if it is (made) the active one."""
    if not activate_verified(xid):
        return False
    return xdo("key", "--clearmodifiers", "--delay", str(delay), "--", *keys)


def ventanas_abiertas(_a: dict) -> str:
    def main():
        active = active_xid()
        rows = []
        for w in windows():
            mark = " (delante)" if w.get_xid() == active else ""
            mini = " (minimizada)" if w.is_minimized() else ""
            rows.append(f"- {window_app(w)}: «{w.get_name()}» xid {w.get_xid():#x}{mark}{mini}")
        return "Ventanas abiertas:\n" + "\n".join(rows) if rows else "No hay ventanas abiertas."
    return on_main(main)


def cambiar_a_ventana(a: dict) -> str:
    def main():
        ws = find_windows(a.get("nombre", ""))
        if len(ws) != 1:
            return None
        return ws[0].get_xid(), ws[0].get_name()
    hit = on_main(main)
    if hit is None:
        return fail(f"No hay una sola ventana que coincida con «{a.get('nombre', '')}». " + ventanas_abiertas({}))
    ok = activate_verified(hit[0])
    return Msg(f"Puse delante «{hit[1]}»." if ok else f"No pude poner delante «{hit[1]}».", ok)


def cerrar_ventana(a: dict) -> str:
    def main():
        ws = find_windows(a.get("nombre", ""))
        if len(ws) != 1:
            return None
        name = ws[0].get_name()
        ws[0].close(xtime())
        return name
    name = on_main(main)
    if name is None:
        return fail(f"No hay una sola ventana «{a.get('nombre', '')}»; no cerré nada.")
    return Msg(f"Pedí cerrar «{name}» (la app puede preguntar si guardar).")


# ------------------------------------------------------------------ apps
def installed_apps() -> list[Gio.AppInfo]:
    return [a for a in Gio.AppInfo.get_all() if a.should_show()]


def find_app(query: str) -> Gio.AppInfo | None:
    return find_app_ex(query)[0]


def find_app_ex(query: str) -> tuple[Gio.AppInfo | None, bool]:
    """(app, heard_wrong): heard_wrong = it was found by sound (vocab.py), not by its written name."""
    q = norm(query)
    if not q:
        return None, False
    app, score, by_category = _find_app_scored(q)
    if score < 15 and not by_category:  # nothing matched the name itself: maybe the transcript mangled it
        try:
            import vocab  # noqa: PLC0415

            alt = vocab.best_app(query)
        except Exception:  # noqa: BLE001
            alt = None
        if alt is not None and (app is None or alt.get_id() != app.get_id()):
            return alt, True
    return (app if score >= 2 else None), False


def by_alias(query: str) -> bool:
    """He asked for a kind of app («el navegador»), not for one by name."""
    return any(norm(k) == norm(query) for k in ALIASES)


def _find_app_scored(q: str):
    category = next((c for k, c in ALIASES.items() if norm(k) == q), None)
    if category:
        default = None
        if category == "WebBrowser":
            default = Gio.AppInfo.get_default_for_uri_scheme("https")
        if default is not None:
            return default, 100, True
    best, score = None, 0
    for app in Gio.AppInfo.get_all():  # hidden entries too (Mint hides its Terminal from some menus)
        name = norm(app.get_name() or "")
        names = [app.get_name() or "", app.get_display_name() or "", app.get_executable() or "", app.get_id() or ""]
        extra = ""
        if isinstance(app, Gio.DesktopAppInfo):
            names.append(app.get_generic_name() or "")
            extra = " ".join([*(app.get_keywords() or []), app.get_categories() or ""])
        hay = norm(" ".join(names))
        s = 0
        if q == name:
            s += 30
        elif name.startswith(q):
            s += 20
        elif q in name:
            s += 15
        elif q in hay:
            s += 3  # only in the id or command (web apps installed from a browser match here)
        s += sum(2 for t in q.split() if t in name)
        if category and category.lower() in extra.lower():
            s += 8
        s += sum(1 for t in q.split() if t in norm(extra))
        if s and app.should_show():
            s += 2
        if re.search(r"-[a-p]{32}-", app.get_id() or ""):
            s -= 4  # a website installed as an app, not the browser itself
        if s > score:
            best, score = app, s
    return best, score, bool(category)


def _argv(pid: int) -> list[str]:
    try:
        argv = [x.decode(errors="ignore") for x in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if x]
    except OSError:
        return []
    if len(argv) == 1 and " " in argv[0] and not os.path.exists(argv[0]):
        # Electron rewrites its cmdline as ONE space-joined string («/opt/Grok Bot/grok-bot -- --flag»): the
        # binary is the longest prefix that is a real file (its path may have spaces), the rest are the args
        parts = argv[0].split(" ")
        for i in range(len(parts), 0, -1):
            exe = " ".join(parts[:i])
            if os.path.isfile(exe):
                return [exe, *[p for p in parts[i:] if p]]
    return argv


def app_identity(app: Gio.AppInfo) -> dict:
    """How to recognise this app's windows: WM_CLASS, executables, PWA app id. Never by title."""
    wmclass = ""
    if isinstance(app, Gio.DesktopAppInfo):
        wmclass = app.get_startup_wm_class() or ""
    cmd = app.get_commandline() or app.get_executable() or ""
    toks = [t.strip("'\"") for t in re.split(r"\s+", cmd) if t and not t.startswith("%")]
    toks = [t for t in toks if t != "env" and not re.match(r"^\w+=", t)]
    exes = set()
    first = toks[0] if toks else ""
    base = os.path.basename(first)
    if re.match(r"^(python[\d.]*|bash|sh|dash|java|node|perl|ruby|gjs|mono|wine)$", base):
        # an interpreter runs every script: recognise the app by its script, never by "python"
        script = next((t for t in toks[1:] if not t.startswith("-")), "")
        if script:
            exes.add(norm(os.path.splitext(re.split(r"[\\/]", script)[-1])[0]))
    elif base in ("flatpak", "snap"):
        app_ref = next((t for t in reversed(toks) if "." in t and not t.startswith("-")), "")
        if app_ref:
            exes.add(norm(app_ref))
    elif first:
        exes.add(norm(base))
        real = shutil.which(first) or first
        try:
            exes.add(norm(os.path.basename(os.path.realpath(real))))
        except OSError:
            pass
    m = re.search(r"--app-id=([\w-]+)", cmd)
    cats = (app.get_categories() or "") if isinstance(app, Gio.DesktopAppInfo) else ""
    return {"wmclass": norm(wmclass), "exes": {e for e in exes if e}, "app_id": m.group(1) if m else "",
            "browser": "WebBrowser" in cats, "name": app.get_name() or ""}


def window_is_app(w: Wnck.Window, ident: dict) -> bool:
    """Main thread. True only if the window belongs to that installed app (class or process), never because
    its title mentions the app's name (a browser tab about "Grok" is not the Grok Bot app)."""
    cls_raw = f"{w.get_class_group_name() or ''} {w.get_class_instance_name() or ''}"
    cls, inst = norm(w.get_class_group_name() or ""), norm(w.get_class_instance_name() or "")
    if ident["app_id"]:  # a web app installed from a browser: its windows carry the app id in WM_CLASS
        return ident["app_id"].lower() in cls_raw.lower()
    if inst.startswith("crx ") or re.search(r"[a-p]{32}", cls_raw):
        return False  # some browser's web app window, not this app
    if ident["wmclass"] and ident["wmclass"] in (cls, inst):
        return True
    pid = w.get_pid()
    pe = norm(proc_name(pid))
    argv = _argv(pid)
    names = {pe, inst, cls, *(norm(os.path.splitext(os.path.basename(x))[0]) for x in argv[:2])}
    if re.match(r"^(python[\d ]*|bash|sh|java|node|perl|ruby|gjs)$", pe):
        names.discard(pe)  # "python" is not an app
    return any(e in names for e in ident["exes"])


def app_running(app: Gio.AppInfo) -> Wnck.Window | None:
    """Main thread: an open window of this app (matched by WM_CLASS/process only)."""
    ident = app_identity(app)
    act = active_xid()
    mine = [w for w in windows() if window_is_app(w, ident)]
    mine.sort(key=lambda w: w.get_xid() != act)
    return mine[0] if mine else None


def Gdk_launch_context():
    ctx = Gdk.Display.get_default().get_app_launch_context()
    ctx.connect("launched", lambda _c, _i, data: prioridad.suelta(data.unpack().get("pid", 0)))
    return ctx


# Chromium (and every Electron app) registers an empty frame until this flag is on the
# command line. ScreenReaderEnabled is not a substitute: it starts the Orca screen reader.
RENDERER_A11Y = "--force-renderer-accessibility"
_SECRET_FILE = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\.[^/]+)?|\.netrc|\.pgpass|id_rsa|id_ed25519|credentials\.json|auth\.json|"
    r"[^/]+\.(?:pem|key|p12|pfx))$")
_SKIP_WALK = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".cache"}


def command_argv(commandline: str) -> list[str]:
    """A desktop Exec line as argv. Field codes (%f, %F, %u…) and a leading `env VAR=` are dropped."""
    if not commandline or not commandline.strip():
        return []
    try:
        toks = shlex.split(commandline)
    except ValueError:
        toks = commandline.split()
    out = []
    for t in toks:
        if not out and (t == "env" or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t)):
            continue
        if re.fullmatch(r"%[fFuUdDnNickvm]", t):
            continue
        out.append(t)
    return out


def chromium_dir(exe: str) -> str | None:
    """Directory of a Chromium/Electron binary, recognised by chrome-sandbox beside it (not by app name).
    A shell wrapper counts when it points at that directory. None for anything else."""
    if not exe:
        return None
    real = shutil.which(exe) or exe
    try:
        real = os.path.realpath(real)
    except OSError:
        return None
    if not os.path.isfile(real):
        return None
    dirs = [os.path.dirname(real)]
    try:
        with open(real, "rb") as fh:
            head = fh.read(4000)
        if head.startswith(b"#!"):
            for m in re.findall(rb"(/[^\s\"']+)", head):
                dirs.append(os.path.dirname(m.decode(errors="ignore")))
    except OSError:
        pass
    for d in dirs:
        if os.path.isfile(os.path.join(d, "chrome-sandbox")) or os.path.isfile(
                os.path.join(d, "chrome_crashpad_handler")):
            return d
    return None


def a11y_launch_argv(commandline: str) -> list[str] | None:
    """Argv that adds the renderer-accessibility flag, or None to launch the app as the menu does.
    None when it is not Chromium/Electron or the flag is already there."""
    argv = command_argv(commandline)
    if not argv or has_a11y_flag(argv):
        return None
    exe = argv[0]
    # snap/flatpak launchers are not the real binary; adding the flag here would skip their sandbox.
    if os.path.basename(exe) in ("snap", "flatpak") or "/snap/" in exe or "/flatpak/" in exe:
        return None
    if chromium_dir(exe) is None:
        return None
    # right after the binary: after a «--» (Exec=grok-bot -- %U) Chromium takes it as a file and ignores it
    # (Grok Bot opened with an empty tree, she only had screenshots and typed into its chat)
    return [exe, RENDERER_A11Y, *argv[1:]]


def launch_app(app: Gio.AppInfo, pids: list | None = None) -> None:
    """GTK thread. Launch the way the menu does. A Chromium/Electron app also gets the renderer
    accessibility flag, so leer can read the window; without it the accessibility tree is an empty frame.
    pids receives the process launched."""
    ctx = Gdk_launch_context()
    ctx.setenv("QT_LINUX_ACCESSIBILITY_ALWAYS_ON", "1")  # Qt publishes its controls from the start
    if pids is not None:
        ctx.connect("launched", lambda _c, _i, data: pids.append(data.unpack().get("pid", 0)))
    cmd = app.get_commandline() if isinstance(app, Gio.DesktopAppInfo) else ""
    argv = a11y_launch_argv(cmd or "")
    if argv:
        line = "env ACCESSIBILITY_ENABLED=1 " + " ".join(shlex.quote(a) for a in argv)
        try:
            Gio.AppInfo.create_from_commandline(
                line, app.get_name() or None, Gio.AppInfoCreateFlags.NONE).launch([], ctx)
            return
        except GLib.Error:
            pass
    app.launch([], ctx)


def has_a11y_flag(argv: list[str]) -> bool:
    """The renderer flag really applies: before any «--» (after it Chromium takes it as a file to open)."""
    if not argv:
        return False
    head = argv[: argv.index("--")] if "--" in argv else argv
    return RENDERER_A11Y in head


def chromium_needs_a11y_flag(argv: list[str]) -> bool:
    """True when this command is Chromium/Electron and was not started with the renderer flag."""
    if not argv or has_a11y_flag(argv):
        return False
    return chromium_dir(argv[0]) is not None


def chromium_argv(pid: int) -> list[str] | None:
    """Command line of this process or its parent when it is Chromium/Electron. None otherwise.
    A child that inherited no flag still counts as on when the parent was started with it."""
    if pid <= 0:
        return None
    pids = [pid]
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        rest = stat[stat.rfind(")") + 2:].split()
        if len(rest) > 1:
            pids.append(int(rest[1]))
    except (OSError, ValueError):
        pass
    found = None
    for p in pids:
        argv = _argv(p)
        if not argv or chromium_dir(argv[0]) is None:
            continue
        if has_a11y_flag(argv):
            return argv
        found = argv
    return found


def renderer_a11y_off(pid: int) -> bool:
    """Chromium/Electron started without the renderer-accessibility flag (its text tree stays empty)."""
    argv = chromium_argv(pid)
    return bool(argv) and not has_a11y_flag(argv)


def _descendant_pids(pid: int, cap: int = 40) -> list[int]:
    children: dict[int, list[int]] = {}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return [pid] if pid > 0 else []
    for name in entries:
        if not name.isdigit():
            continue
        try:
            stat = Path(f"/proc/{name}/stat").read_text()
        except OSError:
            continue
        r = stat.rfind(")")
        if r < 0:
            continue
        rest = stat[r + 2:].split()
        if len(rest) < 2:
            continue
        try:
            children.setdefault(int(rest[1]), []).append(int(name))
        except ValueError:
            continue
    out, stack = [], [pid]
    while stack and len(out) < cap:
        cur = stack.pop()
        if cur in out:
            continue
        out.append(cur)
        stack.extend(children.get(cur, ()))
    return out


def open_state_dbs(pid: int) -> list[str]:
    """Editor state databases this process tree has open (VS Code and the same layout). Paths only."""
    if pid <= 0:
        return []
    found: list[str] = []
    for p in _descendant_pids(pid):
        fd_dir = f"/proc/{p}/fd"
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds[:300]:
            try:
                target = os.readlink(f"{fd_dir}/{fd}")
            except OSError:
                continue
            if target.endswith("state.vscdb") and "workspaceStorage" in target and target not in found:
                found.append(target)
    return found


def _file_uri(uri: str) -> str:
    if not uri.startswith("file:"):
        return ""
    return unquote(urlparse(uri).path)


def _workspace_folders(workspace_json: str) -> list[str]:
    """Folders declared next to an editor state DB. Only paths, never the settings inside."""
    try:
        data = json.loads(Path(workspace_json).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    out: list[str] = []
    folder = _file_uri(str(data.get("folder") or ""))
    if folder and os.path.isdir(folder):
        out.append(folder)
    ws = _file_uri(str(data.get("workspace") or ""))
    if not ws or not os.path.isfile(ws):
        return out
    try:
        body = json.loads(Path(ws).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    folders = body.get("folders") if isinstance(body, dict) else None
    base = os.path.dirname(ws)
    if not isinstance(folders, list):
        return out
    for item in folders[:12]:
        path = item.get("path") if isinstance(item, dict) else ""
        if not path or not isinstance(path, str):
            continue
        if not os.path.isabs(path):
            path = os.path.normpath(os.path.join(base, path))
        if os.path.isdir(path) and path not in out:
            out.append(path)
    return out


def workspaces_from_open(state_dbs: list[str]) -> list[str]:
    found: list[str] = []
    for db in state_dbs:
        for folder in _workspace_folders(os.path.join(os.path.dirname(db), "workspace.json")):
            if folder not in found:
                found.append(folder)
    return found


def _title_parts(title: str) -> list[str]:
    t = re.sub(r"^[\s●*]+", "", title or "")
    return [p.strip() for p in re.split(r"\s+[-—–]\s+", t) if p.strip()]


def _basename_matches(base: str, parts: list[str]) -> bool:
    """True when the folder name is one title segment or several joined by ' - ' (the editor's separator)."""
    if not base:
        return False
    want = base.casefold()
    for i in range(len(parts)):
        acc = ""
        for j in range(i, len(parts)):
            acc = parts[j] if not acc else acc + " - " + parts[j]
            if acc.casefold() == want:
                return True
            if len(acc) > len(base) + 8:
                break
    return False


def _is_secret(path: str) -> bool:
    return bool(_SECRET_FILE.search(path.replace("\\", "/")))


def _find_named(root: str, name: str, depth: int = 6) -> str:
    """The one file called `name` under root, or '' when there is none or several at the same depth."""
    matches: list[str] = []
    root = os.path.abspath(root)
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        seen += 1
        if seen > 4000:
            break
        rel = os.path.relpath(dirpath, root)
        level = 0 if rel == "." else rel.count(os.sep) + 1
        if level >= depth:
            dirnames[:] = []
        else:
            dirnames[:] = [d for d in dirnames if d not in _SKIP_WALK and not d.startswith(".")]
        if name in filenames:
            matches.append(os.path.join(dirpath, name))
            if len(matches) > 4:
                break
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        matches.sort(key=lambda p: (p.count(os.sep), len(p)))
        if matches[0].count(os.sep) < matches[1].count(os.sep):
            return matches[0]
    return ""


def _read_capped(path: str, limit: int = 6000) -> str | None:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(limit * 4 + 1)
    except OSError:
        return None
    if b"\x00" in raw[:1024]:
        return None
    text = raw.decode("utf-8", "replace")
    if len(text) > limit:
        return text[:limit] + "\n(sigue…)"
    return text


def _list_dir_short(folder: str, cap: int = 40) -> str | None:
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    shown = []
    for n in names:
        if n.startswith(".") or _is_secret(n):
            continue
        shown.append(n + ("/" if os.path.isdir(os.path.join(folder, n)) else ""))
        if len(shown) >= cap:
            break
    more = "\n…" if len([n for n in names if not n.startswith(".")]) > cap else ""
    return ("\n".join(shown) or "(vacío)") + more


def _pick_folder(parts: list[str], folders: list[str]) -> str:
    hits = [f for f in folders if _basename_matches(os.path.basename(f.rstrip("/")), parts)]
    if not hits:
        return ""
    hits.sort(key=lambda f: len(os.path.basename(f.rstrip("/"))), reverse=True)
    if len(hits) >= 2 and len(os.path.basename(hits[0].rstrip("/"))) == len(
            os.path.basename(hits[1].rstrip("/"))):
        return ""
    return hits[0]


def _file_in_title(title: str) -> str:
    best = ""
    for m in re.finditer(r"(/[\w./+\-~]{3,})", title or ""):
        p = os.path.expanduser(m.group(1).rstrip("."))
        if os.path.isfile(p) and not os.path.isdir(p) and len(p) > len(best):
            best = p
    return best


def editor_window_text(title: str, folders: list[str]) -> str:
    """Text of an editor window that published no accessibility tree: the file named in the title,
    inside the project this process has open, or that project's top level. '' when it cannot tell."""
    direct = _file_in_title(title)
    if direct:
        if _is_secret(direct):
            return f"«{os.path.basename(direct)}» está en la ventana, pero no lo leo: parece una clave o un secreto."
        body = _read_capped(direct)
        if body is not None:
            return f"(archivo que muestra la ventana)\n{direct}\n{body}"
    parts = _title_parts(title)
    folder = _pick_folder(parts, folders)
    if not folder:
        return ""
    base = os.path.basename(folder.rstrip("/"))
    file_part = ""
    for p in parts:
        name = os.path.basename(p)
        if _is_secret(name):
            return (f"«{name}» está abierto en «{base}», pero no lo leo: "
                    "parece una clave o un secreto.")
        if "." not in name or name.startswith("."):
            continue
        if _basename_matches(p, [base]):
            continue
        file_part = name
        break
    if file_part:
        hit = _find_named(folder, file_part)
        if hit:
            if _is_secret(hit):
                return (f"«{os.path.basename(hit)}» está abierto en «{base}», pero no lo leo: "
                        "parece una clave o un secreto.")
            body = _read_capped(hit)
            if body is not None:
                return f"(archivo que muestra la ventana, proyecto «{base}»)\n{hit}\n{body}"
    listing = _list_dir_short(folder)
    if listing is None:
        return ""
    return f"(la ventana no publica su texto; proyecto abierto «{base}»)\n{folder}\n{listing}"


def abrir_app(a: dict) -> str:
    """Open (or bring to front) an installed DESKTOP app; verified by the window's class/process."""
    query = a.get("nombre", "")
    app, misheard = find_app_ex(query)
    heard = f" (entendí «{query}»)" if misheard else ""
    whole = app is not None and not misheard and all(t in norm(app.get_name() or "") for t in norm(query).split()
                                                     if t not in STOP)
    img = None if whole or by_alias(query) else _appimage(query)
    if img:
        if not img[1]:
            return fail(f"Encontré {img[0]}, pero no tiene permiso de ejecución: hay que dárselo (chmod +x) para abrirla.")
        return _abrir_appimage(img[0])
    if app is None:
        sample = ", ".join(sorted({x.get_name() for x in installed_apps()})[:60])
        return fail(f"No encontré una app instalada que sea «{query}». Algunas instaladas: {sample}.")
    ident = app_identity(app)
    kind = "el navegador" if ident["browser"] else "la app de escritorio"
    name = f"{kind} {app.get_name()}{heard}"

    def find():
        w = app_running(app)
        return (w.get_xid(), w.get_name()) if w else None

    def front_is_app():
        w = _screen().get_active_window()
        return w is not None and window_is_app(w, ident)

    if not _yes(a.get("nueva")):
        running = on_main(find)
        if running is not None:
            ok = activate_verified(running[0]) and on_main(front_is_app)
            return Msg(f"{name} ya estaba abierta: " + (f"la puse delante (ventana «{running[1]}», xid "
                       f"{running[0]:#x})." if ok else f"no pude ponerla delante (ventana «{running[1]}»)."), ok)
    oculta = _en_marcha(ident)  # already running with no window: in the tray, or a service of its own
    before = set(on_main(lambda: [w.get_xid() for w in todas()]))
    pids: list = []
    try:
        on_main(lambda: launch_app(app, pids))
    except GLib.Error as exc:
        return fail(f"No pude abrir {name}: {exc.message}")
    return _esperar_ventana(name, before, pids, lambda w: window_is_app(w, ident), oculta)


def _en_marcha(ident: dict) -> bool:
    """Is a process of this app running (window or not)?"""
    if not ident["exes"] or ident["app_id"]:
        return False
    for p in Path("/proc").glob("[0-9]*"):
        try:
            if p.stat().st_uid == os.getuid() and norm(os.path.basename(os.readlink(p / "exe"))) in ident["exes"]:
                return True
        except OSError:
            continue
    return False


ABRIR_S = 9.0  # most apps show up in 1-3 s; while its process lives, a slow one is waited for this long


def _esperar_ventana(name: str, before: set, pids: list, es_suya, oculta: bool = False) -> str:
    """The truth about a launch: its window, a window that appeared with it, still starting, or gone."""
    t0, other = time.monotonic(), None
    while (gone := time.monotonic() - t0) < ABRIR_S:
        time.sleep(0.15)
        kin = {p for q in pids for p in (q, *_descendant_pids(q))}

        def look(kin=kin):
            fresh = [w for w in todas() if w.get_xid() not in before]
            act = active_xid()
            rows = [(w.get_xid(), w.get_name(), es_suya(w) or w.get_pid() in kin, w.get_xid() == act) for w in fresh]
            return sorted(rows, key=lambda r: not r[2])
        new = on_main(look)
        if new and new[0][2]:
            return Msg(f"Abrí {name}: su ventana es «{new[0][1]}» (xid {new[0][0]:#x}).")
        # Wine, Java, wrappers: the window carries another class; one that came to the front right after is it
        other = next((r for r in new if r[3]), None)
        if other and gone > 1.5:
            return Msg(f"Lancé {name} y apareció la ventana «{other[1]}» (xid {other[0]:#x}); comprueba que es la suya.")
        if gone > 6 and not any(os.path.exists(f"/proc/{p}") for p in pids):
            break
    if any(os.path.exists(f"/proc/{p}") for p in pids):
        return fail(f"{name} sigue arrancando: su proceso está vivo, pero en {ABRIR_S:.0f} s aún no hay ventana. No la lances "
                    "otra vez: usa esperar (que=ventana).")
    if oculta:
        return fail(f"{name} ya estaba en marcha sin ventana (quizá en la bandeja del sistema) y al pedirla no mostró "
                    "ninguna. Se abre desde su icono de la bandeja.")
    return fail(f"Lancé {name}, pero en {gone:.0f} s no apareció ninguna ventana suya (puede que tarde más o que haya "
                "fallado). No digas que está abierta sin comprobarlo.")


def _appimage(query: str) -> tuple[str, bool] | None:
    """(path, may run) of a downloaded AppImage that is called like that and has no menu entry."""
    toks = [t for t in norm(query).split() if t not in STOP]
    home = Path.home()
    dirs = [home / d for d in ("Applications", "AppImages", "Aplicaciones", "Apps", ".local/bin", "bin")] + [
        Path(d) for k in (GLib.UserDirectory.DIRECTORY_DOWNLOAD, GLib.UserDirectory.DIRECTORY_DESKTOP)
        if (d := GLib.get_user_special_dir(k))] + [Path("/opt")]
    hits = []
    for d in dirs:
        try:
            for f in d.iterdir():
                words = norm(re.sub(r"([a-z])([A-Z])", r"\1 \2", f.stem) + " " + f.stem)
                if f.suffix.lower() == ".appimage" and toks and all(t in words for t in toks):
                    hits.append(f)
        except OSError:
            continue
    if not hits:
        return None
    best = max(hits, key=lambda f: f.stat().st_mtime)
    return str(best), os.access(best, os.X_OK)


def _abrir_appimage(path: str) -> str:
    name, stem = f"la AppImage {os.path.basename(path)}", norm(Path(path).stem)
    before = set(on_main(lambda: [w.get_xid() for w in todas()]))
    try:
        p = subprocess.Popen([path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    except OSError as exc:
        return fail(f"No pude abrir {name}: {exc.strerror}")
    prioridad.suelta(p.pid)
    threading.Thread(target=p.wait, daemon=True).start()
    return _esperar_ventana(name, before, [p.pid], lambda w: norm(w.get_class_group_name() or "-") in stem)


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "si", "sí", "yes")


def apps_instaladas(a: dict) -> str:
    q = norm(a.get("filtro", ""))
    names = sorted({x.get_name() for x in installed_apps() if not q or q in norm(x.get_name() + " " + (
        x.get_description() or ""))})
    return Msg(f"{len(names)} apps: " + ", ".join(names[:150])) if names else fail("Ninguna app con ese filtro.")


# ------------------------------------------------------------------ web
def is_url(s: str) -> bool:
    return bool(re.match(r"^(https?://|www\.)", s.strip(), re.I) or re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", s.strip()))


_pending_web: dict = {}  # what abrir_web just opened: {"t": monotonic, "keys": [title words]}

# Spoken site names -> their address (so "abre mi whatsapp" goes to the site, not to a Google search).
SITES = {
    "whatsapp": "web.whatsapp.com", "youtube": "youtube.com", "netflix": "netflix.com", "gmail": "mail.google.com",
    "google": "google.com", "facebook": "facebook.com", "instagram": "instagram.com", "twitter": "x.com",
    "x": "x.com", "linkedin": "linkedin.com", "spotify": "open.spotify.com", "twitch": "twitch.tv",
    "chatgpt": "chatgpt.com", "claude": "claude.ai", "github": "github.com", "amazon": "amazon.com",
    "prime video": "primevideo.com", "disney": "disneyplus.com", "telegram": "web.telegram.org",
    "outlook": "outlook.live.com", "calendar": "calendar.google.com", "drive": "drive.google.com",
    "maps": "maps.google.com", "wikipedia": "wikipedia.org", "deepseek": "chat.deepseek.com",
}
FILLER = {"mi", "mis", "el", "la", "los", "las", "un", "una", "de", "del", "web", "pagina", "sitio", "app",
          "abre", "abrir", "en", "por", "favor", "tu", "su"}


def site_of(text: str) -> str | None:
    """'mi whatsapp web' -> 'web.whatsapp.com'; a URL -> its host; else None (it is a search)."""
    t = text.strip()
    if is_url(t):
        return _host(t if t.lower().startswith("http") else "https://" + t)
    words = [w for w in norm(t).split() if w not in FILLER]
    key = " ".join(words)
    return SITES.get(key) or (SITES.get(words[0]) if len(words) == 1 else None)


def _domain(host: str) -> str:
    """Registrable domain, roughly: web.whatsapp.com -> whatsapp.com, bbc.co.uk -> bbc.co.uk."""
    parts = host.lower().removeprefix("www.").split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "gob", "gov", "ac"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _site_tabs(target: str) -> list[tuple]:
    """Open tabs that already show the site the user named: [(browser, window, tabs, active, i)]."""
    host = site_of(target)
    words = [w for w in norm(target).split() if w not in FILLER]
    hits = []
    for browser, w, tabs, active in _session_windows():
        for i, t in enumerate(tabs):
            th = _host(t["url"])
            same_site = bool(host) and (th == host or _domain(th) == _domain(host))
            by_title = (not is_url(target) and 0 < len(words) <= 2
                        and all(x in norm(t["title"]).split() for x in words))
            if same_site or by_title:
                hits.append((browser, w, tabs, active, i))
    return hits


def abrir_web(a: dict) -> str:
    target = (a.get("url_o_busqueda") or "").strip()
    if not target:
        return fail("Falta qué abrir.")
    site = site_of(target)
    if is_url(target):
        url = target if target.lower().startswith("http") else "https://" + target
    elif site:
        url = "https://" + site
    else:
        url = "https://www.google.com/search?q=" + quote_plus(target)
    # The site is already open in a tab: go there, never open it twice. A URL with a path is a specific page.
    home = not is_url(target) or re.fullmatch(r"(?:https?://)?[^/]+/?", target) is not None
    if home and site and str(a.get("nueva", "")).lower() not in ("si", "sí", "true", "1"):
        try:
            hits = _site_tabs(target)
        except Exception:  # noqa: BLE001  (session unreadable: just open it)
            hits = []
        if hits:
            hits.sort(key=lambda h: (h[1] is None, h[4] != h[3]))  # with a known window, its active tab first
            browser, w, tabs, active, i = hits[0]
            name = tabs[i]["title"][:60]
            if w is None:
                return fail(f"Ya tienes «{name}» abierto (pestaña {i + 1} de {browser}), pero no sé en qué ventana "
                            "está; no abrí otra. Usa cambiar_pestana.")
            if _goto_tab(w, tabs, active, i):
                return Msg(f"Ya tenías «{name}» abierto: me puse en esa pestaña ({i + 1} de {len(tabs)}). "
                           "Para abrir otra, nueva=si.")
            return fail(f"Ya tienes «{name}» abierto en la pestaña {i + 1}, pero no pude ponerme en ella; no abrí "
                        "otra.")
    host = _host(url)
    keys = [norm(_domain(host).split(".")[0])]
    if not is_url(target) and not site:
        keys = [t for t in norm(target).split() if len(t) > 2][:2] or keys
    _pending_web.update(t=time.monotonic(), keys=keys)

    def launch():
        browser = find_app(a["navegador"]) if a.get("navegador") else None
        if browser is None:
            browser = Gio.AppInfo.get_default_for_uri_scheme("https")
        if browser is not None:
            browser.launch_uris([url], Gdk_launch_context())
            return browser.get_name()
        Gio.AppInfo.launch_default_for_uri(url, Gdk_launch_context())
        return "el navegador"

    try:
        name = on_main(launch)
    except GLib.Error as exc:
        return fail(f"No pude abrir {url}: {exc.message}")
    return Msg(f"Abrí {url} en {name} (pestaña nueva).")


# ------------------------------------------------------------------ browser tabs
SUFFIXES = (" - Brave", " - Google Chrome", " - Chromium", " - Microsoft Edge", " - Vivaldi",
            " — Mozilla Firefox", " - Mozilla Firefox", " — LibreWolf", " - LibreWolf")


def strip_browser(title: str) -> str:
    for suf in SUFFIXES:
        if title.endswith(suf):
            return title[: -len(suf)]
    return title


def _wtitle(w) -> str:
    return strip_browser(w["title"] if isinstance(w, dict) else (w.get_name() or ""))


def browser_windows() -> list[dict]:
    """[{xid, pid, proc, title, fs}] for every browser window (any thread)."""
    def main():
        return [{"xid": w.get_xid(), "pid": w.get_pid(), "proc": norm(proc_name(w.get_pid())),
                 "title": w.get_name() or "", "fs": w.is_fullscreen()}
                for w in windows() if is_browser_proc(w.get_pid())]
    return on_main(main)


def _session_windows() -> list[tuple]:
    """[(browser, window dict or None, tabs, active index)] for running browsers with a readable session."""
    import browser_tabs

    out = []
    bwins = browser_windows()
    for browser in browser_tabs.ALL:
        mine = [w for w in bwins if browser in w["proc"]]
        if not mine:
            continue
        used = set()
        for sw in browser_tabs.browser_tabs(browser) or []:
            tabs = sw["tabs"]
            active = next((i for i, t in enumerate(tabs) if t["active"]), 0)
            match = None
            # the X window whose title is this window's active tab (else any of its tabs)
            for want_active in (True, False):
                for w in mine:
                    if w["xid"] in used:
                        continue
                    wt = _wtitle(w)
                    hits = [i for i, t in enumerate(tabs) if t["title"] == wt]
                    if hits and (not want_active or active in hits):
                        match = w
                        active = active if active in hits else hits[0]
                        break
                if match:
                    break
            if match:
                used.add(match["xid"])
            out.append((browser, match, tabs, active))
    return out


def _host(url: str) -> str:
    m = re.match(r"\w+://([^/]+)", url)
    return m.group(1).removeprefix("www.") if m else url[:30]


def _find_tabs(q: str) -> list[tuple]:
    """Best-matching tabs: [(score, browser, window, tabs, active, i)], ties included. Literal scores are
    integers 1-4; a float score (< 1) is a sound-alike match."""
    qn = norm(q)
    if not qn:
        return []
    found = []
    for browser, w, tabs, active in _session_windows():
        for i, t in enumerate(tabs):
            tn = norm(t["title"])
            hay = norm(f"{t['title']} {t['url']}")
            score = (4 if tn == qn else 3 if qn in tn else 2 if qn in hay else
                     1 if all(x in hay for x in qn.split()) else 0)
            if score:
                found.append((score, browser, w, tabs, active, i))
    if not found:  # nothing literal: a tab whose title or site SOUNDS like what was heard
        for browser, w, tabs, active in _session_windows():
            for i, t in enumerate(tabs):
                h = _host(t["url"])
                sim = sounds_like(q, [t["title"], _domain(h).split(".")[0] if "." in h else h])
                if sim >= FUZZY_MIN:
                    found.append((sim, browser, w, tabs, active, i))
        if not found:
            return []
        top = max(f[0] for f in found)
        return [f for f in found if f[0] >= top - 0.02]
    best = max(f[0] for f in found)
    return [f for f in found if f[0] == best]


def _find_tab(q: str):
    hits = _find_tabs(q)
    if not hits:
        return None
    hits.sort(key=lambda h: (h[2] is None, h[5] != h[4]))  # with a window, the active one first
    return hits[0]


def _title_now(xid: int) -> str:
    return on_main(lambda: (lambda x: x.get_name() if x else "")(by_xid(xid))) or ""


def _index_of(title: str, tabs, prefer: int) -> int | None:
    """Which tab a window title shows (the one nearest `prefer` if several have that title)."""
    t = strip_browser(title)
    hits = [k for k, tab in enumerate(tabs) if tab["title"] == t]
    if not hits:
        tn = norm(t)[:40]
        hits = [k for k, tab in enumerate(tabs) if tn and norm(tab["title"])[:40] == tn]
    return min(hits, key=lambda k: abs(k - prefer)) if hits else None


def _goto_tab(w: dict, tabs, active: int, i: int, press=None, title=None, front=None,
              timeout: float = 1.5) -> bool:
    """Switch window w to tab i and verify by its title. ctrl+1..8 / ctrl+9 (last) when possible; a neighbour
    (<= 2 away) by ctrl+PgDn/PgUp; anything else directly: the tab's accessibility action, else Chromium's tab
    search (ctrl+shift+a + title). Never a long ctrl+PgDn walk. press/title/front: for tests."""
    press = press or (lambda *keys: xdo("key", "--clearmodifiers", "--delay", "12", "--", *keys))
    title = title or (lambda: _title_now(w["xid"]))
    front = front or (lambda: activate_verified(w["xid"]))
    if not front():
        return False
    n = len(tabs)
    want = tabs[i]["title"]
    url_like = bool(re.match(r"^\w+://", want)) or not want.strip()
    others = {norm(x["title"]) for k, x in enumerate(tabs) if k != i}
    start = [None]

    def shows_target(t: str) -> bool:
        cur, w_ = norm(strip_browser(t)), norm(want)
        if not cur:
            return False
        if url_like:  # the session file has not caught up with this tab's title yet
            return cur not in others and t != start[0]
        return cur == w_ or (len(cur) >= 4 and w_.startswith(cur) and cur not in others)

    cur_title = title()
    start[0] = cur_title
    if shows_target(cur_title):
        return True
    cur = _index_of(cur_title, tabs, active)
    cur = active if cur is None else cur
    tried: dict = {}
    for round_ in range(4):
        if round_ == 0 and i < 8:
            keys = [f"ctrl+{i + 1}"]
        elif round_ == 0 and i == n - 1:
            keys = ["ctrl+9"]
        else:
            fwd, back = (i - cur) % n, (cur - i) % n
            if min(fwd, back) <= 2:
                keys = ["ctrl+Next"] * fwd if fwd <= back else ["ctrl+Prior"] * back
            elif not tried.get("ax"):
                # Straight to the tab through accessibility (its own "switch/click" action). Never walk there with
                # ctrl+PgDn: with 114 tabs it activated every tab on the way.
                tried["ax"] = True
                r = None
                try:
                    r = atspi(_ax_tab_switch, norm(strip_browser(want))[:60]) if want.strip() else None
                except Exception:  # noqa: BLE001
                    r = None
                keys = [] if r and not r.get("error") else None
                if keys is None:
                    continue
            elif not tried.get("search") and want.strip():
                # Chromium's tab search (ctrl+shift+a): type the title, Enter. Also direct, no walking.
                tried["search"] = True
                if not (front() and press("ctrl+shift+a")):
                    return False
                time.sleep(0.35)
                xdo("type", "--clearmodifiers", "--delay", "6", "--", strip_browser(want)[:60])
                time.sleep(0.35)
                press("Return")
                keys = []
            else:
                return False
        if keys and not (front() and press(*keys)):
            return False
        # poll the title until it shows the target, or stops changing on another tab
        t0, last, steady = time.monotonic(), None, 0
        while time.monotonic() - t0 < timeout:
            time.sleep(0.08)
            t = title()
            if shows_target(t):
                w["title"] = t
                return True
            steady = steady + 1 if t == last else 0
            last = t
            if steady >= 4 and time.monotonic() - t0 > 0.5:
                break
        k = _index_of(last or "", tabs, cur)
        if k is None:
            return False  # a tab we do not know (the session list is stale): stop, do not guess
        cur = k
    return False


def _browser_apps():
    """AT-SPI thread."""
    desk = Atspi.get_desktop(0)
    for i in range(desk.get_child_count()):
        acc = desk.get_child_at_index(i)
        if acc is None:
            continue
        try:
            name = norm(acc.get_name())
        except GLib.Error:
            continue
        if any(b in name for b in BROWSERS):
            yield acc


def _tabs(app, limit: int = 4000, deadline: float = 2.0):
    """Page tabs of a browser app, without walking into the web pages (AT-SPI thread)."""
    found, seen, t0 = [], 0, time.monotonic()
    stack = [(app, 0)]
    while stack and seen < limit and time.monotonic() - t0 < deadline:
        node, depth = stack.pop()
        seen += 1
        try:
            role = node.get_role()
        except GLib.Error:
            continue
        if role == Atspi.Role.PAGE_TAB:
            found.append(node)
            continue
        if role in (Atspi.Role.DOCUMENT_WEB, Atspi.Role.DOCUMENT_FRAME) or depth > 30:
            continue  # the page itself: not needed for tabs, and big
        try:
            n = node.get_child_count()
        except GLib.Error:
            continue
        for j in range(min(n, 400) - 1, -1, -1):
            c = node.get_child_at_index(j)
            if c is not None:
                stack.append((c, depth + 1))
    return found


def _selected(tab) -> bool:
    try:
        return tab.get_state_set().contains(Atspi.StateType.SELECTED)
    except GLib.Error:
        return False


def pestanas(a: dict) -> str:
    sess = _session_windows()
    if sess:
        q = norm(a.get("filtro", ""))
        out = []
        for browser, w, tabs, active in sess:
            head = (f"{browser.capitalize()}, ventana «{_wtitle(w)}» xid {w['xid']:#x}" if w else
                    f"{browser.capitalize()}, ventana sin identificar") + f": {len(tabs)} pestañas"
            rows = [f"  {i + 1}. {'(ACTIVA) ' if i == active else ''}{t['title'][:60]} — {_host(t['url'])}"
                    for i, t in enumerate(tabs) if not q or q in norm(f"{t['title']} {t['url']}")]
            if q and not rows:
                continue
            out.append(head + (f" (filtradas por «{a.get('filtro')}»: {len(rows)})" if q else "") + "\n"
                       + "\n".join(rows[:150]))
        if out:
            return Msg("\n".join(out))
        if q:
            return fail(f"Ninguna pestaña con «{a.get('filtro')}».")

    def ax():
        out, any_browser = [], False
        for app in _browser_apps():
            any_browser = True
            tabs = _tabs(app)
            if tabs:
                out.append(f"{app.get_name()}:")
                out += [f"- «{t.get_name()}»" + (" (activa)" if _selected(t) else "") for t in tabs]
        return out, any_browser

    out, any_browser = atspi(ax)
    if out:
        return Msg("\n".join(out))
    titles = [f"- «{w['title']}» xid {w['xid']:#x}" for w in browser_windows()]
    if not titles:
        return fail("No hay ningún navegador abierto." if not any_browser else "No pude leer las pestañas.")
    return Msg("Solo veo la pestaña activa de cada ventana del navegador:\n" + "\n".join(titles))


def _ax_tab_switch(q: str):
    """AT-SPI thread: find a tab by title, press it, and return (name, pid, frame extents) or a reason."""
    for app in _browser_apps():
        for t in _tabs(app):
            try:
                name = t.get_name() or ""
            except GLib.Error:
                continue
            if not (q and q in norm(name)):
                continue
            done = False
            try:
                ai = t.get_action_iface()
                for k in range(ai.get_n_actions() if ai else 0):
                    if ai.get_action_name(k).lower() in ("switch", "click", "press", "activate", "select"):
                        done = bool(ai.do_action(k))
                        break
            except GLib.Error:
                done = False
            if not done:
                return {"name": name, "error": True}
            node, frame = t, None
            for _ in range(40):  # up to the top-level frame that owns this tab
                try:
                    node = node.get_parent()
                except GLib.Error:
                    node = None
                if node is None:
                    break
                if node.get_role() in (Atspi.Role.FRAME, Atspi.Role.WINDOW):
                    frame = node
                    break
            ext = None
            if frame is not None:
                e = frame.get_extents(Atspi.CoordType.SCREEN)
                ext = (e.x, e.y, e.width, e.height)
            return {"name": name, "pid": app.get_process_id(), "ext": ext}
    return None


def _ax_live_tabs(q: str):
    """AT-SPI thread: the live tab strip that has a tab matching q: {pid, ext, tabs, active, i}."""
    for app in _browser_apps():
        try:
            frames = [app.get_child_at_index(j) for j in range(min(app.get_child_count(), 20))]
        except GLib.Error:
            continue
        for frame in frames:
            if frame is None:
                continue
            tabs = _tabs(frame, deadline=1.0)
            names = []
            for t in tabs:
                try:
                    names.append(t.get_name() or "")
                except GLib.Error:
                    names.append("")
            hits = [k for k, nm in enumerate(names) if q and q in norm(nm)]
            if not hits:
                continue
            active = next((k for k, t in enumerate(tabs) if _selected(t)), 0)
            e = frame.get_extents(Atspi.CoordType.SCREEN)
            i = active if active in hits else hits[0]
            return {"pid": app.get_process_id(), "ext": (e.x, e.y, e.width, e.height), "active": active, "i": i,
                    "tabs": [{"title": nm, "url": ""} for nm in names]}
    return None


def _window_for_frame(pid: int, ext) -> int:
    """The xid of the browser window (of pid) whose geometry best matches a frame's extents."""
    def main():
        best, dist = 0, None
        for w in windows():
            if w.get_pid() != pid:
                continue
            if ext is None:
                return w.get_xid()
            gx, gy, gw, gh = w.get_geometry()
            d = abs(gx - ext[0]) + abs(gy - ext[1]) + abs(gw - ext[2]) + abs(gh - ext[3])
            if dist is None or d < dist:
                best, dist = w.get_xid(), d
        return best
    return on_main(main)


def cambiar_pestana(a: dict) -> str:
    q = a.get("titulo", "")
    hits = _find_tabs(q)
    if hits:
        live = [h for h in hits if h[2] is not None]
        if len({norm(h[3][h[5]]["title"]) for h in live}) == 1 and len(live) > 1:
            live.sort(key=lambda h: h[5] != h[4])  # identical tabs: any of them will do, the active one first
            live = live[:1]
        if len({(h[2]['xid'], h[5]) for h in live}) > 1:
            rows = [f"- «{h[3][h[5]]['title'][:60]}» en la ventana xid {h[2]['xid']:#x}" for h in live[:8]]
            return fail(f"Hay varias pestañas que encajan con «{q}»; no cambié. Dime cuál:\n" + "\n".join(rows))
        if live:
            _s, browser, w, tabs, active, i = live[0]
            ok = _goto_tab(w, tabs, active, i)
            if not ok and atspi(_ax_live_tabs, norm(q)):
                hits = []  # the session file is behind: use the live tab strip below
            else:
                return Msg(f"Cambié a la pestaña {i + 1} «{tabs[i]['title'][:70]}» de {browser} (ventana xid "
                           f"{w['xid']:#x})." if ok else
                           f"Intenté cambiar a «{tabs[i]['title'][:70]}», pero no pude comprobarlo; la ventana muestra "
                           f"«{w['title'][:70]}».", ok)
    live_tabs = atspi(_ax_live_tabs, norm(q))
    if live_tabs:
        xid = _window_for_frame(live_tabs["pid"], live_tabs["ext"])
        if xid:
            w = {"xid": xid, "title": _title_now(xid)}
            i, tabs = live_tabs["i"], live_tabs["tabs"]
            ok = _goto_tab(w, tabs, live_tabs["active"], i)
            return Msg(f"Cambié a la pestaña {i + 1} «{tabs[i]['title'][:70]}»." if ok else
                       f"Intenté cambiar a «{tabs[i]['title'][:70]}», pero no pude comprobarlo.", ok)
    r = atspi(_ax_tab_switch, norm(q))
    if r is None:
        return fail(f"No encontré una pestaña con «{q}». " + pestanas({}))
    if r.get("error"):
        return fail(f"Encontré la pestaña «{r['name']}» pero no pude cambiar a ella sin el ratón.")
    xid = _window_for_frame(r["pid"], r["ext"])
    ok = bool(xid) and activate_verified(xid)
    return Msg(f"Cambié a la pestaña «{r['name']}» y puse delante su ventana." if ok else
               f"Cambié a la pestaña «{r['name']}», pero no pude poner delante su ventana.", ok)


def cerrar_pestana(a: dict) -> str:
    """Close one specific tab, after checking it is the one in front."""
    hits = [h for h in _find_tabs(a.get("titulo", "")) if h[2] is not None]
    if not hits:
        return fail(f"No encontré una pestaña con «{a.get('titulo', '')}»; no cerré nada.")
    if isinstance(hits[0][0], float) and hits[0][0] < EXACT_MIN:
        rows = [f"- «{h[3][h[5]]['title'][:60]}»" for h in hits[:5]]
        return fail(f"Ninguna pestaña se llama «{a.get('titulo', '')}»; la más parecida:\n" + "\n".join(rows)
                    + "\nNo cerré nada: dime el título exacto.")
    if len({(h[2]['xid'], h[5]) for h in hits}) > 1:
        rows = [f"- «{h[3][h[5]]['title'][:60]}» (ventana xid {h[2]['xid']:#x})" for h in hits[:8]]
        return fail("Hay varias pestañas así; no cerré nada. Dime cuál:\n" + "\n".join(rows))
    _s, browser, w, tabs, active, i = hits[0]
    if not _goto_tab(w, tabs, active, i):
        return fail(f"No pude ponerme en «{tabs[i]['title'][:70]}» con seguridad; no cerré nada.")
    if on_main(active_xid) != w["xid"]:
        return fail("La ventana del navegador dejó de estar delante; no cerré nada.")
    ok = xdo("key", "--clearmodifiers", "--", "ctrl+w")
    if ok:
        import reabrir  # noqa: PLC0415
        reabrir.apuntar({"k": "pestana", "quien": "ella", "titulo": tabs[i]["title"], "url": "", "nav": norm(browser).split(" ")[0]})
    return Msg(f"Cerré la pestaña «{tabs[i]['title'][:70]}» de {browser}." if ok else "No pude cerrar la pestaña.",
               ok)


# ------------------------------------------------------------------ media players (MPRIS over D-Bus)
MPRIS = "org.mpris.MediaPlayer2"
MPRIS_PATH = "/org/mpris/MediaPlayer2"


def _bus() -> Gio.DBusConnection:
    return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def _dbus(bus, dest, path, iface, method, args=None, reply=None, timeout=1500):
    return bus.call_sync(dest, path, iface, method, args, reply, Gio.DBusCallFlags.NONE, timeout, None)


def players() -> list[dict]:
    """Every MPRIS player: {bus, pid, proc, identity, status, title, artist, url, can...} (any thread)."""
    bus = _bus()
    names = _dbus(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                  "ListNames").unpack()[0]
    out = []
    for name in sorted(n for n in names if n.startswith(MPRIS + ".")):
        try:
            pid = _dbus(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                        "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,))).unpack()[0]
        except GLib.Error:
            pid = 0
        try:
            root = _dbus(bus, name, MPRIS_PATH, "org.freedesktop.DBus.Properties", "GetAll",
                         GLib.Variant("(s)", (MPRIS,))).unpack()[0]
            pl = _dbus(bus, name, MPRIS_PATH, "org.freedesktop.DBus.Properties", "GetAll",
                       GLib.Variant("(s)", (MPRIS + ".Player",))).unpack()[0]
        except GLib.Error:
            continue
        md = pl.get("Metadata") or {}
        artist = md.get("xesam:artist") or []
        out.append({
            "bus": name, "pid": pid, "proc": norm(proc_name(pid)) if pid else "",
            "identity": root.get("Identity") or name.split(".")[3],
            "status": pl.get("PlaybackStatus") or "?", "title": md.get("xesam:title") or "",
            "artist": ", ".join(a for a in artist if a) if isinstance(artist, list) else str(artist),
            "url": md.get("xesam:url") or "", "length": md.get("mpris:length") or 0,
            "position": pl.get("Position") or 0,
            "can": {k: bool(pl.get(k)) for k in ("CanPlay", "CanPause", "CanGoNext", "CanGoPrevious", "CanSeek",
                                                  "CanControl")},
        })
    return out


def player_status(bus_name: str) -> str:
    try:
        v = _dbus(_bus(), bus_name, MPRIS_PATH, "org.freedesktop.DBus.Properties", "Get",
                  GLib.Variant("(ss)", (MPRIS + ".Player", "PlaybackStatus"))).unpack()[0]
        return str(v)
    except GLib.Error:
        return "?"


def player_call(bus_name: str, method: str, args=None) -> bool:
    try:
        _dbus(_bus(), bus_name, MPRIS_PATH, MPRIS + ".Player", method, args)
        return True
    except GLib.Error:
        return False


# ------------------------------------------------------------------ processes and files
def procesos(a: dict) -> str:
    q = norm(a.get("filtro", ""))
    try:
        txt = subprocess.run(["ps", "-eo", "pid,pcpu,pmem,comm", "--sort=-pcpu"], capture_output=True, text=True,
                             timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return fail("No pude leer los procesos.")
    rows = txt.splitlines()[1:]
    if q:
        rows = [r for r in rows if q in norm(r)]
    return Msg("PID %CPU %MEM NOMBRE\n" + "\n".join(r.strip() for r in rows[:25])) if rows else \
        fail("Ningún proceso así.")


def buscar_archivos(a: dict) -> str:
    q = (a.get("nombre") or "").strip()
    if not q:
        return fail("Falta el nombre a buscar.")
    home = str(Path.home())
    try:
        res = subprocess.run(
            ["find", home, "-xdev", "(", "-path", "*/.*", "-prune", ")", "-o", "-iname", f"*{q}*", "-print"],
            capture_output=True, text=True, timeout=8,
        ).stdout.splitlines()
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        res = (out.decode(errors="ignore") if isinstance(out, bytes) else out).splitlines()
    if not res:
        return fail(f"No encontré archivos con «{q}» en tu carpeta personal.")
    res.sort(key=lambda p: (p.count("/"), len(p)))
    return Msg(f"{len(res)} resultado(s):\n" + "\n".join(res[:20]))


def abrir_archivo(a: dict) -> str:
    path = os.path.expanduser((a.get("ruta") or "").strip())
    if not path or not os.path.exists(path):
        return fail(f"No existe «{path}». Usa buscar_archivos primero.")
    try:
        on_main(lambda: Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(),
                                                           Gdk_launch_context()))
    except GLib.Error as exc:
        return fail(f"No pude abrirlo: {exc.message}")
    return Msg(f"Abrí {path}.")


# ------------------------------------------------------------------ registry (legacy Gemini-format specs)
S = {"type": "STRING"}


def spec(name, desc, props=None, required=()):
    p = {"type": "OBJECT", "properties": {k: {**S, "description": v} for k, v in (props or {}).items()}}
    if required:
        p["required"] = list(required)
    return {"name": name, "description": desc, "parameters": p}


TOOLS = {
    "abrir_app": (abrir_app, spec(
        "abrir_app", "Abre una app instalada por nombre o tipo. Si ya está abierta la pone delante.",
        {"nombre": "Nombre o tipo de app", "nueva": "\"si\" para otra ventana"}, ["nombre"])),
    "abrir_web": (abrir_web, spec(
        "abrir_web", "Abre una URL o una búsqueda de Google.",
        {"url_o_busqueda": "URL o texto a buscar", "navegador": "Opcional"}, ["url_o_busqueda"])),
    "ventanas_abiertas": (ventanas_abiertas, spec("ventanas_abiertas", "Lista las ventanas abiertas.")),
    "cambiar_a_ventana": (cambiar_a_ventana, spec(
        "cambiar_a_ventana", "Pone delante una ventana por app o título.", {"nombre": "App o título"}, ["nombre"])),
    "pestanas_navegador": (pestanas, spec("pestanas_navegador", "Lista las pestañas de los navegadores.")),
    "cambiar_pestana": (cambiar_pestana, spec(
        "cambiar_pestana", "Cambia a la pestaña cuyo título contiene el texto.", {"titulo": "Parte del título"},
        ["titulo"])),
    "cerrar_ventana": (cerrar_ventana, spec(
        "cerrar_ventana", "Cierra una ventana. Solo si el usuario lo pidió.", {"nombre": "App o título"},
        ["nombre"])),
    "procesos": (procesos, spec("procesos", "Procesos que más CPU usan.", {"filtro": "Opcional"})),
    "apps_instaladas": (apps_instaladas, spec("apps_instaladas", "Apps instaladas.", {"filtro": "Opcional"})),
    "buscar_archivos": (buscar_archivos, spec(
        "buscar_archivos", "Busca archivos por nombre en la carpeta personal.", {"nombre": "Parte del nombre"},
        ["nombre"])),
    "abrir_archivo": (abrir_archivo, spec(
        "abrir_archivo", "Abre un archivo o carpeta con su app.", {"ruta": "Ruta completa"}, ["ruta"])),
}


def specs() -> list[dict]:
    return [s for _f, s in TOOLS.values()]


def run(name: str, args: dict) -> str:
    entry = TOOLS.get(name)
    if entry is None:
        return f"Herramienta desconocida: {name}"
    try:
        return entry[0](args or {})[:3000]
    except Exception as exc:  # noqa: BLE001
        return f"Falló {name}: {type(exc).__name__}: {exc}"


def local_intent(text: str) -> str | None:
    """Without Gemini: the plain requests these tools answer directly."""
    t = text.strip().rstrip(".!")
    m = re.match(r"^(?:por favor\s+)?(?:abre|abrir|ábreme|abreme|lanza|inicia|ejecuta)\s+(?:el |la |los |las |un |una )?"
                 r"(.+)$", t, re.I)
    if m:
        what = m.group(1).strip()
        if is_url(what):
            return abrir_web({"url_o_busqueda": what})
        if find_app(what) is not None:
            return abrir_app({"nombre": what})
    m = re.match(r"^(?:busca|búscame|buscame|googlea)\s+(?:en (?:google|internet)\s+)?(.+)$", t, re.I)
    if m and not re.search(r"\barchivo|carpeta|documento\b", t, re.I):
        return abrir_web({"url_o_busqueda": m.group(1)})
    if re.search(r"\b(qué|que) (ventanas|apps|aplicaciones|programas) (tengo|hay) abiert", t, re.I):
        return ventanas_abiertas({})
    if re.search(r"\b(qué|que|cuáles|cuales) pestañas\b", t, re.I):
        return pestanas({})
    return None


def target_window(name: str, args: dict) -> Wnck.Window | None:
    """The window a tool was about, once it exists: the next task acts there (main thread)."""
    if name == "pestanas" and norm(args.get("accion") or "").startswith("camb"):
        name = "cambiar_pestana"
    if name in ("ventana", "enfocar") and norm(args.get("accion") or "enfocar") == "enfocar":
        xid = str(args.get("xid") or "")
        if xid.startswith("0x"):
            return by_xid(int(xid, 16))
        name, args = "cambiar_a_ventana", {"nombre": args.get("ventana") or args.get("nombre") or ""}
    if name == "abrir_app":
        app = find_app(args.get("nombre", ""))
        return app_running(app) if app else None
    if name in ("agente_terminal", "aura_mejorar"):
        active = _screen().get_active_window()
        if active is not None and is_terminal(active):
            return active
        return None
    if name in ("cambiar_a_ventana",):
        ws = find_windows(args.get("nombre", ""))
        return ws[0] if len(ws) == 1 else None
    if name in ("abrir_web", "cambiar_pestana"):
        active = _screen().get_active_window()
        wins = [w for w in windows() if is_browser_proc(w.get_pid())]
        if name == "abrir_web" and _pending_web and time.monotonic() - _pending_web.get("t", 0) < 8:
            keys = _pending_web.get("keys") or []
            hit = [w for w in wins if keys and any(k and k in norm(w.get_name()) for k in keys)]
            if hit:  # the window that already shows the page we opened
                act = [w for w in hit if active is not None and w.get_xid() == active.get_xid()]
                return (act or hit)[0]
            if time.monotonic() - _pending_web["t"] < 1.5:
                return None  # the page has not loaded yet: do not take the old active window
        if active is not None and any(w.get_xid() == active.get_xid() for w in wins):
            return active
        return wins[0] if wins else None
    return None
