"""Artemis's voice (Qt): a luminous filled wave, "Siri style", at the top centre of the screen. Same look, timing and
API as hud.py (GTK).

Three overlapping translucent waves (smooth sines, mirrored above and below a centre line, tapered to zero at both
ends by (1 - x^2)^2) are blended additively, so where they overlap they glow brighter; a thin bright line runs
along the centre. The three waves follow the low / mid / high groups of the voice spectrum (the plain level when
no fresh spectrum arrives).

  listening   your voice: bluer, driven by set_user_level / set_user_spectrum
  speaking    Artemis's voice: whiter-cyan, driven by set_aura_level / set_aura_spectrum
  thinking    a calm, low breathing wave
  idle        fade-out 0.6 s after 1.2 s; hidden = no timer, no drawing (0 CPU)

    hud = Hud()                          # create on the interface thread (Hud(eco=True): 20 fps)
    hud.set_mode("idle" | "listening" | "thinking" | "speaking")      # any thread
    hud.set_user_level(0..1) / hud.set_aura_level(0..1)               # any thread
    hud.set_user_spectrum(bands) / hud.set_aura_spectrum(bands)       # any thread, 8..16 floats 0..1
    hud.set_text(user=None, aura=None)   # accepted for compatibility; not drawn
    hud.cintillo.say(text)               # her written answer passes under the wave (cintillo.py)
    hud.hide_now()                       # any thread
    hud.spectrum_bands(pcm, rate, n=16)  # helper: int16 mono PCM bytes -> n bands 0..1

Window: frameless, translucent, click-through, always on top, no taskbar entry, never takes the focus.
"""

from __future__ import annotations

import math
import threading
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QLinearGradient, QPainter, QPolygonF
from PySide6.QtWidgets import QWidget

from . import cintillo, piezas

import bucle  # noqa: E402


def _hex(h: str, a: float = 1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def _mix(a, b, t: float):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


BLUE = _hex("#60A5FA")  # light cool blues only
SKY = _hex("#7DD3FC")
ICE = _hex("#A5F3FC")
CORE = _hex("#E0F7FF")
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
    """n log-spaced voice bands (90 Hz .. 7 kHz, capped at Nyquist) from mono int16 PCM, each 0..1 (about
    -60 dBFS -> 0, -18 dBFS -> 1). One real FFT of the frame. Needs numpy."""
    try:
        import numpy as np
    except Exception:
        return [0.0] * n
    x = np.frombuffer(pcm, dtype=np.int16)
    if x.size < 64:
        return [0.0] * n
    win = np.hanning(x.size).astype(np.float32)
    x = x.astype(np.float32) / 32768.0 * win
    amp = np.abs(np.fft.rfft(x)) * (2.0 / float(win.sum()))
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


def _qc(rgb, a: float) -> QColor:
    return QColor.fromRgbF(rgb[0], rgb[1], rgb[2], max(0.0, min(1.0, a)))


class _Window(QWidget):
    def __init__(self, hud: "Hud"):
        super().__init__(None)
        piezas.floating(self, through=True)
        self.setWindowTitle("Artemis")
        self.hud = hud
        self.setFixedSize(int(W * hud.k), int(H * hud.k))

    def paintEvent(self, _ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if self.hud.k != 1.0:
            p.scale(self.hud.k, self.hud.k)
        self.hud.render(p, time.monotonic())
        p.end()


class Hud:
    """Artemis's voice wave. Create on the interface thread; the setters are safe from any thread."""

    def __init__(self, scale: float = 1.0, eco: bool = False):
        self.enabled = True  # Settings switch: False keeps it hidden
        self.eco = bool(eco)
        self.frame_ms = FPS_MS_ECO if eco else FPS_MS
        self.k = max(0.6, min(2.0, float(scale)))
        self._lock = threading.Lock()
        self.mode = "idle"
        self._idle_since = time.monotonic()
        self._user_raw = 0.0
        self._aura_raw = 0.0
        self._aura_t = 0.0
        self._user_spec: list[float] | None = None
        self._aura_spec: list[float] | None = None
        self._user_spec_t = 0.0
        self._aura_spec_t = 0.0
        self.user_text = ""  # remembered only; nothing is drawn
        self.aura_text = ""
        self.alpha = 0.0
        self.lu = 0.0  # smoothed levels
        self.la = 0.0
        self.bands = [0.0] * NB
        self.think = 0.0  # mode blends 0..1
        self.speak = 0.0
        self.energy = 0.0
        self.phase_u = 0.0
        self.phase_a = 0.0
        self._last = time.monotonic()
        self._wake_pending = False
        self.frame = 0
        self._origin = None
        self.win: _Window | None = None
        self._timer: QTimer | None = None
        self.composited = True
        self.cintillo = cintillo.Cintillo(below=self._below)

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
        try:
            self._user_spec = _resample(list(bands))
            self._user_spec_t = time.monotonic()
        except TypeError:
            pass

    def set_aura_spectrum(self, bands) -> None:
        try:
            self._aura_spec = _resample(list(bands))
            self._aura_spec_t = time.monotonic()
            self._aura_t = time.monotonic()
        except TypeError:
            pass

    def set_text(self, user: str | None = None, aura: str | None = None) -> None:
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
        self._on_ui(self._hide_now)

    spectrum_bands = staticmethod(spectrum_bands)

    # ------------------------------------------------------------ window
    @staticmethod
    def _on_ui(fn) -> None:
        if threading.current_thread() is threading.main_thread():
            fn()
        else:
            bucle.post(fn)

    def _wake(self) -> None:
        if (self._timer is not None and self._timer.isActive()) or self._wake_pending or not self.enabled:
            return
        self._wake_pending = True
        self._on_ui(self._start)

    def _ensure_window(self) -> None:
        if self.win is None:
            self.win = _Window(self)
            self._timer = QTimer(self.win)
            self._timer.setTimerType(Qt.TimerType.PreciseTimer)
            self._timer.timeout.connect(self._tick)

    def _screen(self):
        """The screen the wave is on (shown), else the one under the pointer (where it will appear)."""
        if self.win is not None and self.win.isVisible() and self.win.screen() is not None:
            return self.win.screen()
        return piezas.screen_at(QCursor.pos().x(), QCursor.pos().y())

    def _below(self):
        """Where her written words pass: right under the tallest wave."""
        scr = self._screen()
        if scr is None:
            return None
        area = scr.availableGeometry()
        return area, area.y() + (TOP_GAP + 2 * AMP_MAX + 6) * self.k

    def _place(self) -> None:
        scr = piezas.screen_at(QCursor.pos().x(), QCursor.pos().y())
        if scr is None:
            return
        area = scr.availableGeometry()
        ox = area.x() + int((area.width() - W * self.k) / 2)
        oy = area.y() + int((TOP_GAP - (OY - AMP_MAX)) * self.k)
        if (ox, oy) != self._origin:
            self._origin = (ox, oy)
            self.win.move(ox, oy)

    def _start(self) -> None:
        self._wake_pending = False
        if (self._timer is not None and self._timer.isActive()) or not self.enabled \
                or (self.mode == "idle" and self.alpha <= 0):
            return
        self._ensure_window()
        if not self.win.isVisible():
            self._place()
            self.win.show()
            piezas.click_through(self.win, True)
        self._last = time.monotonic()
        self._timer.start(self.frame_ms)

    def _hide_now(self) -> None:
        self.alpha = 0.0
        if self._timer is not None:
            self._timer.stop()
        if self.win is not None and self.win.isVisible():
            self.win.hide()

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.001, now - self._last))
        self._last = now
        self.step(now, dt)
        if self.alpha <= 0.0 and self.mode == "idle":
            self._timer.stop()  # no timer while hidden
            self.win.hide()
            self.lu = self.la = self.energy = 0.0  # start clean next time
            self.bands = [0.0] * NB
            return
        self.win.update()

    # ------------------------------------------------------------ animation
    def step(self, now: float, dt: float) -> None:
        mode = self.mode
        if mode != "idle" and self.enabled:
            self.alpha = min(1.0, self.alpha + dt / FADE_IN)
        elif now - self._idle_since > LINGER or not self.enabled:
            self.alpha = max(0.0, self.alpha - dt / FADE_OUT)
        fr = dt * 30.0  # levels: fast attack, slower release (0.5 / 0.12 per frame at 30 fps)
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
        th = self.think
        lvl = max(self.lu, self.la)
        b = self.bands
        out = []
        breathe = th * (5.0 + 2.5 * math.sin(t * 1.5))
        for (lo, hi), w in zip(GROUPS, WAVES):
            grp = sum(b[lo:hi]) / (hi - lo)
            g = min(1.0, (0.5 * grp + 0.5 * lvl) * 1.25)
            out.append((1.0 + (AMP_MAX - 1.0) * g * (1 - th * 0.8) + breathe) * w[3])
        return out

    @staticmethod
    def _wave(amp: float, cycles: float, ph: float) -> QPolygonF:
        """Closed shape: the upper edge left to right, the mirrored lower edge back."""
        hs = [e * amp * (0.58 + 0.42 * math.sin(cycles * math.pi * x + ph)) for x, e in zip(XN, ENV)]
        pts = [QPointF(XS[0], OY)]
        pts += [QPointF(x, OY - h) for x, h in zip(XS, hs)]
        pts += [QPointF(x, OY + h) for x, h in zip(reversed(XS), reversed(hs))]
        return QPolygonF(pts)

    def render(self, p: QPainter, now: float) -> None:
        """Draw one frame (window-local logical coordinates, W x H)."""
        a = _smooth(self.alpha)
        if a <= 0.001:
            return
        self.frame += 1
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sp = self.speak
        ph = self.phase_u * (1 - sp) + self.phase_a * sp
        amps = self._amps(now)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.setPen(Qt.PenStyle.NoPen)
        cols = [_mix(COL_LISTEN[i], COL_SPEAK[i], sp) for i in range(3)]
        dim = 1 - 0.25 * self.think
        for (cyc, speed, p0, _s, al), amp, col in zip(WAVES, amps, cols):
            p.setBrush(_qc(col, al * a * dim))
            p.drawPolygon(self._wave(amp, cyc, ph * speed * 2.0 + p0))
        g = QLinearGradient(OX - HALF, 0, OX + HALF, 0)  # the thin bright centre line, fading at both ends
        for u, al in ((0.0, 0.0), (0.2, 0.7), (0.5, 1.0), (0.8, 0.7), (1.0, 0.0)):
            g.setColorAt(u, _qc(CORE, a * 0.95 * al))
        p.fillRect(QRectF(OX - HALF, OY - 0.6, 2 * HALF, 1.2), g)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)


_instance: Hud | None = None


def get() -> Hud:
    """The shared HUD (create it from the interface thread the first time)."""
    global _instance
    if _instance is None:
        _instance = Hud()
    return _instance
