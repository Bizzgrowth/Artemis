"""Start, restart or stop Artemis on Windows (on Linux: restart_aura.sh + aura_supervisor.sh do the same).

    python aura\\arrancar.py              # start (does nothing if she is already running)
    python aura\\arrancar.py reiniciar    # stop the running Artemis and start again (refuses if the code does not compile)
    python aura\\arrancar.py parar        # stop her

The supervisor runs detached (no console): it starts the app with the project venv, keeps the logs of the last three
runs (CONFIG\\gui.log, gui.log.1..3: a crash trace survives the restart) and starts her again after a crash, at most
5 times in 10 minutes. A normal exit (Salir) or a stop ends the supervisor too. Stdlib only.
"""

from __future__ import annotations

import os
import py_compile
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rutas  # noqa: E402

PID_SUP = rutas.RUN / "supervisor.pid"
PID_APP = rutas.RUN / "aura.pid"
LOG = rutas.CONFIG / "gui.log"
DETACHED = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | \
    getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _read_pid(p: Path) -> int:
    try:
        return int(p.read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def _kill_tree(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    else:
        import signal
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError:
            pass


def compila() -> list[str]:
    """The Artemis files that do not compile (empty = all fine)."""
    bad = []
    for f in sorted(HERE.glob("*.py")):
        try:
            py_compile.compile(str(f), doraise=True)
        except py_compile.PyCompileError as exc:
            bad.append(f"{f.name}: {exc.msg.strip().splitlines()[-1] if exc.msg else exc}")
    return bad


def parar() -> bool:
    """Stop the supervisor first (so it does not start her again), then the app. True if something was running."""
    hit = False
    for p in (PID_SUP, PID_APP):
        pid = _read_pid(p)
        if _alive(pid):
            _kill_tree(pid)
            hit = True
        try:
            p.unlink()
        except OSError:
            pass
    return hit


def _rotate() -> None:
    for i in (2, 1):
        a = LOG.with_name(f"gui.log.{i}")
        if a.exists():
            os.replace(a, LOG.with_name(f"gui.log.{i + 1}"))
    if LOG.exists() and LOG.stat().st_size:
        os.replace(LOG, LOG.with_name("gui.log.1"))


def _app_python() -> str:
    """pythonw (no console window) from the project venv on Windows; the system Python with GTK on Linux."""
    if sys.platform == "win32":
        w = rutas.VENV / "Scripts" / "pythonw.exe"
        return str(w if w.exists() else rutas.VENV_PY)
    return rutas.SYS_PY


def supervisar() -> int:
    rutas.RUN.mkdir(parents=True, exist_ok=True)
    rutas.CONFIG.mkdir(parents=True, exist_ok=True)
    PID_SUP.write_text(str(os.getpid()))
    n, since = 0, time.time()
    try:
        while True:
            _rotate()
            with open(LOG, "ab") as log:
                proc = subprocess.Popen([_app_python(), "-X", "faulthandler", str(HERE / "aura_app.py")],
                                        cwd=str(rutas.ROOT), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                PID_APP.write_text(str(proc.pid))
                rc = proc.wait()
            if rc in (0, 130, 137, 143):
                return 0  # Salir, or stopped on purpose
            if time.time() - since > 600:
                n, since = 0, time.time()
            n += 1
            if n > 5:
                return 1
            with open(LOG, "a", encoding="utf-8") as log:
                log.write(f"supervisor: Artemis se cayó (código {rc}), la arranco de nuevo\n")
            os.environ["AURA_MENU"] = "0"  # back after a crash: her menu stays closed
            time.sleep(2)
    finally:
        for p in (PID_SUP, PID_APP):
            try:
                p.unlink()
            except OSError:
                pass


def iniciar(detached: bool = True) -> int:
    if _alive(_read_pid(PID_SUP)) or _alive(_read_pid(PID_APP)):
        print("Artemis ya está en marcha.")
        return 0
    if detached:
        subprocess.Popen([_app_python(), str(HERE / "arrancar.py"), "supervisar"], cwd=str(rutas.ROOT),
                         creationflags=DETACHED, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
        print("Artemis en marcha.")
        return 0
    return supervisar()


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "iniciar"
    if cmd == "supervisar":
        return supervisar()
    if cmd == "parar":
        print("Artemis parada." if parar() else "Artemis no estaba en marcha.")
        return 0
    bad = compila()
    if bad:
        print("Hay errores de sintaxis: no arranco.\n" + "\n".join(bad))
        return 1
    if cmd == "reiniciar":
        parar()
        time.sleep(0.5)
    return iniciar()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
