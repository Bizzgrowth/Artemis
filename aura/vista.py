"""One window as a picture, and the text in it.

A window's own pixels come from X (the compositor keeps them), so what covers it does not get in: other windows, or
Artemis's own drop and bubbles (captures came back as «a floating voice assistant»). It is not brought to
the front to be read. `texto()` reads it with ocr.py, on this PC: for apps that publish nothing by accessibility.
"""
from __future__ import annotations

import hashlib
import threading

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GdkX11  # noqa: E402

import ocr  # noqa: E402
from system_tools import on_main  # noqa: E402

_lock = threading.Lock()
_last: dict[tuple, tuple] = {}  # (xid, zone) -> (digest, rows): the same picture is not read twice
MAX_POPUPS = 6


def _popups(xid: int) -> list[int]:
    """Menus and drop-downs of the same X client on screen: separate windows that belong to what he sees there."""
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
    except TypeError:  # it was closed meanwhile
        return None
    finally:
        bad = dpy.error_trap_pop()
    if pb is None or bad:
        return None
    return pb, o[-2], o[-1]


def ventana(xid: int) -> tuple | None:
    """Any thread: (pixbuf RGB, x, y) with the window's own pixels and its open menus on top; None = not possible."""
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

    return on_main(main)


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
    with _lock:
        old = _last.get((xid, zona))
    if old and old[0] == dg:
        rows = old[1]
    else:
        rows = ocr.leer(raw, pb.get_width(), pb.get_height(), pb.get_rowstride(), pb.get_n_channels())
        with _lock:
            if len(_last) > 8:
                _last.clear()
            _last[(xid, zona)] = (dg, rows)
    return [{**r, "x": r["x"] + x0, "y": r["y"] + y0} for r in rows]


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
