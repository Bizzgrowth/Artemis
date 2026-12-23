"""The Drop (Qt): Artemis's on-screen companion. Same behaviour and API as companion.py (GTK).

A small transparent, click-through, always-on-top window that rides with the Drop: it follows the pointer with a
spring, flies to where Artemis acts, shows a state pill under it, a speech bubble beside it (hers) and his words above
(Tú), and, when a step needs the user, a confirmation pill with a countdown (time-out means no). Clicks pass
through everywhere except the pill while it has buttons (Detener / Cancelar / Ahora) and the pointer is on it.
Its timer only runs while it is shown or has something to show."""

from __future__ import annotations

import math
import time
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QCursor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import piezas, tema

W, H = 760, 420  # the window; the tip sits at (AX, AY) inside it
AX, AY = 380, 170
REST = (24, 20)  # Drop tip offset from the pointer
SAY_CHARS = 240  # her bubble shows at most this much (7 lines of 260 px); longer answers scroll to the newest
K, DAMP = 120.0, 2 * math.sqrt(120.0) * 0.72
PILL_GAP = 37  # pill centre below the body centre
TYPE_CPS = 45.0  # characters per second the speech bubble types
FAST_MS, CALM_MS = 16, 48  # moving / idle and still (GTK drew every third frame then)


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
        self.ripple = True

    def point(self, e: float):
        (sx, sy), (cx, cy), (tx, ty) = self.s, self.c, self.t
        a, b, c = (1 - e) ** 2, 2 * (1 - e) * e, e * e
        return (a * sx + b * cx + c * tx, a * sy + b * cy + c * ty)

    def tangent(self, e: float):
        (sx, sy), (cx, cy), (tx, ty) = self.s, self.c, self.t
        return (2 * (1 - e) * (cx - sx) + 2 * e * (tx - cx), 2 * (1 - e) * (cy - sy) + 2 * e * (ty - cy))

    def progress(self, at: float) -> float:
        return max(0.0, min(1.0, (at - self.start) / self.dur))


class _Lay:
    """A laid-out text (Pango layout stand-in): lines, size, font."""

    def __init__(self, text: str, size: float, weight: str = "normal", width: int = -1, lines: int = 1,
                 italic: bool = False, fixed: bool = False):
        self.font: QFont = tema.font(size, weight, italic, fixed)
        self.lines, self.w, self.h, self.elided = tema.lines_of(text, self.font, width if width > 0 else 0,
                                                                lines)

    def size(self):
        return self.w, self.h

    def draw(self, p: QPainter, x: float, y: float, color) -> None:
        tema.draw_lines(p, x, y, self.lines, self.font, color)

    def path(self, x: float, y: float) -> QPainterPath:
        fm = tema.QFontMetricsF(self.font)
        path = QPainterPath()
        for i, s in enumerate(self.lines):
            path.addText(QPointF(x, y + fm.ascent() + i * fm.height()), self.font, s)
        return path


class Companion(QWidget):
    desvio = None  # optional callable(text) -> True when her words are shown elsewhere (the ticker, cintillo.py)

    def __init__(self, on_confirm: Callable[[bool], None], on_stop: Callable[[], None]):
        super().__init__(None)
        piezas.floating(self, through=True)
        self.setWindowTitle("Artemis gota")
        self.setFixedSize(W, H)
        self.on_confirm = on_confirm
        self.on_stop = on_stop
        self._enabled = True  # Settings: show the Drop
        self._follow = True  # Settings: follow the cursor when idle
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
        self.bubble: dict | None = None  # HER words (what Artemis says), beside the Drop
        self.ububble: dict | None = None  # HIS words (live transcript / final / dim chatter), above hers
        self.confirm: dict | None = None
        self.hold_until = 0.0
        self.last = time.monotonic()
        self.origin = (0, 0)
        self.hit_rects: dict[str, tuple[float, float, float, float]] = {}
        self.taking_input = False
        self._state_stamp = 0
        # the window to talk without her name: ("open", until, total) counting down after her voice ends,
        # ("busy", 0, 0) while she listens anyway (working, speaking, a question pending), None when closed
        self.window: tuple | None = None
        self.t_woke = -99.0  # she heard her name: a green flash
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self._wake()

    # ---------------------------------------------------------------- settings
    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, v) -> None:
        self._enabled = bool(v)
        self._wake()

    @property
    def follow(self) -> bool:
        return self._follow

    @follow.setter
    def follow(self, v) -> None:
        self._follow = bool(v)
        self._wake()

    def _wake(self) -> None:
        if not self.timer.isActive():
            self.last = time.monotonic()
            self.timer.start(FAST_MS)

    # ---------------------------------------------------------------- API
    def set_state(self, state: str, text: str | None = None) -> None:
        if state == "error" and self.state != "error":
            self.t_error = time.monotonic()
        if state == "done" and self.state != "done":
            self.t_done = time.monotonic()
        if state != self.state:
            self.t_change = time.monotonic()
        self.state = state
        self.text = piezas.tr(tema.WORDS.get(state, "")) if text is None else text
        if state in ("error", "done"):
            stamp = self.t_change
            QTimer.singleShot(4000, lambda: self.state == state and self.t_change == stamp
                              and self.set_state("idle"))
        self._wake()

    def set_level(self, level: float) -> None:
        self.raw_level = max(0.0, min(1.0, level))

    def woke(self) -> None:
        """She heard her name: a short green burst on the Drop."""
        self.t_woke = time.monotonic()
        self._wake()

    def set_window(self, window: tuple | None) -> None:
        """The ring around the pointer: open while he may talk without «Artemis» (aura_app.listen_window)."""
        if window != self.window:
            self.window = window
            if window is not None:
                self._wake()

    def _window_open(self, now: float) -> bool:
        w = self.window
        return w is not None and (w[0] == "busy" or w[1] > now)

    def say(self, text: str) -> None:
        """Types on at a steady pace. A longer version of the same text (a reply that streams in) keeps typing
        from where it is, no restart. When the ticker takes them (desvio), no bubble."""
        if self.desvio is not None and self.desvio(text):
            self.bubble = None
            return
        now = time.monotonic()
        b = self.bubble
        if b and b["kind"] == "say" and text.startswith(b["text"][: max(0, len(b["text"]) - 3)]):
            b["text"], b["last"] = text, now
            if len(text) > b["typed"]:
                b.pop("full_at", None)
            self._wake()
            return
        self.bubble = {"kind": "say", "text": text, "start": now, "last": now, "typed": 0.0}
        self._wake()

    def heard(self, text: str, hint: str = "") -> None:
        """His speech that was not for Artemis: shown dim for a moment (in HIS bubble, never over hers)."""
        if text:
            self.ububble = {"kind": "heard", "text": text, "start": time.monotonic(), "last": time.monotonic(),
                            "hint": hint}
            self._wake()

    def transcript(self, text: str, live: bool = False) -> None:
        """What he says: live while he talks (live=True, with a caret), then the final text."""
        if not text:
            return
        now = time.monotonic()
        u = self.ububble
        if u and u["kind"] == "you" and now - u["last"] < 8:
            u.update(text=text, last=now, live=live)
        else:
            self.ububble = {"kind": "you", "text": text, "start": now, "last": now, "live": live}
        self._wake()

    def clear_bubble(self) -> None:
        self.bubble = None
        self.ububble = None

    def fly_to(self, x: float, y: float, ripple: bool = True) -> None:
        if self.tip is None:
            self.tip = (x, y)
            self._wake()
            return
        self.flight = Flight(self.tip, (x, y), self.speed)
        self.flight.ripple = ripple
        self.trail_flight = self.flight
        self._wake()

    def ask(self, summary: str, seconds: float) -> None:
        self.confirm = {"summary": summary, "total": max(1.0, seconds), "start": time.monotonic(),
                        "paused": 0.0, "hover": None}
        self.set_state("waiting", piezas.tr("Esperándote"))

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
        self._input(False)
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

    def mousePressEvent(self, ev) -> None:  # noqa: N802
        x, y = ev.position().x(), ev.position().y()
        for name, (rx, ry, rw, rh) in list(self.hit_rects.items()):
            if rx <= x <= rx + rw and ry <= y <= ry + rh:
                if name == "now":
                    self._answer(True)
                elif name == "cancel":
                    self._answer(False)
                elif name == "stop":
                    self.on_stop()
                ev.accept()
                return
        ev.ignore()

    def _buttons(self):
        """The pill rect while it has buttons (the only place that takes clicks), else None."""
        pill = self.hit_rects.get("pill")
        if pill is not None and (self.confirm is not None or self.state in ("working", "thinking")):
            return pill
        return None

    def _input(self, on: bool) -> None:
        if on != self.taking_input:
            self.taking_input = on
            piezas.click_through(self, not on)

    # ---------------------------------------------------------------- motion
    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.05, now - self.last)
        self.last = now
        if not self._enabled and self.state == "idle" and self.confirm is None and self.bubble is None \
                and self.ububble is None:
            self._sleep()
            return
        pos = QCursor.pos()
        px, py = pos.x(), pos.y()
        target = (px + REST[0], py + REST[1])
        if self.tip is None:
            self.tip = target
        quiet = (self.state == "idle" and self.flight is None and not self.ripples and self.bubble is None
                 and self.ububble is None and self.confirm is None and not self._window_open(now)
                 and now - self.t_woke > 1.2)
        if quiet and not self._follow:
            # Only while it works: no second pointer at rest. Come back at the pointer.
            self.tip, self.vel = target, [0.0, 0.0]
            self._sleep()
            return
        moved = False
        if self.flight is not None:
            u = self.flight.progress(now)
            self.tip = self.flight.point(ease_in_out_cubic(u))
            moved = True
            if u >= 1:
                if self.flight.ripple:
                    self.ripples.append((self.flight.t[0], self.flight.t[1], now))
                self.flight = None
                self.trail_flight = None
                self.hold_until = now + 1.2
                self.vel = [0.0, 0.0]
        elif (self._follow or self.state in ("listening",) or self.follow_working) \
                and (self.state not in ("working", "waiting") or self.follow_working) and now >= self.hold_until:
            x, y = self.tip
            ax = K * (target[0] - x) - DAMP * self.vel[0]
            ay = K * (target[1] - y) - DAMP * self.vel[1]
            self.vel[0] += ax * dt
            self.vel[1] += ay * dt
            if abs(self.vel[0]) + abs(self.vel[1]) > 0.5 or abs(target[0] - x) + abs(target[1] - y) > 0.5:
                self.tip = (x + self.vel[0] * dt, y + self.vel[1] * dt)
                moved = True
        tau = 0.04 if self.raw_level > self.level else 0.18  # mic level: fast attack, slow release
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
        want = FAST_MS if animating else CALM_MS
        if self.timer.interval() != want:
            self.timer.setInterval(want)
        self._apartar()
        ox, oy = int(self.tip[0] - AX), int(self.tip[1] - AY)
        if (ox, oy) != self.origin or not self.isVisible():
            self.origin = (ox, oy)
            self.move(ox, oy)
        if self.width() != W or self.height() != H:
            # Half on one monitor and half on another with another scale (his laptop at 150 %, the HP at 100 %),
            # Windows rescales the window and Qt keeps the wrong size: 507x280 instead of 760x420, and every
            # bubble past that was cut (23/12)
            self.resize(W, H)
        if not self.isVisible():
            self.show()
            self.taking_input = True
            self._input(False)
        # the pill takes clicks only while the pointer is on it (the rest of the window lets them through)
        lx, ly = px - self.origin[0], py - self.origin[1]
        pill = self._buttons()
        inside = pill is not None and pill[0] - 2 <= lx <= pill[0] + pill[2] + 2 and pill[1] - 2 <= ly <= pill[1] + pill[3] + 2
        self._input(inside)
        pr = self.hit_rects.get("pill")
        self._hover(pr is not None and pr[0] <= lx <= pr[0] + pr[2] and pr[1] <= ly <= pr[1] + pr[3])
        self.update()

    # the Drop and its bubbles take about this much room around the tip (logical px): body, pill, bubble beside it
    ROOM = (-28, -30, 300, 150)

    def _apartar(self) -> None:
        """Never over what she is pointing at or drawing: if the Drop (with its bubble) would cover a drawing, it
        moves to the nearest free side of it, on screen, and stays there while the drawing lasts."""
        try:
            from . import dibujo
            zonas = dibujo.get().zonas() if dibujo._instance is not None else []
        except Exception:  # noqa: BLE001
            return
        if not zonas:
            return
        x, y = self.tip
        dx, dy, rw, rh = self.ROOM

        def hits(tx, ty):
            return any(tx + dx < zx + zw + 12 and zx - 12 < tx + dx + rw and ty + dy < zy + zh + 12
                       and zy - 12 < ty + dy + rh for zx, zy, zw, zh in zonas)

        if not hits(x, y):
            return
        scr = self.screen().availableGeometry() if self.screen() else None
        cands = []
        for zx, zy, zw, zh in zonas:
            cands += [(zx - dx - rw - 16, y), (zx + zw - dx + 16, y), (x, zy + zh - dy + 16), (x, zy - dy - rh - 16)]
        free = [(cx, cy) for cx, cy in cands if not hits(cx, cy) and (
            scr is None or (scr.left() <= cx + dx and cx + dx + rw <= scr.right()
                            and scr.top() <= cy + dy and cy + dy + rh <= scr.bottom()))]
        if free:
            self.tip = min(free, key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)
            self.vel = [0.0, 0.0]
            self.flight = None
            self.hold_until = time.monotonic() + 0.5

    def _sleep(self) -> None:
        """Nothing to show: hide and stop the timer (an API call wakes it)."""
        if self.isVisible():
            self.hide()
        self._input(False)
        self.timer.stop()

    def hideEvent(self, ev) -> None:  # noqa: N802
        super().hideEvent(ev)
        self.taking_input = False

    # ---------------------------------------------------------------- drawing
    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        try:
            self.render_into(p, time.monotonic())
        finally:
            p.end()

    def render_into(self, p: QPainter, now: float) -> None:
        """One frame, window-local (also used by the tests to render without a screen)."""
        ox, oy = self.origin
        self.hit_rects = {}
        if self.tip is None:
            return
        f = self.trail_flight  # trail
        if f is not None:
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(1, 13):
                at = now - i * 0.022
                if at < f.start:
                    break
                k = (i - 1) / 11
                px, py = f.point(ease_in_out_cubic(f.progress(at)))
                p.setBrush(tema.qc("canopy", 0.45 * (1 - k)))
                p.drawEllipse(QPointF(px - ox, py - oy), (7 - 6 * k) / 2, (7 - 6 * k) / 2)
        for rx, ry, t0 in self.ripples:  # click ripples
            k = (now - t0) / 0.6
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(tema.qc("canopy", max(0.0, 0.7 * (1 - k))), 2))
            r = 13 * (0.4 + 1.2 * k)
            p.drawEllipse(QPointF(rx - ox, ry - oy), r, r)

        tipx, tipy = self.tip[0] - ox, self.tip[1] - oy
        bodyc = (tipx + 13, tipy + 13)
        p.save()  # the Drop
        p.translate(tipx - 3, tipy - 3)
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
        p.translate(16 + shake, 16 - 1.5 * breath)
        p.rotate(tilt)
        s = scale * (1 + 0.035 * breath)
        p.scale(s, s)
        p.translate(-16, -16)
        tema.draw_drop(p, self.state, now, self.level, now - self.t_done)
        self._draw_window(p, now)
        p.restore()

        top = None  # two bubbles, never mixed: hers beside the Drop, his stacked above (sky tint, «Tú»)
        if self.bubble:
            top = self._draw_bubble(p, now, bodyc, self.bubble)
        if self.ububble:
            self._draw_bubble(p, now, bodyc, self.ububble, above=top)
        if self.confirm is not None:  # pill: confirmation, or the state label
            self._draw_confirm(p, now, bodyc)
        elif self.state != "idle" and self.text:
            self._draw_label(p, now, bodyc)

    def _draw_window(self, p: QPainter, now: float) -> None:
        """In the Drop's 28 box: the green burst when she hears her name, and the ring of the window to keep
        talking without it: full and pulsing while she listens anyway, emptying as the seconds after her voice
        run out. No ring: only her name wakes her."""
        k = (now - self.t_woke) / 1.2
        if 0 <= k < 1:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(tema.qc("wake", 0.75 * (1 - k)), 2.4))
            r = 11 * (0.9 + 1.4 * k)
            p.drawEllipse(QPointF(16, 16), r, r)
        w = self.window
        if not self._window_open(now):
            return
        r = 13.5
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(tema.qc("wake", 0.18), 2.6))
        p.drawEllipse(QPointF(16, 16), r, r)
        if w[0] == "busy":
            frac, alpha = 1.0, 0.65 + 0.3 * math.cos(2 * math.pi * now / 1.6)
        else:
            frac, alpha = max(0.0, min(1.0, (w[1] - now) / max(0.1, w[2]))), 0.95
        pen = QPen(tema.qc("wake", alpha), 2.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        # Qt angles: 1/16 degree, counter-clockwise from 3 o'clock; from 12 o'clock, clockwise
        p.drawArc(QRectF(16 - r, 16 - r, 2 * r, 2 * r), 90 * 16, -int(round(360 * 16 * frac)))

    def _draw_label(self, p: QPainter, now, bodyc) -> None:
        text = self.text
        limit = 40 if self.state == "error" else 28
        if len(text) > limit:
            text = text[: limit - 1].rsplit(" ", 1)[0] + "…"
        lay = _Lay(text, 12, "semibold")
        tw, th = lay.size()
        stop = self.state in ("working", "thinking")
        w = 10 + 6 + 7 + tw + (7 + 18 + 4 if stop else 10)
        h = 26
        x, y = self._fit(bodyc[0] - w / 2, bodyc[1] + PILL_GAP - h / 2, w, h)
        tema.surface(p, x, y, w, h, h / 2)
        dot = tema.state_dot(self.state)
        alpha = 0.55 + 0.45 * math.cos(2 * math.pi * now / 1.2) if self.state == "listening" else 1.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tema.qc(dot, alpha))
        p.drawEllipse(QPointF(x + 10 + 3, y + h / 2), 3, 3)
        tx = x + 10 + 6 + 7
        lay.draw(p, tx, y + (h - th) / 2, "ink")
        if self.state == "thinking":
            phase = (now % 1.1) / 1.1
            g = QLinearGradient(tx, 0, tx + max(1.0, tw), 0)
            for off, a in ((phase - 0.25, 0), (phase, 0.9), (phase + 0.25, 0)):
                g.setColorAt(max(0.0, min(1.0, off)), tema.qc("sky", a))
            p.fillPath(lay.path(tx, y + (h - th) / 2), g)
        if stop:
            bx, by = x + w - 4 - 18, y + (h - 18) / 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tema.qc("ink", 0.10))
            p.drawEllipse(QPointF(bx + 9, by + 9), 9, 9)
            p.setBrush(tema.qc("ink"))
            p.drawRoundedRect(QRectF(bx + 5.5, by + 5.5, 7, 7), 1.5, 1.5)
            self.hit_rects["stop"] = (bx, by, 18, 18)
        self.hit_rects["pill"] = (x, y, w, h)

    def _draw_confirm(self, p: QPainter, now, bodyc) -> None:
        c = self.confirm
        rem = max(0.0, self._remaining(now))
        secs = math.ceil(rem)
        summ = _Lay(c["summary"], 12, "semibold", width=260, lines=1)
        sw, sh = summ.size()
        inn = _Lay(f"en {secs} s", 12)
        iw, ih = inn.size()
        can = _Lay("Cancelar", 12, "semibold")
        cw, ch = can.size()
        nowl = _Lay("Ahora", 12, "semibold")
        nw, nh = nowl.size()
        h = 34
        w = 6 + 22 + 8 + sw + 8 + iw + 8 + 1 + 8 + (cw + 18) + 8 + (nw + 12) + 6
        x, y = self._fit(bodyc[0] - w / 2, bodyc[1] + PILL_GAP - h / 2, w, h)
        tema.surface(p, x, y, w, h, h / 2)
        rx, ry = x + 6 + 11, y + h / 2  # countdown ring
        hover = c["hover"] is not None
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(tema.qc("hold", 0.2) if hover else tema.qc("ink", 0.12), 2.2))
        p.drawEllipse(QPointF(rx, ry), 10, 10)
        frac = rem / c["total"]
        if frac > 0:
            pen = QPen(tema.qc("hold"), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(QRectF(rx - 10, ry - 10, 20, 20), 90 * 16, -int(360 * 16 * frac))
        num = _Lay(str(secs), 11, "bold", fixed=True)
        nw2, nh2 = num.size()
        num.draw(p, rx - nw2 / 2, ry - nh2 / 2, "ink")
        cx = x + 6 + 22 + 8
        summ.draw(p, cx, y + (h - sh) / 2, "ink")
        cx += sw + 8
        inn.draw(p, cx, y + (h - ih) / 2, "ink2")
        cx += iw + 8
        p.fillRect(QRectF(cx, y + (h - 18) / 2, 1, 18), tema.qc("hairlineStrong"))
        cx += 1 + 8
        bw = cw + 18
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tema.qc("ink", 0.07))
        p.drawRoundedRect(QRectF(cx, y + (h - 22) / 2, bw, 22), 11, 11)
        can.draw(p, cx + 9, y + (h - ch) / 2, "ink")
        self.hit_rects["cancel"] = (cx, y, bw, h)
        cx += bw + 8
        nowl.draw(p, cx + 6, y + (h - nh) / 2, "canopy")
        self.hit_rects["now"] = (cx, y, nw + 12, h)
        self.hit_rects["pill"] = (x, y, w, h)

    def _screen_box(self) -> tuple[float, float, float, float]:
        """(left, top, right, bottom), global logical px: the free area of the monitor under the Drop's tip."""
        scr = piezas.screen_at(*(self.tip or (0, 0)))
        if scr is None:
            return (-1e9, -1e9, 1e9, 1e9)
        g = scr.availableGeometry()
        return (g.left(), g.top(), g.right() + 1, g.bottom() + 1)

    def _fit(self, x: float, y: float, w: float, h: float) -> tuple[float, float]:
        """A box drawn at window-local (x, y), moved the least so it is whole on the Drop's monitor and window."""
        ox, oy = self.origin
        sl, st, sr, sb = self._screen_box()
        sl, sr = max(sl - ox, 4), min(sr - ox, W - 4)
        st, sb = max(st - oy, 4), min(sb - oy, H - 4)
        return max(sl, min(x, sr - w)), max(st, min(y, sb - h))

    @staticmethod
    def _stay(b) -> float:
        return 3 + 0.04 * len(b["text"].split())

    def _draw_bubble(self, p: QPainter, now, bodyc, b, above=None):
        """One bubble. Hers (kind say): white material, «Artemis», types on. His (you / heard): sky-tinted, «Tú»,
        live caret while he talks; dim when it was not for her. above: the top y of her bubble, his goes over it.
        Returns this bubble's top y."""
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
        lines = 3 if mine else 7
        width = 216 if mine else 260
        if not mine and len(shown) > SAY_CHARS:  # a long answer is never cut: it scrolls, the newest words show
            shown = "…" + shown[-(SAY_CHARS - 1):]
        draft = mine and kind == "you" and bool(b.get("live"))  # the ear's draft: grey italic until final
        lay = _Lay(shown, 13.5, "medium", width=width, lines=lines, italic=draft)
        full = lay if mine else _Lay(text if len(text) <= SAY_CHARS else "…" + text[-(SAY_CHARS - 1):], 13.5,
                                     "medium", width=width, lines=lines, italic=draft)
        tag_text = "Tú" if mine else "Artemis"
        if mine and b.get("hint"):
            tag_text += f" · {b['hint']}"
        tag = _Lay(tag_text, 10.5, "semibold")
        tw, th = full.size()
        gw, gh = tag.size()
        live = mine and b.get("live")
        caret = 4 if live else 0
        bw = max(tw, gw) + 24 + caret
        bh = th + gh + 20
        # The screen the Drop is on (several monitors, any layout or scale): the bubble stays inside it on every
        # side, and inside this window. 21/12: with the pointer near the top-left of his left monitor the bubble
        # went past the edge and was cut.
        ox, oy = self.origin
        sl, st, sr, sb = self._screen_box()
        sl, sr = max(sl - ox, 4), min(sr - ox, W - 4)
        st, sb = max(st - oy, 4), min(sb - oy, H - 4)
        tail = 8
        flip = bodyc[0] + 16 + tail + bw > sr
        if flip and bodyc[0] - 16 - tail - bw < sl:  # no room on either side: the side with more room
            flip = (bodyc[0] - sl) > (sr - bodyc[0])
        bx = bodyc[0] - 16 - tail - bw if flip else bodyc[0] + 16 + tail
        bx = max(sl, min(bx, sr - bw))
        by = above - 8 - bh if above is not None else bodyc[1] - bh / 2 + drift
        by = max(st, min(by, sb - bh))
        p.save()
        p.setOpacity(max(0.0, alpha))
        rad = min(14, bh / 2)
        tema.surface(p, bx, by, bw, bh, rad)
        if mine:  # sky tint: his voice
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tema.qc("sky", 0.16 if kind == "you" else 0.07))
            p.drawPath(tema.rounded(bx, by, bw, bh, rad))
        if above is None:
            cy = bodyc[1] + drift
            edge = bx + bw if flip else bx
            outer = edge + tail if flip else edge - tail
            sgn = 1 if flip else -1
            path = QPainterPath(QPointF(edge - sgn * 1, cy - 5))
            path.cubicTo(edge - sgn * 1, cy - 5, edge + sgn * 2, cy - 1, outer, cy)
            path.cubicTo(edge + sgn * 2, cy + 1, edge - sgn * 1, cy + 5, edge - sgn * 1, cy + 5)
            path.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tema.qc("material"))
            p.drawPath(path)
        tag.draw(p, bx + 12, by + 7, "canopy" if mine else "ink2")
        color = "ink3" if draft else ("ink" if kind in ("say", "you") else "ink3")
        lay.draw(p, bx + 12, by + 9 + gh, color)
        if live and (now * 2) % 2 < 1.4:
            fm = tema.QFontMetricsF(lay.font)
            lw = fm.horizontalAdvance(lay.lines[-1]) if lay.lines else 0
            p.fillRect(QRectF(bx + 12 + lw + 2, by + 9 + gh + th - 17, 1.5, 15), tema.qc("canopy"))
        p.restore()
        return by
