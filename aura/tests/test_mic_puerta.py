"""The Linux mic chain (PipeWire filter-chain): suppressor + gate, every knob mapped to a live control, both engines
build a valid graph; the installer is pinned. Pure: no PipeWire, no network (runs on Windows too)."""
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(), "aura.db"))
import mic_chain as m  # noqa: E402

FAILS = 0


def check(name, ok):
    global FAILS
    if not ok:
        FAILS += 1
    print(("ok   " if ok else "FAIL ") + name)


c = m.controls({}, "deepfilter")
check("deepfilter: strength is the attenuation limit", c["dn:Attenuation Limit (dB)"] == 85)
if m.LSP.is_file():
    check("gate on by default", c["gate:Bypass"] == 0.0)
    check("-24 dB threshold in linear gain", abs(c["gate:Curve threshold (G)"] - 10 ** (-24 / 20)) < 1e-9)
    check("60 dB reduction", abs(c["gate:Reduction (G)"] - 0.001) < 1e-9)
    check("gate off = bypass", m.controls({"mic.puerta": False})["gate:Bypass"] == 1.0)
    check("threshold never above 0 dB", m.controls({"mic.puerta_umbral": 12})["gate:Curve threshold (G)"] == 1.0)
r = m.controls({"mic.supresor": 120, "mic.rn_gracia": 200}, "rnnoise")
check("rnnoise: strength capped at 99 %", r["dn:VAD Threshold (%)"] == 99.0)
check("rnnoise: grace mapped", r["dn:VAD Grace Period (ms)"] == 200.0)
check("every live key maps to a control", all(k in m._KEY_CONTROLS for k in m.LIVE_KEYS))
conf = m._conf({})
check("graph links the suppressor into the gate" if m.LSP.is_file() else "graph has the suppressor",
      ('input = "gate:Input"' in conf) if m.LSP.is_file() else "name = dn" in conf)
check("output is the clean source", 'node.name = "aura_voz"' in conf)
check("installer is pinned to releases", all("/releases/download/" in u for u, _ in m.RELEASES.values()))
check("plugins live in Artemis's data folder", str(m.LADSPA).endswith("ladspa") and "aura" in str(m.LADSPA).lower())
check("gain is not a live chain knob", "mic.ganancia" not in m.LIVE_KEYS)
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
