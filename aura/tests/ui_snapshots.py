"""Render Artemis's menu (Popover) and Ajustes window on a VIRTUAL display and report layout problems.

    DISPLAY=:91 /usr/bin/python3 aura/tests/ui_snapshots.py <out_dir> [prefix]

Writes one PNG per state to <out_dir> and prints warnings: a child wider than its parent, a label that is
ellipsized or whose text does not fit its allocation, a visible empty label/button, a horizontal scrollbar.
It also prints the list aura_ui._list("ajustes") gives and flags unnamed or duplicated labels.
No services start: the real App class is used without __init__ (attributes it reads are faked).
Never run it against the real display (:0): it refuses."""

from __future__ import annotations

import os
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("refusing to render on the real display; set DISPLAY=:91 (Xvfb)")
os.environ.setdefault("AURA_DB", "/tmp/aura-ui-snap.db")

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import aura_app as G  # noqa: E402
import popover as P  # noqa: E402
import aura_ui  # noqa: E402

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/aura-ui")
PREFIX = sys.argv[2] if len(sys.argv) > 2 else ""
OUT.mkdir(parents=True, exist_ok=True)
WARN: list[str] = []


def settle(ms: int = 300) -> None:
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        time.sleep(0.01)


class Settings(dict):
    def __missing__(self, k):
        return False


class FakeEngine:
    session_rules = {"shell|ls": "ls -la /home/ana/Documentos/una/ruta/muy/larga/que/no/cabe/en/una/linea/sola"}

    def mode(self):
        return "normal"

    def ready(self):
        return True

    def forget_rule(self, k):
        pass

    def provider(self):
        return "deepseek", {}, "deepseek-flash", ""


def fake_app():
    class FakeApp(G.App):
        def __init__(self):  # no services
            self.settings = Settings({"open_mic": True, "show_buddy": True, "follow": True,
                                      "speak": True, "wake_word": False, "approval_timeout": 60,
                                      "followup_s": 5, "mic.eco": True, "mic.ruido": True, "mic.mejora": True,
                                      "mic.ruido_fuerte": True, "tts_chars": 123456,
                                      "engine_usage": {"in": 1234567, "out": 234567, "calls": 4321},
                                      "approval_rules": [
                                          {"key": "shell|rm", "desc": "Borrar la carpeta /home/ana/Descargas/muy/larga/ruta/de/prueba/archivo.tar.gz"},
                                          {"key": "web|x", "desc": "Abrir"}]})
            self.settings_win = None
            self.env = {}
            self.engine = FakeEngine()
            self.companion = types.SimpleNamespace(enabled=True, follow=True)
            self.voice_out = types.SimpleNamespace(quota_note=lambda: "cuota diaria: 80 % libre", device="")
            self.pop = None

        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return lambda *a, **k: False

        def mic_open(self):
            return True

        def save(self):
            pass

        def _fill_rules_dummy(self):
            pass

    return FakeApp()


# ------------------------------------------------------------------ checks
def _alloc(w):
    a = w.get_allocation()
    return a.x, a.y, a.width, a.height


def check(root, tag: str, scrolled_width: int | None = None) -> None:
    def name(w):
        t = type(w).__name__
        if isinstance(w, Gtk.Label):
            t += f"«{w.get_text()[:32]}»"
        elif isinstance(w, Gtk.Button):
            t += f"«{(w.get_label() or '')[:24]}»"
        cls = [c for c in ("au-card", "au-field", "au-track") if w.get_style_context().has_class(c)]
        return t + (f"[{','.join(cls)}]" if cls else "")

    def visit(w, parent, path):
        if not w.get_visible() or not w.get_mapped():
            return
        x, y, ww, hh = _alloc(w)
        if parent is not None and not isinstance(parent, (Gtk.Viewport, Gtk.Window)):
            px, py, pw, ph = _alloc(parent)
            if ww > pw + 1 and not isinstance(parent, Gtk.ScrolledWindow):
                WARN.append(f"{tag}: {name(w)} is {ww}px wide, parent {name(parent)} is {pw}px")
            if x + ww > px + pw + 1 and not isinstance(parent, Gtk.ScrolledWindow) and x >= 0:
                WARN.append(f"{tag}: {name(w)} sticks out of {name(parent)} (x={x}+{ww} > {px}+{pw})")
        if isinstance(w, Gtk.Label):
            lay = w.get_layout()
            if lay.is_ellipsized():
                WARN.append(f"{tag}: ellipsized label «{w.get_text()[:50]}» ({ww}px)")
            lw, lh = lay.get_pixel_size()
            if (lw > ww + 1 or lh > hh + 1) and w.get_text():
                WARN.append(f"{tag}: clipped label «{w.get_text()[:50]}» text {lw}x{lh} in {ww}x{hh}")
            if not w.get_text().strip() and ww * hh > 4 and w.get_parent() is not None:
                WARN.append(f"{tag}: visible EMPTY label in {name(w.get_parent())} ({ww}x{hh})")
        if isinstance(w, Gtk.Button) and not isinstance(w, (Gtk.ToggleButton,)) or isinstance(w, Gtk.ToggleButton):
            from popover import Gtk as _g  # noqa: F401
            txt = (w.get_label() or "").strip() or (w.get_tooltip_text() or "")
            if not txt and not any((isinstance(c, Gtk.Label) and c.get_text().strip()) or isinstance(c, (Gtk.Image, Gtk.Box))
                                   for c in w.get_children()):
                WARN.append(f"{tag}: visible EMPTY button ({ww}x{hh})")
        if isinstance(w, Gtk.ScrolledWindow):
            hs = w.get_hscrollbar()
            if hs is not None and hs.get_visible() and hs.get_mapped():
                WARN.append(f"{tag}: HORIZONTAL scrollbar visible")
        if isinstance(w, Gtk.Container):
            for c in w.get_children():
                visit(c, w, path + [name(w)])

    visit(root, None, [])


def snap(win, fname: str, tag: str) -> None:
    settle(350)
    a = win.get_allocation()
    check(win, tag)
    pb = Gdk.pixbuf_get_from_window(win.get_window(), 0, 0, a.width, a.height)
    if pb is None:
        WARN.append(f"{tag}: capture failed")
        return
    pb.savev(str(OUT / f"{PREFIX}{fname}.png"), "png", [], [])
    print(f"wrote {PREFIX}{fname}.png ({a.width}x{a.height})")


def snap_content(win, fname: str) -> None:
    """The whole scrolled content at its natural height (the window is taller than the virtual screen)."""
    import cairo
    content = win.get_child().get_child().get_child()
    a = content.get_allocation()
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, a.width, a.height)
    cr = cairo.Context(surf)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    content.draw(cr)
    surf.write_to_png(str(OUT / f"{PREFIX}{fname}.png"))
    print(f"wrote {PREFIX}{fname}.png ({a.width}x{a.height}, full content)")


# ------------------------------------------------------------------ popover
def popover_states(app) -> None:
    pop = P.Popover(app)
    app.pop = pop
    pop.show_all()
    pop.move(0, 0)
    pop.set_live(True, "Escuchando")
    snap(pop, "menu_01_idle_connecting", "menu/idle-connecting")
    pop.set_connection(True)
    pop.set_state("idle")
    snap(pop, "menu_02_idle", "menu/idle")
    pop.set_recent([])
    snap(pop, "menu_03_recent_empty", "menu/recent-empty")

    pop.show_answer("Listo.")
    snap(pop, "menu_04_answer_short", "menu/answer-short")
    pop.show_answer("Este es un texto bastante largo para comprobar que la respuesta se parte en varias líneas sin "
                    "salirse de la tarjeta ni quedar cortado. " * 4, action=("Abrir la carpeta de descargas ahora", lambda: None))
    snap(pop, "menu_05_answer_long_action", "menu/answer-long+action")
    pop.show_answer("No pude hacerlo: error muy_largo_sin_espacios_" + "x" * 80, problem=True)
    snap(pop, "menu_06_answer_problem_noaction", "menu/answer-problem")
    pop.clear_answer()

    pop.start_task("Buscar vuelos baratos a Lisboa para el próximo fin de semana en varias webs")
    pop.add_step("1", "Abrir el navegador")
    pop.finish_step("1", True)
    pop.add_step("2", "Escribir la búsqueda de vuelos a Lisboa con fechas flexibles y filtros de equipaje")
    pop.add_step("3", "Leer resultados")
    pop.waiting_step(3)
    pop.set_state("working")
    snap(pop, "menu_07_task_steps", "menu/task-steps")
    pop.end_task()
    pop.set_recent([
        {"title": "Abrir YouTube y reproducir la lista de música para trabajar concentrado todo el día", "ok": True, "secs": 12, "at": time.time() - 300},
        {"title": "Enviar correo", "ok": False, "secs": 3.2, "at": time.time() - 7200},
        {"title": "Ordenar descargas", "ok": True, "secs": 95, "at": time.time() - 90000},
    ])
    snap(pop, "menu_08_recent", "menu/recent")
    pop.show_answer("Hecho.", action=("Ver", lambda: None))
    pop.start_task("Tarea")
    pop.add_step("1", "Paso")
    snap(pop, "menu_09_everything", "menu/everything")
    pop.hide()
    pop.destroy()


def from_thread(fn):
    """aura_ui blocks its caller until the GTK loop ran its job: call it from a thread, keep pumping the loop."""
    import threading
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("r", fn()), daemon=True)
    t.start()
    while t.is_alive():
        settle(30)
    return box.get("r")


# ------------------------------------------------------------------ ajustes
def ajustes(app) -> None:
    app.pop = P.Popover(app)
    app.open_settings()
    win = app.settings_win
    win.move(0, 0)
    aura_ui.APP = app
    for width, height in ((520, 850), (360, 850), (900, 850)):
        win.resize(width, height)
        win.set_size_request(-1, -1)
        settle(300)
        _min, nat = win.get_preferred_width()
        print(f"ajustes: minimum width {_min}, natural {nat}")
        snap(win, f"ajustes_{width}", f"ajustes/{width}")
        snap_content(win, f"ajustes_{width}_full")
    # scroll to the bottom and capture that too (the window is taller than the screen)
    win.resize(520, 700)
    settle(300)
    sw = win.get_child()
    adj = sw.get_vadjustment()
    adj.set_value(adj.get_upper())
    snap(win, "ajustes_520_bottom", "ajustes/520-bottom")
    # aura_ui listing
    win.get_visible()
    out = from_thread(lambda: aura_ui._list("ajustes"))
    print("---- aura_ui._list('ajustes') ----")
    print(out)
    labels = []
    for line in (out or "").splitlines():
        if "«" in line:
            labels.append(line.split("«", 1)[1].rsplit("»", 1)[0])
    seen = {}
    for l in labels:
        seen[l] = seen.get(l, 0) + 1
    for l, n in seen.items():
        if n > 1:
            WARN.append(f"aura_ui: duplicated label «{l}» x{n}")
    for l in labels:
        if l == "(sin nombre)" or not l.strip():
            WARN.append("aura_ui: unnamed control")
    for r in aura_ui._LAST.values():
        pass
    win.destroy()


def main() -> int:
    app = fake_app()
    popover_states(app)
    ajustes(app)
    print("---- warnings ----")
    for w in dict.fromkeys(WARN):
        print("WARN", w)
    print(f"{len(set(WARN))} warnings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
