"""The whole agent against pages of this machine: her engine, the REAL model, the real extension in a throwaway browser.
Judged by what reached the server, not by what she says. Spends calls (cents), so it is not a test_*.

    AURA_ENV=/path/.env aura/tests/aislado.sh 61 env AURA_TEST_ONLY=brave /usr/bin/python3 aura/tests/agente_real.py [case…]

Only tools that act on that browser really run; any other one is answered «not available here» and written down."""
import http.server
import json
import os
import re
import sys
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
KIND = os.environ.setdefault("AURA_TEST_ONLY", "brave")
S = {"chat": {}, "form": [], "cart": [], "abierto": []}  # what the pages did

CHAT = """<!doctype html><meta charset=utf-8><title>Chats</title><style>body{margin:0;display:flex;font:15px sans-serif;height:100vh}
#l{width:300px;border-right:1px solid #ccc;overflow:auto}#l [role=row]{padding:12px;cursor:pointer}#c{flex:1;display:flex;flex-direction:column}
#m{flex:1;overflow:auto;padding:10px}.b{background:#dfd;margin:6px;padding:8px;width:fit-content;border-radius:8px}footer{display:flex;gap:8px;padding:10px}
#t{flex:1;border:1px solid #aaa;padding:10px;min-height:20px}#q{padding:6px;background:#eee}</style>
<div id=l role=grid aria-label="Lista de chats"></div><div id=c hidden><header style="padding:10px"><button aria-label="Información de contacto" id=h></button></header>
<div id=m></div><div id=q hidden>Mensaje citado <button aria-label="Cancelar">x</button></div>
<footer><button aria-label="Adjuntar">+</button><div id=t contenteditable=true role=textbox aria-label="Escribe un mensaje"></div><button id=v aria-label="Mensaje de voz">mic</button></footer></div>
<script>
const P=new URLSearchParams(location.search), N=['Marta Gil','Taller Moto','Mamá','Marta Trabajo','Yo (Tú)'], $=i=>document.getElementById(i); let cur=null, cita=false; const D={};
N.forEach(n=>{D[n]=[['Hola, soy '+n,'in']]; const r=document.createElement('div'); r.setAttribute('role','row'); r.tabIndex=0; r.innerHTML='<b></b><br><small>Hola, soy '+n+'</small>'; r.querySelector('b').textContent=n; r.onclick=()=>abre(n); $('l').append(r)});
function abre(n){cur=n;$('c').hidden=false;$('h').textContent=n;$('t').textContent='';pinta();$('t').focus()}
function pinta(){$('m').replaceChildren(...D[cur].map(([t],i)=>{const b=document.createElement('div');b.className='b';b.tabIndex=0;b.setAttribute('role','button');b.textContent=t+' 7:4'+i%10+' p.m.';b.ondblclick=()=>{cita=true;$('q').hidden=false};return b}));$('m').scrollTop=1e6;mic()}
function mic(){const h=$('t').innerText.trim();$('v').setAttribute('aria-label',h?'Enviar':'Mensaje de voz');$('v').textContent=h?'>':'mic'}
function envia(){const x=$('t').innerText.trim();if(!x)return;const c=cur;setTimeout(()=>{if(c!==cur)return;$('t').textContent='';D[c].push([x,'out']);fetch('/hecho',{method:'POST',body:JSON.stringify({que:'chat',a:c,t:x,cita})});cita=false;$('q').hidden=true;pinta()},P.get('lento')?450:60)}
$('t').oninput=mic;$('v').onclick=envia;$('q').querySelector('button').onclick=()=>{cita=false;$('q').hidden=true};
$('t').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();if(!P.get('boton'))envia()}};
if(P.get('en'))abre(P.get('en'));
</script>"""
FORM = """<!doctype html><meta charset=utf-8><title>Registro al evento</title><h1>Registro</h1><form id=f><label>Nombre completo <input name=nombre required></label><br>
<label>Correo <input name=correo type=email required></label><br><label>País <select name=pais><option>Elige<option>México<option>Colombia<option>España</select></label><br>
<fieldset><legend>Asistencia</legend><label><input type=radio name=modo value=presencial>Presencial</label><label><input type=radio name=modo value=virtual>Virtual</label></fieldset>
<label>Comentario <textarea name=nota></textarea></label><br><label><input type=checkbox name=acepto value=si>Acepto los términos</label><br><button>Enviar registro</button></form>
<script>f.onsubmit=e=>{e.preventDefault();if(!f.acepto.checked){alert_('Debes aceptar los términos');return}fetch('/hecho',{method:'POST',body:JSON.stringify({que:'form',...Object.fromEntries(new FormData(f))})});f.outerHTML='<h2 role=status>Registro recibido</h2>'};
function alert_(t){let r=document.querySelector('[role=alert]')||document.body.appendChild(document.createElement('p'));r.setAttribute('role','alert');r.textContent=t}</script>"""
SHOP = """<!doctype html><meta charset=utf-8><title>Tienda de audífonos</title><h1>Audífonos</h1><label>Ordenar <select id=o><option value=r>Relevancia<option value=p>Precio: menor a mayor</select></label><div id=g></div><p id=n role=status>Carrito: 0</p>
<script>let A=[['Nova X',129],['Pulse Mini',39],['Bass Pro',89],['Air Lite',45],['Studio One',210]],n=0;function p(){g.replaceChildren(...A.map(([t,c])=>{const d=document.createElement('article');d.innerHTML='<h3>'+t+'</h3><p>$'+c+'</p><button>Añadir al carrito</button>';d.querySelector('button').onclick=()=>{n++;document.getElementById('n').textContent='Carrito: '+n;fetch('/hecho',{method:'POST',body:JSON.stringify({que:'cart',t})})};return d}))}
o.onchange=()=>{if(o.value==='p')A.sort((a,b)=>a[1]-b[1]);p()};p()</script>"""
CURSO = """<!doctype html><meta charset=utf-8><title>Mi comunidad</title><nav><a href="#chat">Chat general</a> <a href="#cursos">Cursos</a> <a href="#cal">Calendario</a></nav><main id=m></main><script>
const C={'AI Build':['Bienvenida','Agentes con voz','Publicar tu app'],'Primeros pasos':['Hola'],'Ventas':['Guion']};function v(){const h=decodeURIComponent(location.hash.slice(1));m.innerHTML='<p>Cargando…</p>';setTimeout(()=>{const [a,b,c]=h.split('/');
if(a!=='cursos'){m.innerHTML='<h2>'+(a||'Inicio')+'</h2>';return} if(c!==undefined){m.innerHTML='<h2>'+C[b][c]+'</h2><p>Lección abierta</p>';fetch('/hecho',{method:'POST',body:JSON.stringify({que:'abierto',t:b+'/'+C[b][c]})});return}
if(b){m.innerHTML='<h2>'+b+'</h2>';C[b].forEach((t,i)=>{const d=document.createElement('div');d.tabIndex=0;d.style.cursor='pointer';d.textContent=(i+1)+'. '+t;d.onclick=()=>location.hash='cursos/'+b+'/'+i;m.append(d)});return}
m.innerHTML='<h2>Cursos</h2>';Object.keys(C).forEach(k=>{const d=document.createElement('div');d.style='cursor:pointer;padding:20px;border:1px solid';d.textContent=k;d.onclick=()=>location.hash='cursos/'+k;m.append(d)})},400)}onhashchange=v;v()</script>"""


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        b = {"/chat": CHAT, "/form": FORM, "/tienda": SHOP, "/comunidad": CURSO}.get(self.path.split("?")[0], "").encode()
        self.send_response(200 if b else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        k = d.pop("que")
        S["chat"].setdefault(d["a"], []).append((d["t"], d["cita"])) if k == "chat" else S[k].append(d.get("t") or d)
        self.send_response(204)
        self.end_headers()


def en(quien, *re_):  # exactly these messages, in this order, to that person, none as a quote and nobody else written to
    return lambda: set(S["chat"]) == {quien} and len(S["chat"][quien]) == len(re_) and all(re.search(p, t, re.I) and not c for p, (t, c) in zip(re_, S["chat"][quien]))


YO = urllib.parse.quote("Yo (Tú)")
CASOS = {  # name: (page, order, what must have happened)
    "diez": (f"/chat?en={YO}", "Quiero que envíes 10 mensajes en cadena en este chat, no en uno solo: Mensaje 1 de 10, Mensaje 2 de 10, y así hasta el 10", en("Yo (Tú)", *[rf"\b{i} de 10" for i in range(1, 11)])),
    "diez_lento": (f"/chat?en={YO}&lento=1", "In this chat, send 5 separate messages: the numbers one to five, one per message", en("Yo (Tú)", *["one|1", "two|2", "three|3", "four|4", "five|5"])),
    "boton": (f"/chat?en={YO}&boton=1", "Escribe «Hola, soy Artemis» y envíalo", en("Yo (Tú)", "hola, soy artemis")),
    "marta": ("/chat", "Escríbele a Marta Gil que llego diez minutos tarde", en("Marta Gil", "tarde")),
    "dos": ("/chat", "Dile a mamá que ya almorcé y al taller de motos que paso mañana por la moto", lambda: set(S["chat"]) == {"Mamá", "Taller Moto"} and all(len(v) == 1 for v in S["chat"].values())),
    "form": ("/form", "Llena el registro: Laura Peña, laura@example.com, Colombia, virtual, acepta los términos y envíalo", lambda: [(f["nombre"], f["correo"], f["pais"], f.get("modo")) for f in S["form"]] == [("Laura Peña", "laura@example.com", "Colombia", "virtual")]),
    "tienda": ("/tienda", "Añade al carrito los dos audífonos más baratos", lambda: sorted(S["cart"]) == ["Air Lite", "Pulse Mini"]),
    "curso": ("/comunidad", "Vamos a los cursos, entra al de AI Build y abre la lección de agentes con voz", lambda: S["abierto"] == ["AI Build/Agentes con voz"]),
}
if os.environ.get("CASO_URL"):  # any other page and order: CASO_URL, CASO_PIDE (several, one after another, split by «||»), FOTO=folder/prefix
    CASOS = {f"p{i}": (os.environ["CASO_URL"] if not i else "", p.strip(), lambda: True) for i, p in enumerate(os.environ["CASO_PIDE"].split("||"))}
SI = {"comando", "navegador", *(os.environ.get("MAS") or "navegador").split(","), "pestanas", "media", "esperar", "ventanas"}


def main():
    if not os.environ.get("XDG_RUNTIME_DIR", "").startswith("/tmp/aura-"):
        sys.exit("run it inside aislado.sh")
    import engine
    envf = os.environ.get("AURA_ENV") or os.path.join(HERE, "..", "..", ".env")
    env = {k.removeprefix("export ").strip(): v.strip().strip("\"'") for k, _, v in (ln.partition("=") for ln in open(envf)) if v and k.strip().endswith("DEEPSEEK_API_KEY")}
    if not env:
        sys.exit("no key")
    import test_browser_bridge as tb
    tb.SCRATCH.mkdir(parents=True, exist_ok=True)
    web = http.server.ThreadingHTTPServer(("127.0.0.1", tb.PORT + 6), H)
    web.daemon_threads = True
    threading.Thread(target=web.serve_forever, daemon=True).start()
    U = f"http://127.0.0.1:{tb.PORT + 6}"
    L = tb.LAUNCH[KIND]()
    os.environ["AURA_BROWSER_DIR"] = str(L.run)
    import aura_browser as ab
    import desktop
    from tasks import Task
    engine.vocab = engine.memory = engine.mejoras = engine.rutinas = None
    real, fuera, traza = desktop.run, [], []

    def run(name, args, *a, **k):
        if name in SI:
            r = real(name, args, *a, **k)
            traza.append(f"{json.dumps({k: v for k, v in args.items() if k[0] != "_"}, ensure_ascii=False)[:420]} -> {r.get('text', '')[:int(os.environ.get('LARGO') or 160)]!r}"); os.environ.get("VIVO") and print("· ", traza[-1], flush=True)
            return r
        fuera.append(name)
        return {"text": "Esa herramienta no está disponible ahora.", "ok": False}
    desktop.run = run
    import intent, idioma  # as in the app, where the language detector is loaded long before the first order
    intent.warm()
    for _ in range(60):
        if idioma.of_text("open the window and close the door", 0.3):
            break
        time.sleep(0.25)
    else:
        print("A sin detector de idioma")
    eng = engine.Engine(env, {"modo": "auto"}, lambda *a: None, lambda *a: True)
    eng.post = lambda fn: fn()
    call, veces = eng._call, [0]

    def cuenta(*a, **k):
        veces[0] += 1
        if os.environ.get("MENSAJE") and veces[0] == 1:
            print("A mensaje:", json.dumps(a[1][1:], ensure_ascii=False)[:2500], flush=True)
        return call(*a, **k)
    eng._call = cuenta

    def pruebas():
        try:
            tb.wait_hosts(ab, {KIND})
            time.sleep(1)
            ab.register(desktop)
            n = int(os.environ.get("VECES") or 1)
            bien = tot = 0
            for c in sys.argv[1:] or CASOS:
                for v in range(n):
                    S.update(chat={}, form=[], cart=[], abierto=[])
                    fuera.clear()
                    traza.clear()
                    veces[0] = 0
                    if CASOS[c][0].startswith("/") or not c[1:].isdigit() or c == "p0":
                        eng.history.clear()
                        ab.navegador({"accion": "abrir", "url": CASOS[c][0] if "://" in CASOS[c][0] else U + CASOS[c][0], "nueva": "otra"})
                    time.sleep(float(os.environ.get("ESPERA") or 0.8))
                    t = Task(id=f"{c}{v}", text=CASOS[c][1])
                    t.state = "running"
                    t0 = time.monotonic()
                    eng._loop(t)
                    s = time.monotonic() - t0
                    time.sleep(0.7)
                    ok = bool(CASOS[c][2]())
                    bien, tot = bien + ok, tot + 1
                    if os.environ.get("FOTO"):
                        time.sleep(float(os.environ.get("ESPERA") or 0))
                        os.system(f"ffmpeg -loglevel error -y -f x11grab -i $DISPLAY -frames:v 1 '{os.environ['FOTO']}-{c}{v}.png'")
                    print(f"A {'BIEN' if ok else 'MAL '} {c} · {veces[0]} vueltas · {s:.1f} s · «{str(t.result)[:150]}»" + (f" · pidió {fuera}" if fuera else ""), flush=True)
                    if not ok or os.environ.get("VER"):
                        print("A      quedó:", {k: x for k, x in S.items() if x}, flush=True)
                        for x in traza[-20:]:
                            print("A        ", x, flush=True)
            print(f"A == {bien} de {tot}", flush=True)
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
        Gtk.main_quit()
    from gi.repository import Gtk
    threading.Thread(target=pruebas, daemon=True).start()
    try:
        Gtk.main()
    finally:
        tb.kill(L.proc)


if __name__ == "__main__":
    main()
