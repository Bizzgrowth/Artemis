"""The vault where the extension does not enter, on Windows (formularios_windows.py, UI Automation):

- an InPrivate window of a test-owned Microsoft Edge (throwaway profile in a temp folder, window off screen), opened
  the way `navegador abrir privada=si` does it (aura_browser._abrir_privada: the browser's own program, its profile,
  --inprivate), recognised as private, and a login there filled from the vault: both values arrive whole, only on
  the account's own site, a sign-up page refused, another site refused unless named (and then always asked);
- a desktop app (a small Qt login window, off screen, never activated): the account named for it is always asked
  (an app has no site to check), then filled.
Values are written through each field's Value pattern: no keyboard, no focus taken, no clipboard. Fake data only;
the pages report what they received (reversed) to the local test server. Never touches the user's browsers,
profiles or windows; only the processes of its own temp profile are killed at the end.

    .venv\\Scripts\\python.exe aura\\tests\\test_formularios_windows.py      (skips elsewhere or without Edge)
"""
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

if sys.platform != "win32":
    print("SKIP: solo Windows")
    sys.exit(0)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
TMP = Path(tempfile.mkdtemp(prefix="aura-form-win-"))
os.environ["AURA_DB"] = str(TMP / "aura.db")
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

import aura_browser as ab  # noqa: E402
import boveda  # noqa: E402
import desktop  # noqa: E402
import formularios  # noqa: E402
import system_tools as st  # noqa: E402

FAILS = 0
USER, CLAVE = "ana@localhost.test", "Clave-ñ-1!"
GOT: list[str] = []


def check(name, ok, info=""):
    global FAILS
    FAILS += 0 if ok else 1
    print("[PASS]" if ok else "[FAIL]", name, "" if ok else str(info)[:500], flush=True)


REPORT = ("<script>for(const e of document.querySelectorAll('input'))e.addEventListener('input',()=>fetch('/log?'+"
          "encodeURIComponent(e.name+'='+e.value.split('').reverse().join(''))))</script>")
PAGES = {
    "login.html": "<title>Entrar</title><h1>Entrar</h1><form onsubmit='event.preventDefault()'>"
                  "<input name=busca type=search aria-label=Buscar><br><input name=u type=email aria-label=Correo id=email>"
                  "<br><input name=p type=password aria-label=Clave><button>Entrar</button></form>" + REPORT,
    "alta.html": "<title>Alta</title><form><input name=u type=email aria-label=Correo><input name=p type=password "
                 "aria-label=Clave><input name=p2 type=password aria-label=Repite></form>" + REPORT,
}


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/log":
            GOT.append(urllib.parse.unquote(u.query))
            body, ctype = b"ok", "text/plain"
        else:
            page = PAGES.get(u.path.lstrip("/"))
            if page is None:
                self.send_response(404)
                self.end_headers()
                return
            body, ctype = ("<!doctype html><meta charset=utf-8>" + page).encode("utf-8"), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def edge_exe():
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        p = Path(base or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if base and p.is_file():
            return str(p)
    return None


def own_processes(marker: str) -> list[int]:
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -like '*" +
          marker.replace("'", "''") + "*' } | ForEach-Object { $_.ProcessId }")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                         text=True, timeout=60, creationflags=0x08000000).stdout
    return [int(x) for x in out.split() if x.strip().isdigit()]


class Falso:
    d = {"1": {"id": "1", "tipo": "cuenta", "nombre": "Correo", "usuario": USER, "clave": CLAVE,
               "sitios": ["localhost"]}}

    def todas(self):
        return [dict(x) for x in self.d.values()]


APP = r'''
import sys, os
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLineEdit, QLabel
out = sys.argv[1]
app = QApplication(sys.argv[:1])
w = QWidget(); w.setWindowTitle(sys.argv[2]); w.setAttribute(Qt.WA_ShowWithoutActivating, True)
lay = QVBoxLayout(w); lay.addWidget(QLabel("Usuario"))
u = QLineEdit(); u.setAccessibleName("Usuario"); lay.addWidget(u)
lay.addWidget(QLabel("Contraseña"))
p = QLineEdit(); p.setAccessibleName("Contraseña"); p.setEchoMode(QLineEdit.Password); lay.addWidget(p)
def save(*_):
    with open(out, "w", encoding="utf-8") as f:
        f.write(u.text()[::-1] + "|" + p.text()[::-1])
u.textChanged.connect(save); p.textChanged.connect(save)
w.setGeometry(-32000 + 200, -32000 + 200, 360, 200); w.show()
app.exec()
'''


def find_window(pred, timeout=15.0, pids=None):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ps = pids() if pids else None
        for w in st.windows():
            if pred(w) if ps is None else w.get_pid() in ps:
                return w.get_xid()
        time.sleep(0.2)
    return 0


def xid_in(r: dict) -> int:
    import re
    m = re.search(r"xid (0x[0-9a-f]+)", r.get("text") or "")
    return int(m.group(1), 16) if m else 0


def body_app():
    title = f"Entrada de prueba Artemis {os.getpid()}"
    out = TMP / "app.txt"
    (TMP / "app.py").write_text(APP, encoding="utf-8")
    p = subprocess.Popen([sys.executable, str(TMP / "app.py"), str(out), title], creationflags=0x08000000)
    try:
        xid = find_window(lambda w: w.get_name() == title)
        check("the test app's window is there", xid, title)
        if not xid:
            return
        a = {"accion": "usar", "ventana": hex(xid)}
        why = boveda.previo(a)
        check("an app with no name given: refused (it has no site to check)", "no está anotada" in why, why)
        a = {"accion": "usar", "ventana": hex(xid), "nombre": "correo"}
        why = boveda.previo(a)
        check("named for an app: planned, always asked, naming the app",
              why == "" and boveda.categoria(a) == "boveda_tarjeta" and "python" in boveda.describir(a).lower(),
              why or boveda.describir(a))
        check("without his yes nothing is written", not boveda.usar(dict(a))["ok"] and not out.exists())
        r = boveda.usar({**a, "_aprobado": True})
        time.sleep(0.4)
        got = out.read_text(encoding="utf-8") if out.exists() else ""
        check("filled in the app, the answer has no value", r["ok"] and "clave, usuario" in r["text"]
              and CLAVE not in r["text"] and USER not in r["text"], r)
        check("both values arrived whole", got == USER[::-1] + "|" + CLAVE[::-1], got)
    finally:
        p.kill()


def body_private(port: int):
    exe = edge_exe()
    if not exe:
        print("SKIP: no hay Microsoft Edge")
        return
    prof = TMP / "edge-profile"
    (prof / "Default").mkdir(parents=True)
    flags = [f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check", "--mute-audio",
             "--disable-sync", "--window-position=-32000,-32000", "--window-size=1100,800",
             "--disable-features=CalculateNativeWinOcclusion"]  # off screen = occluded: Edge would hide its page
    real = subprocess.Popen
    opened = []

    def solo_prueba(cmd, *a, **k):  # never the user's own browser
        if "--inprivate" in cmd:
            opened.append(cmd)
            if not any(str(x) == f"--user-data-dir={prof}" for x in cmd):
                raise OSError("would open in the real browser")
        return real(cmd, *a, **k)

    activated = []
    st_act, st_set = st.activate_verified, desktop.set_target
    b = real([exe, *flags, "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
    subprocess.Popen = solo_prueba
    st.activate_verified = lambda xid, *a, **k: activated.append(xid) or True  # never steal his focus
    try:
        time.sleep(3)
        main = find_window(None, 30, lambda: set(own_processes(str(prof))))
        check("the test Edge is up", main)
        h = {"pid": st.by_xid(main).get_pid() if main else b.pid, "browser": "edge"}
        r = ab._abrir_privada(h, f"localhost:{port}/login.html")
        time.sleep(2.5)
        xid = xid_in(r)
        check("an InPrivate window opens on the same profile", r["ok"] and "ventana privada" in r["text"] and xid
              and opened and f"--user-data-dir={prof}" in opened[-1] and "--inprivate" in opened[-1], r)
        check("it is recognised as private (and became the working window, not activated here)",
              ab.privada(xid) and activated == [xid] and desktop._target_xid == xid, (activated, desktop._target_xid))
        if not xid:
            return
        a = {"accion": "usar", "ventana": hex(xid)}
        why = ""
        for _ in range(10):  # the page may still be loading
            why = boveda.previo(a)
            if why == "" or "No veo campos" not in why:
                break
            time.sleep(1)
        check("the vault picks the account of that site", why == "" and boveda.categoria(a) == "boveda_cuenta"
              and a["_plan"]["_fuera"]["host"] == "localhost", why or a.get("_plan"))
        if why:
            return
        GOT.clear()
        r = boveda.usar(a)
        check("and fills it", r["ok"] and "clave, usuario" in r["text"] and CLAVE not in r["text"], r)
        time.sleep(1.0)
        check("both values arrived whole (search box untouched)", "u=" + USER[::-1] in GOT and "p=" + CLAVE[::-1] in GOT
              and not any(g.startswith("busca=") and len(g) > 6 for g in GOT), GOT)
        check("the password is masked afterwards", CLAVE not in boveda.mascara(f"x {CLAVE} y"))
        # another site: 127.0.0.1 is not «localhost»
        r = ab._abrir_privada(h, f"127.0.0.1:{port}/login.html")
        time.sleep(2.5)
        x2 = xid_in(r)
        check("a second private page goes into the private window already open, as a tab", r["ok"] and x2 == xid, r)
        why = ""
        for _ in range(10):
            why = boveda.previo({"accion": "usar", "ventana": hex(x2)})
            if "No veo campos" not in why:
                break
            time.sleep(1)
        check("another site: refused without a name", "No hay una entrada que encaje con este sitio" in why, why)
        a = {"accion": "usar", "ventana": hex(x2), "nombre": "correo"}
        check("named there: asked every time, with the real address", boveda.previo(a) == ""
              and boveda.categoria(a) == "boveda_tarjeta" and "127.0.0.1" in boveda.describir(a), boveda.describir(a))
        GOT.clear()
        check("and without his yes nothing is written", not boveda.usar(dict(a))["ok"] and not GOT)
        r = ab._abrir_privada(h, f"localhost:{port}/alta.html")
        time.sleep(2.5)
        x3 = xid_in(r)
        why = ""
        for _ in range(10):
            why = boveda.previo({"accion": "usar", "ventana": hex(x3)})
            if "No veo campos" not in why:
                break
            time.sleep(1)
        check("a sign-up page is not a login", "crear o cambiar" in why, why)
    finally:
        subprocess.Popen = real
        st.activate_verified = st_act
        desktop.set_target = st_set
        subprocess.run(["taskkill", "/PID", str(b.pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)
        for _ in range(10):
            left = own_processes(str(prof))
            if not left:
                break
            for pid in left:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)
            time.sleep(0.5)


def main() -> int:
    boveda._store, boveda._meta = Falso(), None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        body_app()
        body_private(srv.server_address[1])
    finally:
        srv.shutdown()
    print("FAILS:", FAILS)
    return 1 if FAILS else 0


sys.exit(main())
