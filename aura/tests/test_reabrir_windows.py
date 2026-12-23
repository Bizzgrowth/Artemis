"""reabrir on Windows and what a closing window asks, with the test's OWN app: a small editor (tkinter, its own
Python process) that shows a temp document of the test in its title and, with unsaved changes, asks «¿Guardar los
cambios…?» in a real Windows dialog before closing.

    .venv\\Scripts\\python.exe aura\\tests\\test_reabrir_windows.py

- reabrir_windows.vigilar() notes the window while it is open (program, arguments, document) and sees it go.
- Closed by him (a WM_CLOSE the test posts to its own window) or by her (desktop.ventana cerrar): «la cerró él / Artemis».
- reabrir.reabrir() opens it again with its document; by its name too; the list survives a restart (rutas.DATA,
  isolated here by LOCALAPPDATA); what was private stays in memory and is forgotten after 15 minutes.
- Closing it with unsaved changes: the question and its buttons as ids (never forced); answering closes it.
Never touches his windows: only the windows of the processes this test starts, closed (killed) at the end.
On Linux it skips (there: test_reabrir.py on Xvfb).
"""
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
TMP = Path(tempfile.mkdtemp(prefix="aura-reabrir-"))
os.environ.setdefault("AURA_DB", str(TMP / "aura.db"))
if sys.platform == "win32" and "aura-" not in os.environ.get("LOCALAPPDATA", "") and "env." not in os.environ.get("LOCALAPPDATA", ""):
    os.environ["LOCALAPPDATA"] = str(TMP / "local")  # cerrados.json in a folder of the test, never his
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
FAILS: list[str] = []
PASSES = [0]

EDITOR = r'''
import os, sys, tkinter as tk
from tkinter import messagebox
path = sys.argv[1]
sucio = "--sucio" in sys.argv
root = tk.Tk()
root.geometry("420x160+%s" % (os.environ.get("POS") or "80+80"))
root.title(os.path.basename(path) + " - EditorDePrueba")
t = tk.Text(root, height=4)
t.pack()
t.insert("1.0", open(path, encoding="utf-8").read())
def cerrar():
    if sucio:
        r = messagebox.askyesnocancel("EditorDePrueba", "¿Guardar los cambios en " + os.path.basename(path) + "?", parent=root)
        if r is None:
            return
    root.destroy()
root.protocol("WM_DELETE_WINDOW", cerrar)
root.mainloop()
'''


def check(name: str, ok, detail="") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {str(detail)[:700]}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)
    else:
        PASSES[0] += 1
    return bool(ok)


def espera(fn, secs=10.0, paso=0.2):
    end = time.monotonic() + secs
    r = None
    while time.monotonic() < end:
        r = fn()
        if r:
            return r
        time.sleep(paso)
    return r


def main() -> int:  # noqa: PLR0915
    if sys.platform != "win32":
        print("SKIP: reabrir de Windows (esto no es Windows; el de Linux: test_reabrir.py) ok")
        return 0
    import desktop
    import proc_win
    import reabrir
    import reabrir_windows as rw
    import system_tools as st
    check("reabrir usa el vigía de Windows", reabrir.vigilar is rw.vigilar and reabrir._abrir_app is rw._abrir_app)
    check("cerrados.json en la carpeta de datos (aislada)", str(reabrir._ruta()).startswith(os.environ["LOCALAPPDATA"]), reabrir._ruta())
    script = TMP / "editor_de_prueba.py"
    script.write_text(EDITOR, encoding="utf-8")
    doc = TMP / "notas de prueba.txt"
    doc.write_text("una línea de prueba\n", encoding="utf-8")
    py = sys.executable.replace("python.exe", "pythonw.exe") if os.path.exists(sys.executable.replace("python.exe", "pythonw.exe")) else sys.executable
    procs: list = []

    def lanzar(*extra: str) -> int:
        p = subprocess.Popen([py, str(script), str(doc), *extra], creationflags=0x08000000)
        procs.append(p)
        return p.pid

    def ventana_de(_pid: int) -> int:
        """The editor's window (a venv's python starts the real one as its child: found by its own command line)."""
        return next(iter(de_prueba()), 0)

    def de_prueba() -> list[int]:
        return [w.hwnd for w in st.windows() if "EditorDePrueba" in w.get_name() and str(script) in " ".join(st.proc_cmdline(w.get_pid()) or [])]

    reabrir._cerradas.clear()
    try:
        rw.vigilar()
        pid = lanzar()
        h = espera(lambda: ventana_de(pid), 15)
        if not check("la ventana del editor de prueba aparece", h):
            return 1
        v = espera(lambda: reabrir._vivas.get(h) if (reabrir._vivas.get(h) or {}).get("argv") else None, 6)
        check("vigilar: la anota mientras vive (programa y argumentos)", v and str(script) in " ".join(v["argv"]), v)
        time.sleep(1.8)  # its title has been the same a while: that one is kept
        # he closes it (the test posts WM_CLOSE to its own window: not Artemis's hand)
        st.close_window(h)
        espera(lambda: not st.user32.IsWindow(h), 6)
        e = espera(lambda: next((x for x in reabrir.lista() if x["k"] == "app" and "EditorDePrueba" in x.get("titulo", "")), None), 6)
        check("cerrada por él: está en la lista, como app, «la cerró él»", e and e.get("quien") == "él", reabrir.lista()[:3])
        check("…con su documento", e and Path(e.get("doc") or "") == doc, e)
        check("lista: dice qué fue y cuándo", "app" in reabrir._fila(e) and "la cerró él" in reabrir._fila(e) if e else False, e)
        # a restart of Artemis does not lose it
        espera(lambda: reabrir._ruta().exists() and str(doc).replace("\\", "\\\\") in reabrir._ruta().read_text(encoding="utf-8"), 5)
        disk = reabrir._ruta().read_text(encoding="utf-8") if reabrir._ruta().exists() else ""
        reabrir._cerradas.clear()
        reabrir._cargar()
        check("tras reiniciar: sigue en la lista (desde el disco)", any(x.get("doc") == str(doc) for x in reabrir.lista()), disk[:300])
        r = reabrir.reabrir({"que": "notas de prueba"})
        check("reabrir por su nombre: vuelve, con su documento", r["ok"] and "notas de prueba.txt" in r["text"], r)
        h2 = espera(lambda: next(iter(de_prueba()), 0), 10)
        check("…la ventana del editor está de nuevo, mostrando el documento", h2 and "notas de prueba.txt" in st._text(h2), de_prueba())
        check("lo reabierto sale de la lista", not any(x.get("doc") == str(doc) for x in reabrir.lista()), reabrir.lista()[:3])

        # her own close of a window with unsaved changes: the question, never forced
        for x in de_prueba():
            st.close_window(x)
        espera(lambda: not de_prueba(), 6)
        pid = lanzar("--sucio")
        h3 = espera(lambda: ventana_de(pid), 15)
        espera(lambda: (reabrir._vivas.get(h3) or {}).get("argv"), 6)
        time.sleep(1.6)
        info = desktop._alive(h3)
        r = desktop.ventana({"accion": "cerrar", "xid": hex(h3)})
        import re
        q = re.findall(r"\[(\d+)\] botón «([^»]+)»", r["text"])
        check("cerrar con cambios sin guardar: lee la pregunta («¿Guardar los cambios…?») y sus botones",
              not r["ok"] and r.get("pide") and "Guardar los cambios" in r["text"] and len(q) >= 3, r)
        check("…le dice que te pregunte si se perdería algo", "pregúntale" in r["text"], r)
        check("…y la ventana sigue abierta", st.user32.IsWindow(h3))
        no = next((n for n, name in q if name.strip().lower() in ("no", "&no")), None)
        if check("hay un botón «No»", no, q):
            r = desktop.pulsar({"id": no})
            check("pulsar «No»: se cierra y lo dice", r["ok"] and "Cerrada" in r["text"], r)
        check("…ya no existe", espera(lambda: not st.user32.IsWindow(h3), 5))
        e = espera(lambda: next((x for x in reabrir.lista() if x["k"] == "app" and x.get("doc") == str(doc)), None), 6)
        check("cerrada por Artemis: «la cerró Artemis»", e and e.get("quien") == "ella", reabrir.lista()[:3])
        r = reabrir.reabrir({})
        check("reabrir lo último: vuelve la app con su documento", r["ok"] and "notas de prueba.txt" in r["text"], r)
        check("…está abierta", espera(lambda: de_prueba(), 10))
        del info

        # private things: never on the disk, forgotten after a quarter of an hour
        reabrir.apuntar({"k": "pestana", "quien": "él", "titulo": "Secreta", "url": "https://privado.example/x", "nav": "edge", "priv": True})
        time.sleep(0.5)
        check("lo privado no va al disco", "privado.example" not in reabrir._ruta().read_text(encoding="utf-8"))
        check("lo privado sí está en la lista un rato", any(x.get("titulo") == "Secreta" for x in reabrir.lista()))
        with reabrir._lock:
            for x in reabrir._cerradas:
                if x.get("titulo") == "Secreta":
                    x["t"] -= reabrir.PRIV_S + 1
        check("a los 15 min lo privado se olvida", not any(x.get("titulo") == "Secreta" for x in reabrir.lista()))
        reabrir.apuntar({"k": "app", "quien": "él", "titulo": "Hoja de prueba", "nombre": "Prueba", "argv": None})
        r = reabrir.reabrir({"que": "algo que nunca se cerró"})
        check("nada coincide: lo dice y da la lista", not r["ok"] and "coincide" in r["text"], r)
        r = reabrir.reabrir({"lista": "si"})
        check("lista=si: lo último primero", r["ok"] and r["text"].startswith("Cerrado, lo último primero") and "Hoja de prueba" in r["text"], r)
    finally:
        for p in procs:
            try:
                p.kill()
            except OSError:
                pass
        for _ in range(3):  # every editor of this test, also the ones reabrir started (only by its script's path)
            left = [pid for pid, _pp, _e in proc_win.processes() if str(script) in " ".join(st.proc_cmdline(pid) or [])]
            for pid in left:
                proc_win.terminate(pid, proc_win.start_time(pid))
            if not left:
                break
            time.sleep(0.5)
        shutil.rmtree(TMP, True)
    print(f"PASS: {PASSES[0]}  FAILS: {len(FAILS)}" + (f" {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
