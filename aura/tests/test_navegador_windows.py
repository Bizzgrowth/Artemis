"""The browser bridge end to end on Windows, with a REAL browser: a test-owned Microsoft Edge (throwaway profile in a
temp folder, headless, muted) with Artemis's extension loaded unpacked, a local test site, and every capability driven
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
import email.parser
import email.policy
import http.server
import json
import os
import re
import shutil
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
sys.path.insert(0, str(AURA / "banco"))
from relevo import Relay  # noqa: E402  (shared with the benchmark: banco/entorno.py)


# ------------------------------------------------------------------ the test site
# shows what the fields hold, reversed (so a value echoed by Artemis's own replies is never mistaken for the page's)
SHOW = ("<div id=out>VE:-</div><script>const f=()=>{document.getElementById('out').textContent='VE:'+[...document"
        ".querySelectorAll('input,select')].map(e=>e.name+'='+e.value.split('').reverse().join('')).join('|')};"
        "document.addEventListener('input',f);document.addEventListener('change',f)</script>")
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
<button id="late" onclick="setTimeout(()=>{const p=document.createElement('p');p.textContent='Resultados listos: 42';document.body.appendChild(p)},2600)">Mostrar resultados</button>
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
    "filas.html": HEAD % "Proyectos de prueba" + """<h1>Proyectos</h1><table>"""
    + "".join(f"<tr><td><input type=checkbox aria-label='Seleccionar fila' onchange=\"marcado.textContent='marcado: '+[...document.querySelectorAll('input:checked')].map(x=>x.closest('tr').cells[1].textContent).join(',')\"></td>"
              f"<td>Proyecto {c}</td><td><button onclick=\"acc.textContent='acciones {c}'\">Más acciones</button></td></tr>" for c in "ABCDE")
    + """</table><div id="marcado">marcado: -</div><div id="acc">acc: -</div><table><tr tabindex="0"><td>Servicio de Cuentas</td><td>Tu código de un solo uso
para entrar en la cuenta que pediste hace un momento; no lo compartas con nadie, ni con nosotros</td><td>23:09</td></tr></table>
<ul><li><button>Inicio</button></li><li><button>Ayuda</button></li></ul></body></html>""",
    "secretos.html": HEAD % "Secretos de prueba" + """<h1>Datos</h1>
<label>Número de tarjeta <input name="cardnumber" value="4242424242424242"></label>
<label>Código recibido <input name="otp" autocomplete="one-time-code" value="551177"></label>
<label>Clave <input type="password" name="clave" value="Clave-ñ-1!"></label>
<label>Ciudad <input name="ciudad" value="Medellín"></label></body></html>""",
    "tarde.html": HEAD % "Tarde de prueba" + """<button onclick="setTimeout(()=>{d.textContent='página tres'},700)">Página 3</button>
<button>Nada</button><div id="d">página uno</div></body></html>""",
    "codigo.html": HEAD % "Código de prueba" + "".join(f"<input maxlength=1 size=1 aria-label='caja {i}'>" for i in range(1, 7))
    + """<div id="o">COD:-</div><script>const b=[...document.querySelectorAll('input')];b.forEach((e,i)=>e.addEventListener('input',
()=>{if(e.value&&b[i+1])b[i+1].focus();o.textContent='COD:'+b.map(x=>x.value||'_').join('')}))</script></body></html>""",
    "vlogin.html": HEAD % "Entrar bóveda" + """<form onsubmit="event.preventDefault()"><input name="busca" type="search" placeholder="Buscar">
<input name="u" type="email"><input name="p" type="password"><button>Entrar</button></form>
<div style="opacity:0"><input name="trampa" autocomplete="cc-number"></div>
<input name="lejos" autocomplete="username" style="position:absolute;left:-5000px">""" + SHOW + "</body></html>",
    "vpago.html": HEAD % "Pagar de prueba" + """<h1>Pagar</h1><iframe id="mp" style="width:640px;height:260px"></iframe>
<div id="eco">eco:-</div><script>mp.src='http://localhost:'+location.port+'/vmarco.html';
addEventListener('message',e=>{if(e.origin.startsWith('http://localhost:'))eco.textContent='eco:'+e.data})</script></body></html>""",
    "vmarco.html": HEAD % "Marco de pago" + """<input name="cardnumber" id="n" placeholder="Número de tarjeta" maxlength="19">
<input name="exp" placeholder="MM / AA"><input name="cvc" type="password"><input name="nombre" aria-label="Nombre en la tarjeta">
<script>n.addEventListener('input',()=>{const d=n.value.replace(/\\D/g,'').slice(0,16);n.value=d.replace(/(.{4})(?=.)/g,'$1 ')});
const f=()=>parent.postMessage([...document.querySelectorAll('input')].map(e=>e.name+'='+e.value.split('').reverse().join('')).join('|'),'*');
document.addEventListener('input',f);document.addEventListener('change',f)</script></body></html>""",
    "vpago2.html": HEAD % "Pagar dos" + """<form onsubmit="event.preventDefault()"><input name="num" autocomplete="cc-number">
<select name="mm" autocomplete="cc-exp-month"><option value="">Mes</option><option value="1">01</option><option value="7">07</option></select>
<select name="aa" autocomplete="cc-exp-year"><option>2028</option><option>2029</option></select>
<input name="codigo" autocomplete="cc-csc" oninput="this.value=this.value.slice(0,2)"><button>Pagar</button></form>""" + SHOW + "</body></html>",
    "destino.html": HEAD % "Destino de prueba" + "<h1>Destino</h1></body></html>",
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
        if (self.headers.get("Host") or "").startswith("ir.otro.test"):  # an address of another domain that leads here
            return self.reply(b"", "text/html", 302, {"Location": f"http://www.aura.test:{PORT}/destino.html"})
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
        # as the benchmark's (banco/entorno.py): the extension's process never drops to Idle priority (a busy PC starves
        # it for tens of seconds), and the throwaway profile never signs into the PC's work account by itself
        flags = [f"--user-data-dir={self.prof}", f"--load-extension={ext}", "--no-first-run",
                 "--no-default-browser-check", "--mute-audio", "--disable-sync", "--disable-features=msEdgeSidebarV2,"
                 "msHubAppsGenerally,msUndersideButton,DisableLoadExtensionCommandLineSwitch,msImplicitSignin",
                 "--disable-renderer-backgrounding", "--disable-background-timer-throttling",
                 "--disable-backgrounding-occluded-windows",
                 "--autoplay-policy=no-user-gesture-required", "--window-size=1280,900",
                 "--host-resolver-rules=MAP *.aura.test 127.0.0.1,MAP *.otro.test 127.0.0.1"]  # test hosts, this browser only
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
    check("leer: dos controles con el mismo nombre dicen su fila", re.search(r'(?m)^\d+ button "Ver · Plan Pro"', d), d)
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
    t0 = time.monotonic()  # the new tab may still be loading (no title yet): give it a moment
    while True:
        tabs = ok(accion="pestanas")
        m = re.search(r"(?m)^(edge:\d+) .*Ventana emergente", tabs)
        if m or time.monotonic() - t0 > 5:
            break
        time.sleep(0.2)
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
    m = re.search(r'(?m)^(\d+) button "Ver · Plan Pro"', r["text"])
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
                                      "Mensaje": "Hola Artemis"})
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
          and got.get("fecha") == "2026-12-24" and got.get("mensaje") == "Hola Artemis" and got.get("ciudad") == "Bogotá", got)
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
    # vista=no: every action already answers with the new page and its numbers (those are valid); here she never saw it
    ok(accion="abrir", url=url("index.html?otra=1"), nueva="no", tab=S["home"], vista="no")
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
    # the test video is muted: not «sonando» but «reproduciendo sin sonido» (extension 1.5)
    check("media estado", re.search(r"vídeo: (sonando|reproduciendo sin sonido|cargando|en pausa) \d+:\d\d/1:00", st) and "silenciado" in st, st)
    check("pause verificado", "en pausa" in ok(accion="media", op="pause"))
    check("pause idempotente", "ya estaba en pausa" in ok(accion="media", op="pause"))
    check("seek", "0:30" in ok(accion="media", op="seek", valor="30"))
    r = ok(accion="media", op="play")
    check("play verificado (en marcha de verdad)", re.search(r"reproduciendo → vídeo: (sonando|reproduciendo sin sonido|cargando)", r), r)
    r = ok(accion="media", op="play")
    check("play idempotente", "ya estaba sonando" in r or "ya estaba en marcha" in r, r)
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


def num_tab(t: str) -> int:
    return int(t.split(":")[-1])


@step("filas: cada control repetido lleva su fila; la fila de un correo conserva su hora")
def s_rows():
    S["t2"] = tab_of(ok(accion="abrir", url=url("filas.html"), nueva="si"))
    d = ok(accion="leer")
    boxes = re.findall(r'(?m)^(\d+) checkbox "Seleccionar fila · Proyecto ([A-E])', d)
    check("leer: las 5 casillas, cada una con su fila (antes solo 2)", [b[1] for b in boxes] == list("ABCDE"), d)
    check("leer: botón repetido con su fila", '"Más acciones · Proyecto D"' in d, d)
    check("leer: un botón cuya fila es solo él no repite texto", '"Inicio"' in d and "Inicio · " not in d, d)
    check("leer: la fila larga de un correo conserva su hora", re.search(r'(?m)^\d+ row "Servicio de Cuentas .* … .*23:09"', d), d)
    if boxes:
        r = ok(accion="pulsar", n=dict((b[1], b[0]) for b in boxes)["C"])
        check("pulsar la casilla de la fila C marca esa fila", "marcado: Proyecto C" in ok(accion="leer", en="marcado:"), r)
    r = ok(accion="pulsar", en="Más acciones · Proyecto D")
    check("pulsar en= con el nombre copiado de leer: esa fila", "acciones D" in ok(accion="leer", en="acciones D"), r)
    r = nav(accion="pulsar", en="Más acciones")
    check("pulsar en= solo el nombre repetido: ambiguo, con las filas", not r["ok"] and "coincide con 5" in r["text"], r)
    r = nav(accion="pulsar", en="Proyecto B")
    check("pulsar en= el texto de una fila no elige sus botones", "Seleccionar fila" not in r["text"]
          and "Más acciones" not in r["text"] and "Proyecto B" not in ok(accion="leer", en="marcado:"), r)


@step("leer nunca devuelve contraseñas, códigos ni tarjetas")
def s_secret_values():
    ok(accion="abrir", url=url("secretos.html"), nueva="no", tab=S["t2"])
    d = ok(accion="leer")
    check("leer: los valores secretos salen =(oculto)", d.count("=(oculto)") == 3 and '="Medellín"' in d, d)
    check("leer: ni la tarjeta, ni el código, ni la clave", not any(x in d for x in ("4242424242424242", "551177", "Clave-ñ-1!")), d)
    check("leer: [pw] antes de =(oculto) (Artemis lo lee)", re.search(r'(?m)^\d+ input:password "Clave" \[pw\] =\(oculto\)$', d), d)
    pw = int(n_of(d, "Clave"))
    otp = int(n_of(d, "Código recibido"))
    check("Artemis aprende [pw] y [otp] aunque el campo tenga valor", "pw" in ab._facts.get(pw, ("", set()))[1]
          and "otp" in ab._facts.get(otp, ("", set()))[1], (ab._facts.get(pw), ab._facts.get(otp)))


@step("un clic cuyo efecto llega tarde se ve; un código se reparte entre sus casillas")
def s_late_and_code():
    ok(accion="abrir", url=url("tarde.html"), nueva="no", tab=S["t2"])
    r = ok(accion="pulsar", en="Página 3")
    check("pulsar «Página 3» (cambia a los 0,7 s): cambió", "cambió" in r and "sin cambios" not in r, r)
    r = ok(accion="pulsar", en="Nada")
    check("pulsar un botón que no hace nada: sin cambios", "sin cambios" in r, r)
    ok(accion="abrir", url=url("codigo.html"), nueva="no", tab=S["t2"])
    d = ok(accion="leer")
    r = ok(accion="escribir", n=n_of(d, "caja 3"), texto="482 913")
    check("escribir el código entero en una casilla: 6 de 6 desde la primera", "6 de 6" in r and "482913" not in r, r)
    check("la página tiene el código, una cifra por casilla", "COD:482913" in ok(accion="leer", en="COD:"))


@step("bóveda: fill_probe / fill en un login y en una tarjeta dentro de un marco de otro sitio")
def s_vault():
    t = num_tab(S["t2"])
    ok(accion="abrir", url=url("vlogin.html"), nueva="no", tab=S["t2"])
    p = ab.call("fill_probe", {"tab": t}, timeout=8)
    d = p.get("data") or {}
    fr = d.get("frames") or []
    check("fill_probe login: host, seguro, un marco con usuario y clave (ni trampas ni búsqueda)",
          p.get("ok") and d.get("host") == "127.0.0.1" and d.get("secure") is True and len(fr) == 1
          and fr[0]["id"] == 0 and sorted(fr[0]["kinds"]) == ["clave", "usuario"], p)
    vals = {"usuario": "ana@localhost.test", "clave": "Clave-ñ-1!"}
    r = ab.call("fill", {"tab": t, "top": "127.0.0.1", "frames": [{"id": 0, "host": "127.0.0.1", "values": vals}]}, timeout=8)
    check("fill login: hecho, sin devolver valores", r.get("ok") and sorted(r["data"]["done"]) == ["clave", "usuario"]
          and not r["data"]["bad"] and "Clave-ñ-1!" not in json.dumps(r, ensure_ascii=False), r)
    txt = ok(accion="leer")
    check("la página tiene los dos valores (trampas vacías) y leer no muestra la clave",
          "VE:busca=|u=" + vals["usuario"][::-1] + "|p=" + vals["clave"][::-1] + "|trampa=|lejos=" in txt
          and "Clave-ñ-1!" not in txt, txt)
    r = ab.call("fill", {"tab": t, "top": "otro.example", "frames": [{"id": 0, "host": "127.0.0.1", "values": vals}]}, timeout=8)
    check("fill con la pestaña en otro sitio: rechazado", not r.get("ok") and "cambió de sitio" in r.get("error", ""), r)
    r = ab.call("fill", {"tab": t, "top": "127.0.0.1", "frames": [{"id": 0, "host": "otro.example", "values": vals}]}, timeout=8)
    check("fill con el marco en otro sitio: «la página cambió»", not r.get("ok") and "la página cambió" in r.get("error", ""), r)

    ok(accion="abrir", url=url("vpago.html"), nueva="no", tab=S["t2"])
    time.sleep(0.5)
    d = (ab.call("fill_probe", {"tab": t}, timeout=8).get("data") or {})
    fr = d.get("frames") or []
    check("fill_probe pago: solo el marco de localhost, con número, vencimiento (MM / AA), cvv y titular",
          d.get("host") == "127.0.0.1" and len(fr) == 1 and fr[0]["id"] != 0 and fr[0]["host"] == "localhost"
          and fr[0]["secure"] is True and sorted(fr[0]["kinds"]) == ["cvv", "numero", "titular", "vencimiento"], d)
    card = {"numero": "4242424242424242", "vencimiento": "07/29", "cvv": "735", "titular": "ANA P"}
    if fr:
        r = ab.call("fill", {"tab": t, "top": "127.0.0.1", "frames": [{"id": fr[0]["id"], "host": "localhost", "values": card}]}, timeout=8)
        check("fill en el marco de otro sitio: los cuatro, sin eco", r.get("ok") and sorted(r["data"]["done"]) ==
              ["cvv", "numero", "titular", "vencimiento"] and "4242" not in json.dumps(r), r)
        e = ok(accion="leer", en="eco:")
        check("el marco recibió los valores (número con su formato)", "eco:cardnumber=" + "4242 4242 4242 4242"[::-1]
              + "|exp=" + "07/29"[::-1] + "|cvc=" + "735"[::-1] + "|nombre=" + "ANA P"[::-1] in e, e)

    ok(accion="abrir", url=url("vpago2.html"), nueva="no", tab=S["t2"])
    d = (ab.call("fill_probe", {"tab": t}, timeout=8).get("data") or {})
    fr = d.get("frames") or [{}]
    check("fill_probe con desplegables de mes y año", sorted(fr[0].get("kinds", [])) == ["anio", "cvv", "mes", "numero"], d)
    r = ab.call("fill", {"tab": t, "top": "127.0.0.1", "frames": [{"id": 0, "host": "127.0.0.1",
                 "values": {"numero": "4242424242424242", "mes": "07", "anio": "29", "cvv": "735"}}]}, timeout=8)
    check("fill: mes y año elegidos en sus listas; un valor que la página corta no se deja a medias",
          r.get("ok") and sorted(r["data"]["done"]) == ["anio", "mes", "numero"] and r["data"]["bad"] == ["cvv"], r)
    txt = ok(accion="leer")
    check("la página: mes 7, año 2029, código vacío; leer tapa el número",
          "VE:num=" + "4242424242424242"[::-1] + "|mm=7|aa=9202|codigo=" in txt and "4242424242424242" not in txt
          and "(oculto)" in txt, txt)


@step("front: si alguna ventana que ve la extensión tiene el foco")
def s_front():
    r = ab.call("front")
    d = r.get("data") or {}
    check("front: {focused, n}", r.get("ok") and isinstance(d.get("focused"), bool) and d.get("n", 0) >= 1, r)


@step("abrir reutiliza solo el mismo host y aprende a dónde lleva una dirección")
def s_same_host():
    def count():
        return sum(1 for ln in ok(accion="pestanas").splitlines() if "aura.test" in ln)
    p = PORT
    r = ok(accion="abrir", url=f"http://www.aura.test:{p}/")
    check("abrir www: pestaña nueva", "Abrí una pestaña nueva" in r and count() == 1, r)
    r = ok(accion="abrir", url=f"http://app.aura.test:{p}/")
    check("otro host de la misma empresa: pestaña nueva (no la de www)", "Abrí una pestaña nueva" in r and count() == 2, r)
    ok(accion="cerrar_pestana", tab=tab_of(r))
    r = ok(accion="abrir", url=f"http://www.aura.test:{p}/")
    check("el mismo host: ya estaba abierta", "Ya estaba abierta" in r and count() == 1, r)
    ok(accion="abrir", url=f"http://www.aura.test:{p}/destino.html", nueva="si")
    r = ok(accion="abrir", url=f"http://ir.otro.test:{p}/")
    check("una dirección que lleva a una pestaña abierta: esa, sin duplicado", "Ya estaba abierta" in r
          and "Destino de prueba" in r and count() == 2, r)
    r = ok(accion="abrir", url=f"http://ir.otro.test:{p}/")
    check("…y la segunda vez ya sabe a dónde lleva", "Ya estaba abierta" in r and count() == 2, r)
    for ln in [x for x in ok(accion="pestanas").splitlines() if "aura.test" in x]:
        ok(accion="cerrar_pestana", tab=ln.split()[0])
    ok(accion="cerrar_pestana", tab=S["t2"])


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
        import browser_map  # the map of the windows sees only this test's browser, never his
        import system_tools as st_
        browser_map.SOLO = lambda pid, m=str(br.prof): any(m in x for x in (st_.proc_cmdline(pid) or []))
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
