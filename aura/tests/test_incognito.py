#!/usr/bin/python3
"""A private window of a real Brave (throwaway profile, private Xvfb with a window manager, local pages, fake vault):
navegador opens it, says it cannot enter, and the vault logs in there through accessibility."""
import os
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.environ.get("AURA_TEST_DISPLAY", ":95")
if os.environ.get("_INCO") != "1":
    xv = subprocess.Popen(["Xvfb", D, "-screen", "0", "1280x900x24"], stderr=subprocess.DEVNULL)
    time.sleep(1)
    env = {k: v for k, v in os.environ.items() if "KEY" not in k}
    env.update(DISPLAY=D, _INCO="1", AURA_DB=os.path.join(tempfile.mkdtemp(), "aura.db"), AURA_TEST_DISPLAY=D,
               AURA_TEST_PORT=env.get("AURA_TEST_PORT", "18995"), AURA_TEST_ONLY="brave")
    wm = subprocess.Popen(["metacity", "--no-composite"], env=env, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        sys.exit(subprocess.run([sys.executable, __file__], env=env, timeout=110).returncode)
    finally:
        wm.kill()
        xv.kill()

assert os.environ["DISPLAY"] != ":0"
sys.path.insert(0, HERE)
import test_boveda_navegador as tv  # noqa: E402  (its pages and its fake vault)
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import boveda  # noqa: E402
import desktop  # noqa: E402

FUERA = boveda._fuera
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {str(extra)[:700]}"), flush=True)


def body():
    V = type("V", (tv.Vault,), {"KINDS": ("brave",)})
    V.setUpClass()
    boveda._fuera = FUERA
    ab = V.ab
    real = subprocess.Popen

    def solo_prueba(cmd, *a, **k):  # never his own browser (without its profile it opened there)
        if "--incognito" in cmd and not any(str(x).startswith("--user-data-dir=" + str(tv.tb.SCRATCH)) for x in cmd):
            raise OSError("would open in the real browser")
        return real(cmd, *a, **k)

    subprocess.Popen = solo_prueba
    chk = [ab._profile_args(c) for c in (
        "/opt/b/brave --user-data-dir=/tmp --no-first-run about:blank", "/opt/b/brave --x --user-data-dir=/tmp about:blank",
        "/opt/b/brave --user-data-dir=/no/existe", "brave\0--user-data-dir=/a b\0--x", "firefox\0-profile\0/p q", "/opt/b/brave --y")]
    check("the profile is read in every form", chk == [["--user-data-dir=/tmp"], ["--user-data-dir=/tmp"], None,
                                                       ["--user-data-dir=/a b"], ["-profile", "/p q"], []], chk)
    try:
        check("a normal window in front is not private", not ab.privada())
        r = ab.navegador({"accion": "tecla", "tecla": "ctrl+shift+n"})
        check("the browser's own shortcut is refused with the right way", not r["ok"] and "privada=si" in r["text"], r)
        r = ab.navegador({"accion": "abrir", "privada": "si", "url": tv.L + "/login.html"})
        check("a private window opens", r["ok"] and "ventana privada" in r["text"], r)
        time.sleep(2.5)
        ab.sys.modules["browser_map"]._info.clear()  # told by the browser itself, also when he opened it by hand
        check("it is recognised as private", ab.privada())
        r = ab.navegador({"accion": "leer"})
        check("reading reads it, never the normal window", r["ok"] and "ventana privada" in r["text"] and "Entrar" in r["text"], r)
        r = desktop.run("elementos", {})
        check("elementos lists its page", "Entrar" in r["text"] and "contraseña" in r["text"], r)
        check("the browser's name does not send it to the normal window", (FUERA({"navegador": "brave"}) or {}).get("xid") == desktop._target_xid)
        a = {"accion": "usar"}
        why = boveda.previo(a)
        check("the vault picks the account of that site", why == "" and boveda.categoria(a) == "boveda_cuenta", why or a)
        r = boveda.usar(a)
        check("and fills it", r["ok"] and "clave, usuario" in r["text"], r)
        time.sleep(0.4)
        t = desktop.run("leer", {})["text"]
        check("both values arrived whole", "ana@localhost.test"[::-1] in t and "Clave-ñ-1!"[::-1] in t, t)
        check("and nothing went into the normal window", "ana@" not in str(ab.call("read", {}).get("data")))
    finally:
        V.tearDownClass()


def main():
    try:
        body()
    except BaseException as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check("no crash", False, exc)
    finally:
        GLib.idle_add(Gtk.main_quit)


threading.Thread(target=main, daemon=True).start()
Gtk.main()
print("FAILS", fails)
os._exit(bool(fails))
