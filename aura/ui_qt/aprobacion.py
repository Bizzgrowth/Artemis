"""The approval card (Qt) next to the Drop: what she will do, the risk, Aprobar / Rechazar / Siempre en esta sesión
/ Siempre, and the seconds left. Same API as aura_app.ApprovalCard (GTK). Always on top, does not take the focus
when it appears (a click gives it the keyboard: Alt+A, Alt+R, Esc = Rechazar). Answered here or by voice,
whichever comes first."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QProgressBar, QVBoxLayout, QWidget

from . import piezas, tema
from .piezas import Etiqueta, box, set_cls

WIDTH = 380


class ApprovalCard(QWidget):
    def __init__(self, on_answer):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.on_answer = on_answer  # fn(approved: bool, always: str | None)  always: None | "session" | "forever"
        self.setWindowTitle("Artemis: ¿lo hago?")
        self.setObjectName("aura-aprobacion")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)  # never steals the focus
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_cls(self, "ff-root")
        self.setStyleSheet(tema.qss())
        self.setFixedWidth(WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        set_cls(frame, ("ff-root", "ff-border"))
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)
        head, hl = box(False, 8)
        hl.addWidget(Etiqueta("¿Lo hago?", "ff-headline"), 1)
        self.risk = Etiqueta("", "ff-chip", xalign=1, ellipsize=True)
        self.risk.setMaximumWidth(int(self.risk.fontMetrics().averageCharWidth() * 30) + 16)
        hl.addWidget(self.risk, 0, Qt.AlignmentFlag.AlignVCenter)
        self.what = Etiqueta("", "ff-body", wrap=True, lines=3)
        row, rl = box(False, 8, (0, 2, 0, 2))
        self.btn = {}
        for key, text, cls in (("yes", "&Aprobar", "ff-primary"), ("no", "&Rechazar", "ff-secondary")):
            b = piezas.boton(text, cls, lambda k=key: self._clicked(k))
            rl.addWidget(b)
            self.btn[key] = b
        rl.addStretch(1)
        self.left = Etiqueta("", "ff-caption", xalign=1)
        rl.addWidget(self.left)
        always, al = box(False, 4)
        for key, text in (("session", "Siempre en esta &sesión"), ("forever", "Siem&pre")):
            b = piezas.link(text, lambda k=key: self._clicked(k))
            al.addWidget(b)
            self.btn[key] = b
        al.addStretch(1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(3)
        self.total = 1.0
        for w in (head, self.what, row, always, self.bar):
            lay.addWidget(w)
        self.showing = False

    def show_for(self, summary: str, risk: str, always: bool, seconds: float, near=None) -> None:
        self.what.set_text(summary)
        self.risk.set_text(risk[:1].upper() + risk[1:])
        self.risk.set_tooltip_text(risk)
        self.total = max(1.0, float(seconds))
        self.set_left(seconds)
        for k in ("session", "forever"):
            self.btn[k].setVisible(bool(always))  # money, credentials, permanent deletion: always asked
        self.adjustSize()
        self._place(near)
        self.show()
        self.raise_()
        self.showing = True

    def set_left(self, seconds: float) -> None:
        self.left.set_text(f"{int(max(0, seconds))} s · o di «sí» / «no»")
        frac = max(0.0, min(1.0, seconds / self.total if self.total else 0))
        self.bar.setValue(int(round(frac * 1000)))

    def hide_card(self) -> None:
        self.showing = False
        self.hide()

    def _place(self, near) -> None:
        try:
            self.adjustSize()
            w, h = WIDTH, self.sizeHint().height()
            scr = None
            if isinstance(near, QWidget) and near.isVisible():
                scr = QGuiApplication.screenAt(near.geometry().center())
            geo = (scr or QGuiApplication.primaryScreen()).availableGeometry()
            if isinstance(near, QWidget) and near.isVisible():
                g = near.frameGeometry()
                px = g.x() - w - 12 if g.x() - w - 12 >= geo.x() else g.x() + g.width() + 12
                py = g.y() + g.height() // 2 - h // 2
            else:
                px, py = geo.x() + geo.width() - w - 24, geo.y() + geo.height() - h - 24
            self.move(max(geo.x(), min(px, geo.x() + geo.width() - w)), max(geo.y(), min(py, geo.y() + geo.height() - h)))
        except Exception:  # noqa: BLE001
            pass

    def keyPressEvent(self, ev) -> None:  # noqa: N802
        if ev.key() == Qt.Key.Key_Escape:
            self._clicked("no")
            return
        super().keyPressEvent(ev)

    def closeEvent(self, ev) -> None:  # noqa: N802 - closing it = Rechazar
        ev.ignore()
        self._clicked("no")

    def _clicked(self, key: str) -> None:
        if not self.showing:
            return
        self.hide_card()
        self.on_answer(key != "no", key if key in ("session", "forever") else None)
