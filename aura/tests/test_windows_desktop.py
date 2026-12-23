"""Windows hands and eyes (desktop_windows / system_tools_windows), on a window this test owns.

Everything that acts (pulsar, escribir, teclas, clic, ventana...) acts ONLY on a small Qt window made here and
closed at the end; the user's own windows, volume, media and virtual desktops are only read. The clipboard is
used only if its previous content can be put back exactly (it is checked afterwards). The window this test
takes the focus from gets it back at the end.

With --navegador it also drives web pages: it starts its OWN Microsoft Edge (a throwaway profile in a temp
folder, two local pages), reads/presses/types in them, switches and closes its tabs, and stops that Edge at the
end. The user's browsers are only read (their tab lists).

Run alone with the project venv: .venv\\Scripts\\python.exe aura\\tests\\test_windows_desktop.py [--navegador]
Skips (exit 0) on other systems.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

if sys.platform != "win32":
    print("SKIP: solo Windows")
    sys.exit(0)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["AURA_DB"] = str(Path(tempfile.gettempdir()) / f"aura-test-windows-{os.getpid()}.db")

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)

import desktop  # noqa: E402
import system_tools as st  # noqa: E402

TITLE = f"Artemis prueba UIA {os.getpid()}"
fails = 0
state = {"clicks": 0, "shortcut": 0}


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:300].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


# ------------------------------------------------------------------ the test's own window
win = QtWidgets.QWidget()
win.setWindowTitle(TITLE)
lay = QtWidgets.QVBoxLayout(win)
label = QtWidgets.QLabel("Texto de prueba visible")
button = QtWidgets.QPushButton("Aceptar prueba")
edit = QtWidgets.QLineEdit()
edit.setAccessibleName("Campo de prueba")
check_box = QtWidgets.QCheckBox("Casilla de prueba")
lst = QtWidgets.QListWidget()
for i in range(60):
    lst.addItem(f"Fruta {i}")
for wdg in (label, button, edit, check_box, lst):
    lay.addWidget(wdg)
button.clicked.connect(lambda: state.__setitem__("clicks", state["clicks"] + 1))
QtGui.QShortcut(QtGui.QKeySequence("Ctrl+K"), win, activated=lambda: state.__setitem__("shortcut",
                                                                                         state["shortcut"] + 1))
win.resize(460, 420)
win.move(60, 60)


def main_call(fn):
    return st.on_main(fn)


def ids_of(text: str, kind: str, name: str) -> int | None:
    import re
    m = re.search(r"\[(\d+)\] " + re.escape(kind) + r" «" + re.escape(name), text)
    return int(m.group(1)) if m else None


def clipboard_snapshot():
    """Every clipboard format as raw bytes, or None if something there cannot be copied back exactly."""
    import ctypes
    if not st._open_clipboard():
        return None
    try:
        snap, f = [], 0
        while True:
            f = st.user32.EnumClipboardFormats(f)
            if not f:
                return snap
            if f in (2, 3, 9, 14, 0x82, 0x83, 0x8E):  # bitmaps, metafiles, palettes: GDI handles
                return None
            h = st.user32.GetClipboardData(f)
            if not h:
                continue
            n = st.kernel32.GlobalSize(h)
            p = st.kernel32.GlobalLock(h)
            if not p:
                return None
            try:
                snap.append((f, ctypes.string_at(p, n)))
            finally:
                st.kernel32.GlobalUnlock(h)
    finally:
        st.user32.CloseClipboard()


def clipboard_restore(snap) -> bool:
    if not st._open_clipboard():
        return False
    try:
        st.user32.EmptyClipboard()
        for f, data in snap:
            if f in (1, 7, 16) and any(x == 13 for x, _ in snap):
                continue  # synthesized by Windows from CF_UNICODETEXT
            h = st._global(data)
            if h and not st.user32.SetClipboardData(f, h):
                st.kernel32.GlobalFree(h)
        for name in st._EXCLUDE_FORMATS:  # the restore itself stays out of the clipboard history
            fmt = st.user32.RegisterClipboardFormatW(name)
            h = st._global(b"\0\0\0\0")
            if fmt and h:
                st.user32.SetClipboardData(fmt, h)
        return True
    finally:
        st.user32.CloseClipboard()


def run_tests():
    hwnd = int(win.winId())
    user_fg = st.user32.GetForegroundWindow() or 0
    try:
        body(hwnd)
        if "--navegador" in sys.argv:
            browser_body()
        else:
            print("[SKIP] páginas web: usa --navegador (abre y cierra su propio Edge)")
    except Exception:  # noqa: BLE001
        check("sin excepciones", False, traceback.format_exc())
    finally:
        if user_fg and st.user32.IsWindow(user_fg):
            st.activate_verified(user_fg)  # give the focus back where it was
        main_call(app.quit)


def body(hwnd: int):
    # -------------------------------------------------------------- registry
    from desktop_comun import SPECS
    check("todas las herramientas de SPECS están", all(n in desktop.TOOLS for n in SPECS),
          [n for n in SPECS if n not in desktop.TOOLS])
    check("THREAD_SAFE = todas", set(desktop.TOOLS) <= desktop.THREAD_SAFE)
    check("comando es de clase read", desktop.tool_class("comando", {"comando": "ffmpeg -i a b"}) == "read")
    check("descripción de comando: PowerShell",
          "PowerShell" in next(s["function"]["description"] for s in desktop.specs() if s["function"]["name"] ==
                               "comando"))

    # -------------------------------------------------------------- windows
    r = desktop.run("ventanas", {})
    check("ventanas lista la ventana de prueba", TITLE in r["text"] and f"{hwnd:#x}" in r["text"], r["text"][:200])
    w = st.by_xid(hwnd)
    check("by_xid", w is not None and w.get_name() == TITLE and w.get_pid() == os.getpid())
    d = desktop.wdesc(w)
    check("wdesc: app de escritorio con su título", "app de escritorio" in d and TITLE in d and "xid" in d, d)
    info, err = desktop._resolve({"ventana": TITLE})
    check("_resolve por nombre", info is not None and info["xid"] == hwnd, err)
    check("snapshot incluye la ventana", TITLE in desktop.snapshot())
    check("target_window(enfocar xid)", st.target_window("ventana", {"accion": "enfocar", "xid": hex(hwnd)}) == w)
    check("_screen().get_active_window() devuelve algo con get_xid",
          st._screen().get_active_window() is None or isinstance(st._screen().get_active_window().get_xid(), int))

    # -------------------------------------------------------------- elements (UI Automation)
    r = desktop.run("elementos", {"ventana": hex(hwnd)})
    t = r["text"]
    check("elementos", r["ok"], t[:400])
    bid = ids_of(t, "botón", "Aceptar prueba")
    fid = ids_of(t, "campo", "Campo de prueba")
    cid = ids_of(t, "casilla", "Casilla de prueba")
    lid = ids_of(t, "elemento", "Fruta 0")
    check("ids de botón, campo, casilla y elemento de lista", None not in (bid, fid, cid, lid), (bid, fid, cid, lid))
    r = desktop.run("elementos", {"ventana": hex(hwnd), "filtro": "aceptar"})
    check("elementos con filtro", r["ok"] and "Aceptar prueba" in r["text"] and "Fruta" not in r["text"],
          r["text"][:200])

    before = state["clicks"]
    r = desktop.run("pulsar", {"id": bid})
    time.sleep(0.3)
    check("pulsar (Invoke, sin ratón)", r["ok"] and state["clicks"] == before + 1, (r["text"], state["clicks"]))

    r = desktop.run("pulsar", {"id": cid})
    time.sleep(0.3)
    check("pulsar casilla (Toggle)", r["ok"] and main_call(check_box.isChecked), r["text"])

    r = desktop.run("escribir", {"id": fid, "texto": "hola ñandú café"})
    time.sleep(0.2)
    check("escribir por id (ValuePattern, con ñ y tildes)",
          r["ok"] and main_call(edit.text) == "hola ñandú café", (r["text"], main_call(edit.text)))
    r = desktop.run("leer", {"id": fid})
    check("leer id del campo", r["ok"] and "hola ñandú café" in r["text"], r["text"])
    r = desktop.run("leer", {"ventana": hex(hwnd)})
    check("leer ventana", r["ok"] and "Texto de prueba visible" in r["text"], r["text"][:200])

    r = desktop.run("esperar", {"que": "elemento", "valor": "Aceptar", "ventana": hex(hwnd), "timeout": "3"})
    check("esperar elemento", r["ok"], r["text"])
    r = desktop.run("esperar", {"que": "texto", "valor": "Texto de prueba", "ventana": hex(hwnd), "timeout": "3"})
    check("esperar texto", r["ok"], r["text"])
    r = desktop.run("esperar", {"que": "ventana", "valor": TITLE, "timeout": "3"})
    check("esperar ventana", r["ok"], r["text"])
    t0 = time.monotonic()
    r = desktop.run("esperar", {"que": "elemento", "valor": "no existe zzz", "ventana": hex(hwnd), "timeout": "1"})
    check("esperar algo que no aparece: falla honesta", not r["ok"] and time.monotonic() - t0 < 5, r["text"])

    r = desktop.run("desplazar", {"ventana": hex(hwnd), "direccion": "abajo", "cantidad": "3"})
    check("desplazar la ventana (Scroll pattern)", r["ok"], r["text"])
    r = desktop.run("desplazar", {"id": lid})
    check("desplazar: llevar un id a la vista", r["ok"], r["text"])

    r = desktop.run("senalar", {"id": bid})
    check("senalar id da el punto", r.get("point") is not None and "Aceptar prueba" in r["text"], r)

    # -------------------------------------------------------------- keyboard and mouse (this window only)
    r = desktop.run("teclas", {"teclas": "ctrl+k", "ventana": hex(hwnd)})
    time.sleep(0.3)
    check("teclas ctrl+k en la ventana de prueba", r["ok"] and state["shortcut"] == 1, (r["text"], state))
    r = desktop.run("teclas", {"teclas": "ctrl+tecla_rara", "ventana": hex(hwnd)})
    check("teclas desconocidas: no pulsa nada", not r["ok"], r["text"])

    main_call(lambda: (edit.setFocus(), edit.clear()))
    r = desktop.run("escribir", {"texto": "añadido €", "ventana": hex(hwnd)})
    time.sleep(0.3)
    check("escribir en el cursor (SendInput Unicode)", r["ok"] and main_call(edit.text) == "añadido €",
          (r["text"], main_call(edit.text)))

    pt = desktop.run("senalar", {"id": bid}).get("point")
    before = state["clicks"]
    r = desktop.run("clic", {"x": str(pt[0]), "y": str(pt[1]), "ventana": hex(hwnd)})
    time.sleep(0.4)
    check("clic en x,y del botón", r["ok"] and state["clicks"] == before + 1, (r["text"], state["clicks"]))
    r = desktop.run("clic", {"x": "-5000", "y": "-5000", "ventana": hex(hwnd)})
    check("clic fuera de la ventana: no hace clic", not r["ok"], r["text"])

    # -------------------------------------------------------------- the window itself
    r = desktop.run("ventana", {"accion": "maximizar", "ventana": hex(hwnd)})
    check("maximizar", r["ok"] and st.user32.IsZoomed(hwnd), r["text"])
    r = desktop.run("ventana", {"accion": "restaurar", "ventana": hex(hwnd)})
    check("restaurar", r["ok"] and not st.user32.IsZoomed(hwnd), r["text"])
    r = desktop.run("ventana", {"accion": "mitad_izquierda", "ventana": hex(hwnd)})
    mx, my, mw, mh = st.monitor_of(hwnd)["work"]
    gx, gy, gw, gh = st.frame_rect(hwnd)
    check("mitad_izquierda (área útil, marco visible)", r["ok"] and abs(gx - mx) < 40 and abs(gw - mw // 2) < 60,
          (r["text"], (gx, gy, gw, gh), (mx, my, mw, mh)))
    r = desktop.run("ventana", {"accion": "mover", "posicion": "centro", "ancho": "500", "alto": "420",
                                "ventana": hex(hwnd)})
    check("mover al centro", r["ok"], r["text"])
    r = desktop.run("ventana", {"accion": "monitores"})
    check("monitores", r["ok"] and "1." in r["text"], r["text"])
    r = desktop.run("ventana", {"accion": "escritorios"})
    check("escritorios (solo leer)", r["ok"] and "Escritorios virtuales" in r["text"], r["text"][:200])

    jpeg, rect = desktop._grab(st.frame_rect(hwnd))
    check("captura GDI de la ventana de prueba a JPEG", jpeg[:2] == b"\xff\xd8" and len(jpeg) > 1000, len(jpeg))

    fired = []
    cancel = desktop.window_hook(r"Artemis prueba cambiada", lambda title: fired.append(title))
    time.sleep(0.6)
    main_call(lambda: win.setWindowTitle(TITLE + " Artemis prueba cambiada"))
    t0 = time.monotonic()
    while not fired and time.monotonic() - t0 < 3:
        time.sleep(0.1)
    cancel()
    check("window_hook avisa cuando una ventana pasa a coincidir", bool(fired), fired)
    main_call(lambda: win.setWindowTitle(TITLE))

    # -------------------------------------------------------------- read-only system state
    r = desktop.run("volumen", {"accion": "estado"})
    check("volumen (solo leer)", r["ok"] and r["text"].startswith("Volumen"), r["text"])
    r = desktop.run("media", {"accion": "estado"})
    check("media estado (solo leer)", r["ok"], r["text"][:200])
    r = desktop.run("procesos", {})
    check("procesos", r["ok"] and r["text"].startswith("PID %CPU %MEM NOMBRE"), r["text"][:120])
    r = desktop.run("procesos", {"filtro": "python"})
    check("procesos con filtro (este python)", r["ok"] and "python" in r["text"].lower(), r["text"][:200])
    r = desktop.run("apps_instaladas", {})
    check("apps_instaladas", r["ok"] and r["text"].split(" ")[0].isdigit() and int(r["text"].split(" ")[0]) > 3,
          r["text"][:120])
    items = desktop._taskbar()
    check("_taskbar: botones con posición", items is not None and all({"name", "x", "y", "w", "h", "pinned"} <=
                                                                        set(it) for it in items), items and items[:2])
    r = desktop.run("barra_tareas", {})
    check("barra_tareas listar", r["ok"] and "Barra de tareas" in r["text"], r["text"][:200])
    r = desktop.run("barra_tareas", {"accion": "anclar", "app": "Calculadora"})
    check("barra_tareas anclar: dice la verdad (Windows no deja)", not r["ok"] and "Windows" in r["text"],
          r["text"][:200])
    r = desktop.run("archivos", {"buscar": "zzz_no_existe_aura_zzz"})
    check("archivos buscar algo que no existe", not r["ok"], r["text"][:120])

    # -------------------------------------------------------------- clipboard (only if it can be put back)
    snap = clipboard_snapshot()
    if snap is None:
        print("[SKIP] portapapeles: tiene algo que no se puede restaurar exactamente (imagen...)")
    else:
        ok = st.clipboard_set("prueba Artemis ñ 123", history=False)
        r = desktop.run("portapapeles", {})
        restored = clipboard_restore(snap)
        after = clipboard_snapshot()
        check("portapapeles: ida y vuelta", ok and "prueba Artemis ñ 123" in r["text"], r["text"])
        same = after is not None and all(dict(after).get(f) == b for f, b in snap if f not in (1, 7, 16))
        check("portapapeles: contenido anterior restaurado", restored and same,
              (len(snap), len(after or [])))

    # -------------------------------------------------------------- comando (PowerShell)
    r = desktop.run("comando", {"comando": "Get-Date -Format yyyy"})
    check("comando seguro sin confirmar", r["ok"] and "(código 0)" in r["text"] and time.strftime("%Y") in r["text"],
          r["text"])
    asked = []
    r = desktop.run("comando", {"comando": "Remove-Item zzz_no_existe"}, confirm=lambda s: asked.append(s) or False)
    check("comando que cambia algo pide confirmación", asked and not r["ok"] and "no confirmó" in r["text"],
          r["text"])
    prog = []
    r = desktop.run("comando", {"comando": "foreach ($i in 1..5) { Write-Output \"frame=$i\"; "
                                           "Start-Sleep -Milliseconds 900 }; Write-Output fin",
                                "_progress": lambda s, ln: prog.append((round(s), ln))}, confirm=lambda s: True)
    check("comando largo: progreso mientras corre", r["ok"] and "fin" in r["text"] and
          any(ln.startswith("frame=") for _s, ln in prog), (prog, r["text"][-80:]))
    before = {p["pid"] for p in st.process_table() if p["exe"].lower() == "ping.exe"}
    stop = threading.Event()
    threading.Timer(2.5, stop.set).start()
    t0 = time.monotonic()
    r = desktop.run("comando", {"comando": "cmd /c \"ping -n 41 127.0.0.1\"", "_cancel": stop.is_set},
                    confirm=lambda s: True)
    dt = time.monotonic() - t0
    check("cancelar para en < 5 s", dt < 5 and not r["ok"] and "paré" in r["text"], (round(dt, 1), r["text"][:80]))
    time.sleep(0.5)
    left = {p["pid"] for p in st.process_table() if p["exe"].lower() == "ping.exe"} - before
    check("cancelar mata también a los hijos (cmd y ping)", not left, left)
    r = desktop.run("comando", {"comando": "Start-Sleep 5", "timeout": "1"}, confirm=lambda s: True)
    check("timeout", not r["ok"] and "Tardó más de 1 s" in r["text"], r["text"][:80])

    allow = ["Get-ChildItem", "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5", "git status",
             "git log --oneline -5", "ipconfig /all", "Get-CimInstance Win32_OperatingSystem", "whoami",
             "Get-Content README.md -TotalCount 5", "Get-Date -Format yyyy", "Get-Volume",
             "Get-Service | Where-Object Status -eq Running | Measure-Object", "tasklist", "systeminfo"]
    deny = ["Remove-Item x", "Get-Content .env", "Get-ChildItem env:", "Get-Content $env:APPDATA\\x",
            "Get-ChildItem; Remove-Item x", "Get-Process | Stop-Process", "ipconfig /release",
            "Get-Content (Remove-Item x)", "Get-Content 'C:\\Users\\x\\AppData\\Local\\Google\\Chrome\\User Data\\"
            "Default\\Cookies'", "Get-Content ConsoleHost_history.txt", "Get-ChildItem HKCU:\\Software", "git push",
            "Invoke-WebRequest http://x -OutFile y", "Set-Content a b", "Start-Process notepad", "cmd /c del x",
            "Get-Content \\\\server\\share\\x", "Get-ChildItem | Out-File x.txt", "tasklist /s pc /u user /p clave",
            "Get-CimInstance Win32_Product", "Get-ChildItem & calc", "Get-Process | ForEach-Object { $_.Kill() }",
            "Get-Content secrets.txt", "Get-Content id_rsa", "gci | % { rm $_ }", "Get-Item `whoami`",
            "Get-Content ~/.ssh/config", "powershell -enc AAAA", "Get-ChildItem C:\\ > lista.txt",
            "Get-Content x -Stream y | Set-Content z"]
    bad_allow = [c for c in allow if not desktop.is_safe(c)]
    bad_deny = [c for c in deny if desktop.is_safe(c)]
    check("is_safe permite las lecturas", not bad_allow, bad_allow)
    check("is_safe niega lo que cambia algo o lee secretos", not bad_deny, bad_deny)
    check("SAFE es una regex que reconoce cmdlets de lectura", bool(desktop.SAFE.match("Get-ChildItem C:\\")))

    # -------------------------------------------------------------- the last one: close the test window
    r = desktop.run("ventana", {"accion": "cerrar", "ventana": hex(hwnd)})
    check("cerrar la ventana de prueba (WM_CLOSE, verificado)", r["ok"] and "Cerrada" in r["text"], r["text"])


PAGE_ONE = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>AuraPruebaUno</title></head><body>
<h1>Encabezado de prueba</h1><p>Un párrafo con <a href="#x">un enlace</a> dentro.</p>
<ul><li>Primero</li><li>Segundo</li></ul>
<button onclick="document.title='AuraPruebaPulsado'">Botón web</button>
<input aria-label="Buscar aquí" value="hola"></body></html>"""
PAGE_TWO = """<!doctype html><html><head><meta charset="utf-8"><title>AuraPruebaDos</title></head>
<body><p>Segunda página</p></body></html>"""


def edge_path() -> str:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        p = Path(base or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if base and p.exists():
            return str(p)
    return ""


def browser_body():
    exe = edge_path()
    if not exe:
        print("[SKIP] páginas web: no hay Microsoft Edge")
        return
    tmp = Path(tempfile.mkdtemp(prefix="aura-edge-prueba-"))
    (tmp / "uno.html").write_text(PAGE_ONE, encoding="utf-8")
    (tmp / "dos.html").write_text(PAGE_TWO, encoding="utf-8")
    proc = subprocess.Popen([exe, f"--user-data-dir={tmp / 'perfil'}", "--no-first-run", "--no-default-browser-check",
                             "--disable-sync", "--new-window", "--window-size=820,640", "--window-position=120,80",
                             (tmp / "uno.html").as_uri(), (tmp / "dos.html").as_uri()])
    try:
        w = None
        t0 = time.monotonic()
        while w is None and time.monotonic() - t0 < 20:
            time.sleep(0.25)
            w = next((x for x in st.windows() if x.get_pid() and "AuraPrueba" in x.get_name()
                      and st.is_browser_proc(x.get_pid())), None)
        check("Edge de prueba abierto", w is not None)
        if w is None:
            return
        time.sleep(1.5)
        x = hex(w.get_xid())
        check("wdesc: navegador con la pestaña", "navegador" in desktop.wdesc(w) and "AuraPruebaUno" in
              desktop.wdesc(w), desktop.wdesc(w))
        r = desktop.run("pestanas", {"titulo": "AuraPrueba"})
        check("pestanas lista las dos (la activa marcada)", r["ok"] and "(ACTIVA) AuraPruebaUno" in r["text"] and
              "AuraPruebaDos" in r["text"], r["text"])
        r = desktop.run("elementos", {"ventana": x, "zona": "pagina"})
        t = r["text"]
        check("elementos de la página", r["ok"] and "título «Encabezado de prueba»" in t and "enlace «un enlace»" in t
              and "campo «Buscar aquí»" in t, t[:300])
        r = desktop.run("leer", {"ventana": x})
        check("leer la página estructurada", r["ok"] and "[h1] Encabezado de prueba" in r["text"] and "• Primero" in
              r["text"] and "[enlace" in r["text"], r["text"][:300])
        r = desktop.run("pestanas", {"accion": "cambiar", "titulo": "AuraPruebaDos"})
        check("cambiar_pestana (sin teclado, verificado por el título)", r["ok"] and
              st.strip_browser(w.get_name()).startswith("AuraPruebaDos"), (r["text"], w.get_name()))
        r = desktop.run("pestanas", {"accion": "cerrar", "titulo": "AuraPruebaDos"})
        time.sleep(0.5)
        left = [t for t in st.uia(st._ax_tabs, w.get_xid()) if "AuraPruebaDos" in t["title"]]
        check("cerrar_pestana (su botón de cerrar, verificado)", r["ok"] and not left, (r["text"], left))
        ids = desktop.run("elementos", {"ventana": x, "zona": "pagina"})["text"]
        bid = ids_of(ids, "botón", "Botón web")
        fid = ids_of(ids, "campo", "Buscar aquí")
        r = desktop.run("escribir", {"id": fid, "texto": "mundo ñ"})
        check("escribir en un campo web (teclado, verificado)", r["ok"] and "mundo ñ" in r["text"], r["text"])
        r = desktop.run("pulsar", {"id": bid})
        time.sleep(0.6)
        check("pulsar un botón web (clic real en su centro)", r["ok"] and "AuraPruebaPulsado" in w.get_name(),
              (r["text"], w.get_name()))
        r = desktop.run("ventana", {"accion": "pantalla_completa", "ventana": x})
        check("ventana pantalla_completa (F11, verificado)", r["ok"] and w.is_fullscreen(), r["text"])
        r = desktop.run("ventana", {"accion": "salir_pantalla_completa", "ventana": x})
        check("salir de pantalla completa", r["ok"] and not w.is_fullscreen(), r["text"])
        r = desktop.run("pantalla_completa_video", {"ventana": x})
        check("pantalla_completa_video sin vídeo: dice que no pudo", not r["ok"] and "No lo repito" in r["text"],
              r["text"])
        if w.is_fullscreen():
            st.send_keys(w.get_xid(), "Escape")
    finally:
        st.kill_tree(proc.pid)
        time.sleep(0.5)
        shutil.rmtree(tmp, ignore_errors=True)


win.show()
threading.Thread(target=lambda: (time.sleep(0.8), run_tests()), daemon=True).start()
QtCore.QTimer.singleShot(240_000, app.quit)  # never hang
app.exec()
print("FAILS:", fails)
sys.exit(1 if fails else 0)
