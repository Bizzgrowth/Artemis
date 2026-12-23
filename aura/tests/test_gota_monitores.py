"""The Drop keeps its size across monitors with different scales (23/12: half on his laptop at 150 % and half on the
HP at 100 %, Windows rescaled the window and Qt kept 507x280 instead of 760x420: every bubble past that was cut).
Needs Windows and two monitors with different scales; a transparent test window, no input."""
import ctypes
import ctypes.wintypes as w
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if sys.platform != "win32":
    print("solo Windows (escalas por monitor)")
    sys.exit(0)
import system_tools  # noqa: E402,F401  (per-monitor DPI first, as in Artemis)
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication([])
scr = app.screens()
if len({s.devicePixelRatio() for s in scr}) < 2:
    print("hace falta otro monitor con otra escala: nada que comprobar")
    sys.exit(0)
from ui_qt import gota, piezas  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


u = ctypes.windll.user32


def phys(x):
    r = w.RECT()
    u.GetWindowRect(int(x.winId()), ctypes.byref(r))
    return r.right - r.left


def pump(s):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


# x positions that put the window on one monitor, on the other, and half on each (both ways)
a, b = sorted(scr, key=lambda s: s.geometry().left())[:2]
edge = b.geometry().left()
XS = [edge + 100, edge - 100, edge - 300, edge - 500, edge - 380, edge - 200, edge, edge + 200, edge - 900, edge - 400,
      edge - 350, edge - 420, edge - 360, edge + 300]

v = QWidget()
piezas.floating(v, through=True)
v.setWindowTitle("prueba tamaño fijo")
v.setFixedSize(760, 420)
v.move(edge + 100, 300)
v.show()
pump(0.4)
bad = []
for x in XS:
    v.move(x, 300)
    pump(0.25)
    if v.size().toTuple() != (760, 420) or abs(phys(v) - 760 * v.screen().devicePixelRatio()) > 3:
        bad.append((x, v.size().toTuple(), phys(v)))
check("a fixed-size floating window keeps its size on every monitor", not bad, bad)
v.close()

g = gota.Companion(lambda ok: None, lambda: None)
pos = [QPoint(edge + 300, 300)]
gota.QCursor.pos = staticmethod(lambda: pos[0])
g.say("Una respuesta larga para ver que la burbuja no se corta al cruzar de un monitor a otro")
bad = []
for x in XS:
    pos[0] = QPoint(x + gota.AX - gota.REST[0], 300)
    pump(0.35)
    if g.size().toTuple() != (gota.W, gota.H) or abs(phys(g) - gota.W * g.screen().devicePixelRatio()) > 3:
        bad.append((x, g.size().toTuple(), phys(g)))
check("the Drop keeps 760x420 on every monitor, also half on each", not bad, bad)
g.close()
pump(0.2)
print("FALLOS:", fails)
sys.exit(1 if fails else 0)
