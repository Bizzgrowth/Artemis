#!/usr/bin/python3
"""Everyday tasks in real apps of several toolkits (GTK, Qt, Tk) on a private Xvfb, through the same tools she uses:
calculate, write and save a document, change a preference, choose from a drop-down and a context menu, drag, hover.
Every result must say what really changed. An app that is not installed is skipped."""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (pantalla X y AT-SPI): se salta en Windows")
    _sys.exit(0)
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

if os.environ.get("_REALES") != "1":
    D = os.environ.get("AURA_TEST_DISPLAY", ":95")
    B = Path(tempfile.mkdtemp(prefix="aura-reales-"))
    for d in ("run", "conf", "data", "casa"):
        (B / d).mkdir(mode=0o700)
    env = {k: v for k, v in os.environ.items() if not re.search("KEY|TOKEN|SECRET|PASSW", k)}
    for k in ("NO_AT_BRIDGE", "WAYLAND_DISPLAY", "AT_SPI_BUS_ADDRESS", "DBUS_SESSION_BUS_ADDRESS", "PULSE_SERVER"):
        env.pop(k, None)
    env.update(DISPLAY=D, _REALES="1", _BASE=str(B), AURA_DB=str(B / "aura.db"), GDK_BACKEND="x11", LANGUAGE="es",
               XDG_RUNTIME_DIR=str(B / "run"), XDG_CONFIG_HOME=str(B / "conf"), XDG_DATA_HOME=str(B / "data"))
    xv = None
    import socket
    with socket.socket(socket.AF_UNIX) as x:  # the file of a dead display may still be there
        viva = x.connect_ex(f"/tmp/.X11-unix/X{D[1:]}") == 0
    if not viva:
        xv = subprocess.Popen(["Xvfb", D, "-screen", "0", "1366x900x24"], stderr=subprocess.DEVNULL)
        time.sleep(1)
    # the window manager inside the same session: outside it starts another accessibility bus and apps register in either
    env["_WM"] = "1" if xv else ""
    time.sleep(0.8)
    try:
        sys.exit(subprocess.run(["dbus-run-session", "--", sys.executable, __file__, *sys.argv[1:]], env=env, timeout=140,
                                stderr=subprocess.DEVNULL if not os.environ.get("VER") else None).returncode)
    finally:
        if xv:
            xv.terminate()  # so that it takes its socket away
            xv.wait(5)
        shutil.rmtree(B, ignore_errors=True)

assert os.environ["DISPLAY"] != ":0"
if os.environ.get("_WM"):
    subprocess.Popen(["metacity", "--no-composite"], stderr=subprocess.DEVNULL)
    time.sleep(0.8)
B = Path(os.environ["_BASE"])
os.environ["HOME"] = str(B / "casa")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import desktop  # noqa: E402

LOG = B / "hechos.txt"
GTK = '''
import gi, sys; gi.require_version("Gtk","3.0"); from gi.repository import Gtk, Gdk
def log(s): open(sys.argv[1],"a").write(s+"\\n")
w=Gtk.Window(title="Taller"); w.set_default_size(760,620); w.move(20,20); v=Gtk.VBox(spacing=4); w.add(v)
mb=Gtk.MenuBar(); m=Gtk.MenuItem(label="Archivo"); sub=Gtk.Menu(); m.set_submenu(sub); mb.append(m); v.pack_start(mb,0,0,0)
def prefs(*a):
    d=Gtk.Dialog(title="Ajustes del taller",transient_for=w,modal=True); d.add_buttons("Cancelar",0,"Aceptar",1); s=Gtk.Switch(); h=Gtk.HBox()
    h.pack_start(Gtk.Label(label="Modo oscuro"),0,0,0); h.pack_end(s,0,0,0); d.get_content_area().add(h)
    s.connect("notify::active",lambda s,_p:log("oscuro:%s"%s.get_active())); d.connect("response",lambda d,r:(log("resp:%s"%r),d.destroy())); d.show_all()
for t in ("Nuevo","Ajustes"):
    i=Gtk.MenuItem(label=t); i.connect("activate",prefs if t=="Ajustes" else lambda *_a:log("nuevo")); sub.append(i)
tb=Gtk.HBox(); v.pack_start(tb,0,0,0)
def but(name,f=None,icon=None,tip=None):
    b=Gtk.Button.new_from_icon_name(icon,2) if icon else Gtk.Button(label=name); b.set_tooltip_text(tip); tb.pack_start(b,0,0,0)
    if f: b.connect("clicked",f)
    return b
but("",lambda b:log("mas"),"list-add","Crear nota nueva"); but("Sordo")
def ask(*a):
    d=Gtk.MessageDialog(transient_for=w,modal=True,buttons=Gtk.ButtonsType.YES_NO,text="¿Sobrescribir el archivo?"); d.connect("response",lambda d,r:(log("si" if r==-8 else "no"),d.destroy())); d.show()
but("Guardar",ask)
T=[Gtk.TargetEntry.new("text/plain",0,0)]
a=but("Tarjeta",tip="Arrástrame"); a.drag_source_set(Gdk.ModifierType.BUTTON1_MASK,T,Gdk.DragAction.COPY); a.connect("drag-data-get",lambda w,c,d,i,t:d.set_text("tarjeta",-1))
z=but("Hecho"); z.drag_dest_set(Gtk.DestDefaults.ALL,T,Gdk.DragAction.COPY); z.connect("drag-data-received",lambda w,c,x,y,d,i,t:(log("soltado:"+d.get_text()),z.set_label("Hecho (1)")))
h=Gtk.HBox(); h.pack_start(Gtk.Label(label="Color"),0,0,4); c=Gtk.ComboBoxText(); [c.append_text(x) for x in ("Rojo","Verde","Azul")]; c.set_active(0)
c.connect("changed",lambda c:log("color:"+c.get_active_text())); h.pack_start(c,1,1,0); v.pack_start(h,0,0,0)
s=Gtk.Scale.new_with_range(0,0,200,1); s.connect("value-changed",lambda s:log("valor:%d"%s.get_value())); v.pack_start(s,0,0,0)
sp=Gtk.Spinner(); sp.start(); sp.set_size_request(60,40); v.pack_start(sp,0,0,0)
sw=Gtk.ScrolledWindow(); lb=Gtk.ListBox(); sw.add(lb); v.pack_start(sw,1,1,0)
for k in range(40):
    r=Gtk.ListBoxRow(); q=Gtk.HBox(); q.pack_start(Gtk.Label(label=f"Nota {k+1}"),0,0,0); b=Gtk.Button(label="Borrar")
    b.connect("clicked",lambda b,k=k:log(f"borrar:{k+1}")); q.pack_end(b,0,0,0); r.add(q); lb.add(r)
def bp(l,e):
    if e.button==3:
        l.m=Gtk.Menu(); y=l.get_row_at_y(int(e.y)).get_index()+1
        for t in ("Renombrar","Duplicar"):
            i=Gtk.MenuItem(label=t); i.connect("activate",lambda i,t=t:log(f"{t}:{y}")); l.m.append(i)
        l.m.show_all(); l.m.popup_at_pointer(e)
lb.connect("button-press-event",bp)
w.connect("destroy",Gtk.main_quit); w.show_all(); Gtk.main()
'''
TK = '''
import tkinter as tk
r=tk.Tk(); r.title("Animada"); r.geometry("500x300+60+60"); c=tk.Canvas(r,bg="#2b3a55"); c.pack(fill="both",expand=1)
c.create_rectangle(40,40,260,90,fill="#dfe7f5"); c.create_text(150,65,text="Puerta falsa",font=("DejaVu Sans",16))
b=c.create_rectangle(40,140,260,190,fill="#dfe7f5"); t=c.create_text(150,165,text="Abrir cofre",font=("DejaVu Sans",16))
for o in (b,t): c.tag_bind(o,"<Button-1>",lambda e:c.create_text(380,165,text="Tesoro hallado",font=("DejaVu Sans",16),fill="white"))
k=c.create_oval(400,30,430,60,fill="red"); n=[0]
def go(): n[0]=(n[0]+7)%60; c.coords(k,400+n[0]//2,30,430+n[0]//2,60); r.after(30,go)
go(); r.mainloop()
'''
ARBOL = '''
import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk, GLib
w=Gtk.Window(title="Pendientes"); w.set_default_size(500,400); n=Gtk.Notebook(); w.add(n); s=Gtk.TreeStore(str,bool,str)
for a in ("Casa","Trabajo"):
    i=s.append(None,[a,False,"carpeta"])
    for b in ("Luz","Agua"): s.append(i,[a+" "+b,False,"nota"])
t=Gtk.TreeView(model=s); r=Gtk.CellRendererToggle(); r.connect("toggled",lambda r,p:s.set_value(s.get_iter(p),1,not s[p][1]))
for c in (Gtk.TreeViewColumn("Nombre",Gtk.CellRendererText(),text=0),Gtk.TreeViewColumn("Hecho",r,active=1),Gtk.TreeViewColumn("Tipo",Gtk.CellRendererText(),text=2)): t.append_column(c)
n.append_page(t,Gtk.Label(label="Tareas")); o=Gtk.Overlay(); b=Gtk.Button(label="Avisar"); o.add(b); v=Gtk.Revealer(); v.set_valign(1)
v.add(Gtk.Label(label="Guardado correctamente")); o.add_overlay(v); b.connect("clicked",lambda b:v.set_reveal_child(True)); n.append_page(o,Gtk.Label(label="Avisos"))
w.show_all(); Gtk.main()
'''
fails, procs, T0 = 0, [], time.monotonic()


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"), flush=True)


def app(*argv, wait="", secs=9.0, env=None):
    procs.append(subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, **(env or {})}))
    r = desktop.run("esperar", {"que": "ventana", "valor": wait, "timeout": str(secs)})
    time.sleep(0.5)
    return r["ok"]


def cerrar():
    procs[-1].kill()
    procs[-1].wait()
    time.sleep(0.3)


def run(name, **a):
    r = desktop.run(name, a)
    if os.environ.get("VER"):
        print(f">>> {name} {a}\n{r['text'][:1500]}", flush=True)
    return r


def idof(r, name, role=""):
    m = re.search(r"\[(\d+)\] " + role + r"[^\[«]*«" + name, r["text"] if isinstance(r, dict) else r)
    return m.group(1) if m else ""


def hechos():
    time.sleep(0.15)
    t = LOG.read_text().split("\n")[:-1] if LOG.exists() else []
    LOG.unlink(missing_ok=True)
    return t


def taller():
    if not app(sys.executable, "-c", GTK, str(LOG), wait="taller"):
        return check("the test app opens", False)
    e = run("elementos", ventana="Taller")
    check("an icon-only button is told by its tooltip or description", re.search(r"botón «(Crear nota|Añadir)", e["text"]), e)
    check("a list says how many rows it has", "40 filas" in e["text"], e)
    check("repeated buttons go with their row", re.search(r"«Nota 3» · \[\d+\] botón «Borrar»", e["text"]), e)
    check("a drop-down says its choices and what it is for", "opciones: Rojo, Verde, Azul" in e["text"] and "«Color»" in e["text"], e)
    otra = run("elementos", ventana="Taller")
    ids = [dict(re.findall(r"\[(\d+)\] ([^«\n]*«[^»]*»)", x["text"])) for x in (e, otra)]  # focus and states may change meanwhile
    check("looking again gives the same ids", len(ids[0]) > 10 and all(ids[1].get(k, v) == v for k, v in ids[0].items())
          and len(ids[0].keys() & ids[1].keys()) > 10, (e["text"], otra["text"]))
    t = time.monotonic()
    r1 = run("pulsar", id=idof(e, "Sordo"))
    ms = (time.monotonic() - t) * 1000
    check(f"a button that does nothing says so, with a spinner beside ({ms:.0f} ms)", "no cambió nada" in r1["text"], r1)
    run("pulsar", id=idof(e, "Sordo"))
    r = run("pulsar", id=idof(e, "Sordo"))
    check("the third time it is not pressed: another way is asked for", not r["ok"] and "No lo repetí" in r["text"], r)
    r = run("pulsar", id=idof(e, "Archivo"))
    check("a menu that opens lists its items at once", "se abrió el menú" in r["text"] and idof(r, "Nuevo"), r)
    r = run("pulsar", id=idof(r, "Ajustes"))
    check("an item that opens a dialog: its title and controls", "Ajustes del taller" in r["text"] and idof(r, "Aceptar"), r)
    d = run("elementos", ventana="Taller")
    check("the dialog in front goes first, not the blocked window", "Modo oscuro" in d["text"] and "Sordo" not in d["text"], d)
    r = run("pulsar", id=idof(e, "Guardar"))
    check("nothing is pressed behind a dialog", not r["ok"] and idof(r, "Aceptar") and "si" not in hechos(), r)
    sw = idof(d, "Modo oscuro", "interruptor")
    r = run("pulsar", id=sw, como="marcar")
    r2 = run("pulsar", id=sw, como="marcar")
    check("a switch is set, not flipped", "marcado" in r["text"] and "ya estaba" in r2["text"] and hechos() == ["oscuro:True"], (r, r2))
    r = run("pulsar", id=idof(d, "Aceptar"))
    check("closing it is told", "se cerró" in r["text"] and hechos() == ["resp:1"], r)
    r = run("pulsar", id=idof(e, "Guardar"))
    check("a question: what it asks and its answers", "¿Sobrescribir el archivo?" in r["text"] and idof(r, "Sí"), r)
    run("pulsar", id=idof(r, "Sí"))
    check("answered yes", hechos() == ["si"])
    r = run("pulsar", id=idof(e, "Rojo", "desplegable"), a="Azul")
    check("a choice of a drop-down by its text", r["ok"] and hechos() == ["color:Azul"], r)
    r = run("pulsar", id=idof(e, "Rojo", "desplegable"), a="Violeta")
    check("one that is not there: what there is", not r["ok"] and "Verde" in r["text"] and not hechos(), r)
    r = run("pulsar", id=idof(e, "", "deslizador"), a="50%")
    check("a slider to a percentage", r["ok"] and hechos() == ["valor:100"], r)
    r = run("pulsar", id=idof(e, "Nota 3", "elemento"), como="derecho")
    check("the context menu of a row", idof(r, "Duplicar"), r)
    run("pulsar", id=idof(r, "Duplicar"))
    check("chosen for that row", hechos() == ["Duplicar:3"])
    r = run("elementos", ventana="Taller", filtro="nota 33")
    run("pulsar", id=idof(r, "Borrar"))
    check("a button scrolled out of view, of the right row", hechos() == ["borrar:33"], r)
    r = run("pulsar", id=idof(r, "Nota 33"), como="derecho")
    run("pulsar", id=idof(r, "Renombrar"))
    check("a row out of view is brought in and clicked", hechos() == ["Renombrar:33"], r)
    r = run("pulsar", id=idof(e, "Tarjeta"), como="encima")
    check("resting on it reads its tooltip", "Arrástrame" in r["text"], r)
    r = run("pulsar", id=idof(e, "Tarjeta"), como="arrastrar", a=idof(e, "Hecho"))
    check("dragged from one element to another", hechos() == ["soltado:tarjeta"] and "Hecho (1)" in r["text"], r)
    cerrar()


def arbol():
    app(sys.executable, "-c", ARBOL, wait="pendientes")
    e = run("elementos", ventana="Pendientes")
    r = run("pulsar", id=idof(e, "Casa"), como="marcar")
    check("a branch of a tree is unfolded and its rows listed", idof(r, "Casa Agua"), (e, r))
    e2 = run("elementos", ventana="Pendientes")
    m = re.search(r"«Casa Agua».*?\[(\d+)\] celda «Hecho» \(sin marcar\)", e2["text"])
    r = run("pulsar", id=m.group(1) if m else "", como="marcar")
    e2 = run("elementos", ventana="Pendientes")
    check("the tick of one row of a table", re.search(r"«Casa Agua».*«Hecho» \([^)]*marcado", e2["text"])
          and len(re.findall("sin marcar", e2["text"])) == 3, (r, e2))
    r = run("pulsar", id=idof(e, "Avisos", "pestaña"))
    r = run("pulsar", id=idof(r, "Avisar"))
    check("a tab, and the notice a button shows for a moment", "Guardado correctamente" in r["text"], r)
    cerrar()


def animada():
    if not app(sys.executable, "-c", TK, wait="animada"):
        return check("the Tk app opens", False)
    e = run("elementos", ventana="Animada")
    r = run("pulsar", id=idof(e, "Puerta"))
    check("in a window that moves by itself, a dead click changed nothing", "no cambió nada" in r["text"], (e, r))
    r = run("pulsar", id=idof(e, "Abrir"))
    check("and a live one reads what appeared", "Tesoro" in r["text"], r)
    cerrar()


def calculadora():
    if not shutil.which("gnome-calculator"):
        return print("--   gnome-calculator is not installed")
    app("gnome-calculator", wait="calculad")
    e = run("elementos", ventana="calculadora")
    for k in ("7", "×", "6", "="):
        r = run("pulsar", id=idof(e, re.escape(k) + "»"))
    check("7 × 6 gives 42, and the result says it", "42" in r["text"], r)
    cerrar()


def documento():
    if not shutil.which("xed"):
        return print("--   xed is not installed")
    app("xed", wait="xed")
    e = run("elementos", ventana="xed")
    r = run("escribir", texto="Lista: pan y leche", ventana="xed")
    r = run("pulsar", id=idof(e, "Guardar"))
    check("saving a new document opens its dialog", "Guardar como" in r["text"], r)
    d = run("elementos")
    field = idof(d, "Nombre", "texto") or idof(d, "Nombre", "campo")
    check("with the name field at hand", field, d)
    out = B / "casa" / "compra.txt"
    run("escribir", id=field, texto=str(out))
    r = run("pulsar", id=idof(d, "Guardar»", "botón"))
    if "sigue abierto" in r["text"]:  # GTK was still going to that folder: the result says it, so it is pressed again
        r = run("pulsar", id=idof(d, "Guardar»", "botón"))
    time.sleep(0.4)
    check("written and saved through the dialog", out.exists() and "pan y leche" in out.read_text(), (r, d["text"][-400:]))
    r = run("pulsar", id=idof(e, "Editar", "menú"))
    r = run("pulsar", id=idof(r, "Preferencias"))
    p = run("elementos")
    sw = idof(p, "Mostrar el margen derecho", "interruptor")
    r = run("pulsar", id=sw, como="marcar")
    p2 = run("elementos")
    check("a setting of its preferences is changed", sw and r["ok"] and re.search(r"margen derecho» \([^)]*marcado", p2["text"]), (r, p2))
    cerrar()


def qt():
    if not shutil.which("vlc"):
        return print("--   vlc is not installed")
    app("vlc", "--no-qt-privacy-ask", wait="vlc", env={"QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1"})
    time.sleep(1.5)
    e = run("elementos", ventana="vlc")
    r = run("pulsar", id=idof(e, "Herramientas"))
    r = run("pulsar", id=idof(r, "Preferencias"))
    check("Qt: from its menu to its preferences dialog", idof(r, "Cancelar"), r)
    p = run("elementos", ventana="vlc")
    box = idof(p, "Permitir solo una", "casilla")
    r = run("pulsar", id=box, como="marcar")
    check("Qt: a box is ticked", box and r["ok"] and "marcado" in r["text"], (r, p))
    cerrar()


def abrir():
    apps = B / "data" / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    prog = ("import gi,sys,time;gi.require_version('Gtk','3.0');from gi.repository import Gtk;time.sleep(float(sys.argv[1]));"
            "w=Gtk.Window(title=sys.argv[2]);w.show_all();Gtk.main()")
    casa = B / "casa"
    (casa / "Applications").mkdir()
    for n in ("lentorro", "ajeno", "suelto"):
        (casa / f"{n}.py").write_text(prog)
    (casa / "lanza.sh").write_text(f"#!/bin/sh\nsetsid {sys.executable} {casa}/ajeno.py 0.3 'Ventana ajena' &\n")
    img = casa / "Applications" / "MiEditor-1.2.AppImage"
    img.write_text(f"#!/bin/sh\nexec {sys.executable} {casa}/suelto.py 0.2 'Mi Editor'\n")
    img.chmod(0o755)
    (casa / "lanza.sh").chmod(0o755)
    for n, ex in (("Lentorro", f"{sys.executable} {casa}/lentorro.py 7 Lentorro"), ("Envoltorio Vinero", f"{casa}/lanza.sh")):
        (apps / f"{n.split()[0].lower()}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={n}\nExec={ex}\n")
    r = run("abrir_app", nombre="Lentorro")
    check("a slow app is waited for while its process lives", r["ok"] and "«Lentorro»" in r["text"], r)
    run("ventana", accion="minimizar", ventana="Lentorro")
    r = run("abrir_app", nombre="Lentorro")
    check("minimised: brought back, not opened twice", r["ok"] and "ya estaba abierta" in r["text"], r)
    r = run("abrir_app", nombre="Envoltorio Vinero")
    check("a launcher whose window has another name: told as it is", r["ok"] and "Ventana ajena" in r["text"] and "comprueba" in r["text"], r)
    r = run("abrir_app", nombre="mi editor")
    check("an AppImage with no menu entry", r["ok"] and "«Mi Editor»" in r["text"], r)
    subprocess.run(["pkill", "-f", str(casa)], check=False)


def main():
    desktop.enable_a11y()
    for part in (taller, arbol, animada, calculadora, documento, qt, abrir):
        if len(sys.argv) > 1 and part.__name__ not in sys.argv[1:]:
            continue
        try:
            part()
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(f"{part.__name__}: no crash", False, exc)
    for p in procs:
        p.kill()
    subprocess.run(["pkill", "-f", str(B / "casa")], check=False)
    GLib.idle_add(Gtk.main_quit)


threading.Thread(target=main, daemon=True).start()
Gtk.main()
print(f"FAILS {fails}  ({time.monotonic() - T0:.0f} s)")
sys.exit(bool(fails))
