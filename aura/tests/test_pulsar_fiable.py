"""pulsar is reliable and leer/elementos say what a form shows (banco 20/12), on Windows (UI Automation) and Linux
(AT-SPI), against the benchmark's Qt test app run as THIS test's own windows (closed at the end):

- a Qt button answers Invoke / AT-SPI Press with animateClick (the click lands ~100 ms later): three quick presses
  must count three, and a read right after pressing must see the new value (7 × 8 = 56);
- a list row is selected, not opened (Windows used Invoke first: «Comprar pan» was never selected);
- leer on a window gives each field's label with its value; an editable drop-down is listed by its label
  («Ciudad»), its current text as its value (Linux showed «Bogotá» as its name);
- a window name matches on its distinctive words, never only on the ones windows share («Calculadora de prueba»
  is not «Formulario de prueba»).

Linux: run on a test display (wsl_tests.sh: Xvfb :91 + its own D-Bus); it starts the benchmark's minimal window
manager there. The Qt app needs PySide6 (the project venv on Windows, ~/aura-venv on Linux); without it only the
matching checks run. Run alone: .venv\\Scripts\\python.exe aura\\tests\\test_pulsar_fiable.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
ROOT = AURA.parent
BANCO = AURA / "banco"
sys.path.insert(0, str(AURA))
os.environ["AURA_DB"] = str(Path(tempfile.gettempdir()) / f"aura-test-pulsar-{os.getpid()}.db")
WINDOWS = sys.platform == "win32"

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:400].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


# ------------------------------------------------------------------ window names (pure)
from system_tools_comun import norm, partial_ok  # noqa: E402

T = lambda *a: [norm(x) for x in a]  # noqa: E731
cases = [
    ("Calculadora de prueba", "python", "Formulario de prueba", T("Notas de prueba"), False),
    ("Calculadora de prueba", "python", "Formulario de prueba", [], False),
    ("Notas de prueba", "app prueba python3", "Formulario de prueba", [], False),  # «prueba» in the app's name too
    ("ventana de prueba 2", "python", "Formulario de prueba", [], False),
    ("navegador brave", "brave browser brave", "YouTube - Brave", [], True),
    ("el documento de word", "microsoft word winword", "informe.docx - Word", [], True),
    ("informe de ventas", "microsoft word winword", "informe.docx - Word", T("Bandeja - Outlook"), True),
    ("informe de ventas", "microsoft word winword", "informe.docx - Word", T("informe.pdf - Acrobat"), False),
]
for q, app, title, others, want in cases:
    check(f"coincidencia parcial «{q}» ~ «{title}» = {want}", partial_ok(norm(q), norm(app), norm(title), others)
          == want)


def qt_python() -> str | None:
    cands = [sys.executable]
    if WINDOWS:
        cands.append(str(ROOT / ".venv" / "Scripts" / "python.exe"))
    else:
        cands += [os.path.expanduser("~/aura-venv/bin/python"), str(ROOT / ".venv" / "bin" / "python")]
    for c in cands:
        if c and os.path.exists(c) and subprocess.run([c, "-c", "import PySide6.QtWidgets"],
                                                      capture_output=True).returncode == 0:
            return c
    return None


if not WINDOWS and os.environ.get("DISPLAY", "") in ("", ":0", ":0.0", ":1", ":1.0"):
    print("SKIP app de prueba: hace falta una pantalla de prueba (Xvfb), nunca la del usuario")
    print("FAILS:", fails)
    sys.exit(1 if fails else 0)
py = qt_python()
if py is None:
    print("SKIP app de prueba: no hay Python con PySide6")
    print("FAILS:", fails)
    sys.exit(1 if fails else 0)

if not WINDOWS:
    os.environ["GDK_BACKEND"] = "x11"
    os.environ.pop("WAYLAND_DISPLAY", None)
import desktop  # noqa: E402
import system_tools as st  # noqa: E402

work = Path(tempfile.mkdtemp(prefix="aura-test-pulsar-"))
wm = None
if not WINDOWS:
    from gi.repository import Atspi
    # bring up this session's accessibility bus before the app starts (with NO_AT_BRIDGE nothing else does)
    st.atspi(lambda: Atspi.get_desktop(0).get_child_count())
    wm = subprocess.Popen([sys.executable, str(BANCO / "wm_minimo.py")], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    time.sleep(0.5)
env = {**os.environ, "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1", "QT_ACCESSIBILITY": "1"}
env.pop("NO_AT_BRIDGE", None)  # the test runner sets it for its GTK tests; the app must expose its elements
app = subprocess.Popen([py, str(BANCO / "app_prueba.py"), "--dir", str(work), "--ventanas", "formulario,calculadora",
                        "--x", "60", "--y", "60"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       **({"creationflags": 0x08000000} if WINDOWS else {}))


def state() -> dict:
    for _ in range(20):
        try:
            return json.loads((work / "estado.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(0.03)
    return {}


def app_pid() -> int:
    return int(state().get("pid") or -1)  # the app's own pid (a venv's python.exe is a launcher)


def xid_of(title: str) -> str:
    """This test's own window by title AND pid (never another app's window with the same title)."""
    for w in st.windows():
        if w.get_pid() == app_pid() and (w.get_name() or "") == title:
            return hex(w.get_xid())
    return ""


def ids(text: str) -> dict:
    return {m.group(2): m.group(1) for m in re.finditer(r"\[(\d+)\] [^«\n]*«([^»]*)»", text)}


try:
    t0 = time.monotonic()
    while time.monotonic() - t0 < 25:
        e = state()
        if e.get("listo") and all(e.get("ventanas", {}).get(k, {}).get("abierta") for k in ("formulario",
                                                                                          "calculadora")):
            if xid_of("Calculadora de prueba") and xid_of("Formulario de prueba"):
                break
        time.sleep(0.2)
    time.sleep(1.0)  # its accessibility tree
    calc, form = xid_of("Calculadora de prueba"), xid_of("Formulario de prueba")
    check("la app de prueba abrió sus ventanas", calc and form, (calc, form))
    if not (calc and form):
        raise SystemExit(1)  # never act on any other window

    # -------------------------------------------------------------- quick presses, read right after
    r = desktop.run("elementos", {"ventana": calc})
    c = ids(r["text"])
    check("elementos de la calculadora",
          all(k in c for k in ("7", "8", "Multiplicar", "Igual", "Pantalla", "Borrar")), r["text"][:300])
    raw = 0.0
    if WINDOWS:  # how long the app itself holds an Invoke on this desktop (seen: 2 s when another UIA client lags)
        rec = desktop._elements[int(c["Borrar"])]

        def bare():
            t = time.monotonic()
            desktop._pattern(desktop._valid(rec), "Invoke").Invoke()
            return time.monotonic() - t

        raw = st.uia(bare, timeout=15)
        time.sleep(0.4)
    took = []
    for k in ("7", "Multiplicar", "8", "Igual"):
        t = time.monotonic()
        rr = desktop.run("pulsar", {"id": c[k]})
        took.append(time.monotonic() - t)
        check(f"pulsar «{k}»", rr["ok"], rr["text"])
    rr = desktop.run("leer", {"id": c["Pantalla"]})
    check("leer justo después de pulsar ve el resultado (7 × 8 = 56)", rr["text"].strip() == "56", rr["text"])
    check("cada pulsación espera su efecto sin esperas largas (< 0,6 s más lo que la app tarde en aceptarla)",
          max(took) < 0.6 + raw, f"{[round(x, 2) for x in took]} (la app tarda {raw:.2f} s en aceptar un Invoke)")

    r = desktop.run("elementos", {"ventana": form})
    f = ids(r["text"])
    for _ in range(3):
        desktop.run("pulsar", {"id": f["Sumar uno"]})
    time.sleep(0.4)
    check("tres pulsaciones seguidas cuentan tres", state().get("formulario", {}).get("contador") == 3,
          state().get("formulario", {}).get("contador"))

    # -------------------------------------------------------------- list rows are selected
    rr = desktop.run("pulsar", {"id": f["Comprar pan"]})
    time.sleep(0.2)
    check("pulsar una fila de lista la selecciona", state()["formulario"]["tarea_seleccionada"] == ["Comprar pan"],
          f"{rr['text']} {state()['formulario']['tarea_seleccionada']}")
    desktop.run("pulsar", {"id": f["Borrar tarea seleccionada"]})
    time.sleep(0.3)
    tareas = state()["formulario"]["tareas"]
    check("y el botón de borrar la borra", "Comprar pan" not in tareas and len(tareas) == 3, tareas)

    # -------------------------------------------------------------- labels with values
    check("el desplegable editable se llama por su etiqueta, con su valor aparte",
          re.search(r"desplegable «Ciudad» \(valor «Bogotá»", r["text"]) is not None, r["text"][:400])
    rr = desktop.run("leer", {"ventana": form})
    lines = rr["text"].splitlines()
    check("leer la ventana da etiquetas y valores", all(x in lines for x in ("Nombre", "Correo", "banco@prueba.test",
                                                                           "Ciudad", "Bogotá", "Pedido nº 48213",
                                                                           "Contador: 3")), rr["text"])

    # -------------------------------------------------------------- a window that is not open is not guessed
    if not WINDOWS:  # this display has only the test's windows
        rr = desktop.run("elementos", {"ventana": "Notas de prueba"})
        check("«Notas de prueba» (cerrada) no se confunde con el formulario", not rr["ok"] and
              "No hay ninguna ventana" in rr["text"], rr["text"][:160])
    names = [w.get_name() for w in st.find_windows("Calculadora de prueba") if w.get_pid() == app_pid()]
    check("«Calculadora de prueba» encuentra la calculadora", names == ["Calculadora de prueba"], names)
finally:
    try:
        with open(work / "ordenes.txt", "a", encoding="utf-8") as fh:
            fh.write("salir\n")
        app.wait(5)
    except Exception:  # noqa: BLE001
        app.kill()
    if wm is not None:
        wm.kill()

print("FAILS:", fails)
sys.exit(1 if fails else 0)
