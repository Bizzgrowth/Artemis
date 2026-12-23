"""Fast file, folder and content search for Artemis.

Names: her own plocate index of the home folder (~/.cache/aura/inicio.db, rebuilt in the background at low
priority every INDEX_EVERY_S; ~45 s of nice'd disk work, then every search costs milliseconds), plus the
system index (/var/lib/plocate) for the rest of the disk. The query is accent- and case-insensitive and every
word must appear in the path (any order). Results are ranked: the name itself over the folders above it,
exact names first, then recent, shallow, and never caches, hidden folders or build output unless asked.

Contents: ripgrep (rg) over a folder, case-insensitive, skipping hidden and ignored files.

Never walks the disk with find/os.walk at search time (the old search: > 1 min over the home folder).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

HOME = str(Path.home())
INDEX = Path.home() / ".cache/aura/inicio.db"
SYSTEM_INDEX = Path("/var/lib/plocate/plocate.db")
INDEX_EVERY_S = 30 * 60
PRUNE_NAMES = ".git node_modules .venv venv __pycache__ .cache Cache GPUCache Code\\ Cache .npm .cargo .rustup"
PRUNE_PATHS = [f"{HOME}/.cache", f"{HOME}/.local/share/Trash"]
NOISE = re.compile(r"/(?:\.[^/]+|node_modules|__pycache__|site-packages|dist-packages|\.venv|venv|build|dist|"
                   r"target|Cache|GPUCache|snap|\.local/share/Trash)/")
ACCENTS = {"a": "aáàä", "e": "eéèë", "i": "iíìï", "o": "oóòö", "u": "uúùü", "n": "nñ"}

_lock = threading.Lock()
_building = False


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _word_rx(w: str) -> str:
    out = []
    for c in fold(w):
        if c in ACCENTS:
            out.append(f"[{ACCENTS[c]}]")
        else:
            out.append(re.escape(c))
    return "".join(out)


def index_age() -> float:
    try:
        return time.time() - INDEX.stat().st_mtime
    except OSError:
        return float("inf")


def refresh(force: bool = False, wait: bool = False) -> bool:
    """Rebuild her home index in the background (nice/ionice: never competes with him). True if started."""
    global _building
    if not shutil.which("updatedb"):
        return False
    with _lock:
        if _building or (not force and index_age() < INDEX_EVERY_S):
            return False
        _building = True

    def work():
        global _building
        tmp = INDEX.with_suffix(".tmp")
        try:
            INDEX.parent.mkdir(parents=True, exist_ok=True)
            cmd = ["nice", "-n", "19", "ionice", "-c3", "updatedb", "-l", "no", "-U", HOME, "-o", str(tmp),
                   "--prunenames", PRUNE_NAMES.replace("\\ ", " "), "--prunepaths", " ".join(PRUNE_PATHS)]
            r = subprocess.run(cmd, capture_output=True, timeout=900)
            if r.returncode == 0 and tmp.exists():
                os.replace(tmp, INDEX)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
            with _lock:
                _building = False

    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="aura-indice").start()
    return True


def _plocate(db: Path, words: list[str], limit: int, accents: bool = True) -> list[str]:
    """accents: a regex that matches «musica» with «Música» (~0.3 s on her small home index; never on the
    system one, 150 MB: there plain substrings only)."""
    if not db.exists() or not shutil.which("plocate"):
        return []
    args = ["plocate", "-d", str(db), "-i", "-l", str(limit)]
    if accents and any(fold(w) != w.lower() or any(c in ACCENTS for c in fold(w)) for w in words):
        args.append("--regex")
        pats = [_word_rx(w) for w in words]
    else:
        pats = words
    try:
        r = subprocess.run(args + pats, capture_output=True, text=True, timeout=6)
        return r.stdout.splitlines()
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        return (out.decode(errors="ignore") if isinstance(out, bytes) else out).splitlines()
    except OSError:
        return []


def _score(path: str, words: list[str], want_dir: bool | None) -> float:
    base = fold(os.path.basename(path.rstrip("/")))
    q = " ".join(words)
    s = 0.0
    if base == q or os.path.splitext(base)[0] == q:
        s += 60
    elif base.startswith(words[0]):
        s += 30
    s += 12 * sum(w in base for w in words)  # the words in the NAME, not only in the folders above it
    if path.startswith(HOME + "/"):
        s += 15
    if NOISE.search(path + "/"):
        s -= 40
    s -= 1.5 * path.count("/")
    try:
        st = os.stat(path)
        is_dir = os.path.isdir(path)
        age_days = (time.time() - st.st_mtime) / 86400
        s += max(0.0, 12 - age_days / 7)  # touched lately
    except OSError:
        return -1e9  # gone since the index was built
    if want_dir is not None and want_dir != is_dir:
        s -= 100  # he asked for a folder (or a file): the other kind only if nothing else matches
    return s


def nombres(consulta: str, tipo: str = "", en: str = "", limite: int = 15) -> list[dict]:
    """[{ruta, tipo, tam, mod}] for files/folders whose path has every word of the query."""
    words = [fold(w) for w in re.findall(r"[\w.\-]+", consulta or "") if w.strip(".-")]
    if not words:
        return []
    if index_age() == float("inf"):
        refresh(force=True, wait=True)  # the very first search builds it (once)
    else:
        refresh()
    hits = _plocate(INDEX, words, 3000)
    if len(hits) < 5:
        hits += [h for h in _plocate(SYSTEM_INDEX, words, 400, accents=False) if not h.startswith(HOME + "/")]
    root = os.path.abspath(os.path.expanduser(en)) if en else ""
    if root:
        hits = [h for h in hits if h == root or h.startswith(root.rstrip("/") + "/")]
    want = {"carpeta": True, "archivo": False}.get(fold(tipo), None)
    folded = [(h, fold(h)) for h in dict.fromkeys(hits)]
    folded = [(h, f) for h, f in folded if all(w in f for w in words)]
    ranked = sorted(((_score(h, words, want), h) for h, _f in folded), reverse=True)
    out = []
    for sc, h in ranked[: max(1, limite)]:
        if sc < -1e8:
            continue
        try:
            st = os.stat(h)
        except OSError:
            continue
        d = os.path.isdir(h)
        out.append({"ruta": h, "tipo": "carpeta" if d else "archivo", "tam": 0 if d else st.st_size,
                    "mod": time.strftime("%d/%m/%Y %H:%M", time.localtime(st.st_mtime))})
    return out


def contenido(texto: str, en: str = "~", limite: int = 15) -> list[dict]:
    """[{ruta, linea, texto}]: files under `en` whose content has the text (ripgrep, case-insensitive)."""
    root = os.path.abspath(os.path.expanduser(en or "~"))
    if not texto or not os.path.isdir(root) or not shutil.which("rg"):
        return []
    cmd = ["rg", "-i", "-F", "--max-count", "1", "-n", "--no-heading", "--max-filesize", "5M", "--max-columns",
           "200", texto, root]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
        lines = r.stdout.splitlines()
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        lines = (out.decode(errors="ignore") if isinstance(out, bytes) else out).splitlines()
    except OSError:
        return []
    res = []
    for ln in lines:
        m = re.match(r"^(.*?):(\d+):(.*)$", ln)
        if m:
            res.append({"ruta": m.group(1), "linea": int(m.group(2)), "texto": m.group(3).strip()[:160]})
    res.sort(key=lambda x: (bool(NOISE.search(x["ruta"] + "/")), x["ruta"].count("/")))
    return res[:limite]


def _size(n: int) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def texto(consulta: str = "", tipo: str = "", en: str = "", contiene: str = "", limite: int = 15) -> str:
    """The tool's answer, short: one line per hit."""
    t0 = time.monotonic()
    if contiene:
        hits = contenido(contiene, en or "~", limite)
        if consulta:
            words = [fold(w) for w in consulta.split()]
            hits = [h for h in hits if all(w in fold(h["ruta"]) for w in words)]
        if not hits:
            return f"Ningún archivo contiene «{contiene}» en {en or '~'}."
        rows = [f"{h['ruta']}:{h['linea']}: {h['texto']}" for h in hits]
    else:
        hits = nombres(consulta, tipo, en, limite)
        if not hits:
            return (f"No encontré «{consulta}»" + (f" en {en}" if en else "") +
                    ". Prueba con menos palabras o parte del nombre.")
        rows = [f"[{h['tipo']}] {h['ruta']}" + (f" ({_size(h['tam'])}" if h["tipo"] == "archivo" else " (")
                + f"{', ' if h['tipo'] == 'archivo' else ''}mod {h['mod']})" for h in hits]
    ms = int((time.monotonic() - t0) * 1000)
    return f"{len(rows)} resultado(s) en {ms} ms:\n" + "\n".join(rows)


if __name__ == "__main__":
    import sys

    if sys.argv[1:2] == ["indexar"]:
        refresh(force=True, wait=True)
        print(f"índice: {INDEX} ({INDEX.stat().st_size // 1024} KB)")
    else:
        print(texto(" ".join(sys.argv[1:])))
