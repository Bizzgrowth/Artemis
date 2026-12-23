"""The ticker: what Artemis answers in writing, passing from right to left under her wave (the HUD), like a news strip.

One strip, one text. A text that grows (an answer that streams in) keeps passing, the new words join its tail; what she
says after HE spoke replaces what was there; anything else she adds queues behind. The words are drawn once and only
moved afterwards, on the screen's own frame clock: hidden = no timer, no drawing.

    t = Cintillo()                 # GTK thread, no window until the first text
    t.say(text) / t.turno() / t.clear()      # any thread / he spoke: the next text starts clean / away at once
    t.active, t.leyendo            # still on screen / still words to come in from the right
"""
from __future__ import annotations

import math
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

BG = (10 / 255, 22 / 255, 38 / 255, 0.90)
EDGE = (125 / 255, 211 / 255, 252 / 255, 0.55)  # light blue
INK = (0.93, 0.98, 1.0)
WIDTH, SHARE = 960, 0.62  # the strip: this wide, and never more than this share of the screen
FADE = 0.25
MARGIN = 46  # px at each end where words fade in and out
CHUNK = 220  # characters per drawn piece (a picture has a maximum width)
MAX_CHARS = 3000
GAP = "      •      "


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


class Cintillo:
    def __init__(self, below=None):
        self.below = below  # fn() -> (monitor work area, y where the strip starts) or None
        self.on_change = None  # fn(): it appeared or it is gone (GTK thread)
        self.speed = 180.0  # px/s
        self.size = 22  # px
        self.win = None
        self.text = ""  # the text being shown (the last one, if several are queued)
        self.pieces: list = []  # [surface, width]
        self.tail = 0.0  # width of all the pieces
        self.x = 0.0  # where the first one starts
        self.w, self.h = WIDTH, 44
        self.alpha = 0.0
        self.closing = False
        self._new_turn = True
        self._last = 0
        self._tick_id = 0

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
        GLib.idle_add(self._say, text)

    def clear(self) -> None:
        GLib.idle_add(self._clear)

    def style(self, speed=None, size=None) -> None:
        if speed:
            self.speed = max(40.0, min(600.0, float(speed)))
        if size:
            self.size = max(12, min(48, int(size)))

    # ---------------------------------------------------------------- text
    def _clear(self) -> bool:
        self._new_turn = True
        if self.pieces:
            self.closing = True  # fades out, still moving
        return False

    def _say(self, text: str) -> bool:
        text = _plain(text)[:MAX_CHARS]
        if not text:
            return False
        more = crecido(self.text, text) if self.active and self.text and not self._new_turn else None
        if more is not None:
            self._new_turn = False
            self.text = text if more else self.text
            if more:
                self._add(more)
            return False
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
        return False

    def _add(self, s: str) -> None:
        scale = self.win.get_scale_factor() if self.win is not None else 1
        while s:
            cut = len(s) if len(s) <= CHUNK else (s.rfind(" ", 1, CHUNK) + 1 or CHUNK)
            part, s = s[:cut], s[cut:]
            probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
            lay = self._layout(probe, part)
            w, h = lay.get_pixel_size()
            w = max(1, w)
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(w * scale), int(self.h * scale))
            surf.set_device_scale(scale, scale)
            cr = cairo.Context(surf)
            cr.set_source_rgb(*INK)
            cr.move_to(0, (self.h - h) / 2)
            PangoCairo.show_layout(cr, self._layout(cr, part))
            self.pieces.append((surf, w))
            self.tail += w

    def _layout(self, cr, s: str):
        lay = PangoCairo.create_layout(cr)
        d = Pango.FontDescription("Inter, Ubuntu, Sans")
        d.set_absolute_size(self.size * Pango.SCALE)
        d.set_weight(Pango.Weight.MEDIUM)
        lay.set_font_description(d)
        lay.set_single_paragraph_mode(True)
        lay.set_text(s, -1)
        return lay

    # ---------------------------------------------------------------- window
    def _ensure(self) -> None:
        if self.win is not None:
            return
        win = Gtk.Window(type=Gtk.WindowType.POPUP)  # never in the taskbar, never takes the keyboard
        win.set_app_paintable(True)
        win.set_keep_above(True)
        win.set_accept_focus(False)
        win.set_focus_on_map(False)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
        win.set_title("Artemis")
        visual = win.get_screen().get_rgba_visual()
        if visual is not None:
            win.set_visual(visual)
        win.connect("draw", self._draw)
        for sig in ("realize", "map"):
            win.connect(sig, lambda w: w.get_window() and w.get_window().input_shape_combine_region(
                cairo.Region(), 0, 0))  # every click goes through
        self.win = win

    def _place(self) -> None:
        got = self.below() if self.below is not None else None
        if got is None:
            mon = Gdk.Display.get_default().get_primary_monitor() or Gdk.Display.get_default().get_monitor(0)
            got = (mon.get_workarea(), mon.get_workarea().y + 96)
        area, y = got
        self.w, self.h = int(min(WIDTH, area.width * SHARE)), int(self.size * 2)
        self.win.set_size_request(self.w, self.h)
        self.win.resize(self.w, self.h)
        self.win.move(area.x + (area.width - self.w) // 2, int(y))

    def _show(self) -> None:
        self.closing = False
        if not self.win.get_visible():
            self.alpha = 0.0
            self.win.show()
            if self.on_change is not None:
                self.on_change()
        if not self._tick_id:
            self._last = 0
            self._tick_id = self.win.add_tick_callback(self._frame)

    def _frame(self, _w, clock) -> bool:
        now = clock.get_frame_time()
        dt = min(0.1, (now - self._last) / 1e6) if self._last else 0.0
        self._last = now
        self.x -= self.speed * dt
        while self.pieces and self.x + self.pieces[0][1] < 0:  # passed: its picture is freed
            w = self.pieces.pop(0)[1]
            self.x += w
            self.tail -= w
        if not self.pieces:
            self.closing = True
        self.alpha = max(0.0, self.alpha - dt / FADE) if self.closing else min(1.0, self.alpha + dt / FADE)
        if self.closing and self.alpha <= 0.0:
            self.pieces, self.tail, self.text = [], 0.0, ""
            self._tick_id = 0
            self.win.hide()
            if self.on_change is not None:
                self.on_change()
            return False
        self.win.queue_draw()
        return True

    def _draw(self, _w, cr) -> bool:
        scale = self.win.get_scale_factor()
        w, h, r = self.w, self.h, self.h / 2 - 1
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.new_sub_path()
        cr.arc(w - r - 1, h / 2, r, -math.pi / 2, math.pi / 2)
        cr.arc(r + 1, h / 2, r, math.pi / 2, 3 * math.pi / 2)
        cr.close_path()
        cr.set_source_rgba(*BG[:3], BG[3] * self.alpha)
        cr.fill_preserve()
        cr.set_source_rgba(*EDGE[:3], EDGE[3] * self.alpha)
        cr.set_line_width(1.2)
        cr.stroke()
        cr.push_group()
        x = round(self.x * scale) / scale  # whole pixels: the letters stay sharp while they move
        for surf, pw in self.pieces:
            if x + pw > 0 and x < w:
                cr.set_source_surface(surf, x, 0)
                cr.paint()
            x += pw
            if x > w:
                break
        cr.pop_group_to_source()
        g = cairo.LinearGradient(0, 0, w, 0)
        m = MARGIN / w
        for at, a in ((0.012, 0.0), (m, 1.0), (1 - m, 1.0), (0.988, 0.0)):
            g.add_color_stop_rgba(at, 0, 0, 0, a * self.alpha)
        cr.mask(g)
        return True
