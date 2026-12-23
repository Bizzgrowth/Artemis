"""A web page that is one picture (a remote desktop, a canvas, a game): elementos lists what it shows, read from its
picture on this PC (free), and pulsar(nombre=) clicks on that text. 23/12: his remote desktop in Chrome gave only
«campo Escritorio», so nothing inside it could be pointed at or pressed.

Also: when Chrome publishes a nameless document as big as the page, the tab's own page is the one listed.

Starts its OWN Chrome (or Edge) with a throwaway profile and a local page, and stops it at the end; the window this
test takes the focus from gets it back. Run alone with the project venv:
.venv\\Scripts\\python.exe aura\\tests\\test_pagina_imagen.py      Skips (exit 0) on other systems.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

if sys.platform != "win32":
    print("SKIP: solo Windows")
    sys.exit(0)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["AURA_DB"] = str(Path(tempfile.gettempdir()) / f"aura-test-pagina-imagen-{os.getpid()}.db")

import desktop  # noqa: E402
import dictado  # noqa: E402
import system_tools as st  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:300].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>AuraImagen</title>
<style>body{margin:0;background:#fff}</style></head><body>
<canvas id="c" width="700" height="420"></canvas>
<script>
const c=document.getElementById('c'),g=c.getContext('2d');
g.fillStyle='#fff';g.fillRect(0,0,700,420);g.fillStyle='#000';g.font='bold 34px Arial';
const B={Aceptar:[60,120],Cancelar:[380,120],Propiedades:[60,300]};
for(const k in B){g.fillText(k,B[k][0],B[k][1]);}
c.addEventListener('click',e=>{const r=c.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;
 for(const k in B){const [bx,by]=B[k],w=g.measureText(k).width;
  if(x>=bx-4&&x<=bx+w+4&&y>=by-36&&y<=by+8){document.title='Pulsado'+k;}}});
</script></body></html>"""


def main():
    exe = dictado.navegador()
    if not exe:
        print("[SKIP] no hay Chrome ni Edge")
        return
    tmp = Path(tempfile.mkdtemp(prefix="aura-imagen-"))
    (tmp / "p.html").write_text(PAGE, encoding="utf-8")
    user_fg = st.user32.GetForegroundWindow() or 0
    proc = subprocess.Popen([exe, f"--user-data-dir={tmp / 'perfil'}", "--no-first-run", "--no-default-browser-check",
                             "--disable-sync", "--new-window", "--window-size=820,620", "--window-position=140,90",
                             (tmp / "p.html").as_uri()])
    try:
        w, t0 = None, time.monotonic()
        while w is None and time.monotonic() - t0 < 20:
            time.sleep(0.3)
            w = next((x for x in st.windows() if "AuraImagen" in (x.get_name() or "")
                      and st.is_browser_proc(x.get_pid())), None)
        check("navegador de prueba abierto", w is not None)
        if w is None:
            return
        st.activate_verified(w.get_xid())
        time.sleep(1.5)
        x = hex(w.get_xid())
        r = desktop.run("elementos", {"ventana": x})
        t = r["text"]
        check("elementos: la página-imagen se lee de su imagen", r["ok"] and "imagen" in t and "Aceptar" in t
              and "Cancelar" in t, t[-400:])
        r = desktop.run("elementos", {"ventana": x, "filtro": "propiedades"})
        check("elementos con filtro también busca en la imagen", r["ok"] and "Propiedades" in r["text"]
              and "Aceptar" not in r["text"], r["text"][-300:])
        r = desktop.run("leer", {"ventana": x})
        check("leer la página-imagen da lo que muestra", r["ok"] and "imagen" in r["text"] and "Aceptar" in r["text"]
              and "Propiedades" in r["text"], r["text"][:300])
        r = desktop.run("pulsar", {"nombre": "Cancelar", "ventana": x})
        time.sleep(0.6)
        check("pulsar(nombre=) hace clic en ese texto de la imagen",
              r["ok"] and st.strip_browser(w.get_name()).startswith("PulsadoCancelar"), (r["text"], w.get_name()))
        r = desktop.run("senalar", {"que": "Propiedades", "ventana": x})
        check("señalar un texto de la imagen", r["ok"] and "Propiedades" in r["text"], r["text"])
        desktop.run("dibujar", {"accion": "borrar"})
    finally:
        st.kill_tree(proc.pid)
        time.sleep(0.5)
        shutil.rmtree(tmp, ignore_errors=True)
        if user_fg and st.user32.IsWindow(user_fg):
            st.activate_verified(user_fg)


try:
    main()
except Exception:  # noqa: BLE001
    check("sin excepciones", False, traceback.format_exc())
print("FAILS:", fails)
sys.exit(1 if fails else 0)
