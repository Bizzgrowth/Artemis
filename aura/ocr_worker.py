"""Local text reading of a picture (RapidOCR / PP-OCR on the CPU). Runs in .venv, started by ocr.py when an app
publishes nothing by accessibility (games, custom toolkits). Free, offline: the picture never leaves the PC.

stdin:  one JSON line {"id": n, "w":, "h":, "stride":, "ch": 3|4, "size": bytes} followed by the raw RGB(A) bytes
stdout: one JSON line {"id": n, "rows": [[text, x, y, w, h, score], ...], "ms":} or {"id": n, "error": "..."}
"""
import json
import os
import sys
import time


def main() -> None:
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # whatever a library prints goes to the log, not into the protocol
    os.nice(5)
    import numpy as np
    from rapidocr import RapidOCR

    engine = RapidOCR(params={"Global.use_cls": False, "Global.log_level": "error",
                              "EngineConfig.onnxruntime.intra_op_num_threads": 4})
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
