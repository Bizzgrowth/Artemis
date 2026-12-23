"""Artemis's semantic intent classifier: what an utterance MEANS, in any language, with no word lists.

How it works
- Every utterance is embedded by the local multilingual-e5-small int8 model Artemis already runs (in the GUI process
  through memory.EMB / embed_worker.py; in a process that has onnxruntime, e.g. the ear in the venv, in-process).
- A small softmax head (numpy, trained here) maps [embedding + context features] to an intent label. It is trained
  on `intent_examples.jsonl` (DATA: one JSON per line {"t": text, "l": label, "lang": es|en|pt, "ctx": {...}}; the
  first line may be {"meta": {"personas": [...]}}). Example embeddings and the trained head are cached on disk
  (~/.local/share/aura/intent/, override AURA_INTENT_DIR) and rebuilt when the examples file changes.
- Context features go into the decision itself: confirmation pending, Artemis just asked a question, busy, speaking,
  paused, seconds since her last answer, her name heard, a person of the house called (settings), text shape.
- Probabilities are calibrated (temperature fitted on held-out examples). verdict() returns a Verdict when the
  result is confident enough and None otherwise: the caller then lets the LLM router decide.

Names of people in the house are NEVER in code: settings (ui.json "personas") or ~/.config/aura/personas.json.

Speed: one embedding (~10 ms) + the head (< 1 ms). Embeddings of recent texts are cached, so asking again about the
same utterance (merge check, addressing check) is free.

Kept on purpose (not language lists): AURA_NAMES, the name she answers to (a proper noun, like the wake word);
output templates for the local time/date answers (generation, in the language the user spoke).
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import rutas  # noqa: E402

try:
    import numpy as np
except Exception:  # noqa: BLE001
    np = None

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import idioma  # noqa: E402

EXAMPLES = Path(os.environ.get("AURA_INTENT_EXAMPLES", HERE / "intent_examples.jsonl"))
LANG_EXAMPLES = HERE / "idioma_ejemplos.jsonl"
CACHE_DIR = Path(os.environ.get("AURA_INTENT_DIR", rutas.data("intent")))
MODEL_DIR = Path(os.environ.get("AURA_EMBED_DIR", rutas.model("multilingual-e5-small")))
CONFIG_DIR = Path(os.environ.get("AURA_CONFIG_DIR", rutas.CONFIG))
PREFIX = "query: "
VERSION = "intent-v1"
AURA_NAMES = ("aura", "ura")  # her own name (STT often drops the "a")

LABELS = ("cancel_all", "cancel_one", "pause", "resume", "modify", "add_step", "new_task", "time_q", "date_q",
          "status", "thanks", "praise", "ack", "not_for_aura", "repeat", "speech_hush", "speech_louder",
          "speech_softer", "speech_slower", "speech_faster", "undo", "mode_manual", "mode_normal", "mode_auto",
          "yes", "no")
# label -> the router intent it becomes
INTENT_OF = {"time_q": "quick_answer", "date_q": "quick_answer", "thanks": "chitchat", "praise": "chitchat",
             "ack": "chitchat", "speech_hush": "speech_ctl", "speech_louder": "speech_ctl",
             "speech_softer": "speech_ctl", "speech_slower": "speech_ctl", "speech_faster": "speech_ctl",
             "mode_manual": "set_mode", "mode_normal": "set_mode", "mode_auto": "set_mode"}
NEEDS_BUSY = {"pause", "resume", "cancel_one", "modify", "add_step"}
SHORT_ONLY = {"cancel_all", "pause", "resume", "yes", "no", "ack", "thanks", "praise", "repeat", "undo",
              "speech_hush", "speech_louder", "speech_softer", "speech_slower", "speech_faster"}  # <= 12 words
THRESHOLD = {"cancel_all": 0.85, "cancel_one": 0.85, "undo": 0.85, "not_for_aura": 0.80, "new_task": 0.70,
             "status": 0.85}  # status answers from local state: a doubtful one goes to the model
DEFAULT_THRESHOLD = 0.70
CTX_KEYS = ("confirm", "asked", "busy", "speaking", "paused")
SINCE_EDGES = (10.0, 30.0, 90.0)  # seconds since her last answer: buckets <10, <30, <90, older/none
EMB_SCALE = 0.25  # per-dimension z-score times this (384 dims)
SCALE = 2.0  # context features weigh more than one embedding dimension
NFEAT = 5 + 4 + 6


# ------------------------------------------------------------------ persons of the house (settings, not code)
_PERS = {"t": 0.0, "sig": None, "names": []}


def personas() -> list[str]:
    """Names of the people in the house: ui.json "personas" + ~/.config/aura/personas.json."""
    now = time.monotonic()
    if now - _PERS["t"] < 5 and _PERS["sig"] is not None:
        return _PERS["names"]
    names: list[str] = []
    sig = []
    for f, key in ((CONFIG_DIR / "ui.json", "personas"), (CONFIG_DIR / "personas.json", None)):
        try:
            sig.append(f.stat().st_mtime)
            d = json.loads(f.read_text(encoding="utf-8"))
            v = d.get(key) if key else d
            if isinstance(v, dict):
                v = v.get("personas")
            for n in v or []:
                if isinstance(n, str) and n.strip() and n.strip() not in names:
                    names.append(n.strip())
        except (OSError, ValueError, AttributeError):
            sig.append(0)
    _PERS.update(t=now, sig=tuple(sig), names=names)
    return names


def _fold(s: str) -> str:
    t = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", _fold(text))


def _same_name(tok: str, name: str) -> bool:
    if tok == name:
        return True
    if min(len(tok), len(name)) < 4:
        return False
    import difflib
    return difflib.SequenceMatcher(None, tok, name).ratio() >= 0.8


def persona_hits(text: str, names: list[str]) -> tuple[int, int]:
    """(called, mentioned): a person of the house is the whole opening/closing segment of the utterance (a call,
    «Oye Ana, ...», «..., Ana?»), or just appears in it. Position and punctuation only."""
    toks = _tokens(text)
    if not toks or not names:
        return 0, 0
    folded = [_fold(n) for n in names]
    mention = any(_same_name(t, n) for t in toks for n in folded)
    if not mention:
        return 0, 0
    segs = [s for s in re.split(r"[,;:!?¡¿.…]+", text) if s.strip()]
    ends = [segs[0], segs[-1]] if segs else []
    called = 0
    for i, s in enumerate(ends):
        st = _tokens(s)
        if 0 < len(st) <= 2 and any(_same_name(t, n) for t in st for n in folded) and \
                (len(segs) > 1 or len(st) <= 2):
            called = 1
    return called, 1


def features(text: str, ctx: dict, names: list[str]):
    c = [float(bool(ctx.get(k))) for k in CTX_KEYS]
    since = ctx.get("since_said")
    b = [0.0] * 4
    if since is None:
        b[3] = 1.0
    else:
        b[sum(since >= e for e in SINCE_EDGES)] = 1.0
    toks = _tokens(text)
    named = float(any(t in AURA_NAMES for t in toks))
    called, mention = persona_hits(text, names)
    n = len(text.split())
    shape = [named, float(called), float(mention), float("?" in text or "¿" in text),
             min(1.0, np.log1p(n) / 3.0), float(n <= 2)]
    return np.array(c + b + shape, dtype=np.float32) * SCALE


# ------------------------------------------------------------------ embeddings
class _Local:
    """In-process e5 (when onnxruntime is importable: the venv's ear). Same vectors as embed_worker.py."""

    def __init__(self):
        import onnxruntime as ort
        sys.path.insert(0, str(HERE))
        import embed_worker as ew
        self.tok = ew.Unigram(MODEL_DIR / "tokenizer.json")
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        onnx = next(p for p in (MODEL_DIR / "model_quantized.onnx", MODEL_DIR / "model.onnx") if p.exists())
        self.sess = ort.InferenceSession(str(onnx), so, providers=["CPUExecutionProvider"])
        self.names = {i.name for i in self.sess.get_inputs()}
        self.lock = threading.Lock()
        self.embed(["calentar"])

    def embed(self, texts):
        with self.lock:
            rows = [self.tok.encode(PREFIX + t) for t in texts]
            w = max(len(r) for r in rows)
            ids = np.full((len(rows), w), 1, dtype=np.int64)
            mask = np.zeros((len(rows), w), dtype=np.int64)
            for k, r in enumerate(rows):
                ids[k, :len(r)] = r
                mask[k, :len(r)] = 1
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.names:
                feed["token_type_ids"] = np.zeros_like(ids)
            h = self.sess.run(None, feed)[0]
            m = mask[..., None].astype(np.float32)
            v = (h * m).sum(1) / np.maximum(m.sum(1), 1e-9)
            v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
            return v.astype("<f4")


_local = {"obj": None, "failed": False, "loading": False}
_qcache: "collections.OrderedDict[str, object]" = collections.OrderedDict()
_qlock = threading.Lock()


def _have_onnx() -> bool:
    import importlib.util
    return importlib.util.find_spec("onnxruntime") is not None and (MODEL_DIR / "tokenizer.json").exists()


def _embed_batch(texts: list[str], timeout: float = 30.0):
    """(n, 384) float32 or None."""
    if np is None or not texts:
        return None
    if _have_onnx() and not _local["failed"]:
        try:
            if _local["obj"] is None:
                _local["obj"] = _Local()
            out = [_local["obj"].embed(texts[i:i + 32]) for i in range(0, len(texts), 32)]
            return np.vstack(out)
        except Exception as exc:  # noqa: BLE001
            _local["failed"] = True
            print("[intent] embedder local falló:", exc, file=sys.stderr)
    try:
        import memory
    except Exception:  # noqa: BLE001
        return None
    outs = []
    for i in range(0, len(texts), 64):
        a = memory.EMB.embed([t[:1000] for t in texts[i:i + 64]], timeout)
        if a is None:
            return None
        outs.append(np.asarray(a, dtype=np.float32))
    return np.vstack(outs)


def _embed_query(text: str, wait: float = 0.35):
    """The vector of one utterance (cached). None when the embedder is not ready in `wait` seconds."""
    key = text.strip()[:500]
    with _qlock:
        v = _qcache.get(key)
        if v is not None:
            _qcache.move_to_end(key)
            return v
    if np is None:
        return None
    if _have_onnx() and not _local["failed"]:
        if _local["obj"] is None:
            return None  # warm() loads it in the background; until then the caller uses the LLM
        arr = _embed_batch([key])
    else:
        try:
            import memory
        except Exception:  # noqa: BLE001
            return None
        v = memory.EMB.query_vec(key, wait)
        arr = None if v is None else np.asarray(v, dtype=np.float32)[None, :]
    if arr is None:
        return None
    v = arr[0]
    with _qlock:
        _qcache[key] = v
        while len(_qcache) > 256:
            _qcache.popitem(last=False)
    return v


# What the model wrote next to its tool calls: a plan («I'll fill in the form») or a result («Listo, maximizada»)?
# By meaning, in any language: nearest of two sets of examples (the engine closes a task in one call only on a result).
_PLAN = ("Voy a llenar el formulario.", "I'll fill in the form in the app window.",
         "Primero traigo la ventana y luego busco la tarea.", "Let me bring up the window and look at its tasks.",
         "Ahora reviso las tareas pendientes.", "Je vais ouvrir la fenêtre puis remplir le formulaire.",
         "Abro la app y escribo los datos.", "Checking the list now.", "Primero pongo la ventana delante.",
         "Enseguida lo busco.", "First I'll open the settings, then change it.", "Déjame revisar la página.",
         "Ahora relleno los campos.", "Busco la tarea y la borro.")
_DONE = ("Listo, la ventana quedó maximizada.", "Done, I closed the window.", "Ya está: subí el volumen al 50 %.",
         "La calculadora está al frente.", "Guardé el dato en tu memoria.", "Hecho, cambié a la pestaña de inicio.",
         "C'est fait, la fenêtre est fermée.", "The video is paused.", "Te traje la ventana al frente.",
         "Guardado: tu cumpleaños es el 3 de mayo.", "Anotado.", "Abrí Spotify.", "I've muted the sound.",
         "Copiado al portapapeles.", "Minimicé la ventana.", "Quedó en la mitad izquierda.", "Listo, abrí el archivo.",
         "Listo, volumen al 20.", "Volumen en 70.", "Listo, cerré la ventana.", "Listo, a la derecha.",
         "Abrí la carpeta Descargas.", "Done, opened the report.", "Volume set to 30.")
_proto: dict = {}


def es_plan(text: str, wait: float = 0.35) -> bool | None:
    """True when `text` announces what will be done rather than reporting it done; None when the embedder is not
    ready (the caller then keeps its old rule)."""
    if np is None or not (text or "").strip():
        return None
    if "m" not in _proto:
        a = _embed_batch(list(_PLAN + _DONE), timeout=5.0)
        if a is None:
            return None
        a = a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-9)
        _proto["m"] = (a[:len(_PLAN)], a[len(_PLAN):])
    v = _embed_query(text, wait)
    if v is None:
        return None
    v = v / (np.linalg.norm(v) + 1e-9)
    plan, done = _proto["m"]
    return float(np.sort(plan @ v)[-3:].mean()) > float(np.sort(done @ v)[-3:].mean())


# ------------------------------------------------------------------ data, training, cache
def load_examples(path: Path | None = None):
    rows, meta = [], {}
    for line in (path or EXAMPLES).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        if "meta" in d:
            meta.update(d["meta"])
        elif d.get("l") in LABELS:
            rows.append(d)
    return rows, meta


def _softmax(z):
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def _fit(X, y, k, l2=2e-3, epochs=400, lr=0.05):
    n, d = X.shape
    W = np.zeros((d, k), np.float32)
    b = np.zeros(k, np.float32)
    mW, vW, mb, vb = np.zeros_like(W), np.zeros_like(W), np.zeros_like(b), np.zeros_like(b)
    Y = np.eye(k, dtype=np.float32)[y]
    for t in range(1, epochs + 1):
        P = _softmax(X @ W + b)
        G = (P - Y) / n
        gW = X.T @ G + l2 * W
        gb = G.sum(0)
        for p, g, m, v in ((W, gW, mW, vW), (b, gb, mb, vb)):
            m *= 0.9
            m += 0.1 * g
            v *= 0.999
            v += 0.001 * g * g
            p -= lr * (m / (1 - 0.9 ** t)) / (np.sqrt(v / (1 - 0.999 ** t)) + 1e-8)
    return W, b


def _random_ctx(rng, fixed: dict) -> dict:
    c = {"confirm": int(rng.random() < 0.2), "asked": int(rng.random() < 0.2), "busy": int(rng.random() < 0.5),
         "speaking": int(rng.random() < 0.3), "paused": int(rng.random() < 0.1)}
    if rng.random() < 0.5:
        c["since_said"] = float(rng.choice([3.0, 20.0, 60.0, 200.0]))
    c.update(fixed or {})
    if c["paused"]:
        c["busy"] = 1
    return c


def _build_matrix(rows, vecs, names, rng, copies=3):
    X, y = [], []
    for r, v in zip(rows, vecs):
        for _ in range(copies):
            ctx = _random_ctx(rng, r.get("ctx"))
            X.append(np.concatenate([v, features(r["t"], ctx, names)]))
            y.append(LABELS.index(r["l"]))
    return np.array(X, np.float32), np.array(y)


def _calibrate_T(logits, y):
    best, bt = 1e9, 1.0
    for T in np.arange(0.3, 4.01, 0.1):
        P = _softmax(logits / T)
        nll = -np.log(P[np.arange(len(y)), y] + 1e-9).mean()
        if nll < best:
            best, bt = nll, float(T)
    return bt


def _example_vectors(rows):
    """Embeddings of the examples, from the disk cache; only new texts are embedded."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    f = CACHE_DIR / "emb.npz"
    cache: dict[str, object] = {}
    try:
        with np.load(f, allow_pickle=False) as z:  # closed at once: Windows cannot replace an open file
            for k, v in zip(z["keys"].tolist(), z["vecs"]):
                cache[k] = v
    except Exception:  # noqa: BLE001
        pass
    key = lambda t: hashlib.sha1((VERSION + "|" + t).encode()).hexdigest()  # noqa: E731
    need = sorted({r["t"] for r in rows if key(r["t"]) not in cache})
    if need:
        arr = _embed_batch(need, timeout=60.0)
        if arr is None:
            raise RuntimeError("embedder not available to build the intent cache")
        for t, v in zip(need, arr):
            cache[key(t)] = v
        keep = {key(r["t"]) for r in rows}
        ks = [k for k in cache if k in keep]
        _atomic_npz(f, keys=np.array(ks), vecs=np.vstack([cache[k] for k in ks]))
    return np.vstack([cache[key(r["t"])] for r in rows])


def _atomic_npz(path: Path, **arrs) -> None:
    """Write then rename. On Windows a file another process (the ear, the app) has open cannot be replaced for a
    moment: a few retries, and the temporary file never stays behind."""
    tmp = path.with_suffix(f".{os.getpid()}.tmp.npz")
    np.savez(tmp, **arrs)
    try:
        for i in range(20):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if i == 19:
                    raise
                time.sleep(0.1 * (i + 1))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _signature() -> str:
    h = hashlib.sha1(VERSION.encode())
    h.update(EXAMPLES.read_bytes())
    h.update(LANG_EXAMPLES.read_bytes() if LANG_EXAMPLES.exists() else b"")
    return h.hexdigest()


def train(rows=None, meta=None, seed: int = 7):
    """Train the intent head and the language head. Returns a dict of arrays (not saved)."""
    if rows is None:
        rows, meta = load_examples()
    names = (meta or {}).get("personas") or []
    more = [json.loads(x) for x in LANG_EXAMPLES.read_text(encoding="utf-8").splitlines() if x.strip()] \
        if LANG_EXAMPLES.exists() else []  # other languages: they train the language head only
    every = _example_vectors(rows + more)
    raw = every[:len(rows)]
    mu = raw.mean(0)
    sd = raw.std(0) + 1e-6
    vecs = ((raw - mu) / sd * EMB_SCALE).astype(np.float32)  # e5 vectors share a big common part: centre them
    rng = np.random.default_rng(seed)
    idx = rng.permutation(len(rows))
    cut = int(len(rows) * 0.8)
    tr, va = idx[:cut], idx[cut:]
    sub = lambda ids: ([rows[i] for i in ids], vecs[ids])  # noqa: E731
    Xt, yt = _build_matrix(*sub(tr), names, rng)
    Xv, yv = _build_matrix(*sub(va), names, rng, copies=1)
    W, b = _fit(Xt, yt, len(LABELS))
    T = _calibrate_T(Xv @ W + b, yv)
    X, y = _build_matrix(rows, vecs, names, rng)
    W, b = _fit(X, y, len(LABELS))
    tagged = rows + more
    langs = sorted({r.get("lang", "es") for r in tagged})
    yl = np.array([langs.index(r.get("lang", "es")) for r in tagged])
    most = int(np.bincount(yl).max())  # every language weighs the same
    even = np.concatenate([ids[np.arange(most) % len(ids)] for ids in (np.where(yl == k)[0] for k in range(len(langs)))])
    every = ((every - mu) / sd * EMB_SCALE).astype(np.float32)
    Wl, bl = _fit(every[even], yl[even], len(langs), l2=2e-3, epochs=400)
    return {"mu": mu, "sd": sd, "W": W, "b": b, "T": np.float32(T), "Wl": Wl, "bl": bl, "langs": np.array(langs),
            "personas": np.array(names), "sig": np.array(_signature()), "labels": np.array(LABELS)}


def build(force: bool = False) -> bool:
    """Train and save the head if the examples changed (or force)."""
    f = CACHE_DIR / "head.npz"
    if not force:
        try:
            with np.load(f) as z:
                if str(z["sig"]) == _signature():
                    return False
        except Exception:  # noqa: BLE001
            pass
    head = train()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _atomic_npz(f, **head)
    return True


# ------------------------------------------------------------------ the loaded head
class _State:
    lock = threading.Lock()
    head: dict | None = None
    building = False


def _load_head() -> dict | None:
    try:
        with np.load(CACHE_DIR / "head.npz", allow_pickle=False) as z:
            if str(z["sig"]) != _signature():
                return None
            return {k: z[k] for k in z.files}
    except Exception:  # noqa: BLE001
        return None


def _bg_build() -> None:
    try:
        build()
        with _State.lock:
            _State.head = _load_head()
    except Exception as exc:  # noqa: BLE001
        print("[intent] no pude entrenar:", exc, file=sys.stderr)
    finally:
        _State.building = False


def ready() -> bool:
    """The head is loaded (loads it from the disk cache; rebuilds in the background when the examples changed)."""
    if np is None:
        return False
    if _State.head is not None:
        return True
    with _State.lock:
        if _State.head is None:
            _State.head = _load_head()
        if _State.head is None and not _State.building:
            _State.building = True
            threading.Thread(target=_bg_build, name="aura-intent-build", daemon=True).start()
    return _State.head is not None


def warm() -> None:
    """Load everything now, off the caller's thread (the ear calls this at start)."""
    def work():
        ready()
        if _have_onnx() and _local["obj"] is None and not _local["failed"]:
            try:
                _local["obj"] = _Local()
            except Exception as exc:  # noqa: BLE001
                _local["failed"] = True
                print("[intent] embedder local falló:", exc, file=sys.stderr)
    threading.Thread(target=work, name="aura-intent-warm", daemon=True).start()


# ------------------------------------------------------------------ classification
@dataclass
class Result:
    label: str
    p: float
    probs: dict
    lang: str = "es"
    vec: object = None
    ms: float = 0.0


LAST_LANG = ""


def classify(text: str, ctx: dict | None = None, wait: float = 0.35) -> Result | None:
    """Calibrated probabilities over LABELS for this utterance in this context. None: not ready (embedder or head)."""
    text = (text or "").strip()
    if not text or not ready():
        return None
    t0 = time.perf_counter()
    v = _embed_query(text, wait)
    if v is None:
        return None
    ctx = dict(ctx or {})
    h = _State.head
    names = personas() or [str(n) for n in h["personas"].tolist()]
    vs = ((v - h["mu"]) / h["sd"] * EMB_SCALE).astype(np.float32)
    z = np.concatenate([vs, features(text, ctx, names)]) @ h["W"] + h["b"]
    if not ctx.get("busy"):  # these only make sense while something runs
        for lab in NEEDS_BUSY:
            z[LABELS.index(lab)] = -1e9
    P = _softmax((z / float(h["T"]))[None, :])[0]
    i = int(P.argmax())
    heard = idioma.decide(text, _lang_probs(vs, h))  # '' = cannot tell: the conversation stays as it was
    probs = {LABELS[k]: float(P[k]) for k in range(len(LABELS))}
    global LAST_LANG
    LAST_LANG = heard or LAST_LANG  # the language he spoke last: her voice speaks that language (tts.lang_code)
    return Result(LABELS[i], float(P[i]), probs, idioma.current(), v, (time.perf_counter() - t0) * 1000)


def _lang_probs(vs, h) -> dict:
    p = _softmax((vs @ h["Wl"] + h["bl"])[None, :])[0]
    return {str(c): float(x) for c, x in zip(h["langs"].tolist(), p)}


def language_probs(text: str, wait: float = 0.35) -> dict | None:
    """{code: probability} of the language of a text, for idioma.of_text. None: not ready."""
    text = (text or "").strip()
    v = _embed_query(text, wait) if text and ready() else None
    if v is None:
        return None
    h = _State.head
    return _lang_probs(((v - h["mu"]) / h["sd"] * EMB_SCALE).astype(np.float32), h)


@dataclass
class Verdict:
    intent: str
    label: str
    p: float
    target: str | None = None
    mode: str | None = None
    reply: str = ""
    extra: dict = field(default_factory=dict)


_CLOCK = {"es": ("Es la una y {m:02d}.", "Es la una en punto.", "Son las {h}:{m:02d}."),
          "en": ("It's 1:{m:02d}.", "It's one o'clock.", "It's {h}:{m:02d}."),
          "pt": ("É uma e {m:02d}.", "É uma hora.", "São {h}:{m:02d}.")}
_DAYS = {"es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
         "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
         "pt": ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")}
_MONTHS = {"es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
                  "octubre", "noviembre", "diciembre"),
           "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September",
                  "October", "November", "December"),
           "pt": ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
                  "outubro", "novembro", "dezembro")}
_THANKS = {"es": "De nada.", "en": "You're welcome.", "pt": "De nada."}
_PRAISE = {"es": "¡Gracias!", "en": "Thank you!", "pt": "Obrigada!"}


def clock_reply(lang: str = "es") -> str:
    if lang not in _CLOCK:
        return ""
    t = time.localtime()
    one, o_clock, other = _CLOCK[lang]
    if t.tm_hour % 12 == 1:
        return one.format(m=t.tm_min) if t.tm_min else o_clock
    return other.format(h=t.tm_hour if lang != "en" else (t.tm_hour % 12 or 12), m=t.tm_min)


def date_reply(lang: str = "es") -> str:
    if lang not in _DAYS:
        return ""
    t = time.localtime()
    d, m = _DAYS[lang][t.tm_wday], _MONTHS[lang][t.tm_mon - 1]
    if lang == "en":
        return f"Today is {d}, {m} {t.tm_mday}, {t.tm_year}."
    return f"Hoje é {d}, {t.tm_mday} de {m} de {t.tm_year}." if lang == "pt" else \
        f"Hoy es {d} {t.tm_mday} de {m} de {t.tm_year}."


def _threshold(label: str, r: Result, ctx: dict, text: str) -> float:
    th = THRESHOLD.get(label, DEFAULT_THRESHOLD)
    if label == "not_for_aura" and any(t in AURA_NAMES for t in _tokens(text)):
        th = 0.95  # she was called by name: only a very clear case is ignored
    return th


def _pick_task(r: Result, ctx: dict) -> str | None:
    """The active task a "cancel that one" refers to: the only one, or the clearly closest by meaning."""
    tasks = [t for t in ctx.get("tasks") or [] if t.get("state") not in ("done", "cancelled", "failed")]
    if len(tasks) == 1:
        return tasks[0]["id"]
    if not tasks:
        return None
    arr = _embed_batch([t.get("text", "") or "?" for t in tasks], timeout=1.0)
    if arr is None:
        return None
    sims = arr @ r.vec
    order = np.argsort(-sims)
    if sims[order[0]] - sims[order[1]] >= 0.03:
        return tasks[int(order[0])]["id"]
    return None


def verdict(text: str, ctx: dict | None = None) -> Verdict | None:
    """The decision for an utterance, or None when not sure enough (the LLM router decides)."""
    ctx = ctx or {}
    r = classify(text, ctx)
    if r is None:
        return None
    lab, n = r.label, len(text.split())
    if n > 12 and lab in SHORT_ONLY:
        return None
    if r.p < _threshold(lab, r, ctx, text):
        return None
    confirm, busy = bool(ctx.get("confirm")), bool(ctx.get("busy"))
    asked = bool(ctx.get("asked")) or (ctx.get("since_said") is not None and ctx["since_said"] < 60)
    if confirm:
        if lab == "yes":
            return Verdict("confirm_yes", lab, r.p)
        if lab in ("no", "cancel_all", "speech_hush"):
            return Verdict("confirm_no", lab, r.p)
        return None  # anything else while she waits for a yes/no: the LLM sees the confirmation
    if lab in ("yes", "no"):
        if asked:
            return Verdict("new_task", lab, r.p, mode="parallel")  # the answer to her question: the engine continues
        return None if busy else Verdict("chitchat", "ack", r.p)
    if lab == "cancel_all":
        return Verdict("cancel_all", lab, r.p)
    if lab == "cancel_one":
        tid = _pick_task(r, ctx)
        return Verdict("cancel_one", lab, r.p, target=tid) if tid else None
    if lab in ("pause", "resume") and not any(t.get("state") in ("running", "paused")
                                              for t in ctx.get("tasks") or []):
        return None  # nothing of hers to pause: «pausa eso» is about something else (the LLM decides)
    if lab in ("pause", "resume", "undo", "status", "repeat", "not_for_aura"):
        return Verdict(lab, lab, r.p, extra={"why": "semantic"} if lab == "not_for_aura" else {})
    if lab in ("modify", "add_step"):
        rows = [t for t in ctx.get("tasks") or [] if t.get("state") in ("running", "paused")]
        if lab == "modify" and len(rows) == 1:
            return Verdict("modify", lab, r.p, target=rows[0]["id"])
        return None
    if lab == "new_task":
        return None if busy else Verdict("new_task", lab, r.p, mode="parallel")
    if lab == "time_q":
        reply = clock_reply(r.lang)
        return Verdict("quick_answer", lab, r.p, reply=reply) if reply else None
    if lab == "date_q":
        reply = date_reply(r.lang)
        return Verdict("quick_answer", lab, r.p, reply=reply) if reply else None
    if lab == "thanks":
        return Verdict("chitchat", lab, r.p, reply=_THANKS[r.lang]) if r.lang in _THANKS else None
    if lab == "praise":
        return Verdict("chitchat", lab, r.p, reply=_PRAISE[r.lang]) if r.lang in _PRAISE else None
    if lab == "ack":
        return Verdict("chitchat", lab, r.p)
    if lab.startswith("mode_"):
        return Verdict("set_mode", lab, r.p, extra={"mode": lab[5:]})
    if lab.startswith("speech_"):
        what = {"hush": "calla", "louder": "mas alto", "softer": "mas bajo", "slower": "mas despacio",
                "faster": "mas rapido"}[lab[7:]]  # the keys aura_app's speech handler understands
        return Verdict("speech_ctl", lab, r.p, extra={"what": what, "action": lab[7:]})
    return None


# ------------------------------------------------------------------ does this line follow OUR conversation?
# A second small head (same embeddings): given what she last said and what he had asked, a line said WITHOUT her name
# is «sigue» (goes on with it, an order about it), «queja» (says it is wrong / was not done) or «nada» (house talk,
# TV, a call). Examples: seguir_ejemplos.jsonl {"a": she said, "k": he asked, "s": [...], "q": [...]} and {"n": [...]}.
SEGUIR = Path(os.environ.get("AURA_SEGUIR_EXAMPLES", HERE / "seguir_ejemplos.jsonl"))
SEGUIR_V = "seguir-v1"
RELACION = ("nada", "sigue", "queja")
_seg: dict = {"head": None, "building": False}


def _seg_feats(v, va, vk, probs) -> "np.ndarray":
    """v: the line; va / vk: her last words and his request (centred, unit vectors); probs: the intent head's."""
    p = [probs["not_for_aura"], sum(probs[k] for k in ACTIONS), probs["modify"] + probs["add_step"],
         probs["new_task"], sum(probs[k] for k in ("yes", "no", "ack", "thanks", "praise"))]
    c = [float(v @ va), float(v @ vk), max(float(v @ va), float(v @ vk))]
    return np.concatenate([v * SEG_EMB, np.array(c, np.float32) * SEG_COS, np.array(p, np.float32) * 2.0])


SEG_EMB, SEG_COS = 4.0, 10.0


def _centred(v, h):
    x = (v - h["mu"]) / h["sd"]
    return (x / max(1e-9, float(np.linalg.norm(x)))).astype(np.float32)


def _seg_probs(v, text: str, h) -> dict:
    vs = ((v - h["mu"]) / h["sd"] * EMB_SCALE).astype(np.float32)
    names = personas() or [str(n) for n in h["personas"].tolist()]
    z = np.concatenate([vs, features(text, {"since_said": 20.0, "busy": 1}, names)]) @ h["W"] + h["b"]
    P = _softmax((z / float(h["T"]))[None, :])[0]
    return {LABELS[k]: float(P[k]) for k in range(len(LABELS))}


def _seg_sig() -> str:
    return hashlib.sha1((SEGUIR_V + _signature()).encode() + SEGUIR.read_bytes()).hexdigest()


def _seg_train(seed: int = 11) -> dict:
    h = _State.head
    rows = [json.loads(x) for x in SEGUIR.read_text(encoding="utf-8").splitlines() if x.strip()]
    ctxs = [(r["a"], r["k"]) for r in rows if "a" in r]
    neg = [t for r in rows for t in r.get("n", [])]
    neg += [r["t"] for r in load_examples()[0] if r["l"] == "not_for_aura" and len(r["t"].split()) > 2]
    rng = np.random.default_rng(seed)
    data = [(t, r["a"], r["k"], y) for r in rows for key, y in (("s", 1), ("q", 2)) for t in r.get(key, [])]
    for r in load_examples()[0]:  # corrections and next steps are said the same way right after her answer
        if r["l"] in ("modify", "add_step") and r.get("lang", "es") == "es":
            data.append((r["t"], *ctxs[int(rng.integers(len(ctxs)))], 1))
    for t in neg:  # the same background line is background after any of her answers
        for i in rng.choice(len(ctxs), 3, replace=False):
            data.append((t, *ctxs[int(i)], 0))
    texts = sorted({x for d in data for x in d[:3]})
    arr = _embed_batch(texts, 60.0)
    if arr is None:
        raise RuntimeError("embedder not available")
    raw = dict(zip(texts, arr))
    cen = {t: _centred(v, h) for t, v in raw.items()}
    pr = {t: _seg_probs(raw[t], t, h) for t in {d[0] for d in data}}
    X = np.array([_seg_feats(cen[t], cen[a], cen[k], pr[t]) for t, a, k, _ in data], np.float32)
    W, b = _fit(X, np.array([d[3] for d in data]), 3, l2=3e-3, epochs=500)
    return {"W": W, "b": b, "sig": np.array(_seg_sig())}


def _seg_build() -> None:
    try:
        f = CACHE_DIR / "seguir.npz"
        try:
            with np.load(f, allow_pickle=False) as z:
                if str(z["sig"]) == _seg_sig():
                    _seg["head"] = {k: z[k] for k in z.files}
                    return
        except Exception:  # noqa: BLE001
            pass
        head = _seg_train()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _atomic_npz(f, **head)
        _seg["head"] = head
    except Exception as exc:  # noqa: BLE001
        _seg["fail_at"] = time.monotonic()
        print("[intent] seguimiento sin entrenar:", exc, file=sys.stderr)
    finally:
        _seg["building"] = False


def warm_seguir(wait: float = 180.0) -> None:
    """In the background, once the intent head is ready: load the follow-up head (or train it, ~10 s, once)."""
    def work():
        end = time.monotonic() + wait
        while time.monotonic() < end and _seg["head"] is None:
            relacion("hola", "hola", "hola", wait=1.0)
            time.sleep(0.5)
    threading.Thread(target=work, name="aura-seguir-warm", daemon=True).start()


def adelanta(text: str, wait: float = 0.3) -> None:
    """Worker thread: the vector of what he just said, ready before the interface asks for it."""
    try:
        text = (text or "").strip()
        if text and ready():
            _embed_query(text, wait)
    except Exception:  # noqa: BLE001  (only an advance: whoever needs it computes it again)
        pass


def relacion(text: str, dicho: str = "", pedido: str = "", wait: float = 0.35) -> dict | None:
    """{"nada": p, "sigue": p, "queja": p} for a line said after `dicho` (her last words) / `pedido` (his request).
    None: not ready (the caller keeps its safe behaviour). ~10-30 ms; no model call."""
    text = (text or "").strip()
    if not text or not (dicho or pedido) or not ready():
        return None
    if _seg["head"] is None:
        if not _seg["building"] and time.monotonic() - _seg.get("fail_at", -99) > 30:
            _seg["building"] = True
            threading.Thread(target=_seg_build, name="aura-seguir-build", daemon=True).start()
        return None
    vs = [_embed_query(t, wait) for t in (text, dicho or pedido, pedido or dicho)]
    if any(v is None for v in vs):
        return None
    h, s = _State.head, _seg["head"]
    v, va, vk = (_centred(x, h) for x in vs)
    P = _softmax((_seg_feats(v, va, vk, _seg_probs(vs[0], text, h)) @ s["W"] + s["b"])[None, :])[0]
    return {k: float(P[i]) for i, k in enumerate(RELACION)}


def es_queja(r: dict | None) -> bool:
    """relacion() of a line already known to be for her: does he say that what she did or said is wrong?"""
    return bool(r) and r["queja"] >= 0.15 and r["queja"] >= 1.5 * r["sigue"]


# ------------------------------------------------------------------ helpers for the ear and the addressing gate
ACTIONS = {"new_task", "time_q", "date_q", "status", "cancel_all", "cancel_one", "pause", "resume", "undo",
           "repeat", "speech_hush", "speech_louder", "speech_softer", "speech_slower", "speech_faster",
           "mode_manual", "mode_normal", "mode_auto", "modify", "add_step"}
SHORT_REPLY = {"yes", "no", "ack", "thanks", "praise", "cancel_all", "repeat", "speech_hush"}


def is_stop(text: str, speaking: bool = False) -> bool:
    """A whole, short order to stop (any language): the intent head says cancel_all with confidence."""
    if not text or len(text.split()) > 6:
        return False
    r = classify(text, {"speaking": speaking, "busy": speaking}, wait=0.35)
    return r is not None and r.label == "cancel_all" and r.p >= THRESHOLD["cancel_all"]


def is_short_reply(text: str) -> bool:
    """A complete reply of at most 3 words ('sí', 'no', 'vale', 'thanks', 'para'), judged by meaning."""
    if not text or len(text.split()) > 3:
        return False
    r = classify(text, {}, wait=0.35)
    return r is not None and sum(r.probs[k] for k in SHORT_REPLY) >= 0.6  # yes/ack/stop...: all complete replies


def meaningful_word(text: str) -> bool:
    """A single word that means something to her (an answer, a stop, a request): not a transcriber invention."""
    r = classify(text, {"asked": True}, wait=0.35)
    if r is None:
        return True  # classifier not ready: never drop speech on a guess
    return r.label != "not_for_aura" and r.p >= 0.5


def addressed_to_aura(text: str, ctx: dict | None = None) -> bool:
    """Idle gate: the utterance is an order or question for her (not chatter, not someone else)."""
    r = classify(text, ctx or {}, wait=0.35)
    return r is not None and r.label in ACTIONS and r.p >= 0.75


def _cli(argv: list[str]) -> int:
    if argv and argv[0] == "build":
        print("rebuilt" if build(force="--force" in argv) else "up to date")
        return 0
    if argv and argv[0] == "say":
        txt = " ".join(a for a in argv[1:] if not a.startswith("--"))
        _embed_batch(["x"])  # start the worker
        r = classify(txt, {"busy": "--busy" in argv, "confirm": "--confirm" in argv})
        print(r and (r.label, round(r.p, 3), r.lang, round(r.ms, 1), "ms"))
        return 0
    print("usage: intent.py build [--force] | say <text> [--busy] [--confirm]")
    return 1


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
