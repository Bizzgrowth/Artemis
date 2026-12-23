<<<<<<< nuestro
"""The command box: header with state, ask field with the mic, the always-open
mic row (in place of Live), the mode control, the answer, the Now card with
its steps, and Recent."""
=======
"""Aura's panel by the tray: status header, the typed-request field with its mic, the always-listening controls and
voice filters, and below them what is happening (answer, the current task with its steps, the conversation).

Its CSS is also the style sheet of every other Aura window (approval card, settings, vault)."""
>>>>>>> linux

from __future__ import annotations

import math
import time

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

import textos  # noqa: E402
import theme  # noqa: E402
from theme import C, css_rgba  # noqa: E402

<<<<<<< nuestro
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
=======
WIDTH = 360
MARGIN = 14


# ------------------------------------------------------------------ style sheet
def _css() -> str:
    c = {k: css_rgba(v) for k, v in C.items()}
    focus = css_rgba(theme.hexc("#3AA8F5", 0.6))
    navy = theme.hexc("#1B4F80")
    tint = css_rgba(navy[:3] + (0.05,))
    track = css_rgba(navy[:3] + (0.16,))
    raised = f"0 1px 1.5px rgba(0,0,0,0.25), inset 0 0 0 1px {c['hairline']}"
    bare = "background: transparent; background-image: none; border: none; box-shadow: none; text-shadow: none"
    # (selector, declarations). Order matters where two rules have the same weight: later wins.
    rules = (
        # surfaces
        (".au-root", f"background-color: {c['surface']}"),
        (".au-pop", f"background-color: {c['surface']}; border-radius: 14px; border: 1px solid {c['hairlineStrong']};"
                    f" font-family: {theme.SANS}; color: {c['ink']}"),
        (".au-root .au-pop, .au-pop.au-flat", "border-radius: 0"),
        (".au-pop.au-flat", "border: none"),
        (".au-pop label", f"color: {c['ink']}"),
        (".au-card", f"background-color: {c['sunken']}; border-radius: 10px; padding: 10px 12px"),
        (".au-divider", f"background-color: {c['hairline']}; min-height: 1px"),
        (".au-scroll, .au-scroll viewport", "background: transparent; border: none"),
        # type scale
        (".au-title, .au-headline", "font-size: 13px; font-weight: 600"),
        (".au-body", "font-size: 13px"),
        (".au-callout", "font-size: 12px"),
        (".au-label", "font-size: 12px; font-weight: 600"),
        (".au-section", "font-size: 11px; font-weight: 500"),
        (".au-caption, .au-pop label.au-caption", f"font-size: 11px; font-weight: 500; color: {c['ink2']}"),
        (".au-mono", f"font-family: {theme.MONO}; font-size: 11px"),
        (".au-pop label.au-ink2", f"color: {c['ink2']}"),
        (".au-pop label.au-ink3, .au-pop label.au-section", f"color: {c['ink3']}"),
        # the request field
        (".au-field", f"background-color: {c['sunken']}; border-radius: 8px; border: 1px solid {c['hairline']}"),
        (".au-field.focused", f"border: 1.5px solid {focus}"),
        (".au-field entry", f"background: transparent; border: none; box-shadow: none; outline: none; color: {c['ink']};"
                            f" font-size: 13px; caret-color: {c['canopy']}; padding: 0; min-height: 0"),
        # segmented filters
        (".au-track", f"background-color: {c['sunken']}; border-radius: 9px; padding: 2px"),
        (".au-seg", f"{bare}; -gtk-icon-shadow: none; border-radius: 7px; min-height: 24px; padding: 0;"
                    f" font-size: 12px; color: {c['ink']}"),
        (".au-seg label", "font-size: 12px"),
        (".au-seg:hover", f"background-color: {tint}"),
        (".au-seg:checked", f"background-color: {c['surface']}; box-shadow: {raised}"),
        (".au-seg:checked label", "font-weight: 600; color: rgb(27,79,128)"),
        (".au-seg:disabled label", f"color: {c['ink3']}"),
        (".au-filter", "font-size: 11px; padding: 0 2px; min-width: 0"),
        (".au-filter label", "font-size: 11px"),
        # buttons
        (".au-link", f"{bare}; padding: 0 2px; min-height: 0; min-width: 0"),
        (".au-link label", f"font-size: 12px; color: {c['ink2']}"),
        (".au-link:hover label", f"color: {c['ink']}"),
        (".au-secondary", f"background-color: {c['surface']}; background-image: none; border: 1px solid"
                          f" {c['hairlineStrong']}; border-radius: 7px; box-shadow: none; min-height: 26px;"
                          " padding: 0 12px; text-shadow: none"),
        (".au-secondary label", f"font-size: 12.5px; font-weight: 500; color: {c['ink']}"),
        (".au-primary", f"background-color: {c['canopy']}; background-image: none; border: 1px solid"
                        f" {c['canopyDeep']}; border-radius: 7px; box-shadow: none; min-height: 28px;"
                        " padding: 0 16px; text-shadow: none"),
        (".au-primary:hover", f"background-color: {c['canopyDeep']}"),
        (".au-primary label", "font-size: 12.5px; font-weight: 600; color: #FFFFFF"),
        (".au-stop", f"background-color: {c['surface']}; background-image: none; border: 1px solid"
                     f" {c['hairlineStrong']}; border-radius: 11px; box-shadow: none; min-height: 20px;"
                     " padding: 0 7px; text-shadow: none"),
        (".au-stop label", f"font-size: 12px; font-weight: 600; color: {c['ink']}"),
        (".au-icon-btn", f"{bare}; padding: 2px; min-height: 0; min-width: 0; color: {c['ink2']};"
                         " -gtk-icon-shadow: none"),
        (".au-icon-btn:hover", f"color: {c['ink']}"),
        # approval card, risk chip, speaker tags
        (".au-chip", f"background-color: {c['sunken']}; border-radius: 9px; padding: 2px 8px"),
        (".au-pop label.au-chip", f"font-size: 11px; font-weight: 500; color: {c['holdDeep']}"),
        (".au-approval", "padding: 14px 16px 12px 16px"),
        (".au-approval progressbar trough", f"min-height: 3px; background-color: {c['sunken']}; border: none"),
        (".au-approval progressbar progress", f"min-height: 3px; background-color: {c['canopy']}; border: none"),
        (".au-who", "border-radius: 8px; padding: 1px 7px"),
        (".au-pop label.au-who", "font-size: 10.5px; font-weight: 600"),
        (".au-pop label.au-who-tu", f"background-color: {c['holdDeep']}; color: #FFFFFF"),
        (".au-pop label.au-who-aura", f"background-color: {c['canopy']}; color: #FFFFFF"),
        (".au-pop label.au-who-omit", f"background-color: {c['sunken']}; color: {c['ink3']}"),
        (".au-pop label.au-omit", f"color: {c['ink3']}; font-style: italic"),
        # stock widgets inside Aura's windows
        (".au-pop combobox entry, .au-pop combobox button", "min-height: 0; padding-top: 3px; padding-bottom: 3px"),
        (".au-pop spinbutton", "min-height: 0"),
        (".au-pop switch", f"background-image: none; background-color: {track}; border: none; border-radius: 10px;"
                           " min-width: 32px; min-height: 18px"),
        (".au-pop switch:checked", f"background-color: {c['canopy']}"),
        (".au-pop switch slider", "background-image: none; background-color: white; border: none; border-radius: 9px;"
                                  " min-width: 16px; min-height: 16px; margin: 1px;"
                                  " box-shadow: 0 0.5px 1px rgba(0,0,0,0.2)"),
    )
    return "\n".join(f"{sel} {{ {decl}; }}" for sel, decl in rules)


CSS = _css()


# ------------------------------------------------------------------ widget helpers
def _classes(widget, cls) -> None:
    ctx = widget.get_style_context()
    for name in (cls,) if isinstance(cls, str) else cls:
        ctx.add_class(name)


def _shape(lb, cls, wrap: bool, lines: int, ellipsize: bool):
    """Style classes and text flow shared by every label made here."""
    _classes(lb, cls)
>>>>>>> linux
    if wrap:
        lb.set_line_wrap(True)
        lb.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lb.set_max_width_chars(44)
        if lines:
            lb.set_lines(lines)
    if (wrap and lines) or (ellipsize and not wrap):
        lb.set_ellipsize(Pango.EllipsizeMode.END)
    return lb


def label(text: str = "", cls: str | tuple = (), xalign: float = 0.0, wrap: bool = False,
          lines: int = 0, ellipsize: bool = False) -> Gtk.Label:
    """A label with Aura's style classes; `wrap` breaks it at 44 characters, `lines` caps the wrapped lines."""
    return _shape(Gtk.Label(label=textos.ui(text), xalign=xalign), cls, wrap, lines, ellipsize)


class OptLabel(Gtk.Label):
    """A label that is only on screen while it has text, so an empty line leaves no gap. Widgets listed in
    `also` (a bullet, its row...) appear and disappear with it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.also: list[Gtk.Widget] = []
        self.set_no_show_all(True)
        self._follow()

    def _follow(self) -> None:
        shown = bool((self.get_text() or "").strip())
        for w in [self, *self.also]:
            w.set_visible(shown)

    def set_text(self, text) -> None:
        super().set_text(text or "")
        self._follow()

    def set_label(self, text) -> None:
        super().set_label(text or "")
        self._follow()


def opt_label(text: str = "", cls: str | tuple = (), wrap: bool = False, lines: int = 0,
              ellipsize: bool = False) -> OptLabel:
    lb = _shape(OptLabel(label=text, xalign=0.0), cls, wrap, lines, ellipsize)
    lb._follow()
    return lb


def drawing(w: int, h: int, fn) -> Gtk.DrawingArea:
    """A w x h canvas painted by fn(cr)."""
    area = Gtk.DrawingArea()
    area.set_size_request(w, h)
    area.connect("draw", lambda _a, cr: bool(fn(cr)))
    return area


def link(text: str, cb) -> Gtk.Button:
    """A flat text button that calls cb()."""
    btn = Gtk.Button(label=text, relief=Gtk.ReliefStyle.NONE)
    _classes(btn, "au-link")
    btn.connect("clicked", lambda *_: cb())
    return btn


def _vbox(spacing: int = 0, *children) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    for ch in children:
        box.pack_start(ch, False, False, 0)
    return box


def _margins(widget, top: int = 0, bottom: int = 0, side: int = MARGIN):
    widget.set_margin_start(side)
    widget.set_margin_end(side)
    widget.set_margin_top(top)
    widget.set_margin_bottom(bottom)
    return widget


def _divider() -> Gtk.Box:
    line = Gtk.Box()
    _classes(line, "au-divider")
    line.set_size_request(-1, 1)
    return line


def _bullet(cr, color, r: float = 3) -> None:
    cr.set_source_rgba(*color)
    cr.arc(r, r, r, 0, 2 * math.pi)
    cr.fill()


def _switch(active: bool, on_change) -> Gtk.Switch:
    sw = Gtk.Switch()
    sw.set_valign(Gtk.Align.CENTER)
    sw.set_active(active)
    sw.connect("notify::active", lambda s, _p: on_change(s.get_active()))
    return sw


# ------------------------------------------------------------------ microphone controls
MIC_KNOBS = (
    ("mic.supresor", "Intensidad del supresor", 0, 100, 1, "%"),
    ("mic.puerta_umbral", "Puerta: umbral (más alto = solo voz cercana)", -70, -6, 1, " dB"),
    ("mic.puerta_reduccion", "Puerta: cuánto baja lo demás", 0, 90, 1, " dB"),
    ("mic.puerta_ataque", "Puerta: apertura", 1, 100, 1, " ms"),
    ("mic.puerta_mantener", "Puerta: mantener abierta tras hablar", 0, 1500, 10, " ms"),
    ("mic.puerta_soltar", "Puerta: cierre", 10, 2000, 10, " ms"),
    ("mic.ganancia", "Volumen del micrófono", 10, 150, 1, "%"),
)
_FILTERS = (("mic.ruido", "Supresor"), ("mic.puerta", "Puerta de ruido"), ("mic.eco", "Cancelar eco"),
            ("mic.mejora", "Mejora de voz"))


def mic_knob(box, app, key, name, lo, hi, step, unit):
    """Add a slider for one mic setting to `box`: its name and current value above, the scale below. Every move
    goes straight to app.mic_param(key, value). Returns the Gtk.Scale."""
    try:
        start = int(app.mic_param_value(key))
    except Exception:  # noqa: BLE001 - an unknown or unset value starts at the bottom
        start = lo
    shown = label(f"{start}{unit}", "au-caption")
    title = Gtk.Box(spacing=6)
    title.pack_start(label(name, "au-caption"), True, True, 0)
    title.pack_end(shown, False, False, 0)
    scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
    scale.set_draw_value(False)
    scale.set_hexpand(True)
    scale.set_value(start)

    def changed(s):
        value = int(round(s.get_value()))
        shown.set_text(f"{value}{unit}")
        app.mic_param(key, value)

    scale.connect("value-changed", changed)
    box.pack_start(_vbox(0, title, scale), False, False, 0)
    return scale


# ------------------------------------------------------------------ formatting
def fmt_duration(s: float) -> str:
    for limit, div, fmt in ((10, 1, "{:.1f} s"), (60, 1, "{:.0f} s"), (3600, 60, "{:.0f} min")):
        if s < limit:
            return fmt.format(s / div)
    return f"{s / 3600:.0f} h"


def ago(s: float) -> str:
    """How long ago, short: minutes, hours, else the weekday."""
    if s >= 86400:
        return time.strftime("%a", time.localtime(time.time() - s))
    return f"{int(s // 3600)} h" if s >= 3600 else f"{max(1, int(s // 60))} m"


_SPEAKER = {"tu": "Tú", "aura": "Aura", "omit": "Omitido"}


def _age_label(seconds: float) -> Gtk.Label:
    age = label(ago(seconds), ("au-caption", "au-ink3"), xalign=1)
    age.set_size_request(34, -1)
    return age


def _refill(owner, rows: list) -> None:
    """Replace the rows of owner.recent_list; the whole section shows only when there is something to list."""
    for old in owner.recent_list.get_children():
        owner.recent_list.remove(old)
    owner.recent_box.set_visible(bool(rows))
    for row in rows:
        owner.recent_list.pack_start(row, False, False, 0)
    owner.recent_list.show_all()


# ------------------------------------------------------------------ the panel
class Popover(Gtk.Window):
    """The panel. `app` supplies settings and the actions (talk, request, stop_all, mic_* ...)."""

    def __init__(self, app):
        super().__init__(title="Aura")
        self.app = app
        self.state = "idle"
        self.connected = False
        self.task: dict | None = None
        self.steps: list[dict] = []
        self.t0 = time.monotonic()
        self.keep_open = False
        self._action = None
        self._setup_window()

        root = _vbox()
        _classes(root, "au-pop")
        root.set_size_request(WIDTH, -1)
        for part in (self._header(), self._sending_row(), self._ask_field(), self._hint(), self._mic_block()):
            root.pack_start(part, False, False, 0)
        root.pack_start(self._activity(), True, True, 0)
        root.pack_start(_divider(), False, False, 0)
        root.pack_start(self._footer(), False, False, 0)
        self.add(root)
        root.show_all()
        # Sections that start hidden must survive any later show_all(), hence no_show_all only after it.
        for part in (self.action_btn, self.answer_box, self.now_box, self.steps_area, self.recent_box):
            part.set_no_show_all(True)
            part.hide()
        GLib.timeout_add(250, self._tick)

    def _setup_window(self) -> None:
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        # Deliberately opaque (no RGBA visual): with a see-through window the compositor once left the panel
        # invisible yet focused, and he typed into it blind. Square corners are the cost.
        _classes(self, "au-root")
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.connect("delete-event", lambda *_: self.hide() or True)
        self.connect("key-press-event", self._on_key)
        self.connect("focus-out-event", self._on_focus_out)

    # ---------------------------------------------------------------- sections
    def _header(self) -> Gtk.Box:
        gear = Gtk.Button.new_from_icon_name("emblem-system-symbolic", Gtk.IconSize.MENU)
        _classes(gear, "au-icon-btn")
        gear.set_tooltip_text(textos.ui("Ajustes"))
        gear.connect("clicked", lambda *_: self.app.open_settings())
<<<<<<< nuestro
        st = Gtk.Box(spacing=5)
        st.pack_start(self.status_dot, False, False, 0)
        st.pack_start(self.status_text, False, False, 0)
        hdr.pack_end(gear, False, False, 0)
        hdr.pack_end(st, False, False, 6)
        root.pack_start(hdr, False, False, 0)

        # 5. ask field
        field = Gtk.Box(spacing=8)
        field.get_style_context().add_class("ff-field")
=======
        self.status_dot = drawing(6, 6, self._paint_status)
        self.status_dot.set_valign(Gtk.Align.CENTER)
        self.status_text = label("Conectando", "au-caption")
        status = Gtk.Box(spacing=5)
        status.pack_start(self.status_dot, False, False, 0)
        status.pack_start(self.status_text, False, False, 0)

        row = _margins(Gtk.Box(spacing=8), 12, 10)
        row.pack_start(drawing(16, 16, self._paint_logo), False, False, 0)
        row.pack_start(label("Aura", "au-title"), False, False, 0)
        row.pack_end(gear, False, False, 0)
        row.pack_end(status, False, False, 6)
        return row

    def _sending_row(self) -> Gtk.Box:
        """Where what he says goes (shown only while there is a note)."""
        bullet = drawing(6, 6, lambda cr: _bullet(cr, C["canopy"]))
        bullet.set_valign(Gtk.Align.START)
        bullet.set_margin_top(5)
        self.sending = opt_label("", ("au-callout", "au-ink2"), wrap=True, lines=3)
        row = _margins(Gtk.Box(spacing=6), 0, 10)
        row.pack_start(bullet, False, False, 0)
        row.pack_start(self.sending, True, True, 0)
        for w in (bullet, row):
            w.set_no_show_all(True)
        self.sending.also = [bullet, row]
        self.sending.set_text("")
        return row

    def _ask_field(self) -> Gtk.Box:
        self.mic = Gtk.EventBox()
        self.mic.set_size_request(28, 28)
        self.mic.set_valign(Gtk.Align.CENTER)
        self.mic.set_margin_start(6)
        self.mic.set_tooltip_text("Te escucho siempre (o pulsa aquí para hablar ya)")
        self.mic.add(drawing(28, 28, self._paint_mic))
        self.mic.connect("button-press-event", lambda *_: self.app.talk() or True)

        self.field = field = Gtk.Box(spacing=8)
        _classes(field, "au-field")
>>>>>>> linux
        field.set_size_request(-1, 40)
        _margins(field, 0, 0)
        ctx = field.get_style_context()
        self.entry = Gtk.Entry()
        self.entry.set_has_frame(False)
        self.entry.set_margin_end(8)
        self.entry.set_placeholder_text(textos.ui("Pídele algo a Aura"))
        self.entry.connect("activate", lambda *_: self._submit())
        self.entry.connect("focus-in-event", lambda *_: ctx.add_class("focused") or False)
        self.entry.connect("focus-out-event", lambda *_: ctx.remove_class("focused") or False)
        field.pack_start(self.mic, False, False, 0)
        field.pack_start(self.entry, True, True, 0)
        return field

    def _hint(self) -> Gtk.Widget:
        hint = label("Habla cuando quieras, sin tocar nada", "au-caption")
        return _margins(hint, 6, 0)

    def _mic_block(self) -> Gtk.Box:
        """Always-on mic switch, hearing yourself, the filters and their sliders, and the engine note."""
        settings = self.app.settings
        block = _margins(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7), 10, 12)

        self.live_dot = drawing(6, 6, lambda cr: _bullet(cr, C["canopy"] if settings.get("open_mic") else C["ink3"]))
        self.live_dot.set_valign(Gtk.Align.CENTER)
        self.live_sub = opt_label("", "au-caption", wrap=True, lines=2)
        self.live_switch = _switch(bool(settings.get("open_mic")), lambda on: self.app.set_open_mic(on))
        live = Gtk.Box(spacing=8)
        live.set_margin_bottom(3)
        live.pack_start(self.live_dot, False, False, 0)
        live.pack_start(_vbox(0, label("Micrófono abierto", "au-label"), self.live_sub), True, True, 0)
        live.pack_end(self.live_switch, False, False, 0)
        block.pack_start(live, False, False, 0)
<<<<<<< nuestro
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
=======
>>>>>>> linux

        # Folded: the microphone is set once, and the menu is for what he asks and what she is doing.
        self.mic_mas = link("", lambda: self._mic_plegado(not self.mic_panel.get_visible()))
        self.mic_mas.set_halign(Gtk.Align.START)
        block.pack_start(self.mic_mas, False, False, 0)
        panel = self.mic_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=block.get_spacing())

        def monitor(on: bool) -> None:  # only when it really changes (the app also flips it back)
            if on != bool(getattr(self.app, "_monitor_want", False)):
                self.app._mic_monitor(on)

        self.monitor_switch = _switch(False, monitor)
        hear = Gtk.Box(spacing=8)
        hear.pack_start(_vbox(0, label("Escucharme en tiempo real", "au-label"),
                              label("Prueba de micrófono: Aura no responde mientras tanto. Usa audífonos.",
                                    "au-caption", wrap=True)), True, True, 0)
        hear.pack_end(self.monitor_switch, False, False, 0)
        panel.pack_start(hear, False, False, 0)

        filters = Gtk.Box(spacing=2, homogeneous=True)
        _classes(filters, "au-track")
        for key, name in _FILTERS:
            toggle = Gtk.ToggleButton(label=name)
            _classes(toggle, ("au-seg", "au-filter"))
            toggle.set_active(bool(settings.get(key, True)))
            toggle.connect("toggled", lambda b, k=key: self.app.mic_toggle(k, b.get_active()))
            filters.pack_start(toggle, True, True, 0)
        panel.pack_start(filters, False, False, 0)

        self.mic_scales = {spec[0]: mic_knob(panel, self.app, *spec) for spec in MIC_KNOBS}
        panel.show_all()
        panel.set_no_show_all(True)
        block.pack_start(panel, False, False, 0)
        self._mic_plegado(bool(settings.get("ui.mic_abierto", False)), guarda=False)
        self.engine_note = opt_label("", ("au-callout", "au-ink2"), wrap=True, lines=3)
        block.pack_start(self.engine_note, False, False, 0)
        return block

    def _mic_plegado(self, abierto: bool, guarda: bool = True) -> None:
        self.mic_panel.set_visible(abierto)
        self.mic_mas.set_label(("▾ " if abierto else "▸ ") + "Ajustar el micrófono")
        if guarda:
            self.app.settings["ui.mic_abierto"] = abierto
            save = getattr(self.app, "save", None)
            if callable(save):
                save()

    def _activity(self) -> Gtk.ScrolledWindow:
        self.activity = _vbox(0, self._answer_section(), self._now_section(), self._recent_section())
        self.scroll = Gtk.ScrolledWindow()
        _classes(self.scroll, "au-scroll")
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_propagate_natural_height(True)
        self.scroll.add(self.activity)
        return self.scroll

    def _answer_section(self) -> Gtk.Box:
        self.answer_title = label("Respuesta", "au-section")
        top = Gtk.Box()
        top.pack_start(self.answer_title, False, False, 0)
        top.pack_end(link("Descartar", self.clear_answer), False, False, 0)
        self.answer_text = label("", "au-body", wrap=True)
        self.answer_text.set_selectable(True)

        copy = Gtk.Button(label=textos.ui("Copiar"))
        copy.connect("clicked", lambda *_: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                     .set_text(self.answer_text.get_text(), -1))
        self.action_btn = Gtk.Button(label="")
        self.action_btn.connect("clicked", lambda *_: self._action and self._action())
        buttons = Gtk.Box(spacing=8)
        for b in (copy, self.action_btn):
            _classes(b, "au-secondary")
            buttons.pack_start(b, False, False, 0)

        card = _margins(_vbox(8, top, self.answer_text, buttons), MARGIN, MARGIN)
        _classes(card, "au-card")
        self.answer_box = _vbox(0, _divider(), card)
        return self.answer_box

    def _now_section(self) -> Gtk.Box:
        self.now_title = label("", "au-headline", wrap=True, lines=2)
        self.now_title.set_margin_bottom(6)
        self.now_timer = label("0:00", ("au-mono", "au-ink2"))
        self.now_timer.set_valign(Gtk.Align.CENTER)

        square = drawing(7, 7, self._paint_stop)
        square.set_valign(Gtk.Align.CENTER)
        inside = Gtk.Box(spacing=4)
        inside.pack_start(square, False, False, 0)
        inside.pack_start(label("Detener", "au-label"), False, False, 0)
        stop = Gtk.Button()
        stop.add(inside)
        _classes(stop, "au-stop")
        stop.set_valign(Gtk.Align.CENTER)
        stop.connect("clicked", lambda *_: self.app.stop_all())

        clock = Gtk.Box(spacing=8)
        clock.set_margin_bottom(8)
        clock.pack_start(self.now_timer, True, True, 0)
        clock.pack_end(stop, False, False, 0)
        self.steps_area = drawing(10, 24, self._paint_steps)
        card = _vbox(0, self.now_title, clock, self.steps_area)
        _classes(card, "au-card")
        body = _margins(_vbox(8, label("Ahora", "au-section"), card), MARGIN, MARGIN)
        self.now_box = _vbox(0, _divider(), body)
        return self.now_box

    def _recent_section(self) -> Gtk.Box:
        self.recent_list = _vbox(6)
        body = _margins(_vbox(6, label("Conversación", "au-section"), self.recent_list), MARGIN, MARGIN)
        self.recent_box = _vbox(0, _divider(), body)
        return self.recent_box

    def _footer(self) -> Gtk.Box:
        leave = link("Salir", self.app.quit)
        leave.set_name("aura-quit")  # aura_ui never offers this button
        row = _margins(Gtk.Box(spacing=14), 9, 9)
        row.pack_start(link("Ajustes", self.app.open_settings), False, False, 0)
        row.pack_end(leave, False, False, 0)
        return row

    # ---------------------------------------------------------------- painting
    def _paint_logo(self, cr) -> None:
        cr.scale(16 / 28, 16 / 28)
        theme.draw_drop(cairo, cr, "idle", 0, outline=True, glow=False)

    def _paint_status(self, cr) -> None:
        if not self.connected:
            colour = C["ink3"]
        else:
            colour = C["landed"] if self.state == "idle" else theme.state_dot(self.state)
        _bullet(cr, colour)

    def _paint_stop(self, cr) -> None:
        theme.rounded(cr, 0, 0, 7, 7, 1.5)
        cr.set_source_rgba(*C["cutaway"])
        cr.fill()

    def _paint_mic(self, cr) -> None:
        """A microphone in a 28 px circle: filled blue while the mic is open, an outline otherwise."""
        blue = C["canopy"]
        cr.set_source_rgba(*blue)
        if self.app.mic_open():
            cr.arc(14, 14, 14, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 1)
        else:
            cr.set_line_width(1.2)
            cr.arc(14, 14, 13.4, 0, 2 * math.pi)
            cr.stroke()
        theme.rounded(cr, 11.5, 7.5, 5, 9, 2.5)  # capsule
        cr.fill()
        cr.set_line_width(1.4)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.arc(14, 14, 5, 0.15, math.pi - 0.15)  # cradle
        cr.stroke()
        cr.move_to(14, 19)  # stand
        cr.line_to(14, 21)
        cr.stroke()

    def _paint_steps(self, cr) -> None:
        """One 24 px row per step: badge on a thin rail, its text, and on the right its time or countdown."""
        if not self.steps:
            return
        from gi.repository import PangoCairo

        width = self.steps_area.get_allocated_width()
        cr.set_source_rgba(*C["hairlineStrong"])
        cr.rectangle(7.5, 8, 1, max(0, 24 * len(self.steps) - 16))
        cr.fill()
        now = time.monotonic()
        for row, step in enumerate(self.steps):
            top = 24 * row
            status = step["status"]
            cr.save()
            cr.translate(0, top + 4)
            theme.draw_step_glyph(cr, status, now)
            cr.restore()

            text = PangoCairo.create_layout(cr)
            font = Pango.FontDescription.from_string(
                "Noto Sans Semibold 10" if status in ("active", "waiting") else "Noto Sans 10")
            font.set_absolute_size(13 * Pango.SCALE)
            text.set_font_description(font)
            text.set_width((width - 80) * Pango.SCALE)
            text.set_ellipsize(Pango.EllipsizeMode.END)
            text.set_text(step["text"], -1)
            cr.set_source_rgba(*(C["ink3"] if status == "todo" else C["ink"]))
            cr.move_to(24, top + (24 - text.get_pixel_size()[1]) / 2)
            PangoCairo.show_layout(cr, text)

            if status == "waiting":
                note, colour = f"en {step.get('countdown', 3)} s", C["canopyDeep"]
            else:
                note, colour = (f"{step['ms'] / 1000:.1f} s" if step.get("ms") else ""), C["ink3"]
            if note:
                side = PangoCairo.create_layout(cr)
                side.set_font_description(Pango.FontDescription.from_string("DejaVu Sans Mono 8"))
                side.set_text(note, -1)
                nw, nh = side.get_pixel_size()
                cr.set_source_rgba(*colour)
                cr.move_to(width - nw, top + (24 - nh) / 2)
                PangoCairo.show_layout(cr, side)

    def _tick(self) -> bool:
        if self.get_visible():
            if self.task is not None:
                secs = int(time.monotonic() - self.task["t0"])
                self.now_timer.set_text("%d:%02d" % divmod(secs, 60))
                self.steps_area.queue_draw()
            self.mic.queue_draw()
        return True

    # ---------------------------------------------------------------- input
    def _on_focus_out(self, *_):
        if not self.keep_open:
            GLib.timeout_add(150, self._hide_if_left)
        return False

    def _hide_if_left(self) -> bool:
        if not (self.keep_open or self.is_active()):
            self.hide()
        return False

    def _on_key(self, _w, event) -> bool:
        if event.keyval != Gdk.KEY_Escape:
            return False
        self.hide()
        return True

    def _submit(self) -> None:
        text = self.entry.get_text().strip()
        if not text:
            return
        self.entry.set_text("")
        self.app.request(text, source="typed")

    # ---------------------------------------------------------------- public API
    def toggle(self) -> None:
        if self.get_visible():
            self.hide()
        else:
            self.present_near_tray()

    def present_near_tray(self) -> None:
        """Open in the bottom-right corner of the primary monitor's work area, as tall as needed (and fits)."""
        self.show()
        self.resize(WIDTH, 1)
        display = Gdk.Display.get_default()
        area = (display.get_primary_monitor() or display.get_monitor(0)).get_workarea()
        height = min(self.get_preferred_height()[1], area.height - 48)
        self.resize(WIDTH, height)
        self.move(area.x + area.width - WIDTH - 12, area.y + area.height - height - 12)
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
        for w in (self.status_dot, self.mic):
            w.queue_draw()

<<<<<<< nuestro
=======
    def set_sending(self, text: str) -> None:
        self.sending.set_text(text)

>>>>>>> linux
    def set_live(self, on: bool, sub: str) -> None:
        if self.live_switch.get_active() != on:
            self.live_switch.set_active(on)
        self.live_sub.set_text(sub)
        self.live_dot.queue_draw()

    def show_answer(self, text: str, problem: bool = False, action=None) -> None:
        """Show an answer (or, with problem=True, what went wrong); action=(button text, callback) adds a button."""
        self.answer_title.set_text("Qué pasó" if problem else "Respuesta")
        self.answer_text.set_text(text)
        self.answer_box.show()
        self._action = action[1] if action else None
        if action:
            self.action_btn.set_label(action[0])
        self.action_btn.set_visible(bool(action))

    def clear_answer(self) -> None:
        self.answer_box.hide()

    def start_task(self, title: str) -> None:
        self.task = {"title": title, "t0": time.monotonic()}
        self.steps = []
        self.now_title.set_text(title)
        self.now_timer.set_text("0:00")
        self._steps_changed()
        self.now_box.show()

    def _find(self, cmd_id: str):
        return [s for s in self.steps if s["id"] == cmd_id]

    def add_step(self, cmd_id: str, text: str) -> None:
        self.steps.append({"id": cmd_id, "text": text, "status": "active", "t": time.monotonic()})
        self._steps_changed()

    def rename_step(self, cmd_id: str, text: str) -> None:
        for step in self._find(cmd_id):
            step["text"] = text
        self.steps_area.queue_draw()

    def finish_step(self, cmd_id: str, ok: bool) -> None:
        for step in self._find(cmd_id):
            if step["status"] in ("active", "waiting"):
                step["status"] = "done" if ok else "failed"
                step["ms"] = 1000 * (time.monotonic() - step["t"])
        self.steps_area.queue_draw()

    def waiting_step(self, countdown: int) -> None:
        """The newest running step now waits for him, with a countdown in seconds."""
        running = [s for s in self.steps if s["status"] == "active"]
        if running:
            running[-1].update(status="waiting", countdown=countdown)
        self.steps_area.queue_draw()

    def end_task(self) -> None:
        for step in self.steps:
            if step["status"] in ("active", "waiting"):
                step["status"] = "failed"
        self.task = None
        self.now_box.hide()

    def _steps_changed(self) -> None:
        self.steps_area.set_size_request(-1, 24 * max(1, len(self.steps)))
        self.steps_area.set_visible(bool(self.steps))
        self.steps_area.queue_draw()

    def set_feed(self, items: list[dict]) -> None:
        """The conversation, newest first (up to 8): what he said (Tú), what she answered (Aura) and what she let
        pass (Omitido, dimmed, the reason in its tooltip), each with a coloured speaker tag."""
        now = time.time()
        rows = []
        for item in items[:8]:
            who = item.get("who", "tu")
            said = item.get("text", "")
            tag = label(_SPEAKER.get(who, who), ("au-who", f"au-who-{who}"))
            tag.set_size_request(58, -1)
            text = label(said, ("au-body", "au-omit") if who == "omit" else "au-body", wrap=True, lines=2)
            text.set_tooltip_text(said + (f"\n(omitido: {item['why']})" if item.get("why") else ""))
            age = _age_label(now - item.get("at", now))
            row = Gtk.Box(spacing=8)
            for w, grow in ((tag, False), (text, True), (age, False)):
                if w is not text:
                    w.set_valign(Gtk.Align.START)
                row.pack_start(w, grow, grow, 0)
            rows.append(row)
        _refill(self, rows)

    def set_recent(self, items: list[dict]) -> None:
        """Finished tasks, newest first (up to 6): a done/failed badge, the title, how long it took and when."""
        now = time.time()
        rows = []
        for item in items[:6]:
            status = "done" if item.get("ok", True) else "failed"
            badge = drawing(16, 16, lambda cr, s=status: theme.draw_step_glyph(cr, s, 0))
            badge.set_valign(Gtk.Align.CENTER)
            title = label(item.get("title", ""), "au-body")
            title.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            title.set_tooltip_text(item.get("title", ""))
            row = Gtk.Box(spacing=8)
            row.set_size_request(-1, 26)
            row.pack_start(badge, False, False, 0)
            row.pack_start(title, True, True, 0)
            row.pack_start(label(fmt_duration(item.get("secs", 0)), ("au-mono", "au-ink3")), False, False, 0)
            row.pack_start(_age_label(now - item.get("at", now)), False, False, 0)
            rows.append(row)
        _refill(self, rows)
