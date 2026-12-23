"""What sounds on Windows, and quieting only that: the real WASAPI sessions of sound processes this test starts.

    .venv\\Scripts\\python.exe aura\\tests\\test_sonido_windows.py

Two throwaway processes play a quiet tone each (winsound, in a loop) under a name of their own (their session's display
name). Then a test-owned Microsoft Edge (headless, throwaway profile, Artemis's extension; the setup of
test_navegador_windows.py, with sound) plays a quiet tone in two tabs: tabs are paused / silenced one by one through
the extension, never through the browser's whole session. They are started through the shell so they are not Artemis's own (her voice's player is her child: left out).
Every action goes through the real tool (`media`, as the model calls it) and the real system calls, with guards: a change
to any session that is not one of these two processes, a media-session command, a media key or the general volume
fails the test instead of happening. The user's own sessions are only read (compared before and after). The two
tones' own volume and mute are put back as they were (Windows remembers them per program) and the processes are
killed at the end. On Linux it skips (there: test_sonido.py)."""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
sys.path.insert(0, str(AURA))
if sys.platform != "win32":
    print("SKIP: solo Windows (Linux: test_sonido.py)")
    sys.exit(0)
TMP = Path(tempfile.mkdtemp(prefix="aura-sonidowin-"))
atexit.register(shutil.rmtree, TMP, True)
os.environ.setdefault("AURA_DB", str(TMP / "aura.db"))
os.environ.setdefault("AURA_BROWSER_DIR", str(TMP / "run"))  # no browser of his: only the tones are acted on
(TMP / "run").mkdir(exist_ok=True)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
FAILS: list[str] = []

TONE = r'''
import math, os, struct, sys, time, wave, winsound
sys.path.insert(0, sys.argv[4])
secs, name, freq = float(sys.argv[1]), sys.argv[2], float(sys.argv[3])
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"tono-{os.getpid()}.wav")
rate = 16000
with wave.open(p, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
    w.writeframes(b"".join(struct.pack("<h", int(500 * math.sin(2 * math.pi * freq * i / rate))) for i in range(rate)))
winsound.PlaySound(p, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
import sonido_win
for _ in range(50):  # its own session, by its own name (only this process's)
    got = []
    sonido_win._SON.call(lambda: sonido_win._cada(lambda c, s, pid, st: pid == os.getpid() and (c.SetDisplayName(name, None), got.append(1))))
    if got:
        break
    time.sleep(0.1)
time.sleep(secs)
'''


def check(name: str, ok, detail="") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {str(detail)[:600]}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)
    return bool(ok)


import desktop  # noqa: E402
import sonido  # noqa: E402
import sonido_win as sw  # noqa: E402
import system_tools as st  # noqa: E402

MINE: dict[int, str] = {}  # pid -> name, the test's own tones
TOUCHED: list = []
_cambiar = sw.cambiar_so
_player_call = sw.player_call


def guarded_cambiar(sid, op, val=""):
    pid = next((f["pid"] for f in sw.flujos_so() or [] if f["id"] == sid), 0)
    if pid not in MINE:
        TOUCHED.append((sid, op, val))
        raise AssertionError(f"la prueba iba a tocar un sonido que no es suyo: {sid}")
    return _cambiar(sid, op, val)


def refuse(what):
    def f(*a, **k):
        TOUCHED.append((what, a))
        return False
    return f


sw.cambiar_so = sonido.cambiar_so = guarded_cambiar
sw.player_call = refuse("player_call")
st.media_key = refuse("media_key")
st.volume_set = refuse("volume_set")

tone_py = TMP / "tono.py"
tone_py.write_text(TONE, encoding="utf-8")
STAMP = str(os.getpid())
NAMES = {"A": f"Artemis prueba Alfa {STAMP}", "B": f"Artemis prueba Bravo {STAMP}"}
procs: list[int] = []
before_vol: dict[int, tuple] = {}


def start(name: str, freq: float) -> int:
    # through the shell: the tone is not a child of this test (as an app he opened himself)
    subprocess.Popen(["cmd", "/c", "start", "", "/b", sys.executable, str(tone_py), "90", name, str(freq), str(AURA)],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
    end = time.monotonic() + 15
    while time.monotonic() < end:
        hit = next((f for f in sw.flujos_so() or [] if f["app"] == name), None)
        if hit:
            MINE[hit["pid"]] = name
            procs.append(hit["pid"])
            before_vol[hit["pid"]] = (hit["vol"], hit["mudo"])
            return hit["pid"]
        time.sleep(0.2)
    return 0


def mine_state() -> dict:
    return {MINE[f["pid"]]: (f["vol"], f["mudo"]) for f in sw.flujos_so() or [] if f["pid"] in MINE}


def others() -> dict:
    return {f["id"]: (f["vol"], f["mudo"]) for f in sw.flujos_so() or [] if f["pid"] not in MINE}


def media(**a) -> dict:
    return desktop.run("media", a)


def cleanup():
    for pid, (vol, mudo) in before_vol.items():
        for f in sw.flujos_so() or []:
            if f["pid"] == pid:
                _cambiar(f["id"], "volume", f"{vol}%")
                _cambiar(f["id"], "mute" if mudo else "unmute")
    for pid in procs:
        ch = sw.cadena(pid)
        for p in ([ch[1]] if len(ch) > 1 and "python" in st.proc_name(ch[1]).lower() else []) + [pid]:
            subprocess.run(["taskkill", "/PID", str(p), "/T", "/F"], capture_output=True, creationflags=0x08000000)


atexit.register(cleanup)


def main():
    theirs = others()
    a = start(NAMES["A"], 220)
    b = start(NAMES["B"], 330)
    if not check("dos tonos de prueba con sesión propia", a and b, (a, b)):
        return
    fa = next(f for f in sw.flujos_so() if f["pid"] == a)
    check("su sesión: proceso, nombre, abierta, con volumen", fa["app"] == NAMES["A"] and not fa["parado"] and fa["vol"] > 0, fa)
    check("suena de verdad (medidor de la sesión)", sw.pasa_sonido(fa["id"]) is True)
    check("no es de Artemis (lo abrió el shell)", not sw.suyo(fa))
    me = {"id": "x", "pid": os.getpid(), "app": "x"}
    check("su propio proceso sí es de Artemis", sw.suyo(me))

    r = media(accion="estado")
    check("media estado: los dos suenan, por su nombre", r["ok"] and NAMES["A"] in r["text"] and NAMES["B"] in r["text"]
          and r["text"].startswith("Suena"), r["text"])

    r = media(accion="mute", que=NAMES["A"])
    s = mine_state()
    check("mute que=A: solo A", r["ok"] and s[NAMES["A"]][1] and not s[NAMES["B"]][1], (r, s))
    r = media(accion="estado")
    check("... y estado lo dice silenciada", "silenciada" in r["text"] and NAMES["A"] in r["text"].split("Sin sonar")[-1], r["text"])
    r = media(accion="unmute", que=NAMES["A"])
    check("unmute que=A", r["ok"] and not mine_state()[NAMES["A"]][1], r)

    r = media(accion="volume", que=NAMES["B"], valor="30")
    check("volume que=B valor=30: solo B", r["ok"] and mine_state()[NAMES["B"]][0] == 30 and mine_state()[NAMES["A"]][0] == before_vol[a][0], (r, mine_state()))
    r = media(accion="volume", que=NAMES["B"], valor="+10")
    check("volume +10 desde donde estaba", r["ok"] and mine_state()[NAMES["B"]][0] == 40, (r, mine_state()))
    media(accion="volume", que=NAMES["B"], valor=str(before_vol[b][0]))

    r = media(accion="pause", que=NAMES["A"])
    check("pause de una app sin mando: la silencia, y lo dice", r["ok"] and mine_state()[NAMES["A"]][1] and "mando de pausa" in r["text"], r)
    r = media(accion="play", que=NAMES["A"])
    check("play le devuelve el sonido", r["ok"] and not mine_state()[NAMES["A"]][1], (r, mine_state()))

    # «the others», «all but X»: with only the two tones in view (his own sounds stay out of reach)
    real = sonido.mirar

    def solo_mios(delante=""):
        def m():
            x = real()
            x["fuentes"] = [dict(f, delante=f["app"] == delante) for f in x["fuentes"] if f.get("pid") in MINE]
            return x
        return m
    try:
        sonido.mirar = solo_mios()
        r = media(accion="mute", que=f"-{NAMES['A']}")
        s = mine_state()
        check("todo menos A: solo B", r["ok"] and s[NAMES["B"]][1] and not s[NAMES["A"]][1], (r, s))
        r = media(accion="unmute", que="todo")
        check("unmute todo", r["ok"] and not any(v[1] for v in mine_state().values()), (r, mine_state()))
        r = media(accion="mute", que=f"todo -{NAMES['A']} -{NAMES['B']}")
        check("varias excepciones que lo dejan todo: nada tocado", not any(v[1] for v in mine_state().values()), (r, mine_state()))
        sonido.mirar = solo_mios(delante=NAMES["B"])
        r = media(accion="mute", que="otras")
        s = mine_state()
        check("las otras (no la que tiene delante)", r["ok"] and s[NAMES["A"]][1] and not s[NAMES["B"]][1], (r, s))
        r = media(accion="unmute")
        check("unmute sin nombre: lo que ella silenció", r["ok"] and not any(v[1] for v in mine_state().values()), (r, mine_state()))
        r = media(accion="mute", que="actual")
        s = mine_state()
        check("la que tiene delante", r["ok"] and s[NAMES["B"]][1] and not s[NAMES["A"]][1], (r, s))
        media(accion="unmute", que="todo")
    finally:
        sonido.mirar = real

    check("los sonidos del usuario, intactos", others() == {k: v for k, v in theirs.items() if k in others()}, (theirs, others()))
    check("ni reproductores, ni teclas, ni volumen general tocados", not TOUCHED, TOUCHED)
    check("player list (sesiones de medios) se lee sin error", isinstance(sw.players(), list))
    check("spec de media igual que Linux (que=)", "que" in desktop.SPEC_BY_NAME["media"]["parameters"]["properties"]
          if hasattr(desktop, "SPEC_BY_NAME") else any(s["function"]["name"] == "media" and "que" in s["function"]["parameters"]["properties"]
                                                         for s in desktop.specs()))


def tone_wav(freq: float, secs: int = 30, rate: int = 16000) -> bytes:
    import io
    import math
    import struct
    import wave
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(400 * math.sin(2 * math.pi * freq * i / rate))) for i in range(rate * secs)))
    return b.getvalue()


def pestanas():
    """Tabs of a test-owned Edge that sound: each one alone, by the extension."""
    import threading
    import types
    sys.path.insert(0, str(HERE))
    import test_navegador_windows as T
    if not T.edge_exe():
        print("[SKIP] pestañas: Microsoft Edge no está instalado")
        return
    T.PAGES["uno.html"] = T.HEAD % "Pista uno" + '<audio src="/t1.wav" loop autoplay controls></audio></body></html>'
    T.PAGES["dos.html"] = T.HEAD % "Pista dos" + '<audio src="/t2.wav" loop autoplay controls></audio></body></html>'
    wavs = {"t1.wav": tone_wav(220), "t2.wav": tone_wav(330)}
    get = T.Site.do_GET

    def do_get(self):
        k = self.path.lstrip("/")
        return self.reply(wavs[k], "audio/wav") if k in wavs else get(self)
    T.Site.do_GET = do_get
    real = subprocess  # the same browser as that test, but with sound
    T.subprocess = types.SimpleNamespace(**{k: getattr(real, k) for k in dir(real) if not k.startswith("__")})
    T.subprocess.Popen = lambda argv, **k: real.Popen([x for x in argv if x != "--mute-audio"], **k)
    srv = T.Server(("127.0.0.1", 0), T.Site)
    T.PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from relevo import Relay
    relay = Relay([sys.executable, "-E", "-s", str(AURA / "browser_host.py"), "chrome-extension://prueba/"], {**os.environ})
    import browser_build
    ext = browser_build.build(T.TMP / "dist", relay=relay.url)["chromium"]
    br = T.Browser(ext, False)
    import aura_browser as ab
    T.ab = ab
    hosts = ab.hosts
    # through the test relay the host's parent is this test, not the browser: say which browser it is, as in real use
    ab.hosts = lambda fresh=False: [dict(h, pid=br.p.pid) for h in hosts(fresh)]
    try:
        t0 = time.monotonic()
        while time.monotonic() - t0 < 40 and not ab.hosts(fresh=True):
            time.sleep(0.3)
        if not check("Edge de prueba conectado", ab.hosts()):
            return
        sock = ab.hosts()[0]["sock"]
        uno = T.tab_of(T.ok(accion="abrir", url=T.url("uno.html"), nueva="si")).split(":")[-1]
        dos = T.tab_of(T.ok(accion="abrir", url=T.url("dos.html"), nueva="si")).split(":")[-1]

        def tabs():
            return {str(t["id"]): t for t in ab.call("tabs", sock=sock).get("data") or []}

        def wait(pred, secs=6.0):
            end = time.monotonic() + secs
            while time.monotonic() < end:
                if pred(tabs()):
                    return True
                time.sleep(0.25)
            return False
        def hasta(fn, secs):
            end = time.monotonic() + secs
            while time.monotonic() < end and not fn():
                time.sleep(0.25)
            return fn()
        check("las dos pestañas suenan", wait(lambda t: t[uno]["audible"] and t[dos]["audible"]), tabs())
        edge = [f for f in sw.flujos_so() or [] if br.p.pid in sw.cadena(f["pid"])]
        check("el sonido de Edge es una sesión suya, unida al navegador", edge, sw.flujos_so())
        theirs = others()
        r = media(accion="estado")
        check("media estado: las dos pestañas, no «app Edge» aparte", "«Pista uno» de Edge" in r["text"] and "«Pista dos» de Edge" in r["text"]
              and "app Microsoft Edge" not in r["text"], r["text"])
        r = media(accion="pause", que="Pista uno")
        check("pause que=Pista uno: solo esa pestaña", r["ok"] and wait(lambda t: not t[uno]["audible"] and t[dos]["audible"]), (r, tabs()))
        r = media(accion="mute", que="Pista dos")
        check("mute que=Pista dos: la pestaña, no el navegador", r["ok"] and wait(lambda t: t[dos]["muted"]) and not any(f["mudo"] for f in sw.flujos_so() if f in edge or f["pid"] in [e["pid"] for e in edge]), (r, tabs()))
        r = media(accion="unmute", que="Pista dos")
        check("unmute que=Pista dos", r["ok"] and wait(lambda t: not t[dos]["muted"]), (r, tabs()))
        r = media(accion="play", que="Pista uno")
        check("play que=Pista uno", r["ok"] and wait(lambda t: t[uno]["audible"]), (r, tabs()))
        real_mirar = sonido.mirar

        def solo_edge():
            x = real_mirar()
            x["fuentes"] = [f for f in x["fuentes"] if f.get("pid") == br.p.pid]
            return x
        sonido.mirar = solo_edge  # what has no name acts on these tabs only, never on his sounds
        try:
            time.sleep(3.2)  # Chromium goes on saying «audible» a moment after a pause
            r = media(accion="pause")
            check("pause sin nombre: la pestaña a la vista, no la otra", r["ok"] and wait(lambda t: not t[dos]["audible"] and t[uno]["audible"]), (r, tabs()))
            r = media(accion="play")
            check("play sin nombre: la que ella pausó", r["ok"] and wait(lambda t: t[dos]["audible"]), (r, tabs()))
            r = media(accion="mute", que="-Pista dos")
            check("todo menos Pista dos", r["ok"] and wait(lambda t: t[uno]["muted"] and not t[dos]["muted"]), (r, tabs()))
            media(accion="unmute", que="todo")
        finally:
            sonido.mirar = real_mirar
        # the browser's own media session (the volume flyout's panel): read, joined to this browser, and its own
        # controls. With one tab sounding: the browser decides which of its players that panel drives.
        r = media(accion="pause", que="Pista dos")
        wait(lambda x: not x[dos]["audible"])
        time.sleep(1.0)
        ps = hasta(lambda: [x for x in sw.players() if x["title"] == "Pista uno" and x["status"] == "Playing"], 6) or []
        check("su sesión de medios se ve, unida a este navegador", ps and ps[0]["pid"] == br.p.pid, sw.players())
        same = [x for x in sw.players() if ps and x["bus"].split("#")[0] == ps[0]["bus"].split("#")[0]]
        if ps and len(same) == 1:  # only when no other program of his has a session under that same id
            ok = _player_call(ps[0]["bus"], "Pause")
            check("Pause por la sesión de medios: esa pestaña se calla", ok and wait(lambda x: not x[uno]["audible"]),
                  (ok, sw.players(), {k: (v["title"], v["audible"]) for k, v in tabs().items()}))
            check("... y la sesión dice en pausa", hasta(lambda: sw.player_status(ps[0]["bus"]) == "Paused", 4), sw.players())
            ok = _player_call(ps[0]["bus"], "Play")
            check("Play por la sesión de medios: vuelve a sonar", ok and wait(lambda x: x[uno]["audible"]), (ok, sw.players()))
        else:
            print("[SKIP] mando de la sesión de medios: hay otro programa con el mismo id de sesión")
        media(accion="play", que="Pista dos")
        check("las dos suenan otra vez", wait(lambda x: x[uno]["audible"] and x[dos]["audible"]), tabs())
        check("pestañas de vuelta como estaban", wait(lambda t: not t[uno]["muted"] and not t[dos]["muted"]), tabs())
        check("el sonido de Edge, sin tocar", not TOUCHED and all(not f["mudo"] for f in sw.flujos_so() if f["pid"] in [e["pid"] for e in edge]), TOUCHED)
        check("los sonidos del usuario, intactos (pestañas)", others() == {k: v for k, v in theirs.items() if k in others()}, (theirs, others()))
    finally:
        left = br.close()
        relay.close()
        srv.shutdown()
        check("el Edge de prueba se cerró del todo", not left, left)


try:
    main()
    pestanas()
finally:
    cleanup()
print(f"FAILS: {len(FAILS)}")
sys.exit(1 if FAILS else 0)
