"""Artemis's memory: what she must not forget, found by searching (never summarised, never compacted), zero API cost.

- Storage: store.py (SQLite). Memories are rows (kind: fact, preference, person, procedure, failure, correction);
  "olvidar" only marks them inactive. Every utterance, tool call and task outcome is already an event in the store.
- Recall: hybrid. FTS5 bm25 (words, accents ignored) + FTS5 trigram (misspelled names: «Grogbot» ~ «Grok Bot»)
  + cosine over local embeddings (multilingual-e5-small int8, run by embed_worker.py in the venv, ~10 ms/text).
  Results must clear a relevance bar: nothing irrelevant is injected (every token sent costs money).
- What is remembered, without any LLM: explicit facts/preferences («recuerda que…», or the `memoria` tool),
  people («mi socia se llama…»), corrections («no, eso no…» paired with what she had done), failures (a tool
  that failed for X and what worked after in the same task, or the task's final failure). Task requests are
  embedded too, so `context_for` can say "last time you asked this, X failed and Y worked".

    memory.remember(text, kind, source=None) -> id        memory.forget(id_or_text) -> str
    memory.recall(text, k=5) -> [ {id, kind, text, score, ...} ]   (< 30 ms warm; never blocks the GTK thread)
    memory.context_for(request, budget_tokens=300) -> str  (compact block for the task's user message, or "")
    memory.prefetch(text)   start embedding the request early (e.g. as soon as the utterance is transcribed)
    memory.attach()         subscribe to store events (derive memories from utterances, tools and tasks)
    memory.TOOLS            {"memoria": (fn, description, parameters)} in the self_tools.TOOLS format
"""

from __future__ import annotations

import base64
import collections
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import store

try:
    import numpy as np
except ImportError:  # the GUI's python has numpy; without it recall is FTS-only
    np = None

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VENV_PY = ROOT / ".venv" / "bin" / "python"
MODEL_DIR = Path(os.environ.get("AURA_EMBED_DIR", Path.home() / ".local/share/aura/models/multilingual-e5-small"))
MODEL = "e5-small-int8"
MODEL_FILES = {  # Xenova's ONNX export of intfloat/multilingual-e5-small (MIT); 135 MB in total
    "model_quantized.onnx": "https://huggingface.co/Xenova/multilingual-e5-small/resolve/main/onnx/model_quantized.onnx",
    "tokenizer.json": "https://huggingface.co/Xenova/multilingual-e5-small/resolve/main/tokenizer.json",
}
PREFIX = "query: "  # e5: symmetric matching (request <-> memory) uses "query: " on both sides
KINDS = ("fact", "preference", "person", "procedure", "failure", "correction")
KIND_ES = {"fact": "dato", "preference": "preferencia", "person": "persona", "procedure": "cómo se hace",
           "failure": "fallo", "correction": "corrección"}
# relevance bars (tuned on the Spanish test set in the scratchpad: see the MEMORIA report)
COS_MIN = 0.88  # cosine alone is enough
LEX_MIN = 0.6  # or this share of the request's content words is in the memory (exact, stem or fuzzy spelling)
COS_WITH_LEX = 0.78  # ... and the meaning is not unrelated
LEX_SOME, COS_WITH_SOME = 0.4, 0.85  # or some words + a close meaning
TASK_COS_MIN = 0.90  # a past task is "the same request"
LOG = lambda *a: print("[memoria]", *a, file=sys.stderr)  # noqa: E731


def _tok_est(s: str) -> int:
    return int(len(s) / 3.5) + 1


# ------------------------------------------------------------------ embeddings (worker process)

class Embedder:
    """embed_worker.py in the venv, started lazily, JSON lines over pipes. Thread-safe."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.failed: str | None = None
        self.n = 0
        self.waiting: dict[int, list] = {}
        self.cache: "collections.OrderedDict[str, object]" = collections.OrderedDict()
        self.starting = False

    def available(self) -> bool:
        return np is not None and VENV_PY.exists() and (MODEL_DIR / "model_quantized.onnx").exists() and (
            MODEL_DIR / "tokenizer.json").exists()

    def start(self) -> None:
        """Non-blocking: spawns the worker (and downloads the model once if missing)."""
        with self.lock:
            if self.starting or self.failed:
                return
            self.starting = True
        threading.Thread(target=self._boot, name="aura-embed-boot", daemon=True).start()

    def _boot(self) -> None:
        try:
            if np is None:
                raise RuntimeError("sin numpy")
            if not self.available():
                download_model()
            self.proc = subprocess.Popen([str(VENV_PY), "-I", str(HERE / "embed_worker.py"), str(MODEL_DIR)],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         text=True, bufsize=1, start_new_session=True)
            first = json.loads(self.proc.stdout.readline() or "{}")
            if not first.get("ready"):
                raise RuntimeError(f"el worker no arrancó: {first}")
            store.event("startup", {"embed": MODEL, "load_ms": first.get("load_ms")}, None)
            threading.Thread(target=self._read, name="aura-embed-read", daemon=True).start()
            self.ready.set()
            _INDEX.backfill_async()
        except Exception as exc:  # noqa: BLE001
            self.failed = f"{type(exc).__name__}: {exc}"
            LOG("embeddings desactivados:", self.failed)
            store.event("error", {"what": "embed_start", "error": self.failed}, f"embeddings: {self.failed}")

    def _read(self) -> None:
        proc = self.proc
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            slot = self.waiting.pop(msg.get("id"), None)
            if slot is None:
                continue
            if "vecs" in msg:
                arr = np.frombuffer(base64.b64decode(msg["vecs"]), dtype="<f4").reshape(msg["n"], msg["dim"])
                slot[1] = arr
            else:
                slot[1] = None
            if slot[2]:  # before set(): a waiter must find the cached vector
                try:
                    slot[2](slot[1])
                except Exception as exc:  # noqa: BLE001
                    LOG("callback:", exc)
            slot[0].set()
        self.ready.clear()
        self.failed = "el worker terminó"
        for slot in list(self.waiting.values()):
            slot[0].set()

    def submit(self, texts: list[str], cb=None) -> list:
        """Queue texts; returns the slot [Event, result, cb]. Starts the worker if needed."""
        slot = [threading.Event(), None, cb]
        if not self.ready.is_set():
            self.start()
            slot[0].set()
            return slot
        with self.lock:
            self.n += 1
            rid = self.n
            self.waiting[rid] = slot
            try:
                self.proc.stdin.write(json.dumps({"id": rid, "texts": texts, "prefix": PREFIX}) + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError, AttributeError):
                self.waiting.pop(rid, None)
                slot[0].set()
        return slot

    def query_vec(self, text: str, wait: float):
        """The (cached) vector of a query, waiting at most `wait` seconds. None if not ready in time."""
        key = text.strip().lower()[:500]
        v = self.cache.get(key)
        if v is not None:
            self.cache.move_to_end(key)
            return v
        if np is None or self.failed:
            return None

        def keep(arr, key=key):
            if arr is not None:
                self.cache[key] = arr[0]
                while len(self.cache) > 512:
                    self.cache.popitem(last=False)
        slot = self.submit([text[:1000]], keep)
        if wait > 0:
            slot[0].wait(wait)
        return self.cache.get(key)

    def embed(self, texts: list[str], timeout: float = 5.0):
        if not texts:
            return None
        if not self.ready.is_set():
            self.start()
            self.ready.wait(timeout)
        slot = self.submit(texts)
        slot[0].wait(timeout)
        return slot[1]

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write('{"quit": true}\n')
                self.proc.stdin.flush()
            except Exception:  # noqa: BLE001
                self.proc.kill()
                return

            def reap(p=self.proc) -> None:  # called while the window closes: it never waits (0.8 s frozen each time)
                try:
                    p.wait(2)
                except Exception:  # noqa: BLE001
                    p.kill()
            threading.Thread(target=reap, daemon=True, name="aura-embed-fin").start()


def download_model() -> None:
    """Once: ~135 MB into ~/.local/share/aura/models/ (logged with its size)."""
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    total = 0
    for name, url in MODEL_FILES.items():
        dest = MODEL_DIR / name
        if dest.exists():
            continue
        tmp = dest.with_suffix(dest.suffix + ".part")
        t0 = time.monotonic()
        with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        tmp.rename(dest)
        size = dest.stat().st_size
        total += size
        store.event("startup", {"download": name, "bytes": size, "secs": round(time.monotonic() - t0, 1)},
                    f"descargado {name} ({size / 1e6:.0f} MB)")
    if total:
        LOG(f"modelo de embeddings descargado: {total / 1e6:.0f} MB en {MODEL_DIR}")


EMB = Embedder()


# ------------------------------------------------------------------ vector index (RAM, from the vectors table)

class Index:
    """All vectors of one source ('mem' or 'task') as one float32 matrix: cosine = one matrix-vector product."""

    def __init__(self):
        self.lock = threading.Lock()
        self.data: dict[str, tuple[list[str], object]] = {}
        self.loaded = False

    def load(self) -> None:
        if self.loaded or np is None:
            return
        with self.lock:
            if self.loaded:
                return
            by: dict[str, tuple[list, list]] = {}
            for r in store.query("SELECT src, ref, emb FROM vectors WHERE model = ?", (MODEL,)):
                refs, vecs = by.setdefault(r["src"], ([], []))
                refs.append(r["ref"])
                vecs.append(np.frombuffer(r["emb"], dtype="<f4"))
            self.data = {src: (refs, np.vstack(vecs)) for src, (refs, vecs) in by.items()}
            self.loaded = True

    def add(self, src: str, ref: str, vec) -> None:
        if np is None or vec is None:
            return
        self.load()
        with self.lock:
            refs, mat = self.data.get(src, ([], None))
            if ref in refs:
                i = refs.index(ref)
                mat = mat.copy()
                mat[i] = vec
                self.data[src] = (refs, mat)
                return
            mat = vec[None, :] if mat is None else np.vstack([mat, vec[None, :]])
            self.data[src] = (refs + [ref], mat)

    def top(self, src: str, qv, k: int = 20) -> list[tuple[str, float]]:
        if np is None or qv is None:
            return []
        self.load()
        with self.lock:
            refs, mat = self.data.get(src, ([], None))
        if mat is None or not refs:
            return []
        sims = mat @ qv
        k = min(k, len(refs))
        idx = np.argpartition(-sims, k - 1)[:k]
        idx = idx[np.argsort(-sims[idx])]
        return [(refs[i], float(sims[i])) for i in idx]

    def save(self, src: str, ref: str, vec) -> None:
        """Persist + add to RAM."""
        if vec is None:
            return
        blob = np.asarray(vec, dtype="<f4").tobytes()
        store.call(lambda con: con.execute(
            "INSERT INTO vectors(src, ref, model, dim, emb, ts) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(src, ref, model) DO UPDATE SET emb = excluded.emb, ts = excluded.ts",
            (src, ref, MODEL, int(len(vec)), blob, time.time())))
        self.add(src, ref, vec)

    def backfill_async(self) -> None:
        threading.Thread(target=self.backfill, name="aura-embed-backfill", daemon=True).start()

    def backfill(self) -> int:
        """Embed memories and tasks that have no vector yet (e.g. saved before the model was there)."""
        if np is None:
            return 0
        done = 0
        rows = store.query("SELECT 'mem' AS src, CAST(id AS TEXT) AS ref, text FROM memories WHERE active = 1 AND "
                           "CAST(id AS TEXT) NOT IN (SELECT ref FROM vectors WHERE src = 'mem' AND model = ?) "
                           "UNION ALL SELECT 'task', key, text FROM tasks WHERE text IS NOT NULL AND key NOT IN "
                           "(SELECT ref FROM vectors WHERE src = 'task' AND model = ?) AND key NOT LIKE 'mejora:%'",
                           (MODEL, MODEL))
        for i in range(0, len(rows), 16):
            chunk = rows[i:i + 16]
            vecs = EMB.embed([r["text"] for r in chunk], timeout=20)
            if vecs is None:
                break
            for r, v in zip(chunk, vecs):
                self.save(r["src"], r["ref"], v)
                done += 1
        return done


_INDEX = Index()


# ------------------------------------------------------------------ writing memories

def _clip(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def remember(text: str, kind: str = "fact", source: str | None = None, data: dict | None = None,
             wait: float = 2.0) -> int | None:
    """Save a memory (deduplicated by its normalised text: a repeat counts a hit and reactivates it).
    Returns its id (None if the write did not finish within `wait`). Embedding happens in the background."""
    text = _clip(store.redact(text or ""), 600)
    if not text:
        return None
    kind = kind if kind in KINDS else "fact"
    key = store.norm(text)
    now = time.time()

    def write(con):
        con.execute("INSERT INTO memories(ts, kind, text, norm, source, active, hits, last_seen, data) "
                    "VALUES (?,?,?,?,?,1,1,?,?) ON CONFLICT(norm) DO UPDATE SET hits = hits + 1, active = 1, "
                    "last_seen = excluded.last_seen, kind = excluded.kind",
                    (now, kind, text, key, source, now,
                     json.dumps(store.mask_codes(data), ensure_ascii=False) if data else None))
        return con.execute("SELECT id FROM memories WHERE norm = ?", (key,)).fetchone()[0]

    fut = store.call(write)
    store.event("memory", {"op": "guardar", "kind": kind, "source": source}, text)
    try:
        mid = fut.result(wait)
    except Exception:  # noqa: BLE001
        mid = None
    if mid is not None:
        EMB.submit([text], lambda arr, mid=mid: arr is not None and _INDEX.save("mem", str(mid), arr[0]))
    return mid


def fresco() -> str:
    """Start clean: no conversation history, no memories, no past tasks before now. Nothing is deleted: the
    memories are only made inactive (their ids kept in kv «fresco_memorias»; restaurar_fresco() brings them back)."""
    ids = [r["id"] for r in store.query("SELECT id FROM memories WHERE active = 1")]
    store.kv_set("fresco_memorias", sorted(set((store.kv_get("fresco_memorias") or []) + ids)))
    store.call(lambda con: con.execute("UPDATE memories SET active = 0 WHERE active = 1")).result(5)
    store.kv_set("fresco_desde", time.time())
    store.event("memory", {"op": "fresco", "n": len(ids)}, f"inicio fresco: {len(ids)} recuerdos apartados")
    return f"Inicio fresco: {len(ids)} recuerdos apartados (no borrados) y sin historial anterior."


def restaurar_fresco() -> str:
    ids = store.kv_get("fresco_memorias") or []
    if ids:
        store.call(lambda con: con.executemany("UPDATE memories SET active = 1 WHERE id = ?",
                                               [(i,) for i in ids])).result(5)
    store.kv_set("fresco_memorias", [])
    store.kv_set("fresco_desde", 0)
    return f"Restaurados {len(ids)} recuerdos y el historial."


def forget(what) -> str:
    """Mark a memory inactive (never deleted). `what`: its id or a text that matches it clearly."""
    mid = None
    if isinstance(what, int) or (isinstance(what, str) and what.strip().isdigit()):
        mid = int(what)
    else:
        hits = recall(str(what), k=1, wait=0.5)
        if hits:
            mid = hits[0]["id"]
    if mid is None:
        return "No encontré ese recuerdo."
    rows = store.query("SELECT text FROM memories WHERE id = ?", (mid,))
    if not rows:
        return "No encontré ese recuerdo."
    store.call(lambda con: con.execute("UPDATE memories SET active = 0 WHERE id = ?", (mid,))).result(2)
    store.event("memory", {"op": "olvidar", "id": mid}, rows[0]["text"])
    return f"Olvidado: {rows[0]['text']}"


# ------------------------------------------------------------------ recall

def _on_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def _fts(table: str, q: str, limit: int = 20) -> list[tuple[int, float]]:
    if not q:
        return []
    try:
        rows = store.query(f"SELECT rowid AS id, bm25({table}) AS s FROM {table} WHERE {table} MATCH ? "
                           f"ORDER BY s LIMIT ?", (q, limit))
    except Exception:  # noqa: BLE001  (a query FTS5 cannot parse)
        return []
    return [(r["id"], -r["s"]) for r in rows]


def _trigram_query(text: str) -> str:
    """OR of the trigrams of the meaningful words (fuzzy candidates: «grogbot» still shares «gro», «bot»…)."""
    allg = sorted({g for w in _content_words(text) if len(w) >= 4 for g in _grams(w)})[:60]
    return " OR ".join(f'"{g}"' for g in allg)


# Words that say what to do, not what about: they must not make a memory look relevant («abre», «pon»…).
VERBS = set("""abre abrir abreme abrime abrela abrelo pon ponme poner ponlo ponla busca buscar buscame cierra cerrar
cierrame dime dame quiero quisiera hazme haz hacer mira mirar muestra muestrame revisa revisar cambia cambiar sube subir
baja bajar mandale manda mandar envia enviar conectate como cuando donde quien que cual cuanto cuantos algo esta este
eso esto tengo tiene tienes hay favor puedes podrias necesito ver lee leer ahora otra otro vez aqui alli ahi
porfa porfavor gracias aura artemis""".split())


def _grams(w: str) -> set:
    return {w[i:i + 3] for i in range(len(w) - 2)}


def _content_words(text: str) -> list[str]:
    return [w for w in store.norm(text).split() if len(w) >= 3 and w not in store.STOP and w not in VERBS]


def lexical(query: str, text: str) -> float:
    """Share of the query's content words found in the text: same word, same 5-letter stem, or a fuzzy
    spelling (trigram Jaccard >= 0.4, also against two words joined: «grogbot» ~ «grok bot»)."""
    qw = _content_words(query)
    if not qw:
        return 0.0
    mw = [w for w in store.norm(text).split() if len(w) >= 3]
    cand = mw + [a + b for a, b in zip(mw, mw[1:])]
    total = 0.0
    for w in qw:
        best = 0.0
        g1 = _grams(w)
        for x in cand:
            if x == w or (len(w) >= 5 and len(x) >= 5 and x[:5] == w[:5]):
                best = 1.0
                break
            if len(w) >= 4 and len(x) >= 4:
                g2 = _grams(x)
                best = max(best, len(g1 & g2) / len(g1 | g2))
        total += best if best >= 0.4 else 0.0
    return total / len(qw)


def recall(text: str, k: int = 5, wait: float | None = None, kinds=None, min_score: float | None = None) -> list[dict]:
    """Relevant active memories, best first. On the GTK thread it never waits for the embedder
    (FTS + an already cached vector); elsewhere it waits up to 0.25 s for the query vector.
    Relevant = cosine >= COS_MIN, or most content words present (LEX_MIN) with a sane cosine."""
    text = (text or "").strip()
    if not text:
        return []
    if wait is None:
        wait = 0.0 if _on_main_thread() else 0.25
    qv = EMB.query_vec(text, wait) if np is not None else None
    cand: dict[int, float | None] = {}
    for mid, _s in _fts("memories_fts", store.fts_query(text)):
        cand.setdefault(int(mid), None)
    for mid, _s in _fts("memories_tri", _trigram_query(text), 30):
        cand.setdefault(int(mid), None)
    for ref, cos in _INDEX.top("mem", qv, 20):
        cand[int(ref)] = cos
    if not cand:
        return []
    ids = list(cand)
    rows = {r["id"]: r for r in store.query(
        f"SELECT id, ts, kind, text, hits, last_seen, source FROM memories WHERE active = 1 AND id IN "
        f"({','.join('?' * len(ids))})", ids)}
    if qv is not None:  # FTS-only candidates still get their cosine (the index has every memory)
        missing = [i for i, c in cand.items() if c is None and i in rows]
        if missing:
            for ref, cos in _INDEX.top("mem", qv, 10 ** 6):
                if int(ref) in cand and cand[int(ref)] is None:
                    cand[int(ref)] = cos
    out = []
    for mid, cos in cand.items():
        r = rows.get(mid)
        if r is None or (kinds and r["kind"] not in kinds):
            continue
        lex = lexical(text, r["text"])
        if cos is not None:
            score = cos + 0.1 * lex
            ok = (cos >= COS_MIN or (lex >= LEX_MIN and cos >= COS_WITH_LEX)
                  or (lex >= LEX_SOME and cos >= COS_WITH_SOME))
        else:  # no vector yet (fast path): words decide
            score = 0.75 + 0.1 * lex
            ok = lex >= LEX_MIN
        if min_score is not None:
            ok = score >= min_score
        if ok:
            out.append({**r, "score": round(score, 4), "cos": None if cos is None else round(cos, 4),
                        "lex": round(lex, 2)})
    out.sort(key=lambda r: -r["score"])
    return out[:k]


def related_tasks(text: str, k: int = 3, wait: float | None = None, exclude=()) -> list[dict]:
    """Past tasks whose request means the same (embeddings; words as a fallback), newest first among equals."""
    if wait is None:
        wait = 0.0 if _on_main_thread() else 0.25
    qv = EMB.query_vec(text, wait) if np is not None else None
    hits: dict[str, float] = {}
    for ref, cos in _INDEX.top("task", qv, 12):
        if cos >= COS_WITH_LEX and ref not in exclude:
            hits[ref] = cos
    if not hits and qv is None:  # no vectors: same words
        q = store.fts_query(text, prefix=False)
        if q:
            try:
                for r in store.query("SELECT DISTINCT e.task FROM events_fts JOIN events e ON e.id = events_fts.rowid "
                                     "WHERE events_fts MATCH ? AND e.kind = 'task_state' ORDER BY bm25(events_fts) "
                                     "LIMIT 6", (q,)):
                    if r["task"] and r["task"] not in exclude:
                        hits[r["task"]] = 0.0
            except Exception:  # noqa: BLE001
                pass
    if not hits:
        return []
    keys = list(hits)
    since = float(store.kv_get("fresco_desde") or 0)  # a fresh start (memory.py fresco): nothing older counts
    rows = store.query(f"SELECT key, text, state, result, created, ended, steps FROM tasks WHERE key IN "
                       f"({','.join('?' * len(keys))}) AND state IN ('done', 'failed', 'cancelled') AND "
                       f"coalesce(created, 0) > ?", (*keys, since))
    kept = []
    for r in rows:
        cos = hits.get(r["key"], 0.0)
        lex = lexical(text, r["text"] or "")
        if not (cos >= TASK_COS_MIN or (lex >= LEX_MIN and (cos >= COS_WITH_LEX or qv is None))
                or (lex >= LEX_SOME and cos >= COS_WITH_SOME)):
            continue
        r["cos"], r["lex"] = round(cos, 4), round(lex, 2)
        kept.append(r)
    rows = kept
    for r in rows:
        fails = store.query("SELECT text FROM events WHERE task = ? AND kind = 'tool' AND "
                            "json_extract(data, '$.ok') = 0 ORDER BY id LIMIT 2", (r["key"],))
        oks = store.query("SELECT text FROM events WHERE task = ? AND kind = 'tool' AND "
                          "json_extract(data, '$.ok') = 1 ORDER BY id DESC LIMIT 1", (r["key"],))
        r["fails"] = [f["text"] for f in fails]
        r["last_ok"] = oks[0]["text"] if oks else None
    rows.sort(key=lambda r: (-round(r["cos"], 2), -(r["created"] or 0)))
    return rows[:k]


def _tool_line(text: str) -> str:
    """«abrir_app(Grok Bot) FALLO: No encontré…» -> «abrir_app(Grok Bot): No encontré…»"""
    return re.sub(r"\) (?:FALLO|ok): ", "): ", text or "", count=1)


def _day(ts) -> str:
    return time.strftime("%d/%m", time.localtime(ts)) if ts else ""


def context_for(request: str, budget_tokens: int = 300, exclude_tasks=()) -> str:
    """The memories and past outcomes relevant to this request, compact, within budget. "" if nothing is relevant.
    Call it on the task thread (it may wait ~25 ms for the request's vector); prefetch() makes it ~2 ms."""
    t0 = time.perf_counter()
    budget = int(budget_tokens * 3.5)
    lines: list[str] = []
    used = 0
    mems = recall(request, k=6)
    sources = {m.get("source") for m in mems}
    for m in mems:
        label = KIND_ES.get(m["kind"], m["kind"])
        body = re.sub(rf"^(?:{label}|{m['kind']})\s*:\s*", "", m["text"], flags=re.I)  # «Corrección: …»
        ln = f"- {label}: {_clip(body, 220)}"
        if used + len(ln) + 12 > budget:
            break
        lines.append(ln)
        used += len(ln) + 1
    block = ["[Memoria]", *lines] if lines else []
    past = []
    for t in related_tasks(request, k=3, exclude=exclude_tasks):
        if t["key"] in sources:  # a memory above already tells what happened there
            continue
        how = {"done": "bien", "failed": "falló", "cancelled": "cancelada"}.get(t["state"], t["state"])
        detail = ""
        t["fails"] = [_tool_line(f) for f in t["fails"]]
        t["last_ok"] = _tool_line(t["last_ok"]) if t["last_ok"] else None
        if t["fails"]:
            detail = f"; falló: {_clip(t['fails'][0], 90)}"
            if t["last_ok"] and t["state"] == "done":
                detail += f"; funcionó: {_clip(t['last_ok'], 70)}"
        elif t["result"]:
            detail = f"; {_clip(t['result'], 90)}"
        ln = f"- {_day(t['created'])} «{_clip(t['text'], 60)}»: {how}{detail}"
        if used + len(ln) + 12 > budget:
            break
        past.append(ln)
        used += len(ln) + 1
    if past:
        block += ["[Antes]", *past]
    out = "\n".join(block)
    store.event("recall", {"ms": round((time.perf_counter() - t0) * 1000, 1), "mems": [m["id"] for m in mems],
                           "tasks": len(past), "tokens": _tok_est(out) if out else 0}, None)
    return out


def standing(budget_tokens: int = 80) -> str:
    """Stable preferences/people (for the system prompt: changes rarely, so the prompt cache keeps hitting)."""
    rows = store.query("SELECT kind, text FROM memories WHERE active = 1 AND kind IN ('preference', 'person') "
                       "ORDER BY hits DESC, id LIMIT 12")
    out, used = [], 0
    for r in rows:
        ln = f"- {_clip(r['text'], 140)}"
        if used + len(ln) > budget_tokens * 3.5:
            break
        out.append(ln)
        used += len(ln) + 1
    return "\n".join(out)


def prefetch(text: str) -> None:
    """Start embedding a request now (non-blocking) so context_for() finds the vector ready."""
    if text and np is not None:
        EMB.query_vec(text, 0.0)


# ------------------------------------------------------------------ deriving memories from events (no LLM)

RX_REMEMBER = re.compile(r"^(?:(?:aura|artemis)[,.]?\s+)?(?:recuerda|acu[eé]rdate(?: de)?|apunta|anota|no olvides|ten en cuenta|"
                         r"quiero que sepas)\s+(?:que\s+)?(.{6,})$", re.I)
RX_PREF = re.compile(r"\b(prefiero|me gusta(?:ría)?|no me gusta|odio|siempre (?:quiero|usa|abre)|nunca (?:me )?"
                     r"(?:abras|uses|hagas|digas|pongas))\b", re.I)
RX_PERSON = re.compile(r"\b(?:mi|nuestr[oa])\s+(esposa|esposo|novia|novio|socia|socio|jefe|jefa|hermana|hermano|madre|"
                       r"padre|mamá|papá|hija|hijo|amiga|amigo|ceo|cto|cliente|asistente)\s+(?:se llama|es)\s+"
                       r"([A-ZÁÉÍÓÚÑ][\wáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+)?)")
RX_NAMED = re.compile(r"\b([A-ZÁÉÍÓÚÑ][\wáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+)?)\s+es\s+(?:mi|nuestr[oa])\s+(\w+)")
RX_CORRECTION = re.compile(r"^(?:(?:aura|artemis)[,.]?\s+)?"
                           # «no, ya está bien…» accepts what she did («no está bien» does not)
                           r"(?!(?:no[,.!]*\s+)*no(?:[,.!]+\s+(?:ya\s+)?|\s+ya\s+)est[aá]\s+bien\b)"
                           r"(?:no[,.!]+\s|no\s+(?:es|era|eso|esa|ese|así|te|lo|la|me)\b|eso no\b|"
                           r"así no\b|te equivocaste|te has equivocado|está mal|estás mal|mal hecho|incorrecto|"
                           r"que no\b|no,? no\b|te dije\b|no te ped[ií])", re.I)


# "prefiero Claude", "prefiero que lo haga Grok", "mejor usa Antigravity para eso", "usa siempre Claude"
RX_AGENT_PREF = re.compile(r"(?i)\b(?:prefiero|prefer[ií]a|mejor (?:usa|con|que lo haga)|usa siempre|"
                           r"quiero que (?:lo hagas|uses|delegues)"
                           r"(?: siempre)?(?: con)?)\b[^.?!]{0,40}?\b(claude|grok|antigravity|codex|gemini)\b")
SKIP_INTENTS = ("not_for_aura", "speech_ctl", "repeat", "confirm_yes", "confirm_no", None)


def _same_said(a: str, b: str) -> bool:
    """The same words again, or all of them already in the other."""
    x, y = set(store.norm(a).split()), set(store.norm(b).split())
    return bool(x) and x <= y


def _sure(data: dict) -> bool:
    """The router knew it was about that task (not a guess)."""
    return data.get("source") != "fallback" and float(data.get("conf") if data.get("conf") is not None else 1) >= 0.7


def es_correccion(ev: dict) -> bool:
    """A stored `correction` event: did he say that something was wrong? The router files there every change to a
    running task, also the next step («dale en vamos», «crea tu mundo»). Local, ~30 ms; no model call."""
    data = ev.get("data") or {}
    data = json.loads(data) if isinstance(data, str) else data
    if data.get("auto"):
        return True  # complaint() already judged it
    if data.get("intent", "modify") != "modify" or not _sure(data):
        return False
    said = str(ev.get("text") or data.get("text") or "")
    if RX_CORRECTION.match(said):
        return True
    req = store.query("SELECT text FROM tasks WHERE key = ?", (ev.get("task") or "",))
    last = store.query("SELECT text FROM events WHERE kind = 'say' AND id < ? ORDER BY id DESC LIMIT 1", (ev["id"],))
    try:
        import intent
        return intent.es_queja(intent.relacion(said, ((last[0]["text"] if last else "") or "")[:300],
                                               ((req[0]["text"] if req else "") or "")[:300], wait=1.0))
    except Exception:  # noqa: BLE001
        return False


def correcciones_falsas(aplicar: bool = False) -> list[dict]:
    """The automatic corrections stored against a task that was not the one he was correcting, and the repeats of one
    already kept. Proven from the events of that moment (never by guessing): when he said it, the router sent it to
    ANOTHER task, or another task was running and this one had ended. aplicar=True makes them inactive (never deleted;
    ids kept in kv «correcciones_apartadas», back with restaurar_correcciones()). Without it, it only lists them."""
    out: list[dict] = []
    kept: list[tuple[str, str]] = []
    mems = store.query("SELECT id, ts, text, source FROM memories WHERE active = 1 AND kind = 'correction' "
                       "AND source IS NOT NULL ORDER BY id")
    for m in mems:
        src = str(m["source"])
        said = m["text"].rsplit("el usuario dijo «", 1)[-1].split("»; al final:")[0].rstrip("»…")
        if src.startswith("mejora:") or ":" not in src:
            continue  # not written by the observer from a task of his
        why = ""
        t0, t1 = m["ts"] - 8, m["ts"] + 8
        routed = store.query("SELECT task, text, json_extract(data, '$.intent') AS i FROM events WHERE kind = 'route' AND "
                             "ts BETWEEN ? AND ? AND task IS NOT NULL", (t0, t1))
        other = [r for r in routed if r["i"] == "modify" and _same_said(said, r["text"] or "")]
        if other and all(r["task"] != src for r in other):
            why = f"corregía {other[-1]['task']}, no {src}"
        elif not other:
            st = store.query("SELECT state, ended FROM tasks WHERE key = ?", (src,))
            live = store.query("SELECT key FROM tasks WHERE key != ? AND started < ? AND (ended IS NULL OR ended > ?) AND "
                               "session = (SELECT session FROM tasks WHERE key = ?) AND coalesce(source, '') != 'claude' "
                               "AND started > ? - 3600", (src, m["ts"], m["ts"], src, m["ts"]))
            if st and st[0]["ended"] and st[0]["ended"] < m["ts"] and live:
                why = f"{src} ya había terminado y estaba en marcha {live[0]['key']}"
        if not why and any(s == src and _same_said(said, k) for s, k in kept):
            why = "repetida"
        if why:
            out.append({"id": m["id"], "why": why, "text": m["text"]})
        else:
            kept.append((src, said))
    if aplicar and out:
        ids = [o["id"] for o in out]
        store.call(lambda con: con.executemany("UPDATE memories SET active = 0 WHERE id = ?", [(i,) for i in ids])).result(5)
        store.kv_set("correcciones_apartadas", sorted(set((store.kv_get("correcciones_apartadas") or []) + ids)))
        store.event("memory", {"op": "correcciones_falsas", "ids": ids}, f"{len(ids)} correcciones falsas apartadas")
    return out


def restaurar_correcciones() -> int:
    ids = store.kv_get("correcciones_apartadas") or []
    if ids:
        store.call(lambda con: con.executemany("UPDATE memories SET active = 1 WHERE id = ?", [(i,) for i in ids])).result(5)
        store.kv_set("correcciones_apartadas", [])
    return len(ids)


class Observer:
    """Listens to store events (in a background thread) and keeps the memories that matter."""

    def __init__(self):
        self.q: "queue.SimpleQueue" = queue.SimpleQueue()
        self.thread: threading.Thread | None = None
        self.handle = None
        self.texts: dict[str, str] = {}  # task key -> request text
        self.fails: dict[str, list[dict]] = {}  # task key -> failed tool calls
        self.last_ended: dict | None = None  # the newest ended task: what a correction said when idle refers to
        self.running: dict[str, float] = {}  # task key -> since when (not ended yet)
        self.claude: set[str] = set()  # tasks that are messages from Claude Code
        self.did: dict[str, list[str]] = {}  # task key -> what its acting tools did, oldest first
        self.fixes: dict[str, list[dict]] = {}  # task key -> his corrections, kept until the task ends
        self.last_text: tuple[str, float] = ("", 0.0)

    def attach(self) -> None:
        if self.handle is None:
            self.handle = store.subscribe(self.q.put, kinds={"utterance", "route", "tool", "task_state",
                                                            "correction"})
            self.thread = threading.Thread(target=self._run, name="aura-memory", daemon=True)
            self.thread.start()
            EMB.start()

    def _run(self) -> None:
        while True:
            ev = self.q.get()
            try:
                self.handle_event(ev)
            except Exception as exc:  # noqa: BLE001
                LOG("observer:", type(exc).__name__, exc)

    def handle_event(self, ev: dict) -> None:
        kind, data, task = ev["kind"], ev.get("data") or {}, ev.get("task")
        if kind == "utterance" and data.get("for_aura") is True:  # already known to be for her
            self.utterance(str(data.get("text") or ev.get("text") or ""), data)
        elif kind == "route" and data.get("intent") not in SKIP_INTENTS:  # the router decided it is for her
            said = str(data.get("text") or ev.get("text") or "")
            self.utterance(said, data)
            if data.get("intent") in ("new_task", "undo") and data.get("source") != "fallback":
                self.complaint(said.strip())
        elif kind == "tool" and task:
            self.tool(task, data, ev.get("text") or "")
        elif kind == "task_state" and task:
            self.task_state(task, data, ev.get("text") or "")
        elif kind == "correction" and not data.get("auto"):
            said = str(data.get("text") or ev.get("text") or "")
            key = task or (store.task_key(data["task"]) if data.get("task") else None)
            if said and _sure(data) and key and data.get("intent", "modify") == "modify":
                self.correction(said, key)

    def utterance(self, text: str, data: dict) -> None:
        text = text.strip()
        if not text or data.get("for_aura") is False:
            return
        key = store.norm(text)
        if key == self.last_text[0] and time.time() - self.last_text[1] < 15:  # utterance + its route: once
            return
        self.last_text = (key, time.time())
        m = RX_REMEMBER.match(text)
        if m:
            fact = m.group(1).strip().rstrip(".")
            remember(fact, "preference" if RX_PREF.search(fact) else "fact", source="usuario")
            return
        for m in RX_PERSON.finditer(text):
            remember(f"{m.group(2)} es {('la ' if m.group(1)[-1] == 'a' else 'el ')}{m.group(1)} del usuario",
                     "person", source="usuario")
        for m in RX_NAMED.finditer(text):
            remember(f"{m.group(1)} es {m.group(2)} del usuario", "person", source="usuario")
        if RX_PREF.search(text) and len(text) < 200 and not text.endswith("?"):
            remember(text, "preference", source="usuario")
        m = RX_AGENT_PREF.search(text)
        if m and not text.rstrip().endswith("?") and not re.search(r"(?i)\b(no|nunca|ni)\b", m.group(0)):  # the agent he wants for delegated jobs: a setting, persisted
            try:
                import mejoras
                LOG("preferido:", mejoras.set_preferred(m.group(1), "dicho por el usuario"))
            except Exception as exc:  # noqa: BLE001
                LOG("preferido:", exc)

    def complaint(self, said: str) -> None:
        """Idle: a line that corrects refers to the task that has just ended. Only when nothing else could be
        meant: no task running, the last one ended moments ago and by itself, and the meaning does not deny it."""
        prev = self.last_ended
        if not prev or not RX_CORRECTION.match(said) or self.running or time.time() - prev["t"] > 90 \
                or prev["state"] == "cancelled" or not prev["text"]:
            return
        try:
            import intent
            r = intent.relacion(said, prev["result"], prev["text"])
        except Exception:  # noqa: BLE001
            r = None
        if r is not None and not intent.es_queja(r):
            return
        did = prev.get("did") or prev["result"]
        if self.learn(prev["task"], prev["text"], did, [said], ""):  # said with nothing running: its only record
            store.event("correction", {"auto": True, "task": prev["task"], "request": prev["text"], "did": did}, said,
                        task=prev["task"])

    def correction(self, said: str, task: str) -> None:
        """He corrects a RUNNING task: it is about that one, never about the last that ended (three
        «incógnito» were learnt against «cierra esa ventana»). Written once, when that task ends."""
        if task not in self.running:  # it has just ended, or it is not known: not sure, nothing is learnt
            return
        rows = self.fixes.setdefault(task, [])
        if any(_same_said(said, r["said"]) for r in rows):
            return
        rows.append({"said": said, "did": (self.did.get(task) or [""])[-1]})

    def learn(self, task: str, req: str, did: str, said: list[str], end: str) -> bool:
        """One memory per task and lesson. Nothing had been done: he only completed his request, no lesson. It writes
        no `correction` event: what he said to a running task has its own already (12 corrections became 37)."""
        if not req or not did:
            return False
        mem = (f"Corrección: a «{_clip(req, 80)}» respondí/hice «{_clip(did, 100)}» y el usuario dijo "
               f"«{_clip('»; «'.join(said), 180)}»" + (f"; al final: {_clip(end, 100)}" if end else ""))
        for r in store.query("SELECT text FROM memories WHERE active = 1 AND kind = 'correction' AND source = ?", (task,)):
            if all(_same_said(x, r["text"]) for x in said):
                return False
        remember(mem, "correction", source=task)
        return True

    def tool(self, task: str, data: dict, text: str) -> None:
        name, target = data.get("name"), str(data.get("target") or "")
        if data.get("ok") is not False and name not in ("ventanas", "elementos", "leer", "pestanas", "snapshot", "esperar"):
            self.did.setdefault(task, []).append(_clip(f"{name}({_clip(target, 50)}): {text.split(':', 1)[-1].strip()}", 100))
            del self.did[task][:-6]
        if data.get("ok") is False:
            self.fails.setdefault(task, []).append({"name": name, "target": target, "text": text})
            return
        fails = self.fails.get(task)
        if fails and name not in ("ventanas", "elementos", "leer", "pestanas", "snapshot", "esperar"):
            f = fails[-1]
            req = self.texts.get(task, "")
            remember(f"Para «{_clip(req or f['target'], 70)}»: {f['name']}({_clip(f['target'], 40)}) falló "
                     f"({_clip(f['text'].split(':', 1)[-1], 80)}); funcionó {name}({_clip(target, 50)})",
                     "procedure", source=task)
            self.fails[task] = []

    def task_state(self, task: str, data: dict, text: str) -> None:
        state = data.get("state")
        if text and ":" in text and task not in self.texts:
            self.texts[task] = text.split(":", 1)[1].strip()
        his = task.split(":", 1)[0].isdigit() and task not in self.claude  # not a mejora, nor a message from Claude
        if state not in store.ENDED:
            if data.get("source") == "claude":
                self.claude.add(task)
            elif his:
                self.running.setdefault(task, time.time())
            return
        self.running.pop(task, None)
        self.claude.discard(task)
        did, fixes = self.did.pop(task, []), self.fixes.pop(task, [])
        req = self.texts.pop(task, "")
        fails = self.fails.pop(task, [])
        result = str(data.get("result") or "")
        if his:
            self.last_ended = {"task": task, "text": req, "result": result, "t": time.time(), "state": state,
                               "did": did[-1] if did else ""}
        if fixes and state != "cancelled" and any(f["did"] for f in fixes):
            self.learn(task, req, next(f["did"] for f in fixes if f["did"]), [f["said"] for f in fixes],
                       result if state == "done" else "")
        if task.startswith("mejora:") or not req:
            return
        if state == "failed" or (fails and state != "cancelled" and not result):
            why = fails[-1]["text"] if fails else (data.get("error") or result)
            remember(f"Fallo: «{_clip(req, 80)}» — {_clip(str(why), 160)}", "failure", source=task)
        if np is not None:  # embed the request: related_tasks() finds it next time
            EMB.submit([req], lambda arr, task=task: arr is not None and _INDEX.save("task", task, arr[0]))


_OBS = Observer()


def attach() -> None:
    """Call once at startup (after store is usable): derive memories from events, start the embedder."""
    _OBS.attach()


def stop() -> None:
    EMB.stop()


# ------------------------------------------------------------------ the tool

def R(text: str, ok: bool = True, **kw) -> dict:
    return {"text": text, "ok": ok, **kw}


def memoria_tool(a: dict) -> dict:
    acc = store.norm(a.get("accion") or "buscar")
    texto = (a.get("texto") or "").strip()
    if acc.startswith("guard"):
        if not texto:
            return R("Falta el texto.", False)
        kind = (a.get("tipo") or "fact").strip().lower()
        kind = {"dato": "fact", "preferencia": "preference", "persona": "person", "procedimiento": "procedure",
                "fallo": "failure"}.get(kind, kind)
        mid = remember(texto, kind, source="modelo")
        return R(f"Guardado (#{mid}).") if mid else R("No pude guardarlo.", False)
    if acc.startswith("actualiz") or acc.startswith("corrig") or acc.startswith("cambi"):
        if not texto:
            return R("Falta el texto nuevo.", False)
        old = a.get("id") or a.get("antes")
        if not old:
            return R("Dime qué recuerdo cambiar (id de buscar, o su texto en 'antes').", False)
        was = forget(old)
        if not was.startswith("Olvidado"):
            return R(was, False)
        kind = (a.get("tipo") or "fact").strip().lower()
        kind = {"dato": "fact", "preferencia": "preference", "persona": "person", "procedimiento": "procedure",
                "fallo": "failure"}.get(kind, kind)
        mid = remember(texto, kind, source="modelo")
        return R(f"Actualizado (#{mid}): antes «{was[len('Olvidado: '):][:120]}».") if mid else \
            R("Olvidé el anterior pero no pude guardar el nuevo.", False)
    if acc.startswith("olvid") or acc.startswith("borr"):
        if not texto and not a.get("id"):
            return R("Dime qué olvidar.", False)
        return R(forget(a.get("id") or texto))
    hits = recall(texto, k=int(a.get("n") or 5), wait=0.5) if texto else []
    if not hits:
        return R("No recuerdo nada sobre eso.")
    return R("\n".join(f"#{h['id']} {KIND_ES.get(h['kind'], h['kind'])}: {h['text']}" for h in hits))


def P(**props):
    req = [k for k, v in props.items() if not v.startswith("?")]
    out = {k: ({"type": "string", "description": v.lstrip("?")} if v.lstrip("?") else {"type": "string"})
           for k, v in props.items()}
    sch = {"type": "object", "properties": out}
    if req:
        sch["required"] = req
    return sch


# Kept short: sent (and paid) on every model call.
TOOLS = {
    "memoria": (memoria_tool, "Memoria: buscar (#id), guardar, actualizar (id+texto) u olvidar.",
                P(accion="buscar|guardar|actualizar|olvidar", texto="", id="?",
                  tipo="?fact|preference|person|procedure")),
}
