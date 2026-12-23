"""What an action on a desktop app really changed, seen cheaply and without a model.

    antes = Antes(info, rect)      # windows, open menus, what the app publishes and its picture, just before
    ...the click...
    r = antes.despues()            # waits <= 0.4 s, less when something changes
    r.cambio, r.texto

Three independent witnesses, because each app hides from some: the X server (windows and menus), the accessibility
tree (texts, states, focus) and the window's own pixels. What was already moving before the action (a spinner, a
video, a blinking cursor) does not count, and neither does the pressed control lighting up by itself.
"""
from __future__ import annotations

import os
import time

from gi.repository import Atspi, GdkPixbuf, GLib

import desktop as dk

CELL = 8  # px per cell of the small picture
ESPERA_S = 0.4
NADA_S = 1.2  # «nothing changed» sends her looking for another way: it is only said after looking this long
OCUPADA_S = 2.5  # an app still working on what was asked is given up to this before saying that nothing changed
POCO = 45  # cells: a change this small, that the app does not explain, is not taken as the answer at once
MAX_NODOS = 700
LECTURA_S = 0.22  # a slow app (LibreOffice: ms per question) is compared only in part
Role, St = Atspi.Role, Atspi.StateType
_MARCAS = ((St.CHECKED, "marcado", "sin marcar"), (St.SELECTED, "seleccionado", "ya no seleccionado"),
           (St.EXPANDED, "desplegado", "plegado"), (St.PRESSED, "activado", "desactivado"))


# ------------------------------------------------------------------ X: windows and menus
class _X:
    """The X server asked directly (own connection, any thread)."""

    def __init__(self):
        from Xlib import X, display  # noqa: PLC0415
        self.X, self.d = X, display.Display()
        self.root = self.d.screen().root
        self.a = {n: self.d.intern_atom(n) for n in (
            "_NET_CLIENT_LIST", "_NET_WM_PID", "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_TOOLTIP",
            "_NET_WM_WINDOW_TYPE_DND", "_NET_WM_STATE", "_NET_WM_STATE_MODAL", "_NET_WM_NAME", "WM_TRANSIENT_FOR")}

    def prop(self, xid: int, name: str) -> list:
        try:
            p = self.d.create_resource_object("window", xid).get_full_property(self.a[name], self.X.AnyPropertyType)
            return p.value if p is not None else []
        except Exception:  # noqa: BLE001  (the window went away)
            return []

    def titulo(self, xid: int) -> str:
        v = self.prop(xid, "_NET_WM_NAME")
        return v.decode(errors="ignore") if isinstance(v, bytes) else str(v or "")

    def pid(self, xid: int) -> int:
        v = self.prop(xid, "_NET_WM_PID")
        return int(v[0]) if len(v) else 0

    def modal(self, xid: int) -> bool:
        return self.a["_NET_WM_STATE_MODAL"] in list(self.prop(xid, "_NET_WM_STATE"))

    def ventanas(self) -> set[int]:
        return {int(x) for x in self.prop(self.root.id, "_NET_CLIENT_LIST")}

    def menus(self, globos: bool = False) -> dict[int, tuple]:
        """(globos: only the tooltips.) Override-redirect windows on screen (menus, drop-downs, popovers), not tooltips: xid -> geometry."""
        out = {}
        for w in self.root.query_tree().children:
            try:
                at = w.get_attributes()
                if not at.override_redirect or at.map_state != self.X.IsViewable:
                    continue
                g = w.get_geometry()
                if g.width <= 24 or g.height <= 16 or g.x + g.width <= 0 or g.y + g.height <= 0:
                    continue
                kind = list(self.prop(w.id, "_NET_WM_WINDOW_TYPE"))
                tip = self.a["_NET_WM_WINDOW_TYPE_TOOLTIP"] in kind
                if tip != globos or self.a["_NET_WM_WINDOW_TYPE_DND"] in kind:
                    continue
                out[w.id] = (g.x, g.y, g.width, g.height)
            except Exception:  # noqa: BLE001
                continue
        return out

    def cerrar(self):
        try:
            self.d.close()
        except Exception:  # noqa: BLE001
            pass


def es_modal(xid: int) -> bool:
    x = _X()
    try:
        return x.modal(xid)
    finally:
        x.cerrar()


# ------------------------------------------------------------------ pixels
def _imagen(x: _X, xid: int):
    """(pixbuf, x, y) through our own connection: nothing on the GTK thread, which is drawing her. None = not this way
    (part of the window is off the screen, another depth)."""
    try:
        w = x.d.create_resource_object("window", xid)
        g, o = w.get_geometry(), w.translate_coords(x.root, 0, 0)
        im = w.get_image(0, 0, g.width, g.height, x.X.ZPixmap, 0xFFFFFFFF)
    except Exception:  # noqa: BLE001
        return None
    if len(im.data) != g.width * g.height * 4:
        return None
    raw = bytearray(im.data)
    raw[3::4] = b"\xff" * (g.width * g.height)
    return (GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(raw)), GdkPixbuf.Colorspace.RGB, True, 8, g.width, g.height,
                                            g.width * 4), -o.x, -o.y)


def _foto(xid: int, x: _X | None = None):
    """(bytes, cells wide, cells high, x, y) of the window's own pixels, one cell per CELL px; None = not visible."""
    import vista  # noqa: PLC0415
    got = _imagen(x, xid) if x is not None else None
    try:
        got = got or dk.on_main(vista._pix, xid)
    except TimeoutError:
        return None
    if got is None:
        return None
    pb, x, y = got
    cw, ch = max(1, pb.get_width() // CELL), max(1, pb.get_height() // CELL)
    s = pb.scale_simple(cw, ch, GdkPixbuf.InterpType.TILES)
    n, rs, raw = s.get_n_channels(), s.get_rowstride(), bytes(s.get_pixels())
    if n == 3:
        cells = b"".join(raw[r * rs:r * rs + cw * 3] for r in range(ch))
    else:
        cells = b"".join(raw[r * rs + c * n:r * rs + c * n + 3] for r in range(ch) for c in range(cw))
    return cells, cw, ch, x, y


def _dif(a, b) -> set | None:
    """Cells (column, row) that differ; None = not comparable (other size)."""
    if a is None or b is None or a[1:3] != b[1:3]:
        return None
    if a[0] == b[0]:
        return set()
    w, out = a[1], set()
    for r in range(a[2]):
        ra, rb = a[0][r * w * 3:(r + 1) * w * 3], b[0][r * w * 3:(r + 1) * w * 3]
        if ra != rb:
            out |= {(i // 3, r) for i in range(w * 3) if abs(ra[i] - rb[i]) > 2}
    return out


def _caja(cells: set, foto) -> tuple:
    xs, ys = [c for c, _ in cells], [r for _, r in cells]
    return (foto[3] + min(xs) * CELL, foto[4] + min(ys) * CELL, (max(xs) - min(xs) + 1) * CELL,
            (max(ys) - min(ys) + 1) * CELL)


# ------------------------------------------------------------------ what the app publishes
def raices(info: dict) -> list:
    """AT-SPI thread: the window's frame and the open menus, popovers and dialogs of its app."""
    app = dk._app_of(info["pid"])
    if app is None:
        return []
    frame = dk._frame_of(app, info)
    out = [frame] if frame is not None else []
    for f in dk._children(app, 60):
        try:
            if f != frame and f.get_role() not in (Role.FRAME, Role.TOOL_TIP) and f.get_state_set().contains(St.SHOWING):
                out.append(f)
        except GLib.Error:
            continue
    return out


def _firma(info: dict) -> tuple[dict, bool]:
    """AT-SPI thread: {node: (role, name, value, states, focused)} of what is showing, and whether it is all of it."""
    out, end = {}, time.monotonic() + LECTURA_S
    for root in raices(info):
        stack = [root]
        while stack:
            if len(out) >= MAX_NODOS or time.monotonic() > end:
                return out, False
            n = stack.pop()
            try:
                role, s = n.get_role(), n.get_state_set()
                if not s.contains(St.SHOWING) and role not in (Role.FRAME, *dk.DOCS):
                    continue
                name = (n.get_name() or "").strip()
                val = dk._valor(n, role)
            except GLib.Error:
                continue
            out[n] = (role, name, val, tuple(s.contains(m[0]) for m in _MARCAS), s.contains(St.FOCUSED))
            if not dk._enorme(n, role):
                stack.extend(reversed(dk._children(n, 200)))
    return out, True


def _cpu(pid: int) -> int:
    """Ticks (10 ms) of CPU the app has used; -1 unknown. A process waiting for its turn on a loaded PC counts as busy."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            v = f.read().rsplit(")", 1)[1].split()
        return int(v[11]) + int(v[12]) + (1 if v[0] in "RD" else 0)
    except (OSError, ValueError, IndexError):
        return -1


class Cambio:
    def __init__(self, cambio: bool, texto: str, propio: bool = False):
        self.cambio, self.texto, self.propio = cambio, texto, propio


class Antes:
    def __init__(self, info: dict, rect: tuple | None = None, muda: bool = False, acc=None):
        """rect: the control about to be pressed (it may light up without anything happening)."""
        self.info, self.rect, self.muda, self.acc = info, rect, muda, acc
        self.x, self.ax, self.ahora = _X(), {}, {}
        self.zona = None  # the part of the window that changed
        self.espera_menu = False  # a right click: selecting the item is only the first half, its menu is the effect
        self.wins, self.menus = self.x.ventanas(), self.x.menus()
        self.title = self.x.titulo(info["xid"])
        t0 = time.monotonic()
        self.f0 = _foto(info["xid"], self.x)
        self.todo = not muda and dk.atspi(self._mira, self.ax)
        time.sleep(max(0.0, 0.07 - (time.monotonic() - t0)))
        self.f1 = _foto(info["xid"], self.x)
        self.vivo = set()  # cells that were already changing by themselves
        for c, r in _dif(self.f0, self.f1) or ():
            self.vivo |= {(c + i, r + j) for i in range(-3, 4) for j in range(-3, 4)}

    def _mira(self, donde: dict) -> bool:
        seen, whole = _firma(self.info)
        donde.update(seen)
        return whole

    def _propias(self) -> set:
        """Cells of the pressed control and of the one that had the focus: their highlight is not an effect."""
        out, rects = set(), [self.rect] if self.rect else []
        if self.f1 is None:
            return out
        rects += dk.atspi(lambda: [dk._ext(n) for n, v in self.ax.items() if v[4]])
        for x, y, w, h in rects:
            if 0 < w * h < 0.5 * self.f1[1] * self.f1[2] * CELL * CELL:
                x0, y0 = (x - self.f1[3]) // CELL - 1, (y - self.f1[4]) // CELL - 1
                out |= {(c, r) for c in range(x0, x0 + w // CELL + 4) for r in range(y0, y0 + h // CELL + 4)}
        return out

    def despues(self, espera: float = ESPERA_S, globo: bool = False) -> Cambio:
        """globo: the pointer rests on it: what its tooltip says counts too."""
        try:
            return self._despues(espera, globo)
        finally:
            self.cerrar()

    def cerrar(self) -> None:
        """Accessibility objects must die on their own thread: anywhere else libatspi crashes the process."""
        def soltar():
            self.ax.clear()
            self.ahora.clear()
            self.acc = None

        self.x.cerrar()
        dk.atspi(soltar)

    def _globo(self) -> str:
        tips = self.x.menus(True)
        if not tips:
            return ""

        def ax():
            for f in dk._children(dk._app_of(self.info["pid"]), 60):
                if dk._role(f) == Role.TOOL_TIP and dk._states(f).contains(St.SHOWING):
                    return dk._name(f) or dk._texto_fila(f)
            return ""

        t = dk.atspi(ax)
        if not t:
            x, y, w, h = next(iter(tips.values()))
            try:
                import vista  # noqa: PLC0415
                t = " ".join(r["text"] for r in vista.texto(next(iter(tips))) or [])
            except Exception:  # noqa: BLE001
                t = ""
        return f"su ayuda dice «{t[:120]}»" if t else ""

    def _despues(self, espera: float, globo: bool) -> Cambio:
        propias, t0 = self._propias(), time.monotonic()
        gasto, visto = _cpu(self.info["pid"]), t0
        xid, pid = self.info["xid"], self.info["pid"]
        fuera, dentro, since, new, menus, gone, grown = set(), set(), None, [], {}, False, False
        pub = None  # what the app published when only a little had changed
        while True:
            wins = self.x.ventanas()
            gone = xid not in wins and xid in self.wins
            new = [w for w in wins - self.wins if self.x.pid(w) != os.getpid()]
            menus = {k: g for k, g in self.x.menus().items() if k not in self.menus and self.x.pid(k) != os.getpid()}
            if gone or new or menus:
                time.sleep(0.09)  # its controls are published a moment after it is mapped
                break
            f = _foto(xid, self.x)
            d = _dif(self.f1, f)
            if d is None:
                grown = f is not None and self.f1 is not None
                d = set()
            d -= self.vivo
            dentro, fuera = d & propias, d - propias
            now = time.monotonic()
            if (len(fuera) > 3 or grown) and not self.espera_menu:
                since = since or now
                if self.menus and not self.x.menus().keys() & self.menus.keys():
                    espera = max(espera, 0.9)  # a menu closed: what was chosen in it (a dialog…) comes a moment later
                    fuera = set()
                elif now - since > 0.12 and not globo and not grown and len(fuera) < POCO and not self.muda and pub != []:
                    self.zona = _caja(fuera, self.f1)
                    pub = self._publicado()
                    if pub:
                        break
                    espera = max(espera, 0.9)  # a status line, a cursor: what was asked for may still be coming
                elif now - since > 0.12 and not globo and (len(fuera) >= POCO or self.muda or grown):  # what follows at once (a dialog after a repaint) is still seen
                    break
            if self.espera_menu and now - t0 < 1.2:
                time.sleep(0.03)
                continue
            if globo and now - t0 > 0.3 and (t := self._globo()):
                return Cambio(True, t)
            if now - t0 > espera:
                if globo or dentro or len(fuera) > 3 or now - t0 > OCUPADA_S:
                    break
                g = _cpu(pid)
                if g > gasto:  # nothing to see yet, but it is working on it
                    gasto, visto = g, now
                elif now - visto > 0.25 and now - t0 > NADA_S:
                    break
            time.sleep(0.03)
        self.zona = _caja(fuera, self.f1) if fuera else None
        parts = []
        if gone:
            parts.append(f"se cerró la ventana «{self.title[:60]}»")
        # another app may open something by chance: only this app's windows, or one that took the front, are the effect
        act = dk.on_main(dk.st.active_xid)
        mine = [w for w in new if w == act or self.x.pid(w) == pid or xid in list(self.x.prop(w, "WM_TRANSIENT_FOR"))]
        for w in mine[:2]:
            parts.append(dk._resumen(w))
        if not mine and not gone:
            t = self.x.titulo(xid)
            if t != self.title:
                parts.append(f"la ventana ahora se titula «{t[:70]}»")
        if not gone and not mine:
            pub = pub or self._publicado(bool(menus))
            ops, fin = [], time.monotonic() + 1.1
            while menus and not self.muda and not any("[" in p for p in pub) and time.monotonic() < fin:
                antes, ops = ops, dk.atspi(self._opciones)  # it is on the screen before all its options are published
                if ops and len(ops) == len(antes):
                    pub = ["se abrió el menú: " + ", ".join(ops)] + pub
                    break
                time.sleep(0.12)
            parts += pub
        left = [k for k in self.menus if k not in self.x.menus()]
        if left and not menus and not gone:
            parts.append("se cerró el menú")
        import ocr  # noqa: PLC0415
        lector = ocr._p is not None and ocr._p.poll() is None  # starting it takes seconds: only if it is awake
        if left and self.muda and not menus:
            fuera = set()  # what the menu covered: nothing new to read
        if not gone and not mine and (menus or fuera or grown) and (self.muda or (menus and lector and not any("[" in p for p in parts))):
            leido = self._leido(menus)
            if leido:
                parts.append(leido)
        if parts and menus and not any("[" in p or "menú" in p for p in parts):
            parts.append("se abrió un menú; elementos lo lista")
        if not parts and not menus and not self.muda and (len(fuera) > 3 or grown):
            time.sleep(0.25)  # it is drawn before it is published: what it says is worth more than «the picture changed»
            parts += self._publicado()
        if not parts and (menus or len(fuera) > 3 or grown):
            parts.append("se abrió un menú; elementos lo lista" if menus else "solo cambió un detalle de la imagen"
                         if 0 < len(fuera) < POCO else "cambió la imagen de la ventana" + (f" (zona {self.zona[2]}x{self.zona[3]} en {self.zona[0]},"
                         f"{self.zona[1]})" if self.zona else ""))
            if self.info.get("dialog"):
                parts.append("el diálogo sigue abierto")
        if parts:
            return Cambio(True, "; ".join(parts))
        return Cambio(False, "", propio=len(dentro) > 3)

    def _opciones(self) -> list[str]:
        """AT-SPI thread: the options of the menu that just opened, without comparing the whole window."""
        ids, end = [], time.monotonic() + 0.9
        frame = dk._frame_of(dk._app_of(self.info["pid"]), self.info)
        for root in raices(self.info):
            stack = [] if root == frame else [root]
            while stack and len(ids) < 40 and time.monotonic() < end:
                n = stack.pop()
                try:
                    role = n.get_role()
                    if role in dk.DE_MENU and n not in self.ax and n.get_state_set().contains(St.SHOWING) and dk._name(n):
                        ids.append((n, role))
                        continue  # a submenu is still closed
                except GLib.Error:
                    continue
                stack.extend(reversed(dk._children(n, 300)))  # file managers keep dozens of hidden options in it
        return dk._fila_corta(ids, self.info, 24)

    def _publicado(self, menu: bool = False) -> list[str]:
        """The difference in what the app publishes: new controls (with id), texts, states, focus."""
        if self.muda:
            return []
        def ax():
            todo, now = self._mira(self.ahora), self.ahora
            out, states, texts, focus = [], [], [], ""
            for n, v in now.items():
                old = self.ax.get(n)
                if old is None:
                    continue
                if v[0] == Role.PARAGRAPH:
                    continue  # its text is told by the node inside
                if old[1] != v[1] and v[1]:
                    texts.append(v[1])
                elif old[2] != v[2]:
                    states.append(f"{dk._rotulo(n, v[0]) or dk.ROLE_ES.get(v[0], 'campo')} = «{v[2][:60]}»")
                for k, m in enumerate(_MARCAS):
                    if old[3][k] != v[3][k] and (v[3][k] or v[0] in dk.MARCABLES) and not (k == 3 and old[3][0] != v[3][0]):
                        states.append(f"«{dk._rotulo(n, v[0]) or dk.ROLE_ES.get(v[0], '')}» {m[1] if v[3][k] else m[2]}")
                if v[4] and not old[4] and n != self.acc:
                    focus = dk._rotulo(n, v[0])
            if menu and self.acc is not None and dk._role(self.acc) in (Role.MENU, Role.MENU_ITEM):
                own = [(n, dk._role(n)) for n in dk._children(self.acc, 60)]  # its items, whatever state they claim
                rows = dk._fila_corta([o for o in own if o[1] in dk.DE_MENU], self.info, 24)
                if rows:
                    return ["se abrió el menú: " + ", ".join(rows)]
            if self.todo and todo:
                fresh = [(n, v) for n, v in now.items() if n not in self.ax]
                ids = [(n, v[0]) for n, v in fresh if v[0] in dk.INTERACTIVE]
                rows = dk._fila_corta(ids, self.info, 14)
                if rows:
                    kind = "se abrió el menú" if all(r in dk.DE_MENU for _n, r in ids) else "aparece"
                    out.append(f"{kind}: " + ", ".join(rows))
                texts += [v[1] for n, v in fresh if v[1] and v[0] in (Role.LABEL, Role.STATIC, Role.HEADING, Role.ALERT)]
                old_t = {v[1] for v in now.values()}
                lost = [v[1] for n, v in self.ax.items() if n not in now and v[1] and v[0] in dk.INTERACTIVE
                        and v[0] not in dk.DE_MENU and v[1] not in old_t]
                if lost and not rows:
                    out.append("ya no está: " + ", ".join(f"«{t[:40]}»" for t in lost[:4]))
            elif not states and not texts and self.zona:
                texts += self._en_zona({v[1] for v in self.ax.values()})
            out += states[:4]
            if texts:
                out.append("ahora dice " + ", ".join(f"«{t[:90]}»" for t in dict.fromkeys(texts[:4])))
            if focus and not out:
                out.append(f"el cursor pasó a «{focus}»")
            return out

        return dk.atspi(ax)

    def _en_zona(self, sabidos: set) -> list[str]:
        """AT-SPI thread. A tree too big to compare whole: what is published now where the picture changed."""
        x, y, w, h = self.zona
        out = []
        root = next(iter(raices(self.info)), None)
        for d in (dk._find_docs(root, time.monotonic() + 0.15) or [root])[:1] if root is not None and w * h < 250000 else []:
            for k in (0.08, 0.3, 0.6, 0.9):
                try:
                    n = d.get_accessible_at_point(int(x + w * k), y + h // 2, Atspi.CoordType.SCREEN)
                    t = (dk._name(n) or dk._text(n, 90).replace("\ufffc", " ").strip()) if n is not None else ""
                except GLib.Error:
                    t = ""
                if t and t not in sabidos and t not in out:
                    out.append(t)
        return out

    def _leido(self, menus: dict) -> str:
        """An app (or a menu) that publishes nothing: the text in what changed, read from its picture."""
        rects = list(menus.values()) + ([self.zona] if self.zona and not menus else [])
        if not rects:
            rects = [self.info["geom"]]
        x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
        x1, y1 = max(r[0] + r[2] for r in rects), max(r[1] + r[3] for r in rects)
        pad = 0 if menus else 12
        rows = dk._ocr_list(self.info, "", 30 if menus else 14, (x0 - pad, y0 - pad, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad),
                            menus=list(menus.values()))
        return (("se abrió un menú: " if menus else "ahora se lee: ") + ", ".join(rows)) if rows else ""
