"""The in-process mic chain (supresor.py): the gate's timings and attenuation, the chain keeps the ear's hops (int16,
same length), DeepFilterNet3 streaming agrees with the whole-sequence reference and removes noise. Synthetic
signals, no network, no devices. The model parts are skipped (said clearly) when the model is not installed."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(), "aura.db"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

import supresor as S  # noqa: E402

RATE = 16_000
FAILS = 0


def check(name, ok, info=""):
    global FAILS
    FAILS += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  -> {info}"), flush=True)


def db(x):
    return 10 * np.log10(np.mean(np.asarray(x, np.float64) ** 2) + 1e-20)


def tone(secs, amp, f=440.0):
    t = np.arange(int(secs * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)


def run_gate(g, x, hop=512):
    return np.concatenate([g.process(x[i:i + hop]) for i in range(0, len(x), hop)])


# ---------------------------------------------------------------- the gate
loud, quiet = 0.2, 0.004  # -17 dBFS RMS (him, close) vs -51 dBFS (the TV far away)
g = S.Puerta()  # Linux defaults: -24 dB, 60 dB, 5 / 250 / 300 ms
x = np.concatenate((tone(0.5, quiet), tone(0.5, loud), tone(1.0, quiet)))
y = run_gate(g, x)
ms = lambda a, b: slice(int(a * RATE / 1000), int(b * RATE / 1000))  # noqa: E731
check("below the threshold: cut by ~60 dB", db(y[ms(200, 480)]) - db(x[ms(200, 480)]) < -55,
      db(y[ms(200, 480)]) - db(x[ms(200, 480)]))
check("above it: passes untouched once open", abs(db(y[ms(560, 1000)]) - db(x[ms(560, 1000)])) < 0.2,
      db(y[ms(560, 1000)]) - db(x[ms(560, 1000)]))
k = int(0.5 * RATE)
opened = next(i for i in range(k, len(y)) if abs(y[i]) > 0.5 * loud * abs(np.sin(2 * np.pi * 440 * i / RATE)) and
              abs(np.sin(2 * np.pi * 440 * i / RATE)) > 0.5)
check("opens within ~attack + sidechain (5 + 10 ms)", (opened - k) / RATE * 1000 < 25, (opened - k) / RATE * 1000)
check("held open 250 ms after the voice stops", abs(db(y[ms(1010, 1200)]) - db(x[ms(1010, 1200)])) < 1.5,
      db(y[ms(1010, 1200)]) - db(x[ms(1010, 1200)]))
check("then closes (release 300 ms): -40 dB or more after ~1 s", db(y[ms(1900, 2000)]) - db(x[ms(1900, 2000)]) < -40,
      db(y[ms(1900, 2000)]) - db(x[ms(1900, 2000)]))
g2 = S.Puerta(activa=False)
check("off: untouched", np.array_equal(run_gate(g2, x), x))
g3 = S.Puerta(umbral_db=-60)
y3 = run_gate(g3, x)
check("a lower threshold lets the quiet voice through", abs(db(y3[ms(200, 480)]) - db(x[ms(200, 480)])) < 1.0,
      db(y3[ms(200, 480)]) - db(x[ms(200, 480)]))
g4 = S.Puerta(reduccion_db=20)
y4 = run_gate(g4, x)
check("reduction is what it says (20 dB)", abs((db(y4[ms(200, 480)]) - db(x[ms(200, 480)])) + 20) < 1.0,
      db(y4[ms(200, 480)]) - db(x[ms(200, 480)]))

# ---------------------------------------------------------------- the chain without the model
c = S.Cadena({}, log=lambda _m: None, model_dir=tempfile.mkdtemp())
check("no model: only the gate, and it says why", c.df is None and "solo la puerta" in c.por_que, c.por_que)
raw = (np.random.default_rng(0).normal(0, 3000, 512)).astype(np.int16).tobytes()
out = c.process(raw)
check("an ear hop in, the same int16 hop out", isinstance(out, bytes) and len(out) == len(raw))
check("estado() for the log", set(c.estado()) >= {"engine", "delay_ms", "cpu_ms"} and c.estado()["engine"] == "")
c.set({"mic.puerta": False})
check("gate switch off: passes as is", c.process(raw) == raw)

# ---------------------------------------------------------------- DeepFilterNet3
if not S.modelo_listo():
    print(f"SKIP DeepFilterNet3: no está el modelo en {S.MODEL_DIR} (python aura/supresor.py instalar)")
else:
    rng = np.random.default_rng(1)
    t = np.arange(int(3.0 * RATE)) / RATE
    # a voiced-like signal: harmonics of 140 Hz with a syllable envelope, plus white noise
    env = (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t)) * (t > 0.5)
    voice = sum(np.sin(2 * np.pi * 140 * h * t) / h for h in range(1, 20)) * env * 0.08
    noise = rng.normal(0, 0.01, len(t))
    x = (voice + noise).astype(np.float32)
    d = S.DeepFilter()
    w = d.whole(x)
    check("whole(): same length", len(w) == len(x))
    check("noise alone (first 0.5 s) gets at least 15 dB quieter", db(w[1600:7600]) - db(x[1600:7600]) < -15,
          db(w[1600:7600]) - db(x[1600:7600]))
    xp = np.concatenate((x, np.zeros(d.delay + 512, np.float32)))
    out = np.concatenate([d.process(xp[i:i + 512]) for i in range(0, len(xp) - 511, 512)])
    check("streaming keeps the length of every call", len(out) == (len(xp) - 511 + 511) // 512 * 512)
    s = out[d.delay: d.delay + len(x)]
    a, b = int(0.1 * RATE), len(x) - 1600
    ws = d.whole(np.concatenate((np.zeros(d.grid, np.float32), x)))[d.grid:]  # the stream's frame grid
    err = db(s[a:b] - ws[a:b]) - db(ws[a:b])
    check("streaming == whole() on the same frame grid (state carried, < -60 dB)", err < -60, err)
    check("fixed delay under 100 ms", d.delay / RATE * 1000 < 100, d.delay / RATE * 1000)
    d.set(0)
    d.reset()
    o0 = np.concatenate([d.process(xp[i:i + 512]) for i in range(0, len(xp) - 511, 512)])
    e0 = db(o0[d.delay + a: d.delay + b] - x[a:b]) - db(x[a:b])
    check("intensity 0 = no cleaning (the input back, delayed; only the 7.8 kHz resampler edge differs)", e0 < -20, e0)
    c = S.Cadena({}, log=lambda _m: None)
    hops = [(x[i:i + 512] * 32768).astype(np.int16).tobytes() for i in range(0, len(x) - 511, 512)]
    outs = [c.process(h) for h in hops]
    check("chain: every hop the same size", all(len(o) == len(h) for o, h in zip(outs, hops)))
    check("chain reports DeepFilter and its delay", c.estado()["engine"] == "deepfilter" and c.delay_ms > 0,
          c.estado())
    c.set({"mic.ruido": False})
    check("Supresor off: bypassed (no model run)", c.estado()["engine"] == "" and
          len(c.process(hops[0])) == len(hops[0]))

print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
