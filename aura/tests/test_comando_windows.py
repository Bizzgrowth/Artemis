"""Windows comando: the session's warm PowerShell (banco 20/12: every call paid ~1.5 s to start powershell.exe, and
Get-Content read UTF-8 files without BOM as ANSI).

- UTF-8: a file without BOM reads right; files it writes are UTF-8; accents come back right
- fast: once warm, a call costs well under the ~1 s a new powershell.exe needs
- same results as a fresh PowerShell: exit codes (an error, a failing program, exit N), errors as text, each
  command in its own folder, environment variables it sets do not leak into the next one
- streamed progress; _cancel and timeout stop the command and what it started, but not what an EARLIER command
  opened (an app the user is using); the shell is warmed again for the next command
- a second command while one runs gets a short-lived PowerShell; approval rules unchanged

Only its own temp folder and its own hidden ping.exe processes. Run alone: .venv\\Scripts\\python.exe
aura\\tests\\test_comando_windows.py (skips elsewhere).
"""
import os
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
os.environ["AURA_DB"] = str(Path(tempfile.gettempdir()) / f"aura-test-comando-{os.getpid()}.db")

import desktop  # noqa: E402
import system_tools as st  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:300].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


def run(cmd: str, **kw) -> tuple[dict, float]:
    t = time.monotonic()
    r = desktop.comando({"comando": cmd, "carpeta": str(work), **kw}, confirm=lambda s: True)
    return r, time.monotonic() - t


work = Path(tempfile.mkdtemp(prefix="aura-test-comando-"))
(work / "sin_bom.txt").write_bytes("día de la reunión: ñandú\n".encode("utf-8"))
old_child = 0
try:
    r, cold = run("Get-Date -Format yyyy")
    check("primera llamada", r["ok"] and time.strftime("%Y") in r["text"], r["text"])
    times = []
    for _ in range(5):
        r, dt = run("Get-Date -Format yyyy")
        times.append(dt)
    times.sort()
    check("en caliente cada llamada tarda poco (mediana < 0,4 s)", times[2] < 0.4,
          f"fría {cold:.2f} s, calientes {[round(x, 3) for x in times]}")

    r, _ = run("Get-Content sin_bom.txt")
    check("Get-Content lee UTF-8 sin BOM", "día de la reunión: ñandú" in r["text"], r["text"])
    r, _ = run("Set-Content nuevo.txt 'año'; Get-Content nuevo.txt")
    raw = (work / "nuevo.txt").read_bytes()
    check("lo que escribe es UTF-8", "año" in raw.decode("utf-8-sig") and "año" in r["text"], raw)
    r, _ = run("(Get-Location).Path")
    here = r["text"].splitlines()[-1].strip()
    check("cada orden corre en su carpeta", os.path.exists(here) and os.path.samefile(here, work), r["text"])

    r, _ = run("Get-Item no_existe")
    check("un error: código 1 y su texto", not r["ok"] and "(código 1)" in r["text"] and "no_existe" in r["text"],
          r["text"][:120])
    r, _ = run("Get-Item no_existe; 'sigue'")
    check("el código es el de lo último que corrió", r["ok"] and "sigue" in r["text"], r["text"][:80])
    r, _ = run("cmd /c exit 3")
    check("un programa que falla: código 1", not r["ok"] and "(código 1" in r["text"], r["text"])
    r, _ = run("exit 5")
    check("exit 5: código 5", not r["ok"] and "(código 5" in r["text"], r["text"])
    r, _ = run("'otra vez'")
    check("y la siguiente orden funciona (la consola se rehízo)", r["ok"] and "otra vez" in r["text"], r["text"])
    r, _ = run("ipconfig | Select-Object -First 2")
    check("un programa cortado por Select-Object -First no es un fallo", r["ok"], r["text"][:80])

    run("$env:AURA_PRUEBA_X = 'fuga'; function F { 1 }")
    r, _ = run("\"x=$env:AURA_PRUEBA_X\"; Get-Command F -ErrorAction SilentlyContinue | Measure-Object | "
               "Select-Object -ExpandProperty Count")
    check("variables de entorno y funciones no pasan a la siguiente orden", "x=\n0" in r["text"].replace("\r", ""),
          r["text"])

    prog = []
    r, dt = run("1..4 | ForEach-Object { \"paso $_\"; Start-Sleep -Milliseconds 800 }",
                _progress=lambda s, ln: prog.append((round(s, 1), ln)))
    check("salida completa", r["ok"] and all(f"paso {k}" in r["text"] for k in range(1, 5)), r["text"])
    check("avance mientras corre", any(ln.startswith("paso") for _s, ln in prog), prog)

    # an earlier command opens something that must survive (stands for an app the user is using)
    r, _ = run("Start-Process ping.exe -ArgumentList '-n','90','127.0.0.1' -WindowStyle Hidden -PassThru | "
               "Select-Object -ExpandProperty Id")
    old_child = int(r["text"].split()[-1])
    host = desktop._SHELL.ps_pid  # the warm PowerShell (its host stands between Aura and it)
    check("la consola caliente corre fuera del árbol de Aura (sobrevive a un reinicio)",
          host and not any(p["pid"] == host for p in st.process_table() if p["ppid"] == os.getpid()),
          f"{host} {desktop._SHELL.host}")
    stop = threading.Event()
    seen = []
    threading.Timer(0.8, lambda: seen.extend(p["pid"] for p in st.process_table() if p["exe"].lower() == "ping.exe"
                                             and p["ppid"] == host and p["pid"] != old_child)).start()
    threading.Timer(1.0, stop.set).start()
    r, dt = run("ping -n 40 127.0.0.1 | Out-Null; 'nunca'", _cancel=stop.is_set)
    time.sleep(0.4)
    ours = [p for p in st.process_table() if p["exe"].lower() == "ping.exe" and p["pid"] != old_child
            and p["ppid"] == host]
    check("(el ping de la orden era hijo de la consola: la comprobación no es vacía)", seen, seen)
    check("_cancel la para en < 3 s", not r["ok"] and "paré" in r["text"] and dt < 3, f"{dt:.1f} s {r['text'][:60]}")
    check("y para lo que ella empezó", not ours, ours)
    check("pero no lo que abrió una orden anterior", st.process_times(old_child) is not None)
    run("'lista'")  # after the stop the shell is warmed again; the time limit counts from when it can run
    r, dt = run("Start-Sleep 5", timeout=1)
    check("timeout", not r["ok"] and "Tardó más de 1 s" in r["text"] and dt < 3, f"{dt:.1f} s")

    res = {}
    run("'lista'")  # warm again after the timeout

    def bg(k, c):
        res[k] = run(c)

    a = threading.Thread(target=bg, args=("a", "Start-Sleep 20; 'A'"))
    a.start()
    time.sleep(0.8)
    b = threading.Thread(target=bg, args=("b", "'B'"))
    b.start()
    a.join()
    b.join()
    check("dos a la vez: la segunda no espera a la primera", "B" in res["b"][0]["text"] and "A" in res["a"][0]["text"]
          and res["b"][1] < res["a"][1], {k: (v[0]["text"][-3:], round(v[1], 2)) for k, v in res.items()})

    asked = []
    r = desktop.comando({"comando": "Remove-Item zzz_no_existe"}, confirm=lambda s: asked.append(s) or False)
    check("lo que cambia algo sigue pidiendo confirmación", asked and not r["ok"], r["text"])
    check("ninguna ventana de consola", desktop.NO_WINDOW == 0x08000000)
finally:
    if old_child:
        subprocess.run(["taskkill", "/F", "/PID", str(old_child)], capture_output=True)
    import shutil
    shutil.rmtree(work, ignore_errors=True)

print("FAILS:", fails)
sys.exit(1 if fails else 0)
