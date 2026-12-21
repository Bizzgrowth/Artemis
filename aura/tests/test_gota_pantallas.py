"""The Drop's bubble and pill stay whole on the monitor under it, on every monitor of this PC and every corner
(21/12: near the top-left of his left monitor the bubble went past the edge and was cut), and a long answer is
never cut: it scrolls to the newest words.

Draws offscreen (render_into into an image), on the real screen layout: nothing is shown or moved on screen.
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
from ui_qt import gota  # noqa: E402

FAILS = 0


def ok(cond: bool, what: str) -> None:
    global FAILS
    print(("[PASS] " if cond else "[FAIL] ") + what)
    FAILS += 0 if cond else 1


LONG = ("No tengo esa clave guardada, así que no puedo validarte sola. Si la tienes a mano, la guardo en la bóveda "
        "y la uso yo sin que la escribas. También puedo abrir la página de Azure, buscar el inicio de sesión de "
        "Linktic y dejarte el campo listo para que solo confirmes con tu teléfono cuando llegue el aviso.")

c = gota.Companion(lambda _a: None, lambda: None)
c.follow = False
c.timer.stop()
screens = app.screens()
print("pantallas:", [(s.name(), s.availableGeometry().getRect(), s.devicePixelRatio()) for s in screens])
for s in screens:
    g = s.availableGeometry()
    corners = {"arriba-izq": (g.left() + 2, g.top() + 2), "arriba-der": (g.right() - 30, g.top() + 2),
               "abajo-izq": (g.left() + 2, g.bottom() - 30), "abajo-der": (g.right() - 30, g.bottom() - 30),
               "centro": (g.center().x(), g.center().y())}
    for name, (tx, ty) in corners.items():
        c.tip = (float(tx), float(ty))
        c.origin = (int(tx - gota.AX), int(ty - gota.AY))
        c.bubble = None
        c.set_state("working", "Buscando en la bóveda de cuentas")
        c.timer.stop()
        c.say(LONG)
        c.timer.stop()
        c.bubble["typed"] = float(len(LONG))
        img = QImage(gota.W, gota.H, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor(0, 0, 0, 0))
        boxes = []
        real = gota.tema.surface

        def spy(p, x, y, w, h, *a, **k):
            boxes.append((x, y, w, h))
            return real(p, x, y, w, h, *a, **k)

        gota.tema.surface = spy
        p = QPainter(img)
        try:
            c.render_into(p, time.monotonic())
        finally:
            p.end()
            gota.tema.surface = real
        ox, oy = c.origin
        inside = all(g.left() <= ox + x and ox + x + w <= g.right() + 1 and g.top() <= oy + y
                     and oy + y + h <= g.bottom() + 1 for x, y, w, h in boxes)
        inwin = all(0 <= x and x + w <= gota.W and 0 <= y and y + h <= gota.H for x, y, w, h in boxes)
        ok(bool(boxes) and inside and inwin, f"{s.name()} {name}: globo y píldora enteros en su monitor "
                                             f"({len(boxes)} cajas)")

lay = gota._Lay("…" + LONG[-(gota.SAY_CHARS - 1):], 13.5, "medium", width=260, lines=7)
ok(not lay.lines[-1].endswith("…") or LONG.endswith("…"), "respuesta larga: se ven sus últimas palabras, sin cortar")
print(f"FAILS: {FAILS}")
sys.exit(1 if FAILS else 0)
