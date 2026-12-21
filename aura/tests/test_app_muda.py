#!/usr/bin/python3
"""Linux: desktop apps on a private Xvfb with a window manager. One that publishes nothing (a Tk canvas, like a game)
is read from its own picture (RapidOCR, on this PC) and pressed; what covers it does not get in; a click belongs to
the window it was seen in (followed if it moved, refused if it closed); esperar sees a text appear; a text that is
gone is not clicked. Real windows, real clicks on the private display, no network, no API.
Run: /usr/bin/python3 aura/tests/test_app_muda.py   (AURA_OCR_PYTHON = a python with rapidocr, default the .venv)
Windows: tests/test_app_muda_windows.py."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

if sys.platform != "linux":
    print("skip: Linux only (Windows: test_app_muda_windows.py)")
    sys.exit(0)
D = os.environ.get("AURA_TEST_DISPLAY", ":94")
TMP = Path(tempfile.mkdtemp())
if os.environ.get("_MUDA") != "1":
    if not shutil.which("Xvfb") or not shutil.which("metacity"):
        print("skip: Xvfb/metacity missing")
        sys.exit(0)
    xv = subprocess.Popen(["Xvfb", D, "-screen", "0", "1280x800x24"], stderr=subprocess.DEVNULL)
    time.sleep(1)
    env = {k: v for k, v in os.environ.items() if "KEY" not in k}
    env.update(DISPLAY=D, _MUDA="1", AURA_DB=str(TMP / "aura.db"), GDK_BACKEND="x11")
    env.pop("NO_AT_BRIDGE", None)
    env.pop("WAYLAND_DISPLAY", None)
    wm = subprocess.Popen(["metacity", "--no-composite"], env=env, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.2)
        sys.exit(subprocess.run([sys.executable, __file__], env=env, timeout=150).returncode)
    finally:
        wm.kill()
        xv.kill()

assert os.environ["DISPLAY"] != ":0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import desktop  # noqa: E402
import ocr  # noqa: E402
import vista  # noqa: E402

if not ocr.disponible():
    print(f"skip: no local reader ({ocr.PY} without rapidocr; set AURA_OCR_PYTHON)")
    sys.exit(0)


def _tk_python() -> str:
    """A Python with tkinter for the test windows (the system one may have none)."""
    for py in (sys.executable, os.path.expanduser("~/aura-venv/bin/python"), str(ocr.PY), "/usr/bin/python3"):
        if py and os.path.exists(py) and subprocess.run([py, "-c", "import tkinter"], capture_output=True).returncode == 0:
            return py
    print("skip: no Python with tkinter")
    sys.exit(0)


TKPY = _tk_python()
LOG = TMP / "clics.txt"
TK = f'''
import tkinter as tk, sys
r=tk.Tk(); r.title(sys.argv[1]); r.geometry(sys.argv[2]); c=tk.Canvas(r,bg="#2b3a55"); c.pack(fill="both",expand=1)
def w(s): open({str(LOG)!r},"a").write(sys.argv[1]+":"+s+"\\n")
for i,t in enumerate(sys.argv[3].split(",")):
    b=c.create_rectangle(40,40+70*i,260,85+70*i,fill="#dfe7f5"); x=c.create_text(150,62+70*i,text=t,font=("DejaVu Sans",16))
    for o in (b,x): c.tag_bind(o,"<Button-1>",lambda e,t=t:w(t))
if len(sys.argv)>4: r.after(int(sys.argv[4]),lambda:(c.delete("all"),c.create_text(150,62,text="Mundo creado",font=("DejaVu Sans",16))))
r.mainloop()
'''
fails = 0
procs = []


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"), flush=True)


def app(*args):
    procs.append(subprocess.Popen([TKPY, "-c", TK, *args], stderr=subprocess.DEVNULL))
    time.sleep(1.5)
    return procs[-1]


def clics():
    time.sleep(0.3)
    t = LOG.read_text().split("\n")[:-1] if LOG.exists() else []
    LOG.unlink(missing_ok=True)
    return t


def idof(text, name):
    ln = next((x for x in text.splitlines() if f"«{name}»" in x), "")
    return ln[1:ln.index("]")] if ln else ""


def body():
    run = desktop.run
    app("Juego", "420x330+60+60", "Un jugador,Multijugador,Opciones")
    t0 = time.monotonic()
    r = run("elementos", {"ventana": "Juego"})
    check("an app with no accessibility lists its texts",
          r["ok"] and all(k in r["text"] for k in ("Un jugador", "Multijugador", "Opciones")), r)
    print(f"     first read {time.monotonic() - t0:.1f} s (starts the reader)")
    ids = r["text"]
    r = run("pulsar", {"id": idof(ids, "Multijugador")})
    check("pressing one clicks exactly it", r["ok"] and clics() == ["Juego:Multijugador"], r)
    app("Encima", "420x330+80+80", "Borrar todo,Otra cosa")
    enc0, _ = desktop._resolve({"ventana": "Encima"})
    t0 = time.monotonic()
    r = run("leer", {"ventana": "Juego"})
    print(f"     covered read {time.monotonic() - t0:.1f} s")
    check("leer gives its text, not the window on top", r["ok"] and "Opciones" in r["text"]
          and "Borrar" not in r["text"], r)
    # what was seen in Juego is clicked in Juego although Encima is on top now
    info, _ = desktop._resolve({"ventana": "Juego"})
    own = desktop._own_picture(info)
    jpeg = desktop.on_main(desktop._jpeg, own[0].pixbuf) if own else b""
    check("ver_pantalla gets the window's own picture (covered, not brought in front)",
          jpeg[:2] == b"\xff\xd8" and desktop._alive(enc0["xid"])["xid"] != 0, own)
    g = info["geom"]
    desktop._shot_add(info["xid"], g, g)
    rows = desktop._ocr_rows(info)[0]
    p = next(x for x in rows if x["text"] == "Un jugador")
    pt = {"x": p["x"] + p["w"] // 2, "y": p["y"] + p["h"] // 2}
    r = run("clic", pt)
    check("a click lands in the window of its capture, not in the one on top",
          r["ok"] and clics() == ["Juego:Un jugador"], r)
    enc, _ = desktop._resolve({"ventana": "Encima"})
    desktop._shots.clear()
    desktop.st.activate_verified(info["xid"])
    time.sleep(0.2)
    desktop._shot_add(0, None, (0, 0, 1280, 800))
    desktop.st.activate_verified(enc["xid"])
    r = run("clic", pt)
    check("the same after a capture of the whole screen", r["ok"] and clics() == ["Juego:Un jugador"], r)
    subprocess.run(["xdotool", "windowmove", hex(info["xid"]), "300", "200"], check=False)
    time.sleep(0.3)
    r = run("clic", pt)
    check("the window moved: the point moves with it", r["ok"] and clics() == ["Juego:Un jugador"], r)
    procs[0].kill()
    time.sleep(0.4)
    r = run("clic", pt)
    check("its window closed: no click anywhere", not r["ok"] and clics() == [], r)
    app("Cambia", "420x330+500+60", "Crear mundo", "2500")
    r = run("elementos", {"ventana": "Cambia"})
    n = idof(r["text"], "Crear mundo")
    check("the text to press is listed", bool(n), r)
    r = run("esperar", {"que": "texto", "valor": "mundo creado", "ventana": "Cambia", "timeout": "8"})
    check("esperar sees a text appear in such an app", r["ok"], r)
    if n:
        desktop._elements[int(n)]["t"] -= 60
        r = run("pulsar", {"id": n})
        check("a text that is gone is not clicked", not r["ok"] and clics() == [], r)
    cam, _ = desktop._resolve({"ventana": "Cambia"})
    t0 = time.monotonic()
    for _ in range(3):
        vista._last.clear()
        desktop._ocr_rows(cam)
    print(f"     warm read (picture + OCR) {(time.monotonic() - t0) / 3 * 1000:.0f} ms")


def main():
    try:
        body()
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check("no crash", False, exc)
    finally:
        for p in procs:
            p.kill()
        ocr.parar()
        GLib.idle_add(Gtk.main_quit)


threading.Thread(target=main, daemon=True).start()
Gtk.main()
print("FAILS", fails)
sys.exit(bool(fails))
