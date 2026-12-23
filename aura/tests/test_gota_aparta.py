"""The Drop never covers what Artemis points at or draws (the user's complaint, 20/12: the bubble with the voice and
the transcript sat on top of the marked icon). Offscreen: a drawing is made, the Drop is put on it, and after its
tick its body+bubble area must not touch the drawing; and the app never flies the Drop onto a pointed thing.

    .venv\\Scripts\\python.exe aura\\tests\\test_gota_aparta.py
"""

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("skip: sin PySide6")
    sys.exit(0)

import bucle  # noqa: E402

app = QApplication(sys.argv)
bucle.usar_qt()
from ui_qt import dibujo, gota  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


def pump(sec):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


ov = dibujo.get()
ov.draw([{"forma": "rect", "x": 600, "y": 300, "w": 120, "h": 80}])
pump(0.3)
zonas = ov.zonas()
check("la capa de dibujo dice dónde dibujó", len(zonas) == 1, str(zonas))

c = gota.Companion(lambda ok: None, lambda: None)
c.enabled = True
c.set_state("working", "Señalando")
c.say("Aquí está el icono que buscas")
c.tip = (640.0, 320.0)  # right on the drawing
c._apartar()
dx, dy, rw, rh = c.ROOM
x, y = c.tip
zx, zy, zw, zh = zonas[0]
overlap = x + dx < zx + zw and zx < x + dx + rw and y + dy < zy + zh and zy < y + dy + rh
check("la gota y su burbuja se apartan del dibujo", not overlap, f"tip={c.tip} zona={zonas[0]}")
moved = abs(x - 640) + abs(y - 320)
check("se aparta lo justo (cerca, no al otro lado de la pantalla)", moved < 600, f"{moved:.0f}px")
src = (HERE / "aura_app.py").read_text(encoding="utf-8")
check("la app no vuela la gota encima de lo señalado o dibujado",
      'if name not in ("senalar", "dibujar"):' in src)
ov.clear()
print("FAILS:", fails)
sys.exit(1 if fails else 0)
