"""23/12: «Medicina Laboral» on a Windows Terminal tab. Her own terminal window (a new Windows Terminal window, closed
at the end): señalar(ventana=xid) marks that window (it failed, then marked Chrome's taskbar icon); pulsar without
id or name says what is missing; «Rename tab» listed twice (the open menu) is pressed by name; the rename box is a
field: escribir writes it (it was refused as typing into a terminal, and teclas spelled it lowercase); teclas keeps
the capitals of spelled letters. Also: Chrome with a named profile is not a private window.

Run alone with the project venv: .venv\\Scripts\\python.exe aura\\tests\\test_terminal_pestana.py  (Windows only)
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if sys.platform != "win32":
    print("SKIP: solo Windows")
    sys.exit(0)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["AURA_DB"] = str(Path(tempfile.gettempdir()) / f"aura-test-pestana-{os.getpid()}.db")

import desktop  # noqa: E402
import system_tools as st  # noqa: E402
import teclado_comun as tk  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:300].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


keys, _e = tk.parse_keys("M e d i c i n a espacio L a b o r a l intro", desktop._keyname)
check("teclas: una mayúscula deletreada lleva shift, las demás no",
      keys[:2] == ["shift+m", "e"] and keys.count("shift+l") == 1 and keys[-2:] == ["l", "Return"], keys)
check("teclas: ctrl+T sigue siendo ctrl+t", tk.parse_keys("ctrl+T", desktop._keyname)[0] == ["ctrl+t"])
check("teclas: un texto dice que va con escribir", "escribir" in tk.parse_keys("Medicina Laboral", desktop._keyname)[1])

import browser_map_windows as bmw  # noqa: E402
for nombre, t, priv in (("X: mem - Google Chrome - Ana Ruiz (empresa.com)", "X - Google Chrome", False),
                        ("Nueva pestaña - Google Chrome (Incógnito)", "Nueva pestaña - Google Chrome", True),
                        ("Y - Microsoft Edge [InPrivate]", "Y - Microsoft Edge", True)):
    app = t.rsplit(" - ", 1)[1]
    resto = nombre[nombre.rfind(app) + len(app):].strip()
    check(f"privada por lo que sigue al navegador: «{nombre[-30:]}» -> {priv}", bool(bmw._COLA.fullmatch(resto)) == priv)

if not shutil.which("wt.exe"):
    print("[SKIP] sin Windows Terminal")
    print("FAILS:", fails)
    sys.exit(1 if fails else 0)

user_fg = st.user32.GetForegroundWindow() or 0
TITLE = f"PruebaArtemis{os.getpid()}"
before = {w.get_xid() for w in st.windows()}
subprocess.Popen(["wt.exe", "-w", "new", "--title", TITLE, "cmd", "/k", "echo prueba"])
w, t0 = None, time.monotonic()
while w is None and time.monotonic() - t0 < 15:
    time.sleep(0.4)
    w = next((x for x in st.windows() if x.get_xid() not in before and TITLE in (x.get_name() or "")), None)
check("mi ventana de Windows Terminal", w is not None)
try:
    if w is not None:
        x = hex(w.get_xid())
        time.sleep(1.5)
        r = desktop.run("senalar", {"ventana": x})
        check("señalar(ventana=xid) marca esa ventana", r["ok"] and TITLE in r["text"] and "barra" not in r["text"], r["text"])
        r = desktop.run("senalar", {"que": "ventana", "ventana": x})
        check("señalar(que=ventana, ventana=xid): esa ventana, nunca un icono parecido",
              r["ok"] and TITLE in r["text"] and "barra" not in r["text"], r["text"])
        desktop.run("dibujar", {"accion": "borrar"})
        r = desktop.run("pulsar", {"ventana": x, "como": "derecho"})
        check("pulsar sin id ni nombre dice qué falta", not r["ok"] and "Falta qué pulsar" in r["text"], r["text"])
        tab = re.search(r"\[(\d+)\] pestaña", desktop.run("elementos", {"ventana": x})["text"])
        r = desktop.run("pulsar", {"id": tab.group(1), "como": "derecho"}) if tab else {"ok": False, "text": "sin pestaña"}
        check("clic derecho en la pestaña abre su menú", r["ok"] and "menú" in r["text"], r["text"])
        r = desktop.run("pulsar", {"nombre": "Rename tab", "ventana": x})
        if not r["ok"] and "Nada coincide" in r["text"]:  # Windows Terminal in Spanish
            r = desktop.run("pulsar", {"nombre": "Cambiar nombre", "ventana": x})
        check("«Rename tab» (dos veces en la lista: el menú abierto) se pulsa por nombre", r["ok"], r["text"])
        time.sleep(0.4)
        r = desktop.run("escribir", {"texto": "Medicina Prueba", "reemplazar": "si", "enter": "si", "ventana": x})
        time.sleep(0.6)
        check("escribir en la caja del nombre de la pestaña (no es la consola)",
              r["ok"] and (w.get_name() or "").startswith("Medicina Prueba"), (r["text"], w.get_name()))
        r = desktop.run("escribir", {"texto": "dir", "ventana": x})
        check("en la consola misma sigue sin escribir", not r["ok"] and "terminal" in r["text"], r["text"])
finally:
    if w is not None:
        desktop.run("ventana", {"accion": "cerrar", "ventana": hex(w.get_xid())})
    if user_fg and st.user32.IsWindow(user_fg):
        st.activate_verified(user_fg)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
