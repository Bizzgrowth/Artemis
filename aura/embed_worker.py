"""Artemis's local embeddings: multilingual-e5-small (int8 ONNX), no API, no cost.

Run by memory.py with the venv's Python (it has onnxruntime + numpy): `embed_worker.py [model_dir]`.
The tokenizer (XLM-R SentencePiece Unigram) is implemented here in pure Python from tokenizer.json,
so the worker needs nothing beyond onnxruntime and numpy (the venv is managed by uv: no extra packages).

stdin, one JSON per line:  {"id": int, "texts": [str, ...], "prefix": "query: "}   ("prefix" optional)
                           {"quit": true}
stdout, one JSON per line: {"ready": true, "dim": 384, "load_ms": int, "model": str}
                           {"id": int, "vecs": base64(float32 little-endian, n*dim, L2-normalised), "n": int,
                            "dim": int, "ms": float}
                           {"id": int, "error": str}
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rutas  # noqa: E402

MODEL_DIR = Path(os.environ.get("AURA_EMBED_DIR",
                                rutas.model("multilingual-e5-small")))
MAX_TOKENS = 128  # memories and requests are short; longer texts are cut (keeps every call ~10-20 ms)
THREADS = int(os.environ.get("AURA_EMBED_THREADS", "2"))


class Unigram:
    """SentencePiece Unigram (Viterbi) over a tokenizer.json vocabulary. Matches HF tokenizers on normal text."""

    def __init__(self, path: Path):
        t = json.loads(path.read_text(encoding="utf-8"))
        m = t["model"]
        self.unk = int(m.get("unk_id") or 0)
        self.ids: dict[str, int] = {}
        self.scores: dict[str, float] = {}
        lo = 0.0
        for i, (piece, score) in enumerate(m["vocab"]):
            self.ids[piece] = i
            self.scores[piece] = score
            lo = min(lo, score)
        for a in t.get("added_tokens") or []:  # <s>, </s>, <pad>, <unk>, <mask>: never produced from text
            self.scores.pop(a["content"], None)
        self.unk_score = lo - 10.0
        self.maxlen = min(24, max(len(p) for p in self.scores))
        self.bos = self.ids.get("<s>", 0)
        self.eos = self.ids.get("</s>", 2)
        self.cache: dict[str, list[int]] = {}

    @staticmethod
    def normalize(text: str) -> str:
        text = unicodedata.normalize("NFKC", text)
        text = "".join(" " if ch.isspace() else ch for ch in text
                       if ch.isspace() or unicodedata.category(ch) not in ("Cc", "Cf"))
        return " ".join(text.split())

    def _word(self, w: str) -> list[int]:
        hit = self.cache.get(w)
        if hit is not None:
            return hit
        n = len(w)
        best = [0.0] + [float("-inf")] * n
        back = [0] * (n + 1)
        unk = [False] * (n + 1)
        scores = self.scores
        for i in range(n):
            if best[i] == float("-inf"):
                continue
            found_single = False
            for j in range(i + 1, min(n, i + self.maxlen) + 1):
                s = scores.get(w[i:j])
                if s is None:
                    continue
                if j == i + 1:
                    found_single = True
                v = best[i] + s
                if v > best[j]:
                    best[j], back[j], unk[j] = v, i, False
            if not found_single:  # a character the vocabulary lacks
                v = best[i] + self.unk_score
                if v > best[i + 1]:
                    best[i + 1], back[i + 1], unk[i + 1] = v, i, True
        out: list[int] = []
        j = n
        while j > 0:
            i = back[j]
            out.append(self.unk if unk[j] else self.ids[w[i:j]])
            j = i
        out.reverse()
        fused: list[int] = []  # consecutive unknowns become one, as SentencePiece does
        for t in out:
            if t == self.unk and fused and fused[-1] == self.unk:
                continue
            fused.append(t)
        if len(self.cache) < 50000:
            self.cache[w] = fused
        return fused

    def encode(self, text: str, max_tokens: int = MAX_TOKENS) -> list[int]:
        ids = [self.bos]
        for word in self.normalize(text).split(" "):
            if word:
                ids.extend(self._word("▁" + word))
            if len(ids) >= max_tokens - 1:
                break
        return ids[: max_tokens - 1] + [self.eos]


def main() -> int:
    import numpy as np
    import onnxruntime as ort

    model_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else MODEL_DIR
    t0 = time.monotonic()
    tok = Unigram(model_dir / "tokenizer.json")
    so = ort.SessionOptions()
    so.intra_op_num_threads = THREADS
    so.inter_op_num_threads = 1
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    onnx = next(p for p in (model_dir / "model_quantized.onnx", model_dir / "model.onnx") if p.exists())
    sess = ort.InferenceSession(str(onnx), so, providers=["CPUExecutionProvider"])
    names = {i.name for i in sess.get_inputs()}
    dim = int(sess.get_outputs()[0].shape[-1] or 384)

    def embed(texts: list[str], prefix: str):
        rows = [tok.encode(prefix + t) for t in texts]
        width = max(len(r) for r in rows)
        ids = np.full((len(rows), width), 1, dtype=np.int64)  # 1 = <pad>
        mask = np.zeros((len(rows), width), dtype=np.int64)
        for k, r in enumerate(rows):
            ids[k, : len(r)] = r
            mask[k, : len(r)] = 1
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in names:
            feed["token_type_ids"] = np.zeros_like(ids)
        hidden = sess.run(None, feed)[0]
        m = mask[..., None].astype(np.float32)
        vec = (hidden * m).sum(1) / np.maximum(m.sum(1), 1e-9)
        vec /= np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)
        return vec.astype("<f4")

    embed(["calentar"], "query: ")  # warm the graph
    print(json.dumps({"ready": True, "dim": dim, "model": model_dir.name,
                      "load_ms": int((time.monotonic() - t0) * 1000)}), flush=True)
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if req.get("quit"):
            break
        rid = req.get("id")
        try:
            t1 = time.perf_counter()
            texts = [str(t) for t in (req.get("texts") or [])][:64]
            if not texts:
                raise ValueError("no texts")
            vec = embed(texts, str(req.get("prefix", "query: ")))
            out = {"id": rid, "n": len(texts), "dim": dim, "ms": round((time.perf_counter() - t1) * 1000, 2),
                   "vecs": base64.b64encode(vec.tobytes()).decode()}
        except Exception as exc:  # noqa: BLE001
            out = {"id": rid, "error": f"{type(exc).__name__}: {exc}"}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
