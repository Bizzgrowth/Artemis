"""Aura's memory: what she must not forget, found by searching (never summarised, never compacted), zero API cost.

- Storage: store.py (SQLite). Memories are rows (kind: fact, preference, person, procedure, failure, correction);
  "olvidar" only marks them inactive. Every utterance, tool call and task outcome is already an event in the store.
- Recall: hybrid. FTS5 bm25 (words, accents ignored) + FTS5 trigram (misspelled names: «Grogbot» ~ «Grok Bot»)
  + cosine over local embeddings (multilingual-e5-small int8, run by embed_worker.py in the venv, ~10 ms/text).
  Results must clear a relevance bar: nothing irrelevant is injected (every token sent costs money).
- What is remembered, without any LLM: explicit facts/preferences («recuerda que…», or the `memoria` tool),
  people («mi socia se llama…»), corrections («no, eso no…» paired with what she had done), failures (a tool
  that failed for X and what worked after in the same task, or the task's final failure). Task requests are
  embedded too, so `context_for` can say "last time you asked this, X failed and Y worked".
- Memory that makes her faster (REQUISITOS «super asistente» 2): places («lugares»: the file, folder, app, web
  or window a tool opened or found, with the words the user called it; checked cheaply before use: gone ->
  "search, and if not found, ask"), recipes («recetas»: the tool calls that solved a request, user-specific
  parts as slots; a close match is a one-line hint, an exact match made only of safe acts is replayed by the
  engine without the model) and lessons («lecciones»: kind 'lesson': what failed, why and what worked).

    memory.remember(text, kind, source=None) -> id        memory.forget(id_or_text) -> str
    memory.recall(text, k=5) -> [ {id, kind, text, score, ...} ]   (< 30 ms warm; never blocks the GTK thread)
    memory.context_for(request, budget_tokens=300) -> str  (compact block for the task's user message, or "")
    memory.prefetch(text)   start embedding the request early (e.g. as soon as the utterance is transcribed)
    memory.attach()         subscribe to store events (derive memories from utterances, tools and tasks)
    memory.places_for(text) / memory.remember_place(kind, target, names, ...)        («lugares»)
    memory.recipe_for(text) / memory.replay_plan(text) / memory.replay_result(...)  («recetas»)
    memory.savings() -> {recetas, repeticiones, llamadas_ahorradas, pistas}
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
import unicodedata
import urllib.request
from pathlib import Path
from urllib.parse import quote, quote_plus

import rutas  # noqa: E402

import store

try:
    import numpy as np
except ImportError:  # the GUI's python has numpy; without it recall is FTS-only
    np = None

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
VENV_PY = Path(rutas.VENV_PY)  # .venv/bin/python, or .venv/Scripts/python.exe on Windows
MODEL_DIR = Path(os.environ.get("AURA_EMBED_DIR", rutas.model("multilingual-e5-small")))
MODEL = "e5-small-int8"
MODEL_FILES = {  # Xenova's ONNX export of intfloat/multilingual-e5-small (MIT); 135 MB in total
    "model_quantized.onnx": "https://huggingface.co/Xenova/multilingual-e5-small/resolve/main/onnx/model_quantized.onnx",
    "tokenizer.json": "https://huggingface.co/Xenova/multilingual-e5-small/resolve/main/tokenizer.json",
}
PREFIX = "query: "  # e5: symmetric matching (request <-> memory) uses "query: " on both sides
KINDS = ("fact", "preference", "person", "procedure", "failure", "correction", "lesson")
KIND_ES = {"fact": "dato", "preference": "preferencia", "person": "persona", "procedure": "cómo se hace",
           "failure": "fallo", "correction": "corrección", "lesson": "lección"}
KIND_ALIASES = {"dato": "fact", "preferencia": "preference", "persona": "person", "procedimiento": "procedure",
                "fallo": "failure", "correccion": "correction", "leccion": "lesson", "lecciones": "lesson",
                "lessons": "lesson"}
LESSON_KINDS = ("lesson", "procedure", "failure", "correction")  # consulted first: what not to repeat
# relevance bars (tuned on the Spanish test set in the scratchpad: see the MEMORIA report)
COS_MIN = 0.88  # cosine alone is enough
LEX_MIN = 0.6  # or this share of the request's content words is in the memory (exact, stem or fuzzy spelling)
COS_WITH_LEX = 0.78  # ... and the meaning is not unrelated
LEX_SOME, COS_WITH_SOME = 0.4, 0.85  # or some words + a close meaning
TASK_COS_MIN = 0.90  # a past task is "the same request"
# e5 cosines bunch up (0.75-0.90): a paraphrase of the right memory scored 0.86 and was dropped (20/12). The best
# candidate also counts when it clearly stands out from the rest: at least COS_TOP and COS_GAP above the second.
COS_TOP = 0.83
COS_GAP = 0.04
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
            win = sys.platform == "win32"  # Windows: UTF-8 both ways (-X utf8: -I ignores PYTHON* vars), no console
            self.proc = subprocess.Popen([str(VENV_PY), *(["-X", "utf8"] if win else []), "-I",
                                          str(HERE / "embed_worker.py"), str(MODEL_DIR)],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         text=True, bufsize=1, start_new_session=True,
                                         **({"encoding": "utf-8", "creationflags": 0x08000000} if win else {}))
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
                           "(SELECT ref FROM vectors WHERE src = 'task' AND model = ?) AND key NOT LIKE 'mejora:%' "
                           "UNION ALL SELECT 'place', CAST(id AS TEXT), names FROM places WHERE active = 1 AND "
                           "names != '' AND CAST(id AS TEXT) NOT IN (SELECT ref FROM vectors WHERE src = 'place' AND "
                           "model = ?) UNION ALL SELECT 'recipe', CAST(id AS TEXT), request FROM recipes WHERE "
                           "active = 1 AND CAST(id AS TEXT) NOT IN (SELECT ref FROM vectors WHERE src = 'recipe' AND "
                           "model = ?)", (MODEL, MODEL, MODEL, MODEL))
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
    kind = str(kind or "fact").strip().lower()
    kind = KIND_ALIASES.get(store.norm(kind), kind)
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
    for table, kv in (("places", "fresco_lugares"), ("recipes", "fresco_recetas")):  # places and recipes too
        tids = [r["id"] for r in store.query(f"SELECT id FROM {table} WHERE active = 1")]
        store.kv_set(kv, sorted(set((store.kv_get(kv) or []) + tids)))
        store.call(lambda con, table=table: con.execute(f"UPDATE {table} SET active = 0 WHERE active = 1")).result(5)
    _RECIPE_CACHE.clear()
    store.kv_set("fresco_desde", time.time())
    store.event("memory", {"op": "fresco", "n": len(ids)}, f"inicio fresco: {len(ids)} recuerdos apartados")
    return f"Inicio fresco: {len(ids)} recuerdos apartados (no borrados) y sin historial anterior."


def restaurar_fresco() -> str:
    ids = store.kv_get("fresco_memorias") or []
    if ids:
        store.call(lambda con: con.executemany("UPDATE memories SET active = 1 WHERE id = ?",
                                               [(i,) for i in ids])).result(5)
    store.kv_set("fresco_memorias", [])
    for table, kv in (("places", "fresco_lugares"), ("recipes", "fresco_recetas")):
        tids = store.kv_get(kv) or []
        if tids:
            store.call(lambda con, table=table, tids=tids: con.executemany(
                f"UPDATE {table} SET active = 1 WHERE id = ?", [(i,) for i in tids])).result(5)
        store.kv_set(kv, [])
    _RECIPE_CACHE.clear()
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
entra entrar entrame ve vete ir llevame lleva lanza lanzar ejecuta ejecutar inicia iniciar arranca arrancar
cierrame dime dame quiero quisiera hazme haz hacer mira mirar muestra muestrame revisa revisar cambia cambiar sube subir
baja bajar mandale manda mandar envia enviar conectate como cuando donde quien que cual cuanto cuantos algo esta este
eso esto tengo tiene tienes hay favor puedes podrias necesito ver lee leer ahora otra otro vez aqui alli ahi
porfa porfavor gracias aura""".split())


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
    ranked = sorted((c for i, c in cand.items() if c is not None and i in rows), reverse=True)
    best = ranked[0] if ranked else None
    top = [c for c in ranked if best - c <= 0.012]  # near-ties at the top (two memories about the same person)
    second = ranked[len(top)] if len(ranked) > len(top) else ((min(ranked) - 0.1) if ranked else 0.0)
    out = []
    for mid, cos in cand.items():
        r = rows.get(mid)
        if r is None or (kinds and r["kind"] not in kinds):
            continue
        lex = lexical(text, r["text"])
        if cos is not None:
            score = cos + 0.1 * lex
            ok = (cos >= COS_MIN or (lex >= LEX_MIN and cos >= COS_WITH_LEX)
                  or (lex >= LEX_SOME and cos >= COS_WITH_SOME)
                  or (cos in top and best >= COS_TOP and best - second >= COS_GAP))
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


def context_for(request: str, budget_tokens: int = 300, exclude_tasks=(), exclude_recipes=()) -> str:
    """The memories and past outcomes relevant to this request, compact, within budget. "" if nothing is relevant.
    By priority: the recipe that solved it before («Lo resolviste así antes: …»), lessons (what failed and what
    worked), the places it names (checked: a gone one says «búscalo; si no aparece, pregunta»), other memories,
    then past tasks. Call it on the task thread (it may wait ~25 ms for the request's vector); prefetch() makes
    it ~2 ms."""
    t0 = time.perf_counter()
    budget = int(budget_tokens * 3.5)
    used = 0

    def fits(ln: str) -> bool:
        nonlocal used
        if used + len(ln) + 12 > budget:
            return False
        used += len(ln) + 1
        return True

    lines: list[str] = []
    rec = None
    try:
        rec = recipe_for(request, exclude=exclude_recipes)
    except Exception as exc:  # noqa: BLE001  (a broken recipe never stops a task)
        LOG("receta:", type(exc).__name__, exc)
    if rec is not None:
        ln = _recipe_line(rec)
        if fits(ln):
            lines.append(ln)
            store.call(lambda con, rid=rec["id"]: con.execute("UPDATE recipes SET hints = hints + 1 WHERE id = ?",
                                                              (rid,)))
        else:
            rec = None
    mems = recall(request, k=6)
    mems.sort(key=lambda m: (m["kind"] not in LESSON_KINDS, -m["score"]))  # lessons first: what not to repeat
    sources = {m.get("source") for m in mems}
    learned = {q.group(1) for m in mems if m["kind"] == "lesson" for q in [re.search(r"«([^»]+)»", m["text"])] if q}
    mem_lines = []
    for m in mems:
        q = re.search(r"«([^»]+)»", m["text"])
        if m["kind"] == "correction" and q and q.group(1) in learned:
            continue  # the lesson from that correction already says it, with what worked after
        label = KIND_ES.get(m["kind"], m["kind"])
        body = re.sub(rf"^(?:{label}|{m['kind']})\s*:\s*", "", m["text"], flags=re.I)  # «Corrección: …»
        mem_lines.append((m["kind"] in LESSON_KINDS, f"- {label}: {_clip(body, 220)}"))
    for _lesson, ln in [x for x in mem_lines if x[0]]:
        if fits(ln):
            lines.append(ln)
    places: list[dict] = []
    try:
        places = places_for(request)
    except Exception as exc:  # noqa: BLE001
        LOG("lugares:", type(exc).__name__, exc)
    shown = lines[0] if rec is not None else ""
    for p in places:
        if _place_obvious(request, p) or (p.get("exists") is not False and _short_path(p["target"]) in shown):
            continue
        ln = _place_line(p)
        if fits(ln):
            lines.append(ln)
    for _lesson, ln in [x for x in mem_lines if not x[0]]:
        if fits(ln):
            lines.append(ln)
    block = ["[Memoria]", *lines] if lines else []
    past = []
    skip = set(exclude_tasks or ()) | ({rec["task"]} if rec is not None and rec.get("task") else set())
    same = " ".join(_req_tokens(request)[0])
    for t in related_tasks(request, k=3, exclude=skip):
        if t["key"] in sources:  # a memory above already tells what happened there
            continue
        if rec is not None and t["state"] == "done" and " ".join(_req_tokens(t["text"] or "")[0]) == same:
            continue  # the recipe above already says how it went well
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
        if not fits(ln):
            break
        past.append(ln)
    if past:
        block += ["[Antes]", *past]
    out = "\n".join(block)
    store.event("recall", {"ms": round((time.perf_counter() - t0) * 1000, 1), "mems": [m["id"] for m in mems],
                           "tasks": len(past), "recipe": rec["id"] if rec is not None else None,
                           "places": [p["id"] for p in places], "tokens": _tok_est(out) if out else 0}, None)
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


# ------------------------------------------------------------------ places («lugares»)
# What a tool opened or found (a file, a folder, an app, a site, a window), with the words the user called it.
# Before a task the matching ones go in the memory block; each is checked cheaply first (the path exists, the app
# is installed): a gone one is said as gone ("search; if not found, ask") and made inactive (never deleted).

PLACE_ES = {"file": "archivo", "folder": "carpeta", "app": "app", "web": "web", "window": "ventana"}
HOME = str(Path.home())
APP_CHECK = None  # fn(app name) -> True / False / None (unknown); None here = the desktop's own app list (cached)
_APP_SEEN: dict[str, tuple[float, object]] = {}
RX_APP_NAME = re.compile(r"(?:la app de escritorio|el navegador) (.+?)(?: \(entendí «[^»]*»\))?(?::| ya estaba| \(no "
                         r"puedo)")
RX_URLISH = re.compile(r"^(?:https?://)?((?:[\w-]+\.)+[a-z]{2,})(/\S*)?$", re.I)
TLD_WORDS = {"www", "com", "org", "net", "es", "co", "io", "app", "html", "htm", "php", "mx", "ar", "cl", "pe"}


def _is_path(v) -> bool:
    return isinstance(v, str) and bool(re.match(r"^(?:[a-zA-Z]:[\\/]|\\\\|/|~(?:[\\/]|$))", v.strip()))


def _short_path(p: str) -> str:
    """The home folder as «~»: fewer tokens and no user name; archivos(abrir=~/…) expands it back."""
    if p and len(HOME) > 3 and os.path.normcase(p).startswith(os.path.normcase(HOME)) and \
            p[len(HOME):len(HOME) + 1] in ("\\", "/"):
        return "~" + p[len(HOME):]
    return p


def _tnorm(kind: str, target: str) -> str:
    if kind in ("file", "folder"):
        return os.path.normcase(os.path.normpath(target))
    if kind == "web":
        m = RX_URLISH.match(target.strip())
        if m:
            host = re.sub(r"^www\.", "", m.group(1).lower())
            return host + (m.group(2) or "").rstrip("/")
        return target.strip().lower()
    return store.norm(target)


def _target_words(kind: str, target: str) -> str:
    """The words of a place's own name: «ventas 2026» for …/Ventas_2026.xlsx, «bancolombia» for bancolombia.com."""
    if kind in ("file", "folder"):
        base = os.path.basename(target.rstrip("\\/")) or target
        if kind == "file":
            base = os.path.splitext(base)[0]
        return " ".join(w for w in re.split(r"[\W_]+", base) if w)
    if kind == "web":
        m = RX_URLISH.match(target.strip())
        host, path = (m.group(1), m.group(2) or "") if m else (target, "")
        words = [w for w in host.lower().split(".") if w not in TLD_WORDS]
        return " ".join(words + [w for w in re.split(r"[\W_]+", path) if w][:6])
    return target


def places_from_call(name: str, args: dict | None, text: str = "") -> list[tuple[str, str, str, dict]]:
    """[(kind, target, tool, args to reach it)] that a successful tool call opened or found."""
    a = args or {}
    out = []
    acc = store.norm(str(a.get("accion") or ""))
    if name in ("archivos", "abrir_archivo") and (a.get("abrir") or a.get("ruta")):
        p = os.path.expandvars(os.path.expanduser(str(a.get("abrir") or a.get("ruta")).strip().strip('"')))
        if _is_path(p) or os.path.isabs(p):
            out.append(("folder" if os.path.isdir(p) else "file", p, "archivos", {"abrir": p}))
    elif name in ("archivos", "buscar_archivos") and (a.get("buscar") or a.get("nombre")):
        m = re.search(r"\b1 resultado\(s\):\s*\n([^\n]+)", text or "")  # found exactly one: that is the place
        p = m.group(1).strip().split("  (", 1)[0].strip() if m else ""  # «/ruta  (12 KB, mod …)» (buscar.py)
        if p and _is_path(p):
            out.append(("folder" if os.path.isdir(p) else "file", p, "archivos", {"abrir": p}))
    elif name == "abrir_app" and a.get("nombre"):
        m = RX_APP_NAME.search(text or "")
        nm = (m.group(1).strip() if m else str(a["nombre"]).strip())[:80]
        out.append(("app", nm, "abrir_app", {"nombre": nm}))
    elif name == "abrir_web" or (name == "navegador" and acc == "abrir"):
        u = str(a.get("url_o_busqueda") or a.get("url") or "").strip()
        if RX_URLISH.match(u) and "?" not in u:  # a site, not a search
            t = re.sub(r"^https?://", "", u, flags=re.I).rstrip("/")
            out.append(("web", t, "abrir_web", {"url_o_busqueda": t}))
    elif name == "ventana" and acc in ("enfocar", ""):
        w = str(a.get("ventana") or a.get("titulo") or "").strip()
        if w and not w.lower().startswith("0x"):
            out.append(("window", w[:80], "ventana", {"accion": "enfocar", "ventana": w[:80]}))
    return out


def _merge_names(old: str | None, new: str) -> str:
    """The phrases the user used for it, newest first, without repeats (at most 5)."""
    phrases = [new] + [x for x in (old or "").split(" | ") if x]
    out, seen = [], set()
    for ph in phrases:
        k = store.norm(ph)
        if k and k not in seen:
            seen.add(k)
            out.append(ph.strip())
    return " | ".join(out[:5])[:300]


def remember_place(kind: str, target: str, names: str = "", tool: str = "", args: dict | None = None,
                   source: str | None = None, wait: float = 2.0) -> int | None:
    """Save (or refresh) a place: a repeat counts a use, adds the new words and makes it active again."""
    target = (target or "").strip()
    if kind not in PLACE_ES or not target:
        return None
    names = _clip(store.redact(names or _target_words(kind, target)), 120)
    tn = _tnorm(kind, target)
    now = time.time()
    aj = json.dumps(store.clean(args or {}), ensure_ascii=False)

    def write(con):
        row = con.execute("SELECT id, names FROM places WHERE kind = ? AND tnorm = ?", (kind, tn)).fetchone()
        if row:
            nm = _merge_names(row[1], names)
            con.execute("UPDATE places SET names = ?, target = ?, tool = ?, args = ?, uses = uses + 1, last_used = ?, "
                        "missing = 0, active = 1, source = ? WHERE id = ?", (nm, target, tool, aj, now, source, row[0]))
            return row[0], nm
        cur = con.execute("INSERT INTO places(ts, kind, target, tnorm, names, tool, args, uses, last_used, missing, "
                          "active, source) VALUES (?,?,?,?,?,?,?,1,?,0,1,?)",
                          (now, kind, target, tn, names, tool, aj, now, source))
        return cur.lastrowid, names

    try:
        pid, nm = store.call(write).result(wait)
    except Exception:  # noqa: BLE001
        return None
    store.event("memory", {"op": "lugar", "kind": kind, "id": pid}, f"{nm} = {_short_path(target)}")
    if np is not None:
        EMB.submit([nm], lambda arr, pid=pid: arr is not None and _INDEX.save("place", str(pid), arr[0]))
    return pid


def _app_installed(name: str):
    """True / False, or None while unknown (checked in the background: never blocks a lookup)."""
    if APP_CHECK is not None:
        return APP_CHECK(name)
    hit = _APP_SEEN.get(name)
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
    st = sys.modules.get("system_tools")
    fn = getattr(st, "find_app", None) if st is not None else None
    if fn is None:
        return None
    _APP_SEEN[name] = (time.monotonic() - 590, None)  # in flight: unknown now, asked again in 10 s at most

    def run():
        try:
            v = fn(name) is not None
        except Exception:  # noqa: BLE001
            v = None
        _APP_SEEN[name] = (time.monotonic(), v)
    threading.Thread(target=run, name="aura-lugar-app", daemon=True).start()
    return None


def check_place(p: dict):
    """Does it still exist? True / False / None (cannot tell cheaply: network paths, sites, windows)."""
    kind, target = p["kind"], p["target"]
    if kind in ("file", "folder"):
        if target.startswith(("\\\\", "//")):
            return None  # a network share could hang the lookup
        return os.path.isdir(target) if kind == "folder" else os.path.exists(target)
    if kind == "app":
        return _app_installed(target)
    return None


def places_for(request: str, k: int = 3, wait: float | None = None, check: bool = True) -> list[dict]:
    """Active places the request names (its words, or the meaning when embeddings are there), best first. Each
    comes with "exists" (True / False / None); a gone one is made inactive right away (it is said once)."""
    request = (request or "").strip()
    if not request:
        return []
    if wait is None:
        wait = 0.0 if _on_main_thread() else 0.25
    cand: dict[int, float | None] = {}
    fts = _fts("places_fts", store.fts_query(request), 30)
    rank = {int(pid): 1 - i / len(fts) for i, (pid, _s) in enumerate(fts)}  # bm25 order: ties go to rarer words
    for pid in rank:
        cand[pid] = None
    qv = EMB.query_vec(request, wait) if np is not None else None
    for ref, cos in _INDEX.top("place", qv, 10):
        cand[int(ref)] = cos
    if not cand:
        return []
    ids = list(cand)
    rows = store.query(f"SELECT id, kind, target, names, tool, args, uses, last_used FROM places WHERE active = 1 AND "
                       f"id IN ({','.join('?' * len(ids))})", ids)
    out = []
    for r in rows:
        cos = cand.get(r["id"])
        lex = lexical(request, f"{(r['names'] or '').replace(' | ', ' ')} {_target_words(r['kind'], r['target'])}")
        ok = lex >= LEX_MIN or (cos is not None and (cos >= COS_MIN or (lex >= LEX_SOME and cos >= COS_WITH_SOME)))
        if ok:
            r["lex"], r["cos"] = round(lex, 2), cos
            r["score"] = lex + 0.5 * (cos or 0) + 0.05 * rank.get(r["id"], 0) + 0.01 * min(r["uses"] or 0, 10)
            out.append(r)
    out.sort(key=lambda r: (-r["score"], -(r["last_used"] or 0)))
    out = [r for r in out if r["score"] >= out[0]["score"] - 0.2][:k] if out else []  # only the clear best ones
    for r in out:
        r["exists"] = check_place(r) if check else None
        if r["exists"] is False:
            store.call(lambda con, pid=r["id"]: con.execute(
                "UPDATE places SET active = 0, missing = 1 WHERE id = ?", (pid,)))
            store.event("memory", {"op": "lugar_perdido", "kind": r["kind"], "id": r["id"]},
                        f"{r['names']} = {_short_path(r['target'])}")
    return out


def _place_line(p: dict) -> str:
    name = _clip((p.get("names") or "").split(" | ")[0], 50)
    where = _clip(_short_path(p["target"]), 110)
    what = PLACE_ES.get(p["kind"], p["kind"])
    if p.get("exists") is False:
        if p["kind"] == "app":
            return (f"- lugar «{name}»: la app {where} ya no está instalada; mira apps_instaladas y, si no aparece, "
                    "pregunta.")
        look = _target_words(p["kind"], p["target"]) or name
        return (f"- lugar «{name}»: estaba en {where} y ya no está; búscalo (archivos buscar={_clip(look, 30)}) y, "
                "si no aparece, pregunta dónde está.")
    return f"- lugar «{name}»: {where} ({what})"


def _place_obvious(request: str, p: dict) -> bool:
    """A site/app/window the request already names by its own name («abre youtube» -> youtube.com): no line."""
    if p["kind"] in ("file", "folder") or p.get("exists") is False:
        return False
    tw = _target_words(p["kind"], p["target"])
    return bool(_content_words(tw)) and lexical(tw, request) >= 0.99


# ------------------------------------------------------------------ recipes («recetas»)
# The tool calls that solved a request, keyed by the request (its words as a template with slots, and its
# embedding). A close match is a one-line hint; an exact match made only of safe acts can be replayed by the
# engine (engine._replay) without the model, every step through the same mode policy, falling back at the first
# difference.

REPLAY_ACTIONS: dict[str, tuple | None] = {  # tool -> actions that may be replayed (None = any)
    "abrir_app": None, "abrir_web": None, "pantalla_completa_video": None, "archivos": None, "abrir_archivo": None,
    "pestanas": ("cambiar",),
    "ventana": ("enfocar", "maximizar", "minimizar", "restaurar", "pantalla_completa", "salir_pantalla_completa",
                "mitad_izquierda", "mitad_derecha"),
    "media": ("play", "pause", "toggle", "next", "prev", "reproducir", "pausar", "siguiente", "anterior"),
    "volumen": ("subir", "bajar", "fijar", "silenciar", "activar"),
}
REPLAY_CATS = {"interfaz", "media", "apps"}  # tasks.CATEGORIES that never send, pay, delete, install or run code
EPHEMERAL = {"id", "xid", "n", "x", "y", "tab", "elemento"}  # change every time: never replayed, shown as «…»
META_TOOLS = {"memoria", "canal", "aura_diagnostico", "mejora", "encargo", "novedades", "aura_interfaz",
              "uso_membresia", "aura_reiniciar", "aura_mejorar", "agente_terminal", "terminal_escribir"}
FILLERS = {"aura", "por", "favor", "porfa", "porfavor", "gracias", "oye", "hey", "please"}
JOINERS = (" ", "+", "%20", "-", "_")
RECIPE_COS = 0.92  # a recipe for a request that is not the same words: the meaning must be this close
RX_NOT_DONE = re.compile(r"(?i)\b(no pude|no encontr|no consegu|no se puede|no existe|no est[aá] instalad|fall[oó]|"
                         r"dime si sigo|de otra forma|no lo hice|no permitido)")
_RECIPE_CACHE: dict = {}


def _category(name: str, args: dict) -> str:
    try:
        import tasks
        return tasks.classify(name, args)
    except Exception:  # noqa: BLE001
        return "desconocida"


def _fold(s: str) -> str:
    """Lowercase without accents, one character per character (indexes stay valid in the original)."""
    return "".join((unicodedata.normalize("NFKD", c) or c)[0].lower()[:1] for c in s)


def _req_tokens(text: str) -> tuple[list[str], list[str]]:
    """(normalised words, the same words as said) of a request, without «aura», «por favor»… at its ends."""
    pairs = [(store.norm(w), w) for w in re.findall(r"\w+", unicodedata.normalize("NFC", text or ""))]
    pairs = [(n, o) for n, o in pairs if n and " " not in n]
    while pairs and pairs[0][0] in FILLERS:
        pairs.pop(0)
    while pairs and pairs[-1][0] in FILLERS:
        pairs.pop()
    return [n for n, _o in pairs], [o for _n, o in pairs]


def _is_content(t: str) -> bool:
    return t.isdigit() or (len(t) >= 3 and t not in store.STOP and t not in VERBS)


def _recipe_steps(steps: list[dict]) -> list[list]:
    """The calls worth repeating: the ones that worked, no meta tools, no repeats; only acts when there are acts
    (the looks before them were how she found what she now knows)."""
    out: list[list] = []
    for s in steps:
        if not s.get("ok") or not s.get("name") or s["name"] in META_TOOLS:
            continue
        args = {str(k): v for k, v in (s.get("args") or {}).items() if not str(k).startswith("_")}
        step = [s["name"], store.clean(args)]
        if out and out[-1] == step:
            continue
        out.append(step)
    cats = [_category(n, a) for n, a in out]
    if any(c != "lectura" for c in cats):
        out = [s for s, c in zip(out, cats) if c != "lectura"]
    return out[-8:]


def _host_end(v: str) -> int:
    m = RX_URLISH.match(v.strip()) or re.match(r"^(?:https?://)?((?:[\w-]+\.)+[a-z]{2,})", v.strip(), re.I)
    return m.end(1) if m else 0


def _slots(ntoks: list[str], steps: list[list]) -> list[dict]:
    """Words of the request that reappear inside an argument (a search text, a volume level): slots. A value that
    IS the word (abrir_app nombre=excel), a site's host or a path is what the request means: never a slot."""
    used: set[int] = set()
    slots = []
    for L in (4, 3, 2, 1):
        for i in range(len(ntoks) - L + 1):
            if any(j in used for j in range(i, i + L)) or not _is_content(ntoks[i]) or not _is_content(ntoks[i + L - 1]):
                continue
            where = []
            for si, (_name, args) in enumerate(steps):
                for k, v in args.items():
                    if k == "accion" or k in EPHEMERAL or isinstance(v, bool) or _is_path(v):
                        continue
                    num = isinstance(v, (int, float))
                    if not (isinstance(v, str) or num):
                        continue
                    sv = str(v)
                    fv = _fold(sv)
                    hend = 0 if num else _host_end(sv)
                    for j in JOINERS:
                        needle = j.join(ntoks[i:i + L])
                        hit = None
                        for m in re.finditer(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", fv):
                            if m.start() >= hend:
                                hit = m
                                break
                        if hit is None:
                            continue
                        if fv.strip() == needle and not (L == 1 and ntoks[i].isdigit()):
                            break  # the whole value: what it is, not a detail of it
                        if L == 1:  # one word says nothing about how words are joined there: the value does
                            j = "%20" if "%20" in sv else "+" if " " not in sv and re.search(r"[?=&/]", sv) else " "
                        where.append([si, k, j, sv[hit.start():hit.end()], num])
                        break
            if where:
                slots.append({"i": i, "n": L, "where": where})
                used.update(range(i, i + L))
    slots.sort(key=lambda s: s["i"])
    return slots


def _template(ntoks: list[str], slots: list[dict]) -> str:
    toks = list(ntoks)
    for n in range(len(slots) - 1, -1, -1):
        s = slots[n]
        toks[s["i"]:s["i"] + s["n"]] = ["{%d}" % n]
    return " ".join(toks)


def _match(tmpl: str, ntoks: list[str]) -> list[tuple[int, int]] | None:
    """The (start, end) word span of each slot when the request fits the template exactly, else None."""
    s = " ".join(ntoks)
    if "{" not in tmpl:
        return [] if tmpl == s else None
    parts, n = [], 0
    for t in tmpl.split(" "):
        m = re.fullmatch(r"\{(\d+)\}", t)
        if m:
            parts.append(f"(?P<s{m.group(1)}>.+?)")
            n += 1
        else:
            parts.append(re.escape(t))
    m = re.fullmatch(" ".join(parts), s)
    if not m:
        return None
    spans = []
    for k in range(n):
        a, b = m.span(f"s{k}")
        i = s[:a].count(" ")
        j = i + s[a:b].count(" ") + 1
        if j - i > 5:  # a slot is a detail (a word or a few), not a whole new request
            return None
        spans.append((i, j))
    return spans


def _fill(steps: list[list], slots: list[dict], spans, otoks: list[str], answer: str):
    """The recipe's steps and answer with this request's values in its slots; None if a value does not fit."""
    steps = json.loads(json.dumps(steps))
    for s, (i, j) in zip(slots, spans):
        words = otoks[i:j]
        text = " ".join(words)
        for si, k, joiner, raw, num in s["where"]:
            v = steps[si][1].get(k)
            if num:
                if not (len(words) == 1 and words[0].isdigit()):
                    return None
                steps[si][1][k] = int(words[0])
                continue
            if not re.fullmatch(r"[\w .,'-]+", text):
                return None
            new = quote_plus(text) if joiner == "+" else quote(text) if joiner == "%20" else joiner.join(words)
            if raw.islower():
                new = new.lower()
            steps[si][1][k] = str(v).replace(raw, new)
        if s.get("orig") and answer:
            answer = re.sub(re.escape(s["orig"]), lambda _m, text=text: text, answer, flags=re.I)
    return steps, answer


def record_recipe(request: str, steps: list[dict], answer: str = "", task: str | None = None,
                  llm_calls: int = 0, wait: float = 2.0) -> int | None:
    """Keep what solved a request (steps: [{name, args, ok}] in order). A repeat updates the steps (the newest way
    that worked), counts one more success and allows replay again."""
    rsteps = _recipe_steps(steps)
    ntoks, otoks = _req_tokens(request)
    if not rsteps or not any(len(t) >= 3 and t not in store.STOP and t not in VERBS for t in ntoks):
        return None  # «ábrelo otra vez» names nothing: what it did depends on the conversation, not a recipe
    slots = _slots(ntoks, rsteps)
    for s in slots:
        s["orig"] = " ".join(otoks[s["i"]:s["i"] + s["n"]])
    in_slot = {k for s in slots for k in range(s["i"], s["i"] + s["n"])}
    literal = [t for k, t in enumerate(ntoks) if k not in in_slot and len(t) >= 3 and t not in store.STOP
               and t not in VERBS]
    if slots and (not literal or len(slots) > 2):
        slots = []  # «abre {0}» would match anything: only the exact words then
    tmpl = _template(ntoks, slots)
    now = time.time()
    row = (now, _clip(store.redact(request), 300), tmpl, json.dumps(slots, ensure_ascii=False),
           json.dumps(rsteps, ensure_ascii=False), _clip(store.redact(answer or ""), 300), task, int(llm_calls or 0),
           now)

    def write(con):
        con.execute("INSERT INTO recipes(ts, request, tmpl, slots, steps, answer, task, llm_calls, ok, fails, replay, "
                    "last_used, active) VALUES (?,?,?,?,?,?,?,?,1,0,1,?,1) ON CONFLICT(tmpl) DO UPDATE SET "
                    "request = excluded.request, slots = excluded.slots, steps = excluded.steps, "
                    "answer = excluded.answer, task = excluded.task, "
                    "llm_calls = max(recipes.llm_calls, excluded.llm_calls), ok = recipes.ok + 1, replay = 1, "
                    "last_used = excluded.last_used, active = 1", row)
        return con.execute("SELECT id FROM recipes WHERE tmpl = ?", (tmpl,)).fetchone()[0]

    try:
        rid = store.call(write).result(wait)
    except Exception:  # noqa: BLE001
        return None
    _RECIPE_CACHE.clear()
    store.event("memory", {"op": "receta", "id": rid, "steps": len(rsteps), "slots": len(slots), "task": task},
                f"{tmpl} -> {' ; '.join(n for n, _a in rsteps)}")
    if np is not None:
        EMB.submit([request], lambda arr, rid=rid: arr is not None and _INDEX.save("recipe", str(rid), arr[0]))
    return rid


def disable_recipe_of(task: str | None) -> None:
    """The user corrected what that task did: its recipe is neither hinted nor replayed any more (kept, inactive)."""
    if task:
        store.call(lambda con: con.execute("UPDATE recipes SET active = 0, replay = 0 WHERE task = ?", (task,)))
        _RECIPE_CACHE.clear()


def recipe_for(request: str, wait: float | None = None, exclude=()) -> dict | None:
    """The recipe for this request: an exact fit of its template (steps filled with this request's values), or the
    same meaning (embedding >= RECIPE_COS with shared words, or most words in common both ways). None if none."""
    ntoks, otoks = _req_tokens(request)
    if not ntoks:
        return None
    key = (" ".join(ntoks), tuple(sorted(exclude or ())))
    hit = _RECIPE_CACHE.get(key)
    if hit and time.monotonic() - hit[0] < 3:
        return hit[1]
    if wait is None:
        wait = 0.0 if _on_main_thread() else 0.25
    cand: dict[int, float | None] = {}
    for r in store.query("SELECT id FROM recipes WHERE tmpl = ? AND active = 1", (" ".join(ntoks),)):
        cand[int(r["id"])] = None
    for rid, _s in _fts("recipes_fts", store.fts_query(request), 20):
        cand.setdefault(int(rid), None)
    qv = EMB.query_vec(request, wait) if np is not None else None
    for ref, cos in _INDEX.top("recipe", qv, 8):
        cand[int(ref)] = cos
    for rid in list(cand):
        if rid in (exclude or ()):
            cand.pop(rid)
    best = None
    if cand:
        ids = list(cand)
        rows = store.query(f"SELECT id, request, tmpl, slots, steps, answer, task, llm_calls, ok, fails, replay, "
                           f"replays FROM recipes WHERE active = 1 AND id IN ({','.join('?' * len(ids))})", ids)
        for r in rows:
            slots = json.loads(r["slots"] or "[]")
            steps = json.loads(r["steps"] or "[]")
            spans = _match(r["tmpl"], ntoks) if len(slots) == r["tmpl"].count("{") else None
            filled = _fill(steps, slots, spans, otoks, r["answer"] or "") if spans is not None else None
            if filled is not None:
                score, exact = 2.0 + 0.01 * min(r["ok"], 10), True
                steps, answer = filled
            else:
                cos = cand.get(r["id"])
                lex = min(lexical(request, r["request"]), lexical(r["request"], request))
                if not ((cos is not None and cos >= RECIPE_COS and lex >= 0.5)
                        or (lex >= 0.75 and (cos is None or cos >= COS_WITH_LEX))):
                    continue
                score, exact, answer = 0.5 * (cos if cos is not None else 0.8) + 0.5 * lex, False, r["answer"] or ""
            if best is None or score > best["score"]:
                best = {"id": r["id"], "request": r["request"], "steps": steps, "answer": answer, "exact": exact,
                        "score": round(score, 3), "replay_ok": bool(r["replay"]), "llm_calls": r["llm_calls"] or 0,
                        "task": r["task"], "ok": r["ok"], "fails": r["fails"], "replays": r["replays"]}
    _RECIPE_CACHE[key] = (time.monotonic(), best)
    if len(_RECIPE_CACHE) > 64:
        _RECIPE_CACHE.pop(next(iter(_RECIPE_CACHE)))
    return best


def replayable(name: str, args: dict) -> bool:
    """A step the engine may repeat without the model: deterministic (no element ids), safe (opens, focuses, plays,
    sets the volume: never sends, pays, deletes, installs, writes or runs commands) and still possible."""
    if name not in REPLAY_ACTIONS or not isinstance(args, dict) or any(k in EPHEMERAL for k in args):
        return False
    acc = store.norm(str(args.get("accion") or ""))
    if name == "archivos":
        p = args.get("abrir")
        if not p or args.get("buscar") or not os.path.exists(os.path.expandvars(os.path.expanduser(str(p)))):
            return False
    elif name == "abrir_archivo":
        if not os.path.exists(os.path.expandvars(os.path.expanduser(str(args.get("ruta") or "")))):
            return False
    elif REPLAY_ACTIONS[name] is not None and acc not in REPLAY_ACTIONS[name]:
        return False
    if name == "media" and args.get("pestana"):
        return False
    if name == "ventana" and str(args.get("ventana") or "").lower().startswith("0x"):
        return False
    return _category(name, args) in REPLAY_CATS


ACK_WORDS = set("""listo lista hecho hecha abri abierto abierta puse busque subi baje pause quite active silencie
cambie maximice minimice enfoque restaure mostre deje volvi ahora tienes aqui delante pantalla completa ventana
pestana navegador app""".split())  # unaccented: compared with store.norm


def _safe_answer(answer: str, request: str, steps: list) -> str:
    """The recorded answer, only if it says nothing she read that time (a song's name, a count…): its words must
    come from the request, the steps or a plain «listo, abrí…». Otherwise a plain «Listo.»"""
    known = " ".join([request] + [str(v) for _n, a in steps for v in (a or {}).values()])
    extra = [w for w in _content_words(answer) if w not in ACK_WORDS and lexical(w, known) < 0.99]
    return answer if answer and not extra else "Listo."


def replay_plan(request: str) -> dict | None:
    """The recipe the engine may replay for this request without the model: an exact fit, still allowed (it never
    failed a replay since it last worked, nobody corrected it), a request that says what (not «ábrelo otra vez»:
    that depends on the conversation) and every step replayable. None otherwise."""
    r = recipe_for(request)
    if not r or not r["exact"] or not r["replay_ok"] or not r["steps"]:
        return None
    if not any(len(t) >= 3 and t not in store.STOP and t not in VERBS for t in _req_tokens(request)[0]):
        return None
    for n, a in r["steps"]:
        if not replayable(n, a):
            return None
        named = str(a.get("ventana") or a.get("titulo") or "") if n in ("ventana", "pestanas") else ""
        if named and lexical(named, request) < 0.5:
            return None  # «maximiza la ventana» meant the one in front then, not necessarily now
    return {**r, "answer": _safe_answer(r["answer"], request, r["steps"])}


def replay_result(rid: int, ok: bool, steps_done: int, ms: float, saved_calls: int = 0, task=None,
                  why: str = "") -> None:
    """After a replay: count it (and the model calls it saved), or stop replaying it until it works again."""
    if ok:
        store.call(lambda con: con.execute("UPDATE recipes SET replays = replays + 1, saved_calls = saved_calls + ?, "
                                           "last_used = ? WHERE id = ?", (int(saved_calls), time.time(), rid)))
    else:
        store.call(lambda con: con.execute("UPDATE recipes SET fails = fails + 1, replay = 0 WHERE id = ?", (rid,)))
    _RECIPE_CACHE.clear()
    store.event("replay", {"recipe": rid, "ok": bool(ok), "steps": steps_done, "ms": round(ms, 1),
                           "saved_calls": int(saved_calls) if ok else 0, "why": why[:200]},
                "receta repetida" if ok else f"receta: falló el paso {steps_done + 1}", task=task)


def savings() -> dict:
    """What recipes saved so far: replays without the model, model calls not made, hints given."""
    r = store.query("SELECT count(*) AS recetas, coalesce(sum(replays), 0) AS repeticiones, "
                    "coalesce(sum(saved_calls), 0) AS llamadas_ahorradas, coalesce(sum(hints), 0) AS pistas "
                    "FROM recipes WHERE active = 1")
    return r[0] if r else {}


def _fmt_step(name: str, args: dict) -> str:
    parts = []
    for k, v in (args or {}).items():
        if str(k).startswith("_") or v in (None, ""):
            continue
        if k in EPHEMERAL:
            v = "…"
        elif _is_path(v):
            v = _short_path(v.strip())  # whole: the model passes it back as it is
        else:
            v = _clip(str(v), 70)
        parts.append(f"{k}={v}")
    return f"{name}({', '.join(parts)})"


def _gone_paths(steps: list) -> list[str]:
    out = []
    for n, a in steps:
        p = (a or {}).get("abrir") if n == "archivos" else (a or {}).get("ruta") if n == "abrir_archivo" else None
        if _is_path(p) and not p.startswith(("\\\\", "//")) and \
                not os.path.exists(os.path.expandvars(os.path.expanduser(p))):
            out.append(p)
    return out


def _recipe_line(r: dict) -> str:
    gone = _gone_paths(r["steps"])
    if gone:  # the way it worked points at something that moved: search, then ask
        look = _target_words("file", gone[0]) or "nombre"
        return (f"- Lo resolviste así antes («{_clip(r['request'], 60)}») abriendo {_short_path(gone[0])}, pero ya no "
                f"está: búscalo (archivos buscar={_clip(look, 30)}) y, si no aparece, pregunta dónde está.")
    steps = [_fmt_step(n, a) for n, a in r["steps"]]
    more = f" …+{len(steps) - 5}" if len(steps) > 5 else ""
    return f"- Lo resolviste así antes («{_clip(r['request'], 60)}»): {' → '.join(steps[:5])}{more}"


# ------------------------------------------------------------------ deriving memories from events (no LLM)

RX_REMEMBER = re.compile(r"^(?:aura[,.]?\s+)?(?:recuerda|acu[eé]rdate(?: de)?|apunta|anota|no olvides|ten en cuenta|"
                         r"quiero que sepas)\s+(?:que\s+)?(.{6,})$", re.I)
RX_PREF = re.compile(r"\b(prefiero|me gusta(?:ría)?|no me gusta|odio|siempre (?:quiero|usa|abre)|nunca (?:me )?"
                     r"(?:abras|uses|hagas|digas|pongas))\b", re.I)
RX_PERSON = re.compile(r"\b(?:mi|nuestr[oa])\s+(esposa|esposo|novia|novio|socia|socio|jefe|jefa|hermana|hermano|madre|"
                       r"padre|mamá|papá|hija|hijo|amiga|amigo|ceo|cto|cliente|asistente)\s+(?:se llama|es)\s+"
                       r"([A-ZÁÉÍÓÚÑ][\wáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+)?)")
RX_NAMED = re.compile(r"\b([A-ZÁÉÍÓÚÑ][\wáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+)?)\s+es\s+(?:mi|nuestr[oa])\s+(\w+)")
RX_CORRECTION = re.compile(r"^(?:aura[,.]?\s+)?"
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
        self.steps: dict[str, list[dict]] = {}  # task key -> its tool calls in order (places, recipes)
        self.llm: dict[str, int] = {}  # task key -> model calls (what a recipe saves next time)
        self.sources: dict[str, str] = {}  # task key -> voice / text / claude…
        self.fix: dict | None = None  # the last correction: the next task that works makes it a lesson

    def attach(self) -> None:
        if self.handle is None:
            self.handle = store.subscribe(self.q.put, kinds={"utterance", "route", "tool", "task_state",
                                                            "correction", "llm_call"})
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
        elif kind == "llm_call" and task:
            self.llm[task] = self.llm.get(task, 0) + 1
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
<<<<<<< nuestro
        if RX_CORRECTION.match(text) and self.last_ended and time.time() - self.last_ended["t"] < 180:
            self.correction(text, None)

    def correction(self, said: str, task) -> None:
        prev = self.last_ended or {}
        req = prev.get("text") or ""
        did = prev.get("result") or ""
        mem = f"Corrección: a «{_clip(req, 80)}» respondí/hice «{_clip(did, 100)}» y el usuario dijo «{_clip(said, 140)}»"
        remember(mem, "correction", source=prev.get("task"))
        disable_recipe_of(prev.get("task"))  # what she did there was wrong: not a recipe
        if req:
            self.fix = {"task": prev.get("task"), "req": req, "did": did, "said": said, "t": time.time()}
        store.event("correction", {"auto": True, "task": prev.get("task"), "request": req, "did": did}, said,
                    task=prev.get("task"))

    def tool(self, task: str, data: dict, text: str) -> None:
        name, target = data.get("name"), str(data.get("target") or "")
        ok = data.get("ok") is not False
        steps = self.steps.setdefault(task, [])
        if len(steps) < 60:
            steps.append({"name": name, "args": dict(data.get("args") or {}), "ok": ok, "text": text[:600]})
        if len(self.steps) > 40:  # tasks that never ended (a crash): drop the oldest
            self.steps.pop(next(iter(self.steps)), None)
        if not ok:
=======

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
>>>>>>> linux
            self.fails.setdefault(task, []).append({"name": name, "target": target, "text": text})
            return
        fails = self.fails.get(task)
        if fails and name not in ("ventanas", "elementos", "leer", "pestanas", "snapshot", "esperar"):
            f = fails[-1]
            req = self.texts.get(task, "")
            why = _clip(f["text"].split(":", 1)[-1], 80)
            remember(f"Para «{_clip(req or f['target'], 70)}»: {f['name']}({_clip(f['target'], 40)}) falló "
                     f"({why}); funcionó {name}({_clip(target, 50)})", "lesson", source=task,
                     data={"request": req, "failed": f"{f['name']}({f['target']})", "why": why,
                           "worked": f"{name}({target})"})
            self.fails[task] = []

    def task_state(self, task: str, data: dict, text: str) -> None:
        state = data.get("state")
        if text and ":" in text and task not in self.texts:
            self.texts[task] = text.split(":", 1)[1].strip()
<<<<<<< nuestro
        if data.get("source") and task not in self.sources:
            self.sources[task] = str(data["source"])
=======
        his = task.split(":", 1)[0].isdigit() and task not in self.claude  # not a mejora, nor a message from Claude
>>>>>>> linux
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
        steps = self.steps.pop(task, [])
        calls = self.llm.pop(task, 0)
        source = self.sources.pop(task, "")
        result = str(data.get("result") or "")
<<<<<<< nuestro
        self.last_ended = {"task": task, "text": req, "result": result, "t": time.time(), "state": state}
        if task.startswith(("mejora:", "encargo:")) or not req:
=======
        if his:
            self.last_ended = {"task": task, "text": req, "result": result, "t": time.time(), "state": state,
                               "did": did[-1] if did else ""}
        if fixes and state != "cancelled" and any(f["did"] for f in fixes):
            self.learn(task, req, next(f["did"] for f in fixes if f["did"]), [f["said"] for f in fixes],
                       result if state == "done" else "")
        if task.startswith("mejora:") or not req:
>>>>>>> linux
            return
        if source != "claude":
            self.learn(task, req, state, steps, result, calls)
        if state == "failed" or (fails and state != "cancelled" and not result):
            why = fails[-1]["text"] if fails else (data.get("error") or result)
            remember(f"Fallo: «{_clip(req, 80)}» — {_clip(str(why), 160)}", "failure", source=task)
        if np is not None:  # embed the request: related_tasks() finds it next time
            EMB.submit([req], lambda arr, task=task: arr is not None and _INDEX.save("task", task, arr[0]))

    def learn(self, task: str, req: str, state: str, steps: list[dict], result: str, calls: int) -> None:
        """Places it opened (any outcome), the recipe when it ended well, the lesson when a correction preceded."""
        found = []
        for s in steps:
            if s["ok"]:
                for kind, target, tool, args in places_from_call(s["name"], s["args"], s["text"]):
                    if (kind, _tnorm(kind, target)) not in {(k, _tnorm(k, t)) for k, t, _x, _y in found}:
                        found.append((kind, target, tool, args))
        words = _content_words(req)
        for kind, target, tool, args in found:
            mine = _target_words(kind, target)
            others = [_target_words(k, t) for k, t, _x, _y in found if (k, t) != (kind, target)]
            keep = [w for w in words if not others or lexical(w, mine) >= 0.5
                    or not any(lexical(w, o) >= 0.5 for o in others)]  # another place's own name is not this one's
            remember_place(kind, target, " ".join(keep), tool, args, source=task)
        good = (state == "done" and steps and steps[-1]["ok"] and any(s["ok"] for s in steps) and result.strip()
                and not RX_NOT_DONE.search(result))
        if good:
            record_recipe(req, steps, result, task, calls)
        fix = self.fix
        related = fix and lexical(req, f"{fix['req']} {fix['said']}") >= 0.3
        if fix and good and fix.get("task") != task and time.time() - fix["t"] < (300 if related else 120):
            how = " → ".join(_fmt_step(n, a) for n, a in _recipe_steps(steps)[:4]) or _clip(result, 100)
            remember(f"Para «{_clip(fix['req'], 70)}»: hice «{_clip(fix['did'], 80)}» y el usuario corrigió "
                     f"«{_clip(fix['said'], 100)}»; luego funcionó: {_clip(how, 160)}", "lesson", source=task,
                     data={"request": fix["req"], "failed": fix["did"], "why": fix["said"], "worked": how})
            self.fix = None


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
        kind = KIND_ALIASES.get(store.norm(kind), kind)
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
        kind = KIND_ALIASES.get(store.norm(kind), kind)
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
    "memoria": (memoria_tool, "Memoria a largo plazo: buscar (#id), guardar, actualizar (id+texto) u olvidar.",
                P(accion="buscar|guardar|actualizar|olvidar", texto="", id="?",
                  tipo="?fact|preference|person|procedure")),
}
