"""The small pieces every Artemis window is built from (Qt): labels with GTK's set_text/get_text, labels that wrap to
N lines and end in «…», the switch, the number box with − / +, lists with ids, links, buttons, dividers, painted
areas; and the window helpers for floating, click-through layers (Windows: extended styles via ctypes).
The fixed texts of the windows (label, opt_label, boton, link) go through textos.ui, like popover.py (GTK): Spanish
source, the user's main language on screen. Texts set later (set_text: answers, names) are shown as they are."""

from __future__ import annotations

import re
import sys
from typing import Callable, Iterable

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSpinBox,
                               QToolButton, QWidget)

from . import tema

IS_WINDOWS = sys.platform == "win32"
_LONG_RUN = re.compile(r"\S{16,}")


def breakable(text: str) -> str:
    """GTK's WORD_CHAR wrap for QLabel (which only breaks between words): a long run without spaces (a path, an
    error code) gets zero-width break points, so it wraps inside the card instead of widening it."""
    return _LONG_RUN.sub(lambda m: "\u200b".join(m.group(0)), text)


def native_windows() -> bool:
    """Real Win32 windows (not Qt's offscreen platform, whose window ids are not HWNDs)."""
    from PySide6.QtGui import QGuiApplication
    return IS_WINDOWS and QGuiApplication.platformName() == "windows"


def tr(text: str) -> str:
    """A fixed text of the windows in the user's main language (textos.ui; as it is when it cannot say)."""
    if not text:
        return text
    try:
        import textos
        return textos.ui(text)
    except Exception:  # noqa: BLE001
        return text


# ------------------------------------------------------------------ classes (the GTK CSS classes)
def set_cls(w: QWidget, cls: str | Iterable[str]) -> None:
    names = [cls] if isinstance(cls, str) else list(cls)
    w.setProperty("cls", " ".join(n for n in names if n))


def has_cls(w: QWidget, name: str) -> bool:
    return name in str(w.property("cls") or "").split()


def add_cls(w: QWidget, name: str) -> None:
    if not has_cls(w, name):
        set_cls(w, str(w.property("cls") or "").split() + [name])
        repolish(w)


def remove_cls(w: QWidget, name: str) -> None:
    if has_cls(w, name):
        set_cls(w, [c for c in str(w.property("cls") or "").split() if c != name])
        repolish(w)


def repolish(w: QWidget) -> None:
    st = w.style()
    st.unpolish(w)
    st.polish(w)
    w.update()


def box(vertical: bool, spacing: int = 0, margins=(0, 0, 0, 0), parent: QWidget | None = None, cls=()):
    """A plain container with a box layout (GTK's Gtk.Box): returns (widget, layout)."""
    from PySide6.QtWidgets import QVBoxLayout
    w = QFrame(parent) if cls else QWidget(parent)
    if cls:
        set_cls(w, cls)
    lay = QVBoxLayout(w) if vertical else QHBoxLayout(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return w, lay


# ------------------------------------------------------------------ labels
class Etiqueta(QLabel):
    """A label with GTK's text API. wrap: wraps at word (else anywhere). lines (with wrap): at most that many lines,
    the last ends in «…». ellipsize (no wrap): one line ending in «…» (elide=Qt.ElideMiddle for the middle).
    opt: hidden while it has no text (OptLabel); `also` are widgets that follow it."""

    def __init__(self, text: str = "", cls=(), xalign: float = 0.0, wrap: bool = False, lines: int = 0,
                 ellipsize: bool = False, opt: bool = False, elide=Qt.TextElideMode.ElideRight):
        super().__init__()
        set_cls(self, cls)
        self.setTextFormat(Qt.TextFormat.PlainText)
        h = (Qt.AlignmentFlag.AlignLeft if xalign < 0.4 else Qt.AlignmentFlag.AlignRight if xalign > 0.6
             else Qt.AlignmentFlag.AlignHCenter)
        self.setAlignment(h | Qt.AlignmentFlag.AlignVCenter)
        self._wrap = wrap
        self._lines = lines if wrap else (1 if ellipsize else 0)
        self._elide = elide
        self._full = ""
        self._elided = False
        self._opt = opt
        self.also: list[QWidget] = []
        self.setWordWrap(wrap)
        self.set_text(text)

    # GTK-style API
    def set_text(self, text) -> None:
        self._full = "" if text is None else str(text)
        self._fit()
        if self._opt:
            on = bool(self._full.strip())
            self.setVisible(on)
            for w in self.also:
                w.setVisible(on)

    set_label = set_text

    def get_text(self) -> str:
        return self._full

    get_label = get_text

    def set_tooltip_text(self, text) -> None:
        self.setToolTip(text or "")

    def setText(self, text) -> None:  # noqa: N802 - Qt name: callers that use the Qt API get the same behaviour
        self.set_text(text)

    def text(self) -> str:  # the full text, not the «…» shown
        return self._full

    def is_elided(self) -> bool:
        return self._elided

    def shown_text(self) -> str:
        return super().text()

    # fitting
    def minimumSizeHint(self) -> QSize:  # noqa: N802
        s = super().minimumSizeHint()
        if self._lines and not self._wrap:
            return QSize(min(s.width(), 24), s.height())
        return s

    def resizeEvent(self, ev) -> None:  # noqa: N802
        super().resizeEvent(ev)
        if self._lines:
            self._fit()

    def _fit(self) -> None:
        shown, elided = (breakable(self._full) if self._wrap else self._full), False
        if self._lines and self._full:
            m = self.contentsMargins()
            width = self.width() - m.left() - m.right() - 2 * self.margin()
            if self.isVisible() or self.testAttribute(Qt.WidgetAttribute.WA_Resized):
                if self._wrap:
                    lines, _w, _h, elided = tema.lines_of(self._full, self.font(), max(1, width), self._lines,
                                                         self._elide)
                    if elided:
                        shown = "\n".join(lines)
                else:
                    fm = self.fontMetrics()
                    one = self._full.replace("\n", " ")
                    if fm.horizontalAdvance(one) > width:
                        shown, elided = fm.elidedText(one, self._elide, max(1, width)), True
        self._elided = elided
        if super().text() != shown:
            QLabel.setText(self, shown)


def label(text: str = "", cls=(), xalign: float = 0.0, wrap: bool = False, lines: int = 0,
          ellipsize: bool = False) -> Etiqueta:
    return Etiqueta(tr(text), cls, xalign=xalign, wrap=wrap, lines=lines, ellipsize=ellipsize)


def opt_label(text: str = "", cls=(), wrap: bool = False, lines: int = 0, ellipsize: bool = False) -> Etiqueta:
    return Etiqueta(tr(text), cls, wrap=wrap, lines=lines, ellipsize=ellipsize, opt=True)


# ------------------------------------------------------------------ controls
class Interruptor(QAbstractButton):
    """GTK's switch: a 34x20 pill, white knob; GTK API get_active/set_active (toggled fires on any change, like
    notify::active)."""

    def __init__(self, active: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(bool(active))
        self.setFixedSize(34, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def get_active(self) -> bool:
        return self.isChecked()

    def set_active(self, on: bool) -> None:
        self.setChecked(bool(on))

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(34, 20)

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        on = self.isChecked()
        track = tema.qc("canopy") if on else QColor.fromRgbF(27 / 255, 79 / 255, 128 / 255, 0.16)
        if not self.isEnabled():
            track.setAlphaF(track.alphaF() * 0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 1, 34, 18), 9, 9)
        x = 34 - 17 if on else 1
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(x, 2.5, 16, 16))
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QRectF(x, 2, 16, 16))
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(tema.qc("canopyDeep", 0.6), 1.2))
            p.drawRoundedRect(QRectF(0.5, 0.5, 33, 19), 9.5, 9.5)
        p.end()


class Numero(QFrame):
    """GTK's spin button: the number, then − and +. GTK API get_value/set_value/get_range; valueChanged(int)."""

    def __init__(self, lo: int, hi: int, step: int, value: float = 0, parent: QWidget | None = None):
        super().__init__(parent)
        set_cls(self, "ff-num")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)
        self.spin = QSpinBox()
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setRange(int(lo), int(hi))
        self.spin.setSingleStep(int(step))
        self.spin.setValue(int(value))
        self.spin.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.spin.setFixedWidth(52)
        self.spin.setAccessibleName("valor")
        self.minus = QToolButton()
        self.minus.setText("−")
        self.plus = QToolButton()
        self.plus.setText("+")
        for b in (self.minus, self.plus):
            b.setAutoRepeat(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.minus.clicked.connect(self.spin.stepDown)
        self.plus.clicked.connect(self.spin.stepUp)
        lay.addWidget(self.spin)
        lay.addWidget(self.minus)
        lay.addWidget(self.plus)
        self.setFixedHeight(32)
        self.valueChanged = self.spin.valueChanged
        self.spin.valueChanged.connect(self._ends)
        self._ends()

    def _ends(self, *_a) -> None:
        self.minus.setEnabled(self.spin.value() > self.spin.minimum())
        self.plus.setEnabled(self.spin.value() < self.spin.maximum())

    def value(self) -> int:
        return self.spin.value()

    def setValue(self, v) -> None:  # noqa: N802
        self.spin.setValue(int(round(float(v))))

    get_value = value
    set_value = setValue

    def get_range(self) -> tuple[int, int]:
        return self.spin.minimum(), self.spin.maximum()


class Lista(QComboBox):
    """GTK's ComboBoxText (with ids) or ComboBoxText.new_with_entry (editable=True)."""

    def __init__(self, editable: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setEditable(editable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)

    def paintEvent(self, ev) -> None:  # noqa: N802 - the chevron (the style sheet hides Qt's arrow)
        super().paintEvent(ev)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(tema.qc("ink2"), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        cx, cy = self.width() - 15, self.height() / 2
        from PySide6.QtCore import QPointF
        p.drawPolyline([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2)])
        p.end()

    def append(self, ident: str, text: str) -> None:
        self.addItem(text, ident)

    def append_text(self, text: str) -> None:
        self.addItem(text, None)

    def set_active_id(self, ident) -> None:
        i = self.findData(ident)
        if i >= 0 and i != self.currentIndex():
            self.setCurrentIndex(i)

    def get_active_id(self):
        return self.currentData()

    def get_active_text(self) -> str:
        return self.currentText()

    def set_active(self, i: int) -> None:
        self.setCurrentIndex(int(i))

    def options(self) -> list[str]:
        return [self.itemText(i) for i in range(self.count())]


def boton(text: str, cls: str = "ff-secondary", cb: Callable | None = None) -> QPushButton:
    b = QPushButton(tr(text))
    set_cls(b, cls)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if cb is not None:
        b.clicked.connect(lambda *_: cb())
    return b


def link(text: str, cb: Callable) -> QPushButton:
    b = boton(text, "ff-link", cb)
    b.setFlat(True)
    return b


def divider() -> QFrame:
    d = QFrame()
    set_cls(d, "ff-divider")
    d.setFixedHeight(1)
    return d


class Pintura(QWidget):
    """A painted area of a fixed size (GTK DrawingArea + draw callback): fn(painter)."""

    def __init__(self, w: int, h: int, fn: Callable[[QPainter], None], parent: QWidget | None = None):
        super().__init__(parent)
        self.fn = fn
        self.setFixedSize(w, h)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        try:
            self.fn(p)
        finally:
            p.end()

    def queue_draw(self) -> None:
        self.update()


# ------------------------------------------------------------------ floating layers
def floating(w: QWidget, through: bool = True, focus: bool = False) -> None:
    """Frameless, always on top, no taskbar entry, translucent; through = clicks pass to what is below;
    focus = False: it never takes the keyboard.
    Windows: the pass-through is the window's own WS_EX_TRANSPARENT (click_through), not Qt's
    WindowTransparentForInput: with that flag Qt itself hands every click on to the window below, so a layer that
    must sometimes take a click (the Drop's pill) could never get it."""
    flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
             | Qt.WindowType.NoDropShadowWindowHint)
    if not focus:
        flags |= Qt.WindowType.WindowDoesNotAcceptFocus
    win32 = native_windows()
    if through and not win32:
        flags |= Qt.WindowType.WindowTransparentForInput
    w.setWindowFlags(flags)
    w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    w.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
    w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
    if win32:
        w.winId()  # the native window now (translucent, layered), so its styles can be set before it shows
        click_through(w, through)
        h = w.windowHandle()
        if h is not None:  # across monitors with different scales Windows rescales it: a fixed size is kept
            h.screenChanged.connect(lambda _s, w=w: QTimer.singleShot(0, lambda: _mismo_tamano(w)))
        w._tamano_fijo = _TamanoFijo(w)
        w.installEventFilter(w._tamano_fijo)


class _TamanoFijo(QObject):
    """Half on one monitor and half on another with another scale, Windows rescales the window by itself and Qt keeps
    the wrong size (23/12: the Drop at 507x280 instead of 760x420, its bubbles cut): a fixed size comes back."""

    def eventFilter(self, obj, ev):  # noqa: N802
        if ev.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, lambda: _mismo_tamano(obj))
        return False


def _mismo_tamano(w: QWidget) -> None:
    """A window with a fixed size gets it back after Windows rescaled it on another monitor."""
    try:
        lo, hi = w.minimumSize(), w.maximumSize()
        if lo == hi and w.size() != lo:
            w.resize(lo)
    except RuntimeError:  # deleted meanwhile
        pass


GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008


def _user32():
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    return u


def ex_style(w: QWidget) -> int:
    """The window's Windows extended style (0 elsewhere)."""
    if not native_windows() or w.windowHandle() is None:
        return 0
    return int(_user32().GetWindowLongPtrW(int(w.winId()), GWL_EXSTYLE))


def click_through(w: QWidget, on: bool) -> None:
    """Clicks pass through the whole window (on) or reach it (off). Windows: WS_EX_TRANSPARENT on a layered,
    no-activate window (set directly: no re-show, no flicker); elsewhere Qt's WindowTransparentForInput on the
    QWindow (xcb applies it live as an empty input shape, Cocoa as ignoresMouseEvents)."""
    win = w.windowHandle()
    if win is None:
        return
    if native_windows() and win.isTopLevel() and w.isWindow() and w.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
        try:
            u = _user32()
            hwnd = int(w.winId())
            old = int(u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
            new = old | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
            if on:
                new |= WS_EX_TRANSPARENT | (WS_EX_LAYERED if old & WS_EX_LAYERED else 0)
            else:
                new &= ~WS_EX_TRANSPARENT
            if new != old:
                u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new)
            return
        except OSError:
            pass
    if bool(win.flags() & Qt.WindowType.WindowTransparentForInput) != bool(on):
        win.setFlag(Qt.WindowType.WindowTransparentForInput, bool(on))


def screen_at(x: float, y: float):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.screenAt(QPoint(int(x), int(y))) or QGuiApplication.primaryScreen()
