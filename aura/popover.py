"""The command box: header with state, ask field with the mic, the always-open
mic row (in place of Live), the mode control, the answer, the Now card with
its steps, and Recent."""

from __future__ import annotations

import math
import time
from typing import Callable

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import theme  # noqa: E402
from theme import C, css_rgba  # noqa: E402

CSS = f"""
.ff-root {{ background-color: {css_rgba(C['surface'])}; }}
.ff-root .ff-pop {{ border-radius: 0; }}
.ff-pop {{
  background-color: {css_rgba(C['surface'])};
  border-radius: 14px;
  border: 1px solid {css_rgba(C['hairlineStrong'])};
  font-family: {theme.SANS};
  color: {css_rgba(C['ink'])};
}}
.ff-pop label {{ color: {css_rgba(C['ink'])}; }}
.ff-title {{ font-size: 13px; font-weight: 600; }}
.ff-caption, .ff-pop label.ff-caption {{ font-size: 11px; font-weight: 500; color: {css_rgba(C['ink2'])}; }}
.ff-pop label.ff-ink2 {{ color: {css_rgba(C['ink2'])}; }}
.ff-pop label.ff-ink3 {{ color: {css_rgba(C['ink3'])}; }}
.ff-callout {{ font-size: 12px; }}
.ff-body {{ font-size: 13px; }}
.ff-headline {{ font-size: 13px; font-weight: 600; }}
.ff-label {{ font-size: 12px; font-weight: 600; }}
.ff-mono {{ font-family: {theme.MONO}; font-size: 11px; }}
.ff-section {{ font-size: 11px; font-weight: 500; }}
.ff-pop label.ff-section {{ color: {css_rgba(C['ink3'])}; }}
.ff-field {{
  background-color: {css_rgba(C['sunken'])};
  border-radius: 8px;
  border: 1px solid {css_rgba(C['hairline'])};
}}
.ff-field.focused {{ border: 1.5px solid rgba(58,168,245,0.6); }}
.ff-field entry {{
  background: transparent; border: none; box-shadow: none; outline: none;
  color: {css_rgba(C['ink'])}; font-size: 13px; caret-color: {css_rgba(C['canopy'])};
  padding: 0; min-height: 0;
}}
.ff-keycap {{
  font-family: {theme.MONO}; font-size: 11px; color: {css_rgba(C['ink2'])};
  background-color: {css_rgba(C['surface'])}; border: 1px solid {css_rgba(C['hairlineStrong'])};
  border-radius: 5px; padding: 1px 6px;
}}
.ff-track {{ background-color: {css_rgba(C['sunken'])}; border-radius: 9px; padding: 2px; }}
.ff-seg {{
  background: transparent; background-image: none; border: none; box-shadow: none;
  border-radius: 7px; min-height: 24px; padding: 0; font-size: 12px; color: {css_rgba(C['ink'])};
  text-shadow: none; -gtk-icon-shadow: none;
}}
.ff-seg label {{ font-size: 12px; }}
.ff-seg:hover {{ background-color: rgba(27,79,128,0.05); }}
.ff-seg.selected {{
  background-color: {css_rgba(C['surface'])};
  box-shadow: 0 1px 1.5px rgba(0,0,0,0.25), inset 0 0 0 1px {css_rgba(C['hairline'])};
}}
.ff-seg.selected label {{ font-weight: 600; }}
.ff-seg:checked {{
  background-color: {css_rgba(C['surface'])};
  box-shadow: 0 1px 1.5px rgba(0,0,0,0.25), inset 0 0 0 1px {css_rgba(C['hairline'])};
}}
.ff-seg:checked label {{ font-weight: 600; color: rgb(27,79,128); }}
.ff-seg:disabled label {{ color: {css_rgba(C['ink3'])}; }}
.ff-card {{ background-color: {css_rgba(C['sunken'])}; border-radius: 10px; padding: 10px 12px; }}
.ff-filter {{ font-size: 11px; padding: 0 2px; min-width: 0; }}
.ff-filter label {{ font-size: 11px; }}
.ff-pop.ff-flat {{ border-radius: 0; border: none; }}
.ff-pop combobox entry, .ff-pop combobox button {{ min-height: 0; padding-top: 3px; padding-bottom: 3px; }}
.ff-pop spinbutton {{ min-height: 0; }}
.ff-divider {{ background-color: {css_rgba(C['hairline'])}; min-height: 1px; }}
.ff-link {{
  background: transparent; background-image: none; border: none; box-shadow: none; padding: 0 2px;
  min-height: 0; min-width: 0; text-shadow: none;
}}
.ff-link label {{ font-size: 12px; color: {css_rgba(C['ink2'])}; }}
.ff-link:hover label {{ color: {css_rgba(C['ink'])}; }}
.ff-secondary {{
  background-color: {css_rgba(C['surface'])}; background-image: none;
  border: 1px solid {css_rgba(C['hairlineStrong'])}; border-radius: 7px; box-shadow: none;
  min-height: 26px; padding: 0 12px; text-shadow: none;
}}
.ff-secondary label {{ font-size: 12.5px; font-weight: 500; color: {css_rgba(C['ink'])}; }}
.ff-primary {{
  background-color: {css_rgba(C['canopy'])}; background-image: none;
  border: 1px solid {css_rgba(C['canopyDeep'])}; border-radius: 7px; box-shadow: none;
  min-height: 28px; padding: 0 16px; text-shadow: none;
}}
.ff-primary:hover {{ background-color: {css_rgba(C['canopyDeep'])}; }}
.ff-primary label {{ font-size: 12.5px; font-weight: 600; color: #FFFFFF; }}
.ff-chip {{ background-color: {css_rgba(C['sunken'])}; border-radius: 9px; padding: 2px 8px; }}
.ff-pop label.ff-chip {{ font-size: 11px; font-weight: 500; color: {css_rgba(C['holdDeep'])}; }}
.ff-approval {{ padding: 14px 16px 12px 16px; }}
.ff-who {{ border-radius: 8px; padding: 1px 7px; }}
.ff-pop label.ff-who {{ font-size: 10.5px; font-weight: 600; }}
.ff-pop label.ff-who-tu {{ background-color: {css_rgba(C['holdDeep'])}; color: #FFFFFF; }}
.ff-pop label.ff-who-aura {{ background-color: {css_rgba(C['canopy'])}; color: #FFFFFF; }}
.ff-pop label.ff-who-omit {{ background-color: {css_rgba(C['sunken'])}; color: {css_rgba(C['ink3'])}; }}
.ff-pop label.ff-omit {{ color: {css_rgba(C['ink3'])}; font-style: italic; }}
.ff-approval progressbar trough {{ min-height: 3px; background-color: {css_rgba(C['sunken'])}; border: none; }}
.ff-approval progressbar progress {{ min-height: 3px; background-color: {css_rgba(C['canopy'])}; border: none; }}
.ff-stop {{
  background-color: {css_rgba(C['surface'])}; background-image: none;
  border: 1px solid {css_rgba(C['hairlineStrong'])}; border-radius: 11px; box-shadow: none;
  min-height: 20px; padding: 0 7px; text-shadow: none;
}}
.ff-stop label {{ font-size: 12px; font-weight: 600; color: {css_rgba(C['ink'])}; }}
.ff-icon-btn {{
  background: transparent; background-image: none; border: none; box-shadow: none; padding: 2px;
  min-height: 0; min-width: 0; color: {css_rgba(C['ink2'])}; -gtk-icon-shadow: none;
}}
.ff-icon-btn:hover {{ color: {css_rgba(C['ink'])}; }}
.ff-scroll, .ff-scroll viewport {{ background: transparent; border: none; }}
.ff-pop switch {{
  background-image: none; background-color: rgba(27,79,128,0.16); border: none;
  border-radius: 10px; min-width: 32px; min-height: 18px;
}}
.ff-pop switch:checked {{ background-color: {css_rgba(C['canopy'])}; }}
.ff-pop switch slider {{
  background-image: none; background-color: white; border: none; border-radius: 9px;
  min-width: 16px; min-height: 16px; margin: 1px; box-shadow: 0 0.5px 1px rgba(0,0,0,0.2);
}}
"""


def label(text: str = "", cls: str | tuple = (), xalign: float = 0.0, wrap: bool = False,
          lines: int = 0, ellipsize: bool = False) -> Gtk.Label:
    lb = Gtk.Label(label=text, xalign=xalign)
    for c in ((cls,) if isinstance(cls, str) else cls):
        lb.get_style_context().add_class(c)
    if wrap:
        lb.set_line_wrap(True)
        lb.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lb.set_max_width_chars(44)
        if lines:
            lb.set_lines(lines)
            lb.set_ellipsize(Pango.EllipsizeMode.END)
    elif ellipsize:
        lb.set_ellipsize(Pango.EllipsizeMode.END)
    return lb


MIC_KNOBS = (
    ("mic.supresor", "Intensidad del supresor", 0, 100, 1, "%"),
    ("mic.puerta_umbral", "Puerta: umbral (más alto = solo voz cercana)", -70, -6, 1, " dB"),
    ("mic.puerta_reduccion", "Puerta: cuánto baja lo demás", 0, 90, 1, " dB"),
    ("mic.puerta_ataque", "Puerta: apertura", 1, 100, 1, " ms"),
    ("mic.puerta_mantener", "Puerta: mantener abierta tras hablar", 0, 1500, 10, " ms"),
    ("mic.puerta_soltar", "Puerta: cierre", 10, 2000, 10, " ms"),
    ("mic.ganancia", "Volumen del micrófono", 10, 150, 1, "%"),
)


def mic_knob(box, app, key, name, lo, hi, step, unit):
    """One slider row: name + value on top, the scale below. app.mic_param(key, v) applies it live."""
    row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    head = Gtk.Box(spacing=6)
    head.pack_start(label(name, "ff-caption"), True, True, 0)
    try:
        v0 = int(app.mic_param_value(key))
    except Exception:  # noqa: BLE001
        v0 = lo
    val = label(f"{v0}{unit}", "ff-caption")
    head.pack_end(val, False, False, 0)
    sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
    sc.set_draw_value(False)
    sc.set_value(v0)
    sc.set_hexpand(True)

    def moved(s):
        v = int(round(s.get_value()))
        val.set_text(f"{v}{unit}")
        app.mic_param(key, v)
    sc.connect("value-changed", moved)
    row.pack_start(head, False, False, 0)
    row.pack_start(sc, False, False, 0)
    box.pack_start(row, False, False, 0)
    return sc


class OptLabel(Gtk.Label):
    """A label that disappears while it has no text (so an empty line never leaves a blank gap). `also` are other
    widgets (a dot beside it...) that follow it."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.also: list[Gtk.Widget] = []
        self.set_no_show_all(True)
        self._sync()

    def _sync(self) -> None:
        on = bool((self.get_text() or "").strip())
        self.set_visible(on)
        for w in self.also:
            w.set_visible(on)

    def set_text(self, text) -> None:  # noqa: D401
        super().set_text(text or "")
        self._sync()

    def set_label(self, text) -> None:
        super().set_label(text or "")
        self._sync()


def opt_label(text: str = "", cls: str | tuple = (), wrap: bool = False, lines: int = 0,
              ellipsize: bool = False) -> OptLabel:
    lb = label(text, cls, wrap=wrap, lines=lines, ellipsize=ellipsize)
    new = OptLabel(label=text, xalign=0.0)
    for c in lb.get_style_context().list_classes():
        new.get_style_context().add_class(c)
    if wrap:
        new.set_line_wrap(True)
        new.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        new.set_max_width_chars(44)
        if lines:
            new.set_lines(lines)
            new.set_ellipsize(Pango.EllipsizeMode.END)
    elif ellipsize:
        new.set_ellipsize(Pango.EllipsizeMode.END)
    new._sync()
    return new


def drawing(w: int, h: int, fn) -> Gtk.DrawingArea:
    da = Gtk.DrawingArea()
    da.set_size_request(w, h)
    da.connect("draw", lambda _w, cr: fn(cr) or False)
    return da


def link(text: str, cb) -> Gtk.Button:
    b = Gtk.Button(label=text, relief=Gtk.ReliefStyle.NONE)
    b.get_style_context().add_class("ff-link")
    b.connect("clicked", lambda *_: cb())
    return b


class Popover(Gtk.Window):
    def __init__(self, app):
        super().__init__(title="Aura")
        self.app = app
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.set_resizable(False)
        # Opaque window (no RGBA visual): a transparent popup could be left invisible-but-focused by the
        # compositor (20/12: typing into a panel he could not see). Square corners are the price.
        screen = self.get_screen()
        self.get_style_context().add_class("ff-root")
        css = Gtk.CssProvider()
        css.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.connect("focus-out-event", self._focus_out)
        self.connect("key-press-event", self._key)
        self.connect("delete-event", lambda *_: self.hide() or True)
        self.state = "idle"
        self.connected = False
        self.steps: list[dict] = []
        self.task: dict | None = None
        self.t0 = time.monotonic()
        self.keep_open = False

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.get_style_context().add_class("ff-pop")
        root.set_size_request(360, -1)
        self.add(root)

        # 1. header
        hdr = Gtk.Box(spacing=8)
        self._pad(hdr, 12, 10)
        hdr.pack_start(drawing(16, 16, self._draw_mark), False, False, 0)
        hdr.pack_start(label("Aura", "ff-title"), False, False, 0)
        self.status_dot = drawing(6, 6, self._draw_status_dot)
        self.status_dot.set_valign(Gtk.Align.CENTER)
        self.status_text = label("Conectando", "ff-caption")
        gear = Gtk.Button.new_from_icon_name("emblem-system-symbolic", Gtk.IconSize.MENU)
        gear.get_style_context().add_class("ff-icon-btn")
        gear.set_tooltip_text("Ajustes")
        gear.connect("clicked", lambda *_: self.app.open_settings())
        st = Gtk.Box(spacing=5)
        st.pack_start(self.status_dot, False, False, 0)
        st.pack_start(self.status_text, False, False, 0)
        hdr.pack_end(gear, False, False, 0)
        hdr.pack_end(st, False, False, 6)
        root.pack_start(hdr, False, False, 0)

        # 5. ask field
        field = Gtk.Box(spacing=8)
        field.get_style_context().add_class("ff-field")
        field.set_size_request(-1, 40)
        field.set_margin_start(14)
        field.set_margin_end(14)
        self.field = field
        mic = Gtk.EventBox()
        mic.set_size_request(28, 28)
        mic.set_valign(Gtk.Align.CENTER)
        mic.set_margin_start(6)
        mic.set_tooltip_text("Te escucho siempre (o pulsa aquí para hablar ya)")
        mic.add(drawing(28, 28, self._draw_mic))
        mic.connect("button-press-event", lambda *_: self.app.talk() or True)
        self.mic = mic
        self.entry = Gtk.Entry()
        self.entry.set_has_frame(False)
        self.entry.set_placeholder_text("Pídele algo a Aura")
        self.entry.connect("activate", lambda *_: self._submit())
        self.entry.connect("focus-in-event", lambda *_: field.get_style_context().add_class("focused") or False)
        self.entry.connect("focus-out-event", lambda *_: field.get_style_context().remove_class("focused") or False)
        field.pack_start(mic, False, False, 0)
        field.pack_start(self.entry, True, True, 0)
        field.set_margin_end(14)
        self.entry.set_margin_end(8)
        root.pack_start(field, False, False, 0)

        # 6. talk hint
        hint = Gtk.Box(spacing=6)
        self._pad(hint, 6, 0)
        hint.pack_start(label("Habla cuando quieras, sin tocar nada", "ff-caption"), False, False, 0)
        root.pack_start(hint, False, False, 0)

        # 8. mode block: open mic row + segments + note
        block = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self._pad(block, 10, 12)
        live = Gtk.Box(spacing=8)
        live.set_margin_bottom(3)
        self.live_dot = drawing(6, 6, lambda cr: self._dot(cr, C["canopy"] if self.app.settings.get("open_mic")
                                                           else C["ink3"]))
        self.live_dot.set_valign(Gtk.Align.CENTER)
        lt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        lt.pack_start(label("Micrófono abierto", "ff-label"), False, False, 0)
        self.live_sub = opt_label("", "ff-caption", wrap=True, lines=2)
        lt.pack_start(self.live_sub, False, False, 0)
        self.live_switch = Gtk.Switch()
        self.live_switch.set_valign(Gtk.Align.CENTER)
        self.live_switch.set_active(bool(self.app.settings.get("open_mic")))
        self.live_switch.connect("notify::active", lambda s, _p: self.app.set_open_mic(s.get_active()))
        live.pack_start(self.live_dot, False, False, 0)
        live.pack_start(lt, True, True, 0)
        live.pack_end(self.live_switch, False, False, 0)
        block.pack_start(live, False, False, 0)
        # MICRÓFONO: hear yourself live as Aura hears you, and the voice filters (applied at once)
        mon = Gtk.Box(spacing=8)
        mt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        mt.pack_start(label("Escucharme en tiempo real", "ff-label"), False, False, 0)
        mt.pack_start(label("Prueba de micrófono: Aura no responde mientras tanto. Usa audífonos.", "ff-caption", wrap=True),
                      False, False, 0)
        self.monitor_switch = Gtk.Switch()
        self.monitor_switch.set_valign(Gtk.Align.CENTER)
        self.monitor_switch.connect("notify::active", lambda s, _p: s.get_active() != bool(
            getattr(self.app, "_monitor_want", False)) and self.app._mic_monitor(s.get_active()))
        mon.pack_start(mt, True, True, 0)
        mon.pack_end(self.monitor_switch, False, False, 0)
        block.pack_start(mon, False, False, 0)
        filt = Gtk.Box(spacing=2, homogeneous=True)
        filt.get_style_context().add_class("ff-track")
        for key, name in (("mic.ruido", "Supresor"), ("mic.puerta", "Puerta"), ("mic.eco", "Cancelar eco"),
                          ("mic.mejora", "Mejora de voz")):
            tb = Gtk.ToggleButton(label=name)
            tb.get_style_context().add_class("ff-seg")
            tb.get_style_context().add_class("ff-filter")
            tb.set_active(bool(self.app.settings.get(key, True)))
            tb.connect("toggled", lambda b, k=key: self.app.mic_toggle(k, b.get_active()))
            filt.pack_start(tb, True, True, 0)
        block.pack_start(filt, False, False, 0)
        # the filter knobs: applied live while he listens to himself (no reload, no gap)
        self.mic_scales = {}
        for key, name, lo, hi, step, unit in MIC_KNOBS:
            self.mic_scales[key] = mic_knob(block, self.app, key, name, lo, hi, step, unit)
        self.engine_note = opt_label("", ("ff-callout", "ff-ink2"), wrap=True, lines=3)
        block.pack_start(self.engine_note, False, False, 0)
        root.pack_start(block, False, False, 0)

        # 9. activity (scrolls when tall)
        self.activity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.get_style_context().add_class("ff-scroll")
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_propagate_natural_height(True)
        self.scroll.add(self.activity)
        root.pack_start(self.scroll, True, True, 0)

        # answer card
        self.answer_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.answer_box.pack_start(self._divider(), False, False, 0)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("ff-card")
        head = Gtk.Box()
        self.answer_title = label("Respuesta", "ff-section")
        head.pack_start(self.answer_title, False, False, 0)
        head.pack_end(link("Descartar", self.clear_answer), False, False, 0)
        card.pack_start(head, False, False, 0)
        self.answer_text = label("", "ff-body", wrap=True)
        self.answer_text.set_selectable(True)
        card.pack_start(self.answer_text, False, False, 0)
        btns = Gtk.Box(spacing=8)
        copy = Gtk.Button(label="Copiar")
        copy.get_style_context().add_class("ff-secondary")
        copy.connect("clicked", lambda *_: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(
            self.answer_text.get_text(), -1))
        btns.pack_start(copy, False, False, 0)
        self.action_btn = Gtk.Button(label="")
        self.action_btn.get_style_context().add_class("ff-secondary")
        self.action_btn.connect("clicked", lambda *_: self._action and self._action())
        self._action = None
        btns.pack_start(self.action_btn, False, False, 0)
        card.pack_start(btns, False, False, 0)
        wrap = Gtk.Box()
        self._pad(wrap, 14, 14)
        wrap.pack_start(card, True, True, 0)
        self.answer_box.pack_start(wrap, False, False, 0)
        self.activity.pack_start(self.answer_box, False, False, 0)

        # now card
        self.now_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.now_box.pack_start(self._divider(), False, False, 0)
        nw = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._pad(nw, 14, 14)
        nw.pack_start(label("Ahora", "ff-section"), False, False, 0)
        ncard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        ncard.get_style_context().add_class("ff-card")
        self.now_title = label("", "ff-headline", wrap=True, lines=2)
        self.now_title.set_margin_bottom(6)
        ncard.pack_start(self.now_title, False, False, 0)
        trow = Gtk.Box(spacing=8)
        trow.set_margin_bottom(8)
        self.now_timer = label("0:00", ("ff-mono", "ff-ink2"))
        self.now_timer.set_valign(Gtk.Align.CENTER)
        stop = Gtk.Button()
        sb = Gtk.Box(spacing=4)
        sq = drawing(7, 7, self._draw_stop_square)
        sq.set_valign(Gtk.Align.CENTER)
        sb.pack_start(sq, False, False, 0)
        sb.pack_start(label("Detener", "ff-label"), False, False, 0)
        stop.add(sb)
        stop.get_style_context().add_class("ff-stop")
        stop.connect("clicked", lambda *_: self.app.stop_all())
        stop.set_valign(Gtk.Align.CENTER)
        trow.pack_start(self.now_timer, True, True, 0)
        trow.pack_end(stop, False, False, 0)
        ncard.pack_start(trow, False, False, 0)
        self.steps_area = drawing(10, 24, self._draw_steps)
        ncard.pack_start(self.steps_area, False, False, 0)
        nw.pack_start(ncard, False, False, 0)
        self.now_box.pack_start(nw, False, False, 0)
        self.activity.pack_start(self.now_box, False, False, 0)

        # recent
        rbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.recent_box = rbox
        rbox.pack_start(self._divider(), False, False, 0)
        rw = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._pad(rw, 14, 14)
        rw.pack_start(label("Conversación", "ff-section"), False, False, 0)
        self.recent_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rw.pack_start(self.recent_list, False, False, 0)
        rbox.pack_start(rw, False, False, 0)
        self.activity.pack_start(rbox, False, False, 0)

        # footer
        root.pack_start(self._divider(), False, False, 0)
        foot = Gtk.Box(spacing=14)
        foot.set_margin_start(14)
        foot.set_margin_end(14)
        foot.set_margin_top(9)
        foot.set_margin_bottom(9)
        foot.pack_start(link("Ajustes", self.app.open_settings), False, False, 0)
        quit_b = link("Salir", self.app.quit)
        quit_b.set_name("aura-quit")  # aura_interfaz never offers it
        foot.pack_end(quit_b, False, False, 0)
        root.pack_start(foot, False, False, 0)

        root.show_all()
        # Hidden parts must stay hidden through any later show_all(): no_show_all after the first show_all.
        for part in (self.action_btn, self.answer_box, self.now_box, self.steps_area, self.recent_box):
            part.set_no_show_all(True)
            part.hide()
        self.recent_box.set_visible(False)
        GLib.timeout_add(250, self._tick)

    # ---------------------------------------------------------------- helpers
    def _pad(self, w, top: int, bottom: int) -> None:
        w.set_margin_start(14)
        w.set_margin_end(14)
        w.set_margin_top(top)
        w.set_margin_bottom(bottom)

    def _divider(self) -> Gtk.Box:
        d = Gtk.Box()
        d.get_style_context().add_class("ff-divider")
        d.set_size_request(-1, 1)
        return d

    def _dot(self, cr, color) -> None:
        cr.set_source_rgba(*color)
        cr.arc(3, 3, 3, 0, 2 * math.pi)
        cr.fill()

    def _draw_mark(self, cr) -> None:
        cr.scale(16 / 28, 16 / 28)
        theme.draw_drop(cairo, cr, "idle", 0, outline=True, glow=False)

    def _draw_status_dot(self, cr) -> None:
        if not self.connected:
            color = C["ink3"]
        elif self.state == "idle":
            color = C["landed"]
        else:
            color = theme.state_dot(self.state)
        self._dot(cr, color)

    def _draw_stop_square(self, cr) -> None:
        theme.rounded(cr, 0, 0, 7, 7, 1.5)
        cr.set_source_rgba(*C["cutaway"])
        cr.fill()

    def _draw_mic(self, cr) -> None:
        listening = self.app.mic_open()
        if listening:
            cr.set_source_rgba(*C["canopy"])
            cr.arc(14, 14, 14, 0, 2 * math.pi)
            cr.fill()
            glyph = (1, 1, 1, 1)
        else:
            cr.set_source_rgba(*C["canopy"])
            cr.set_line_width(1.2)
            cr.arc(14, 14, 13.4, 0, 2 * math.pi)
            cr.stroke()
            glyph = C["canopy"]
        cr.set_source_rgba(*glyph)
        theme.rounded(cr, 11.5, 7.5, 5, 9, 2.5)
        cr.fill()
        cr.set_line_width(1.4)
        cr.set_line_cap(1)
        cr.arc(14, 14, 5, 0.15, math.pi - 0.15)
        cr.stroke()
        cr.move_to(14, 19)
        cr.line_to(14, 21)
        cr.stroke()

    def _draw_steps(self, cr) -> None:
        n = len(self.steps)
        if not n:
            return
        now = time.monotonic()
        cr.set_source_rgba(*C["hairlineStrong"])
        cr.rectangle(7.5, 8, 1, max(0, n * 24 - 16))
        cr.fill()
        import gi as _gi  # noqa: F401
        from gi.repository import PangoCairo

        for i, st in enumerate(self.steps):
            y = i * 24
            cr.save()
            cr.translate(0, y + 4)
            theme.draw_step_glyph(cr, st["status"], now)
            cr.restore()
            lay = PangoCairo.create_layout(cr)
            bold = st["status"] in ("active", "waiting")
            fd = Pango.FontDescription.from_string(f"Noto Sans {'Semibold' if bold else ''} 10")
            fd.set_absolute_size(13 * Pango.SCALE)
            lay.set_font_description(fd)
            lay.set_width(int((self.steps_area.get_allocated_width() - 24 - 56) * Pango.SCALE))
            lay.set_ellipsize(Pango.EllipsizeMode.END)
            lay.set_text(st["text"], -1)
            _w, h = lay.get_pixel_size()
            cr.move_to(24, y + (24 - h) / 2)
            cr.set_source_rgba(*(C["ink3"] if st["status"] == "todo" else C["ink"]))
            PangoCairo.show_layout(cr, lay)
            right = ""
            color = C["ink3"]
            if st["status"] == "waiting":
                right, color = f"en {st.get('countdown', 3)} s", C["canopyDeep"]
            elif st.get("ms"):
                right = f"{st['ms'] / 1000:.1f} s"
            if right:
                r = PangoCairo.create_layout(cr)
                fd = Pango.FontDescription.from_string("DejaVu Sans Mono 8")
                r.set_font_description(fd)
                r.set_text(right, -1)
                rw, rh = r.get_pixel_size()
                cr.move_to(self.steps_area.get_allocated_width() - rw, y + (24 - rh) / 2)
                cr.set_source_rgba(*color)
                PangoCairo.show_layout(cr, r)

    def _tick(self) -> bool:
        if self.task is not None and self.get_visible():
            el = int(time.monotonic() - self.task["t0"])
            self.now_timer.set_text(f"{el // 60}:{el % 60:02d}")
            self.steps_area.queue_draw()
        if self.get_visible():
            self.mic.queue_draw()
        return True

    # ---------------------------------------------------------------- events
    def _focus_out(self, *_):
        if not self.keep_open:
            GLib.timeout_add(150, self._maybe_hide)
        return False

    def _maybe_hide(self) -> bool:
        if not self.is_active() and not self.keep_open:
            self.hide()
        return False

    def _key(self, _w, ev) -> bool:
        if ev.keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def _submit(self) -> None:
        text = self.entry.get_text().strip()
        if text:
            self.entry.set_text("")
            self.app.request(text, source="typed")

    # ---------------------------------------------------------------- API
    def toggle(self) -> None:
        if self.get_visible():
            self.hide()
        else:
            self.present_near_tray()

    def present_near_tray(self) -> None:
        self.show()
        self.resize(360, 1)
        display = Gdk.Display.get_default()
        mon = display.get_primary_monitor() or display.get_monitor(0)
        area = mon.get_workarea()
        _min, nat = self.get_preferred_height()
        h = min(nat, area.height - 48)
        self.resize(360, h)
        self.move(area.x + area.width - 360 - 12, area.y + area.height - h - 12)
        self.present()
        self.entry.grab_focus()

    def set_connection(self, connected: bool, text: str | None = None) -> None:
        self.connected = connected
        self.status_text.set_text(text or ("Listo" if connected else "Conectando"))
        self.status_dot.queue_draw()

    def set_state(self, state: str) -> None:
        self.state = state
        if self.connected:
            self.status_text.set_text(theme.WORDS.get(state) or "Listo")
        self.status_dot.queue_draw()
        self.mic.queue_draw()

    def set_live(self, on: bool, sub: str) -> None:
        if self.live_switch.get_active() != on:
            self.live_switch.set_active(on)
        self.live_sub.set_text(sub)
        self.live_dot.queue_draw()

    def show_answer(self, text: str, problem: bool = False, action=None) -> None:
        self.answer_title.set_text("Qué pasó" if problem else "Respuesta")
        self.answer_text.set_text(text)
        self.answer_box.show()
        if action:
            self.action_btn.set_label(action[0])
            self._action = action[1]
            self.action_btn.show()
        else:
            self._action = None
            self.action_btn.hide()

    def clear_answer(self) -> None:
        self.answer_box.hide()

    def start_task(self, title: str) -> None:
        self.task = {"title": title, "t0": time.monotonic()}
        self.steps = []
        self.now_title.set_text(title)
        self.now_timer.set_text("0:00")
        self._resize_steps()
        self.now_box.show()

    def add_step(self, cmd_id: str, text: str) -> None:
        self.steps.append({"id": cmd_id, "text": text, "status": "active", "t": time.monotonic()})
        self._resize_steps()

    def rename_step(self, cmd_id: str, text: str) -> None:
        for st in self.steps:
            if st["id"] == cmd_id:
                st["text"] = text
        self.steps_area.queue_draw()

    def finish_step(self, cmd_id: str, ok: bool) -> None:
        for st in self.steps:
            if st["id"] == cmd_id and st["status"] in ("active", "waiting"):
                st["status"] = "done" if ok else "failed"
                st["ms"] = (time.monotonic() - st["t"]) * 1000
        self.steps_area.queue_draw()

    def waiting_step(self, countdown: int) -> None:
        for st in reversed(self.steps):
            if st["status"] == "active":
                st["status"] = "waiting"
                st["countdown"] = countdown
                break
        self.steps_area.queue_draw()

    def end_task(self) -> None:
        for st in self.steps:
            if st["status"] in ("active", "waiting"):
                st["status"] = "failed"
        self.task = None
        self.now_box.hide()

    def _resize_steps(self) -> None:
        self.steps_area.set_size_request(-1, max(24, 24 * len(self.steps)))
        self.steps_area.set_visible(bool(self.steps))
        self.steps_area.queue_draw()

    def set_feed(self, items: list[dict]) -> None:
        """The conversation, newest first: what you said to her (Tú), what she said (Aura) and what she did
        not take (Omitido, dim, the reason in the tooltip). Each speaker has its own coloured tag."""
        for ch in self.recent_list.get_children():
            self.recent_list.remove(ch)
        self.recent_box.set_visible(bool(items))
        now = time.time()
        tags = {"tu": "Tú", "aura": "Aura", "omit": "Omitido"}
        for it in items[:8]:
            who = it.get("who", "tu")
            row = Gtk.Box(spacing=8)
            tag = label(tags.get(who, who), ("ff-who", f"ff-who-{who}"))
            tag.set_valign(Gtk.Align.START)
            tag.set_size_request(58, -1)
            row.pack_start(tag, False, False, 0)
            t = label(it.get("text", ""), ("ff-body", "ff-omit") if who == "omit" else "ff-body", wrap=True)
            t.set_lines(2)
            t.set_ellipsize(Pango.EllipsizeMode.END)
            t.set_tooltip_text(it.get("text", "") + (f"\n(omitido: {it['why']})" if it.get("why") else ""))
            row.pack_start(t, True, True, 0)
            age = label(ago(now - it.get("at", now)), ("ff-caption", "ff-ink3"), xalign=1)
            age.set_valign(Gtk.Align.START)
            age.set_size_request(34, -1)
            row.pack_start(age, False, False, 0)
            self.recent_list.pack_start(row, False, False, 0)
        self.recent_list.show_all()

    def set_recent(self, items: list[dict]) -> None:
        for ch in self.recent_list.get_children():
            self.recent_list.remove(ch)
        self.recent_box.set_visible(bool(items))  # nothing to list: the whole section hides
        now = time.time()
        for it in items[:6]:
            row = Gtk.Box(spacing=8)
            row.set_size_request(-1, 26)
            ok = it.get("ok", True)
            g = drawing(16, 16, lambda cr, ok=ok: theme.draw_step_glyph(cr, "done" if ok else "failed", 0))
            g.set_valign(Gtk.Align.CENTER)
            row.pack_start(g, False, False, 0)
            t = label(it.get("title", ""), "ff-body")
            t.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            t.set_tooltip_text(it.get("title", ""))
            row.pack_start(t, True, True, 0)
            row.pack_start(label(fmt_duration(it.get("secs", 0)), ("ff-mono", "ff-ink3")), False, False, 0)
            age = label(ago(now - it.get("at", now)), ("ff-caption", "ff-ink3"), xalign=1)
            age.set_size_request(34, -1)
            row.pack_start(age, False, False, 0)
            self.recent_list.pack_start(row, False, False, 0)
        self.recent_list.show_all()


def fmt_duration(s: float) -> str:
    if s < 10:
        return f"{s:.1f} s"
    if s < 60:
        return f"{s:.0f} s"
    if s < 3600:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.0f} h"


def ago(s: float) -> str:
    if s < 3600:
        return f"{max(1, int(s // 60))} m"
    if s < 86400:
        return f"{int(s // 3600)} h"
    return time.strftime("%a", time.localtime(time.time() - s))
