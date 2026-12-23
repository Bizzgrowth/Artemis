"""Aura's event store: every event in one SQLite database (WAL + FTS5), never compacted, never deleted.

~/.local/share/aura/aura.db (AURA_DB overrides). Stdlib only: runs under /usr/bin/python3 (the GUI).

Writing costs microseconds on the caller (GTK thread, task threads): `event()` assigns the id, notifies the
in-process listeners at once (the "semáforo": nothing waits for the disk to know a state changed) and queues
the row; ONE writer thread commits batches. Reads use their own read-only connections (WAL: never blocked).

    store.event(kind, data=None, text=None, task=None) -> int
        kinds: utterance, route, task_state, tool, say, llm_call, stt_cloud, confirm, mode, correction,
               improvement, error, startup (any other short word works too)
    store.task_state(task, state, **fields)   states: queued running waiting paused cancelled done failed
    store.tool(task, name, args, res, ms=None)            a tool call and its result
    store.llm_call(task, model, usage, ms=None, cost=None, tools=False)   tokens per call (cache hits too)
    store.subscribe(fn, kinds=None)  fn(ev: dict) is called in the caller's thread, right away
    store.live()                     tasks/sub-agents not ended yet (this process), oldest first
    store.recent(kind=None, task=None, limit=50), store.search(text, limit=20), store.query(sql, params=())
    store.kv_get(key) / store.kv_set(key, value), store.call(fn) -> Future (fn(conn) in the writer thread)

Task ids from the scheduler ("t3") restart every run, so the store qualifies them with the run's session
number: "t3" -> "17:t3". Ids that already contain ":" (e.g. "mejora:4") are kept as they are.

Privacy and size: values that look like keys/tokens (and the values of *_KEY/*_TOKEN/*_SECRET variables in
the environment, plus any registered with add_secrets) are replaced by «‹secreto›»; one-time codes read from the
mail (add_codes) by «••••••»; bytes (audio) are never
stored; long texts are cut (head + tail) with the full length noted in data["_len"].

Developer CLI (read-only):
    python3 store.py sql "SELECT kind, count(*) FROM events GROUP BY 1"
    python3 store.py tail [kind] [-n 30]      python3 store.py task <id>      python3 store.py search <text>
    python3 store.py stats                    python3 store.py tasks [-n 20]  python3 store.py mejoras
    python3 store.py lugares [-n 30]          python3 store.py recetas [-n 30]   (memory.py: places, recipes)
Views for SQL: v_events, v_tools, v_llm, v_cost_daily, v_tasks. Tables: places, recipes (memory.py).
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from concurrent.futures import Future
from pathlib import Path

import rutas  # noqa: E402

DB_PATH = Path(os.environ.get("AURA_DB") or rutas.data("aura.db"))
SCHEMA_VERSION = 3
TEXT_MAX = 4000  # event text kept whole up to this; longer: head + tail
TEXT_HEAD, TEXT_TAIL = 2500, 1000
DATA_STR_MAX = 2000  # each string inside data
TOOL_TEXT_MAX = 2000  # tool results: head 1400 + tail 500 (full length in data["_len"])
ENDED = ("done", "cancelled", "failed", "timed_out")  # timed_out: rutinas.py (MOTOR, coordinated)
STATES = ("queued", "running", "waiting", "paused", "cancelled", "done", "failed")

# ------------------------------------------------------------------ schema

MIGRATIONS: list[str] = [
    # v1
    """
    CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS events(
        id INTEGER PRIMARY KEY, ts REAL NOT NULL, session INTEGER, kind TEXT NOT NULL, task TEXT,
        text TEXT, data TEXT);
    CREATE INDEX IF NOT EXISTS ev_ts ON events(ts);
    CREATE INDEX IF NOT EXISTS ev_kind_ts ON events(kind, ts);
    CREATE INDEX IF NOT EXISTS ev_task_ts ON events(task, ts);
    CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
        text, content='events', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
    CREATE TRIGGER IF NOT EXISTS events_ai AFTER INSERT ON events WHEN new.text IS NOT NULL BEGIN
        INSERT INTO events_fts(rowid, text) VALUES (new.id, new.text);
    END;

    CREATE TABLE IF NOT EXISTS tasks(
        key TEXT PRIMARY KEY, session INTEGER, id TEXT, text TEXT, source TEXT, state TEXT,
        created REAL, started REAL, ended REAL, updated REAL, result TEXT, last TEXT,
        steps INTEGER DEFAULT 0, llm_calls INTEGER DEFAULT 0, tokens_in INTEGER DEFAULT 0,
        tokens_out INTEGER DEFAULT 0, tokens_hit INTEGER DEFAULT 0, cost REAL DEFAULT 0, data TEXT);
    CREATE INDEX IF NOT EXISTS tasks_created ON tasks(created);
    CREATE INDEX IF NOT EXISTS tasks_state ON tasks(state, updated);

    CREATE TABLE IF NOT EXISTS memories(
        id INTEGER PRIMARY KEY, ts REAL, kind TEXT, text TEXT NOT NULL, norm TEXT UNIQUE, source TEXT,
        active INTEGER DEFAULT 1, hits INTEGER DEFAULT 1, last_seen REAL, data TEXT);
    CREATE INDEX IF NOT EXISTS mem_kind ON memories(kind, active);
    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
        text, content='memories', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
    CREATE VIRTUAL TABLE IF NOT EXISTS memories_tri USING fts5(
        text, content='memories', content_rowid='id', tokenize='trigram remove_diacritics 1');
    CREATE TRIGGER IF NOT EXISTS mem_ai AFTER INSERT ON memories BEGIN
        INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text);
        INSERT INTO memories_tri(rowid, text) VALUES (new.id, new.text);
    END;
    CREATE TRIGGER IF NOT EXISTS mem_au AFTER UPDATE OF text ON memories BEGIN
        INSERT INTO memories_fts(memories_fts, rowid, text) VALUES ('delete', old.id, old.text);
        INSERT INTO memories_tri(memories_tri, rowid, text) VALUES ('delete', old.id, old.text);
        INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text);
        INSERT INTO memories_tri(rowid, text) VALUES (new.id, new.text);
    END;

    CREATE TABLE IF NOT EXISTS vectors(
        id INTEGER PRIMARY KEY, src TEXT NOT NULL, ref TEXT NOT NULL, model TEXT, dim INTEGER, emb BLOB,
        ts REAL, UNIQUE(src, ref, model));

    CREATE TABLE IF NOT EXISTS blobs(sha TEXT PRIMARY KEY, size INTEGER, data BLOB);
    CREATE TABLE IF NOT EXISTS file_versions(
        id INTEGER PRIMARY KEY, ts REAL, improvement INTEGER, phase TEXT, path TEXT, sha TEXT);
    CREATE INDEX IF NOT EXISTS fv_imp ON file_versions(improvement, phase);
    CREATE INDEX IF NOT EXISTS fv_path ON file_versions(path, ts);

    CREATE TABLE IF NOT EXISTS improvements(
        id INTEGER PRIMARY KEY, ts REAL, reason TEXT, brief TEXT, state TEXT, provider TEXT, model TEXT,
        pid INTEGER, session_id TEXT, started REAL, ended REAL, result TEXT, cost_usd REAL, usage TEXT,
        changed TEXT, checks TEXT, error TEXT, data TEXT);

    CREATE VIEW IF NOT EXISTS v_events AS
        SELECT id, datetime(ts, 'unixepoch', 'localtime') AS time, kind, task, substr(text, 1, 160) AS text, data
        FROM events;
    CREATE VIEW IF NOT EXISTS v_tools AS
        SELECT id, datetime(ts, 'unixepoch', 'localtime') AS time, task, json_extract(data, '$.name') AS tool,
               json_extract(data, '$.target') AS target, json_extract(data, '$.ok') AS ok,
               json_extract(data, '$.ms') AS ms, substr(text, 1, 200) AS text
        FROM events WHERE kind = 'tool';
    CREATE VIEW IF NOT EXISTS v_llm AS
        SELECT id, datetime(ts, 'unixepoch', 'localtime') AS time, task, json_extract(data, '$.model') AS model,
               json_extract(data, '$.in') AS tin, json_extract(data, '$.out') AS tout,
               json_extract(data, '$.hit') AS hit, json_extract(data, '$.miss') AS miss,
               json_extract(data, '$.ms') AS ms, json_extract(data, '$.cost') AS cost
        FROM events WHERE kind = 'llm_call';
    CREATE VIEW IF NOT EXISTS v_cost_daily AS
        SELECT date(ts, 'unixepoch', 'localtime') AS day, json_extract(data, '$.model') AS model,
               count(*) AS calls, sum(json_extract(data, '$.in')) AS tin, sum(json_extract(data, '$.out')) AS tout,
               sum(json_extract(data, '$.hit')) AS hit, round(sum(coalesce(json_extract(data, '$.cost'), 0)), 5)
               AS cost
        FROM events WHERE kind = 'llm_call' GROUP BY 1, 2;
    CREATE VIEW IF NOT EXISTS v_tasks AS
        SELECT key, datetime(created, 'unixepoch', 'localtime') AS time, state, substr(text, 1, 80) AS text,
               round(coalesce(ended, updated) - created, 1) AS secs, steps, llm_calls, tokens_in, tokens_out,
               cost, substr(result, 1, 120) AS result
        FROM tasks;
    """,
    # 2: background coding jobs share the improvements table: job = mejora (Aura's own code) | encargo (any folder)
    """
    ALTER TABLE improvements ADD COLUMN job TEXT DEFAULT 'mejora';
    ALTER TABLE improvements ADD COLUMN cwd TEXT;
    ALTER TABLE improvements ADD COLUMN kind TEXT;
    ALTER TABLE improvements ADD COLUMN effort TEXT;
    CREATE INDEX IF NOT EXISTS imp_job ON improvements(job, id);
    """,
    # 3: memory that makes her faster (memory.py): places she found or opened, recipes (tool sequences that
    # worked for a request). Lessons are memories of kind 'lesson' (no new table). Rows are never deleted:
    # «olvidar» / a stale place / a wrong recipe only set active = 0.
    """
    CREATE TABLE IF NOT EXISTS places(
        id INTEGER PRIMARY KEY, ts REAL, kind TEXT, target TEXT NOT NULL, tnorm TEXT, names TEXT, tool TEXT,
        args TEXT, uses INTEGER DEFAULT 1, last_used REAL, missing INTEGER DEFAULT 0, active INTEGER DEFAULT 1,
        source TEXT, data TEXT, UNIQUE(kind, tnorm));
    CREATE INDEX IF NOT EXISTS places_active ON places(active, last_used);
    CREATE VIRTUAL TABLE IF NOT EXISTS places_fts USING fts5(
        names, target, content='places', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
    CREATE TRIGGER IF NOT EXISTS places_ai AFTER INSERT ON places BEGIN
        INSERT INTO places_fts(rowid, names, target) VALUES (new.id, new.names, new.target);
    END;
    CREATE TRIGGER IF NOT EXISTS places_au AFTER UPDATE OF names, target ON places BEGIN
        INSERT INTO places_fts(places_fts, rowid, names, target) VALUES ('delete', old.id, old.names, old.target);
        INSERT INTO places_fts(rowid, names, target) VALUES (new.id, new.names, new.target);
    END;

    CREATE TABLE IF NOT EXISTS recipes(
        id INTEGER PRIMARY KEY, ts REAL, request TEXT, tmpl TEXT UNIQUE, slots TEXT, steps TEXT, answer TEXT,
        task TEXT, llm_calls INTEGER DEFAULT 0, ok INTEGER DEFAULT 1, fails INTEGER DEFAULT 0,
        replay INTEGER DEFAULT 1, replays INTEGER DEFAULT 0, hints INTEGER DEFAULT 0, saved_calls INTEGER DEFAULT 0,
        last_used REAL, active INTEGER DEFAULT 1, data TEXT);
    CREATE INDEX IF NOT EXISTS recipes_task ON recipes(task);
    CREATE VIRTUAL TABLE IF NOT EXISTS recipes_fts USING fts5(
        request, content='recipes', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
    CREATE TRIGGER IF NOT EXISTS recipes_ai AFTER INSERT ON recipes BEGIN
        INSERT INTO recipes_fts(rowid, request) VALUES (new.id, new.request);
    END;
    CREATE TRIGGER IF NOT EXISTS recipes_au AFTER UPDATE OF request ON recipes BEGIN
        INSERT INTO recipes_fts(recipes_fts, rowid, request) VALUES ('delete', old.id, old.request);
        INSERT INTO recipes_fts(rowid, request) VALUES (new.id, new.request);
    END;
    """,
]

# ------------------------------------------------------------------ redaction

_SECRET_RES = [
    re.compile(r"sk-(?:ant-|proj-|or-v1-)?[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat|glpat|xox[abpsr]|hf|pk|rk)_[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),  # JWT
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]{12,}"),
    re.compile(r"(?i)\b([A-Z0-9_]*(?:API[_-]?KEY|TOKEN|SECRET|PASSWORD|PASSWD|CLAVE)[A-Z0-9_]*)(\s*[=:]\s*)"
               r"[\"']?[^\s\"']{6,}"),
    # long high-entropy strings: upper + lower + digit, >= 32 chars (hex hashes and paths do not match)
    re.compile(r"\b(?=[A-Za-z0-9_\-]*[A-Z])(?=[A-Za-z0-9_\-]*[a-z])(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{32,}\b"),
]
_SECRET_KEYS = re.compile(r"(?i)(api[_-]?key|token|secret|password|passwd|authorization|cookie|credential)")
_AUDIO_KEYS = re.compile(r"(?i)^(audio|pcm|wav|samples|frames|image|jpeg|png|screenshot)$")
_secrets: set[str] = set()


def add_secrets(values) -> None:
    """Exact values that must never be stored (e.g. the keys the GUI loaded from .env)."""
    for v in values or ():
        if isinstance(v, str) and len(v) >= 8:
            _secrets.add(v)


add_secrets(v for k, v in os.environ.items() if _SECRET_KEYS.search(k))


CODE_MASK = "••••••"
_codes: dict[str, float] = {}  # one-time codes Aura read from the mail (conectores codigo) -> when


def add_codes(values) -> None:
    """One-time verification codes Aura read from the mail to type them herself: never stored, logged, remembered
    or shown; «••••••» instead (redact, clean, mask_codes). Kept for the life of the process (the newest 50)."""
    for v in values or ():
        v = str(v or "").strip()
        if len(v) >= 4:
            _codes[v] = time.time()
    while len(_codes) > 50:
        _codes.pop(next(iter(_codes)), None)


def mask_codes(obj):
    """obj (a text, or dicts/lists of texts) with every registered code as «••••••» (only whole tokens)."""
    if not _codes or obj is None:
        return obj
    if isinstance(obj, str):
        for v in sorted(_codes, key=len, reverse=True):
            if v in obj:
                obj = re.sub(rf"(?<![0-9A-Za-z]){re.escape(v)}(?![0-9A-Za-z])", CODE_MASK, obj)
        return obj
    if isinstance(obj, dict):
        return {k: mask_codes(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return type(obj)(mask_codes(v) for v in obj)
    return obj


def redact(s: str) -> str:
    if not s:
        return s
    s = mask_codes(s)
    for v in _secrets:
        if v in s:
            s = s.replace(v, "‹secreto›")
    for rx in _SECRET_RES:
        if rx.groups >= 2:
            s = rx.sub(lambda m: f"{m.group(1)}{m.group(2)}‹secreto›", s)
        else:
            s = rx.sub("‹secreto›", s)
    return s


<<<<<<< nuestro
=======
def olvidar(value: str) -> None:
    """A password he dictated: never stored from now on, and taken out of the last day's log (events, tasks)."""
    value = (value or "").strip()
    if len(value) < 5:  # «1234» would mask half the log
        return
    _secrets.add(value)
    _S.olvidar(value)


def _forget(con, value: str) -> None:
    """Writer thread. The search index is fed by hand: it only follows inserts."""
    mark, since = "‹secreto›", time.time() - 86400
    js = json.dumps(value, ensure_ascii=False)[1:-1]
    for i, text, data in con.execute(
            "SELECT id, text, data FROM events WHERE ts > ? AND (instr(coalesce(text,''), ?) OR instr(coalesce(data,''), ?))",
            (since, value, js)).fetchall():
        if text and value in text:
            con.execute("INSERT INTO events_fts(events_fts, rowid, text) VALUES ('delete', ?, ?)", (i, text))
            text = text.replace(value, mark)
            con.execute("INSERT INTO events_fts(rowid, text) VALUES (?, ?)", (i, text))
        con.execute("UPDATE events SET text = ?, data = ? WHERE id = ?",
                    (text, data.replace(js, mark) if data else data, i))
    for col in ("text", "result", "last"):
        con.execute(f"UPDATE tasks SET {col} = replace({col}, ?, ?) WHERE updated > ? AND instr(coalesce({col},''), ?)",
                    (value, mark, since, value))
    # data JSON of tasks, if any
    con.execute("UPDATE tasks SET data = replace(data, ?, ?) WHERE updated > ? AND instr(coalesce(data,''), ?)",
                (js, mark, since, js))


PRIVADO = "(ventana privada: no se guarda)"


def _privar(con, key: str, dichos: list[str]) -> None:
    """Writer thread. A task that turned out to work in a private window: what was already written of it (his words, her
    answers, the task itself) keeps when it happened, not what it said."""
    since = time.time() - 6 * 3600
    for i, text, data in con.execute(
            "SELECT id, text, data FROM events WHERE ts > ? AND kind != 'tool' AND (task = ?"
            + " OR instr(coalesce(text,''), ?) OR instr(coalesce(data,''), ?)" * len(dichos) + ")",
            (since, key, *[v for d in dichos for v in (d, json.dumps(d, ensure_ascii=False)[1:-1])])).fetchall():
        if text:
            con.execute("INSERT INTO events_fts(events_fts, rowid, text) VALUES ('delete', ?, ?)", (i, text))
            con.execute("INSERT INTO events_fts(rowid, text) VALUES (?, ?)", (i, PRIVADO))
        con.execute("UPDATE events SET text = ?, data = ? WHERE id = ?", (PRIVADO if text else text, _sin_textos(data), i))
    con.execute("UPDATE tasks SET text = ?, result = CASE WHEN result IS NULL THEN NULL ELSE ? END, last = NULL, data = NULL "
                "WHERE key = ?", (PRIVADO, PRIVADO, key))


def _sin_textos(data):
    """Only numbers and yes/no of an event's data (it can be a dict or its JSON)."""
    d = data
    if isinstance(data, str):
        try:
            d = json.loads(data)
        except ValueError:
            return None
    if not isinstance(d, dict):
        return None
    d = {k: v for k, v in d.items() if isinstance(v, (bool, int, float))}
    return json.dumps(d) if isinstance(data, str) else d


def clave_dicha(text: str) -> str | None:
    """A password said aloud, by its shape alone, in any language: one word with letters, digits and a symbol
    («Ab@123x»), that is not an address, a tag, a shortcut or a quantity."""
    for w in (text or "").split():
        v = w.strip("\"'«»“”(),;:.").rstrip("!?") if not re.search(r"[@#$&*!?^~]\w", w[1:]) else w.strip("\"'«»“”(),;:.")
        if len(v) >= 6 and re.search(r"[^\W\d_]", v) and re.search(r"\d", v) and re.search(r"[@#$&*!?^~]", v[1:]) \
                and "/" not in v and not re.fullmatch(r"[^@]+@[\w\-]+(\.[\w\-]+)+", v) and not re.fullmatch(r"\d[\d.,]*\W+\w*", v):
            return v
    return None


>>>>>>> linux
def _cut(s: str, limit: int, head: int, tail: int) -> tuple[str, int | None]:
    if len(s) <= limit:
        return s, None
    return f"{s[:head]}\n…[{len(s) - head - tail} caracteres omitidos de {len(s)}]…\n{s[-tail:]}", len(s)


def clean(obj, depth: int = 0, key: str = ""):
    """JSON-safe, redacted, bounded copy of data (bytes/audio never stored)."""
    if key and _SECRET_KEYS.search(key) and not isinstance(obj, (int, float, bool)) and obj is not None:
        return "‹secreto›"
    if isinstance(obj, (bytes, bytearray, memoryview)):
        return f"<{len(obj)} bytes omitidos>"
    if key and _AUDIO_KEYS.match(key) and not isinstance(obj, (str, int, float, bool)) and obj is not None:
        return "<omitido>"
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, str):
        s, n = _cut(redact(obj), DATA_STR_MAX, DATA_STR_MAX - 400, 300)
        return s
    if depth > 6:
        return str(obj)[:200]
    if isinstance(obj, dict):
        out = {}
        for i, (k, v) in enumerate(obj.items()):
            if i >= 60:
                out["_more"] = len(obj) - 60
                break
            out[str(k)] = clean(v, depth + 1, str(k))
        return out
    if isinstance(obj, (list, tuple, set, frozenset)):
        items = list(obj)
        out = [clean(v, depth + 1) for v in items[:60]]
        if len(items) > 60:
            out.append(f"…+{len(items) - 60}")
        return out
    if hasattr(obj, "shape") and hasattr(obj, "dtype"):  # numpy arrays (audio, vectors)
        return f"<array {getattr(obj, 'shape', '')}>"
    return redact(str(obj))[:500]


def norm(s: str) -> str:
    """Lowercase, no accents, single spaces (for dedup and loose matching)."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^\w\s]", " ", s).split())


STOP = set("""a al algo ante con contra de del desde el ella ellas ellos en entre era es esa ese eso esta este esto
fue ha hay la las le les lo los me mi mis muy nos o os para pero por que qué se si sin sobre su sus te tu tus un
una uno unos unas y ya yo the of to and in is it for on""".split())


def fts_query(text: str, prefix: bool = True, max_terms: int = 12) -> str:
    """A safe FTS5 MATCH string from free text: OR of the meaningful words (prefix match for long ones)."""
    terms = []
    for w in norm(text).split():
        if w in STOP or len(w) < 2:
            continue
        t = f'"{w}"' + ("*" if prefix and len(w) >= 4 else "")
        if t not in terms:
            terms.append(t)
        if len(terms) >= max_terms:
            break
    return " OR ".join(terms)


# ------------------------------------------------------------------ the store


class _Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.privadas: dict[str, list[str]] = {}  # tasks that touched a private window -> how he asked for them
        self.q: "queue.SimpleQueue" = queue.SimpleQueue()
        self.lock = threading.Lock()
        self.cond = threading.Condition()
        self.ready = False
        self.session = 0
        self.next_id = 0
        self.seq = 0  # items queued (events, task rows, kv, fn)
        self.done = 0  # items committed
        self.thread: threading.Thread | None = None
        self.local = threading.local()
        self.listeners: list[tuple[object, set | None]] = []
        self.live: dict[str, dict] = {}
        self.ended: list[dict] = []
        self.errors = 0

    # ---------------------------------------------------------- setup
    def ensure(self) -> None:
        if self.ready:
            return
        with self.lock:
            if self.ready:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            old_umask = os.umask(0o077)  # what the user says is private: the db (and -wal/-shm) only for him
            try:
                con = sqlite3.connect(str(self.path), timeout=10, isolation_level=None)
            finally:
                os.umask(old_umask)
            try:
                con.execute("PRAGMA journal_mode=WAL")
                con.execute("PRAGMA synchronous=NORMAL")
                migrate(con)
                con.execute("BEGIN IMMEDIATE")
                row = con.execute("SELECT value FROM meta WHERE key='session'").fetchone()
                self.session = int(row[0]) + 1 if row else 1
                con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('session', ?)", (str(self.session),))
                con.execute("COMMIT")
                self.next_id = con.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]
            finally:
                con.close()
            for f in self.path.parent.glob(self.path.name + "*") if sys.platform != "win32" else ():
                try:  # Windows: no mode bits; %LOCALAPPDATA% is already this user's only (its ACL)
                    os.chmod(f, 0o600)
                except OSError:
                    pass
            self.thread = threading.Thread(target=self._writer, name="aura-store", daemon=True)
            self.thread.start()
            atexit.register(self.close)
            self.ready = True

    def tkey(self, task) -> str | None:
        if task is None or task == "":
            return None
        task = str(task)
        return task if ":" in task else f"{self.session}:{task}"

    # ---------------------------------------------------------- writes (any thread, microseconds)
    def event(self, kind: str, data=None, text=None, task=None) -> int:
        self.ensure()
        ts = time.time()
        key = self.tkey(task)
        if data is not None and isinstance(data, dict):
            data = dict(data)  # the caller may keep changing its dict
        if self.privadas and kind != "tool" and (key in self.privadas or any(
                d in (text or "") for ds in self.privadas.values() for d in ds)):
            text, data = PRIVADO if text else text, _sin_textos(data)
        with self.lock:
            self.next_id += 1
            eid = self.next_id
            self.seq += 1
            self.q.put(("ev", eid, ts, kind, key, text, data))
        if self.listeners:
            self._notify({"id": eid, "ts": ts, "kind": kind, "task": key, "text": text, "data": data})
        return eid

<<<<<<< nuestro
=======
    def olvidar(self, value: str) -> None:
        self.ensure()
        with self.lock:
            self.seq += 1
            self.q.put(("olvidar", value))

    def privada(self, task) -> None:
        """This task works in a private window: nothing of what was or will be said in it stays."""
        key = self.tkey(task)
        if key is None or key in self.privadas:
            return
        row = self.live.get(key) or {}
        dichos = [t for t in [(row.get("text") or "").strip()] if len(t) >= 6]
        self.privadas[key] = dichos
        for k in ("text", "last", "result"):
            if row.get(k):
                row[k] = PRIVADO
        while len(self.privadas) > 30:
            self.privadas.pop(next(iter(self.privadas)))
        self._put(("privada", key, dichos))

>>>>>>> linux
    def task_state(self, task, state: str, **fields) -> int:
        self.ensure()
        key = self.tkey(task)
        if key in self.privadas:
            fields = {k: PRIVADO if k in ("text", "last", "result") and v else v for k, v in fields.items() if k != "data"}
        ts = time.time()
        with self.lock:
            row = self.live.get(key) or {"task": key, "since": ts, "created": ts}
            row.update({k: v for k, v in fields.items() if k in ("text", "source", "last", "kind", "result")})
            row["state"], row["updated"] = state, ts
            if state in ENDED:
                self.live.pop(key, None)
                self.ended.append(row)
                del self.ended[:-20]
            else:
                self.live[key] = row
        self._put(("task", key, state, dict(fields), ts))
        text = fields.get("text") or row.get("text") or ""
        return self.event("task_state", {"state": state, **{k: v for k, v in fields.items() if k != "text"}},
                          f"{state}: {text}" if text else state, task=key)

    def call(self, fn) -> Future:
        """Run fn(conn) in the writer thread (inside its transaction). The Future gets its return value."""
        self.ensure()
        fut: Future = Future()
        self._put(("fn", fn, fut))
        return fut

    def kv_set(self, key: str, value) -> None:
        self.ensure()
        self._put(("kv", key, json.dumps(clean(value), ensure_ascii=False)))

    def _put(self, item) -> None:
        with self.lock:
            self.seq += 1
            self.q.put(item)

    def _notify(self, ev: dict) -> None:
        for fn, kinds in list(self.listeners):
            if kinds is None or ev["kind"] in kinds:
                try:
                    fn(ev)
                except Exception as exc:  # noqa: BLE001
                    print(f"[store] listener {fn}: {exc}", file=sys.stderr)

    # ---------------------------------------------------------- the writer thread
    def _writer(self) -> None:
        con = sqlite3.connect(str(self.path), timeout=30, isolation_level=None, check_same_thread=False)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        con.execute("PRAGMA busy_timeout=10000")
        self.wcon = con
        while True:
            batch = [self.q.get()]
            try:
                while len(batch) < 500:
                    batch.append(self.q.get_nowait())
            except queue.Empty:
                pass
            stop = any(item[0] == "stop" for item in batch)
            try:
                con.execute("BEGIN")
                for item in batch:
                    self._apply(con, item)
                con.execute("COMMIT")
            except Exception as exc:  # noqa: BLE001  a bad item must not lose the others
                try:
                    con.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                print(f"[store] batch failed ({exc}); retrying one by one", file=sys.stderr)
                for item in batch:
                    try:
                        con.execute("BEGIN")
                        self._apply(con, item)
                        con.execute("COMMIT")
                    except Exception as exc2:  # noqa: BLE001
                        self.errors += 1
                        try:
                            con.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                        print(f"[store] dropped {item[0]}: {exc2}", file=sys.stderr)
                        if item[0] == "fn" and not item[2].done():
                            item[2].set_exception(exc2)
            with self.cond:
                self.done += sum(1 for item in batch if item[0] != "stop")
                self.cond.notify_all()
            for item in batch:  # futures resolve after COMMIT: readers see the rows
                if item[0] == "fn" and not item[2].done() and hasattr(item[2], "_aura_value"):
                    item[2].set_result(item[2]._aura_value)
            if stop:
                con.close()
                return

    def _apply(self, con: sqlite3.Connection, item) -> None:
        typ = item[0]
<<<<<<< nuestro
        if typ == "ev":
=======
        if typ == "privada":
            _privar(con, *item[1:])
            return
        if typ == "olvidar":
            _forget(con, item[1])
        elif typ == "ev":
>>>>>>> linux
            _t, eid, ts, kind, key, text, data = item
            dj = None
            if text is not None:
                text, full = _cut(redact(str(text)), TEXT_MAX, TEXT_HEAD, TEXT_TAIL)
                if full:
                    data = dict(data or {}) if isinstance(data, dict) or data is None else {"value": data}
                    data["_len"] = full
            if data is not None:
                dj = json.dumps(clean(data), ensure_ascii=False, separators=(",", ":"))
            try:
                con.execute("INSERT INTO events(id, ts, session, kind, task, text, data) VALUES (?,?,?,?,?,?,?)",
                            (eid, ts, self.session, kind, key, text, dj))
            except sqlite3.IntegrityError:  # another writer took this id: keep the row anyway
                con.execute("INSERT INTO events(ts, session, kind, task, text, data) VALUES (?,?,?,?,?,?)",
                            (ts, self.session, kind, key, text, dj))
            if key and kind == "llm_call" and isinstance(data, dict):
                con.execute("UPDATE tasks SET llm_calls = llm_calls + 1, tokens_in = tokens_in + ?, "
                            "tokens_out = tokens_out + ?, tokens_hit = tokens_hit + ?, cost = cost + ? WHERE key = ?",
                            (int(data.get("in") or 0), int(data.get("out") or 0), int(data.get("hit") or 0),
                             float(data.get("cost") or 0), key))
            elif key and kind == "tool":
                con.execute("UPDATE tasks SET steps = steps + 1, last = ?, updated = ? WHERE key = ?",
                            ((text or "")[:200], ts, key))
        elif typ == "task":
            _t, key, state, f, ts = item
            sess, _, tid = key.partition(":")
            extra = {k: v for k, v in f.items() if k not in ("text", "source", "result", "last")}
            con.execute(
                """INSERT INTO tasks(key, session, id, text, source, state, created, started, ended, updated, result,
                                     last, data)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET
                     state = excluded.state, updated = excluded.updated,
                     text = coalesce(excluded.text, tasks.text), source = coalesce(excluded.source, tasks.source),
                     result = coalesce(excluded.result, tasks.result), last = coalesce(excluded.last, tasks.last),
                     started = coalesce(tasks.started, excluded.started),
                     ended = coalesce(excluded.ended, tasks.ended),
                     data = coalesce(excluded.data, tasks.data)""",
                (key, int(sess) if sess.isdigit() else None, tid, redact(f["text"]) if f.get("text") else None,
                 f.get("source"), state, ts, ts if state == "running" else None, ts if state in ENDED else None, ts,
                 _cut(redact(str(f["result"])), TEXT_MAX, TEXT_HEAD, TEXT_TAIL)[0] if f.get("result") else None,
                 redact(str(f["last"]))[:300] if f.get("last") else None,
                 json.dumps(clean(extra), ensure_ascii=False) if extra else None))
        elif typ == "kv":
            con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (f"kv:{item[1]}", item[2]))
        elif typ == "fn":
            fn, fut = item[1], item[2]
            fut._aura_value = fn(con)
        elif typ == "stop":
            pass

    # ---------------------------------------------------------- reads
    def flush(self, timeout: float = 2.0) -> bool:
        """Wait until every event queued so far is committed (so a read sees it)."""
        if not self.ready:
            return True
        target = self.seq
        end = time.monotonic() + timeout
        with self.cond:
            while self.done < target:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(left)
        return True

    def reader(self) -> sqlite3.Connection:
        con = getattr(self.local, "con", None)
        if con is None:
            self.ensure()
            con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=10, check_same_thread=False,
                                  isolation_level=None)  # autocommit: never an open snapshot left behind
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA query_only=1")
            self.local.con = con
        return con

    def close(self) -> None:
        if self.thread and self.thread.is_alive():
            self.flush(3)
            self.q.put(("stop",))
            self.thread.join(3)


def migrate(con: sqlite3.Connection) -> int:
    con.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
    row = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    have = int(row[0]) if row else 0
    for v in range(have, len(MIGRATIONS)):
        con.executescript("BEGIN;" + MIGRATIONS[v] +
                          f";INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', '{v + 1}');COMMIT;")
    return len(MIGRATIONS)


_S = _Store(DB_PATH)


def _rows(cur) -> list[dict]:
    out = []
    for r in cur.fetchall():
        d = dict(r)
        if isinstance(d.get("data"), str) and d["data"][:1] in "{[":
            try:
                d["data"] = json.loads(d["data"])
            except ValueError:
                pass
        out.append(d)
    return out


# ------------------------------------------------------------------ public API

def event(kind: str, data=None, text=None, task=None) -> int:
    """Record an event (non-blocking). data: dict (JSON); text: searchable text (FTS5); task: "t3" / "mejora:4"."""
    return _S.event(kind, data, text, task)


def es_privada(task) -> bool:
    return _S.tkey(task) in _S.privadas


def task_state(task, state: str, **fields) -> int:
    """Lifecycle of a task or sub-agent. fields (all optional): text, source, result, last, kind (e.g. "mejora")."""
    return _S.task_state(task, state, **fields)


def _target(args: dict) -> str:
    for k in ("nombre", "url_o_busqueda", "app", "ventana", "titulo", "pestana", "archivo", "id", "que", "xid",
              "comando", "agente", "accion", "abrir", "buscar", "ruta", "url", "filtro"):
        v = (args or {}).get(k)
        if v not in (None, ""):
            return str(v)[:80]
    return ""


PRIVADOS = ("url", "texto", "url_o_busqueda", "titulo", "pestana", "ventana", "filtro")  # arguments that name a page


def sin_privado(args: dict | None, res: dict | None) -> tuple[dict, dict]:
    """What any log may keep of a call. In a private browser window: that it happened, never which page or text."""
    if not (res or {}).get("privado"):
        return args or {}, res or {}
    return ({k: v for k, v in (args or {}).items() if k not in PRIVADOS},
            {"text": "(ventana privada: no se guarda qué página ni qué texto)", "ok": bool(res.get("ok", True))})


def tool(task, name: str, args: dict | None, res: dict | None, ms: float | None = None) -> int:
    """A tool call and its result (text cut, args cleaned)."""
    if (res or {}).get("privado"):
        _S.privada(task)
    args, res = sin_privado(args, res)
    ok = bool(res.get("ok", True))
    target = _target(args or {})
    body = str(res.get("text", ""))
    text, full = _cut(f"{name}({target}) {'ok' if ok else 'FALLO'}: {body}", TOOL_TEXT_MAX, 1400, 500)
    data = {"name": name, "args": args or {}, "ok": ok, "target": target, "ms": round(ms, 1) if ms is not None else None}
    if full:
        data["_len"] = len(body)
    return _S.event("tool", data, text, task)


def llm_call(task, model: str, usage: dict | None, ms: float | None = None, cost: float | None = None,
             tools: bool = False, provider: str | None = None) -> int:
    """Tokens of one LLM call. usage: the provider's raw usage dict (OpenAI/DeepSeek/Gemini shapes)."""
    us = usage or {}
    tin = int(us.get("prompt_tokens") or us.get("input_tokens") or us.get("promptTokenCount") or 0)
    tout = int(us.get("completion_tokens") or us.get("output_tokens") or us.get("candidatesTokenCount") or 0)
    hit = int(us.get("prompt_cache_hit_tokens") or (us.get("prompt_tokens_details") or {}).get("cached_tokens")
              or us.get("cache_read_input_tokens") or us.get("cachedContentTokenCount") or 0)
    miss = int(us.get("prompt_cache_miss_tokens") or max(0, tin - hit))
    return _S.event("llm_call", {"model": model, "provider": provider, "in": tin, "out": tout, "hit": hit,
                                 "miss": miss, "ms": round(ms) if ms is not None else None, "cost": cost,
                                 "tools": bool(tools)},
                    None, task)


def subscribe(fn, kinds=None):
    """fn(ev) for every event (or only these kinds), called in the thread that emitted it, before the write.
    Keep it tiny (e.g. GLib.idle_add). Returns a handle for unsubscribe()."""
    h = (fn, set(kinds) if kinds else None)
    _S.listeners.append(h)
    return h


def unsubscribe(h) -> None:
    try:
        _S.listeners.remove(h)
    except ValueError:
        pass


def live() -> list[dict]:
    """Tasks and sub-agents of this process that have not ended, oldest first (for [Tareas ahora])."""
    with _S.lock:
        return sorted((dict(r) for r in _S.live.values()), key=lambda r: r.get("since", 0))


def just_ended(limit: int = 5) -> list[dict]:
    with _S.lock:
        return [dict(r) for r in _S.ended[-limit:]]


def session() -> int:
    _S.ensure()
    return _S.session


def task_key(task) -> str | None:
    _S.ensure()
    return _S.tkey(task)


def flush(timeout: float = 2.0) -> bool:
    return _S.flush(timeout)


def call(fn) -> Future:
    return _S.call(fn)


def kv_set(key: str, value) -> None:
    _S.kv_set(key, value)


def kv_get(key: str, default=None):
    _S.flush(0.5)
    row = _S.reader().execute("SELECT value FROM meta WHERE key = ?", (f"kv:{key}",)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row[0])
    except ValueError:
        return default


def recent(kind=None, task=None, limit: int = 50, since: float | None = None) -> list[dict]:
    """Newest first."""
    _S.flush(0.5)
    sql, args = "SELECT id, ts, kind, task, text, data FROM events WHERE 1=1", []
    if kind:
        kinds = [kind] if isinstance(kind, str) else list(kind)
        sql += f" AND kind IN ({','.join('?' * len(kinds))})"
        args += kinds
    if task:
        sql += " AND task = ?"
        args.append(_S.tkey(task))
    if since:
        sql += " AND ts >= ?"
        args.append(since)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    return _rows(_S.reader().execute(sql, args))


def search(text: str, limit: int = 20, kind=None) -> list[dict]:
    """Full-text search over every event (accents ignored, prefix match), best first (bm25)."""
    q = fts_query(text)
    if not q:
        return []
    _S.flush(0.5)
    sql = ("SELECT e.id, e.ts, e.kind, e.task, e.text, e.data, bm25(events_fts) AS score FROM events_fts "
           "JOIN events e ON e.id = events_fts.rowid WHERE events_fts MATCH ?")
    args: list = [q]
    if kind:
        sql += " AND e.kind = ?"
        args.append(kind)
    sql += " ORDER BY score LIMIT ?"
    args.append(int(limit))
    return _rows(_S.reader().execute(sql, args))


def query(sql: str, params=(), fresh: bool = True) -> list[dict]:
    """Read-only SQL (the connection cannot write). fresh: wait (<= 0.5 s) for events queued so far to be committed;
    False for a read on a latency path that may miss the last few milliseconds (it never waits for the writer)."""
    if fresh:
        _S.flush(0.5)
    return _rows(_S.reader().execute(sql, params))


def task_events(task) -> list[dict]:
    _S.flush(0.5)
    return _rows(_S.reader().execute("SELECT id, ts, kind, task, text, data FROM events WHERE task = ? ORDER BY id",
                                     (_S.tkey(task),)))


def stats() -> dict:
    _S.flush(0.5)
    con = _S.reader()
    n = con.execute("SELECT count(*), min(ts), max(ts) FROM events").fetchone()
    size = sum(p.stat().st_size for p in _S.path.parent.glob(_S.path.name + "*") if p.exists())
    return {"path": str(_S.path), "events": n[0], "first": n[1], "last": n[2], "bytes": size,
            "session": _S.session, "tasks": con.execute("SELECT count(*) FROM tasks").fetchone()[0],
            "memories": con.execute("SELECT count(*) FROM memories WHERE active = 1").fetchone()[0],
            "improvements": con.execute("SELECT count(*) FROM improvements").fetchone()[0],
            "places": con.execute("SELECT count(*) FROM places WHERE active = 1").fetchone()[0],
            "recipes": con.execute("SELECT count(*) FROM recipes WHERE active = 1").fetchone()[0],
            "write_errors": _S.errors}


# ------------------------------------------------------------------ CLI (read-only)

def _fmt_ts(ts) -> str:
    return time.strftime("%m-%d %H:%M:%S", time.localtime(ts)) if ts else ""


def _print_rows(rows: list[dict], width: int = 160) -> None:
    if not rows:
        print("(sin filas)")
        return
    for r in rows:
        parts = []
        for k, v in r.items():
            if k == "ts":
                v = _fmt_ts(v)
            elif isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False)
            parts.append(f"{k}={v}" if k not in ("text",) else str(v).replace("\n", " ⏎ "))
        print(" | ".join(str(p) for p in parts)[:width])


def _cli(argv: list[str]) -> int:
    global _S
    if not DB_PATH.exists():
        print(f"No existe {DB_PATH}")
        return 1
    # the CLI never writes: no session bump, no writer thread
    _S.ready = True
    _S.session = int((sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
                      .execute("SELECT value FROM meta WHERE key='session'").fetchone() or [0])[0])
    n = 30
    if "-n" in argv:
        i = argv.index("-n")
        n = int(argv[i + 1])
        del argv[i:i + 2]
    cmd = argv[0] if argv else "tail"
    rest = argv[1:]
    if cmd == "sql":
        _print_rows(query(" ".join(rest)), 400)
    elif cmd == "tail":
        rows = recent(kind=rest[0] if rest else None, limit=n)
        for r in reversed(rows):
            data = r["data"] if isinstance(r["data"], dict) else {}
            extra = {k: v for k, v in data.items() if k not in ("args",)}
            print(f"{r['id']:>7} {_fmt_ts(r['ts'])} {r['kind']:<11} {r['task'] or '':<12} "
                  f"{(r['text'] or '').replace(chr(10), ' ⏎ ')[:110]}"
                  f"{'  ' + json.dumps(extra, ensure_ascii=False)[:120] if extra and not r['text'] else ''}")
    elif cmd == "task":
        tid = rest[0]
        if ":" not in tid:  # newest session that has it
            row = _S.reader().execute("SELECT key FROM tasks WHERE id = ? ORDER BY created DESC LIMIT 1",
                                      (tid,)).fetchone()
            tid = row[0] if row else tid
        _print_rows(query("SELECT * FROM tasks WHERE key = ?", (tid,)), 2000)
        for r in task_events(tid):
            print(f"{_fmt_ts(r['ts'])} {r['kind']:<11} {(r['text'] or json.dumps(r['data'], ensure_ascii=False))}"
                  [:300].replace("\n", " ⏎ "))
    elif cmd == "search":
        for r in search(" ".join(rest), limit=n):
            print(f"{r['id']:>7} {_fmt_ts(r['ts'])} {r['kind']:<11} {r['task'] or '':<12} "
                  f"{(r['text'] or '')[:120].replace(chr(10), ' ')}")
    elif cmd == "tasks":
        _print_rows(query("SELECT * FROM v_tasks ORDER BY time DESC LIMIT ?", (n,)), 220)
    elif cmd == "mejoras":
        _print_rows(query("SELECT id, coalesce(job, 'mejora') AS job, datetime(ts,'unixepoch','localtime') AS time, "
                          "state, provider, model, effort, kind, reason, cost_usd, changed, error FROM improvements "
                          "ORDER BY id DESC LIMIT ?", (n,)), 300)
    elif cmd == "lugares":
        _print_rows(query("SELECT id, kind, active, missing, uses, datetime(last_used,'unixepoch','localtime') AS used, "
                          "names, target FROM places ORDER BY last_used DESC LIMIT ?", (n,)), 260)
    elif cmd == "recetas":
        _print_rows(query("SELECT id, active, replay, ok, fails, replays, hints, saved_calls, llm_calls, tmpl, steps "
                          "FROM recipes ORDER BY coalesce(last_used, ts) DESC LIMIT ?", (n,)), 300)
    elif cmd == "stats":
        s = stats()
        s["first"], s["last"] = _fmt_ts(s["first"]), _fmt_ts(s["last"])
        print(json.dumps(s, indent=1, ensure_ascii=False))
        _print_rows(query("SELECT kind, count(*) AS n FROM events GROUP BY kind ORDER BY n DESC"))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    import signal
    if hasattr(signal, "SIGPIPE"):  # Windows has no SIGPIPE
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # `store.py tail | head` ends quietly
    sys.exit(_cli(sys.argv[1:]))
