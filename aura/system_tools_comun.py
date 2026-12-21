"""The pure-Python part of the low-level desktop layer, the same on every system: text normalising, sound-alike
matching, site names and hosts, browser title suffixes and the result type. No desktop APIs here.

system_tools_linux / system_tools_windows import these names, so `st.norm`, `st.site_of`, `st.EXACT_MIN`... are
the same functions everywhere.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path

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


# Words that say what KIND of window, not which one («el documento de Word», «el navegador Brave»).
GENERIC = {"app", "aplicacion", "programa", "pestana", "pagina", "web", "documento", "archivo", "fichero",
           "navegador", "explorador", "carpeta", "hoja"}


def partial_ok(q: str, app: str, title: str, other_titles: list[str]) -> bool:
    """Whether a window that matches only SOME words of the query (normalised) is really the one meant: the match
    must rest on what tells it apart, not on words windows share. The query's head word (its first word that is
    not generic: «calculadora» in «calculadora de prueba») must be in the window's title or app, and a number it
    lacks rules it out («ventana de prueba 2»); then a matched word must name its app or program («documento de
    word», «navegador brave») or be in no other window's title. 20/12: «Calculadora de prueba», not open yet,
    was taken to be «Formulario de prueba» because both say «de prueba»."""
    toks = [t for t in q.split() if t not in STOP] or q.split()
    awords, twords = app.split(), title.split()
    hit = [t for t in toks if _tok_hit(t, twords) or _tok_hit(t, awords)]
    miss = [t for t in toks if t not in hit]
    if not hit or any(t.isdigit() for t in miss):
        return False
    head = next((t for t in toks if t not in GENERIC), None)
    if head in miss:
        return False
    others = [o.split() for o in other_titles]
    return any(_tok_hit(t, awords) or not any(_tok_hit(t, ow) for ow in others) for t in hit)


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


# ------------------------------------------------------------------ Chromium / Electron apps
# Chromium (and every Electron app) can be told to build its accessibility tree from the start. On Linux it
# registers an empty frame without it (ScreenReaderEnabled is not a substitute: it starts the Orca screen reader);
# on Windows it builds the tree when a UI Automation client asks (checked 21/12 with VS Code: same tree with
# and without the flag), so there it is never needed.
RENDERER_A11Y = "--force-renderer-accessibility"


def has_a11y_flag(argv: list[str]) -> bool:
    """The renderer flag really applies: before any «--» (after it Chromium takes it as a file to open)."""
    if not argv:
        return False
    head = argv[: argv.index("--")] if "--" in argv else argv
    return RENDERER_A11Y in head


# ------------------------------------------------------------------ editor windows (VS Code and the like)
# An editor built on Chromium/Electron may publish no text of its own (Linux without the renderer flag, or right
# after it opens) and never publishes the file in its editor (Monaco only shows it to a screen reader). The file
# the window shows, or its project, is on disk: read that, no cloud and no search of the whole disk. Only paths of
# the project come from the editor's own workspaceStorage (workspace.json), never its settings or state.
_SECRET_FILE = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\.[^/]+)?|\.netrc|\.pgpass|id_rsa|id_ed25519|credentials\.json|auth\.json|"
    r"[^/]+\.(?:pem|key|p12|pfx))$")
_SKIP_WALK = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".cache"}
# Windows: a OneDrive file that is only in the cloud is downloaded if it is read: never read one to show it
_CLOUD_ONLY = 0x400000 | 0x40000 | 0x1000  # RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN | OFFLINE


def _file_uri(uri: str) -> str:
    """file:///home/x/p -> /home/x/p; file:///c%3A/Users/x/p -> c:/Users/x/p. '' for anything else."""
    from urllib.parse import unquote, urlparse  # noqa: PLC0415
    if not uri.startswith("file:"):
        return ""
    path = unquote(urlparse(uri).path)
    if re.match(r"^/[A-Za-z]:", path):
        path = os.path.normpath(path[1:])
    return path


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
    """The project folders of these editor state DBs (…/workspaceStorage/<id>/state.vscdb)."""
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


def _cloud_only(path: str) -> bool:
    try:
        return bool(getattr(os.stat(path), "st_file_attributes", 0) & _CLOUD_ONLY)
    except OSError:
        return False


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
    if _cloud_only(path):
        return None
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


def _folder_name(folder: str) -> str:
    return os.path.basename(folder.rstrip("/\\"))


def _pick_folder(parts: list[str], folders: list[str]) -> str:
    hits = [f for f in folders if _basename_matches(_folder_name(f), parts)]
    if not hits:
        return ""
    hits.sort(key=lambda f: len(_folder_name(f)), reverse=True)
    if len(hits) >= 2 and len(_folder_name(hits[0])) == len(_folder_name(hits[1])):
        return ""
    return hits[0]


def _file_in_title(title: str) -> str:
    best = ""
    for m in re.finditer(r"((?:[A-Za-z]:[\\/]|/|~[\\/])[\w./\\+\-~]{3,})", title or ""):
        p = os.path.expanduser(m.group(1).rstrip("."))
        if os.path.isfile(p) and len(p) > len(best):
            best = p
    return best


def editor_window_text(title: str, folders: list[str]) -> str:
    """Text of an editor window that does not publish it: the file named in the title, inside the project this
    editor has open, or that project's top level. '' when it cannot tell (never a guess)."""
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
    base = _folder_name(folder)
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
            if _cloud_only(hit):
                return (f"(la ventana muestra {hit}, proyecto «{base}»: está solo en la nube (OneDrive) y no lo "
                        "descargo para leerlo)")
            body = _read_capped(hit)
            if body is not None:
                return f"(archivo que muestra la ventana, proyecto «{base}»)\n{hit}\n{body}"
    listing = _list_dir_short(folder)
    if listing is None:
        return ""
    return f"(la ventana no publica su texto; proyecto abierto «{base}»)\n{folder}\n{listing}"
