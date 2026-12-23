"""Talking to Artemis from another computer (remoto.py + ear_worker.Lejos). No real sound, no Chrome Remote Desktop.

Run: .venv/bin/python aura/tests/test_remoto.py
"""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (PipeWire de Chrome Remote Desktop): se salta en Windows")
    _sys.exit(0)
import ctypes
import os
import queue
import socket
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="aura-remoto-"))
os.environ["AURA_CRD_DIR"] = str(TMP / "crd")
os.environ["AURA_DB"] = str(TMP / "aura.db")
sys.path.insert(0, str(HERE.parent))
import ear_worker as ew  # noqa: E402
import remoto  # noqa: E402

bad = []


def check(what, ok, got=""):
    print(("[PASS] " if ok else "[FAIL] ") + what, "" if ok else got, flush=True)
    if not ok:
        bad.append(what)


def onda(partes) -> str:
    x = np.concatenate([np.full(int(s * 16000), 0.0) if not a else a * np.sin(np.arange(int(s * 16000)) * 0.17) for s, a in partes])
    f = tempfile.mktemp(suffix=".wav", dir=TMP)
    with wave.open(f, "wb") as o:
        o.setnchannels(1), o.setsampwidth(2), o.setframerate(16000)
        o.writeframes(x.astype("<i2").tobytes())
    return "file:" + f


def oido():
    q, ev = queue.Queue(), []
    lej = ew.Lejos(q, ev.append)
    lej.HOLD_S = 0.5
    lej.usa(onda([(1.0, 0), (0.6, 5000), (1.4, 0)]))  # closed mic, he talks, closed again
    t0, casa, prev = time.monotonic(), [], None
    while time.monotonic() - t0 < 8 and not (len(casa) > 1 and casa[-1][1] is False):  # until it goes back, not a fixed time
        v = lej.vivo()
        if v != prev:
            casa.append((round(time.monotonic() - t0, 2), v))
            prev = v
        time.sleep(0.01)
    trozos = [np.abs(np.frombuffer(x, np.int16)).max() for x in list(q.queue)]
    check("a closed remote mic leaves the house's mic alone", casa[0][1] is False and casa[1][0] > 0.3, casa)
    segs = sum(x > 100 for x in trozos) * ew.HOP / 16000
    check("the remote voice reaches the ear whole, from its first sound", 0.58 <= segs <= 0.68 and trozos[0] > 100, segs)
    check("back to the house after a while without sound", casa[-1][1] is False, casa)
    time.sleep(0.4)
    check("it says when it starts and ends", ev == [{"remoto": True}, {"remoto": False}], ev)
    lej.usa(onda([(5, 5000)]))
    time.sleep(0.6)
    rec = lej.rec
    lej.usa("")
    time.sleep(0.3)
    check("told to stop: its recorder ends", rec.poll() is not None and not lej.vivo())
    check("last word: not remote", ev[-1] == {"remoto": False}, ev)


def puente():
    calls, cambios = [], []
    r = remoto.Remoto({}, calls.append, cambios.append)
    r._sonido = lambda on: setattr(r, "_salida", ["x"] if on else [])
    gente, mic = [False], [False]
    r.conectado, remoto.hay_micro = lambda: gente[0], lambda _s: mic[0]
    r.tick()
    check("no Chrome Remote Desktop: nothing happens", not calls and not cambios and not r._salida)
    (TMP / "crd").mkdir()
    (TMP / "crd" / "native").touch()
    r.tick()
    check("nobody connected: no sound is copied", not r._salida and not cambios)
    gente[0] = True
    r.tick(), r.tick()
    check("somebody connects: sound copied, told once", bool(r._salida) and cambios == [{"cliente": True, "micro": False, "sonido": True}], cambios)
    mic[0] = True
    r.tick(), r.tick()
    check("its mic appears: the ear is told once", calls == [f"unix:{TMP}/crd/native"], calls)
    r.settings["remoto.micro"] = False
    r.tick()
    check("switched off in settings: the ear leaves it", calls[-1] == "" and bool(r._salida))
    r.settings["remoto.micro"] = True
    r.tick()
    gente[0] = False
    r.tick()
    check("they leave: sound and mic end", calls[-1] == "" and not r._salida and cambios[-1]["cliente"] is False, (calls, cambios))


def sesion():
    n0 = remoto._udp_libres(os.getpid())
    s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
    s[0].bind(("127.0.0.1", 0))
    s[1].connect(("127.0.0.1", s[0].getsockname()[1]))  # with a peer (its own server): not a session
    check("a session is seen by its open sockets", remoto._udp_libres(os.getpid()) == n0 + 1)
    s[0].close()
    check("and its end too", remoto._udp_libres(os.getpid()) == n0)


def biblioteca():
    if not remoto.shutil.which("gcc"):
        print("[SKIP] no gcc")
        return
    dest = TMP / remoto.LIB
    mal = remoto.compila(dest)
    if "no encuentro" in mal:
        print("[SKIP]", mal)
        return
    # in its own process: loaded by name like the host does, it must give its function AND every one of the real library
    code = f"import ctypes;l=ctypes.CDLL({str(dest)!r});l.pw_init(None,None);print(all(hasattr(l,x) for x in ('pw_core_get_registry','pw_stream_new','pw_context_connect','pw_thread_loop_new')))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20)
    check("the bridge library gives the missing function and all the others", not mal and out.stdout.strip() == "True", mal + out.stderr)


for f in (oido, puente, sesion, biblioteca):
    f()
print("FALLOS:", bad) if bad else print("todo bien")
sys.exit(bool(bad))
