"""Aura's drawing overlay (frente DIBUJO).

A full-screen, click-through, always-on-top RGBA window, separate from the
companion Drop, where Aura circles, boxes, highlights, points and annotates
things on screen.

Interface (PLAN.md, interfaz 2):

    import overlay
    ov = overlay.get()                 # singleton; the window is made in the GTK thread
    ov.draw([{"forma": "circulo", "x": 100, "y": 200, "w": 120, "h": 32, "texto": "Aquí"}])  -> str
    ov.clear()                         # everything;  ov.clear("boton") -> only that id

Each cmd: {"forma": "circulo|rect|resaltar|flecha|etiqueta|paso|nota|linea",
           "x","y","w","h" (screen px, as xdotool/AT-SPI give them) or "desde":[x,y],"hasta":[x,y],
           "texto", "color", "id", "fijo": bool, "segundos": float, "n": int}

Screen px are device pixels; they are divided by the GDK scale factor (HiDPI)
and made relative to the bounding box of all monitors.

Cost: the window is hidden when nothing is drawn (no timer, 0 CPU). While
something draws, pulses or fades it redraws at 30 fps, and only the damaged
rectangles of the drawings. Between animations (a drawing just waiting for its
fade-out) no timer runs either: a one-shot wake-up is scheduled instead.
"""

from __future__ import annotations

import math
import os
import threading
import time
import unicodedata

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

import gtk_safe  # noqa: E402

try:  # keep the same type as the rest of the UI
    from theme import SANS as _THEME_SANS  # noqa: E402
except Exception:  # pragma: no cover
    _THEME_SANS = ""
SANS = _THEME_SANS or "Inter, Cantarell, Noto Sans, Ubuntu, sans-serif"

# ------------------------------------------------------------------ constants
FRAME_MS = 33  # 30 fps while animating
LIFE = 6.0  # default seconds a drawing stays (after it is drawn)
FADE_IN, FADE_OUT, CLEAR_FADE = 0.15, 0.8, 0.35
DRAW_TIME, ARROW_TIME, POP_TIME = 0.4, 0.35, 0.3
PULSE_HZ, PULSE_FOR = 1.2, 4.0  # gentle glow pulse after the stroke, then it settles
STAGGER, MAX_STAGGER = 0.12, 0.9  # cmds of one call draw one after another
MAX_ON_SCREEN, MAX_FIXED = 24, 8
MAX_LABEL, MAX_NOTE = 120, 600
PAD = 6  # rect/circle padding around the target

INF = float("inf")


def _hex(h: str) -> tuple[float, float, float, float]:
    h = h.lstrip("#")
    if len(h) in (3, 4):
        h = "".join(c * 2 for c in h)
    a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a


AZUL, DEEP, INK, INK2 = _hex("#3AA8F5"), _hex("#1B7FD6"), _hex("#14324F"), _hex("#4F6B86")
AMBAR = _hex("#F5B400")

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


def _rr(cr, x, y, w, h, r) -> None:
    """Rounded rectangle path."""
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


_SCRATCH = cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 4)


def _flatten(build) -> list[tuple[float, float]]:
    """Points of a single cairo sub-path, flattened (for partial stroke drawing)."""
    cr = cairo.Context(_SCRATCH)
    cr.set_tolerance(0.15)
    build(cr)
    pts: list[tuple[float, float]] = []
    for kind, p in cr.copy_path_flat():
        if kind in (cairo.PATH_MOVE_TO, cairo.PATH_LINE_TO):
            pts.append((p[0], p[1]))
        elif kind == cairo.PATH_CLOSE_PATH and pts:
            pts.append(pts[0])
    return pts


class Poly:
    """A polyline that can be traced up to a fraction of its length."""

    __slots__ = ("pts", "cum", "length")

    def __init__(self, pts):
        self.pts = pts
        cum = [0.0]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            cum.append(cum[-1] + math.hypot(x1 - x0, y1 - y0))
        self.cum, self.length = cum, cum[-1]

    def trace(self, cr, k: float = 1.0, trim: float = 0.0) -> None:
        lim = max(0.0, self.length - trim) * _clamp(k, 0.0, 1.0)
        pts, cum = self.pts, self.cum
        cr.move_to(*pts[0])
        for i in range(1, len(pts)):
            if cum[i] >= lim:
                seg = cum[i] - cum[i - 1]
                u = (lim - cum[i - 1]) / seg if seg > 0 else 1.0
                (x0, y0), (x1, y1) = pts[i - 1], pts[i]
                cr.line_to(x0 + (x1 - x0) * u, y0 + (y1 - y0) * u)
                return
            cr.line_to(*pts[i])

    def bbox(self):
        xs = [p[0] for p in self.pts]
        ys = [p[1] for p in self.pts]
        return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def _font(px: float, weight=Pango.Weight.NORMAL) -> Pango.FontDescription:
    fd = Pango.FontDescription()
    fd.set_family(SANS)
    fd.set_absolute_size(px * Pango.SCALE)
    fd.set_weight(weight)
    return fd


def _layout(text: str, px: float, weight=Pango.Weight.NORMAL, width: float = -1, max_lines: int = 1):
    cr = cairo.Context(_SCRATCH)
    lay = PangoCairo.create_layout(cr)
    lay.set_font_description(_font(px, weight))
    if width > 0:
        lay.set_width(int(width * Pango.SCALE))
        lay.set_wrap(Pango.WrapMode.WORD_CHAR)
    lay.set_height(-max_lines)
    lay.set_ellipsize(Pango.EllipsizeMode.END)
    lay.set_text(text, -1)
    return lay


def _size(lay) -> tuple[float, float]:
    _ink, log = lay.get_pixel_extents()
    return float(log.width), float(log.height)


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
        self.trim = 0.0  # arrow: the shaft stops under the head
        self.head = None  # arrow: (tip, angle, size)
        self.fill = None  # resaltar: (x, y, w, h, r)
        self.badge = None  # paso: (cx, cy, n, layout)
        self.label = None  # pill: (rect, layout)
        self.card = None  # nota: dict
        self.connector = None  # nota: (from, to)
        self.bbox = (0.0, 0.0, 0.0, 0.0)
        self.cache = None  # (surface kind, x, y, glow surface, body surface) once drawn

    # -- timing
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
        """0..1 (0 = settled); a soft breathing for a few seconds after the stroke."""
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
    """Drawings and their layout, independent of any window (so it can be
    rendered to a PNG for tests)."""

    def __init__(self, monitors, scale: int = 1, static: bool = False):
        self.static = static
        self.items: list[Item] = []
        self.seq = 0
        self.set_geometry(monitors, scale)

    def set_geometry(self, monitors, scale: int) -> None:
        """monitors: [(x, y, w, h)] logical px, first = primary."""
        self.scale = max(1, int(scale or 1))
        x0 = min(m[0] for m in monitors)
        y0 = min(m[1] for m in monitors)
        x1 = max(m[0] + m[2] for m in monitors)
        y1 = max(m[1] + m[3] for m in monitors)
        self.origin = (x0, y0)
        self.size = (x1 - x0, y1 - y0)
        self.monitors = [(m[0] - x0, m[1] - y0, m[2], m[3]) for m in monitors]

    # -- coordinates
    def pt(self, x, y) -> tuple[float, float]:
        return float(x) / self.scale - self.origin[0], float(y) / self.scale - self.origin[1]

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
        """Top-left of a w x h box next to `box`, the first side with room."""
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

    # -- commands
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
        """(rect or None, point or None) in local px."""
        x, y = self._num(cmd, "x"), self._num(cmd, "y")
        w, h = self._num(cmd, "w"), self._num(cmd, "h")
        if x is None or y is None:
            return None, None
        if w is not None and h is not None and w > 0 and h > 0:
            px, py = self.pt(x, y)
            return (px, py, w / self.scale, h / self.scale), None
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
        default = AMBAR if kind == "resaltar" else AZUL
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

    # -- per-shape geometry
    def _need_rect(self, cmd, kind):
        rect, point = self._target(cmd)
        if rect is None and point is not None:
            r = self._num(cmd, "r") or 0
            side = max(2 * r / self.scale, 28.0) if r else 44.0
            rect = (point[0] - side / 2, point[1] - side / 2, side, side)
        if rect is None:
            raise ValueError(f"{kind} necesita x, y, w, h")
        return rect

    def _attach_label(self, it: Item, box, side_order=("right", "left", "below", "above"), at=None):
        if not it.text:
            return
        lay = _layout(it.text, 13.5, Pango.Weight.SEMIBOLD, width=300, max_lines=1)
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
        # Hand-drawn: start a bit left of the top, go round and overshoot,
        # the radius opening slightly so the end passes outside the start.
        a0, sweep, n = -0.62 * math.pi, 2 * math.pi + 0.30, 220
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

        def build(cr):  # clockwise from the top-left, like a hand would
            cr.move_to(x + r, y)
            cr.line_to(x + w - r, y)
            cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
            cr.line_to(x + w, y + h - r)
            cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
            cr.line_to(x + r, y + h)
            cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
            cr.line_to(x, y + r)
            cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)

        it.poly = Poly(_flatten(build))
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
                b = None  # resolved below against the rect
            elif point is not None:
                b = point
            else:
                raise ValueError("flecha necesita hasta (o x, y[, w, h])")
        if a is None or (b is None and rect is not None):
            # Come from the side with more room: towards the monitor's centre.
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

        def build(cr):
            cr.move_to(*a)
            cr.curve_to(a[0] + 2 / 3 * (c[0] - a[0]), a[1] + 2 / 3 * (c[1] - a[1]),
                        b[0] + 2 / 3 * (c[0] - b[0]), b[1] + 2 / 3 * (c[1] - b[1]), b[0], b[1])

        it.poly = Poly(_flatten(build))
        size = 11 + it.width * 1.6
        it.head = (b, math.atan2(b[1] - c[1], b[0] - c[0]), size)
        it.trim = size * 0.55
        bb = it.poly.bbox()
        if it.text:
            lay = _layout(it.text, 13.5, Pango.Weight.SEMIBOLD, width=300)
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
        lay = _layout(str(n), 13.5, Pango.Weight.BOLD)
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
        body = _layout(it.text, 13.5, Pango.Weight.NORMAL, width=text_w, max_lines=14)
        head = _layout("Aura", 11.5, Pango.Weight.SEMIBOLD)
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

    # -- bookkeeping
    def add(self, cmds: list, now: float):
        """Builds the cmds; returns (new items, errors). Replaces same ids,
        enforces the limits. Removed items come back in `dropped`."""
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
        # limits: 8 fixed, 24 on screen (oldest go first)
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
    """Where the segment from the rect's centre toward a point leaves the rect."""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return cx, cy
    t = min((w / 2) / abs(dx) if abs(dx) > 1e-6 else INF, (h / 2) / abs(dy) if abs(dy) > 1e-6 else INF)
    return cx + dx * t, cy + dy * t


# ------------------------------------------------------------------ rendering
SHADOW = (0.02, 0.08, 0.16)


def _shadow(cr, x, y, w, h, r, alpha, layers=((14, 0.05, 6), (8, 0.07, 4), (3, 0.10, 2))):
    for spread, a, dy in layers:
        _rr(cr, x - spread / 2, y - spread / 2 + dy, w + spread, h + spread, r + spread / 2)
        cr.set_source_rgba(*SHADOW, a * alpha)
        cr.fill()


def _ink(cr, poly: Poly, k: float, color, width: float, alpha: float, glow: float, trim: float = 0.0,
         parts: str = "all"):
    """Soft glow (wide, low alpha), a faint dark halo (reads on light
    backgrounds), the crisp stroke, then a thin light core."""
    r, g, b, ca = color
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    if parts != "body":
        for extra, a in ((14, 0.06), (8, 0.11), (4, 0.20)):
            poly.trace(cr, k, trim)
            cr.set_source_rgba(r, g, b, a * alpha * glow * ca)
            cr.set_line_width(width + extra)
            cr.stroke()
    if parts == "glow":
        return
    poly.trace(cr, k, trim)
    cr.set_source_rgba(*SHADOW, 0.26 * alpha * ca)
    cr.set_line_width(width + 2.2)
    cr.stroke()
    poly.trace(cr, k, trim)
    cr.set_source_rgba(r, g, b, alpha * ca)
    cr.set_line_width(width)
    cr.stroke()
    if _lum(color) < 0.85 and width >= 2.5:
        poly.trace(cr, k, trim)
        hi = _mix(color, (1, 1, 1), 0.55)
        cr.set_source_rgba(hi[0], hi[1], hi[2], 0.55 * alpha * ca)
        cr.set_line_width(max(0.8, width * 0.28))
        cr.stroke()


def _head_path(cr, tip, ang, size, s=1.0):
    size *= s
    spread = math.pi / 7.2
    lx, ly = tip[0] - math.cos(ang - spread) * size, tip[1] - math.sin(ang - spread) * size
    rx, ry = tip[0] - math.cos(ang + spread) * size, tip[1] - math.sin(ang + spread) * size
    nx, ny = tip[0] - math.cos(ang) * size * 0.72, tip[1] - math.sin(ang) * size * 0.72
    cr.move_to(*tip)
    cr.line_to(lx, ly)
    cr.line_to(nx, ny)
    cr.line_to(rx, ry)
    cr.close_path()


def _pill_colors(color):
    if color[:3] == AZUL[:3]:
        return _mix(AZUL, DEEP, 0.25), DEEP
    return _mix(color, (1, 1, 1), 0.06), _mix(color, (0, 0, 0), 0.18)


def _pill(cr, rect, lay, color, alpha, rise=0.0):
    x, y, w, h = rect
    y += rise
    r = h / 2
    _shadow(cr, x, y, w, h, r, alpha, ((12, 0.05, 5), (6, 0.08, 3), (2, 0.12, 1.5)))
    top, bot = _pill_colors(color)
    g = cairo.LinearGradient(0, y, 0, y + h)
    g.add_color_stop_rgba(0, *top[:3], alpha)
    g.add_color_stop_rgba(1, *bot[:3], alpha)
    _rr(cr, x, y, w, h, r)
    cr.set_source(g)
    cr.fill_preserve()
    cr.set_line_width(1)
    cr.set_source_rgba(1, 1, 1, 0.42 * alpha)
    cr.stroke()
    # a soft top sheen
    _rr(cr, x + 1.5, y + 1.5, w - 3, h / 2 - 1, r - 1.5)
    sh = cairo.LinearGradient(0, y, 0, y + h / 2)
    sh.add_color_stop_rgba(0, 1, 1, 1, 0.20 * alpha)
    sh.add_color_stop_rgba(1, 1, 1, 1, 0.0)
    cr.set_source(sh)
    cr.fill()
    dark_text = _lum(_mix(top, bot, 0.5)) > 0.62
    tw, th = _size(lay)
    tx, ty = x + (w - tw) / 2, y + (h - th) / 2
    PangoCairo.update_layout(cr, lay)
    if not dark_text:
        cr.move_to(tx, ty + 1)
        cr.set_source_rgba(*SHADOW, 0.28 * alpha)
        PangoCairo.show_layout(cr, lay)
    cr.move_to(tx, ty)
    cr.set_source_rgba(*(INK[:3] if dark_text else (1, 1, 1)), alpha)
    PangoCairo.show_layout(cr, lay)


def _badge_ring(cr, it: Item, now: float, alpha: float):
    """A soft ring breathing out of the badge while it pulses."""
    pulse = it.pulse(now)
    if pulse > 0:
        cx, cy = it.badge[0], it.badge[1]
        cr.arc(cx, cy, 13 + 3 + 5 * pulse, 0, 2 * math.pi)
        cr.set_source_rgba(*it.color[:3], 0.22 * (1 - pulse) * alpha)
        cr.set_line_width(2)
        cr.stroke()


def _badge(cr, it: Item, now: float, alpha: float):
    cx, cy, _n, lay = it.badge
    u = 1.0 if it.draw_time <= 0 else _clamp((now - it.start) / it.draw_time, 0, 1)
    s = 0.6 + 0.48 * u / 0.7 if u < 0.7 else 1.08 - 0.08 * (u - 0.7) / 0.3
    d = 26.0 * s
    for spread, a, dy in ((10, 0.06, 4), (5, 0.10, 2.5), (2, 0.14, 1.2)):
        cr.arc(cx, cy + dy, d / 2 + spread / 2, 0, 2 * math.pi)
        cr.set_source_rgba(*SHADOW, a * alpha)
        cr.fill()
    top, bot = _pill_colors(it.color)
    g = cairo.LinearGradient(0, cy - d / 2, 0, cy + d / 2)
    g.add_color_stop_rgba(0, *_mix(top, (1, 1, 1), 0.08)[:3], alpha)
    g.add_color_stop_rgba(1, *bot[:3], alpha)
    cr.arc(cx, cy, d / 2, 0, 2 * math.pi)
    cr.set_source(g)
    cr.fill_preserve()
    cr.set_source_rgba(1, 1, 1, 0.95 * alpha)
    cr.set_line_width(2)
    cr.stroke()
    dark_text = _lum(_mix(top, bot, 0.5)) > 0.62
    cr.save()
    cr.translate(cx, cy)
    cr.scale(s, s)
    PangoCairo.update_layout(cr, lay)
    ink, _log = lay.get_pixel_extents()
    cr.move_to(-ink.x - ink.width / 2, -ink.y - ink.height / 2)
    cr.set_source_rgba(*(INK[:3] if dark_text else (1, 1, 1)), alpha)
    PangoCairo.show_layout(cr, lay)
    cr.restore()


def _card(cr, it: Item, now: float, alpha: float):
    c = it.card
    x, y, w, h = c["rect"]
    u = 1.0 if it.draw_time <= 0 else _ease_out((now - it.start) / it.draw_time)
    s = 0.96 + 0.04 * u
    cr.save()
    cr.translate(x, y + 6 * (1 - u))
    cr.scale(s, s)
    r = 14.0
    _shadow(cr, 0, 0, w, h, r, alpha, ((26, 0.035, 12), (14, 0.05, 7), (6, 0.07, 3), (2, 0.10, 1)))
    g = cairo.LinearGradient(0, 0, 0, h)
    g.add_color_stop_rgba(0, 1, 1, 1, 0.97 * alpha)
    g.add_color_stop_rgba(1, 0.95, 0.975, 1.0, 0.95 * alpha)
    _rr(cr, 0, 0, w, h, r)
    cr.set_source(g)
    cr.fill_preserve()
    cr.set_line_width(1)
    cr.set_source_rgba(0.106, 0.31, 0.5, 0.16 * alpha)
    cr.stroke()
    _rr(cr, 1, 1, w - 2, h - 2, r - 1)
    cr.set_source_rgba(1, 1, 1, 0.7 * alpha)
    cr.stroke()
    # accent bar
    _rr(cr, 6, 12, 3, h - 24, 1.5)
    cr.set_source_rgba(*it.color[:3], alpha)
    cr.fill()
    # header: dot + "Aura"
    hh = c["hh"]
    cr.arc(20.5, 13 + hh / 2, 3.5, 0, 2 * math.pi)
    cr.set_source_rgba(*it.color[:3], alpha)
    cr.fill()
    cr.arc(20.5, 13 + hh / 2, 6, 0, 2 * math.pi)
    cr.set_source_rgba(*it.color[:3], 0.22 * alpha)
    cr.fill()
    PangoCairo.update_layout(cr, c["head"])
    cr.move_to(30, 13)
    cr.set_source_rgba(*INK2[:3], alpha)
    PangoCairo.show_layout(cr, c["head"])
    PangoCairo.update_layout(cr, c["body"])
    cr.move_to(17, 13 + hh + 5)
    cr.set_source_rgba(*INK[:3], alpha)
    PangoCairo.show_layout(cr, c["body"])
    cr.restore()


def _connector(cr, it: Item, alpha: float):
    (ax, ay), (bx, by) = it.connector
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_dash([4, 5])
    cr.move_to(ax, ay)
    cr.line_to(bx, by)
    cr.set_line_width(1.6)
    cr.set_source_rgba(*it.color[:3], 0.85 * alpha)
    cr.stroke()
    cr.set_dash([])
    cr.arc(bx, by, 3.2, 0, 2 * math.pi)
    cr.set_source_rgba(*it.color[:3], alpha)
    cr.fill_preserve()
    cr.set_line_width(1.2)
    cr.set_source_rgba(1, 1, 1, 0.9 * alpha)
    cr.stroke()


_LAYER = {"resaltar": 0, "rect": 1, "circulo": 1, "linea": 1, "flecha": 2, "paso": 3, "etiqueta": 4, "nota": 5}


def _intersects(a, b) -> bool:
    return not (a[0] + a[2] < b[0] or b[0] + b[2] < a[0] or a[1] + a[3] < b[1] or b[1] + b[3] < a[1])


def _draw_item(cr, it: Item, now: float, alpha: float, k: float, glow: float, parts: str = "all") -> None:
    """parts: "glow" (the soft, pulsing layer), "body" (everything else) or "all"."""
    g_on, b_on = parts != "body", parts != "glow"
    if it.kind == "resaltar":
        x, y, w, h, r = it.fill
        if g_on:
            _rr(cr, x - 3, y - 3, w + 6, h + 6, r + 3)
            cr.set_source_rgba(*it.color[:3], 0.07 * alpha * glow * min(1, k * 1.5))
            cr.fill()
        if b_on:
            _rr(cr, x, y, w, h, r)
            cr.set_source_rgba(*it.color[:3], 0.17 * alpha * min(1, k * 1.5))
            cr.fill()
        _ink(cr, it.poly, k, it.color, it.width, alpha * 0.95, glow * 0.8, parts=parts)
    elif it.poly is not None:
        _ink(cr, it.poly, k, it.color, it.width, alpha, glow, it.trim, parts=parts)
        if it.head is not None and k > 0.8:
            tip, ang, size = it.head
            hk = _clamp((k - 0.8) / 0.2, 0, 1)
            s = 0.6 + 0.4 * _ease_out(hk)
            a = alpha * hk
            if g_on:
                _head_path(cr, tip, ang, size + 5, s)
                cr.set_source_rgba(*it.color[:3], 0.16 * a * glow)
                cr.set_line_width(5)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                cr.stroke()
            if b_on:
                _head_path(cr, tip, ang, size, s)
                cr.set_source_rgba(*SHADOW, 0.28 * a)
                cr.set_line_width(2.4)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                cr.stroke_preserve()
                cr.set_source_rgba(*it.color[:3], a)
                cr.fill()
    elif it.badge is not None and b_on:
        _badge(cr, it, now, alpha)
    if not b_on:
        return
    if it.connector is not None:
        _connector(cr, it, alpha * _clamp(k, 0, 1))
    if it.card is not None:
        _card(cr, it, now, alpha)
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
            _pill(cr, rect, lay, pc, la, rise)


def _cached(cr, it: Item, now: float):
    """Two surfaces (glow, body) of a drawing that has finished drawing, so
    pulse and fade frames are two blits instead of re-stroking everything."""
    target = cr.get_target()
    key = (type(target), target.get_device_scale())
    c = it.cache
    if c is not None and c[0] == key:
        return c
    x, y, w, h = it.bbox
    x0, y0 = math.floor(x), math.floor(y)
    w, h = int(math.ceil(x + w - x0)) + 1, int(math.ceil(y + h - y0)) + 1
    if w <= 0 or h <= 0 or w * h > 2_500_000:
        return None
    settled = it.start + it.draw_time + 1.0
    surfs = []
    for parts in ("glow", "body"):
        sf = target.create_similar(cairo.CONTENT_COLOR_ALPHA, w, h)
        scr = cairo.Context(sf)
        scr.translate(-x0, -y0)
        _draw_item(scr, it, settled, 1.0, 1.0, 1.0, parts)
        surfs.append(sf)
    it.cache = (key, x0, y0, surfs[0], surfs[1])
    return it.cache


def render(cr, items, now: float, clip=None, cache: bool = True) -> None:
    """Draws every visible item (window-local coordinates)."""
    for it in sorted(items, key=lambda o: _LAYER.get(o.kind, 1)):
        if clip is not None and not _intersects(it.bbox, clip):
            continue
        alpha = it.opacity(now)
        if alpha <= 0.002:
            continue
        k = it.progress(now)
        glow = 1.0 - 0.45 * it.pulse(now)
        if it.badge is not None:
            _badge_ring(cr, it, now, alpha)
        c = _cached(cr, it, now) if cache and now >= it.start + it.draw_time + 0.02 else None
        if c is None:
            _draw_item(cr, it, now, alpha, k, glow)
            continue
        _t, x0, y0, gs, bs = c
        cr.set_source_surface(gs, x0, y0)
        cr.paint_with_alpha(min(1.0, alpha * glow))
        cr.set_source_surface(bs, x0, y0)
        cr.paint_with_alpha(alpha)


# ------------------------------------------------------------------ window
class _Window(Gtk.Window):
    def __init__(self, ov: "Overlay"):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.ov = ov
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_title("Aura dibujo")
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None:
            self.set_visual(visual)
        self.connect("draw", self._on_draw)
        self.connect("realize", lambda *_: self.click_through())

    def click_through(self) -> None:
        if self.get_window() is not None:
            self.input_shape_combine_region(cairo.Region())

    def _on_draw(self, _w, cr) -> bool:
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        x0, y0, x1, y1 = cr.clip_extents()
        with self.ov._lock:
            items = list(self.ov.scene.items)
        render(cr, items, time.monotonic(), (x0, y0, x1 - x0, y1 - y0))
        return True


def _is_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


class Overlay:
    """Thread-safe front: draw()/clear() may be called from any thread; the
    work runs in the GTK main loop."""

    def __init__(self):
        self._lock = threading.RLock()
        self.win: _Window | None = None
        self.scene: Scene | None = None
        self._timer = 0
        self._wake = 0
        self.composited = True
        self.force_alpha = os.environ.get("AURA_OVERLAY_FORCE_ALPHA") == "1"  # tests on a bare X server

    # ---------------------------------------------------------- public API
    def draw(self, cmds) -> str:
        if isinstance(cmds, dict):
            cmds = [cmds]
        if not isinstance(cmds, (list, tuple)) or not cmds:
            return "No dibujé nada: hace falta una lista de formas."
        return self._in_main(self._draw, list(cmds))

    def clear(self, id=None) -> str:  # noqa: A002 - interface name
        return self._in_main(self._clear, id)

    def ids(self) -> list[str]:
        """Ids of the drawings on screen now."""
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
            except Exception as e:  # never kill the GTK loop
                box["r"] = f"Error del dibujo: {e}"
            done.set()
            return False

        GLib.idle_add(run)
        if done.wait(3.0):
            return box["r"]
        return "Dibujo en cola (la interfaz está ocupada)."

    # ---------------------------------------------------------- setup
    def _ensure(self) -> bool:
        if self.win is not None:
            return True
        display = Gdk.Display.get_default()
        if display is None:
            return False
        mons, scale = self._monitors(display)
        self.scene = Scene(mons, scale)
        self.win = _Window(self)
        screen = self.win.get_screen()
        self._update_composited(screen)
        screen.connect("monitors-changed", lambda *_: self._regeometry())
        screen.connect("composited-changed", lambda s: self._update_composited(s))
        self._place()
        return True

    @staticmethod
    def _monitors(display):
        mons, scale = [], 1
        n = display.get_n_monitors()
        prim = display.get_primary_monitor()
        for i in range(n):
            m = display.get_monitor(i)
            g = m.get_geometry()
            scale = max(scale, m.get_scale_factor())
            rect = (g.x, g.y, g.width, g.height)
            if prim is not None and m == prim:
                mons.insert(0, rect)
            else:
                mons.append(rect)
        if not mons:
            s = display.get_default_screen()
            mons = [(0, 0, s.get_width(), s.get_height())]
        return mons, scale

    def _place(self):
        ox, oy = self.scene.origin
        w, h = self.scene.size
        self.win.set_default_size(w, h)
        self.win.resize(w, h)
        self.win.move(ox, oy)

    def _regeometry(self):
        display = Gdk.Display.get_default()
        if display is None or self.scene is None:
            return
        mons, scale = self._monitors(display)
        with self._lock:
            self.scene.set_geometry(mons, scale)
        self._place()
        if self.win.get_visible():
            self.win.queue_draw()

    def _update_composited(self, screen):
        self.composited = self.force_alpha or (screen.is_composited() and screen.get_rgba_visual() is not None)
        if self.scene is not None:
            self.scene.static = not self.composited

    # ---------------------------------------------------------- work (GTK thread)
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
        if self.win is None:
            return
        x, y, w, h = it.damage
        self.win.queue_draw_area(int(math.floor(x)), int(math.floor(y)), int(math.ceil(w)) + 2,
                                 int(math.ceil(h)) + 2)

    def _kick(self):
        """Something changed: show, redraw and (re)start the frame clock."""
        self._wake = gtk_safe.source_remove(self._wake)
        if not self.win.get_visible():
            self.win.show()
            self.win.click_through()
            gw = self.win.get_window()
            if gw is not None:
                gw.raise_()
        if not self.composited:
            self._reshape()
        with self._lock:
            for o in self.scene.items:
                self._damage(o)
        if not self._timer:
            self._timer = GLib.timeout_add(FRAME_MS, self._tick)

    def _tick(self) -> bool:
        now = time.monotonic()
        with self._lock:
            items = self.scene.items
            dead = [o for o in items if o.gone(now)]
            if dead:
                self.scene.items = items = [o for o in items if not o.gone(now)]
            moving = [o for o in items if o.animating(now)]
        for o in dead + moving:
            self._damage(o)
        if dead and not self.composited:
            self._reshape()
        if not items:
            self._timer = 0
            self.win.hide()
            return False
        if moving:
            return True
        # Static until the next fade-out: no frame clock, one wake-up.
        self._timer = 0
        nxt = min((o.until for o in items if o.until < INF), default=INF)
        if nxt < INF:
            ms = max(10, int((nxt - now) * 1000))
            self._wake = GLib.timeout_add(ms, self._woke)
        return False

    def _woke(self) -> bool:
        self._wake = 0
        if not self._timer:
            self._timer = GLib.timeout_add(FRAME_MS, self._tick)
        return False

    def _reshape(self):
        """No compositor: alpha would show black, so cut the window to the
        drawn pixels (no animation in this mode)."""
        w, h = self.scene.size
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, w), max(1, h))
        cr = cairo.Context(surf)
        with self._lock:
            items = list(self.scene.items)
        render(cr, [o for o in items if not o.gone(time.monotonic())], time.monotonic() + 0.001, cache=False)
        surf.flush()
        region = Gdk.cairo_region_create_from_surface(surf)
        self.win.shape_combine_region(region)


_instance: Overlay | None = None
_instance_lock = threading.Lock()


def get() -> Overlay:
    """The overlay singleton. Safe from any thread; the window itself is
    created lazily in the GTK main thread on the first draw."""
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = Overlay()
        return _instance


def draw(cmds) -> str:
    return get().draw(cmds)


def clear(id=None) -> str:  # noqa: A002
    return get().clear(id)
