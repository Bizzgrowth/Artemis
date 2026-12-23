#!/usr/bin/python3
"""What used to close or freeze Artemis: the watchdog freeing the interface thread's objects, libwnck windows
finalised by a worker, the mouse asked to the X server from the interface thread, the installed apps listed there, and
crash reports that blamed the wrong thread. Needs a private display (never :0).

Run: aura/tests/aislado.sh 5 /usr/bin/python3 aura/tests/test_estabilidad.py
"""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (Xvfb): se salta en Windows")
    _sys.exit(0)
import os
import subprocess
import sys
import types
import threading
import time
from pathlib import Path

if os.environ.get("DISPLAY", ":0").split(".")[0] in (":0", ""):
    sys.exit("necesita una pantalla privada (Xvfb), nunca :0")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import raton  # noqa: E402
import self_tools  # noqa: E402
import system_tools as st  # noqa: E402
import vigia  # noqa: E402
import vocab  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


def spin(secs):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        Gtk.main_iteration_do(False)
        time.sleep(0.002)


# 1. the watchdog reads the main thread's stack and never frees what lives in it
freed = []


class Cosa:
    def __del__(self):
        freed.append(threading.current_thread() is threading.main_thread())


sys.setswitchinterval(0.001)  # as the app does (aura_app.main)
main_id = threading.main_thread().ident
stop, seen, took = threading.Event(), [], []


def watch():
    while not stop.is_set():
        t = time.monotonic()
        seen.append(vigia.donde(main_id))
        took.append(time.monotonic() - t)


th = threading.Thread(target=watch)
th.start()


def trabajo_del_hilo_principal():
    cosa = Cosa()
    return sum(i for i in range(4000)) and cosa is None


t0 = time.monotonic()
while time.monotonic() - t0 < 1.5:
    trabajo_del_hilo_principal()
stop.set()
th.join()
check("the stack names the function the main thread was in", any("trabajo_del_hilo_principal" in s for s in seen), len(seen))
check("nothing of the main thread was freed by the watchdog", freed and all(freed), f"{len(freed)} objects")
took.sort()
check("reading it is cheap", took[len(took) // 2] < 0.02, f"median {took[len(took) // 2] * 1000:.1f} ms")
src = (Path(__file__).resolve().parent.parent / "aura_app.py").read_text(encoding="utf-8")
check("the app never takes live frames", "sys._current_frames()." not in src)

# 2. a window closed while a worker still holds it: no crash when the worker lets it go
hold, go = [], threading.Event()
code = "import gi;gi.require_version('Gtk','3.0');from gi.repository import Gtk;w=Gtk.Window(title='efimera%d');w.show();Gtk.main()"
for i in range(6):
    p = subprocess.Popen(["/usr/bin/python3", "-c", code % i])
    end = time.monotonic() + 8
    ws = []
    while time.monotonic() < end and not ws:
        spin(0.1)
        ws = [w for w in st.windows() if (w.get_name() or "").startswith("efimera")]
    box = [(w, w.get_application()) for w in ws]
    hold.append(len(ws))
    del ws

    def worker(box=box):
        go.wait(5)
        box.clear()  # the last Python reference, dropped off the GTK thread

    t = threading.Thread(target=worker)
    t.start()
    del box
    p.terminate()
    p.wait()
    spin(0.4)
    go.set()
    t.join()
    go.clear()
check("the test windows were seen", all(hold), str(hold))
check("closed windows are kept, never freed off the GTK thread", len(st._CERRADOS) >= 6, len(st._CERRADOS))
import gc  # noqa: E402
gc.collect()
spin(0.3)
check("the app is alive after them", True)

# 3. the mouse without the interface thread
r = raton.Raton()
end = time.monotonic() + 3
while r.leer() is None and time.monotonic() < end:
    time.sleep(0.02)
subprocess.run(["xdotool", "mousemove", "321", "234"], check=True)
time.sleep(0.15)
check("the mouse position is right", r.leer() == (321, 234), r.leer())
check("with a scaled screen too", r.leer(2) == (160, 117), r.leer(2))
t = time.perf_counter()
for _ in range(1000):
    r.leer()
check("asking costs nothing to the interface", time.perf_counter() - t < 0.05)
r.despierto.clear()
time.sleep(0.1)
subprocess.run(["xdotool", "mousemove", "10", "10"], check=True)
time.sleep(0.1)
check("asleep it does not ask", r.leer() == (321, 234), r.leer())
r.despierto.set()
time.sleep(0.1)
check("awake again it is up to date", r.leer() == (10, 10), r.leer())
r.parar()

# 4. the vocabulary never gathers on the interface thread
real, where = vocab._gather, []


def slow():
    where.append(threading.current_thread() is threading.main_thread())
    time.sleep(0.5)
    return [("Lento", "app instalada")]


vocab._gather = slow
vocab._cache.update(t=-1e9, items=[("Viejo", "app instalada")])
t = time.monotonic()
got = vocab.vocabulary()
check("the interface gets the last list at once", time.monotonic() - t < 0.05 and got == [("Viejo", "app instalada")])
time.sleep(0.8)
check("a worker brought the new one", vocab.vocabulary() == [("Lento", "app instalada")] and where == [False], where)
vocab._gather = real

# 4b. names by sound are compared on the task's thread (0.7 s of still pointer at the start of a task)
import engine  # noqa: E402
hilo, vieja = [], engine.vocab.hint
engine.vocab.hint = lambda t: hilo.append(threading.current_thread().name) or "pista"
yo = types.SimpleNamespace(_snap=(time.monotonic() + 60, "escritorio"), _main=lambda fn, *a: fn(*a))
sale = []
ta = threading.Thread(target=lambda: sale.append(engine.Engine._context(yo, "abre roc bot")), name="tarea")
ta.start()
ta.join(10)
engine.vocab.hint = vieja
check("the name hint is made on the task's thread", sale == [("escritorio", "pista")] and hilo == ["tarea"], (sale, hilo))

# 4c. what the ear is told: no disk on the interface thread, and not 90 s late after starting
import aura_app as g  # noqa: E402
import perfil  # noqa: E402
App = next(c for c in vars(g).values() if isinstance(c, type) and "_send_vocab" in vars(c))
leido, viejo = [], (perfil.nombres, vocab._gather)
perfil.nombres = lambda: leido.append(threading.current_thread() is threading.main_thread()) or ["Ada"]
vocab._gather = lambda: time.sleep(0.2) or [("Grok Bot", "app instalada")]
vocab._cache.update(t=0.0, items=[], gente=[])
dicho = []
app = types.SimpleNamespace(VOCAB_ORDER=App.VOCAB_ORDER, VOCAB_PEOPLE=[], ear=types.SimpleNamespace(_send=dicho.append),
                            _ear_configured=True, _vocab_timer=1)
app._send_vocab = lambda: App._send_vocab(app)
t = time.monotonic()
app._send_vocab()
check("just started: it does not wait", time.monotonic() - t < 0.1)
fin = time.monotonic() + 3
while time.monotonic() < fin and not any("Grok Bot" in d.get("vocab", "") for d in dicho):
    GLib.MainContext.default().iteration(False)
    time.sleep(0.01)
check("the ear has the names in a moment, not in 90 s", dicho and "Ada" in dicho[-1]["vocab"] and "Grok Bot" in dicho[-1]["vocab"], dicho)
check("who uses it is read on a worker", leido and not any(leido), leido)
n = len(dicho)
fin = time.monotonic() + 1.2
while time.monotonic() < fin:
    GLib.MainContext.default().iteration(False)
    time.sleep(0.01)
check("and it does not keep asking", len(dicho) == n, len(dicho) - n)
perfil.nombres, vocab._gather = viejo

# 4d. a stall says how long it was, and one of the whole program is seen too (6 s that nothing explained)
visto = []
sev, g.sev = g.sev, lambda kind, data=None, *a: visto.append((kind, (data or {}).get("ms", 0)))
reloj, siesta = [100.0], [0.25]
hora = types.SimpleNamespace(monotonic=lambda: reloj[0], sleep=lambda s: reloj.__setitem__(0, reloj[0] + siesta.pop(0)) if siesta else (_ for _ in ()).throw(SystemExit))
tiempo, g.time = g.time, hora
siesta[:] = [0.25, 0.25, 0.25, 0.25, 0.25, 0.25, 6.25]
latidos = iter([100.2, 100.4, 100.4, 100.4, 100.4, 101.3, 107.4])
ui2 = type("Ui", (), {"_gtk_beat": property(lambda self: next(latidos))})()
try:
    App._gtk_watchdog(ui2)
except SystemExit:
    pass
finally:
    g.time, g.sev = tiempo, sev
check("a stall of the interface: its whole length", any(k == "gtk_libre" and 850 <= m <= 950 for k, m in visto), visto)
check("a stall of the whole program", ("proceso_parado", 6000) in visto, visto)

# 5. a crash is blamed on the thread that crashed
log = f"""Fatal Python error: Segmentation fault

Thread 0x00007fa1 (most recent call first):
  File "{self_tools.HERE}/tts.py", line 612 in _gemini
  File "/usr/lib/python3.12/threading.py", line 1010 in run

Current thread 0x00007fa2 (most recent call first):
  File "{self_tools.HERE}/aura_app.py", line 2754 in _gtk_watchdog
  File "/usr/lib/python3.12/threading.py", line 1010 in run

Thread 0x00007fa3 (most recent call first):
  File "{self_tools.HERE}/memory.py", line 100 in _boot

Extension modules: gi._gi (total: 1)
"""
b = self_tools._blocks(log.splitlines())
check("the crash names the current thread", b and self_tools._where(b[0]["trace"]).startswith("aura_app.py:2754"),
      self_tools._where(b[0]["trace"]) if b else "")

print("FAILS:", fails)
sys.exit(1 if fails else 0)
