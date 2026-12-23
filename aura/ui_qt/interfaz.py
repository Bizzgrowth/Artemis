"""Artemis's own interface as a tool, Qt side (aura_ui.py does it for GTK): she opens her menu or her Ajustes window,
reads every control in it (with its section, label and current value) and changes them exactly as a click would
(same handlers, same side effects). Same tool (aura_interfaz), same actions, same texts.

The list is read from the live Qt widgets in layout order, not from a hand-written catalog, so it never drifts
from the UI. Qt is only touched on the interface thread (bucle.post); the tool waits for the result.

    interfaz.register(desktop, app)      # adds the aura_interfaz tool
    interfaz.controles(widget)           # [{w, kind, section, label, ctx}] in visual order
    interfaz.valor(row) / interfaz.cambiar(row, "sí")
"""

from __future__ import annotations

import threading

from PySide6.QtWidgets import (QAbstractButton, QAbstractSlider, QComboBox, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QToolButton, QWidget)

from . import piezas
from .piezas import Etiqueta, Interruptor, Numero

import bucle  # noqa: E402

APP = None  # the app, set by register()
SECURE_SECTIONS = ("SEGURIDAD", "CONECTORES")
_LAST: dict[str, dict] = {}
_LOCK = threading.Lock()
YES = ("si", "sí", "true", "1", "on", "activar", "activado", "encender", "yes")


def _on_main(fn, timeout: float = 6.0):
    """Run fn on the interface thread and return its result (or raise its error)."""
    if threading.current_thread() is threading.main_thread():
        return fn()
    box, done = {}, threading.Event()

    def run():
        try:
            box["r"] = fn()
        except Exception as exc:  # noqa: BLE001
            box["e"] = exc
        done.set()

    bucle.post(run)
    if not done.wait(timeout):
        raise TimeoutError("la interfaz no respondió")
    if "e" in box:
        raise box["e"]
    return box.get("r")


# ------------------------------------------------------------------ reading the widgets
def _kids(w: QWidget) -> list[QWidget]:
    """Child widgets in layout (visual) order."""
    if isinstance(w, QScrollArea):
        return [w.widget()] if w.widget() is not None else []
    lay = w.layout()
    out: list[QWidget] = []

    def walk(l):
        for i in range(l.count()):
            it = l.itemAt(i)
            if it.widget() is not None:
                out.append(it.widget())
            elif it.layout() is not None:
                walk(it.layout())
    if lay is not None:
        walk(lay)
    return out


def _kind(w: QWidget) -> str | None:
    if isinstance(w, Interruptor):
        return "interruptor"
    if isinstance(w, Numero):
        return "número"
    if isinstance(w, QAbstractSlider):
        return "deslizador"
    if isinstance(w, QComboBox):
        return "lista"
    if isinstance(w, QLineEdit) and w.objectName() != "aura-pide":  # a setting typed in (Idiomas que hablas)
        return "texto"
    if isinstance(w, QPushButton) and w.isCheckable():
        return "botón conmutable"
    if isinstance(w, (QPushButton, QToolButton)) and w.objectName() != "aura-quit":
        return "botón"
    return None


def _control(w: QWidget) -> bool:
    return isinstance(w, (Interruptor, Numero, QAbstractSlider, QComboBox)) or _kind(w) == "texto"


def _text(w) -> str:
    if isinstance(w, Etiqueta):
        return w.get_text().strip()
    if isinstance(w, QLabel):
        return (w.text() or "").strip()
    return ""


def _label_widgets(w) -> list:
    if isinstance(w, QLabel):
        return [w] if _text(w) else []
    if _control(w) or isinstance(w, QAbstractButton):
        return []
    return [x for c in _kids(w) if not c.isHidden() for x in _label_widgets(c)]


def _labels_in(w) -> list[str]:
    return [_text(x) for x in _label_widgets(w)]


def _title(labels: list) -> str:
    """The row's title: the first text that is not a caption; a caption only if the row has nothing else."""
    pool = [x for x in labels if not piezas.has_cls(x, "ff-caption")] or [x for x in labels if len(_text(x)) > 3] \
        or labels
    return _text(pool[0]) if pool else ""


def _button_text(w: QAbstractButton) -> str:
    return (w.text() or "").replace("&", "").strip() or (w.toolTip() or "").strip() or (w.accessibleName() or "")


def controles(root: QWidget) -> list[dict]:
    """Controls in visual order with the section they are under and the text of their row."""
    rows, section = [], [""]

    def visit(w, parent_labels):
        if w.isHidden():
            return
        if isinstance(w, QLabel) and piezas.has_cls(w, "ff-section"):
            section[0] = _text(w)
            return
        kind = _kind(w)
        if kind:
            if kind in ("botón", "botón conmutable"):
                lab = _button_text(w)
            else:
                lab = _title(parent_labels) or w.accessibleName()
            ctx = ""
            par = w.parentWidget()
            if kind == "botón" and par is not None:
                ctx = " ".join(t for c in _kids(par) if c is not w and not c.isHidden() for t in _labels_in(c))
            rows.append({"w": w, "kind": kind, "section": section[0], "label": lab or "(sin nombre)", "ctx": ctx})
            return
        kids = _kids(w)
        here = [x for c in kids if not c.isHidden() for x in _label_widgets(c)] if any(_control(c) for c in kids) \
            else parent_labels
        for c in kids:
            visit(c, here)

    visit(root, [])
    count: dict[str, int] = {}
    for r in rows:
        count[r["label"]] = count.get(r["label"], 0) + 1
    for r in rows:  # the same name twice (a «Quitar» per saved rule): tell them apart by the text beside them
        if count[r["label"]] > 1 and r.get("ctx"):
            r["label"] = f"{r['label']}: {r['ctx'][:60]}"
    return rows


def valor(r: dict) -> str:
    w = r["w"]
    if isinstance(w, Interruptor):
        return "sí" if w.get_active() else "no"
    if isinstance(w, QPushButton) and w.isCheckable():
        return "activado" if w.isChecked() else "desactivado"
    if isinstance(w, Numero):
        lo, hi = w.get_range()
        return f"{w.value():g} (de {lo:g} a {hi:g})"
    if isinstance(w, QAbstractSlider):
        return f"{w.value():g} (de {w.minimum():g} a {w.maximum():g})"
    if isinstance(w, QComboBox):
        opts = [w.itemText(i) for i in range(w.count())]
        return f"«{w.currentText() or ''}» (opciones: {', '.join(opts)})"
    if isinstance(w, QLineEdit):
        return f"«{w.text()}»" + (f" (vacío = {w.placeholderText()})" if w.placeholderText() else "")
    return ""


def cambiar(r: dict, val: str) -> str:
    """Change one control as a click would; returns its new value."""
    w = r["w"]
    if isinstance(w, QLineEdit):
        w.setText((val or "").strip())
        w.editingFinished.emit()
        return valor(r)
    val = (val or "").strip().lower()
    if isinstance(w, Interruptor) or (isinstance(w, QPushButton) and w.isCheckable()):
        w.setChecked(val in YES if val else not w.isChecked())
    elif isinstance(w, (Numero, QAbstractSlider)):
        w.setValue(int(round(float(val.replace(",", ".").rstrip("%ms ").strip()))))
    elif isinstance(w, QComboBox):
        opts = [w.itemText(i) for i in range(w.count())]
        hit = next((i for i, o in enumerate(opts) if o.lower() == val), None)
        if hit is None:
            hit = next((i for i, o in enumerate(opts) if val and val in o.lower()), None)
        if hit is None:
            raise ValueError(f"«{val}» no es una opción")
        w.setCurrentIndex(hit)
    elif isinstance(w, QAbstractButton):
        w.click()
    return valor(r)


# ------------------------------------------------------------------ the tool
def _window(which: str):
    if which == "menu":
        return getattr(APP, "pop", None)
    return getattr(APP, "settings_win", None)


def _list(which: str) -> str | None:
    def run():
        win = _window(which)
        if win is None or not win.isVisible():
            return None
        rows = controles(win)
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
                v = valor(r)
                out.append(f"  [{rid}] {r['kind']} «{r['label'][:90]}»" + (f" = {v}" if v else ""))
        return "\n".join(out)

    return _on_main(run)


def categoria(args: dict) -> str:
    acc = str(args.get("accion") or "ver").lower()
    if acc in ("ver", "listar", "", "abrir_menu", "menu", "abrir_ajustes", "ajustes", "cerrar"):
        return "lectura"  # showing or hiding her own windows changes nothing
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
                if getattr(APP, "settings_win", None) is not None:
                    APP.settings_win.close()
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
            val = str(a.get("valor") if a.get("valor") is not None else "")
            now = _on_main(lambda: cambiar(r, val))
            return f"Cambié «{r['label'][:80]}»" + (f": ahora {now}." if now else ".")
        return "FALLO: accion = ver | abrir_menu | abrir_ajustes | cerrar | cambiar."
    except (TimeoutError, ValueError, RuntimeError) as exc:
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
