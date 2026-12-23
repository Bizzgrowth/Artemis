#!/usr/bin/python3
"""Her written answers pass from right to left under the wave, only when her voice will not sound (or always / never, as
he chose), whole, in order, and without the box next to the pointer. Private display; no API, no sound.
With a folder as argument it also leaves pictures there."""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (GTK): se salta en Windows")
    _sys.exit(0)
import os
import resource
import sys
import tempfile
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(AURA_DB=str(TMP / "aura.db"), XDG_CONFIG_HOME=str(TMP / "cfg"), XDG_DATA_HOME=str(TMP / "data"))
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("only on a private display")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

import cintillo  # noqa: E402
import aura_app as gui  # noqa: E402
import hud as hud_mod  # noqa: E402
import tts  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else None
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"), flush=True)


def run(s):
    end = time.monotonic() + s
    while time.monotonic() < end:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        time.sleep(0.002)


def foto(name):
    if OUT:
        root = Gdk.get_default_root_window()
        Gdk.pixbuf_get_from_window(root, 0, 0, root.get_width(), 220).savev(str(OUT / f"{name}.png"), "png", [], [])


g = cintillo.crecido
check("the same answer, longer", g("Hola, abrí", "Hola, abrí la carpeta.") == " la carpeta.")
check("the same answer again", g("Abrí la carpeta Descargas.", "Abrí la carpeta Descargas.") == "")
check("only its end changed", g("Abrí la carpeta Descargas…", "Abrí la carpeta Descargas y la ordené.") == " y la ordené.")
check("another answer", g("Abrí la carpeta Descargas.", "Son las tres.") is None)


class App:
    """The app's own methods on stand-ins."""

    def __init__(self, cuando="sin_voz", muda=True):
        self.settings = {"cintillo": cuando, "cintillo_vel": 400, "cintillo_letra": 22, "followup_s": 5, "voice": {}}
        self.voice_out = types.SimpleNamespace(muda=lambda: muda, speaking=False, busy=False, hush=lambda: None)
        self.voice_speaking = self.speaking_now = self.one_shot = False
        self.engine = types.SimpleNamespace(busy=False)
        self.routing, self.confirm_current, self._hud_mode, self._hud_warned = 0, None, "", False
        self.conversation_until = 0.0
        self.companion = types.SimpleNamespace(bubble="caja")
        self.hud = hud_mod.Hud()
        self.hud.cintillo.on_change = self._hud_sync
        self._cintillo_estilo()

    def _in_conversation(self):
        return False


for n in ("_cintillo", "_cintillo_vivo", "_cintillo_estilo", "_al_cintillo", "_sin_sonar", "_callar", "_hud", "_hud_sync"):
    setattr(App, n, getattr(gui.App, n))

a = App()
c = a.hud.cintillo
check("no window until there is something to read", c.win is None)
check("no voice: it passes, no box", a._al_cintillo("Abrí la carpeta Descargas y"))
run(0.35)
x0 = c.x
check("it comes in from the right", c.w * 0.5 < x0 < c.w, (x0, c.w))
check("and her wave is there with it", a._hud_mode == "speaking")
run(0.4)
v = (x0 - c.x) / 0.4
check("right to left, at the chosen speed", 300 < v < 480, v)
wx, wy = c.win.get_position()
hx, hy = a.hud.win.get_position()
check("under the wave, centred", wy >= hy + 60 and abs((wx + c.w / 2) - (hx + hud_mod.W / 2)) < 3, (hx, hy, wx, wy))
foto("1_entra")
a._al_cintillo("Abrí la carpeta Descargas y ordené los archivos por fecha, los más nuevos primero.")
run(0.1)
n = len(c.pieces)
before = c.x
a._sin_sonar("ordené los archivos por fecha, los más nuevos primero.")
run(0.9)
check("an answer that streams in is not repeated, nor restarted", len(c.pieces) == n and c.x < before, (n, len(c.pieces)))
foto("2_pasa")
a._sin_sonar("La descarga terminó.")
run(0.1)
check("something else she adds waits its turn behind", len(c.pieces) == n + 1 and c.text == "La descarga terminó.")
c.turno()
a._al_cintillo("Son las tres.")
run(0.1)
check("he spoke: the new answer replaces it", len(c.pieces) == 1 and c.x > c.w * 0.7, (len(c.pieces), c.x))
end = time.monotonic() + 8
while c.active and time.monotonic() < end:
    run(0.05)
run(0.6)
check("it passed whole: gone, and the wave too", not c.win.get_visible() and a._hud_mode == "idle" and c._tick_id == 0)
a._al_cintillo("Un texto que mando callar mientras pasa.")
run(0.3)
a._callar()
run(0.5)
check("told to be quiet: gone at once", not c.win.get_visible())
long = "Encontré doce archivos. " * 90
a._al_cintillo(long)
run(0.2)
check("a very long answer is whole", abs(len(" ".join(long.split())) * c.tail / c.tail - len(c.text)) < 1 and len(c.pieces) > 5)
t0, w0 = resource.getrusage(resource.RUSAGE_SELF).ru_utime, time.monotonic()
run(3)
cpu = (resource.getrusage(resource.RUSAGE_SELF).ru_utime - t0) / (time.monotonic() - w0)
print(f"     cpu while it passes (with the wave): {cpu:.0%} of one core")
check("cheap to draw", cpu < 0.45, cpu)
foto("3_larga")
a._callar()
run(0.5)

b = App(muda=False)
check("with voice: the box as always", not b._al_cintillo("Hola.") and not b._cintillo_vivo())
b._sin_sonar("Esta frase no llegó a sonar.")
run(0.2)
check("a sentence whose voice failed is read, and its box goes", b._cintillo_vivo() and b.companion.bubble is None)
check("always: passes with voice too", App("siempre", False)._al_cintillo("Hola."))
d = App("nunca", True)
d._sin_sonar("Hola.")
run(0.1)
check("never: the box", not d._al_cintillo("Hola.") and not d._cintillo_vivo())

shown = []
v = tts.Speaker({}, {"voice": {"enabled": False}}, lambda on: None)
v.on_silent = shown.append
v.say("Sin voz.", append=True)
check("voice switched off: the sentence is handed over", shown == ["Sin voz."] and v.muda(), shown)
v2 = tts.Speaker({"GEMINI_API_KEY": "x"}, {"voice": {"enabled": True, "provider": "gemini"}}, lambda on: None)
v2._quota_ok = lambda m: False
check("no quota left in any model: she knows she is mute", v2.muda())
v2._quota_ok = lambda m: "lite" in m
check("one model left: she is not", not v2.muda())
v2.on_silent = shown.append
v2._set = lambda on: None


class Roto:
    pcm, text = None, "Se cayó la red."
    fetch = types.SimpleNamespace(chunks=lambda alive: (_ for _ in ()).throw(OSError("sin red")))


v2._play_item(Roto(), v2.gen)
check("the network fails: that sentence is handed over", shown[-1] == "Se cayó la red.", shown)
print("FAILS", fails)
sys.exit(bool(fails))
