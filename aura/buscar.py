"""Fast file, folder and content search for Artemis: her own index of the home folder, on every system.

Names: an index of the home folder (Windows: the user profile), rebuilt in the background at low priority every
INDEX_EVERY_S; then every search costs milliseconds. The query is accent- and case-insensitive and every word must
appear in the path (any order). Results are ranked: the name itself over the folders above it, exact names first,
then recent, shallow, and never caches, hidden folders or build output unless nothing else matches.
- Linux with plocate: `updatedb` (nice/ionice) writes her plocate index (~/.cache/aura/inicio.db) and the system
  index (/var/lib/plocate) covers the rest of the disk.
- Windows (and Linux without plocate): her own SQLite index (inicio.sqlite in her cache folder), written by a walk of
  the home folder in a thread at background priority (Windows: THREAD_MODE_BACKGROUND_BEGIN, low I/O priority;
  Linux: nice 19 for that thread). It never opens a file: OneDrive files that live only in the cloud are listed by
  name and never downloaded, and a cloud folder whose list is not on this PC is not opened.

Contents: ripgrep (rg) over a folder when installed; otherwise a bounded walk of the indexed text files under that
folder (never a cloud-only file), case-insensitive.

Never walks the disk at search time (the old search: > 1 min over the home folder, cut at 8 s).
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

import rutas

WINDOWS = sys.platform == "win32"
HOME = str(Path.home())
SEP = os.sep
INDEX = rutas.cache("inicio.db")  # plocate (Linux)
OWN_INDEX = rutas.cache("inicio.sqlite")  # her own (Windows, or Linux without plocate)
SYSTEM_INDEX = Path("/var/lib/plocate/plocate.db")
INDEX_EVERY_S = 30 * 60
PRUNE_NAMES = ".git node_modules .venv venv __pycache__ .cache Cache GPUCache Code\\ Cache .npm .cargo .rustup"
PRUNE_PATHS = [f"{HOME}/.cache", f"{HOME}/.local/share/Trash"]
# folders the own walk never enters (lowercase names); Windows: AppData is programs' data, not his files
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".cache", "cache", "gpucache", "code cache",
             ".npm", ".cargo", ".rustup", "$recycle.bin", "appdata", "system volume information"}
NOISE = re.compile(r"[\\/](?:\.[^\\/]+|node_modules|__pycache__|site-packages|dist-packages|\.venv|venv|build|dist|"
                   r"target|Cache|GPUCache|snap|AppData|\.local[\\/]share[\\/]Trash)[\\/]", re.I)
ACCENTS = {"a": "aáàä", "e": "eéèë", "i": "iíìï", "o": "oóòö", "u": "uúùü", "n": "nñ"}
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".py", ".js", ".ts", ".tsx", ".jsx",
            ".css", ".scss", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".sh", ".ps1",
            ".bat", ".cmd", ".ini", ".cfg", ".conf", ".toml", ".yaml", ".yml", ".log", ".sql", ".tex", ".rtf",
            ".srt", ".vtt", ".kt", ".swift", ".lua", ".r", ".m", ".vue", ".svelte"}
MAX_ROWS = 600_000  # the own walk stops here (a huge home folder still gets the shallow part, breadth first)
# Windows file attributes: a cloud placeholder's data (or its folder's list) is fetched when opened
A_HIDDEN, A_SYSTEM, A_REPARSE, A_OFFLINE = 0x2, 0x4, 0x400, 0x1000
A_RECALL_OPEN, A_RECALL_DATA = 0x40000, 0x400000
CLOUD = A_OFFLINE | A_RECALL_OPEN | A_RECALL_DATA
LINKS = {0xA0000003, 0xA000000C}  # junction / symlink: never followed (Windows has loops such as «Application Data»)

INFO = "  "  # between a hit's path and its details («/ruta  (carpeta, mod …)»): path_of() cuts there

_lock = threading.Lock()
_building = False


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _word_rx(w: str) -> str:
    out = []
    for c in fold(w):
        out.append(f"[{ACCENTS[c]}]" if c in ACCENTS else re.escape(c))
    return "".join(out)


def _plocate_mode() -> bool:
    return not WINDOWS and bool(shutil.which("updatedb")) and bool(shutil.which("plocate"))


def _index_file() -> Path:
    return INDEX if _plocate_mode() else OWN_INDEX


def index_age() -> float:
    try:
        return time.time() - _index_file().stat().st_mtime
    except OSError:
        return float("inf")


def _low_priority_thread() -> None:
    """This thread only: background CPU and I/O priority, so the walk never competes with him."""
    try:
        if WINDOWS:
            import ctypes
            k = ctypes.windll.kernel32
            k.SetThreadPriority(k.GetCurrentThread(), 0x00010000)  # THREAD_MODE_BACKGROUND_BEGIN (low I/O too)
        else:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 19)  # Linux: per-thread nice
    except (OSError, AttributeError):
        pass


def _walk_own(dest: Path) -> int:
    """Breadth-first walk of HOME into a new SQLite file. Never opens a file; returns the rows written."""
    tmp = dest.with_suffix(".tmp")
    try:
        tmp.unlink()
    except OSError:
        pass
    db = sqlite3.connect(str(tmp))
    db.execute("CREATE TABLE f (path TEXT, folded TEXT, dir INT, size INT, mtime REAL, attrs INT)")
    rows, n, todo = [], 0, [HOME]
    prune = {os.path.normcase(p) for p in PRUNE_PATHS}
    while todo and n < MAX_ROWS:
        nxt = []
        for d in todo:
            try:
                it = os.scandir(d)
            except OSError:
                continue
            with it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    attrs = getattr(st, "st_file_attributes", 0)
                    is_dir = e.is_dir(follow_symlinks=False)
                    low = e.name.lower()
                    if WINDOWS and attrs & (A_HIDDEN | A_SYSTEM) and is_dir:
                        continue
                    if is_dir and getattr(st, "st_reparse_tag", 0) in LINKS:
                        continue
                    if not WINDOWS and e.is_symlink():
                        continue
                    rows.append((e.path, fold(e.path), int(is_dir), 0 if is_dir else st.st_size, st.st_mtime, attrs))
                    n += 1
                    if is_dir and low not in SKIP_DIRS and os.path.normcase(e.path) not in prune \
                            and not attrs & A_RECALL_OPEN:  # a cloud folder whose list is not here: not opened
                        nxt.append(e.path)
            if len(rows) >= 5000:
                db.executemany("INSERT INTO f VALUES (?,?,?,?,?,?)", rows)
                rows = []
                time.sleep(0.01)  # a breath for the disk between batches
        todo = nxt
    db.executemany("INSERT INTO f VALUES (?,?,?,?,?,?)", rows)
    db.commit()
    try:  # a trigram index over the folded paths: a substring search in ~10–100 ms instead of ~0.5 s (276k rows)
        db.execute("CREATE VIRTUAL TABLE t USING fts5(folded, tokenize='trigram', detail='none', content='f', "
                   "content_rowid='rowid')")
        db.execute("INSERT INTO t(t) VALUES('rebuild')")
        db.commit()
    except sqlite3.Error:
        pass  # an SQLite without trigram: the plain scan still works
    db.close()
    os.replace(tmp, dest)
    return n


def refresh(force: bool = False, wait: bool = False) -> bool:
    """Rebuild her home index in the background (low priority: never competes with him). True if started."""
    global _building
    plocate = _plocate_mode()
    with _lock:
        if _building or (not force and index_age() < INDEX_EVERY_S):
            return False
        _building = True

    def work():
        global _building
        try:
            _low_priority_thread()
            INDEX.parent.mkdir(parents=True, exist_ok=True)
            if plocate:
                tmp = INDEX.with_suffix(".tmp")
                cmd = ["nice", "-n", "19", "ionice", "-c3", "updatedb", "-l", "no", "-U", HOME, "-o", str(tmp),
                       "--prunenames", PRUNE_NAMES.replace("\\ ", " "), "--prunepaths", " ".join(PRUNE_PATHS)]
                try:
                    r = subprocess.run(cmd, capture_output=True, timeout=900)
                    if r.returncode == 0 and tmp.exists():
                        os.replace(tmp, INDEX)
                finally:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
            else:
                _walk_own(OWN_INDEX)
        except (OSError, subprocess.TimeoutExpired, sqlite3.Error):
            pass
        finally:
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


def _own(words: list[str], limit: int, root: str = "") -> list[tuple]:
    """(path, dir, size, mtime, attrs) whose folded path has every word."""
    if not OWN_INDEX.exists():
        return []
    long_ = [w for w in words if len(w) >= 3]  # the trigram index needs 3 characters
    short = [w for w in words if len(w) < 3]
    try:
        db = sqlite3.connect(f"file:{OWN_INDEX}?mode=ro", uri=True, timeout=2)
        try:
            fts = long_ and db.execute("SELECT 1 FROM sqlite_master WHERE name = 't'").fetchone()
            if fts:
                sql = ("SELECT f.path, f.dir, f.size, f.mtime, f.attrs FROM t JOIN f ON f.rowid = t.rowid WHERE "
                       + " AND ".join("t.folded LIKE ?" for _ in long_))  # ESCAPE would skip the index
                args: list = [f"%{w}%" for w in long_]
                rest = short + [w for w in long_ if "_" in w or "%" in w]  # LIKE wildcards: checked exactly too
            else:
                sql, args, rest = "SELECT path, dir, size, mtime, attrs FROM f WHERE 1", [], words
            for w in rest:
                sql += " AND instr(f.folded, ?) > 0"
                args.append(w)
            if root:
                pre = root.rstrip("\\/") + SEP
                sql += " AND (f.path = ? OR substr(f.path, 1, ?) = ?)"
                args += [root, len(pre), pre]
            return db.execute(sql + " LIMIT ?", (*args, limit)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []



def _score(path: str, words: list[str], want_dir: bool | None, is_dir: bool, mtime: float) -> float:
    base = fold(os.path.basename(path.rstrip("\\/")))
    q = " ".join(words)
    s = 0.0
    if base == q or os.path.splitext(base)[0] == q:
        s += 60
    elif base.startswith(words[0]):
        s += 30
    s += 12 * sum(w in base for w in words)  # the words in the NAME, not only in the folders above it
    if path.startswith(HOME + SEP) or path.startswith(HOME + "/"):
        s += 15
    if NOISE.search(path + SEP):
        s -= 40
    s -= 1.5 * (path.count("/") + path.count("\\"))
    s += max(0.0, 12 - (time.time() - mtime) / 86400 / 7)  # touched lately
    if want_dir is not None and want_dir != is_dir:
        s -= 100  # he asked for a folder (or a file): the other kind only if nothing else matches
    return s


class NotReady(Exception):
    """The very first index is still being built (the caller falls back to a bounded walk)."""


FIRST_WAIT_S = 15.0  # the very first search waits this long for the index, then the bounded walk answers


def _ensure_index() -> None:
    if index_age() < float("inf"):
        refresh()  # throttled inside: a thread, never this one
        return
    refresh(force=True)  # the very first search starts it (once) and waits a little for it
    t0 = time.monotonic()
    while index_age() == float("inf"):
        if time.monotonic() - t0 > FIRST_WAIT_S or not _building:
            raise NotReady("el índice de archivos aún se está creando")
        time.sleep(0.2)


def nombres(consulta: str, tipo: str = "", en: str = "", limite: int = 15) -> list[dict]:
    """[{ruta, tipo, tam, mod}] for files/folders whose path has every word of the query."""
    words = [fold(w) for w in re.findall(r"[\w.\-]+", consulta or "") if w.strip(".-")]
    if not words:
        return []
    _ensure_index()
    root = os.path.abspath(os.path.expanduser(en)) if en else ""
    cands: list[tuple] = []  # (path, is_dir, size, mtime) — size/mtime None: stat it
    if _plocate_mode():
        hits = _plocate(INDEX, words, 3000)
        if len(hits) < 5:
            hits += [h for h in _plocate(SYSTEM_INDEX, words, 400, accents=False) if not h.startswith(HOME + "/")]
        if root:
            hits = [h for h in hits if h == root or h.startswith(root.rstrip("/") + "/")]
        for h in dict.fromkeys(hits):
            if not all(w in fold(h) for w in words):
                continue
            try:
                st = os.stat(h)
            except OSError:
                continue  # gone since the index was built
            cands.append((h, os.path.isdir(h), st.st_size, st.st_mtime))
    else:
        cands = [(p, bool(d), sz, mt) for p, d, sz, mt, _a in _own(words, 5000, root)]
    want = {"carpeta": True, "archivo": False}.get(fold(tipo), None)
    ranked = sorted(((_score(p, words, want, d, mt), p, d, sz, mt) for p, d, sz, mt in cands), reverse=True)
    out = []
    for _sc, p, d, sz, mt in ranked:
        if len(out) >= max(1, limite):
            break
        if not os.path.lexists(p):  # gone since the index was built (lexists: never opens a cloud file)
            continue
        out.append({"ruta": p, "tipo": "carpeta" if d else "archivo", "tam": 0 if d else sz,
                    "mod": time.strftime("%d/%m/%Y %H:%M", time.localtime(mt))})
    return out


def _rg(texto: str, root: str, limite: int) -> list[dict] | None:
    """ripgrep, if installed: None = not available."""
    if not shutil.which("rg"):
        return None
    cmd = ["rg", "-i", "-F", "--max-count", "1", "-n", "--no-heading", "--max-filesize", "5M", "--max-columns",
           "200", texto, root]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=12, encoding="utf-8", errors="replace")
        lines = r.stdout.splitlines()
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        lines = (out.decode(errors="ignore") if isinstance(out, bytes) else out).splitlines()
    except OSError:
        return None
    res = []
    for ln in lines:
        m = re.match(r"^((?:[A-Za-z]:)?.*?):(\d+):(.*)$", ln)
        if m:
            res.append({"ruta": m.group(1), "linea": int(m.group(2)), "texto": m.group(3).strip()[:160]})
    return res


def _scan(texto: str, root: str, limite: int, budget_s: float = 8.0) -> list[dict]:
    """No ripgrep: the indexed text files under root (shallow and recent first), never a cloud-only one."""
    _ensure_index()
    pre = root.rstrip("\\/") + SEP
    try:
        db = sqlite3.connect(f"file:{OWN_INDEX}?mode=ro", uri=True, timeout=2)
        try:
            files = db.execute("SELECT path, attrs FROM f WHERE dir = 0 AND size <= 5000000 AND "
                               "substr(path, 1, ?) = ? ORDER BY mtime DESC LIMIT 20000", (len(pre), pre)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []
    want = texto.lower()
    res, t0 = [], time.monotonic()
    files = [(p, a) for p, a in files if os.path.splitext(p)[1].lower() in TEXT_EXT and not (a or 0) & CLOUD]
    files.sort(key=lambda x: (bool(NOISE.search(x[0] + SEP)), x[0].count(SEP)))
    for p, _a in files:
        if time.monotonic() - t0 > budget_s or len(res) >= limite:
            break
        try:
            with open(p, encoding="utf-8", errors="ignore") as fh:
                for i, line in enumerate(fh, 1):
                    if want in line.lower():
                        res.append({"ruta": p, "linea": i, "texto": line.strip()[:160]})
                        break
        except OSError:
            continue
    return res


def contenido(texto: str, en: str = "~", limite: int = 15) -> list[dict]:
    """[{ruta, linea, texto}]: files under `en` whose content has the text (case-insensitive)."""
    root = os.path.abspath(os.path.expanduser(en or "~"))
    if not texto or not os.path.isdir(root):
        return []
    res = _rg(texto, root, limite)
    if res is None:
        res = _scan(texto, root, limite)
    res.sort(key=lambda x: (bool(NOISE.search(x["ruta"] + SEP)), x["ruta"].count("/") + x["ruta"].count("\\")))
    return res[:limite]


def path_of(line: str) -> str:
    """The path of one result line («/ruta  (12 KB, mod …)» or «/ruta:3: texto»)."""
    ln = (line or "").strip()
    return ln.split(INFO + "(", 1)[0].strip()


def _size(n: float) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def texto(consulta: str = "", tipo: str = "", en: str = "", contiene: str = "", limite: int = 15) -> str:
    """The tool's answer, short: one line per hit. Raises NotReady while the very first index is being built."""
    return resultado(consulta, tipo, en, contiene, limite)[0]


def resultado(consulta: str = "", tipo: str = "", en: str = "", contiene: str = "",
              limite: int = 15) -> tuple[str, bool]:
    """(answer, found anything)."""
    t0 = time.monotonic()
    if contiene:
        hits = contenido(contiene, en or "~", limite)
        if consulta:
            words = [fold(w) for w in consulta.split()]
            hits = [h for h in hits if all(w in fold(h["ruta"]) for w in words)]
        if not hits:
            return f"Ningún archivo contiene «{contiene}» en {en or '~'}.", False
        rows = [f"{h['ruta']}:{h['linea']}: {h['texto']}" for h in hits]
    else:
        hits = nombres(consulta, tipo, en, limite)
        if not hits:
            return (f"No encontré «{consulta}»" + (f" en {en}" if en else "") +
                    ". Prueba con menos palabras o parte del nombre."), False
        # the path first, then two spaces and what it is (memory and the banco read the path before «  (»)
        rows = [f"{h['ruta']}{INFO}(" + (f"{_size(h['tam'])}, " if h["tipo"] == "archivo" else "carpeta, ")
                + f"mod {h['mod']})" for h in hits]
    ms = int((time.monotonic() - t0) * 1000)
    return f"{len(rows)} resultado(s):\n" + "\n".join(rows) + f"\n({ms} ms)", True


if __name__ == "__main__":
    if sys.argv[1:2] == ["indexar"]:
        t = time.monotonic()
        refresh(force=True, wait=True)
        f = _index_file()
        print(f"índice: {f} ({f.stat().st_size // 1024} KB, {time.monotonic() - t:.1f} s)")
    else:
        print(texto(" ".join(sys.argv[1:])))
