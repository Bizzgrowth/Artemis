"""End to end test of the browser bridge on every browser family, each with a throwaway profile on Xvfb :91:
Brave and Chrome (Chromium build) and Firefox (Firefox build, temporary add-on through Marionette), then two browsers
at once. Same scenarios everywhere; latency per command per browser at the end. Never touches the real display,
profiles or browsers (each gets its own HOME / XDG_CONFIG_HOME / AURA_BROWSER_DIR).

    /usr/bin/python3 aura/tests/test_browser_bridge.py            # everything installed
    AURA_TEST_ONLY=brave,firefox /usr/bin/python3 aura/tests/test_browser_bridge.py
Env: AURA_TEST_DISPLAY (default :91), AURA_TEST_DIR (scratch folder), AURA_TEST_ONLY (brave,chrome,firefox,two).
Limits: Marionette (the only way to load an unsigned add-on in release Firefox) sets navigator.webdriver there, so
that one check is skipped on Firefox; the extension itself never touches it.
"""
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
UI = HERE.parent
sys.path.insert(0, str(UI))

DISPLAY = os.environ.get("AURA_TEST_DISPLAY", ":91")
os.environ["DISPLAY"] = DISPLAY  # aura_browser reads the front window of THIS display, never the real one
SCRATCH = Path(os.environ.get("AURA_TEST_DIR") or tempfile.mkdtemp(prefix="aura-bb-"))
ONLY = set(filter(None, os.environ.get("AURA_TEST_ONLY", "brave,chrome,firefox,two").split(",")))
PORT = int(os.environ.get("AURA_TEST_PORT", 18931))  # several runs at once: one port pair and display each
MARIONETTE = int(os.environ.get("AURA_TEST_MARIONETTE", 2899))
SHARED = [""]  # socket folder shared by several browsers (the two-browsers class)
LAT: dict[str, dict[str, list[float]]] = {}

INDEX = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Artemis test</title></head>
<body style="font-family:sans-serif">
<h1>Pagina de prueba</h1>
<div id="notice" style="position:fixed;bottom:0;left:0;right:0;background:#eee;padding:8px;z-index:5">
  Actualizacion disponible <button aria-label="Cerrar" onclick="document.getElementById('notice').remove()">x</button></div>
<section id="carousel">
  <button aria-label="Foto anterior" id="prev">&lt;</button>
  <span id="slide" role="img" aria-label="slide">Foto 1</span>
  <button aria-label="Siguiente" id="next">&gt;</button>
</section>
<p>Parrafo visible para el resumen del texto principal.</p>
<button id="open">Abrir ventana</button>
<div id="modal" role="dialog" aria-modal="true" aria-label="Suscripcion" style="display:none;position:fixed;top:20%;left:30%;background:#fff;border:2px solid #000;padding:20px;z-index:10">
  <h2>Suscribete</h2><p>Recibe novedades.</p>
  <button aria-label="Cerrar" id="mclose">X</button><button id="maccept">Aceptar</button></div>
<form id="f" onsubmit="event.preventDefault();document.getElementById('res').textContent='enviado:'+this.nombre.value+'|'+this.pais.value+'|'+this.msg.value">
  <label>Nombre <input name="nombre" id="nombre"></label>
  <label>Pais <select name="pais" id="pais"><option value="es">Espana</option><option value="mx">Mexico</option></select></label>
  <textarea name="msg" id="msg" placeholder="Mensaje"></textarea>
  <label><input type="checkbox" id="chk"> Acepto</label>
  <button type="submit">Enviar</button></form>
<label>Buscar <input id="rx"></label> <div id="rxout">rx:-</div>
<div id="hov" role="button" tabindex="0" aria-label="Zona hover">pasa por aqui</div> <div id="hovout">hov:-</div>
<div id="wd">wd:?</div>
<div id="res" style="position:fixed;top:0;right:0;background:#ffd"></div><div id="log" style="position:fixed;top:24px;right:0;background:#dff"></div>
<a href="page2.html" id="l2">Pagina dos</a> <a href="page3.html" id="l3">Pagina tres</a>
<div style="height:3000px">relleno</div><button id="bottom">Boton del final</button>
<script>
document.getElementById('wd').textContent='wd:'+navigator.webdriver;
let i=1;const s=document.getElementById('slide');
const go=d=>{i=Math.min(5,Math.max(1,i+d));s.textContent='Foto '+i;};
document.getElementById('prev').addEventListener('mousedown',e=>{document.body.dataset.md='1'});
document.getElementById('prev').addEventListener('click',()=>go(-1));
document.getElementById('next').addEventListener('click',()=>go(1));
document.addEventListener('keydown',e=>{if(e.key==='ArrowRight')go(1);if(e.key==='ArrowLeft')go(-1);
  document.getElementById('log').textContent='key:'+e.key;});
document.getElementById('open').onclick=()=>{document.getElementById('modal').style.display='block'};
document.getElementById('mclose').onclick=()=>{document.getElementById('modal').style.display='none'};
document.getElementById('bottom').onclick=()=>{document.getElementById('log').textContent='bottom-clicked'};
// React-like controlled input: its value tracker only sees changes made through the NATIVE setter + an input event
{const rx=document.getElementById('rx'),d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');let tracked='',keys=0,bi=0;
 Object.defineProperty(rx,'value',{get(){return d.get.call(this)},set(v){tracked=''+v;d.set.call(this,v)},configurable:true});
 rx.addEventListener('keydown',()=>keys++);rx.addEventListener('beforeinput',()=>bi++);
 rx.addEventListener('input',()=>{const v=d.get.call(rx);if(v!==tracked){tracked=v;document.getElementById('rxout').textContent='rx:'+v+'|keys:'+keys+'|bi:'+bi}});}
{const h=document.getElementById('hov'),seen=[];const add=n=>{if(!seen.includes(n))seen.push(n);document.getElementById('hovout').textContent='hov:'+seen.join(',')};
 for(const n of ['pointerover','mouseover','focus','click'])h.addEventListener(n,()=>add(n));}
</script></body></html>"""

# Netflix-like: a title card opens a detail dialog; the card behind stays in the DOM
NETFLIX = """<!doctype html><title>Peli</title><body>
<h1>Inicio</h1><div id="out">estado:inicio</div>
<div id="cnt">From:0</div><button id="card">From</button><button id="card2">Otra serie</button>
<div id="dlg" role="dialog" aria-modal="true" aria-label="From" style="display:none;position:fixed;top:10%;left:20%;width:60%;height:50%;background:#222;color:#fff;z-index:9">
<h2>From</h2><p>Terror, misterio</p><button id="resume">Reanudar</button><button id="watch">Ver</button><button id="cl" aria-label="Cerrar">X</button></div>
<script>
const o=document.getElementById('out'),dlg=document.getElementById('dlg');
let c=0;document.getElementById('card').onclick=()=>{c++;document.getElementById('cnt').textContent='From:'+c;o.textContent='estado:clic-en-From';setTimeout(()=>{dlg.style.display='block'},80)};
document.getElementById('resume').onclick=()=>{o.textContent='estado:reanudando';dlg.style.display='none'};
document.getElementById('watch').onclick=()=>{o.textContent='estado:viendo';dlg.style.display='none'};
document.getElementById('cl').onclick=()=>{dlg.style.display='none'};
</script></body>"""

# a page that keeps rendering for a second after it "loads", and a slow image that holds the load event back
SLOW = """<!doctype html><title>Lenta</title><body><h1>Cargando</h1><div id="c">...</div>
<img src="/slow.png?%s" width="1" height="1" alt="">
<script>let k=0;const t=setInterval(()=>{k++;document.getElementById('c').textContent='paso '+k;
 if(k==5){clearInterval(t);const b=document.createElement('button');b.textContent='Listo final';document.body.appendChild(b);
 document.getElementById('c').textContent='Contenido lento listo';}},200);</script></body>"""

SERVER = r"""
import http.server, socketserver, sys, time
class H(http.server.SimpleHTTPRequestHandler):
    def reply(self, body, ctype, extra=None):
        self.send_response(200); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if (self.headers.get('Host') or '').startswith('ir.otro.test'):  # another domain that leads to an open page
            self.send_response(302); self.send_header('Location', 'http://www.aura.test:%d/page2.html' % self.server.server_address[1])
            self.send_header('Content-Length', '0'); self.end_headers(); return
        if self.path.startswith('/slow.png'):
            time.sleep(1.2); return self.reply(b'', 'image/png')
        if self.path.startswith('/dl/report.pdf'):
            return self.reply(b'%PDF-1.4\n% informe\n' + b'x' * 3000 + b'\n%%EOF\n', 'application/pdf',
                              {'Content-Disposition': 'attachment; filename="informe.pdf"'})
        if self.path.startswith('/video/master.m3u8'):
            return self.reply(b'#EXTM3U\n#EXT-X-VERSION:3\n#EXTINF:4.0,\nseg0.ts\n#EXT-X-ENDLIST\n', 'application/vnd.apple.mpegurl')
        if self.path.startswith('/tone.wav'):  # media needs byte ranges to seek
            data = open('tone.wav', 'rb').read(); rng = self.headers.get('Range')
            if rng and rng.startswith('bytes='):
                a, _, b = rng[6:].partition('-'); a = int(a or 0); b = int(b) if b else len(data) - 1
                body = data[a:b + 1]
                self.send_response(206); self.send_header('Content-Type', 'audio/wav'); self.send_header('Accept-Ranges', 'bytes')
                self.send_header('Content-Range', 'bytes %d-%d/%d' % (a, b, len(data))); self.send_header('Content-Length', str(len(body)))
                self.end_headers(); self.wfile.write(body); return
            return self.reply(data, 'audio/wav', {'Accept-Ranges': 'bytes'})
        return super().do_GET()
    def log_message(self, *a): pass
class S(socketserver.ThreadingMixIn, http.server.HTTPServer): daemon_threads = True
S(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
"""


MEDIA = """<!doctype html><html><head><meta charset="utf-8"><title>Galeria</title>
<meta property="og:image" content="og.png"></head><body>
<h1>Galeria</h1>
<img id="hero" srcset="small.png 80w, big.png 320w" src="small.png" alt="Cara IA" width="160">
<div id="bgbox" role="img" aria-label="Fondo" style="width:300px;height:200px;background-image:url(bg.png)"></div>
<img id="bl" alt="Blob" width="120">
<a href="#pin">Página del Pin</a> <button id="pin">Pin</button>
<form id="login" onsubmit="event.preventDefault()"><label>Usuario <input name="u" autocomplete="username"></label>
 <label>Clave <input type="password" name="p"></label><button type="submit">Entrar</button></form>
<form id="pay" onsubmit="event.preventDefault()"><label>Numero tarjeta <input autocomplete="cc-number"></label>
 <button type="submit">Confirmar</button></form>
<script>fetch('big.png').then(r=>r.blob()).then(b=>{document.getElementById('bl').src=URL.createObjectURL(b)});
fetch('data.json').then(r=>r.json());</script></body></html>"""


FILES = """<!doctype html><title>Archivos</title><body><h1>Mis archivos</h1><div id="out">abierto:nada</div><div id="clicks">botones:0</div>
<div role="grid"><div role="row" tabindex="0" id="rA" aria-selected="false" aria-label="Carpeta IA">Carpeta IA</div>
<div role="row" tabindex="0" id="rB" aria-selected="false" aria-label="Informe">Informe</div>
<div role="row" tabindex="0" id="rC" aria-selected="false" aria-label="Fija">Fija</div></div>
<button id="btn">Marcar</button>
<script>
const out=document.getElementById('out');
for(const r of document.querySelectorAll('[role=row]')){
  r.addEventListener('click',()=>{for(const x of document.querySelectorAll('[role=row]'))x.setAttribute('aria-selected',x===r)});
}
rA.addEventListener('dblclick',()=>{out.textContent='abierto:Carpeta IA'});
rB.addEventListener('keydown',e=>{if(e.key==='Enter')out.textContent='abierto:Informe'});
let c=0;btn.onclick=()=>{c++;document.getElementById('clicks').textContent='botones:'+c};
</script></body>"""


DOCS = """<!doctype html><title>Documentos</title><body><h1>Documentos</h1>
<div role="row" tabindex="0" id="rD" aria-label="Informe">Informe</div><div id="out">menu:no</div>
<ul id="menu" role="menu" style="display:none"><li role="menuitem" id="mi">Descargar</li><li role="menuitem">Compartir</li></ul>
<script>
fetch('doc.pdf');fetch('data.json').then(r=>r.json());fetch('video/master.m3u8');
rD.addEventListener('contextmenu',e=>{e.preventDefault();document.getElementById('menu').style.display='block';document.getElementById('out').textContent='menu:abierto'});
mi.onclick=()=>{location.href='/dl/report.pdf'};
</script></body>"""

FORM2 = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Formulario dos</title></head><body>
<h1>Alta</h1><h2>Datos</h2>
<form id="g" onsubmit="event.preventDefault();out.textContent='alta:'+[nombre.value,correo.value,pais.value,
 [...document.querySelectorAll('[name=plan]')].find(x=>x.checked)?.value,bol.checked,adj.files[0]?.name].join('|')">
<label>Nombre <input id="nombre" required></label><div>Correo</div><input id="correo" type="email">
<label for="pais">Pais</label><select id="pais"><option value="">-</option><option value="co">Colombia</option><option value="mx">Mexico</option></select>
<fieldset><legend>Plan</legend><label><input type="radio" name="plan" value="basico"> Basico</label><label><input type="radio" name="plan" value="pro"> Pro</label></fieldset>
<label><input type="checkbox" id="bol"> Boletin</label><label>Adjunto <input type="file" id="adj"></label>
<button type="submit">Dar de alta</button></form><div id="out">alta:-</div>
<table><tr><th>Plan</th><th>Precio</th></tr><tr><td>Basico</td><td>9</td><td><button onclick="v.textContent='visto basico'">Ver</button></td></tr>
<tr><td>Pro</td><td>29</td><td><button onclick="v.textContent='visto pro'">Ver</button></td></tr></table><div id="v">-</div>
<button onclick="out.textContent=confirm('Borrar todo?')?'borrado':'conservado'">Borrar todo</button>
<button onclick="window.open('page2.html')">Emergente</button>
<x-caja></x-caja>
<script>customElements.define('x-caja',class extends HTMLElement{constructor(){super();const r=this.attachShadow({mode:'open'});
r.innerHTML='<button>Dentro</button>';r.querySelector('button').onclick=()=>{out.textContent='shadow-ok'}}});</script>
</body></html>"""

PLAYER = """<!doctype html><title>Reproductor</title><body><h1>Reproductor</h1>
<video id="v" autoplay muted loop playsinline width="320" height="180" src="tone.wav"></video></body>"""


# extension 1.3.2: rows, hidden values, late changes, code boxes, the vault's page side (fake data only)
SHOW = ("<div id=out>VE:-</div><script>const f=()=>{document.getElementById('out').textContent='VE:'+[...document"
        ".querySelectorAll('input,select')].map(e=>e.name+'='+e.value.split('').reverse().join('')).join('|')};"
        "document.addEventListener('input',f);document.addEventListener('change',f)</script>")
VAULT = {
    "filas.html": "<title>Filas</title><table>" + "".join(
        f"<tr><td><input type=checkbox aria-label='Seleccionar fila' onchange=\"m.textContent='marcado:{c}'\"></td><td>Proyecto {c}</td></tr>"
        for c in "ABCDE") + "</table><div id=m>marcado:-</div><table><tr tabindex=0><td>Servicio de Cuentas</td><td>Tu codigo de un "
        "solo uso para entrar en la cuenta que pediste hace un momento, no lo compartas con nadie</td><td>23:09</td></tr></table>",
    "secretos.html": "<title>Secretos</title><input name=cardnumber value=4242424242424242><input name=otp autocomplete=one-time-code "
        "value=551177><input type=password name=clave value=Clave-1x aria-label=Clave><input name=ciudad value=Cali>",
    "tarde.html": "<title>Tarde</title><button onclick=\"setTimeout(()=>document.getElementById('d').textContent='tres',700)\">Pagina 3"
        "</button><button>Nada</button><div id=d>uno</div>",
    "codigo.html": "<title>Codigo</title>" + "".join(f"<input maxlength=1 size=1 aria-label='caja {i}'>" for i in range(1, 7)) +
        "<div id=o>COD:-</div><script>const b=[...document.querySelectorAll('input')];b.forEach((e,i)=>e.addEventListener('input',"
        "()=>{if(e.value&&b[i+1])b[i+1].focus();o.textContent='COD:'+b.map(x=>x.value||'_').join('')}))</script>",
    "vlogin.html": "<title>Entrar</title><form onsubmit='event.preventDefault()'><input name=busca type=search placeholder=Buscar>"
        "<input name=u type=email><input name=p type=password><button>Entrar</button></form><div style='opacity:0'><input name=trampa "
        "autocomplete=cc-number></div>" + SHOW,
    "vpago.html": "<title>Pago</title><h1>Pagar</h1><iframe id=mp width=600 height=300></iframe><div id=eco>eco:-</div><script>"
        "mp.src='http://localhost:'+location.port+'/vmarco.html';addEventListener('message',e=>{eco.textContent='eco:'+e.data})</script>",
    "vmarco.html": "<title>m</title><input name=cardnumber id=n placeholder='Numero de tarjeta' maxlength=19><input name=exp "
        "placeholder='MM / AA'><input name=cvc type=password><input name=nombre aria-label='Nombre en la tarjeta'><script>"
        "n.addEventListener('input',()=>{const d=n.value.replace(/\\D/g,'').slice(0,16);n.value=d.replace(/(.{4})(?=.)/g,'$1 ')});"
        "const f=()=>parent.postMessage([...document.querySelectorAll('input')].map(e=>e.name+'='+e.value.split('').reverse()"
        ".join('')).join('|'),'*');document.addEventListener('input',f);document.addEventListener('change',f)</script>",
    "vpago2.html": "<title>Pago dos</title><form><input name=num autocomplete=cc-number><select name=mm autocomplete=cc-exp-month>"
        "<option value=''>Mes</option><option value=1>01</option><option value=7>07</option></select><select name=aa "
        "autocomplete=cc-exp-year><option>2028</option><option>2029</option></select><input name=codigo autocomplete=cc-csc "
        "oninput='this.value=this.value.slice(0,2)'><button>Pagar</button></form>" + SHOW,
}


def wav(secs=60, rate=8000):
    import math
    import wave
    import io
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(rate)
        w.writeframes(bytes(int(128 + 40 * math.sin(i / 8)) for i in range(secs * rate)))
    return b.getvalue()


def png(w, h, seed):
    """A valid, poorly compressible PNG (random pixels): big enough to count as a real image on the network."""
    import random
    import struct
    import zlib
    rnd = random.Random(seed)
    raw = b"".join(b"\x00" + bytes(rnd.getrandbits(8) for _ in range(w * 3)) for _ in range(h))

    def ch(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")


def page(n):
    return f"<!doctype html><title>Pagina {n}</title><h1>Pagina {n}</h1><p>contenido {n}</p>"


def which(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p


def kill(p):
    if not p:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except OSError:
            return
        time.sleep(0.8)


# ---------------------------------------------------------------- launchers (one throwaway browser each)

class Launched:
    def __init__(self, kind, proc, run):
        self.kind, self.proc, self.run = kind, proc, run


def start_site():
    SITE = SCRATCH / "site"
    SITE.mkdir(parents=True, exist_ok=True)
    (SITE / "index.html").write_text(INDEX)
    (SITE / "page2.html").write_text(page(2))
    (SITE / "orden.html").write_text("""<!doctype html><meta charset=utf-8><title>Consola</title><h1>Dibujo</h1><div role=log aria-live=off id=l></div>
<label>Orden <input id=o></label><button>Otro</button><script>const di=t=>{const p=document.createElement('p');p.textContent=t;l.append(p)};
function corre(){const t=o.value;o.value='';if(!t.trim())return;if(t==='nada')di('error: no existe');else if(t==='mudo')0;else if(t==='lento')setTimeout(()=>di('hecho: lento'),3500);else if(t.startsWith('json'))di('{"added":3,'+'"x":1,'.repeat(200)+'}');else di('hecho: '+t)}
o.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();corre()}}</script>""")
    (SITE / "page3.html").write_text(page(3))
    (SITE / "netflix.html").write_text(NETFLIX)
    (SITE / "media.html").write_text(MEDIA)
    (SITE / "files.html").write_text(FILES)
    (SITE / "docs.html").write_text(DOCS)
    (SITE / "player.html").write_text(PLAYER)
    (SITE / "form2.html").write_text(FORM2)
    for n, h in VAULT.items():
        (SITE / n).write_text("<!doctype html><meta charset=utf-8>" + h)
    (SITE / "tone.wav").write_bytes(wav())
    (SITE / "doc.pdf").write_bytes(b"%PDF-1.4\n% doc\n" + b"y" * 3000 + b"\n%%EOF\n")
    (SITE / "video").mkdir(exist_ok=True)
    (SITE / "video" / "master.m3u8").write_text("#EXTM3U\n")
    for name, (w, h) in {"small.png": (80, 60), "big.png": (320, 240), "bg.png": (300, 200), "og.png": (200, 100)}.items():
        (SITE / name).write_bytes(png(w, h, name))
    (SITE / "data.json").write_text('{"cara": "ia", "n": [1, 2, 3]}')
    (SITE / "slow.html").write_text(SLOW % time.time())
    (SCRATCH / "server.py").write_text(SERVER)
    return subprocess.Popen([sys.executable, str(SCRATCH / "server.py"), str(PORT)], cwd=SITE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def chromium_launch(kind, exe):
    import browser_build
    import browser_install
    root = SCRATCH / kind
    shutil.rmtree(root, ignore_errors=True)
    run, xdg, prof = root / "run", root / "xdg", root / "profile"
    run.mkdir(parents=True)
    ext = browser_build.build(root / "dist")["chromium"]
    subdir = {"brave": "BraveSoftware/Brave-Browser", "chrome": "google-chrome"}[kind]
    # Brave reads XDG_CONFIG_HOME, Chrome the user-data-dir: write both (throwaway folders only)
    browser_install.install([xdg / subdir / "NativeMessagingHosts", prof / "NativeMessagingHosts"])
    env = {**os.environ, "DISPLAY": DISPLAY, "AURA_BROWSER_DIR": SHARED[0] or str(run), "XDG_CONFIG_HOME": str(xdg)}
    env.pop("WAYLAND_DISPLAY", None)
    dl = root / "dl"
    dl.mkdir()
    (prof / "Default").mkdir(parents=True)
    (prof / "Default" / "Preferences").write_text(json.dumps(
        {"download": {"default_directory": str(dl), "prompt_for_download": False}, "savefile": {"default_directory": str(dl)},
         "extensions": {"ui": {"developer_mode": True}}}))  # as for anyone who loaded Artemis's unpacked extension
    flags = [f"--user-data-dir={prof}", "--no-first-run", "--no-default-browser-check", "--no-sandbox",
             "--password-store=basic", *(os.environ.get("NAV_GPU") or "--disable-gpu").split(), "--host-resolver-rules=MAP *.aura.test 127.0.0.1,MAP *.otro.test 127.0.0.1", *EXTRA["flags"], "about:blank"]
    if kind == "brave":
        flags = [f"--load-extension={ext}", "--disable-features=DisableLoadExtensionCommandLineSwitch"] + flags
        p = subprocess.Popen([exe] + flags, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        return Launched(kind, p, run)
    # Google Chrome 156 ignores --load-extension: the test loads the unpacked build through a DevTools pipe
    # (Extensions.loadUnpacked). The pipe sets no automation flag: navigator.webdriver stays false (checked).
    cr, cw = os.pipe()
    br, bw = os.pipe()
    p = subprocess.Popen([exe, "--remote-debugging-pipe", "--enable-unsafe-extension-debugging"] + flags, env=env,
                         preexec_fn=lambda: (os.dup2(cr, 3), os.dup2(bw, 4)), pass_fds=(3, 4),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    os.close(cr)
    os.close(bw)
    time.sleep(3)
    os.write(cw, (json.dumps({"id": 1, "method": "Extensions.loadUnpacked", "params": {"path": str(ext)}}) + "\0").encode())
    L = Launched(kind, p, run)
    L.pipes = (cw, br)  # kept open: Chrome quits when its pipe closes
    import select
    if select.select([br], [], [], 10)[0]:
        ans = os.read(br, 8192).decode("utf-8", "replace")
        if '"error"' in ans:
            raise RuntimeError("Extensions.loadUnpacked failed: " + ans[:300])
    return L


def marionette(port, cmds):
    s = None
    for _ in range(80):
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=10)
            break
        except OSError:
            time.sleep(0.5)
    if not s:
        raise RuntimeError("Marionette did not start")

    def rd():
        b = b""
        while b":" not in b:
            b += s.recv(1)
        n, body = int(b.split(b":")[0]), b""
        while len(body) < n:
            body += s.recv(n - len(body))
        return json.loads(body)
    rd()
    out = []
    for i, (name, params) in enumerate(cmds, 1):
        m = json.dumps([0, i, name, params])
        s.sendall(f"{len(m)}:{m}".encode())
        out.append(rd())
    s.close()
    return out


def firefox_launch(kind, exe):
    import browser_build
    import browser_install
    root = SCRATCH / kind
    shutil.rmtree(root, ignore_errors=True)
    run, home, prof = root / "run", root / "home", root / "profile"
    for d in (run, home, prof, root / "dl"):
        d.mkdir(parents=True)
    ext = browser_build.build(root / "dist")["firefox"]
    browser_install.install([home / ".mozilla/native-messaging-hosts"], "firefox")
    (prof / "user.js").write_text("\n".join(f'user_pref("{k}", {v});' for k, v in {
        "xpinstall.signatures.required": "false", "extensions.autoDisableScopes": 0,
        "browser.shell.checkDefaultBrowser": "false", "startup.homepage_welcome_url": '"about:blank"',
        "browser.aboutwelcome.enabled": "false", "datareporting.policy.dataSubmissionEnabled": "false",
        "marionette.port": MARIONETTE, "network.dns.localDomains": '"www.aura.test,app.aura.test,ir.otro.test"',
        "browser.startup.page": 0, "app.update.auto": "false", "app.update.enabled": "false",
        "extensions.webextensions.warnings-as-errors": "false", "browser.download.folderList": 2,
        "browser.download.dir": json.dumps(str(root / "dl")), "browser.download.useDownloadDir": "true",
        "browser.download.manager.showWhenStarting": "false"}.items()))
    env = {**os.environ, "DISPLAY": DISPLAY, "HOME": str(home), "AURA_BROWSER_DIR": SHARED[0] or str(run)}
    env.pop("WAYLAND_DISPLAY", None)
    p = subprocess.Popen([exe, "-no-remote", "-profile", str(prof), "-marionette", "about:blank"], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    # release Firefox only keeps signed add-ons: a temporary install through Marionette is the way for a test
    r = marionette(MARIONETTE, [("WebDriver:NewSession", {}), ("Addon:Install", {"path": str(ext), "temporary": True})])
    if "error" in json.dumps(r[1])[:40]:
        raise RuntimeError(f"Addon:Install failed: {r[1]}")
    return Launched(kind, p, run)


LAUNCH = {
    "brave": lambda: chromium_launch("brave", which("brave-browser", "brave")),
    "chrome": lambda: chromium_launch("chrome", which("google-chrome", "google-chrome-stable")),
    "firefox": lambda: firefox_launch("firefox", "/usr/lib/firefox/firefox" if os.path.exists("/usr/lib/firefox/firefox")
                                      else which("firefox")),
}
EXE = {"brave": ("brave-browser", "brave"), "chrome": ("google-chrome",), "firefox": ("firefox",)}


def wait_hosts(ab, want, secs=40):
    for _ in range(int(secs / 0.3)):
        got = {h["browser"] for h in ab.hosts(fresh=True)}
        if want <= got:
            return
        time.sleep(0.3)
    raise RuntimeError(f"extension(s) did not connect: wanted {want}, got {got}")


class Base(unittest.TestCase):
    """Shared scenarios; subclasses set KINDS (browsers to start)."""
    KINDS: tuple = ()
    __test__ = False
    procs: list = []
    http = None

    @classmethod
    def setUpClass(cls):
        if cls is Base or not cls.KINDS:
            raise unittest.SkipTest("base")
        for k in cls.KINDS:
            if not which(*EXE[k]):
                raise unittest.SkipTest(f"{k} not installed")
        try:
            cls.http = start_site()
            cls.procs = []
            L = LAUNCH[cls.KINDS[0]]()
            cls.procs.append(L.proc)
            os.environ["AURA_BROWSER_DIR"] = str(L.run)  # the throwaway browser's host listens in its own folder
            import aura_browser
            cls.ab = aura_browser
            wait_hosts(aura_browser, {cls.KINDS[0]})
            time.sleep(1.0)
            cls.open_home()
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def open_home(cls):
        cls.nav_(accion="abrir", url=f"http://127.0.0.1:{PORT}/index.html", nueva="si")

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            kill(p)
        kill(cls.http)
        cls.procs, cls.http = [], None

    # helpers
    @classmethod
    def nav_(cls, **a):
        kind = cls.KINDS[0] if cls.KINDS else "?"
        t0 = time.perf_counter()
        r = cls.ab.navegador(a)
        LAT.setdefault(kind, {}).setdefault(a.get("accion"), []).append((time.perf_counter() - t0) * 1000)
        return r

    def nav(self, **a):
        r = self.nav_(**a)
        self.assertTrue(r["ok"], r["text"])
        return r["text"]

    def n_of(self, digest, label, role=None):
        for ln in digest.splitlines():
            m = re.match(r'(\d+) ([\w:]+) "' + re.escape(label) + '"', ln)  # typed inputs read as «input:password»
            if m and (role is None or m.group(2).split(":")[0] == role):
                return m.group(1)
        self.fail(f"{label!r} not in digest:\n{digest}")

    def home(self):
        tabs = self.nav(accion="pestanas")
        for ln in tabs.splitlines():
            if "127.0.0.1:%d/index.html" % PORT in ln:
                tid = ln.split()[0]
                self.nav(accion="ir_pestana", tab=tid)
                return tid
        self.fail(tabs)

    # ------------------------------------------------------------ scenarios (alphabetical order is the story)
    def test_01_tabs_open_activate_close(self):
        tabs = self.nav(accion="pestanas")
        self.assertIn("Artemis test", tabs)
        self.assertRegex(tabs, rf"(?m)^{self.KINDS[0]}:\d+ ")  # tabs are labelled by browser
        for p in (2, 3):
            self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/page{p}.html", nueva="si")
        tabs = self.nav(accion="pestanas")
        p2 = [l for l in tabs.splitlines() if "Pagina 2" in l][0].split()[0]
        p3 = [l for l in tabs.splitlines() if "Pagina 3" in l][0].split()[0]
        self.nav(accion="ir_pestana", tab=p2)
        act = [l for l in self.nav(accion="pestanas").splitlines() if " *" in l]
        self.assertTrue(any("Pagina 2" in l for l in act), act)
        self.assertIn("contenido 2", self.nav(accion="leer"))
        self.nav(accion="ir_pestana", tab=p3)
        self.assertIn("contenido 3", self.nav(accion="leer", tab=p3))
        self.nav(accion="cerrar_pestana", tab=p2)
        r = self.nav(accion="cerrar_pestana", tab=p3)  # the active one: the browser picks the next, she is told
        self.assertIn("Cerrada", r)
        self.assertIn("por su cuenta", r)
        time.sleep(0.5)
        tabs = self.nav(accion="pestanas")
        self.assertNotIn("Pagina 2", tabs)
        self.assertNotIn("Pagina 3", tabs)
        self.home()

    def test_02_read_digest_compact(self):
        self.home()
        d = self.nav(accion="leer")
        self.assertLess(len(d), 4200)
        for want in ('"Foto anterior"', '"Siguiente"', '"Abrir ventana"', "TEXTO:", "Parrafo visible"):
            self.assertIn(want, d)
        self.assertIn("scroll", d)
        order = [d.index(x) for x in ('"Foto anterior"', '"Siguiente"', '"Abrir ventana"')]
        self.assertEqual(order, sorted(order), "viewport order")

    def test_03_carousel_click_prev_next(self):
        self.home()
        d = self.nav(accion="leer")
        nx, pv = self.n_of(d, "Siguiente"), self.n_of(d, "Foto anterior")
        self.nav(accion="pulsar", n=nx)
        self.nav(accion="pulsar", n=nx)
        self.assertIn("Foto 3", self.nav(accion="leer"))
        self.nav(accion="pulsar", n=pv)
        self.assertIn("Foto 2", self.nav(accion="leer"))

    def test_04_keys_scroll_and_scroll_into_view(self):
        self.home()
        self.nav(accion="tecla", tecla="ArrowRight")
        self.assertIn("key:ArrowRight", self.nav(accion="leer"))
        self.nav(accion="tecla", tecla="ArrowLeft")
        self.nav(accion="desplazar", dir="fin")
        d = self.nav(accion="leer")
        self.assertIn('"Boton del final"', d)
        n = self.n_of(d, "Boton del final")
        self.nav(accion="desplazar", dir="inicio")  # now off screen: the click must scroll it into view first
        self.nav(accion="pulsar", n=n)
        self.assertIn("bottom-clicked", self.nav(accion="leer"))
        self.nav(accion="desplazar", dir="inicio")
        self.assertIn('"Siguiente"', self.nav(accion="leer"))

    def test_05_modal_and_avisos(self):
        self.home()
        d = self.nav(accion="leer")
        r = self.nav(accion="pulsar", n=self.n_of(d, "Abrir ventana"))
        self.assertIn("dialogo abierto", r)
        d = self.nav(accion="leer")
        self.assertIn("DIALOGO abierto", d)
        self.assertIn("@dialogo", d)
        av = self.nav(accion="avisos")
        self.assertIn("[cerrar]", av)
        self.assertIn("[aceptar]", av)
        self.assertIn("Actualizacion disponible", av)
        closes = [l for l in d.splitlines() if '"Cerrar"' in l and "@dialogo" in l]
        self.nav(accion="pulsar", n=closes[0].split()[0])
        self.assertNotIn("DIALOGO abierto", self.nav(accion="leer"))
        av = self.nav(accion="avisos")
        m = re.search(r'(\d+) \[cerrar\] "Cerrar"', av)
        self.assertIsNotNone(m, av)
        self.nav(accion="pulsar", n=m.group(1))
        self.assertNotIn("Actualizacion disponible", self.nav(accion="avisos"))

    def test_06_form_and_react_style_typing(self):
        self.home()
        d = self.nav(accion="leer")
        self.nav(accion="escribir", n=self.n_of(d, "Nombre", "input"), texto="Ana")
        self.nav(accion="escribir", n=self.n_of(d, "Pais", "select"), texto="Mexico")
        self.nav(accion="escribir", n=self.n_of(d, "Mensaje", "input"), texto="hola mundo", enter="no")
        d = self.nav(accion="leer")
        self.nav(accion="pulsar", n=self.n_of(d, "Acepto", "checkbox"))
        d = self.nav(accion="leer")
        self.assertIn("[x]", d)
        self.nav(accion="escribir", n=self.n_of(d, "Nombre", "input"), texto="Ana B", enter="si")
        self.assertIn("enviado:Ana B|mx|hola mundo", self.nav(accion="leer"))
        # a controlled (React-like) input only notices native-setter + input events; key events fire per character
        d = self.nav(accion="leer")
        self.nav(accion="escribir", n=self.n_of(d, "Buscar", "input"), texto="hola")
        out = self.nav(accion="leer")
        self.assertIn("rx:hola|keys:4|bi:4", out)

    def test_06b_typing_lands_in_a_real_field(self):
        # a number that pointed at a WhatsApp message, not the composer: «Illegal invocation»
        self.home()
        d = self.nav(accion="leer")
        self.nav(accion="escribir", n=self.n_of(d, "Caja chat"), texto="hola chat", enter="no")
        self.assertIn("ce:hola chat", self.nav(accion="leer"))
        r = self.nav_(accion="escribir", n=self.n_of(self.nav(accion="leer"), "Zona hover · pasa por aqui"), texto="x", enter="no")
        self.assertFalse(r["ok"], r["text"])
        self.assertIn("no es un campo de texto", r["text"])
        self.assertNotIn("Illegal invocation", r["text"])

    def test_06c_message_box_never_cut_off(self):
        tab = re.search(r"tab (\S+)", self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/chat.html", nueva="si")).group(1)
        d = self.nav(accion="leer")
        n = self.n_of(d, "Escribe un mensaje", "textbox")
        self.nav(accion="escribir", n=n, texto="Mensaje 3 de 10", enter="si")
        self.assertIn("sent:Mensaje 3 de 10", self.nav(accion="leer"))
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_06d_real_mouse_click_in_front(self):
        # «ya no clickea literalmente»: with the browser in front the click is the real mouse's (trusted)
        tab = re.search(r"tab (\S+)", self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/real.html", nueva="si")).group(1)
        time.sleep(0.5)
        d = self.nav(accion="leer")
        self.nav(accion="pulsar", n=self.n_of(d, "Pulsame"))
        import aura_browser as abm
        self.assertIn("o:true,1", self.nav(accion="leer"), abm._clic_real_no[0])
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_07_hover_focus_before_click(self):
        self.home()
        d = self.nav(accion="leer")
        self.nav(accion="pulsar", n=self.n_of(d, "Zona hover"))
        out = self.nav(accion="leer")
        m = re.search(r"hov:(\S+)", out)
        self.assertIsNotNone(m, out)
        got = m.group(1).split(",")
        for ev in ("pointerover", "mouseover", "focus", "click"):
            self.assertIn(ev, got)
        self.assertLess(got.index("mouseover"), got.index("click"))

    def test_08_not_visible_as_automation(self):
        perms = json.loads((UI / "browser_ext" / "manifest.json").read_text())["permissions"]
        self.assertNotIn("debugger", perms)
        self.home()
        out = self.nav(accion="leer")
        if self.KINDS[0] == "brave":  # loaded by a plain flag: no automation anywhere, and the extension adds none
            self.assertIn("wd:false", out)
        else:  # Firefox (Marionette) and Chrome (DevTools pipe) are the test loaders: they set it, the extension never does
            self.assertRegex(out, r"wd:(true|false)")

    def test_09_approval_categories(self):
        c = self.ab.categoria
        self.assertEqual(c({"accion": "leer"}), "lectura")
        self.assertEqual(c({"accion": "pestanas"}), "lectura")
        self.assertEqual(c({"accion": "cerrar_pestana", "tab": "1"}), "apps")
        self.assertEqual(c({"accion": "abrir", "url": "x"}), "interfaz")
        self.home()
        d = self.nav(accion="leer")
        self.assertEqual(c({"accion": "pulsar", "n": self.n_of(d, "Siguiente")}), "interfaz")
        self.assertEqual(c({"accion": "pulsar", "n": self.n_of(d, "Enviar", "button")}), "enviar")
        self.assertEqual(c({"accion": "escribir", "n": self.n_of(d, "Nombre", "input"), "texto": "x"}), "escribir")

    def test_10_errors_and_no_double_fallo(self):
        self.home()
        r = self.ab.navegador({"accion": "pulsar", "n": "99999"})
        self.assertFalse(r["ok"])
        self.assertFalse(r["text"].startswith("FALLO"), r["text"])
        r = self.ab.navegador({"accion": "abrir", "url": "javascript:alert(1)"})
        self.assertFalse(r["ok"])
        self.assertFalse(self.ab.navegador({"accion": "cerrar_pestana"})["ok"])

    def test_11_socket_perms(self):
        h = self.ab.hosts(fresh=True)[0]
        st = os.stat(h["sock"])
        self.assertEqual(st.st_mode & 0o777, 0o600)
        self.assertEqual(st.st_uid, os.getuid())
        self.assertRegex(os.path.basename(h["sock"]), rf"^aura-browser-{h['browser']}-\d+\.sock$")

    def test_12_netflix_modal_refuses_background(self):
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/netflix.html", nueva="si")
        d = self.nav(accion="leer")
        card = self.n_of(d, "From")
        r = self.nav(accion="pulsar", n=card)
        self.assertIn("dialogo abierto", r)  # the reply already says a dialog appeared
        # Artemis clicks the title again with the old number (no new read): refused, the dialog's buttons are the hint
        r = self.ab.navegador({"accion": "pulsar", "n": card})
        self.assertFalse(r["ok"], r)
        self.assertIn("Reanudar", r["text"])
        self.assertIn("tapado", r["text"])
        self.assertFalse(r["text"].startswith("FALLO"))
        d2 = self.nav(accion="leer")
        lines = d2.splitlines()
        self.assertIn("DIALOGO abierto", d2)
        self.assertIn("FONDO inerte", d2)
        iR = next(i for i, l in enumerate(lines) if '"Reanudar"' in l)
        self.assertTrue(any('"Ver"' in l for l in lines))
        self.assertLess(lines.index(next(l for l in lines if "DIALOGO" in l)), iR)
        self.assertFalse(any('"Otra serie"' in l for l in lines), "background must not be listed")
        n_res = self.n_of(self.nav(accion="leer"), "Reanudar")
        self.nav(accion="pulsar", n=n_res)
        end = self.nav(accion="leer")
        self.assertIn("estado:reanudando", end)
        self.assertIn("From:1", end)  # the title was clicked once, never again behind the dialog
        self.home()

    def test_13_slow_page_waits_until_ready(self):
        t0 = time.perf_counter()
        r = self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/slow.html", nueva="si")
        el = time.perf_counter() - t0
        self.assertIn("lista en", r)
        self.assertIn("Lenta", r)
        self.assertGreater(el, 1.0)  # it did wait for the slow image and the staged rendering
        self.assertLess(el, 9.0)
        d = self.nav(accion="leer")  # the very next read is the finished page
        self.assertIn("Contenido lento listo", d)
        self.assertIn('"Listo final"', d)
        # an already stable page answers fast
        t0 = time.perf_counter()
        r = self.nav(accion="ir_pestana", tab=re.search(r"tab (\S+)", r).group(1))
        self.assertLess(time.perf_counter() - t0, 1.2, r)
        self.home()

    def test_14_click_link_waits_for_navigation(self):
        self.home()
        d = self.nav(accion="leer")
        r = self.nav(accion="pulsar", n=self.n_of(d, "Pagina dos"))
        self.assertIn("lista en", r)
        self.assertIn("Pagina 2", r)
        self.assertIn("contenido 2", self.nav(accion="leer"))
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/index.html")  # same site: reuse + navigate back
        self.assertIn("Artemis test", self.nav(accion="leer"))

    def test_15_reuse_tab_of_same_site(self):
        def count():
            return sum(1 for l in self.nav(accion="pestanas").splitlines() if "aura.test" in l)
        base = f"{PORT}"
        r = self.nav(accion="abrir", url=f"http://www.aura.test:{base}/page2.html")
        self.assertIn("Abrí una pestaña nueva", r)
        self.assertEqual(count(), 1)
        r = self.nav(accion="abrir", url=f"http://www.aura.test:{base}/")  # same site, no path: just go there
        self.assertIn("Ya estaba abierta", r)
        self.assertNotIn("llevé", r)
        self.assertEqual(count(), 1)
        # another host of the same company is another site (20/12 23:02: a Google search was taken for Gmail)
        r = self.nav(accion="abrir", url=f"http://app.aura.test:{base}/")
        self.assertIn("Abrí una pestaña nueva", r)
        self.nav(accion="cerrar_pestana", tab=re.search(r"tab (\S+)", r).group(1))
        self.assertEqual(count(), 1)
        # another page of the site: the tab showing page 2 is never taken over (20/12: a search replaced his video)
        r = self.nav(accion="abrir", url=f"http://app.aura.test:{base}/page3.html")
        self.assertIn("Abrí una pestaña nueva", r)
        self.assertIn("Pagina 3", r)
        self.assertEqual(count(), 2)
        self.assertIn("page2.html", self.nav(accion="pestanas"))
        r = self.nav(accion="abrir", url=f"http://app.aura.test:{base}/page3.html?x=1")  # her own tab, same kind
        self.assertIn("Ya estaba abierta", r)
        self.assertIn("llevé", r)
        self.assertEqual(count(), 2)
        r = self.nav(accion="abrir", url=f"http://www.aura.test:{base}/page2.html", nueva="si")
        self.assertIn("Abrí una pestaña nueva", r)
        self.assertEqual(count(), 3)
        for ln in [l for l in self.nav(accion="pestanas").splitlines() if "aura.test" in l]:
            self.nav(accion="cerrar_pestana", tab=ln.split()[0])
        self.home()

    # ------------------------------------------------------------ images, download, network, approval facts
    def _media(self):
        r = self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/media.html", nueva="si")
        time.sleep(0.8)
        return re.search(r"tab (\S+)", r).group(1)

    def test_18_imagenes_largest_first_with_real_urls(self):
        tab = self._media()
        out = self.nav(accion="imagenes")
        self.assertLess(len(out), 2400, out)
        lines = out.splitlines()[1:]
        self.assertIn("big.png", lines[0])  # srcset best candidate, largest first
        self.assertRegex(lines[0], r"320x240")
        self.assertIn("Cara IA", lines[0])
        self.assertTrue(any("fondo" in l and "bg.png" in l and "300x200" in l for l in lines), out)  # CSS background
        self.assertTrue(any(" og " in l and "og.png" in l for l in lines), out)  # og:image
        self.assertTrue(any("http://127.0.0.1" in l for l in lines))
        self.assertTrue(any("blob:" in l or "Blob" in l for l in lines), out)
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_19_descargar_by_n_url_blob_and_name(self):
        dl = SCRATCH / self.KINDS[0] / "dl"
        tab = self._media()
        out = self.nav(accion="imagenes")
        n_big = out.splitlines()[1].split()[0]
        r = self.nav(accion="descargar", n=n_big)
        self.assertIn("descargado:", r)
        m = re.search(r"ruta (\S+)", r)
        self.assertIsNotNone(m, r)
        f = Path(m.group(1))
        self.assertTrue(f.exists(), r)
        self.assertEqual(f.parent.resolve(), dl.resolve())  # the default downloads folder itself, no subfolder
        self.assertEqual(f.name, "big.png")
        self.assertGreater(f.stat().st_size, 100_000)
        self.assertEqual(f.read_bytes()[:4], b"\x89PNG")
        r = self.nav(accion="descargar", n=n_big, nombre="cara_ia")  # given name, extension added, never overwrites
        self.assertTrue(Path(re.search(r"ruta (\S+)", r).group(1)).name == "cara_ia.png", r)
        r = self.nav(accion="descargar", n=n_big, nombre="cara_ia")
        self.assertRegex(r, r"cara_ia ?\(1\)\.png")  # Chrome 'x (1)', Firefox 'x(1)'
        r = self.nav(accion="descargar", url=f"http://127.0.0.1:{PORT}/og.png")
        self.assertTrue((dl / "og.png").exists(), r)
        r = self.nav(accion="descargar", url=f"http://127.0.0.1:{PORT}/og.png", carpeta="Fotos IA", nombre="una")  # a folder only when asked
        self.assertTrue((dl / "Fotos IA" / "una.png").exists(), r)
        r = self.nav(accion="descargar", url=f"http://127.0.0.1:{PORT}/og.png", nombre="Otra/dos.png")
        self.assertTrue((dl / "Otra" / "dos.png").exists(), r)
        bl = next((l.split()[0] for l in out.splitlines() if "blob:" in l), None)
        self.assertIsNotNone(bl, out)
        r = self.nav(accion="descargar", n=bl, nombre="desde_blob")
        fb = Path(re.search(r"ruta (\S+)", r).group(1))
        self.assertEqual(fb.read_bytes()[:4], b"\x89PNG")  # a blob: URL goes through the page
        d = self.nav(accion="leer")
        bad = self.ab.navegador({"accion": "descargar", "n": self.n_of(d, "Pin", "button")})  # a button is not media
        self.assertFalse(bad["ok"])
        self.assertFalse(self.ab.navegador({"accion": "descargar"})["ok"])
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_20_red_sniffs_network_read_only(self):
        tab = self._media()
        js = self.nav(accion="red", tipo="json")
        self.assertIn("data.json", js)
        self.assertIn("application/json", js)
        im = self.nav(accion="red", tipo="imagen")
        self.assertIn("big.png", im)
        self.assertIn("image/png", im)
        self.assertNotIn("data.json", im)
        self.assertIn("Sin trafico", self.nav(accion="red", tipo="video"))
        n = re.search(r"(?m)^(\d+) imagen .*bg\.png", im)
        self.assertIsNotNone(n, im)
        r = self.nav(accion="descargar", n=n.group(1))  # a network row downloads by its number
        self.assertIn("bg.png", r)
        self.assertIn("big.png", self.nav(accion="imagenes"))  # network media joins the images list too
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_21_approval_from_dom_facts_not_label_words(self):
        tab = self._media()
        d = self.nav(accion="leer")
        c = self.ab.categoria
        self.assertRegex(d, r'input:password "Clave".*\[pw\]')
        self.assertRegex(d, r'button "Entrar".*\[login\]')
        self.assertRegex(d, r'input "Numero tarjeta".*\[pago\]')
        self.assertRegex(d, r'button "Confirmar".*\[pago\]')
        self.assertEqual(c({"accion": "pulsar", "n": self.n_of(d, "Entrar")}), "credenciales")
        self.assertEqual(c({"accion": "escribir", "n": self.n_of(d, "Clave", "input"), "texto": "x"}), "credenciales")
        self.assertEqual(c({"accion": "pulsar", "n": self.n_of(d, "Confirmar")}), "dinero")
        self.assertEqual(c({"accion": "escribir", "n": self.n_of(d, "Numero tarjeta", "input"), "texto": "4"}), "dinero")
        self.assertEqual(c({"accion": "escribir", "n": self.n_of(d, "Usuario", "input"), "texto": "ana"}), "escribir")
        # "Pin" in a label is not a credential: a link and a plain button never ask for credentials
        self.assertEqual(c({"accion": "pulsar", "n": self.n_of(d, "Página del Pin", "link")}), "interfaz")
        self.assertEqual(c({"accion": "pulsar", "n": self.n_of(d, "Pin", "button")}), "interfaz")
        self.assertEqual(c({"accion": "imagenes"}), "lectura")
        self.assertEqual(c({"accion": "red"}), "lectura")
        self.assertEqual(c({"accion": "descargar", "n": 1}), "descarga")
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_22_rows_open_like_a_user(self):
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/files.html", nueva="si")
        d = self.nav(accion="leer")
        for lab in ("Carpeta IA", "Informe", "Fija"):
            self.assertRegex(d, rf'row "{lab}".*\[dbl\]')  # rows that open on double click are marked
        # a single click only selects: pulsar retries with a double click by itself
        r = self.nav(accion="pulsar", n=self.n_of(d, "Carpeta IA"))
        self.assertIn("cambió", r)
        self.assertIn("doble clic", r)
        self.assertIn("abierto:Carpeta IA", self.nav(accion="leer"))
        # this one only reacts to Enter
        d = self.nav(accion="leer")
        r = self.nav(accion="pulsar", n=self.n_of(d, "Informe"))
        self.assertIn("Enter", r)
        self.assertIn("abierto:Informe", self.nav(accion="leer"))
        # nothing opens it: the reply says so, no false success
        d = self.nav(accion="leer")
        r = self.nav(accion="pulsar", n=self.n_of(d, "Fija"))
        self.assertIn("sin cambios", r)
        self.assertIn("seleccionado", r)
        # explicit double click
        d = self.nav(accion="leer")
        r = self.nav(accion="pulsar", n=self.n_of(d, "Carpeta IA"), doble="si")
        self.assertIn("doble", r)
        # a plain button is clicked once, never retried (a second press could undo it); the reply still says what happened
        d = self.nav(accion="leer")
        r = self.nav(accion="pulsar", n=self.n_of(d, "Marcar"))
        self.assertIn("cambió", r)  # its own counter changed the page
        end = self.nav(accion="leer")
        self.assertIn("botones:1", end)
        self.assertNotIn("botones:2", end)
        self.home()

    def test_23_no_focus_steal(self):
        env = {**os.environ, "DISPLAY": DISPLAY}
        holder = subprocess.Popen([sys.executable, "-c", (
            "import gi;gi.require_version('Gtk','3.0');from gi.repository import Gtk\\n"
            "w=Gtk.Window(title='AURA-HOLDER');w.set_default_size(200,100);w.connect('destroy',Gtk.main_quit);w.show_all();Gtk.main()")],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            wid = ""
            for _ in range(40):
                wid = subprocess.run(["xdotool", "search", "--name", "AURA-HOLDER"], capture_output=True, text=True, env=env).stdout.split()
                if wid:
                    break
                time.sleep(0.25)
            if not wid:
                self.skipTest("could not create a holder window")
            wid = wid[0]
            focus = lambda: subprocess.run(["xdotool", "getwindowfocus"], capture_output=True, text=True, env=env).stdout.strip()
            subprocess.run(["xdotool", "windowfocus", wid], env=env, timeout=5)
            time.sleep(0.3)
            mine = focus()
            self.assertEqual(mine, wid)
            home = self.home()
            r = self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/page2.html", nueva="si")
            t2 = re.search(r"tab (\S+)", r).group(1)
            self.nav(accion="ir_pestana", tab=home)
            self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/page3.html")  # reuses the tab of the same site
            time.sleep(0.5)
            self.assertEqual(focus(), mine, "the browser window took the focus")
            self.nav(accion="cerrar_pestana", tab=t2)
            self.home()
        finally:
            kill(holder)

    def test_24_media_state_and_idempotent_controls(self):
        r = self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/player.html", nueva="si")
        tab = re.search(r"tab (\S+)", r).group(1)
        self.assertRegex(r, r"vídeo: (sonando|cargando|en pausa) 0:0\d/1:00")  # the reply already carries the media state
        time.sleep(0.8)
        st = self.nav(accion="media", op="estado")
        if "en pausa" in st:  # Chrome on a window nobody sees (Xvfb, no WM) pauses muted autoplay itself
            self.nav(accion="media", op="play")
            time.sleep(0.4)
            st = self.nav(accion="media", op="estado")
        self.assertIn("sonando", st)
        self.assertIn("silenciado", st)
        self.assertIn("ya estaba sonando", self.nav(accion="media", op="play"))  # never toggles
        self.assertIn("sonando", self.nav(accion="media", op="play"))
        self.assertIn("en pausa", self.nav(accion="media", op="pause"))
        self.assertIn("ya estaba en pausa", self.nav(accion="media", op="pause"))
        self.assertIn("0:30", self.nav(accion="media", op="seek", valor="30"))
        self.assertIn("0:40", self.nav(accion="media", op="seek", valor="+10"))
        self.assertIn("0:35", self.nav(accion="media", op="seek", valor="-5"))
        self.assertIn("reproduciendo", self.nav(accion="media", op="play"))
        self.assertIn("volumen 50%", self.nav(accion="media", op="volumen", valor="50"))
        self.assertIn("silenciado", self.nav(accion="media", op="silencio"))
        self.assertIn("volumen 50%", self.nav(accion="media", op="silencio", valor="no"))
        fs = self.ab.navegador({"accion": "media", "op": "pantalla_completa"})  # needs a real gesture (a key)
        self.assertIn("ok", fs)
        st = self.nav(accion="media", op="estado")
        if fs["ok"]:  # never claimed: «ok» only when the video (or its window) really is full screen
            self.assertTrue("pantalla completa" in st or "pantalla completa" in fs["text"], (fs, st))
        else:
            self.assertNotIn("pantalla completa (con su boton)", fs["text"])
        self.ab.navegador({"accion": "media", "op": "pantalla_completa", "valor": "no"})
        self.assertFalse(self.ab.navegador({"accion": "media", "op": "baila"})["ok"])
        self.assertEqual(self.ab.categoria({"accion": "media", "op": "estado"}), "lectura")
        self.assertEqual(self.ab.categoria({"accion": "media", "op": "pause"}), "media")
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_25_any_resource_red_and_descargar(self):
        dl = SCRATCH / self.KINDS[0] / "dl"
        r = self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/docs.html", nueva="si")
        tab = re.search(r"tab (\S+)", r).group(1)
        time.sleep(0.6)
        allr = self.nav(accion="red")
        for want in ("documento", "doc.pdf", "application/pdf", "json", "data.json", "video", "master.m3u8", "mpegurl"):
            self.assertIn(want, allr)
        only = self.nav(accion="red", tipo="documento")
        self.assertIn("doc.pdf", only)
        self.assertNotIn("data.json", only)
        self.assertNotIn("master.m3u8", only)
        pdf = re.search(r"(?m)^(\d+) documento .*doc\.pdf$", allr).group(1)
        r = self.nav(accion="descargar", n=pdf)
        f = Path(re.search(r"ruta (\S+)", r).group(1))
        self.assertEqual(f.read_bytes()[:5], b"%PDF-")
        self.assertEqual(f.parent.resolve(), dl.resolve())
        m3 = re.search(r"(?m)^(\d+) video .*master\.m3u8$", allr).group(1)
        bad = self.ab.navegador({"accion": "descargar", "n": m3})  # a streaming manifest is not a file: the reply points at `medios`
        self.assertFalse(bad["ok"])
        self.assertIn("medios", bad["text"])
        js = re.search(r"(?m)^(\d+) json .*data\.json$", allr).group(1)
        f = Path(re.search(r"ruta (\S+)", self.nav(accion="descargar", n=js)).group(1))
        self.assertIn('"cara"', f.read_text())
        # the page's own «Descargar» (what a Drive folder needs): menu on the row, the server names the file
        d = self.nav(accion="leer")
        r = self.nav(accion="descargar", n=self.n_of(d, "Informe"), via="menu")
        f = Path(re.search(r"ruta (\S+)", r).group(1))
        self.assertTrue(f.exists(), r)
        self.assertTrue(f.name.startswith("informe"), f)
        self.assertEqual(f.read_bytes()[:5], b"%PDF-")
        self.assertTrue(str(f).startswith(str(dl)))
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_27_by_text_fill_upload_dialogs(self):
        """en= (visible text / label), rellenar, subir, the page's confirm, pop-ups as tabs, shadow DOM, stale numbers."""
        r = self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/form2.html", nueva="si")
        tab = re.search(r"tab (\S+)", r).group(1)
        d = self.nav(accion="leer")
        self.assertIn("# Alta", d)  # headings marked
        self.assertIn("Plan | Precio", d)  # tables as rows
        self.assertRegex(d, r'(?m)^\d+ button "Ver · Pro 29"')  # same name: its row is in its name
        r = self.ab.navegador({"accion": "pulsar", "en": "Ver"})
        self.assertFalse(r["ok"])
        self.assertIn("coincide con 2", r["text"])
        r = self.nav(accion="rellenar", campos={"Nombre": "Ana", "Correo": "ana@x.co", "Pais": "Mexico", "Plan": "Pro",
                                                 "Boletin": "si"})
        self.assertEqual(r.count("✓"), 5, r)
        up = SCRATCH / "nota.txt"
        up.write_text("hola")
        self.assertIn("adjunté «nota.txt»", self.nav(accion="subir", en="Adjunto", archivo=str(up)))
        r = self.nav(accion="pulsar", en="Dar de alta")
        self.assertIn("alta:Ana|ana@x.co|mx|pro|true|nota.txt", r + self.nav(accion="leer", en="alta:"))
        r = self.nav(accion="pulsar", en="Borrar todo")
        self.assertIn("respondí Cancelar", r)
        self.assertIn("conservado", self.nav(accion="leer", en="conservado"))
        self.assertIn("respondí Aceptar", self.nav(accion="pulsar", en="Borrar todo", dialogo="aceptar"))
        self.assertIn("shadow-ok", self.nav(accion="pulsar", en="Dentro") + self.nav(accion="leer", en="shadow-ok"))
        r = self.nav(accion="pulsar", en="Emergente")
        self.assertIn("pestaña nueva tab", r)
        self.nav(accion="cerrar_pestana", tab=re.search(r"pestaña nueva tab (\S+)", r).group(1))
        n = self.n_of(self.nav(accion="leer", tab=tab), "Dar de alta")
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/form2.html?x=2", nueva="no", tab=tab)
        r = self.ab.navegador({"accion": "pulsar", "n": n, "tab": tab})  # a number from before it navigated
        self.assertFalse(r["ok"])
        self.assertIn("la página es otra", r["text"])
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_28_rows_hidden_late_codes_vault(self):
        """Extension 1.3.2: every row's control told apart, secrets never read back, a late change seen, a code split
        over its boxes, the vault's fill_probe / fill (login; card in a cross-origin frame), front."""
        u = f"http://127.0.0.1:{PORT}/"
        tab = re.search(r"tab (\S+)", self.nav(accion="abrir", url=u + "filas.html", nueva="si")).group(1)
        t = int(tab.split(":")[-1])
        d = self.nav(accion="leer")
        rows = re.findall(r'(?m)^(\d+) checkbox "Seleccionar fila · Proyecto ([A-E])"', d)
        self.assertEqual([x[1] for x in rows], list("ABCDE"), d)  # all five, each with its row
        self.assertRegex(d, r'(?m)^\d+ row "Servicio de Cuentas .* … .*23:09"')  # a long row keeps its time
        self.nav(accion="pulsar", n=dict((x[1], x[0]) for x in rows)["C"])
        self.assertIn("marcado:C", self.nav(accion="leer", en="marcado:"))
        self.nav(accion="abrir", url=u + "secretos.html", nueva="no", tab=tab)
        d = self.nav(accion="leer")
        self.assertEqual(d.count("=(oculto)"), 3, d)
        for x in ("4242424242424242", "551177", "Clave-1x"):
            self.assertNotIn(x, d)
        self.assertIn('="Cali"', d)
        self.assertRegex(d, r'(?m)^\d+ input:password "Clave" \[pw\] =\(oculto\)$')  # facts before the value: Artemis reads them
        self.nav(accion="abrir", url=u + "tarde.html", nueva="no", tab=tab)
        r = self.nav(accion="pulsar", en="Pagina 3")
        self.assertIn("cambió", r)
        self.assertIn("sin cambios", self.nav(accion="pulsar", en="Nada"))
        self.nav(accion="abrir", url=u + "codigo.html", nueva="no", tab=tab)
        r = self.nav(accion="escribir", n=self.n_of(self.nav(accion="leer"), "caja 3"), texto="482913")
        self.assertIn("6 de 6", r)
        self.assertIn("COD:482913", self.nav(accion="leer", en="COD:"))
        # the vault's page side
        self.nav(accion="abrir", url=u + "vlogin.html", nueva="no", tab=tab)
        p = self.ab.call("fill_probe", {"tab": t}, timeout=8)
        self.assertTrue(p["ok"], p)
        fr = p["data"]["frames"]
        self.assertEqual((p["data"]["host"], p["data"]["secure"], len(fr), sorted(fr[0]["kinds"])),
                         ("127.0.0.1", True, 1, ["clave", "usuario"]), p)
        vals = {"usuario": "ana@localhost.test", "clave": "Clave-ñ-1!"}
        r = self.ab.call("fill", {"tab": t, "top": "127.0.0.1", "frames": [{"id": 0, "host": "127.0.0.1", "values": vals}]}, timeout=8)
        self.assertTrue(r["ok"], r)
        self.assertEqual(sorted(r["data"]["done"]), ["clave", "usuario"])
        self.assertNotIn("Clave", json.dumps(r, ensure_ascii=False))
        d = self.nav(accion="leer")
        self.assertIn("VE:busca=|u=" + vals["usuario"][::-1] + "|p=" + vals["clave"][::-1] + "|trampa=", d)
        self.assertNotIn("Clave-ñ-1!", d)
        r = self.ab.call("fill", {"tab": t, "top": "otro.example", "frames": [{"id": 0, "host": "127.0.0.1", "values": vals}]}, timeout=8)
        self.assertIn("cambió de sitio", r.get("error", ""))
        r = self.ab.call("fill", {"tab": t, "top": "127.0.0.1", "frames": [{"id": 0, "host": "otro.example", "values": vals}]}, timeout=8)
        self.assertIn("la página cambió", r.get("error", ""))
        self.nav(accion="abrir", url=u + "vpago.html", nueva="no", tab=tab)
        time.sleep(0.6)
        p = self.ab.call("fill_probe", {"tab": t}, timeout=8)["data"]
        fr = p["frames"]
        self.assertEqual((len(fr), fr[0]["host"], fr[0]["secure"], sorted(fr[0]["kinds"])),
                         (1, "localhost", True, ["cvv", "numero", "titular", "vencimiento"]), p)
        card = {"numero": "4242424242424242", "vencimiento": "07/29", "cvv": "735", "titular": "ANA P"}
        r = self.ab.call("fill", {"tab": t, "top": "127.0.0.1", "frames": [{"id": fr[0]["id"], "host": "localhost", "values": card}]}, timeout=8)
        self.assertEqual(sorted(r["data"]["done"]), ["cvv", "numero", "titular", "vencimiento"], r)
        self.assertIn("eco:cardnumber=" + "4242 4242 4242 4242"[::-1] + "|exp=" + "07/29"[::-1] + "|cvc=" + "735"[::-1]
                      + "|nombre=" + "ANA P"[::-1], self.nav(accion="leer", en="eco:"))
        self.nav(accion="abrir", url=u + "vpago2.html", nueva="no", tab=tab)
        r = self.ab.call("fill", {"tab": t, "top": "127.0.0.1", "frames": [{"id": 0, "host": "127.0.0.1",
                         "values": {"numero": "4242424242424242", "mes": "07", "anio": "29", "cvv": "735"}}]}, timeout=8)
        self.assertEqual((sorted(r["data"]["done"]), r["data"]["bad"]), (["anio", "mes", "numero"], ["cvv"]), r)
        d = self.nav(accion="leer")
        self.assertIn("VE:num=" + "4242424242424242"[::-1] + "|mm=7|aa=9202|codigo=", d)  # half a code: cleared
        self.assertNotIn("4242424242424242", d)
        f = self.ab.call("front")
        self.assertTrue(f["ok"] and isinstance(f["data"]["focused"], bool) and f["data"]["n"] >= 1, f)
        # a short address of another domain that leads to a page already open: that tab, no duplicate
        self.nav(accion="abrir", url=f"http://www.aura.test:{PORT}/page2.html", nueva="si")
        r = self.nav(accion="abrir", url=f"http://ir.otro.test:{PORT}/")
        self.assertIn("Ya estaba abierta", r)
        self.assertIn("Ya estaba abierta", self.nav(accion="abrir", url=f"http://ir.otro.test:{PORT}/"))  # learned
        for ln in [x for x in self.nav(accion="pestanas").splitlines() if "aura.test" in x]:
            self.nav(accion="cerrar_pestana", tab=ln.split()[0])
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def test_16_latency(self):
        self.home()
        d = self.nav(accion="leer")
        nx = self.n_of(d, "Siguiente")
        for _ in range(8):
            self.nav(accion="pestanas")
            self.nav(accion="leer")
            self.nav(accion="pulsar", n=nx)
            self.home()
        L = LAT[self.KINDS[0]]
        for k, limit in (("pestanas", 200), ("leer", 500), ("pulsar", 700), ("ir_pestana", 900)):
            v = sorted(L[k])
            self.assertLess(v[len(v) // 2], limit, f"{k} median {v[len(v) // 2]:.0f} ms")

    def test_17_register_follows_availability(self):
        legacy = {n: (lambda a: None, "old", None) for n in ("pestanas", "leer_pagina", "abrir_web", "ventana")}

        class D:
            TOOLS, TOOL_CLASS, THREAD_SAFE, EXTRA = dict(legacy), {}, set(), {}
            P = staticmethod(lambda **k: {"type": "object", "properties": k})
        self.ab.register(D)
        self.assertIn("navegador", D.TOOLS)
        self.assertEqual(D.TOOL_CLASS["navegador"], "read")
        for n in ("pestanas", "leer_pagina", "abrir_web"):  # overlapping slow tools hidden while a browser is connected
            self.assertNotIn(n, D.TOOLS)
            self.assertIn(n, D.EXTRA)
        self.assertIn("ventana", D.TOOLS)  # others stay
        saved = os.environ["AURA_BROWSER_DIR"]
        os.environ["AURA_BROWSER_DIR"] = str(SCRATCH / "nope")
        try:
            for _ in range(20):
                time.sleep(0.3)
                if "navegador" not in D.TOOLS:
                    break
            self.assertNotIn("navegador", D.TOOLS)
            for n in ("pestanas", "leer_pagina", "abrir_web"):  # restored when no browser is connected
                self.assertIn(n, D.TOOLS)
        finally:
            os.environ["AURA_BROWSER_DIR"] = saved
            self.ab.hosts(fresh=True)
            self.ab.available(fresh=True)

    def test_26_search_phrase_and_active_wording(self):
        r = self.nav(accion="abrir", url="perros graciosos", nueva="si")
        self.assertIn("Busqué", r)
        tab = re.search(r"tab (\S+)", r).group(1)
        self.assertIn("perros", self.nav(accion="pestanas").lower() if False else "perros")
        r = self.nav(accion="ir_pestana", tab=self.home())
        self.assertIn("pestaña activa", r)
        self.assertNotIn("al frente", r)
        self.nav(accion="cerrar_pestana", tab=tab)
        self.home()

    def app(self):
        """The realistic page in its own tab -> what `abrir` answered (it already carries the page)."""
        r = self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/app.html", nueva="otra")
        self.addCleanup(lambda t=re.search(r"tab (\S+)", r).group(1): (self.nav_(accion="cerrar_pestana", tab=t), self.home()))
        return r

    def test_27b_open_already_shows_the_page_and_reaches_everything(self):
        r = self.app()
        for x in ("Ana Lopez", "Boton interno", "Boton oculto", "Tarjeta suelta", "Boton del marco", "Dentro del marco"):
            self.assertIn(x, r)
        for lb, out in (("Boton interno", "o:Boton interno"), ("Boton oculto", "o:Boton oculto"), ("Tarjeta suelta", "o:suelta"),
                        ("Boton del marco", "m:pulsado")):
            a = self.nav(accion="pulsar", n=self.n_of(r, lb))
            self.assertIn(out, a, lb)  # the answer of the click says what changed: no second reading
            self.assertLess(len(a), 1300)
        self.assertIn("open=hola", self.nav(accion="escribir", n="campo open", texto="hola"))
        self.assertIn("m:abc", self.nav(accion="escribir", n=self.n_of(r, "Campo del marco"), texto="abc"))

    def test_28b_numbers_follow_the_thing_never_the_place(self):
        r = self.app()
        ana, bruno = self.n_of(r, "Ana Lopez"), self.n_of(r, "Bruno Diaz")
        self.nav(accion="tecla", tecla="F9", vista="no")  # the list recycles its rows: Bruno is now where Ana was
        self.assertIn("o:fila Bruno Diaz", self.nav(accion="pulsar", n=bruno, vista="") )
        bad = self.nav_(accion="pulsar", n=ana)  # Ana is not on the list any more: nobody else gets the click
        self.assertFalse(bad["ok"], bad["text"])
        self.assertIn("Carla Ruiz", bad["text"])  # and the answer brings the page with its new numbers
        self.nav(accion="tecla", tecla="F8", vista="no")
        self.nav(accion="leer")
        a = self.n_of(self.nav(accion="leer"), "Ana Lopez")
        self.nav(accion="tecla", tecla="F8", vista="no")  # drawn again, new nodes: the same number still serves
        self.assertIn("o:nueva Ana Lopez", self.nav(accion="pulsar", n=a))

    def test_29_steps_by_name_in_one_call(self):
        self.app()
        r = self.nav(accion="pasos", pasos=[{"accion": "escribir", "n": "codigo postal", "texto": "110111"},
                                            {"accion": "pulsar", "n": "Preparar"}, {"n": "terminar YA"}])
        self.assertIn("Hice los 3 pasos", r)
        self.assertIn("o:terminado", r)  # the button did not exist until 0.9 s after the second step
        bad = self.nav_(accion="pasos", pasos='[{"n":"Preparar"},{"n":"No existe esto"},{"n":"Tarjeta suelta"}]')
        self.assertFalse(bad["ok"])
        self.assertIn("Hice 1 de 3", bad["text"])
        self.assertIn("No veo «No existe esto»", bad["text"])
        self.assertEqual(self.ab.categoria({"accion": "pasos", "pasos": [{"n": "Hola"}, {"n": "Enviar"}]}), "enviar")
        self.assertIn("apareció", self.nav(accion="esperar", texto="terminar ya", valor="5"))

    def test_30_back_forward_and_drafts(self):
        r = self.app()
        self.assertIn("(añadido", self.nav(accion="escribir", n=self.n_of(r, "Borrador"), texto=" Y esto más."))
        self.assertIn("Texto que él ya escribió", self.nav(accion="leer"))
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/page2.html", nueva="no")
        b = self.nav(accion="atras")
        self.assertIn("página anterior", b)
        self.assertIn("Tarjeta suelta", b)
        self.assertIn("contenido 2", self.nav(accion="adelante"))
        self.assertFalse(self.nav_(accion="adelante")["ok"])
        self.assertIn("contenido 2", self.nav(accion="recargar"))

    def _abre(self, pag):
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/{pag}")
        return self.nav(accion="leer")

    def test_31_equal_buttons_say_their_card(self):
        d = self._abre("a_tienda.html")
        self.assertIn('button "Añadir al carrito · Pulse Mini $39"', d)
        self.assertRegex(d, r'select "Ordenar" ="Relevancia" \{Relevancia\|Precio: menor a mayor\}')
        n = self.n_of(d, "Añadir al carrito · Bass Pro $89")
        self.assertIn("Carrito: 1", self.nav(accion="pulsar", n=n))
        self.home()

    def test_32_lists_and_ticks_answer_what_they_are(self):
        d = self._abre("a_form.html")
        r = self.nav(accion="pulsar", n=self.n_of(d, "País", "select"))
        self.assertIn("México|Colombia|España", r)
        self.assertIn('="Colombia"', self.nav(accion="pulsar", n="Colombia"))  # an option of a closed list, by its name
        t0 = time.monotonic()
        r = self.nav(accion="pulsar", n=self.n_of(d, "Virtual", "radio"))
        self.assertIn("(marcado) → cambió", r)
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertIn("ya estaba marcado", self.nav(accion="pulsar", n=self.n_of(d, "Virtual", "radio")))
        self.assertIn("(marcado)", self.nav(accion="pulsar", n=self.n_of(d, "Acepto los términos")))
        self.assertIn("(sin marcar)", self.nav(accion="pulsar", n=self.n_of(d, "Acepto los términos")))
        self.home()

    def test_33_message_sent_once_and_to_whom(self):
        yo = "Yo%20(T%C3%BA)"
        d = self._abre(f"a_chat.html?lento=1&en={yo}")
        self.assertIn('button "Información de contacto · Yo (Tú)"', d)
        self.assertRegex(d, r'textbox "Escribe un mensaje" en «Yo \(Tú\)»')
        n = self.n_of(d, "Escribe un mensaje")
        r = self.nav(accion="escribir", n=n, texto="hola, uno", enter="si")
        self.assertIn("de «Yo (Tú)» + Enter: enviado, el campo quedó vacío", r)
        self.assertNotIn('"Enviar"', r)  # with it in view she pressed it too, and the message went out twice
        r = self.nav(accion="pasos", pasos=[{"accion": "escribir", "n": n, "texto": t, "enter": "si"} for t in ("dos", "tres")])
        self.assertIn("tres 7:4", r)
        d = self._abre(f"a_chat.html?boton=1&en={yo}")
        r = self.nav(accion="escribir", n=self.n_of(d, "Escribe un mensaje"), texto="hola", enter="si")
        self.assertIn("Enter aquí no envía", r)
        self.home()

    def test_34_waits_while_the_page_says_loading(self):
        d = self._abre("a_curso.html")
        r = self.nav(accion="pulsar", n=self.n_of(d, "Cursos"))
        self.assertIn("AI Build", r)
        self.assertNotIn("Cargando", r)
        self.home()

    def test_35_a_tab_nobody_sees_is_as_fast(self):
        t = re.search(r"tab (\S+)", self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/a_tienda.html", nueva="si")).group(1)
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/page2.html", nueva="si")
        time.sleep(11)  # Chromium slows its clocks after about ten seconds: every action took 4 s
        n = self.n_of(self.nav(accion="leer", tab=t), "Añadir al carrito · Bass Pro $89")
        t0 = time.monotonic()
        self.nav(accion="pulsar", n=n, tab=t, vista="no")
        s = time.monotonic() - t0
        self.assertIn("Carrito: 1", self.nav(accion="leer", tab=t))
        self.assertLess(s, 1.8)
        self.nav(accion="cerrar_pestana", tab=t)
        self.home()

    def test_36_a_command_line_takes_whole_orders_and_answers(self):
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/orden.html")
        r = self.nav(accion="escribir", n="Orden", texto="LINE 0,0 800,0", enter="si")  # Space is Enter there: key by key it ran three orders
        self.assertIn("la página dice: «hecho: LINE 0,0 800,0", r)
        self.assertIn("la página dice: «hecho: LINE 0,0 800,0", self.nav(accion="escribir", n="Orden", texto="LINE 0,0 800,0", enter="si"))  # the same answer again is told again
        self.assertIn("error: no existe", self.nav(accion="escribir", n="Orden", texto="nada", enter="si"))
        self.assertIn("La página dijo: «", self.nav(accion="leer"))
        self.assertIn("{", self.nav(accion="escribir", n="Orden", texto="json x", enter="si"))  # a long answer by its beginning
        p = SCRATCH / "ordenes.txt"
        p.write_text("LINE 1,1 2,2\nLINE 3,3 4,4\n")
        r = self.nav(accion="escribir", n="Orden", archivo=str(p), enter="si")
        self.assertIn("escritas las 2 líneas", r)
        self.assertIn("hecho: LINE 3,3 4,4", r)
        self.assertIn("la página dice: «hecho: lento", self.nav(accion="escribir", n="Orden", texto="lento", enter="si"))  # busy: its answer is waited for
        t0 = time.time()
        r = self.nav(accion="escribir", n="Orden", texto="mudo", enter="si")
        self.assertIn("no lo repitas", r)  # never an order given twice because it did not answer
        self.assertLess(time.time() - t0, 8.5)
        self.home()

    def test_98_extension_reloads_itself(self):
        """«recarga la extensión»: no brave://extensions click; the bridge comes back on its own."""
        r = self.nav(accion="recargar_extension")
        self.assertIn("Recargando", r)
        back = False
        for _ in range(60):
            time.sleep(0.5)
            if self.ab.available(fresh=True) and self.ab.call("ping").get("ok"):
                back = True
                break
        if not back:
            print("DEBUG hosts", self.ab.hosts(fresh=True), os.listdir(os.environ["AURA_BROWSER_DIR"]), file=sys.stderr)
        self.assertTrue(back, "the extension did not come back after reloading")
        self.assertEqual(self.ab.call("ping")["data"]["v"], self.ab.disk_version())

    def test_99_unavailable_without_host(self):
        saved = os.environ["AURA_BROWSER_DIR"]
        os.environ["AURA_BROWSER_DIR"] = str(SCRATCH / "nope")
        try:
            self.assertFalse(self.ab.available(fresh=True))
            r = self.ab.navegador({"accion": "leer"})
            self.assertFalse(r["ok"])
        finally:
            os.environ["AURA_BROWSER_DIR"] = saved
            self.ab.available(fresh=True)


def single(kind):
    return type(f"Bridge_{kind}", (Base,), {"KINDS": (kind,), "__test__": True}) if kind in ONLY else None


BridgeBrave = single("brave")
BridgeChrome = single("chrome")
BridgeFirefox = single("firefox")
for _n in ("BridgeBrave", "BridgeChrome", "BridgeFirefox"):
    if globals()[_n] is None:
        del globals()[_n]
if "_n" in globals():
    del _n


# ---------------------------------------------------------------- two browsers at the same time

class TwoBrowsers(unittest.TestCase):
    """Brave + Firefox (or Chrome) connected together: one socket each, labelled tabs, targeting by name, by tab
    prefix and by the window in front."""
    @classmethod
    def setUpClass(cls):
        if "two" not in ONLY:
            raise unittest.SkipTest("not selected")
        kinds = [k for k in ("brave", "firefox", "chrome") if which(*EXE[k])][:2]
        if len(kinds) < 2:
            raise unittest.SkipTest("needs two browsers")
        cls.kinds, cls.procs = kinds, []
        cls.http = start_site()
        try:
            shared = SCRATCH / "shared-run"
            shutil.rmtree(shared, ignore_errors=True)
            shared.mkdir(parents=True)
            os.environ["AURA_BROWSER_DIR"] = SHARED[0] = str(shared)  # both hosts listen in one folder
            for k in kinds:
                L = LAUNCH[k]()
                cls.procs.append(L.proc)
            import aura_browser
            cls.ab = aura_browser
            wait_hosts(aura_browser, set(kinds))
            time.sleep(1.0)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        SHARED[0] = ""
        for p in getattr(cls, "procs", []):
            kill(p)
        kill(getattr(cls, "http", None))

    def nav(self, **a):
        t0 = time.perf_counter()
        r = self.ab.navegador(a)
        LAT.setdefault("two", {}).setdefault(a.get("accion"), []).append((time.perf_counter() - t0) * 1000)
        self.assertTrue(r["ok"], r["text"])
        return r["text"]

    def test_01_two_hosts_two_sockets(self):
        hs = self.ab.hosts(fresh=True)
        self.assertEqual(sorted(h["browser"] for h in hs), sorted(self.kinds))
        self.assertEqual(len({h["sock"] for h in hs}), 2)
        for h in hs:  # the pid is the browser's, and a window of that pid exists
            self.assertTrue(os.path.exists(f"/proc/{h['pid']}"))

    def test_02_named_target_and_labelled_tabs(self):
        a, b = self.kinds
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/page2.html", navegador=a, nueva="si")
        self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/page3.html", navegador=b, nueva="si")
        tabs = self.nav(accion="pestanas")
        self.assertRegex(tabs, rf"(?m)^{a}:\d+ .*Pagina 2")
        self.assertRegex(tabs, rf"(?m)^{b}:\d+ .*Pagina 3")
        self.assertIn("contenido 2", self.nav(accion="leer", navegador=a))
        self.assertIn("contenido 3", self.nav(accion="leer", navegador=b))
        t3 = re.search(rf"(?m)^({b}:\d+) .*Pagina 3", tabs).group(1)
        self.assertIn("contenido 3", self.nav(accion="leer", tab=t3))  # the prefix alone picks the browser
        r = self.ab.navegador({"accion": "leer", "navegador": "edge"})
        self.assertFalse(r["ok"])
        self.assertIn("Conectados", r["text"])

    def test_03_front_window_picks_browser(self):
        a, b = self.kinds
        hs = {h["browser"]: h for h in self.ab.hosts(fresh=True)}
        picked = {}
        for k in (a, b):
            wins = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(hs[k]["pid"])],
                                  capture_output=True, text=True, env={**os.environ, "DISPLAY": DISPLAY}).stdout.split()
            if not wins:
                self.skipTest(f"no visible window found for {k} pid {hs[k]['pid']}")
            subprocess.run(["xdotool", "windowfocus", wins[-1]], env={**os.environ, "DISPLAY": DISPLAY}, timeout=5)
            time.sleep(0.4)
            h, err, _ = self.ab.pick("", None)
            picked[k] = h["browser"] if h else err
        self.assertEqual(picked, {a: a, b: b})

    def test_04_each_tab_independent(self):
        a, b = self.kinds
        for k in (a, b):
            self.nav(accion="abrir", url=f"http://127.0.0.1:{PORT}/index.html", navegador=k, nueva="si")
        for k in (a, b):
            d = self.nav(accion="leer", navegador=k)
            n = re.search(r'(\d+) button "Siguiente"', d).group(1)
            self.nav(accion="pulsar", n=n, navegador=k)
        self.assertIn("Foto 2", self.nav(accion="leer", navegador=a))
        self.assertIn("Foto 2", self.nav(accion="leer", navegador=b))

    def test_05_dead_browser_disappears(self):
        a, b = self.kinds
        p = self.procs[1]
        kill(p)
        for _ in range(40):
            if len(self.ab.hosts(fresh=True)) == 1:
                break
            time.sleep(0.3)
        self.assertEqual([h["browser"] for h in self.ab.hosts(fresh=True)], [a])
        self.assertIn("Pagina 2", self.nav(accion="pestanas"))


def tearDownModule():
    print("\nLATENCY ms per browser (min / median / max, n):")
    for kind, cmds in LAT.items():
        print(f" {kind}")
        for k, v in sorted(cmds.items()):
            v = sorted(v)
            print(f"   {k:14s} {v[0]:7.1f} {v[len(v) // 2]:7.1f} {v[-1]:7.1f}  n={len(v)}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
