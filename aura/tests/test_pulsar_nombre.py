"""pulsar(nombre=, ventana=) and senalar(que=, ventana=): a button named in a window, pressed or marked in ONE call
(the elementos look-up runs inside the tool instead of costing the model a turn before every click).

Acts ONLY on a small Qt window made here and closed at the end; the window this test takes the focus from gets it
back. Run alone with the project venv: .venv\\Scripts\\python.exe aura\\tests\\test_pulsar_nombre.py
Skips (exit 0) on other systems.
"""
import os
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
os.environ["AURA_DB"] = str(Path(tempfile.gettempdir()) / f"aura-test-pulsar-nombre-{os.getpid()}.db")

from PySide6 import QtCore, QtWidgets  # noqa: E402

app = QtWidgets.QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)

import desktop  # noqa: E402
import system_tools as st  # noqa: E402

TITLE = f"Artemis prueba nombres {os.getpid()}"
fails = 0
hits: list[str] = []


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:300].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


win = QtWidgets.QWidget()
win.setWindowTitle(TITLE)
lay = QtWidgets.QVBoxLayout(win)
for txt in ("Guardar", "Guardar como", "Cancelar", "Exportar informe"):
    b = QtWidgets.QPushButton(txt)
    b.clicked.connect(lambda _=False, t=txt: hits.append(t))
    lay.addWidget(b)
campo = QtWidgets.QLineEdit()
campo.setAccessibleName("Asunto del correo")
lay.addWidget(campo)
win.resize(360, 280)
win.move(80, 80)
win2 = QtWidgets.QWidget()  # a second window whose title also matches: the button is looked for in both
win2.setWindowTitle(TITLE + " B")
lay2 = QtWidgets.QVBoxLayout(win2)
b2 = QtWidgets.QPushButton("Solo en la segunda")
b2.clicked.connect(lambda: hits.append("Solo en la segunda"))
lay2.addWidget(b2)
win2.resize(300, 120)
win2.move(500, 80)


def pressed(want: str) -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < 2 and want not in hits:
        time.sleep(0.05)
    return want in hits


def body(hwnd: int):
    x = hex(hwnd)
    spec = next(s["function"] for s in desktop.specs() if s["function"]["name"] == "pulsar")
    check("pulsar: nombre= y ventana= en su spec, id opcional",
          {"nombre", "ventana"} <= set(spec["parameters"]["properties"]) and "id" not in spec["parameters"].get(
              "required", []), spec["parameters"])

    r = desktop.run("pulsar", {"nombre": "Cancelar", "ventana": x})
    check("pulsar por nombre: el único que encaja", r["ok"] and pressed("Cancelar"), (r["text"], hits))

    r = desktop.run("pulsar", {"nombre": "guardar", "ventana": x})
    check("pulsar por nombre: entre «Guardar» y «Guardar como», el que se llama así",
          r["ok"] and pressed("Guardar") and "Guardar como" not in hits, (r["text"], hits))

    r = desktop.run("pulsar", {"nombre": "informe", "ventana": x})
    check("pulsar por una palabra de su nombre", r["ok"] and pressed("Exportar informe"), (r["text"], hits))

    n = len(hits)
    r = desktop.run("pulsar", {"nombre": "a", "ventana": x})
    check("varios encajan: no pulsa nada y da los ids", not r["ok"] and len(hits) == n and "[" in r["text"]
          and "elige por id" in r["text"], r["text"])

    r = desktop.run("pulsar", {"nombre": "Borrar todo", "ventana": x})
    check("ninguno encaja: no pulsa nada y dice cuáles hay", not r["ok"] and len(hits) == n
          and "Cancelar" in r["text"], r["text"])

    r = desktop.run("pulsar", {"id": "", "nombre": "", "ventana": x})
    check("sin id ni nombre: falla sin pulsar", not r["ok"] and len(hits) == n, r["text"])

    # the engine's confirm says what will be pressed
    import engine
    lab = engine.Engine._label("pulsar", {"nombre": "Cancelar", "ventana": x})
    check("la confirmación nombra el botón, no la ventana", lab == "Cancelar", lab)

    r = desktop.run("escribir", {"nombre": "asunto", "ventana": x, "texto": "hola ñandú"})
    check("escribir en un campo por su nombre", r["ok"] and st.on_main(campo.text) == "hola ñandú",
          (r["text"], st.on_main(campo.text)))
    st.on_main(lambda: campo.setText(""))
    r = desktop.run("escribir", {"nombre": "asuntos", "ventana": x, "texto": "dicho de otra forma"})
    check("escribir con el nombre dicho de otra forma («asuntos» = «Asunto del correo»)",
          r["ok"] and st.on_main(campo.text) == "dicho de otra forma", (r["text"], st.on_main(campo.text)))
    check("la confirmación de escribir nombra el campo",
          engine.Engine._label("escribir", {"nombre": "asunto", "ventana": x}) == "asunto")

    r = desktop.run("senalar", {"que": "Exportar informe", "ventana": x})
    check("señalar un botón dentro de la ventana", r["ok"] and "Exportar informe" in r["text"]
          and len(hits) == n, r["text"])
    r = desktop.run("senalar", {"que": TITLE, "ventana": x})
    check("señalar la propia ventana con ventana= marca la ventana", r["ok"] and "ventana" in r["text"].lower(),
          r["text"])
    r = desktop.run("pulsar", {"nombre": "Solo en la segunda", "ventana": TITLE})
    check("ventana= que encaja con dos: pulsa en la que lo tiene", r["ok"] and pressed("Solo en la segunda"),
          (r["text"], hits))

    st.on_main(win.showMinimized)
    time.sleep(0.6)
    r = desktop.run("pulsar", {"nombre": "Cancelar", "ventana": x})
    check("ventana minimizada: la trae y pulsa", r["ok"] and hits.count("Cancelar") >= 2, (r["text"], hits))

    desktop.set_target(hwnd)  # the window he is working in
    r = desktop.run("senalar", {"que": "Exportar informe"})
    check("señalar sin ventana= busca en la ventana de trabajo", r["ok"] and "Exportar informe" in r["text"], r["text"])
    desktop.run("dibujar", {"accion": "borrar"})

    t0 = time.monotonic()
    desktop.run("pulsar", {"nombre": "Cancelar", "ventana": x})
    ms = (time.monotonic() - t0) * 1000
    check("pulsar por nombre tarda menos de 1,5 s", ms < 1500, f"{ms:.0f} ms")


def run_tests():
    hwnd = int(win.winId())
    user_fg = st.user32.GetForegroundWindow() or 0
    try:
        body(hwnd)
    except Exception:  # noqa: BLE001
        check("sin excepciones", False, traceback.format_exc())
    finally:
        st.on_main(win.close)
        st.on_main(win2.close)
        if user_fg and st.user32.IsWindow(user_fg):
            st.activate_verified(user_fg)
        st.on_main(app.quit)


win.show()
win2.show()
threading.Thread(target=lambda: (time.sleep(0.8), run_tests()), daemon=True).start()
QtCore.QTimer.singleShot(90_000, app.quit)
app.exec()
print("FAILS:", fails)
sys.exit(1 if fails else 0)
