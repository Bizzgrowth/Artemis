<<<<<<< nuestro
"""The Drop: Aura's on-screen companion.

A small transparent, click-through, always-on-top window that rides with the
Drop: it follows the pointer with a spring, flies to where Aura acts,
shows a state pill under it, a speech bubble beside it and, when a step needs
the user, a confirmation pill with a countdown (time-out means no).
=======
"""The Drop: Aura's little companion on the screen.

One borderless popup, always on top and transparent to clicks except on its own buttons. The Drop rides a damped
spring a little below-right of the pointer and, when Aura acts somewhere, glides there along a bowed path. Around it
it carries what she has to show: a status chip underneath, her answer and his words in bubbles to the side, a green
flash when she hears her name plus the ring of the "keep talking" window, and a yes/no chip with a countdown when a
step needs him (letting the time run out means no).

Everything is painted in screen coordinates; the 760x420 canvas is only a window moved so that the Drop's tip sits
at ANCHOR inside it.
>>>>>>> linux
"""

from __future__ import annotations

import math
import time
from typing import Callable

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

import raton  # noqa: E402
import textos
import theme  # noqa: E402
from theme import C  # noqa: E402

CANVAS = (760, 420)
ANCHOR = (380, 170)          # the tip's place inside the canvas
FROM_POINTER = (24, 20)      # where the tip rests relative to the pointer
STIFFNESS = 120.0
DAMPING = 1.44 * math.sqrt(STIFFNESS)  # slightly under critical: a soft settle, no wobble
CHIP_BELOW = 37              # status / question chip centre, below the body centre
LETTERS_PER_S = 45.0         # typing pace of her bubble
FRAME_MS = 16
WAKE_S = 1.2                 # green flash after her name
RIPPLE_S = 0.6
FADE_S = 0.4
PAUSE_AFTER_LANDING = 1.2
BODY = 13                    # body centre = tip + (13, 13); the Drop's 28 box starts at tip - 3
FONT_WEIGHTS = {"normal": Pango.Weight.NORMAL, "medium": Pango.Weight.MEDIUM, "semibold": Pango.Weight.SEMIBOLD}


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def _ease(u: float) -> float:
    """Cubic ease-in-out."""
    if u < 0.5:
        return 4.0 * u ** 3
    v = 2.0 * u - 2.0
    return 1.0 + v ** 3 / 2.0


def _mix(p, q, e: float):
    return (p[0] + (q[0] - p[0]) * e, p[1] + (q[1] - p[1]) * e)


def _inside(rect, x: float, y: float) -> bool:
    rx, ry, rw, rh = rect
    return rx <= x <= rx + rw and ry <= y <= ry + rh


class _Glide:
    """A hop between two screen points on a quadratic curve that bows upward, timed by its length."""

    def __init__(self, a, b, pace: float, ripple: bool):
        self.a, self.b, self.ripple = a, b, ripple
        dx, dy = b[0] - a[0], b[1] - a[1]
        dist = math.hypot(dx, dy) or 1.0
        nx, ny = dy / dist, -dx / dist
        if ny > 0 or (ny == 0 and nx > 0):  # of the two perpendiculars, the one pointing up
            nx, ny = -nx, -ny
        bow = min(0.22 * dist, 110.0)
        mid = _mix(a, b, 0.5)
        self.ctrl = (mid[0] + nx * bow, mid[1] + ny * bow)
        self.length = _clamp(dist / 900.0, 0.55, 1.2) / pace
        self.t0 = time.monotonic()

    def frac(self, now: float) -> float:
        return _clamp((now - self.t0) / self.length, 0.0, 1.0)

    def _legs(self, e: float):
        return _mix(self.a, self.ctrl, e), _mix(self.ctrl, self.b, e)

    def where(self, e: float):
        p, q = self._legs(e)
        return _mix(p, q, e)

    def heading(self, e: float):
        p, q = self._legs(e)
        return q[0] - p[0], q[1] - p[1]


class _Words:
    """A bubble's text. kind: "say" (hers, typed on), "you" (his transcript), "heard" (his talk not meant for her)."""

    def __init__(self, kind: str, text: str, hint: str = "", live: bool = False):
        self.kind, self.text, self.hint, self.live = kind, text, hint, live
        self.touched = time.monotonic()
        self.typed = 0.0
        self.full_since: float | None = None

    @property
    def his(self) -> bool:
        return self.kind != "say"

    def linger(self) -> float:
        """Seconds hers stays readable once fully typed."""
        return 3 + 0.04 * len(self.text.split())

    def expired(self, now: float) -> bool:
        idle = now - self.touched
        if self.kind == "heard":
            return idle > (4.0 if self.hint else 2.5)
        if self.kind == "you":
            return idle > (12 if self.live else 6 + 0.05 * len(self.text))
        return self.full_since is not None and now - max(self.full_since, self.touched) > self.linger() + FADE_S

    def fading(self, now: float) -> float:
        """0 while hers is on, rising to 1 across the fade-out."""
        if self.his or self.full_since is None:
            return 0.0
        late = now - max(self.full_since, self.touched) - self.linger()
        return _clamp(late / FADE_S, 0.0, 1.0)


# ------------------------------------------------------------------------------------------------ painting helpers

def _text(cr, s: str, px: float, weight: str = "normal", wrap: int = 0, max_lines: int = 1, italic: bool = False):
    font = Pango.FontDescription()
    font.set_family(theme.SANS)
    font.set_absolute_size(px * Pango.SCALE)
    font.set_weight(FONT_WEIGHTS[weight])
    if italic:
        font.set_style(Pango.Style.ITALIC)
    lay = PangoCairo.create_layout(cr)
    lay.set_font_description(font)
    if wrap > 0:
        lay.set_width(wrap * Pango.SCALE)
        lay.set_wrap(Pango.WrapMode.WORD_CHAR)
    lay.set_height(-max_lines)
    lay.set_ellipsize(Pango.EllipsizeMode.END)
    lay.set_text(s, -1)
    return lay


def _put(cr, lay, x: float, y: float, color) -> None:
    cr.set_source_rgba(*color)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, lay)


def _card(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    """A floating card: a wide soft shadow and a tight contact one, the white material, a hairline edge."""
    for strength, blur, drop in ((0.16, 9, 6), (0.10, 1, 1)):
        cr.set_source_rgba(0, 0, 0, strength / 3)
        for step in (1, 2, 3):
            grow = blur * step / 3
            theme.rounded(cr, x - grow / 2, y + drop + 1 - grow / 2, w + grow, h + grow, r + grow / 2)
            cr.fill()
    theme.rounded(cr, x, y, w, h, r)
    cr.set_source_rgba(*C["material"])
    cr.fill_preserve()
    cr.set_source_rgba(*C["hairline"])
    cr.set_line_width(1)
    cr.stroke()


def _ring(cr, cx: float, cy: float, r: float, width: float, color, frac: float = 1.0, round_cap: bool = False):
    """A circle, or its first `frac` clockwise from twelve o'clock."""
    if frac <= 0:
        return
    cr.set_line_width(width)
    cr.set_source_rgba(*color)
    if frac >= 1 and not round_cap:
        cr.arc(cx, cy, r, 0, 2 * math.pi)
    else:
        cr.arc(cx, cy, r, -math.pi / 2, -math.pi / 2 + 2 * math.pi * min(frac, 1.0))
    cr.set_line_cap(cairo.LINE_CAP_ROUND if round_cap else cairo.LINE_CAP_BUTT)
    cr.stroke()
    cr.set_line_cap(cairo.LINE_CAP_BUTT)


def _shorten(s: str, limit: int) -> str:
    return s if len(s) <= limit else s[: limit - 1].rsplit(" ", 1)[0] + "…"


class Companion(Gtk.Window):
    desvio = None  # optional callable(text) -> True when her words are shown elsewhere (the ticker)

    def __init__(self, on_confirm: Callable[[bool], None], on_stop: Callable[[], None]):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.on_confirm, self.on_stop = on_confirm, on_stop
        self.set_default_size(*CANVAS)
        self.set_app_paintable(True)
        self.set_keep_above(True)
        screen = self.get_screen()
        rgba = screen.get_rgba_visual()
        self.composited = rgba is not None and screen.is_composited()
        if self.composited:
            self.set_visual(rgba)
        self.canvas = Gtk.DrawingArea()
        self.canvas.connect("draw", self._on_draw)
        self.add(self.canvas)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK
                        | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("button-press-event", self._on_press)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("leave-notify-event", lambda *_a: self._set_hover(False))

        # settings the app flips
        self.enabled = True          # show the Drop at all
        self.follow = True           # trail the pointer while idle (off: only visible while she works)
        self.speed = 1.0             # glide pace multiplier
        # what she is doing
        self.state, self.text = "idle", ""
        now = time.monotonic()
        self.t_change = now
        self.t_error = self.t_done = self.t_woke = 0.0
        self.raw_level = self.level = 0.0
        # where the Drop is
        self.tip: tuple[float, float] | None = None
        self.vel = [0.0, 0.0]
        self._glide: _Glide | None = None
        self._ripples: list[tuple[float, float, float]] = []
        self._still_until = 0.0
        # what it carries
        self.bubble: _Words | None = None   # hers
        self._his: _Words | None = None     # his, stacked over hers
        self.confirm: dict | None = None    # the pending yes/no ("start" is nudged by the app for spoken answers)
        self.last_timeout = False           # True while on_confirm runs because the countdown ran out
        self._listen: tuple | None = None   # ("open", until, total) | ("busy", 0, 0) | None
        # bookkeeping
        self.origin = (0, 0)
<<<<<<< nuestro
        self.hit_rects: dict[str, tuple[float, float, float, float]] = {}
        # the window to talk without her name: ("open", until, total) counting down after her voice ends,
        # ("busy", 0, 0) while she listens anyway (working, speaking, a question pending), None when closed
        self.window: tuple | None = None
        self.t_woke = -99.0  # she heard her name: a green flash
        self.timer = GLib.timeout_add(16, self._tick)
        self.idle_frames = 0

    # ---------------------------------------------------------------- API
=======
        self._buttons: dict[str, tuple[float, float, float, float]] = {}  # screen rects painted last frame
        self._clock = now
        self._lazy = 0
        self.raton = None
        self.timer = GLib.timeout_add(FRAME_MS, self._frame)

    # ------------------------------------------------------------------------------------------------ public API
>>>>>>> linux
    def set_state(self, state: str, text: str | None = None) -> None:
        now = time.monotonic()
        if state != self.state:
            self.t_change = now
            if state == "error":
                self.t_error = now
            elif state == "done":
                self.t_done = now
        self.state = state
        self.text = theme.WORDS.get(state, "") if text is None else text
        if state in ("error", "done"):
            stamp = self.t_change

            def settle() -> bool:
                if self.state == state and self.t_change == stamp:
                    self.set_state("idle")
                return False

            GLib.timeout_add(4000, settle)

    def woke(self) -> None:
<<<<<<< nuestro
        """She heard her name: a short green burst on the Drop."""
=======
        """She heard her name: a green burst around the Drop."""
>>>>>>> linux
        self.t_woke = time.monotonic()

    def set_window(self, window: tuple | None) -> None:
        """The window to keep talking without her name: ("open", until, total) running down after her voice,
        ("busy", 0, 0) while she listens anyway, None when closed."""
        self._listen = window

    def set_level(self, level: float) -> None:
        self.raw_level = _clamp(level, 0.0, 1.0)

    def say(self, text: str) -> None:
        """Her words, typed on at a steady pace. A longer version of what is already there (a streamed reply)
        carries on typing from where it was."""
        if self.desvio is not None and self.desvio(text):
            self.bubble = None
            return
        cur = self.bubble
        if isinstance(cur, _Words) and cur.kind == "say" and text.startswith(cur.text[: max(0, len(cur.text) - 3)]):
            cur.text, cur.touched = text, time.monotonic()
            if len(text) > cur.typed:
                cur.full_since = None
            return
        self.bubble = _Words("say", text)

    def heard(self, text: str, hint: str = "") -> None:
        """His speech that was not for her, shown dim for a moment in his own bubble; `hint` says why
        («no me dijiste «Aura»») so a dropped sentence never goes unseen."""
        if text:
            self._his = _Words("heard", text, hint=hint)

    def transcript(self, text: str, live: bool = False) -> None:
        """What he says: live while he talks (with a caret), then the final words. Never covers hers."""
        if not text:
            return
        cur, now = self._his, time.monotonic()
        if cur is not None and cur.kind == "you" and now - cur.touched < 8:
            cur.text, cur.live, cur.touched = text, live, now
        else:
            self._his = _Words("you", text, live=live)

    def clear_bubble(self) -> None:
        self.bubble = self._his = None

    def fly_to(self, x: float, y: float, ripple: bool = True) -> None:
        if self.tip is None:
            self.tip = (x, y)
        else:
            self._glide = _Glide(self.tip, (x, y), self.speed, ripple)

    def ask(self, summary: str, seconds: float) -> None:
        self.confirm = {"summary": summary, "total": max(1.0, seconds), "start": time.monotonic(),
                        "held": 0.0, "hover_at": None}
        self.set_state("waiting", textos.ui("Esperándote"))

    def cancel_confirm(self) -> None:
        if self.confirm is not None:
            self._answer(False)

    # ------------------------------------------------------------------------------------------------ the question
    def _left(self, now: float) -> float:
        q = self.confirm
        held = q["held"] + (now - q["hover_at"] if q["hover_at"] is not None else 0.0)
        return q["total"] - (now - q["start"] - held)

    def _answer(self, approved: bool) -> None:
        q = self.confirm
        if q is None or (approved and time.monotonic() - q["start"] < 0.5):
            return  # a yes in the first half second is a stray click
        self.confirm = None
        self._buttons = {}
        self._shape_input()
        self.set_state("working" if approved else "idle")
        self.on_confirm(approved)

    def _set_hover(self, over: bool) -> None:
        """The countdown stands still while the pointer is on the chip."""
        q = self.confirm
        if q is None:
            return
        now = time.monotonic()
        if over and q["hover_at"] is None:
            q["hover_at"] = now
        elif not over and q["hover_at"] is not None:
            q["held"] += now - q["hover_at"]
            q["hover_at"] = None

    def _on_press(self, _w, ev) -> bool:
        x, y = ev.x + self.origin[0], ev.y + self.origin[1]
        actions = {"now": lambda: self._answer(True), "cancel": lambda: self._answer(False), "stop": self.on_stop}
        for name, act in actions.items():
            if name in self._buttons and _inside(self._buttons[name], x, y):
                act()
                return True
        chip = self._buttons.get("pill")
        return chip is not None and _inside(chip, x, y)

    def _on_motion(self, _w, ev) -> bool:
        chip = self._buttons.get("pill")
        self._set_hover(chip is not None and _inside(chip, ev.x + self.origin[0], ev.y + self.origin[1]))
        return False

    def _shape_input(self) -> None:
        """Clicks fall through the whole canvas, except on the chip when it has buttons."""
        gdk_win = self.get_window()
        if gdk_win is None:
            return
        chip = self._buttons.get("pill")
        region = cairo.Region()
        if chip is not None and (self.confirm is not None or self.state in ("working", "thinking")):
            x, y, w, h = chip
            ox, oy = self.origin
            region = cairo.Region(cairo.RectangleInt(int(x - ox - 2), int(y - oy - 2), int(w + 4), int(h + 4)))
        self.input_shape_combine_region(region)

    # ------------------------------------------------------------------------------------------------ each frame
    def _listening_window(self, now: float) -> bool:
        lw = self._listen
        return lw is not None and (lw[0] == "busy" or lw[1] > now)

    def _resting(self, now: float) -> bool:
        return (self.state == "idle" and self._glide is None and not self._ripples and self.bubble is None
                and self._his is None and self.confirm is None and not self._listening_window(now)
                and now - self.t_woke > WAKE_S)

    def _move(self, now: float, dt: float, goal) -> bool:
        """Advance the Drop one frame; True when it moved."""
        g = self._glide
        if g is not None:
            u = g.frac(now)
            self.tip = g.where(_ease(u))
            if u >= 1:
                if g.ripple:
                    self._ripples.append((g.b[0], g.b[1], now))
                self._glide = None
                self._still_until = now + PAUSE_AFTER_LANDING
                self.vel = [0.0, 0.0]
            return True
        tracking = self.follow or self.state == "listening"
        if not tracking or self.state in ("working", "waiting") or now < self._still_until:
            return False
        pos = self.tip
        for i in (0, 1):
            self.vel[i] += (STIFFNESS * (goal[i] - pos[i]) - DAMPING * self.vel[i]) * dt
        gap = abs(goal[0] - pos[0]) + abs(goal[1] - pos[1])
        if abs(self.vel[0]) + abs(self.vel[1]) <= 0.5 and gap <= 0.5:
            return False  # settled
        self.tip = (pos[0] + self.vel[0] * dt, pos[1] + self.vel[1] * dt)
        return True

    def _age(self, now: float, dt: float) -> None:
        """Mic level smoothing, ripples, bubbles and the countdown."""
        rate = 0.04 if self.raw_level > self.level else 0.18  # quick to rise, slow to fall
        self.level += (self.raw_level - self.level) * (1 - math.exp(-dt / rate))
        self._ripples = [r for r in self._ripples if now - r[2] < RIPPLE_S]
        if self._his is not None and self._his.expired(now):
            self._his = None
        hers = self.bubble
        if isinstance(hers, _Words):
            hers.typed = min(float(len(hers.text)), hers.typed + dt * LETTERS_PER_S)
            if hers.typed >= len(hers.text) and hers.full_since is None:
                hers.full_since = now
            if hers.expired(now):
                self.bubble = None
        if self.confirm is not None and self._left(now) <= 0:
            self.last_timeout = True
            try:
                self._answer(False)  # silence is a no
            finally:
                self.last_timeout = False

    def _pointer(self) -> tuple[float, float]:
        """The mouse, without asking the X server from this thread (see raton.py)."""
        if self.raton is None:
            self.raton = raton.Raton()
        p = self.raton.leer(max(1, self.get_scale_factor()))
        if p is not None:
            return p
        _scr, x, y = Gdk.Display.get_default().get_default_seat().get_pointer().get_position()  # no first answer yet
        return x, y

    def _frame(self) -> bool:
        now = time.monotonic()
        dt = min(0.05, now - self._clock)
        self._clock = now
        if not self.enabled and self.state == "idle" and self.confirm is None and self.bubble is None \
                and self._his is None:
            if self.get_visible():
                self.hide()
            if self.raton is not None:
                self.raton.despierto.clear()
            return True
        if self.raton is not None:
            self.raton.despierto.set()
        px, py = self._pointer()
        goal = (px + FROM_POINTER[0], py + FROM_POINTER[1])
        if self.tip is None:
            self.tip = goal
        if not self.follow and self._resting(now):
            # following is off: no second pointer at rest, and it starts from the pointer next time
            if self.get_visible():
                self.hide()
            self.tip, self.vel = goal, [0.0, 0.0]
            return True
        moved = self._move(now, dt, goal)
        self._age(now, dt)
        if moved or not self._resting(now):
            self._lazy = 0
        else:
            self._lazy += 1  # still and idle: only breathe, a third of the frames is enough
            if self._lazy % 3:
                return True
        origin = (int(self.tip[0] - ANCHOR[0]), int(self.tip[1] - ANCHOR[1]))
        if origin != self.origin:
            self.origin = origin
            self.move(*origin)
        if not self.get_visible():
            self.show_all()
            self._shape_input()
        self.canvas.queue_draw()
        return True

    # ------------------------------------------------------------------------------------------------ painting
    def _on_draw(self, _w, cr) -> bool:
        now = time.monotonic()
        cr.save()
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.restore()
        if self.tip is None:
            return True
        self._buttons = {}
        cr.translate(-self.origin[0], -self.origin[1])  # from here on, screen coordinates
        self._paint_trail(cr, now)
        self._paint_ripples(cr, now)
        self._paint_drop(cr, now)
        body = (self.tip[0] + BODY, self.tip[1] + BODY)
        top = self._paint_bubble(cr, now, body, self.bubble) if isinstance(self.bubble, _Words) else None
        if self._his is not None:
            self._paint_bubble(cr, now, body, self._his, over=top)
        if self.confirm is not None:
            self._paint_question(cr, now, body)
        elif self.state != "idle" and self.text:
            self._paint_status(cr, now, body)
        self._shape_input()
        return True

<<<<<<< nuestro
    def _draw_window(self, cr, now) -> None:
        """In the Drop's 28 box: the green burst when she hears her name, and the ring of the window to keep
        talking without it: full while she listens anyway, emptying as the seconds after her voice run out."""
        k = (now - self.t_woke) / 1.2
        if 0 <= k < 1:
            wc = C["wake"]
            cr.set_source_rgba(wc[0], wc[1], wc[2], 0.75 * (1 - k))
            cr.set_line_width(2.4)
            cr.arc(16, 16, 11 * (0.9 + 1.4 * k), 0, 2 * math.pi)
            cr.stroke()
        w = self.window
        if not self._window_open(now):
=======
    def _paint_trail(self, cr, now: float) -> None:
        g = self._glide
        if g is None:
            return
        r, gr, b = C["canopy"][:3]
        for i in range(12):
            at = now - (i + 1) * 0.022
            if at < g.t0:
                break
            k = i / 11
            x, y = g.where(_ease(g.frac(at)))
            cr.set_source_rgba(r, gr, b, 0.45 * (1 - k))
            cr.arc(x, y, 3.5 - 3 * k, 0, 2 * math.pi)
            cr.fill()

    def _paint_ripples(self, cr, now: float) -> None:
        for x, y, t0 in self._ripples:
            k = (now - t0) / RIPPLE_S
            _ring(cr, x, y, 13 * (0.4 + 1.2 * k), 2, (*C["canopy"][:3], 0.7 * (1 - k)))

    def _pose(self, now: float):
        """(tilt degrees, scale, dx, dy) of the body this frame: leaning into a glide, breathing at rest,
        a short shake on an error."""
        tilt, scale, dx, dy = 0.0, 1.0, 0.0, 0.0
        g = self._glide
        if g is not None:
            u = g.frac(now)
            hx, hy = g.heading(_ease(u))
            lean = (math.degrees(math.atan2(hy, hx)) + 135 + 180) % 360 - 180  # the tip points along the path
            arc = math.sin(math.pi * u)
            tilt = _clamp(lean * arc, -40, 40)
            scale = 1 + 0.12 * arc
        elif now - self.t_change >= 2:
            breath = math.sin(math.pi * (now - self.t_change - 2) / 3.6) ** 2
            scale = 1 + 0.035 * breath
            dy = -1.5 * breath
        since = now - self.t_error
        if self.state == "error" and since < 0.4:
            u = since / 0.4
            dx = 6 * math.sin(6 * math.pi * u) * (1 - u)
        return tilt, scale, dx, dy

    def _paint_drop(self, cr, now: float) -> None:
        tilt, scale, dx, dy = self._pose(now)
        cr.save()
        cr.translate(self.tip[0] + BODY + dx, self.tip[1] + BODY + dy)  # pivot on the body centre
        cr.rotate(math.radians(tilt))
        cr.scale(scale, scale)
        cr.translate(-16, -16)  # theme draws the Drop in a 28 box with the body centre at (16, 16)
        theme.draw_drop(cairo, cr, self.state, now, self.level, now - self.t_done)
        self._paint_wake(cr, now)
        cr.restore()

    def _paint_wake(self, cr, now: float) -> None:
        """Inside the Drop's box: the green burst on her name and the keep-talking ring (full and pulsing while
        she listens anyway, emptying as the seconds after her voice run out)."""
        green = C["wake"][:3]
        k = (now - self.t_woke) / WAKE_S
        if 0 <= k < 1:
            _ring(cr, 16, 16, 11 * (0.9 + 1.4 * k), 2.4, (*green, 0.75 * (1 - k)))
            theme.draw_glow(cairo, cr, (*green, 0.6 * (1 - k)), 8, 0)
        if not self._listening_window(now):
>>>>>>> linux
            return
        _ring(cr, 16, 16, 13.5, 2.6, (*green, 0.18))
        mode, until, total = self._listen
        if mode == "busy":
            _ring(cr, 16, 16, 13.5, 2.6, (*green, 0.65 + 0.3 * math.cos(2 * math.pi * now / 1.6)), round_cap=True)
        else:
            left = _clamp((until - now) / max(0.1, total), 0.0, 1.0)
            _ring(cr, 16, 16, 13.5, 2.6, (*green, 0.95), frac=left, round_cap=True)

    def _paint_status(self, cr, now: float, body) -> None:
        """The chip under the Drop: a state dot, the words, and a stop button while she works or thinks."""
        words = _text(cr, _shorten(self.text, 40 if self.state == "error" else 28), 12, "semibold")
        tw, th = words.get_pixel_size()
        stoppable = self.state in ("working", "thinking")
        h = 26
        w = 23 + tw + (29 if stoppable else 10)
        x, y = body[0] - w / 2, body[1] + CHIP_BELOW - h / 2
        _card(cr, x, y, w, h, h / 2)
        dot = theme.state_dot(self.state)
        glow = 0.55 + 0.45 * math.cos(2 * math.pi * now / 1.2) if self.state == "listening" else 1.0
        cr.set_source_rgba(dot[0], dot[1], dot[2], glow)
        cr.arc(x + 13, y + h / 2, 3, 0, 2 * math.pi)
        cr.fill()
        tx, ty = x + 23, y + (h - th) / 2
        _put(cr, words, tx, ty, C["ink"])
        if self.state == "thinking":  # a light sweep across the word
            at = (now % 1.1) / 1.1
            sweep = cairo.LinearGradient(tx, 0, tx + tw, 0)
            for off, a in ((at - 0.25, 0.0), (at, 0.9), (at + 0.25, 0.0)):
                sweep.add_color_stop_rgba(_clamp(off, 0, 1), *C["sky"][:3], a)
            cr.move_to(tx, ty)
            PangoCairo.layout_path(cr, words)
            cr.set_source(sweep)
            cr.fill()
        if stoppable:
            bx, by = x + w - 22, y + (h - 18) / 2
            cr.set_source_rgba(*C["ink"][:3], 0.10)
            cr.arc(bx + 9, by + 9, 9, 0, 2 * math.pi)
            cr.fill()
            theme.rounded(cr, bx + 5.5, by + 5.5, 7, 7, 1.5)
            cr.set_source_rgba(*C["ink"])
            cr.fill()
            self._buttons["stop"] = (bx, by, 18, 18)
        self._buttons["pill"] = (x, y, w, h)

    def _paint_question(self, cr, now: float, body) -> None:
        """The yes/no chip: countdown ring with seconds, what is asked, «en N s», Cancelar, Ahora."""
        q = self.confirm
        left = max(0.0, self._left(now))
        secs = math.ceil(left)
        ask = _text(cr, q["summary"], 12, "semibold", wrap=260)
        after = _text(cr, f"en {secs} s", 12)
        no = _text(cr, "Cancelar", 12, "semibold")
        yes = _text(cr, "Ahora", 12, "semibold")
        (aw, ah), (fw, fh), (nw, nh), (yw, yh) = (t.get_pixel_size() for t in (ask, after, no, yes))
        h = 34
        parts = [6, 22, 8, aw, 8, fw, 8, 1, 8, nw + 18, 8, yw + 12, 6]
        w = sum(parts)
        x, y = body[0] - w / 2, body[1] + CHIP_BELOW - h / 2
        mid = y + h / 2
        _card(cr, x, y, w, h, h / 2)
        # countdown
        rx = x + 17
        track = (*C["hold"][:3], 0.2) if q["hover_at"] is not None else (*C["ink"][:3], 0.12)
        _ring(cr, rx, mid, 10, 2.2, track)
        _ring(cr, rx, mid, 10, 2.2, C["hold"], frac=left / q["total"], round_cap=True)
        digits = _text(cr, str(secs), 11)
        digits.set_font_description(Pango.FontDescription.from_string("DejaVu Sans Mono Bold 8"))
        dw, dh = digits.get_pixel_size()
        _put(cr, digits, rx - dw / 2, mid - dh / 2, C["ink"])
        # the question and the time left
        cx = x + 36
        _put(cr, ask, cx, y + (h - ah) / 2, C["ink"])
        cx += aw + 8
        _put(cr, after, cx, y + (h - fh) / 2, C["ink2"])
        cx += fw + 8
        cr.set_source_rgba(*C["hairlineStrong"])
        cr.rectangle(cx, mid - 9, 1, 18)
        cr.fill()
        cx += 9
        # Cancelar: a soft pill; Ahora: accent text
        bw = nw + 18
        theme.rounded(cr, cx, mid - 11, bw, 22, 11)
        cr.set_source_rgba(*C["ink"][:3], 0.07)
        cr.fill()
        _put(cr, no, cx + 9, y + (h - nh) / 2, C["ink"])
        self._buttons["cancel"] = (cx, y, bw, h)
        cx += bw + 8
        _put(cr, yes, cx + 6, y + (h - yh) / 2, C["canopy"])
        self._buttons["now"] = (cx, y, yw + 12, h)
        self._buttons["pill"] = (x, y, w, h)

    def _paint_bubble(self, cr, now: float, body, words: _Words, over: float | None = None) -> float:
        """One bubble beside the Drop. Hers: white, «Aura», typed on, a tail toward the Drop. His: sky-tinted,
        «Tú» (plus a faint reason when it was not for her), grey italic with a caret while still a draft.
        `over`: the top of her bubble; his then sits above it. Returns this bubble's top."""
        his = words.his
        draft = words.kind == "you" and words.live
        if his:
            whole = shown = words.text if len(words.text) <= 160 else "…" + words.text[-159:]
        else:
            whole, shown = words.text, words.text[: int(words.typed) + 1]
        lines = 3 if his else 4
        body_lay = _text(cr, shown, 13.5, "medium", wrap=216, max_lines=lines, italic=draft)
        size_lay = _text(cr, whole, 13.5, "medium", wrap=216, max_lines=lines, italic=draft)
        label = "Tú" + (f" · {words.hint}" if words.hint else "") if his else "Aura"
        tag = _text(cr, label, 10.5, "semibold")
        tw, th = size_lay.get_pixel_size()
        gw, gh = tag.get_pixel_size()
        bw = max(tw, gw) + 24 + (4 if draft else 0)
        bh = th + gh + 20
        fade = words.fading(now)
        lift = -4 * fade
        left_side = self.tip[0] + 13 + 24 + 240 > Gdk.Screen.get_default().get_width()
        tail = 8
        bx = body[0] - 16 - tail - bw if left_side else body[0] + 16 + tail
        by = max(4, over - 8 - bh) if over is not None else body[1] - bh / 2 + lift
        r = min(14, bh / 2)
        cr.push_group()
        _card(cr, bx, by, bw, bh, r)
        if his:
            theme.rounded(cr, bx, by, bw, bh, r)
            cr.set_source_rgba(*C["sky"][:3], 0.16 if words.kind == "you" else 0.07)
            cr.fill()
        if over is None:  # the tail, pointing at the Drop
            cr.save()
            cr.translate(bx + bw if left_side else bx, body[1] + lift)
            cr.scale(1 if left_side else -1, 1)
            cr.move_to(-1, -5)
            cr.curve_to(-1, -5, 2, -1, tail, 0)
            cr.curve_to(2, 1, -1, 5, -1, 5)
            cr.close_path()
            cr.restore()
            cr.set_source_rgba(*C["material"])
            cr.fill()
        _put(cr, tag, bx + 12, by + 7, C["canopy"] if his else C["ink2"])
        dim = draft or words.kind == "heard"
        _put(cr, body_lay, bx + 12, by + 9 + gh, C["ink3"] if dim else C["ink"])
        if draft and (now * 2) % 2 < 1.4:  # blinking caret after the last word
            last = body_lay.get_line_readonly(body_lay.get_line_count() - 1)
            end_x = last.get_pixel_extents()[1].width
            cr.set_source_rgba(*C["canopy"])
            cr.rectangle(bx + 12 + end_x + 2, by + 9 + gh + th - 17, 1.5, 15)
            cr.fill()
        cr.pop_group_to_source()
        cr.paint_with_alpha(1 - fade)
        return by
