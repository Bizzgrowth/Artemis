"""The benchmark's calculator task (calc_abrir_sumar, «abre la calculadora de prueba y suma 12 más 30») with the
REAL desktop tools, on Windows (UI Automation) and Linux (AT-SPI), against the benchmark's Qt test app run as THIS
test's own windows (closed at the end). Real run 20/12 19:40: the display ended at «32»; the model had pressed the
id of «2» where it meant «3» and every tool answered a bare «Pulsé «2»»: nothing showed the slip until the end.
The tools now read back what the action left on screen:

- pulsar says what the press changed in its window's fields/labels («Pantalla» dice ahora «12+2»), and presses
  right after opening the window all count (1 2 + 3 0 = gives 42, three times);
- escribir with the field's id types «12+30», checks the field shows it before Intro, and says the result (42);
- escribir at the cursor into a field that already had text («0») does not press Intro on «05+9» (it was
  «Error» on 20/12 17:17) and says what the field holds;
- the pure helpers (cambio_visible, texto_ok).

Linux: run on a test display (wsl_tests.sh: Xvfb :91 + its own D-Bus); it starts the benchmark's minimal window
manager there. The Qt app needs PySide6 (the project venv on Windows, ~/aura-venv on Linux); without it only the
pure checks run. Run alone: .venv\\Scripts\\python.exe aura\\tests\\test_calculadora_real.py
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
os.environ["AURA_DB"] = str(Path(tempfile.gettempdir()) / f"aura-test-calc-{os.getpid()}.db")
WINDOWS = sys.platform == "win32"

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:400].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


# ------------------------------------------------------------------ pure helpers
from desktop_comun import cambio_visible, texto_ok  # noqa: E402

F = lambda n, t: (True, n, t)  # noqa: E731
L = lambda t: (False, t, "")  # noqa: E731
cv = cambio_visible([F("Pantalla", "12+"), L("x")], [F("Pantalla", "12+2"), L("x")])
check("cambio_visible: el campo que cambió, con su nombre", cv == " («Pantalla» dice ahora «12+2»)", cv)
check("cambio_visible: una etiqueta nueva", cambio_visible([L("Contador: 0")], [L("Contador: 1")])
      == " (ahora se ve «Contador: 1»)")
check("cambio_visible: nada cambió o cambió toda la ventana: nada que decir",
      cambio_visible([L("a")], [L("a")]) == "" and cambio_visible([L("a")], [L(str(k)) for k in range(9)]) == ""
      and cambio_visible(None, [L("a")]) == "")
check("texto_ok: lo escrito está en el campo", texto_ok("12+30", "12+30") and texto_ok("5+9", "05+9")
      and not texto_ok("12+30", "12+3") and texto_ok("x", None))
check("texto_ok al principio (reemplazado): «012+30» no vale, un final autocompletado sí",
      not texto_ok("12+30", "012+30", True) and texto_ok("youtu", "youtube.com", True))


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

work = Path(tempfile.mkdtemp(prefix="aura-test-calc-"))
wm = None
if not WINDOWS:
    from gi.repository import Atspi, GLib
    st.atspi(lambda: Atspi.get_desktop(0).get_child_count())
    wm = subprocess.Popen([sys.executable, str(BANCO / "wm_minimo.py")], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
    time.sleep(0.5)
env = {**os.environ, "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1", "QT_ACCESSIBILITY": "1"}
env.pop("NO_AT_BRIDGE", None)
app = subprocess.Popen([py, str(BANCO / "app_prueba.py"), "--dir", str(work), "--ventanas", "formulario",
                        "--x", "60", "--y", "60"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       **({"creationflags": 0x08000000} if WINDOWS else {}))


def state() -> dict:
    for _ in range(20):
        try:
            return json.loads((work / "estado.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(0.03)
    return {}


def display() -> str:
    return state().get("calculadora", {}).get("pantalla")


def xid_of(title: str) -> str:
    """This test's own window by title AND pid (never another app's window with the same title)."""
    if not WINDOWS:  # no main loop runs here: let Wnck see the windows that appeared since it last looked
        ctx = GLib.MainContext.default()
        for _ in range(500):
            if not ctx.iteration(False):
                break
    pid = int(state().get("pid") or -1)
    for w in st.windows():
        if w.get_pid() == pid and (w.get_name() or "") == title:
            return hex(w.get_xid())
    return ""


def ids(text: str) -> dict:
    return {m.group(2): m.group(1) for m in re.finditer(r"\[(\d+)\] [^«\n]*«([^»]*)»", text)}


def els(xid: str, need: str) -> dict:
    """elementos of a window by label -> id, once `need` is among them ({} if it never shows)."""
    d = ids(desktop.run("elementos", {"ventana": xid})["text"])
    return d if need in d else {}


def wait_for(fn, secs=10.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    return fn()


try:
    wait_for(lambda: state().get("listo"), 25)
    form = wait_for(lambda: xid_of("Formulario de prueba"), 15)
    check("la app de prueba abrió el formulario", bool(form), form)
    if not form:
        raise SystemExit(1)  # never act on any other window
    time.sleep(1.0)  # its accessibility tree
    f = wait_for(lambda: els(form, "Abrir calculadora"), 10)
    check("elementos del formulario", "Abrir calculadora" in f, f)

    r = desktop.run("pulsar", {"id": f["Sumar uno"]})
    check("pulsar dice lo que cambió en una etiqueta", r["ok"] and "«Contador: 1»" in r["text"], r["text"])

    # -------------------------------------------------------------- open it, and press at once
    r = desktop.run("pulsar", {"id": f["Abrir calculadora"]})
    check("pulsar «Abrir calculadora»", r["ok"], r["text"])
    calc = wait_for(lambda: xid_of("Calculadora de prueba"), 10)
    check("se abrió la calculadora", bool(calc), calc)
    if not calc:
        raise SystemExit(1)
    c = wait_for(lambda: els(calc, "Igual"), 10)
    check("elementos de la calculadora", all(k in c for k in ("1", "2", "3", "0", "Sumar", "Igual", "Pantalla",
                                                               "Borrar")), c)

    for vuelta in range(3):
        seen = []
        for k in ("1", "2", "Sumar", "3", "0", "Igual"):
            r = desktop.run("pulsar", {"id": c[k]})
            m = re.search(r"«Pantalla» dice ahora «([^»]*)»", r["text"])
            seen.append(m.group(1) if m else f"?{r['text']}")
        check(f"1 2 + 3 0 = da 42 y cada pulsación dice la pantalla (vuelta {vuelta + 1})",
              seen == ["1", "12", "12+", "12+3", "12+30", "42"] and display() == "42", (seen, display()))
        desktop.run("pulsar", {"id": c["Borrar"]})

    # -------------------------------------------------------------- the slip of 20/12 19:47 shows at once
    said = [desktop.run("pulsar", {"id": c[k]})["text"] for k in ("1", "2", "Sumar", "2")]
    check("pulsar el «2» donde iba el «3» se ve en el momento («12+2»)",
          "«Pantalla» dice ahora «12+2»" in said[-1], said[-1])
    desktop.run("pulsar", {"id": c["Borrar"]})

    # -------------------------------------------------------------- escribir with the id: read back, then Intro
    for vuelta in range(3):
        r = desktop.run("escribir", {"id": c["Pantalla"], "texto": "12+30", "enter": "si"})
        check(f"escribir «12+30» + Intro en la pantalla da 42 y lo dice (vuelta {vuelta + 1})",
              r["ok"] and "«42»" in r["text"] and display() == "42", (r["text"], display()))
        desktop.run("pulsar", {"id": c["Borrar"]})

    # -------------------------------------------------------------- escribir at the cursor after a «0»
    time.sleep(0.2)
    r = desktop.run("escribir", {"ventana": calc, "texto": "5+9", "enter": "si"})
    check("escribir sin id tras el «0» no pulsa Intro sobre «05+9» y lo dice",
          not r["ok"] and "«0»" in r["text"] and "05+9" in r["text"] and display() == "05+9", (r["text"], display()))
    desktop.run("pulsar", {"id": c["Borrar"]})
    r = desktop.run("escribir", {"id": c["Pantalla"], "texto": "5+9", "enter": "si"})
    check("y con su id sí: 14", r["ok"] and display() == "14", (r["text"], display()))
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
