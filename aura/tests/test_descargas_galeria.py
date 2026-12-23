#!/usr/bin/python3
"""A gallery on a site that refuses («429»): what came is told, soon, and never more than asked. Local server, real gallery-dl.

    /usr/bin/python3 aura/tests/test_descargas_galeria.py"""
import http.server
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="aura-gal-"))
os.environ["AURA_DB"] = str(TMP / "a.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import medios  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {str(extra)[:600]}"), flush=True)


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 600


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        n = self.path.rsplit("/", 1)[-1]  # asked as a proxy: the whole address
        html = "".join(f'<img src="/{i}.png">' for i in range(1, 9)).encode()
        code, ct, body = (200, "text/html", html) if not n.endswith(".png") else (200, "image/png", PNG) if n == "1.png" or n.startswith("ok") \
            else (429, "text/plain", b"no")
        if n == "todas":
            body = "".join(f'<img src="/ok{i}.png">' for i in range(1, 9)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if not medios._bin("gallery-dl"):
    print("SKIP: no gallery-dl")
    sys.exit(0)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
got: list = []
medios._notify = lambda k, t, task=None: got.append((k, t))


def baja(ruta, **a):
    d = TMP / ruta.strip("/")
    d.mkdir()
    k, t = len(got), time.time()
    medios.descargar({"url": f"http://prueba.test/{ruta}", "tipo": "imagen", "carpeta": str(d), **a})
    while len(got) == k and time.time() - t < 40:
        time.sleep(0.1)
    return got[k:], len(list(d.iterdir())), time.time() - t


cmd0 = medios.command
medios.command = lambda a: (lambda c: ([*c[0][:-1], "-o", f"proxy=http://127.0.0.1:{srv.server_port}", "generic:" + c[0][-1]], c[1]))(cmd0(a))  # any page, for the test
r, n, s = baja("todas", n=3)
check("no more than asked", r and r[0][0] == "done" and n == 3 and "3 archivos" in r[0][1], (r, n, s))
medios.TIEMPO_GALERIA = 6
r, n, s = baja("frena")
check("a site that refuses: what came is told, and why the rest did not", r and r[0][0] == "done" and n == 1 and "Algo faltó" in r[0][1] and s < 12, (r, n, s))
print("FALLOS:", fails)
sys.exit(bool(fails))
