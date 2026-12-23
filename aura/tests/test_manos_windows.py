"""Hands, keyboard and mouse on Windows like Linux 2.1, on this test's OWN Qt window (another process, closed at the end).

- pulsar with como= (marcar, desmarcar, doble, derecho, encima) and a= (a drop-down's option, a slider's value or %),
  saying what changed (a dialog, a menu, a box) or that nothing did, and after two presses without effect asking for
  another way; a modal dialog in front goes first (elementos) and blocks presses behind it (pulsar);
- lists: their number of rows, and the rows out of view found with filtro and pressed;
- escribir: reemplazar=si|no|inicio|cursor|frase, read back; a document with text is never erased by default;
- teclas: natural names («control t», «abajo 5 veces», «suprimir», «ctrl++») and never what locks or ends the session;
- Escape twice stops her: raw keyboard input (manos_win), her own keys (AURA_TAG) never count; ceder waits for his pause;
- the keyboard «held»: a modifier stuck down or a menu that keeps the keys (agarre_win).

Everything acts only on the test window; nothing is sent to any other. What needs real input (SendInput: Escape seen
by the reader AND by the window, teclas, typing at the cursor, hover, right click) runs only while the session is
unlocked and the test window is in front; with the session locked it is skipped and said.

Run alone with the project venv: .venv\\Scripts\\python.exe aura\\tests\\test_manos_windows.py. Skips on other systems.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

if sys.platform != "win32":
    print("SKIP: solo Windows")
    sys.exit(0)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("AURA_DB", str(Path(tempfile.gettempdir()) / f"aura-test-manos-{os.getpid()}.db"))

fails = 0
skips = []


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:400].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


def skip(name, why):
    skips.append(name)
    print(f"[SKIP] {name}: {why}", flush=True)


# ------------------------------------------------------------------ the test's own app (its own process)
APP = r'''
import json, os, sys, time
from PySide6 import QtCore, QtGui, QtWidgets
dir_ = sys.argv[1]
app = QtWidgets.QApplication(sys.argv[:1])
st = {"esc": 0, "nada": 0, "menu": "", "dialogo": "", "nueva": 0, "ctx": ""}

class Win(QtWidgets.QWidget):
    def keyPressEvent(self, ev):
        if ev.key() == QtCore.Qt.Key.Key_Escape:
            st["esc"] += 1
        super().keyPressEvent(ev)

w = Win()
w.setWindowTitle("Manos de prueba " + str(os.getpid()))
w.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
g = QtWidgets.QGridLayout(w)
casilla = QtWidgets.QCheckBox("Casilla de prueba")
ra, rb = QtWidgets.QRadioButton("Opción A"), QtWidgets.QRadioButton("Opción B")
color = QtWidgets.QComboBox(); color.addItems(["Rojo", "Verde", "Azul"]); color.setAccessibleName("Color")
brillo = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal); brillo.setRange(0, 100); brillo.setAccessibleName("Brillo")
cantidad = QtWidgets.QSpinBox(); cantidad.setRange(0, 50); cantidad.setAccessibleName("Cantidad")
nombre = QtWidgets.QLineEdit("Ana"); nombre.setAccessibleName("Nombre")
notas = QtWidgets.QPlainTextEdit("Primera linea del documento\nSegunda linea con la palabra clavo\nTercera linea final")
notas.setAccessibleName("Notas")
frutas = QtWidgets.QListWidget(); frutas.addItems([f"Fruta {i}" for i in range(60)]); frutas.setAccessibleName("Frutas")
frutas.setFixedHeight(90)
frutas.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
def ctx(p):
    m = QtWidgets.QMenu(frutas)
    m.addAction("Borrar fila", lambda: st.__setitem__("ctx", "Borrar fila"))
    m.addAction("Copiar fila", lambda: st.__setitem__("ctx", "Copiar fila"))
    m.exec(frutas.mapToGlobal(p))
frutas.customContextMenuRequested.connect(ctx)
pedidos = QtWidgets.QTableWidget(50, 2); pedidos.setAccessibleName("Pedidos"); pedidos.setFixedHeight(110)
for i in range(50):
    pedidos.setItem(i, 0, QtWidgets.QTableWidgetItem(f"Pedido {i}")); pedidos.setItem(i, 1, QtWidgets.QTableWidgetItem(str(i * 10)))
arbol = QtWidgets.QTreeWidget(); arbol.setHeaderHidden(True); arbol.setAccessibleName("Arbol")
rama = QtWidgets.QTreeWidgetItem(["Carpeta"]); rama.addChildren([QtWidgets.QTreeWidgetItem(["Hoja uno"]), QtWidgets.QTreeWidgetItem(["Hoja dos"])])
arbol.addTopLevelItem(rama); arbol.setFixedHeight(80)
abrir = QtWidgets.QPushButton("Abrir diálogo")
def dialogo():
    d = QtWidgets.QDialog(w); d.setWindowTitle("Confirmar prueba"); d.setModal(True)
    v = QtWidgets.QVBoxLayout(d); v.addWidget(QtWidgets.QLabel("¿Seguro que quieres seguir?"))
    for t in ("Sí", "No"):
        b = QtWidgets.QPushButton(t); v.addWidget(b); b.clicked.connect(lambda _=False, t=t: (st.__setitem__("dialogo", t), d.accept()))
    d.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
    d.open()
abrir.clicked.connect(dialogo)
menu_b = QtWidgets.QPushButton("Menú prueba")
menu = QtWidgets.QMenu(menu_b)
for t in ("Copiar", "Pegar"):
    menu.addAction(t, lambda t=t: st.__setitem__("menu", t))
menu_b.setMenu(menu)
nada = QtWidgets.QPushButton("No hace nada"); nada.clicked.connect(lambda: st.__setitem__("nada", st["nada"] + 1))
ayuda = QtWidgets.QPushButton("Con ayuda"); ayuda.setToolTip("Ayuda de prueba")
QtGui.QShortcut(QtGui.QKeySequence("Ctrl+T"), w, activated=lambda: (st.__setitem__("nueva", st["nueva"] + 1),
                QtWidgets.QMessageBox.information(w, "Nueva prueba", "Ventana nueva de prueba")))
for i, x in enumerate((casilla, ra, rb, color, brillo, cantidad, nombre, notas, frutas, pedidos, arbol, abrir, menu_b, nada, ayuda)):
    g.addWidget(x, i // 3, i % 3)
w.resize(760, 560); w.move(40, 40); w.show()
def guardar():
    s = dict(st, casilla=casilla.isChecked(), a=ra.isChecked(), b=rb.isChecked(), color=color.currentText(),
             brillo=brillo.value(), cantidad=cantidad.value(), nombre=nombre.text(), notas=notas.toPlainText(),
             frutas=[i.text() for i in frutas.selectedItems()], rama=rama.isExpanded(),
             pedidos=[i.text() for i in pedidos.selectedItems() if i.column() == 0], pid=os.getpid(),
             hwnd=int(w.winId()), listo=True)
    tmp = os.path.join(dir_, "estado.tmp"); open(tmp, "w", encoding="utf-8").write(json.dumps(s)); os.replace(tmp, os.path.join(dir_, "estado.json"))
    if os.path.exists(os.path.join(dir_, "salir")):
        app.quit()
t = QtCore.QTimer(); t.timeout.connect(guardar); t.start(60)
app.exec()
'''

work = Path(tempfile.mkdtemp(prefix="aura-test-manos-"))
(work / "app.py").write_text(APP, encoding="utf-8")
env = {**os.environ, "QT_ACCESSIBILITY": "1"}
proc = subprocess.Popen([sys.executable, str(work / "app.py"), str(work)], env=env, creationflags=0x08000000)


def estado() -> dict:
    for _ in range(30):
        try:
            return json.loads((work / "estado.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(0.03)
    return {}


def ids(text: str) -> dict:
    return {m.group(2): m.group(1) for m in re.finditer(r"\[(\d+)\] [^«\n]*«([^»]*)»", text)}


import desktop  # noqa: E402
import system_tools as st  # noqa: E402
import teclado_comun as tk  # noqa: E402

user_fg = st.user32.GetForegroundWindow() or 0
try:
    t0 = time.monotonic()
    while not estado().get("listo") and time.monotonic() - t0 < 25:
        time.sleep(0.2)
    e = estado()
    hwnd = e.get("hwnd") or 0
    check("la app de prueba abrió su ventana", bool(hwnd) and st.user32.IsWindow(hwnd), e.get("pid"))
    if not hwnd:
        raise SystemExit(1)  # never act on any other window
    time.sleep(1.0)  # its accessibility tree
    X = hex(hwnd)

    # -------------------------------------------------------------- the specs: the same as Linux 2.1 (its text, read)
    src = (HERE.parent / "desktop_linux.py").read_text(encoding="utf-8")
    spec = {s["function"]["name"]: s["function"] for s in desktop.specs()}
    for name in ("pulsar", "escribir", "teclas", "clic", "desplazar"):
        m = re.search(r'\n    "' + name + r'": \((.*?)\),\n    "', src[src.index("SPECS_LINUX = {"):], re.S)
        linux_desc = re.search(r'"([^"]*)"', m.group(1)).group(1) if m else None
        check(f"spec de {name}: la misma descripción que en Linux 2.1", spec[name]["description"].startswith(linux_desc or "\0"),
              (spec[name]["description"], linux_desc))
    check("pulsar tiene como= y a=", {"id", "como", "a"} <= set(spec["pulsar"]["parameters"]["properties"]),
          spec["pulsar"]["parameters"])
    check("clic tiene como= y a=", {"x", "y", "como", "a"} <= set(spec["clic"]["parameters"]["properties"]))
    check("escribir: reemplazar=si|no|cursor|frase",
          "frase" in spec["escribir"]["parameters"]["properties"]["reemplazar"]["description"])

    # -------------------------------------------------------------- teclas: natural names, never the session keys
    kn = desktop._keyname
    P = lambda t: tk.parse_keys(t, kn)  # noqa: E731
    check("«control t»", P("control t") == (["ctrl+t"], ""), P("control t"))
    check("«abajo 5 veces»", P("abajo 5 veces")[0] == ["Down"] * 5, P("abajo 5 veces"))
    check("«suprimir»", P("suprimir")[0] == ["Delete"], P("suprimir"))
    check("«ctrl++» (acercar)", P("ctrl++")[0] == ["ctrl+plus"], P("ctrl++"))
    check("«Ctrl + Mayús + N»", P("Ctrl + Mayús + N")[0] == ["ctrl+shift+n"], P("Ctrl + Mayús + N"))
    check("«ctrl+c ctrl+v»", P("ctrl+c ctrl+v")[0] == ["ctrl+c", "ctrl+v"], P("ctrl+c ctrl+v"))
    check("una tecla que no existe no pulsa nada", not P("ctrl+tecla_rara")[0] and "no pulsé nada" in P("ctrl+tecla_rara")[1])
    for bad in ("ctrl alt supr", "control alt suprimir", "windows l", "super+l", "ctrl+alt+F2"):
        check(f"nunca «{bad}» (cierra, bloquea o cambia la sesión)", not P(bad)[0] and "No pulso" in P(bad)[1], P(bad))
    every = ["Return", "Escape", "Prior", "Next", "BackSpace", "Caps_Lock", "Print", "Menu", "ctrl+plus", "ctrl+minus",
             "ctrl+comma", "ctrl+period", "ctrl+slash", "ctrl+equal", "ISO_Level3_Shift", "super", "F24", "shift+Tab"]
    check("cada nombre de teclado_comun se puede pulsar aquí", all(st.parse_combo(desktop._combo(c)) for c in every),
          [c for c in every if not st.parse_combo(desktop._combo(c))])
    r = desktop.run("teclas", {"teclas": "ctrl+alt+supr", "ventana": X})
    check("teclas ctrl+alt+supr: no pulsa nada", not r["ok"] and "No pulso" in r["text"], r["text"])

    # -------------------------------------------------------------- elementos: lists, rows out of view
    r = desktop.run("elementos", {"ventana": X})
    f = ids(r["text"])
    check("elementos de la ventana de prueba", all(k in f for k in ("Casilla de prueba", "Color", "Brillo", "Nombre",
                                                                    "Abrir diálogo", "No hace nada")), r["text"][:600])
    check("dice cuántas filas tiene una tabla (Grid)", re.search(r"Hay 50 filas en la lista «Pedidos»", r["text"]) is not None,
          r["text"][:300])
    check("de una lista que solo publica lo que se ve (Qt) dice que hay más", "La lista «Frutas» tiene más filas" in r["text"],
          r["text"][:400])
    check("las filas que no se ven no salen sin filtro", "Fruta 55" not in f and "Pedido 45" not in f,
          [k for k in f if k.startswith(("Fruta", "Pedido"))])
    r2 = desktop.run("elementos", {"ventana": X, "filtro": "pedido 45"})
    g = ids(r2["text"])
    check("con filtro sale la fila que no se ve", "Pedido 45" in g and "no se ve" in r2["text"], r2["text"][:300])
    if "Pedido 45" in g:
        rr = desktop.run("pulsar", {"id": g["Pedido 45"]})
        time.sleep(0.2)
        check("y se pulsa (queda seleccionada)", rr["ok"] and estado().get("pedidos") == ["Pedido 45"],
              (rr["text"], estado().get("pedidos")))
    LOCKED = st.session_locked()
    if LOCKED:
        skip("una fila de Qt que no se ve, bajando con la rueda", "la sesión está bloqueada (la rueda no llega)")
    else:
        r2 = desktop.run("elementos", {"ventana": X, "filtro": "fruta 55"})
        g = ids(r2["text"])
        check("una lista Qt: baja con la rueda hasta la fila", "Fruta 55" in g, r2["text"][:300])
        if "Fruta 55" in g:
            rr = desktop.run("pulsar", {"id": g["Fruta 55"]})
            time.sleep(0.2)
            check("y se pulsa", rr["ok"] and estado().get("frutas") == ["Fruta 55"], (rr["text"], estado().get("frutas")))

    # -------------------------------------------------------------- marcar / desmarcar
    rr = desktop.run("pulsar", {"id": f["Casilla de prueba"], "como": "marcar"})
    time.sleep(0.15)
    check("marcar marca y dice cómo quedó", rr["ok"] and estado()["casilla"] and "marcado" in rr["text"], rr["text"])
    rr = desktop.run("pulsar", {"id": f["Casilla de prueba"], "como": "marcar"})
    check("marcar lo ya marcado no lo toca", rr["ok"] and "ya estaba marcado" in rr["text"] and estado()["casilla"], rr["text"])
    rr = desktop.run("pulsar", {"id": f["Casilla de prueba"], "como": "desmarcar"})
    time.sleep(0.15)
    check("desmarcar", rr["ok"] and not estado()["casilla"] and "sin marcar" in rr["text"], rr["text"])
    if "Opción B" in f:
        rr = desktop.run("pulsar", {"id": f["Opción B"], "como": "marcar"})
        time.sleep(0.15)
        check("marcar una opción (radio)", rr["ok"] and estado()["b"], rr["text"])

    # -------------------------------------------------------------- a=: a drop-down's option, a slider, a number
    rr = desktop.run("pulsar", {"id": f["Color"], "a": "Azul"})
    time.sleep(0.15)
    if LOCKED:  # a Qt drop-down takes a choice only from the keyboard
        check("a= en un desplegable de Qt con la sesión bloqueada: dice que no pudo, sin cambiarlo",
              not rr["ok"] and "teclado" in rr["text"] and estado()["color"] == "Rojo", (rr["text"], estado()["color"]))
    else:
        check("a= elige la opción del desplegable", rr["ok"] and estado()["color"] == "Azul" and "Azul" in rr["text"],
              (rr["text"], estado()["color"]))
    color0 = estado()["color"]
    rr = desktop.run("pulsar", {"id": f["Color"], "a": "Morado"})
    check("a= con una opción que no tiene: dice cuáles tiene", not rr["ok"] and "Rojo" in rr["text"]
          and estado()["color"] == color0, rr["text"])
    rr = desktop.run("pulsar", {"id": f["Brillo"], "a": "70"})
    time.sleep(0.1)
    check("a= pone el deslizador en un valor", rr["ok"] and estado()["brillo"] == 70, (rr["text"], estado()["brillo"]))
    rr = desktop.run("pulsar", {"id": f["Brillo"], "a": "25%"})
    time.sleep(0.1)
    check("a= en %", rr["ok"] and estado()["brillo"] == 25, (rr["text"], estado()["brillo"]))
    if "Cantidad" in f:
        rr = desktop.run("pulsar", {"id": f["Cantidad"], "a": "7"})
        time.sleep(0.1)
        check("a= en un número", rr["ok"] and estado()["cantidad"] == 7, (rr["text"], estado()["cantidad"]))

    # -------------------------------------------------------------- a tree's branch
    r = desktop.run("elementos", {"ventana": X, "filtro": "carpeta"})
    c = ids(r["text"]).get("Carpeta")
    if c:
        rr = desktop.run("pulsar", {"id": c, "como": "marcar"})
        time.sleep(0.15)
        if LOCKED:  # a Qt tree unfolds only from the keyboard
            check("marcar una rama de Qt con la sesión bloqueada: dice que no quedó desplegada",
                  not rr["ok"] and "no quedó desplegado" in rr["text"] and not estado()["rama"], rr["text"])
        else:
            check("marcar una rama la despliega", rr["ok"] and estado()["rama"], rr["text"])
            rr = desktop.run("pulsar", {"id": c, "como": "desmarcar"})
            time.sleep(0.15)
            check("desmarcar la pliega", rr["ok"] and not estado()["rama"], rr["text"])
    else:
        check("la rama del árbol sale en elementos", False, r["text"][:300])

    # -------------------------------------------------------------- nothing changed: said, and not a third time
    texts = [desktop.run("pulsar", {"id": f["No hace nada"]}) for _ in range(3)]
    check("sin efecto: lo dice", texts[0]["ok"] and "no cambió nada" in texts[0]["text"] and texts[0].get("sin_efecto"),
          texts[0]["text"])
    check("la segunda vez propone otra vía", "por segunda vez" in texts[1]["text"] and "otra vía" in texts[1]["text"],
          texts[1]["text"])
    check("la tercera no la repite", not texts[2]["ok"] and "No lo repetí" in texts[2]["text"] and estado()["nada"] == 2,
          (texts[2]["text"], estado()["nada"]))

    # -------------------------------------------------------------- a menu opens: its options with ids
    rr = desktop.run("pulsar", {"id": f["Menú prueba"]})
    m = ids(rr["text"])
    check("pulsar un botón con menú dice las opciones del menú", "se abrió el menú" in rr["text"] and "Copiar" in m,
          rr["text"])
    if "Copiar" in m:
        r3 = desktop.run("elementos", {"ventana": X})
        check("elementos con un menú abierto lo pone primero", r3["text"].split("\n")[1:2] == ["Menú abierto:"]
              or "Menú abierto:" in r3["text"].split("\n")[1:4], r3["text"][:200])
        rr = desktop.run("pulsar", {"id": m["Copiar"]})
        time.sleep(0.2)
        check("y pulsar la opción la elige", rr["ok"] and estado()["menu"] == "Copiar", (rr["text"], estado()["menu"]))
    rr = desktop.run("pulsar", {"id": f["Menú prueba"], "a": "Pegar"})
    time.sleep(0.2)
    check("a= elige en el menú de un botón", rr["ok"] and estado()["menu"] == "Pegar", (rr["text"], estado()["menu"]))

    # -------------------------------------------------------------- a modal dialog: said, first, and in the way
    rr = desktop.run("pulsar", {"id": f["Abrir diálogo"]})
    d = ids(rr["text"])
    check("se abrió el diálogo, con lo que dice y sus botones", "se abrió el diálogo «Confirmar prueba»" in rr["text"]
          and "Seguro" in rr["text"] and "Sí" in d and "No" in d, rr["text"])
    rr = desktop.run("pulsar", {"id": f["Casilla de prueba"]})
    check("con el diálogo delante no pulsa detrás", not rr["ok"] and "Contéstalo antes" in rr["text"]
          and not estado()["casilla"], rr["text"])
    r = desktop.run("elementos", {"ventana": X})
    check("elementos da primero el diálogo", r["ok"] and "hay un diálogo" in r["text"] and "«Sí»" in r["text"]
          and "Casilla de prueba" not in r["text"], r["text"][:300])
    d = ids(r["text"])
    if "No" in d:
        rr = desktop.run("pulsar", {"id": d["No"]})
        time.sleep(0.2)
        check("contestarlo lo cierra y lo dice", rr["ok"] and estado()["dialogo"] == "No" and "se cerró" in rr["text"],
              rr["text"])

    # -------------------------------------------------------------- escribir: modes, read back, documents kept
    r = desktop.run("elementos", {"ventana": X})
    f = ids(r["text"])
    rr = desktop.run("escribir", {"id": f["Nombre"], "texto": "Luis"})
    check("escribir por defecto en un campo de una línea lo sustituye", rr["ok"] and estado()["nombre"] == "Luis",
          (rr["text"], estado()["nombre"]))
    rr = desktop.run("escribir", {"id": f["Nombre"], "texto": " Pérez", "reemplazar": "no"})
    check("reemplazar=no añade al final", rr["ok"] and estado()["nombre"] == "Luis Pérez", (rr["text"], estado()["nombre"]))
    rr = desktop.run("escribir", {"id": f["Nombre"], "texto": "Sr. ", "reemplazar": "inicio"})
    check("reemplazar=inicio", rr["ok"] and estado()["nombre"] == "Sr. Luis Pérez", (rr["text"], estado()["nombre"]))
    rr = desktop.run("escribir", {"id": f["Nombre"], "texto": "Juan", "reemplazar": "Luis"})
    check("reemplazar=frase cambia solo esa frase", rr["ok"] and estado()["nombre"] == "Sr. Juan Pérez",
          (rr["text"], estado()["nombre"]))
    rr = desktop.run("escribir", {"id": f["Nombre"], "texto": "x", "reemplazar": "Pedro"})
    check("una frase que no está: no cambia nada", not rr["ok"] and estado()["nombre"] == "Sr. Juan Pérez", rr["text"])
    doc0 = estado()["notas"]
    notas = f.get("Notas")
    if notas:
        rr = desktop.run("escribir", {"id": notas, "texto": "martillo", "reemplazar": "clavo"})
        time.sleep(0.15)
        check("reemplazar=frase en un documento", rr["ok"] and estado()["notas"] == doc0.replace("clavo", "martillo"),
              (rr["text"], estado()["notas"]))
        doc1 = estado()["notas"]
        rr = desktop.run("escribir", {"id": notas, "texto": "añadido"})
        time.sleep(0.15)
        now = estado()["notas"]
        check("un documento con texto no se borra por defecto: escribe en el cursor",
              all(x in now for x in doc1.split("\n")) and "añadido" in now and "no lo borré" in rr["text"],
              (rr["text"], now))
    else:
        check("el documento sale en elementos", False, r["text"][:300])

    # -------------------------------------------------------------- the keyboard «held» (agarre_win)
    import agarre  # noqa: E402
    e0 = agarre.mirar()
    check("agarre en Windows: mirar() dice si hay un menú con las teclas y qué modificadoras están pulsadas",
          set(e0) == {"tomado", "pulsadas"} and isinstance(e0["pulsadas"], list), e0)
    check("agarre.frase() para su diagnóstico", agarre.frase().startswith("TECLADO:"), agarre.frase())
    check("agarre.asegurar() sin nada atascado no hace nada", agarre.asegurar(estado()["pid"]) == "")

    # -------------------------------------------------------------- Escape twice: the reader (raw input)
    import manos  # noqa: E402
    import manos_win  # noqa: E402
    vistos = []
    mm = manos.Manos(lambda n: vistos.append(n))
    mm.listo.wait(3)
    check("el lector de teclas arranca en Windows (raw input)", mm.vivo and isinstance(mm, manos_win.Manos))
    T = mm._tecla
    T(0x1B, False, False, 0); T(0x1B, True, False, 0); T(0x1B, False, False, 0); T(0x1B, True, False, 0)
    check("dos Escape seguidos de su teclado la paran", vistos == [2], vistos)
    vistos.clear()
    time.sleep(0.6)
    T(0x1B, False, False, 0); T(0x1B, True, False, 0); T(0x41, False, False, 0); T(0x41, True, False, 0)
    T(0x1B, False, False, 0); T(0x1B, True, False, 0)
    check("Escape, letra, Escape no la para", vistos == [], vistos)
    time.sleep(0.6)
    T(0x1B, False, True, manos_win.AURA_TAG); T(0x1B, True, True, manos_win.AURA_TAG)
    T(0x1B, False, True, manos_win.AURA_TAG); T(0x1B, True, True, manos_win.AURA_TAG)
    check("sus propios Escape (AURA_TAG) no cuentan", vistos == [], vistos)
    time.sleep(0.6)
    T(0x1B, False, False, 0)
    T(0x1B, False, False, 0)  # held: Windows repeats it
    T(0x1B, False, False, 0)
    check("mantener Escape pulsado no es pulsarlo dos veces", vistos == [], vistos)
    T(0x1B, True, False, 0)
    vistos.clear()
    time.sleep(0.6)
    with manos.mias():
        T(0x1B, False, True, 0); T(0x1B, True, True, 0); T(0x1B, False, True, 0); T(0x1B, True, True, 0)
    check("lo que llega de un programa mientras ella teclea es suyo", vistos == [], vistos)
    time.sleep(0.6)
    T(0x1B, False, True, 0); T(0x1B, True, True, 0); T(0x1B, False, True, 0); T(0x1B, True, True, 0)
    check("lo que llega de un programa cuando ella no teclea es de él (escritorio remoto)", vistos == [2], vistos)
    check("ceder nunca espera en el hilo de la interfaz", manos.ceder() == 0.0)
    manos.tecla_at = time.monotonic()
    waited = []
    th = threading.Thread(target=lambda: waited.append(manos.ceder(2.0)))
    th.start()
    th.join(3)
    check("ceder espera a que haga una pausa", waited and 0.3 < waited[0] < 1.0, waited)
    manos.tecla_at = 0.0
    th = threading.Thread(target=lambda: waited.append(manos.ceder(2.0)))
    th.start()
    th.join(6)
    check("ceder no espera nunca más de lo dicho", len(waited) == 2 and waited[1] <= 4.3, waited)

    # what the app does with it: only when there is something to stop, and three times in a terminal
    try:
        import types  # noqa: E402

        import aura_app as gapp  # noqa: E402
        gapp.sev = lambda *_a: None

        def paradas(n, busy=False, terminal=False, puesto=True):
            r_ = []
            yo = types.SimpleNamespace(settings={"escape_para": puesto}, engine=types.SimpleNamespace(busy=busy),
                                       confirm_current=None, confirm_queue=[], voice_speaking=False,
                                       voice_out=types.SimpleNamespace(speaking=False), stop_all=lambda: r_.append(1))
            old = gapp.system_tools.is_terminal
            gapp.system_tools.is_terminal = lambda w: terminal
            try:
                gapp.App._escape_para(yo, n)
            finally:
                gapp.system_tools.is_terminal = old
            return len(r_)
        check("trabajando: dos Escape lo paran todo", paradas(2, busy=True) == 1)
        check("sin nada que parar: nada", paradas(2) == 0)
        check("en una terminal dos son suyos y tres la paran", (paradas(2, True, True), paradas(3, True, True)) == (0, 1))
        check("apagado en Ajustes: nada", paradas(2, True, puesto=False) == 0)
        src_app = (HERE.parent / "aura_app.py").read_text(encoding="utf-8")
        check("la app arranca el lector también en Windows", 'sys.platform in ("linux", "win32")' in src_app)
        check("Ajustes (Qt) tiene el interruptor «Pararla con la tecla Escape»", '"escape_para"' in
              (HERE.parent / "ui_qt" / "ajustes.py").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        check("aura_app._escape_para", False, f"{type(exc).__name__}: {exc}")

    # -------------------------------------------------------------- real input: only on an unlocked desktop
    if st.session_locked():
        for n_ in ("Escape inyectado: lo ve el lector y lo recibe la ventana", "teclas control t: dice qué se abrió",
                   "escribir en el cursor", "encima: la ayuda", "clic derecho: el menú contextual"):
            skip(n_, "la sesión de Windows está bloqueada (no llega ninguna entrada)")
    elif not st.activate_verified(hwnd):
        skip("entrada real", "Windows no dejó poner delante la ventana de prueba")
    else:
        vistos.clear()
        e0 = estado()["esc"]
        time.sleep(0.6)
        if (st.user32.GetForegroundWindow() or 0) == hwnd:  # ONLY into the test's own window
            ins = []
            for _ in range(2):
                for up in (False, True):
                    i = st._key_input(0x1B, up)
                    i.ki.dwExtraInfo = 0  # as if it came from another program (not hers)
                    ins.append(i)
            st.user32.SendInput(len(ins), (st.INPUT * len(ins))(*ins), st.sizeof(st.INPUT))
            time.sleep(0.4)
            check("Escape inyectado: lo ve el lector", vistos == [2], (vistos, mm.visto))
            check("y la ventana también lo recibe (no se lo come)", estado()["esc"] - e0 == 2, estado()["esc"] - e0)
            vistos.clear()
            st.key_combo("Escape", "Escape")  # hers
            time.sleep(0.4)
            check("sus Escape llegan a la ventana pero no la paran", vistos == [] and estado()["esc"] - e0 == 4,
                  (vistos, estado()["esc"] - e0))
        else:
            skip("Escape inyectado", "la ventana de prueba no quedó delante")
        rr = desktop.run("teclas", {"teclas": "control t", "ventana": X})
        time.sleep(0.3)
        check("teclas «control t»: pulsa y dice qué se abrió", rr["ok"] and estado()["nueva"] == 1
              and "Nueva prueba" in rr["text"], rr["text"])
        nueva = next((h for h, v in desktop._tops().items() if v[2] == "Nueva prueba" and v[0] == estado()["pid"]), 0)
        if nueva:
            desktop.run("teclas", {"teclas": "escape", "ventana": hex(nueva)})
        r = desktop.run("elementos", {"ventana": X})
        f = ids(r["text"])
        rr = desktop.run("pulsar", {"id": f["Nombre"], "como": "raton"})
        rr = desktop.run("escribir", {"texto": "Eva", "ventana": X})
        check("escribir en el cursor (el campo con el foco)", rr["ok"] and estado()["nombre"] == "Eva",
              (rr["text"], estado()["nombre"]))
        rr = desktop.run("pulsar", {"id": f["Con ayuda"], "como": "encima"})
        check("encima: dice lo que enseña su ayuda", rr["ok"] and "Ayuda de prueba" in rr["text"], rr["text"])
        r = desktop.run("elementos", {"ventana": X, "filtro": "fruta 3"})
        g = ids(r["text"])
        if "Fruta 3" in g:
            rr = desktop.run("pulsar", {"id": g["Fruta 3"], "como": "derecho"})
            m = ids(rr["text"])
            check("clic derecho en una fila: su menú, con ids", "Borrar fila" in m, rr["text"])
            if "Copiar fila" in m:
                desktop.run("pulsar", {"id": m["Copiar fila"]})
                time.sleep(0.2)
                check("y su opción se elige", estado()["ctx"] == "Copiar fila", estado()["ctx"])
        check("al terminar ninguna tecla modificadora está pulsada", not st.modifiers_down(), st.modifiers_down())
    mm.parar()
    time.sleep(0.3)
    check("el lector se para cuando se le dice", not mm.vivo)
finally:
    (work / "salir").write_text("1")
    try:
        proc.wait(5)
    except subprocess.TimeoutExpired:
        proc.kill()
    if user_fg and st.user32.IsWindow(user_fg) and (st.user32.GetForegroundWindow() or 0) != user_fg:
        st.activate_verified(user_fg)  # the focus back where it was

print("FAILS:", fails, "| SKIPS:", len(skips))
sys.exit(1 if fails else 0)
