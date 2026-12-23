"""Windows: a command survives a REAL Artemis restart (REQUISITOS, Plan «super asistente» item 4, «comandos de fondo
como rutinas»). Before, only commands with timeout > 30 s ran as routines, and even those died: arrancar.py restarts
Artemis with `taskkill /T /F`, which stops every process whose parent chain leads to her (the warm PowerShell and the
rutinas_worker were her children).

A child process plays Artemis (the real engine with a fake LLM, the real routines reactor, the real `comando`: the same
tool path the model uses, with the default time limit), starts `powershell -c "Start-Sleep 8; 'listo'"` and is
killed the way arrancar.py restarts her (taskkill /PID <aura> /T /F) while the command runs. This process is then
the new Artemis (a new reactor adopts the record the shell host wrote and re-attaches it, and before rutinas.init()
returns the new engine has it) and checks, with no short deadline anywhere (a loaded machine is slow, not broken):
  1. the command kept running through the kill and its output «listo» is delivered after the restart, once,
     and nothing is left behind (host, PowerShell, files);
  2. «para» after the restart stops it: the PowerShell, the command's own program and the host, notice «cancelled»;
  3. «para» in the same session (the command already went on in the background) stops it and its record;
  4. a command with timeout > 30 s (rutinas_worker) also survives the kill;
  5. short commands stay fast with the routines reactor on (each command is a record while it runs).
AURA_DB / AURA_RUTINAS_DIR are temp folders; no network, no paid API, no desktop. The host script goes to rutas.RUN.

Run: .venv\\Scripts\\python.exe aura\\tests\\test_comando_reinicio_windows.py   (skips elsewhere)
"""
import json
import os
import shutil
import statistics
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
CHILD = len(sys.argv) > 1 and sys.argv[1] == "hija"
if not CHILD:
    TMP = tempfile.mkdtemp(prefix="aura-reinicio-")
    os.environ["AURA_RUTINAS_DIR"] = TMP
sys.path.insert(0, str(HERE))
import test_engine_latency as L  # noqa: E402  (AURA_DB: a temp file before anything imports store)

import test_orquesta as O  # noqa: E402
import desktop  # noqa: E402
import engine  # noqa: E402
import proc_win  # noqa: E402
import rutinas  # noqa: E402

check = L.check
REAL_RUN = desktop.run


def only_comando(name, args, confirm=None, task=None):
    """The real comando; nothing else may reach the desktop."""
    if name != "comando":
        return {"text": f"{name}: no en esta prueba", "ok": False}
    return REAL_RUN(name, args, confirm, task)


def child() -> int:
    """Artemis: run one command through the engine, say when its routine record is on disk, then wait to be killed."""
    cmd, extra, fondo_s = sys.argv[2], json.loads(sys.argv[3]), float(sys.argv[4])
    L.setup_module_fakes()
    engine.rutinas = rutinas
    desktop.run = only_comando
    desktop.snapshot = lambda: "Ventanas abiertas: ninguna"
    rutinas.init(permit=lambda *a: True)
    eng, _llm, _events = O.new_engine({"hazlo": [{"calls": [("comando", {"comando": cmd, **extra})]},
                                                 {"content": "Sigue."}]}, settings={"fondo_s": fondo_s})
    OLD.update(r.get("id") for r in table_items())  # earlier tests' records are not this command's
    eng.submit("hazlo", "parallel", "voice")
    while True:  # until the parent has it (and kills us): no deadline here, a loaded machine is just slow
        rec = running_record()
        if rec:
            print(json.dumps(rec), flush=True)
            break
        time.sleep(0.05)
    time.sleep(3600)
    return 0


OLD: set = set()


def table_items() -> list:
    try:  # read letting the reactor replace the file meanwhile
        return json.loads(proc_win.read_shared(Path(os.environ["AURA_RUTINAS_DIR"]) / "rutinas.json")).get("items", [])
    except (OSError, ValueError):
        return []


def running_record() -> dict:
    """The running command's record on disk: the one its shell host wrote, or a rutinas_worker job's row."""
    base = Path(os.environ["AURA_RUTINAS_DIR"])  # read letting the writers replace the files meanwhile
    for f in (base / "jobs").glob("*.anfitrion.json"):
        try:
            return json.loads(proc_win.read_shared(f))
        except (OSError, ValueError):
            pass
    recs = [r for r in table_items() if r.get("kind") == "fondo" and r.get("pid") and r.get("id") not in OLD]
    return {k: recs[-1].get(k) for k in ("id", "pid", "start_ticks", "shell", "job_name")} if recs else {}


def aura_child(cmd: str, extra: dict | None = None, fondo_s: float = 20.0):
    """Start the child Artemis; -> (its Popen, the record of its running command)."""
    with open(Path(TMP, "hija.log"), "ab") as err:
        p = subprocess.Popen([sys.executable, __file__, "hija", cmd, json.dumps(extra or {}), str(fondo_s)],
                             stdout=subprocess.PIPE, stderr=err, env=os.environ.copy(),
                             creationflags=proc_win.CREATE_NO_WINDOW)
    box = {}
    th = threading.Thread(target=lambda: box.update(line=p.stdout.readline()), daemon=True)
    th.start()
    th.join(900)  # generous: under load the child alone (imports, a cold PowerShell) can take minutes
    try:
        rec = json.loads((box.get("line") or b"{}").decode() or "{}")
    except ValueError:
        rec = {}
    return p, rec


def restart_kill(p) -> None:
    """What arrancar.py reiniciar does to the running Artemis."""
    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    p.wait(10)


def descendants(pid: int) -> list[int]:
    if not pid:
        return []
    kids: dict = {}
    for q, pp, _exe in proc_win.processes():
        kids.setdefault(pp, []).append(q)
    out, todo = [], [pid]
    while todo:
        for k in kids.get(todo.pop(), []):
            if k not in out:
                out.append(k)
                todo.append(k)
    return out


def wait_for(pred, secs: float) -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        if pred():
            return True
        time.sleep(0.05)
    return bool(pred())


def notes(events, rid: str) -> list[dict]:
    return [d for _t, _i, k, d in events if k == "fondo" and d.get("id") == rid]


def new_aura():
    """The restart: a new engine (its hook first) and a new reactor, which re-attaches the jobs on disk."""
    eng, _llm, events = O.new_engine({}, settings={"fondo_s": 20.0})
    rutinas.init(permit=lambda *a: True)
    return eng, events


def programs(sh: dict, exe: str = "powershell.exe") -> list[int]:
    """The command's own programs: what the shell's PowerShell started (its nested powershell.exe)."""
    return [q for q in descendants(sh.get("ps", 0)) if proc_win.exe_path(q).lower().endswith(exe)]


def test_survives_restart():
    p, rec = aura_child("powershell -c \"Start-Sleep 8; 'listo'\"")
    rid, sh = str(rec.get("id") or ""), rec.get("shell") or {}
    check("its shell host wrote the command's record before the restart (pid, PowerShell, files)",
          rid.startswith("c") and rec.get("pid") and sh.get("ps"), str(rec))
    wait_for(lambda: programs(sh), 300)  # a cold shell (no warm-up in the child) may still be loading
    time.sleep(0.5)
    inner = programs(sh)
    t_kill = time.monotonic()
    restart_kill(p)
    check("taskkill /T on Artemis leaves the host, its PowerShell and the command running",
          proc_win.alive(rec.get("pid", 0), rec.get("start_ticks"))
          and proc_win.alive(sh.get("ps", 0), sh.get("ps_start"))
          and inner and all(proc_win.alive(q) for q in inner), f"host {rec.get('pid')} ps {sh.get('ps')} {inner}")
    eng, events = new_aura()
    print(f"  retomado {time.monotonic() - t_kill:.2f} s tras matar a Artemis")
    check("the new Artemis has it again as soon as she is up (re-attached, «¿cómo vas?» lists it)",
          rid in eng.fondo and "Start-Sleep" in eng.status_text(), eng.status_text()[:200])
    ok = wait_for(lambda: notes(events, rid), 300)
    n = notes(events, rid)
    print(f"  aviso {time.monotonic() - t_kill:.2f} s tras matar a Artemis: {n[:1]}")
    check("its result arrives after the restart: done, with «listo»", ok and bool(n) and n[0]["state"] == "done"
          and "listo" in n[0]["result"], str(n))
    time.sleep(0.5)
    check("…once", len(notes(events, rid)) == 1, str(notes(events, rid)))
    gone = wait_for(lambda: not proc_win.alive(rec.get("pid") or 0, rec.get("start_ticks"))
                    and not proc_win.alive(sh.get("ps") or 0, sh.get("ps_start")), 30)
    check("…and nothing is left: the host and its PowerShell ended", gone)
    left = [f.name for f in Path(TMP, "jobs").glob(f"{rid}.*")]
    check("…nor its files (log, exit code)", not left, str(left))
    rutinas.shutdown()


def test_para_after_restart():
    p, rec = aura_child("powershell -c \"Start-Sleep 60; 'nunca'\"")
    rid, sh = str(rec.get("id") or ""), rec.get("shell") or {}
    wait_for(lambda: programs(sh), 300)
    inner = descendants(sh.get("ps", 0))
    check("(the command's record and its program before the restart)", bool(rid and programs(sh)), f"{rec} {inner}")
    restart_kill(p)
    eng, events = new_aura()
    check("the new Artemis has it as soon as she is up", rid in eng.fondo, str(list(eng.fondo)))
    tc = time.monotonic()
    stopped = eng.cancel_fondo()
    ok = wait_for(lambda: (rutinas.status(rid) or {}).get("state") == "cancelled", 60)
    print(f"  «para» tras reiniciar: parado en {time.monotonic() - tc:.2f} s")
    check("«para» after the restart stops it", stopped == [rid] and ok, f"{stopped} {rutinas.status(rid)}")
    check("…its notice says cancelled", wait_for(lambda: notes(events, rid), 30)
          and notes(events, rid)[0]["state"] == "cancelled", str(notes(events, rid)))
    alive = [q for q in [rec.get("pid"), sh.get("ps"), *inner] if q and proc_win.alive(q)]
    check("…and no process is left (host, PowerShell, the command's programs)",
          wait_for(lambda: not [q for q in alive if proc_win.alive(q)], 30), str(alive))
    check("…nor its files", wait_for(lambda: not list(Path(TMP, "jobs").glob(f"{rid}.*")), 30),
          str(list(Path(TMP, "jobs").glob(f"{rid}.*"))))
    rutinas.shutdown()


def test_para_same_session():
    L.setup_module_fakes()
    engine.rutinas = rutinas
    desktop.run = only_comando
    rutinas.init(permit=lambda *a: True)
    larga = {"comando": "powershell -c \"Start-Sleep 60\""}
    eng, _llm, events = O.new_engine({"larga": [{"calls": [("comando", larga)]}, {"content": "Sigue de fondo."}]},
                                     settings={"fondo_s": 3.0})
    t = eng.submit("larga", "parallel", "voice")
    O.wait_all([t], 300)
    wait_for(lambda: running_record() and programs(running_record().get("shell") or {}), 300)
    fid = next((k for k, j in eng.fondo.items() if j.get("state") == "running"), "")
    rec = running_record()
    sh = rec.get("shell") or {}
    inner = descendants(sh.get("ps", 0))
    check("in the session: it went on in the background (fondo_s), its record on disk meanwhile",
          fid and rec.get("id") and inner, f"{fid} {rec}")
    stopped = eng.cancel_fondo()
    ok = wait_for(lambda: notes(events, fid), 60)
    check("«para» stops it, notice cancelled",
          stopped == [fid] and ok and notes(events, fid)[0]["state"] == "cancelled", str(notes(events, fid)))
    procs = [q for q in [rec.get("pid"), sh.get("ps"), *inner] if q]
    check("…no process left (host, PowerShell, the command's programs)",
          wait_for(lambda: not [q for q in procs if proc_win.alive(q)], 30), str(procs))
    check("…and its record is gone (nothing re-attaches it later)",
          wait_for(lambda: not list(Path(TMP, "jobs").glob("*.anfitrion.json")), 30))

    # 5. short commands with the reactor on: each one is a record only while it runs
    times = []
    for _ in range(12):
        t0 = time.monotonic()
        r = desktop.comando({"comando": "Get-Date -Format yyyy"}, confirm=lambda s: True)
        times.append(time.monotonic() - t0)
    med = statistics.median(times[2:])
    print(f"  órdenes cortas con el reactor: mediana {med * 1000:.1f} ms, {[round(x * 1000) for x in times]}")
    check("short commands stay fast (median < 0.1 s once warm)", r["ok"] and med < 0.1, f"{med:.3f}")
    check("…and leave no record behind", wait_for(lambda: not list(Path(TMP, "jobs").glob("*.anfitrion.json")), 10))
    rutinas.shutdown()


def test_worker_survives_restart():
    # its job runs below normal priority (rutinas_worker): on a saturated machine its PowerShell can starve for
    # minutes (seen: > 120 s for Start-Sleep 6), so a long limit; what is checked is the survival, not the speed
    p, rec = aura_child("Start-Sleep 6; 'listo'", {"timeout": 600})
    rid = str(rec.get("id") or "")
    check("timeout > 30 s: a rutinas_worker job", rid.startswith("c") and rec.get("job_name"), str(rec))
    time.sleep(1.0)
    restart_kill(p)
    check("taskkill /T on Artemis leaves the worker running", proc_win.alive(rec.get("pid", 0), rec.get("start_ticks")))
    eng, events = new_aura()
    ok = wait_for(lambda: notes(events, rid), 700)
    n = notes(events, rid)
    check("…and its result arrives after the restart, with «listo»", ok and bool(n) and n[0]["state"] == "done"
          and "listo" in n[0]["result"], str(n))
    rutinas.shutdown()


def main() -> int:
    if CHILD:
        return child()
    L.setup_module_fakes()
    engine.rutinas = rutinas
    desktop.run = only_comando
    desktop.snapshot = lambda: "Ventanas abiertas: ninguna"
    try:
        for fn in (test_survives_restart, test_para_after_restart, test_para_same_session,
                   test_worker_survives_restart):
            print(f"-- {fn.__name__}", flush=True)
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{fn.__name__} raised {type(exc).__name__}: {exc}", False)
            finally:
                rutinas.shutdown()
    finally:
        try:
            rutinas.init().cancel("todas")
            time.sleep(1.0)
        except Exception:  # noqa: BLE001
            pass
        rutinas.shutdown()
        if L.FAILS:  # what the child Auras said (tracebacks)
            try:
                print(Path(TMP, "hija.log").read_text(encoding="utf-8", errors="replace")[-3000:])
            except OSError:
                pass
        shutil.rmtree(TMP, ignore_errors=True)
    print("FAILS:", L.FAILS)
    return 1 if L.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
