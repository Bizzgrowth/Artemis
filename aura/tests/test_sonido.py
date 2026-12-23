#!/usr/bin/python3
"""What sounds, where, and quieting only that; images and videos of a page saved for real.

    /usr/bin/python3 aura/tests/test_sonido.py                 # the logic alone: no browser, no sound
    aura/tests/aislado.sh 3 env AURA_TEST_ONLY=brave /usr/bin/python3 aura/tests/test_sonido.py
AURA_TEST_ONLY: brave | chrome | firefox, with -inco (the extension allowed in private windows). Real browser, throwaway
profile, a sound server of its own with a null speaker (sonido_privado.py), local pages with generated media."""
import http.server
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
MODE = os.environ.get("AURA_TEST_ONLY", "")
KIND = MODE.split("-")[0]
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {str(extra)[:900]}"), flush=True)
    return ok


# ------------------------------------------------------------------ the logic
def logica():
    import sonido as s
    P = {10: [10, 1]}  # 10, its sound process, is a child of the browser, 1

    def fl(i, app, pid, **k):
        return {"id": i, "app": app, "pid": pid, "mudo": False, "vol": 100, "parado": False, "nombre": "", "exe": "", **k}

    def tab(i, title, **k):
        return {"id": i, "title": title, "url": f"https://www.youtube.com/watch?v={i}", "_b": "brave", "_s": "x", "w": 1, **k}

    def pl(bus, pid, ident, status, title):
        return {"bus": bus, "pid": pid, "identity": ident, "status": status, "title": title, "artist": ""}

    def nav(tabs, ocultas=(), pid=1):
        return {"pid": pid, "app": "brave", "pest": tabs, "ocultas": list(ocultas), "con_ext": True}
    padres = lambda p: P.get(p, [p])  # noqa: E731
    T = [tab(1, "Video A - YouTube"), tab(2, "Video B - YouTube", audible=True), tab(3, "Correo", active=True, front=True),
         tab(4, "Video C - YouTube", audible=True, muted=True)]
    fs = s.unir([fl(7, "Brave", 10), fl(8, "Spotify", 20), fl(9, "mpv", 30, parado=True), fl(5, "Discord", 50, mudo=True)], [nav(T)],
                [pl("b1", 1, "Brave", "Paused", "Video A"), pl("b2", 20, "Spotify", "Playing", "Tema")], padres, 1)
    on = [(f["app"], f.get("tab")) for f in fs if f["suena"]]
    check("only what is heard is said to sound", on == [("brave", 2), ("Spotify", None)], on)
    e = lambda op, q="", app="", x=fs: [f.get("tab") or f["app"] for f in s.elegir(x, op, q, app)[0]]  # noqa: E731
    check("«pause YouTube»: the one that sounds, not the paused one MPRIS shows", e("pause", "YouTube") == [2], e("pause", "YouTube"))
    check("everything", e("pause", "todo") == [2, "Spotify"], e("pause", "todo"))
    check("all but Spotify", e("mute", "-Spotify") == [2])
    check("all but one that is not there: nothing is touched", e("mute", "-Netflix") == [])
    check("the others: not the one in front", e("pause", "otras") == [2, "Spotify"] == e("pause", "-actual"))
    check("... and the one in front stays when it sounds", e("mute", "-actual", x=s.unir([fl(7, "Brave", 10), fl(8, "Spotify", 20)], [nav([tab(3, "C", audible=True, active=True, front=True)])], [], padres, 1)) == ["Spotify"])
    check("the one in front, by that name", e("mute", "actual", x=s.unir([fl(7, "Brave", 10), fl(8, "Spotify", 20)], [nav([tab(3, "C", audible=True, active=True, front=True)])], [], padres, 1)) == [3])
    check("every tab, the apps no; every app, the tabs no", e("mute", "pestañas") == [2] and e("mute", "-pestañas") == ["Spotify"], (e("mute", "pestañas"), e("mute", "-pestañas")))
    vs = s.unir([fl(7, "Brave", 10), fl(8, "Spotify", 20)], [nav([tab(2, "B", audible=True), tab(3, "C", audible=True, active=True, front=True)])], [], padres, 0)
    check("no name and he looks at another app: the tab in view, not everything", e("pause", x=vs) == [3], e("pause", x=vs))
    import desktop
    check("arguments that are not an object do not break it", desktop.alias("media", []) == [])
    antes, pac, n = s.mirar, s._pactl, []
    try:
        s.mirar = lambda: {"fuentes": [], "navs": [], "ws": [], "flujos_ok": False}
        r = s.actuar("pause")
        check("the sound could not be read: said, never «nothing sounds»", r and not r["ok"] and "No suena nada" not in r["text"], r)
        s.mirar = lambda: {"fuentes": [], "navs": [], "ws": [], "flujos_ok": True}
        r = s.actuar("pause")
        # «the meeting», «the music»: no title says it. She reads what there is, which one is in view, and nothing was touched
        llam = []
        s._pestana, s._app, ps, ap = lambda *a: llam.append(a) or (True, "en pausa"), lambda *a: llam.append(a) or (True, "en pausa"), s._pestana, s._app
        s.mirar = lambda: {"fuentes": s.unir([fl(7, "Brave", 10), fl(8, "Spotify", 20)], [nav([tab(1, "Reunión - Meet", audible=True), tab(3, "Curso - Vimeo", active=True, front=True, audible=True)])], [], padres, 1), "navs": [], "ws": [], "flujos_ok": True}
        z = s.actuar("mute", "the music")
        s._pestana, s._app = ps, ap
        check("a name no title says: nothing touched, all of them told, the one in view marked", not llam and not z["ok"] and z.get("contar") and "no toqué nada" in z["text"]
              and "Spotify" in z["text"] and "(brave:1)" in z["text"] and "(brave:3, a la vista)" in z["text"], z)
        check("read, and it is quiet: that is fine", r and r["ok"] and "No suena nada" in r["text"], r)
        if not s.WINDOWS:  # the sound server's command (Windows asks WASAPI: test_sonido_windows.py)
            s._pactl = lambda *a: (n.append(1), (1, "") if len(n) == 1 else (0, "[]"))[1]
            check("a busy PC: read again once", s.flujos_so() == [] and len(n) == 2, n)
    finally:
        s.mirar, s._pactl = antes, pac
    check("what she calls «que» is «pestana» inside", desktop.alias("media", {"accion": "mute", "que": "-Spotify"}) == {"accion": "mute", "pestana": "-Spotify"} and desktop.alias("cambios", {"que": "x"}) == {"que": "x"})
    check("«todo -X», the way she writes it", e("mute", "todo -Spotify") == [2] and e("mute", "todo, -Spotify") == [2])
    check("several left out", e("mute", "-Spotify -Video B") == [] and e("mute", "todo -Correo") == [2, "Spotify"], e("mute", "todo -Correo"))
    check("the tabs but one", e("mute", "pestañas -Video B") == [] and e("mute", "pestañas -Correo") == [2])
    check("one left out that is not there: nothing is touched", e("mute", "todo -Spotify -Netflix") == [])
    check("a dash inside a title separates nothing", e("pause", "Video B - YouTube") == [2] and e("mute", "-Video B - YouTube") == ["Spotify"])
    check("by app", e("mute", "", "spotify") == ["Spotify"])
    check("by id", e("pause", "brave:2") == [2])
    dos = s.unir([], [nav([tab(1, "Video A"), tab(5, "Video B")])], [], padres, 0)
    check("two that match and none sounds: it asks", s.elegir(dos, "volume", "Video") == ([], "Hay 2 que coinciden con «Video» y ninguna suena."), s.elegir(dos, "volume", "Video"))
    fr = s.unir([fl(7, "Brave", 10), fl(8, "Spotify", 20)], [nav([tab(2, "B", audible=True), tab(3, "C", audible=True, active=True, front=True)])], [], padres, 1)
    check("no name and several sound: the one in front", e("pause", x=fr) == [3], e("pause", x=fr))
    un = s.unir([fl(7, "Brave", 10)], [nav([tab(1, "A"), tab(2, "B")], [{"priv": True, "title": "Privada"}])], [], padres, 0)
    hid = [f for f in un if f["suena"]]
    check("sound of a private window nobody lets us see: told, no tab blamed", len(hid) == 1 and hid[0]["tipo"] == "navegador" and hid[0]["priv"], un)
    check("... and in words", "privada" in s._di(hid[0]) and "no ve" in s._di(hid[0]), s._di(hid[0]))
    mx = s.unir([fl(7, "Brave", 10, mudo=True)], [nav([tab(2, "B", audible=True)])], [], padres, 0)
    check("browser silenced in the mixer: its tab does not sound", not mx[0]["suena"] and "mezclador" in mx[0]["por"], mx)
    ja = s.unir([], [nav([tab(1, "音楽を聴く", audible=True), tab(2, "Музыка", audible=True)])], [], padres, 0)
    check("titles in any alphabet", e("pause", "音楽を聴く", x=ja) == [1] and e("pause", "музыка", x=ja) == [2])
    nofl = s.unir(None, [], [pl("b", 20, "VLC", "Playing", "x")], padres, 0)
    check("without a sound server the players are believed", nofl[0]["suena"])
    rem = s.unir([], [], [pl("b", 20, "Spotify", "Playing", "x")], padres, 0)
    check("a player sounding on another device is not sounding here", not rem[0]["suena"] and rem[0]["por"], rem)
    check("a stale paused session with its stream still open", not s.unir([fl(1, "VLC", 20)], [], [pl("b", 20, "VLC", "Paused", "x")], padres, 0)[0]["suena"])
    q = s.unir([fl(1, "Discord", 20, parado=True, quieta=True)], [], [], padres, 0)
    check("Windows: a session left open since it last sounded is told as nothing, not «en pausa»", not q[0]["suena"] and q[0]["por"] == "", q)
    q = s.unir([fl(1, "Spotify", 20, parado=True, quieta=True)], [], [pl("b", 20, "Spotify", "Paused", "x")], padres, 0)
    check("... but a player that says it is paused is «en pausa»", q[0]["por"] == "en pausa", q)
    q = s.unir([fl(1, "Discord", 20, parado=True, quieta=True, mudo=True)], [], [], padres, 0)
    check("... and one he silenced, «silenciada»", q[0]["por"] == "silenciada" and q[0]["mudo"], q)


# ------------------------------------------------------------------ pages
FF = str(Path.home() / ".local/bin/ffmpeg")
A = "<!doctype html><meta charset=utf-8><title>{t}</title><h1>{t}</h1>"
GAL = """<img src="/i/uno.jpg" srcset="/i/uno.jpg 1x, /i/uno-orig.jpg 4x" width=240>
<picture><source srcset="/i/dos.webp 300w, /i/dos-grande.webp 900w" type="image/webp"><img src="/i/dos.jpg" width=300></picture>
<a href="/i/tres-completa.png"><img src="/i/tres.png" width=240 height=180></a>
<div style="width:300px;height:200px;background-image:url(/i/fondo.png)"></div>
<img src="http://localhost:{q}/hot/cuatro.jpg" width=320 height=240>
<img src="/sesion/cinco.jpg" width=320 height=240>
<meta property="og:image" content="/i/og.png">"""


class H(http.server.BaseHTTPRequestHandler):
    media: dict = {}
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def out(self, body, ct, code=200, **k):
        rng = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        total = len(body)
        if rng and code == 200:
            a, b = int(rng[1]), int(rng[2] or total - 1)
            body, code = body[a:b + 1], 206
            k["Content-Range"] = f"bytes {a}-{b}/{total}"
        self.send_response(code)
        for n, v in {"Content-Type": ct, "Content-Length": str(len(body)), "Accept-Ranges": "bytes", **k}.items():
            self.send_header(n.replace("_", "-"), v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):  # noqa: N802
        self.do_GET() if not self.path.startswith("/engano/sin-head") else self.send_error(405)

    def do_GET(self):  # noqa: N802
        p, m, port = self.path.split("?")[0], self.media, self.server.server_port
        html = lambda t, b="", **k: self.out((A.format(t=t) + b).encode(), "text/html; charset=utf-8", **k)  # noqa: E731
        name = p.rsplit("/", 1)[-1]
        ct = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "webm": "video/webm", "wav": "audio/wav", "m3u8": "application/vnd.apple.mpegurl", "ts": "video/mp2t"}.get(name.rsplit(".")[-1], "")
        try:
            if p == "/uno":
                return html("Cancion uno", '<audio src="/m/tono.wav" loop autoplay controls></audio>', Set_Cookie="dentro=1; Path=/")
            if p == "/dos":  # its video, a silent looping ornament, and a player in a page of another site
                return html("Video dos", '<video src="/m/v.webm" loop autoplay width=480 height=270></video><video src="/m/v.webm" muted loop autoplay width=900 height=500></video>'
                            f'<iframe src="http://localhost:{port}/marco" allow="autoplay" width=300 height=100></iframe>')
            if p == "/marco":
                return html("Marco", '<audio src="/m/tono.wav" loop autoplay controls></audio>')
            if p == "/solo-marco":
                return html("Solo marco", f'<iframe src="http://localhost:{port}/marco" allow="autoplay" width=300 height=100></iframe>')
            if p == "/sinte":  # sound made by script: no player in the page
                return html("Sintetizador", "<script>const c=new AudioContext(),o=c.createOscillator();o.connect(c.destination);o.start()</script>")
            if p == "/drm":
                return html("Protegido", '<video id=v src="/m/v.webm" width=480 height=270></video><script>navigator.requestMediaKeySystemAccess("org.w3.clearkey",[{initDataTypes:["webm"],'
                            'videoCapabilities:[{contentType:\'video/webm; codecs="vp8"\'}]}]).then(a=>a.createMediaKeys()).then(k=>v.setMediaKeys(k)).then(()=>{document.title="Protegido listo"})</script>')
            if p == "/mse":
                return html("En trozos", '<video id=v width=480 height=270></video><script>const s=new MediaSource();v.src=URL.createObjectURL(s)</script>')
            if p == "/hls":  # what most video sites do: pieces listed in a file, put together by a script
                return html("Serie", '<video id=v width=480 height=270></video><script>const s=new MediaSource();v.src=URL.createObjectURL(s);fetch("/m/lista.m3u8")</script>')
            if p == "/galeria":
                return html("Galeria", GAL.replace("{q}", str(port)), Set_Cookie="dentro=1; Path=/")
            if p == "/fichas":  # like Wikimedia: the link says .jpg and is a page about the picture
                return html("Fichas", "".join(f'<button>{i}</button>' for i in range(5)) + '<a href="/engano/uno.jpg"><img src="/i/dos-grande.webp?a" width=400 height=300></a>'
                            '<a href="/engano/sin-head.jpg"><img src="/i/tres.png?b" width=380 height=290></a>')
            if p == "/falsa":
                return html("Falsa", '<img src="/engano/foto.jpg" width=400 height=300>')
            if p.startswith("/engano/"):
                return html("Inicia sesion para ver esta foto")
            if p.startswith("/hot/") and "/galeria" not in (self.headers.get("Referer") or "") and f"127.0.0.1:{port}" not in (self.headers.get("Referer") or ""):
                return html("Prohibido enlazar", code=403)
            if p.startswith("/sesion/") and "dentro=1" not in (self.headers.get("Cookie") or ""):
                return html("Entra primero", code=401)
            if p == "/i/grande.webm":
                return self.lento(m["v.webm"] * 40)
            if ct:
                return self.out(m.get(name) or m["foto." + name.rsplit(".")[-1]], ct)
            self.out(b"", "text/plain", 404)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def lento(self, body):  # ~26 s: longer than what one call waits
        self.send_response(200)
        self.send_header("Content-Type", "video/webm")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        k = len(body) // 260 + 1
        for i in range(0, len(body), k):
            self.wfile.write(body[i:i + k])
            time.sleep(0.1)


def medios_de_prueba(d: Path):
    d.mkdir(exist_ok=True)
    ff = lambda *a: subprocess.run([FF, "-loglevel", "error", "-y", *a], check=True)  # noqa: E731
    ff("-f", "lavfi", "-i", "sine=440:d=30", "-ar", "22050", str(d / "tono.wav"))
    ff("-f", "lavfi", "-i", "sine=440:d=600", "-ar", "8000", str(d.parent / "largo.wav"))  # an app without gaps: looping the short one left silences
    ff("-f", "lavfi", "-i", "testsrc=s=320x180:d=20:r=10", "-f", "lavfi", "-i", "sine=300:d=20", "-c:v", "libvpx", "-c:a", "libopus", "-b:v", "150k", str(d / "v.webm"))
    for n, s in (("foto.jpg", "400x300"), ("foto.png", "400x300"), ("foto.webp", "400x300"), ("uno-orig.jpg", "960x720"), ("dos-grande.webp", "900x600"), ("tres-completa.png", "1200x900")):
        ff("-f", "lavfi", "-i", f"testsrc=s={s}", "-frames:v", "1", str(d / n))
    ff("-f", "lavfi", "-i", "testsrc=s=320x180:d=6:r=10", "-c:v", "libx264", "-g", "20", "-f", "hls", "-hls_time", "2", "-hls_list_size", "0", str(d / "lista.m3u8"))
    H.media = {p.name: p.read_bytes() for p in d.iterdir()}


def navegadores():
    if not os.environ.get("XDG_RUNTIME_DIR", "").startswith("/tmp/aura-"):
        sys.exit("run it inside aislado.sh")
    os.environ["AURA_TEST_ONLY"] = KIND
    import sonido_privado
    srv = sonido_privado.encender()
    import test_browser_bridge as tb
    tb.EXTRA["flags"] = ["--autoplay-policy=no-user-gesture-required"]
    tb.EXTRA["prefs"] = {"media.autoplay.default": 0, "media.autoplay.blocking_policy": 0, "media.block-autoplay-until-in-foreground": "false"}
    tb.INCOGNITO[0] = "inco" in MODE
    tb.SCRATCH.mkdir(parents=True, exist_ok=True)
    medios_de_prueba(tb.SCRATCH / "m")
    port = tb.PORT + 5
    web = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    web.daemon_threads = True
    threading.Thread(target=web.serve_forever, daemon=True).start()
    U = f"http://127.0.0.1:{port}"
    L = tb.LAUNCH[KIND]()
    procs = [L.proc]
    os.environ["AURA_BROWSER_DIR"] = str(L.run)
    import aura_browser as ab
    import browser_map as bm
    import desktop
    import medios
    import sonido
    avisos = []
    medios._dest = lambda a: tb.SCRATCH / KIND / "dl"  # never his own folders
    medios._notify = lambda k, t, task=None: avisos.append((k, t))
    try:
        tb.wait_hosts(ab, {KIND})
        time.sleep(1)
        from gi.repository import Gtk  # the windows are only seen changing with the main loop running, as in Artemis

        def run():
            try:
                pruebas(tb, ab, bm, desktop, medios, sonido, U, avisos, procs)
            except Exception:  # noqa: BLE001
                import traceback
                check("the run finished", False, traceback.format_exc())
            Gtk.main_quit()
        threading.Thread(target=run, daemon=True).start()
        Gtk.main()
    finally:
        for p in procs:
            tb.kill(p)
        sonido_privado.apagar(srv)


def pruebas(tb, ab, bm, desktop, medios, sonido, U, avisos, procs):
    def media(**a):
        t0 = time.monotonic()
        r = desktop.media(a)
        print(f"     media {a} {int((time.monotonic() - t0) * 1000)} ms:\n       " + r["text"].replace("\n", "\n       "), flush=True)
        return r

    def nav(**a):
        t0 = time.monotonic()
        r = ab.navegador(a)
        print(f"     nav {a} {int((time.monotonic() - t0) * 1000)} ms: {r['text'][:330]!r}", flush=True)
        return r

    def abre(path):
        r = nav(accion="abrir", url=U + path, nueva="otra", vista="no", **({"privada": "no"} if len(bm.ventanas()) > 1 else {}))
        return re.search(r"tab (\S+)", r["text"]).group(1)

    def suenan():
        return sorted(f["titulo"] if f["tipo"] == "pestana" else f["app"] for f in sonido.mirar()["fuentes"] if f["suena"])

    def espera(want, secs=6):
        end = time.monotonic() + secs
        while time.monotonic() < end and suenan() != sorted(want):
            time.sleep(0.2)
        return suenan() == sorted(want)
    ruido = tb.SCRATCH / "largo.wav"

    def app(name, suyo=True):
        p = subprocess.Popen(["sh", "-c", f"while :; do paplay --client-name={name} {ruido}; done"] if suyo else ["paplay", str(ruido)], start_new_session=suyo)
        procs.append(p)
        return p
    r = media(accion="estado")
    check("silence is silence", r["text"].startswith("No suena nada"), r)
    uno, dos, correo = abre("/uno"), abre("/dos"), abre("/marco-no-existe")
    app("Musicon")
    app("propio", suyo=False)  # her own chime
    procs.append(subprocess.Popen(["sh", "-c", "pacat --client-name=Callada --raw /dev/zero"], start_new_session=True))  # open, but silent
    check("two tabs and an app, not her own sound", espera(["Cancion uno", "Video dos", "Musicon"]), suenan())
    r = media(accion="estado")
    t = r["text"]
    check("an app with its sound open and nothing in it does not sound", "app Callada: abierta, pero callada" in t, t)
    check("one answer: kinds and places", "Suenan 3: 2 de navegador, 1 de escritorio" in t and f"({uno})" in t and "app Musicon" in t and "segundo plano" in t, t)
    antes = (sonido.mirar()["fuentes"], ab._x("xdotool", "getactivewindow"))
    act = lambda fs: [f["tab"] for f in fs if f["tipo"] == "pestana" and f["vista"]]  # noqa: E731
    r = media(accion="pause", pestana="Video dos")
    check("pause in another tab: its video and the player of another site inside it", r["ok"] and "en pausa (2)" in r["text"], r)
    check("... it tells what goes on", "Sigue sonando" in r["text"] and "Cancion uno" in r["text"] and "Musicon" in r["text"], r)
    check("... and it is true, already now", (x := suenan()) == ["Cancion uno", "Musicon"], x)
    check("he stays where he was", (act(sonido.mirar()["fuentes"]), ab._x("xdotool", "getactivewindow")) == (act(antes[0]), antes[1]))
    r = media(accion="play", pestana="Video dos")
    check("play gives back those two", r["ok"] and espera(["Cancion uno", "Musicon", "Video dos"]), (r, suenan()))
    r = media(accion="mute", pestana="Cancion")
    check("mute one tab", r["ok"] and espera(["Musicon", "Video dos"]), (r, suenan()))
    check("a muted tab is told as such", "Cancion uno» de" in (x := media(accion="estado")["text"]).split("Sin sonar")[-1] and "silenciada" in x, x)
    check("pestañas does not count it", "suenan ahora 1" in (x := nav(accion="pestanas")["text"]) and "(silenciada)" in x, x)
    r = media(accion="unmute")
    check("unmute without a name: that one", r["ok"] and espera(["Cancion uno", "Musicon", "Video dos"]), (r, suenan()))
    r = media(accion="mute", app="musicon")
    check("mute only that app", r["ok"] and "solo esa app" in r["text"] and espera(["Cancion uno", "Video dos"]), (r, suenan()))
    vol = lambda: {f["app"]: (f["vol"], f["mudo"]) for f in sonido.flujos_so()}  # noqa: E731
    check("the general volume is not touched", not sonido.general_mudo())
    media(accion="unmute", app="musicon")
    r = media(accion="volume", app="musicon", valor="30")
    check("volume of that app", r["ok"] and vol().get("Musicon", (0,))[0] == 30, (r, vol()))
    r = media(accion="volume", pestana="Cancion", valor="40")
    media(accion="volume", app="musicon", valor="+90")
    check("up from where it is, never over 100", vol().get("Musicon", (0,))[0] == 100, vol())
    check("volume of a tab", r["ok"] and "40%" in r["text"], r)
    r = media(accion="pause", pestana="-Cancion")
    check("all but one", r["ok"] and espera(["Cancion uno"]), (r, suenan()))
    r2 = media(accion="unmute", app="musicon")
    check("a plain success needs no second look; «silenced instead» does", r.get("contar") and not r2.get("contar"), (r, r2))
    check("... an app without a pause button: silenced, and said so", "no tiene mando de pausa" in r["text"], r)
    media(accion="unmute", app="musicon")
    sin = abre("/sinte")
    check("sound made by script is seen", espera(["Cancion uno", "Musicon", "Sintetizador"]), suenan())
    nav(accion="ir_pestana", tab=correo, vista="no")
    r = media(accion="pause", pestana="Sintetizador")
    check("a page without a player: that tab is silenced, and said so", r["ok"] and "silencié" in r["text"] and espera(["Cancion uno", "Musicon"]), (r, suenan()))
    r = media(accion="play", pestana="Sintetizador")
    check("... and play gives it back", r["ok"] and espera(["Cancion uno", "Musicon", "Sintetizador"]), (r, suenan()))
    r = media(accion="pause", pestana="todo")
    check("everything quiet", r["ok"] and espera([]), (r, suenan()))
    r = media(accion="pause", pestana="Cancion")
    check("already paused: said, nothing claimed", "ya estaba en pausa" in r["text"], r)
    for x in (sin, dos):
        nav(accion="cerrar_pestana", tab=x)
    sm = abre("/solo-marco")
    check("a player only inside a page of another site", espera(["Solo marco"]), suenan())
    r = nav(accion="media", op="pause", tab=sm)
    check("... is paused through navegador too", r["ok"] and "en pausa" in r["text"] and espera([]), (r, suenan()))
    nav(accion="cerrar_pestana", tab=sm)

    # ---- the private window
    w = bm.ventanas()[0]
    keep = ab._profile_args(open(f"/proc/{w['pid']}/cmdline").read())
    subprocess.Popen([os.path.realpath(f"/proc/{w['pid']}/exe"), *keep, "--private-window" if KIND == "firefox" else "--incognito", U + "/uno?privada"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.monotonic() + 12
    while time.monotonic() < end and len(bm.ventanas()) < 2:
        time.sleep(0.2)
    print("     windows:", [(w["title"], w["priv"], w["front"]) for w in bm.ventanas()], keep)
    while time.monotonic() < end and not any(f["suena"] for f in sonido.mirar()["fuentes"]):
        time.sleep(0.3)
    time.sleep(1.5)
    r = media(accion="estado")
    fs = [f for f in sonido.mirar()["fuentes"] if f["suena"]]
    check("the private window sounds and is told as private", len(fs) == 1 and fs[0]["priv"] and "rivada" in r["text"] and r.get("privado"), (r, fs))
    if "inco" in MODE:
        check("... its tab, seen by the extension", fs and fs[0]["tipo"] == "pestana", fs)
    else:
        check("... no visible tab is blamed", fs and fs[0]["tipo"] == "navegador" and "no ve" in r["text"], r)
    if "inco" not in MODE:
        r = nav(accion="media", op="estado", privada="si")
        check("navegador tells it too", r["ok"] and "suena" in r["text"] and r.get("privado"), r)
        r = nav(accion="descargar", url=U + "/i/tres.png", privada="si")
        check("a file by its address, from a window the extension does not reach", r["ok"] and "PNG 400x300" in r["text"], r)
        (tb.SCRATCH / KIND / "dl" / "tres.png").unlink(missing_ok=True)
    r = media(accion="pause")
    check("pause acts on it", r["ok"] and espera([]), (r, suenan()))
    if "inco" not in MODE:
        r = nav(accion="media", op="estado", privada="si")
        check("... and navegador knows it is quiet there", r["ok"] and "suena" not in r["text"].replace("no suena", ""), r)
    if "inco" in MODE:
        return

    # ---- saving what the page has
    dl = tb.SCRATCH / KIND / "dl"
    nav(accion="ir_pestana", tab=uno)
    gal = abre("/galeria")
    time.sleep(1.2)
    r = nav(accion="imagenes", tab=gal)
    r = nav(accion="descargar", n="todas", tab=gal)
    got = {p.name: medios.comprobar(str(p), True) for p in dl.iterdir()}
    print("       ", got)
    for want, dims in (("uno-orig.jpg", "960x720"), ("dos-grande.webp", "900x600"), ("tres-completa.png", "1200x900"), ("fondo.png", "400x300"), ("og.png", "400x300")):
        check(f"all at once: {want} in its largest size", want in got and dims in got[want][1], got)
    check("... the one that refuses strangers, and the one behind his session", "cuatro.jpg" in got and "cinco.jpg" in got and got["cinco.jpg"][0], (r, got))
    r = nav(accion="descargar", tipo="imagen", tab=gal, nombre="principal")
    check("the main image without a number", r["ok"] and "JPEG 960x720" in r["text"] and Path(r["path"]).exists(), r)
    fic = abre("/fichas")
    nav(accion="leer", tab=fic)
    r = nav(accion="descargar", n="1,2", tab=fic)
    check("... two different ones", "dos-grande" in r["text"] and "tres" in r["text"], r)
    check("«the first two» without a list: by their place", r["ok"] and "Guardé 2 de 2" in r["text"] and "de mayor a menor" in r["text"], r)
    r = nav(accion="descargar", n="2,3", tab=fic)
    check("... any other number is that element: a button is not a picture", not r["ok"], r)
    r = nav(accion="descargar", tipo="imagen", tab=fic)
    check("a link that says .jpg and is a page: the picture itself", r["ok"] and "WebP" in r["text"], r)
    r = nav(accion="imagenes", tab=fic)
    check("each picture once in the list", "2 de 2 " in r["text"], r)
    if KIND != "firefox":  # Brave's extension process dies now and then: he must not notice
        ext = [x.split()[0] for x in subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines()
               if "--extension-process" in x and str(tb.SCRATCH) in x]
        for x in ext:
            os.kill(int(x), 9)
        t0 = time.monotonic()
        r = nav(accion="imagenes", tab=fic)
        for x in [x.split()[0] for x in subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines() if "--extension-process" in x and str(tb.SCRATCH) in x]:
            os.kill(int(x), 9)
        for _ in range(20):  # it is seen gone before he asks for anything
            if not ab.hosts(True):
                break
            time.sleep(0.02)
        r2 = nav(accion="leer", tab=fic)
        check("... seen gone first: waited for, not the slow reading without it", r2["ok"] and "[ventana de" not in r2["text"], r2)
        check("its extension killed: back by itself, and the order done", ext and r["ok"] and "2 de 2 " in r["text"] and time.monotonic() - t0 < 5, (ext, r))
    r = nav(accion="descargar", n="todas", tab=fic)
    check("... and all of them", r["ok"] and "Guardé 2 de 2" in r["text"], r)
    fal = abre("/falsa")
    time.sleep(0.6)
    n0 = len(list(dl.iterdir()))
    r = nav(accion="descargar", url=U + "/engano/foto.jpg", tab=fal)
    check("a web page is never saved as an image", not r["ok"] and "página web" in r["text"] and len(list(dl.iterdir())) == n0, (r, list(dl.iterdir())))
    vid = abre("/dos")
    time.sleep(0.8)
    r = nav(accion="descargar", tipo="video", tab=vid)
    check("the page's video, a real file", r["ok"] and "WebM" in r["text"] and Path(r["path"]).read_bytes() == H.media["v.webm"], r)
    nav(accion="cerrar_pestana", tab=vid)
    pedido, was = [], medios.descargar
    medios.descargar = lambda a: pedido.append(a) or {"text": "Descargando", "ok": True}
    mse = abre("/mse")
    r = nav(accion="descargar", tipo="video", tab=mse)
    check("a stream goes to yt-dlp with the page's address", r["ok"] and pedido and pedido[0]["url"] == U + "/mse", (r, pedido))
    medios.descargar = was
    hls = abre("/hls")
    time.sleep(0.8)
    r = nav(accion="descargar", tipo="video", tab=hls)
    end = time.monotonic() + 40
    while not avisos and time.monotonic() < end:
        time.sleep(0.3)
    print("       ", avisos)
    check("a stream really saved, and he is told the file", avisos and avisos[0][0] == "done" and any(p.name.startswith("Serie") and p.suffix == ".mp4" and p.stat().st_size > 5000 for p in dl.iterdir()), (avisos, list(dl.iterdir())))
    avisos.clear()
    medios.descargar({"url": U + "/m/v.webm", "tipo": "video"})
    end = time.monotonic() + 30
    while not avisos and time.monotonic() < end:
        time.sleep(0.3)
    medios.descargar({"url": U + "/m/v.webm", "tipo": "video"})
    while len(avisos) < 2 and time.monotonic() < end:
        time.sleep(0.3)
    print("       ", avisos)
    check("the same video asked twice: there it is, not «failed»", [a[0] for a in avisos] == ["done", "done"], avisos)
    avisos.clear()
    drm = abre("/drm")
    time.sleep(1)
    r = nav(accion="descargar", tipo="video", tab=drm)
    check("protected: said, nothing saved", not r["ok"] and "DRM" in r["text"], r)
    r = nav(accion="descargar", url=U + "/i/grande.webm", tab=gal)
    check("a big file goes on by itself", r["ok"] and "te aviso" in r["text"], r)
    end = time.monotonic() + 15
    while not avisos and time.monotonic() < end:
        time.sleep(0.3)
    check("... and he is told when it is there", avisos and avisos[0][0] == "done" and (dl / "grande.webm").stat().st_size == 40 * len(H.media["v.webm"]), avisos)


if __name__ == "__main__":
    navegadores() if MODE else logica()
    print("FAILS:", fails)
    sys.exit(bool(fails))
