"""The command box (Qt): header with state, what leaves this computer, ask field with the mic, the always-open mic
row, and folded under «Ajustar el micrófono» the mic test, its filters and knobs (the menu is for what he asks and what
she is doing: the conversation comes first), then the answer, the Now card with its steps, and the conversation.
Same public API as popover.py (GTK)."""

from __future__ import annotations

import math
import sys
import time
from typing import Callable

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetricsF, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from . import piezas, tema
from .piezas import Etiqueta, Interruptor, Pintura, box, divider, label, link, opt_label, set_cls, tr
from .tema import C

WIDTH = 360

MIC_KNOBS = (
    ("mic.supresor", "Intensidad del supresor", 0, 100, 1, "%"),
    ("mic.puerta_umbral", "Puerta: umbral (más alto = solo voz cercana)", -70, -6, 1, " dB"),
    ("mic.puerta_reduccion", "Puerta: cuánto baja lo demás", 0, 90, 1, " dB"),
    ("mic.puerta_ataque", "Puerta: apertura", 1, 100, 1, " ms"),
    ("mic.puerta_mantener", "Puerta: mantener abierta tras hablar", 0, 1500, 10, " ms"),
    ("mic.puerta_soltar", "Puerta: cierre", 10, 2000, 10, " ms"),
    ("mic.ganancia", "Volumen del micrófono", 10, 150, 1, "%"),
)


class Deslizador(QSlider):
    """GTK's Scale: GTK API get_value/set_value/get_range for aura_interfaz."""

    def __init__(self, lo: int, hi: int, step: int):
        super().__init__(Qt.Orientation.Horizontal)
        self.setRange(int(lo), int(hi))
        self.setSingleStep(int(step))
        self.setPageStep(max(int(step), (int(hi) - int(lo)) // 10))
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def get_value(self) -> int:
        return self.value()

    def set_value(self, v) -> None:
        self.setValue(int(round(float(v))))

    def get_range(self) -> tuple[int, int]:
        return self.minimum(), self.maximum()


def mic_knob(lay, app, key, name, lo, hi, step, unit) -> Deslizador:
    """One slider row: name + value on top, the scale below. app.mic_param(key, v) applies it live."""
    row, rl = box(True, 0)
    head, hl = box(False, 6)
    hl.addWidget(label(name, "ff-caption"), 1)
    try:
        v0 = int(app.mic_param_value(key))
    except Exception:  # noqa: BLE001
        v0 = lo
    val = label(f"{v0}{unit}", "ff-caption", xalign=1)
    hl.addWidget(val, 0)
    sc = Deslizador(lo, hi, step)
    sc.setValue(v0)
    sc.setAccessibleName(name)

    def moved(v):
        val.set_text(f"{int(v)}{unit}")
        app.mic_param(key, int(v))
    sc.valueChanged.connect(moved)
    rl.addWidget(head)
    rl.addWidget(sc)
    lay.addWidget(row)
    return sc


def gear_icon(color=None, size: int = 16) -> QIcon:
    """emblem-system-symbolic, drawn: a gear of 8 rounded teeth with a hole."""
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    c = size / 2
    path = QPainterPath()
    n, ro, ri = 8, size * 0.47, size * 0.34
    pts = []
    for i in range(n * 4):
        a = 2 * math.pi * i / (n * 4) - math.pi / (n * 4) * 1.5
        r = ro if (i % 4) in (0, 1) else ri
        pts.append(QPointF(c + r * math.cos(a), c + r * math.sin(a)))
    path.moveTo(pts[0])
    for q in pts[1:]:
        path.lineTo(q)
    path.closeSubpath()
    hole = QPainterPath()
    hole.addEllipse(QPointF(c, c), size * 0.15, size * 0.15)
    path = path.subtracted(hole)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tema.qc(color or "ink2"))
    p.drawPath(path)
    p.end()
    return QIcon(pm)


def square_icon() -> QIcon:
    """Detener's red square, with GTK's 4 px gap before the word."""
    pm = QPixmap(22, 14)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tema.qc("cutaway"))
    p.drawRoundedRect(QRectF(0, 0, 7, 7), 1.5, 1.5)
    p.end()
    return QIcon(pm)


class _Scroll(QScrollArea):
    """Scrolls when tall; otherwise as tall as its content (GTK's propagate_natural_height)."""

    def sizeHint(self) -> QSize:  # noqa: N802
        w = self.widget()
        if w is None:
            return super().sizeHint()
        width = max(1, self.viewport().width() if self.isVisible() else WIDTH - 2)
        h = w.heightForWidth(width) if w.hasHeightForWidth() else w.sizeHint().height()
        return QSize(WIDTH - 2, max(0, h))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(WIDTH - 2, 0)


class _Mic(Pintura):
    def __init__(self, pop: "Popover"):
        super().__init__(28, 28, pop._draw_mic)
        self.pop = pop
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("Te escucho siempre (o pulsa aquí para hablar ya)"))
        self.setAccessibleName(tr("Hablar ya"))

    def mousePressEvent(self, ev) -> None:  # noqa: N802
        if ev.button() == Qt.MouseButton.LeftButton:
            self.pop.app.talk()


class Popover(QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.app = app
        self.setWindowTitle("Artemis")
        self.setObjectName("aura-popover")
        set_cls(self, ("ff-root",))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(tema.qss())
        self.setFixedWidth(WIDTH)
        self.state = "idle"
        self.connected = False
        self.steps: list[dict] = []
        self.task: dict | None = None
        self.t0 = time.monotonic()
        self.keep_open = False
        self.hidden_at = 0.0
        self.tray_rect = None  # QRect of the tray icon (bandeja), to open beside it
        self._on_hide: list[Callable] = []
        self._anchor_bottom = True
        self._refit_pending = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        frame = QFrame()
        set_cls(frame, ("ff-root", "ff-border"))
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(1, 1, 1, 1)
        root.setSpacing(0)
        self.root = root

        # 1. header
        hdr, hl = box(False, 8, (14, 12, 14, 10))
        hl.addWidget(Pintura(16, 16, self._draw_mark), 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(label("Artemis", "ff-title"))
        hl.addStretch(1)
        st, sl = box(False, 5, (6, 0, 6, 0))
        self.status_dot = Pintura(6, 6, self._draw_status_dot)
        self.status_text = label("Conectando", "ff-caption")
        sl.addWidget(self.status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        sl.addWidget(self.status_text)
        hl.addWidget(st)
        gear = QToolButton()
        set_cls(gear, "ff-icon-btn")
        gear.setIcon(gear_icon())
        gear.setIconSize(QSize(16, 16))
        gear.setToolTip(tr("Ajustes"))
        gear.setAccessibleName(tr("Ajustes"))
        gear.setCursor(Qt.CursorShape.PointingHandCursor)
        gear.clicked.connect(lambda *_: self.app.open_settings())
        self.gear = gear
        hl.addWidget(gear)
        root.addWidget(hdr)

        # 2. what leaves this computer (app._update_sending), only while it has text
        srow, srl = box(False, 6, (14, 0, 14, 10))
        bullet = Pintura(6, 6, lambda p: tema.dot(p, C["ink3"]))
        srl.addWidget(bullet, 0, Qt.AlignmentFlag.AlignTop)
        self.sending = opt_label("", ("ff-callout", "ff-ink2"), wrap=True, lines=3)
        self.sending.also = [bullet, srow]
        srl.addWidget(self.sending, 1)
        root.addWidget(srow)
        self.sending.set_text("")

        # 5. ask field
        fwrap, fwl = box(False, 0, (14, 0, 14, 0))
        field = QFrame()
        set_cls(field, "ff-field")
        field.setFixedHeight(40)
        fl = QHBoxLayout(field)
        fl.setContentsMargins(6, 0, 8, 0)
        fl.setSpacing(8)
        self.field = field
        self.mic = _Mic(self)
        self.entry = QLineEdit()
        self.entry.setObjectName("aura-pide")  # what he asks her: never one of her settings (interfaz)
        self.entry.setPlaceholderText(tr("Pídele algo a Artemis"))
        self.entry.setFrame(False)
        self.entry.returnPressed.connect(self._submit)
        self.entry.installEventFilter(self)
        fl.addWidget(self.mic, 0, Qt.AlignmentFlag.AlignVCenter)
        fl.addWidget(self.entry, 1)
        fwl.addWidget(field)
        root.addWidget(fwrap)

        # 6. talk hint
        hint, hil = box(False, 6, (14, 6, 14, 0))
        hil.addWidget(label("Habla cuando quieras, sin tocar nada", "ff-caption"))
        hil.addStretch(1)
        root.addWidget(hint)

        # 8. mode block: open mic row, the mic test, the filters and their knobs, the engine note
        block, bl = box(True, 7, (14, 10, 14, 12))
        live, ll = box(False, 8, (0, 0, 0, 3))
        self.live_dot = Pintura(6, 6, lambda p: tema.dot(p, C["canopy"] if self.app.settings.get("open_mic")
                                                         else C["ink3"]))
        lt, ltl = box(True, 0)
        ltl.addWidget(label("Micrófono abierto", "ff-label"))
        self.live_sub = opt_label("", "ff-caption", wrap=True, lines=2)
        ltl.addWidget(self.live_sub)
        self.live_switch = Interruptor(bool(self.app.settings.get("open_mic")))
        self.live_switch.setAccessibleName("Micrófono abierto")
        self.live_switch.toggled.connect(lambda on: self.app.set_open_mic(bool(on)))
        ll.addWidget(self.live_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        ll.addWidget(lt, 1)
        ll.addWidget(self.live_switch, 0, Qt.AlignmentFlag.AlignVCenter)
        bl.addWidget(live)
        # folded: the microphone is set once; the menu is for what he asks and what she is doing
        self.mic_mas = link("", lambda: self._mic_plegado(not self.mic_panel.isVisibleTo(self)))
        self.mic_mas.setAccessibleName(tr("Ajustar el micrófono"))
        mrow, mrl = box(False, 0)
        mrl.addWidget(self.mic_mas)
        mrl.addStretch(1)
        bl.addWidget(mrow)
        self.mic_panel, pl = box(True, 7)
        bl.addWidget(self.mic_panel)
        mon, ml = box(False, 8)
        mt, mtl = box(True, 0)
        mtl.addWidget(label("Escucharme en tiempo real", "ff-label"))
        mtl.addWidget(label("Prueba de micrófono: Artemis no responde mientras tanto. Usa audífonos.", "ff-caption",
                            wrap=True))
        self.monitor_switch = Interruptor(False)
        self.monitor_switch.setAccessibleName("Escucharme en tiempo real")
        self.monitor_switch.toggled.connect(lambda on: on != bool(getattr(self.app, "_monitor_want", False))
                                            and self.app._mic_monitor(bool(on)))
        ml.addWidget(mt, 1)
        ml.addWidget(self.monitor_switch, 0, Qt.AlignmentFlag.AlignVCenter)
        pl.addWidget(mon)
        filt = QFrame()
        set_cls(filt, "ff-track")
        fil = QHBoxLayout(filt)
        fil.setContentsMargins(2, 2, 2, 2)
        fil.setSpacing(2)
        self.filters: dict[str, QPushButton] = {}
        for key, name in (("mic.ruido", "Supresor"), ("mic.puerta", "Puerta"), ("mic.eco", "Cancelar eco"),
                          ("mic.mejora", "Mejora de voz")):
            tb = QPushButton(tr(name))
            set_cls(tb, ("ff-seg", "ff-filter"))
            tb.setCheckable(True)
            tb.setChecked(bool(self.app.settings.get(key, True)))
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            tb.toggled.connect(lambda on, k=key: self.app.mic_toggle(k, bool(on)))
            fil.addWidget(tb, 1)
            self.filters[key] = tb
        pl.addWidget(filt)
        self.mic_scales = {}
        for key, name, lo, hi, step, unit in MIC_KNOBS:
            self.mic_scales[key] = mic_knob(pl, self.app, key, name, lo, hi, step, unit)
        self._mic_plegado(bool(self.app.settings.get("ui.mic_abierto", False)), guarda=False)
        self.engine_note = opt_label("", ("ff-callout", "ff-ink2"), wrap=True, lines=3)
        bl.addWidget(self.engine_note)
        root.addWidget(block)

        # 9. activity (scrolls when tall)
        self.activity = QWidget()
        set_cls(self.activity, "ff-scrollbody")
        al = QVBoxLayout(self.activity)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(0)
        self.scroll = _Scroll()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.activity)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        root.addWidget(self.scroll, 1)

        # answer card
        self.answer_box, abl = box(True, 0)
        abl.addWidget(divider())
        wrap, wl = box(True, 0, (14, 14, 14, 14))
        card, cl = box(True, 8, (12, 10, 12, 10), cls="ff-card")
        head, hdl = box(False, 0)
        self.answer_title = label("Respuesta", "ff-section")
        hdl.addWidget(self.answer_title)
        hdl.addStretch(1)
        hdl.addWidget(link("Descartar", self.clear_answer))
        cl.addWidget(head)
        self.answer_text = label("", "ff-body", wrap=True)
        self.answer_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cl.addWidget(self.answer_text)
        btns, btl = box(False, 8)
        copy = piezas.boton("Copiar", "ff-secondary", lambda: QGuiApplication.clipboard().setText(
            self.answer_text.get_text()))
        btl.addWidget(copy)
        self.action_btn = piezas.boton("", "ff-secondary", lambda: self._action and self._action())
        self._action = None
        btl.addWidget(self.action_btn)
        btl.addStretch(1)
        cl.addWidget(btns)
        wl.addWidget(card)
        abl.addWidget(wrap)
        al.addWidget(self.answer_box)

        # now card
        self.now_box, nbl = box(True, 0)
        nbl.addWidget(divider())
        nw, nwl = box(True, 8, (14, 14, 14, 14))
        nwl.addWidget(label("Ahora", "ff-section"))
        ncard, ncl = box(True, 0, (12, 10, 12, 10), cls="ff-card")
        self.now_title = label("", "ff-headline", wrap=True, lines=2)
        ncl.addWidget(self.now_title)
        ncl.addSpacing(6)
        trow, trl = box(False, 8)
        self.now_timer = label("0:00", ("ff-mono", "ff-ink2"))
        self.stop_btn = piezas.boton("Detener", "ff-stop", lambda: self.app.stop_all())
        self.stop_btn.setIcon(square_icon())
        self.stop_btn.setIconSize(QSize(11, 7))
        trl.addWidget(self.now_timer, 1)
        trl.addWidget(self.stop_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        ncl.addWidget(trow)
        ncl.addSpacing(8)
        self.steps_area = _Steps(self)
        ncl.addWidget(self.steps_area)
        nwl.addWidget(ncard)
        nbl.addWidget(nw)
        al.addWidget(self.now_box)

        # conversation / recent
        self.recent_box, rbl = box(True, 0)
        rbl.addWidget(divider())
        rw, rwl = box(True, 6, (14, 14, 14, 14))
        rwl.addWidget(label("Conversación", "ff-section"))
        self.recent_list, self.recent_lay = box(True, 6)
        rwl.addWidget(self.recent_list)
        rbl.addWidget(rw)
        al.addWidget(self.recent_box)
        al.addStretch(1)

        # footer
        root.addWidget(divider())
        foot, ftl = box(False, 14, (14, 9, 14, 9))
        ftl.addWidget(link("Ajustes", self.app.open_settings))
        ftl.addStretch(1)
        quit_b = link("Salir", self.app.quit)
        quit_b.setObjectName("aura-quit")  # aura_interfaz never offers it
        ftl.addWidget(quit_b)
        root.addWidget(foot)

        for part in (self.action_btn, self.answer_box, self.now_box, self.steps_area, self.recent_box):
            part.setVisible(False)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)

    def _mic_plegado(self, abierto: bool, guarda: bool = True) -> None:
        """«Ajustar el micrófono»: the mic test, filters and knobs shown or folded (remembered: ui.mic_abierto)."""
        self.mic_panel.setVisible(abierto)
        self.mic_mas.setText(("▾ " if abierto else "▸ ") + tr("Ajustar el micrófono"))
        if guarda:
            self.app.settings["ui.mic_abierto"] = abierto
            save = getattr(self.app, "save", None)
            if callable(save):
                save()
            self._queue_refit()

    # ---------------------------------------------------------------- drawing
    def _draw_mark(self, p: QPainter) -> None:
        p.scale(16 / 28, 16 / 28)
        tema.draw_drop(p, "idle", 0, outline=True, glow=False)

    def _draw_status_dot(self, p: QPainter) -> None:
        if not self.connected:
            color = C["ink3"]
        elif self.state == "idle":
            color = C["landed"]
        else:
            color = tema.state_dot(self.state)
        tema.dot(p, color)

    def _draw_mic(self, p: QPainter) -> None:
        try:
            listening = bool(self.app.mic_open())
        except Exception:  # noqa: BLE001
            listening = False
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if listening:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tema.qc("canopy"))
            p.drawEllipse(QPointF(14, 14), 14, 14)
            glyph = tema.qc((1, 1, 1, 1))
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(tema.qc("canopy"), 1.2))
            p.drawEllipse(QPointF(14, 14), 13.4, 13.4)
            glyph = tema.qc("canopy")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glyph)
        p.drawRoundedRect(QRectF(11.5, 7.5, 5, 9), 2.5, 2.5)
        pen = QPen(glyph, 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(14 + 5 * math.cos(0.15), 14 + 5 * math.sin(0.15))
        tema.arc_to(path, 14, 14, 5, 0.15, math.pi - 0.15)
        p.drawPath(path)
        p.drawLine(QPointF(14, 19), QPointF(14, 21))

    def _tick(self) -> None:
        if not self.isVisible():
            self.timer.stop()
            return
        if self.task is not None:
            el = int(time.monotonic() - self.task["t0"])
            self.now_timer.set_text(f"{el // 60}:{el % 60:02d}")
            self.steps_area.update()
        self.mic.update()

    # ---------------------------------------------------------------- events
    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 - the field's focus ring
        if obj is self.entry and ev.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.field.setProperty("focused", "true" if ev.type() == QEvent.Type.FocusIn else "false")
            piezas.repolish(self.field)
        return super().eventFilter(obj, ev)

    def changeEvent(self, ev) -> None:  # noqa: N802 - focus out: hide (like a popover)
        if ev.type() == QEvent.Type.ActivationChange and not self.isActiveWindow() and not self.keep_open:
            QTimer.singleShot(150, self._maybe_hide)
        super().changeEvent(ev)

    def _maybe_hide(self) -> None:
        if self.isVisible() and not self.isActiveWindow() and not self.keep_open:
            self.hide()

    def keyPressEvent(self, ev) -> None:  # noqa: N802
        if ev.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(ev)

    def showEvent(self, ev) -> None:  # noqa: N802
        super().showEvent(ev)
        self.timer.start()

    def hideEvent(self, ev) -> None:  # noqa: N802
        super().hideEvent(ev)
        self.timer.stop()
        self.hidden_at = time.monotonic()
        for cb in list(self._on_hide):
            try:
                cb(self)
            except Exception:  # noqa: BLE001
                pass

    def closeEvent(self, ev) -> None:  # noqa: N802 - closing only hides it
        ev.ignore()
        self.hide()

    def connect(self, *a, **k):  # GTK's pop.connect("hide", cb) keeps working
        if a and isinstance(a[0], str):
            if a[0] == "hide":
                self._on_hide.append(a[1])
            return len(self._on_hide)
        return super().connect(*a, **k)

    def _submit(self) -> None:
        text = self.entry.text().strip()
        if text:
            self.entry.setText("")
            self.app.request(text, source="typed")

    # ---------------------------------------------------------------- size and place
    def natural_height(self) -> int:
        self.activity.layout().activate()
        self.scroll.updateGeometry()  # its size hint follows the content (cached by the layout otherwise)
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        h = lay.totalHeightForWidth(WIDTH) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        return max(120, int(h))

    def _work_area(self) -> QRect:
        scr = None
        if self.tray_rect is not None:
            scr = QGuiApplication.screenAt(self.tray_rect.center())
        scr = scr or QGuiApplication.primaryScreen()
        return scr.availableGeometry()

    def _refit(self) -> None:
        self._refit_pending = False
        if not self.isVisible():
            return
        area = self._work_area()
        h = min(self.natural_height(), area.height() - 48)
        g = self.geometry()
        if h == g.height():
            return
        y = g.bottom() + 1 - h if self._anchor_bottom else g.y()
        y = max(area.y() + 12, min(y, area.bottom() + 1 - h - 12))
        self.setGeometry(g.x(), y, WIDTH, h)

    def _queue_refit(self) -> None:
        if self.isVisible() and not self._refit_pending:
            self._refit_pending = True
            QTimer.singleShot(0, self._refit)

    # ---------------------------------------------------------------- API
    def get_visible(self) -> bool:
        return self.isVisible()

    def toggle(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.present_near_tray()

    def present_near_tray(self) -> None:
        """Bottom-right of the work area (Windows, Linux panels at the bottom), or beside the tray icon when its
        place is known (bandeja sets tray_rect): above it if it is low on the screen, below it if high (macOS)."""
        area = self._work_area()
        self.ensurePolished()
        h = min(self.natural_height(), area.height() - 48)
        x = area.right() + 1 - WIDTH - 12
        y = area.bottom() + 1 - h - 12
        self._anchor_bottom = True
        tr = self.tray_rect
        if tr is not None and tr.isValid() and area.intersects(tr.adjusted(-80, -80, 80, 80)):
            x = max(area.x() + 12, min(tr.center().x() - WIDTH // 2, area.right() + 1 - WIDTH - 12))
            if tr.center().y() < area.center().y():
                y, self._anchor_bottom = area.y() + 12, False
        self.setGeometry(x, y, WIDTH, h)
        self.show()
        self.raise_()
        self.activateWindow()
        self.entry.setFocus(Qt.FocusReason.PopupFocusReason)
        QTimer.singleShot(0, self._refit)

    def set_connection(self, connected: bool, text: str | None = None) -> None:
        self.connected = connected
        self.status_text.set_text(text or tr("Listo" if connected else "Conectando"))
        self.status_dot.update()

    def set_state(self, state: str) -> None:
        self.state = state
        if self.connected:
            self.status_text.set_text(tr(tema.WORDS.get(state) or "Listo"))
        self.status_dot.update()
        self.mic.update()

    def set_sending(self, text: str) -> None:
        """What leaves this computer, said as it is (app._update_sending)."""
        self.sending.set_text(text)
        self._queue_refit()

    def set_live(self, on: bool, sub: str) -> None:
        if self.live_switch.get_active() != on:
            self.live_switch.set_active(on)
        self.live_sub.set_text(sub)
        self.live_dot.update()
        self._queue_refit()

    def show_answer(self, text: str, problem: bool = False, action=None) -> None:
        self.answer_title.set_text(tr("Qué pasó" if problem else "Respuesta"))
        self.answer_text.set_text(text)
        self.answer_box.setVisible(True)
        if action:
            self.action_btn.setText(action[0])
            self._action = action[1]
            self.action_btn.setVisible(True)
        else:
            self._action = None
            self.action_btn.setVisible(False)
        self._queue_refit()

    def clear_answer(self) -> None:
        self.answer_box.setVisible(False)
        self._queue_refit()

    def start_task(self, title: str) -> None:
        self.task = {"title": title, "t0": time.monotonic()}
        self.steps = []
        self.now_title.set_text(title)
        self.now_timer.set_text("0:00")
        self._resize_steps()
        self.now_box.setVisible(True)
        self._queue_refit()

    def add_step(self, cmd_id: str, text: str) -> None:
        self.steps.append({"id": cmd_id, "text": text, "status": "active", "t": time.monotonic()})
        self._resize_steps()

    def rename_step(self, cmd_id: str, text: str) -> None:
        for st in self.steps:
            if st["id"] == cmd_id:
                st["text"] = text
        self.steps_area.update()

    def finish_step(self, cmd_id: str, ok: bool) -> None:
        for st in self.steps:
            if st["id"] == cmd_id and st["status"] in ("active", "waiting"):
                st["status"] = "done" if ok else "failed"
                st["ms"] = (time.monotonic() - st["t"]) * 1000
        self.steps_area.update()

    def waiting_step(self, countdown: int) -> None:
        for st in reversed(self.steps):
            if st["status"] == "active":
                st["status"] = "waiting"
                st["countdown"] = countdown
                break
        self.steps_area.update()

    def end_task(self) -> None:
        for st in self.steps:
            if st["status"] in ("active", "waiting"):
                st["status"] = "failed"
        self.task = None
        self.now_box.setVisible(False)
        self._queue_refit()

    def _resize_steps(self) -> None:
        self.steps_area.setFixedHeight(max(24, 24 * len(self.steps)))
        self.steps_area.setVisible(bool(self.steps))
        self.steps_area.update()
        self._queue_refit()

    def _clear_rows(self) -> None:
        while self.recent_lay.count():
            it = self.recent_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def set_feed(self, items: list[dict]) -> None:
        """The conversation, newest first: what you said to her (Tú), what she said (Artemis) and what she did
        not take (Omitido, dim, the reason in the tooltip). Each speaker has its own coloured tag."""
        self._clear_rows()
        self.recent_box.setVisible(bool(items))
        now = time.time()
        tags = {"tu": tr("Tú"), "aura": "Artemis", "omit": tr("Omitido")}
        for it in items[:8]:
            who = it.get("who", "tu")
            row, rl = box(False, 8)
            tag = label(tags.get(who, who), ("ff-who", f"ff-who-{who}"))
            # wide enough for the longest tag in this system's font (Segoe UI on Windows, Noto/Inter on Linux)
            tag.setFixedWidth(max(58, max(tag.fontMetrics().horizontalAdvance(w) for w in tags.values()) + 16))
            rl.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)
            t = Etiqueta(it.get("text", ""), ("ff-body", "ff-omit") if who == "omit" else "ff-body", wrap=True,
                         lines=2)
            t.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            t.set_tooltip_text(it.get("text", "") + (f"\n(omitido: {it['why']})" if it.get("why") else ""))
            rl.addWidget(t, 1)
            age = label(ago(now - it.get("at", now)), ("ff-caption", "ff-ink3"), xalign=1)
            age.setFixedWidth(34)
            age.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            rl.addWidget(age, 0, Qt.AlignmentFlag.AlignTop)
            self.recent_lay.addWidget(row)
        self._queue_refit()

    def set_recent(self, items: list[dict]) -> None:
        self._clear_rows()
        self.recent_box.setVisible(bool(items))  # nothing to list: the whole section hides
        now = time.time()
        for it in items[:6]:
            row, rl = box(False, 8)
            row.setFixedHeight(26)
            ok = it.get("ok", True)
            rl.addWidget(Pintura(16, 16, lambda p, ok=ok: tema.draw_step_glyph(p, "done" if ok else "failed", 0)),
                         0, Qt.AlignmentFlag.AlignVCenter)
            t = Etiqueta(it.get("title", ""), "ff-body", ellipsize=True, elide=Qt.TextElideMode.ElideMiddle)
            t.set_tooltip_text(it.get("title", ""))
            rl.addWidget(t, 1)
            rl.addWidget(label(fmt_duration(it.get("secs", 0)), ("ff-mono", "ff-ink3")))
            age = label(ago(now - it.get("at", now)), ("ff-caption", "ff-ink3"), xalign=1)
            age.setFixedWidth(34)
            rl.addWidget(age)
            self.recent_lay.addWidget(row)
        self._queue_refit()


class _Steps(QWidget):
    """The Now card's steps: a glyph per step on a thin rail, the text (ellipsized), the time on the right."""

    def __init__(self, pop: Popover):
        super().__init__()
        self.pop = pop
        self.setFixedHeight(24)
        self.setMinimumWidth(10)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def queue_draw(self) -> None:
        self.update()

    def paintEvent(self, _ev) -> None:  # noqa: N802
        steps = self.pop.steps
        n = len(steps)
        if not n:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        now = time.monotonic()
        W = self.width()
        p.fillRect(QRectF(7.5, 8, 1, max(0, n * 24 - 16)), tema.qc("hairlineStrong"))
        small = tema.font(11, fixed=True)
        for i, st in enumerate(steps):
            y = i * 24
            p.save()
            p.translate(0, y + 4)
            tema.draw_step_glyph(p, st["status"], now)
            p.restore()
            bold = st["status"] in ("active", "waiting")
            f = tema.font(13, "semibold" if bold else "normal")
            fm = QFontMetricsF(f)
            text = fm.elidedText(st["text"], Qt.TextElideMode.ElideRight, max(10.0, W - 24 - 56))
            p.setFont(f)
            p.setPen(tema.qc("ink3" if st["status"] == "todo" else "ink"))
            p.drawText(QPointF(24, y + (24 - fm.height()) / 2 + fm.ascent()), text)
            right, color = "", "ink3"
            if st["status"] == "waiting":
                right, color = f"en {st.get('countdown', 3)} s", "canopyDeep"
            elif st.get("ms"):
                right = f"{st['ms'] / 1000:.1f} s"
            if right:
                sm = QFontMetricsF(small)
                p.setFont(small)
                p.setPen(tema.qc(color))
                p.drawText(QPointF(W - sm.horizontalAdvance(right), y + (24 - sm.height()) / 2 + sm.ascent()),
                           right)
        p.end()


def fmt_duration(s: float) -> str:
    if s < 10:
        return f"{s:.1f} s"
    if s < 60:
        return f"{s:.0f} s"
    if s < 3600:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.0f} h"


DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def ago(s: float) -> str:
    if s < 3600:
        return f"{max(1, int(s // 60))} m"
    if s < 86400:
        return f"{int(s // 3600)} h"
    return DIAS[time.localtime(time.time() - s).tm_wday]
