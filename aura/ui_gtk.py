"""The GTK-only pieces of the Linux interface (the Qt interface in ui_qt/ has its own): the XApp tray icon wrapper
and the approval card."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3 as AppIndicator  # noqa: E402
from gi.repository import Gdk, Gtk  # noqa: E402

ICON_DIR = Path(__file__).resolve().parent / "icons"


class _XAppTray:
    """The XApp icon behind the AppIndicator calls the rest of the GUI makes (set_status)."""

    def __init__(self, icon):
        self.icon = icon

    def set_status(self, status) -> None:
        busy = status == AppIndicator.IndicatorStatus.ATTENTION
        self.icon.set_icon_name(str(ICON_DIR / ("aura-tray-active.svg" if busy else "aura-tray.svg")))
        self.icon.set_tooltip_text("Artemis trabajando" if busy else "Artemis")


class ApprovalCard(Gtk.Window):
    """The approval card next to the Drop: what she will do, the risk, Aprobar / Rechazar / Siempre en esta
    sesión / Siempre, and the seconds left. Always on top, does not take the focus when it appears (a click
    gives it the keyboard: Alt+A, Alt+R, Esc = Rechazar). Answered here or by voice, whichever comes first."""

    def __init__(self, on_answer):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.on_answer = on_answer  # fn(approved: bool, always: str | None)  always: None | "session" | "forever"
        self.set_title("Artemis: ¿lo hago?")
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_focus_on_map(False)
        self.set_accept_focus(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_resizable(False)
        self.stick()
        self.get_style_context().add_class("au-root")  # opaque, the panel's colours (never the GTK theme grey)
        self.set_size_request(380, -1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for c in ("au-pop", "au-flat", "au-approval"):
            box.get_style_context().add_class(c)
        head = Gtk.Box(spacing=8)
        title = Gtk.Label(label="¿Lo hago?", xalign=0)
        title.get_style_context().add_class("au-headline")
        head.pack_start(title, True, True, 0)
        self.risk = Gtk.Label(xalign=1)
        self.risk.get_style_context().add_class("au-chip")
        self.risk.set_ellipsize(3)
        self.risk.set_max_width_chars(30)
        head.pack_end(self.risk, False, False, 0)
        self.what = Gtk.Label(xalign=0)
        self.what.set_line_wrap(True)
        self.what.set_line_wrap_mode(2)  # Pango.WrapMode.WORD_CHAR
        self.what.set_lines(3)
        self.what.set_ellipsize(3)  # Pango.EllipsizeMode.END after 3 lines
        self.what.set_max_width_chars(46)
        self.what.get_style_context().add_class("au-body")
        row = Gtk.Box(spacing=8)
        self.btn = {}
        for key, text, cls in (("yes", "_Aprobar", "au-primary"), ("no", "_Rechazar", "au-secondary")):
            b = Gtk.Button.new_with_mnemonic(text)
            b.get_style_context().add_class(cls)
            b.connect("clicked", lambda _b, k=key: self._clicked(k))
            row.pack_start(b, False, False, 0)
            self.btn[key] = b
        self.left = Gtk.Label(xalign=1)
        self.left.get_style_context().add_class("au-caption")
        row.pack_end(self.left, False, False, 0)
        always = Gtk.Box(spacing=4)
        for key, text in (("session", "Siempre en esta _sesión"), ("forever", "Siem_pre")):
            b = Gtk.Button.new_with_mnemonic(text)
            b.get_style_context().add_class("au-link")
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.connect("clicked", lambda _b, k=key: self._clicked(k))
            always.pack_start(b, False, False, 0)
            self.btn[key] = b
        self.bar = Gtk.ProgressBar()
        self.total = 1.0
        box.pack_start(head, False, False, 0)
        box.pack_start(self.what, False, False, 0)
        box.pack_start(row, False, False, 2)
        box.pack_start(always, False, False, 0)
        box.pack_start(self.bar, False, False, 0)
        self.add(box)
        self.connect("key-press-event", self._key)
        self.connect("delete-event", lambda *_: (self._clicked("no"), True)[1])
        self.showing = False

    def show_for(self, summary: str, risk: str, always: bool, seconds: float, near=None) -> None:
        self.what.set_text(summary)
        self.risk.set_text(risk[:1].upper() + risk[1:])
        self.risk.set_tooltip_text(risk)
        self.total = max(1.0, float(seconds))
        self.set_left(seconds)
        self.show_all()
        for k in ("session", "forever"):
            self.btn[k].set_visible(always)  # money, credentials, permanent deletion: always asked
        self._place(near)
        self.present_with_time(Gdk.CURRENT_TIME) if False else None  # never steals the focus
        self.showing = True

    def set_left(self, seconds: float) -> None:
        self.left.set_text(f"{int(max(0, seconds))} s · o di «sí» / «no»")
        self.bar.set_fraction(max(0.0, min(1.0, seconds / getattr(self, "total", 1.0) if self.total else 0)))

    def hide_card(self) -> None:
        self.showing = False
        self.hide()

    def _place(self, near) -> None:
        try:
            w, h = self.get_size()
            scr = Gdk.Display.get_default()
            mon = scr.get_monitor_at_window(near.get_window()) if near is not None and near.get_window() else \
                scr.get_primary_monitor() or scr.get_monitor(0)
            geo = mon.get_workarea()
            if near is not None and near.get_visible():
                x, y = near.get_position()
                nw, nh = near.get_size()
                px = x - w - 12 if x - w - 12 >= geo.x else x + nw + 12
                py = y + nh // 2 - h // 2
            else:
                px, py = geo.x + geo.width - w - 24, geo.y + geo.height - h - 24
            self.move(max(geo.x, min(px, geo.x + geo.width - w)), max(geo.y, min(py, geo.y + geo.height - h)))
        except Exception:  # noqa: BLE001
            pass

    def _key(self, _w, ev) -> bool:
        if ev.keyval == Gdk.KEY_Escape:
            self._clicked("no")
            return True
        return False

    def _clicked(self, key: str) -> None:
        if not self.showing:
            return
        self.hide_card()
        self.on_answer(key != "no", key if key in ("session", "forever") else None)
