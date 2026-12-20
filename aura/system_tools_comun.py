"""The pure-Python part of the low-level desktop layer, the same on every system: text normalising, sound-alike
matching, site names and hosts, browser title suffixes and the result type. No desktop APIs here.

system_tools_linux / system_tools_windows import these names, so `st.norm`, `st.site_of`, `st.EXACT_MIN`... are
the same functions everywhere.
"""

from __future__ import annotations

import re
import unicodedata

BROWSERS = ("brave", "chrome", "chromium", "firefox", "vivaldi", "opera", "edge", "librewolf", "epiphany")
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


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "si", "sí", "yes")


# ------------------------------------------------------------------ matching names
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


# ------------------------------------------------------------------ web
def is_url(s: str) -> bool:
    return bool(re.match(r"^(https?://|www\.)", s.strip(), re.I) or re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", s.strip()))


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


def _host(url: str) -> str:
    m = re.match(r"\w+://([^/]+)", url)
    return m.group(1).removeprefix("www.") if m else url[:30]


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


# ------------------------------------------------------------------ browser window titles
SUFFIXES = (" - Brave", " - Google Chrome", " - Chromium", " - Microsoft Edge", " - Vivaldi",
            " — Mozilla Firefox", " - Mozilla Firefox", " — LibreWolf", " - LibreWolf")


def strip_browser(title: str) -> str:
    for suf in SUFFIXES:
        if title.endswith(suf):
            return title[: -len(suf)]
    return title


def _index_of(title: str, tabs, prefer: int) -> int | None:
    """Which tab a window title shows (the one nearest `prefer` if several have that title)."""
    t = strip_browser(title)
    hits = [k for k, tab in enumerate(tabs) if tab["title"] == t]
    if not hits:
        tn = norm(t)[:40]
        hits = [k for k, tab in enumerate(tabs) if tn and norm(tab["title"])[:40] == tn]
    return min(hits, key=lambda k: abs(k - prefer)) if hits else None
