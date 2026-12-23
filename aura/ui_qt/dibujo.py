"""Artemis's drawing overlay (Qt): circles, boxes, highlights, arrows, labels, numbered steps, notes and lines drawn
over the screen. Same interface, shapes, timing and look as overlay.py (GTK).

    from ui_qt import dibujo
    ov = dibujo.get()                  # singleton; the window is made on the interface thread on first draw
    ov.draw([{"forma": "circulo", "x": 100, "y": 200, "w": 120, "h": 32, "texto": "Aquí"}])  -> str
    ov.clear()                         # everything;  ov.clear("boton") -> only that id
    ov.ids()

Each cmd: {"forma": "circulo|rect|resaltar|flecha|etiqueta|paso|nota|linea",
           "x","y","w","h" (screen px, device pixels as the OS gives them) or "desde":[x,y],"hasta":[x,y],
           "texto", "color", "id", "fijo": bool, "segundos": float, "n": int, "grosor": float}

Screen px are device pixels: each point is mapped to Qt's logical pixels with the device pixel ratio of the
screen it is on, then made relative to the bounding box of all screens (one window covers them all).
Cost: the window is hidden when nothing is drawn (no timer). While something draws, pulses or fades it repaints at
30 fps, only the damaged rectangles; between animations a one-shot wake-up waits for the next fade-out.
"""

from __future__ import annotations

import math
import os
import sys
import threading
import time
import unicodedata

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (QBitmap, QColor, QFontMetricsF, QGuiApplication, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QRegion)
from PySide6.QtWidgets import QWidget

from . import piezas, tema

import bucle  # noqa: E402

# ------------------------------------------------------------------ constants (overlay.py)
FRAME_MS = 33
LIFE = 6.0
FADE_IN, FADE_OUT, CLEAR_FADE = 0.15, 0.8, 0.35
DRAW_TIME, ARROW_TIME, POP_TIME = 0.4, 0.35, 0.3
PULSE_HZ, PULSE_FOR = 1.2, 4.0
STAGGER, MAX_STAGGER = 0.12, 0.9
MAX_ON_SCREEN, MAX_FIXED = 24, 8
MAX_LABEL, MAX_NOTE = 120, 600
PAD = 6
INF = float("inf")


def _hex(h: str) -> tuple[float, float, float, float]:
    h = h.lstrip("#")
    if len(h) in (3, 4):
        h = "".join(c * 2 for c in h)
    a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a


AZUL, DEEP, INK, INK2 = _hex("#3AA8F5"), _hex("#1B7FD6"), _hex("#14324F"), _hex("#4F6B86")
AMBAR = _hex("#F5B400")
CIELO = _hex("#8FD3FF")  # the highlighter by default: light sky blue, never orange

COLORS = {
    "azul": "#3AA8F5", "blue": "#3AA8F5", "acento": "#3AA8F5",
    "celeste": "#8FD3FF", "cielo": "#8FD3FF", "cyan": "#8FD3FF", "cian": "#8FD3FF",
    "claro": "#7CC4FA", "sky": "#7CC4FA", "azulclaro": "#7CC4FA",
    "oscuro": "#1B7FD6", "marino": "#1B7FD6", "azuloscuro": "#1B7FD6", "navy": "#1B7FD6",
    "blanco": "#FFFFFF", "white": "#FFFFFF",
    "ambar": "#F5B400", "amber": "#F5B400", "amarillo": "#F5B400", "yellow": "#F5B400", "dorado": "#F5B400",
    "naranja": "#FF8A3D", "orange": "#FF8A3D",
    "rojo": "#F0506E", "red": "#F0506E",
    "verde": "#22B07D", "green": "#22B07D",
    "morado": "#8B5CF6", "violeta": "#8B5CF6", "purple": "#8B5CF6", "lila": "#A78BFA",
    "rosa": "#EC4899", "pink": "#EC4899",
    "gris": "#8CA3B9", "gray": "#8CA3B9", "grey": "#8CA3B9",
    "negro": "#14324F", "black": "#14324F",
}

KINDS = {
    "circulo": "circulo", "circle": "circulo", "ellipse": "circulo", "elipse": "circulo", "ovalo": "circulo",
    "rect": "rect", "rectangulo": "rect", "caja": "rect", "box": "rect", "recuadro": "rect", "marco": "rect",
    "resaltar": "resaltar", "resaltado": "resaltar", "highlight": "resaltar", "subrayado": "resaltar",
    "flecha": "flecha", "arrow": "flecha",
    "etiqueta": "etiqueta", "label": "etiqueta", "pildora": "etiqueta", "texto": "etiqueta",
    "paso": "paso", "step": "paso", "badge": "paso", "numero": "paso",
    "nota": "nota", "tarjeta": "nota", "card": "nota", "callout": "nota",
    "linea": "linea", "line": "linea", "subrayar": "linea",
}


def _plain(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return s.strip().lower().replace(" ", "").replace("_", "").replace("-", "")


def parse_color(value, default) -> tuple[float, float, float, float]:
    if value is None or value == "":
        return default
    if isinstance(value, (list, tuple)) and len(value) in (3, 4):
        v = [float(c) for c in value]
        if max(v[:3]) > 1:
            v[:3] = [c / 255 for c in v[:3]]
        return (v[0], v[1], v[2], v[3] if len(v) == 4 else 1.0)
    s = str(value).strip()
    if s.startswith("#") and len(s) in (4, 5, 7, 9):
        try:
            return _hex(s)
        except ValueError:
            return default
    h = COLORS.get(_plain(s))
    return _hex(h) if h else default


def _mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3)) + (a[3] if len(a) > 3 else 1.0,)


def _lum(c) -> float:
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _ease_out(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return 1 - (1 - u) ** 3


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _q(c, a: float = 1.0) -> QColor:
    return QColor.fromRgbF(_clamp(c[0], 0, 1), _clamp(c[1], 0, 1), _clamp(c[2], 0, 1), _clamp(a, 0.0, 1.0))


def _rr(x, y, w, h, r) -> QPainterPath:
    p = QPainterPath()
    if w <= 0 or h <= 0:
        return p
    r = max(0.0, min(r, w / 2, h / 2))
    p.addRoundedRect(QRectF(x, y, w, h), r, r)
    return p


def _arc_pts(cx, cy, r, a0, a1, n=12):
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n))
            for i in range(n + 1)]


def _bezier_pts(a, c1, c2, b, n=64):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u ** 3 * a[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * b[0],
                    u ** 3 * a[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * b[1]))
    return out


class Poly:
    """A polyline that can be traced up to a fraction of its length."""

    __slots__ = ("pts", "cum", "length")

    def __init__(self, pts):
        self.pts = pts
        cum = [0.0]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
        self.cum, self.length = cum, cum[-1]

    def trace(self, k: float = 1.0, trim: float = 0.0) -> QPainterPath:
        lim = max(0.0, self.length - trim) * _clamp(k, 0.0, 1.0)
        pts, cum = self.pts, self.cum
        path = QPainterPath(QPointF(*pts[0]))
        for i in range(1, len(pts)):
            if cum[i] >= lim:
                seg = cum[i] - cum[i - 1]
                u = (lim - cum[i - 1]) / seg if seg > 0 else 1.0
                (x0, y0), (x1, y1) = pts[i - 1], pts[i]
                path.lineTo(x0 + (x1 - x0) * u, y0 + (y1 - y0) * u)
                return path
            path.lineTo(*pts[i])
        return path

    def bbox(self):
        xs = [p[0] for p in self.pts]
        ys = [p[1] for p in self.pts]
        return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


class Lay:
    """A laid-out text (Pango layout stand-in)."""

    def __init__(self, text: str, px: float, weight: str = "normal", width: float = -1, max_lines: int = 1):
        self.text = text
        self.font = tema.font(px, weight)
        self.lines, self.w, self.h, self.elided = tema.lines_of(text, self.font, width if width > 0 else 0,
                                                                max_lines)
        if width > 0 and max_lines == 1 and not self.elided:  # one line at most width, «…» if longer
            fm = QFontMetricsF(self.font)
            if fm.horizontalAdvance(text) > width:
                self.lines = [fm.elidedText(text, Qt.TextElideMode.ElideRight, width)]
                self.w, self.h, self.elided = fm.horizontalAdvance(self.lines[0]), fm.height(), True

    def draw(self, p: QPainter, x: float, y: float, color: QColor) -> None:
        tema.draw_lines(p, x, y, self.lines, self.font, color)


def _layout(text: str, px: float, weight: str = "normal", width: float = -1, max_lines: int = 1) -> Lay:
    return Lay(text, px, weight, width, max_lines)


def _size(lay: Lay) -> tuple[float, float]:
    return float(lay.w), float(lay.h)


def _union(a, b):
    if a is None:
        return b
    if b is None:
        return a
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return x0, y0, x1 - x0, y1 - y0


def _grow(r, d):
    return r[0] - d, r[1] - d, r[2] + 2 * d, r[3] + 2 * d


# ------------------------------------------------------------------ items
class Item:
    """One drawing. Geometry is in window-local logical pixels."""

    def __init__(self, kind: str, ident: str, color, text: str, fixed: bool, life: float, start: float,
                 static: bool = False):
        self.kind, self.id, self.color, self.text, self.fixed = kind, ident, color, text, fixed
        self.start = start
        self.draw_time = 0.0 if static else (ARROW_TIME if kind == "flecha" else
                                              POP_TIME if kind in ("etiqueta", "nota", "paso") else DRAW_TIME)
        self.fade_in = 0.0 if static else FADE_IN
        self.fade_out = 0.0 if static else FADE_OUT
        self.pulse_for = 0.0 if static or kind in ("etiqueta", "nota") else PULSE_FOR
        self.until = INF if fixed else start + self.draw_time + life
        self.width = 3.0
        self.poly: Poly | None = None
        self.trim = 0.0
        self.head = None
        self.fill = None
        self.badge = None
        self.label = None
        self.card = None
        self.connector = None
        self.bbox = (0.0, 0.0, 0.0, 0.0)
        self.cache = None

    def opacity(self, now: float) -> float:
        if now < self.start:
            return 0.0
        a = 1.0 if self.fade_in <= 0 else min(1.0, (now - self.start) / self.fade_in)
        if now > self.until:
            a *= 0.0 if self.fade_out <= 0 else max(0.0, 1 - (now - self.until) / self.fade_out)
        return a

    def progress(self, now: float) -> float:
        if self.draw_time <= 0:
            return 1.0
        return _ease_out((now - self.start) / self.draw_time)

    def pulse(self, now: float) -> float:
        if self.pulse_for <= 0:
            return 0.0
        t = now - self.start - self.draw_time
        if t <= 0 or t >= self.pulse_for:
            return 0.0
        env = min(1.0, (self.pulse_for - t) / 0.8)
        return (0.5 - 0.5 * math.cos(2 * math.pi * PULSE_HZ * t)) * env

    def gone(self, now: float) -> bool:
        return now >= self.until + self.fade_out

    def animating(self, now: float) -> bool:
        return (now < self.start + max(self.draw_time, self.fade_in) + 0.05
                or now < self.start + self.draw_time + self.pulse_for
                or now >= self.until)

    def expire(self, now: float, fade: float = CLEAR_FADE) -> None:
        if self.until > now:
            self.until = now
            self.fade_out = min(self.fade_out, fade) if self.fade_out > 0 else 0.0
        self.fixed = False

    @property
    def damage(self):
        return _grow(self.bbox, 2)


# ------------------------------------------------------------------ scene
class Scene:
    """Drawings and their layout, independent of any window (so it can be rendered to a PNG for tests).
    monitors: [(x, y, w, h)] logical px, first = primary. natives: optional [(native rect, dpr)] per monitor,
    to map device pixels to logical ones per screen (else everything is divided by scale)."""

    def __init__(self, monitors, scale: float = 1, static: bool = False, natives=None):
        self.static = static
        self.items: list[Item] = []
        self.seq = 0
        self.set_geometry(monitors, scale, natives)

    def set_geometry(self, monitors, scale: float, natives=None) -> None:
        self.scale = max(1.0, float(scale or 1))
        self.natives = list(natives or [])
        self.logical = list(monitors)
        x0 = min(m[0] for m in monitors)
        y0 = min(m[1] for m in monitors)
        x1 = max(m[0] + m[2] for m in monitors)
        y1 = max(m[1] + m[3] for m in monitors)
        self.origin = (x0, y0)
        self.size = (x1 - x0, y1 - y0)
        self.monitors = [(m[0] - x0, m[1] - y0, m[2], m[3]) for m in monitors]

    def pt(self, x, y) -> tuple[float, float]:
        x, y = float(x), float(y)
        if self.natives:
            best, bd = 0, INF
            for i, ((nx, ny, nw, nh), _d) in enumerate(self.natives):
                dx = max(nx - x, 0, x - (nx + nw))
                dy = max(ny - y, 0, y - (ny + nh))
                if dx * dx + dy * dy < bd:
                    best, bd = i, dx * dx + dy * dy
            (nx, ny, _nw, _nh), dpr = self.natives[best]
            lx, ly = self.logical[best][0], self.logical[best][1]
            return lx + (x - nx) / dpr - self.origin[0], ly + (y - ny) / dpr - self.origin[1]
        return x / self.scale - self.origin[0], y / self.scale - self.origin[1]

    def length(self, v: float) -> float:
        return float(v) / (self.natives[0][1] if self.natives else self.scale)

    def monitor_at(self, x: float, y: float):
        best, bd = self.monitors[0], INF
        for m in self.monitors:
            dx = max(m[0] - x, 0, x - (m[0] + m[2]))
            dy = max(m[1] - y, 0, y - (m[1] + m[3]))
            d = dx * dx + dy * dy
            if d < bd:
                best, bd = m, d
        return best

    def clamp_rect(self, x, y, w, h, near=None, margin=10.0):
        m = self.monitor_at(*(near or (x + w / 2, y + h / 2)))
        x = _clamp(x, m[0] + margin, m[0] + m[2] - w - margin)
        y = _clamp(y, m[1] + margin, m[1] + m[3] - h - margin)
        return x, y

    def beside(self, box, w, h, gap=10.0, order=("right", "left", "below", "above")):
        bx, by, bw, bh = box
        m = self.monitor_at(bx + bw / 2, by + bh / 2)
        cands = {
            "right": (bx + bw + gap, by + bh / 2 - h / 2),
            "left": (bx - gap - w, by + bh / 2 - h / 2),
            "below": (bx + bw / 2 - w / 2, by + bh + gap),
            "above": (bx + bw / 2 - w / 2, by - gap - h),
        }
        for side in order:
            x, y = cands[side]
            if m[0] + 8 <= x and x + w <= m[0] + m[2] - 8 and m[1] + 8 <= y and y + h <= m[1] + m[3] - 8:
                return x, y
        x, y = cands[order[0]]
        return self.clamp_rect(x, y, w, h, near=(bx + bw / 2, by + bh / 2))

    @staticmethod
    def _num(cmd, key):
        v = cmd.get(key)
        if v is None or v == "":
            return None
        return float(v)

    def _point(self, v):
        if v is None or v == "":
            return None
        if isinstance(v, str):
            v = [p for p in v.replace(";", ",").replace(" ", ",").split(",") if p]
        if isinstance(v, dict):
            v = [v.get("x"), v.get("y")]
        if len(v) < 2:
            raise ValueError("punto inválido")
        return self.pt(float(v[0]), float(v[1]))

    def _target(self, cmd):
        x, y = self._num(cmd, "x"), self._num(cmd, "y")
        w, h = self._num(cmd, "w"), self._num(cmd, "h")
        if x is None or y is None:
            return None, None
        if w is not None and h is not None and w > 0 and h > 0:
            px, py = self.pt(x, y)
            px2, py2 = self.pt(x + w, y + h)
            return (px, py, max(1.0, px2 - px), max(1.0, py2 - py)), None
        return None, self.pt(x, y)

    def build(self, cmd: dict, start: float) -> Item:
        if not isinstance(cmd, dict):
            raise ValueError("no es un objeto")
        kind = KINDS.get(_plain(cmd.get("forma") or cmd.get("shape") or cmd.get("tipo")))
        if kind is None:
            raise ValueError(f"forma desconocida «{cmd.get('forma')}»")
        text = " ".join(str(cmd.get("texto") or cmd.get("text") or "").split())
        text = text[:MAX_NOTE] if kind == "nota" else text[:MAX_LABEL]
        if len(text) == MAX_LABEL and kind != "nota":
            text = text[:-1] + "…"
        default = CIELO if kind == "resaltar" else AZUL  # Artemis's blues; amber only if asked
        color = parse_color(cmd.get("color"), default)
        fixed = bool(cmd.get("fijo") or cmd.get("keep"))
        try:
            life = float(cmd.get("segundos") or LIFE)
        except (TypeError, ValueError):
            life = LIFE
        life = _clamp(life, 0.5, 600.0)
        ident = str(cmd.get("id") or "").strip()
        if not ident:
            self.seq += 1
            ident = f"d{self.seq}"
        it = Item(kind, ident, color, text, fixed, life, start, self.static)
        try:
            gw = float(cmd.get("grosor") or 0)
        except (TypeError, ValueError):
            gw = 0
        if kind == "resaltar":
            it.width = 2.0
        elif kind == "flecha":
            it.width = 3.5
        if gw:
            it.width = _clamp(gw, 1.0, 12.0)
        getattr(self, "_b_" + kind)(it, cmd)
        return it

    def _need_rect(self, cmd, kind):
        rect, point = self._target(cmd)
        if rect is None and point is not None:
            r = self._num(cmd, "r") or 0
            side = max(2 * self.length(r), 28.0) if r else 44.0
            rect = (point[0] - side / 2, point[1] - side / 2, side, side)
        if rect is None:
            raise ValueError(f"{kind} necesita x, y, w, h")
        return rect

    def _attach_label(self, it: Item, box, side_order=("right", "left", "below", "above"), at=None):
        if not it.text:
            return
        lay = _layout(it.text, 13.5, "semibold", width=300, max_lines=1)
        tw, th = _size(lay)
        w, h = tw + 26, max(28.0, th + 10)
        if at is not None:
            x, y = self.clamp_rect(at[0] - w / 2, at[1] - h / 2, w, h, near=at)
        else:
            x, y = self.beside(box, w, h, gap=12, order=side_order)
        it.label = ((x, y, w, h), lay)

    def _finish(self, it: Item, shape_box=None):
        box = None
        if shape_box is not None:
            box = _grow(shape_box, it.width / 2 + 12)
        if it.label is not None:
            box = _union(box, _grow(it.label[0], 12))
        if it.card is not None:
            box = _union(box, _grow(it.card["rect"], 22))
        if it.connector is not None:
            (ax, ay), (bx, by) = it.connector
            box = _union(box, _grow((min(ax, bx), min(ay, by), abs(bx - ax), abs(by - ay)), 6))
        it.bbox = box or (0, 0, 0, 0)

    def _b_circulo(self, it: Item, cmd):
        x, y, w, h = self._need_rect(cmd, "circulo")
        cx, cy = x + w / 2, y + h / 2
        rx, ry = w / 2 * 1.10 + 12, h / 2 * 1.28 + 12
        a0, sweep, n = -0.62 * math.pi, 2 * math.pi + 0.30, 220  # hand-drawn: overshoots past the start
        tilt = math.radians(-3.0)
        ct, st = math.cos(tilt), math.sin(tilt)
        pts = []
        for i in range(n + 1):
            u = i / n
            a = a0 + sweep * u
            m = 1 + 0.03 * u
            ex, ey = rx * m * math.cos(a), ry * m * math.sin(a)
            pts.append((cx + ex * ct - ey * st, cy + ex * st + ey * ct))
        it.poly = Poly(pts)
        bb = it.poly.bbox()
        self._attach_label(it, bb)
        self._finish(it, bb)

    def _b_rect(self, it: Item, cmd, pad=PAD, radius=10.0):
        x, y, w, h = self._need_rect(cmd, it.kind)
        x, y, w, h = x - pad, y - pad, w + 2 * pad, h + 2 * pad
        r = min(radius, w / 3, h / 3)
        hp = math.pi / 2  # clockwise from the top-left, like a hand would
        pts = [(x + r, y), (x + w - r, y)]
        pts += _arc_pts(x + w - r, y + r, r, -hp, 0)[1:]
        pts += [(x + w, y + h - r)]
        pts += _arc_pts(x + w - r, y + h - r, r, 0, hp)[1:]
        pts += [(x + r, y + h)]
        pts += _arc_pts(x + r, y + h - r, r, hp, 2 * hp)[1:]
        pts += [(x, y + r)]
        pts += _arc_pts(x + r, y + r, r, 2 * hp, 3 * hp)[1:]
        it.poly = Poly(pts)
        it.fill = (x, y, w, h, r)
        self._attach_label(it, (x, y, w, h))
        self._finish(it, (x, y, w, h))

    def _b_resaltar(self, it: Item, cmd):
        self._b_rect(it, cmd, pad=4, radius=8.0)

    def _b_linea(self, it: Item, cmd):
        a, b = self._point(cmd.get("desde")), self._point(cmd.get("hasta"))
        if a is None or b is None:
            rect, _p = self._target(cmd)
            if rect is None:
                raise ValueError("linea necesita desde y hasta (o x, y, w, h para subrayar)")
            x, y, w, h = rect
            a, b = (x, y + h + 4), (x + w, y + h + 4)
        it.poly = Poly([a, b])
        bb = it.poly.bbox()
        self._attach_label(it, bb, ("below", "above", "right", "left"))
        self._finish(it, bb)

    def _b_flecha(self, it: Item, cmd):
        a, b = self._point(cmd.get("desde")), self._point(cmd.get("hasta"))
        rect, point = self._target(cmd)
        if b is None:
            if rect is not None:
                b = None
            elif point is not None:
                b = point
            else:
                raise ValueError("flecha necesita hasta (o x, y[, w, h])")
        if a is None or (b is None and rect is not None):
            tx, ty = (rect[0] + rect[2] / 2, rect[1] + rect[3] / 2) if b is None else b
            m = self.monitor_at(tx, ty)
            if a is not None:
                dx, dy = a[0] - tx, a[1] - ty
            else:
                dx, dy = m[0] + m[2] / 2 - tx, m[1] + m[3] / 2 - ty
            d = math.hypot(dx, dy)
            if d < 1:
                dx, dy, d = -0.8, -0.6, 1.0
            dx, dy = dx / d, dy / d
            if b is None:
                hw, hh = rect[2] / 2 + PAD + 2, rect[3] / 2 + PAD + 2
                t = min(hw / abs(dx) if abs(dx) > 1e-6 else INF, hh / abs(dy) if abs(dy) > 1e-6 else INF)
                b = (tx + dx * t, ty + dy * t)
            if a is None:
                L = 150.0
                a = (b[0] + dx * L, b[1] + dy * L)
                a = (_clamp(a[0], m[0] + 16, m[0] + m[2] - 16), _clamp(a[1], m[1] + 16, m[1] + m[3] - 16))
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = math.hypot(dx, dy)
        if d < 4:
            raise ValueError("flecha demasiado corta")
        n = (-dy / d, dx / d)
        if n[1] > 0 or (n[1] == 0 and n[0] > 0):
            n = (-n[0], -n[1])
        bend = min(d * 0.2, 80.0)
        c = ((a[0] + b[0]) / 2 + n[0] * bend, (a[1] + b[1]) / 2 + n[1] * bend)
        it.poly = Poly(_bezier_pts(a, (a[0] + 2 / 3 * (c[0] - a[0]), a[1] + 2 / 3 * (c[1] - a[1])),
                                   (b[0] + 2 / 3 * (c[0] - b[0]), b[1] + 2 / 3 * (c[1] - b[1])), b))
        size = 11 + it.width * 1.6
        it.head = (b, math.atan2(b[1] - c[1], b[0] - c[0]), size)
        it.trim = size * 0.55
        bb = it.poly.bbox()
        if it.text:
            lay = _layout(it.text, 13.5, "semibold", width=300)
            tw, th = _size(lay)
            w, h = tw + 26, max(28.0, th + 10)
            up = a[1] <= b[1]  # the pill goes at the tail, away from the head
            y = a[1] - h - 8 if up else a[1] + 8
            x, y = self.clamp_rect(a[0] - w / 2, y, w, h, near=a)
            it.label = ((x, y, w, h), lay)
        self._finish(it, _grow(bb, size))

    def _b_etiqueta(self, it: Item, cmd):
        if not it.text:
            raise ValueError("etiqueta necesita texto")
        rect, point = self._target(cmd)
        if rect is not None:
            self._attach_label(it, rect)
        elif point is not None:
            self._attach_label(it, None, at=point)
        else:
            raise ValueError("etiqueta necesita x, y")
        self._finish(it)

    def _b_paso(self, it: Item, cmd):
        try:
            n = int(float(cmd.get("n")))
        except (TypeError, ValueError):
            n = 1 + sum(1 for o in self.items if o.kind == "paso" and o.until > time.monotonic())
        n = int(_clamp(n, 0, 99))
        rect, point = self._target(cmd)
        d = 26.0
        if rect is not None:
            x, y, w, h = rect
            m = self.monitor_at(x, y)
            left = x - PAD - d / 2 - 4
            cx = left if left - d / 2 >= m[0] + 4 else x + w + PAD + d / 2 + 4
            cy = y + h / 2
        elif point is not None:
            cx, cy = point
        else:
            raise ValueError("paso necesita x, y")
        lay = _layout(str(n), 13.5, "bold")
        it.badge = (cx, cy, n, lay)
        box = (cx - d / 2, cy - d / 2, d, d)
        if it.text:
            if rect is not None:  # under the element: rows of buttons run across, not down
                self._attach_label(it, _grow(rect, PAD), ("below", "above", "right", "left"))
            else:
                self._attach_label(it, box, ("right", "left", "below", "above"))
        self._finish(it, box)

    def _b_nota(self, it: Item, cmd):
        if not it.text:
            raise ValueError("nota necesita texto")
        text_w = 268.0
        body = _layout(it.text, 13.5, "normal", width=text_w, max_lines=14)
        head = _layout("Artemis", 11.5, "semibold")
        bw, bh = _size(body)
        hw, hh = _size(head)
        w = max(150.0, min(text_w, bw) + 34)
        h = 13 + hh + 5 + bh + 14
        rect, point = self._target(cmd)
        if rect is not None:
            x, y = self.beside(rect, w, h, gap=18)
        elif point is not None:
            x, y = self.clamp_rect(point[0], point[1], w, h, near=point)
        else:
            m = self.monitors[0]
            x, y = m[0] + m[2] - w - 32, m[1] + 72
        it.card = {"rect": (x, y, w, h), "head": head, "body": body, "hh": hh}
        if rect is not None:
            cxy = (x + w / 2, y + h / 2)
            tc = (rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)
            p0 = _edge((x, y, w, h), tc)
            p1 = _edge(_grow(rect, 4), cxy)
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 14:
                it.connector = (p0, p1)
        self._finish(it)

    def add(self, cmds: list, now: float):
        """Builds the cmds; returns (new items, errors, dropped). Replaces same ids, enforces the limits."""
        new, errors = [], []
        for i, cmd in enumerate(cmds):
            start = now + min(MAX_STAGGER, STAGGER * len(new)) if not self.static else now
            try:
                new.append(self.build(cmd, start))
            except (ValueError, TypeError) as e:
                errors.append(f"#{i + 1}: {e}")
        ids = {it.id for it in new}
        dropped = [o for o in self.items if o.id in ids]
        self.items = [o for o in self.items if o.id not in ids] + new
        live = [o for o in self.items if o.until > now or o.fixed]
        fixed = [o for o in live if o.fixed]
        for o in fixed[:max(0, len(fixed) - MAX_FIXED)]:
            o.expire(now)
        live = [o for o in self.items if o.until > now or o.fixed]
        extra = len(live) - MAX_ON_SCREEN
        for o in live:
            if extra <= 0:
                break
            if not o.fixed:
                o.expire(now)
                extra -= 1
        return new, errors, dropped

    def clear(self, ident, now: float) -> list[Item]:
        hit = []
        idents = None
        if ident is not None:
            idents = {str(i) for i in ident} if isinstance(ident, (list, tuple, set)) else {str(ident)}
        for o in self.items:
            if idents is None or o.id in idents:
                if o.until > now or o.fixed:
                    hit.append(o)
                o.expire(now)
        return hit


def _edge(rect, toward):
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return cx, cy
    t = min((w / 2) / abs(dx) if abs(dx) > 1e-6 else INF, (h / 2) / abs(dy) if abs(dy) > 1e-6 else INF)
    return cx + dx * t, cy + dy * t


# ------------------------------------------------------------------ rendering
SHADOW = (0.02, 0.08, 0.16)


def _fill(p: QPainter, path: QPainterPath, brush) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(brush)
    p.drawPath(path)


def _stroke(p: QPainter, path: QPainterPath, color: QColor, width: float, cap=Qt.PenCapStyle.RoundCap) -> None:
    pen = QPen(color, width)
    pen.setCapStyle(cap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)


def _shadow(p, x, y, w, h, r, alpha, layers=((14, 0.05, 6), (8, 0.07, 4), (3, 0.10, 2))):
    for spread, a, dy in layers:
        _fill(p, _rr(x - spread / 2, y - spread / 2 + dy, w + spread, h + spread, r + spread / 2),
              _q(SHADOW, a * alpha))


def _ink(p: QPainter, poly: Poly, k: float, color, width: float, alpha: float, glow: float, trim: float = 0.0,
         parts: str = "all"):
    """Soft glow (wide, low alpha), a faint dark halo (reads on light backgrounds), the crisp stroke, then a
    thin light core."""
    r, g, b, ca = color
    path = poly.trace(k, trim)
    if parts != "body":
        for extra, a in ((14, 0.06), (8, 0.11), (4, 0.20)):
            _stroke(p, path, _q((r, g, b), a * alpha * glow * ca), width + extra)
    if parts == "glow":
        return
    _stroke(p, path, _q(SHADOW, 0.26 * alpha * ca), width + 2.2)
    _stroke(p, path, _q((r, g, b), alpha * ca), width)
    if _lum(color) < 0.85 and width >= 2.5:
        hi = _mix(color, (1, 1, 1), 0.55)
        _stroke(p, path, _q(hi, 0.55 * alpha * ca), max(0.8, width * 0.28))


def _head_path(tip, ang, size, s=1.0) -> QPainterPath:
    size *= s
    spread = math.pi / 7.2
    lx, ly = tip[0] - math.cos(ang - spread) * size, tip[1] - math.sin(ang - spread) * size
    rx, ry = tip[0] - math.cos(ang + spread) * size, tip[1] - math.sin(ang + spread) * size
    nx, ny = tip[0] - math.cos(ang) * size * 0.72, tip[1] - math.sin(ang) * size * 0.72
    path = QPainterPath(QPointF(*tip))
    path.lineTo(lx, ly)
    path.lineTo(nx, ny)
    path.lineTo(rx, ry)
    path.closeSubpath()
    return path


def _pill_colors(color):
    if color[:3] == AZUL[:3]:
        return _mix(AZUL, DEEP, 0.25), DEEP
    return _mix(color, (1, 1, 1), 0.06), _mix(color, (0, 0, 0), 0.18)


def _pill(p: QPainter, rect, lay: Lay, color, alpha, rise=0.0):
    x, y, w, h = rect
    y += rise
    r = h / 2
    _shadow(p, x, y, w, h, r, alpha, ((12, 0.05, 5), (6, 0.08, 3), (2, 0.12, 1.5)))
    top, bot = _pill_colors(color)
    g = QLinearGradient(0, y, 0, y + h)
    g.setColorAt(0, _q(top, alpha))
    g.setColorAt(1, _q(bot, alpha))
    body = _rr(x, y, w, h, r)
    _fill(p, body, g)
    _stroke(p, body, QColor.fromRgbF(1, 1, 1, 0.42 * alpha), 1)
    sh = QLinearGradient(0, y, 0, y + h / 2)  # a soft top sheen
    sh.setColorAt(0, QColor.fromRgbF(1, 1, 1, 0.20 * alpha))
    sh.setColorAt(1, QColor.fromRgbF(1, 1, 1, 0.0))
    _fill(p, _rr(x + 1.5, y + 1.5, w - 3, h / 2 - 1, r - 1.5), sh)
    dark_text = _lum(_mix(top, bot, 0.5)) > 0.62
    tw, th = _size(lay)
    tx, ty = x + (w - tw) / 2, y + (h - th) / 2
    if not dark_text:
        lay.draw(p, tx, ty + 1, _q(SHADOW, 0.28 * alpha))
    lay.draw(p, tx, ty, _q(INK if dark_text else (1, 1, 1), alpha))


def _badge_ring(p: QPainter, it: Item, now: float, alpha: float):
    pulse = it.pulse(now)
    if pulse > 0:
        cx, cy = it.badge[0], it.badge[1]
        r = 13 + 3 + 5 * pulse
        p.setPen(QPen(_q(it.color, 0.22 * (1 - pulse) * alpha), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r, r)


def _badge(p: QPainter, it: Item, now: float, alpha: float):
    cx, cy, _n, lay = it.badge
    u = 1.0 if it.draw_time <= 0 else _clamp((now - it.start) / it.draw_time, 0, 1)
    s = 0.6 + 0.48 * u / 0.7 if u < 0.7 else 1.08 - 0.08 * (u - 0.7) / 0.3
    d = 26.0 * s
    p.setPen(Qt.PenStyle.NoPen)
    for spread, a, dy in ((10, 0.06, 4), (5, 0.10, 2.5), (2, 0.14, 1.2)):
        p.setBrush(_q(SHADOW, a * alpha))
        p.drawEllipse(QPointF(cx, cy + dy), d / 2 + spread / 2, d / 2 + spread / 2)
    top, bot = _pill_colors(it.color)
    g = QLinearGradient(0, cy - d / 2, 0, cy + d / 2)
    g.setColorAt(0, _q(_mix(top, (1, 1, 1), 0.08), alpha))
    g.setColorAt(1, _q(bot, alpha))
    p.setBrush(g)
    p.setPen(QPen(QColor.fromRgbF(1, 1, 1, 0.95 * alpha), 2))
    p.drawEllipse(QPointF(cx, cy), d / 2, d / 2)
    dark_text = _lum(_mix(top, bot, 0.5)) > 0.62
    p.save()
    p.translate(cx, cy)
    p.scale(s, s)
    fm = QFontMetricsF(lay.font)
    ink = fm.tightBoundingRect(lay.text)
    p.setFont(lay.font)
    p.setPen(_q(INK if dark_text else (1, 1, 1), alpha))
    p.drawText(QPointF(-ink.x() - ink.width() / 2, -ink.y() - ink.height() / 2), lay.text)
    p.restore()


def _card(p: QPainter, it: Item, now: float, alpha: float):
    c = it.card
    x, y, w, h = c["rect"]
    u = 1.0 if it.draw_time <= 0 else _ease_out((now - it.start) / it.draw_time)
    s = 0.96 + 0.04 * u
    p.save()
    p.translate(x, y + 6 * (1 - u))
    p.scale(s, s)
    r = 14.0
    _shadow(p, 0, 0, w, h, r, alpha, ((26, 0.035, 12), (14, 0.05, 7), (6, 0.07, 3), (2, 0.10, 1)))
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor.fromRgbF(1, 1, 1, 0.97 * alpha))
    g.setColorAt(1, QColor.fromRgbF(0.95, 0.975, 1.0, 0.95 * alpha))
    body = _rr(0, 0, w, h, r)
    _fill(p, body, g)
    _stroke(p, body, QColor.fromRgbF(0.106, 0.31, 0.5, 0.16 * alpha), 1)
    _stroke(p, _rr(1, 1, w - 2, h - 2, r - 1), QColor.fromRgbF(1, 1, 1, 0.7 * alpha), 1)
    _fill(p, _rr(6, 12, 3, h - 24, 1.5), _q(it.color, alpha))  # accent bar
    hh = c["hh"]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_q(it.color, alpha))
    p.drawEllipse(QPointF(20.5, 13 + hh / 2), 3.5, 3.5)
    p.setBrush(_q(it.color, 0.22 * alpha))
    p.drawEllipse(QPointF(20.5, 13 + hh / 2), 6, 6)
    c["head"].draw(p, 30, 13, _q(INK2, alpha))
    c["body"].draw(p, 17, 13 + hh + 5, _q(INK, alpha))
    p.restore()


def _connector(p: QPainter, it: Item, alpha: float):
    (ax, ay), (bx, by) = it.connector
    pen = QPen(_q(it.color, 0.85 * alpha), 1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setDashPattern([4 / 1.6, 5 / 1.6])
    p.setPen(pen)
    p.drawLine(QPointF(ax, ay), QPointF(bx, by))
    p.setPen(QPen(QColor.fromRgbF(1, 1, 1, 0.9 * alpha), 1.2))
    p.setBrush(_q(it.color, alpha))
    p.drawEllipse(QPointF(bx, by), 3.2, 3.2)


_LAYER = {"resaltar": 0, "rect": 1, "circulo": 1, "linea": 1, "flecha": 2, "paso": 3, "etiqueta": 4, "nota": 5}


def _intersects(a, b) -> bool:
    return not (a[0] + a[2] < b[0] or b[0] + b[2] < a[0] or a[1] + a[3] < b[1] or b[1] + b[3] < a[1])


def _draw_item(p: QPainter, it: Item, now: float, alpha: float, k: float, glow: float, parts: str = "all") -> None:
    """parts: "glow" (the soft, pulsing layer), "body" (everything else) or "all"."""
    g_on, b_on = parts != "body", parts != "glow"
    if it.kind == "resaltar":
        x, y, w, h, r = it.fill
        if g_on:
            _fill(p, _rr(x - 3, y - 3, w + 6, h + 6, r + 3), _q(it.color, 0.07 * alpha * glow * min(1, k * 1.5)))
        if b_on:
            _fill(p, _rr(x, y, w, h, r), _q(it.color, 0.17 * alpha * min(1, k * 1.5)))
        _ink(p, it.poly, k, it.color, it.width, alpha * 0.95, glow * 0.8, parts=parts)
    elif it.poly is not None:
        _ink(p, it.poly, k, it.color, it.width, alpha, glow, it.trim, parts=parts)
        if it.head is not None and k > 0.8:
            tip, ang, size = it.head
            hk = _clamp((k - 0.8) / 0.2, 0, 1)
            s = 0.6 + 0.4 * _ease_out(hk)
            a = alpha * hk
            if g_on:
                _stroke(p, _head_path(tip, ang, size + 5, s), _q(it.color, 0.16 * a * glow), 5)
            if b_on:
                head = _head_path(tip, ang, size, s)
                _stroke(p, head, _q(SHADOW, 0.28 * a), 2.4)
                _fill(p, head, _q(it.color, a))
    elif it.badge is not None and b_on:
        _badge(p, it, now, alpha)
    if not b_on:
        return
    if it.connector is not None:
        _connector(p, it, alpha * _clamp(k, 0, 1))
    if it.card is not None:
        _card(p, it, now, alpha)
    if it.label is not None:
        if it.kind == "etiqueta":
            la, rise = alpha, 4 * (1 - k)
        else:
            lk = _clamp((k - 0.55) / 0.45, 0, 1) if it.draw_time > 0 else 1.0
            la, rise = alpha * lk, 4 * (1 - lk)
        if la > 0.002:
            rect, lay = it.label
            pc = DEEP if it.kind == "resaltar" and it.color[:3] == AMBAR[:3] else it.color
            if _lum(pc) > 0.8:  # a white/very light shape: keep the label readable
                pc = DEEP
            _pill(p, rect, lay, pc, la, rise)


def _cached(p: QPainter, it: Item):
    """Two images (glow, body) of a drawing that has finished drawing, so pulse and fade frames are two blits
    instead of re-stroking everything."""
    dpr = p.device().devicePixelRatioF() if p.device() is not None else 1.0
    c = it.cache
    if c is not None and c[0] == dpr:
        return c
    x, y, w, h = it.bbox
    x0, y0 = math.floor(x), math.floor(y)
    w, h = int(math.ceil(x + w - x0)) + 1, int(math.ceil(y + h - y0)) + 1
    if w <= 0 or h <= 0 or w * h * dpr * dpr > 2_500_000:
        return None
    settled = it.start + it.draw_time + 1.0
    imgs = []
    for parts in ("glow", "body"):
        img = QImage(int(math.ceil(w * dpr)), int(math.ceil(h * dpr)), QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.GlobalColor.transparent)
        ip = QPainter(img)
        ip.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        ip.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        ip.translate(-x0, -y0)
        _draw_item(ip, it, settled, 1.0, 1.0, 1.0, parts)
        ip.end()
        imgs.append(img)
    it.cache = (dpr, x0, y0, imgs[0], imgs[1])
    return it.cache


def render(p: QPainter, items, now: float, clip=None, cache: bool = True) -> None:
    """Draws every visible item (window-local coordinates)."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    for it in sorted(items, key=lambda o: _LAYER.get(o.kind, 1)):
        if clip is not None and not _intersects(it.bbox, clip):
            continue
        alpha = it.opacity(now)
        if alpha <= 0.002:
            continue
        k = it.progress(now)
        glow = 1.0 - 0.45 * it.pulse(now)
        if it.badge is not None:
            _badge_ring(p, it, now, alpha)
        c = _cached(p, it) if cache and now >= it.start + it.draw_time + 0.02 else None
        if c is None:
            _draw_item(p, it, now, alpha, k, glow)
            continue
        _dpr, x0, y0, gi, bi = c
        p.setOpacity(min(1.0, alpha * glow))
        p.drawImage(QPointF(x0, y0), gi)
        p.setOpacity(alpha)
        p.drawImage(QPointF(x0, y0), bi)
        p.setOpacity(1.0)


# ------------------------------------------------------------------ window
class _Window(QWidget):
    """The layer over ONE screen: a window spanning screens of different scale (a 150 % laptop beside a 100 %
    monitor) gets one scale for all of it, so marks landed off target or not at all (23/12). off = where the
    screen's corner is in the scene."""

    def __init__(self, ov: "Overlay", screen=None, off=(0.0, 0.0)):
        super().__init__(None)
        if screen is not None:
            self.setScreen(screen)
        piezas.floating(self, through=True)
        self.setWindowTitle("Artemis dibujo")
        self.ov = ov
        self.qscreen = screen
        self.off = off
        self.area = (off[0], off[1], 0.0, 0.0)  # this screen in scene coordinates (set by Overlay._place)

    def paintEvent(self, ev) -> None:  # noqa: N802
        p = QPainter(self)
        r = ev.rect()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(r, Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        with self.ov._lock:
            items = list(self.ov.scene.items)
        dx, dy = self.off
        p.translate(-dx, -dy)
        render(p, items, time.monotonic(), (r.x() + dx, r.y() + dy, r.width(), r.height()))
        p.end()


def _is_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def composited() -> bool:
    """False on X11 without a compositing manager (a bare X server, some Xfce/MATE setups): there, translucent
    pixels show black, so the layer is cut to the drawn pixels instead and draws without animation (GTK's
    overlay.py did the same). Windows, macOS, Wayland and composited X11 (Cinnamon): True.
    AURA_OVERLAY_FORCE_ALPHA=1: True (tests)."""
    if not sys.platform.startswith("linux") or QGuiApplication.platformName() != "xcb":
        return True
    if os.environ.get("AURA_OVERLAY_FORCE_ALPHA") == "1":
        return True
    try:  # GDK tracks the compositor (_NET_WM_CM_S0) on its own X connection; its events run in Qt's GLib loop
        import gi
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk
        scr = Gdk.Screen.get_default()
        return bool(scr is None or scr.is_composited())
    except (ImportError, ValueError):
        return True


class Overlay:
    """Thread-safe front: draw()/clear() may be called from any thread; the work runs on the interface thread."""

    def __init__(self):
        self._lock = threading.RLock()
        self.wins: list[_Window] = []  # one per screen, primary first
        self.scene: Scene | None = None
        self._timer: QTimer | None = None
        self._wake: QTimer | None = None
        self.composited = True

    # ---------------------------------------------------------- public API
    def draw(self, cmds) -> str:
        if isinstance(cmds, dict):
            cmds = [cmds]
        if not isinstance(cmds, (list, tuple)) or not cmds:
            return "No dibujé nada: hace falta una lista de formas."
        return self._in_main(self._draw, list(cmds))

    def clear(self, id=None) -> str:  # noqa: A002 - interface name
        return self._in_main(self._clear, id)

    def zonas(self) -> list[tuple[float, float, float, float]]:
        """The screen rectangles (x, y, w, h, logical px) of what is drawn now: the Drop keeps out of them, so its
        bubble never covers what she is pointing at. Any thread; cheap."""
        if self.scene is None:
            return []
        now = time.monotonic()
        ox, oy = self.scene.origin
        with self._lock:
            return [(o.bbox[0] + ox, o.bbox[1] + oy, o.bbox[2], o.bbox[3]) for o in self.scene.items
                    if (o.until > now or o.fixed) and o.bbox[2] > 0 and o.bbox[3] > 0]

    def ids(self) -> list[str]:
        if self.scene is None:
            return []
        now = time.monotonic()
        with self._lock:
            return sorted({o.id for o in self.scene.items if o.until > now})

    # ---------------------------------------------------------- threading
    def _in_main(self, fn, arg) -> str:
        if _is_main_thread():
            return fn(arg)
        box: dict = {}
        done = threading.Event()

        def run():
            try:
                box["r"] = fn(arg)
            except Exception as e:  # noqa: BLE001 - never kill the interface loop
                box["r"] = f"Error del dibujo: {e}"
            done.set()

        bucle.post(run)
        if done.wait(3.0):
            return box["r"]
        return "Dibujo en cola (la interfaz está ocupada)."

    # ---------------------------------------------------------- setup
    @property
    def win(self) -> "_Window | None":
        """The primary screen's layer (the one most drawings land on)."""
        return self.wins[0] if self.wins else None

    @staticmethod
    def _screens():
        if QGuiApplication.instance() is None:
            return []
        prim = QGuiApplication.primaryScreen()
        return [prim] + [s for s in QGuiApplication.screens() if s is not prim] if prim else []

    @classmethod
    def _monitors(cls):
        mons, natives = [], []
        for s in cls._screens():
            g = s.geometry()
            dpr = s.devicePixelRatio() or 1.0
            mons.append((g.x(), g.y(), g.width(), g.height()))
            natives.append(((g.x(), g.y(), round(g.width() * dpr), round(g.height() * dpr)), dpr))
        return mons or None, natives

    def _ensure(self) -> bool:
        if self.wins:
            return True
        mons, natives = self._monitors()
        if not mons:
            return False
        self.composited = composited()
        self.scene = Scene(mons, 1, static=not self.composited, natives=natives)
        self._timer = QTimer()
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self._wake = QTimer()
        self._wake.setSingleShot(True)
        self._wake.timeout.connect(self._woke)
        app = QGuiApplication.instance()
        for sig in (app.screenAdded, app.screenRemoved, app.primaryScreenChanged):
            sig.connect(lambda *_: self._regeometry())
        self._place()
        return True

    def _place(self):
        """One layer per screen, each exactly over its screen (its own scale)."""
        screens = self._screens()
        for w in self.wins[len(screens):]:
            w.hide()
            w.deleteLater()
        del self.wins[len(screens):]
        for i, s in enumerate(screens):
            m = self.scene.monitors[i]
            if i == len(self.wins):
                self.wins.append(_Window(self, s, (m[0], m[1])))
            w = self.wins[i]
            if w.qscreen is not s:
                w.qscreen = s
                w.setScreen(s)
            w.off, w.area = (m[0], m[1]), m
            w.setGeometry(s.geometry())

    def _regeometry(self):
        mons, natives = self._monitors()
        if not mons or self.scene is None:
            return
        with self._lock:
            self.scene.set_geometry(mons, 1, natives)
        self._place()
        for w in self.wins:
            if w.isVisible():
                w.update()

    @staticmethod
    def _rect_of(w: "_Window"):
        return w.area

    # ---------------------------------------------------------- work (interface thread)
    def _draw(self, cmds) -> str:
        if not self._ensure():
            return "No hay pantalla donde dibujar."
        now = time.monotonic()
        with self._lock:
            new, errors, dropped = self.scene.add(cmds, now)
        for o in dropped:
            self._damage(o)
        if new:
            self._kick()
        parts = []
        if new:
            names = ", ".join(f"{o.kind} [{o.id}]" for o in new)
            keep = any(o.fixed for o in new)
            secs = sorted({round(o.until - o.start - o.draw_time) for o in new if not o.fixed})
            life = (f"se borra{'n' if len(new) > 1 else ''} sola{'s' if len(new) > 1 else ''} en "
                    f"{'/'.join(str(s) for s in secs)} s" if secs else "")
            tail = "; ".join(t for t in (life, "las fijas quedan hasta borrar_dibujos" if keep else "") if t)
            parts.append(f"Dibujado: {names}" + (f" ({tail})." if tail else "."))
        if errors:
            parts.append("Ignorado " + "; ".join(errors) + ".")
        return " ".join(parts) or "No dibujé nada."

    def _clear(self, ident) -> str:
        if self.scene is None:
            return "No había dibujos."
        now = time.monotonic()
        with self._lock:
            hit = self.scene.clear(ident, now)
        if not hit:
            return f"No hay ningún dibujo con id «{ident}»." if ident is not None else "No había dibujos."
        self._kick()
        return f"Borrado{'s' if len(hit) > 1 else ''} {len(hit)} dibujo{'s' if len(hit) > 1 else ''}."

    def _damage(self, it: Item):
        x, y, w, h = it.damage
        for win in self.wins:
            if not _intersects((x, y, w, h), self._rect_of(win)):
                continue
            dx, dy = win.off
            win.update(QRect(int(math.floor(x - dx)), int(math.floor(y - dy)), int(math.ceil(w)) + 2,
                             int(math.ceil(h)) + 2))

    def _kick(self):
        """Something changed: show the layers of the screens something is drawn on, redraw, (re)start the clock."""
        self._wake.stop()
        if not self.composited:
            self._reshape()
        now = time.monotonic()
        with self._lock:
            boxes = [o.damage for o in self.scene.items if not o.gone(now)]
        for win in self.wins:
            if not any(_intersects(b, self._rect_of(win)) for b in boxes):
                continue
            if not win.isVisible():
                win.show()
                piezas.click_through(win, True)
            win.raise_()
        with self._lock:
            for o in self.scene.items:
                self._damage(o)
        if not self._timer.isActive():
            self._timer.start()

    def _hide_all(self) -> None:
        for win in self.wins:
            if win.isVisible():
                win.hide()

    def _reshape(self) -> None:
        """No compositor: each layer keeps only the drawn pixels (its mask), so nothing around them turns black."""
        now = time.monotonic() + 0.001
        with self._lock:
            items = [o for o in self.scene.items if not o.gone(now)]
        for win in self.wins:
            dx, dy, w, h = self._rect_of(win)
            img = QImage(max(1, int(w)), max(1, int(h)), QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.translate(-dx, -dy)
            render(p, items, now, cache=False)
            p.end()
            win.setMask(QRegion(QBitmap.fromImage(img.createAlphaMask())))

    def _tick(self) -> None:
        now = time.monotonic()
        with self._lock:
            items = self.scene.items
            dead = [o for o in items if o.gone(now)]
            if dead:
                self.scene.items = items = [o for o in items if not o.gone(now)]
            moving = [o for o in items if o.animating(now)]
        for o in dead + moving:
            self._damage(o)
        if not items:
            self._timer.stop()
            self._hide_all()
            return
        if dead and not self.composited:
            self._reshape()
        if moving:
            return
        self._timer.stop()  # static until the next fade-out: no frame clock, one wake-up
        nxt = min((o.until for o in items if o.until < INF), default=INF)
        if nxt < INF:
            self._wake.start(max(10, int((nxt - now) * 1000)))

    def _woke(self) -> None:
        if not self._timer.isActive():
            self._timer.start()


_instance: Overlay | None = None
_instance_lock = threading.Lock()


def get() -> Overlay:
    """The overlay singleton. Safe from any thread; the window is created on the interface thread on first draw."""
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = Overlay()
        return _instance


def draw(cmds) -> str:
    return get().draw(cmds)


def clear(id=None) -> str:  # noqa: A002
    return get().clear(id)
