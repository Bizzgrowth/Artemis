"""The ear never loses a real voice in silence: the local model gives nothing for several sentences in a row,
the cloud is out of credit, the local draft is late on a busy PC, or he talks while she is still starting.
The real ear loop with the real voice detector, on a synthetic voice; the two transcribers are fakes. No network.

Run: .venv/bin/python aura/tests/test_oido_rescate.py [case]      (all cases at once, in parallel, without one)
"""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (espeak y ffmpeg): se salta en Windows")
    _sys.exit(0)
import json
import os
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
CASES = ("trozos", "saldo", "lento", "reposo", "arranque", "tos", "solonube", "sinsaldo")  # the last two: a
# language with no local model (Japanese), the cloud working and out of credit


def voz(path: str, frases: list[str], antes: float = 0.6) -> None:
    sys.path.insert(0, os.path.join(HERE, ".."))
    import tts  # its built-in espeak library: a synthetic voice without any program

    pcm = b"\0" * int(antes * 16000) * 2
    for f in frases:
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-",
                            "-ar", "16000", "-ac", "1", "-f", "s16le", "-"], input=tts._Espeak.render(f),
                           capture_output=True, check=True)
        pcm += r.stdout + b"\0" * 2 * 9600
    pcm += b"\0" * 2 * 16000 * 4
    with wave.open(path, "wb") as o:
        o.setnchannels(1), o.setsampwidth(2), o.setframerate(16000)
        o.writeframes(pcm)


def caso(name: str) -> None:
    sys.path.insert(0, os.path.join(HERE, ".."))
    os.environ.pop("GEMINI_API_KEY", None)
    os.environ["AURA_EAR_ABIERTO"] = "1"
    solo = name in ("solonube", "sinsaldo")
    if solo:
        os.environ["AURA_LANGUAGES"] = "ja"
    con_nube = solo or name in ("saldo", "lento", "reposo")
    if con_nube:
        os.environ["GEMINI_API_KEY"] = "falsa"
    if name in ("lento", "saldo"):
        os.environ["AURA_STT_CLOUD"] = "always"
    import ear_worker as ew
    import stt_models
    evs, t0 = [], time.monotonic()
    ew.out = lambda o: evs.append((time.monotonic() - t0, o)) if "level" not in o else None
    ew.save_utterance = lambda *a: None
    ew.CloudSTT.warm = lambda self: None

    def modelo(_lang):
        if name == "arranque":
            time.sleep(3)

        n = [0]

        def stt(pcm):
            s = len(pcm) / 32000
            if name == "lento":
                time.sleep(1.6)
                return "abre la carpeta de descargas"
            if name in ("reposo", "tos"):
                return ""
            if name == "trozos":
                n[0] += 1  # each piece says something else: the pieces are joined, not said twice
                return "" if s > 4.8 else f"una orden {n[0]}."
            return "abre la carpeta de descargas"
        return None if solo else stt
    stt_models.ear_model = modelo
    if con_nube:
        class R:
            will_close = True
            status = 402 if name in ("saldo", "sinsaldo") else 200

            def read(self):
                time.sleep(0.25)
                return json.dumps({} if name in ("saldo", "sinsaldo") else {"candidates": [{"content": {"parts": [
                    {"text": "Artemis, abre la carpeta de descargas."}]}}]}).encode()

        class C:
            def request(self, *a): pass
            def getresponse(self): return R()
            def close(self): pass
        ew.CloudSTT._conn = lambda self: (C(), False)
    f = tempfile.mktemp(suffix=".wav")
    frases = {"trozos": ["Listo mira la página ahora mismo dale en el botón de desactivar y luego revisa la anterior que te dije esta mañana.", "Y luego revisa la siguiente."],
              "saldo": ["Abre la carpeta de descargas."]}.get(name, ["Artemis, abre la carpeta de descargas."])
    if name == "tos":
        with wave.open(f, "wb") as o:
            o.setnchannels(1), o.setsampwidth(2), o.setframerate(16000)
            import numpy as np
            x = np.zeros(16000 * 5)
            x[16000:20000] = np.random.default_rng(1).normal(0, 6000, 4000) * np.exp(-np.arange(4000) / 700)
            o.writeframes(x.astype("<i2").tobytes())
    else:
        voz(f, frases, antes=0.6)
    sys.argv = ["ear", "file:" + f]
    r, w = os.pipe()
    sys.stdin = os.fdopen(r)
    ew.main()
    time.sleep(1.0)
    os.unlink(f)
    textos = [o for _t, o in evs if "text" in o]
    dichos = " ".join(o["text"] for o in textos)
    fin = next((t for t, o in evs if o.get("speech") is False), 0)
    if name == "trozos":
        assert dichos.count("una orden") >= 3, evs
    elif name == "saldo":
        assert [o for _t, o in evs if "cloud_down" in o] == [{"cloud_down": "saldo"}], evs
        assert "descargas" in dichos and textos[0]["stt"] == "local", evs
    elif name == "lento":
        d = next(t for t, o in evs if "text" in o) - next(t for t, o in evs if o.get("speech") is True)
        assert "Artemis" in dichos and textos[0]["stt"] == "gemini", evs
        assert d < 4.6, (d, evs)  # ~2.6 s of voice + 1 s of pause: not + 2 s waiting for the local model
        print("  del inicio de la voz al texto:", round(d, 2))
    elif name == "reposo":
        assert "Artemis, abre" in dichos, evs
    elif name == "arranque":
        assert "descargas" in dichos and evs[0][1].get("ready") and evs[0][0] >= 3, evs
    elif name == "tos":
        assert not dichos, evs
    elif name == "solonube":
        assert "Artemis" in dichos and textos[0]["stt"] == "gemini" and textos[0]["local"] is None, evs
    elif name == "sinsaldo":
        assert {"cloud_down": "saldo", "only": True} in [o for _t, o in evs], evs
        assert not dichos and any("japonés" in o.get("error", "") for o in textos), evs
    os._exit(0) if print(f"[PASS] {name} (fin {fin:.1f} s)", flush=True) is None else None


if __name__ == "__main__":
    if len(sys.argv) > 1:
        caso(sys.argv[1])
    ps = [(c, subprocess.Popen([sys.executable, os.path.abspath(__file__), c], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)) for c in CASES]
    bad = 0
    for c, p in ps:
        o, _ = p.communicate(timeout=90)
        bad += p.returncode != 0
        print(o if p.returncode else "\n".join(x for x in o.splitlines() if x.startswith(("[PASS]", "  del"))) or o)
        if p.returncode:
            print("[FAIL]", c)
    sys.exit(1 if bad else 0)
