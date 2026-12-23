"""Browsers on Windows (browser_map_windows + navegador + reabrir of tabs + what a closing window asks), with a REAL
browser that belongs to the test: Microsoft Edge with a throwaway profile in a temp folder, a visible window placed
on the screen (UI Automation only publishes the page of a window that is drawn), Artemis's extension loaded unpacked and
reached through the test relay (as test_navegador_windows.py), and an InPrivate window of that same browser, where the
extension does not enter.

    .venv\\Scripts\\python.exe aura\\tests\\test_navegadores_windows.py

Never touches his browsers, windows, profiles or tabs: browser_map.SOLO limits the map to the processes whose command
line holds the test's profile, and every action goes to those windows; a browser that is closed is «opened» with a
recorded command (never started). Some steps press keys and click in the test's own window (it comes to the front a
moment). The test browser is killed at the end (only its own process tree). On Linux it skips.
"""
import atexit
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
ROOT = AURA.parent
sys.path.insert(0, str(AURA))
TMP = Path(tempfile.mkdtemp(prefix="aura-navs-"))
atexit.register(shutil.rmtree, TMP, True)
os.environ["AURA_BROWSER_DIR"] = str(TMP / "run")
os.environ.setdefault("AURA_DB", str(TMP / "aura.db"))
(TMP / "run").mkdir()
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
FAILS: list[str] = []
PASSES = [0]


def check(name: str, ok, detail="") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {str(detail)[:900]}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)
    else:
        PASSES[0] += 1
    return bool(ok)


HEAD = '<!doctype html><html lang="es"><head><meta charset="utf-8"><title>%s</title></head><body>'
PAGES = {
    "uno.html": HEAD % "Página uno" + """<h1>Página uno</h1><p>Texto de la primera página.</p>
<label>Apodo <input id="apodo" name="apodo"></label> <button onclick="out.textContent='hola '+apodo.value">Saludar</button>
<div id="out">sin saludo</div></body></html>""",
    "dos.html": HEAD % "Precios dos" + "<h1>Precios</h1><p>Lista de precios de prueba.</p></body></html>",
    "tres.html": HEAD % "Tercera prueba" + "<h1>Tres</h1></body></html>",
    "salir.html": HEAD % "Salir de prueba" + """<h1>Borrador</h1>
<button onclick="window.onbeforeunload=e=>{e.preventDefault();return 'x'};this.textContent='Armado'">Armar aviso</button></body></html>""",
}


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        p = urlparse(self.path).path.lstrip("/")
        body = PAGES.get(p, "no").encode("utf-8")
        self.send_response(200 if p in PAGES else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


PORT = 0


def url(p: str) -> str:
    return f"http://127.0.0.1:{PORT}/{p}"


def edge_exe() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        p = Path(base or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if base and p.is_file():
            return str(p)
    return None


def espera(fn, secs=10.0, paso=0.2):
    end = time.monotonic() + secs
    r = None
    while time.monotonic() < end:
        r = fn()
        if r:
            return r
        time.sleep(paso)
    return r


def main() -> int:  # noqa: C901, PLR0915
    global PORT
    if sys.platform != "win32":
        print("SKIP: navegadores de Windows (esto no es Windows) ok")
        return 0
    if not edge_exe():
        print("SKIP: Microsoft Edge no está instalado ok")
        return 0
    import aura_browser as ab
    import browser_map as bm
    import desktop
    import reabrir
    import store
    import system_tools as st
    check("browser_map es el de Windows", bm.__name__ == "browser_map_windows", bm.__name__)
    prof = TMP / "edge-profile"
    (prof / "Default").mkdir(parents=True)
    mine = str(prof)
    cmd_cache: dict[int, bool] = {}

    def own(pid: int) -> bool:
        if pid not in cmd_cache:
            cmd_cache[pid] = any(mine in x for x in (st.proc_cmdline(pid) or []))
        return cmd_cache[pid]
    bm.SOLO = own  # never his browsers
    reabrir.vigilar()  # what closes is noted (it only reads the windows)

    # ------------------------------------------------------------------ installed browsers, no window needed
    apps = bm.instalados()
    edge = next((x for x in apps if x["kind"] == "edge"), None)
    check("instalados: Edge, por su registro (programa que existe y abre https)", edge and os.path.isfile(edge["argv"][0]), apps)
    check("instalados: su orden privada es su propio programa con --inprivate", edge and edge["priv"][-1] == "--inprivate", edge)
    check("instalados: ningún navegador sin https (Internet Explorer fuera)", all("iexplore" not in x["argv"][0].lower() for x in apps), apps)
    check("por_defecto: uno de los instalados", bm.por_defecto() in {x["kind"] for x in apps}, bm.por_defecto())
    check("resumen sin ventanas: dice los cerrados", "Cerrados:" in bm.resumen() and "Edge" in bm.resumen(), bm.resumen())
    lanzados: list = []
    real_popen = bm._popen
    bm._popen = lambda argv: lanzados.append(argv) or 0  # a closed browser is never really started here
    other = next((x for x in apps if x["kind"] != "edge"), None)
    if other:
        w, why = bm.lanzar(other["kind"], True, "https://example.org/")
        check("lanzar un navegador cerrado: su programa, con su opción privada y la dirección (sin abrirlo de verdad)",
              lanzados and lanzados[-1][0] == other["argv"][0] and lanzados[-1][-2:] == [other["priv"][-1], "https://example.org/"]
              and w is None, (lanzados, why))
    bm._popen = real_popen
    bm._lanzado.clear()

    # ------------------------------------------------------------------ the test browser
    srv = Server(("127.0.0.1", 0), Site)
    PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sys.path.insert(0, str(AURA / "banco"))
    from relevo import Relay
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    relay = Relay([str(py if py.exists() else sys.executable), "-E", "-s", str(AURA / "browser_host.py"),
                   "chrome-extension://prueba/"], {**os.environ})
    import browser_build
    ext = browser_build.build(TMP / "dist", relay=relay.url)["chromium"]
    import json
    (prof / "Default" / "Preferences").write_text(json.dumps({
        "extensions": {"ui": {"developer_mode": True}}, "browser": {"has_seen_welcome_page": True},
        "download": {"prompt_for_download": False}}), encoding="utf-8")
    flags = [f"--user-data-dir={prof}", f"--load-extension={ext}", "--no-first-run", "--no-default-browser-check",
             "--mute-audio", "--disable-sync", "--disable-features=msEdgeSidebarV2,msHubAppsGenerally,msUndersideButton,"
             "DisableLoadExtensionCommandLineSwitch,msImplicitSignin", "--disable-renderer-backgrounding",
             "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
             "--window-position=40,40", "--window-size=900,640"]
    p = subprocess.Popen([edge_exe(), *flags, url("uno.html")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=0x08000000)
    tk_procs: list = []
    try:
        hs = espera(lambda: ab.hosts(fresh=True), 40, 0.3)
        if not check("Edge de prueba conectado", hs, hs):
            return 1
        ws = espera(lambda: bm.ventanas(), 15)
        if not check("su ventana se ve", ws, ws):
            return 1
        edge_pid = ws[0]["pid"]
        real_hosts = ab.hosts

        def hosts(fresh=False):  # the relay starts the host from this test, not from Edge: it is Edge's, as in real use
            out = real_hosts(fresh)
            for h in out:
                h["pid"], h["pids"] = edge_pid, [edge_pid]
            return out
        ab.hosts = hosts
        ws = espera(lambda: [w for w in bm.asegurar() if not w["priv"]], 15)
        check("ventanas: la del Edge de prueba, normal (priv=False, segura)", ws and ws[0]["priv"] is False and bm._seguro(ws[0]["xid"]), ws)
        if not ws:
            return 1
        normal = ws[0]
        check("ventanas: es de Edge y tiene pestañas", normal["kind"] == "edge" and not normal["app"], normal)
        bm.refrescar(2.0)
        check("resumen: Edge 1 ventana, con sus pestañas", re.search(r"Edge 1 ventana(?! \().*pestaña", bm.resumen()), bm.resumen())
        check("wdesc: dice que es un navegador", "navegador" in desktop.wdesc(st.Win(normal["xid"])), desktop.wdesc(st.Win(normal["xid"])))
        check("por_extension: la extensión llega a esa ventana", bm.por_extension(normal), normal)

        # ---------------------------------------------------------- an InPrivate window, by the tool, as the model asks
        r = ab.navegador({"accion": "abrir", "privada": "si", "url": url("dos.html")})
        check("abrir privada=si: abre una ventana InPrivate de su Edge y lo dice", r["ok"] and "privada" in r["text"] and r.get("privado"), r)
        ws = bm.asegurar()
        priv = next((w for w in ws if w["priv"]), None)
        check("ventanas: ahora una privada y una normal", priv and any(w["priv"] is False for w in ws), ws)
        if priv is None:
            return 1
        check("la privada es del mismo Edge (mismo perfil)", own(priv["pid"]), priv)
        check("por_extension: la extensión NO entra en la privada", bm.por_extension(priv) is None)
        bm.refrescar(2.0)
        check("resumen: 2 ventanas (1 privada)", "Edge 2 ventanas (1 privada)" in bm.resumen(), bm.resumen())
        on = st.active_xid() == priv["xid"]
        wd = desktop.wdesc(st.Win(priv["xid"]))
        check("wdesc: ventana PRIVADA (su título solo si está delante)", "PRIVADA" in wd and (on or "Precios" not in wd), wd)
        check("aura_browser.privada(xid) de la privada", ab.privada(priv["xid"]) is True)
        check("aura_browser.privada(xid) de la normal", ab.privada(normal["xid"]) is False)
        pag = espera(lambda: bm.pagina(priv).get("url"), 10)
        check("pagina: dirección de la privada por UI Automation", pag and pag.endswith("/dos.html"), pag)

        # tabs of every window: the extension's and, by UI Automation, the private one's
        r = ab.navegador({"accion": "pestanas"})
        check("pestanas: lista la privada con id vN y [privada]", r["ok"] and re.search(r"(?m)^edge:v\d+ .*\[privada\] Precios dos", r["text"]), r)
        check("pestanas: lista la normal por la extensión", re.search(r"(?m)^edge:\d+ .*Página uno", r["text"]), r)
        check("pestanas con privadas: no se guarda (privado)", r.get("privado"), r)

        # reading, typing and pressing in the private window, without the extension
        r = ab.navegador({"accion": "leer", "privada": "si"})
        check("leer privada=si: la página de la privada por UI Automation", r["ok"] and "Precios" in r["text"] and r.get("privado")
              and "ventana privada de Edge" in r["text"], r)
        r = ab.navegador({"accion": "abrir", "privada": "si", "url": url("uno.html"), "nueva": "no"})
        check("abrir nueva=no en la privada: en esta pestaña, o (sin poder ponerla delante) en una nueva y lo dice",
              r["ok"] and "Página uno" in r["text"] and ("en esta pestaña" in r["text"] or "no pude poner delante" in r["text"]), r)
        d = ab.navegador({"accion": "leer", "privada": "si"})
        m_in = re.search(r"\[campo (\d+)\] Apodo", d["text"])
        m_bt = re.search(r"\[botón (\d+)\] Saludar", d["text"])
        check("leer: campo y botón numerados", m_in and m_bt, d)
        if m_in and m_bt:
            r = ab.navegador({"accion": "escribir", "n": m_in.group(1), "texto": "Lupe"})
            check("escribir en la privada (por su número, sin privada=)", r["ok"] and r.get("privado"), r)
            r = ab.navegador({"accion": "pulsar", "n": m_bt.group(1)})
            check("pulsar en la privada: dice lo que cambió", r["ok"] and "cambió" in r["text"] and r.get("privado"), r)
            d2 = ab.navegador({"accion": "leer", "privada": "si"})
            check("la página de la privada muestra lo escrito y pulsado", "hola Lupe" in d2["text"], d2)
            check("categoria: pulsar por accesibilidad no es dinero ni credenciales", ab.categoria({"accion": "pulsar", "n": m_bt.group(1)}) not in ("dinero", "credenciales"))
        # a new tab here, then «go to the one of X», then «close this tab»
        n_antes = len(bm.pestanas_ax(priv))
        r = ab.navegador({"accion": "abrir", "privada": "si", "url": url("tres.html"), "nueva": "si"})
        check("abrir nueva=si en la privada: pestaña nueva con su id", r["ok"] and "Abrí una pestaña nueva" in r["text"] and re.search(r"tab edge:v\d+", r["text"]), r)
        tabs = bm.pestanas_ax(priv)
        check("pestanas_ax: una pestaña más en la privada, la activa es la nueva", len(tabs) == n_antes + 1 and tabs[-1]["active"] and "Tercera" in tabs[-1]["title"], tabs)
        r = ab.navegador({"accion": "ir_pestana", "tab": "Página uno", "privada": "si"})
        check("ir_pestana por su título («ve a la de …») en la privada", r["ok"] and "Página uno" in r["text"], r)
        check("…y quedó activa", any(t["active"] and "Página uno" in t["title"] for t in bm.pestanas_ax(priv)), bm.pestanas_ax(priv))
        n0 = len(bm.pestanas_ax(priv))
        r = ab.navegador({"accion": "cerrar_pestana", "privada": "si"})
        check("cerrar_pestana sin tab («cierra esta pestaña») en la privada", r["ok"] and "Cerrada «Página uno" in r["text"], r)
        check("…ya no está", len(bm.pestanas_ax(priv)) == n0 - 1, bm.pestanas_ax(priv))
        rows = reabrir.lista()
        check("reabrir: la pestaña privada cerrada está en la lista (privada)", rows and rows[0]["k"] == "pestana" and rows[0].get("priv"), rows[:3])
        check("reabrir: lo privado no va al disco", "uno.html" not in (reabrir._ruta().read_text(encoding="utf-8") if reabrir._ruta().exists() else ""))
        r = reabrir.reabrir({})
        check("reabrir lo último: la pestaña privada vuelve", r["ok"] and r.get("privado"), r)
        check("…en la ventana privada", espera(lambda: any("Página uno" in t["title"] for t in bm.pestanas_ax(priv)), 8), bm.pestanas_ax(priv))

        # history: what was done in the private window keeps neither page nor text
        desktop.set_target(priv["xid"])
        check("desktop._privado: leer en la privada no se guarda", desktop._privado("leer", {}))
        desktop.set_target(normal["xid"])
        check("desktop._privado: en la normal sí", not desktop._privado("leer", {}))
        a2, r2 = store.sin_privado({"url": url("uno.html")}, {"text": "Página uno", "privado": True})
        check("store.sin_privado quita la página", "url" not in a2 and "Página uno" not in r2["text"])

        # ---------------------------------------------------------- the normal one: tabs through the extension
        r = ab.navegador({"accion": "abrir", "privada": "no", "url": url("tres.html"), "nueva": "si"})
        check("abrir privada=no: en la normal, por la extensión", r["ok"] and not r.get("privado") and "Tercera" in r["text"], r)
        r = ab.navegador({"accion": "ir_pestana", "tab": "Página uno", "privada": "no"})
        check("ir_pestana por título en la normal", r["ok"], r)
        r = ab.navegador({"accion": "cerrar_pestana", "privada": "no"})
        check("cerrar_pestana sin tab en la normal: la de delante", r["ok"], r)
        time.sleep(0.6)
        rows = reabrir.lista()
        check("reabrir: la pestaña normal cerrada (la extensión la recuerda)", any(x["k"] == "pestana" and not x.get("priv") and "uno.html" in (x.get("url") or "") for x in rows), rows[:4])
        r = reabrir.reabrir({"que": "Página uno"})
        check("reabrir por su nombre: la pestaña normal vuelve", r["ok"] and not r.get("privado"), r)
        r = ab.navegador({"accion": "pestanas", "privada": "no"})
        check("…está de nuevo en la normal", "uno.html" in r["text"], r)

        # «other window»: the private one is the other
        t, why, _ws = bm.elegir("", None, "otra")
        check("elegir ventana=otra: la otra ventana del Edge de prueba", t is not None and t["xid"] != (bm.elegir()[0] or {}).get("xid"), why)
        t, why, _ws = bm.elegir("firefox")
        check("elegir navegador=firefox sin ventanas suyas: lo dice", t is None and "Firefox" in why, why)
        r = ab.navegador({"accion": "abrir", "ventana": "nueva", "privada": "no", "url": url("dos.html")})
        check("abrir ventana=nueva: otra ventana normal (por la extensión)", r["ok"], r)
        ws3 = espera(lambda: (lambda x: x if len([w for w in x if not w["priv"]]) >= 2 else None)(bm.asegurar()), 10)
        check("…ahora hay 2 ventanas normales", ws3, bm.ventanas())

        # ---------------------------------------------------------- closing: what it asks, and reopening the window
        extra = next((w for w in (ws3 or []) if not w["priv"] and w["xid"] != normal["xid"]), None)
        if extra:
            r = ab.navegador({"accion": "abrir", "url": url("salir.html"), "nueva": "no", "ventana": hex(extra["xid"])})
            check("la página que pregunta al salir, en esa ventana", r["ok"], r)

            def armar():
                auto, U = st.UIA()
                desktop._find_docs(extra["xid"], poke=True)
                b = auto.ElementFromHandle(extra["xid"]).FindFirst(U.TreeScope_Descendants, auto.CreatePropertyCondition(U.UIA_NamePropertyId, "Armar aviso"))
                if not b:
                    return False
                b.GetCurrentPattern(U.UIA_InvokePatternId).QueryInterface(U.IUIAutomationInvokePattern).Invoke()
                return True
            check("armar el aviso de salida (un gesto en la página)", espera(lambda: st.uia(armar), 8, 0.5))
            time.sleep(0.6)
            r = desktop.ventana({"accion": "cerrar", "xid": hex(extra["xid"])})
            q = re.findall(r"\[(\d+)\] botón «([^»]+)»", r["text"])
            check("cerrar una ventana que pregunta: lee la pregunta y da sus botones (no la fuerza)",
                  not r["ok"] and r.get("pide") and "Aún NO se cerró" in r["text"] and len(q) >= 2 and "Nunca mates" in r["text"], r)
            check("la ventana sigue abierta", st.user32.IsWindow(extra["xid"]))
            sal = next((n for n, name in q if "alir" in name), None)
            if sal:
                r = desktop.pulsar({"id": sal})
                check("pulsar la respuesta: la ventana se cierra y lo dice", r["ok"] and "Cerrada" in r["text"], r)
            gone = espera(lambda: not st.user32.IsWindow(extra["xid"]), 5)
            check("…ya no existe", gone)
            rows = reabrir.lista()
            v = next((x for x in rows if x["k"] == "ventana"), None)
            check("reabrir: la ventana cerrada por Artemis, con sus pestañas", v and v.get("quien") == "ella" and v.get("tabs"), rows[:3])
        r = desktop.snapshot()
        check("snapshot: la línea de navegadores", "Navegadores: Edge" in r, r[-300:])
    finally:
        for proc in tk_procs:
            proc.kill()
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)
        import proc_win
        for _ in range(10):
            left = [pid for pid, _pp, _e in proc_win.processes() if own(pid) or any(mine in x for x in (st.proc_cmdline(pid) or []))]
            if not left:
                break
            for pid in left:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=0x08000000)
            time.sleep(0.5)
        relay.close()
        srv.shutdown()
    print(f"PASS: {PASSES[0]}  FAILS: {len(FAILS)}" + (f" {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
