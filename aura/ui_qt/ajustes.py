"""The Ajustes window (Qt): the same sections, rows, captions and settings keys as aura_app.open_settings (GTK),
calling the same app methods. Scrollable and resizable (the content is taller than the screen).

    ajustes.abrir(app)      # what app.open_settings() does: present the open one, or hide the menu and open it

It sets on the app what the GTK window set (settings_win, mode_combo, timeout_spin, followup_spin,
monitor_switch_settings, _utt_label) with the GTK methods those widgets are used through (set_active_id,
get_active, set_active, set_text...), and clears them when the window closes."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from . import piezas, tema
from .piezas import Etiqueta, Interruptor, Lista, Numero, box, label, opt_label, set_cls, tr
from .popover import MIC_KNOBS, mic_knob

import bucle
import sistema  # noqa: E402

DEFAULT_MODES = ("manual", "normal", "auto")
DEFAULT_MODE_ES = {"manual": "manual", "normal": "normal", "auto": "automático"}
CINTILLO_CUANDO = (("sin_voz", "Cuando no tengo voz"), ("siempre", "Siempre"), ("nunca", "Nunca"))
CINTILLO_EJEMPLO = "Así pasan mis respuestas por escrito, de derecha a izquierda."
OIDO = "El oído: Canary en este equipo, y la nube solo para lo que le dices a Artemis."


def _app_globals(app) -> dict:
    mod = sys.modules.get(type(app).__module__)
    return vars(mod) if mod is not None else {}


def _mod(app, *names, load: bool = False):
    """A module the GTK window used (engine, tts, tasks): the app module's own name for it, else an imported one,
    else (load=True, light modules only) import it."""
    g = _app_globals(app)
    for n in names:
        if n in g and g[n] is not None:
            return g[n]
    for n in names:
        if n in sys.modules:
            return sys.modules[n]
    if load:
        try:
            return __import__(names[-1])
        except Exception:  # noqa: BLE001
            return None
    return None


class _Nada:
    """Where _play_heard reports once the window is closed: nowhere."""

    def set_text(self, _t) -> None:
        pass


class Ajustes(QWidget):
    def __init__(self, app):
        super().__init__(None)
        self.app = app
        self.setWindowTitle("Ajustes de Artemis")
        self.setObjectName("aura-ajustes")
        self.setWindowIcon(tema.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_cls(self, "ff-root")
        self.setStyleSheet(tema.qss())
        scr = QGuiApplication.primaryScreen()
        work_h = scr.availableGeometry().height() if scr is not None else 900
        self.resize(520, max(420, int(work_h * 0.85)))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inner = QWidget()
        set_cls(self.inner, ("ff-root", "ff-scrollbody"))
        self.lay = QVBoxLayout(self.inner)
        self.lay.setContentsMargins(20, 20, 20, 20)
        self.lay.setSpacing(10)
        self.scroll.setWidget(self.inner)
        outer.addWidget(self.scroll)
        self.rules_box = None
        self.anclas: dict[str, QWidget] = {}  # section key -> its title (abrir(app, ir_a=...) scrolls there)
        self._build()
        self.lay.addStretch(1)

    # ---------------------------------------------------------------- rows
    def section(self, title: str) -> Etiqueta:
        lb = label(title, "ff-section", wrap=True)
        if self.lay.count():
            self.lay.addSpacing(10)
        self.lay.addWidget(lb)
        return lb

    def _row(self, text: str, control: QWidget, sub: str = "", spacing: int = 12) -> QWidget:
        row, rl = box(False, spacing)
        col, cl = box(True, 0)
        cl.addWidget(label(text, "ff-body", wrap=True))
        if sub:
            cl.addWidget(label(sub, "ff-caption", wrap=True))
        rl.addWidget(col, 1)
        rl.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self.lay.addWidget(row)
        return row

    def switch(self, text: str, key: str, after=None, sub: str = "", en: dict | None = None) -> Interruptor:
        """en: the dict the key lives in (default the settings themselves; «voice» for the voice switch)."""
        app = self.app
        en = app.settings if en is None else en
        sw = Interruptor(bool(en.get(key)))
        sw.setAccessibleName(text)

        def toggled(value):
            value = bool(value)
            if after is not None and after(value) is False:
                sw.blockSignals(True)
                sw.set_active(not value)
                sw.blockSignals(False)
                return
            en[key] = value
            app.save()

        sw.toggled.connect(toggled)
        self._row(text, sw, sub)
        return sw

    def number(self, text: str, lo: int, hi: int, step: int, value: float, on_change, sub: str = "") -> Numero:
        n = Numero(lo, hi, step, value)
        n.setAccessibleName(text)
        n.valueChanged.connect(lambda v: on_change(int(v)))
        self._row(text, n, sub)
        return n

    def combo(self, title: str, options: list[str], current: str, on_change, sub: str = "") -> Lista:
        cb = Lista(editable=True)
        cb.setAccessibleName(title)
        cb.setFixedWidth(180)
        for o in options:
            cb.append_text(o)
        cb.setEditText(current)
        cb.currentTextChanged.connect(lambda t: on_change(t or ""))
        self._row(title, cb, sub)
        return cb

    def _set(self, key: str, v) -> None:
        self.app.settings[key] = v
        self.app.save()

    # ---------------------------------------------------------------- content
    def _build(self) -> None:
        app = self.app
        self._idioma()
        self.section("COMPORTAMIENTO")
        self.switch("Mostrar la gota", "show_buddy", lambda v: setattr(app.companion, "enabled", v))
        self.switch("Mostrar la gota también cuando está libre", "follow",
                    lambda v: setattr(app.companion, "follow", v), "Si está apagado, solo aparece mientras trabaja.")
        voz = app.settings.setdefault("voice", {"provider": "gemini", "voice": "Zephyr", "enabled": True})
        voz.setdefault("enabled", True)
        # the setting she really reads (tts: voice.enabled); off also hushes what is sounding
        def voz_cambia(on: bool) -> None:
            if not on:
                getattr(app, "_calla_ya", lambda: None)()

        def dictado_cambia(on: bool) -> None:
            getattr(app, "_set_dictado", lambda _on: None)(on)

        self.switch("Leer las respuestas en voz alta", "enabled", voz_cambia, en=voz)
        voz.setdefault("bajar_al_oir", True)

        def baja_cambia(on: bool) -> None:
            if not on:  # if she is whispering right now, back to her normal volume
                getattr(getattr(app, "voice_out", None), "unduck", lambda: None)()

        self.switch("Bajar mi voz cuando hablas", "bajar_al_oir", baja_cambia,
                    "Si hablas (o suena otra voz) mientras te respondo, bajo el volumen; apagado, sigo igual.", en=voz)
        app.settings["arranque_sesion"] = sistema.arranque_con_sesion()  # the real state, not a remembered one
        self.switch("Abrir Artemis al iniciar sesión", "arranque_sesion",
                    lambda v: sistema.fijar_arranque_con_sesion(v) == v, "Arranca sola cuando entras en tu cuenta.")
        self._cintillo()
        self._engine_voice()
        self.switch("Micrófono abierto", "open_mic", lambda v: app.set_open_mic(v),
                    "Escucha siempre, sin pulsar nada")
        app.settings.setdefault("dictado_vivo", True)
        self.switch("Escribir en vivo lo que digo", "dictado_vivo", dictado_cambia,
                    "Con el reconocimiento de Google Chrome, gratis: tu voz va a Google mientras hablas con ella, y los "
                    "primeros 3 s de lo demás, para saber si la llamas. Apagado, se transcribe aquí y sale más tarde.")
        self.switch("Solo si empiezo con «Artemis»", "wake_word", lambda v: bucle.post(app._update_live) and None,
                    "Opcional, si el ruido o tus conversaciones lanzan tareas.")
        self.section("SEGURIDAD")
        tasks = _mod(app, "tasks_mod", "tasks", load=True)
        modes = getattr(tasks, "MODES", DEFAULT_MODES)
        mode_es = getattr(tasks, "MODE_ES", DEFAULT_MODE_ES)
        mc = Lista()
        mc.setAccessibleName("Modo")
        for m in modes:
            mc.append(m, tr(mode_es.get(m, m).capitalize()))
        try:
            mc.set_active_id(app.engine.mode())
        except Exception:  # noqa: BLE001
            pass
        mc.currentIndexChanged.connect(lambda _i: mc.get_active_id() and app.set_modo(mc.get_active_id()))
        self.mode_combo = mc
        app.mode_combo = mc
        self._row("Modo", mc, "Manual: pregunta antes de cada cambio. Normal: solo lo sensible (enviar, borrar, "
                              "pagar, terminal, instalar, ajustes, modificarse). Automático: solo dinero, "
                              "contraseñas/cuentas y borrados definitivos.")
        s = app.settings
        app.timeout_spin = self.number("Tiempo para aprobar, en segundos (sin respuesta = no)", 10, 300, 5,
                                       s.get("approval_timeout", 60), lambda v: self._set("approval_timeout", v))
        app.followup_spin = self.number("Seguir hablando sin decir «Artemis» (tras su respuesta), en segundos", 0, 60,
                                        1, s.get("followup_s", 5), lambda v: self._set("followup_s", v),
                                        "Cuenta desde que empiezas a hablar; cada respuesta suya lo vuelve a abrir. "
                                        "El anillo verde del puntero muestra cuánto queda.")
        self.number("Si ella te preguntó algo, esperar tu respuesta, en segundos", 0, 60, 1,
                    s.get("followup_pregunta_s", 15), lambda v: self._set("followup_pregunta_s", v))
        self.number("Después de ese tiempo, entender si sigues hablando con ella, en segundos", 0, 60, 5,
                    s.get("seguir_s", 30), lambda v: self._set("seguir_s", v),
                    "Una frase sin «Artemis» solo cuenta si continúa lo que estaban haciendo. La charla, la tele y los "
                    "vídeos no. 0 = apagado.")
        self.switch("Solo despierta con su nombre", "solo_nombre", None,
                    "Sin «Artemis» solo te escucha mientras trabaja o en los segundos de seguimiento tras responderte. "
                    "Apagado: también toma órdenes sueltas sin su nombre.")

        def corto(v):
            self._set("stt_idle_corto", v)
            try:
                app.ear._send({"idle_short": int(v)})
            except Exception:  # noqa: BLE001
                pass
        self.number("Revisar en la nube las frases cortas (palabras)", 0, 12, 1, s.get("stt_idle_corto", 4), corto,
                    "El transcriptor local a veces oye «Artemis» como «o» u «hola». Sin conversación abierta, las "
                    "frases de hasta estas palabras se confirman con el de la nube para no perderte. 0 = nunca.")
        self.number("Sesión: si le hablaste hace menos de estos segundos, lo que digas sin «Artemis» no se descarta a "
                    "ciegas", 0, 600, 10, s.get("sesion_s", 0), lambda v: self._set("sesion_s", v),
                    "Solo con «Solo despierta con su nombre» apagado. El modelo decide si era para ella. 0 = apagado.")
        self.number("Mejoras de su código por su cuenta: solo tras estos minutos sin hablarle", 0, 120, 5,
                    s.get("mejora_silencio_min", 15), lambda v: self._set("mejora_silencio_min", v),
                    "Así nunca empieza una mientras hablas con ella o grabas. 0 = cuando quiera.")
        self.number("Si un comando tarda, avisarlo en voz a los (segundos)", 0, 120, 1, s.get("aviso_lento_s", 12),
                    lambda v: self._set("aviso_lento_s", v),
                    "Una sola vez por tarea; en pantalla ves el tiempo y su última línea. 0 = nunca.")
        app.settings.setdefault("escape_para", True)
        # the switch and its words; the key reader itself is the system's (manos.py / manos_win.py)
        self.switch("Pararla con la tecla Escape", "escape_para", None,
                    "Escape dos veces seguidas detiene todo lo que esté haciendo, estés en la ventana que estés. En "
                    "una terminal, tres veces.")
        self.number("Pasos seguidos en una tarea que actúa", 5, 80, 5, s.get("pasos_max", 30),
                    lambda v: self._set("pasos_max", v), "Luego para y te dice qué falta.")
        self.number("Capturas de pantalla por tarea", 0, 100, 5, s.get("capturas_max", 20),
                    lambda v: self._set("capturas_max", v),
                    "Cuántas veces puede mirar la pantalla en una tarea. Cada captura es de pago. 0 = sin límite.")
        self.number("Capturas de pantalla por día", 0, 1000, 10, s.get("capturas_dia", 200),
                    lambda v: self._set("capturas_dia", v), "Tope diario entre todas las tareas. 0 = sin límite.")
        self.lay.addWidget(label("Aprobaciones guardadas («Siempre»)", "ff-body", wrap=True))
        self.rules_box, self.rules_lay = box(True, 4)
        self.lay.addWidget(self.rules_box)
        self.fill_rules()
        self.lay.addWidget(label("Para detenerla: di «Artemis, para» o pulsa el botón de parar de su menú.",
                                 "ff-caption", wrap=True))
        self._mic()
        try:  # online services by API (conectores/): never breaks Ajustes
            from conectores import ajustes_qt
            ajustes_qt.seccion(self)
        except Exception as exc:  # noqa: BLE001
            print(f"ajustes: conectores no disponibles: {exc}", file=sys.stderr)
        try:  # his saved accounts and cards (boveda.py): never breaks Ajustes
            from . import boveda_qt
            boveda_qt.seccion(self)
        except Exception as exc:  # noqa: BLE001
            print(f"ajustes: bóveda no disponible: {exc}", file=sys.stderr)
        self._modelo()

    def _idioma(self) -> None:
        """IDIOMA: the languages he speaks (codes, the first one is the interface's); empty = the system's."""
        app = self.app
        self.section("IDIOMA")
        idioma = _mod(app, "idioma", load=True)
        field = QFrame()
        set_cls(field, "ff-field")
        field.setFixedSize(150, 32)
        fl = QHBoxLayout(field)
        fl.setContentsMargins(8, 0, 8, 0)
        entry = QLineEdit(", ".join(app.settings.get("idiomas") or []))
        entry.setFrame(False)
        entry.setAccessibleName("Idiomas que hablas")
        try:
            entry.setPlaceholderText(idioma.system_language())
        except Exception:  # noqa: BLE001
            pass
        fl.addWidget(entry)

        def changed(text: str) -> None:
            try:
                chosen = idioma.set_configured(text)
            except Exception:  # noqa: BLE001
                chosen = [c.strip() for c in text.split(",") if c.strip()]
            app.settings["idiomas"] = chosen if text.strip() else []
            app.save()

        entry.textChanged.connect(changed)
        self.idiomas = entry
        self._row("Idiomas que hablas", field, "Códigos separados por comas (es, en, fr). El primero es el de la "
                                               "interfaz. Vacío = el del sistema. El oído cambia al reiniciar Artemis.")

    def _cintillo(self) -> None:
        """TEXTO QUE PASA: her written answers, passing under the wave (ui_qt/cintillo.py). Every change shows a
        sample at once."""
        app = self.app
        self.section("TEXTO QUE PASA")

        def change(key: str, value) -> None:
            self._set(key, value)
            try:
                app._cintillo_estilo()
                c = app._cintillo()
            except Exception:  # noqa: BLE001
                c = None
            if c and hasattr(c, "say") and app.settings.get("cintillo", "sin_voz") != "nunca":
                c.turno()
                c.say(tr(CINTILLO_EJEMPLO))

        cb = Lista()
        cb.setAccessibleName("Mostrar mis respuestas pasando bajo la onda")
        for k, t in CINTILLO_CUANDO:
            cb.append(k, tr(t))
        cb.set_active_id(app.settings.get("cintillo") or "sin_voz")
        cb.currentIndexChanged.connect(lambda _i: cb.get_active_id() and change("cintillo", cb.get_active_id()))
        self.cintillo_cuando = cb
        self._row("Mostrar mis respuestas pasando bajo la onda", cb, "En lugar del cuadro junto al puntero.")
        defaults = _app_globals(app).get("DEFAULTS") or {}
        for key, title, lo, hi, step, default in (
                ("cintillo_vel", "Velocidad del texto (píxeles por segundo)", 60, 400, 20, 180),
                ("cintillo_letra", "Tamaño de la letra", 14, 40, 1, 22)):
            v = app.settings.get(key) or defaults.get(key) or default
            setattr(self, key, self.number(title, lo, hi, step, v, lambda x, k=key: change(k, int(x))))

    def _modelo(self) -> None:
        """MODELO: what leaves this computer, said as it is: who understands him (provider · model) and the ear
        (Canary here; the cloud only for what is said to Artemis: ear_worker's «conversation» policy)."""
        app = self.app
        self.section("MODELO")
        vendors = _app_globals(app).get("VENDORS") or {}
        try:
            prov, _p, model, _k = app.engine.provider()
        except Exception:  # noqa: BLE001
            eng = app.settings.get("engine") or {}
            prov, model = eng.get("provider") or "deepseek", eng.get("model") or ""
        self.modelo = label(f"{vendors.get(prov, prov)} · {model}" if model else vendors.get(prov, prov), "ff-body",
                            wrap=True)
        self.lay.addWidget(self.modelo)
        self.lay.addWidget(label(OIDO, "ff-caption", wrap=True))
        bb, bl = box(False, 0, (0, 4, 0, 4))
        bl.addWidget(piezas.boton("Cambiar modelo o clave (.env)", "ff-secondary", self._open_env))
        bl.addStretch(1)
        self.lay.addWidget(bb)
        self.lay.addWidget(label("Tras cambiar .env, sal de Artemis y ábrela de nuevo.", "ff-caption", wrap=True))

    def _engine_voice(self) -> None:
        app = self.app
        engine = _mod(app, "engine")
        tts = _mod(app, "tts", load=True)
        providers = dict(getattr(engine, "PROVIDERS", {}) or {})
        eng = app.settings.setdefault("engine", {"provider": "deepseek", "model": ""})
        voice_cfg = app.settings.setdefault("voice", {"provider": "gemini", "voice": "Zephyr", "enabled": True})
        u = app.settings.get("engine_usage") or {}

        def ready():
            try:
                app._engine_ready(app.engine.ready())
            except Exception:  # noqa: BLE001
                pass

        def set_eng(key, val):
            eng[key] = val.strip()
            app.save()
            ready()

        def set_voice(key, val):
            voice_cfg[key] = val.strip()
            app.save()
            ready()

        self.section("MOTOR (piensa y actúa)")
        env = getattr(app, "env", {}) or {}
        keys = ", ".join(f"{n}: {'✓' if env.get(p.get('key', '')) else 'sin clave'}" for n, p in providers.items())
        self.combo("Proveedor", list(providers), eng.get("provider", "deepseek"), lambda v: set_eng("provider", v),
                   keys)
        prov = providers.get(eng.get("provider", "deepseek")) or providers.get("deepseek") or {"model": ""}
        self.combo("Modelo", [prov["model"]] if prov.get("model") else [], eng.get("model") or prov.get("model", ""),
                   lambda v: set_eng("model", v),
                   f"Gastado: {u.get('in', 0):,} tokens de entrada, {u.get('out', 0):,} de salida, "
                   f"{u.get('calls', 0)} llamadas.")
        self.section("VOZ (escucha y habla)")
        voices = dict(getattr(tts, "VOICES", {}) or {})
        self.combo("Voz de las respuestas", list(voices), voice_cfg.get("provider", "gemini"),
                   lambda v: set_voice("provider", v), "gemini, openai o local (la del sistema, gratis)")

        def line(name):
            try:
                return str(getattr(app, name)() or "")
            except Exception:  # noqa: BLE001
                return ""
        self.combo("Timbre", sum(voices.values(), []), voice_cfg.get("voice", "Zephyr"),
                   lambda v: set_voice("voice", v),
                   f"Leídos en voz alta: {app.settings.get('tts_chars', 0):,} caracteres. " + line("_quota_line")
                   + line("_stt_cost_line"))

        def reprobar(v):
            voice_cfg["reprobar_min"] = int(v)
            app.save()
        self.number("Si se acaba el cupo de la voz, volver a probar cada (minutos)", 0, 120, 5,
                    voice_cfg.get("reprobar_min", 10), reprobar,
                    "Una frase de prueba: con facturación o una clave nueva recupera la voz sola. 0 = esperar a "
                    "medianoche de Google.")

    def _mic(self) -> None:
        app = self.app
        self.section("MICRÓFONO (lo que oye Artemis)")
        for k in ("mic.eco", "mic.ruido", "mic.ruido_fuerte", "mic.mejora"):
            app.settings.setdefault(k, True)
        try:  # the gate's own default here (off only with Windows' own voice processor: mic_chain.WINDOWS_DEFAULTS)
            import mic_chain
            app.settings.setdefault("mic.puerta", bool(mic_chain.defaults(
                motor=app.settings.get("mic.motor", "webrtc")).get("mic.puerta", True)))
        except Exception:  # noqa: BLE001
            app.settings.setdefault("mic.puerta", True)
        app.settings.setdefault("mic.eco_todo", False)  # off by default (see aura_app._mic_settings)

        def apply_now(_v):
            bucle.post(app._mic_apply)

        route_all_audio = _app_globals(app).get("route_all_audio")

        def all_audio(v):
            if route_all_audio is not None:
                threading.Thread(target=route_all_audio, args=(
                    app.settings, bool(v) and bool(app.settings.get("mic.eco", True))), daemon=True).start()

        win = sys.platform == "win32"
        # Windows with WebRTC (mic.motor, the default since 21/12) is the Linux chain: the rows say the same as there
        webrtc = win and app.settings.get("mic.motor", "webrtc") == "webrtc"
        old = win and not webrtc
        aec = getattr(app, "aec_status", None)
        aec = aec if isinstance(aec, str) else None
        self.switch("Cancelación de eco", "mic.eco", apply_now,
                    tr("Quita su propia voz de lo que oye. Apágala solo para probar.")
                    + (f" {tr('Ahora')}: {aec}." if win and aec else ""))
        # On Windows each row says what it really does there (the system's voice processor), or that it does not
        # apply (shown, but off): never a switch that silently does nothing.
        if win:  # mic.motor is a word ("webrtc" / "windows"), shown as a switch
            app.settings.setdefault("mic.motor", "webrtc")
            msw = Interruptor(app.settings.get("mic.motor") == "webrtc")
            msw.setAccessibleName("Procesado como en Linux (WebRTC)")
            msw.toggled.connect(lambda v: (app.settings.__setitem__("mic.motor", "webrtc" if v else "windows"),
                                           bucle.post(app._mic_apply)))  # _mic_apply saves
            self._row("Procesado como en Linux (WebRTC)", msw,
                      "Cancelación de eco, supresor y ganancia de WebRTC, el mismo motor que en Linux, seguidos de "
                      "DeepFilterNet y la puerta. Apagado: el procesador de voz de Windows. Cierra y abre Ajustes "
                      "para ver sus textos.")
        todo = self.switch("Quitar también la música y los vídeos del PC", "mic.eco_todo",
                           apply_now if webrtc else all_audio,
                           "En Windows ya es así: el cancelador quita todo lo que suena por los altavoces." if old
                           else "Todo lo que suena en el PC pasa por el cancelador de eco: Artemis no confunde la "
                                "letra de una canción o un vídeo con tu voz. Apagado, solo quita su propia voz: con "
                                "música siempre sonando el cancelador también te apagaría a ti.")
        self.switch("Supresor de ruido", "mic.ruido", apply_now,
                    "El del procesador de voz de Windows. El neuronal (DeepFilterNet) se enciende con «Intensidad "
                    "del supresor»: de serie a 0, porque aquí hacía que te entendiera peor." if old else
                    "Supresor neuronal (DeepFilterNet) más el de WebRTC: ventilador, calle, teclado, eco del cuarto.")
        self.switch("Puerta de ruido", "mic.puerta", lambda v: app.mic_param("mic.puerta", int(bool(v))),
                    "Corta todo lo que llega más bajo que el umbral: la tele, gente lejos. Solo pasa la voz cerca del "
                    "micrófono. Súbele el umbral si aún entra la tele; bájalo si te corta a ti.")
        fuerte = self.switch("Supresor de ruido fuerte", "mic.ruido_fuerte", apply_now,
                             "No existe en Windows: su procesador de voz tiene un solo nivel." if old else
                             "En Windows WebRTC tiene un solo nivel: lo fuerte lo pone DeepFilterNet («Intensidad "
                             "del supresor»)." if win else
                             "Más agresivo con ruidos de fondo continuos.")
        self.switch("Mejora de voz", "mic.mejora", apply_now,
                    "Corte de graves (zumbido, golpes). Sin ganancia automática: subía también el eco de su voz."
                    if old else
                    "Ganancia automática y corte de graves: tu voz llega clara aunque hables bajo o lejos.")
        if sys.platform.startswith("linux"):  # Chrome Remote Desktop's sound (remoto.py): Linux only
            for k in ("remoto.sonido", "remoto.micro"):
                app.settings.setdefault(k, True)
            self.switch("Oír este PC a distancia", "remoto.sonido", None,
                        "Con Chrome Remote Desktop, lo que suena aquí (su voz, los vídeos) se oye donde estés.")
            self.switch("Hablarle a distancia", "remoto.micro", None,
                        "Con Chrome Remote Desktop, Artemis escucha el micrófono del computador desde el que te "
                        "conectas.")
        self.mic_scales = {}
        for key, name, lo, hi, step, unit in MIC_KNOBS:
            self.mic_scales[key] = mic_knob(self.lay, app, key, name, lo, hi, step, unit)
        if win:
            for w in ((todo,) if old else ()) + (fuerte,):
                if w is not None:
                    w.setEnabled(False)
            self.lay.addWidget(label("El volumen del micrófono es el de Windows (hasta 100 %; más arriba lo sube Artemis). "
                                     "El volumen, el supresor y la puerta se ajustan aquí, al momento.", "ff-caption",
                                     wrap=True))
        sw = Interruptor(bool(getattr(app, "_monitor_want", False)))
        sw.setAccessibleName("Escucharme en tiempo real")
        sw.toggled.connect(lambda on: bool(on) != bool(getattr(app, "_monitor_want", False))
                           and app._mic_monitor(bool(on)))
        self.monitor_switch = sw
        app.monitor_switch_settings = sw
        self._row("Escucharme en tiempo real", sw,
                  "Oyes tu voz tal como le llega, ya limpia. Mientras está activo, Artemis no te transcribe ni "
                  "responde. Con altavoces puede acoplarse: usa audífonos.")
        row, rl = box(False, 8)
        rl.addWidget(piezas.boton("▶ Repetir mi última frase", "ff-secondary", lambda: app._play_heard(0)))
        rl.addWidget(piezas.boton("◀ Anterior", "ff-secondary", lambda: app._play_heard(+1)))
        rl.addStretch(1)
        self.lay.addWidget(row)
        self.utt_label = opt_label("", "ff-caption", wrap=True)
        app._utt_label = self.utt_label
        self.lay.addWidget(self.utt_label)
        self._oido()

    def _oido(self) -> None:
        """LO QUE OÍ: every turn the ear closed (also the ones she ignored), newest first: the time, what she
        understood, what she did with it and why, and ▶ to hear exactly what reached her."""
        app = self.app
        if not hasattr(app, "heard_list"):
            return
        self.section("LO QUE OÍ")
        self.lay.addWidget(label("Todo lo que el micrófono le pasó, también lo que descartó (eco de su voz, voces "
                                 "lejanas, ruido) y por qué. Se guardan los últimos 200.", "ff-caption", wrap=True))
        row, rl = box(False, 8)
        rl.addWidget(piezas.boton("Actualizar", "ff-secondary", self.fill_oido))
        rl.addStretch(1)
        self.lay.addWidget(row)
        self.oido_box, self.oido_lay = box(True, 2)
        self.lay.addWidget(self.oido_box)
        self.fill_oido()

    def fill_oido(self) -> None:
        app = self.app

        def work():
            try:
                rows = app.heard_list(30)
            except Exception:  # noqa: BLE001
                rows = []
            bucle.post(lambda: self._show_oido(rows))

        threading.Thread(target=work, daemon=True, name="aura-lo-que-oi").start()

    def _show_oido(self, rows: list) -> bool:
        lay = getattr(self, "oido_lay", None)
        if lay is None:
            return False
        try:
            while lay.count():
                w = lay.takeAt(0).widget()
                if w is not None:
                    w.deleteLater()
        except RuntimeError:  # Ajustes closed meanwhile
            return False
        rows = rows if isinstance(rows, list) else []
        if not rows:
            lay.addWidget(label("Aún no hay nada grabado.", "ff-caption", wrap=True))
        for r in rows:
            text = (r.get("text") or "").strip()
            if r.get("para_ella"):
                what = "para ella" + (f" ({r['why']})" if r.get("why") else "")
            else:
                what = "descartado: " + (r.get("why") or ("sin palabras" if not text else "no era para ella"))
            loc = (r.get("local") or "").strip()
            extra = f" · el PC oyó «{loc[:60]}»" if r.get("stt") not in (None, "local") and loc != text else ""
            line, ll = box(False, 8)
            ll.addWidget(label(f"{r.get('hora', '')}  «{text[:110] or '…'}» — {what}{extra}", "ff-caption",
                               wrap=True), 1)
            wav = r.get("wav")
            ll.addWidget(piezas.boton("▶", "ff-secondary", lambda w=wav: self.app._play_heard_file(w)), 0)
            lay.addWidget(line)
        return False

    def fill_rules(self) -> None:
        """The «Siempre» rules (saved, and this session's), each with a Quitar button."""
        lay = self.rules_lay
        while lay.count():
            w = lay.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        app = self.app
        tasks = _mod(app, "tasks_mod", "tasks", load=True)
        risk_text = getattr(tasks, "risk_text", lambda cat: cat)
        rows = [(r.get("key", ""), r.get("desc", ""), "") for r in app.settings.get("approval_rules") or []]
        rows += [(k, d, " (esta sesión)") for k, d in (getattr(app.engine, "session_rules", {}) or {}).items()]
        if not rows:
            lay.addWidget(label("Ninguna: pregunta según el modo.", "ff-caption"))
        for key, desc, when in rows:
            row, rl = box(False, 8)
            cat = key.split("|", 1)[0]
            rl.addWidget(label(f"{desc[:60]} · {risk_text(cat)}{when}", "ff-caption", wrap=True), 1)
            rl.addWidget(piezas.boton("Quitar", "ff-secondary", lambda k=key: self._remove_rule(k)), 0,
                         Qt.AlignmentFlag.AlignVCenter)
            lay.addWidget(row)

    def _remove_rule(self, key: str) -> None:
        app = self.app
        fn = getattr(type(app), "_remove_rule", None)
        if fn is not None:
            fn(app, key)  # forgets, saves and logs (its GTK refresh finds no GTK box: nothing more)
        else:
            app.engine.forget_rule(key)
            app.save()
        self.fill_rules()

    def _open_env(self) -> None:
        env_file = _app_globals(self.app).get("ENV_FILE") or (Path(__file__).resolve().parent.parent.parent / ".env")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(env_file)))  # opened in the user's editor, never read here

    # ---------------------------------------------------------------- window
    def present(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def get_visible(self) -> bool:
        return self.isVisible()

    def closeEvent(self, ev) -> None:  # noqa: N802
        app = self.app
        if getattr(app, "settings_win", None) is self:
            app.settings_win = None
        if getattr(app, "mode_combo", None) is self.mode_combo:
            app.mode_combo = None
        if getattr(app, "monitor_switch_settings", None) is self.monitor_switch:
            app.monitor_switch_settings = None
        if getattr(app, "_utt_label", None) is self.utt_label:
            app._utt_label = _Nada()  # _play_heard (voice) may still report: nowhere to show it now
        for name in ("timeout_spin", "followup_spin"):
            w = getattr(app, name, None)
            if isinstance(w, Numero) and w.window() is self:
                setattr(app, name, None)
        super().closeEvent(ev)


def ir_a(win: Ajustes, seccion: str) -> None:
    """Scroll Ajustes so that a section's title is at the top (once its layout is done)."""
    w = win.anclas.get(seccion)
    if w is None:
        return

    def go():
        try:
            win.inner.layout().activate()
            win.scroll.verticalScrollBar().setValue(max(0, w.mapTo(win.inner, w.rect().topLeft()).y() - 8))
        except RuntimeError:  # closed meanwhile
            pass
    QTimer.singleShot(0, go)


def abrir(app, seccion: str | None = None) -> Ajustes:
    """app.open_settings() in Qt: the open window comes to the front; else the menu hides and Ajustes opens.
    seccion: the section to show first («boveda»)."""
    win = getattr(app, "settings_win", None)
    if isinstance(win, Ajustes):
        win.present()
        if seccion:
            ir_a(win, seccion)
        return win
    pop = getattr(app, "pop", None)
    if pop is not None:
        pop.hide()
    win = Ajustes(app)
    app.settings_win = win
    scr = QGuiApplication.primaryScreen()
    if scr is not None:
        g = scr.availableGeometry()
        win.move(g.x() + (g.width() - win.width()) // 2, g.y() + (g.height() - win.height()) // 2)
    win.present()
    if seccion:
        ir_a(win, seccion)
    return win
