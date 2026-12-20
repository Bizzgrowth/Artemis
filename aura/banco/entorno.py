"""Lo que el banco monta para cada tarea y desmonta al terminar: carpetas temporales (también la «casa» y la
configuración de Aura), los archivos de prueba, la app de prueba, un servidor web local con páginas de prueba y
un navegador propio con un perfil desechable. Nada de esto toca las ventanas, archivos ni perfiles del usuario.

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
<p>Bienvenido a la tienda de prueba del banco de Aura.</p>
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
}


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

    # -------------------------------------------------------------- entorno del proceso (antes de importar Aura)
    def variables(self) -> dict:
        """Carpetas de Aura, casa y base de datos, todas temporales."""
        vacio = self.raiz / "vacio.env"
        vacio.write_text("", encoding="utf-8")
        v = {"AURA_DB": str(self.db), "AURA_ENV_FILE": str(vacio), "AURA_SIN_MICRO": "1",
             "AURA_CANAL_DIR": str(self.raiz / "canal"), "PYTHONIOENCODING": "utf-8"}
        if WINDOWS:
            drive, resto = os.path.splitdrive(str(self.casa))
            v.update(APPDATA=str(self.raiz / "config"), LOCALAPPDATA=str(self.raiz / "datos"),
                     USERPROFILE=str(self.casa), HOME=str(self.casa), HOMEDRIVE=drive, HOMEPATH=resto)
        else:
            v.update(XDG_CONFIG_HOME=str(self.raiz / "config"), XDG_DATA_HOME=str(self.raiz / "datos"),
                     XDG_CACHE_HOME=str(self.raiz / "cache"), HOME=str(self.casa))
        return v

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
        return bool(edge_path())

    def abrir_navegador(self, paginas: list[str]) -> bool:
        """Un Microsoft Edge propio (perfil desechable en la carpeta temporal) con estas páginas de prueba."""
        self.cerrar_navegador()
        exe = edge_path()
        if not exe:
            return False
        url = self.servir_web()
        self.nav_dir = self.raiz / f"edge-perfil-{int(time.time() * 1000)}"
        self.nav = subprocess.Popen([exe, f"--user-data-dir={self.nav_dir}", "--no-first-run",
                                     "--no-default-browser-check", "--disable-sync", "--new-window",
                                     "--disable-features=msEdgeSidebarV2,msHubAppsGenerally,msUndersideButton",
                                     "--window-size=900,700", "--window-position=520,60",
                                     *[url + p for p in paginas]])
        return True

    def abrir_en_navegador(self, url: str) -> bool:
        """Una pestaña nueva en el navegador de prueba (el mismo perfil la manda a la instancia abierta)."""
        exe = edge_path()
        if not exe or self.nav is None or self.nav.poll() is not None:
            return False
        subprocess.Popen([exe, f"--user-data-dir={self.nav_dir}", url])
        return True

    def pids_navegador(self) -> set[int]:
        return arbol(self.nav.pid) if self.nav is not None else set()

    def cerrar_navegador(self) -> None:
        if self.nav is None:
            return
        try:
            if WINDOWS:
                import system_tools as st
                st.kill_tree(self.nav.pid)
            else:
                self.nav.kill()
        except Exception:  # noqa: BLE001
            try:
                self.nav.kill()
            except OSError:
                pass
        self.nav = None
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
