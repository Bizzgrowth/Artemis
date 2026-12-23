"""Qt (Windows and Linux): what Linux 2.1 added to the menu and Ajustes, in the Qt windows. Offscreen, a stand-in app.

- Menu: the conversation first; the sound controls folded under «▸ Ajustar el micrófono» (remembered: ui.mic_abierto);
  what leaves this computer (set_sending).
- Ajustes: IDIOMA «Idiomas que hablas» (idiomas; idioma.set_configured), TEXTO QUE PASA (cintillo, cintillo_vel,
  cintillo_letra, a sample on every change), «Después de ese tiempo, entender si sigues…» (seguir_s 0–60, 30),
  «Pararla con la tecla Escape» (escape_para) and how to stop her, MODELO (provider · model and the ear), and the
  remote microphone (Chrome Remote Desktop) only on Linux.
- Every fixed text of these windows has its English (textos._EN_UI), and they show in English when that is his language.

    .venv\\Scripts\\python.exe aura\\tests\\test_ajustes_qt_windows.py [folder for pictures]
"""
import ast
import os
import re
import sys
import tempfile
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="aura-ajustes-qt-"))
os.environ.update(AURA_DB=str(TMP / "aura.db"), XDG_CONFIG_HOME=str(TMP / "cfg"), APPDATA=str(TMP / "cfg"),
                  LOCALAPPDATA=str(TMP / "local"), AURA_INTENT_DIR=str(TMP / "intent"), AURA_NO_REINICIO="1",
                  QT_QPA_PLATFORM="offscreen")
os.environ.pop("AURA_LANGUAGES", None)
if sys.platform == "win32" and not os.environ.get("QT_QPA_FONTDIR"):
    os.environ["QT_QPA_FONTDIR"] = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("skip: sin PySide6")
    sys.exit(0)

QAPP = QApplication.instance() or QApplication(sys.argv[:1])
import bucle  # noqa: E402

bucle.usar_qt()
import idioma  # noqa: E402
import textos  # noqa: E402
from ui_qt import ajustes, interfaz, piezas, popover  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else None
fails = 0
VENDORS = {"deepseek": "DeepSeek"}  # what ajustes reads from the app's module (aura_app.VENDORS)
DEFAULTS = {"cintillo_vel": 180, "cintillo_letra": 22}


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"), flush=True)


def pump(s=0.05):
    end = time.monotonic() + s
    while True:
        QAPP.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.005)


def foto(w, name):
    if OUT:
        OUT.mkdir(parents=True, exist_ok=True)
        w.grab().save(str(OUT / f"{name}.png"))


class Ticker:
    def __init__(self):
        self.said, self.turns = [], 0

    def say(self, t):
        self.said.append(t)

    def turno(self):
        self.turns += 1


class Engine:
    session_rules = {}

    def mode(self):
        return "normal"

    def provider(self):
        return "deepseek", {}, "deepseek-chat", "x"

    def ready(self):
        return None


class Settings(dict):
    def __missing__(self, k):  # the real app fills them from aura_app.DEFAULTS
        return False


class App:
    def __init__(self, **settings):
        self.settings = Settings({"open_mic": True, "show_buddy": True, "follow": True, "wake_word": False,
                         "approval_timeout": 60, "followup_s": 5, "seguir_s": 30, "escape_para": True,
                         "cintillo": "sin_voz", "cintillo_vel": 180, "cintillo_letra": 22, "idiomas": [],
                         "approval_rules": [], **settings})
        self.engine = Engine()
        self.env = {}
        self.companion = types.SimpleNamespace(enabled=True, follow=True)
        self.pop = None
        self.settings_win = None
        self.ticker = Ticker()
        self.saves = 0
        self.calls = []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def call(*a, **k):
            self.calls.append(name)
            return False
        return call

    def save(self):
        self.saves += 1

    def mic_open(self):
        return True

    def mic_param_value(self, key):
        import mic_chain
        return int(mic_chain.DEFAULTS[key])

    def open_settings(self):
        ajustes.abrir(self)

    def _cintillo(self):
        return self.ticker

    def _cintillo_estilo(self):
        self.calls.append("_cintillo_estilo")


App.__module__ = __name__  # ajustes finds VENDORS / DEFAULTS in the app's module, as in aura_app


def textos_de(w):
    return [x.get_text() for x in w.findChildren(piezas.Etiqueta) if x.isVisibleTo(w)]


# ------------------------------------------------------------------ the menu
app = App()
pop = popover.Popover(app)
app.pop = pop
pop.present_near_tray()
pop.set_connection(True)
now = time.time()
pop.set_feed([{"who": "aura", "text": "Abrí la carpeta Descargas.", "at": now - 20},
              {"who": "tu", "text": "Artemis, abre Descargas.", "at": now - 30}])
pump(0.1)
pop.resize(popover.WIDTH, pop.natural_height())
pump(0.1)
check("menu: the sound controls start folded", not pop.mic_panel.isVisibleTo(pop)
      and pop.mic_mas.text() == "▸ Ajustar el micrófono", pop.mic_mas.text())
check("menu: the open mic switch stays in sight", pop.live_switch.isVisibleTo(pop))
y_folded = pop.recent_box.mapTo(pop, pop.recent_box.rect().topLeft()).y()
h_folded = pop.natural_height()
foto(pop, "menu_plegado")
pop.mic_mas.click()
pump(0.1)
pop.resize(popover.WIDTH, pop.natural_height())
pump(0.1)
y_open = pop.recent_box.mapTo(pop, pop.recent_box.rect().topLeft()).y()
check("menu: «Ajustar el micrófono» unfolds the test, filters and knobs", pop.mic_panel.isVisibleTo(pop)
      and pop.mic_mas.text().startswith("▾") and pop.filters["mic.eco"].isVisibleTo(pop)
      and pop.mic_scales["mic.ganancia"].isVisibleTo(pop))
check("menu: and remembers it (ui.mic_abierto)", app.settings.get("ui.mic_abierto") is True and app.saves >= 1)
check("menu: folded, the conversation comes first (far higher up)", y_folded + 250 < y_open
      and h_folded + 250 < pop.natural_height(), (y_folded, y_open))
foto(pop, "menu_abierto")
pop.mic_mas.click()
pump(0.05)
check("menu: folded again", not pop.mic_panel.isVisibleTo(pop) and app.settings["ui.mic_abierto"] is False)
pop2 = popover.Popover(App(**{"ui.mic_abierto": True}))
check("menu: opens as he left it", not pop2.mic_panel.isHidden())
pop2.deleteLater()
pop.set_sending("Lo que le dices a Artemis se transcribe en la nube y lo entiende DeepSeek.")
pump(0.05)
check("menu: says what leaves this computer", pop.sending.isVisibleTo(pop) and "DeepSeek" in pop.sending.get_text())
pop.set_sending("")
check("menu: no empty line when there is nothing to say", not pop.sending.isVisibleTo(pop))
rows = interfaz.controles(pop)
labels = [r["label"] for r in rows]
check("menu (her tool): folded, she sees the fold, not the knobs",
      any(lb.endswith("Ajustar el micrófono") for lb in labels) and not any(r["kind"] == "deslizador" for r in rows),
      labels)
pop.hide()

# ------------------------------------------------------------------ Ajustes
win = ajustes.abrir(app)
win.resize(520, 900)
pump(0.1)
rows = interfaz.controles(win)
secs = [r["section"] for r in rows]
check("ajustes: IDIOMA is the first section", secs and secs[0] == "IDIOMA", secs[:3])
by = {r["label"]: r for r in rows}
for s in ("TEXTO QUE PASA", "MODELO"):
    check(f"ajustes: section {s}", any(x.get_text() == s for x in win.findChildren(piezas.Etiqueta)))

# IDIOMA
win.idiomas.setText("en, es")
check("idiomas: what he types is saved as codes", app.settings["idiomas"] == ["en", "es"], app.settings["idiomas"])
check("idiomas: and is the language now (idioma.set_configured)", idioma.main_language() == "en")
win.idiomas.setText("")
check("idiomas: empty = the system's", app.settings["idiomas"] == [] and idioma.main_language()
      == idioma.system_language())
check("idiomas: the system's shows as the hint", win.idiomas.placeholderText() == idioma.system_language())
r = by.get("Idiomas que hablas")
check("idiomas: her own tool sees and changes it", r is not None and r["kind"] == "texto"
      and interfaz.cambiar(r, "fr") == f"«fr» (vacío = {idioma.system_language()})" and app.settings["idiomas"] == ["fr"],
      r and interfaz.valor(r))
interfaz.cambiar(r, "")
check("idiomas: her tool can empty it too", app.settings["idiomas"] == [])

# TEXTO QUE PASA
cb = win.cintillo_cuando
check("texto que pasa: when (sin_voz / siempre / nunca)", [cb.itemData(i) for i in range(cb.count())]
      == ["sin_voz", "siempre", "nunca"] and cb.get_active_id() == "sin_voz")
interfaz.cambiar(by["Mostrar mis respuestas pasando bajo la onda"], "siempre")
check("texto que pasa: «Siempre» saved, a sample passes at once",
      app.settings["cintillo"] == "siempre" and app.ticker.said[-1].startswith("Así pasan mis respuestas")
      and app.ticker.turns >= 1, (app.settings["cintillo"], app.ticker.said))
check("texto que pasa: speed 60–400, size 14–40", win.cintillo_vel.get_range() == (60, 400)
      and win.cintillo_letra.get_range() == (14, 40) and win.cintillo_vel.value() == 180)
n = len(app.ticker.said)
interfaz.cambiar(by["Velocidad del texto (píxeles por segundo)"], "300")
interfaz.cambiar(by["Tamaño de la letra"], "30")
check("texto que pasa: speed and size saved, applied, shown", app.settings["cintillo_vel"] == 300
      and app.settings["cintillo_letra"] == 30 and "_cintillo_estilo" in app.calls and len(app.ticker.said) == n + 2)
interfaz.cambiar(by["Mostrar mis respuestas pasando bajo la onda"], "nunca")
check("texto que pasa: «Nunca» shows no sample", app.settings["cintillo"] == "nunca" and len(app.ticker.said) == n + 2)

# seguir_s, Escape, how to stop her
r = by.get("Después de ese tiempo, entender si sigues hablando con ella, en segundos")
check("seguir_s: there, 0–60, 30", r is not None and r["w"].get_range() == (0, 60) and r["w"].value() == 30)
interfaz.cambiar(r, "45")
check("seguir_s: saved", app.settings["seguir_s"] == 45)
r = by.get("Pararla con la tecla Escape")
check("escape: the switch, on by default", r is not None and r["w"].get_active())
interfaz.cambiar(r, "no")
check("escape: off is saved", app.settings["escape_para"] is False)

# «Leer las respuestas en voz alta» (Linux 2.2.1): the key her voice really reads, and off hushes what sounds
import tts  # noqa: E402
r = by.get("Leer las respuestas en voz alta")
v = tts.Speaker({}, app.settings, lambda on: None)
check("voz: the switch, on, and she speaks", r is not None and r["w"].get_active() and v.enabled())
interfaz.cambiar(r, "no")
check("voz: off -> voice.enabled False, she is mute and stops at once",
      app.settings["voice"]["enabled"] is False and not v.enabled() and "_calla_ya" in app.calls, app.settings.get("voice"))
interfaz.cambiar(r, "si")
check("voz: on again", v.enabled())
# «Bajar mi voz cuando hablas» (23/12): off, his voice (or another) no longer turns hers down
r = by.get("Bajar mi voz cuando hablas")
v.target = 1.0
v.duck()
check("bajar: the switch, on by default, and she ducks", r is not None and r["w"].get_active() and v.target == tts.DUCK)
v.unduck()
interfaz.cambiar(r, "no")
v.duck()
check("bajar: off -> voice.bajar_al_oir False and she keeps her volume",
      app.settings["voice"]["bajar_al_oir"] is False and v.target == 1.0, (app.settings.get("voice"), v.target))
interfaz.cambiar(r, "si")
v.duck()
check("bajar: on again, she ducks", v.target == tts.DUCK)
# «Escribir en vivo lo que digo» (Linux 2.2.0): saved, and the ear told at once
r = by.get("Escribir en vivo lo que digo")
check("dictado: the switch, on by default", r is not None and r["w"].get_active())
interfaz.cambiar(r, "no")
check("dictado: off is saved and sent to the ear", app.settings["dictado_vivo"] is False and "_set_dictado" in app.calls)
check("how to stop her, said", "Para detenerla: di «Artemis, para» o pulsa el botón de parar de su menú."
      in textos_de(win))

# MODELO
t = textos_de(win)
check("modelo: provider · model", "DeepSeek · deepseek-chat" in t, [x for x in t if "·" in x][:3])
check("modelo: what the ear sends out", ajustes.OIDO in t)
check("modelo: the .env button", "Cambiar modelo o clave (.env)" in by)

# remote microphone: Linux only
remote = [lb for lb in by if lb in ("Oír este PC a distancia", "Hablarle a distancia")]
if sys.platform.startswith("linux"):
    check("remote mic: shown on Linux", len(remote) == 2)
else:
    check("remote mic: not shown here (Chrome Remote Desktop's sound is Linux only)", not remote, remote)
win.resize(520, win.inner.heightForWidth(win.scroll.viewport().width()) + 2)
pump(0.1)
foto(win, "ajustes")
win.close()
pump(0.05)

# ------------------------------------------------------------------ in English
src_files = ("ui_qt/ajustes.py", "ui_qt/popover.py", "ui_qt/boveda_qt.py", "ui_qt/gota.py")
FUNCS = {"label", "opt_label", "section", "switch", "number", "combo", "_row", "boton", "link", "tr"}


def literals(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.IfExp):
        yield from literals(node.body)
        yield from literals(node.orelse)
    elif isinstance(node, (ast.BoolOp, ast.BinOp)):
        for v in (node.values if isinstance(node, ast.BoolOp) else (node.left, node.right)):
            yield from literals(v)


missing = []
for f in src_files:
    consts = {n.targets[0].id: n.value for n in ast.walk(ast.parse((HERE / f).read_text(encoding="utf-8")))
              if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)}
    for n in ast.walk(ast.parse((HERE / f).read_text(encoding="utf-8"))):
        name = getattr(n.func, "id", None) or getattr(n.func, "attr", "") if isinstance(n, ast.Call) else ""
        if name not in FUNCS:
            continue
        for a in list(n.args) + [k.value for k in n.keywords]:
            if isinstance(a, ast.Name) and a.id in consts:
                a = consts[a.id]
            for s in literals(a):
                if (re.search(r"[A-Za-zÀ-ÿ]{2}", s) and not s.startswith("ff-") and not s.endswith(" ")
                        and not re.fullmatch(r"[a-z0-9_.]+", s) and s != "Artemis" and s not in textos._EN_UI):
                    missing.append(f"{f}: {s}")
for k in ("CINTILLO_CUANDO", "CINTILLO_EJEMPLO", "OIDO"):
    v = getattr(ajustes, k)
    for s in ([t for _k, t in v] if isinstance(v, tuple) else [v]):
        if s not in textos._EN_UI:
            missing.append(f"ajustes.{k}: {s}")
for _k, name, *_r in popover.MIC_KNOBS:
    if name not in textos._EN_UI:
        missing.append(f"MIC_KNOBS: {name}")
check("every fixed text of the Qt menu and Ajustes has its English", not missing, missing)

idioma.set_configured(["en"])
app_en = App()
win = ajustes.abrir(app_en)
win.resize(520, 900)
pump(0.1)
t = textos_de(win)
check("in English: the new sections", all(s in t for s in ("LANGUAGE", "PASSING TEXT", "MODEL", "SECURITY")),
      [x for x in t if x.isupper()])
left = [x for x in t if x in textos._EN_UI and textos._EN_UI[x] != x]
check("in English: no catalogued Spanish text left on screen", not left, left[:5])
win.resize(520, win.inner.heightForWidth(win.scroll.viewport().width()) + 2)
pump(0.1)
foto(win, "ajustes_en")
win.close()
pop_en = popover.Popover(app_en)
pump(0.05)
check("in English: the menu", pop_en.mic_mas.text() == "▸ Adjust the microphone"
      and pop_en.entry.placeholderText() == "Ask Artemis for something", pop_en.mic_mas.text())
idioma.set_configured([])
print("FAILS", fails)
sys.exit(bool(fails))
