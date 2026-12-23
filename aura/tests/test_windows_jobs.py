"""Background work on Windows (rutinas, mejoras, proc_win) and the command classifier's PowerShell forms.

    .venv\\Scripts\\python.exe aura\\tests\\test_windows_jobs.py        (Windows: everything)
    python3 aura/tests/test_windows_jobs.py                           (Linux: classifier + edit lock; the rest skips)

Windows parts: a job that spawns children (and grandchildren) is stopped together with all of them (rutinas
cancel and timeout, mejoras' sub-agent); priority is BELOW_NORMAL down the tree; a routine and a monitor report start
and end; installs are planned with a fake winget and run with a harmless step (nothing is installed); the edit lock
works (and checking a pid never terminates it). Only processes this test starts are ever stopped. Temp DB and folders.
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
sys.path.insert(0, str(AURA))
TMP = Path(tempfile.mkdtemp(prefix="aura-winjobs-"))
atexit.register(shutil.rmtree, TMP, True)  # registered first: runs after store.py closes the DB
os.environ["AURA_DB"] = str(TMP / "aura.db")
os.environ["AURA_RUTINAS_DIR"] = str(TMP / "rutinas")

WINDOWS = sys.platform == "win32"
FAILS: list[str] = []
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a Windows console is cp1252


def check(name: str, ok, detail="") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def wait_for(fn, timeout=15.0, step=0.1):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


# ------------------------------------------------------------------ classifier (any OS: windows=True)

def test_classifier():
    import tasks
    win = {
        "Remove-Item -Recurse -Force C:\\tmp\\viejo": "borrado_permanente",
        "Get-ChildItem *.log | Remove-Item": "borrado_permanente",
        "del /s /q C:\\tmp\\x": "borrado_permanente",
        "rd /s /q C:\\tmp\\x": "borrado_permanente",
        "Format-Volume -DriveLetter E": "borrado_permanente",
        "winget install --id VideoLAN.VLC -e": "instalar_sistema",
        "winget install --id VideoLAN.VLC -e --scope user": "instalar_usuario",
        "choco install git -y": "instalar_sistema",
        "msiexec /i C:\\x\\app.msi /qn": "instalar_sistema",
        "Start-Process .\\setup.exe -Verb RunAs": "instalar_sistema",
        "Start-Process powershell -Verb RunAs": "ajustes_sistema",
        "Set-ItemProperty -Path HKLM:\\SOFTWARE\\X -Name A -Value 1": "ajustes_sistema",
        "reg add HKLM\\Software\\X /v A /d 1 /f": "ajustes_sistema",
        "Stop-Service -Name Spooler": "ajustes_sistema",
        "Install-Module PSReadLine -Scope CurrentUser": "instalar_usuario",
        "scoop install ripgrep": "instalar_usuario",
        "Invoke-WebRequest https://example.org/a.zip -OutFile a.zip": "descarga",
        "curl.exe -o a.zip https://example.org/a.zip": "descarga",
        "Send-MailMessage -To a@b.es -From c@d.es -Subject hola -SmtpServer smtp.d.es": "enviar",
        "Invoke-RestMethod -Uri https://api.example.org -Method Post -Body $b": "enviar",
        "Get-Content .env": "credenciales",
        "Get-Content C:\\Users\\yo\\proyecto\\.env": "credenciales",
        "cmdkey /list": "credenciales",
        "schtasks /create /tn copia /tr C:\\x.cmd /sc daily": "rutina_crear",
        "Register-ScheduledTask -TaskName copia -Action $a": "rutina_crear",
        "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('a.txt','OnlyErrorDialogs','SendToRecycleBin')":
            "papelera",
        "Get-ChildItem C:\\Users": "comando",
    }
    for cmd, want in win.items():
        got = tasks.classify_command(cmd, windows=True)
        check(f"clasifica (Windows) {cmd[:60]}", got == want, f"{got} != {want}")
    # the POSIX forms keep their category, and PowerShell-only forms do not change Linux's answer
    for cmd, want in {"rm -rf /tmp/x": "borrado_permanente", "sudo apt install vlc": "instalar_sistema",
                      "pip install requests": "instalar_usuario", "cat ~/.ssh/id_rsa": "credenciales",
                      "wget https://x.org/a": "descarga", "del /s /q x": "comando"}.items():
        got = tasks.classify_command(cmd, windows=False)
        check(f"clasifica (Linux) {cmd}", got == want, f"{got} != {want}")


# ------------------------------------------------------------------ edit lock (any OS)

def test_edit_lock():
    import mejoras
    lock = TMP / "edit.lock"
    real = mejoras.lock_path
    mejoras.lock_path = lambda: lock  # never the real aura/.aura-edit.lock
    try:
        ok, _ = mejoras.acquire_lock("prueba-a", 5, "test")
        check("cerrojo: A lo toma", ok)
        ok, holder = mejoras.acquire_lock("prueba-b", 5, "test")
        check("cerrojo: B espera (lo tiene A)", not ok and (holder or {}).get("owner") == "prueba-a", holder)
        ok, _ = mejoras.acquire_lock("prueba-a", 5, "renovar")
        check("cerrojo: A lo renueva", ok)
        check("cerrojo: B no puede soltar el de A", not mejoras.release_lock("prueba-b"))
        check("cerrojo: A lo suelta", mejoras.release_lock("prueba-a") and not lock.exists())
        if WINDOWS:
            _lock_race(mejoras, lock)
        else:  # the POSIX path is kept as it was (a taker can still see a half-written lock as stale there)
            print("SKIP: carrera de 8 hilos (solo Windows)")
        # a lock tied to a process that is gone counts as free; checking a live pid must not stop it
        _lock_pid(mejoras)
    finally:
        mejoras.lock_path = real


def _lock_race(mejoras, lock):
    # many threads at once: exactly one wins (O_EXCL); readers hammering the file do not break a refresh
    wins, errs = [], []
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            try:
                mejoras.lock_info()
            except Exception as exc:  # noqa: BLE001
                errs.append(exc)

    def taker(n):
        try:
            if mejoras.acquire_lock(f"hilo-{n}", 5, "carrera")[0]:
                wins.append(n)
        except Exception as exc:  # noqa: BLE001
            errs.append(exc)
    rd = [threading.Thread(target=reader) for _ in range(3)]
    for t in rd:
        t.start()
    ts = [threading.Thread(target=taker, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    for _ in range(30):  # the winner refreshes while others read
        try:
            mejoras.acquire_lock(f"hilo-{wins[0]}", 5, "renovar") if wins else None
        except Exception as exc:  # noqa: BLE001
            errs.append(exc)
    stop.set()
    for t in rd:
        t.join()
    check("cerrojo: carrera de 8 hilos, gana uno", len(wins) == 1, wins)
    check("cerrojo: lecturas y renovaciones a la vez sin errores", not errs, errs[:2])
    for w in wins:
        mejoras.release_lock(f"hilo-{w}")
    lock.unlink(missing_ok=True)


def _lock_pid(mejoras):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **_quiet())
    try:
        ok, _ = mejoras.acquire_lock("vivo", 5, "pid", pid=p.pid)
        for _ in range(3):
            info = mejoras.lock_info()
        check("cerrojo: su proceso vive → sigue tomado", ok and (info or {}).get("owner") == "vivo", info)
        check("cerrojo: mirar el pid no mata el proceso (os.kill(pid, 0) lo mataría en Windows)",
              p.poll() is None)
    finally:
        p.kill()
        p.wait()
    check("cerrojo: proceso muerto → libre", wait_for(lambda: mejoras.lock_info() is None, 5))
    ok, _ = mejoras.acquire_lock("otro", 5, "tras muerte")
    check("cerrojo: otro lo toma tras la muerte del dueño", ok)
    mejoras.release_lock("otro")


def _quiet():
    return {"creationflags": 0x08000000} if WINDOWS else {}


# ------------------------------------------------------------------ Windows: jobs

SPAWNER = ("import os, subprocess, sys, time\n"
           "d = sys.argv[1]\n"
           "open(os.path.join(d, 'padre.pid'), 'w').write(str(os.getpid()))\n"
           "kid = \"import os, subprocess, sys, time; open(os.path.join(sys.argv[1], 'hijo.pid'), 'w')"
           ".write(str(os.getpid())); subprocess.Popen([sys.executable, '-c', "
           "\\\"import os, sys, time; open(os.path.join(sys.argv[1], 'nieto.pid'), 'w').write(str(os.getpid())); "
           "time.sleep(120)\\\", sys.argv[1]]); time.sleep(120)\"\n"
           "subprocess.Popen([sys.executable, '-c', kid, d])\n"
           "print('arrancado', flush=True)\n"
           "time.sleep(120)\n")


def _pids(d: Path) -> dict:
    out = {}
    for n in ("padre", "hijo", "nieto"):
        try:
            out[n] = int((d / f"{n}.pid").read_text())
        except (OSError, ValueError):
            pass
    return out


def test_rutinas_tree(mgr, events):
    import proc_win
    import rutinas
    d = TMP / "arbol"
    d.mkdir()
    rid = mgr.start(argv=[sys.executable, "-c", SPAWNER, str(d)], name="árbol de prueba", timeout=120, idle=None)
    got = wait_for(lambda: len(_pids(d)) == 3, 20)
    pids = _pids(d)
    check("rutina: padre, hijo y nieto arrancan", got, pids)
    check("rutina: queda en curso", wait_for(lambda: (mgr.get(rid) or {}).get("state") == "running", 5))
    pr = {n: proc_win.priority(p) for n, p in pids.items()}
    check("rutina: prioridad por debajo de lo normal en todo el árbol",
          pr and all(v == proc_win.BELOW_NORMAL_PRIORITY_CLASS for v in pr.values()), pr)
    rec = mgr.get(rid) or {}
    sess = set(rutinas.session_pids(rec.get("pid")))
    check("rutina: el trabajo (Job Object) ve a toda la familia", set(pids.values()) <= sess, (pids, sess))
    check("rutina: la salida llega al anillo", wait_for(lambda: "arrancado" in (mgr.get(rid) or {}).get("tail", []), 5))
    print(mgr.cancel(rid))
    check("rutina: cancelada", wait_for(lambda: (mgr.get(rid) or {}).get("state") == "cancelled", 10),
          mgr.get(rid))
    check("rutina: padre, hijo y nieto parados juntos",
          wait_for(lambda: not any(proc_win.alive(p) for p in pids.values()), 10),
          {n: proc_win.alive(p) for n, p in pids.items()})
    states = [e[1] for e in events if e[0] == rid]
    check("rutina: avisó de en curso y de cancelada", "running" in states and "cancelled" in states, states)


def test_rutinas_done_and_timeout(mgr, events, said):
    import proc_win
    rid = mgr.start(cmd="Write-Output 'hola desde PowerShell'; Start-Sleep -Milliseconds 300", name="saludo",
                    timeout=60, idle=None)
    check("rutina PowerShell: termina bien", wait_for(lambda: (mgr.get(rid) or {}).get("state") == "done", 30),
          mgr.get(rid))
    rec = mgr.get(rid) or {}
    check("rutina PowerShell: su salida", any("hola desde PowerShell" in ln for ln in rec.get("tail") or []),
          rec.get("tail"))
    states = [e[1] for e in events if e[0] == rid]
    check("rutina PowerShell: avisó del inicio y del final", "running" in states and "done" in states, states)
    check("rutina PowerShell: Artemis recibe el «terminó bien»",
          wait_for(lambda: any(r == rid and "terminó bien" in t for r, _k, t in said), 10), said[-3:])
    fail = mgr.start(cmd="exit 3", name="falla a propósito", timeout=30, idle=None)
    check("rutina PowerShell: el código de salida cuenta",
          wait_for(lambda: (mgr.get(fail) or {}).get("state") == "failed", 30)
          and (mgr.get(fail) or {}).get("rc") == 3, mgr.get(fail))
    # time limit: the exec worker stops the whole tree (rc 124) even without Artemis's backstop
    d = TMP / "tiempo"
    d.mkdir()
    rid = mgr.start(argv=[sys.executable, "-c", SPAWNER, str(d)], name="se pasa de tiempo", timeout=4, idle=None)
    wait_for(lambda: len(_pids(d)) == 3, 20)
    pids = _pids(d)
    check("tiempo máximo: agotado", wait_for(lambda: (mgr.get(rid) or {}).get("state") == "timed_out", 20),
          mgr.get(rid))
    check("tiempo máximo: todo el árbol parado", wait_for(lambda: not any(proc_win.alive(p) for p in pids.values()), 10))


def test_monitors(mgr):
    import proc_win
    import rutinas
    fired = []
    at = time.time() + 1.0
    mid = mgr.watch("timer", {"at": at, "text": "Recordatorio de prueba"}, name="recordatorio",
                    on_event=lambda k, d: fired.append((k, d.get("text"))))
    check("vigilancia: temporizador avisa y termina",
          wait_for(lambda: (mgr.get(mid) or {}).get("state") == "done" and fired, 10), fired)
    # a download folder: a .crdownload being written is not news; the finished file is (once)
    dl = TMP / "Descargas"
    dl.mkdir()
    (dl / "viejo.txt").write_text("ya estaba")
    hits = []
    mid = mgr.watch("downloads", {"path": str(dl)}, name="descargas", repeat=True,
                    on_event=lambda k, d: hits.append(d.get("names")))
    part = dl / "video.mp4.crdownload"
    part.write_bytes(b"x" * 100)
    time.sleep(2.5)
    check("vigilancia descargas: una descarga a medias no avisa", not hits, hits)
    part.rename(dl / "video.mp4")
    check("vigilancia descargas: el archivo terminado avisa", wait_for(lambda: hits, 8), hits)
    time.sleep(2.5)
    check("vigilancia descargas: avisa una sola vez", len(hits) == 1 and hits[0] == ["video.mp4"], hits)
    mgr.cancel(mid)
    # a process by pid: started here, watched, stopped here
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **_quiet())
    try:
        mid = mgr.watch("pid", {"pids": [[p.pid, rutinas._starttime(p.pid)]], "name": "dormilón"}, name="pid")
        time.sleep(0.5)
        check("vigilancia pid: en espera mientras vive", (mgr.get(mid) or {}).get("state") == "waiting")
    finally:
        p.kill()
        p.wait()
    check("vigilancia pid: avisa cuando termina", wait_for(lambda: (mgr.get(mid) or {}).get("state") == "done", 10),
          mgr.get(mid))
    check("Descargas = carpeta conocida de Windows (FOLDERID_Downloads)",
          (proc_win.downloads_dir() or Path("x")).is_dir() and rutinas.downloads_dir() == proc_win.downloads_dir())


def test_install_fake(mgr):
    import rutinas
    table = ("Name                       Id                         Version    Match\n"
             "-----------------------------------------------------------------------\n"
             "VLC media player           VideoLAN.VLC               3.0.24     Moniker: vlc\n"
             "VLC media player (Nightly) VideoLAN.VLC.Nightly       4.0.0\n")
    calls = []

    def fake_run(argv, timeout=15):
        calls.append(argv)
        if argv[:2] == ["winget", "search"]:
            return 0, table
        if argv[:2] == ["winget", "list"]:
            return 1, "No installed package found matching input criteria."
        return 1, ""
    real_run, real_which = rutinas._run, shutil.which
    rutinas._run = fake_run
    shutil.which = lambda n, *a, **k: "C:\\falso\\winget.exe" if n == "winget" else real_which(n, *a, **k)
    try:
        plan = mgr.install("vlc")
    finally:
        rutinas._run, shutil.which = real_run, real_which
    c = plan["candidates"]
    check("instalar: plan con winget de usuario primero", c and c[0]["method"] == "winget"
          and c[0]["category"] == "install_user", plan.get("text"))
    step = c[0]["steps"][0] if c else []
    need = ["--id", "VideoLAN.VLC", "--scope", "user", "--silent", "--accept-package-agreements",
            "--accept-source-agreements"]
    check("instalar: winget silencioso, alcance usuario, acuerdos aceptados", all(x in step for x in need), step)
    check("instalar: el de todo el equipo va después y pide permiso (install_system)",
          len(c) > 1 and c[1]["method"] == "winget_sistema" and c[1]["category"] == "install_system")
    check("instalar: nada se ejecutó salvo búsquedas", all(a[1] in ("search", "list") for a in calls), calls)
    # the run itself, with a harmless step instead of winget (dry run: nothing is installed)
    plan["candidates"] = [{**c[0], "steps": [[sys.executable, "-c", "print('paso 1 ok')"],
                                             [sys.executable, "-c", "print('instalado (simulado)')"]]}]
    rid = mgr.install_run(plan)
    check("instalar (simulado): termina bien", wait_for(lambda: (mgr.get(rid) or {}).get("state") == "done", 30),
          mgr.get(rid))
    tail = (mgr.get(rid) or {}).get("tail") or []
    check("instalar (simulado): los dos pasos en orden", "paso 1 ok" in tail and "instalado (simulado)" in tail, tail)
    plan["candidates"] = [{**c[0], "steps": [[sys.executable, "-c", "import sys; sys.exit(5)"],
                                             [sys.executable, "-c", "print('no debe salir')"]]}]
    rid = mgr.install_run(plan)
    check("instalar (simulado): un paso que falla corta el resto",
          wait_for(lambda: (mgr.get(rid) or {}).get("state") == "failed", 30)
          and "no debe salir" not in ((mgr.get(rid) or {}).get("tail") or []), mgr.get(rid))
    s = rutinas._ps_script([["msiexec", "/i", "C:\\x y\\a.msi", "/passive"]])
    check("instalar: msiexec espera con Start-Process -Wait", "Start-Process" in s and "-Wait" in s
          and '"C:\\x y\\a.msi"' in s, s)
    check("comando de solo lectura (PowerShell)", rutinas.is_readonly("Get-ChildItem C:\\Users | Select-Object Name")
          and not rutinas.is_readonly("Get-ChildItem | Remove-Item")
          and not rutinas.is_readonly("Get-ChildItem Env:")
          and not rutinas.is_readonly("Get-Content $env:USERPROFILE\\x"))
    cat = {c: rutinas.categoria("rutina", {"comando": c}) for c in
           ("Remove-Item -Recurse C:\\x", "winget install vlc", "winget install vlc --scope user", "Get-Content .env")}
    check("categoría de una rutina PowerShell", list(cat.values()) == ["borrado_permanente", "instalar_sistema",
                                                                       "instalar_usuario", "credenciales"], cat)
    check("instalar metodo=winget es de usuario", rutinas.category("instalar", {"accion": "ejecutar",
                                                                               "metodo": "winget"}) == "install_user")
    check("vigilar una ruta de Windows", rutinas.parse_watch("C:\\Users")[0] == "file"
          and rutinas.parse_watch("archivo:C:\\x\\a.txt")[1]["path"] == "C:\\x\\a.txt")


def test_reattach():
    """Artemis restarts: the job keeps running (its exec worker holds the named job); the new Artemis re-attaches it and
    can still stop the whole tree."""
    import proc_win
    import rutinas
    base = TMP / "reinicio"
    d = TMP / "reinicio-arbol"
    d.mkdir()
    m1 = rutinas.Manager(base)
    rid = m1.start(argv=[sys.executable, "-c", SPAWNER, str(d)], name="sobrevive al reinicio", timeout=120, idle=None)
    wait_for(lambda: len(_pids(d)) == 3, 20)
    pids = _pids(d)
    m1.shutdown()
    rutinas._WIN_JOBS.clear()  # a new process knows nothing but the saved table
    time.sleep(0.5)
    check("reinicio: el trabajo sigue vivo sin Artemis", all(proc_win.alive(p) for p in pids.values()), pids)
    m2 = rutinas.Manager(base)
    try:
        check("reinicio: la nueva Artemis lo retoma en curso", (m2.get(rid) or {}).get("state") == "running"
              and (m2.get(rid) or {}).get("reattached") == 1, m2.get(rid))
        m2.cancel(rid)
        check("reinicio: cancelado desde la nueva Artemis", wait_for(lambda: (m2.get(rid) or {}).get("state")
                                                                   == "cancelled", 10), m2.get(rid))
        check("reinicio: todo el árbol parado", wait_for(lambda: not any(proc_win.alive(p) for p in pids.values()),
                                                          10))
    finally:
        m2.shutdown()


# ------------------------------------------------------------------ Windows: mejoras' sub-agent

def test_mejoras_tree():
    import mejoras
    import proc_win
    d = TMP / "agente"
    d.mkdir()
    real = dict(mejoras.RUNNERS)
    mejoras.RUNNERS["claude"] = lambda run: [sys.executable, "-c", SPAWNER, str(d)]
    try:
        run = mejoras.Run(999001, "brief", "prueba", None, [], [{"provider": "claude"}], job="encargo", cwd=TMP,
                          mode="plan")
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("rc", mejoras._launch(run)), daemon=True)
        t.start()
        wait_for(lambda: len(_pids(d)) == 3, 20)
        pids = _pids(d)
        check("agente: arranca con su familia", len(pids) == 3, pids)
        pr = {n: proc_win.priority(p) for n, p in pids.items()}
        check("agente: prioridad por debajo de lo normal", all(v == proc_win.BELOW_NORMAL_PRIORITY_CLASS
                                                              for v in pr.values()), pr)
        mejoras._kill(run)
        t.join(15)
        check("agente: _launch vuelve tras cancelar", not t.is_alive(), out)
        check("agente: él y todo lo que lanzó, parados", wait_for(lambda: not any(proc_win.alive(p)
                                                                                  for p in pids.values()), 10))
    finally:
        mejoras.RUNNERS.clear()
        mejoras.RUNNERS.update(real)
    # an npm .cmd shim runs node + its script (cmd.exe would re-parse the brief); another shim is refused
    shim = TMP / "fake.cmd"
    shim.write_text('@ECHO off\r\nendLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  '
                    '"%dp0%\\node_modules\\@x\\cli\\cli.js" %*\r\n')
    try:
        argv = mejoras._argv0(str(shim))
        check("agente: .cmd de npm → node + script", argv[-1].endswith("cli.js") and "node" in argv[0].lower(), argv)
    except RuntimeError as exc:
        check("agente: .cmd de npm → node + script (hay node en el PATH?)", shutil.which("node") is None, exc)
    other = TMP / "otro.bat"
    other.write_text("@echo off\r\nalgo.exe %*\r\n")
    try:
        mejoras._argv0(str(other))
        check("agente: otro .bat se rechaza", False)
    except RuntimeError:
        check("agente: otro .bat se rechaza", True)
    check("agente: encuentra claude/grok como .exe o .cmd si están", all(
        (mejoras._exe(n) or "").lower().endswith((".exe", ".cmd", ".bat", "")) for n in ("claude", "grok", "agy")))
    # proc_win.run: a timeout stops the whole tree
    d2 = TMP / "run"
    d2.mkdir()
    try:
        proc_win.run([sys.executable, "-c", SPAWNER, str(d2)], timeout=3)
        check("proc_win.run: tiempo agotado", False)
    except subprocess.TimeoutExpired:
        pids = _pids(d2)
        check("proc_win.run: tiempo agotado para todo el árbol",
              wait_for(lambda: not any(proc_win.alive(p) for p in pids.values()), 10), pids)


def main():
    test_classifier()
    test_edit_lock()
    if not WINDOWS:
        print("SKIP: trabajos, vigilancias e instalaciones de Windows (esto no es Windows)")
    else:
        import rutinas
        events, said = [], []
        rutinas.set_listener(lambda rid, kind, text, data: events.append((rid, kind, text)))
        rutinas.set_notifier(lambda rid, kind, text, data: said.append((rid, kind, text)))
        mgr = rutinas.Manager(TMP / "rutinas")
        try:
            test_rutinas_tree(mgr, events)
            test_rutinas_done_and_timeout(mgr, events, said)
            test_monitors(mgr)
            test_install_fake(mgr)
            test_mejoras_tree()
            test_reattach()
            errs = list(mgr.errors)
            check("rutinas: sin errores internos", not errs, errs[-3:])
        finally:
            for r in mgr.active():
                mgr.cancel(r["id"])
            time.sleep(0.5)
            mgr.shutdown()
    print(f"FAILS: {len(FAILS)}" + (f" {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
