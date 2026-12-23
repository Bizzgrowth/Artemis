"""One window as a picture, and the text in it.

<<<<<<< nuestro
A window's own pixels, so what covers it does not get in: other windows, or Aura's own drop and bubbles (20/12 23:10:
captures came back as «a floating voice assistant»). It is not brought to the front to be read.
- Linux: X keeps each window's pixels (Gdk on the foreign window), with its open menus (same X client) on top.
- Windows: PrintWindow(PW_RENDERFULLCONTENT) asks the window to draw itself (also GPU-drawn ones: Chromium, games
  in a window), with its open menus and pop-ups (same process) on top.
`ventana(xid)` -> (Pic, x, y) in screen pixels; `texto(xid)` reads it with ocr.py, on this PC: for apps that publish
nothing by accessibility.
=======
A window's own pixels come from X (the compositor keeps them), so what covers it does not get in: other windows, or
Aura's own drop and bubbles (captures came back as «a floating voice assistant»). It is not brought to
the front to be read. `texto()` reads it with ocr.py, on this PC: for apps that publish nothing by accessibility.
>>>>>>> linux
"""
from __future__ import annotations

import hashlib
import sys
import threading

import ocr

WIN = sys.platform == "win32"
_lock = threading.Lock()
_last: dict[tuple, tuple] = {}  # (xid, zone) -> (digest, rows): the same picture is not read twice
MAX_POPUPS = 6


class Pic:
    """Raw pixels: BGRA rows (Windows) or a GdkPixbuf's RGB(A) rows (Linux)."""

    def __init__(self, raw: bytes, w: int, h: int, stride: int, ch: int, pixbuf=None, scale: float = 1.0):
        self.raw, self.w, self.h, self.stride, self.ch, self.pixbuf = raw, w, h, stride, ch, pixbuf
        self.scale = scale  # screen pixels per picture pixel (Windows: an app Windows scales up, DPI-unaware)


# ------------------------------------------------------------------ Windows
if WIN:
    import ctypes
    from ctypes import byref, sizeof
    from ctypes import wintypes as wt

    _u = ctypes.WinDLL("user32", use_last_error=True)  # own instance: our argtypes, not system_tools'
    _g = ctypes.WinDLL("gdi32", use_last_error=True)
    _d = ctypes.WinDLL("dwmapi")
    _u.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    _u.IsIconic.argtypes = [wt.HWND]
    _u.IsWindowVisible.argtypes = [wt.HWND]
    _u.IsWindow.argtypes = [wt.HWND]
    _u.GetDC.argtypes = [wt.HWND]
    _u.GetDC.restype = wt.HDC
    _u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
    _u.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
    _u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    _u.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    _u.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
    _u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _u.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    _u.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
    _u.MonitorFromWindow.restype = wt.HMONITOR
    try:
        _u.GetWindowDpiAwarenessContext.argtypes = [wt.HWND]
        _u.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
        _u.GetAwarenessFromDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        _shc = ctypes.WinDLL("shcore")
        _shc.GetDpiForMonitor.argtypes = [wt.HMONITOR, ctypes.c_int, ctypes.POINTER(wt.UINT), ctypes.POINTER(wt.UINT)]
    except (AttributeError, OSError):  # before Windows 10 1607: no per-window DPI, no scaling to undo
        _shc = None
    _u.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
    _ENUM = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    _u.EnumWindows.argtypes = [_ENUM, wt.LPARAM]
    _g.CreateCompatibleDC.argtypes = [wt.HDC]
    _g.CreateCompatibleDC.restype = wt.HDC
    _g.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
    _g.CreateCompatibleBitmap.restype = wt.HBITMAP
    _g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
    _g.SelectObject.restype = wt.HGDIOBJ
    _g.DeleteObject.argtypes = [wt.HGDIOBJ]
    _g.DeleteDC.argtypes = [wt.HDC]
    _d.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]

    class _BIH(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                    ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                    ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                    ("biClrImportant", wt.DWORD)]

    _g.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.POINTER(_BIH), wt.UINT]
    PW_RENDERFULLCONTENT = 2
    WS_POPUP, WS_CAPTION = 0x80000000, 0x00C00000

    def _rect(h: int) -> tuple[int, int, int, int]:
        r = wt.RECT()
        _u.GetWindowRect(h, byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def _frame(h: int) -> tuple[int, int, int, int]:
        """The visible frame (DWM), without Windows 10/11's invisible resize borders: what desktop calls geom."""
        r = wt.RECT()
        if _d.DwmGetWindowAttribute(h, 9, byref(r), sizeof(r)) == 0:  # DWMWA_EXTENDED_FRAME_BOUNDS
            return r.left, r.top, r.right - r.left, r.bottom - r.top
        return _rect(h)

    def _client(h: int) -> tuple[int, int, int, int]:
        r, p = wt.RECT(), wt.POINT(0, 0)
        _u.GetClientRect(h, byref(r))
        _u.ClientToScreen(h, byref(p))
        return p.x, p.y, r.right - r.left, r.bottom - r.top

    def _scale(h: int) -> float:
        """Screen pixels per pixel the window draws. An app that does not know the monitor's DPI (old toolkits:
        Tk, many games) draws small and Windows stretches it on screen; PrintWindow gets the small drawing."""
        if _shc is None:
            return 1.0
        try:
            aw = _u.GetAwarenessFromDpiAwarenessContext(_u.GetWindowDpiAwarenessContext(h))
            if aw not in (0, 1):  # per-monitor aware (2) or unknown: drawn at the screen's own size
                return 1.0
            x, y = wt.UINT(96), wt.UINT(96)
            if _shc.GetDpiForMonitor(_u.MonitorFromWindow(h, 2), 0, byref(x), byref(y)) != 0:
                return 1.0
            base = 96 if aw == 0 else _u.GetDpiForSystem()
            return x.value / base if base else 1.0
        except (AttributeError, OSError):
            return 1.0

    def _print(h: int, client: bool = False) -> tuple[bytes, int, int, int, int, float] | None:
        """(BGRA, w, h, x, y, scale) of the window drawn by itself: its visible frame, or only its inside (client: no
        title bar, the way X gives an app's window on Linux). w, h in picture pixels; x, y its place on screen;
        scale = screen pixels per picture pixel. None if minimised, gone or blank."""
        if not _u.IsWindow(h) or _u.IsIconic(h) or not _u.IsWindowVisible(h):
            return None
<<<<<<< nuestro
        wx, wy, ww, wh = _rect(h)
        fx, fy, fw, fh = _client(h) if client else _frame(h)
        if ww <= 0 or wh <= 0 or fw <= 0 or fh <= 0:
            return None
        sc = _scale(h)
        screen = _u.GetDC(None)
        mem = _g.CreateCompatibleDC(screen)
        bmp = _g.CreateCompatibleBitmap(screen, ww, wh)
        old = _g.SelectObject(mem, bmp)
        try:
            if not _u.PrintWindow(h, mem, PW_RENDERFULLCONTENT):
                return None
            bi = _BIH()
            bi.biSize = sizeof(bi)
            bi.biWidth, bi.biHeight, bi.biPlanes, bi.biBitCount = ww, -wh, 1, 32
            buf = ctypes.create_string_buffer(ww * wh * 4)
            if _g.GetDIBits(mem, bmp, 0, wh, buf, byref(bi), 0) != wh:
                return None
            raw = buf.raw
        finally:
            _g.SelectObject(mem, old)
            _g.DeleteObject(bmp)
            _g.DeleteDC(mem)
            _u.ReleaseDC(None, screen)
        # crop the invisible borders (and the title bar for client): the picture starts where the frame does; an app
        # Windows scales drew into the top-left of the bitmap at its own size
        dx, dy = max(0, round((fx - wx) / sc)), max(0, round((fy - wy) / sc))
        pw, ph = round(ww / sc), round(wh / sc)
        cw, ch = min(round(fw / sc), pw - dx), min(round(fh / sc), ph - dy)
        if cw <= 0 or ch <= 0:
            return None
        if (dx, dy, cw, ch) != (0, 0, ww, wh):
            raw = b"".join(raw[(dy + r) * ww * 4 + dx * 4:(dy + r) * ww * 4 + (dx + cw) * 4] for r in range(ch))
        if not raw.strip(b"\x00"):  # drew nothing (some apps refuse to draw off screen)
            return None
        return raw, cw, ch, fx, fy, sc

    def _pid(h: int) -> int:
        p = wt.DWORD(0)
        _u.GetWindowThreadProcessId(h, byref(p))
        return p.value
=======
        g = w.get_geometry()
        pb = Gdk.pixbuf_get_from_window(w, 0, 0, g.width, g.height) if w.is_viewable() else None
        o = w.get_origin()
    except TypeError:  # it was closed meanwhile
        return None
    finally:
        bad = dpy.error_trap_pop()
    if pb is None or bad:
        return None
    return pb, o[-2], o[-1]
>>>>>>> linux

    def _popups(xid: int) -> list[int]:
        """Menus, drop-downs and tooltips of the same process on screen, front first: separate windows that belong
        to what he sees there."""
        pid, out = _pid(xid), []

        @_ENUM
        def cb(h, _l):
            h = h or 0
            if h != xid and _u.IsWindowVisible(h) and _pid(h) == pid:
                style = _u.GetWindowLongPtrW(h, -16) & 0xFFFFFFFF  # GWL_STYLE
                if style & WS_POPUP and not style & WS_CAPTION:
                    _x, _y, w, hh = _rect(h)
                    if w > 24 and hh > 16:
                        out.append(h)
            return True

        _u.EnumWindows(cb, 0)
        return out[:MAX_POPUPS]

    def ventana(xid: int) -> tuple | None:
        """Any thread: (Pic BGRA, x, y) with the window's own pixels and its open menus on top; None = not possible."""
        base = _print(xid, client=True)
        if base is None:
            return None
        _r, bw, bh, bx, by, sc = base

        def near(p):  # a menu opened from this window touches it; another window of the app does not count
            return (p and p[5] == sc and p[3] < bx + bw * sc and p[4] < by + bh * sc and p[3] + p[1] * sc > bx
                    and p[4] + p[2] * sc > by)

        parts = [base] + [p for p in (_print(h) for h in reversed(_popups(xid))) if near(p)]
        if len(parts) == 1:
            raw, w, h, x, y, _s = base
            return Pic(raw, w, h, w * 4, 4, scale=sc), x, y
        # in picture pixels (the window's own scale) from the top-left corner of all of them
        x0, y0 = min(p[3] for p in parts), min(p[4] for p in parts)
        pos = [(round((p[3] - x0) / sc), round((p[4] - y0) / sc)) for p in parts]
        W = max(px + p[1] for p, (px, _py) in zip(parts, pos))
        H = max(py + p[2] for p, (_px, py) in zip(parts, pos))
        out = bytearray(b"\xff" * (W * H * 4))
        for (raw, w, h, _x, _y, _s), (px, py) in zip(parts, pos):  # the window first, its pop-ups over it
            for r in range(h):
                o = ((py + r) * W + px) * 4
                out[o:o + w * 4] = raw[r * w * 4:(r + 1) * w * 4]
        return Pic(bytes(out), W, H, W * 4, 4, scale=sc), x0, y0


# ------------------------------------------------------------------ Linux (X11)
else:
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkX11", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf, GdkX11  # noqa: E402

    from system_tools import on_main  # noqa: E402

    def _popups(xid: int) -> list[int]:
        """Menus and drop-downs of the same X client on screen: separate windows that belong to what he sees."""
        try:
            from Xlib import X, display
        except ImportError:
            return []
        d = display.Display()
        try:
            out = []
            for w in d.screen().root.query_tree().children:
                if w.id >> 21 != xid >> 21 or w.id == xid:
                    continue
                at = w.get_attributes()
                if at.override_redirect and at.map_state == X.IsViewable:
                    g = w.get_geometry()
                    if g.width > 24 and g.height > 16:
                        out.append(w.id)
            return out[-MAX_POPUPS:]
        except Exception:  # noqa: BLE001  (a window went away meanwhile)
            return []
        finally:
            d.close()

    def _pix(xid: int):
        """Main thread: (pixbuf, x, y) of one X window, or None (minimised, gone)."""
        dpy = Gdk.Display.get_default()
        if not isinstance(dpy, GdkX11.X11Display):
            return None
        dpy.error_trap_push()
        try:
            w = GdkX11.X11Window.foreign_new_for_display(dpy, xid)
            if w is None:
                return None
            g = w.get_geometry()
            pb = Gdk.pixbuf_get_from_window(w, 0, 0, g.width, g.height) if w.is_viewable() else None
            o = w.get_origin()
        finally:
            bad = dpy.error_trap_pop()
        if pb is None or bad:
            return None
        return pb, o[-2], o[-1]

    def ventana(xid: int) -> tuple | None:
        """Any thread: (Pic, x, y) with the window's own pixels and its open menus on top; None = not possible."""
        extra = _popups(xid)

        def main():
            base = _pix(xid)
            if base is None:
                return None
            parts = [base] + [p for p in (_pix(i) for i in extra) if p]
            if len(parts) == 1:
                return base
            x0, y0 = min(p[1] for p in parts), min(p[2] for p in parts)
            x1 = max(p[1] + p[0].get_width() for p in parts)
            y1 = max(p[2] + p[0].get_height() for p in parts)
            out = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, x1 - x0, y1 - y0)
            out.fill(0xffffffff)
            for pb, x, y in parts:
                w, h = pb.get_width(), pb.get_height()
                if pb.get_has_alpha():
                    pb.composite(out, x - x0, y - y0, w, h, x - x0, y - y0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
                else:
                    pb.copy_area(0, 0, w, h, out, x - x0, y - y0)
            return out, x0, y0

        got = on_main(main)
        if got is None:
            return None
        pb, x, y = got
        return Pic(bytes(pb.get_pixels()), pb.get_width(), pb.get_height(), pb.get_rowstride(),
                   pb.get_n_channels(), pb), x, y


<<<<<<< nuestro
def texto(xid: int) -> list[dict] | None:
    """Worker thread, ~0.3-1 s: the texts on the window with their place on SCREEN; None = its picture is not
    available. Raises RuntimeError if the local reader fails."""
    got = ventana(xid)
    if got is None:
        return None
    pic, x0, y0 = got
    dg = hashlib.blake2b(pic.raw, digest_size=16).digest()
=======
def texto(xid: int, zona: tuple | None = None) -> list[dict] | None:
    """Worker thread, ~1 s: the texts on the window with their place on SCREEN; None = its picture is not available.
    zona = only that screen rectangle (much faster). Raises RuntimeError if the local reader fails."""
    got = ventana(xid)
    if got is None:
        return None
    pb, x0, y0 = got
    if zona:
        x, y = max(0, zona[0] - x0), max(0, zona[1] - y0)
        w, h = min(pb.get_width(), zona[0] + zona[2] - x0) - x, min(pb.get_height(), zona[1] + zona[3] - y0) - y
        if w < 8 or h < 8:
            return []
        pb, x0, y0 = pb.new_subpixbuf(x, y, w, h).copy(), x0 + x, y0 + y
    raw = bytes(pb.get_pixels())
    dg = hashlib.blake2b(raw, digest_size=16).digest()
>>>>>>> linux
    with _lock:
        old = _last.get((xid, zona))
    if old and old[0] == dg:
        rows = old[1]
    else:
        rows = ocr.leer(pic.raw, pic.w, pic.h, pic.stride, pic.ch)
        with _lock:
            if len(_last) > 8:
                _last.clear()
<<<<<<< nuestro
            _last[xid] = (dg, rows)
    s = pic.scale
    if s == 1:
        return [{**r, "x": r["x"] + x0, "y": r["y"] + y0} for r in rows]
    return [{**r, "x": x0 + round(r["x"] * s), "y": y0 + round(r["y"] * s), "w": max(1, round(r["w"] * s)),
             "h": max(1, round(r["h"] * s))} for r in rows]
=======
            _last[(xid, zona)] = (dg, rows)
    return [{**r, "x": r["x"] + x0, "y": r["y"] + y0} for r in rows]
>>>>>>> linux


def lineas(rows: list[dict]) -> str:
    """The rows as text: what is on one line stays on one line."""
    out, mid = [], None
    for r in rows:
        if mid is not None and r["y"] <= mid <= r["y"] + r["h"]:
            out[-1] += "   " + r["text"]
        else:
            out.append(r["text"])
            mid = r["y"] + r["h"] / 2
    return "\n".join(out)
