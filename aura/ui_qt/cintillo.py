"""The ticker (Qt): what Artemis answers in writing, passing from right to left under her wave (ondas.Hud), like a news
strip. Same behaviour and API as cintillo.py (GTK).

One strip, one text. A text that grows (an answer that streams in) keeps passing, the new words join its tail; what she
says after HE spoke replaces what was there; anything else she adds queues behind. The words are drawn once (pictures
of at most CHUNK characters) and only moved afterwards: hidden = no timer, no drawing.

    t = Cintillo()                 # interface thread, no window until the first text
    t.say(text) / t.turno() / t.clear()      # any thread / he spoke: the next text starts clean / away at once
    t.active, t.leyendo            # still on screen / still words to come in from the right
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import piezas, tema

import bucle  # noqa: E402

BG = (10 / 255, 22 / 255, 38 / 255, 0.90)
EDGE = (125 / 255, 211 / 255, 252 / 255, 0.55)  # light blue (the wave's SKY)
INK = (0.93, 0.98, 1.0)
WIDTH, SHARE = 960, 0.62  # the strip: this wide, and never more than this share of the screen
FADE = 0.25
MARGIN = 46  # px at each end where words fade in and out
CHUNK = 220  # characters per drawn piece (a picture has a maximum width)
MAX_CHARS = 3000
GAP = "      •      "
FRAME_MS = 16  # ~60 fps while it moves


def _plain(s: str) -> str:
    return " ".join((s or "").split())


def crecido(old: str, new: str) -> str | None:
    """What `new` adds to `old` when it is the same text, longer (or the same again: ""); None = another text."""
    if new == old or (len(new) >= 12 and new in old):
        return ""
    if old and new.startswith(old):
        return new[len(old):]
    n = 0
    for a, b in zip(old, new):
        if a != b:
            break
        n += 1
    if len(old) >= 20 and n >= len(old) - 3:  # the same but for its last sign («…», «.»)
        return new[n:]
    return None


def _qc(rgb, a: float) -> QColor:
    return QColor.fromRgbF(rgb[0], rgb[1], rgb[2], max(0.0, min(1.0, a)))


class _Strip(QWidget):
    """The strip's window: frameless, translucent, click-through, always on top, never takes the focus."""

    def __init__(self, owner: "Cintillo"):
        super().__init__(None)
        piezas.floating(self, through=True)
        self.setWindowTitle("Artemis")
        self.owner = owner
        self._buf: QImage | None = None

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        try:
            self.owner.render(p, self)
        finally:
            p.end()

    def buffer(self, w: int, h: int, dpr: float) -> QImage:
        """One reused picture for the words of a frame (faded at both ends before it is laid on the strip)."""
        pw, ph = max(1, int(round(w * dpr))), max(1, int(round(h * dpr)))
        b = self._buf
        if b is None or b.width() != pw or b.height() != ph:
            b = self._buf = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
        b.setDevicePixelRatio(dpr)
        b.fill(Qt.GlobalColor.transparent)
        return b


class Cintillo:
    def __init__(self, below=None):
        self.below = below  # fn() -> (screen work area QRect, y where the strip starts) or None
        self.on_change = None  # fn(): it appeared or it is gone (interface thread)
        self.speed = 180.0  # px/s
        self.size = 22  # px
        self.win: _Strip | None = None
        self.timer: QTimer | None = None
        self.text = ""  # the text being shown (the last one, if several are queued)
        self.pieces: list = []  # [QPixmap, width]
        self.tail = 0.0  # width of all the pieces
        self.x = 0.0  # where the first one starts
        self.w, self.h = WIDTH, 44
        self.alpha = 0.0
        self.closing = False
        self._new_turn = True
        self._last = 0.0
        self._dpr = 1.0

    # ---------------------------------------------------------------- public
    @property
    def active(self) -> bool:
        return bool(self.pieces) and not self.closing

    @property
    def leyendo(self) -> bool:
        """There are words he has not seen yet."""
        return self.active and self.x + self.tail > self.w - MARGIN

    def turno(self) -> None:
        self._new_turn = True

    def say(self, text: str) -> None:
        bucle.post(lambda: self._say(text))

    def clear(self) -> None:
        if threading.current_thread() is threading.main_thread():
            self._clear()
        else:
            bucle.post(self._clear)

    def style(self, speed=None, size=None) -> None:
        if speed:
            self.speed = max(40.0, min(600.0, float(speed)))
        if size:
            self.size = max(12, min(48, int(size)))

    # ---------------------------------------------------------------- text
    def _clear(self) -> None:
        self._new_turn = True
        if self.pieces:
            self.closing = True  # fades out, still moving

    def _say(self, text: str) -> None:
        text = _plain(text)[:MAX_CHARS]
        if not text:
            return
        more = crecido(self.text, text) if self.active and self.text and not self._new_turn else None
        if more is not None:
            self._new_turn = False
            self.text = text if more else self.text
            if more:
                self._add(more)
            return
        if self.active and not self._new_turn:
            self._add(GAP + text)
        else:
            self._ensure()
            self._place()
            self.pieces, self.tail = [], 0.0
            self.x = float(self.w - MARGIN)
            self._add(text)
        self._new_turn, self.text = False, text
        self._show()

    def _font(self):
        return tema.font(self.size, "medium")

    def _add(self, s: str) -> None:
        f = self._font()
        fm = QFontMetricsF(f)
        dpr = self._dpr
        while s:
            cut = len(s) if len(s) <= CHUNK else (s.rfind(" ", 1, CHUNK) + 1 or CHUNK)
            part, s = s[:cut], s[cut:]
            w = max(1.0, fm.horizontalAdvance(part))
            pm = QPixmap(max(1, int(w * dpr + 1)), max(1, int(self.h * dpr)))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            p.setFont(f)
            p.setPen(_qc(INK, 1.0))
            p.drawText(QPointF(0, (self.h - fm.height()) / 2 + fm.ascent()), part)
            p.end()
            self.pieces.append((pm, w))
            self.tail += w

    # ---------------------------------------------------------------- window
    def _ensure(self) -> None:
        if self.win is not None:
            return
        self.win = _Strip(self)
        self.timer = QTimer(self.win)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._frame)

    def _place(self) -> None:
        got = None
        if self.below is not None:
            try:
                got = self.below()
            except Exception:  # noqa: BLE001
                got = None
        if got is None:
            scr = piezas.screen_at(QCursor.pos().x(), QCursor.pos().y())
            area = scr.availableGeometry()
            got = (area, area.y() + 96)
            self._dpr = float(scr.devicePixelRatio() or 1.0)
        else:
            scr = piezas.screen_at(got[0].center().x(), got[0].center().y())
            self._dpr = float(scr.devicePixelRatio() or 1.0) if scr is not None else 1.0
        area, y = got
        self.w, self.h = int(min(WIDTH, area.width() * SHARE)), int(self.size * 2)
        self.win.setFixedSize(self.w, self.h)
        self.win.move(area.x() + (area.width() - self.w) // 2, int(y))

    def _show(self) -> None:
        self.closing = False
        if not self.win.isVisible():
            self.alpha = 0.0
            self.win.show()
            piezas.click_through(self.win, True)
            if self.on_change is not None:
                self.on_change()
        if not self.timer.isActive():
            self._last = time.monotonic()
            self.timer.start(FRAME_MS)

    def _frame(self) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.0, now - self._last))
        self._last = now
        self.step(dt)
        if self.closing and self.alpha <= 0.0:
            self.pieces, self.tail, self.text = [], 0.0, ""
            self.timer.stop()  # no timer while hidden
            self.win.hide()
            if self.on_change is not None:
                self.on_change()
            return
        self.win.update()

    def step(self, dt: float) -> None:
        self.x -= self.speed * dt
        while self.pieces and self.x + self.pieces[0][1] < 0:  # passed: its picture is freed
            w = self.pieces.pop(0)[1]
            self.x += w
            self.tail -= w
        if not self.pieces:
            self.closing = True
        self.alpha = max(0.0, self.alpha - dt / FADE) if self.closing else min(1.0, self.alpha + dt / FADE)

    # ---------------------------------------------------------------- drawing
    def render(self, p: QPainter, win: QWidget) -> None:
        """One frame: the pill, then the words that are inside it, faded at both ends."""
        a = self.alpha
        if a <= 0.001:
            return
        w, h = self.w, self.h
        r = h / 2 - 1
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pill = QPainterPath()
        pill.addRoundedRect(QRectF(1, 1, w - 2, h - 2), r, r)
        p.setPen(QPen(_qc(EDGE, EDGE[3] * a), 1.2))
        p.setBrush(_qc(BG, BG[3] * a))
        p.drawPath(pill)
        dpr = float(win.devicePixelRatioF() or 1.0)
        buf = win.buffer(w, h, dpr)
        q = QPainter(buf)
        x = round(self.x * dpr) / dpr  # whole pixels: the letters stay sharp while they move
        for pm, pw in self.pieces:
            if x + pw > 0 and x < w:
                q.drawPixmap(QPointF(x, 0), pm)
            x += pw
            if x > w:
                break
        g = QLinearGradient(0, 0, w, 0)
        m = MARGIN / w
        for at, al in ((0.0, 0.0), (0.012, 0.0), (m, 1.0), (1 - m, 1.0), (0.988, 0.0), (1.0, 0.0)):
            g.setColorAt(at, QColor.fromRgbF(0, 0, 0, al * a))
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        q.fillRect(QRectF(0, 0, w, h), g)
        q.end()
        p.drawImage(QPointF(0, 0), buf)
