"""The browser bridge end to end on Windows, with a REAL browser: a test-owned Microsoft Edge (throwaway profile in a
temp folder, headless, muted) with Aura's extension loaded unpacked, a local test site, and every capability driven
through aura_browser.navegador() exactly as the model calls it, each one checked on the page or on the server.

    .venv\\Scripts\\python.exe aura\\tests\\test_navegador_windows.py
    AURA_TEST_HEADED=1 ...   the same with a visible window (off screen), e.g. to try full screen by hand

Native messaging: a Windows browser finds a native host only through the real HKCU/HKLM keys, which a test must not
write. So the test build of the extension (browser_build relay=...) reaches the host through a local WebSocket relay
that starts the REAL browser_host.py with the browser's stdin/stdout framing; everything after that (host, TCP +
token, aura_browser, the extension, the page) is the production path. The registration itself (manifests, launcher,
keys under a test root) is test_windows_bridge.py. Chrome is not used: on this PC its policy refuses unpacked
extensions. Never touches the user's browsers, profiles, tabs, downloads or registry; the test browser is killed at
the end (only its own process tree, found by its temp profile path). No sound (muted media, --mute-audio).
On Linux it skips (there: test_browser_bridge.py on Xvfb).
"""
import atexit
import base64
import email.parser
import email.policy
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import wave
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
ROOT = AURA.parent
sys.path.insert(0, str(AURA))
TMP = Path(tempfile.mkdtemp(prefix="aura-navwin-"))
atexit.register(shutil.rmtree, TMP, True)
os.environ["AURA_BROWSER_DIR"] = str(TMP / "run")
os.environ["AURA_DB"] = str(TMP / "aura.db")
(TMP / "run").mkdir()
FAILS: list[str] = []
LAT: dict[str, list[float]] = {}
SPEC_BEFORE = 2318  # chars of the navegador spec before this work (20/12), as desktop.specs() sends it
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(name: str, ok, detail="") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {str(detail)[:700]}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)
    return bool(ok)


# ------------------------------------------------------------------ WebSocket relay (test transport, see docstring)
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _exact(c, n):
    b = b""
    while len(b) < n:
        x = c.recv(n - len(b))
        if not x:
            raise ConnectionError
        b += x
    return b


class Relay:
    """Each WebSocket the test extension opens = one browser_host.py, spoken to with native-messaging framing."""

    def __init__(self, argv, env):
        self.argv, self.env, self.hosts, self.conns = argv, env, [], 0
        self.s = socket.socket()
        self.s.bind(("127.0.0.1", 0))
        self.s.listen(4)
        self.url = f"ws://127.0.0.1:{self.s.getsockname()[1]}/"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    @staticmethod
    def _send(c, text: bytes, lock):
        n = len(text)
        head = bytes([0x81]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n) if n < 65536
                                else bytes([127]) + struct.pack(">Q", n))
        with lock:
            c.sendall(head + text)

    @staticmethod
    def _recv(c):
        buf, op0 = b"", None
        while True:
            b0, b1 = _exact(c, 2)
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", _exact(c, 2))[0]
            elif n == 127:
                n = struct.unpack(">Q", _exact(c, 8))[0]
            mask = _exact(c, 4) if b1 & 0x80 else b"\0\0\0\0"
            data = bytes(x ^ mask[i & 3] for i, x in enumerate(_exact(c, n))) if n < 4096 else \
                (int.from_bytes(_exact(c, n), "big") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big")
            if op >= 8:
                return op, data
            op0 = op or op0
            buf += data
            if fin:
                return op0, buf

    def _serve(self, c):
        try:
            req = b""
            while b"\r\n\r\n" not in req:
                x = c.recv(4096)
                if not x:
                    return
                req += x
            key = next((ln.split(b":", 1)[1].strip() for ln in req.split(b"\r\n")
                        if ln.lower().startswith(b"sec-websocket-key:")), b"")
            acc = base64.b64encode(hashlib.sha1(key + WS_GUID).digest()).decode()
            c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
        except OSError:
            c.close()
            return
        self.conns += 1
        h = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             env=self.env, creationflags=0x08000000)
        self.hosts.append(h)
        lock = threading.Lock()

        def out():
            try:
                while True:
                    raw = h.stdout.read(4)
                    if len(raw) < 4:
                        break
                    self._send(c, h.stdout.read(struct.unpack("<I", raw)[0]), lock)
            except (OSError, ValueError):
                pass
            try:
                c.close()
            except OSError:
                pass
        threading.Thread(target=out, daemon=True).start()
        try:
            while True:
                op, data = self._recv(c)
                if op == 8:
                    break
                if op == 9:
                    with lock:
                        c.sendall(bytes([0x8A, len(data)]) + data)
                elif op == 1:
                    h.stdin.write(struct.pack("<I", len(data)) + data)
                    h.stdin.flush()
        except (OSError, ConnectionError, ValueError):
            pass
        finally:
            try:
                h.stdin.close()
            except OSError:
                pass

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass
        for h in self.hosts:
            try:
                h.stdin.close()
            except OSError:
                pass
            try:
                h.wait(5)
            except subprocess.TimeoutExpired:
                h.kill()


# ------------------------------------------------------------------ the test site
HEAD = '<!doctype html><html lang="es"><head><meta charset="utf-8"><title>%s</title></head><body style="font-family:sans-serif">'
PAGES = {
    "index.html": HEAD % "Inicio de prueba" + """
<h1>Inicio de prueba</h1>
<p>Parrafo de bienvenida para el resumen.</p>
<h2>Acciones</h2>
<a href="/tabla.html" target="_blank">Ver tabla de precios</a>
<button id="pop" onclick="window.open('/emergente.html','_blank')">Abrir ventana emergente</button>
<button id="al" onclick="alert('Guardado correctamente');res.textContent='alert-hecho'">Mostrar aviso</button>
<button id="cf" onclick="res.textContent=confirm('¿Seguro que quieres borrar?')?'borrado':'conservado'">Borrar borrador</button>
<button id="pr" onclick="res.textContent='apodo:'+prompt('¿Tu apodo?','anon')">Poner apodo</button>
<button id="late" onclick="setTimeout(()=>{const p=document.createElement('p');p.textContent='Resultados listos: 42';document.body.appendChild(p)},1500)">Mostrar resultados</button>
<button id="opensub" onclick="sub.style.display='block'">Abrir suscripción</button>
<a href="/archivo/informe.pdf">Descargar informe</a>
<div id="res" style="position:fixed;top:0;right:0;background:#ffd">res:-</div>
<h2>Planes</h2>
<table><tr><td>Plan Básico</td><td><button onclick="visto.textContent='Viendo Básico'">Ver</button></td></tr>
<tr><td>Plan Pro</td><td><button onclick="visto.textContent='Viendo Pro'">Ver</button></td></tr></table>
<div id="visto">visto:-</div>
<h2>Componentes</h2>
<x-tarjeta></x-tarjeta> <x-cerrado></x-cerrado>
<iframe src="/marco.html" style="width:420px;height:90px"></iframe>
<div id="sub" role="dialog" aria-modal="true" aria-label="Suscripción" style="display:none;position:fixed;top:20%;left:25%;width:50%;background:#fff;border:2px solid #000;padding:20px;z-index:10">
<h2>Suscríbete</h2><button id="subok" onclick="sub.style.display='none';res.textContent='suscrito'">Suscribirme</button>
<button aria-label="Cerrar" onclick="sub.style.display='none'">X</button></div>
<div style="height:2600px"></div><p id="pie">Pie de página: contacto</p><button onclick="scrollTo(0,0)">Volver arriba</button>
<script>
customElements.define('x-tarjeta', class extends HTMLElement { constructor(){ super(); const r=this.attachShadow({mode:'open'});
  r.innerHTML='<button>Me gusta</button> <span>likes: 0</span>'; let k=0; r.querySelector('button').onclick=()=>{k++;r.querySelector('span').textContent='likes: '+k}; }});
customElements.define('x-cerrado', class extends HTMLElement { constructor(){ super(); const r=this.attachShadow({mode:'closed'});
  r.innerHTML='<button>Seguir</button>'; const b=r.querySelector('button'); b.onclick=()=>{b.textContent='Siguiendo'}; }});
</script></body></html>""",
    "marco.html": HEAD % "Marco" + """<label>Comentario del marco <input id="c"></label>
<button onclick="o.textContent='guardado: '+c.value">Guardar marco</button> <span id="o">marco:-</span></body></html>""",
    "tabla.html": HEAD % "Precios de prueba" + """<h1>Precios</h1><table><thead><tr><th>Plan</th><th>Precio</th><th>Usuarios</th></tr></thead><tbody>
<tr><td>Básico</td><td>9 $</td><td>1</td></tr><tr><td>Pro</td><td>29 $</td><td>10</td></tr>"""
    + "".join(f"<tr><td>Relleno {i}</td><td>{i} $</td><td>{i}</td></tr>" for i in range(60))
    + """<tr><td>Empresa</td><td>99 $</td><td>100</td></tr></tbody></table></body></html>""",
    "emergente.html": HEAD % "Ventana emergente" + "<h1>Ventana emergente</h1></body></html>",
    "usuario.html": HEAD % "Pestaña del usuario" + "<h1>Lo que él estaba mirando</h1></body></html>",
    "form.html": HEAD % "Solicitud de prueba" + """<h1>Solicitud</h1>
<form id="f" action="/enviar" method="post" enctype="multipart/form-data">
<label>Nombre <input name="nombre" required></label><br>
<div>Correo electrónico</div><input type="email" name="correo"><br>
<label for="pais">País</label> <select id="pais" name="pais"><option value="">Elige</option><option value="co">Colombia</option><option value="mx">México</option></select><br>
<fieldset><legend>Plan</legend><label><input type="radio" name="plan" value="basico"> Básico</label>
<label><input type="radio" name="plan" value="pro"> Pro</label></fieldset>
<label><input type="checkbox" name="boletin"> Quiero el boletín</label><br>
<label>Fecha de inicio <input type="date" name="fecha"></label><br>
<label>Mensaje <textarea name="mensaje"></textarea></label><br>
<label>Adjunto <input type="file" name="adjunto"></label><br>
<label>Buscar ciudad <input id="rx" name="ciudad"></label> <span id="rxout">rx:-</span><br>
<button type="submit">Enviar solicitud</button></form>
<script>{const rx=document.getElementById('rx'),d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');let tracked='';
 Object.defineProperty(rx,'value',{get(){return d.get.call(this)},set(v){tracked=''+v;d.set.call(this,v)},configurable:true});
 rx.addEventListener('input',()=>{const v=d.get.call(rx);if(v!==tracked){tracked=v;document.getElementById('rxout').textContent='rx:'+v}});}</script>
</body></html>""",
    "login.html": HEAD % "Entrar de prueba" + """<h1>Entrar</h1><form onsubmit="event.preventDefault();o.textContent='entró'">
<label>Usuario <input name="u" autocomplete="username"></label> <label>Contraseña <input type="password" name="p"></label>
<button type="submit">Entrar</button></form><div id="o">-</div></body></html>""",
    "drop.html": HEAD % "Soltar de prueba" + """<h1>Subir por arrastre</h1>
<div id="dz" style="width:300px;height:120px;border:2px dashed #888">Suelta aquí tu archivo</div><div id="o">nada</div>
<script>dz.addEventListener('dragover',e=>e.preventDefault());dz.addEventListener('drop',async e=>{e.preventDefault();
const f=e.dataTransfer.files[0];o.textContent='recibido: '+f.name+' '+f.size+' '+(await f.text()).slice(0,20)});</script></body></html>""",
    "video.html": HEAD % "Video de prueba" + """<h1>Video</h1><video id="v" muted loop playsinline autoplay width="320" height="180" src="/tono.wav"></video></body></html>""",
}
RECEIVED: list[dict] = []


def silent_wav(secs=60, rate=8000) -> bytes:
    import io
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(rate)
        w.writeframes(bytes([128]) * (secs * rate))  # silence
    return b.getvalue()


WAV = silent_wav()
PDF = b"%PDF-1.4\n% informe de prueba\n" + b"x" * 4000 + b"\n%%EOF\n"


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, body: bytes, ctype: str, code=200, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path.lstrip("/") or "index.html"
        if path in PAGES:
            return self.reply(PAGES[path].encode("utf-8"), "text/html; charset=utf-8")
        if path == "archivo/informe.pdf":
            return self.reply(PDF, "application/pdf", extra={"Content-Disposition": 'attachment; filename="informe.pdf"'})
        if path == "tono.wav":
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                a, _, b = rng[6:].partition("-")
                a, b = int(a or 0), int(b) if b else len(WAV) - 1
                body = WAV[a:b + 1]
                return self.reply(body, "audio/wav", 206, {"Accept-Ranges": "bytes",
                                                           "Content-Range": f"bytes {a}-{b}/{len(WAV)}"})
            return self.reply(WAV, "audio/wav", extra={"Accept-Ranges": "bytes"})
        return self.reply(b"no", "text/plain", 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        ctype = self.headers.get("Content-Type") or ""
        got: dict = {}
        if ctype.startswith("multipart/"):
            msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(
                b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body)
            for part in msg.iter_parts():
                nm = part.get_param("name", header="content-disposition")
                fn = part.get_filename()
                data = part.get_payload(decode=True) or b""
                got[nm] = {"filename": fn, "data": data} if fn is not None else data.decode("utf-8", "replace")
        else:
            got = {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}
        RECEIVED.append(got)
        nombre = got.get("nombre") if isinstance(got.get("nombre"), str) else "?"
        self.reply((HEAD % "Recibido" + f"<h1>Solicitud recibida</h1><p>Gracias, {nombre}</p></body></html>").encode("utf-8"),
                   "text/html; charset=utf-8")


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):  # the browser drops connections: normal
        pass


# ------------------------------------------------------------------ the test browser
def edge_exe() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        p = Path(base or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if base and p.is_file():
            return str(p)
    return None


def own_processes(marker: str) -> list[int]:
    """PIDs of browser processes whose command line holds our temp profile (never anyone else's)."""
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -like '*" +
          marker.replace("'", "''") + "*' } | ForEach-Object { $_.ProcessId }")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                         text=True, timeout=60, creationflags=0x08000000).stdout
    return [int(x) for x in out.split() if x.strip().isdigit()]


class Browser:
    def __init__(self, ext: Path, headed: bool):
        self.prof = TMP / "edge-profile"
        self.dl = TMP / "descargas"
        self.dl.mkdir()
        (self.prof / "Default").mkdir(parents=True)
        (self.prof / "Default" / "Preferences").write_text(json.dumps({
            "download": {"default_directory": str(self.dl), "prompt_for_download": False, "directory_upgrade": True},
            "savefile": {"default_directory": str(self.dl)}, "extensions": {"ui": {"developer_mode": True}},
            "browser": {"has_seen_welcome_page": True}}), encoding="utf-8")
        flags = [f"--user-data-dir={self.prof}", f"--load-extension={ext}", "--no-first-run",
                 "--no-default-browser-check", "--mute-audio", "--disable-sync", "--disable-features=msEdgeSidebarV2,"
                 "msHubAppsGenerally,msUndersideButton,DisableLoadExtensionCommandLineSwitch",
                 "--autoplay-policy=no-user-gesture-required", "--window-size=1280,900"]
        flags += ["--window-position=-32000,-32000"] if headed else ["--headless=new"]
        self.p = subprocess.Popen([edge_exe(), *flags, "about:blank"], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, creationflags=0x08000000)

    def close(self) -> list[int]:
        subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], capture_output=True,
                       creationflags=0x08000000)
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            pass
        left = []
        for _ in range(10):
            left = own_processes(str(self.prof))
            if not left:
                break
            for pid in left:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               creationflags=0x08000000)
            time.sleep(0.5)
        return left


# ------------------------------------------------------------------ helpers
ab = None
PORT = 0


def nav(**a) -> dict:
    t0 = time.perf_counter()
    r = ab.navegador(a)
    LAT.setdefault(a.get("accion"), []).append((time.perf_counter() - t0) * 1000)
    return r


def ok(**a) -> str:
    r = nav(**a)
    if not r.get("ok"):
        raise AssertionError(f"{a} -> {r.get('text')}")
    return r["text"]


def n_of(text: str, label: str, role: str | None = None) -> str:
    for ln in text.splitlines():
        m = re.match(r'(\d+) ([\w:]+) "' + re.escape(label) + '"', ln)
        if m and (role is None or m.group(2).split(":")[0] == role):
            return m.group(1)
    raise AssertionError(f"{label!r} not in:\n{text}")


def url(p: str) -> str:
    return f"http://127.0.0.1:{PORT}/{p}"


def tab_of(text: str) -> str:
    m = re.search(r"tab (\S+:\d+)", text)
    if not m:
        raise AssertionError(f"no tab id in: {text}")
    return m.group(1)


def step(name: str):
    """Decorator: a named step; an exception is one FAIL, the next steps still run."""
    def deco(fn):
        STEPS.append((name, fn))
        return fn
    return deco


STEPS: list = []
S: dict = {}  # shared between steps


# ------------------------------------------------------------------ the steps (in order)
@step("pestañas y abrir sin tocar la pestaña del usuario")
def s_tabs():
    r = ok(accion="abrir", url=url("usuario.html"), nueva="si")
    S["user_tab"] = tab_of(r)
    tabs = ok(accion="pestanas")
    check("pestanas: lista la pestaña con su navegador", re.search(r"(?m)^edge:\d+ .*Pestaña del usuario", tabs), tabs)
    r = ok(accion="abrir", url=url("index.html"))  # same site, another page: a NEW tab, his stays as it was
    S["home"] = tab_of(r)
    check("abrir: pestaña nueva (no reutiliza la del usuario)", "Abrí una pestaña nueva" in r and S["home"] != S["user_tab"], r)
    check("abrir: responde cuando la página está lista", "lista en" in r, r)
    tabs = ok(accion="pestanas")
    check("la pestaña del usuario sigue en su página", re.search(r"(?m)^" + re.escape(S["user_tab"]) + r" .*usuario\.html", tabs), tabs)


@step("leer estructurado, compacto y con números estables")
def s_read():
    d = ok(accion="leer", tab=S["home"])
    S["d"] = d
    check("leer: títulos marcados (# / ##)", "# Inicio de prueba" in d and "## Acciones" in d, d)
    check("leer: controles numerados con su nombre", '"Mostrar aviso"' in d and '"Ver tabla de precios"' in d, d)
    check("leer: tabla en filas «a | b»", "Plan Básico | Ver" in d or "Plan Pro | Ver" in d, d)
    check("leer: dos controles con el mismo nombre dicen su fila", re.search(r'(?m)^\d+ button "Ver" \(en: Plan Pro\)', d), d)
    check("leer: compacto (< 4000 caracteres)", len(d) < 4000, len(d))
    check("leer: avisa de lo que queda fuera de pantalla", "fuera de pantalla" in d, d)
    d2 = ok(accion="leer")
    check("números estables entre lecturas", n_of(d, "Mostrar aviso") == n_of(d2, "Mostrar aviso"), (d, d2))
    check("shadow DOM abierto y cerrado leídos", '"Me gusta"' in d2 and '"Seguir"' in d2, d2)


@step("enlace que abre pestaña nueva y tabla larga")
def s_newtab():
    r = ok(accion="pulsar", en="Ver tabla de precios")
    check("pulsar en=: enlace a pestaña nueva, con su id", "pestaña nueva tab edge:" in r, r)
    t = re.search(r"pestaña nueva tab (\S+)", r).group(1) if "pestaña nueva tab" in r else None
    if not t:
        return
    d = ok(accion="leer", tab=t)
    check("la pestaña nueva es la tabla", "Precios" in d and "Plan | Precio | Usuarios" in d, d)
    f = ok(accion="leer", tab=t, en="Empresa")
    check("leer en=: encuentra una fila fuera de pantalla con su cabecera", "Empresa | 99 $ | 100" in f and "tabla: Plan | Precio | Usuarios" in f, f)
    ok(accion="cerrar_pestana", tab=t)
    check("cerrar_pestana: ya no está", t.split(":")[1] not in ok(accion="pestanas"))
    ok(accion="ir_pestana", tab=S["home"])


@step("ventana emergente (window.open sin gesto real)")
def s_popup():
    before = ok(accion="pestanas").count("\n")
    r = ok(accion="pulsar", en="Abrir ventana emergente", tab=S["home"])
    check("window.open bloqueado → abierto como pestaña y dicho", "ventana emergente" in r and "pestaña nueva tab" in r, r)
    tabs = ok(accion="pestanas")
    m = re.search(r"(?m)^(edge:\d+) .*Ventana emergente", tabs)
    check("la emergente existe de verdad", m and tabs.count("\n") == before + 1, tabs)
    if m:
        ok(accion="cerrar_pestana", tab=m.group(1))
    ok(accion="ir_pestana", tab=S["home"])


@step("avisos nativos: alert, confirm, prompt")
def s_dialogs():
    r = ok(accion="pulsar", en="Mostrar aviso", tab=S["home"])
    check("alert: dicho y aceptado", "avisó «Guardado correctamente»" in r, r)
    check("alert: la página siguió", "alert-hecho" in ok(accion="leer", en="alert-hecho"))
    r = ok(accion="pulsar", en="Borrar borrador")
    check("confirm sin dialogo: Cancelar (seguro) y cómo aceptar", "respondí Cancelar" in r and "dialogo=aceptar" in r, r)
    check("confirm: la página conservó", "conservado" in ok(accion="leer", en="conservado"))
    r = ok(accion="pulsar", en="Borrar borrador", dialogo="aceptar")
    check("confirm dialogo=aceptar: Aceptar", "respondí Aceptar" in r, r)
    check("confirm: borrado", "borrado" in ok(accion="leer", en="borrado"))
    r = ok(accion="pulsar", en="Poner apodo", dialogo="Pepe")
    check("prompt dialogo=texto: respondido", "respondí «Pepe»" in r, r)
    check("prompt: la página recibió el texto", "apodo:Pepe" in ok(accion="leer", en="apodo:Pepe"))


@step("clic por texto: ambigüedad, shadow DOM, iframe")
def s_click_text():
    r = nav(accion="pulsar", en="Ver", tab=S["home"])
    check("en ambiguo: no adivina, lista candidatos con contexto", not r["ok"] and "coincide con 2" in r["text"]
          and "Plan Pro" in r["text"], r)
    m = re.search(r'(?m)^(\d+) button "Ver" \(en: Plan Pro', r["text"])
    if check("en ambiguo: da el n de cada uno", m, r):
        r2 = ok(accion="pulsar", n=m.group(1))
        check("pulsar n del candidato: el correcto", "Viendo Pro" in r2 or "Viendo Pro" in ok(accion="leer", en="Viendo"), r2)
    r = ok(accion="pulsar", en="Me gusta")
    check("shadow DOM abierto: clic y «ahora:»", "likes: 1" in r or "likes: 1" in ok(accion="leer", en="likes"), r)
    r = ok(accion="pulsar", en="Seguir")
    check("shadow DOM cerrado: clic", "Siguiendo" in ok(accion="leer", en="Siguiendo"), r)
    r = ok(accion="escribir", en="Comentario del marco", texto="hola marco")
    check("iframe del mismo sitio: escribir por etiqueta", "escrito en" in r, r)
    ok(accion="pulsar", en="Guardar marco")
    check("iframe: el botón del marco hizo su trabajo", "guardado: hola marco" in ok(accion="leer", en="guardado:"))


@step("esperar a que aparezca algo y desplazar hasta un elemento")
def s_wait_scroll():
    ok(accion="pulsar", en="Mostrar resultados", tab=S["home"])
    t0 = time.perf_counter()
    r = ok(accion="leer", en="Resultados listos")
    el = time.perf_counter() - t0
    check(f"leer en=: esperó a que apareciera ({el:.1f} s)", "Resultados listos: 42" in r and 0.3 < el < 9, r)
    r = ok(accion="leer", en="no existe nada así")
    check("leer en=: lo que no aparece se dice", "no aparece" in r, r)
    r = ok(accion="desplazar", en="Pie de página")
    check("desplazar en=: a la vista", "a la vista" in r, r)
    check("desplazar: ahora sí se lee", "Pie de página: contacto" in ok(accion="leer"))
    ok(accion="desplazar", dir="inicio")


@step("diálogo de la página (modal)")
def s_modal():
    r = ok(accion="pulsar", en="Abrir suscripción", tab=S["home"])
    check("pulsar: dice que se abrió el diálogo y su título", "dialogo abierto «Suscripción»" in r, r)
    d = ok(accion="leer")
    check("leer: diálogo primero, fondo inerte", "DIALOGO abierto: Suscripción" in d and "FONDO inerte" in d, d)
    old = n_of(S["d"], "Mostrar aviso")
    r = nav(accion="pulsar", n=old)
    check("el fondo no se pulsa (dice los botones del diálogo)", not r["ok"] and "tapado" in r["text"] and "Suscribirme" in r["text"], r)
    r = ok(accion="pulsar", en="Suscribirme")
    check("botón del diálogo por texto", "suscrito" in r or "suscrito" in ok(accion="leer", en="suscrito"), r)


@step("formulario: rellenar varios campos, subir archivo, enviar y comprobar en el servidor")
def s_form():
    r = ok(accion="abrir", url=url("form.html"), nueva="si")
    S["form"] = tab_of(r)
    d = ok(accion="leer")
    check("leer: etiquetas de campos (también sin <label>)", '"Correo electrónico"' in d and 'input:email' in d
          and '"Fecha de inicio"' in d and "[req]" in d and 'file "Adjunto"' in d, d)
    r = ok(accion="rellenar", campos={"Nombre": "Ana Pérez", "Correo electrónico": "ana@example.com", "País": "México",
                                      "Plan": "Pro", "Quiero el boletín": True, "Fecha de inicio": "2026-12-24",
                                      "Mensaje": "Hola Aura"})
    check("rellenar: 7 campos verificados", r.count("✓") == 7 and "✗" not in r, r)
    check("rellenar: lo leído confirma", '="Ana Pérez"' in ok(accion="leer") and "[x]" in ok(accion="leer"))
    note = TMP / "nota.txt"
    note.write_bytes("nota de prueba ñ\n".encode("utf-8") * 50)
    r = ok(accion="subir", en="Adjunto", archivo=str(note))
    check("subir: adjuntado y verificado en el campo", "adjunté «nota.txt»" in r, r)
    r = ok(accion="escribir", en="Buscar ciudad", texto="Bogotá")
    check("escribir en= en un campo controlado (React)", "rx:Bogotá" in ok(accion="leer", en="rx:"), r)
    r = ok(accion="pulsar", en="Enviar solicitud")
    check("enviar: navegó a la respuesta", "navegó" in r and "Recibido" in r, r)
    got = RECEIVED[-1] if RECEIVED else {}
    check("servidor: recibió los campos", got.get("nombre") == "Ana Pérez" and got.get("correo") == "ana@example.com"
          and got.get("pais") == "mx" and got.get("plan") == "pro" and got.get("boletin") == "on"
          and got.get("fecha") == "2026-12-24" and got.get("mensaje") == "Hola Aura" and got.get("ciudad") == "Bogotá", got)
    adj = got.get("adjunto") or {}
    check("servidor: el archivo subido llegó entero", isinstance(adj, dict) and adj.get("filename") == "nota.txt"
          and adj.get("data") == note.read_bytes(), {k: (v if k != "adjunto" else str(v)[:80]) for k, v in got.items()})


@step("formulario: enviar en la misma llamada, validación y campos que no existen")
def s_form_submit():
    n0 = len(RECEIVED)
    ok(accion="abrir", url=url("form.html"), nueva="no", tab=S["form"])
    r = nav(accion="rellenar", campos={"Correo electrónico": "x@example.com"}, enter="si")
    check("enviar con un obligatorio vacío: no se envía y dice cuál", not r["ok"] and "no se envió" in r["text"]
          and "Nombre" in r["text"], r)
    check("…y el servidor no recibió nada", len(RECEIVED) == n0)
    r = nav(accion="rellenar", campos={"Teléfono": "123"})
    check("campo que no existe: ✗ y falla", not r["ok"] and "✗ «Teléfono»" in r["text"], r)
    r = ok(accion="rellenar", campos="Nombre=Luis; Plan: Básico; País=Colombia", enter="si")
    check("rellenar enter=si: envió y navegó en una sola llamada", "pulsé" in r and "navegó" in r, r)
    got = RECEIVED[-1] if len(RECEIVED) > n0 else {}
    check("servidor: segundo envío correcto", got.get("nombre") == "Luis" and got.get("plan") == "basico"
          and got.get("pais") == "co", got)


@step("datos sensibles: el permiso depende del DOM, nunca se salta")
def s_sensitive():
    ok(accion="abrir", url=url("login.html"), nueva="no", tab=S["form"])
    r = nav(accion="escribir", en="Contraseña", texto="secreto")
    check("escribir en= en una contraseña: rechazado con su n", not r["ok"] and "sensible" in r["text"]
          and re.search(r'(?m)^\d+ input:password "Contraseña" \[pw\]', r["text"]), r)
    pw = re.search(r'(?m)^(\d+) input:password "Contraseña"', r["text"]).group(1) if not r["ok"] else "0"
    check("categoría de escribir n=<contraseña>: credenciales",
          ab.categoria({"accion": "escribir", "n": pw, "texto": "x"}) == "credenciales")
    r = ok(accion="escribir", n=pw, texto="secreto")
    check("escribir n= (ya conocido, con permiso): escrito, sin eco del secreto", "escrito en" in r and "secreto" not in r, r)
    r = nav(accion="pulsar", en="Entrar")
    check("pulsar en= el envío de un login: rechazado con su n", not r["ok"] and "[login]" in r["text"], r)
    b = re.search(r'(?m)^(\d+) button "Entrar"', r["text"])
    check("categoría de pulsar n=<Entrar>: credenciales",
          b and ab.categoria({"accion": "pulsar", "n": b.group(1)}) == "credenciales")
    r = nav(accion="rellenar", campos={"Contraseña": "x"})
    check("rellenar nunca escribe contraseñas", not r["ok"] and "sensible" in r["text"], r)
    c = ab.categoria
    check("categorías nuevas: subir=enviar, rellenar=escribir / enviar",
          c({"accion": "subir"}) == "enviar" and c({"accion": "rellenar"}) == "escribir"
          and c({"accion": "rellenar", "enter": "si"}) == "enviar")


@step("números de otra página: rechazados")
def s_stale():
    d = ok(accion="leer", tab=S["home"])
    n = n_of(d, "Mostrar aviso")
    ok(accion="abrir", url=url("index.html?otra=1"), nueva="no", tab=S["home"])
    r = nav(accion="pulsar", n=n, tab=S["home"])
    check("pulsar con un n de antes de navegar: rechazado", not r["ok"] and "la página es otra" in r["text"], r)
    n2 = n_of(ok(accion="leer", tab=S["home"]), "Mostrar aviso")
    check("…y tras leer, el mismo control funciona", "avisó" in ok(accion="pulsar", n=n2, tab=S["home"]))


@step("subir arrastrando a una zona sin campo")
def s_drop():
    ok(accion="abrir", url=url("drop.html"), nueva="no", tab=S["form"])
    note = TMP / "nota.txt"
    r = ok(accion="subir", en="Suelta aquí tu archivo", archivo=str(note))
    check("subir: soltado y la página reaccionó", "solté «nota.txt»" in r, r)
    check("la página recibió el archivo", f"recibido: nota.txt {note.stat().st_size} nota de prueba" in ok(accion="leer"))
    r = nav(accion="subir", en="Suelta aquí tu archivo", archivo=str(TMP / "no-existe.txt"))
    check("subir un archivo que no existe: falla claro", not r["ok"] and "no existe" in r["text"], r)


@step("descargas a la carpeta de descargas, comprobadas en disco")
def s_download():
    dl = S["browser"].dl
    r = ok(accion="pulsar", en="Descargar informe", tab=S["home"])
    m = re.search(r"ruta (.+?\.pdf)", r)
    check("pulsar en un enlace de descarga: esperó y dio la ruta", "descargado:" in r and m, r)
    if m:
        f = Path(m.group(1))
        check("el archivo está en la carpeta de descargas y es el PDF", f.parent.resolve() == dl.resolve()
              and f.read_bytes() == PDF, (f, list(dl.iterdir())))
    r = ok(accion="descargar", url=url("archivo/informe.pdf"), nombre="copia")
    m = re.search(r"ruta (.+)$", r)
    check("descargar url= nombre=: guardado y verificado", m and Path(m.group(1).strip()).name.startswith("copia")
          and Path(m.group(1).strip()).read_bytes() == PDF, r)


@step("vídeo: estado y controles verificados; pantalla completa honesta")
def s_media():
    r = ok(accion="abrir", url=url("video.html"), nueva="si")
    t = tab_of(r)
    time.sleep(0.6)
    st = ok(accion="media", op="estado")
    check("media estado", re.search(r"vídeo: (sonando|cargando|en pausa) \d+:\d\d/1:00", st) and "silenciado" in st, st)
    check("pause verificado", "en pausa" in ok(accion="media", op="pause"))
    check("pause idempotente", "ya estaba en pausa" in ok(accion="media", op="pause"))
    check("seek", "0:30" in ok(accion="media", op="seek", valor="30"))
    check("play verificado (sonando de verdad)", re.search(r"reproduciendo → vídeo: (sonando|cargando)", ok(accion="media", op="play")))
    check("play idempotente", "ya estaba sonando" in ok(accion="media", op="play"))
    check("volumen", "volumen 40%" in ok(accion="media", op="volumen", valor="40"))
    check("silencio", "silenciado" in ok(accion="media", op="silencio"))
    fake = types.SimpleNamespace(calls=[], pantalla_completa_video=lambda a: (
        fake.calls.append(a), {"ok": False, "text": "prueba: sin tecla real"})[1])
    sys.modules["desktop"] = fake  # never a real key on his desktop from a test
    try:
        r = nav(accion="media", op="pantalla_completa")
    finally:
        sys.modules.pop("desktop", None)
    st = ok(accion="media", op="estado")
    check("pantalla completa sin gesto real: no la da por hecha", (not r["ok"] and "pantalla completa" not in st)
          or (r["ok"] and "pantalla completa" in st), (r, st))
    ok(accion="cerrar_pestana", tab=t)


@step("spec compacta")
def s_spec():
    import desktop_comun as dc

    class D:
        TOOLS, TOOL_CLASS, THREAD_SAFE, EXTRA = {}, {}, set(), {}
        P = staticmethod(dc.P)
    saved = ab.available
    ab.available = lambda fresh=False: True
    real_start = threading.Thread.start
    threading.Thread.start = lambda self: None  # no watcher thread from register() here
    try:
        ab.register(D)
    finally:
        threading.Thread.start = real_start
        ab.available = saved
    fn, desc, params = D.TOOLS["navegador"]
    spec = json.dumps({"type": "function", "function": {"name": "navegador", "description": desc, "parameters": params}},
                      ensure_ascii=False, separators=(",", ":"))
    print(f"  navegador spec: {len(spec)} chars ~ {len(spec) / 3.5:.0f} tokens (antes {SPEC_BEFORE})")
    check(f"spec no más grande que antes ({len(spec)} <= {SPEC_BEFORE})", len(spec) <= SPEC_BEFORE)
    for k in ("en", "campos", "archivo", "dialogo"):
        check(f"spec: parámetro {k}", k in params["properties"])


def main() -> int:
    global ab, PORT
    if sys.platform != "win32":
        print("SKIP: navegador de Windows (esto no es Windows; el de Linux: test_browser_bridge.py) ok")
        return 0
    if not edge_exe():
        print("SKIP: Microsoft Edge no está instalado ok")
        return 0
    srv = Server(("127.0.0.1", 0), Site)
    PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    relay = Relay([str(py if py.exists() else sys.executable), "-E", "-s", str(AURA / "browser_host.py"),
                   "chrome-extension://prueba/"], {**os.environ})
    import browser_build
    ext = browser_build.build(TMP / "dist", relay=relay.url)["chromium"]
    br = Browser(ext, bool(os.environ.get("AURA_TEST_HEADED")))
    S["browser"] = br
    left = []
    try:
        import aura_browser
        ab = aura_browser
        t0 = time.monotonic()
        while time.monotonic() - t0 < 40 and not ab.hosts(fresh=True):
            time.sleep(0.3)
        hs = ab.hosts(fresh=True)
        if not check(f"Edge de prueba conectado en {time.monotonic() - t0:.1f} s", hs and hs[0]["browser"] == "edge", hs):
            return 1
        check("versión de la extensión = la del disco", ab.call("ping", sock=hs[0]["sock"]).get("data", {}).get("v")
              == ab.disk_version())
        for name, fn in STEPS:
            print(f"-- {name}", flush=True)
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name}: {type(exc).__name__}: {str(exc)[:400]}", False)
    finally:
        left = br.close()
        relay.close()
        srv.shutdown()
    check("el navegador de prueba se cerró del todo", not left, left)
    print(f"  conexiones de la extensión durante la prueba: {relay.conns} (1 = nunca se reconectó)")
    print("\nLATENCIA ms (mín / mediana / máx, n):")
    for k, v in sorted(LAT.items()):
        v = sorted(v)
        print(f"  {k:16s} {v[0]:7.1f} {v[len(v) // 2]:7.1f} {v[-1]:7.1f}  n={len(v)}")
    print(f"FAILS: {len(FAILS)}" + (f" {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
