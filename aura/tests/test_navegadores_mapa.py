#!/usr/bin/python3
"""One model of the browsers: which are open, their windows (normal / private), their tabs; and `navegador` acting in
the right one. Real browsers, throwaway profiles, local pages, private display.

    aura/tests/aislado.sh 1 env AURA_TEST_ONLY=brave /usr/bin/python3 aura/tests/test_navegadores_mapa.py
AURA_TEST_ONLY: brave | chrome | firefox (with Artemis's extension), brave-inco... (and he allowed it in private windows), brave-solo | firefox-solo | chrome-solo (without it),
cerrado (none open: she opens one by name, then another).
"""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (aislado.sh (X, Wnck)): se salta en Windows")
    _sys.exit(0)
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.environ.get("AURA_TEST_DISPLAY", ":95")
assert D != ":0"
MODE = os.environ.get("AURA_TEST_ONLY", "brave").split(",")[0]
KIND = MODE.split("-")[0]
if os.environ.get("DISPLAY") != D:
    sys.exit("run it inside aislado.sh (its own display, window manager and D-Bus)")
if KIND in ("brave", "chrome", "firefox"):
    os.environ["AURA_TEST_ONLY"] = KIND
sys.path.insert(0, HERE)
import test_browser_bridge as tb  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import aura_browser as ab  # noqa: E402
import browser_map as bm  # noqa: E402
import desktop  # noqa: E402
import store  # noqa: E402
import system_tools as st  # noqa: E402

U = f"http://localhost:{tb.PORT}"
PAGE = ("<!doctype html><meta charset=utf-8><title>Hoja {n}</title><h1>Hoja {n}</h1><p>contenido {n}</p><button onclick=\"o.textContent"
        "='tocado {n}'\">Tocar</button><label>Nombre <input id=i oninput=\"p.textContent='dice '+i.value\"></label><p id=o>nada</p><p id=p>-</p>"
        "<a href='hoja9.html'>Ir a nueve</a><p id=k></p><script>onkeydown=e=>{{k.textContent='tecla '+e.key}};"
        "onscroll=()=>{{document.title='Bajó {n}'}}</script><div style='height:3000px'></div>")
fails = 0
NAV = ab.navegador


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {str(extra)[:900]}"), flush=True)
    return ok


def nav(**a):
    t0 = time.monotonic()
    r = NAV(a)
    print(f"     {a} {int((time.monotonic() - t0) * 1000)} ms: {r['text'][:110]!r}", flush=True)
    return r


def popen(cmd, **env):
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env={**os.environ, **env})


def solo(kind):
    """The same browser without Artemis's extension, throwaway profile."""
    prof = tb.SCRATCH / (kind + "-solo")
    prof.mkdir(parents=True, exist_ok=True)
    return popen([*exe(kind), *perfil(kind, prof), U + "/hoja1.html"])


def exe(kind):
    return ["/usr/lib/firefox/firefox"] if kind == "firefox" and os.path.exists("/usr/lib/firefox/firefox") else [tb.which(*tb.EXE[kind])]


def perfil(kind, prof):
    if kind == "firefox":
        (prof / "user.js").write_text('user_pref("datareporting.policy.dataSubmissionEnabled", false);\n'
                                      'user_pref("browser.aboutwelcome.enabled", false);\nuser_pref("browser.shell.checkDefaultBrowser", false);')
        return ["-profile", str(prof)]
    return [f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check", "--no-sandbox", "--password-store=basic", "--disable-gpu"]


def espera(f, secs=12):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        v = f()
        if v:
            return v
        time.sleep(0.2)
    return f()


def wins(priv=None):
    bm.refrescar(3)
    return [w for w in bm.ventanas() if priv is None or w["priv"] == priv]


def a_mano(priv, url):
    """As he does it, outside Artemis: the browser's own command on the running profile."""
    n, w = len(bm.ventanas()), bm.ventanas()[0]
    keep = ab._profile_args(open(f"/proc/{w['pid']}/cmdline").read())
    flag = {"firefox": "--private-window"}.get(KIND, "--incognito") if priv else "--new-window"
    popen([os.path.realpath(f"/proc/{w['pid']}/exe"), *keep, flag, url])
    check("(the window he opened is there)", espera(lambda: len(bm.ventanas()) == n + 1))
    time.sleep(1.5)
    return bm.ventanas()[0]


def ntabs(w):
    return len(bm.pestanas_ax(w))


def guion(inco=False):
    ok = espera(lambda: wins(), 20)
    check("a normal window is told as normal", ok and [w["priv"] for w in wins()] == [False], wins())
    normal = wins()[0]
    snap = desktop.snapshot()
    check("the state says which browser and how many windows", "1 ventana" in snap and "PRIVADA" not in snap, snap)
    if len(bm.instalados()) > 1:
        check("and the closed ones, briefly", "Cerrados: " in snap, snap)
    # ---- a private one opened by hand, in front
    p = a_mano(True, U + "/hoja2.html")
    bm.refrescar(3)
    snap = desktop.snapshot()
    check("the private one he opened is told apart, in front", "1. navegador" in snap and "PRIVADA" in snap.splitlines()[1]
          and "(1 privada)" in snap, snap)
    check("only one is private", [w["xid"] for w in wins(True)] == [p["xid"]] and [w["xid"] for w in wins(False)] == [normal["xid"]], wins())
    check("ab.privada agrees", ab.privada(p["xid"]) and not ab.privada(normal["xid"]))
    r = nav(accion="leer")
    check("leer reads the private page in front and says so", r["ok"] and "contenido 2" in r["text"] and "ventana privada de" in r["text"], r)
    check("its result is marked as private", r.get("privado"), r)
    r = nav(accion="pestañas")
    check("pestañas lists both, the private one labelled", re.search(r":v?\d+ .*\[privada\] Hoja 2", r["text"]) and "hoja1.html" in r["text"] + str(
        bm.pagina(normal)) and not re.search(r"\[privada\] Hoja 1", r["text"]), r)
    n0 = ntabs(normal)
    r = nav(accion="abrir", url=U + "/hoja3.html")
    check("abrir opens a tab in THAT private window, loaded", r["ok"] and "Hoja 3" in r["text"] and "privada" in r["text"], r)
    check("one more tab there, none in the normal one", (ntabs(p), ntabs(normal)) == (2, n0), (ntabs(p), ntabs(normal)))
    r = nav(accion="abrir", url=U + "/hoja3.html", nueva="si")
    check("the same call again opens no duplicate", r["ok"] and ntabs(p) == 2, (r, ntabs(p)))
    t2 = re.search(r"(?m)^(\S+) .*\[privada\] Hoja 2", nav(accion="pestañas")["text"])
    t2 = t2 and t2.group(1)
    r = nav(accion="ir_pestaña", tab=t2)
    check("ir_pestaña moves there", r["ok"] and "Hoja 2" in r["text"], r)
    r = nav(accion="leer")
    check("and leer reads it", "contenido 2" in r["text"], r)
    def num(what, txt):
        m = re.search(r"\[(?:botón|campo|enlace) (\d+)\] " + what, txt) or re.search(r'(?m)^(\d+) \w+ "' + what, txt)
        return m and m.group(1)

    r = nav(accion="pulsar", n=num("Tocar", r["text"]))
    check("pulsar presses and says what changed", r["ok"] and "cambió" in r["text"], r)
    r = nav(accion="leer")
    check("the page did change", "tocado 2" in r["text"], r)
    r = nav(accion="escribir", n=num("Nombre", r["text"]), texto="Zoé ñandú")
    t = nav(accion="leer")
    check("escribir writes", r["ok"] and "dice Zoé ñandú" in t["text"], (r, t))
    r = nav(accion="tecla", tecla="ArrowRight")
    check("tecla reaches the page", r["ok"] and "tecla ArrowRight" in nav(accion="leer")["text"], r)
    r = nav(accion="desplazar", dir="abajo")
    check("desplazar moves it", r["ok"] and espera(lambda: "Bajó" in bm.pagina(p).get("title", ""), 4), r)
    nav(accion="desplazar", dir="inicio")
    time.sleep(0.5)
    r = nav(accion="pulsar", n=num("Ir a nueve", nav(accion="leer")["text"]))
    check("a link says where it led", r["ok"] and "Hoja 9" in r["text"], r)
    r = nav(accion="abrir", url=U + "/hoja4.html", nueva="no")
    check("nueva=no stays in the tab", r["ok"] and "Hoja 4" in r["text"] and ntabs(p) == 2, (r, ntabs(p)))
    r = nav(accion="tecla", tecla="ctrl+shift+n")
    check("a browser shortcut is refused with the way", not r["ok"] and "privada=si" in r["text"], r)
    r = nav(accion="cerrar_pestaña", tab=t2)
    check("closing says it was a private one", r.get("privado") and "privada" in r["text"], r)
    check("cerrar_pestaña closes just that one", r["ok"] and ntabs(p) == 1 and ntabs(normal) == n0, (r, ntabs(p)))
    # ---- the normal one in front, the private one behind
    st.activate_verified(normal["xid"])
    time.sleep(0.6)
    snap = desktop.snapshot()
    check("behind it is still told, without its title", "PRIVADA" not in snap.splitlines()[1] and "PRIVADA" in snap.splitlines()[2]
          and "Hoja 3" not in snap, snap)
    r = nav(accion="leer")
    check("leer reads the normal one now", "contenido 1" in r["text"] and "privada" not in r["text"], r)
    r = nav(accion="leer", privada="si")
    check("privada=si reads the private one", "contenido 3" in r["text"] and "privada" in r["text"], r)
    r = nav(accion="abrir", privada="si", url=U + "/hoja5.html")
    check("abrir privada=si uses the private window there is", r["ok"] and len(wins(True)) == 1 and ntabs(p) == 2 and "Hoja 5" in r["text"], (r, wins()))
    check("and leaves it in front", bm.ventanas()[0]["xid"] == p["xid"])
    # ---- two normal windows
    st.activate_verified(normal["xid"])
    r = nav(accion="abrir", ventana="nueva", url=U + "/hoja6.html")
    check("ventana=nueva is a new normal window", r["ok"] and len(wins(False)) == 2 and len(wins(True)) == 1, (r, wins()))
    time.sleep(1)
    otra = next(w for w in wins(False) if w["xid"] != normal["xid"])
    act = st.activate_verified(otra["xid"])
    time.sleep(0.5)
    check("(that one is in front)", act and bm.ventanas()[0]["xid"] == otra["xid"], (act, hex(otra["xid"]), bm.ventanas()))
    r = nav(accion="abrir", url=U + "/hoja7.html", nueva="si")
    check("a new tab goes to the window in front of the two", r["ok"] and (ntabs(otra), ntabs(normal)) == (2, n0), (r, ntabs(otra), ntabs(normal)))
    st.activate_verified(normal["xid"])
    time.sleep(0.5)
    r = nav(accion="leer")
    check("each window reads its own page", "contenido 1" in r["text"], r)
    r = nav(accion="leer", ventana=hex(otra["xid"]))
    check("ventana=xid reads the other", "contenido 7" in r["text"] and hex(otra["xid"]) in r["text"], r)
    r = nav(accion="leer", ventana="otra", privada="no")
    check("«la otra» too", "contenido 7" in r["text"], r)
    nw = len(bm.ventanas())
    r = nav(accion="abrir", navegador=KIND, privada="si")
    check("«abre una de incógnito» with one open: that one, in front", r["ok"] and len(bm.ventanas()) == nw and bm.ventanas()[0]["priv"], r)
    # ---- a second private one, only when asked
    r = nav(accion="abrir", privada="si", ventana="nueva", url=U + "/hoja8.html")
    check("a second private window when he asks for it", r["ok"] and len(wins(True)) == 2 and "Hoja 8" in r["text"], (r, wins()))
    # ---- the same title and place, normal and private; a web app's own window
    nn, pp = wins(False)[0], wins(True)[0]
    for w in (nn, pp):
        nav(accion="abrir", ventana=hex(w["xid"]), url=U + "/hoja1.html", nueva="si")
        subprocess.run(["wmctrl", "-ir", hex(w["xid"]), "-b", "add,maximized_vert,maximized_horz"])
    time.sleep(1)
    bm._info.clear()
    check("twins (same title, both maximised) are told apart", {w["xid"]: w["priv"] for w in wins() if w["xid"] in (nn["xid"], pp["xid"])}
          == {nn["xid"]: False, pp["xid"]: True}, wins())
    for w, texto in ((pp, "gemela privada"), (nn, "gemela normal")):
        t = nav(accion="leer", ventana=hex(w["xid"]))["text"]
        nav(accion="escribir", ventana=hex(w["xid"]), n=num("Nombre", t), texto=texto)
    check("and each keeps its own", all("dice " + x in nav(accion="leer", ventana=hex(w["xid"]))["text"] for w, x in (
        (pp, "gemela privada"), (nn, "gemela normal"))))
    if KIND != "firefox":
        keep = ab._profile_args(open(f"/proc/{nn['pid']}/cmdline").read())
        popen([os.path.realpath(f"/proc/{nn['pid']}/exe"), *keep, f"--app={U}/hoja2.html"])
        app = espera(lambda: next((w for w in bm.ventanas() if w["app"]), None))
        time.sleep(1)
        st.activate_verified(app["xid"])
        r = nav(accion="leer")
        check("a web app in front is read", "contenido 2" in r["text"], (r["text"][:80], desktop.snapshot()))
        r = nav(accion="abrir", url=U + "/hoja8.html", privada="no")
        check("and a tab goes to a window with tabs", r["ok"] and "Hoja 8" in r["text"], r)
    t0 = time.perf_counter()
    for _ in range(20):
        desktop.snapshot()
    ms = (time.perf_counter() - t0) * 50
    check(f"the state costs little ({ms:.1f} ms)", ms < 15, ms)
    t0 = time.perf_counter()
    bm.refrescar()
    print(f"     refrescar with nothing new: {(time.perf_counter() - t0) * 1000:.1f} ms")
    if inco:
        check("the extension he allowed there is what is used", bm.por_extension(p) is not None and ab._leido[0] == "ext")
    else:
        r = nav(accion="media", op="estado", privada="si")
        check("what it cannot do there it says", not r["ok"] and "extensión" in r["text"], r)
    store.tool("t1", "navegador", {"accion": "abrir", "url": U + "/secreta.html"}, {"text": "«Secreta»", "ok": True, "privado": True}, 1)
    time.sleep(0.6)
    rows = str(store.query("SELECT text, data FROM events WHERE kind = 'tool'"))
    check("the log keeps no private address or title", "abrir" in rows and "ecreta" not in rows, rows)


def cerrado():
    """Nothing open: by name she opens it; the second name opens the other; an open one is used."""
    orig = bm._popen

    def seguro(argv):  # never his profile
        k = bm._kind_of(argv[0])
        if not any("--user-data-dir" in x or x == "-profile" for x in argv):
            prof = tb.SCRATCH / (k + "-cerrado")
            prof.mkdir(parents=True, exist_ok=True)
            argv = [argv[0], *perfil(k, prof), *argv[1:]]
        orig(argv)

    bm._popen = seguro
    bm.refrescar(5)
    snap = desktop.snapshot()
    check("none open is said, with the installed ones", "ninguno abierto" in snap and "Cerrados: " in snap, snap)
    r = nav(accion="leer")
    check("reading with none open does not open one", not r["ok"] and not bm.ventanas(), r)
    ks = [x["kind"] for x in bm.instalados() if x["kind"] in ("brave", "chrome", "firefox")]
    a, b = ks[0], ks[1]
    r = nav(accion="abrir", navegador=a, privada="si", url=U + "/hoja1.html")
    check(f"{a} closed: opened in private and loaded", r["ok"] and "privada" in r["text"] and "Hoja 1" in r["text"] and [w["priv"] for w in wins()] == [True], (r, wins()))
    r = nav(accion="abrir", navegador=a, privada="si", url=U + "/hoja1.html")
    check("asked again: the same window and tab", r["ok"] and len(wins()) == 1 and ntabs(wins()[0]) == 1, (r, wins()))
    r = nav(accion="leer", navegador=b)
    check(f"{b} is closed: she says so", not r["ok"] and "cerrado" in r["text"], r)
    r = nav(accion="abrir", navegador=b, url=U + "/hoja2.html")
    check(f"{b} by its name", r["ok"] and "Hoja 2" in r["text"] and sorted(w["kind"] for w in wins()) == sorted([a, b]), (r, wins()))
    r = nav(accion="leer", navegador="otro")
    check("«el otro navegador» is the one not in front", "contenido 1" in r["text"] and "privada de" in r["text"], r)
    r = nav(accion="leer")
    check("without a name: the one in front", "contenido 2" in r["text"], r)
    r = nav(accion="abrir", navegador=a, privada="no", url=U + "/hoja3.html")
    check("a normal window of a browser with only a private one", r["ok"] and len(wins(False)) == 2 and "Hoja 3" in r["text"], (r, wins()))
    r = nav(accion="abrir", navegador="edge" if "edge" not in ks else "opera", url=U)
    check("one that is not installed: said, nothing opened", not r["ok"] and "no está instalado" in r["text"] and len(wins()) == 3, r)
    return [w["pid"] for w in bm.ventanas()]


SORDO = """<!doctype html><meta charset=utf-8><title>Serie sorda</title><style>body{margin:0}#caja,video{width:900px;height:500px;background:#123}</style>
<div id=caja class="watch-video--player-view"><video id=v autoplay muted loop src="tone.wav"></video><div id=c tabindex=0>controles</div></div>
<p id=o>f:0</p><script>let n=0;c.focus();c.addEventListener('keydown',e=>{e.stopPropagation();n++;o.textContent='f:'+n});setTimeout(()=>v.play(),300)</script>"""


def video():
    """A player that does nothing with «f»: the VIDEO still goes full screen, and what is said is what is seen."""
    (tb.SCRATCH / "site" / "sordo.html").write_text(SORDO)
    check("(the player is there)", nav(accion="abrir", url=U + "/sordo.html", nueva="no")["ok"])
    time.sleep(1.2)
    w = wins()[0]
    x = w["xid"]
    nav(accion="media", op="play")
    fs = lambda: on(lambda: st.by_xid(x).is_fullscreen())  # noqa: E731
    on = st.on_main
    est = lambda: ab.video(x)  # noqa: E731
    check("the window says what its video does", "sonando" in est() and "pantalla completa" not in est(), est())
    r = nav(accion="media", op="pantalla_completa")
    check("navegador media: the video is full screen", r["ok"] and fs() and "pantalla completa" in est(), (r, fs(), est()))
    check("the page did not even get the key", "f:0" in nav(accion="leer")["text"])
    r = desktop.pantalla_completa_video({"ventana": hex(x)})
    check("asked again: already, nothing pressed", r["ok"] and "ya estaba" in r["text"] and "pantalla completa" in est(), r)
    r = desktop.pantalla_completa_video({"ventana": hex(x), "salir": "si"})
    check("and out", r["ok"] and not fs() and "pantalla completa" not in est(), (r, est()))
    r = desktop.ventana_tool({"accion": "pantalla_completa", "ventana": hex(x)})
    check("ventana pantalla_completa with a video playing: the video, too", r["ok"] and "pantalla completa" in est(), (r, est()))
    desktop.pantalla_completa_video({"ventana": hex(x), "salir": "si"})
    on(lambda: st.by_xid(x).set_fullscreen(True))  # the WINDOW is, by somebody else's hand
    espera(fs, 3)
    r = desktop.pantalla_completa_video({"ventana": hex(x)})
    check("the window was full screen and the video was not: now the video", r["ok"] and "pantalla completa" in est(), (r, est()))
    desktop.pantalla_completa_video({"ventana": hex(x), "salir": "si"})
    nav(accion="abrir", url=U + "/hoja1.html", nueva="no")
    r = desktop.ventana_tool({"accion": "pantalla_completa", "ventana": hex(x)})
    check("without a video: the window", r["ok"] and espera(fs, 3) and est() == "", (r, est()))


def cierre():
    """Closing a browser that asks first (all these tabs? leave this page?): she reads it, answers it, and it goes."""
    (tb.SCRATCH / "site" / "salir.html").write_text(
        "<!doctype html><title>Chat</title><input id=i autofocus><script>onbeforeunload=e=>{e.preventDefault();return e.returnValue='x'}</script>")
    nav(accion="abrir", url=U + "/salir.html", nueva="si")
    time.sleep(1)
    x = wins()[0]["xid"]
    st.send_keys(x, "a", "b")  # a page only asks once he has touched it
    time.sleep(.5)
    botones = lambda r: re.findall(r"\[(\d+)\] botón «", r["text"])  # noqa: E731
    r = desktop.run("ventana", {"accion": "cerrar", "ventana": hex(x)})
    check("it did not close: not «ok», the question and its buttons", not r["ok"] and "pregunta «" in r["text"] and len(botones(r)) == 2, r)
    time.sleep(.7)
    r = desktop.run("pulsar", {"id": botones(r)[0]})  # the first one stays, in the three of them
    check("answered «stay»: it is still open and that is what she says", "sigue abierta" in r["text"] and desktop._alive(x), r)
    r = desktop.run("ventana", {"accion": "cerrar", "ventana": hex(x)})
    for _ in range(3):
        if not botones(r):
            break
        time.sleep(.7)
        r = desktop.run("pulsar", {"id": botones(r)[-1]})
    check("answered «leave», as many times as it asks: closed", r["ok"] and "Cerrada" in r["text"] and desktop._alive(x) is None, r)


def main():
    http = tb.start_site()
    for n in range(1, 10):
        (tb.SCRATCH / "site" / f"hoja{n}.html").write_text(PAGE.format(n=n))
    proc, pids = None, []
    try:
        desktop.enable_a11y()
        if MODE == "cerrado":
            pids = cerrado()
        elif MODE.endswith("-solo"):
            proc = solo(KIND)
            guion()
        else:
            tb.INCOGNITO[0] = MODE.endswith("-inco")
            L = tb.LAUNCH[KIND]()
            proc = L.proc
            os.environ["AURA_BROWSER_DIR"] = str(L.run)
            tb.wait_hosts(ab, {KIND})
            time.sleep(1)
            NAV({"accion": "abrir", "url": U + "/hoja1.html", "nueva": "no"})
            video() if MODE.endswith("-video") else cierre() if MODE.endswith("-cierre") else guion(MODE.endswith("-inco"))
    except BaseException as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check("no crash", False, exc)
    finally:
        for p in {*pids, *(w["pid"] for w in bm._wins)}:
            subprocess.run(["kill", "-9", str(p)])
        tb.kill(proc)
        tb.kill(http)
        GLib.idle_add(Gtk.main_quit)


threading.Thread(target=main, daemon=True).start()
Gtk.main()
print("FAILS", fails)
os._exit(bool(fails))
