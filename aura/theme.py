<<<<<<< nuestro
"""Aura's look (BizzGrowth): light theme with cool sky blues, soft shapes and calm motion."""
=======
"""Aura's visual identity (BizzGrowth): an airy palette of sky blues, rounded shapes and quiet animation.

Plain data plus cairo drawing shared by every window (companion, overlay, popover...). The drawing functions take
the `cairo` module as an argument so this file imports nothing from GTK."""
>>>>>>> linux

from __future__ import annotations

import math

_TAU = 2 * math.pi
_ROUND = 1  # cairo's LINE_CAP_ROUND / LINE_JOIN_ROUND


def hexc(h: str, a: float = 1.0) -> tuple[float, float, float, float]:
    """'#RRGGBB' plus an optional alpha, as a cairo RGBA tuple (0..1)."""
    v = int(h.lstrip("#")[:6], 16)
    return ((v >> 16 & 0xFF) / 255, (v >> 8 & 0xFF) / 255, (v & 0xFF) / 255, a)


def _with_alpha(c, a: float):
    return (c[0], c[1], c[2], a)


# ------------------------------------------------------------------ palette
_SOLID = {
    "canopy": "#3AA8F5",      # the accent blue
    "canopyHi": "#8FD3FF",    # its light end (gradients)
    "canopyDeep": "#1B7FD6",  # its dark end, pressed buttons
    "sky": "#7CC4FA",
    "hold": "#6C8EF5",        # waiting for him / paused
    "holdDeep": "#4A6FD6",
    "cutaway": "#F0506E",     # error, stop
    "landed": "#22B07D",      # finished well
    "wake": "#2FD67B",        # her name was heard, the follow-up window is open
    "wakeHi": "#B8F5D2",
    "ink": "#14324F",         # text, strongest to faintest
    "ink2": "#4F6B86",
    "ink3": "#8CA3B9",
    "surface": "#F7FBFF",     # panel background
    "sunken": "#E8F3FD",      # fields, cards
}
_TRANSLUCENT = {
    "canopySoft": ("#3AA8F5", 0.14),
    "hairline": ("#1B4F80", 0.10),
    "hairlineStrong": ("#1B4F80", 0.18),
    "material": ("#FFFFFF", 0.96),
}
C = {name: hexc(h) for name, h in _SOLID.items()}
C.update({name: hexc(h, a) for name, (h, a) in _TRANSLUCENT.items()})

SANS = "Inter, Noto Sans, Ubuntu, Cantarell, sans-serif"
MONO = "JetBrains Mono, DejaVu Sans Mono, monospace"

# What the header and the pills say for each state.
WORDS = {
    "idle": "",
    "listening": "Escuchando",
    "thinking": "Pensando",
    "working": "Trabajando",
    "waiting": "Esperándote",
    "paused": "En pausa",
    "error": "Error",
    "done": "Hecho",
}


def _family(state: str) -> str:
    """The colour family a state belongs to: hold, alert, ok or main."""
    return {"waiting": "hold", "paused": "hold", "error": "alert", "done": "ok"}.get(state, "main")


def state_dot(state: str):
    return {"hold": C["hold"], "alert": C["cutaway"], "ok": C["landed"]}.get(_family(state), C["canopy"])


def css_rgba(c) -> str:
    r, g, b, a = c
    return "rgba({},{},{},{:.3f})".format(int(r * 255), int(g * 255), int(b * 255), a)


# ------------------------------------------------------------------ the Drop
# The Drop lives in a 28-unit box: a sharp tip near the top-left corner that flows into a round belly. Its two
# straight edges are the tangents from the tip to the belly's circle.
_TIP = (3.0, 3.0)
_MID, _BELLY = 16.0, 9.0
_toward_tip = math.atan2(_TIP[1] - _MID, _TIP[0] - _MID)
_half_gap = math.acos(_BELLY / math.hypot(_TIP[0] - _MID, _TIP[1] - _MID))
_ARC = (_toward_tip + _half_gap, _toward_tip - _half_gap + _TAU)


def drop_path(cr) -> None:
    cr.move_to(*_TIP)
    cr.arc(_MID, _MID, _BELLY, *_ARC)  # cairo draws the first edge itself, from the tip to the arc
    cr.close_path()


def body_stops(state: str):
    fam = _family(state)
    if fam == "hold":
        return [_with_alpha(C["hold"], 0.85), C["hold"], C["holdDeep"]]
    if fam == "alert":
        red = C["cutaway"]
        return [_with_alpha(red, 0.85), red, red]
    return [C["canopyHi"], C["canopy"], C["canopyDeep"]]


def glow_for(state: str):
    """(colour, blur, vertical offset) of the halo under the Drop."""
    fam = _family(state)
    if fam == "hold":
        return _with_alpha(C["hold"], 0.45), 7, 4
    if fam == "alert":
        return _with_alpha(C["cutaway"], 0.40), 6, 4
    if state == "working":
        return _with_alpha(C["canopy"], 0.55), 10, 6
    return _with_alpha(C["canopy"], 0.40), 6, 4


def draw_glow(cairo, cr, color, blur: float, dy: float) -> None:
<<<<<<< nuestro
    """A soft coloured glow under the body (a soft drop shadow)."""
    r, g, b, a = color
    grad = cairo.RadialGradient(16, 16 + dy, 2, 16, 16 + dy, 9 + blur * 1.6)
    grad.add_color_stop_rgba(0, r, g, b, a)
    grad.add_color_stop_rgba(0.55, r, g, b, a * 0.5)
    grad.add_color_stop_rgba(1, r, g, b, 0)
    cr.set_source(grad)
    cr.arc(16, 16 + dy, 9 + blur * 1.6, 0, 2 * math.pi)
=======
    """A soft halo of `color` that fades out around (16, 16 + dy)."""
    reach = _BELLY + 1.6 * blur
    cy = _MID + dy
    halo = cairo.RadialGradient(_MID, cy, 2, _MID, cy, reach)
    for at, k in ((0.0, 1.0), (0.55, 0.5), (1.0, 0.0)):
        halo.add_color_stop_rgba(at, color[0], color[1], color[2], color[3] * k)
    cr.set_source(halo)
    cr.arc(_MID, cy, reach, 0, _TAU)
>>>>>>> linux
    cr.fill()


_CHECK = ((-0.9, 0.05), (-0.25, 0.7), (0.95, -0.65))


def draw_check(cr, cx: float, cy: float, size: float, color, width: float = 1.8) -> None:
    half = size / 2
    cr.set_source_rgba(*color)
    cr.set_line_width(width)
    cr.set_line_cap(_ROUND)
    cr.set_line_join(_ROUND)
    for i, (px, py) in enumerate(_CHECK):
        (cr.line_to if i else cr.move_to)(cx + px * half, cy + py * half)
    cr.stroke()


def _ring(cr, color, radius: float, width: float, cx: float = _MID, cy: float = _MID) -> None:
    cr.set_source_rgba(*color)
    cr.set_line_width(width)
    cr.arc(cx, cy, radius, 0, _TAU)
    cr.stroke()


def _disc(cr, color, radius: float, cx: float = _MID, cy: float = _MID) -> None:
    cr.set_source_rgba(*color)
    cr.arc(cx, cy, radius, 0, _TAU)
    cr.fill()


def _echo_rings(cr, level: float) -> None:
    """Listening: two rings that swell with the voice level."""
    for grow, width, alpha in ((1 + 0.9 * level, 1.6, 0.55), (1.3 + 1.3 * level, 1.2, 0.22)):
        _ring(cr, _with_alpha(C["canopy"], alpha), 11 * grow, width * grow)


def _finish_burst(cr, age: float) -> None:
    """Just finished: a green ring that widens and fades during 0.6 s."""
    k = age / 0.6
    _ring(cr, _with_alpha(C["landed"], 0.5 * (1 - k)), 11 * (0.6 + 1.6 * k), 2)


def _shimmer(cairo, cr, t: float) -> None:
    """Thinking: a slanted band of light sweeping across the body every 1.1 s (the body path is the clip)."""
    cr.save()
    cr.clip_preserve()
    sweep = (t % 1.1) / 1.1
    cr.translate(14 - 24 + 48 * sweep, 14)
    cr.rotate(math.radians(25))
    band = cairo.LinearGradient(-7, 0, 7, 0)
    sky = C["sky"]
    for at, rgba in ((0, (1, 1, 1, 0)), (0.4, (1, 1, 1, 0.8)), (0.7, (sky[0], sky[1], sky[2], 0.5)), (1, (1, 1, 1, 0))):
        band.add_color_stop_rgba(at, *rgba)
    cr.set_source(band)
    cr.rectangle(-7, -24, 14, 48)
    cr.fill()
    cr.restore()


def _sheen(cr) -> None:
    """The glossy oval near the tip."""
    cr.save()
    cr.translate(12.5, 12.5)
    cr.rotate(-math.pi / 4)
    cr.scale(4.5, 3)
    cr.arc(0, 0, 1, 0, _TAU)
    cr.restore()
    cr.set_source_rgba(1, 1, 1, 0.35)
    cr.fill()


def _symbol(cr, state: str) -> None:
    """The white sign inside the body: pause bars, an exclamation mark or a check."""
    if state in ("paused", "waiting"):
        cr.set_source_rgba(1, 1, 1, 1)
        cr.rectangle(12.7, 12.5, 2.2, 7)
        cr.rectangle(17.1, 12.5, 2.2, 7)
        cr.fill()
    elif state == "error":
        cr.set_source_rgba(1, 1, 1, 1)
        cr.rectangle(15, 11, 2, 6)
        cr.fill()
        _disc(cr, (1, 1, 1, 1), 1.1, _MID, 19.6)
    elif state == "done":
        draw_check(cr, _MID, _MID, 7.5, (1, 1, 1, 1), 2.0)


def draw_drop(cairo, cr, state: str, t: float, level: float = 0.0, done_age: float = 99.0,
              outline: bool = True, glow: bool = True) -> None:
    """Paint the Drop for `state` at time `t` in its 28-unit box; the caller positions and scales it."""
    if state == "listening":
        _echo_rings(cr, level)
    elif state == "done" and done_age < 0.6:
        _finish_burst(cr, done_age)
    if glow:
        draw_glow(cairo, cr, *glow_for(state))
    drop_path(cr)
    paint = cairo.LinearGradient(0, 0, 28, 28)
    stops = body_stops(state)
    for i, c in enumerate(stops):
        paint.add_color_stop_rgba(i / (len(stops) - 1), *c)
    cr.set_source(paint)
    cr.fill_preserve()
    if state == "thinking":
        _shimmer(cairo, cr, t)
    cr.new_path()
    _sheen(cr)
    if outline:
        drop_path(cr)
        cr.set_source_rgba(1, 1, 1, 0.95)
        cr.set_line_width(1.6)
        cr.stroke()
    _symbol(cr, state)


# ------------------------------------------------------------------ small shapes
def rounded(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    """A rectangle with round corners, as a new closed sub-path (clockwise from the top-right corner)."""
    r = min(r, w / 2, h / 2)
    corners = ((x + w - r, y + r), (x + w - r, y + h - r), (x + r, y + h - r), (x + r, y + r))
    cr.new_sub_path()
    for quarter, (cx, cy) in enumerate(corners, start=-1):
        cr.arc(cx, cy, r, quarter * math.pi / 2, (quarter + 1) * math.pi / 2)
    cr.close_path()


def draw_step_glyph(cr, status: str, t: float) -> None:
    """A step's badge in a 16x16 box: todo, active (pulsing), waiting, done or failed."""
    c = 8
    _disc(cr, C["sunken"], 8, c, c)
    if status in ("done", "active"):
        _disc(cr, C["canopySoft"], 8, c, c)
        if status == "done":
            draw_check(cr, c, c, 7.5, C["canopy"], 1.8)
        else:
            _disc(cr, _with_alpha(C["canopy"], 0.5 + 0.5 * math.cos(4 * t)), 3, c, c)
    elif status == "waiting":
        _ring(cr, C["hold"], 6, 2, c, c)
    elif status == "failed":
        red = C["cutaway"]
        _disc(cr, _with_alpha(red, 0.14), 8, c, c)
        cr.set_source_rgba(*red)
        cr.set_line_width(1.8)
        cr.set_line_cap(_ROUND)
        for x0, x1 in ((5.5, 10.5), (10.5, 5.5)):
            cr.move_to(x0, 5.5)
            cr.line_to(x1, 10.5)
        cr.stroke()
    else:
        _ring(cr, C["ink3"], 6.5, 1, c, c)


# ------------------------------------------------------------------ icons
_SVG = '<svg xmlns="http://www.w3.org/2000/svg" {size}>{body}</svg>'


def tray_svg(active: bool) -> str:
    """Tray mark: a bright blue core inside a pale halo; while busy, a small amber dot at the top right."""
    body = ('<defs><radialGradient id="c" cx="0.4" cy="0.35" r="0.7">'
            '<stop offset="0" stop-color="#E6F6FF"/><stop offset="0.55" stop-color="#8FD3FF"/>'
            '<stop offset="1" stop-color="#3AA8F5"/></radialGradient></defs>'
            '<circle cx="12" cy="12" r="10" fill="none" stroke="#8FD3FF" stroke-width="1.6" stroke-opacity="0.9"/>'
            '<circle cx="12" cy="12" r="6.6" fill="url(#c)" stroke="#ffffff" stroke-width="1.2"/>')
    if active:
        body += '<circle cx="19.5" cy="4.5" r="3.2" fill="#F5B400" stroke="#ffffff" stroke-width="1"/>'
    return _SVG.format(size='width="24" height="24" viewBox="0 0 24 24"', body=body)


def app_svg() -> str:
    """Application icon: a rounded pale-blue tile with two thin rings around a glowing core."""
    body = ('<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" stop-color="#F2FAFF"/><stop offset="1" stop-color="#CFEAFD"/></linearGradient>'
            '<radialGradient id="c" cx="0.4" cy="0.35" r="0.7"><stop offset="0" stop-color="#FFFFFF"/>'
            '<stop offset="0.5" stop-color="#8FD3FF"/><stop offset="1" stop-color="#2E96E8"/></radialGradient></defs>'
            '<rect width="256" height="256" rx="56" fill="url(#bg)"/>')
    for r, colour, width, opacity in ((86, "#7CC4FA", 10, 0.55), (64, "#3AA8F5", 6, 0.35)):
        body += (f'<circle cx="128" cy="128" r="{r}" fill="none" stroke="{colour}" '
                 f'stroke-width="{width}" stroke-opacity="{opacity}"/>')
    body += '<circle cx="128" cy="128" r="46" fill="url(#c)"/>'
    return _SVG.format(size='viewBox="0 0 256 256"', body=body)
