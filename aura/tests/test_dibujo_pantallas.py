"""Marks land on the right screen when the screens have different scales (23/12: a 150 % laptop beside a 100 %
monitor; one layer spanning both drew the terminal's mark on the laptop and missed even the taskbar icon), and
they clear themselves. Qt's offscreen platform with two virtual screens: nothing is shown on the real desktop.

    .venv\\Scripts\\python.exe aura\\tests\\test_dibujo_pantallas.py
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # a redirected console is cp1252 on Windows
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
try:
    import PySide6  # noqa: F401
except ImportError:
    print("skip: sin PySide6")
    sys.exit(0)

# laptop (primary) 1920x1200 device px at 150 % and a 1920x1200 monitor at 100 % on its left, like the user's
cfg = Path(tempfile.mkdtemp()) / "pantallas.json"
cfg.write_text(json.dumps({"screens": [
    {"name": "portatil", "x": 0, "y": 0, "width": 1280, "height": 800, "logicalDpi": 96, "logicalBaseDpi": 96,
     "dpr": 1.5},
    {"name": "monitor", "x": -1920, "y": 0, "width": 1920, "height": 1200, "logicalDpi": 96, "logicalBaseDpi": 96,
     "dpr": 1.0}]}), encoding="utf-8")
try:  # Qt splits the platform spec at ':' (a Windows drive letter breaks it): a relative path
    spec = Path(os.path.relpath(cfg)).as_posix()
except ValueError:  # another drive
    spec = cfg.as_posix()
if ":" in spec:
    print("skip: la ruta temporal no se puede pasar a Qt")
    sys.exit(0)
os.environ["QT_QPA_PLATFORM"] = f"offscreen:configfile={spec}"

from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import bucle  # noqa: E402

app = QApplication(sys.argv[:1])
bucle.usar_qt()
from ui_qt import dibujo  # noqa: E402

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


screens = QGuiApplication.screens()
if len(screens) < 2:
    print("skip: esta versión de Qt no simula dos pantallas")
    sys.exit(0)

ov = dibujo.Overlay()
# a window on the monitor (device px -1700..-900) and an icon in the laptop's taskbar (device px 1500,1150)
r = ov.draw([{"forma": "rect", "x": -1700, "y": 100, "w": 800, "h": 600, "texto": "Medicina Laboral", "id": "v",
              "segundos": 0.6},
             {"forma": "circulo", "x": 1500, "y": 1150, "w": 40, "h": 40, "id": "icono", "segundos": 0.6}])
pump(0.1)
check("dibujó las dos", r.startswith("Dibujado"), r)
check("una capa por pantalla", len(ov.wins) == 2, str(len(ov.wins)))
by_name = {w.qscreen.name(): w for w in ov.wins}
lap, mon = by_name.get("portatil"), by_name.get("monitor")
check("cada capa cubre su pantalla", lap is not None and mon is not None
      and lap.geometry() == lap.qscreen.geometry() and mon.geometry() == mon.qscreen.geometry(),
      f"{[(w.qscreen.name(), w.geometry()) for w in ov.wins]}")
items = {o.id: o for o in ov.scene.items}
# window-local logical px of each mark, times its screen's scale + the screen's corner = the device px asked for
x = items["v"].fill[0]
lx = x - mon.off[0]
check("la marca de la ventana cae en el monitor, en su sitio", abs((-1920 + lx * 1.0) - (-1700 - dibujo.PAD)) < 2,
      f"local x={lx:.1f}")
bb = items["icono"].poly.bbox()
cx = bb[0] + bb[2] / 2 - lap.off[0]
cy = bb[1] + bb[3] / 2 - lap.off[1]
check("el círculo del icono cae en el portátil, sobre el icono", abs(cx * 1.5 - 1520) < 4 and abs(cy * 1.5 - 1170) < 4,
      f"centro en px del dispositivo=({cx * 1.5:.0f},{cy * 1.5:.0f})")
check("se ven las dos capas", lap.isVisible() and mon.isVisible())
pump(0.6 + dibujo.DRAW_TIME + dibujo.FADE_OUT + 0.4)
check("se borran solas y sin restos: capas ocultas, sin reloj", not ov.scene.items and not any(w.isVisible() for w in ov.wins)
      and not ov._timer.isActive(), f"{len(ov.scene.items)} quedan")
r = ov.draw({"forma": "rect", "x": 100, "y": 100, "w": 50, "h": 50, "segundos": 0.5})
pump(0.05)
check("un dibujo en una pantalla solo muestra su capa", lap.isVisible() and not mon.isVisible())
ov.clear()
pump(dibujo.CLEAR_FADE + 0.3)
check("borrar_dibujos lo quita todo", not any(w.isVisible() for w in ov.wins))
print("FAILS:", fails)
sys.exit(1 if fails else 0)
