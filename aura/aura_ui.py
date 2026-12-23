"""Artemis's own interface as a tool: she opens her menu or her Ajustes window, reads every control in it (with its
section, label and current value) and changes them exactly as a click would (same handlers, same side effects).

The list is read from the live GTK widgets, not from a hand-written catalog, so it never drifts from the UI.
GTK is only touched on the main loop (GLib.idle_add); the tool waits for the result.

Approval: listing is a read; opening/closing her windows is "interfaz"; changing a control in the SEGURIDAD
section (mode, approval time, saved approvals, Control mode) is "automodificacion" (asks unless in auto mode).
"""

from __future__ import annotations

import threading

from gi.repository import GLib, Gtk

APP = None  # the AuraApp, set by register()
SECURE_SECTIONS = ("SEGURIDAD",)  # her own section titles (Ajustes), not the user's words
_LAST: dict[str, dict] = {}  # id -> control (from the last listing), for categoria() and cambiar
_LOCK = threading.Lock()


def _on_main(fn, timeout: float = 6.0):
    """Run fn on the GTK main loop and return its result (or raise its error)."""
    box, done = {}, threading.Event()

    def run():
        try:
            box["r"] = fn()
        except Exception as exc:  # noqa: BLE001
            box["e"] = exc
        done.set()
        return False

    GLib.idle_add(run)
    if not done.wait(timeout):
        raise TimeoutError("la interfaz no respondió")
    if "e" in box:
        raise box["e"]
    return box.get("r")


def _text(w) -> str:
    if isinstance(w, Gtk.Label):
        return (w.get_text() or "").strip()
    return ""


def _label_widgets(w) -> list:
    out = []
    if isinstance(w, Gtk.Label):
        if _text(w):
            out.append(w)
    elif isinstance(w, Gtk.Container) and not isinstance(w, (Gtk.Switch, Gtk.SpinButton, Gtk.ComboBox, Gtk.Scale)):
        for c in w.get_children():
            out += _label_widgets(c)
    return out


def _labels_in(w) -> list[str]:
    return [_text(x) for x in _label_widgets(w)]


def _title(labels: list) -> str:
    """The name of a control from the texts of its row: the first text that is not a caption (the row's title),
    never a unit ("s") or a hint on its own; a caption only if the row has nothing else."""
    def cap(x):
        return x.get_style_context().has_class("au-caption")

    pool = [x for x in labels if not cap(x)] or [x for x in labels if len(_text(x)) > 3] or labels
    return _text(pool[0]) if pool else ""


def _walk(root) -> list[dict]:
    """Controls in visual order with the section they are under and the text of their row."""
    rows, section = [], [""]

    def visit(w, parent_labels):
        if not w.get_visible():
            return
        ctx = w.get_style_context()
        if isinstance(w, Gtk.Label) and ctx.has_class("au-section"):
            section[0] = _text(w)
            return
        kind = None
        if isinstance(w, Gtk.Switch):
            kind = "interruptor"
        elif isinstance(w, Gtk.ToggleButton):
            kind = "botón conmutable"
        elif isinstance(w, Gtk.SpinButton):
            kind = "número"
        elif isinstance(w, Gtk.Scale):
            kind = "deslizador"
        elif isinstance(w, Gtk.ComboBoxText):
            kind = "lista"
        elif isinstance(w, Gtk.Button) and w.get_name() != "aura-quit":
            kind = "botón"
        if kind:
            own = (w.get_label() or "").strip() if isinstance(w, Gtk.Button) else ""
            if isinstance(w, Gtk.Button) and not own:
                own = " ".join(_labels_in(w)) or (w.get_tooltip_text() or "")
            label = own if kind in ("botón", "botón conmutable") else _title(parent_labels)
            ctxt = ""
            par = w.get_parent()
            if kind == "botón" and par is not None:
                ctxt = " ".join(_labels_in_siblings(par, w))
            rows.append({"w": w, "kind": kind, "section": section[0], "label": label or (w.get_tooltip_text() or "")
                         or "(sin nombre)", "ctx": ctxt})
            return
        if isinstance(w, Gtk.Container):
            kids = w.get_children()
            # the row's own texts describe the control in it (title + caption)
            here = [t for c in kids for t in _label_widgets(c)] if any(
                isinstance(c, (Gtk.Switch, Gtk.SpinButton, Gtk.ComboBox, Gtk.Scale)) for c in kids) else parent_labels
            for c in kids:
                visit(c, here)

    visit(root, [])
    # the same name twice (a «Quitar» per saved rule): tell them apart by the text beside them
    count: dict[str, int] = {}
    for r in rows:
        count[r["label"]] = count.get(r["label"], 0) + 1
    for r in rows:
        if count[r["label"]] > 1 and r.get("ctx"):
            r["label"] = f"{r['label']}: {r['ctx'][:60]}"
    return rows


def _labels_in_siblings(parent, me) -> list[str]:
    if not isinstance(parent, Gtk.Container):
        return []
    return [t for c in parent.get_children() if c is not me and c.get_visible() for t in _labels_in(c)]


def _value(r: dict) -> str:
    w = r["w"]
    if isinstance(w, Gtk.Switch):
        return "sí" if w.get_active() else "no"
    if isinstance(w, Gtk.ToggleButton):
        return "activado" if w.get_active() else "desactivado"
    if isinstance(w, (Gtk.SpinButton, Gtk.Scale)):
        adj = w.get_adjustment()
        if isinstance(w, Gtk.Scale):
            return f"{w.get_value():g} (de {adj.get_lower():g} a {adj.get_upper():g})"
        lo, hi = w.get_range()
        return f"{w.get_value():g} (de {lo:g} a {hi:g})"
    if isinstance(w, Gtk.ComboBoxText):
        model = w.get_model()
        opts = [row[0] for row in model] if model is not None else []
        return f"«{w.get_active_text() or ''}» (opciones: {', '.join(opts)})"
    return ""


def _window(which: str):
    if which == "menu":
        return APP.pop
    return APP.settings_win


def _list(which: str) -> str:
    def run():
        win = _window(which)
        if win is None or not win.get_visible():
            return None
        rows = _walk(win)
        with _LOCK:
            for k in [k for k in _LAST if k.startswith(which[0])]:
                _LAST.pop(k)
            out, last_sec = [], None
            for i, r in enumerate(rows, 1):
                rid = f"{which[0]}{i}"
                _LAST[rid] = {**r, "which": which}
                if r["section"] != last_sec:
                    last_sec = r["section"]
                    if last_sec:
                        out.append(f"{last_sec}:")
                v = _value(r)
                out.append(f"  [{rid}] {r['kind']} «{r['label'][:90]}»" + (f" = {v}" if v else ""))
        return "\n".join(out)

    return _on_main(run)


def categoria(args: dict) -> str:
    acc = str(args.get("accion") or "ver").lower()
    if acc in ("ver", "listar", ""):
        return "lectura"
    if acc == "cambiar":
        r = _LAST.get(str(args.get("id") or ""))
        if r is None or r.get("section") in SECURE_SECTIONS:
            return "automodificacion"
        return "interfaz"
    return "interfaz"


def _r(text: str) -> dict:
    ok = not text.startswith("FALLO")
    return {"text": text[7:].strip() if not ok else text, "ok": ok}


def aura_interfaz(a: dict) -> dict:
    return _r(_aura_interfaz(a))


def _aura_interfaz(a: dict) -> str:
    acc = str(a.get("accion") or "ver").lower()
    if APP is None:
        return "FALLO: mi interfaz no está disponible."
    try:
        if acc in ("abrir_menu", "menu"):
            _on_main(lambda: APP.pop.present_near_tray())
            return "Abrí mi menú.\n" + (_list("menu") or "")
        if acc in ("abrir_ajustes", "ajustes"):
            _on_main(lambda: APP.open_settings())
            return "Abrí mis Ajustes.\n" + (_list("ajustes") or "")
        if acc == "cerrar":
            def close():
                if APP.settings_win is not None:
                    APP.settings_win.destroy()
                APP.pop.hide()
            _on_main(close)
            return "Cerré mi menú y mis Ajustes."
        if acc in ("ver", "listar"):
            out = []
            for which, name in (("menu", "Menú"), ("ajustes", "Ajustes")):
                lst = _list(which)
                out.append(f"{name}: " + ("cerrado (abrir_menu / abrir_ajustes para verlo)" if lst is None
                                          else "abierto\n" + lst))
            return "\n".join(out)
        if acc == "cambiar":
            rid = str(a.get("id") or "")
            r = _LAST.get(rid)
            if r is None:
                return "FALLO: id desconocido: abre la ventana o llama a ver primero."
            val = str(a.get("valor") if a.get("valor") is not None else "").strip().lower()

            def change():
                w = r["w"]
                if isinstance(w, (Gtk.Switch, Gtk.ToggleButton)):
                    on = val in ("si", "sí", "true", "1", "on", "activar", "activado", "encender", "yes") if val \
                        else not w.get_active()
                    w.set_active(on)
                elif isinstance(w, (Gtk.SpinButton, Gtk.Scale)):
                    w.set_value(float(val.replace(",", ".").rstrip("%ms ").strip()))
                elif isinstance(w, Gtk.ComboBoxText):
                    model = w.get_model()
                    hit = next((i for i, row in enumerate(model) if str(row[0]).lower() == val), None)
                    if hit is None:
                        hit = next((i for i, row in enumerate(model) if val and val in str(row[0]).lower()), None)
                    if hit is None:
                        raise ValueError(f"«{val}» no es una opción")
                    w.set_active(hit)
                elif isinstance(w, Gtk.Button):
                    w.clicked()
                return _value(r)

            now = _on_main(change)
            return f"Cambié «{r['label'][:80]}»" + (f": ahora {now}." if now else ".")
        return "FALLO: accion = ver | abrir_menu | abrir_ajustes | cerrar | cambiar."
    except (TimeoutError, ValueError) as exc:
        return f"FALLO: {exc}"


TOOLS = {
    "aura_interfaz": (aura_interfaz, "Tu propia interfaz (menú del icono y Ajustes): ver controles y valores, "
                                     "abrir, cerrar o cambiar uno (id de ver).",
                      None),
}


def register(desktop, app) -> None:
    global APP
    APP = app
    P = getattr(desktop, "P", None)
    params = P(accion="ver|abrir_menu|abrir_ajustes|cerrar|cambiar", id="?", valor="?") if P else None
    desktop.TOOLS["aura_interfaz"] = (aura_interfaz, TOOLS["aura_interfaz"][1], params)
    getattr(desktop, "TOOL_CLASS", {})["aura_interfaz"] = "read"
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("aura_interfaz")
