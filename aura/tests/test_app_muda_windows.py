"""Windows: a desktop app that publishes nothing by UI Automation (a Tk canvas, like a game) is read from its own
picture (PrintWindow + Windows' own OCR, on this PC) and pressed; what covers it does not get in; a click belongs to
the window it was seen in (followed if it moved, refused if it closed); esperar sees a text appear; a text that is
gone is not clicked. Only its own Tk test windows are clicked. No network, no API.
Run: .venv\\Scripts\\python.exe aura\\tests\\test_app_muda_windows.py
With the session locked, putting a window in front is impossible: those checks fail only for that reason (said)."""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if sys.platform != "win32":
    print("skip: Windows only")
    sys.exit(0)
TMP = Path(tempfile.mkdtemp())
os.environ["AURA_DB"] = str(TMP / "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import desktop  # noqa: E402
import ocr  # noqa: E402
import system_tools as st  # noqa: E402
import vista  # noqa: E402

LOG = TMP / "clics.txt"
TK = f'''
import tkinter as tk, sys
r=tk.Tk(); r.title(sys.argv[1]); r.geometry(sys.argv[2]); c=tk.Canvas(r,bg="#2b3a55",highlightthickness=0); c.pack(fill="both",expand=1)
def w(s): open({str(LOG)!r},"a").write(sys.argv[1]+":"+s+"\\n")
for i,t in enumerate(sys.argv[3].split(",")):
    b=c.create_rectangle(40,40+70*i,300,90+70*i,fill="#dfe7f5"); x=c.create_text(170,65+70*i,text=t,font=("Segoe UI",16))
    for o in (b,x): c.tag_bind(o,"<Button-1>",lambda e,t=t:w(t))
if len(sys.argv)>4: r.after(int(sys.argv[4]),lambda:(c.delete("all"),c.create_text(170,65,text="Mundo creado",font=("Segoe UI",16))))
r.attributes("-topmost", 1); r.after(300, lambda: r.attributes("-topmost", 0))
r.mainloop()
'''
fails = 0
skipped = 0
procs = []
LOCKED = st.session_locked()


def check(name, ok, extra="", front=False):
    """front: the check needs a window put in front; with the session locked Windows refuses it."""
    global fails, skipped
    if not ok and front and LOCKED:
        skipped += 1
        print(f"LOCK {name}  (la sesión está bloqueada: Windows no deja poner ventanas delante)", flush=True)
        return
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"), flush=True)


def app(*args):
    procs.append(subprocess.Popen([sys.executable, "-c", TK, *args], stderr=subprocess.DEVNULL))
    for _ in range(150):
        w = next((w for w in st.windows() if w.get_name() == args[0]), None)
        if w is not None:
            time.sleep(0.6)
            return w
        time.sleep(0.1)
    raise RuntimeError(f"no apareció {args[0]}")


def clics():
    time.sleep(0.35)
    t = LOG.read_text().split("\n")[:-1] if LOG.exists() else []
    LOG.unlink(missing_ok=True)
    return t


def idof(text, name):
    ln = next((x for x in text.splitlines() if f"«{name}»" in x), "")
    return ln[1:ln.index("]")] if ln else ""


def body():
    run = desktop.run
    t0 = time.monotonic()
    ocr._start()
    print(f"     reader started in {time.monotonic() - t0:.1f} s ({ocr.lang})")
    juego = app("Juego", "440x330+60+60", "Un jugador,Multijugador,Opciones")
    t0 = time.monotonic()
    r = run("elementos", {"ventana": "Juego"})
    print(f"     first read {time.monotonic() - t0:.2f} s")
    check("an app with no accessibility lists its texts",
          r["ok"] and all(k in r["text"] for k in ("Un jugador", "Multijugador", "Opciones")), r)
    check("its title bar is not read as content", "] «Juego»" not in r["text"], r)
    ids = r["text"]
    r = run("pulsar", {"id": idof(ids, "Multijugador")})
    check("pressing one clicks exactly it", r["ok"] and clics() == ["Juego:Multijugador"], r, front=True)

    app("Encima", "440x330+90+90", "Borrar todo,Otra cosa")
    enc0, _ = desktop._resolve({"ventana": "Encima"})
    t0 = time.monotonic()
    r = run("leer", {"ventana": "Juego"})
    print(f"     covered read {time.monotonic() - t0:.2f} s")
    check("leer gives its text although another window covers it",
          r["ok"] and "Opciones" in r["text"] and "Borrar" not in r["text"], r)
    pic = vista.ventana(juego.hwnd)
    check("its picture is its own size, not the screen's", pic and pic[0].w < 800 and pic[0].h < 600, pic)

    # what was seen in Juego is clicked in Juego although Encima is on top now
    info, _ = desktop._resolve({"ventana": "Juego"})
    own = desktop._own_picture(info)
    jpeg = desktop._jpeg_bgra(own[0].raw, own[0].w, own[0].h) if own else b""
    check("ver_pantalla gets the window's own picture (covered, not brought in front)",
          jpeg[:2] == b"\xff\xd8" and desktop._alive(enc0["xid"])["xid"] != 0, own)
    g = info["geom"]
    desktop._shot_add(info["xid"], g, g)
    rows = desktop._ocr_rows(info)[0]
    p = next(x for x in rows if x["text"] == "Un jugador")
    pt = {"x": p["x"] + p["w"] // 2, "y": p["y"] + p["h"] // 2}
    r = run("clic", pt)
    check("a click lands in the window of its capture, not in the one on top",
          r["ok"] and clics() == ["Juego:Un jugador"], r, front=True)
    enc, _ = desktop._resolve({"ventana": "Encima"})
    desktop._shots.clear()
    st.activate_verified(info["xid"])
    time.sleep(0.2)
    mon = st.monitors()[0]["rect"]
    desktop._shot_add(0, None, mon)
    st.activate_verified(enc["xid"])
    time.sleep(0.2)
    r = run("clic", pt)
    check("the same after a capture of the whole screen", r["ok"] and clics() == ["Juego:Un jugador"], r,
          front=True)
    ctypes.windll.user32.SetWindowPos(info["xid"], 0, 400, 250, 0, 0, 0x0001 | 0x0004 | 0x0010)  # move only
    time.sleep(0.4)
    r = run("clic", pt)
    check("the window moved: the point moves with it", r["ok"] and clics() == ["Juego:Un jugador"], r, front=True)
    procs[0].kill()
    time.sleep(0.5)
    r = run("clic", pt)
    check("its window closed: no click anywhere", not r["ok"] and clics() == [], r)

    app("Cambia", "440x330+520+60", "Crear mundo", "2500")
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
    for _ in range(5):
        vista._last.clear()
        desktop._ocr_rows(cam)
    print(f"     warm read (picture + OCR) {(time.monotonic() - t0) / 5 * 1000:.0f} ms")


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
print("FAILS", fails, "| locked-session skips", skipped if LOCKED else 0)
sys.exit(bool(fails))
