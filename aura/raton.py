"""Where the mouse is, read on its own thread and its own X connection.

The pointer (companion) asked GDK for it 60 times a second on the interface thread: each question is a round trip to
the X server, and when the server was busy (a game, a video encode) the whole interface stopped with it (26 of 82
recorded stalls, one of 4.9 s). Here the interface only reads the last answer.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import threading
import time

import manos


class Raton:
    def __init__(self, periodo: float = 0.016):
        self.periodo = periodo
        self.pos: tuple[int, int] | None = None  # device pixels
        self.vivo = False
        self.despierto = threading.Event()  # cleared: nobody is looking, do not ask
        self.despierto.set()
        self._fin = False
        if os.environ.get("DISPLAY"):
            threading.Thread(target=self._run, daemon=True, name="aura-raton").start()

    def parar(self) -> None:
        self._fin = True
        self.despierto.set()

    def leer(self, escala: int = 1) -> tuple[int, int] | None:
        """Last known position in GDK's logical pixels; None until the first answer (or without X11)."""
        p = self.pos if self.vivo else None
        return None if p is None else (p[0] // escala, p[1] // escala)

    def _run(self) -> None:
        try:
            x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XDefaultRootWindow.restype = ctypes.c_ulong
            x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            pi, pu, pw = ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_ulong)
            x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, pw, pw, pi, pi, pi, pi, pu]
            x.XCloseDisplay.argtypes = [ctypes.c_void_p]
            dpy = x.XOpenDisplay(None)
        except (OSError, AttributeError):
            return
        if not dpy:
            return
        root = x.XDefaultRootWindow(dpy)
        w1, w2 = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy, mask = (ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_uint())
        last, still = None, 0
        while not self._fin:
            if not self.despierto.is_set():
                self.despierto.wait()
                still = 0
            if x.XQueryPointer(dpy, root, w1, w2, rx, ry, wx, wy, mask):
                self.pos = p = (rx.value, ry.value)
                self.vivo = True
                still = still + 1 if p == last else 0
                if not still and last is not None:
                    manos.movido()
                last = p
            time.sleep(self.periodo if still < 60 else self.periodo * 3)  # a mouse at rest: 20 times a second
        x.XCloseDisplay(dpy)


def tecleando(reciente: float = 1.5, mira: float = 0.6) -> bool:
    """Is he typing right now? The last input is recent and, while it looks (up to `mira` s, never on the interface's
    thread), more arrives without the pointer moving. Without X11 or its screen-saver extension: False."""
    class Info(ctypes.Structure):
        _fields_ = [("window", ctypes.c_ulong), ("state", ctypes.c_int), ("kind", ctypes.c_int),
                    ("since", ctypes.c_ulong), ("idle", ctypes.c_ulong), ("mask", ctypes.c_ulong)]
    dpy = x = None
    try:
        x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        ss = ctypes.CDLL(ctypes.util.find_library("Xss") or "libXss.so.1")
        x.XOpenDisplay.restype, x.XOpenDisplay.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
        x.XDefaultRootWindow.restype, x.XDefaultRootWindow.argtypes = ctypes.c_ulong, [ctypes.c_void_p]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        pi, pu, pw = ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_ulong)
        x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, pw, pw, pi, pi, pi, pi, pu]
        ss.XScreenSaverQueryExtension.argtypes = [ctypes.c_void_p, pi, pi]
        ss.XScreenSaverQueryInfo.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Info)]
        dpy = x.XOpenDisplay(None)
        if not dpy or not ss.XScreenSaverQueryExtension(dpy, ctypes.c_int(), ctypes.c_int()):
            return False
        root, info = x.XDefaultRootWindow(dpy), Info()
        w1, w2, mask = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_uint()
        rx, ry, wx, wy = (ctypes.c_int() for _ in range(4))

        def ahora():
            ss.XScreenSaverQueryInfo(dpy, root, ctypes.byref(info))
            x.XQueryPointer(dpy, root, w1, w2, rx, ry, wx, wy, mask)
            return info.idle, (rx.value, ry.value, mask.value & 0x1F00)  # with the mouse buttons
        idle, sitio = ahora()
        end = time.monotonic() + mira
        while idle < reciente * 1000 and time.monotonic() < end:
            time.sleep(0.03)
            antes, (idle, s) = idle, ahora()
            if s != sitio:
                return False  # the mouse: he is not writing
            if idle < antes:
                return True
        return False
    except (OSError, AttributeError):
        return False
    finally:
        if dpy:
            x.XCloseDisplay(dpy)
