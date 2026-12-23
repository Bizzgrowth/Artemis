"""«Read answers aloud» in Settings really silences her voice (it moved a key nothing read), and her diagnosis says the
same. Needs its own display: the real Settings window with a faked App."""
import os
import sys
if sys.platform == "win32":
    print("solo Linux (ventana GTK con su propia pantalla): en Windows lo prueba test_ajustes_qt_windows.py")
    sys.exit(0)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
sys.argv = [sys.argv[0]]
import ui_snapshots as U  # noqa: E402
import self_tools  # noqa: E402
import tts  # noqa: E402
from gi.repository import Gtk  # noqa: E402

mal = 0


def check(que, ok, ver=""):
    global mal
    mal += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {que}", "" if ok else ver)


def interruptor(w, texto):
    """The switch of the row that has this label."""
    if isinstance(w, Gtk.Box) and any(isinstance(x, Gtk.Switch) for x in w.get_children()):
        def textos(x):
            return [x.get_text()] if isinstance(x, Gtk.Label) else [t for h in x.get_children() for t in textos(h)] if isinstance(x, Gtk.Container) else []
        if texto in textos(w):
            return next(x for x in w.get_children() if isinstance(x, Gtk.Switch))
    for h in w.get_children() if isinstance(w, Gtk.Container) else []:
        r = interruptor(h, texto)
        if r is not None:
            return r
    return None


app = U.fake_app()
cortes = []
app.speaker = None
app.voice_out.hush = lambda: cortes.append(1)
app.pop = U.P.Popover(app)
app.open_settings()
s = interruptor(app.settings_win, U.G.textos.ui("Leer las respuestas en voz alta"))
v = tts.Speaker({}, app.settings, lambda on: None)
self_tools.SETTINGS = app.settings
check("on to begin with, and she speaks", s is not None and s.get_active() and v.enabled())
s.set_active(False)
check("off: she does not speak, and what was sounding stops", not v.enabled() and v.muda() and cortes == [1], (app.settings.get("voice"), cortes))
check("her diagnosis says he turned it off", "APAGADO por él" in self_tools._voice_status())
import cambios  # noqa: E402
import engine  # noqa: E402
engine.SIN_VOZ = v.por_que_muda
check("she knows it without looking, and her version", f"versión {cambios.RUNNING}, ahora sin voz (el usuario apagó" in engine.de_ella(), engine.de_ella())
s.set_active(True)
check("on again", v.enabled() and cortes == [1])
check("with a voice, nothing is said about it", engine.de_ella() == f"; tú: versión {cambios.RUNNING}", engine.de_ella())
v._quota.update(sin=402, until={v.cfg()[1]: 9e12})
check("out of credit: she knows why", "sin saldo en Gemini" in engine.de_ella(), engine.de_ella())
print(f"FAILS: {mal}")
sys.stdout.flush()
os._exit(bool(mal))
