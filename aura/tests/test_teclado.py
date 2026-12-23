#!/usr/bin/python3
"""The keyboard in real GTK windows on a private Xvfb: exact characters in es/latam/us, the clipboard handed back whole,
secrets, editing a document without erasing it, key names, what a key changed, refusing to type into nothing."""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (xdotool; en Windows: test_manos_windows.py): se salta en Windows")
    _sys.exit(0)
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

D = os.environ.get("AURA_TEST_DISPLAY", ":95")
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

import desktop  # noqa: E402
import teclado  # noqa: E402

DUMP = TMP / "estado.txt"
MINE: list = []
APP = f'''
import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk, Gdk, GLib
w=Gtk.Window(title="Ficha"); w.set_default_size(460,380); v=Gtk.VBox(spacing=6); w.add(v)
e=Gtk.Entry(); p=Gtk.Entry(); p.set_visibility(False); p.set_input_purpose(Gtk.InputPurpose.PASSWORD)
tv=Gtk.TextView(); tv.get_buffer().set_text("Primera linea del documento\\nSegunda linea con la palabra clavo\\nTercera linea final")
sw=Gtk.ScrolledWindow(); sw.set_size_request(400,120); sw.add(tv)
b=Gtk.Button(label="Nada")
for x in (e,p,sw,b): v.pack_start(x,0,0,0)
def key(_w, ev):
    if ev.state & Gdk.ModifierType.CONTROL_MASK and Gdk.keyval_name(ev.keyval) in ("n","N"):
        d=Gtk.Window(title="Nuevo"); d.set_default_size(200,100); d.show_all(); return True
    if ev.state & Gdk.ModifierType.CONTROL_MASK and Gdk.keyval_name(ev.keyval) in ("b","B"):
        b.grab_focus(); return True
    return False
w.connect("key-press-event", key)
def dump():
    t=tv.get_buffer(); s=t.get_text(t.get_start_iter(), t.get_end_iter(), True)
    open({str(DUMP)!r},"w").write("\\x1f".join([e.get_text(), p.get_text(), s])); return True
GLib.timeout_add(80,dump); w.connect("destroy",Gtk.main_quit); w.show_all(); e.grab_focus(); Gtk.main()
'''
fails = 0
procs = []


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"), flush=True)


def estado():
    time.sleep(0.3)
    for _ in range(20):
        parts = DUMP.read_text().split("\x1f") if DUMP.exists() else []
        if len(parts) == 3:
            return parts
        time.sleep(0.05)
    return ["", "", ""]


def idof(text, name):
    ln = next((x for x in text.splitlines() if f"«{name}»" in x or name in x), "")
    return ln[1:ln.index("]")] if ln and "]" in ln else ""


def clip_targets():
    return subprocess.run(["xclip", "-o", "-selection", "clipboard", "-t", "TARGETS"], capture_output=True, text=True).stdout.split()


def web_and_office(run):
    """A Chromium --app page (throwaway profile) and LibreOffice Writer (throwaway profile), when installed."""
    import shutil
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("brave-browser")
    page = TMP / "p.html"
    page.write_text("""<!doctype html><meta charset=utf-8><title>Pagina</title><input id=a style="width:300px"><br>
<textarea id=b rows=5 cols=40></textarea><script>let sent=0;function upd(){document.title="V|"+a.value+"|"+b.value.replace(/\\n/g,"¶")+"|"+sent}
a.oninput=b.oninput=upd;b.onkeydown=e=>{if(e.key=="Enter"&&!e.shiftKey){e.preventDefault();sent++;upd()}};a.focus()</script>""")
    if chrome:
        c = subprocess.Popen([chrome, f"--user-data-dir={TMP / 'perfil'}", "--no-first-run", "--password-store=basic",
                              "--force-renderer-accessibility", f"--app=file://{page}", "--window-size=700,500"],
                             stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        procs.append(c)
        time.sleep(5)
        info, _ = desktop._resolve({"ventana": "Pagina"})
        X = hex(info["xid"]) if info else "Pagina"
        T = lambda: (time.sleep(0.4), subprocess.run(["xdotool", "getwindowname", str(int(X, 16))], capture_output=True,
                                                     text=True).stdout.strip())[1]
        ids = [ln[1:ln.index("]")] for ln in run("elementos", {"ventana": X})["text"].splitlines() if ln.startswith("[")]
        for lay in ("es", "latam", "us"):
            subprocess.run(["setxkbmap", lay])
            time.sleep(0.4)
            r = run("escribir", {"texto": "Año ¿qué? 5€ -x @ 'q'", "reemplazar": "si", "id": ids[0], "ventana": X})
            check(f"[{lay}] a web field gets every character", T() == "V|Año ¿qué? 5€ -x @ 'q'||0" and r["ok"], (T(), r))
        subprocess.run(["setxkbmap", "es"])
        run("escribir", {"texto": "uno", "id": ids[1], "ventana": X})
        run("escribir", {"texto": " dos", "id": ids[1], "reemplazar": "no", "enter": "shift", "ventana": X})
        check("Shift+Intro makes a new line, does not send", T().endswith("|uno dos¶|0"), T())
        r = run("escribir", {"texto": "tres", "id": ids[1], "enter": "si", "ventana": X})
        check("Intro sends", T().endswith("|1") and "pulsé Intro" in r["text"], (T(), r))
        c.kill()
    soffice = shutil.which("soffice")
    if soffice:
        (TMP / "d.txt").write_text("Primera frase del documento.\nSegunda frase con clavo oxidado.\n")
        procs.append(subprocess.Popen([soffice, f"-env:UserInstallation=file://{TMP}/lo", "--norestore", "--writer",
                                       str(TMP / "d.txt")], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL))
        for _ in range(40):
            time.sleep(0.5)
            if desktop._resolve({"ventana": "d.txt"})[0]:
                break
        time.sleep(3)
        r = run("escribir", {"texto": "Hola ñ ", "ventana": "d.txt"})
        r2 = run("escribir", {"texto": "tornillo", "reemplazar": "clavo", "ventana": "d.txt"})
        r3 = run("leer", {"ventana": "d.txt"})["text"]
        check("Writer: the default keeps the document, a phrase is replaced alone",
              "Hola ñ Primera frase" in r3 and "con tornillo oxidado" in r3 and r["ok"] and r2["ok"], (r, r2, r3[:200]))


def body():
    run = desktop.run
    # ---- key names (no window)
    P = teclado.parse_keys
    check("ctrl + mayús + n", P("Ctrl + Mayús + N")[0] == ["ctrl+shift+n"], P("Ctrl + Mayús + N"))
    check("control t", P("control t")[0] == ["ctrl+t"])
    check("suprimir / intro / flecha abajo", P("suprimir intro flecha abajo")[0] == ["Delete", "Return", "Down"])
    check("abajo 5 veces", P("abajo 5 veces")[0] == ["Down"] * 5, P("abajo 5 veces"))
    check("5 veces abajo, F5, ctrl+c ctrl+v", P("5 veces abajo")[0] == ["Down"] * 5 and P("F5")[0] == ["F5"]
          and P("ctrl+c, ctrl+v")[0] == ["ctrl+c", "ctrl+v"], P("ctrl+c, ctrl+v"))
    check("ctrl+alt+supr (ends the session) is refused", P("Control+Alt+Supr")[0] == [], P("Control+Alt+Supr"))
    r = P("control zorro")
    check("an unknown key is refused with the valid ones", r[0] == [] and "zorro" in r[1] and "intro" in r[1], r)

    MINE.append(subprocess.Popen([sys.executable, "-c", APP], stderr=subprocess.DEVNULL))
    for _ in range(30):  # a loaded machine takes longer to show it
        time.sleep(0.5)
        r = run("elementos", {"ventana": "Ficha"})
        if r["ok"]:
            break
    check("window listed", r["ok"], r)

    # ---- exact characters in every layout
    sample = "Año ¿qué? ¡Sí! 5€ a@b.c -x --y 'q' \"d\" 100% \\ | ~ ñÑ áéíóú ü"
    for lay in ("es", "latam", "us"):
        subprocess.run(["setxkbmap", lay], check=False)
        time.sleep(0.5)
        r = run("escribir", {"texto": sample, "ventana": "Ficha"})
        got = estado()[0]
        check(f"[{lay}] every character exact", got == sample and r["ok"], (got, r))
    subprocess.run(["setxkbmap", "es"], check=False)
    time.sleep(0.4)
    r = run("escribir", {"texto": "hola 😀 mundo", "ventana": "Ficha"})
    check("emoji", estado()[0] == "hola 😀 mundo", (estado()[0], r))
    long = "uno\ttabulado y largo " * 6
    r = run("escribir", {"texto": long, "ventana": "Ficha"})
    check("long text with tabs", estado()[0] == long, (estado()[0], r))
    r = run("escribir", {"texto": "x", "reemplazar": "no", "ventana": "Ficha"})
    check("the field said which one received it (no id)", r["ok"] and "ahora" in r["text"] or "caracteres" in r["text"], r)

    # ---- the clipboard comes back whole (an image and a text)
    from gi.repository import GdkPixbuf
    png = TMP / "i.png"
    GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 20, 20).savev(str(png), "png", [], [])
    subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-i", str(png)], check=False)
    time.sleep(0.4)
    run("escribir", {"texto": "", "reemplazar": "si", "ventana": "Ficha"})
    desktop.st.activate_verified(desktop._resolve({"ventana": "Ficha"})[0]["xid"])
    teclado.last.clear()
    ok = teclado.type_text("texto largo que va por el portapapeles ñ\tcon tab")
    time.sleep(0.4)
    check("the long text really went by paste, exact", ok and teclado.last.get("via") == "paste"
          and estado()[0] == "texto largo que va por el portapapeles ñ\tcon tab", (teclado.last, estado()[0]))
    tg = clip_targets()
    data = subprocess.run(["xclip", "-o", "-selection", "clipboard", "-t", "image/png"], capture_output=True).stdout
    check("the image is back in the clipboard", "image/png" in tg and data == png.read_bytes(), tg)
    subprocess.run(["xclip", "-selection", "clipboard", "-t", "text/html", "-i"], input=b"<b>rico</b>", check=False)
    time.sleep(0.4)
    teclado.type_text("otro texto largo para pegar con salto\ny tab\t")
    time.sleep(0.3)
    check("rich text is back too", "text/html" in clip_targets() and subprocess.run(
        ["xclip", "-o", "-selection", "clipboard", "-t", "text/html"], capture_output=True).stdout == b"<b>rico</b>",
          clip_targets())
    # ---- secrets
    pid = idof(run("elementos", {"ventana": "Ficha"})["text"], "")
    texts = run("elementos", {"ventana": "Ficha"})["text"]
    ids = [ln[1:ln.index("]")] for ln in texts.splitlines() if ln.startswith("[")]
    print("     elements:", texts.replace("\n", " | ")[:300])
    secret = "Clave-ñ-1!¿€ --x"
    pw = next((ln[1:ln.index("]")] for ln in texts.splitlines() if "contrase" in ln.lower() or "password" in ln.lower()), None)
    if pw:
        run("elementos", {"ventana": "Ficha"})
        r = run("escribir", {"id": pw, "texto": secret})
        cb = subprocess.run(["xclip", "-o", "-selection", "clipboard", "-t", "UTF8_STRING"], capture_output=True).stdout.decode("utf-8", "replace")
        check("password typed exactly, never in the clipboard, never echoed",
              estado()[1] == secret and secret not in cb and "Clave" not in r["text"], (estado()[1], r))
    else:
        check("password field found", False, texts)

    # ---- editing a document
    tv = ids[2] if len(ids) >= 3 else None
    print("     textview id:", tv)
    if tv:
        run("elementos", {"ventana": "Ficha"})
        orig = estado()[2]
        r = run("escribir", {"id": tv, "texto": "AÑADIDO"})
        s = estado()[2]
        check("the default does not erase a large document and says so", "Primera linea" in s and "AÑADIDO" in s
              and "no lo borré" in r["text"], (s, r))
        r = run("escribir", {"id": tv, "texto": " FIN", "reemplazar": "no"})
        check("append at the end", estado()[2].endswith("final FIN") or estado()[2].rstrip().endswith("FIN"), estado()[2])
        r = run("escribir", {"id": tv, "texto": "tornillo", "reemplazar": "clavo"})
        s = estado()[2]
        check("replace only one word", "palabra tornillo" in s and "clavo" not in s and "Primera linea" in s, (s, r))
        r = run("escribir", {"id": tv, "texto": "", "reemplazar": "no existe esto"})
        check("a phrase that is not there changes nothing", not r["ok"] and estado()[2] == s, r)
        r = run("escribir", {"id": tv, "texto": "TODO NUEVO", "reemplazar": "si"})
        check("explicit si replaces all", estado()[2] == "TODO NUEVO", (estado()[2], r))

    # ---- web page and Writer
    web_and_office(run)
    # ---- keys
    r = run("teclas", {"teclas": "zorro", "ventana": "Ficha"})
    check("unknown key: nothing pressed", not r["ok"] and "No conozco" in r["text"], r)
    r = run("teclas", {"teclas": "Ctrl + Mayús + N", "ventana": "Ficha"})
    time.sleep(0.5)
    check("ctrl+shift+n opens the dialog and it is said", r["ok"] and "Nuevo" in r["text"], r)
    r = run("teclas", {"teclas": "Escape", "ventana": "Nuevo"})
    check("a key into the other window", r["ok"], r)
    # ---- nothing has the cursor
    run("enfocar", {"ventana": "Ficha"})
    r = run("clic", {"x": 10, "y": 10})  # leave things
    desktop.st.activate_verified(desktop._resolve({"ventana": "Ficha"})[0]["xid"])
    run("teclas", {"teclas": "ctrl+b", "ventana": "Ficha"})
    time.sleep(0.3)
    r = run("escribir", {"texto": "no deberia", "ventana": "Ficha"})
    check("no field has the cursor: refused", not r["ok"] and "cursor" in r["text"], r)
    check("and nothing was typed", "no deberia" not in "".join(estado()), estado())


def main():
    try:
        body()
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check("no crash", False, "")
    finally:
        for p in MINE:  # never by name: he may have something called like that open
            p.terminate()
        subprocess.run(["pkill", "-f", str(TMP)], check=False)
        GLib.idle_add(Gtk.main_quit)


threading.Thread(target=main, daemon=True).start()
Gtk.main()
print("FAILS", fails)
sys.exit(bool(fails))
