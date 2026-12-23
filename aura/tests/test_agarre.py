#!/usr/bin/python3
"""A program that keeps the whole keyboard: found, named and made to let go; a lock screen is respected; a stuck key is
released. On a real X server without a screen (Xorg + dummy driver), never the user's."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
XORG = "/usr/lib/xorg/Xorg"
T = Path(tempfile.mkdtemp(prefix="aura-agarre-"))
D = f":{70 + os.getpid() % 25}"
(T / "d.conf").write_text('Section "ServerFlags"\n Option "AutoAddDevices" "false"\nEndSection\nSection "Device"\n Identifier "d"\n'
                          ' Driver "dummy"\nEndSection\nSection "Screen"\n Identifier "s"\n Device "d"\nEndSection\n')
if not os.path.exists(XORG) or not list(Path("/usr/lib/xorg/modules/drivers").glob("dummy*")):
    print("omitida: hace falta Xorg con el controlador dummy")
    sys.exit(0)
srv = subprocess.Popen([XORG, D, "-config", str(T / "d.conf"), "-logfile", str(T / "X.log"), "-noreset", "-novtswitch",
                        "-nolisten", "tcp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
os.environ.update(DISPLAY=D, AURA_XORG_LOG=str(T / "X.log"))
import agarre  # noqa: E402

LADRON = """import tkinter as t, sys
r = t.Tk(); r.geometry("200x100"); r.update()
def coge(): r.focus_force(); r.grab_set_global(); print("cogido", flush=True)
if sys.argv[1] == "menu": r.bind("<Escape>", lambda e: r.grab_release())
r.after(200, coge); r.after(25000, r.destroy); r.mainloop()"""
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("[PASS] " if ok else "[FAIL] ") + name + ("" if ok else f"  -> {extra}"), flush=True)


def ladron(modo, nombre="tozudo.py"):
    f = T / nombre
    f.write_text(LADRON)
    p = subprocess.Popen(["/usr/bin/python3", str(f), modo], stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    return p


try:
    for _ in range(80):
        if subprocess.run(["xdpyinfo"], capture_output=True).returncode == 0:
            break
        time.sleep(0.1)
    check("nothing wrong: nothing touched", agarre.soltar() == (True, "") and "libre" in agarre.frase(), agarre.frase())
    subprocess.run(["setxkbmap", "-layout", "us,es", "-option", "terminate:ctrl_alt_bksp"])
    mapa = subprocess.run(["setxkbmap", "-query"], capture_output=True, text=True).stdout
    p = ladron("tozudo")
    q = agarre.quien()
    check("held, and by whom", agarre.mirar()["tomado"] and q and q["pid"] == p.pid, q)
    check("the diagnosis says it", str(p.pid) in agarre.frase(), agarre.frase())
    ok, txt = agarre.soltar()
    check("taken back", ok and not agarre.mirar()["tomado"] and str(p.pid) in txt, txt)
    check("the program was not killed", p.poll() is None)
    ahora = subprocess.run(["setxkbmap", "-query"], capture_output=True, text=True).stdout
    check("his layouts and options are as they were", ahora == mapa and "us,es" in mapa, ahora)
    p.kill()
    p = ladron("menu")
    ok, txt = agarre.soltar()
    check("a forgotten menu closes with Escape", ok and not agarre.mirar()["tomado"], txt)
    p.kill()
    p = ladron("tozudo", "screensaver.py")
    ok, txt = agarre.soltar()
    check("a lock screen keeps it, and she says who", not ok and agarre.mirar()["tomado"] and "a propósito" in txt, txt)
    p.kill()
    p.wait()
    time.sleep(0.2)
    subprocess.run(["xdotool", "keydown", "super"])
    check("a key left down is seen", agarre.mirar()["pulsadas"] == ["Windows"], agarre.mirar())
    ok, txt = agarre.soltar()
    check("and released", ok and not agarre.mirar()["pulsadas"] and "Windows" in txt, txt)
    t = time.monotonic()
    for _ in range(20):
        agarre.mirar()
    print(f"  mirar: {(time.monotonic() - t) * 50:.1f} ms")
finally:
    srv.terminate()
print("FALLOS:", fails)
sys.exit(1 if fails else 0)
