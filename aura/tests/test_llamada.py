"""In a call (another app records a real microphone): who has the mic, Artemis's own streams and speaker monitors
left out; the router is told; «Ahora, …» is not her name then."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import llamada  # noqa: E402
import router  # noqa: E402

SRCS = [{"index": 50, "name": "alsa_output.pci.analog-stereo.monitor", "properties": {"device.class": "monitor"}},
        {"index": 52, "name": "alsa_input.usb-Generic_USB_Audio", "properties": {"device.class": "sound"}},
        {"index": 8297, "name": "aura_mic", "properties": {}}]


def out(src, pid, app, binary="", corked=False):
    return {"source": src, "corked": corked, "properties": {"application.process.id": str(pid) if pid else None,
                                                             "application.name": app, "application.process.binary": binary}}


def data(outs):
    return json.dumps(outs) + "\n\x00\n" + json.dumps(SRCS)


def test_who_has_the_mic():
    own = {100, 101}
    assert llamada.leer(own, data([out(52, 500, "Brave input", "brave"), out(52, 500, "Brave input", "brave")])) == ("Brave",)
    assert llamada.leer(own, data([out(52, 101, "aura-oido")])) == ()  # Artemis's own ear
    assert llamada.leer(own, data([out(52, 0, None)])) == ()  # the sound server's echo canceller
    assert llamada.leer(own, data([out(50, 600, "OBS")])) == ()  # recording the speakers is not a call
    assert llamada.leer(own, data([out(8297, 700, "pacat")])) == ()  # Artemis's virtual mic
    assert llamada.leer(own, data([out(52, 500, "Zoom", corked=True)])) == ()  # paused stream
    assert llamada.leer(own, data([out(52, 500, "Brave input"), out(52, 900, "OBS")])) == ("Brave", "OBS")
    assert llamada.leer(own, "basura\n\x00\n[]") == ()


def test_router_is_told():
    u = router.build_user("cliquean en iniciar grabación", {"llamada": "Brave"})
    assert "llamada" in u and "Brave" in u, u
    assert "llamada (el micrófono" not in router.build_user("hola", {})


def test_gui_wiring():
    src = (Path(__file__).resolve().parents[1] / "aura_app.py").read_text()
    assert "not llamada.en_llamada() and (voice.calls_aura(text)" in src
    assert '"llamada": ", ".join(llamada.en_llamada())' in src
    assert 'if ctx.get("llamada") and source == "voice" and (why != "named" or mencion)' in src


def test_mention_is_not_a_call():
    import aura_app as g
    assert g._solo_mencion("Primero, Zevas, que te ayude con las ideas. Luego, lo de la aura.") is False  # last words
    assert g._solo_mencion("Luego lo de la aura y después lo de las ventas") is True
    assert g._solo_mencion("Artemis, abre OBS") is False
    assert g._solo_mencion("abre OBS, Artemis") is False
    assert g._solo_mencion("abre OBS") is False


def test_quiet_until_named():
    import types
    import aura_app as g
    a = g.App.__new__(g.App)
    said = []
    a.voice_out = types.SimpleNamespace(say=lambda t, **k: said.append(t))
    a.tts_v2, a._feed_soon = True, lambda: None
    g.sev = lambda *x, **k: None
    g.memory = None
    a._muda = True
    a._say("Ya estoy en el curso.")
    assert said == [], said
    a._muda = False
    a._say("Ya estoy en el curso.")
    assert said == ["Ya estoy en el curso."], said


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except Exception as exc:  # noqa: BLE001
                fails += 1
                print("FAIL", name, repr(exc))
    sys.exit(1 if fails else 0)
