"""How long an action takes in a tab nobody sees (inside aislado.sh, AURA_TEST_ONLY=browser). No model."""
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import test_browser_bridge as tb  # noqa: E402

KIND = os.environ["AURA_TEST_ONLY"]
tb.SCRATCH.mkdir(parents=True, exist_ok=True)
srv = tb.start_site()
L = tb.LAUNCH[KIND]()
os.environ["AURA_BROWSER_DIR"] = str(L.run)
import aura_browser as ab  # noqa: E402
try:
    tb.wait_hosts(ab, {KIND})
    U = f"http://127.0.0.1:{tb.PORT}/"
    t = re.search(r"tab (\S+)", ab.navegador({"accion": "abrir", "url": U + "a_tienda.html", "nueva": "si"})["text"]).group(1)
    ab.navegador({"accion": "abrir", "url": U + "page2.html", "nueva": "si"})
    time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 12)  # Chromium slows a hidden tab after about ten seconds
    n = re.search(r'(\d+) button "Añadir al carrito · Bass', ab.navegador({"accion": "leer", "tab": t})["text"]).group(1)
    ms = []
    for i in range(6):
        t0 = time.monotonic()
        r = ab.navegador({"accion": "pulsar", "n": n, "tab": t, "vista": "no"})
        ms.append(round((time.monotonic() - t0) * 1000))
    print("F", KIND, "pulsar en una pestaña de fondo:", ms, "ms · las seis hechas:", "Carrito: 6" in ab.navegador({"accion": "leer", "tab": t})["text"], r["text"][:90].replace("\n", " "))
finally:
    tb.kill(L.proc)
    tb.kill(srv)
