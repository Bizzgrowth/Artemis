"""The Drop: Aura's on-screen companion.

A small transparent, click-through, always-on-top window that rides with the
Drop: it follows the pointer with a spring, flies to where Aura acts,
shows a state pill under it, a speech bubble beside it and, when a step needs
the user, a confirmation pill with a countdown (time-out means no).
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

import theme  # noqa: E402
from theme import C  # noqa: E402

W, H = 760, 420  # the window; the tip sits at (AX, AY) inside it
AX, AY = 380, 170
REST = (24, 20)  # Drop tip offset from the pointer
K, DAMP = 120.0, 2 * math.sqrt(120.0) * 0.72
PILL_GAP = 37  # pill centre below the body centre


def ease_in_out_cubic(u: float) -> float:
    return 4 * u * u * u if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2


class Flight:
    def __init__(self, s, t, speed: float = 1.0):
        self.s, self.t = s, t
        dx, dy = t[0] - s[0], t[1] - s[1]
        d = math.hypot(dx, dy) or 1.0
        n = (-dy / d, dx / d)
        if n[1] > 0 or (n[1] == 0 and n[0] > 0):
            n = (-n[0], -n[1])
        lift = min(0.22 * d, 110)
        self.c = ((s[0] + t[0]) / 2 + n[0] * lift, (s[1] + t[1]) / 2 + n[1] * lift)
        self.dur = max(0.55, min(1.2, d / 900)) / speed
        self.start = time.monotonic()

    def point(self, e: float):
        (sx, sy), (cx, cy), (tx, ty) = self.s, self.c, self.t
        a, b, c = (1 - e) ** 2, 2 * (1 - e) * e, e * e
        return (a * sx + b * cx + c * tx, a * sy + b * cy + c * ty)

    def tangent(self, e: float):
        (sx, sy), (cx, cy), (tx, ty) = self.s, self.c, self.t
        return (2 * (1 - e) * (cx - sx) + 2 * e * (tx - cx), 2 * (1 - e) * (cy - sy) + 2 * e * (ty - cy))

    def progress(self, at: float) -> float:
        return max(0.0, min(1.0, (at - self.start) / self.dur))


TYPE_CPS = 45.0  # characters per second the speech bubble types


class Companion(Gtk.Window):
    def __init__(self, on_confirm: Callable[[bool], None], on_stop: Callable[[], None]):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.on_confirm = on_confirm
        self.on_stop = on_stop
        self.set_default_size(W, H)
        self.set_app_paintable(True)
        self.set_keep_above(True)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        self.composited = visual is not None and screen.is_composited()
        if self.composited:
            self.set_visual(visual)
        self.area = Gtk.DrawingArea()
        self.area.connect("draw", self._draw)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK
                        | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("button-press-event", self._click)
        self.connect("motion-notify-event", self._motion)
        self.connect("leave-notify-event", lambda *_: self._hover(False))
        self.add(self.area)

        self.enabled = True  # Settings: show the Drop
        self.follow = True  # Settings: follow the cursor when idle
        self.follow_working = False
        self.last_timeout = False  # Drive: the real pointer goes to each target, so ride with it
        self.speed = 1.0
        self.state = "idle"
        self.text = ""
        self.t_change = time.monotonic()
        self.t_error = 0.0
        self.t_done = 0.0
        self.raw_level = 0.0
        self.level = 0.0
        self.tip = None  # global position of the tip
        self.vel = [0.0, 0.0]
        self.flight: Flight | None = None
        self.trail_flight: Flight | None = None
        self.ripples: list[tuple[float, float, float]] = []
        self.bubble: dict | None = None  # HER words (what Aura says), beside the Drop
        self.ububble: dict | None = None  # HIS words (live transcript / final / dim chatter), stacked above hers
        self.confirm: dict | None = None
        self.hold_until = 0.0
        self.last = time.monotonic()
        self.origin = (0, 0)
        self.hit_rects: dict[str, tuple[float, float, float, float]] = {}
        # the window to talk without her name: ("open", until, total) counting down after her voice ends,
        # ("busy", 0, 0) while she listens anyway (working, speaking, a question pending), None when closed
        self.window: tuple | None = None
        self.t_woke = -99.0  # she heard her name: a green flash
        self.timer = GLib.timeout_add(16, self._tick)
        self.idle_frames = 0

    # ---------------------------------------------------------------- API
    def set_state(self, state: str, text: str | None = None) -> None:
        if state == "error" and self.state != "error":
            self.t_error = time.monotonic()
        if state == "done" and self.state != "done":
            self.t_done = time.monotonic()
        if state != self.state:
            self.t_change = time.monotonic()
        self.state = state
        self.text = theme.WORDS.get(state, "") if text is None else text
        if state in ("error", "done"):
            stamp = self.t_change
            GLib.timeout_add(4000, lambda: (self.state == state and self.t_change == stamp
                                             and self.set_state("idle")) and False)

    def woke(self) -> None:
        """She heard her name: a short green burst on the Drop."""
        self.t_woke = time.monotonic()

    def set_window(self, window: tuple | None) -> None:
        self.window = window

    def _window_open(self, now: float) -> bool:
        w = self.window
        return w is not None and (w[0] == "busy" or w[1] > now)

    def set_level(self, level: float) -> None:
        self.raw_level = max(0.0, min(1.0, level))

    def say(self, text: str) -> None:
        """Types on at a steady pace. A longer version of the same text (a
        reply that streams in) keeps typing from where it is, no restart."""
        now = time.monotonic()
        b = self.bubble
        if b and b["kind"] == "say" and text.startswith(b["text"][: max(0, len(b["text"]) - 3)]):
            b["text"], b["last"] = text, now
            b.pop("full_at", None) if len(text) > b["typed"] else None
            return
        self.bubble = {"kind": "say", "text": text, "start": now, "last": now, "typed": 0.0}

    def heard(self, text: str, hint: str = "") -> None:
        """His speech that was not for Aura: shown dim for a moment (in HIS bubble, never over hers). hint: a
        faint reason in the label («no me dijiste «Aura»»), so a dropped sentence is never invisible."""
        if text:
            self.ububble = {"kind": "heard", "text": text, "start": time.monotonic(), "last": time.monotonic(),
                            "hint": hint}

    def transcript(self, text: str, live: bool = False) -> None:
        """What he says: live while he talks (live=True, with a caret), then the final text. His own bubble:
        it never replaces what Aura is saying."""
        if not text:
            return
        now = time.monotonic()
        u = self.ububble
        if u and u["kind"] == "you" and now - u["last"] < 8:
            u.update(text=text, last=now, live=live)
        else:
            self.ububble = {"kind": "you", "text": text, "start": now, "last": now, "live": live}

    def clear_bubble(self) -> None:
        self.bubble = None
        self.ububble = None

    def fly_to(self, x: float, y: float, ripple: bool = True) -> None:
        if self.tip is None:
            self.tip = (x, y)
            return
        self.flight = Flight(self.tip, (x, y), self.speed)
        self.flight.ripple = ripple
        self.trail_flight = self.flight

    def ask(self, summary: str, seconds: float) -> None:
        self.confirm = {"summary": summary, "total": max(1.0, seconds), "start": time.monotonic(),
                        "paused": 0.0, "hover": None}
        self.set_state("waiting", "Esperándote")

    def cancel_confirm(self) -> None:
        if self.confirm is not None:
            self._answer(False)

    # ---------------------------------------------------------------- confirm
    def _remaining(self, now: float) -> float:
        c = self.confirm
        paused = c["paused"] + ((now - c["hover"]) if c["hover"] else 0.0)
        return c["total"] - (now - c["start"] - paused)

    def _answer(self, approved: bool) -> None:
        c = self.confirm
        if c is None:
            return
        if approved and time.monotonic() - c["start"] < 0.5:
            return  # approvals in the first 0.5 s do not count
        self.confirm = None
        self._input_shape()
        self.set_state("working" if approved else "idle")
        self.on_confirm(approved)

    def _hover(self, inside: bool) -> None:
        c = self.confirm
        if c is None:
            return
        now = time.monotonic()
        if inside and c["hover"] is None:
            c["hover"] = now
        elif not inside and c["hover"] is not None:
            c["paused"] += now - c["hover"]
            c["hover"] = None

    def _local(self, ev):
        return ev.x, ev.y

    def _click(self, _w, ev) -> bool:
        x, y = self._local(ev)
        for name, (rx, ry, rw, rh) in self.hit_rects.items():
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                if name == "now":
                    self._answer(True)
                elif name == "cancel":
                    self._answer(False)
                elif name == "stop":
                    self.on_stop()
                return True
        return False

    def _motion(self, _w, ev) -> bool:
        x, y = self._local(ev)
        inside = any(n == "pill" and rx <= x <= rx + rw and ry <= y <= ry + rh
                     for n, (rx, ry, rw, rh) in self.hit_rects.items())
        self._hover(inside)
        return False

    def _input_shape(self) -> None:
        """Clicks pass through everywhere except the pill (only when it has buttons)."""
        win = self.get_window()
        if win is None:
            return
        region = cairo.Region()
        pill = self.hit_rects.get("pill")
        if pill is not None and (self.confirm is not None or self.state in ("working", "thinking")):
            x, y, w, h = pill
            region = cairo.Region(cairo.RectangleInt(int(x - 2), int(y - 2), int(w + 4), int(h + 4)))
        self.input_shape_combine_region(region)

    # ---------------------------------------------------------------- motion
    def _pointer(self):
        seat = Gdk.Display.get_default().get_default_seat()
        _screen, x, y = seat.get_pointer().get_position()
        return x, y

    def _tick(self) -> bool:
        now = time.monotonic()
        dt = min(0.05, now - self.last)
        self.last = now
        if not self.enabled and self.state == "idle" and self.confirm is None and self.bubble is None \
                and self.ububble is None:
            if self.get_visible():
                self.hide()
            return True
        px, py = self._pointer()
        target = (px + REST[0], py + REST[1])
        if self.tip is None:
            self.tip = target
        quiet = (self.state == "idle" and self.flight is None and not self.ripples and self.bubble is None
                 and self.ububble is None and self.confirm is None and not self._window_open(now)
                 and now - self.t_woke > 1.2)
        if quiet and not self.follow:
            # Only while it works: no second pointer at rest. Come back at the pointer.
            if self.get_visible():
                self.hide()
            self.tip, self.vel = target, [0.0, 0.0]
            return True
        moved = False
        if self.flight is not None:
            u = self.flight.progress(now)
            self.tip = self.flight.point(ease_in_out_cubic(u))
            moved = True
            if u >= 1:
                if getattr(self.flight, "ripple", True):
                    self.ripples.append((self.flight.t[0], self.flight.t[1], now))
                self.flight = None
                self.trail_flight = None
                self.hold_until = now + 1.2
                self.vel = [0.0, 0.0]
        elif (self.follow or self.state in ("listening",) or self.follow_working) \
                and (self.state not in ("working", "waiting") or self.follow_working) and now >= self.hold_until:
            x, y = self.tip
            ax = K * (target[0] - x) - DAMP * self.vel[0]
            ay = K * (target[1] - y) - DAMP * self.vel[1]
            self.vel[0] += ax * dt
            self.vel[1] += ay * dt
            if abs(self.vel[0]) + abs(self.vel[1]) > 0.5 or abs(target[0] - x) + abs(target[1] - y) > 0.5:
                self.tip = (x + self.vel[0] * dt, y + self.vel[1] * dt)
                moved = True
        # mic level: fast attack, slow release
        tau = 0.04 if self.raw_level > self.level else 0.18
        self.level += (self.raw_level - self.level) * (1 - math.exp(-dt / tau))
        self.ripples = [r for r in self.ripples if now - r[2] < 0.6]
        u = self.ububble
        if u and ((u["kind"] == "heard" and now - u["last"] > (4.0 if u.get("hint") else 2.5))
                  or (u["kind"] == "you" and now - u["last"] > (12 if u.get("live") else 6 + 0.05 * len(u["text"])))):
            self.ububble = None
        if self.bubble and self.bubble["kind"] == "say":
            b = self.bubble
            b["typed"] = min(float(len(b["text"])), b["typed"] + dt * TYPE_CPS)
            if b["typed"] >= len(b["text"]):
                b.setdefault("full_at", now)
            if "full_at" in b and now - max(b["full_at"], b["last"]) > self._stay(b) + 0.4:
                self.bubble = None
        if self.confirm is not None and self._remaining(now) <= 0:
            self.last_timeout = True
            self._answer(False)  # time-out means no
            self.last_timeout = False
        animating = (moved or self.state != "idle" or self.ripples or self.bubble is not None
                     or self.ububble is not None or self.confirm is not None or self._window_open(now)
                     or now - self.t_woke < 1.2)
        if not animating:
            # Idle and still: breathe at a lower frame rate.
            self.idle_frames += 1
            if self.idle_frames % 3:
                return True
        else:
            self.idle_frames = 0
        ox, oy = int(self.tip[0] - AX), int(self.tip[1] - AY)
        if (ox, oy) != self.origin:
            self.origin = (ox, oy)
            self.move(ox, oy)
        if not self.get_visible():
            self.show_all()
            self._input_shape()
        self.area.queue_draw()
        return True

    # ---------------------------------------------------------------- drawing
    def _layout(self, cr, text: str, size: float, weight: str = "normal", width: int = -1, lines: int = 1,
                italic: bool = False):
        lay = PangoCairo.create_layout(cr)
        fd = Pango.FontDescription.from_string(f"{theme.SANS.split(',')[0]} {size}")
        fd.set_family(theme.SANS)
        fd.set_absolute_size(size * Pango.SCALE)
        if italic:
            fd.set_style(Pango.Style.ITALIC)
        fd.set_weight({"normal": Pango.Weight.NORMAL, "medium": Pango.Weight.MEDIUM,
                       "semibold": Pango.Weight.SEMIBOLD}[weight])
        lay.set_font_description(fd)
        if width > 0:
            lay.set_width(int(width * Pango.SCALE))
            lay.set_wrap(Pango.WrapMode.WORD_CHAR)
        lay.set_height(-lines)
        lay.set_ellipsize(Pango.EllipsizeMode.END)
        lay.set_text(text, -1)
        return lay

    def _surface(self, cr, x, y, w, h, r) -> None:
        # Two soft shadows, then the material, then a hairline border.
        for alpha, blur, dy in ((0.16, 9, 6), (0.10, 1, 1)):
            for i in range(3):
                spread = blur * (i + 1) / 3
                theme.rounded(cr, x - spread / 2, y + dy - spread / 2 + 1, w + spread, h + spread, r + spread / 2)
                cr.set_source_rgba(0, 0, 0, alpha / 3)
                cr.fill()
        theme.rounded(cr, x, y, w, h, r)
        cr.set_source_rgba(*C["material"])
        cr.fill_preserve()
        cr.set_source_rgba(*C["hairline"])
        cr.set_line_width(1)
        cr.stroke()

    def _draw(self, _w, cr) -> bool:
        now = time.monotonic()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        ox, oy = self.origin
        self.hit_rects = {}

        # trail
        f = self.trail_flight
        if f is not None:
            for i in range(1, 13):
                at = now - i * 0.022
                if at < f.start:
                    break
                k = (i - 1) / 11
                px, py = f.point(ease_in_out_cubic(f.progress(at)))
                cr.set_source_rgba(*C["canopy"][:3], 0.45 * (1 - k))
                cr.arc(px - ox, py - oy, (7 - 6 * k) / 2, 0, 2 * math.pi)
                cr.fill()
        # click ripples
        for rx, ry, t0 in self.ripples:
            k = (now - t0) / 0.6
            cr.set_source_rgba(*C["canopy"][:3], 0.7 * (1 - k))
            cr.set_line_width(2)
            cr.arc(rx - ox, ry - oy, 13 * (0.4 + 1.2 * k), 0, 2 * math.pi)
            cr.stroke()

        tipx, tipy = self.tip[0] - ox, self.tip[1] - oy
        bodyc = (tipx + 13, tipy + 13)

        # the Drop
        cr.save()
        cr.translate(tipx - 3, tipy - 3)
        tilt, scale = 0.0, 1.0
        if self.flight is not None:
            u = self.flight.progress(now)
            dx, dy = self.flight.tangent(ease_in_out_cubic(u))
            ang = math.degrees(math.atan2(dy, dx)) + 135
            ang = (ang + 180) % 360 - 180
            tilt = max(-40, min(40, ang * math.sin(math.pi * u)))
            scale = 1 + 0.12 * math.sin(math.pi * u)
        breath = 0.0
        if self.flight is None and now - self.t_change >= 2:
            breath = (1 - math.cos(2 * math.pi * (now - self.t_change - 2) / 3.6)) / 2
        shake = 0.0
        if self.state == "error" and now - self.t_error < 0.4:
            u = (now - self.t_error) / 0.4
            shake = 6 * math.sin(u * 3 * 2 * math.pi) * (1 - u)
        cr.translate(16 + shake, 16 - 1.5 * breath)
        cr.rotate(math.radians(tilt))
        s = scale * (1 + 0.035 * breath)
        cr.scale(s, s)
        cr.translate(-16, -16)
        theme.draw_drop(cairo, cr, self.state, now, self.level, now - self.t_done)
        self._draw_window(cr, now)
        cr.restore()

        # two bubbles, never mixed: hers beside the Drop, his stacked above (sky tint, «Tú»)
        top = None
        if self.bubble:
            top = self._draw_bubble(cr, now, bodyc, self.bubble)
        if self.ububble:
            self._draw_bubble(cr, now, bodyc, self.ububble, above=top)

        # pill: confirmation, or the state label
        if self.confirm is not None:
            self._draw_confirm(cr, now, bodyc)
        elif self.state != "idle" and self.text:
            self._draw_label(cr, now, bodyc)
        self._input_shape()
        return True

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
            return
        wc = C["wake"]
        r = 13.5
        cr.set_line_width(2.6)
        cr.set_source_rgba(wc[0], wc[1], wc[2], 0.18)
        cr.arc(16, 16, r, 0, 2 * math.pi)
        cr.stroke()
        if w[0] == "busy":
            frac = 1.0
            alpha = 0.65 + 0.3 * math.cos(2 * math.pi * now / 1.6)
        else:
            frac = max(0.0, min(1.0, (w[1] - now) / max(0.1, w[2])))
            alpha = 0.95
        cr.set_source_rgba(wc[0], wc[1], wc[2], alpha)
        cr.set_line_cap(1)
        cr.arc(16, 16, r, -math.pi / 2, -math.pi / 2 + 2 * math.pi * frac)
        cr.stroke()
        cr.set_line_cap(0)

    def _draw_label(self, cr, now, bodyc) -> None:
        text = self.text
        limit = 40 if self.state == "error" else 28
        if len(text) > limit:
            text = text[: limit - 1].rsplit(" ", 1)[0] + "…"
        lay = self._layout(cr, text, 12, "semibold")
        tw, th = lay.get_pixel_size()
        stop = self.state in ("working", "thinking")
        w = 10 + 6 + 7 + tw + (7 + 18 + 4 if stop else 10)
        h = 26
        x = bodyc[0] - w / 2
        y = bodyc[1] + PILL_GAP - h / 2
        self._surface(cr, x, y, w, h, h / 2)
        dot = theme.state_dot(self.state)
        alpha = 0.55 + 0.45 * math.cos(2 * math.pi * now / 1.2) if self.state == "listening" else 1.0
        cr.set_source_rgba(dot[0], dot[1], dot[2], alpha)
        cr.arc(x + 10 + 3, y + h / 2, 3, 0, 2 * math.pi)
        cr.fill()
        tx = x + 10 + 6 + 7
        cr.move_to(tx, y + (h - th) / 2)
        cr.set_source_rgba(*C["ink"])
        PangoCairo.show_layout(cr, lay)
        if self.state == "thinking":
            phase = (now % 1.1) / 1.1
            g = cairo.LinearGradient(tx, 0, tx + tw, 0)
            for off, a in ((phase - 0.25, 0), (phase, 0.9), (phase + 0.25, 0)):
                g.add_color_stop_rgba(max(0, min(1, off)), *C["sky"][:3], a)
            cr.move_to(tx, y + (h - th) / 2)
            PangoCairo.layout_path(cr, lay)
            cr.set_source(g)
            cr.fill()
        if stop:
            bx, by = x + w - 4 - 18, y + (h - 18) / 2
            cr.set_source_rgba(*C["ink"][:3], 0.10)
            cr.arc(bx + 9, by + 9, 9, 0, 2 * math.pi)
            cr.fill()
            theme.rounded(cr, bx + 5.5, by + 5.5, 7, 7, 1.5)
            cr.set_source_rgba(*C["ink"])
            cr.fill()
            self.hit_rects["stop"] = (bx, by, 18, 18)
        self.hit_rects["pill"] = (x, y, w, h)

    def _draw_confirm(self, cr, now, bodyc) -> None:
        c = self.confirm
        rem = max(0.0, self._remaining(now))
        secs = math.ceil(rem)
        summ = self._layout(cr, c["summary"], 12, "semibold")
        summ.set_width(260 * Pango.SCALE)
        sw, sh = summ.get_pixel_size()
        inn = self._layout(cr, f"en {secs} s", 12)
        iw, ih = inn.get_pixel_size()
        can = self._layout(cr, "Cancelar", 12, "semibold")
        cw, ch = can.get_pixel_size()
        nowl = self._layout(cr, "Ahora", 12, "semibold")
        nw, nh = nowl.get_pixel_size()
        h = 34
        w = 6 + 22 + 8 + sw + 8 + iw + 8 + 1 + 8 + (cw + 18) + 8 + (nw + 12) + 6
        x = bodyc[0] - w / 2
        y = bodyc[1] + PILL_GAP - h / 2
        self._surface(cr, x, y, w, h, h / 2)
        # countdown ring
        rx, ry = x + 6 + 11, y + h / 2
        hover = c["hover"] is not None
        cr.set_line_width(2.2)
        if hover:
            cr.set_source_rgba(*C["hold"][:3], 0.2)
        else:
            cr.set_source_rgba(*C["ink"][:3], 0.12)
        cr.arc(rx, ry, 10, 0, 2 * math.pi)
        cr.stroke()
        cr.set_source_rgba(*C["hold"])
        cr.set_line_cap(1)
        frac = rem / c["total"]
        if frac > 0:
            cr.arc(rx, ry, 10, -math.pi / 2, -math.pi / 2 + 2 * math.pi * frac)
            cr.stroke()
        num = self._layout(cr, str(secs), 11, "semibold")
        num.set_font_description(Pango.FontDescription.from_string("DejaVu Sans Mono Bold 8"))
        nw2, nh2 = num.get_pixel_size()
        cr.move_to(rx - nw2 / 2, ry - nh2 / 2)
        cr.set_source_rgba(*C["ink"])
        PangoCairo.show_layout(cr, num)
        cx = x + 6 + 22 + 8
        cr.move_to(cx, y + (h - sh) / 2)
        PangoCairo.show_layout(cr, summ)
        cx += sw + 8
        cr.move_to(cx, y + (h - ih) / 2)
        cr.set_source_rgba(*C["ink2"])
        PangoCairo.show_layout(cr, inn)
        cx += iw + 8
        cr.set_source_rgba(*C["hairlineStrong"])
        cr.rectangle(cx, y + (h - 18) / 2, 1, 18)
        cr.fill()
        cx += 1 + 8
        bw = cw + 18
        theme.rounded(cr, cx, y + (h - 22) / 2, bw, 22, 11)
        cr.set_source_rgba(*C["ink"][:3], 0.07)
        cr.fill()
        cr.move_to(cx + 9, y + (h - ch) / 2)
        cr.set_source_rgba(*C["ink"])
        PangoCairo.show_layout(cr, can)
        self.hit_rects["cancel"] = (cx, y, bw, h)
        cx += bw + 8
        cr.move_to(cx + 6, y + (h - nh) / 2)
        cr.set_source_rgba(*C["canopy"])
        PangoCairo.show_layout(cr, nowl)
        self.hit_rects["now"] = (cx, y, nw + 12, h)
        self.hit_rects["pill"] = (x, y, w, h)

    @staticmethod
    def _stay(b) -> float:
        return 3 + 0.04 * len(b["text"].split())

    def _draw_bubble(self, cr, now, bodyc, b, above=None):
        """One bubble. Hers (kind say): white material, «Aura», types on. His (you / heard): sky-tinted, «Tú»,
        live caret while he talks; dim when it was not for her. above: the top y of her bubble, his goes over
        it. Returns this bubble's top y."""
        text = b["text"]
        kind = b["kind"]
        mine = kind != "say"
        alpha, drift = 1.0, 0.0
        if kind == "say":
            shown = text[: int(b.get("typed", len(text))) + 1]
            if "full_at" in b:
                over = now - max(b["full_at"], b["last"]) - self._stay(b)
                if over > 0:
                    k = min(1.0, over / 0.4)
                    alpha, drift = 1 - k, -4 * k
        else:
            shown = text if len(text) <= 160 else "…" + text[-159:]  # live text: the newest words
        lines = 3 if mine else 4
        draft = mine and kind == "you" and bool(b.get("live"))  # the ear's local draft: grey italic until final
        lay = self._layout(cr, shown, 13.5, "medium", width=216, lines=lines, italic=draft)
        full = self._layout(cr, shown if mine else text, 13.5, "medium", width=216, lines=lines, italic=draft)
        label = "Tú" if mine else "Aura"
        if mine and b.get("hint"):
            label += f" · {b['hint']}"
        tag = self._layout(cr, label, 10.5, "semibold")
        tw, th = full.get_pixel_size()
        gw, gh = tag.get_pixel_size()
        live = mine and b.get("live")
        caret = 4 if live else 0
        bw = max(tw, gw) + 24 + caret
        bh = th + gh + 20
        screen_w = Gdk.Screen.get_default().get_width()
        flip = self.tip is not None and self.tip[0] + 13 + 24 + 240 > screen_w
        tail = 8
        bx = bodyc[0] - 16 - tail - bw if flip else bodyc[0] + 16 + tail
        if above is not None:  # his words over hers, same side, a small gap
            by = max(4, above - 8 - bh)
        else:
            by = bodyc[1] - bh / 2 + drift
        cr.push_group()
        self._surface(cr, bx, by, bw, bh, min(14, bh / 2))
        if mine:  # sky tint: his voice
            theme.rounded(cr, bx, by, bw, bh, min(14, bh / 2))
            cr.set_source_rgba(*C["sky"][:3], 0.16 if kind == "you" else 0.07)
            cr.fill()
        if above is None:
            cy = bodyc[1] + drift
            edge = bx + bw if flip else bx
            outer = edge + tail if flip else edge - tail
            sgn = 1 if flip else -1
            cr.move_to(edge - sgn * 1, cy - 5)
            cr.curve_to(edge - sgn * 1, cy - 5, edge + sgn * 2, cy - 1, outer, cy)
            cr.curve_to(edge + sgn * 2, cy + 1, edge - sgn * 1, cy + 5, edge - sgn * 1, cy + 5)
            cr.close_path()
            cr.set_source_rgba(*C["material"])
            cr.fill()
        cr.move_to(bx + 12, by + 7)
        cr.set_source_rgba(*(C["canopy"] if mine else C["ink2"]))
        PangoCairo.show_layout(cr, tag)
        cr.move_to(bx + 12, by + 9 + gh)
        cr.set_source_rgba(*(C["ink3"] if draft else C["ink"] if kind in ("say", "you") else C["ink3"]))
        PangoCairo.show_layout(cr, lay)
        if live:
            line = lay.get_line_count() - 1
            _ink, logical = lay.get_line_readonly(line).get_pixel_extents()
            if (now * 2) % 2 < 1.4:
                cr.set_source_rgba(*C["canopy"])
                cr.rectangle(bx + 12 + logical.width + 2, by + 9 + gh + th - 17, 1.5, 15)
                cr.fill()
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)
        return by
