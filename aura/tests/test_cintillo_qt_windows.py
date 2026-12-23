"""Qt (Windows and Linux): her written answers pass from right to left under the wave (ui_qt/cintillo.py hanging from
ondas.Hud), only when her voice will not sound (or always / never, as he chose), whole, in order, and without the box
next to the pointer (the Drop's say() hands them over: desvio). Offscreen: nothing appears on screen; no API, no sound.

    .venv\\Scripts\\python.exe aura\\tests\\test_cintillo_qt_windows.py [folder for pictures]
"""
import os
import sys
import tempfile
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="aura-cintillo-qt-"))
os.environ.update(AURA_DB=str(TMP / "aura.db"), XDG_CONFIG_HOME=str(TMP / "cfg"), APPDATA=str(TMP / "cfg"),
                  LOCALAPPDATA=str(TMP / "local"), AURA_INTENT_DIR=str(TMP / "intent"), AURA_NO_REINICIO="1",
                  QT_QPA_PLATFORM="offscreen", AURA_LANGUAGES="es")
if sys.platform == "win32" and not os.environ.get("QT_QPA_FONTDIR"):
    os.environ["QT_QPA_FONTDIR"] = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
except ImportError:
    print("skip: sin PySide6")
    sys.exit(0)

QAPP = QApplication.instance() or QApplication(sys.argv[:1])
import bucle  # noqa: E402

bucle.usar_qt()
os.environ["AURA_UI"] = "qt"
import aura_app as gui  # noqa: E402
import tts  # noqa: E402
from ui_qt import cintillo, gota, ondas  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else None
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"), flush=True)


def run(s):
    end = time.monotonic() + s
    while time.monotonic() < end:
        QAPP.processEvents()
        time.sleep(0.002)


def foto(c, name):
    if OUT and c.win is not None:
        OUT.mkdir(parents=True, exist_ok=True)
        c.win.grab().save(str(OUT / f"cintillo_{name}.png"))


check("the Qt app is the one under test", gui.QT and gui.hud_mod is ondas)
g = cintillo.crecido
check("the same answer, longer", g("Hola, abrí", "Hola, abrí la carpeta.") == " la carpeta.")
check("the same answer again", g("Abrí la carpeta Descargas.", "Abrí la carpeta Descargas.") == "")
check("only its end changed", g("Abrí la carpeta Descargas…", "Abrí la carpeta Descargas y la ordené.") == " y la ordené.")
check("another answer", g("Abrí la carpeta Descargas.", "Son las tres.") is None)


class App:
    """The app's own methods (aura_app.App) on stand-ins, with the Qt HUD and the Qt Drop."""

    def __init__(self, cuando="sin_voz", muda=True):
        self.settings = {"cintillo": cuando, "cintillo_vel": 400, "cintillo_letra": 22, "followup_s": 5, "voice": {}}
        self.voice_out = types.SimpleNamespace(muda=lambda: muda, speaking=False, busy=False, hush=lambda: None)
        self.voice_speaking = self.speaking_now = self.one_shot = False
        self.engine = types.SimpleNamespace(busy=False)
        self.routing, self.confirm_current, self._hud_mode, self._hud_warned = 0, None, "", False
        self.conversation_until = 0.0
        self.companion = gota.Companion(lambda ok: None, lambda: None)
        self.companion.follow = False
        self.hud = ondas.Hud()
        self.hud.cintillo.on_change = self._hud_sync
        self.companion.desvio = self._al_cintillo  # what aura_app._start_visuals hooks
        self._cintillo_estilo()

    def _in_conversation(self):
        return False


for n in ("_cintillo", "_cintillo_vivo", "_cintillo_estilo", "_al_cintillo", "_sin_sonar", "_callar", "_hud", "_hud_sync"):
    setattr(App, n, getattr(gui.App, n))

a = App()
c = a.hud.cintillo
check("the Qt HUD carries the ticker", isinstance(c, cintillo.Cintillo) and a._cintillo() is c)
check("no window until there is something to read", c.win is None)
check("no voice: it passes, no box", a._al_cintillo("Abrí la carpeta Descargas y"))
run(0.35)
x0 = c.x
check("it comes in from the right", c.w * 0.5 < x0 < c.w, (x0, c.w))
check("and her wave is there with it", a._hud_mode == "speaking")
check("it is being read: words still to come", c.leyendo)
run(0.4)
v = (x0 - c.x) / 0.4
check("right to left, at the chosen speed", 300 < v < 480, v)
area, y = a.hud._below()
check("under the wave, centred on its screen",
      c.win.y() == int(y) and abs((c.win.x() + c.w / 2) - (area.x() + area.width() / 2)) < 3
      and y >= area.y() + ondas.TOP_GAP + 2 * ondas.AMP_MAX, (c.win.geometry(), area, y))
check("a floating layer that never takes the focus", c.win.isVisible()
      and c.win.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
      and bool(c.win.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
      and bool(c.win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
foto(c, "1_entra")
a._al_cintillo("Abrí la carpeta Descargas y ordené los archivos por fecha, los más nuevos primero.")
run(0.1)
n = len(c.pieces)
before = c.x
a._sin_sonar("ordené los archivos por fecha, los más nuevos primero.")
run(0.9)
check("an answer that streams in is not repeated, nor restarted", len(c.pieces) <= n and c.x < before
      and c.text.startswith("Abrí la carpeta Descargas y ordené"), (n, len(c.pieces), c.text))
foto(c, "2_pasa")
end0, t0 = c.x + c.tail, time.monotonic()  # where the last word ends (pieces that passed do not change it)
a._sin_sonar("La descarga terminó.")
run(0.1)
grown = c.x + c.tail - end0 + c.speed * (time.monotonic() - t0)
check("something else she adds waits its turn behind", 200 < grown < 420 and c.text == "La descarga terminó.",
      (grown, c.text))
c.turno()
a._al_cintillo("Son las tres.")
run(0.1)
check("he spoke: the new answer replaces it", len(c.pieces) == 1 and c.x > c.w * 0.7, (len(c.pieces), c.x))
end = time.monotonic() + 8
while c.active and time.monotonic() < end:
    run(0.05)
run(0.6)
check("it passed whole: gone, and the wave too", not c.win.isVisible() and a._hud_mode == "idle"
      and not c.timer.isActive(), (c.win.isVisible(), a._hud_mode, c.timer.isActive()))
a._al_cintillo("Un texto que mando callar mientras pasa.")
run(0.3)
a._callar()
run(0.5)
check("told to be quiet: gone at once", not c.win.isVisible())
a._al_cintillo("Algo que pasa.")
run(0.2)
a.hud.hide_now()
run(0.5)
check("the HUD hidden at once takes the ticker with it", not c.win.isVisible())
long = "Encontré doce archivos. " * 90
a._al_cintillo(long)
run(0.2)
check("a very long answer is whole", c.text == " ".join(long.split()) and len(c.pieces) > 5, (len(c.pieces),))
check("drawn in pieces once, each narrower than a picture may be", all(pw < 8000 for _pm, pw in c.pieces))
t0, w0 = time.process_time(), time.monotonic()
run(3)
cpu = (time.process_time() - t0) / (time.monotonic() - w0)
print(f"     cpu while it passes: {cpu:.0%} of one core")
check("cheap to draw", cpu < 0.45, cpu)
foto(c, "3_larga")
a._callar()
run(0.5)

# the Drop hands her words to the ticker (companion.desvio), or keeps its box
a.companion.say("Abrí la carpeta.")
run(0.1)
check("the Drop gives her words to the ticker: no box", a.companion.bubble is None and a._cintillo_vivo())
a._callar()
run(0.5)
b = App(muda=False)
b.companion.say("Hola.")
check("with voice: the Drop's box as always", b.companion.bubble is not None and not b._cintillo_vivo())
b._sin_sonar("Esta frase no llegó a sonar.")
run(0.2)
check("a sentence whose voice failed is read, and its box goes", b._cintillo_vivo() and b.companion.bubble is None)
b._callar()
check("always: passes with voice too", App("siempre", False)._al_cintillo("Hola."))
d = App("nunca", True)
d._sin_sonar("Hola.")
run(0.1)
check("never: the box", not d._al_cintillo("Hola.") and not d._cintillo_vivo())

# his time to answer without «Artemis» counts from the last word (aura_app._tick reads hud.cintillo.leyendo)
src = Path(gui.__file__).read_text(encoding="utf-8")
check("the app keeps the window open while words are still coming in",
      "self.hud.cintillo.leyendo" in src and "self.companion.desvio = self._al_cintillo" in src)
e = App()
e.settings["cintillo_vel"] = 60
e._cintillo_estilo()
e._al_cintillo("Una respuesta bastante larga para que tarde en entrar entera desde la derecha de la pantalla.")
run(0.3)
check("slow text: still being read", e.hud.cintillo.leyendo and e._cintillo_vivo())
e._callar()
run(0.5)
check("hushed: nothing left to read", not e.hud.cintillo.leyendo)

shown = []
v = tts.Speaker({}, {"voice": {"enabled": False}}, lambda on: None)
v.on_silent = shown.append
v.say("Sin voz.", append=True)
check("voice switched off: the sentence is handed over", shown == ["Sin voz."] and v.muda(), shown)
print("FAILS", fails)
sys.exit(bool(fails))
