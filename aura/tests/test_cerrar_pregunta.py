#!/usr/bin/python3
"""Closing an app with something not saved: she says what it asks, with its buttons, and never that it is closed.
    aura/tests/aislado.sh 1 /usr/bin/python3 aura/tests/test_cerrar_pregunta.py"""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (aislado.sh (X, Wnck)): se salta en Windows")
    _sys.exit(0)
import os, re, subprocess, sys, threading, time
from pathlib import Path

if os.environ.get("DISPLAY") in (None, ":0") or not os.environ.get("AURA_TEST_DISPLAY"):
    sys.exit("run it inside aislado.sh")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gi
gi.require_version("Gtk", "3.0"), gi.require_version("Wnck", "3.0"), gi.require_version("Atspi", "2.0")
from gi.repository import GLib, Gtk
import desktop
import system_tools as st

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {str(extra)[:700]}"), flush=True)


def main():
    p = None
    try:
        desktop.enable_a11y()
        f = Path(os.environ["XDG_DATA_HOME"]) / "nota.txt"
        f.write_text("hola")
        p = subprocess.Popen(["xed", "--standalone", str(f)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        x = 0
        for _ in range(60):
            time.sleep(.2)
            x = st.on_main(lambda: next((w.get_xid() for w in st.windows() if "nota" in (w.get_name() or "")), 0))
            if x:
                break
        time.sleep(1)
        st.send_keys(x, "a", "b")
        time.sleep(.5)
        r = desktop.run("ventana", {"accion": "cerrar", "ventana": hex(x)})
        b = re.findall(r"\[(\d+)\] botón «", r["text"])
        check("an unsaved document: not closed, what it asks and its buttons", not r["ok"] and "Aún NO" in r["text"] and len(b) >= 2, r)
        check("and she is told to ask him if something would be lost", "pregúntale" in r["text"], r)
        check("nothing was answered for him", desktop._alive(x) is not None and f.read_text().strip() == "hola")
    except BaseException as exc:  # noqa: BLE001
        check("no crash", False, repr(exc))
    finally:
        if p:
            p.kill()
        GLib.idle_add(Gtk.main_quit)


threading.Thread(target=main, daemon=True).start()
Gtk.main()
print("FAILS", fails)
os._exit(bool(fails))
