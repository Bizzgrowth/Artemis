"""In a call on Windows: another program has the microphone now, by the system's own record (privacy settings,
«recently used»); Artemis's own ear does not count, nor a record left by a program that is gone.

    .venv\\Scripts\\python.exe aura\\tests\\test_llamada_windows.py

The real part opens the microphone with a program of this test (a copy of the Python interpreter in a temp folder, so
it is not Artemis's own program, running audio_win.py captura: nothing is kept) and checks that it is seen while it
records and no longer once it is closed. Only reads the registry; Windows itself adds that copy to its «recently used»
list. On Linux it skips (there: test_llamada.py)."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
sys.path.insert(0, str(AURA))
if sys.platform != "win32":
    print("SKIP: solo Windows (Linux: test_llamada.py)")
    sys.exit(0)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
os.environ.setdefault("AURA_DB", str(Path(tempfile.mkdtemp(prefix="aura-llamwin-db-")) / "aura.db"))
FAILS: list[str] = []

import llamada  # noqa: E402
import proc_win  # noqa: E402


def check(name: str, ok, detail="") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {str(detail)[:600]}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)
    return bool(ok)


def row(clave, start=5, stop=0, emp=False):
    return {"clave": clave, "start": start, "stop": stop, "empaquetada": emp}


def logica():
    zoom = r"C:#Apps#Zoom#Zoom.exe"
    vivo = {r"c:\apps\zoom\zoom.exe"}
    check("un programa con el micrófono abierto ahora", llamada.leer_windows(set(), [row(zoom)], vivo) == ("Zoom",))
    check("con el micrófono cerrado ya no", llamada.leer_windows(set(), [row(zoom, stop=9)], vivo) == ())
    check("si nunca lo usó, nada", llamada.leer_windows(set(), [row(zoom, start=0)], vivo) == ())
    check("los programas de Artemis no cuentan (su oído)", llamada.leer_windows({r"c:\apps\zoom\zoom.exe"}, [row(zoom)], vivo) == ())
    check("un registro de un programa que ya no corre no cuenta", llamada.leer_windows(set(), [row(zoom)], set()) == ())
    check("apps de la tienda, por su nombre", llamada.leer_windows(set(), [row("MSTeams_8wekyb3d8bbwe", emp=True),
                                                                       row("Microsoft.WindowsSoundRecorder_8wekyb3d8bbwe", emp=True)])
          == ("MSTeams", "WindowsSoundRecorder"))
    check("dos veces el mismo, una vez", llamada.leer_windows(set(), [row(zoom), row(zoom)], vivo) == ("Zoom",))
    check("el registro de verdad se lee (sin error)", isinstance(llamada._registro(), list))
    check("leer() en Windows usa el registro", isinstance(llamada.leer(), tuple))
    check("leer() con datos de pactl sigue siendo lo de Linux", llamada.leer(set(), "[]\n\x00\n[]") == ())


def key_of(path: str) -> str:
    return path.replace("\\", "#")


def mine(path: str) -> list[dict]:
    return [r for r in llamada._registro() if not r["empaquetada"] and r["clave"].lower() == key_of(path).lower()]


def wait(pred, secs=10.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.25)
    return pred()


def real():
    base = Path(sys.base_prefix)
    tmp = Path(tempfile.mkdtemp(prefix="aura-llamada-"))
    try:
        for f in [base / "python.exe", *base.glob("*.dll")]:
            shutil.copy2(f, tmp / f.name)
        env = {**os.environ, "PYTHONHOME": str(base), "PYTHONPATH": ""}
        copy = str(tmp / "python.exe")
        # through the shell, as a program he opened himself: not a child of this process (Artemis's own would not count)
        subprocess.run(["cmd", "/c", "start", "", "/b", copy, str(AURA / "audio_win.py"), "captura", "--rate", "16000", ">", "NUL"],
                       env=env, creationflags=0x08000000, timeout=20)

        def pids():
            return [x for x, _pp, e in proc_win.processes() if e.lower() == "python.exe" and proc_win.exe_path(x).lower() == copy.lower()]
        try:
            if not wait(pids, 5):
                print("[SKIP] el programa de prueba no arrancó")
                return
            path = proc_win.exe_path(pids()[0])
            if not check("Windows apunta el programa de prueba usando el micrófono",
                         wait(lambda: any(r["start"] and not r["stop"] for r in mine(path))), mine(path)):
                print("        (¿no hay micrófono, o el acceso al micrófono está desactivado para apps de escritorio?)")
            check("... y Artemis lo ve: en llamada", wait(lambda: llamada.leer_windows(rows=mine(path)) == ("Python",)),
                  llamada.leer_windows(rows=mine(path)))
            check("leer() lo incluye", "Python" in llamada.leer())
            check("en_llamada() (el vigilante en segundo plano) también", wait(lambda: "Python" in llamada.en_llamada(), 12))
        finally:
            for x in pids():
                subprocess.run(["taskkill", "/PID", str(x), "/F"], capture_output=True, creationflags=0x08000000)
            wait(lambda: not pids(), 5)
        check("cerrado: ya no", wait(lambda: llamada.leer_windows(rows=mine(path)) == ()), mine(path))
        # Artemis's own ear: the same kind of program, started by her
        q = subprocess.Popen([sys.executable, str(AURA / "audio_win.py"), "captura", "--rate", "16000"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        try:
            wait(lambda: q.stdout.read(3200))
            ear = proc_win.exe_path(os.getpid())  # the interpreter it runs on is this one (Artemis's)
            rows = wait(lambda: [r for r in mine(ear) if r["start"] and not r["stop"]])
            check("su propio oído no cuenta como llamada", rows and llamada.leer_windows(rows=rows) == (), (ear, rows))
        finally:
            q.kill()
            q.wait(5)
    finally:
        shutil.rmtree(tmp, True)


logica()
real()
print(f"FAILS: {len(FAILS)}")
sys.exit(1 if FAILS else 0)
