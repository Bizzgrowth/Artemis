"""Artemis's look in Qt: the colours and sizes of theme.py as a style sheet, the fonts, and theme.py's cairo drawings
(the Drop, step glyphs, checks) redone with QPainter. Light theme, cool sky blues, soft shapes."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient, QTextLayout, QTextOption)

from . import _AURA  # noqa: F401  (aura/ on sys.path)
import theme  # noqa: E402
from theme import C, WORDS, state_dot  # noqa: E402,F401

AURA_DIR = Path(__file__).resolve().parent.parent
ICON_DIR = AURA_DIR / "icons"


# ------------------------------------------------------------------ colours
def qc(c, alpha: float | None = None) -> QColor:
    """A theme colour (name in C or an (r, g, b, a) tuple 0..1) as a QColor."""
    if isinstance(c, str):
        c = C[c]
    r, g, b = c[0], c[1], c[2]
    a = c[3] if len(c) > 3 else 1.0
    return QColor.fromRgbF(r, g, b, a if alpha is None else alpha)


def css(c) -> str:
    if isinstance(c, str):
        c = C[c]
    return theme.css_rgba(c)


# ------------------------------------------------------------------ fonts
_SANS_WANT = [f.strip() for f in theme.SANS.split(",") if f.strip() and f.strip() != "sans-serif"]
_MONO_WANT = [f.strip() for f in theme.MONO.split(",") if f.strip() and f.strip() != "monospace"]
_fam: dict[str, str] = {}


def _pick(want: list[str], extra: list[str], fixed: bool) -> str:
    have = set(QFontDatabase.families())
    for f in want + extra:
        if f in have:
            return f
    if fixed:
        return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()


def sans() -> str:
    """theme.SANS's first installed family (Inter, Noto Sans...), then the system's own UI font."""
    if "sans" not in _fam:
        _fam["sans"] = _pick(_SANS_WANT, ["Segoe UI", "Segoe UI Variable", "SF Pro Text", "Helvetica Neue",
                                          "DejaVu Sans", "Arial"], False)
    return _fam["sans"]


def mono() -> str:
    if "mono" not in _fam:
        _fam["mono"] = _pick(_MONO_WANT, ["Cascadia Mono", "Consolas", "Menlo", "SF Mono", "Courier New"], True)
    return _fam["mono"]


WEIGHT = {"normal": QFont.Weight.Normal, "medium": QFont.Weight.Medium, "semibold": QFont.Weight.DemiBold,
          "bold": QFont.Weight.Bold}


def font(px: float, weight: str = "normal", italic: bool = False, fixed: bool = False) -> QFont:
    """A font of px logical pixels (GTK's absolute sizes)."""
    f = QFont(mono() if fixed else sans())
    f.setPixelSize(max(1, int(round(px))))
    f.setWeight(WEIGHT.get(weight, QFont.Weight.Normal))
    f.setItalic(italic)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


# ------------------------------------------------------------------ style sheet
def qss() -> str:
    """The GTK CSS of popover.py, in Qt style sheet terms. Widgets carry their classes in the property cls."""
    s, m = sans(), mono()
    hl, hs = css("hairline"), css("hairlineStrong")
    return f"""
* {{ font-family: "{s}"; }}
QWidget[cls~="ff-root"] {{ background-color: {css('surface')}; color: {css('ink')}; }}
QFrame[cls~="ff-border"] {{ border: 1px solid {hs}; }}
QLabel {{ color: {css('ink')}; background: transparent; font-size: 13px; }}
QLabel[cls~="ff-title"] {{ font-size: 13px; font-weight: 600; }}
QLabel[cls~="ff-caption"] {{ font-size: 11px; font-weight: 500; color: {css('ink2')}; }}
QLabel[cls~="ff-ink2"] {{ color: {css('ink2')}; }}
QLabel[cls~="ff-ink3"] {{ color: {css('ink3')}; }}
QLabel[cls~="ff-callout"] {{ font-size: 12px; }}
QLabel[cls~="ff-body"] {{ font-size: 13px; }}
QLabel[cls~="ff-headline"] {{ font-size: 13px; font-weight: 600; }}
QLabel[cls~="ff-label"] {{ font-size: 12px; font-weight: 600; }}
QLabel[cls~="ff-mono"] {{ font-family: "{m}"; font-size: 11px; }}
QLabel[cls~="ff-section"] {{ font-size: 11px; font-weight: 500; color: {css('ink3')}; }}
QLabel[cls~="ff-omit"] {{ color: {css('ink3')}; font-style: italic; }}
QLabel[cls~="ff-who"] {{ border-radius: 8px; padding: 1px 7px; font-size: 10px; font-weight: 600; }}
QLabel[cls~="ff-who-tu"] {{ background-color: {css('holdDeep')}; color: #FFFFFF; }}
QLabel[cls~="ff-who-aura"] {{ background-color: {css('canopy')}; color: #FFFFFF; }}
QLabel[cls~="ff-who-omit"] {{ background-color: {css('sunken')}; color: {css('ink3')}; }}
QLabel[cls~="ff-chip"] {{ background-color: {css('sunken')}; border-radius: 9px; padding: 2px 8px;
  font-size: 11px; font-weight: 500; color: {css('holdDeep')}; }}
QFrame[cls~="ff-field"] {{ background-color: {css('sunken')}; border-radius: 8px; border: 1px solid {hl}; }}
QFrame[cls~="ff-field"][focused="true"] {{ border: 1px solid rgba(58,168,245,0.75); }}
QFrame[cls~="ff-field"] QLineEdit {{ background: transparent; border: none; color: {css('ink')}; font-size: 13px;
  padding: 0px; selection-background-color: {css('canopy')}; selection-color: #FFFFFF; }}
QFrame[cls~="ff-track"] {{ background-color: {css('sunken')}; border-radius: 9px; }}
QPushButton[cls~="ff-seg"] {{ background: transparent; border: 1px solid transparent; border-radius: 7px;
  min-height: 22px; padding: 0px 2px; font-size: 12px; color: {css('ink')}; }}
QPushButton[cls~="ff-filter"] {{ font-size: 11px; }}
QPushButton[cls~="ff-seg"]:hover {{ background-color: rgba(27,79,128,0.05); }}
QPushButton[cls~="ff-seg"]:checked {{ background-color: {css('surface')}; border: 1px solid {hl};
  border-bottom: 1px solid rgba(0,0,0,0.16); font-weight: 600; color: rgb(27,79,128); }}
QPushButton[cls~="ff-seg"]:disabled {{ color: {css('ink3')}; }}
QFrame[cls~="ff-card"] {{ background-color: {css('sunken')}; border-radius: 10px; }}
QFrame[cls~="ff-divider"] {{ background-color: {hl}; border: none; }}
QPushButton[cls~="ff-link"] {{ background: transparent; border: none; padding: 0px 2px; font-size: 12px;
  color: {css('ink2')}; }}
QPushButton[cls~="ff-link"]:hover {{ color: {css('ink')}; }}
QPushButton[cls~="ff-link"]:focus {{ color: {css('ink')}; }}
QPushButton[cls~="ff-secondary"] {{ background-color: {css('surface')}; border: 1px solid {hs}; border-radius: 7px;
  min-height: 24px; padding: 0px 12px; font-size: 12px; font-weight: 500; color: {css('ink')}; }}
QPushButton[cls~="ff-secondary"]:hover {{ background-color: #FFFFFF; border-color: rgba(27,79,128,0.30); }}
QPushButton[cls~="ff-secondary"]:pressed {{ background-color: {css('sunken')}; }}
QPushButton[cls~="ff-primary"] {{ background-color: {css('canopy')}; border: 1px solid {css('canopyDeep')};
  border-radius: 7px; min-height: 26px; padding: 0px 16px; font-size: 12px; font-weight: 600; color: #FFFFFF; }}
QPushButton[cls~="ff-primary"]:hover {{ background-color: {css('canopyDeep')}; }}
QPushButton[cls~="ff-stop"] {{ background-color: {css('surface')}; border: 1px solid {hs}; border-radius: 11px;
  min-height: 20px; padding: 0px 7px; font-size: 12px; font-weight: 600; color: {css('ink')}; }}
QPushButton[cls~="ff-stop"]:hover {{ background-color: #FFFFFF; }}
QAbstractButton[cls~="ff-icon-btn"] {{ background: transparent; border: none; padding: 2px; }}
QScrollArea, QScrollArea > QWidget > QWidget[cls~="ff-scrollbody"] {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 1px 2px 1px; }}
QScrollBar::handle:vertical {{ background: rgba(27,79,128,0.22); border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(27,79,128,0.36); }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0px; width: 0px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:horizontal {{ height: 0px; }}
QSlider::groove:horizontal {{ height: 4px; background: rgba(27,79,128,0.16); border-radius: 2px; margin: 0px 9px; }}
QSlider::sub-page:horizontal {{ background: {css('canopyDeep')}; border-radius: 2px; margin: 0px 0px 0px 9px; }}
QSlider::handle:horizontal {{ background: #FFFFFF; border: 1px solid rgba(27,79,128,0.30); width: 16px;
  height: 16px; margin: -7px -9px; border-radius: 9px; }}
QSlider::handle:horizontal:hover {{ border-color: {css('canopy')}; }}
QComboBox {{ background-color: {css('surface')}; border: 1px solid {hs}; border-radius: 7px; padding: 3px 8px;
  min-height: 24px; font-size: 13px; color: {css('ink')}; }}
QComboBox:editable {{ background-color: #FFFFFF; }}
QComboBox:hover {{ border-color: rgba(27,79,128,0.30); }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ width: 0px; height: 0px; }}
QComboBox QAbstractItemView {{ background: #FFFFFF; border: 1px solid {hs}; selection-background-color:
  {css('canopySoft')}; selection-color: {css('ink')}; outline: none; padding: 2px; }}
QFrame[cls~="ff-num"] {{ background-color: #FFFFFF; border: 1px solid {hs}; border-radius: 7px; }}
QFrame[cls~="ff-num"] QSpinBox {{ background: transparent; border: none; font-size: 13px; color: {css('ink')};
  padding: 0px 6px; selection-background-color: {css('canopy')}; }}
QFrame[cls~="ff-num"] QToolButton {{ background: transparent; border: none; border-left: 1px solid {hl};
  font-size: 15px; color: {css('ink')}; min-width: 30px; }}
QFrame[cls~="ff-num"] QToolButton:hover {{ background: {css('sunken')}; }}
QFrame[cls~="ff-num"] QToolButton:disabled {{ color: {css('ink3')}; }}
QProgressBar {{ background-color: {css('sunken')}; border: none; border-radius: 1px; max-height: 3px;
  min-height: 3px; }}
QProgressBar::chunk {{ background-color: {css('canopy')}; border-radius: 1px; }}
QToolTip {{ background-color: #FFFFFF; color: {css('ink')}; border: 1px solid {hs}; padding: 4px 6px;
  font-size: 12px; }}
QMenu {{ background-color: {css('surface')}; border: 1px solid {hs}; padding: 4px; font-size: 13px; }}
QMenu::item {{ padding: 5px 22px 5px 24px; border-radius: 5px; color: {css('ink')}; }}
QMenu::item:selected {{ background-color: {css('canopySoft')}; }}
QMenu::separator {{ height: 1px; background: {hl}; margin: 4px 6px; }}
QMenu::indicator {{ width: 12px; height: 12px; left: 6px; }}
"""


# ------------------------------------------------------------------ text
def lines_of(text: str, f: QFont, width: float, max_lines: int = 0, elide=Qt.TextElideMode.ElideRight):
    """Wrap text (word, else anywhere) at width with font f. Returns (lines, width, height, elided).
    max_lines > 0: the last line ends in «…» when more would follow (Pango's set_height(-n) + ellipsize)."""
    fm = QFontMetricsF(f)
    text = text or ""
    if width <= 0:
        one = text.replace("\n", " ")
        return [one], fm.horizontalAdvance(one), fm.height(), False
    lay = QTextLayout(text, f)
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    lay.setTextOption(opt)
    lay.beginLayout()
    spans = []
    while True:
        ln = lay.createLine()
        if not ln.isValid():
            break
        ln.setLineWidth(width)
        spans.append((ln.textStart(), ln.textLength()))
    lay.endLayout()
    out = [text[a:a + n].rstrip("\n") for a, n in spans] or [""]
    elided = False
    if max_lines and len(out) > max_lines:
        rest = text[spans[max_lines - 1][0]:].replace("\n", " ")
        last = fm.elidedText(rest.strip() + " …", elide, width)
        if not last.endswith("…"):
            last = fm.elidedText(rest.strip() + "…", elide, width)
        out = out[:max_lines - 1] + [last]
        elided = True
    w = max((fm.horizontalAdvance(s.rstrip()) for s in out), default=0.0)
    return out, w, fm.height() * len(out), elided


def draw_lines(p: QPainter, x: float, y: float, lines: list[str], f: QFont, color) -> None:
    """Text lines from the top-left (x, y), like PangoCairo.show_layout after move_to."""
    fm = QFontMetricsF(f)
    p.setFont(f)
    p.setPen(QPen(color if isinstance(color, QColor) else qc(color)))
    for i, s in enumerate(lines):
        p.drawText(QPointF(x, y + fm.ascent() + i * fm.height()), s)


# ------------------------------------------------------------------ drawing (theme.py, cairo -> QPainter)
def arc_to(path: QPainterPath, cx: float, cy: float, r: float, a0: float, a1: float) -> None:
    """cairo's arc(cx, cy, r, a0, a1) (radians, clockwise on screen) appended to a QPainterPath."""
    while a1 < a0:
        a1 += 2 * math.pi
    path.arcTo(QRectF(cx - r, cy - r, 2 * r, 2 * r), -math.degrees(a0), -math.degrees(a1 - a0))


def drop_path() -> QPainterPath:
    """The Drop in its 28x28 box: tip at (3,3), circle r=9 at (16,16)."""
    p = QPainterPath(QPointF(3, 3))
    p.lineTo(18.43, 7.34)
    arc_to(p, 16, 16, 9, -1.2973, 2.8681)
    p.closeSubpath()
    return p


def rounded(x: float, y: float, w: float, h: float, r: float) -> QPainterPath:
    r = max(0.0, min(r, w / 2, h / 2))
    p = QPainterPath()
    p.addRoundedRect(QRectF(x, y, w, h), r, r)
    return p


def _linear(stops, x0, y0, x1, y1) -> QLinearGradient:
    g = QLinearGradient(x0, y0, x1, y1)
    n = len(stops) - 1
    for i, c in enumerate(stops):
        g.setColorAt(i / n, qc(c))
    return g


def _circle(p: QPainter, cx, cy, r, color) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color if isinstance(color, (QColor, QBrush, QLinearGradient, QRadialGradient)) else qc(color))
    p.drawEllipse(QPointF(cx, cy), r, r)


def _ring(p: QPainter, cx, cy, r, color, width) -> None:
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color if isinstance(color, QColor) else qc(color), width))
    p.drawEllipse(QPointF(cx, cy), r, r)


def draw_glow(p: QPainter, color, blur: float, dy: float) -> None:
    r, g, b, a = color
    rad = 9 + blur * 1.6
    grad = QRadialGradient(QPointF(16, 16 + dy), rad, QPointF(16, 16 + dy), 2)
    grad.setColorAt(0, QColor.fromRgbF(r, g, b, a))
    grad.setColorAt(0.55, QColor.fromRgbF(r, g, b, a * 0.5))
    grad.setColorAt(1, QColor.fromRgbF(r, g, b, 0))
    _circle(p, 16, 16 + dy, rad, QBrush(grad))


def draw_check(p: QPainter, cx: float, cy: float, size: float, color, width: float = 1.8) -> None:
    pen = QPen(color if isinstance(color, QColor) else qc(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    s = size / 2
    path = QPainterPath(QPointF(cx - s * 0.9, cy + s * 0.05))
    path.lineTo(cx - s * 0.25, cy + s * 0.7)
    path.lineTo(cx + s * 0.95, cy - s * 0.65)
    p.drawPath(path)


def draw_drop(p: QPainter, state: str, t: float, level: float = 0.0, done_age: float = 99.0,
              outline: bool = True, glow: bool = True) -> None:
    """The full Drop in its 28 box (caller translates/scales). theme.draw_drop, step by step."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if state == "listening":
        for scale, width, alpha in ((1 + 0.9 * level, 1.6, 0.55), (1.3 + 1.3 * level, 1.2, 0.22)):
            _ring(p, 16, 16, 11 * scale, qc("canopy", alpha), width * scale)
    if state == "done" and done_age < 0.6:
        k = done_age / 0.6
        _ring(p, 16, 16, 11 * (0.6 + 1.6 * k), qc("landed", 0.5 * (1 - k)), 2)
    if glow:
        color, blur, dy = theme.glow_for(state)
        draw_glow(p, color, blur, dy)
    body = drop_path()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(_linear(theme.body_stops(state), 0, 0, 28, 28)))
    p.drawPath(body)
    if state == "thinking":
        p.save()
        p.setClipPath(body)
        phase = (t % 1.1) / 1.1
        x = -24 + 48 * phase
        p.translate(14 + x, 14)
        p.rotate(25)
        g = QLinearGradient(-7, 0, 7, 0)
        g.setColorAt(0, QColor.fromRgbF(1, 1, 1, 0))
        g.setColorAt(0.4, QColor.fromRgbF(1, 1, 1, 0.8))
        g.setColorAt(0.7, qc("sky", 0.5))
        g.setColorAt(1, QColor.fromRgbF(1, 1, 1, 0))
        p.fillRect(QRectF(-7, -24, 14, 48), QBrush(g))
        p.restore()
    p.save()
    p.translate(12.5, 12.5)
    p.rotate(-45)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor.fromRgbF(1, 1, 1, 0.35))
    p.drawEllipse(QPointF(0, 0), 4.5, 3)
    p.restore()
    if outline:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor.fromRgbF(1, 1, 1, 0.95), 1.6))
        p.drawPath(body)
    p.setPen(Qt.PenStyle.NoPen)
    if state in ("paused", "waiting"):
        p.setBrush(QColor(255, 255, 255))
        for x in (16 - 2.2 / 2 - 2.2, 16 + 2.2 / 2):
            p.drawRect(QRectF(x, 16 - 3.5, 2.2, 7))
    elif state == "error":
        p.setBrush(QColor(255, 255, 255))
        p.drawRect(QRectF(15, 11, 2, 6))
        p.drawEllipse(QPointF(16, 19.6), 1.1, 1.1)
    elif state == "done":
        draw_check(p, 16, 16, 7.5, QColor(255, 255, 255), 2.0)
    p.restore()


def draw_step_glyph(p: QPainter, status: str, t: float) -> None:
    """StepGlyph, 16x16."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _circle(p, 8, 8, 8, "sunken")
    if status == "done":
        _circle(p, 8, 8, 8, "canopySoft")
        draw_check(p, 8, 8, 7.5, "canopy", 1.8)
    elif status == "active":
        _circle(p, 8, 8, 8, "canopySoft")
        _circle(p, 8, 8, 3, qc("canopy", 0.5 + 0.5 * math.cos(4 * t)))
    elif status == "waiting":
        _ring(p, 8, 8, 6, "hold", 2)
    elif status == "failed":
        _circle(p, 8, 8, 8, qc("cutaway", 0.14))
        pen = QPen(qc("cutaway"), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(5.5, 5.5), QPointF(10.5, 10.5))
        p.drawLine(QPointF(10.5, 5.5), QPointF(5.5, 10.5))
    else:  # todo
        _ring(p, 8, 8, 6.5, "ink3", 1)
    p.restore()


def dot(p: QPainter, color, cx: float = 3, cy: float = 3, r: float = 3) -> None:
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _circle(p, cx, cy, r, color)


def surface(p: QPainter, x: float, y: float, w: float, h: float, r: float) -> None:
    """companion._surface: two soft shadows, the material, a hairline border."""
    p.setPen(Qt.PenStyle.NoPen)
    for alpha, blur, dy in ((0.16, 9, 6), (0.10, 1, 1)):
        for i in range(3):
            spread = blur * (i + 1) / 3
            p.setBrush(QColor.fromRgbF(0, 0, 0, alpha / 3))
            p.drawPath(rounded(x - spread / 2, y + dy - spread / 2 + 1, w + spread, h + spread, r + spread / 2))
    p.setBrush(qc("material"))
    p.setPen(QPen(qc("hairline"), 1))
    p.drawPath(rounded(x, y, w, h, r))


# ------------------------------------------------------------------ icons
def svg_icon(svg: str, size: int = 64) -> QIcon:
    from PySide6.QtCore import QByteArray
    from PySide6.QtSvg import QSvgRenderer
    ren = QSvgRenderer(QByteArray(svg.encode()))
    icon = QIcon()
    for s in (16, 22, 24, 32, 48, size):
        pm = QPixmap(s, s)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        ren.render(p)
        p.end()
        icon.addPixmap(pm)
    return icon


def tray_icon(active: bool) -> QIcon:
    """aura/icons/aura-tray(-active).svg (written by the app at start), else theme.tray_svg."""
    f = ICON_DIR / ("aura-tray-active.svg" if active else "aura-tray.svg")
    try:
        return svg_icon(f.read_text(encoding="utf-8"))
    except OSError:  # theme.tray_svg's busy dot is amber: Artemis's busy mark stays blue
        return svg_icon(theme.tray_svg(active).replace("#F5B400", "#1B7FD6"))


def app_icon() -> QIcon:
    for f in (AURA_DIR / "aura_icon.svg", ICON_DIR / "aura.svg"):
        try:
            return svg_icon(f.read_text(encoding="utf-8"), 256)
        except OSError:
            continue
    return svg_icon(theme.app_svg(), 256)

