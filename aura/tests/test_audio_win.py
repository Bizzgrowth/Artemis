"""Windows sound pipes (audio_win.py, aec_win.py) without touching the user's microphone or making a sound:
devices are listed, one second of SILENCE is played through the speaker pipe, and the system's voice processor
(echo cancellation) is created and configured without opening the microphone. Skips on other systems.

    .venv\\Scripts\\python.exe aura\\tests\\test_audio_win.py
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

if sys.platform != "win32":
    print("skip: solo Windows")
    sys.exit(0)

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


aw = [sys.executable, "-I", str(HERE / "audio_win.py")]
r = subprocess.run(aw + ["dispositivos"], capture_output=True, text=True, timeout=20)
devs = json.loads(r.stdout or "{}")
check("devices listed", r.returncode == 0 and isinstance(devs.get("salida"), list), r.stdout[:120])

t0 = time.monotonic()
p = subprocess.run(aw + ["reproduce", "--rate", "24000"], input=b"\0" * 48000, capture_output=True, timeout=20)
dt = time.monotonic() - t0
check("speaker pipe plays 1 s of silence and exits", p.returncode == 0 and 0.9 < dt < 8, f"{dt:.1f}s {p.stderr[:120]!r}")

import comtypes.client as cc  # noqa: E402

import aec_win  # noqa: E402

dmo = cc.CreateObject(aec_win.CLSID_CWMAudioAEC, interface=aec_win.IMediaObject)
store = dmo.QueryInterface(aec_win.IPropertyStore)
aec_win._set(store, aec_win.PID_DMO_SOURCE_MODE, aec_win.VT_BOOL, -1)
aec_win._set(store, aec_win.PID_SYSTEM_MODE, aec_win.VT_I4, aec_win.SINGLE_CHANNEL_AEC)
check("voice processor created and configured (mic not opened)", store.GetCount() > 0)
buf = aec_win._Buffer(320)
check("our IMediaBuffer answers", buf.QueryInterface(aec_win.IMediaBuffer).GetMaxLength() == 320)
check("ear asks for echo cancellation on Windows", "--eco" in (HERE / "ear_worker.py").read_text(encoding="utf-8"))
print("FAILS:", fails)
sys.exit(1 if fails else 0)
