"""Aura's drawing layer: the marks she puts over the screen to show things.

<<<<<<< nuestro
A full-screen, click-through, always-on-top RGBA window, separate from the
companion Drop, where Aura circles, boxes, highlights, points and annotates
things on screen.

Interface (PLAN.md, interfaz 2):
=======
One transparent window spans every monitor, stays above everything and lets the
mouse through. On it Aura circles, boxes, highlights, numbers, points at and
annotates whatever she is talking about. desktop.py drives it from the
`senalar`, `dibujar` and `borrar_dibujos` tools.
>>>>>>> linux

    import overlay
    overlay.get().draw([{"forma": "circulo", "x": 100, "y": 200, "w": 120, "h": 32, "texto": "Aquí"}])  -> str
    overlay.get().clear()        # every mark;  .clear("boton") only the marks with that id
    overlay.get().ids()          # ids still on screen

A command is a dict:
    forma        circulo | rect | resaltar | flecha | etiqueta | paso | nota | linea (English and synonyms too)
    x, y, w, h   the target box in device pixels, as xdotool / AT-SPI report it (x, y alone: a point)
    desde, hasta [x, y] ends of an arrow or a line
    texto, color, id         text; colour name, "#hex" or [r, g, b]; the same id replaces the old mark
    fijo, segundos, n, grosor stay until cleared; seconds on screen (6); step number; stroke width

Device pixels are divided by the HiDPI scale and taken relative to the top-left
corner of all monitors together. draw() and clear() may be called from any
thread: the work itself always runs in the GTK main loop.

Cost: with no marks the window is hidden and no timer runs. The 30 fps clock
only ticks while a mark is being traced, breathing or fading, and it repaints
only the boxes of those marks; a mark that has settled is painted from two
cached bitmaps, and one that just waits for its fade-out sets a single alarm.
Without a compositor nothing animates and the window is cut to the marks' shape.
"""

from __future__ import annotations

import bisect
import itertools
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

try:  # the same typeface as the rest of Aura
    import theme as _theme  # noqa: E402

    FONT = getattr(_theme, "SANS", "") or ""
except Exception:  # pragma: no cover  (theme is optional here)
    FONT = ""
FONT = FONT or "Inter, Cantarell, Noto Sans, Ubuntu, sans-serif"

# ------------------------------------------------------------------ timing and limits (seconds, pixels)
TICK_MS = 33                      # frame clock while something moves
STAY = 6.0                        # default time on screen once traced
APPEAR, VANISH, VANISH_ON_CLEAR = 0.15, 0.8, 0.35
TRACE = {"flecha": 0.35, "etiqueta": 0.3, "nota": 0.3, "paso": 0.3}   # the rest: 0.4
TRACE_OTHER = 0.4
BREATH_HZ, BREATH_FOR = 1.2, 4.0  # the glow breathes for a while after tracing
CASCADE, CASCADE_MAX = 0.12, 0.9  # delay between the marks of one call
MAX_MARKS, MAX_PINNED = 24, 8
LABEL_CHARS, NOTE_CHARS = 120, 600
MARGIN = 6                        # air between a target and the outline around it
STEP_D = 26.0                     # step badge diameter
NEVER = math.inf
SIDES = ("right", "left", "below", "above")


# ------------------------------------------------------------------ colours
def _rgba(code: str) -> tuple[float, float, float, float]:
    digits = code.lstrip("#")
    if len(digits) in (3, 4):
        digits = "".join(ch + ch for ch in digits)
    chans = [int(digits[i:i + 2], 16) / 255 for i in range(0, len(digits), 2)]
    return chans[0], chans[1], chans[2], chans[3] if len(chans) > 3 else 1.0


SKY, DEEP = _rgba("#3AA8F5"), _rgba("#1B7FD6")
INK, INK_SOFT = _rgba("#14324F"), _rgba("#4F6B86")
AMBER = _rgba("#F5B400")
SHADE = (0.02, 0.08, 0.16)        # the tint of every shadow and halo

_PALETTE = {
    "#3AA8F5": "azul blue acento",
    "#8FD3FF": "celeste cielo cyan cian",
    "#7CC4FA": "claro sky azulclaro",
    "#1B7FD6": "oscuro marino azuloscuro navy",
    "#FFFFFF": "blanco white",
    "#F5B400": "ambar amber amarillo yellow dorado",
    "#FF8A3D": "naranja orange",
    "#F0506E": "rojo red",
    "#22B07D": "verde green",
    "#8B5CF6": "morado violeta purple",
    "#A78BFA": "lila",
    "#EC4899": "rosa pink",
    "#8CA3B9": "gris gray grey",
    "#14324F": "negro black",
}
NAMED = {name: code for code, names in _PALETTE.items() for name in names.split()}

_ALIASES = {
    "circulo": "circulo circle ellipse elipse ovalo",
    "rect": "rect rectangulo caja box recuadro marco",
    "resaltar": "resaltar resaltado highlight subrayado",
    "flecha": "flecha arrow",
    "etiqueta": "etiqueta label pildora texto",
    "paso": "paso step badge numero",
    "nota": "nota tarjeta card callout",
    "linea": "linea line subrayar",
}
SHAPE_OF = {alias: kind for kind, names in _ALIASES.items() for alias in names.split()}


def _key(word) -> str:
    """Lower-case ASCII without accents, spaces, dashes or underscores."""
    flat = unicodedata.normalize("NFKD", str(word or "")).encode("ascii", "ignore").decode()
    return "".join(ch for ch in flat.strip().lower() if ch not in " _-")


def to_rgba(value, fallback):
    """A colour given as a name, "#hex" or a 3/4-number list (0-1 or 0-255)."""
    if value in (None, ""):
        return fallback
    if isinstance(value, (list, tuple)):
        if len(value) not in (3, 4):
            return fallback
        nums = [float(v) for v in value]
        if max(nums[:3]) > 1:
            nums[:3] = [v / 255 for v in nums[:3]]
        return tuple(nums) if len(nums) == 4 else (*nums, 1.0)
    text = str(value).strip()
    if text.startswith("#"):
        try:
            return _rgba(text) if len(text) in (4, 5, 7, 9) else fallback
        except ValueError:
            return fallback
    code = NAMED.get(_key(text))
    return _rgba(code) if code else fallback


def _blend(a, b, t):
    """a moved a fraction t toward b (rgb), keeping a's alpha."""
    return (*(x + (y - x) * t for x, y in zip(a[:3], b[:3])), a[3] if len(a) > 3 else 1.0)


def _luma(c) -> float:
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


# ------------------------------------------------------------------ small geometry
def _clip(v, lo, hi):
    return max(lo, min(hi, v))


def _ease(u: float) -> float:
    """Cubic ease-out on 0..1."""
    return 1.0 - (1.0 - _clip(u, 0.0, 1.0)) ** 3


def _inflate(box, d):
    x, y, w, h = box
    return x - d, y - d, w + 2 * d, h + 2 * d


def _merge(a, b):
    if a is None or b is None:
        return a or b
    left, top = min(a[0], b[0]), min(a[1], b[1])
    return left, top, max(a[0] + a[2], b[0] + b[2]) - left, max(a[1] + a[3], b[1] + b[3]) - top


def _overlaps(a, b) -> bool:
    return a[0] <= b[0] + b[2] and b[0] <= a[0] + a[2] and a[1] <= b[1] + b[3] and b[1] <= a[1] + a[3]


def _centre(box):
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def _exit_point(box, toward):
    """Where a ray from the centre of `box` toward a point crosses the border of the box."""
    cx, cy = _centre(box)
    dx, dy = toward[0] - cx, toward[1] - cy
    reach = [half / abs(d) for half, d in ((box[2] / 2, dx), (box[3] / 2, dy)) if abs(d) > 1e-6]
    if not reach:
        return cx, cy
    t = min(reach)
    return cx + dx * t, cy + dy * t


def _box_of(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def _rounded(cr, x, y, w, h, r) -> None:
    """Closed rounded-rectangle sub-path."""
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    for cx, cy, start in ((x + w - r, y + r, -0.5), (x + w - r, y + h - r, 0.0),
                          (x + r, y + h - r, 0.5), (x + r, y + r, 1.0)):
        cr.arc(cx, cy, r, start * math.pi, (start + 0.5) * math.pi)
    cr.close_path()


class Stroke:
    """A polyline that can be drawn from its start up to any fraction of its length."""

    __slots__ = ("points", "at", "length")

    def __init__(self, points):
        self.points = list(points)
        steps = (math.dist(p, q) for p, q in zip(self.points, self.points[1:]))
        self.at = list(itertools.accumulate(steps, initial=0.0))  # distance travelled at each vertex
        self.length = self.at[-1]

    def path(self, cr, part: float = 1.0, short: float = 0.0) -> None:
        """Path of the first `part` of the line, leaving `short` px off its end."""
        goal = max(0.0, self.length - short) * _clip(part, 0.0, 1.0)
        pts, at = self.points, self.at
        cut = max(1, bisect.bisect_left(at, goal))
        cr.move_to(*pts[0])
        for p in pts[1:cut]:
            cr.line_to(*p)
        if cut < len(pts):
            span = at[cut] - at[cut - 1]
            u = (goal - at[cut - 1]) / span if span > 0 else 1.0
            (x0, y0), (x1, y1) = pts[cut - 1], pts[cut]
            cr.line_to(x0 + (x1 - x0) * u, y0 + (y1 - y0) * u)

    def box(self):
        return _box_of(self.points)


def _loop(cx, cy, rx, ry):
    """A hand-drawn ring: it starts up and left of the top, goes once round and a bit past the start,
    opening 3 % on the way so the tail runs just outside the beginning; tilted 3 degrees."""
    steps, begin, turn = 220, -0.62 * math.pi, 2 * math.pi + 0.30
    spin = complex(math.cos(math.radians(-3.0)), math.sin(math.radians(-3.0)))
    out = []
    for j in range(steps + 1):
        f = j / steps
        ang = begin + turn * f
        z = complex(rx * math.cos(ang), ry * math.sin(ang)) * (1 + 0.03 * f) * spin
        out.append((cx + z.real, cy + z.imag))
    return out


def _frame(x, y, w, h, r, per_corner: int = 10):
    """Rounded-rectangle outline, clockwise from the top-left as a hand would draw it."""
    out = [(x + r, y)]
    for cx, cy, start in ((x + w - r, y + r, -0.5), (x + w - r, y + h - r, 0.0),
                          (x + r, y + h - r, 0.5), (x + r, y + r, 1.0)):
        for j in range(per_corner + 1):
            a = (start + 0.5 * j / per_corner) * math.pi
            out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out


def _bow(a, ctrl, b, steps: int = 48):
    """Points of the quadratic curve a -> b pulled toward ctrl."""
    out = []
    for j in range(steps + 1):
        t = j / steps
        s = 1 - t
        out.append((s * s * a[0] + 2 * s * t * ctrl[0] + t * t * b[0],
                    s * s * a[1] + 2 * s * t * ctrl[1] + t * t * b[1]))
    return out


# ------------------------------------------------------------------ text
_SCRATCH = cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 4)


def _text(words: str, px: float, weight=Pango.Weight.NORMAL, wrap: float = 0.0, lines: int = 1):
    """(Pango layout, width, height) of `words`, ellipsised after `lines` lines."""
    font = Pango.FontDescription()
    font.set_family(FONT)
    font.set_absolute_size(px * Pango.SCALE)
    font.set_weight(weight)
    lay = PangoCairo.create_layout(cairo.Context(_SCRATCH))
    lay.set_font_description(font)
    if wrap > 0:
        lay.set_width(int(wrap * Pango.SCALE))
        lay.set_wrap(Pango.WrapMode.WORD_CHAR)
    lay.set_height(-lines)
    lay.set_ellipsize(Pango.EllipsizeMode.END)
    lay.set_text(words, -1)
    logical = lay.get_pixel_extents()[1]
    return lay, float(logical.width), float(logical.height)


# ------------------------------------------------------------------ the screen
class Screen:
    """Monitors in window-local logical pixels, and where things fit on them."""

    def __init__(self, monitors, scale: int = 1):
        self.reset(monitors, scale)

    def reset(self, monitors, scale: int) -> None:
        """monitors: [(x, y, w, h)] in logical px, the primary one first."""
        self.scale = max(1, int(scale or 1))
        left = min(m[0] for m in monitors)
        top = min(m[1] for m in monitors)
        self.origin = (left, top)
        self.size = (max(m[0] + m[2] for m in monitors) - left, max(m[1] + m[3] for m in monitors) - top)
        self.monitors = [(m[0] - left, m[1] - top, m[2], m[3]) for m in monitors]

    def local(self, x, y):
        return float(x) / self.scale - self.origin[0], float(y) / self.scale - self.origin[1]

    def nearest(self, x, y):
        """The monitor containing the point, or the closest one."""
        def gap(m):
            dx = max(m[0] - x, 0.0, x - m[0] - m[2])
            dy = max(m[1] - y, 0.0, y - m[1] - m[3])
            return dx * dx + dy * dy
        return min(self.monitors, key=gap)

    def keep_inside(self, x, y, w, h, near=None, margin: float = 10.0):
        mx, my, mw, mh = self.nearest(*(near or (x + w / 2, y + h / 2)))
        return _clip(x, mx + margin, mx + mw - w - margin), _clip(y, my + margin, my + mh - h - margin)

    def next_to(self, box, w, h, gap: float = 10.0, sides=SIDES):
        """Top-left of a w x h box beside `box`, on the first of `sides` where it fits."""
        bx, by, bw, bh = box
        cx, cy = _centre(box)
        mx, my, mw, mh = self.nearest(cx, cy)
        spots = {"right": (bx + bw + gap, cy - h / 2), "left": (bx - gap - w, cy - h / 2),
                 "below": (cx - w / 2, by + bh + gap), "above": (cx - w / 2, by - gap - h)}
        for side in sides:
            x, y = spots[side]
            if mx + 8 <= x <= mx + mw - 8 - w and my + 8 <= y <= my + mh - 8 - h:
                return x, y
        return self.keep_inside(*spots[sides[0]], w, h, near=(cx, cy))

    # -- reading commands
    @staticmethod
    def number(cmd, key):
        v = cmd.get(key)
        return None if v in (None, "") else float(v)

    def point(self, v):
        if v in (None, ""):
            return None
        if isinstance(v, str):
            v = [part for part in v.replace(";", ",").replace(" ", ",").split(",") if part]
        elif isinstance(v, dict):
            v = [v.get("x"), v.get("y")]
        if len(v) < 2:
            raise ValueError("punto inválido")
        return self.local(float(v[0]), float(v[1]))

    def target(self, cmd):
        """(box, point) in local px; at most one of them is set."""
        x, y, w, h = (self.number(cmd, k) for k in "xywh")
        if x is None or y is None:
            return None, None
        if w and h and w > 0 and h > 0:
            return (*self.local(x, y), w / self.scale, h / self.scale), None
        return None, self.local(x, y)


# ------------------------------------------------------------------ one mark
class Mark:
    """One drawing and its timeline. Geometry is in window-local logical pixels."""

    def __init__(self, kind, ident, rgba, text, pinned, stay, t0, still=False):
        self.kind, self.id, self.color, self.text, self.fixed = kind, ident, rgba, text, pinned
        self.t0 = t0
        self.trace = 0.0 if still else TRACE.get(kind, TRACE_OTHER)
        self.appear = 0.0 if still else APPEAR
        self.vanish = 0.0 if still else VANISH
        self.breathe = 0.0 if still or kind in ("etiqueta", "nota") else BREATH_FOR
        self.until = NEVER if pinned else t0 + self.trace + stay
        self.width = 3.0
        self.stroke: Stroke | None = None
        self.short = 0.0      # arrow: the line ends under the head
        self.tip = None       # arrow: (point, angle, size)
        self.wash = None      # resaltar: (x, y, w, h, r) filled under the outline
        self.disc = None      # paso: (cx, cy, layout)
        self.tag = None       # pill: (box, layout)
        self.card = None      # nota: dict
        self.tether = None    # nota: (from, to) dashed line to its target
        self.box = (0.0, 0.0, 0.0, 0.0)
        self.sprite = None    # (key, x, y, glow surface, body surface) once settled

    def alpha(self, now) -> float:
        if now < self.t0:
            return 0.0
        a = min(1.0, (now - self.t0) / self.appear) if self.appear > 0 else 1.0
        if now > self.until:
            a *= max(0.0, 1 - (now - self.until) / self.vanish) if self.vanish > 0 else 0.0
        return a

    def drawn(self, now) -> float:
        """How much of the mark is traced, 0..1."""
        return _ease((now - self.t0) / self.trace) if self.trace > 0 else 1.0

    def breath(self, now) -> float:
        """0 at rest, up to 1: the slow pulse after tracing, dying out over its last 0.8 s."""
        t = now - self.t0 - self.trace
        if self.breathe <= 0 or not 0 < t < self.breathe:
            return 0.0
        return (1 - math.cos(2 * math.pi * BREATH_HZ * t)) / 2 * min(1.0, (self.breathe - t) / 0.8)

    def finished(self, now) -> bool:
        return now >= self.until + self.vanish

    def moving(self, now) -> bool:
        settled = self.t0 + self.trace
        return now < self.t0 + max(self.trace, self.appear) + 0.05 or now < settled + self.breathe \
            or now >= self.until

    def retire(self, now, fade: float = VANISH_ON_CLEAR) -> None:
        if self.until > now:
            self.until = now
            self.vanish = min(self.vanish, fade) if self.vanish > 0 else 0.0
        self.fixed = False

    @property
    def dirty(self):
        return _inflate(self.box, 2)


# ------------------------------------------------------------------ building marks from commands
def _need_box(scr: Screen, cmd, kind):
    box, pt = scr.target(cmd)
    if box is None and pt is not None:
        r = scr.number(cmd, "r") or 0
        side = max(2 * r / scr.scale, 28.0) if r else 44.0
        box = (pt[0] - side / 2, pt[1] - side / 2, side, side)
    if box is None:
        raise ValueError(f"{kind} necesita x, y, w, h")
    return box


def _pill_size(text):
    lay, tw, th = _text(text, 13.5, Pango.Weight.SEMIBOLD, wrap=300)
    return lay, tw + 26, max(28.0, th + 10)


def _add_tag(scr: Screen, m: Mark, beside=None, sides=SIDES, centred_on=None):
    if not m.text:
        return
    lay, w, h = _pill_size(m.text)
    if centred_on is not None:
        x, y = scr.keep_inside(centred_on[0] - w / 2, centred_on[1] - h / 2, w, h, near=centred_on)
    else:
        x, y = scr.next_to(beside, w, h, gap=12, sides=sides)
    m.tag = ((x, y, w, h), lay)


def _settle_box(m: Mark, shape=None):
    """The area a mark can paint, glow and shadows included."""
    area = _inflate(shape, m.width / 2 + 12) if shape is not None else None
    if m.tag is not None:
        area = _merge(area, _inflate(m.tag[0], 12))
    if m.card is not None:
        area = _merge(area, _inflate(m.card["box"], 22))
    if m.tether is not None:
        area = _merge(area, _inflate(_box_of(m.tether), 6))
    m.box = area or (0.0, 0.0, 0.0, 0.0)


def _make_ring(board, m, cmd):
    x, y, w, h = _need_box(board.screen, cmd, "circulo")
    m.stroke = Stroke(_loop(x + w / 2, y + h / 2, w / 2 * 1.10 + 12, h / 2 * 1.28 + 12))
    outline = m.stroke.box()
    _add_tag(board.screen, m, outline)
    _settle_box(m, outline)


def _make_frame(board, m, cmd, pad=MARGIN, radius=10.0):
    x, y, w, h = _inflate(_need_box(board.screen, cmd, m.kind), pad)
    r = min(radius, w / 3, h / 3)
    m.stroke = Stroke(_frame(x, y, w, h, r))
    m.wash = (x, y, w, h, r)
    _add_tag(board.screen, m, (x, y, w, h))
    _settle_box(m, (x, y, w, h))


def _make_highlight(board, m, cmd):
    _make_frame(board, m, cmd, pad=4, radius=8.0)


def _make_line(board, m, cmd):
    scr = board.screen
    a, b = scr.point(cmd.get("desde")), scr.point(cmd.get("hasta"))
    if a is None or b is None:  # under a box: an underline
        box = scr.target(cmd)[0]
        if box is None:
            raise ValueError("linea necesita desde y hasta (o x, y, w, h para subrayar)")
        x, y, w, h = box
        a, b = (x, y + h + 4), (x + w, y + h + 4)
    m.stroke = Stroke([a, b])
    span = m.stroke.box()
    _add_tag(scr, m, span, ("below", "above", "right", "left"))
    _settle_box(m, span)


def _make_arrow(board, m, cmd):
    scr = board.screen
    tail, tip = scr.point(cmd.get("desde")), scr.point(cmd.get("hasta"))
    box, pt = scr.target(cmd)
    if tip is None and box is None:
        if pt is None:
            raise ValueError("flecha necesita hasta (o x, y[, w, h])")
        tip = pt
    if tail is None or tip is None:
        aim = tip if tip is not None else _centre(box)
        mx, my, mw, mh = scr.nearest(*aim)
        away = (tail[0] - aim[0], tail[1] - aim[1]) if tail is not None else \
            (mx + mw / 2 - aim[0], my + mh / 2 - aim[1])  # come from where there is more room
        dist = math.hypot(*away)
        ux, uy = (away[0] / dist, away[1] / dist) if dist >= 1 else (-0.8, -0.6)
        if tip is None:  # stop at the padded border of the box
            reach = [half / abs(u) for half, u in ((box[2] / 2 + MARGIN + 2, ux), (box[3] / 2 + MARGIN + 2, uy))
                     if abs(u) > 1e-6]
            t = min(reach)
            tip = (aim[0] + ux * t, aim[1] + uy * t)
        if tail is None:
            tail = (_clip(tip[0] + ux * 150, mx + 16, mx + mw - 16), _clip(tip[1] + uy * 150, my + 16, my + mh - 16))
    dx, dy = tip[0] - tail[0], tip[1] - tail[1]
    dist = math.hypot(dx, dy)
    if dist < 4:
        raise ValueError("flecha demasiado corta")
    nx, ny = -dy / dist, dx / dist
    if ny > 0 or (ny == 0 and nx > 0):  # always bow upward
        nx, ny = -nx, -ny
    bend = min(dist * 0.2, 80.0)
    ctrl = ((tail[0] + tip[0]) / 2 + nx * bend, (tail[1] + tip[1]) / 2 + ny * bend)
    m.stroke = Stroke(_bow(tail, ctrl, tip))
    head = 11 + m.width * 1.6
    m.tip = (tip, math.atan2(tip[1] - ctrl[1], tip[0] - ctrl[0]), head)
    m.short = head * 0.55
    if m.text:  # the pill sits at the tail, away from the head
        lay, w, h = _pill_size(m.text)
        y = tail[1] - h - 8 if tail[1] <= tip[1] else tail[1] + 8
        x, y = scr.keep_inside(tail[0] - w / 2, y, w, h, near=tail)
        m.tag = ((x, y, w, h), lay)
    _settle_box(m, _inflate(m.stroke.box(), head))


def _make_label(board, m, cmd):
    if not m.text:
        raise ValueError("etiqueta necesita texto")
    box, pt = board.screen.target(cmd)
    if box is None and pt is None:
        raise ValueError("etiqueta necesita x, y")
    _add_tag(board.screen, m, box, centred_on=pt if box is None else None)
    _settle_box(m)


def _make_step(board, m, cmd):
    scr = board.screen
    try:
        n = int(float(cmd.get("n")))
    except (TypeError, ValueError):  # the next number after the steps already showing
        n = 1 + sum(1 for o in board.marks + board.batch if o.kind == "paso" and o.until > board.now)
    n = int(_clip(n, 0, 99))
    box, pt = scr.target(cmd)
    half = STEP_D / 2
    if box is not None:
        x, y, w, h = box
        mon_left = scr.nearest(x, y)[0]
        cx = x - MARGIN - half - 4  # left of the target, or right of it when the monitor ends there
        if cx - half < mon_left + 4:
            cx = x + w + MARGIN + half + 4
        cy = y + h / 2
    elif pt is not None:
        cx, cy = pt
    else:
        raise ValueError("paso necesita x, y")
    m.disc = (cx, cy, _text(str(n), 13.5, Pango.Weight.BOLD)[0])
    disc = (cx - half, cy - half, STEP_D, STEP_D)
    if box is not None:  # under the element: a row of buttons runs across, not down
        around = _inflate(box, MARGIN)
        if cx > box[0] + box[2]:  # the badge went to the right: keep the label off it
            around = _merge(around, disc)
        _add_tag(scr, m, around, ("below", "above", "right", "left"))
    else:
        _add_tag(scr, m, disc)
    _settle_box(m, disc)


def _make_note(board, m, cmd):
    if not m.text:
        raise ValueError("nota necesita texto")
    scr = board.screen
    body, bw, bh = _text(m.text, 13.5, wrap=268.0, lines=14)
    head, _hw, hh = _text("Aura", 11.5, Pango.Weight.SEMIBOLD)
    w, h = max(150.0, min(268.0, bw) + 34), 13 + hh + 5 + bh + 14
    box, pt = scr.target(cmd)
    if box is not None:
        x, y = scr.next_to(box, w, h, gap=18)
    elif pt is not None:
        x, y = scr.keep_inside(pt[0], pt[1], w, h, near=pt)
    else:  # top right of the primary monitor
        mx, my, mw, _mh = scr.monitors[0]
        x, y = mx + mw - w - 32, my + 72
    m.card = {"box": (x, y, w, h), "head": head, "body": body, "head_h": hh}
    if box is not None:
        start = _exit_point((x, y, w, h), _centre(box))
        end = _exit_point(_inflate(box, 4), (x + w / 2, y + h / 2))
        if math.dist(start, end) > 14:
            m.tether = (start, end)
    _settle_box(m)


BUILD = {"circulo": _make_ring, "rect": _make_frame, "resaltar": _make_highlight, "linea": _make_line,
         "flecha": _make_arrow, "etiqueta": _make_label, "paso": _make_step, "nota": _make_note}


class Board:
    """Every mark on screen, independent of any window."""

    def __init__(self, screen: Screen, still: bool = False):
        self.screen, self.still = screen, still
        self.marks: list[Mark] = []
        self.batch: list[Mark] = []
        self.now = 0.0
        self.count = 0

    def make(self, cmd, t0) -> Mark:
        if not isinstance(cmd, dict):
            raise ValueError("no es un objeto")
        kind = SHAPE_OF.get(_key(cmd.get("forma") or cmd.get("shape") or cmd.get("tipo")))
        if kind is None:
            raise ValueError(f"forma desconocida «{cmd.get('forma')}»")
        text = " ".join(str(cmd.get("texto") or cmd.get("text") or "").split())
        if kind == "nota":
            text = text[:NOTE_CHARS]
        elif len(text) >= LABEL_CHARS:
            text = text[:LABEL_CHARS - 1] + "…"
        try:
            stay = _clip(float(cmd.get("segundos") or STAY), 0.5, 600.0)
        except (TypeError, ValueError):
            stay = STAY
        ident = str(cmd.get("id") or "").strip()
        if not ident:
            self.count += 1
            ident = f"d{self.count}"
        color = to_rgba(cmd.get("color"), AMBER if kind == "resaltar" else SKY)
        m = Mark(kind, ident, color, text, bool(cmd.get("fijo") or cmd.get("keep")), stay, t0, self.still)
        m.width = {"resaltar": 2.0, "flecha": 3.5}.get(kind, 3.0)
        try:
            thick = float(cmd.get("grosor") or 0)
        except (TypeError, ValueError):
            thick = 0
        if thick:
            m.width = _clip(thick, 1.0, 12.0)
        BUILD[kind](self, m, cmd)
        return m

    def put(self, cmds, now):
        """Adds the marks of one call. Returns (new marks, error texts, marks they replaced)."""
        self.now, self.batch, errors = now, [], []
        for i, cmd in enumerate(cmds, 1):
            t0 = now if self.still else now + min(CASCADE_MAX, CASCADE * len(self.batch))
            try:
                self.batch.append(self.make(cmd, t0))
            except (ValueError, TypeError) as exc:
                errors.append(f"#{i}: {exc}")
        new, self.batch = self.batch, []
        fresh = {m.id for m in new}
        replaced = [m for m in self.marks if m.id in fresh]
        self.marks = [m for m in self.marks if m.id not in fresh] + new
        self._enforce_limits(now)
        return new, errors, replaced

    def _enforce_limits(self, now):
        """At most MAX_PINNED pinned and MAX_MARKS showing; the oldest ones leave first."""
        pinned = [m for m in self.marks if m.fixed]
        for m in pinned[:max(0, len(pinned) - MAX_PINNED)]:
            m.retire(now)
        showing = [m for m in self.marks if m.fixed or m.until > now]
        surplus = len(showing) - MAX_MARKS
        for m in (m for m in showing if not m.fixed):
            if surplus <= 0:
                break
            m.retire(now)
            surplus -= 1

    def wipe(self, ident, now) -> list[Mark]:
        """Starts the fade-out of the marks with that id (or all); returns those that were showing."""
        if ident is None:
            wanted = None
        elif isinstance(ident, (list, tuple, set)):
            wanted = {str(i) for i in ident}
        else:
            wanted = {str(ident)}
        hit = []
        for m in self.marks:
            if wanted is None or m.id in wanted:
                if m.fixed or m.until > now:
                    hit.append(m)
                m.retire(now)
        return hit


# ------------------------------------------------------------------ painting
def _drop_shadow(cr, x, y, w, h, r, alpha, layers):
    """Soft shadow under a rounded box: (spread, opacity, drop) per layer."""
    for spread, a, drop in layers:
        _rounded(cr, x - spread / 2, y - spread / 2 + drop, w + spread, h + spread, r + spread / 2)
        cr.set_source_rgba(*SHADE, a * alpha)
        cr.fill()


def _line(cr, stroke: Stroke, part, rgba, width, alpha, glow, short=0.0, halo=True, core=True):
    """A traced line: wide faint glow, then a thin dark rim (readable on light backgrounds),
    the colour itself and a light thread down the middle."""
    r, g, b, ca = rgba
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    passes = []
    if halo:
        passes += [((r, g, b), a * glow * ca, width + extra) for extra, a in ((14, 0.06), (8, 0.11), (4, 0.20))]
    if core:
        passes += [(SHADE, 0.26 * ca, width + 2.2), ((r, g, b), ca, width)]
        if _luma(rgba) < 0.85 and width >= 2.5:
            passes.append((_blend(rgba, (1, 1, 1), 0.55)[:3], 0.55 * ca, max(0.8, width * 0.28)))
    for rgb, a, lw in passes:
        stroke.path(cr, part, short)
        cr.set_source_rgba(*rgb, a * alpha)
        cr.set_line_width(lw)
        cr.stroke()


def _head(cr, tip, ang, size):
    """Arrowhead outline: a point with a notch at the back."""
    wing = math.pi / 7.2
    back = [(tip[0] - math.cos(ang + d) * size * k, tip[1] - math.sin(ang + d) * size * k)
            for d, k in ((-wing, 1.0), (0.0, 0.72), (wing, 1.0))]
    cr.move_to(*tip)
    for p in back:
        cr.line_to(*p)
    cr.close_path()


def _fills(rgba):
    """Top and bottom colours of a pill or badge of this colour."""
    if rgba[:3] == SKY[:3]:
        return _blend(SKY, DEEP, 0.25), DEEP
    return _blend(rgba, (1, 1, 1), 0.06), _blend(rgba, (0, 0, 0), 0.18)


def _on_light(top, bottom) -> bool:
    return _luma(_blend(top, bottom, 0.5)) > 0.62


def _paint_tag(cr, box, lay, rgba, alpha, lift=0.0):
    x, y, w, h = box
    y += lift
    r = h / 2
    _drop_shadow(cr, x, y, w, h, r, alpha, ((12, 0.05, 5), (6, 0.08, 3), (2, 0.12, 1.5)))
    top, bottom = _fills(rgba)
    grad = cairo.LinearGradient(0, y, 0, y + h)
    grad.add_color_stop_rgba(0, *top[:3], alpha)
    grad.add_color_stop_rgba(1, *bottom[:3], alpha)
    _rounded(cr, x, y, w, h, r)
    cr.set_source(grad)
    cr.fill_preserve()
    cr.set_line_width(1)
    cr.set_source_rgba(1, 1, 1, 0.42 * alpha)
    cr.stroke()
    shine = cairo.LinearGradient(0, y, 0, y + h / 2)  # a light gloss on the upper half
    shine.add_color_stop_rgba(0, 1, 1, 1, 0.20 * alpha)
    shine.add_color_stop_rgba(1, 1, 1, 1, 0.0)
    _rounded(cr, x + 1.5, y + 1.5, w - 3, h / 2 - 1, r - 1.5)
    cr.set_source(shine)
    cr.fill()
    logical = lay.get_pixel_extents()[1]
    tx, ty = x + (w - logical.width) / 2, y + (h - logical.height) / 2
    PangoCairo.update_layout(cr, lay)
    light = _on_light(top, bottom)
    if not light:
        cr.move_to(tx, ty + 1)
        cr.set_source_rgba(*SHADE, 0.28 * alpha)
        PangoCairo.show_layout(cr, lay)
    cr.move_to(tx, ty)
    cr.set_source_rgba(*(INK[:3] if light else (1, 1, 1)), alpha)
    PangoCairo.show_layout(cr, lay)


def _paint_ripple(cr, m: Mark, now, alpha):
    """While a step breathes, a faint ring grows out of its badge."""
    b = m.breath(now)
    if b > 0:
        cr.arc(m.disc[0], m.disc[1], STEP_D / 2 + 3 + 5 * b, 0, 2 * math.pi)
        cr.set_source_rgba(*m.color[:3], 0.22 * (1 - b) * alpha)
        cr.set_line_width(2)
        cr.stroke()


def _paint_disc(cr, m: Mark, now, alpha):
    cx, cy, lay = m.disc
    u = _clip((now - m.t0) / m.trace, 0.0, 1.0) if m.trace > 0 else 1.0
    zoom = 0.6 + 0.48 * u / 0.7 if u < 0.7 else 1.08 - 0.08 * (u - 0.7) / 0.3  # pops a bit past full size
    r = STEP_D * zoom / 2
    for spread, a, drop in ((10, 0.06, 4), (5, 0.10, 2.5), (2, 0.14, 1.2)):
        cr.arc(cx, cy + drop, r + spread / 2, 0, 2 * math.pi)
        cr.set_source_rgba(*SHADE, a * alpha)
        cr.fill()
    top, bottom = _fills(m.color)
    grad = cairo.LinearGradient(0, cy - r, 0, cy + r)
    grad.add_color_stop_rgba(0, *_blend(top, (1, 1, 1), 0.08)[:3], alpha)
    grad.add_color_stop_rgba(1, *bottom[:3], alpha)
    cr.arc(cx, cy, r, 0, 2 * math.pi)
    cr.set_source(grad)
    cr.fill_preserve()
    cr.set_source_rgba(1, 1, 1, 0.95 * alpha)
    cr.set_line_width(2)
    cr.stroke()
    cr.save()
    cr.translate(cx, cy)
    cr.scale(zoom, zoom)
    PangoCairo.update_layout(cr, lay)
    ink = lay.get_pixel_extents()[0]
    cr.move_to(-ink.x - ink.width / 2, -ink.y - ink.height / 2)
    cr.set_source_rgba(*(INK[:3] if _on_light(top, bottom) else (1, 1, 1)), alpha)
    PangoCairo.show_layout(cr, lay)
    cr.restore()


def _paint_card(cr, m: Mark, now, alpha):
    card = m.card
    x, y, w, h = card["box"]
    u = _ease((now - m.t0) / m.trace) if m.trace > 0 else 1.0
    cr.save()
    cr.translate(x, y + 6 * (1 - u))  # rises into place while it grows to full size
    cr.scale(0.96 + 0.04 * u, 0.96 + 0.04 * u)
    r = 14.0
    _drop_shadow(cr, 0, 0, w, h, r, alpha, ((26, 0.035, 12), (14, 0.05, 7), (6, 0.07, 3), (2, 0.10, 1)))
    grad = cairo.LinearGradient(0, 0, 0, h)
    grad.add_color_stop_rgba(0, 1, 1, 1, 0.97 * alpha)
    grad.add_color_stop_rgba(1, 0.95, 0.975, 1.0, 0.95 * alpha)
    _rounded(cr, 0, 0, w, h, r)
    cr.set_source(grad)
    cr.fill_preserve()
    cr.set_line_width(1)
    cr.set_source_rgba(0.106, 0.31, 0.5, 0.16 * alpha)
    cr.stroke()
    _rounded(cr, 1, 1, w - 2, h - 2, r - 1)
    cr.set_source_rgba(1, 1, 1, 0.7 * alpha)
    cr.stroke()
    rgb = m.color[:3]
    _rounded(cr, 6, 12, 3, h - 24, 1.5)  # accent bar down the left side
    cr.set_source_rgba(*rgb, alpha)
    cr.fill()
    dot_y = 13 + card["head_h"] / 2  # a dot with a soft halo, then "Aura"
    for radius, a in ((3.5, 1.0), (6.0, 0.22)):
        cr.arc(20.5, dot_y, radius, 0, 2 * math.pi)
        cr.set_source_rgba(*rgb, a * alpha)
        cr.fill()
    for lay, at, ink in ((card["head"], (30, 13), INK_SOFT), (card["body"], (17, 13 + card["head_h"] + 5), INK)):
        PangoCairo.update_layout(cr, lay)
        cr.move_to(*at)
        cr.set_source_rgba(*ink[:3], alpha)
        PangoCairo.show_layout(cr, lay)
    cr.restore()


def _paint_tether(cr, m: Mark, alpha):
    (ax, ay), (bx, by) = m.tether
    rgb = m.color[:3]
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_dash([4, 5])
    cr.move_to(ax, ay)
    cr.line_to(bx, by)
    cr.set_line_width(1.6)
    cr.set_source_rgba(*rgb, 0.85 * alpha)
    cr.stroke()
    cr.set_dash([])
    cr.arc(bx, by, 3.2, 0, 2 * math.pi)  # a small dot on the target, ringed in white
    cr.set_source_rgba(*rgb, alpha)
    cr.fill_preserve()
    cr.set_line_width(1.2)
    cr.set_source_rgba(1, 1, 1, 0.9 * alpha)
    cr.stroke()


def _paint_mark(cr, m: Mark, now, alpha, part, glow, halo=True, core=True) -> None:
    """Paints one mark. halo = the soft glow that breathes; core = everything else."""
    rgb = m.color[:3]
    if m.kind == "resaltar":
        x, y, w, h, r = m.wash
        grow_in = min(1.0, part * 1.5)
        if halo:
            _rounded(cr, x - 3, y - 3, w + 6, h + 6, r + 3)
            cr.set_source_rgba(*rgb, 0.07 * alpha * glow * grow_in)
            cr.fill()
        if core:
            _rounded(cr, x, y, w, h, r)
            cr.set_source_rgba(*rgb, 0.17 * alpha * grow_in)
            cr.fill()
        _line(cr, m.stroke, part, m.color, m.width, alpha * 0.95, glow * 0.8, halo=halo, core=core)
    elif m.stroke is not None:
        _line(cr, m.stroke, part, m.color, m.width, alpha, glow, m.short, halo=halo, core=core)
        if m.tip is not None and part > 0.8:  # the head grows in over the last fifth of the trace
            point, ang, size = m.tip
            show = _clip((part - 0.8) / 0.2, 0.0, 1.0)
            zoom, a = 0.6 + 0.4 * _ease(show), alpha * show
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            if halo:
                _head(cr, point, ang, (size + 5) * zoom)
                cr.set_source_rgba(*rgb, 0.16 * a * glow)
                cr.set_line_width(5)
                cr.stroke()
            if core:
                _head(cr, point, ang, size * zoom)
                cr.set_source_rgba(*SHADE, 0.28 * a)
                cr.set_line_width(2.4)
                cr.stroke_preserve()
                cr.set_source_rgba(*rgb, a)
                cr.fill()
    elif m.disc is not None and core:
        _paint_disc(cr, m, now, alpha)
    if not core:
        return
    if m.tether is not None:
        _paint_tether(cr, m, alpha * _clip(part, 0.0, 1.0))
    if m.card is not None:
        _paint_card(cr, m, now, alpha)
    if m.tag is not None:
        if m.kind == "etiqueta":
            show = part
        else:  # the label follows once most of the shape is traced
            show = _clip((part - 0.55) / 0.45, 0.0, 1.0) if m.trace > 0 else 1.0
        tag_alpha = alpha if m.kind == "etiqueta" else alpha * show
        if tag_alpha > 0.002:
            fill = m.color
            if (m.kind == "resaltar" and fill[:3] == AMBER[:3]) or _luma(fill) > 0.8:
                fill = DEEP  # a pale or highlighter colour would make the text unreadable
            box, lay = m.tag
            _paint_tag(cr, box, lay, fill, tag_alpha, 4 * (1 - show))


def _sprites(cr, m: Mark):
    """Two bitmaps of a settled mark (glow, rest): breathing and fading then cost two blits."""
    target = cr.get_target()
    key = (type(target), target.get_device_scale())
    if m.sprite is not None and m.sprite[0] == key:
        return m.sprite
    x, y, w, h = m.box
    left, top = math.floor(x), math.floor(y)
    width, height = int(math.ceil(x + w - left)) + 1, int(math.ceil(y + h - top)) + 1
    if width <= 0 or height <= 0 or width * height > 2_500_000:
        return None
    at_rest = m.t0 + m.trace + 1.0
    surfaces = []
    for halo in (True, False):
        surface = target.create_similar(cairo.CONTENT_COLOR_ALPHA, width, height)
        sub = cairo.Context(surface)
        sub.translate(-left, -top)
        _paint_mark(sub, m, at_rest, 1.0, 1.0, 1.0, halo=halo, core=not halo)
        surfaces.append(surface)
    m.sprite = (key, left, top, *surfaces)
    return m.sprite


_ORDER = {"resaltar": 0, "flecha": 2, "paso": 3, "etiqueta": 4, "nota": 5}  # the rest: 1


def paint(cr, marks, now, clip=None, sprites: bool = True) -> None:
    """Paints every visible mark (window-local coordinates), highlights at the back, notes in front."""
    for m in sorted(marks, key=lambda o: _ORDER.get(o.kind, 1)):
        if clip is not None and not _overlaps(m.box, clip):
            continue
        alpha = m.alpha(now)
        if alpha <= 0.002:
            continue
        glow = 1.0 - 0.45 * m.breath(now)
        if m.disc is not None:
            _paint_ripple(cr, m, now, alpha)
        cached = _sprites(cr, m) if sprites and now >= m.t0 + m.trace + 0.02 else None
        if cached is None:
            _paint_mark(cr, m, now, alpha, m.drawn(now), glow)
            continue
        _key_, left, top, halo, body = cached
        cr.set_source_surface(halo, left, top)
        cr.paint_with_alpha(min(1.0, alpha * glow))
        cr.set_source_surface(body, left, top)
        cr.paint_with_alpha(alpha)


# ------------------------------------------------------------------ window and controller
class _Canvas(Gtk.Window):
    """The transparent, click-through window the marks are painted on."""

    def __init__(self, owner: "Overlay"):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.owner = owner
        self.set_title("Aura dibujo")
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        rgba = self.get_screen().get_rgba_visual()
        if rgba is not None:
            self.set_visual(rgba)
        self.connect("realize", lambda *_: self.let_clicks_through())
        self.connect("draw", self._paint)

    def let_clicks_through(self) -> None:
        if self.get_window() is not None:
            self.input_shape_combine_region(cairo.Region())  # empty input area: the mouse never lands here

    def _paint(self, _widget, cr) -> bool:
        cr.save()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.restore()
        x0, y0, x1, y1 = cr.clip_extents()
        paint(cr, self.owner.snapshot(), time.monotonic(), (x0, y0, x1 - x0, y1 - y0))
        return True


def _plural(n, one, many):
    return one if n == 1 else many


class Overlay:
    """Thread-safe front of the drawing layer: draw()/clear() from any thread, the work in the GTK loop."""

    def __init__(self):
        self._lock = threading.RLock()
        self.win: _Canvas | None = None
        self.board: Board | None = None
        self._clock = 0     # frame timer
        self._alarm = 0     # one-shot wake-up for the next fade-out
        self.composited = True
        self.force_alpha = os.environ.get("AURA_OVERLAY_FORCE_ALPHA") == "1"  # tests on a bare X server

    # ---------------------------------------------------------- public
    def draw(self, cmds) -> str:
        if isinstance(cmds, dict):
            cmds = [cmds]
        if not isinstance(cmds, (list, tuple)) or not cmds:
            return "No dibujé nada: hace falta una lista de formas."
        return self._on_gtk(self._do_draw, list(cmds))

    def clear(self, id=None) -> str:  # noqa: A002  (the name callers use)
        return self._on_gtk(self._do_clear, id)

    def ids(self) -> list[str]:
        """Ids of the marks on screen now."""
        now = time.monotonic()
        return sorted({m.id for m in self.snapshot() if m.until > now})

    def snapshot(self) -> list[Mark]:
        with self._lock:
            return list(self.board.marks) if self.board is not None else []

    # ---------------------------------------------------------- threads
    def _on_gtk(self, job, arg) -> str:
        """Runs job(arg) in the GTK loop and waits up to 3 s for its answer."""
        answer: dict = {}
        finished = threading.Event()

        def run():
            try:
                answer["text"] = job(arg)
            except Exception as exc:  # noqa: BLE001  (a bad command must never break the GTK loop)
                answer["text"] = f"Error del dibujo: {exc}"
            finished.set()
            return False

        if gtk_safe.on_main_thread():
            run()
        else:
            GLib.idle_add(run)
            if not finished.wait(3.0):
                return "Dibujo en cola (la interfaz está ocupada)."
        return answer["text"]

    # ---------------------------------------------------------- window (GTK thread)
    def _ready(self) -> bool:
        if self.win is not None:
            return True
        display = Gdk.Display.get_default()
        if display is None:
            return False
        self.board = Board(Screen(*self._read_monitors(display)))
        self.win = _Canvas(self)
        screen = self.win.get_screen()
        self._check_compositor(screen)
        screen.connect("monitors-changed", lambda *_: self._monitors_changed())
        screen.connect("composited-changed", self._check_compositor)
        self._fit_window()
        return True

    @staticmethod
    def _read_monitors(display):
        """([(x, y, w, h)] with the primary first, largest scale factor)."""
        primary = display.get_primary_monitor()
        found, scale = [], 1
        for i in range(display.get_n_monitors()):
            mon = display.get_monitor(i)
            g = mon.get_geometry()
            scale = max(scale, mon.get_scale_factor())
            found.insert(0 if primary is not None and mon == primary else len(found), (g.x, g.y, g.width, g.height))
        if not found:
            scr = display.get_default_screen()
            found = [(0, 0, scr.get_width(), scr.get_height())]
        return found, scale

    def _fit_window(self):
        w, h = self.board.screen.size
        self.win.set_default_size(w, h)
        self.win.resize(w, h)
        self.win.move(*self.board.screen.origin)

    def _monitors_changed(self):
        display = Gdk.Display.get_default()
        if display is None or self.board is None:
            return
        monitors, scale = self._read_monitors(display)
        with self._lock:
            self.board.screen.reset(monitors, scale)
        self._fit_window()
        if self.win.get_visible():
            self.win.queue_draw()

    def _check_compositor(self, screen):
        self.composited = self.force_alpha or (screen.is_composited() and screen.get_rgba_visual() is not None)
        if self.board is not None:
            self.board.still = not self.composited

    # ---------------------------------------------------------- work (GTK thread)
    def _do_draw(self, cmds) -> str:
        if not self._ready():
            return "No hay pantalla donde dibujar."
        with self._lock:
            new, errors, replaced = self.board.put(cmds, time.monotonic())
        for m in replaced:
            self._repaint(m)
        out = []
        if new:
            self._wake()
            secs = sorted({round(m.until - m.t0 - m.trace) for m in new if not m.fixed})
            notes = []
            if secs:
                verb = _plural(len(new), "se borra sola", "se borran solas")
                notes.append(f"{verb} en {'/'.join(str(s) for s in secs)} s")
            if any(m.fixed for m in new):
                notes.append("las fijas quedan hasta borrar_dibujos")
            listing = ", ".join(f"{m.kind} [{m.id}]" for m in new)
            out.append(f"Dibujado: {listing}" + (f" ({'; '.join(notes)})." if notes else "."))
        if errors:
            out.append("Ignorado " + "; ".join(errors) + ".")
        return " ".join(out) or "No dibujé nada."

    def _do_clear(self, ident) -> str:
        if self.board is None:
            return "No había dibujos."
        with self._lock:
            hit = self.board.wipe(ident, time.monotonic())
        if not hit:
            return "No había dibujos." if ident is None else f"No hay ningún dibujo con id «{ident}»."
        self._wake()
        n = len(hit)
        return f"{_plural(n, 'Borrado', 'Borrados')} {n} {_plural(n, 'dibujo', 'dibujos')}."

    def _repaint(self, m: Mark):
        if self.win is not None:
            x, y, w, h = m.dirty
            self.win.queue_draw_area(math.floor(x), math.floor(y), math.ceil(w) + 2, math.ceil(h) + 2)

    def _wake(self):
        """Something changed: show the window, repaint and start the frame clock."""
        self._alarm = gtk_safe.source_remove(self._alarm)
        if not self.win.get_visible():
            self.win.show()
            self.win.let_clicks_through()
            gdk_win = self.win.get_window()
            if gdk_win is not None:
                gdk_win.raise_()
        if not self.composited:
            self._cut_to_marks()
        for m in self.snapshot():
            self._repaint(m)
        if not self._clock:
            self._clock = GLib.timeout_add(TICK_MS, self._on_tick)

    def _on_tick(self) -> bool:
        now = time.monotonic()
        with self._lock:
            done = [m for m in self.board.marks if m.finished(now)]
            if done:
                self.board.marks = [m for m in self.board.marks if not m.finished(now)]
            left = list(self.board.marks)
        busy = [m for m in left if m.moving(now)]
        for m in done + busy:
            self._repaint(m)
        if done and not self.composited:
            self._cut_to_marks()
        if busy:
            return True
        self._clock = 0
        if not left:
            self.win.hide()
            return False
        due = min(m.until for m in left)  # everything is still: sleep until the next fade-out
        if due < NEVER:
            self._alarm = GLib.timeout_add(max(10, int((due - now) * 1000)), self._on_alarm)
        return False

    def _on_alarm(self) -> bool:
        self._alarm = 0
        if not self._clock:
            self._clock = GLib.timeout_add(TICK_MS, self._on_tick)
        return False

    def _cut_to_marks(self):
        """Without a compositor transparency would show as black: shape the window to the painted pixels."""
        w, h = self.board.screen.size
        mask = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, w), max(1, h))
        now = time.monotonic()
        paint(cairo.Context(mask), [m for m in self.snapshot() if not m.finished(now)], now + 0.001, sprites=False)
        mask.flush()
        self.win.shape_combine_region(Gdk.cairo_region_create_from_surface(mask))


_single: Overlay | None = None
_single_lock = threading.Lock()


def get() -> Overlay:
    """The one Overlay. Safe from any thread; its window is made in the GTK loop on the first draw."""
    global _single
    with _single_lock:
        if _single is None:
            _single = Overlay()
        return _single


def draw(cmds) -> str:
    return get().draw(cmds)


def clear(id=None) -> str:  # noqa: A002
    return get().clear(id)
