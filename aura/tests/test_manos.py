#!/usr/bin/python3
"""Escape twice stops her, one does not; her own Escapes do not count; she waits for his hand. Needs a private display.
Run: aura/tests/aislado.sh 5 /usr/bin/python3 aura/tests/test_manos.py"""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (Xvfb y evdev): se salta en Windows")
    _sys.exit(0)
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

if os.environ.get("DISPLAY", ":0").split(".")[0] in (":0", ""):
    sys.exit("necesita una pantalla privada (Xvfb), nunca :0")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import manos  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f" {extra}"))


def teclas(*k, pausa=0.12):
    for n, t in enumerate(k):
        if n:
            time.sleep(pausa)
        subprocess.run(["xdotool", "key", t], timeout=5)
    time.sleep(0.15)


veces = []
m = manos.Manos(lambda n: veces.append(n))
m.listo.wait(3)
check("it listens", m.vivo)
teclas("Escape")
check("one Escape does nothing", veces == [], veces)
time.sleep(0.6)
teclas("Escape", "Escape")
check("two stop her", veces == [2], veces)
time.sleep(0.6)
teclas("Escape", "Escape", "Escape")
check("three are told as three (a terminal asks for three)", veces == [2, 2, 3], veces)
veces[:] = [2]
time.sleep(0.6)
teclas("Escape", "a", "Escape")
check("with a key between them, no", len(veces) == 1, veces)
time.sleep(0.6)
teclas("Escape", "Escape", pausa=0.8)
check("slowly, no", len(veces) == 1, veces)
time.sleep(0.6)
import system_tools as st  # noqa: E402
for _ in range(2):
    st.xdo("key", "Escape")
    time.sleep(0.1)
check("hers do not count", len(veces) == 1, veces)
time.sleep(0.3)
teclas("Escape", "Escape")
check("his do, right after hers", len(veces) == 2, veces)

# she waits for his hand
manos.tecla_at = manos.raton_at = 0.0
r = []


def espera():
    r.append(manos.ceder(2.0))


t = threading.Thread(target=espera)
t.start()
t.join()
check("nobody touching: no wait", r[-1] < 0.05, r)
fin = time.monotonic() + 0.8
t = threading.Thread(target=espera)
manos.movido()
t.start()
while time.monotonic() < fin:
    manos.movido()
    time.sleep(0.05)
t.join()
check("she waits while he moves and a bit more", 1.0 < r[-1] < 1.7, r)
manos.movido()
stop = threading.Event()
threading.Thread(target=lambda: [manos.movido() or time.sleep(0.05) for _ in range(100) if not stop.is_set()], daemon=True).start()
t = threading.Thread(target=espera)
t.start()
t.join()
stop.set()
check("but not for ever", 1.9 < r[-1] < 2.4, r)
manos.movido()
check("never on the interface's thread", manos.ceder() == 0.0)
manos.raton_at = 0.0
with manos.mias():
    manos.movido()
manos.movido()
check("her own movement is not his", manos.raton_at == 0.0)
c0 = time.process_time()
time.sleep(1)
check("asleep it costs nothing", time.process_time() - c0 < 0.02, time.process_time() - c0)
# the real pointer reader tells her mouse from his
import raton  # noqa: E402
rr = raton.Raton()
time.sleep(0.4)
manos.raton_at = 0.0
st.xdo("mousemove", "300", "300")
time.sleep(0.3)
check("the mouse she moves is not his", manos.raton_at == 0.0 and rr.leer() == (300, 300), rr.leer())
subprocess.run(["xdotool", "mousemove", "200", "210"], timeout=5)
time.sleep(0.2)
check("the one he moves is", manos.raton_at > 0, rr.leer())
rr.parar()
m.parar()
time.sleep(0.2)
check("it ends when told", not m.vivo)
# what the app does with it: only when there is something to stop, and three times in a terminal
import types  # noqa: E402

import aura_app as g  # noqa: E402

g.sev = lambda *_a: None
g.system_tools.is_terminal = lambda w: w == "terminal"


def paradas(n, busy=False, habla=False, delante=None, puesto=True):
    r = []
    yo = types.SimpleNamespace(
        settings={"escape_para": puesto}, engine=types.SimpleNamespace(busy=busy), confirm_current=None, confirm_queue=[],
        voice_speaking=False, voice_out=types.SimpleNamespace(speaking=habla), stop_all=lambda: r.append(1))
    g.system_tools._screen = lambda: types.SimpleNamespace(get_active_window=lambda: delante)
    g.App._escape_para(yo, n)
    return len(r)


check("working: two stop everything", paradas(2, busy=True) == 1)
check("speaking: too", paradas(2, habla=True) == 1)
check("idle: nothing", paradas(2) == 0)
check("in a terminal two are his, three stop her", (paradas(2, True, delante="terminal"), paradas(3, True, delante="terminal")) == (0, 1))
check("turned off in Ajustes: nothing", paradas(2, True, puesto=False) == 0)
print("FAILS:", fails)
sys.exit(bool(fails))
