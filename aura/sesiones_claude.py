"""Which folder each Claude Code terminal is working in, so «lo que le escribí a Claude» finds the right terminal.

Claude Code titles its terminal with the session's summary («✳ Despliegue de rama patrona»); its transcript in
~/.claude/projects/<carpeta>/<sesión>.jsonl carries that title (aiTitle) and the folder it started in (cwd). With
several sessions open, the title alone says nothing about which one works on what (she read another
project's terminal four times as «la de Claude»). Read-only, files changed in the last hours only, refreshed by one
background thread every 20 s; lookups never touch the disk (they run on the GTK thread). Same files on Windows
(%USERPROFILE%\\.claude, or CLAUDE_CONFIG_DIR), where a session's procStart is its process's creation FILETIME.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
_ROOT0 = ROOT
OTRAS_CUENTAS = True  # also the other accounts' folders (raices); tests that build their own turn it off


def raices() -> list[Path]:
    """Every Claude Code config's projects folder: the default one, CLAUDE_CONFIG_DIR, and the other accounts kept
    side by side (a terminal started with its own CLAUDE_CONFIG_DIR, e.g. ~/Documents/<cuenta>/.claude-config): the
    Claude of a terminal wrote to one of those and she did not know it was Claude (23/12)."""
    if ROOT != _ROOT0 or not OTRAS_CUENTAS:
        return [ROOT]  # one folder given on purpose (tests)
    h, out = Path.home(), [ROOT]
    for pat in (".claude*/projects", "*/.claude*/projects", "Documents/*/.claude*/projects"):
        try:
            out += sorted(h.glob(pat))
        except OSError:
            pass
    seen, uniq = set(), []
    for r in out:
        k = os.path.normcase(str(r))
        if k not in seen and r.is_dir():
            seen.add(k)
            uniq.append(r)
    return uniq
RECENT_S = 6 * 3600
EVERY_S = 20
TAIL = 512 * 1024
TITLE = re.compile(r'"(?:aiTitle|customTitle)"\s*:\s*"((?:[^"\\]|\\.)*)"')  # customTitle: newer versions
CWD = re.compile(r'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"')

_por_titulo: dict[str, str] = {}
_cwd_de: dict[str, str] = {}  # transcript -> the folder its session started in
_titulo_de: dict[str, tuple[float, str]] = {}  # transcript -> (mtime read, last title)
_hilo: threading.Thread | None = None
_lock = threading.Lock()


def _clave(title: str) -> str:
    """The title without the status glyph Claude Code puts in front (✳ ◐ ✶ …) and without spaces at the ends."""
    return re.sub(r"^[^\w«¿¡\"']+", "", title or "").strip().casefold()


def _json_str(s: str) -> str:
    try:
        return json.loads(f'"{s}"')
    except ValueError:
        return s


def _leer(f: Path, desde: int, n: int) -> str:
    with open(f, "rb") as fh:
        fh.seek(max(0, desde))
        return fh.read(n).decode("utf-8", "replace")


def escanear() -> dict[str, str]:
    """title key -> folder, for the sessions written to recently. Any thread except GTK's."""
    ahora, m = time.time(), {}
    files = []
    for root in raices():
        try:
            files += list(root.glob("*/*.jsonl"))
        except OSError:
            pass
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        if ahora - st.st_mtime > RECENT_S:
            continue
        k = str(f)
        if k not in _cwd_de:
            c = CWD.search(_leer(f, 0, 256 * 1024))
            _cwd_de[k] = _json_str(c.group(1)) if c else ""
        old = _titulo_de.get(k)
        if old is None or old[0] != st.st_mtime:
            ts = TITLE.findall(_leer(f, st.st_size - TAIL, TAIL))
            _titulo_de[k] = (st.st_mtime, _json_str(ts[-1]) if ts else (old[1] if old else ""))
        title, cwd = _titulo_de[k][1], _cwd_de[k]
        if title and cwd:
            m[_clave(title)] = cwd
    with _lock:
        _por_titulo.clear()
        _por_titulo.update(m)
    return m


def _bucle() -> None:
    while True:
        try:
            escanear()
        except Exception:  # noqa: BLE001  (a transcript being written must never stop the loop)
            pass
        time.sleep(EVERY_S)


def carpeta(title: str) -> str | None:
    """The folder of the Claude Code session shown in a terminal with this title, or None. Never blocks."""
    global _hilo
    if _hilo is None:
        _hilo = threading.Thread(target=_bucle, name="aura-sesiones-claude", daemon=True)
        _hilo.start()
    with _lock:
        return _por_titulo.get(_clave(title))


# ---- the sessions open right now. Claude Code keeps one small file per running session (<config>/sessions/<pid>.json:
# sessionId, cwd, kind, status busy|idle|waiting). Seen in 2.1.354; not documented, so every field may be missing.

def _vivo(pid: int, inicio) -> bool:
    """Is that process running, and still the one that wrote the file (procStart)? Never signals it."""
    if sys.platform == "win32":  # os.kill(pid, 0) there sends Ctrl+C or ends the process; procStart = its FILETIME
        import proc_win
        return proc_win.alive(pid, int(inicio) if str(inicio or "").isdigit() else None)
    os.kill(pid, 0)
    ini = Path(f"/proc/{pid}/stat")
    return not (inicio and ini.exists() and ini.read_text().rsplit(")", 1)[1].split()[19] != str(inicio))


def _abierta(f: Path) -> dict | None:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if not _vivo(int(d["pid"]), d.get("procStart")):
            return None  # gone, or that number belongs to another program now
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None
    return d if d.get("sessionId") and d.get("cwd") else None


def vivas() -> list[dict]:
    """The Claude Code sessions people have open (not the jobs Artemis runs), the last used first."""
    out = [d for d in map(_abierta, (f for r in raices() for f in (r.parent / "sessions").glob("*.json"))) if d and d.get("kind", "interactive") in ("interactive", "bg")
           and str(d.get("entrypoint") or "cli") == "cli"]
    return sorted(out, key=lambda d: -float(d.get("updatedAt") or 0))


def de_pid(pid: int) -> dict | None:
    """The session of that process, or None."""
    return next((d for d in (_abierta(r.parent / "sessions" / f"{int(pid)}.json") for r in raices()) if d), None)


def ultimo(sesion: str) -> dict:
    """{"pidio", "dijo"}: the last thing somebody wrote to that session and the last thing it answered."""
    out = {"pidio": "", "dijo": ""}
    f = next((g for r in raices() for g in r.glob(f"*/{sesion}.jsonl")), None) if re.fullmatch(r"[\w-]+", sesion or "") \
        else None
    if f is None:
        return out
    n = f.stat().st_size
    for ln in reversed(_leer(f, n - 4 * TAIL, 4 * TAIL).splitlines()):
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        quien = {"user": "pidio", "assistant": "dijo"}.get(d.get("type"))
        if not quien or out[quien] or d.get("isMeta") or d.get("isSidechain"):
            continue
        c = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
        t = c if isinstance(c, str) else " ".join(str(b.get("text") or "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
        t = " ".join(t.split())
        if t and not t.startswith("<"):  # <task-notification>, <command-name>…: not a person writing
            out[quien] = t
        if all(out.values()):
            break
    return out


def es_mi_codigo(folder: str) -> bool:
    """True if that folder is Artemis's own project (or inside it)."""
    mio = os.path.normcase(os.path.realpath(Path(__file__).resolve().parent.parent))
    try:
        c = os.path.normcase(os.path.realpath(folder))
    except (OSError, ValueError):
        return False
    return c == mio or c.startswith(mio + os.sep)


def describir(title: str) -> str:
    """«, Claude Code en la carpeta «…»» (and whether that is her own code) for a terminal's description, or ""."""
    c = carpeta(title)
    if not c:
        return ""
    return f", Claude Code en la carpeta «{c}»" + (": quien trabaja en mi propio código" if es_mi_codigo(c) else "")
