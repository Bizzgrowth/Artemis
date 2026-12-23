"""Un gestor de ventanas mínimo (EWMH) para la pantalla virtual del banco en Linux (Xvfb), con ctypes sobre libX11.

Sin gestor de ventanas, Wnck (los ojos de Artemis en Linux) no ve ninguna ventana: necesita _NET_CLIENT_LIST y
_NET_ACTIVE_WINDOW. Este hace lo justo: mapea y lleva la lista de ventanas, activa (foco + delante), cierra
(WM_DELETE_WINDOW), minimiza (WM_CHANGE_STATE), maximiza / pantalla completa (_NET_WM_STATE) y mueve
(_NET_MOVERESIZE_WINDOW y ConfigureRequest). Sin marcos ni decoración.

Solo se ejecuta en una pantalla de prueba: se niega con DISPLAY vacío, :0 o :1 (la del usuario / WSLg).
Uso: DISPLAY=:93 python3 wm_minimo.py
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from ctypes import POINTER, Structure, Union, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p

MapRequest, ConfigureRequest, ClientMessage = 20, 23, 33
DestroyNotify, UnmapNotify, MapNotify, FocusIn = 17, 18, 19, 9
SubstructureRedirectMask, SubstructureNotifyMask = 1 << 20, 1 << 19
StructureNotifyMask, PropertyChangeMask = 1 << 17, 1 << 22
XA_ATOM, XA_CARDINAL, XA_WINDOW = 4, 6, 33
PropModeReplace = 0
RevertToPointerRoot = 1
CWX, CWY, CWWidth, CWHeight, CWBorderWidth, CWSibling, CWStackMode = 1, 2, 4, 8, 16, 32, 64
NormalState, IconicState = 1, 3


class XAnyEvent(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong)]


class XMapRequestEvent(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("parent", c_ulong), ("window", c_ulong)]


class XConfigureRequestEvent(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("parent", c_ulong), ("window", c_ulong), ("x", c_int), ("y", c_int), ("width", c_int),
                ("height", c_int), ("border_width", c_int), ("above", c_ulong), ("detail", c_int),
                ("value_mask", c_ulong)]


class XDestroyWindowEvent(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("event", c_ulong), ("window", c_ulong)]


class XUnmapEvent(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("event", c_ulong), ("window", c_ulong), ("from_configure", c_int)]


class XClientMessageEvent(Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("message_type", c_ulong), ("format", c_int), ("l", c_long * 5)]


class XEvent(Union):
    _fields_ = [("type", c_int), ("xany", XAnyEvent), ("xmaprequest", XMapRequestEvent),
                ("xconfigurerequest", XConfigureRequestEvent), ("xdestroywindow", XDestroyWindowEvent),
                ("xunmap", XUnmapEvent), ("xclient", XClientMessageEvent), ("pad", c_long * 24)]


class XWindowChanges(Structure):
    _fields_ = [("x", c_int), ("y", c_int), ("width", c_int), ("height", c_int), ("border_width", c_int),
                ("sibling", c_ulong), ("stack_mode", c_int)]


class XWindowAttributes(Structure):
    _fields_ = [("x", c_int), ("y", c_int), ("width", c_int), ("height", c_int), ("border_width", c_int),
                ("depth", c_int), ("visual", c_void_p), ("root", c_ulong), ("class", c_int),
                ("bit_gravity", c_int), ("win_gravity", c_int), ("backing_store", c_int),
                ("backing_planes", c_ulong), ("backing_pixel", c_ulong), ("save_under", c_int),
                ("colormap", c_ulong), ("map_installed", c_int), ("map_state", c_int),
                ("all_event_masks", c_long), ("your_event_mask", c_long), ("do_not_propagate_mask", c_long),
                ("override_redirect", c_int), ("screen", c_void_p)]


def main() -> int:
    disp_name = os.environ.get("DISPLAY", "")
    if disp_name in ("", ":0", ":0.0", ":1", ":1.0"):
        print("wm_minimo: solo en una pantalla de prueba (p. ej. DISPLAY=:93)", file=sys.stderr)
        return 2
    x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    x.XOpenDisplay.restype = c_void_p
    x.XOpenDisplay.argtypes = [c_char_p]
    x.XDefaultRootWindow.restype = c_ulong
    x.XDefaultRootWindow.argtypes = [c_void_p]
    x.XInternAtom.restype = c_ulong
    x.XInternAtom.argtypes = [c_void_p, c_char_p, c_int]
    x.XSelectInput.argtypes = [c_void_p, c_ulong, c_long]
    x.XNextEvent.argtypes = [c_void_p, POINTER(XEvent)]
    x.XMapWindow.argtypes = [c_void_p, c_ulong]
    x.XUnmapWindow.argtypes = [c_void_p, c_ulong]
    x.XRaiseWindow.argtypes = [c_void_p, c_ulong]
    x.XSetInputFocus.argtypes = [c_void_p, c_ulong, c_int, c_ulong]
    x.XConfigureWindow.argtypes = [c_void_p, c_ulong, c_uint, POINTER(XWindowChanges)]
    x.XMoveResizeWindow.argtypes = [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint]
    x.XChangeProperty.argtypes = [c_void_p, c_ulong, c_ulong, c_ulong, c_int, c_int, c_void_p, c_int]
    x.XDeleteProperty.argtypes = [c_void_p, c_ulong, c_ulong]
    x.XSendEvent.argtypes = [c_void_p, c_ulong, c_int, c_long, POINTER(XEvent)]
    x.XCreateSimpleWindow.restype = c_ulong
    x.XCreateSimpleWindow.argtypes = [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint, c_uint, c_ulong, c_ulong]
    x.XGetWindowAttributes.argtypes = [c_void_p, c_ulong, POINTER(XWindowAttributes)]
    x.XSync.argtypes = [c_void_p, c_int]
    x.XFlush.argtypes = [c_void_p]
    x.XDisplayWidth.argtypes = [c_void_p, c_int]
    x.XDisplayHeight.argtypes = [c_void_p, c_int]
    x.XKillClient.argtypes = [c_void_p, c_ulong]

    d = x.XOpenDisplay(disp_name.encode())
    if not d:
        print(f"wm_minimo: no pude abrir {disp_name}", file=sys.stderr)
        return 1
    errores = {"n": 0}
    HANDLER = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)

    def on_error(_d, _e):  # ventanas que ya no existen (BadWindow): normal, se ignoran
        errores["n"] += 1
        return 0

    handler = HANDLER(on_error)
    x.XSetErrorHandler(handler)
    root = x.XDefaultRootWindow(d)
    sw, sh = x.XDisplayWidth(d, 0), x.XDisplayHeight(d, 0)
    A = {n: x.XInternAtom(d, n.encode(), 0) for n in (
        "_NET_SUPPORTED", "_NET_CLIENT_LIST", "_NET_CLIENT_LIST_STACKING", "_NET_ACTIVE_WINDOW",
        "_NET_SUPPORTING_WM_CHECK", "_NET_WM_NAME", "UTF8_STRING", "_NET_CLOSE_WINDOW", "_NET_WM_STATE",
        "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ", "_NET_WM_STATE_FULLSCREEN",
        "_NET_WM_STATE_HIDDEN", "_NET_MOVERESIZE_WINDOW", "_NET_NUMBER_OF_DESKTOPS", "_NET_CURRENT_DESKTOP",
        "_NET_WM_DESKTOP", "_NET_DESKTOP_GEOMETRY", "_NET_WORKAREA", "_NET_FRAME_EXTENTS", "WM_PROTOCOLS",
        "WM_DELETE_WINDOW", "WM_CHANGE_STATE", "WM_STATE", "_NET_DESKTOP_NAMES", "_NET_WM_PID")}

    def prop32(w, name, typ, vals):
        arr = (c_long * max(1, len(vals)))(*vals)
        x.XChangeProperty(d, w, A[name], typ, 32, PropModeReplace, arr, len(vals))

    x.XSelectInput(d, root, SubstructureRedirectMask | SubstructureNotifyMask)
    x.XSync(d, 0)
    if errores["n"]:
        print("wm_minimo: ya hay otro gestor de ventanas en esta pantalla", file=sys.stderr)
        return 1
    check = x.XCreateSimpleWindow(d, root, -10, -10, 1, 1, 0, 0, 0)
    name = b"wm_minimo"
    for w in (root, check):
        prop32(w, "_NET_SUPPORTING_WM_CHECK", XA_WINDOW, [check])
    x.XChangeProperty(d, check, A["_NET_WM_NAME"], A["UTF8_STRING"], 8, PropModeReplace, name, len(name))
    prop32(root, "_NET_SUPPORTED", XA_ATOM, [A[n] for n in A if n.startswith("_NET_")])
    prop32(root, "_NET_NUMBER_OF_DESKTOPS", XA_CARDINAL, [1])
    prop32(root, "_NET_CURRENT_DESKTOP", XA_CARDINAL, [0])
    prop32(root, "_NET_DESKTOP_GEOMETRY", XA_CARDINAL, [sw, sh])
    prop32(root, "_NET_WORKAREA", XA_CARDINAL, [0, 0, sw, sh])

    clients: list[int] = []
    estados: dict[int, set] = {}
    previa: dict[int, tuple] = {}  # geometría antes de maximizar
    iconicas: set[int] = set()
    activa = {"w": 0}

    def publicar():
        prop32(root, "_NET_CLIENT_LIST", XA_WINDOW, clients)
        prop32(root, "_NET_CLIENT_LIST_STACKING", XA_WINDOW, clients)
        prop32(root, "_NET_ACTIVE_WINDOW", XA_WINDOW, [activa["w"]])
        x.XFlush(d)

    def poner_estado(w):
        prop32(w, "_NET_WM_STATE", XA_ATOM, [A[s] for s in sorted(estados.get(w, set()))])
        st = IconicState if w in iconicas else NormalState
        prop32(w, "WM_STATE", A["WM_STATE"], [st, 0])

    def activar(w):
        if w not in clients:
            return
        if w in iconicas:
            iconicas.discard(w)
            estados.setdefault(w, set()).discard("_NET_WM_STATE_HIDDEN")
            x.XMapWindow(d, w)
            poner_estado(w)
        x.XRaiseWindow(d, w)
        x.XSetInputFocus(d, w, RevertToPointerRoot, 0)
        clients.remove(w)
        clients.append(w)
        activa["w"] = w
        publicar()

    def geom(w):
        at = XWindowAttributes()
        x.XGetWindowAttributes(d, w, byref(at))
        return at.x, at.y, at.width, at.height

    def cambiar_estado(w, accion, nombres):
        s = estados.setdefault(w, set())
        antes = set(s)
        for n in nombres:
            if not n:
                continue
            on = accion == 1 or (accion == 2 and n not in s)
            (s.add if on else s.discard)(n)
        grande = s & {"_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ", "_NET_WM_STATE_FULLSCREEN"}
        era = antes & {"_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ", "_NET_WM_STATE_FULLSCREEN"}
        if grande and not era:
            previa[w] = geom(w)
            x.XMoveResizeWindow(d, w, 0, 0, sw, sh)
        elif era and not grande and w in previa:
            gx, gy, gw, gh = previa.pop(w)
            x.XMoveResizeWindow(d, w, gx, gy, gw, gh)
        poner_estado(w)

    def quitar(w):
        if w in clients:
            clients.remove(w)
        estados.pop(w, None)
        iconicas.discard(w)
        if activa["w"] == w:
            activa["w"] = clients[-1] if clients else 0
            if activa["w"]:
                x.XSetInputFocus(d, activa["w"], RevertToPointerRoot, 0)
        publicar()

    publicar()
    print(f"wm_minimo: gestionando {disp_name} ({sw}x{sh})", file=sys.stderr, flush=True)
    ev = XEvent()
    nombre_atomo = {v: k for k, v in A.items()}
    while True:
        x.XNextEvent(d, byref(ev))
        t = ev.type
        if t == MapRequest:
            w = ev.xmaprequest.window
            at = XWindowAttributes()
            x.XGetWindowAttributes(d, w, byref(at))
            x.XSelectInput(d, w, PropertyChangeMask | StructureNotifyMask)
            x.XMapWindow(d, w)
            if w not in clients and not at.override_redirect:
                clients.append(w)
                prop32(w, "_NET_WM_DESKTOP", XA_CARDINAL, [0])
                prop32(w, "_NET_FRAME_EXTENTS", XA_CARDINAL, [0, 0, 0, 0])
                poner_estado(w)
            activar(w)
        elif t == ConfigureRequest:
            e = ev.xconfigurerequest
            ch = XWindowChanges(e.x, e.y, e.width, e.height, e.border_width, e.above, e.detail)
            x.XConfigureWindow(d, e.window, c_uint(e.value_mask & 0x7F), byref(ch))
        elif t == DestroyNotify:
            quitar(ev.xdestroywindow.window)
        elif t == UnmapNotify:
            w = ev.xunmap.window
            if w in clients and w not in iconicas:  # la app la ocultó o la cerró
                quitar(w)
        elif t == ClientMessage:
            c = ev.xclient
            mt = nombre_atomo.get(c.message_type, "")
            w = c.window
            if mt == "_NET_ACTIVE_WINDOW":
                activar(w)
            elif mt == "_NET_CLOSE_WINDOW" and w in clients:
                m = XEvent()
                m.xclient.type = ClientMessage
                m.xclient.window = w
                m.xclient.message_type = A["WM_PROTOCOLS"]
                m.xclient.format = 32
                m.xclient.l[0] = A["WM_DELETE_WINDOW"]
                m.xclient.l[1] = 0
                x.XSendEvent(d, w, 0, 0, byref(m))
                x.XFlush(d)
            elif mt == "WM_CHANGE_STATE" and c.l[0] == IconicState and w in clients:
                iconicas.add(w)
                estados.setdefault(w, set()).add("_NET_WM_STATE_HIDDEN")
                poner_estado(w)
                x.XUnmapWindow(d, w)
                if activa["w"] == w:
                    otras = [v for v in clients if v not in iconicas]
                    activa["w"] = otras[-1] if otras else 0
                publicar()
            elif mt == "_NET_WM_STATE" and w in clients:
                cambiar_estado(w, c.l[0], [nombre_atomo.get(c.l[1], ""), nombre_atomo.get(c.l[2], "")])
                publicar()
            elif mt == "_NET_MOVERESIZE_WINDOW" and w in clients:
                flags = c.l[0]
                gx, gy, gw, gh = geom(w)
                nx = c.l[1] if flags & (1 << 8) else gx
                ny = c.l[2] if flags & (1 << 9) else gy
                nw = c.l[3] if flags & (1 << 10) else gw
                nh = c.l[4] if flags & (1 << 11) else gh
                x.XMoveResizeWindow(d, w, nx, ny, max(1, nw), max(1, nh))
                x.XFlush(d)


if __name__ == "__main__":
    sys.exit(main())
