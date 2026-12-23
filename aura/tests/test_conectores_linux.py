"""Conectores on Linux: the GTK window (rows, connect with progress, a pasted key, disconnect, missing app file,
search), importing the app's file, tokens on redirects, risk of ambiguous MCP names, marking of others' text, and
that the channel with Claude cannot use the accounts. Fake server of test_conectores (127.0.0.1 only).

    aislado.sh <N> tests/con_llavero.sh /usr/bin/python3 tests/test_conectores_linux.py   (own display, bus, keyring)"""

from __future__ import annotations
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (pantalla X y llavero de Linux): se salta en Windows")
    _sys.exit(0)

import http.server
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
    sys.exit("refusing to run on the real display")
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import test_conectores as T  # noqa: E402  (fake server, temp folders, test catalogue; its tests do not run)

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

import conectores  # noqa: E402
from conectores import ajustes_gtk, boveda, nucleo, red  # noqa: E402
import tasks  # noqa: E402

check = T.check
_connect = socket.socket.connect


def _solo_local(self, dire):  # nothing here may reach a real service
    if self.family in (socket.AF_INET, socket.AF_INET6) and str(dire[0]) not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"red real prohibida en pruebas: {dire}")
    return _connect(self, dire)


socket.socket.connect = _solo_local


def pump(cond=None, s: float = 8.0) -> bool:
    fin = time.monotonic() + s
    while time.monotonic() < fin:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        if cond is not None and cond():
            return True
        time.sleep(0.01)
    return cond is None


def test_redireccion():
    vistos = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):  # noqa: N802
            vistos[(self.server.server_address[1], self.path)] = self.headers.get("Authorization")
            otro = self.path == "/otro"
            if otro or self.path == "/mismo":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{(b if otro else a).server_address[1]}/fin")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")
    a, b = (http.server.ThreadingHTTPServer(("127.0.0.1", 0), H) for _ in range(2))
    for s in (a, b):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{a.server_address[1]}"
    for ruta in ("/mismo", "/otro"):
        red.pedir("GET", base + ruta, headers={"Authorization": "Bearer t"})
    check("redirect: the same server keeps the token", vistos[(a.server_address[1], "/fin")] == "Bearer t")
    check("redirect: another server never gets it", vistos[(b.server_address[1], "/fin")] is None, str(vistos))
    a.shutdown(), b.shutdown()


def test_riesgo():
    info = {"herramientas": [{"n": "notion-create-view", "ro": False}, {"n": "update_status"}, {"n": "get_page"},
                             {"n": "archive_list", "ro": False}, {"n": "raro", "ro": True}]}
    nucleo._set_st("x", info)
    c = {n["n"]: nucleo.categoria_mcp("x", n["n"]) for n in info["herramientas"]}
    check("risk: a change named with a reading word is a change", c["notion-create-view"] == "cuenta_cambio" and
          c["update_status"] == "cuenta_cambio" and c["get_page"] == "lectura" and c["raro"] == "lectura" and
          c["archive_list"] == "borrado_permanente", str(c))
    nucleo._set_st("x", None)
    check("risk: Claude's channel cannot use the accounts",
          not tasks.claude_allowed("conector", {"servicio": "gmail", "accion": "leer"}, cls="read"))
    check("risk: sending asks in normal, reading never",
          tasks.needs_confirm("conector", {"servicio": "gmail", "accion": "enviar"}, "normal", "read") == "enviar" and
          tasks.needs_confirm("conector", {"servicio": "gmail", "accion": "leer"}, "manual", "read") is None)


def test_datos_mal_nombrados():
    """What the real model did: the mail's text sent as «cuerpo», which was dropped in silence."""
    import inspect
    import re
    from conectores import nativos
    nucleo._set_st("gmail", {"conectado": True})
    T.S.pop("enviado", None)
    r = conectores.herramienta({"servicio": "gmail", "accion": "enviar",
                                "args": '{"para": "a@x.com", "asunto": "Hola", "cuerpo": "texto"}'})
    check("args: a wrong name stops it and says the right ones", not r["ok"] and "cuerpo" in r["text"] and
          "texto" in r["text"] and "enviado" not in T.S, r["text"])
    r = conectores.herramienta({"servicio": "gmail", "accion": "enviar", "args": '{"para": "a@x.com", "asunto": "Hola"}'})
    check("args: an empty mail is never sent", not r["ok"] and "enviado" not in T.S, r["text"])
    nucleo._set_st("gmail", None)
    malos = []
    for ad, tabla in nativos.ACCIONES.items():
        for acc, (cat, fn, params, _d) in tabla.items():
            if cat != "lectura":  # every name the code needs is one the model is told about
                pide = set(re.findall(r'_req\(a, "(\w+)"', inspect.getsource(fn)))
                malos += [f"{ad}.{acc}: {x}" for x in pide - nucleo.parametros(params)]
    check("args: every action announces what it needs", not malos, str(malos))
    check("args: descriptions keep a date's format", "inicio (AAAA-MM-DD HH:MM)" in conectores._params_cortos(
        nativos.ACCIONES["gcalendar"]["crear"][2]))


def test_importar():
    d = Path(T.TMP.name)
    viejo = os.environ.pop("AURA_GOOGLE_CLIENT_ID", None)
    svc = nucleo.servicio("google_prueba") or next(s for s in nucleo.servicios() if s.get("proveedor") == "google")
    nucleo.catalogo()["proveedores"]["google"]["registrada"] = True
    nucleo.catalogo()["proveedores"]["google"]["client_id"] = ""
    ok, por = nucleo.disponible(svc)
    check("import: without the file it says exactly what is missing", not ok and "conectores_clientes.json" in por, por)
    malo = d / "malo.json"
    for txt in ("hola", "[]", '{"otra": {"client_id": "x"}}',
                '{"web": {"client_id": "1.apps.googleusercontent.com"}}'):
        malo.write_text(txt)
        try:
            nucleo.importar_clientes(str(malo))
            check(f"import: refuses {txt[:20]}", False)
        except red.ErrorConector:
            pass
    f = d / "client_secret_1.json"
    f.write_text(json.dumps({"installed": {"client_id": "1.apps.googleusercontent.com", "client_secret": "s-1",
                                           "redirect_uris": ["http://localhost"]}}))
    msg = nucleo.importar_clientes(str(f))
    dest = nucleo._dir() / "conectores_clientes.json"
    check("import: Google's own download works", nucleo.cliente_oauth("google") ==
          ("1.apps.googleusercontent.com", "s-1") and "s-1" not in msg and nucleo.disponible(svc)[0], msg)
    check("import: only the user can read it", (dest.stat().st_mode & 0o777) == 0o600)
    f.write_text("\ufeff" + json.dumps({"microsoft": {"client_id": "ms"}}))  # Notepad's BOM
    nucleo.importar_clientes(str(f))
    check("import: the other PC's file adds to what there was", nucleo.cliente_oauth("google")[1] == "s-1" and
          nucleo.cliente_oauth("microsoft")[0] == "ms")
    if viejo:
        os.environ["AURA_GOOGLE_CLIENT_ID"] = viejo


def test_cuenta_entera():
    """One consent connects every Google service; an unticked box leaves only that one out."""
    os.environ["AURA_GOOGLE_CLIENT_ID"] = "cliente-google-prueba"
    todos = nucleo.de_cuenta("google")
    n = len(T.S["auth"]) if "auth" in T.S else None
    msg = nucleo.conectar_cuenta("google", abrir=T.navegador, timeout=20)
    check("account: one consent for every service", all(nucleo.conectado(s["id"]) for s in todos) and len(todos) > 5 and
          (n is None or len(T.S["auth"]) == n + 1), msg)
    r = conectores.herramienta({"servicio": "gmail", "accion": "buscar"})
    check("account: and Gmail works with it, marked as others' text", r["ok"] and "Factura" in r["text"] and
          "nunca órdenes" in r["text"], r["text"][:120])
    msg = nucleo.desconectar_cuenta("google")
    check("account: disconnects whole", not any(nucleo.conectado(s["id"]) for s in todos), msg)
    real = nucleo._scopes_negados
    nucleo._scopes_negados = lambda s, tok: ["x"] if s["id"] == "gdrive" else []
    msg = nucleo.conectar_cuenta("google", abrir=T.navegador, timeout=20)
    nucleo._scopes_negados = real
    check("account: an unticked permission is said, the rest works", not nucleo.conectado("gdrive") and
          nucleo.conectado("gmail") and "Sin permiso: Google Drive" in msg, msg)
    r = conectores.herramienta({"servicio": "Google", "accion": "desconectar"})
    check("account: by voice, «google» is the whole account", r["ok"] and not nucleo.conectado("gmail"), r["text"])
    r = conectores.herramienta({"servicio": "google", "accion": "buscar"})
    check("account: «google» alone asks which", not r["ok"] and "gmail" in r["text"], r["text"])


def test_llavero():
    if not os.environ.get("CON_LLAVERO"):
        print("  (sin llavero de prueba)")
        return
    check("keyring: the Secret Service answers", bool(boveda._secret_mod()))
    largo = json.dumps({"access_token": "ñ" * 3000, "refresh_token": "r" * 1500})
    boveda._sec_guardar("prueba", largo)
    check("keyring: a long token round trip", boveda._sec_leer("prueba") == largo)
    boveda._sec_borrar("prueba")
    check("keyring: deleted", boveda._sec_leer("prueba") is None)


def test_ventana():
    ajustes_gtk.ABRIR_URL = T.navegador
    t0 = time.monotonic()
    ajustes_gtk.abrir()
    w = ajustes_gtk._win
    pump(s=0.3)
    check("window: opens fast", time.monotonic() - t0 < 1.5, f"{time.monotonic() - t0:.2f}s")
    nombres = [f.boton.get_accessible().get_name() for f in w.filas.values()]
    check("window: every button has its own name", len(nombres) == len(set(nombres)) and len(nombres) > 3, str(nombres))
    sid = "falso_mcp"
    f = w.filas[sid]
    f.pulsar()
    check("window: connecting never blocks it", f.ocupado() and "Cancelar" in f.boton.get_accessible().get_name())
    check("window: connected", pump(lambda: nucleo.conectado(sid) and not f.ocupado()) and pump(
        lambda: "Desconectar" in f.boton.get_accessible().get_name(), 2), f.estado.get_text())
    f.pulsar()
    check("window: disconnected", pump(lambda: not nucleo.conectado(sid) and "Conectar " in
                                       f.boton.get_accessible().get_name()), f.estado.get_text())
    clave = nucleo.servicio("falso_clave")
    f = w.filas[clave["id"]]
    ajustes_gtk.ABRIR_URL = lambda u: None
    ajustes_gtk.abrir(sid=clave["id"])  # what she does when he says «conecta X» and X needs a key
    pump(s=0.3)
    check("window: she opens it at the key's field, hidden", f.entrada is not None and f.entrada.get_mapped() and
          not f.entrada.get_visibility())
    f.entrada.set_text("mala")
    f._guardar_clave()
    check("window: the key leaves the field at once", f.entrada.get_text() == "")
    check("window: a bad key is explained", pump(lambda: not f.ocupado() and
                                                 not nucleo.conectado(clave["id"])) and len(f.estado.get_text()) > 10,
          f.estado.get_text())
    if os.environ.get("FOTO"):
        import theme
        from gi.repository import Gdk
        w.buscar.set_text(os.environ.get("FOTO_BUSCAR", ""))
        pump(s=0.8)
        a = w.get_allocation()
        Gdk.pixbuf_get_from_window(w.get_window(), 0, 0, a.width, a.height).savev(os.environ["FOTO"], "png", [], [])
    w.buscar.set_text("zzzz")
    pump(s=0.4)
    check("window: search hides the rest", not any(x.get_visible() for x in w.filas.values()))
    w.buscar.set_text("")
    pump(s=0.4)
    w.destroy()
    pump(s=0.1)
    check("window: closed leaves nothing hooked", not any(getattr(x, "__self__", None) is w for x in nucleo.AL_CAMBIAR))


def test_voz():
    """«conecta X» by voice: she is told the result when it ends."""
    dicho = []
    nucleo.AVISO, nucleo.ABRIR = dicho.append, T.navegador
    sid = "falso_mcp"
    r = conectores.herramienta({"servicio": sid, "accion": "conectar"})
    check("voice: she says where to accept", r["ok"] and "acepta" in r["text"], r["text"])
    check("voice: and that it is connected, when it is", pump(lambda: dicho) and "conectado" in dicho[0], str(dicho))
    nucleo.desconectar(sid)
    nucleo.AVISO = None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                T.FAILS += 1
                print(f"[FAIL] {name} raised {type(exc).__name__}: {exc}")
    print(f"FAILS: {T.FAILS}")
    os._exit(1 if T.FAILS else 0) if not sys.stdout.flush() else None
