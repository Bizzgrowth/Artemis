"""The live dictation (dictado.py) and the ear with it: his words come while he talks, the whole text when he stops, in order;
what is not for her stops leaving the PC; without the browser, or if it fails, the ear of always. The browser is a fake that
speaks the page's protocol; the voice is synthetic. No network.

Run: .venv/bin/python aura/tests/test_dictado.py"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
MAL = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {str(extra)[:900]}"), flush=True)
    ok or MAL.append(name)


def navegador_falso():
    """Its «recognition»: a word for each half second of sound it gets. FALSO: what else it does."""
    base, como = sys.argv[-1].rsplit("/", 1)[0], os.environ.get("FALSO", "")
    palabras, n, us = os.environ.get("PALABRAS", "aura abre la carpeta de descargas y luego la de fotos").split(), [0], {}
    diario = os.environ["DIARIO"]

    def di(**o):
        n[0] += 1
        urllib.request.urlopen(urllib.request.Request(f"{base}/ev", json.dumps({**o, "n": n[0]}).encode()))
    r = urllib.request.urlopen(f"{base}/audio")
    di(listo=1)
    k = ""
    for l in r:
        l = l.decode().strip()
        if l.startswith("event:"):
            k = l[7:]
        if not l.startswith("data:"):
            continue
        m = json.loads(l[6:])
        with open(diario, "a") as fh:
            fh.write(json.dumps([time.time(), k, m["u"], len(m.get("b", ""))]) + "\n")
        if k == "empieza":
            us[m["u"]] = 0
            if como == "mal":
                di(u=m["u"], mal="network")
        elif k == "pcm" and como != "mal":
            us[m["u"]] += len(m["b"]) * 3 // 4
            q = min(len(palabras), us[m["u"]] // 16000)
            if q:
                di(u=m["u"], f="", i=" ".join(palabras[:q]))
        elif k == "fin":
            q = min(len(palabras), us[m["u"]] // 16000)
            di(u=m["u"], f=" ".join(palabras[:q]), i="")
            di(u=m["u"], fin=1)


def oido(frases, orden, env, pausa=1.9):
    """The real ear on a synthetic voice -> its events."""
    import tts
    pcm = b"\0" * 32000 * 6  # the browser needs a moment
    for f in frases:
        x = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-", "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
                           input=tts._Espeak.render(f), capture_output=True, check=True).stdout
        pcm += x + b"\0" * (int(16000 * pausa) * 2)
    t = tempfile.mktemp(suffix=".wav")
    with wave.open(t, "wb") as o:
        o.setnchannels(1), o.setsampwidth(2), o.setframerate(16000), o.writeframes(pcm + b"\0" * 32000 * 2)
    e = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
    p = subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "oido", "file:" + t], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, env={**e, "AURA_EAR_ABIERTO": "1", **env})
    p.stdin.write(json.dumps(orden) + "\n"), p.stdin.flush()
    evs = [(time.time(), json.loads(l)) for l in p.stdout]
    os.unlink(t)
    return [(a, m) for a, m in evs if "level" not in m]


def oido_real():
    """The ear itself, with a local model that hears nothing useful and takes its time."""
    sys.path.insert(0, os.path.join(HERE, ".."))
    import stt_models
    import ear_worker as ew
    ew.save_utterance = lambda *a: None

    def modelo(_l):
        def stt(pcm):
            time.sleep(0.8)
            return "texto local."
        return stt
    stt_models.ear_model = modelo
    sys.argv = ["ear", sys.argv[2]]
    ew.main()


def main():
    import dictado as d
    j = d.junta
    check("pieces are joined without repeating the seam", j("abre la carpeta", "la carpeta de fotos") == "abre la carpeta de fotos", j("abre la carpeta", "la carpeta de fotos"))
    check("... a full stop in the middle of a sentence is taken back", j("quiero que.", "abras Brave") == "quiero que abras Brave" and j("Ya está.", "Abre Brave") == "Ya está. Abre Brave")
    check("... and nothing is lost with an empty one", j("", "a") == "a" and j("a", "") == "a" and j("no", "no quiero") == "no no quiero")
    os.environ["LANG"] = "es_CO.UTF-8"
    [os.environ.pop(k, None) for k in ("LC_ALL", "LC_MESSAGES")]
    check("the PC's own variant of his language first", d.idiomas("es")[0] == "es-CO" and d.idiomas("en")[0] == "en-US" and d.idiomas("fr")[0] == "fr-FR", d.idiomas("es"))

    yo = tempfile.mktemp(suffix=".cmd" if os.name == "nt" else ".sh")
    diario = tempfile.mktemp()
    with open(yo, "w") as fh:
        if os.name == "nt":  # the fake browser as Windows starts one: a .cmd that runs this file
            fh.write(f'@"{sys.executable}" "{os.path.abspath(__file__)}" navegador %*\n')
        else:
            fh.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.abspath(__file__)}" navegador "$@"\n')
    os.chmod(yo, 0o755)
    os.environ.update(AURA_DICTADO_NAVEGADOR=yo, DIARIO=diario, XDG_CACHE_HOME=tempfile.mkdtemp())
    vistos = []
    x = d.Dictado(["es-CO"], lambda u, t: vistos.append(t))
    x.arranca()
    end = time.time() + 10
    while not x.ok and time.time() < end:
        time.sleep(0.02)
    check("the page answers and it is ready", x.ok)
    port = next(int(a.split(":")[2].split("/")[0]) for a in x.proc.args if a.startswith("http://"))
    mal = []
    for r in ("/pagina", "/audio", "/x/audio", "/x/pagina"):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}{r}", timeout=3)
        except urllib.error.HTTPError as exc:
            mal.append(exc.code)
    check("nobody without the key hears him", mal == [404] * 4, mal)
    x.empieza(1)
    [x.oye(1, b"\1\0" * 512) for _ in range(94)]
    f = x.fin(1)
    check("words while he talks, the whole text at the end", f.wait(3) == "aura abre la carpeta de descargas" and vistos and vistos[0] == "aura", (f.wait(0), vistos[:3]))
    x.empieza(2)
    [x.oye(2, b"\1\0" * 512, voz=False) for _ in range(94)]  # 3 s of silence handed over at once: late, so skipped
    check("late: silences are skipped to catch up", x.turnos[2]["dado"] < 0.6, x.turnos[2]["dado"])
    x.tira(2)
    x.oye(2, b"\1\0" * 5120)
    check("what is dropped is dropped", x.texto(2) == "" and x.fin(2).wait(1) == "")
    x.proc.kill()
    end = time.time() + 12
    time.sleep(0.6)
    caido = not x.ok
    while not x.ok and time.time() < end:
        time.sleep(0.05)
    check("the browser dies: it knows, and starts it again", caido and x.ok)
    x.cierra()

    import tts
    if not tts._Espeak._init():  # the synthetic voice of the ear's part
        print("sin espeak-ng: la parte del oído (voz sintética) solo corre en Linux")
        print("FAILS:", len(MAL))
        os.unlink(yo)
        sys.exit(bool(MAL))
    F = ["Artemis, abre la carpeta de descargas y luego la de fotos."]
    G = ["Mañana vamos todos a comer pescado a la playa con los primos de Marta y su hermana.", "Artemis abre la carpeta."]
    casos = {"hablando": (F, {"engaged": True}, {"AURA_DICTADO": "conversacion"}), "apagado": (F, {"engaged": True}, {"AURA_DICTADO": "no"}),
             "mal": (F, {"engaged": True}, {"AURA_DICTADO": "conversacion", "FALSO": "mal"}), "sin": (F, {"engaged": True}, {"AURA_DICTADO": "conversacion", "AURA_DICTADO_NAVEGADOR": "/no/existe"}),
             "ajeno": (G[:1], {}, {"AURA_DICTADO": "conversacion", "PALABRAS": "mañana vamos todos a comer pescado a la playa con los primos de Marta y su hermana"}),
             "dos": (F + G[1:], {"engaged": True}, {"AURA_DICTADO": "conversacion"})}
    R, D = {}, {}

    def corre(k):
        fr, o, env = casos[k]
        D[k] = tempfile.mktemp()
        R[k] = oido(fr, o, {**env, "DIARIO": D[k], "XDG_CACHE_HOME": tempfile.mkdtemp()})
    ts = [threading.Thread(target=corre, args=(k,)) for k in casos]
    [t.start() for t in ts]
    [t.join() for t in ts]
    textos = {k: [m for _a, m in v if "text" in m] for k, v in R.items()}
    v = R["hablando"]
    vivos = [(a, m) for a, m in v if m.get("live")]
    hab = next(a for a, m in v if m.get("speech") is True)
    calla = next((a for a, m in v if m.get("speech") is False), 0)
    fin = next((a for a, m in v if "text" in m), 9e9)
    check("the ear: his words show while he talks", len(vivos) >= 4 and vivos[0][0] - hab < 1.5, (len(vivos), v[:4]))
    check("... and the text is there as soon as the turn closes", len(textos["hablando"]) == 1 and textos["hablando"][0]["stt"] == "dictado" and fin - calla < 0.7 and "descargas" in textos["hablando"][0]["text"], (fin - calla, textos["hablando"]))
    for k, q in (("apagado", "turned off"), ("mal", "it fails"), ("sin", "a PC without it")):
        check(f"{q}: the ear of always", [m["stt"] for m in textos[k]] == ["local"], R[k][-4:])
    dado = [json.loads(l) for l in open(D["ajeno"])] if os.path.exists(D["ajeno"]) else []
    s = sum(x[3] for x in dado if x[1] == "pcm") * 3 / 4 / 32000
    check("people talking among themselves: it stops leaving the PC", 0 < s < 4.2 and any(x[1] == "tira" for x in dado), (s, dado[-2:]))
    check("two in a row come out in order, one text each", len(textos["dos"]) == 2 and all(m["stt"] == "dictado" for m in textos["dos"]), textos["dos"])
    check("off, nothing was ever sent", not os.path.exists(D["apagado"]))
    print("FAILS:", len(MAL))
    os.unlink(yo)
    sys.exit(bool(MAL))


if __name__ == "__main__":
    {"navegador": navegador_falso, "oido": oido_real}.get(sys.argv[1] if len(sys.argv) > 1 else "", main)()
