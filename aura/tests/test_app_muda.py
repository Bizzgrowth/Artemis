#!/usr/bin/python3
"""Desktop apps on a private Xvfb with a window manager: one that publishes nothing (Tk canvas, like a game) is read
from its own picture and pressed; a click belongs to the window it was seen in; codes over one-character boxes;
passwords never shown; the vault in a desktop app. Real windows, real clicks, no network, no real vault."""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

D = os.environ.get("AURA_TEST_DISPLAY", ":94")
TMP = Path(tempfile.mkdtemp())
if os.environ.get("_MUDA") != "1":
    xv = subprocess.Popen(["Xvfb", D, "-screen", "0", "1280x800x24"], stderr=subprocess.DEVNULL)
    time.sleep(1)
    env = {k: v for k, v in os.environ.items() if "KEY" not in k}
    env.update(DISPLAY=D, _MUDA="1", AURA_DB=str(TMP / "aura.db"), GDK_BACKEND="x11")
    env.pop("NO_AT_BRIDGE", None)
    wm = subprocess.Popen(["metacity", "--no-composite"], env=env, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.2)
        sys.exit(subprocess.run([sys.executable, __file__], env=env, timeout=110).returncode)
    finally:
        wm.kill()
        xv.kill()

assert os.environ["DISPLAY"] != ":0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import boveda  # noqa: E402
import desktop  # noqa: E402
import store  # noqa: E402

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
GTK = f'''
import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk
w=Gtk.Window(title="Acceso"); w.set_default_size(420,260); v=Gtk.VBox(spacing=8); w.add(v)
m=Gtk.Entry(); p=Gtk.Entry(); p.set_visibility(False); p.set_input_purpose(Gtk.InputPurpose.PASSWORD)
v.pack_start(m,0,0,0); v.pack_start(p,0,0,0); h=Gtk.HBox(spacing=6); v.pack_start(h,0,0,0); bs=[]
for i in range(6):
    e=Gtk.Entry(); e.set_max_length(1); e.set_width_chars(1); e.set_max_width_chars(1); bs.append(e); h.pack_start(e,0,0,0)
def adv(e,i):
    if e.get_text() and i<5: bs[i+1].grab_focus()
for i,e in enumerate(bs): e.connect("changed",adv,i)
def dump(*a): open({str(TMP / "campos.txt")!r},"w").write("|".join([m.get_text(),p.get_text(),"".join(b.get_text() or "_" for b in bs)])); return True
from gi.repository import GLib; GLib.timeout_add(100,dump); w.connect("destroy",Gtk.main_quit); w.show_all(); Gtk.main()
'''
fails = 0
procs = []


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"), flush=True)


def app(code, *args):
    antes = {w.get_xid() for w in desktop.st.on_main(desktop.st.todas)}
    procs.append(subprocess.Popen([sys.executable, "-c", code, *args], stderr=subprocess.DEVNULL))
    end = time.monotonic() + 15  # a loaded machine opens it late: that is not her
    while time.monotonic() < end and not {w.get_xid() for w in desktop.st.on_main(desktop.st.todas)} - antes:
        time.sleep(0.1)
    time.sleep(1.0)
    return procs[-1]


def clics():
    time.sleep(0.25)
    t = LOG.read_text().split("\n")[:-1] if LOG.exists() else []
    LOG.unlink(missing_ok=True)
    return t


def campos():
    time.sleep(0.35)
    return (TMP / "campos.txt").read_text().split("|")


def idof(text, name):
    ln = next((x for x in text.splitlines() if f"«{name}»" in x), "")
    return ln[1:ln.index("]")] if ln else ""


def body():
    run = desktop.run
    app(TK, "Juego", "420x330+60+60", "Un jugador,Multijugador,Opciones")
    t0 = time.monotonic()
    r = run("elementos", {"ventana": "Juego"})
    check("an app with no accessibility lists its texts", r["ok"] and all(k in r["text"] for k in ("Un jugador", "Multijugador", "Opciones")), r)
    print(f"     first read {time.monotonic() - t0:.1f} s")
    ids = r["text"]
    r = run("pulsar", {"id": idof(ids, "Multijugador")})
    check("pressing one clicks exactly it", r["ok"] and clics() == ["Juego:Multijugador"], r)
    run("clic", {"x": 1200, "y": 700})
    app(TK, "Encima", "420x330+80+80", "Borrar todo,Otra cosa")
    t0 = time.monotonic()
    r = run("leer", {"ventana": "Juego"})
    print(f"     covered read {time.monotonic() - t0:.1f} s")
    info, _ = desktop._resolve({"ventana": "Juego"})
    check("leer gives the text too", "Opciones" in r["text"], r)
    # what was seen in Juego is clicked in Juego although Encima is on top now
    g = info["geom"]
    desktop._shot_add(info["xid"], g, g)
    rows = desktop._ocr_rows(info)[0]
    p = next(x for x in rows if x["text"] == "Un jugador")
    pt = {"x": p["x"] + p["w"] // 2, "y": p["y"] + p["h"] // 2}
    r = run("clic", pt)
    check("a click lands in the window of its capture, not in the one on top", r["ok"] and clics() == ["Juego:Un jugador"], r)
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
    app(TK, "Cambia", "420x330+500+60", "Crear mundo", "2500")
    r = run("elementos", {"ventana": "Cambia"})
    n = idof(r["text"], "Crear mundo")
    r = run("esperar", {"que": "texto", "valor": "mundo creado", "ventana": "Cambia", "timeout": "8"})
    check("esperar sees a text appear in such an app", r["ok"], r)
    desktop._elements[int(n)]["t"] -= 60
    r = run("pulsar", {"id": n})
    check("a text that is gone is not clicked", not r["ok"], r)
    r = run("ventana", {"accion": "mitad_izquierda", "ventana": "Cambia"})
    g = desktop._resolve({"ventana": "Cambia"})[0]["geom"]  # (metacity adds the title bar twice: not r["ok"])
    check("a window goes to the left half", g[0] < 40 and abs(g[2] - 640) < 40, (r, g))
    r = run("ventana", {"accion": "minimizar", "ventana": "Cambia"})
    time.sleep(0.4)
    r = run("elementos", {"ventana": "Cambia"})
    check("minimised: reads it or says it is minimised", r["ok"] or "accion=enfocar" in r["text"], r)
    run("ventana", {"accion": "enfocar", "ventana": "Cambia"})
    time.sleep(0.4)
    r = run("elementos", {"ventana": "Cambia"})
    check("and after enfocar it reads it", r["ok"] and "Mundo creado" in r["text"], r)

    app(GTK)
    r = run("elementos", {"ventana": "Acceso"})
    acc = [ln[1:ln.index("]")] for ln in r["text"].splitlines() if ln.startswith("[")]
    check("the login app publishes its fields", len(acc) == 8, r)
    r = run("escribir", {"id": acc[4], "texto": "482 913"})  # given the third box: a whole code starts at the first
    check("a code goes one character per box, from the first", r["ok"] and campos()[2] == "482913", (r, campos()))
    r = run("escribir", {"id": acc[2], "texto": "570164"})
    check("a new code replaces the old one", r["ok"] and campos()[2] == "570164", (r, campos()))
    sec = "Prueba-larga-77"
    store.event("utterance", {"text": f"la clave es {sec}"}, f"la clave es {sec}")
    store.event("utterance", {"text": "otra cosa normal"}, "otra cosa normal")
    r = run("escribir", {"id": acc[1], "texto": sec})
    check("a password is written but not repeated", r["ok"] and campos()[1] == sec and sec not in r["text"], r)
    store.event("tool", {"args": {"texto": sec}}, f"escribir {sec}")
    rows = store.query("SELECT text, data FROM events")
    check("and it is nowhere in the log, before or after", rows and not any(sec in f"{x['text']}{x['data']}" for x in rows)
          and any("otra cosa normal" in x["text"] for x in rows), rows)
    check("nor in its search index", not store.query("SELECT rowid FROM events_fts WHERE events_fts MATCH 'larga'")
          and store.query("SELECT rowid FROM events_fts WHERE events_fts MATCH 'normal'"))

    class Falso:
        def todas(self):
            return [{"id": "1", "tipo": "cuenta", "nombre": "Correo", "usuario": "ana@ejemplo.test", "clave": "Clave-ñ-1!¿", "sitios": ["ejemplo.test"]}]

    boveda._store, boveda._meta = Falso(), None
    r = boveda.usar(dict(a := {"accion": "usar", "ventana": "Acceso"}))
    check("the vault never guesses an app he did not name an entry for", not r["ok"] and campos()[1] == sec, r)
    a = {"accion": "usar", "ventana": "Acceso", "nombre": "correo"}
    check("in an app it always asks, saying where", boveda.previo(a) == "" and boveda.categoria(a) == "boveda_tarjeta"
          and "no está en su ficha" in boveda.describir(a), a)
    check("not without his yes", not boveda.usar(dict(a))["ok"] and campos()[1] == sec)
    r = boveda.usar({**a, "_aprobado": True})
    check("then it fills user and password", r["ok"] and campos()[:2] == ["ana@ejemplo.test", "Clave-ñ-1!¿"]
          and "Clave" not in r["text"], (r, campos()))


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
        GLib.idle_add(Gtk.main_quit)


threading.Thread(target=main, daemon=True).start()
Gtk.main()
print("FAILS", fails)
sys.exit(bool(fails))
