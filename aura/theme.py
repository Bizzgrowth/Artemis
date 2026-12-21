"""Aura's look (BizzGrowth): light theme with cool sky blues, soft shapes and calm motion."""

from __future__ import annotations

import math


def hexc(h: str, a: float = 1.0) -> tuple[float, float, float, float]:
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


C = {
    # Aura (BizzGrowth): light, cool sky blues.
    "canopy": hexc("#3AA8F5"),      # accent
    "canopyHi": hexc("#8FD3FF"),
    "canopyDeep": hexc("#1B7FD6"),
    "canopySoft": hexc("#3AA8F5", 0.14),
    "sky": hexc("#7CC4FA"),
    "hold": hexc("#6C8EF5"),
    "holdDeep": hexc("#4A6FD6"),
    "cutaway": hexc("#F0506E"),
    "landed": hexc("#22B07D"),
    "wake": hexc("#2FD67B"),        # she heard her name / the window to keep talking is open (green)
    "wakeHi": hexc("#B8F5D2"),
    "ink": hexc("#14324F"),
    "ink2": hexc("#4F6B86"),
    "ink3": hexc("#8CA3B9"),
    "hairline": hexc("#1B4F80", 0.10),
    "hairlineStrong": hexc("#1B4F80", 0.18),
    "surface": hexc("#F7FBFF"),
    "sunken": hexc("#E8F3FD"),
    "material": hexc("#FFFFFF", 0.96),
}

SANS = "Inter, Noto Sans, Ubuntu, Cantarell, sans-serif"
MONO = "JetBrains Mono, DejaVu Sans Mono, monospace"

# State words shown in pills and the popover header (Spanish).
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

LABEL_STATE = {
    "Listening": "listening",
    "Thinking": "thinking",
    "Working": "working",
    "Paused": "paused",
    "Waiting for you": "waiting",
}


def state_dot(state: str):
    if state in ("waiting", "paused"):
        return C["hold"]
    if state == "error":
        return C["cutaway"]
    if state == "done":
        return C["landed"]
    return C["canopy"]


def css_rgba(c) -> str:
    r, g, b, a = c
    return f"rgba({int(r * 255)},{int(g * 255)},{int(b * 255)},{a:.3f})"


# ------------------------------------------------------------------ drawing
def drop_path(cr) -> None:
    """The Drop in its 28x28 box: tip at (3,3), circle r=9 at (16,16)."""
    cr.move_to(3, 3)
    cr.line_to(18.43, 7.34)
    cr.arc(16, 16, 9, -1.2973, 2.8681)
    cr.close_path()


def body_stops(state: str):
    if state in ("waiting", "paused"):
        h = C["hold"]
        return [(h[0], h[1], h[2], 0.85), h, C["holdDeep"]]
    if state == "error":
        c = C["cutaway"]
        return [(c[0], c[1], c[2], 0.85), c, c]
    return [C["canopyHi"], C["canopy"], C["canopyDeep"]]


def _linear(cairo, stops, x0, y0, x1, y1):
    g = cairo.LinearGradient(x0, y0, x1, y1)
    n = len(stops) - 1
    for i, c in enumerate(stops):
        g.add_color_stop_rgba(i / n, *c)
    return g


def draw_glow(cairo, cr, color, blur: float, dy: float) -> None:
    """A soft coloured glow under the body (a soft drop shadow)."""
    r, g, b, a = color
    grad = cairo.RadialGradient(16, 16 + dy, 2, 16, 16 + dy, 9 + blur * 1.6)
    grad.add_color_stop_rgba(0, r, g, b, a)
    grad.add_color_stop_rgba(0.55, r, g, b, a * 0.5)
    grad.add_color_stop_rgba(1, r, g, b, 0)
    cr.set_source(grad)
    cr.arc(16, 16 + dy, 9 + blur * 1.6, 0, 2 * math.pi)
    cr.fill()


def glow_for(state: str):
    if state in ("waiting", "paused"):
        h = C["hold"]
        return (h[0], h[1], h[2], 0.45), 7, 4
    if state == "error":
        c = C["cutaway"]
        return (c[0], c[1], c[2], 0.40), 6, 4
    c = C["canopy"]
    if state == "working":
        return (c[0], c[1], c[2], 0.55), 10, 6
    return (c[0], c[1], c[2], 0.40), 6, 4


def draw_check(cr, cx: float, cy: float, size: float, color, width: float = 1.8) -> None:
    cr.set_source_rgba(*color)
    cr.set_line_width(width)
    cr.set_line_cap(1)  # round
    cr.set_line_join(1)
    s = size / 2
    cr.move_to(cx - s * 0.9, cy + s * 0.05)
    cr.line_to(cx - s * 0.25, cy + s * 0.7)
    cr.line_to(cx + s * 0.95, cy - s * 0.65)
    cr.stroke()


def draw_drop(cairo, cr, state: str, t: float, level: float = 0.0, done_age: float = 99.0,
              outline: bool = True, glow: bool = True) -> None:
    """The full Drop in its 28 box (caller translates/scales)."""
    # 1. listening rings
    if state == "listening":
        for scale, width, alpha in ((1 + 0.9 * level, 1.6, 0.55), (1.3 + 1.3 * level, 1.2, 0.22)):
            cr.set_source_rgba(*C["canopy"][:3], alpha)
            cr.set_line_width(width * scale)
            cr.arc(16, 16, 11 * scale, 0, 2 * math.pi)
            cr.stroke()
    # 2. done burst
    if state == "done" and done_age < 0.6:
        k = done_age / 0.6
        cr.set_source_rgba(*C["landed"][:3], 0.5 * (1 - k))
        cr.set_line_width(2)
        cr.arc(16, 16, 11 * (0.6 + 1.6 * k), 0, 2 * math.pi)
        cr.stroke()
    if glow:
        color, blur, dy = glow_for(state)
        draw_glow(cairo, cr, color, blur, dy)
    # 3. body
    drop_path(cr)
    cr.set_source(_linear(cairo, body_stops(state), 0, 0, 28, 28))
    cr.fill_preserve()
    # 4. thinking shimmer, clipped to the body
    if state == "thinking":
        cr.save()
        cr.clip_preserve()
        phase = (t % 1.1) / 1.1
        x = -24 + 48 * phase
        cr.translate(14 + x, 14)
        cr.rotate(math.radians(25))
        g = cairo.LinearGradient(-7, 0, 7, 0)
        g.add_color_stop_rgba(0, 1, 1, 1, 0)
        g.add_color_stop_rgba(0.4, 1, 1, 1, 0.8)
        g.add_color_stop_rgba(0.7, *C["sky"][:3], 0.5)
        g.add_color_stop_rgba(1, 1, 1, 1, 0)
        cr.set_source(g)
        cr.rectangle(-7, -24, 14, 48)
        cr.fill()
        cr.restore()
    cr.new_path()
    # 5. highlight
    cr.save()
    cr.translate(12.5, 12.5)
    cr.rotate(math.radians(-45))
    cr.scale(4.5, 3)
    cr.arc(0, 0, 1, 0, 2 * math.pi)
    cr.restore()
    cr.set_source_rgba(1, 1, 1, 0.35)
    cr.fill()
    # 7. outline
    if outline:
        drop_path(cr)
        cr.set_source_rgba(1, 1, 1, 0.95)
        cr.set_line_width(1.6)
        cr.stroke()
    # 8. glyph
    if state in ("paused", "waiting"):
        cr.set_source_rgba(1, 1, 1, 1)
        for x in (16 - 2.2 / 2 - 2.2, 16 + 2.2 / 2):
            cr.rectangle(x, 16 - 3.5, 2.2, 7)
        cr.fill()
    elif state == "error":
        cr.set_source_rgba(1, 1, 1, 1)
        cr.rectangle(15, 11, 2, 6)
        cr.fill()
        cr.arc(16, 19.6, 1.1, 0, 2 * math.pi)
        cr.fill()
    elif state == "done":
        draw_check(cr, 16, 16, 7.5, (1, 1, 1, 1), 2.0)


def rounded(cr, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def draw_step_glyph(cr, status: str, t: float) -> None:
    """StepGlyph, 16x16 (Components.swift:87-112)."""
    sunk = C["sunken"]
    cr.set_source_rgba(*sunk)
    cr.arc(8, 8, 8, 0, 2 * math.pi)
    cr.fill()
    if status == "done":
        cr.set_source_rgba(*C["canopySoft"])
        cr.arc(8, 8, 8, 0, 2 * math.pi)
        cr.fill()
        draw_check(cr, 8, 8, 7.5, C["canopy"], 1.8)
    elif status == "active":
        cr.set_source_rgba(*C["canopySoft"])
        cr.arc(8, 8, 8, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgba(*C["canopy"][:3], 0.5 + 0.5 * math.cos(4 * t))
        cr.arc(8, 8, 3, 0, 2 * math.pi)
        cr.fill()
    elif status == "waiting":
        cr.set_source_rgba(*C["hold"])
        cr.set_line_width(2)
        cr.arc(8, 8, 6, 0, 2 * math.pi)
        cr.stroke()
    elif status == "failed":
        c = C["cutaway"]
        cr.set_source_rgba(c[0], c[1], c[2], 0.14)
        cr.arc(8, 8, 8, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgba(*c)
        cr.set_line_width(1.8)
        cr.set_line_cap(1)
        for a, b in (((5.5, 5.5), (10.5, 10.5)), ((10.5, 5.5), (5.5, 10.5))):
            cr.move_to(*a)
            cr.line_to(*b)
        cr.stroke()
    else:  # todo
        cr.set_source_rgba(*C["ink3"])
        cr.set_line_width(1)
        cr.arc(8, 8, 6.5, 0, 2 * math.pi)
        cr.stroke()


def tray_svg(active: bool) -> str:
    """Aura's mark: a light-blue halo around a bright core (busy: a small amber dot)."""
    dot = '<circle cx="19.5" cy="4.5" r="3.2" fill="#F5B400" stroke="#ffffff" stroke-width="1"/>' if active else ""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
<defs><radialGradient id="c" cx="0.4" cy="0.35" r="0.7">
<stop offset="0" stop-color="#E6F6FF"/><stop offset="0.55" stop-color="#8FD3FF"/><stop offset="1" stop-color="#3AA8F5"/>
</radialGradient></defs>
<circle cx="12" cy="12" r="10" fill="none" stroke="#8FD3FF" stroke-width="1.6" stroke-opacity="0.9"/>
<circle cx="12" cy="12" r="6.6" fill="url(#c)" stroke="#ffffff" stroke-width="1.2"/>{dot}</svg>"""


def app_svg() -> str:
    return """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
<stop offset="0" stop-color="#F2FAFF"/><stop offset="1" stop-color="#CFEAFD"/></linearGradient>
<radialGradient id="c" cx="0.4" cy="0.35" r="0.7">
<stop offset="0" stop-color="#FFFFFF"/><stop offset="0.5" stop-color="#8FD3FF"/><stop offset="1" stop-color="#2E96E8"/>
</radialGradient></defs>
<rect width="256" height="256" rx="56" fill="url(#bg)"/>
<circle cx="128" cy="128" r="86" fill="none" stroke="#7CC4FA" stroke-width="10" stroke-opacity="0.55"/>
<circle cx="128" cy="128" r="64" fill="none" stroke="#3AA8F5" stroke-width="6" stroke-opacity="0.35"/>
<circle cx="128" cy="128" r="46" fill="url(#c)"/>
</svg>"""
