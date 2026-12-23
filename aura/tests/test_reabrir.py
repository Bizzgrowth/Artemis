#!/usr/bin/python3
"""«Open it again»: what was closed, by her or by him, comes back: an app, its document, a terminal in its folder, a tab, a
whole browser window, a private tab. Real apps and a real browser, throwaway profile, private display.

    aura/tests/aislado.sh 1 env AURA_TEST_ONLY=brave /usr/bin/python3 aura/tests/test_reabrir.py
AURA_TEST_ONLY: apps | brave | chrome | firefox (with the extension) | brave-solo | firefox-solo (without it)."""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (aislado.sh (X, Wnck); en Windows: test_reabrir_windows.py): se salta en Windows")
    _sys.exit(0)
import os
import re as re_
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

MODE = os.environ.get("AURA_TEST_ONLY", "apps")
KIND = MODE.split("-")[0]
if os.environ.get("DISPLAY") != os.environ.get("AURA_TEST_DISPLAY", ":95") or os.environ["DISPLAY"] == ":0":
    sys.exit("run it inside aislado.sh (its own display, window manager and D-Bus)")
if KIND == "apps":
    os.environ["AURA_TEST_ONLY"] = "brave"
else:
    os.environ["AURA_TEST_ONLY"] = KIND
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_browser_bridge as tb  # noqa: E402
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

import aura_browser as ab  # noqa: E402
import browser_map as bm  # noqa: E402
import desktop  # noqa: E402
import reabrir  # noqa: E402
import system_tools as st  # noqa: E402

B = Path(os.environ["XDG_DATA_HOME"])
U = f"http://localhost:{tb.PORT}"
fails, procs = 0, []


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {str(extra)[:900]}"), flush=True)
    return ok


def espera(f, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        v = f()
        if v:
            return v
        time.sleep(0.2)
    return f()


def titles():
    return st.on_main(lambda: [w.get_name() or "" for w in st.windows()])


def hay(t):
    return any(t in x for x in titles())


def apuntada(t, secs=20):
    """Until reabrir has that window noted, under the title it would give it if it closed now: closed before that, it is
    not remembered. How long it takes depends on how busy the computer is."""
    return espera(lambda: st.on_main(lambda: any(t in reabrir._titulo(v, "") for v in reabrir._vivas.values())), secs) or check(
        f"(«{t}» noted while it is open)", False, reabrir._vivas)


def el_cierra(t):
    """He closes it himself, once it is noted: the window manager's close, nothing of Artemis."""
    apuntada(t)
    st.on_main(lambda: next(w for w in st.windows() if t in (w.get_name() or "")).close(0))
    return espera(lambda: not hay(t))


def re(**a):
    t0 = time.monotonic()
    r = reabrir.reabrir(a)
    print(f"     {a} {int((time.monotonic() - t0) * 1000)} ms: {r['text'][:170]!r}", flush=True)
    return r


def apps():
    d = B / "applications"
    d.mkdir(parents=True, exist_ok=True)
    py = B / "fichero.py"
    py.write_text('import gi,sys; gi.require_version("Gtk","3.0"); from gi.repository import Gtk\nw=Gtk.Window(title="Fichero de prueba")\n'
                  'w.connect("destroy",Gtk.main_quit); w.show_all(); Gtk.main()\n')
    (d / "fichero.desktop").write_text(f"[Desktop Entry]\nType=Application\nName=Fichero\nExec=/usr/bin/python3 {py}\n")
    suelto = B / "suelta"
    suelto.write_text(f"#!/bin/sh\nexec /usr/bin/python3 -c \"$(sed 's/Fichero de prueba/App suelta/' {py})\"\n")
    suelto.chmod(suelto.stat().st_mode | stat.S_IXUSR)
    check("nothing closed yet: said", not re()["ok"])
    r = desktop.run("abrir_app", {"nombre": "Fichero"})
    check("(an app of the menu is open)", r["ok"], r)
    apuntada("Fichero de prueba")
    r = desktop.run("ventana", {"accion": "cerrar", "ventana": "Fichero de prueba"})
    check("(she closes it)", r["ok"] and espera(lambda: not hay("Fichero de prueba")), r)
    r = re()
    check("the app she closed comes back", r["ok"] and hay("Fichero de prueba"), (r, titles()))
    r = re()
    check("and it is not offered twice", not r["ok"], r)
    check("(he closes it)", el_cierra("Fichero de prueba"))
    procs.append(subprocess.Popen([str(suelto)], cwd=B))
    espera(lambda: hay("App suelta"))
    el_cierra("App suelta")
    r = re(que="fichero")
    check("by its name, though something else was closed later", r["ok"] and "Fichero" in r["text"] and hay("Fichero de prueba"), r)
    check("it says what else was closed", "App suelta" in r["text"], r)
    r = re()
    check("a program that is not in the menu too", r["ok"] and hay("App suelta"), r)
    if tb.which("xed"):
        doc = B / "carta de prueba.txt"
        doc.write_text("hola")
        procs.append(subprocess.Popen(["xed", str(doc)], stderr=subprocess.DEVNULL))
        check("(a document is open)", espera(lambda: hay("carta de prueba")))
        el_cierra("carta de prueba")
        r = re(que="la carta")
        check("the document he closed comes back, not an empty editor", r["ok"] and espera(lambda: hay("carta de prueba")), (r, titles()))
    r = re(que="algo que no existe")
    check("nothing like that: the list, nothing opened", not r["ok"], r)
    el_cierra("App suelta")
    time.sleep(0.5)
    p = reabrir._ruta()
    check("kept on disk, only for him", p.exists() and stat.S_IMODE(p.stat().st_mode) == 0o600, p)
    reabrir._cerradas.clear()
    reabrir._cargar()
    r = re()
    check("a restart of Artemis does not lose it", r["ok"] and "App suelta" in r["text"] and espera(lambda: hay("App suelta")), r)
    t0 = time.perf_counter()
    st.on_main(lambda: [reabrir._mirar(w) for w in st.windows()])
    n = len(titles())
    ms = (time.perf_counter() - t0) * 1000 / max(1, n)
    check(f"noting a window costs the interface little ({ms:.0f} ms each)", ms < 40, ms)


def urls():
    return ab.navegador({"accion": "pestañas"})["text"]


def navegador(ext):
    espera(lambda: bm.ventanas(), 20)
    for n in (1, 2, 3):
        r = ab.navegador({"accion": "abrir", "url": f"{U}/hoja{n}.html", "nueva": "si"})
        check(f"(page {n} open)", r["ok"], r)
    r = ab.navegador({"accion": "cerrar_pestaña"})
    check("«close this tab» needs no id: the one on screen", r["ok"] and "Hoja 3" in r["text"], r)
    r = re()
    check("the tab she closed comes back", r["ok"] and "Hoja 3" in r["text"] and espera(lambda: "Hoja 3" in urls()), (r, urls()))
    r = ab.navegador({"accion": "ir_pestaña", "tab": "hoja 2"})
    check("a tab by its title, without its id", r["ok"], r)
    st.xdo("key", "ctrl+w")  # he closes it with his keyboard
    check("(he closed it)", espera(lambda: "Hoja 2" not in urls()), urls())
    r = re(que="hoja 2" if ext else "")
    if ext:
        check("the tab HE closed comes back, by its name", r["ok"] and espera(lambda: "Hoja 2" in urls()), (r, urls()))
        r = ab.navegador({"accion": "cerrar_pestaña", "tab": "Hoja 1"})
        ab.navegador({"accion": "cerrar_pestaña", "tab": "Hoja 2"})
        r = re(que="hoja 1")
        check("not the last one: the one he names", r["ok"] and espera(lambda: "Hoja 1" in urls()) and "Hoja 2" not in urls(), (r, urls()))
    # a whole window, with the browser still running
    r = ab.navegador({"accion": "abrir", "ventana": "nueva", "url": f"{U}/hoja5.html"})
    check("(a second window)", r["ok"] and espera(lambda: len(bm.ventanas()) == 2), r)
    ab.navegador({"accion": "abrir", "url": f"{U}/hoja6.html", "nueva": "si"})
    apuntada("Hoja 6")
    w = next(x for x in bm.ventanas() if x["front"])
    r = desktop.run("ventana", {"accion": "cerrar", "ventana": hex(w["xid"])})
    for _ in range(3):  # Brave asks before closing several tabs: answered as she does
        b = re_.findall(r"\[(\d+)\] botón «", r["text"])
        if not b:
            break
        time.sleep(.7)
        r = desktop.run("pulsar", {"id": b[-1]})
    check("(she closes that window)", r["ok"] and espera(lambda: len(bm.ventanas()) == 1), r)
    r = re()
    check("the window comes back with its two pages", r["ok"] and espera(lambda: len(bm.ventanas()) == 2) and espera(
        lambda: all(f"Hoja {n}" in urls() for n in (5, 6))), (r, urls()))
    # private: remembered for a while, never written down
    r = ab.navegador({"accion": "abrir", "privada": "si", "url": f"{U}/hoja7.html"})
    r = ab.navegador({"accion": "abrir", "privada": "si", "url": f"{U}/hoja8.html", "nueva": "si"})
    check("(two private pages)", r["ok"], r)
    r = ab.navegador({"accion": "cerrar_pestaña", "privada": "si"})
    check("(she closes one)", r["ok"], r)
    r = re()
    check("the private tab comes back, in the private window", r["ok"] and r.get("privado") and espera(
        lambda: "Hoja 8" in ab.navegador({"accion": "pestañas", "privada": "si"})["text"]), (r, urls()))
    ab.navegador({"accion": "cerrar_pestaña", "privada": "si"})
    time.sleep(0.5)
    check("no private page on disk", "hoja8" not in (reabrir._ruta().read_text() if reabrir._ruta().exists() else ""))


def main():
    http = proc = None
    try:
        desktop.enable_a11y()
        st.on_main(reabrir.vigilar)
        if MODE == "apps":
            apps()
        else:
            http = tb.start_site()
            for n in range(1, 10):
                (tb.SCRATCH / "site" / f"hoja{n}.html").write_text(f"<!doctype html><meta charset=utf-8><title>Hoja {n}</title><h1>Hoja {n}</h1>")
            if MODE.endswith("-solo"):
                import importlib.util
                src = Path(__file__).with_name("test_navegadores_mapa.py").read_text().split("threading.Thread(target=main")[0]
                m = type(sys)("mapa")
                m.__file__ = str(Path(__file__).with_name("test_navegadores_mapa.py"))
                exec(compile(src, m.__file__, "exec"), m.__dict__)  # noqa: S102  (its launcher, not its run)
                proc = m.solo(KIND)
            else:
                L = tb.LAUNCH[KIND]()
                proc = L.proc
                os.environ["AURA_BROWSER_DIR"] = str(L.run)
                tb.wait_hosts(ab, {KIND})
            navegador(not MODE.endswith("-solo"))
    except BaseException as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check("no crash", False, exc)
    finally:
        for p in {w["pid"] for w in bm._wins}:
            subprocess.run(["kill", "-9", str(p)])
        for p in procs:
            p.kill()
        tb.kill(proc)
        tb.kill(http)
        GLib.idle_add(Gtk.main_quit)


threading.Thread(target=main, daemon=True).start()
Gtk.main()
print("FAILS", fails)
os._exit(bool(fails))
