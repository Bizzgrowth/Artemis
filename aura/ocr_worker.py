"""Local text reading of a picture (RapidOCR / PP-OCR on the CPU). Runs in .venv, started by ocr.py when an app
publishes nothing by accessibility (games, custom toolkits). Free, offline: the picture never leaves the PC.

stdin:  one JSON line {"id": n, "w":, "h":, "stride":, "ch": 3|4, "size": bytes} followed by the raw RGB(A) bytes
stdout: one JSON line {"id": n, "rows": [[text, x, y, w, h, score], ...], "ms":} or {"id": n, "error": "..."}
"""
import hashlib
import json
import os
import sys
import time


FINO_MAX = 12  # up to this many new lines the careful model reads them all; a full screen goes to the light one
DUDA = 0.85  # what the light one is less sure of is read again by the careful one
_vistas: dict[bytes, tuple[str, float]] = {}  # lines already read, by their pixels: a screen that changes a little costs a little


def con_memoria(engine, ligero):
    """Reading each line is 90 % of the time: only the lines whose pixels were never seen are read."""
    import numpy as np
    lee = engine.recognize_txt

    def recognize_txt(crops):
        keys = [hashlib.blake2b(np.ascontiguousarray(c).tobytes() + repr(c.shape).encode(), digest_size=12).digest() for c in crops]
        falta = [i for i, k in enumerate(keys) if k not in _vistas]
        fino = falta
        if ligero is not None and len(falta) > FINO_MAX:
            r = ligero.recognize_txt([crops[i] for i in falta])
            for i, t, s in zip(falta, r.txts, r.scores):
                _vistas[keys[i]] = (t, float(s))
            fino = sorted((i for i in falta if _vistas[keys[i]][1] < DUDA), key=lambda i: _vistas[keys[i]][1])[:FINO_MAX]
        if fino:
            r = lee([crops[i] for i in fino])
            for i, t, s in zip(fino, r.txts, r.scores):
                if keys[i] not in _vistas or s > _vistas[keys[i]][1]:
                    _vistas[keys[i]] = (t, float(s))
        got = [_vistas[k] for k in keys]
        while len(_vistas) > 6000:
            _vistas.pop(next(iter(_vistas)))
        out = type(r)() if falta else TextRecOutput()
        out.imgs, out.txts, out.scores = crops, tuple(t for t, _ in got), tuple(s for _, s in got)
        out.word_results = tuple(("", None, None) for _ in got)
        return out

    from rapidocr.ch_ppocr_rec import TextRecOutput
    engine.recognize_txt = recognize_txt
    return engine


def main() -> None:
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # whatever a library prints goes to the log, not into the protocol
    os.nice(5)
    import numpy as np
    from rapidocr import ModelType, RapidOCR

    base = {"Global.use_cls": False, "Global.log_level": "error", "EngineConfig.onnxruntime.intra_op_num_threads": 4}
    try:
        ligero = RapidOCR(params={**base, "Rec.model_type": ModelType.TINY})
        ligero._load_rec_model()
        engine = RapidOCR(params={**base, "Det.model_type": ModelType.TINY})
        engine._load_det_model()
    except Exception as exc:  # noqa: BLE001  (its models are not on this PC and there is no network)
        print("ocr: sin modelos ligeros:", type(exc).__name__, file=sys.stderr)
        ligero, engine = None, RapidOCR(params=base)
    engine = con_memoria(engine, ligero)
    print(json.dumps({"ready": True}), file=out, flush=True)
    src = sys.stdin.buffer
    while True:
        line = src.readline()
        if not line:
            return
        m = json.loads(line)
        raw = src.read(m["size"])
        t0 = time.time()
        try:
            h, w, ch, st = m["h"], m["w"], m["ch"], m["stride"]
            buf = np.frombuffer(raw, dtype=np.uint8)
            need = st * h
            if buf.size < need:  # gdk-pixbuf leaves out the padding of the last row
                buf = np.concatenate([buf, np.zeros(need - buf.size, dtype=np.uint8)])
            im = buf[:need].reshape(h, st)[:, :w * ch].reshape(h, w, ch)[:, :, 2::-1]
            r = engine(np.ascontiguousarray(im))
            rows = []
            for txt, box, score in zip(r.txts or (), r.boxes if r.boxes is not None else (), r.scores or ()):
                xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
                rows.append([txt, int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys)),
                             round(float(score), 2)])
            rep = {"id": m["id"], "rows": rows, "ms": int((time.time() - t0) * 1000)}
        except Exception as exc:  # noqa: BLE001
            rep = {"id": m["id"], "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        print(json.dumps(rep, ensure_ascii=False), file=out, flush=True)


if __name__ == "__main__":
    main()
