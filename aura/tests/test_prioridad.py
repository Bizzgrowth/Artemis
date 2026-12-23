#!/usr/bin/python3
"""Artemis's memory out of swap, what she opens outside of her group, the sound's priority seen, a stall with its cause.
Uses only processes of its own. Run: /usr/bin/python3 aura/tests/test_prioridad.py"""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (systemd y /proc): se salta en Windows")
    _sys.exit(0)
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import prioridad as pr  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f" {extra}"))


era = pr._grupo()
check("before moving, nothing is let go", pr.suelta(os.getpid()) is False and pr._grupo() == era)
if pr.quieta("aura-prueba"):
    yo = pr._grupo()
    check("own group", yo != era and f"aura-prueba-{os.getpid()}" in yo, yo)
    check("never to swap", (pr.CG / yo.lstrip("/") / "memory.swap.max").read_text().strip() == "0")
    check("asked twice, moved once", pr.quieta() is True and pr._grupo() == yo)
    dentro, fuera = subprocess.Popen(["sleep", "5"]), subprocess.Popen(["sleep", "5"])
    t = time.perf_counter()
    ok = pr.suelta(fuera.pid)
    ms = (time.perf_counter() - t) * 1000
    check("a worker stays, an app leaves", ok and pr._grupo(dentro.pid) == yo and pr._grupo(fuera.pid) == era,
          (pr._grupo(dentro.pid), pr._grupo(fuera.pid)))
    check("letting go is instant", ms < 50, f"{ms:.1f} ms")
    dentro.kill(), fuera.kill()
    check("a dead process does not raise", pr.suelta(2 ** 22 + 7) is False)
else:
    print("(sin systemd de usuario: no se mueve nada)")
    check("without systemd it stays where it was", pr._grupo() == era)

orig, pr.ram_gb = pr.ram_gb, lambda: 4.0
check("little memory: the ear may swap", pr.sin_swap() == [])
pr.ram_gb = lambda: 16.0
check("enough memory: it may not", pr.sin_swap() == ["-p", "MemorySwapMax=0"])
pr.ram_gb = orig
check("reads this machine's memory", pr.ram_gb() > 0.5, pr.ram_gb())
check("the sound check answers a list", isinstance(pr.sonido_sin_prioridad(), list))

a = pr.gastos(os.getpid())
t = time.monotonic()
while time.monotonic() - t < 0.4:
    sum(range(1000))
b = pr.gastos(os.getpid())
time.sleep(0.4)
c = pr.gastos(os.getpid())
check("busy shows as CPU or queue", (b[0] - a[0]) + (b[1] - a[1]) > 250, (a, b))
check("asleep does not", c[0] - b[0] < 100, (b, c))

import threading
import vigia
fin = threading.Event()


def _gira():
    while not fin.is_set():
        sum(range(1000))


h = threading.Thread(target=_gira, name="el-que-gira", daemon=True)
h.start()
vistos = [vigia.dormidos_en() for _ in range(40) if not time.sleep(0.005)]
fin.set()
h.join()
check("a stall names the thread that is not asleep", any("el-que-gira R" in v for v in vistos), vistos[:3])
check("nobody else when all sleep", "el-que-gira" not in vigia.dormidos_en())
print("FAILS:", fails)
sys.exit(bool(fails))
