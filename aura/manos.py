"""His hands on the keyboard and the mouse, told apart from Artemis's.

- Escape twice, quickly, stops her at once, whatever window he is in and without taking the key from any program.
- Before a real click or real typing she waits for his hand to be still a moment (`ceder`), instead of fighting him.

The X server says which device each raw key comes from: xdotool's is the XTEST one. A key from XTEST counts as his only
when she has not just sent something (remote desktops type through XTEST too). One thread asleep in the X socket: no
polling, and mouse movement is not subscribed to (a gaming mouse sends 1000 events a second): the pointer reader
(raton.py) already knows when it moved. No key is ever stored: only «was it Escape» and when the last one was.

On Windows the same API comes from manos_win.py (raw keyboard input, the system's last-input time), imported at the end.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import select
import threading
import time

DOBLE_S = 0.5     # between one Escape and the next
QUIETO_S = 0.45   # his hand is still after this long without moving or typing
CEDE_MAX_S = 4.0  # she does not wait for ever
_ESC = 0xFF1B
_GENERIC, _RAW_KEY = 35, 13

tecla_at = 0.0    # last key that was his
raton_at = 0.0    # last time the pointer moved without her
_mio_hasta = 0.0  # what arrives through XTEST up to here is hers
_mias = 0         # actions of hers going on right now
_lock = threading.Lock()


class mias:
    """`with mias():` around every key or mouse action she sends (and a moment after it, while it arrives)."""

    def __enter__(self):
        global _mias
        with _lock:
            _mias += 1

    def __exit__(self, *_):
        global _mias, _mio_hasta
        with _lock:
            _mias -= 1
            _mio_hasta = time.monotonic() + 0.2


def es_mio() -> bool:
    return _mias > 0 or time.monotonic() < _mio_hasta


def movido() -> None:
    """raton.py: the pointer changed place."""
    global raton_at
    if not es_mio():
        raton_at = time.monotonic()


def ceder(maximo: float = CEDE_MAX_S) -> float:
    """Wait until he is not using the mouse or the keyboard. Seconds waited. Never on the interface's thread."""
    t0 = time.monotonic()
    if threading.current_thread() is threading.main_thread():
        return 0.0
    while time.monotonic() - max(tecla_at, raton_at) < QUIETO_S and time.monotonic() - t0 < maximo:
        time.sleep(0.04)
    return time.monotonic() - t0


class _Cookie(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("extension", ctypes.c_int), ("evtype", ctypes.c_int),
                ("cookie", ctypes.c_uint), ("data", ctypes.c_void_p)]


class _Event(ctypes.Union):
    _fields_ = [("type", ctypes.c_int), ("cookie", _Cookie), ("pad", ctypes.c_long * 24)]


class _Raw(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("extension", ctypes.c_int), ("evtype", ctypes.c_int),
                ("time", ctypes.c_ulong), ("deviceid", ctypes.c_int), ("sourceid", ctypes.c_int),
                ("detail", ctypes.c_int), ("flags", ctypes.c_int)]


class _Mask(ctypes.Structure):
    _fields_ = [("deviceid", ctypes.c_int), ("mask_len", ctypes.c_int), ("mask", ctypes.POINTER(ctypes.c_ubyte))]


class _Device(ctypes.Structure):
    _fields_ = [("deviceid", ctypes.c_int), ("name", ctypes.c_char_p), ("use", ctypes.c_int),
                ("attachment", ctypes.c_int), ("enabled", ctypes.c_int), ("num_classes", ctypes.c_int),
                ("classes", ctypes.c_void_p)]


class Manos:
    """on_escape(n) is called from this object's thread when he presses Escape 2, 3... times in a row, quickly."""

    def __init__(self, on_escape=None):
        self.on_escape = on_escape
        self.vivo = False
        self.listo = threading.Event()
        self._fin_r, self._fin_w = os.pipe()
        self._esc_at, self._esc_n = 0.0, 0
        threading.Thread(target=self._run, daemon=True, name="aura-manos").start()

    def parar(self) -> None:
        try:
            os.write(self._fin_w, b"x")
        except OSError:
            pass

    def _tecla(self, es_esc: bool, de_xtest: bool) -> None:
        global tecla_at
        if de_xtest and es_mio():
            return
        now = time.monotonic()
        tecla_at = now
        if not es_esc:
            self._esc_n = 0  # Escape, letter, Escape is using a program, not calling her off
            return
        self._esc_n = self._esc_n + 1 if now - self._esc_at <= DOBLE_S else 1
        self._esc_at = now
        if self._esc_n >= 2 and self.on_escape is not None:
            self.on_escape(self._esc_n)

    def _run(self) -> None:
        x = d = None
        try:
            x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
            xi = ctypes.CDLL(ctypes.util.find_library("Xi") or "libXi.so.6")
            p, i, pi = ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int)
            x.XOpenDisplay.restype, x.XOpenDisplay.argtypes = p, [ctypes.c_char_p]
            x.XDefaultRootWindow.restype, x.XDefaultRootWindow.argtypes = ctypes.c_ulong, [p]
            x.XQueryExtension.argtypes = [p, ctypes.c_char_p, pi, pi, pi]
            x.XkbKeycodeToKeysym.restype, x.XkbKeycodeToKeysym.argtypes = ctypes.c_ulong, [p, ctypes.c_ubyte, i, i]
            x.XNextEvent.argtypes = [p, ctypes.POINTER(_Event)]
            x.XGetEventData.argtypes = x.XFreeEventData.argtypes = [p, ctypes.POINTER(_Cookie)]
            for f in ("XPending", "XFlush", "XConnectionNumber", "XCloseDisplay"):
                getattr(x, f).argtypes = [p]
            xi.XIQueryVersion.argtypes = [p, pi, pi]
            xi.XISelectEvents.argtypes = [p, ctypes.c_ulong, ctypes.POINTER(_Mask), i]
            xi.XIQueryDevice.restype, xi.XIQueryDevice.argtypes = ctypes.POINTER(_Device), [p, i, pi]
            xi.XIFreeDeviceInfo.argtypes = [ctypes.POINTER(_Device)]
            d = x.XOpenDisplay(None)
            op, a, b, mayor, menor = i(), i(), i(), i(2), i(2)
            if not d or not x.XQueryExtension(d, b"XInputExtension", op, a, b) or xi.XIQueryVersion(d, mayor, menor):
                return
            xtest: dict[int, bool] = {}

            def es_xtest(dev: int) -> bool:
                if dev not in xtest:  # a keyboard plugged in later has a new number
                    n = i()
                    info = xi.XIQueryDevice(d, 0, n)
                    xtest.update({info[k].deviceid: b"XTEST" in (info[k].name or b"") for k in range(n.value)})
                    xi.XIFreeDeviceInfo(info)
                return xtest.get(dev, False)
            bits = (ctypes.c_ubyte * 3)()
            bits[_RAW_KEY >> 3] |= 1 << (_RAW_KEY & 7)
            xi.XISelectEvents(d, x.XDefaultRootWindow(d), ctypes.byref(_Mask(1, 3, bits)), 1)  # 1 = every master device
            x.XFlush(d)
            es_xtest(-1)
            ev, fd = _Event(), x.XConnectionNumber(d)
            self.vivo = True
            self.listo.set()
            while True:
                while x.XPending(d):
                    x.XNextEvent(d, ctypes.byref(ev))
                    c = ev.cookie
                    if ev.type != _GENERIC or c.extension != op.value or not x.XGetEventData(d, ctypes.byref(ev.cookie)):
                        continue
                    raw = ctypes.cast(ev.cookie.data, ctypes.POINTER(_Raw)).contents
                    code, src, rep = raw.detail, raw.sourceid, raw.flags & 0x10000  # rep: the key is being held
                    x.XFreeEventData(d, ctypes.byref(ev.cookie))
                    if not rep:
                        self._tecla(x.XkbKeycodeToKeysym(d, code, 0, 0) == _ESC, es_xtest(src))
                if self._fin_r in select.select([fd, self._fin_r], [], [])[0]:
                    return
        except (OSError, AttributeError, ValueError):
            pass
        finally:
            self.vivo = False
            self.listo.set()
            if d:
                x.XCloseDisplay(d)


if os.name == "nt":  # the same hands on Windows: raw keyboard input and the system's last-input time (manos_win.py)
    from manos_win import Manos, ceder  # noqa: E402,F811
