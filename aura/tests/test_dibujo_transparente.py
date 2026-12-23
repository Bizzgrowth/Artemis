"""The drawing layer is transparent on the real screen: whatever is under a circle, a highlight or a label must
still be seen around and through it (never a white or grey box). A test window of our own is painted with a
strong checker pattern, Artemis draws on it, and only that window's rectangle of the screen is captured and checked:
pixels away from the shapes must be the pattern's exact colours; pixels inside the highlight must still show the
pattern (tinted). The test window is closed at the end; nothing else of the user's screen is captured.

    .venv\\Scripts\\python.exe aura\\tests\\test_dibujo_transparente.py
"""

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.pop("QT_QPA_PLATFORM", None)
try:
    import PySide6  # noqa: F401
except ImportError:
    print("skip: sin PySide6")
    sys.exit(0)
if sys.platform != "win32" and not os.environ.get("DISPLAY"):
    print("skip: sin pantalla")
    sys.exit(0)

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

import bucle  # noqa: E402

app = QApplication(sys.argv)
bucle.usar_qt()
from ui_qt import dibujo  # noqa: E402

A, B = QColor(220, 40, 40), QColor(40, 160, 60)  # red / green checker: nothing Artemis draws uses these
CELL = 20


class Checker(QWidget):
    def paintEvent(self, _e):
        p = QPainter(self)
        for y in range(0, self.height(), CELL):
            for x in range(0, self.width(), CELL):
                p.fillRect(x, y, CELL, CELL, A if (x // CELL + y // CELL) % 2 == 0 else B)
        p.end()


w = Checker()
w.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
w.setAttribute(Qt.WA_ShowWithoutActivating)
scr = QGuiApplication.primaryScreen().availableGeometry()
w.setGeometry(scr.x() + 40, scr.y() + 40, 600, 360)
w.show()


def pump(sec):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


pump(0.6)
g = w.geometry()
dpr = w.devicePixelRatioF()
ov = dibujo.get()
res = ov.draw([
    {"forma": "circulo", "x": g.x() + 40, "y": g.y() + 40, "w": 160, "h": 100},
    {"forma": "resaltar", "x": g.x() + 260, "y": g.y() + 40, "w": 200, "h": 80},
    {"forma": "etiqueta", "x": g.x() + 80, "y": g.y() + 240, "texto": "Este icono"},
])
pump(1.2)
shot = QGuiApplication.primaryScreen().grabWindow(0, g.x(), g.y(), g.width(), g.height()).toImage()
ov.clear()
pump(0.3)
w.close()
pump(0.2)

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


def px(x, y):
    return shot.pixelColor(int(x * dpr), int(y * dpr))


def near(c, ref, tol=18):
    return abs(c.red() - ref.red()) <= tol and abs(c.green() - ref.green()) <= tol and abs(c.blue() - ref.blue()) <= tol


check("dibujó", "ok" in res.lower() or "dibuj" in res.lower() or bool(res), res[:80])
# far from every shape: the checker exactly
far = [(560, 20), (560, 330), (20, 330), (230, 200), (520, 200)]
bad = [(x, y, px(x, y).name()) for x, y in far
       if not (near(px(x, y), A) or near(px(x, y), B))]
check("lejos de los dibujos se ve lo de debajo (sin cuadro blanco)", not bad, str(bad))
# the inside of the circle (its outline is a thin ring): still the checker
inside = [(120, 90), (100, 80)]
bad = [(x, y, px(x, y).name()) for x, y in inside if not (near(px(x, y), A, 30) or near(px(x, y), B, 30))]
check("dentro del círculo se ve lo de debajo", not bad, str(bad))
# inside the highlight: tinted, but the checker still shows through (red and green cells stay different)
h1, h2 = px(270, 50), px(290, 50)  # two neighbouring cells
diff = abs(h1.red() - h2.red()) + abs(h1.green() - h2.green())
check("el resaltado deja ver lo de debajo (translúcido)", diff > 40, f"{h1.name()} {h2.name()}")
white = sum(1 for y in range(0, g.height(), 7) for x in range(0, g.width(), 7)
            if px(x, y).lightness() > 245)
check("casi nada blanco puro en la zona (solo textos/etiquetas)", white < 120, f"{white} puntos blancos")
print("FAILS:", fails)
sys.exit(1 if fails else 0)
