"""Artemis's voice: a luminous filled wave, "Siri style", at the top centre of the screen.

Three overlapping translucent waves (smooth sines, mirrored above and below a centre line,
tapered to zero at both ends by (1 - x^2)^2) are blended additively, so where they overlap
they glow brighter; a thin bright line runs along the centre. Everything is vector, drawn
straight into the window at full device resolution (no cached bitmaps, no scaling).
The three waves follow the low / mid / high groups of the voice spectrum (the plain level
when no fresh spectrum arrives).

  listening   your voice: bluer, driven by set_user_level / set_user_spectrum
  speaking    Artemis's voice: whiter-cyan, driven by set_aura_level / set_aura_spectrum
  thinking    a calm, low breathing wave
  idle        fade-out 0.6 s after 1.2 s; hidden = no timer, no drawing (0 CPU)

Interface:

    hud = Hud()                          # create in the GTK thread (Hud(eco=True): 20 fps)
    hud.set_mode("idle" | "listening" | "thinking" | "speaking")
    hud.set_user_level(0..1)             # microphone level (any thread)
    hud.set_aura_level(0..1)             # TTS playback level (any thread)
    hud.set_user_spectrum(bands)         # optional: 8..16 floats 0..1, low -> high frequency
    hud.set_aura_spectrum(bands)         # optional: same, for Artemis's voice
    hud.set_text(user=None, aura=None)   # accepted for compatibility; not drawn
    hud.cintillo.say(text)               # her written answer passes under the wave (cintillo.py)
    hud.hide_now()
    hud.spectrum_bands(pcm, rate, n=16)  # helper: int16 mono PCM bytes -> n bands 0..1

Window: POPUP (override-redirect), RGBA visual, click-through, keep-above, no taskbar.
"""

from __future__ import annotations

import math
import threading
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import cintillo  # noqa: E402
import gtk_safe  # noqa: E402


def _hex(h: str, a: float = 1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def _mix(a, b, t: float):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


# light cool blues only
BLUE = _hex("#60A5FA")
SKY = _hex("#7DD3FC")
ICE = _hex("#A5F3FC")
CORE = _hex("#E0F7FF")
# colours of the three waves while listening (bluer) and speaking (whiter-cyan)
COL_LISTEN = (BLUE, SKY, ICE)
COL_SPEAK = (SKY, ICE, CORE)

W, H = 500, 76  # window (logical px)
OX, OY = W / 2, H / 2  # centre of the line
HALF = 240  # the wave reaches this far to each side (480 px wide)
AMP_MAX = 34  # tallest half-height (68 px in total)
TOP_GAP = 18  # top of the tallest wave to the top of the monitor's work area
FPS_MS = 33  # 30 fps
FPS_MS_ECO = 50  # 20 fps
FADE_IN, FADE_OUT, LINGER = 0.25, 0.6, 1.2
MODES = ("idle", "listening", "thinking", "speaking")
TAU = 2 * math.pi
NB = 12  # internal spectrum bands
SPEC_STALE = 0.3  # seconds without a spectrum before falling back to the level
STEP = 4.0  # px between path samples
XN = [-1 + 2 * k / int(2 * HALF / STEP) for k in range(int(2 * HALF / STEP) + 1)]
XS = [OX + HALF * x for x in XN]
ENV = [(1 - x * x) ** 2 for x in XN]
# waves: (cycles across the width, speed, phase, amplitude share, alpha)
WAVES = ((1.4, 1.00, 0.0, 1.00, 0.46), (2.3, -1.35, 2.1, 0.78, 0.42), (3.4, 1.75, 4.2, 0.55, 0.38))
GROUPS = ((0, 4), (4, 8), (8, 12))  # spectrum bands (of NB) driving wave 0 / 1 / 2


def _smooth(u: float) -> float:
    u = 0.0 if u < 0 else 1.0 if u > 1 else u
    return u * u * (3 - 2 * u)


def _approach(cur: float, target: float, dt: float, tau: float) -> float:
    return cur + (target - cur) * (1 - math.exp(-dt / tau))


def _resample(bands, n: int = NB) -> list[float]:
    vals = []
    for b in bands:
        try:
            vals.append(max(0.0, min(1.0, float(b))))
        except (TypeError, ValueError):
            vals.append(0.0)
    if not vals:
        return [0.0] * n
    if len(vals) == 1:
        return vals * n
    out = []
    for i in range(n):
        p = i * (len(vals) - 1) / (n - 1)
        j = min(int(p), len(vals) - 2)
        f = p - j
        out.append(vals[j] * (1 - f) + vals[j + 1] * f)
    return out


def spectrum_bands(pcm: bytes, rate: int, n: int = 16) -> list[float]:
    """n log-spaced voice bands (90 Hz .. 7 kHz, capped at Nyquist) from mono int16 PCM,
    each 0..1 (about -60 dBFS -> 0, -18 dBFS -> 1). Cheap: one real FFT of the frame
    (e.g. 32 ms = 512 samples at 16 kHz, 768 at 24 kHz). Needs numpy."""
    try:
        import numpy as np
    except Exception:
        return [0.0] * n
    x = np.frombuffer(pcm, dtype=np.int16)
    if x.size < 64:
        return [0.0] * n
    win = np.hanning(x.size).astype(np.float32)
    x = x.astype(np.float32) / 32768.0 * win
    amp = np.abs(np.fft.rfft(x)) * (2.0 / float(win.sum()))  # a sine of amplitude A reads as A
    df = rate / x.size
    edges = np.geomspace(90.0, min(7000.0, rate / 2 - df), n + 1)
    out = []
    for i in range(n):
        lo = int(edges[i] / df)
        hi = max(lo + 1, int(edges[i + 1] / df))
        e = float(np.sqrt(np.mean(amp[lo:hi] ** 2)))
        db = 20 * math.log10(e + 1e-9)
        out.append(max(0.0, min(1.0, (db + 60.0) / 42.0)))
    return out


class Hud:
    """Artemis's voice wave. Create in the GTK thread; the setters are safe from any thread."""

    def __init__(self, scale: float = 1.0, eco: bool = False):
        self.enabled = True  # Settings switch: False keeps it hidden
        self.eco = bool(eco)
        self.frame_ms = FPS_MS_ECO if eco else FPS_MS
        self.k = max(0.6, min(2.0, float(scale)))  # extra size factor on top of GDK's scale
        self._lock = threading.Lock()
        self.mode = "idle"
        self._idle_since = time.monotonic()
        self._user_raw = 0.0
        self._aura_raw = 0.0
        self._aura_t = 0.0  # last TTS level (a soft fallback envelope if none arrive)
        self._user_spec: list[float] | None = None
        self._aura_spec: list[float] | None = None
        self._user_spec_t = 0.0
        self._aura_spec_t = 0.0
        self.user_text = ""  # remembered only; nothing is drawn
        self.aura_text = ""
        self.alpha = 0.0
        self.lu = 0.0  # smoothed levels
        self.la = 0.0
        self.bands = [0.0] * NB  # smoothed spectrum being shown
        self.think = 0.0  # mode blends 0..1
        self.speak = 0.0
        self.energy = 0.0
        self.phase_u = 0.0  # the user's wave and Artemis's move on their own clocks
        self.phase_a = 0.0
        self._last = time.monotonic()
        self._timer = 0
        self._wake_pending = False
        self.frame = 0
        self._fb = None
        self._origin = None
        self.win = None
        self.cintillo = cintillo.Cintillo(below=self._below)
        self.composited = True
        self._line_grad = cairo.LinearGradient(OX - HALF, 0, OX + HALF, 0)  # centre line fades at both ends
        for u, al in ((0.0, 0.0), (0.2, 0.7), (0.5, 1.0), (0.8, 0.7), (1.0, 0.0)):
            self._line_grad.add_color_stop_rgba(u, *CORE[:3], al)

    # ------------------------------------------------------------ public API
    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            mode = "idle"
        with self._lock:
            if mode == self.mode:
                return
            self.mode = mode
            if mode == "idle":
                self._idle_since = time.monotonic()
        if mode != "idle":
            self._wake()

    def set_user_level(self, level: float) -> None:
        try:
            self._user_raw = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            pass

    def set_aura_level(self, level: float) -> None:
        try:
            self._aura_raw = max(0.0, min(1.0, float(level)))
            self._aura_t = time.monotonic()
        except (TypeError, ValueError):
            pass

    def set_user_spectrum(self, bands) -> None:
        """8..16 floats 0..1 from low to high frequency (any thread). Optional."""
        try:
            self._user_spec = _resample(list(bands))
            self._user_spec_t = time.monotonic()
        except TypeError:
            pass

    def set_aura_spectrum(self, bands) -> None:
        """8..16 floats 0..1 from low to high frequency (any thread). Optional."""
        try:
            self._aura_spec = _resample(list(bands))
            self._aura_spec_t = time.monotonic()
            self._aura_t = time.monotonic()
        except TypeError:
            pass

    def set_text(self, user: str | None = None, aura: str | None = None) -> None:
        """Accepted for interface compatibility; nothing is drawn."""
        if user is not None:
            self.user_text = str(user)
        if aura is not None:
            self.aura_text = str(aura)

    def hide_now(self) -> None:
        """Hide at once, without fading. Safe from any thread."""
        with self._lock:
            self.mode = "idle"
            self._idle_since = 0.0
        self.cintillo.clear()
        GLib.idle_add(self._hide_now)

    spectrum_bands = staticmethod(spectrum_bands)

    # ------------------------------------------------------------ window
    def _wake(self) -> None:
        if self._timer or self._wake_pending or not self.enabled:
            return
        self._wake_pending = True
        GLib.idle_add(self._start)

    def _ensure_window(self) -> None:
        if self.win is not None:
            return
        win = Gtk.Window(type=Gtk.WindowType.POPUP)  # override-redirect: no taskbar, no focus
        win.set_app_paintable(True)
        win.set_decorated(False)
        win.set_keep_above(True)
        win.set_accept_focus(False)
        win.set_focus_on_map(False)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
        win.set_title("Artemis")
        screen = win.get_screen()
        visual = screen.get_rgba_visual()
        self.composited = visual is not None and screen.is_composited()
        if visual is not None:
            win.set_visual(visual)
        win.set_size_request(int(W * self.k), int(H * self.k))
        win.resize(int(W * self.k), int(H * self.k))
        win.connect("draw", self._on_draw)
        win.connect("realize", lambda _w: self._click_through())
        win.connect("map", lambda _w: self._click_through())
        self.win = win

    def _click_through(self) -> None:
        win = self.win
        if win is not None and win.get_window() is not None:
            win.input_shape_combine_region(cairo.Region())  # empty: every click goes through

    @staticmethod
    def _area():
        """Work area of the monitor he is on."""
        display = Gdk.Display.get_default()
        try:
            _s, x, y = display.get_default_seat().get_pointer().get_position()
            mon = display.get_monitor_at_point(x, y)
        except Exception:
            mon = display.get_primary_monitor() or display.get_monitor(0)
        return mon.get_workarea() if mon is not None else None

    def _below(self):
        """Where her written words pass: right under the tallest wave."""
        area = self._area()
        return None if area is None else (area, area.y + (TOP_GAP + 2 * AMP_MAX + 6) * self.k)

    def _place(self) -> None:
        area = self._area()
        if area is None:
            return
        ox = area.x + int((area.width - W * self.k) / 2)
        oy = area.y + int((TOP_GAP - (OY - AMP_MAX)) * self.k)
        if (ox, oy) != self._origin:
            self._origin = (ox, oy)
            self.win.move(ox, oy)

    def _start(self) -> bool:
        self._wake_pending = False
        if self._timer or not self.enabled or (self.mode == "idle" and self.alpha <= 0):
            return False
        self._ensure_window()
        if not self.win.get_visible():
            self._place()
            self.win.show()
            self._click_through()
        self._last = time.monotonic()
        self._timer = GLib.timeout_add(self.frame_ms, self._tick)
        return False

    def _hide_now(self) -> bool:
        self.alpha = 0.0
        self._timer = gtk_safe.source_remove(self._timer)
        if self.win is not None and self.win.get_visible():
            self.win.hide()
        return False

    def _tick(self) -> bool:
        now = time.monotonic()
        dt = min(0.1, max(0.001, now - self._last))
        self._last = now
        self.step(now, dt)
        if self.alpha <= 0.0 and self.mode == "idle":
            self._timer = 0
            if self.win is not None:
                self.win.hide()
            self.lu = self.la = self.energy = 0.0  # start clean next time
            self.bands = [0.0] * NB
            return False  # no timer while hidden
        if self.win is not None:
            self.win.queue_draw()
        return True

    def _on_draw(self, _w, cr) -> bool:
        # Render into an image surface at the full device resolution (device scale = GDK scale
        # x size factor, so no resampling), then copy it once: additive blending on the X11
        # surface itself would fall back to slow client-side compositing.
        scale = self.win.get_scale_factor() * self.k
        fb = self._fb
        if fb is None or fb[1] != scale:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(math.ceil(W * scale)), int(math.ceil(H * scale)))
            surf.set_device_scale(scale, scale)
            fb = self._fb = (surf, scale)
        surf = fb[0]
        c = cairo.Context(surf)
        c.set_operator(cairo.OPERATOR_CLEAR)
        c.paint()
        c.set_operator(cairo.OPERATOR_OVER)
        self.render(c, time.monotonic())
        surf.flush()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        if self.k != 1.0:
            cr.scale(self.k, self.k)
        cr.set_source_surface(surf, 0, 0)
        cr.paint()
        return True

    # ------------------------------------------------------------ animation
    def step(self, now: float, dt: float) -> None:
        mode = self.mode
        if mode != "idle" and self.enabled:
            self.alpha = min(1.0, self.alpha + dt / FADE_IN)
        elif now - self._idle_since > LINGER or not self.enabled:
            self.alpha = max(0.0, self.alpha - dt / FADE_OUT)
        # Levels: fast attack, slower release (0.5 / 0.12 per frame at 30 fps).
        fr = dt * 30.0
        ur = min(1.0, self._user_raw ** 0.7) if mode == "listening" else 0.0
        ar = 0.0
        if mode == "speaking":
            ar = self._aura_raw
            if now - self._aura_t > 0.35:  # nothing arriving from the TTS: a soft speech-like envelope
                ar = 0.40 + 0.22 * math.sin(now * 7.1) * math.sin(now * 2.3 + 1.0) + 0.10 * math.sin(now * 13.7)
            ar = min(1.0, max(0.0, ar) ** 0.8)
        self.lu += (ur - self.lu) * (1 - (1 - (0.5 if ur > self.lu else 0.12)) ** fr)
        self.la += (ar - self.la) * (1 - (1 - (0.5 if ar > self.la else 0.12)) ** fr)
        self.energy = _approach(self.energy, max(self.lu, self.la), dt, 0.35)
        self.think = _approach(self.think, 1.0 if mode == "thinking" else 0.0, dt, 0.25)
        self.speak = _approach(self.speak, 1.0 if mode == "speaking" else 0.0, dt, 0.2)
        self.phase_u += dt * (0.9 + 0.8 * self.lu)
        self.phase_a += dt * (1.6 + 2.2 * self.la)
        # Spectrum: the real one if it is fresh, otherwise a speech-like one from the level.
        if mode == "listening":
            spec = self._user_spec if now - self._user_spec_t < SPEC_STALE else None
            lvl = self.lu
        elif mode == "speaking":
            spec = self._aura_spec if now - self._aura_spec_t < SPEC_STALE else None
            lvl = self.la
        else:
            spec, lvl = [0.0] * NB, 0.0
        if spec is None:
            c = 2.5 + 1.5 * math.sin(now * 2.1)  # a wandering formant
            spec = [lvl * (0.6 * math.exp(-((i - c) / 2.2) ** 2) + 0.45 * math.exp(-i / 5.0))
                    * (0.75 + 0.25 * math.sin(now * 9.1 + i * 2.3)) for i in range(NB)]
        b = self.bands
        for i in range(NB):
            v = spec[i]
            b[i] += (v - b[i]) * (1 - (1 - (0.5 if v > b[i] else 0.15)) ** fr)

    # ------------------------------------------------------------ drawing
    def _amps(self, t: float):
        """Half-height (px) of each of the three waves."""
        th = self.think
        lvl = max(self.lu, self.la)
        b = self.bands
        out = []
        breathe = th * (5.0 + 2.5 * math.sin(t * 1.5))  # the calm thinking wave
        for (lo, hi), w in zip(GROUPS, WAVES):
            grp = sum(b[lo:hi]) / (hi - lo)
            g = min(1.0, (0.5 * grp + 0.5 * lvl) * 1.25)
            out.append((1.0 + (AMP_MAX - 1.0) * g * (1 - th * 0.8) + breathe) * w[3])
        return out

    def _wave_path(self, cr, amp: float, cycles: float, ph: float, grow: float = 1.0):
        """Closed path: the upper edge left to right, the mirrored lower edge back."""
        a = amp * grow
        hs = [e * a * (0.58 + 0.42 * math.sin(cycles * math.pi * x + ph)) for x, e in zip(XN, ENV)]
        cr.move_to(XS[0], OY)
        for x, h in zip(XS, hs):
            cr.line_to(x, OY - h)
        for x, h in zip(reversed(XS), reversed(hs)):
            cr.line_to(x, OY + h)
        cr.close_path()

    def render(self, cr, now: float, scale: float = 1.0) -> None:
        """Draw one frame into cr (window-local logical coordinates, W x H)."""
        a = _smooth(self.alpha)
        if a <= 0.001:
            return
        self.frame += 1
        cr.set_antialias(cairo.ANTIALIAS_BEST)
        cr.set_tolerance(0.1)
        sp = self.speak
        ph = self.phase_u * (1 - sp) + self.phase_a * sp
        amps = self._amps(now)
        cr.set_operator(cairo.OPERATOR_ADD)
        cols = [_mix(COL_LISTEN[i], COL_SPEAK[i], sp) for i in range(3)]
        dim = 1 - 0.25 * self.think
        for (cyc, speed, p0, _s, al), amp, col in zip(WAVES, amps, cols):
            phase = ph * speed * 2.0 + p0
            self._wave_path(cr, amp, cyc, phase)
            cr.set_source_rgba(*col, al * a * dim)
            cr.fill()
        cr.rectangle(OX - HALF, OY - 0.6, 2 * HALF, 1.2)  # the thin bright centre line
        cr.clip()
        cr.set_source_rgba(*CORE[:3], a * 0.95)
        cr.mask(self._line_grad)
        cr.reset_clip()
        cr.set_operator(cairo.OPERATOR_OVER)


_instance: Hud | None = None


def get() -> Hud:
    """The shared HUD (create it from the GTK thread the first time)."""
    global _instance
    if _instance is None:
        _instance = Hud()
    return _instance


if __name__ == "__main__":  # a short demo: run it on a virtual X server (DISPLAY=:94)
    hud = Hud()
    t0 = time.monotonic()
    script = [(0.0, "listening"), (3.0, "thinking"), (5.0, "speaking"), (10.0, "idle")]
    state = {"i": 0}

    def drive():
        el = time.monotonic() - t0
        while state["i"] < len(script) and script[state["i"]][0] <= el:
            hud.set_mode(script[state["i"]][1])
            state["i"] += 1
        hud.set_user_level(abs(math.sin(el * 5)) * 0.8 if el < 3 else 0.0)
        hud.set_aura_level(0.35 + 0.3 * math.sin(el * 9) * math.sin(el * 2.1) if 5 <= el < 10 else 0.0)
        if el > 13:
            Gtk.main_quit()
            return False
        return True

    GLib.timeout_add(30, drive)
    Gtk.main()
