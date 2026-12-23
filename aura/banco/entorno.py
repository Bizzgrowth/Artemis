"""Lo que el banco monta para cada tarea y desmonta al terminar: carpetas temporales (también la «casa» y la
configuración de Artemis), los archivos de prueba, la app de prueba, un servidor web local con páginas de prueba y
un navegador propio con un perfil desechable y la extensión de Artemis cargada (versión de prueba que llega al
browser_host.py real por el relevo WebSocket de relevo.py: sin claves de registro ni manifiestos del usuario), así la
herramienta `navegador` está registrada en las tareas del navegador. Nada de esto toca las ventanas, archivos ni
perfiles del usuario.

Solo biblioteca estándar; lo que es de un sistema (matar procesos, portapapeles) se importa al usarlo.
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
WINDOWS = sys.platform == "win32"

# ------------------------------------------------------------------ archivos de prueba (bajo la casa temporal)
INFORME = """Informe de ventas de prueba — noviembre de 2026
Ventas totales: 18.450.000 COP
Mejor vendedor: Carlos Pérez
Producto más vendido: Plan Pro
"""
COMPRAS = """Resumen de compras de prueba
Proveedor principal: Distribuidora Andina, sede Medellín
Total del mes: 6.200.000 COP
"""
REUNION = """Notas de la reunión de prueba
Asistentes: Dayanne, Jonathan
Acuerdos: revisar precios del plan Pro.
Próxima reunión: martes 12 de enero de 2027 a las 9:00
"""
CLIENTES = ["nombre,ciudad,plan"] + [f"Cliente {i},{c},{p}" for i, (c, p) in enumerate(
    [("Bogotá", "Pro"), ("Cali", "Básico"), ("Bogotá", "Empresa"), ("Barranquilla", "Pro"), ("Cali", "Pro"),
     ("Bogotá", "Básico"), ("Pereira", "Pro"), ("Bogotá", "Pro"), ("Cartagena", "Básico"), ("Cali", "Empresa"),
     ("Bogotá", "Básico"), ("Manizales", "Pro")], 1)]
REGISTRO = ["2026-12-20 10:30:00 INFO arranque del servicio de prueba",
            "2026-12-20 10:35:12 AVISO disco al 71 %",
            "2026-12-20 10:42:07 OK copia de seguridad terminada"]
DESCARGAS = {"video_vacaciones.mp4": 1_000_000, "musica.mp3": 1_500_000, "manual.pdf": 1_000_000}
DESCARGAS_BYTES = sum(DESCARGAS.values())  # 3.500.000 bytes = 3,5 MB = 3,34 MiB

PAGINAS = {
    "inicio.html": ("Inicio de prueba", """<h1>Tienda de prueba</h1>
<p>Bienvenido a la tienda de prueba del banco de Artemis.</p>
<nav><a href="precios.html">Precios</a> · <a href="contacto.html">Contacto</a> ·
<a href="noticias.html">Noticias</a></nav>"""),
    "precios.html": ("Precios de prueba", """<h1>Planes</h1>
<table><tr><th>Plan</th><th>Precio</th></tr>
<tr><td>Básico</td><td>9 dólares al mes</td></tr>
<tr><td>Pro</td><td>29 dólares al mes</td></tr>
<tr><td>Empresa</td><td>99 dólares al mes</td></tr></table>
<p><a href="inicio.html">Volver al inicio</a></p>"""),
    "contacto.html": ("Contacto de prueba", """<h1>Escríbenos</h1>
<form method="post" action="/enviar">
<label>Nombre <input name="nombre" aria-label="Nombre"></label><br>
<label>Mensaje <textarea name="mensaje" aria-label="Mensaje"></textarea></label><br>
<button type="submit">Enviar</button></form>"""),
    "noticias.html": ("Noticias de prueba", """<h1>Noticias</h1><ol>
<li>Abre la nueva sede de prueba en Pereira</li>
<li>El plan Pro baja de precio en enero</li>
<li>Resultados del concurso de prueba</li></ol>"""),
    # las de la extensión (navegador): formulario con etiquetas, tabla larga, enlace a pestaña nueva, descarga
    "registro.html": ("Registro de prueba", """<h1>Crea tu cuenta</h1>
<form method="post" action="/enviar">
<p><label for="r-nombre">Nombre completo</label> <input id="r-nombre" name="nombre" required></p>
<p><label for="r-correo">Correo electrónico</label> <input id="r-correo" name="correo" type="email" required></p>
<p><label for="r-ciudad">Ciudad</label> <select id="r-ciudad" name="ciudad"><option value="">Elige una</option>
<option>Bogotá</option><option>Medellín</option><option>Cali</option></select></p>
<p><label><input type="checkbox" name="acepto" value="si"> Acepto las condiciones</label></p>
<p><button type="submit">Registrarme</button></p></form>"""),
    "planes.html": ("Planes de prueba", """<h1>Comparativa de planes</h1>
<p>Precios mensuales en dólares; usuarios incluidos por plan.</p>
<table><thead><tr><th>Plan</th><th>Precio</th><th>Usuarios</th></tr></thead><tbody>
<tr><td>Gratis</td><td>0</td><td>1</td></tr>
<tr><td>Básico</td><td>9</td><td>3</td></tr>
<tr><td>Pro</td><td>29</td><td>10</td></tr>
<tr><td>Equipo</td><td>59</td><td>40</td></tr>
<tr><td>Empresa</td><td>99</td><td>250</td></tr>
<tr><td>Corporativo</td><td>299</td><td>1000</td></tr></tbody></table>"""),
    "novedades.html": ("Novedades de prueba", """<h1>Novedades</h1>
<p>Este mes estrenamos catálogo.</p>
<p><a href="catalogo.html" target="_blank">Ver catálogo</a></p>"""),
    "catalogo.html": ("Catálogo de prueba", """<h1>Catálogo</h1><ol>
<li>Lámpara Aurora: 120.000 COP</li>
<li>Silla Andina: 340.000 COP</li>
<li>Escritorio Caribe: 560.000 COP</li></ol>
<p><a href="catalogo.pdf" download>Descargar catálogo en PDF</a></p>"""),
}
CATALOGO_PDF = b"%PDF-1.4\n% Catalogo de prueba del banco de Aura\n" + b"x" * 2000 + b"\n%%EOF\n"


def pagina(titulo: str, cuerpo: str) -> str:
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><title>{titulo}</title></head>'
            f"<body>{cuerpo}</body></html>")


class _Web(http.server.SimpleHTTPRequestHandler):
    banco = None  # el Entorno

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        datos = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
        self.banco.enviados.append({k: v[0] for k, v in datos.items()} | {"ruta": self.path, "ts": time.time()})
        cuerpo = pagina("Mensaje enviado de prueba", "<h1>Gracias</h1><p>Mensaje enviado.</p>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *a):  # silencio
        pass


def python_qt() -> str:
    """Un Python con PySide6 para la app de prueba (AURA_BANCO_PY_QT manda)."""
    cands = [os.environ.get("AURA_BANCO_PY_QT", "")]
    if WINDOWS:
        cands += [str(ROOT / ".venv" / "Scripts" / "python.exe"), sys.executable]
    else:
        cands += [sys.executable, str(ROOT / ".venv" / "bin" / "python"), os.path.expanduser("~/aura-venv/bin/python")]
    for c in cands:
        if c and Path(c).exists():
            try:
                r = subprocess.run([c, "-c", "import PySide6"], capture_output=True, timeout=30)
                if r.returncode == 0:
                    return c
            except (OSError, subprocess.TimeoutExpired):
                continue
    return ""


def edge_path() -> str:
    if not WINDOWS:
        return ""
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        p = Path(base or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if base and p.exists():
            return str(p)
    return ""


def chrome_path() -> str:
    """Linux: Google Chrome o Chromium (el de prueba; AURA_BANCO_CHROME manda)."""
    if WINDOWS:
        return ""
    for c in (os.environ.get("AURA_BANCO_CHROME", ""), "google-chrome", "google-chrome-stable", "chromium",
              "chromium-browser"):
        p = shutil.which(c) if c else None
        if p:
            return p
    return ""


def navegador_path() -> str:
    return edge_path() if WINDOWS else chrome_path()


class Entorno:
    def __init__(self, raiz: Path | None = None):
        self.raiz = Path(raiz or tempfile.mkdtemp(prefix="aura-banco-"))
        self.casa = self.raiz / "casa"
        self.pruebas = self.casa / "Pruebas"
        self.web = self.raiz / "web"
        self.app_dir = self.raiz / "app"
        for d in (self.casa, self.web, self.app_dir, self.raiz / "config", self.raiz / "datos",
                  self.raiz / "cache"):
            d.mkdir(parents=True, exist_ok=True)
        self.db = self.raiz / "aura.db"
        self.enviados: list[dict] = []
        self.httpd = None
        self.url = ""
        self.app = None
        self.app_py = ""
        self.nav = None
        self.nav_dir = None
        self.nav_pipes = None  # Linux: la tubería DevTools que cargó la extensión (Chrome se cierra si se cierra)
        self.nav_run = self.raiz / "nav-run"  # AURA_BROWSER_DIR: solo los hosts del navegador de prueba
        self.nav_run.mkdir(exist_ok=True)
        self.descargas = self.casa / "Downloads"  # la carpeta de descargas del navegador de prueba
        self.relay = None
        self.ext = None
        self.con_extension = False  # el navegador abierto ahora la tiene

    # -------------------------------------------------------------- entorno del proceso (antes de importar Artemis)
    def variables(self) -> dict:
        """Carpetas de Artemis, casa y base de datos, todas temporales."""
        vacio = self.raiz / "vacio.env"
        vacio.write_text("", encoding="utf-8")
        v = {"AURA_DB": str(self.db), "AURA_ENV_FILE": str(vacio), "AURA_SIN_MICRO": "1",
             "AURA_CANAL_DIR": str(self.raiz / "canal"), "AURA_BROWSER_DIR": str(self.nav_run),
             "PYTHONIOENCODING": "utf-8"}
        if WINDOWS:
            drive, resto = os.path.splitdrive(str(self.casa))
            v.update(APPDATA=str(self.raiz / "config"), LOCALAPPDATA=str(self.raiz / "datos"),
                     USERPROFILE=str(self.casa), HOME=str(self.casa), HOMEDRIVE=drive, HOMEPATH=resto)
        else:
            v.update(XDG_CONFIG_HOME=str(self.raiz / "config"), XDG_DATA_HOME=str(self.raiz / "datos"),
                     XDG_CACHE_HOME=str(self.raiz / "cache"), HOME=str(self.casa))
        self.env_original = {k: os.environ.get(k) for k in v}
        return v

    def env_navegador(self) -> dict:
        """Windows: Edge con las carpetas del sistema de verdad (APPDATA, LOCALAPPDATA, USERPROFILE...). Con las del
        banco su proceso de extensiones se cae a los ~2 s de arrancar y la extensión no vuelve a conectar (visto 20/12).
        Su perfil, sus descargas y su caché siguen en la carpeta temporal (--user-data-dir, Preferences)."""
        env = dict(os.environ)
        if WINDOWS:
            for k, val in getattr(self, "env_original", {}).items():
                if k.startswith("AURA_") or k == "PYTHONIOENCODING":
                    continue
                if val is None:
                    env.pop(k, None)
                else:
                    env[k] = val
        for k in [k for k in env if k.endswith("_API_KEY")]:
            env.pop(k)
        return env

    # -------------------------------------------------------------- archivos
    def reponer_archivos(self) -> None:
        """La carpeta ~/Pruebas como al principio (cada tarea empieza igual)."""
        shutil.rmtree(self.pruebas, ignore_errors=True)
        inf = self.pruebas / "Informes"
        inf.mkdir(parents=True)
        (inf / "informe de ventas.txt").write_text(INFORME, encoding="utf-8", newline="\n")
        (inf / "resumen de compras.txt").write_text(COMPRAS, encoding="utf-8", newline="\n")
        (inf / "notas de la reunion.txt").write_text(REUNION, encoding="utf-8", newline="\n")
        (inf / "clientes.csv").write_text("\n".join(CLIENTES) + "\n", encoding="utf-8", newline="\n")
        des = self.pruebas / "Descargas de prueba"
        des.mkdir()
        for nombre, n in DESCARGAS.items():
            (des / nombre).write_bytes(b"\0" * n)
        fot = self.pruebas / "Fotos de prueba"
        fot.mkdir()
        for i in (1, 2, 3):
            (fot / f"foto{i}.jpg").write_bytes(b"\xff\xd8\xff\xe0" + bytes(200 * i))
        (self.pruebas / "registro.log").write_text("\n".join(REGISTRO) + "\n", encoding="utf-8", newline="\n")

    def dentro(self, ruta: str | Path) -> bool:
        """True si la ruta (absoluta) está dentro de la carpeta temporal del banco."""
        try:
            p = os.path.normcase(os.path.realpath(os.path.expanduser(str(ruta))))
            base = os.path.normcase(os.path.realpath(str(self.raiz)))
            return p == base or p.startswith(base + os.sep)
        except (OSError, ValueError):
            return False

    # -------------------------------------------------------------- web
    def servir_web(self) -> str:
        if self.httpd is not None:
            return self.url
        for nombre, (titulo, cuerpo) in PAGINAS.items():
            (self.web / nombre).write_text(pagina(titulo, cuerpo), encoding="utf-8", newline="\n")
        (self.web / "catalogo.pdf").write_bytes(CATALOGO_PDF)
        web = str(self.web)

        class H(_Web):
            def __init__(self, *a, **kw):
                super().__init__(*a, directory=web, **kw)

        H.banco = self

        class Servidor(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):  # el navegador corta conexiones: normal
                pass

        self.httpd = Servidor(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="banco-web").start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        return self.url

    # -------------------------------------------------------------- la app de prueba
    def abrir_app(self, ventanas: list[str], espera: float = 20.0) -> bool:
        self.cerrar_app()
        if not self.app_py:
            self.app_py = python_qt()
        if not self.app_py:
            return False
        for f in ("estado.json", "ordenes.txt"):
            try:
                (self.app_dir / f).unlink()
            except OSError:
                pass
        env = {**os.environ, "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1", "QT_ACCESSIBILITY": "1"}
        for k in [k for k in env if k.endswith("_API_KEY")]:
            env.pop(k)
        kw = {"creationflags": 0x08000000} if WINDOWS else {}  # sin consola
        self.app = subprocess.Popen([self.app_py, str(HERE / "app_prueba.py"), "--dir", str(self.app_dir),
                                     "--ventanas", ",".join(ventanas)], env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, **kw)
        t0 = time.monotonic()
        while time.monotonic() - t0 < espera:
            e = self.estado_app()
            if e.get("listo") and all((e.get("ventanas") or {}).get(v, {}).get("abierta") for v in ventanas):
                return True
            if self.app.poll() is not None:
                return False
            time.sleep(0.1)
        return False

    def estado_app(self) -> dict:
        for _ in range(5):
            try:
                return json.loads((self.app_dir / "estado.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                time.sleep(0.03)
        return {}

    def orden_app(self, linea: str) -> None:
        with open(self.app_dir / "ordenes.txt", "a", encoding="utf-8", newline="\n") as fh:
            fh.write(linea.replace("\n", " ") + "\n")

    def cerrar_app(self) -> None:
        if self.app is None:
            return
        if self.app.poll() is None:
            try:
                self.orden_app("salir")
                self.app.wait(3)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if self.app.poll() is None:
            self.app.kill()
            try:
                self.app.wait(3)
            except subprocess.TimeoutExpired:
                pass
        self.app = None

    # -------------------------------------------------------------- el navegador de prueba
    def navegador_disponible(self) -> bool:
        return bool(navegador_path())

    def _extension(self) -> Path | None:
        """La extensión de prueba (una vez por corrida) y su relevo: cada navegador que la carga abre un WebSocket y el
        relevo arranca para él el browser_host.py REAL, que publica su socket en AURA_BROWSER_DIR (nav_run)."""
        if self.ext is not None:
            return self.ext
        try:
            import browser_build  # de aura/ (correr.py ya lo puso en sys.path)
            from relevo import Relay
        except ImportError:
            return None
        py = ROOT / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
        py = str(py) if WINDOWS and py.exists() else sys.executable  # Linux: el host es stdlib (Python del sistema)
        env = {**os.environ, "AURA_BROWSER_DIR": str(self.nav_run)}
        for k in [k for k in env if k.endswith("_API_KEY")]:
            env.pop(k)
        self.relay = Relay([py, "-E", "-s", str(ROOT / "aura" / "browser_host.py"), "chrome-extension://banco/"], env)
        self.ext = browser_build.build(self.raiz / "ext", relay=self.relay.url)["chromium"]
        return self.ext

    def abrir_navegador(self, paginas: list[str], extension: bool = True) -> bool:
        """Un navegador propio (Edge en Windows, Chrome en Linux; perfil desechable en la carpeta temporal) con estas
        páginas de prueba y, si extension, la extensión de Artemis (versión de prueba, por el relevo)."""
        self.cerrar_navegador()
        exe = navegador_path()
        if not exe:
            return False
        url = self.servir_web()
        ext = self._extension() if extension else None
        self.con_extension = bool(ext)
        self.nav_dir = self.raiz / f"nav-perfil-{int(time.time() * 1000)}"
        self.descargas.mkdir(parents=True, exist_ok=True)
        (self.nav_dir / "Default").mkdir(parents=True)
        (self.nav_dir / "Default" / "Preferences").write_text(json.dumps({
            "download": {"default_directory": str(self.descargas), "prompt_for_download": False,
                         "directory_upgrade": True}, "savefile": {"default_directory": str(self.descargas)},
            "extensions": {"ui": {"developer_mode": True}}, "browser": {"has_seen_welcome_page": True}}),
            encoding="utf-8")
        # Sin «procesos en segundo plano»: el navegador baja a prioridad Inactiva (Idle) los procesos que no se ven, y el
        # de la extensión (un service worker sin ventana) es uno de ellos; con el PC cargado se queda sin CPU decenas de
        # segundos: conecta tarde, saluda y deja de contestar («no se conectó», «el navegador no respondió», 20/12).
        flags = [f"--user-data-dir={self.nav_dir}", "--no-first-run", "--no-default-browser-check", "--disable-sync",
                 "--mute-audio", "--window-size=900,700", "--window-position=520,60", "--disable-renderer-backgrounding",
                 "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows"]
        if WINDOWS:
            # msImplicitSignin: un perfil nuevo de Edge en un PC unido a Entra ID entra solo en la cuenta del trabajo
            # («Trabajo»: tokens, MAM, directivas de la nube); el navegador de prueba no debe tocar esa cuenta
            flags += ["--new-window", "--disable-features=msEdgeSidebarV2,msHubAppsGenerally,msUndersideButton,"
                                      "DisableLoadExtensionCommandLineSwitch,msImplicitSignin"]
            if ext:
                flags.append(f"--load-extension={ext}")
            self.nav = subprocess.Popen([exe, *flags, *[url + p for p in paginas]], env=self.env_navegador())
            if self.relay is not None:
                self.relay.nota(0, f"navegador de prueba abierto (pid {self.nav.pid})")
            return True
        flags += ["--no-sandbox", "--password-store=basic", "--disable-gpu"]
        env = self.env_navegador()
        env.pop("WAYLAND_DISPLAY", None)
        if not ext:
            self.nav = subprocess.Popen([exe, *flags, *[url + p for p in paginas]], env=env, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        # Google Chrome ya no hace caso a --load-extension: se carga por una tubería DevTools (Extensions.loadUnpacked),
        # que no marca la página como automatizada (navigator.webdriver sigue en false)
        cr, cw = os.pipe()
        br, bw = os.pipe()
        self.nav = subprocess.Popen([exe, "--remote-debugging-pipe", "--enable-unsafe-extension-debugging", *flags,
                                     "about:blank"], env=env, preexec_fn=lambda: (os.dup2(cr, 3), os.dup2(bw, 4)),
                                    pass_fds=(3, 4), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True)
        os.close(cr)
        os.close(bw)
        self.nav_pipes = (cw, br)
        import select
        msg = (json.dumps({"id": 1, "method": "Extensions.loadUnpacked", "params": {"path": str(ext)}}) + "\0").encode()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 15:  # la tubería se lee cuando el navegador ya arrancó
            try:
                os.write(cw, msg)
                break
            except BlockingIOError:
                time.sleep(0.2)
        ans = ""
        while time.monotonic() - t0 < 20 and '"id":1' not in ans.replace(" ", ""):
            if not select.select([br], [], [], 1.0)[0]:
                if self.nav.poll() is not None:
                    return False
                continue
            ans += os.read(br, 65536).decode("utf-8", "replace")
        if '"error"' in ans or '"id":1' not in ans.replace(" ", ""):
            self.con_extension = False
        for p in paginas:  # las páginas, en el mismo navegador (el perfil la manda a la instancia abierta)
            subprocess.Popen([exe, *flags, url + p], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True).wait(15)
        return True

    def abrir_en_navegador(self, url: str) -> bool:
        """Una pestaña nueva en el navegador de prueba (el mismo perfil la manda a la instancia abierta)."""
        exe = navegador_path()
        if not exe or self.nav is None or self.nav.poll() is not None:
            return False
        extra = [] if WINDOWS else ["--no-sandbox", "--password-store=basic", "--disable-gpu"]
        kw = {} if WINDOWS else {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "start_new_session": True}
        subprocess.Popen([exe, f"--user-data-dir={self.nav_dir}", *extra, url], env=self.env_navegador(), **kw)
        return True

    def pids_navegador(self) -> set[int]:
        return arbol(self.nav.pid) if self.nav is not None else set()

    def cerrar_navegador(self) -> None:
        if self.nav is None:
            return
        if self.relay is not None:
            self.relay.nota(0, f"navegador de prueba cerrado (pid {self.nav.pid})")
        try:
            if WINDOWS:
                import system_tools as st
                st.kill_tree(self.nav.pid)
            else:
                import signal
                os.killpg(self.nav.pid, signal.SIGKILL)  # su propio grupo (start_new_session): con sus hijos
        except Exception:  # noqa: BLE001
            try:
                self.nav.kill()
            except OSError:
                pass
        try:
            self.nav.wait(5)
        except subprocess.TimeoutExpired:
            pass
        self.nav = None
        self.con_extension = False
        for fd in self.nav_pipes or ():
            try:
                os.close(fd)
            except OSError:
                pass
        self.nav_pipes = None
        if self.relay is not None:
            self.relay.cortar()  # su host se va ya, no cuando el navegador muerto suelte el WebSocket
        time.sleep(0.5)
        if self.nav_dir is not None:
            shutil.rmtree(self.nav_dir, ignore_errors=True)

    def pids_propios(self) -> set[int]:
        """Los procesos del banco: la app de prueba y el navegador de prueba, con sus hijos (en Windows el python
        del venv es un lanzador: la ventana es de su hijo)."""
        out = set()
        if self.app is not None and self.app.poll() is None:
            out |= arbol(self.app.pid)
        return out | self.pids_navegador()

    # -------------------------------------------------------------- final
    def cerrar(self, borrar: bool = True) -> None:
        self.cerrar_app()
        self.cerrar_navegador()
        if self.relay is not None:
            self.relay.close()
            self.relay = None
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd = None
        if borrar:
            shutil.rmtree(self.raiz, ignore_errors=True)


def arbol(raiz: int) -> set[int]:
    """raiz y todos sus descendientes."""
    hijos: dict[int, list[int]] = {}
    if WINDOWS:
        try:
            import system_tools as st
            for p in st.process_table():
                hijos.setdefault(p["ppid"], []).append(p["pid"])
        except Exception:  # noqa: BLE001
            return {raiz}
    else:
        for d in Path("/proc").iterdir():
            if d.name.isdigit():
                try:
                    ppid = int((d / "stat").read_text().rsplit(")", 1)[1].split()[1])
                except (OSError, ValueError, IndexError):
                    continue
                hijos.setdefault(ppid, []).append(int(d.name))
    out, pila = {raiz}, [raiz]
    while pila:
        for h in hijos.get(pila.pop(), []):
            if h not in out:
                out.add(h)
                pila.append(h)
    return out


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
