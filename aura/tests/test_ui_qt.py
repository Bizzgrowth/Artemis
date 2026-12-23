"""Artemis's Qt interface (aura/ui_qt): builds every widget with a fake app, drives its states, renders PNGs and checks
that no text is cut or overflows; checks the API the app calls; on Windows checks that the drawing layer, the Drop
and the voice waves really let clicks through (on windows this test creates, never on anyone else's).

    .venv/Scripts/python.exe aura/tests/test_ui_qt.py [out_dir]       (Linux: .venv/bin/python)

Renders run on Qt's offscreen platform (nothing appears on screen). The click-through part runs in a child process
on the real platform for about two seconds: a small test window of its own, the layer over it, one click aimed at
that window (the pointer goes back where it was). AURA_QT_SIN_CLIC=1 skips the real click (the hit test without
input still runs). Skips (exit 0) if PySide6 is missing."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("AURA_DB", str(Path(tempfile.gettempdir()) / "aura-test-ui-qt.db"))
os.environ["AURA_LANGUAGES"] = "es"  # the texts checked here are the Spanish sources (textos.ui)
CLICKS = "--clicks" in sys.argv
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
if not CLICKS:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
if sys.platform == "win32" and not os.environ.get("QT_QPA_FONTDIR"):
    os.environ["QT_QPA_FONTDIR"] = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QLabel, QScrollArea, QWidget)
except ImportError:
    print("SKIP: PySide6 no está instalado")
    sys.exit(0)

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
OUT = Path(ARGS[0] if ARGS else Path(tempfile.gettempdir()) / "aura-ui-qt")
OUT.mkdir(parents=True, exist_ok=True)
QAPP = QApplication.instance() or QApplication(sys.argv[:1])

import bucle  # noqa: E402

bucle.usar_qt()

from ui_qt import (aprobacion, ajustes, atajo, bandeja, dibujo, gota, interfaz, ondas, piezas,  # noqa: E402
                   popover, tema)

FAIL: list[str] = []
PNGS: list[str] = []


def ok(cond, what: str) -> None:
    if not cond:
        FAIL.append(what)
        print("FALLO", what)


def pump(ms: int = 60) -> None:
    end = time.monotonic() + ms / 1000
    while True:
        QAPP.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.005)


# ------------------------------------------------------------------ the fake app (what aura_app.App gives the UI)
engine = types.SimpleNamespace(PROVIDERS={  # the names ajustes looks up in the app's module
    "deepseek": {"key": "DEEPSEEK_API_KEY", "model": "deepseek-flash"},
    "gemini": {"key": "GEMINI_API_KEY", "model": "gemini-flash"},
    "openai": {"key": "OPENAI_API_KEY", "model": "gpt-mini"},
    "anthropic": {"key": "ANTHROPIC_API_KEY", "model": "claude"},
    "openrouter": {"key": "OPENROUTER_API_KEY", "model": "auto"}})
tts = types.SimpleNamespace(VOICES={"gemini": ["Zephyr", "Puck", "Kore"], "openai": ["alloy", "nova"],
                                    "local": ["es"]})
tasks_mod = types.SimpleNamespace(MODES=("manual", "normal", "auto"),
                                  MODE_ES={"manual": "manual", "normal": "normal", "auto": "automático"},
                                  risk_text=lambda cat: {"shell": "terminal"}.get(cat, "acción desconocida"))


class Settings(dict):
    def __missing__(self, k):
        return False


class FakeEngine:
    session_rules = {"shell|ls": "ls -la /home/usuario/Documentos/una/ruta/muy/larga/que/no/cabe/en/una/linea"}

    def __init__(self):
        self._mode = "normal"
        self.forgotten: list[str] = []

    def mode(self):
        return self._mode

    def ready(self):
        return None

    def forget_rule(self, k):
        self.forgotten.append(k)


class FakeApp:
    def __init__(self):
        self.calls: list[tuple] = []
        self.settings = Settings({
            "open_mic": True, "show_buddy": True, "follow": True, "wake_word": False, "approval_timeout": 60,
            "followup_s": 5, "mic.eco": True, "mic.ruido": True, "mic.mejora": True, "mic.ruido_fuerte": True,
            "tts_chars": 123456, "engine_usage": {"in": 1234567, "out": 234567, "calls": 4321},
            "approval_rules": [
                {"key": "shell|rm", "desc": "Borrar la carpeta /home/usuario/Descargas/muy/larga/ruta/de/prueba/a.tar"},
                {"key": "web|x", "desc": "Abrir"}]})
        self.env = {"DEEPSEEK_API_KEY": "x"}
        self.engine = FakeEngine()
        self.companion = types.SimpleNamespace(enabled=True, follow=True)
        self.pop = None
        self.settings_win = None
        self._monitor_want = False
        self.mode_items = {}

    def __getattr__(self, name):  # any other app method: recorded, returns False
        if name.startswith("__"):
            raise AttributeError(name)

        def call(*a, **k):
            self.calls.append((name, a, k))
            return False
        return call

    def called(self, name) -> list:
        return [c for c in self.calls if c[0] == name]

    def mic_open(self):
        return True

    def mic_param_value(self, key):
        import mic_chain
        return int(mic_chain.DEFAULTS[key])

    def save(self):
        self.calls.append(("save", (), {}))

    def open_settings(self):
        self.calls.append(("open_settings", (), {}))
        ajustes.abrir(self)

    def set_modo(self, mode, spoken=False):  # aura_app.set_modo's UI part
        self.calls.append(("set_modo", (mode,), {}))
        self.engine._mode = mode
        for m, item in self.mode_items.items():
            if item.get_active() != (m == mode):
                item.set_active(m == mode)
        combo = getattr(self, "mode_combo", None)
        if combo is not None and combo.get_active_id() != mode:
            combo.set_active_id(mode)

    def _followup(self):
        return 5.0

    def _quota_line(self):
        return "Cuota diaria: 80 % libre. "

    def _stt_cost_line(self):
        return "Tu voz se transcribe en este PC (la nube solo cuando hablas con Artemis)."

    def _remove_rule(self, key):
        self.engine.forget_rule(key)
        self.save()


# ------------------------------------------------------------------ checks
def _name(w) -> str:
    t = type(w).__name__
    if isinstance(w, piezas.Etiqueta):
        t += f"«{w.get_text()[:40]}»"
    elif isinstance(w, QAbstractButton):
        t += f"«{w.text()[:30]}»"
    return t


def check(root: QWidget, tag: str, may_elide: tuple = ()) -> None:
    """No label cut or elided (except may_elide texts, elided by design), no text wider/taller than its widget,
    no child sticking out of its parent, no visible empty label or button, no horizontal scrollbar."""
    for w in root.findChildren(QWidget):
        if not w.isVisibleTo(root) or w.isWindow():
            continue
        par = w.parentWidget()
        if par is not None and not isinstance(par, QScrollArea) and par.objectName() != "qt_scrollarea_viewport":
            g, pr = w.geometry(), par.rect()
            if g.width() > pr.width() + 1 or g.right() > pr.right() + 1 or g.bottom() > pr.bottom() + 1:
                ok(False, f"{tag}: {_name(w)} sobresale de {_name(par)} ({g} en {pr})")
        if isinstance(w, QLabel):
            text = w.text() if not isinstance(w, piezas.Etiqueta) else w.get_text()
            if isinstance(w, piezas.Etiqueta) and w.is_elided() and not any(m in text for m in may_elide):
                ok(False, f"{tag}: etiqueta cortada con «…»: «{text[:60]}» ({w.width()} px)")
            if not text.strip():
                if w.width() * w.height() > 4:
                    ok(False, f"{tag}: etiqueta VACÍA visible en {_name(par)}")
                continue
            if w.wordWrap():
                need = w.heightForWidth(w.width())
                if need > w.height() + 1:
                    ok(False, f"{tag}: texto recortado «{text[:50]}»: necesita {need} px de alto, tiene {w.height()}")
            else:
                hint = w.sizeHint()
                if (hint.width() > w.width() + 1 or hint.height() > w.height() + 1) and not (
                        isinstance(w, piezas.Etiqueta) and w.is_elided()):
                    ok(False, f"{tag}: texto recortado «{text[:50]}»: {hint.width()}x{hint.height()} en "
                              f"{w.width()}x{w.height()}")
        if isinstance(w, QAbstractButton) and not isinstance(w, piezas.Interruptor):
            if not (w.text().strip() or not w.icon().isNull()):
                ok(False, f"{tag}: botón VACÍO visible ({w.width()}x{w.height()})")
            hint = w.sizeHint()
            if w.text().strip() and hint.width() > w.width() + 1 and not piezas.has_cls(w, "ff-seg"):
                ok(False, f"{tag}: botón recortado «{w.text()}»: {hint.width()} px en {w.width()}")
            if piezas.has_cls(w, "ff-seg"):  # the three filters share the track: their text must still fit
                need = w.fontMetrics().horizontalAdvance(w.text()) + 6
                if need > w.width():
                    ok(False, f"{tag}: filtro recortado «{w.text()}»: {need} px en {w.width()}")
        if isinstance(w, QScrollArea):
            if w.horizontalScrollBar().isVisible():
                ok(False, f"{tag}: barra de desplazamiento HORIZONTAL visible")
            inner = w.widget()
            if inner is not None and inner.width() > w.viewport().width() + 1:
                ok(False, f"{tag}: el contenido ({inner.width()} px) es más ancho que su vista "
                          f"({w.viewport().width()} px)")


def save(img_or_widget, name: str) -> None:
    path = OUT / f"qt_{name}.png"
    img = img_or_widget.grab() if isinstance(img_or_widget, QWidget) else img_or_widget
    img.save(str(path))
    PNGS.append(path.name)


def full(pop: popover.Popover) -> None:
    pump(30)
    pop.resize(popover.WIDTH, pop.natural_height())
    pump(30)
    pop.resize(popover.WIDTH, pop.natural_height())  # labels that elide re-fit once they know their width
    pump(30)


# ------------------------------------------------------------------ popover
def test_popover(app: FakeApp) -> None:
    pop = popover.Popover(app)
    app.pop = pop
    hidden = []
    pop.connect("hide", lambda *_: hidden.append(1))
    pop.present_near_tray()
    pump(80)
    ok(pop.isVisible() and pop.timer.isActive(), "menú: visible y con su reloj")
    ok(pop.status_text.get_text() == "Conectando", "menú: «Conectando» al empezar")
    pop.set_live(True, "Te escucho. Pídeme algo: «abre Brave», «busca…»")
    full(pop)
    check(pop, "menú/conectando")
    save(pop, "menu_01_conectando")
    pop.set_connection(True)
    pop.set_state("idle")
    pop.engine_note.set_text("Motor: deepseek (deepseek-flash) · Voz: gemini (Zephyr) · Modo: normal")
    ok(pop.status_text.get_text() == "Listo", "menú: «Listo» conectado y libre")
    full(pop)
    check(pop, "menú/libre")
    save(pop, "menu_02_libre")
    pop.set_state("listening")
    ok(pop.status_text.get_text() == "Escuchando", "menú: «Escuchando»")
    pop.show_answer("Listo.")
    full(pop)
    check(pop, "menú/respuesta-corta")
    save(pop, "menu_03_respuesta_corta")
    pop.show_answer("Este es un texto bastante largo para comprobar que la respuesta se parte en varias líneas sin "
                    "salirse de la tarjeta ni quedar cortado. " * 3, action=("Abrir la carpeta de descargas",
                                                                           lambda: app.calls.append(("accion",))))
    full(pop)
    check(pop, "menú/respuesta-larga")
    save(pop, "menu_04_respuesta_larga_accion")
    pop.action_btn.click()
    ok(("accion",) in app.calls, "menú: el botón de la respuesta llama a su acción")
    pop.show_answer("No pude hacerlo: error_muy_largo_sin_espacios_" + "x" * 70, problem=True)
    ok(pop.answer_title.get_text() == "Qué pasó" and not pop.action_btn.isVisible(), "menú: problema sin acción")
    full(pop)
    check(pop, "menú/problema")
    save(pop, "menu_05_problema")
    pop.clear_answer()
    ok(not pop.answer_box.isVisible(), "menú: clear_answer esconde la respuesta")

    pop.start_task("Buscar vuelos baratos a Lisboa para el próximo fin de semana en varias webs")
    pop.add_step("1", "Abrir el navegador")
    pop.finish_step("1", True)
    pop.add_step("2", "Escribir la búsqueda de vuelos a Lisboa")
    pop.rename_step("2", "Escribir la búsqueda de vuelos")
    pop.add_step("3", "Leer resultados")
    pop.waiting_step(3)
    pop.set_state("working")
    pop.now_title.set_text("Buscar vuelos baratos a Lisboa")
    ok([s["status"] for s in pop.steps] == ["done", "active", "waiting"], "menú: estados de los pasos")
    ok(pop.steps[1]["text"] == "Escribir la búsqueda de vuelos", "menú: rename_step")
    ok(pop.status_text.get_text() == "Trabajando", "menú: «Trabajando»")
    full(pop)
    ok(pop.steps_area.height() == 72 and pop.steps_area.isVisible(), "menú: área de pasos de 3 filas")
    check(pop, "menú/pasos")
    save(pop, "menu_06_tarea_pasos")
    pop.stop_btn.click()
    ok(app.called("stop_all"), "menú: Detener llama a app.stop_all")
    pop.end_task()
    ok(pop.task is None and not pop.now_box.isVisible(), "menú: end_task")
    ok(all(s["status"] in ("done", "failed") for s in pop.steps), "menú: end_task falla los pasos abiertos")

    now = time.time()
    pop.set_feed([
        {"who": "aura", "text": "Sí: estás en Netflix con From abierto en el reproductor.", "at": now - 20},
        {"who": "omit", "text": "Dursando y bailando.", "why": "semantic", "at": now - 60},
        {"who": "tu", "text": "Okay, Artemis, vamos a mi Netflix, vamos a ver mi serie de From.", "at": now - 90},
    ])
    full(pop)
    check(pop, "menú/conversación")
    tags = [w.get_text() for w in pop.recent_list.findChildren(piezas.Etiqueta) if piezas.has_cls(w, "ff-who")]
    ok(tags == ["Artemis", "Omitido", "Tú"], f"menú: etiquetas Tú / Artemis / Omitido ({tags})")
    omit = [w for w in pop.recent_list.findChildren(piezas.Etiqueta) if piezas.has_cls(w, "ff-omit")]
    ok(len(omit) == 1 and "(omitido: semantic)" in omit[0].toolTip(), "menú: Omitido tenue, motivo en el tooltip")
    save(pop, "menu_07_conversacion")
    long = "Okay Artemis, " + "vamos a ver la serie que dejé a medias anoche en el salón, " * 4
    pop.set_feed([{"who": "tu", "text": long, "at": now - 30}])
    full(pop)
    cut = [w for w in pop.recent_list.findChildren(piezas.Etiqueta) if w.is_elided()]
    ok(len(cut) == 1 and len(cut[0].shown_text().split("\n")) == 2 and cut[0].shown_text().endswith("…"),
       "menú: un texto largo de la conversación queda en 2 líneas con «…» (como GTK)")
    check(pop, "menú/conversación-larga", may_elide=("vamos a ver la serie",))
    pop.set_recent([
        {"title": "Abrir YouTube y reproducir la lista de música para trabajar concentrado todo el día", "ok": True,
         "secs": 12, "at": now - 300},
        {"title": "Enviar correo", "ok": False, "secs": 3.2, "at": now - 7200},
        {"title": "Ordenar descargas", "ok": True, "secs": 95, "at": now - 90000}])
    full(pop)
    check(pop, "menú/recientes", may_elide=("Abrir YouTube",))
    save(pop, "menu_08_recientes")
    pop.show_answer("Hecho.", action=("Ver", lambda: None))
    pop.start_task("Tarea")
    pop.add_step("1", "Paso")
    full(pop)
    check(pop, "menú/todo", may_elide=("Abrir YouTube",))
    save(pop, "menu_09_todo")

    # what the controls call on the app
    pop.entry.setText("  abre Brave ")
    pop.entry.returnPressed.emit()
    ok(app.called("request") == [("request", ("abre Brave",), {"source": "typed"})] and pop.entry.text() == "",
       "menú: Enter en el campo llama a app.request(text, source='typed')")
    pop.live_switch.click()
    ok(app.called("set_open_mic")[-1][1] == (False,), "menú: el interruptor llama a app.set_open_mic")
    pop.set_live(True, "Te escucho")
    pop.filters["mic.mejora"].click()
    ok(app.called("mic_toggle")[-1][1] == ("mic.mejora", False), "menú: los filtros llaman a app.mic_toggle")
    pop.mic_scales["mic.ganancia"].setValue(120)
    ok(app.called("mic_param")[-1][1] == ("mic.ganancia", 120), "menú: las perillas llaman a app.mic_param")
    pop.monitor_switch.click()
    ok(app.called("_mic_monitor")[-1][1] == (True,), "menú: «Escucharme» llama a app._mic_monitor")
    pop.mic.mousePressEvent(types.SimpleNamespace(button=lambda: Qt.MouseButton.LeftButton))
    ok(app.called("talk"), "menú: el micrófono llama a app.talk")
    pop.toggle()
    pump(20)
    ok(not pop.isVisible() and hidden and pop.hidden_at > 0 and not pop.timer.isActive(),
       "menú: toggle lo esconde, avisa «hide», para su reloj")
    pop.gear.click()
    ok(app.called("open_settings") and isinstance(app.settings_win, ajustes.Ajustes), "menú: el engranaje abre Ajustes")
    app.settings_win.close()
    pump(20)
    ok(app.settings_win is None and getattr(app, "mode_combo", 0) is None, "ajustes: al cerrar, el app queda limpio")


# ------------------------------------------------------------------ ajustes
def test_ajustes(app: FakeApp) -> None:
    win = ajustes.abrir(app)
    pump(60)
    ok(app.settings_win is win and app.pop.isHidden(), "ajustes: abrir() esconde el menú y queda en app.settings_win")
    ok(ajustes.abrir(app) is win, "ajustes: abrir() otra vez trae la misma ventana")
    for width in (360, 520, 900):
        win.resize(width, 900)
        pump(40)
        vw = win.scroll.viewport().width()
        need = win.inner.heightForWidth(vw) if win.inner.hasHeightForWidth() else win.inner.sizeHint().height()
        win.resize(width, need + 2)
        pump(60)
        win.resize(width, win.inner.heightForWidth(win.scroll.viewport().width()) + 2)
        pump(60)
        check(win, f"ajustes/{width}", may_elide=())
        save(win, f"ajustes_{width}")
    win.resize(520, 700)
    pump(40)
    win.scroll.verticalScrollBar().setValue(win.scroll.verticalScrollBar().maximum())
    pump(40)
    save(win, "ajustes_520_final")
    rows = interfaz.controles(win)
    secs = [r["section"] for r in rows]
    for s in ("COMPORTAMIENTO", "MOTOR (piensa y actúa)", "VOZ (escucha y habla)", "SEGURIDAD",
              "MICRÓFONO (lo que oye Artemis)", "MODELO"):
        ok(s in secs, f"ajustes: sección {s}")
    labels = [r["label"] for r in rows]
    for want in ("Mostrar la gota", "Mostrar la gota también cuando está libre", "Proveedor", "Modelo",
                 "Voz de las respuestas", "Timbre", "Si se acaba el cupo de la voz, volver a probar cada (minutos)",
                 "Micrófono abierto", "Solo si empiezo con «Artemis»", "Modo",
                 "Tiempo para aprobar, en segundos (sin respuesta = no)",
                 "Seguir hablando sin decir «Artemis» (tras su respuesta), en segundos",
                 "Mejoras de su código por su cuenta: solo tras estos minutos sin hablarle",
                 "Si un comando tarda, avisarlo en voz a los (segundos)", "Cancelación de eco",
                 "Quitar también la música y los vídeos del PC", "Supresor de ruido", "Supresor de ruido fuerte",
                 "Mejora de voz", "Intensidad del supresor", "Puerta: umbral (más alto = solo voz cercana)",
                 "Puerta: mantener abierta tras hablar", "Volumen del micrófono", "Puerta de ruido",
                 "Solo despierta con su nombre", "Si ella te preguntó algo, esperar tu respuesta, en segundos",
                 "Escucharme en tiempo real", "▶ Repetir mi última frase", "◀ Anterior", "Cambiar modelo o clave (.env)"):
        ok(want in labels, f"ajustes: control «{want}»")
    ok(any(lb.startswith("Sesión: si le hablaste") for lb in labels), "ajustes: control «Sesión…»")
    quitar = [lb for lb in labels if lb.startswith("Quitar:")]
    ok(len(quitar) == 3 and len(set(quitar)) == 3, f"ajustes: 3 «Quitar» distinguibles ({quitar})")
    ok(len(labels) == len(set(labels)) and "(sin nombre)" not in labels, "ajustes: ningún control repetido o sin nombre")
    ok(len(win.mic_scales) == len(popover.MIC_KNOBS) == 7, "ajustes: las siete perillas del micrófono (supresor, "
       "puerta x5, volumen)")
    by = {r["label"]: r for r in rows}

    def flip(label, key):
        before = bool(app.settings[key])
        interfaz.cambiar(by[label], "")
        ok(app.settings[key] == (not before), f"ajustes: «{label}» cambia settings[{key!r}]")
    flip("Mostrar la gota", "show_buddy")
    ok(app.companion.enabled is False, "ajustes: «Mostrar la gota» llega a companion.enabled")
    flip("Mostrar la gota también cuando está libre", "follow")
    flip("Solo si empiezo con «Artemis»", "wake_word")
    flip("Supresor de ruido fuerte", "mic.ruido_fuerte")
    flip("Quitar también la música y los vídeos del PC", "mic.eco_todo")
    interfaz.cambiar(by["Micrófono abierto"], "no")
    ok(app.called("set_open_mic")[-1][1] == (False,), "ajustes: «Micrófono abierto» llama a set_open_mic")
    pump(20)
    ok(app.called("_mic_apply"), "ajustes: los filtros aplican con app._mic_apply (por bucle.post)")
    ok(app.called("_update_live"), "ajustes: «Solo si empiezo con «Artemis»» refresca con app._update_live")
    interfaz.cambiar(by["Tiempo para aprobar, en segundos (sin respuesta = no)"], "90")
    ok(app.settings["approval_timeout"] == 90, "ajustes: tiempo para aprobar")
    interfaz.cambiar(by["Si se acaba el cupo de la voz, volver a probar cada (minutos)"], "20")
    ok(app.settings["voice"]["reprobar_min"] == 20, "ajustes: reprobar la voz")
    interfaz.cambiar(by["Modo"], "automático")
    ok(app.called("set_modo")[-1][1] == ("auto",), "ajustes: la lista Modo llama a app.set_modo")
    app.set_modo("manual")
    ok(win.mode_combo.get_active_id() == "manual", "ajustes: set_modo mueve la lista (set_active_id)")
    interfaz.cambiar(by["Volumen del micrófono"], "110%")
    ok(app.called("mic_param")[-1][1] == ("mic.ganancia", 110), "ajustes: perilla de volumen")
    interfaz.cambiar(by["Timbre"], "puck")
    ok(app.settings["voice"]["voice"] == "Puck", "ajustes: timbre")
    interfaz.cambiar(by["▶ Repetir mi última frase"], "")
    ok(app.called("_play_heard")[-1][1] == (0,), "ajustes: repetir mi última frase")
    app._utt_label.set_text("12:00 (1/3) entendió: «abre Brave»")
    ok(win.utt_label.isVisible(), "ajustes: la línea de lo que entendió aparece al tener texto")
    interfaz.cambiar(by["Escucharme en tiempo real"], "sí")
    ok(app.called("_mic_monitor")[-1][1] == (True,), "ajustes: «Escucharme en tiempo real» llama a _mic_monitor")
    q = next(r for r in rows if r["label"].startswith("Quitar:") and "Abrir" in r["label"])
    interfaz.cambiar(q, "")
    pump(20)
    ok(app.engine.forgotten == ["web|x"], "ajustes: «Quitar» olvida esa regla")
    ok(len(interfaz.controles(win)) == len(rows), "ajustes: la lista de reglas se rehace")
    check(win, "ajustes/tras-cambios")
    win.close()
    pump(20)
    ok(app.settings_win is None and app.monitor_switch_settings is None and app.timeout_spin is None,
       "ajustes: cerrar limpia lo que puso en el app")
    app._utt_label.set_text("sin ventana")  # never raises once closed


# ------------------------------------------------------------------ the tool (aura_ui in Qt)
def test_interfaz(app: FakeApp) -> None:
    interfaz.APP = app
    out = {}

    def worker():  # the engine calls the tool from its own thread; the work hops onto the interface thread
        out["abrir"] = interfaz.aura_interfaz({"accion": "abrir_menu"})
        out["ver_plegado"] = interfaz.aura_interfaz({"accion": "ver"})
        rid = next(k for k, r in interfaz._LAST.items() if r["label"].endswith("Ajustar el micrófono"))
        interfaz.aura_interfaz({"accion": "cambiar", "id": rid})  # the mic controls are folded: unfold them
        out["ver"] = interfaz.aura_interfaz({"accion": "ver"})
        rid = next(k for k, r in interfaz._LAST.items() if r["label"] == "Micrófono abierto" and k.startswith("m"))
        out["cat"] = interfaz.categoria({"accion": "cambiar", "id": rid})
        out["cambiar"] = interfaz.aura_interfaz({"accion": "cambiar", "id": rid, "valor": "no"})
        out["ajustes"] = interfaz.aura_interfaz({"accion": "abrir_ajustes"})
        rid = next(k for k, r in interfaz._LAST.items() if r["label"] == "Modo")
        out["cat_seg"] = interfaz.categoria({"accion": "cambiar", "id": rid})
        out["cerrar"] = interfaz.aura_interfaz({"accion": "cerrar"})
    t = threading.Thread(target=worker, daemon=True)
    t.start()
    end = time.monotonic() + 20
    while t.is_alive() and time.monotonic() < end:
        pump(20)
    ok(not t.is_alive(), "interfaz: la herramienta terminó (sin bloquear la interfaz)")
    ver = out.get("ver", {}).get("text", "")
    print("---- aura_interfaz ver (menú) ----")
    print(ver)
    ok("Menú: abierto" in ver and "interruptor «Micrófono abierto» = " in ver, "interfaz: lista el menú")
    plegado = out.get("ver_plegado", {}).get("text", "")
    ok("Ajustar el micrófono" in plegado and "deslizador" not in plegado,
       "interfaz: el menú plegado ofrece «Ajustar el micrófono» y esconde las perillas")
    ok("botón conmutable «Supresor»" in ver and "botón conmutable «Puerta»" in ver
       and "deslizador «Puerta: umbral (más alto = solo voz cercana)» = -24" in ver
       and "deslizador «Volumen del micrófono»" in ver,
       "interfaz: filtros y perillas del menú")
    ok("Salir" not in ver, "interfaz: nunca ofrece «Salir»")
    ok(out.get("cat") == "interfaz" and out.get("cat_seg") == "automodificacion", "interfaz: categorías")
    ok(out.get("cambiar", {}).get("ok") and "ahora no" in out["cambiar"]["text"], "interfaz: cambiar un interruptor")
    ok("Abrí mis Ajustes" in out.get("ajustes", {}).get("text", "") and "SEGURIDAD:" in out["ajustes"]["text"],
       "interfaz: abrir_ajustes y su lista")
    ok(app.settings_win is None and not app.pop.isVisible(), "interfaz: cerrar")


# ------------------------------------------------------------------ the approval card
def test_aprobacion() -> None:
    got = []
    card = aprobacion.ApprovalCard(lambda okk, always: got.append((okk, always)))
    card.show_for("Navegador: pulsar «Página del Pin Artificial Intelligence Face View»",
                  "cuentas, contraseñas o inicio de sesión", True, 28)
    card.set_left(21)
    pump(40)
    ok(card.left.get_text() == "21 s · o di «sí» / «no»", "aprobación: cuenta atrás")
    ok(card.bar.value() == 750, f"aprobación: barra 21/28 ({card.bar.value()})")
    ok(card.risk.toolTip().startswith("cuentas") and (card.risk.is_elided() or card.risk.sizeHint().width() <= card.risk.width() + 1),
       "aprobación: riesgo largo entero o con «…», y tooltip")
    check(card, "aprobación", may_elide=("Cuentas, contraseñas",))
    save(card, "aprobacion")
    card.btn["forever"].click()
    ok(got == [(True, "forever")] and not card.isVisible(), "aprobación: Siempre = (True, 'forever')")
    card.show_for("Borrar definitivamente la carpeta Descargas", "borrado definitivo", False, 10)
    pump(20)
    ok(not card.btn["session"].isVisible() and not card.btn["forever"].isVisible(),
       "aprobación: sin «Siempre» para lo que siempre se pregunta")
    check(card, "aprobación/sin-siempre")
    save(card, "aprobacion_sin_siempre")
    card.keyPressEvent(types.SimpleNamespace(key=lambda: Qt.Key.Key_Escape))
    ok(got[-1] == (False, None), "aprobación: Esc = Rechazar")
    card.show_for("Enviar el correo", "enviar", True, 10)
    card.btn["yes"].click()
    ok(got[-1] == (True, None), "aprobación: Aprobar")
    card.btn["no"].click()
    ok(len(got) == 3, "aprobación: oculta no responde dos veces")
    card.deleteLater()


# ------------------------------------------------------------------ the Drop
def _frame(c: gota.Companion, name: str) -> None:
    img = QImage(gota.W, gota.H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(222, 230, 240))
    p = QPainter(img)
    c.render_into(p, time.monotonic())
    p.end()
    save(img, name)


def test_gota() -> None:
    answers, stops = [], []
    c = gota.Companion(answers.append, lambda: stops.append(1))
    pump(80)
    ok(c.isVisible() and c.timer.isActive(), "gota: visible siguiendo el puntero (follow)")
    c.follow = False
    pump(120)
    ok(not c.isVisible() and not c.timer.isActive(), "gota: libre y sin «seguir»: oculta y sin reloj")
    c.origin = (40, 40)
    c.tip = (gota.AX + 40, gota.AY + 40)
    c.timer.stop()
    c.set_state("listening", "Escuchando")
    c.timer.stop()
    c.level = 0.6
    _frame(c, "gota_escuchando")
    c.set_state("working", "Abriendo el navegador")
    c.say("Abro el navegador y busco vuelos a Lisboa para el fin de semana.")
    c.timer.stop()
    c.bubble["typed"] = 999
    _frame(c, "gota_trabajando_dice")
    ok("stop" in c.hit_rects and "pill" in c.hit_rects, "gota: píldora con Detener mientras trabaja")
    c.set_state("thinking", "Pensando")
    c.bubble = None
    c.transcript("Artemis, ¿qué tiempo hace mañana en Madrid?", live=True)
    c.timer.stop()
    _frame(c, "gota_pensando_tu")
    c.ububble = None
    c.heard("hola qué tal", hint="no me dijiste «Artemis»")
    c.set_state("error", "No te entendí")
    c.timer.stop()
    _frame(c, "gota_error_oido")
    c.ububble = None
    c.set_state("done", "Hecho")
    c.timer.stop()
    _frame(c, "gota_hecho")
    c.ask("Enviar el correo a Marta", 20)
    c.timer.stop()
    _frame(c, "gota_confirmar")
    ok({"cancel", "now", "pill"} <= set(c.hit_rects), "gota: confirmar tiene Cancelar y Ahora")
    x, y, w, h = c.hit_rects["now"]
    c.confirm["start"] -= 1.0  # past the first 0.5 s, when approvals do not count
    c.mousePressEvent(types.SimpleNamespace(position=lambda: QPoint(int(x + w / 2), int(y + h / 2)),
                                            accept=lambda: None, ignore=lambda: None))
    ok(answers == [True] and c.confirm is None, "gota: «Ahora» aprueba")
    c.ask("Borrar", 0.05)
    c.confirm["start"] -= 1.0
    c._tick()
    ok(answers[-1] is False and c.last_timeout is False, "gota: sin respuesta = no")
    c.set_state("working", "Trabajando")
    c.timer.stop()
    _frame(c, "gota_trabajando")
    x, y, w, h = c.hit_rects["stop"]
    c.mousePressEvent(types.SimpleNamespace(position=lambda: QPoint(int(x + 9), int(y + 9)), accept=lambda: None,
                                            ignore=lambda: None))
    ok(stops == [1], "gota: Detener llama a on_stop")
    c.fly_to(gota.AX + 400, gota.AY + 200)
    ok(c.flight is not None and c.timer.isActive(), "gota: fly_to vuela y despierta su reloj")
    c.enabled = False
    c.set_state("idle")
    c.clear_bubble()
    c.flight = None
    pump(80)
    ok(not c.isVisible() and not c.timer.isActive(), "gota: apagada: oculta y sin reloj")
    c.deleteLater()


# ------------------------------------------------------------------ the voice waves
def test_ondas() -> None:
    h = ondas.Hud()
    for mode, lvl in (("listening", 0.7), ("speaking", 0.6), ("thinking", 0.0)):
        h.mode, h.alpha, h._user_raw, h._aura_raw, h._aura_t = mode, 1.0, lvl, lvl, time.monotonic()
        t = time.monotonic()
        for i in range(40):
            h.step(t + i * 0.033, 0.033)
        img = QImage(ondas.W, ondas.H, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor(31, 41, 56))
        p = QPainter(img)
        h.render(p, t + 40 * 0.033)
        p.end()
        save(img, f"ondas_{mode}")
    h2 = ondas.Hud()
    ok(h2.win is None, "ondas: sin ventana hasta que alguien habla")
    threading.Thread(target=lambda: h2.set_mode("listening"), daemon=True).start()  # from another thread
    pump(150)
    ok(h2.win is not None and h2.win.isVisible() and h2._timer.isActive(), "ondas: aparece al escuchar")
    h2.set_user_spectrum([0.2] * 16)
    h2.set_user_level(0.5)
    h2.set_mode("idle")
    pump(int((ondas.LINGER + ondas.FADE_OUT) * 1000) + 300)
    ok(not h2.win.isVisible() and not h2._timer.isActive(), "ondas: se desvanece y para su reloj")
    h2.set_mode("speaking")
    pump(60)
    threading.Thread(target=h2.hide_now, daemon=True).start()
    pump(80)
    ok(not h2.win.isVisible() and not h2._timer.isActive(), "ondas: hide_now desde otro hilo")


# ------------------------------------------------------------------ the drawing layer
CMDS = [
    {"forma": "circulo", "x": 80, "y": 80, "w": 140, "h": 40, "texto": "Aquí"},
    {"forma": "rect", "x": 420, "y": 70, "w": 160, "h": 50, "texto": "Botón Enviar"},
    {"forma": "resaltar", "x": 80, "y": 260, "w": 220, "h": 30},
    {"forma": "flecha", "desde": [700, 420], "hasta": [560, 300], "texto": "Pulsa aquí"},
    {"forma": "etiqueta", "x": 200, "y": 420, "texto": "Una etiqueta"},
    {"forma": "paso", "x": 420, "y": 250, "w": 100, "h": 30, "n": 2, "texto": "Segundo paso"},
    {"forma": "nota", "x": 650, "y": 120, "w": 80, "h": 30,
     "texto": "Esta es una nota con algo de texto para ver cómo se parte en líneas dentro de la tarjeta."},
    {"forma": "linea", "desde": [80, 560], "hasta": [400, 560], "color": "verde"},
]


def test_dibujo() -> None:
    sc = dibujo.Scene([(0, 0, 1000, 640)], 1, static=True)
    now = time.monotonic()
    new, errors, _ = sc.add(CMDS, now)
    ok(len(new) == 8 and not errors, f"dibujo: las 8 formas ({errors})")
    for cached in (False, True):
        img = QImage(1000, 640, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor(245, 247, 250))
        p = QPainter(img)
        dibujo.render(p, sc.items, now + 0.5, cache=cached)
        p.end()
        save(img, "dibujo" + ("_cache" if cached else ""))
    for it in sc.items:
        if it.label is not None:
            ok(not it.label[1].elided, f"dibujo: etiqueta «{it.text}» entera")
    ok(not sc.items[6].card["body"].elided, "dibujo: la nota entera")
    sc2 = dibujo.Scene([(0, 0, 1000, 640)], 1)
    _n, err, _d = sc2.add([{"forma": "estrella", "x": 1, "y": 1}, {"forma": "etiqueta", "x": 1, "y": 1}], now)
    ok(len(err) == 2 and "forma desconocida «estrella»" in err[0] and "etiqueta necesita texto" in err[1],
       "dibujo: errores en español")
    sc3 = dibujo.Scene([(0, 0, 1920, 1080), (3840, 0, 1280, 720)], 1,  # Qt keeps each screen's native corner
                       natives=[((0, 0, 3840, 2160), 2.0), ((3840, 0, 1280, 720), 1.0)])
    ok(sc3.pt(200, 100) == (100.0, 50.0) and sc3.pt(4000, 10) == (4000.0, 10.0),
       "dibujo: píxeles del dispositivo a lógicos por pantalla")
    sc4 = dibujo.Scene([(0, 0, 1000, 640)], 1)
    t0 = time.monotonic()
    for i in range(30):
        sc4.add([{"forma": "rect", "x": 10 + i, "y": 10, "w": 20, "h": 20}], t0)
    ok(sum(1 for o in sc4.items if o.until > t0) <= dibujo.MAX_ON_SCREEN, "dibujo: como mucho 24 en pantalla")

    ov = dibujo.Overlay()
    r = ov.draw([{"forma": "rect", "x": 100, "y": 100, "w": 80, "h": 30, "texto": "Aquí", "id": "senal",
                  "segundos": 0.5}])
    ok(r == "Dibujado: rect [senal] (se borra sola en 0 s).", f"dibujo: draw → «{r}» (el texto de overlay.py)")
    ok(ov.win.isVisible() and ov._timer.isActive(), "dibujo: visible mientras dibuja")
    ok(ov.ids() == ["senal"], "dibujo: ids()")
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", ov.draw({"forma": "paso", "x": 300, "y": 300, "n": 1})),
                         daemon=True)
    t.start()
    while t.is_alive():
        pump(10)
    ok(out.get("r", "").startswith("Dibujado: paso"), f"dibujo: draw desde otro hilo ({out.get('r')})")
    ok(ov.clear("nada") == "No hay ningún dibujo con id «nada».", "dibujo: clear de un id que no existe")
    ok(ov.clear() == "Borrados 2 dibujos.", "dibujo: clear()")
    pump(int((dibujo.CLEAR_FADE + 0.3) * 1000))
    ok(not ov.win.isVisible() and not ov._timer.isActive() and not ov._wake.isActive(),
       "dibujo: sin dibujos: oculto y sin reloj")
    ok(ov.clear() == "No había dibujos.", "dibujo: clear() sin dibujos")
    ok(dibujo.get() is dibujo.get(), "dibujo: get() es único")


# ------------------------------------------------------------------ tray and hotkey
def test_bandeja(app: FakeApp) -> None:
    tray = bandeja.Bandeja(app)
    texts = [a.text() for a in tray.menu.actions() if not a.isSeparator()]
    ok(texts == ["Abrir Artemis", "Hablar (Ctrl+Espacio)", "Detener", "Modo manual (pregunta todo)",
                 "Modo normal (pregunta lo sensible)", "Modo automático (casi no pregunta)", "Ajustes", "Salir"],
       f"bandeja: menú ({texts})")
    ok(set(app.mode_items) == {"manual", "normal", "auto"} and app.mode_items[app.engine.mode()].get_active(),
       "bandeja: modos en app.mode_items, el actual marcado")
    tray.mode_items["auto"].action.trigger()
    ok(app.called("set_modo")[-1][1] == ("auto",) and not app.mode_items["normal"].get_active(),
       "bandeja: un modo llama a set_modo (radio)")
    tray.actions["Hablar (Ctrl+Espacio)"].trigger()
    ok(app.called("talk"), "bandeja: Hablar")
    tray.set_status(True)
    ok(tray.icon.toolTip() == "Artemis trabajando", "bandeja: icono ocupado")
    tray.set_status("IndicatorStatus.ACTIVE")
    ok(tray.icon.toolTip() == "Artemis", "bandeja: icono libre (valores de AppIndicator)")
    tray._activated(bandeja.QSystemTrayIcon.ActivationReason.Trigger)
    ok(app.called("_tray_click"), "bandeja: clic izquierdo = app._tray_click")
    tray.menu.adjustSize()
    save(tray.menu, "bandeja_menu")
    tray.hide()


def test_atajo() -> None:
    ok(atajo.parse("Ctrl+Space") == (atajo.MOD_CONTROL, 0x20) and atajo.parse("<Primary>space") == (2, 0x20)
       and atajo.parse("Ctrl+Alt+F9") == (3, 0x78), "atajo: teclas")
    hits = []
    tecla = "Ctrl+Alt+Shift+F24"  # nobody uses it: the user's own Ctrl+Space stays untouched by the test
    got = atajo.registrar(lambda: hits.append(1), tecla)
    if sys.platform != "win32":
        ok(got is False, "atajo: fuera de Windows devuelve False sin fallar")
        return
    ok(got, f"atajo: registrado ({getattr(atajo.activo(tecla), 'error', '')})")
    hk = atajo.activo(tecla)
    if hk is not None:
        import ctypes
        ctypes.WinDLL("user32").PostThreadMessageW(hk.thread_id, atajo.WM_HOTKEY, hk.id, 0)  # our own thread
        end = time.monotonic() + 2
        while not hits and time.monotonic() < end:
            pump(20)
        ok(hits == [1], "atajo: WM_HOTKEY llega a fn por bucle.post")
    atajo.quitar(tecla)
    ok(atajo.activo(tecla) is None and (hk is None or not hk.thread.is_alive()), "atajo: quitar() lo libera")


def test_look() -> None:
    qss = tema.qss()
    ok("#F5B400" not in qss and "orange" not in qss.lower(), "tema: sin naranja")
    ok(tema.sans() and tema.mono(), f"tema: fuentes ({tema.sans()}, {tema.mono()})")
    probe = piezas.Etiqueta("x", "ff-caption")
    probe.setStyleSheet(qss)
    probe.ensurePolished()
    ok(probe.palette().color(probe.foregroundRole()).name().upper() == "#4F6B86",
       "tema: las clases del estilo se aplican (ff-caption = ink2)")


# ------------------------------------------------------------------ click-through (Windows, real platform)
def clicks_child() -> int:
    """Runs in its own process on the real platform. Only our own windows are created, hit-tested and clicked."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.WindowFromPoint.restype = wintypes.HWND
    u.WindowFromPoint.argtypes = [wintypes.POINT]
    u.GetAncestor.restype = wintypes.HWND
    u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    u.GetForegroundWindow.restype = wintypes.HWND
    no_click = os.environ.get("AURA_QT_SIN_CLIC") == "1"

    class Target(QWidget):
        def __init__(self):
            super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                             | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.setWindowTitle("Artemis prueba de clic")
            self.setStyleSheet("background: #E8F3FD;")
            self.clicks = 0

        def mousePressEvent(self, ev):  # noqa: N802
            self.clicks += 1

    def native(widget: QWidget, lx: int, ly: int) -> tuple[int, int]:
        g = widget.mapToGlobal(QPoint(lx, ly))
        scr = widget.screen()
        o, dpr = scr.geometry().topLeft(), scr.devicePixelRatio()
        return int(o.x() + (g.x() - o.x()) * dpr), int(o.y() + (g.y() - o.y()) * dpr)

    def top_at(x, y):
        h = u.WindowFromPoint(wintypes.POINT(x, y))
        return u.GetAncestor(h, 2) if h else None  # GA_ROOT

    def hwnd(w):
        return wintypes.HWND(int(w.winId())).value

    def click(x, y) -> None:
        old = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(old))
        try:
            u.SetCursorPos(x, y)
            pump(40)
            u.mouse_event(0x0002, 0, 0, 0, 0)  # left down at the cursor
            u.mouse_event(0x0004, 0, 0, 0, 0)  # left up
            pump(120)
        finally:
            u.SetCursorPos(old.x, old.y)

    fails = []

    def ok2(cond, what):
        print(("ok    " if cond else "FALLO ") + what)
        if not cond:
            fails.append(what)

    scr = QAPP.primaryScreen().availableGeometry()
    target = Target()
    target.setGeometry(scr.x() + 60, scr.y() + 60, 220, 120)
    target.show()
    pump(200)
    cx, cy = native(target, 110, 60)
    fg = u.GetForegroundWindow()
    ok2(top_at(cx, cy) == hwnd(target), "ventana de prueba propia arriba en el punto de prueba")
    windows = [target]
    try:
        # 1. the drawing layer: a highlight (painted, not transparent pixels) right over the test window
        ov = dibujo.get()
        dpr = target.screen().devicePixelRatio()
        r = ov.draw([{"forma": "resaltar", "x": cx - int(90 * dpr), "y": cy - int(40 * dpr), "w": int(180 * dpr),
                      "h": int(80 * dpr), "texto": "Prueba", "segundos": 5}])
        pump(500)
        windows.append(ov.win)
        ex = piezas.ex_style(ov.win)
        ok2(ov.win.isVisible() and r.startswith("Dibujado"), f"dibujo visible sobre la prueba ({r})")
        ok2(bool(ex & piezas.WS_EX_TRANSPARENT) and bool(ex & piezas.WS_EX_LAYERED)
            and bool(ex & piezas.WS_EX_NOACTIVATE), f"dibujo: estilo transparente al ratón (0x{ex:08X})")
        ok2(top_at(cx, cy) == hwnd(target), "dibujo: el punto, bajo el dibujo, es de la ventana de prueba")
        if not no_click and top_at(cx, cy) == hwnd(target):
            click(cx, cy)
            ok2(target.clicks == 1, "dibujo: un clic real atraviesa el dibujo y llega a la ventana de prueba")
        ov.clear()
        # 2. the Drop: her bubble over the test window lets clicks through; the pill with buttons takes them
        answers = []
        c = gota.Companion(answers.append, lambda: None)
        windows.append(c)
        c.follow = False
        g = target.geometry()
        c.tip = (g.x() + 20, g.y() + g.height() / 2 - 13)
        c.set_state("working", "Prueba")
        c.say("Una burbuja encima de la ventana de prueba.")
        pump(700)
        ex = piezas.ex_style(c)
        ok2(c.isVisible() and bool(ex & piezas.WS_EX_TRANSPARENT), f"gota: visible y transparente (0x{ex:08X})")
        bx, by = c.tip[0] + 13 + 16 + 8 + 60, c.tip[1] + 13  # inside her bubble, over the test window
        nx, ny = native(target, int(bx - g.x()), int(by - g.y()))
        ok2(top_at(nx, ny) == hwnd(target), "gota: bajo la burbuja, la ventana de prueba")
        if not no_click and top_at(nx, ny) == hwnd(target):
            before = target.clicks
            click(nx, ny)
            ok2(target.clicks == before + 1, "gota: un clic real atraviesa la burbuja")
        c.bubble = None
        c.ask("Prueba de botón", 20)
        pump(300)
        x, y, w, h = c.hit_rects["now"]
        px, py = native(c, int(x + w / 2), int(y + h / 2))
        if not no_click:
            old = wintypes.POINT()
            u.GetCursorPos(ctypes.byref(old))
            try:
                u.SetCursorPos(px, py)
                pump(700)  # the Drop sees the pointer on its pill: it takes clicks there (and the 0.5 s pass)
                ex = piezas.ex_style(c)
                ok2(not ex & piezas.WS_EX_TRANSPARENT, f"gota: con el puntero en la píldora recibe clics (0x{ex:08X})")
                if top_at(px, py) == hwnd(c):
                    u.mouse_event(0x0002, 0, 0, 0, 0)
                    u.mouse_event(0x0004, 0, 0, 0, 0)
                    pump(150)
                ok2(answers == [True], "gota: un clic real en «Ahora» aprueba")
            finally:
                u.SetCursorPos(old.x, old.y)
            pump(150)
            ok2(bool(piezas.ex_style(c) & piezas.WS_EX_TRANSPARENT), "gota: fuera de la píldora vuelve a dejar pasar")
        # 3. the waves: shown at the top centre, never in the way of a click
        hud = ondas.Hud()
        hud.set_mode("listening")
        pump(300)
        windows.append(hud.win)
        ex = piezas.ex_style(hud.win)
        hx, hy = native(hud.win, hud.win.width() // 2, hud.win.height() // 2)
        ok2(bool(ex & piezas.WS_EX_TRANSPARENT), f"ondas: estilo transparente al ratón (0x{ex:08X})")
        ok2(top_at(hx, hy) != hwnd(hud.win), "ondas: el punto bajo las ondas es de la ventana de debajo")
        hud.hide_now()
        ok2(u.GetForegroundWindow() == fg, "ninguna ventana de la prueba tomó el foco")
    finally:
        for w in windows:
            if w is not None:
                w.hide()
        target.close()
        pump(100)
    print(f"clicks: {len(fails)} fallos")
    return 1 if fails else 0


def test_clicks() -> None:
    if sys.platform != "win32":
        print("click-through: solo se prueba con clic real en Windows (aquí: WindowTransparentForInput de Qt)")
        return
    if os.environ.get("AURA_QT_SOLO_OFFSCREEN") == "1":
        print("click-through: omitido (AURA_QT_SOLO_OFFSCREEN=1)")
        return
    import subprocess
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--clicks"], env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120)
    print(p.stdout.strip())
    if p.stderr.strip():
        print(p.stderr.strip()[-2000:])
    ok(p.returncode == 0, "click-through en Windows (ver arriba)")


def main() -> int:
    if CLICKS:
        return clicks_child()
    t0 = time.monotonic()
    test_look()
    app = FakeApp()
    for fn in (lambda: test_popover(app), lambda: test_ajustes(app), lambda: test_interfaz(app), test_aprobacion,
               test_gota, test_ondas, test_dibujo, lambda: test_bandeja(app), test_atajo, test_clicks):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - report and go on with the rest
            import traceback
            traceback.print_exc()
            ok(False, f"excepción: {exc!r}")
    print(f"PNG en {OUT}: {', '.join(PNGS)}")
    print(f"{len(FAIL)} fallos, {time.monotonic() - t0:.1f} s")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
