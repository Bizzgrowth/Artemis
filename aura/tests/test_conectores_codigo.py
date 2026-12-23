"""Conectores: the e-mailed verification code (gmail/outlook accion=codigo). A fake mailbox (one local HTTP server
playing the Gmail API and Microsoft Graph) holds the mails; the action must bring ONLY the newest code of the asked
service from the last minutes: digits, mixed-case letters, «123-456», a Spanish mail, nothing for a mail without a
code or one older than the window, never a plain word, never the rest of the mail. It waits for a mail that has not
come yet (and «para» stops the wait). The code is read-only (no approval), the engine tool says when to use it only
while a mailbox is connected, and the code is masked as «••••••» in the store, the logs, memory, recipes, what is
said and shown, and the benchmark's results.

No real account, no network beyond 127.0.0.1.
Run: .venv\\Scripts\\python.exe aura\\tests\\test_conectores_codigo.py   (Linux: python3 aura/tests/test_conectores_codigo.py)
"""

from __future__ import annotations

import base64
import http.server
import json
import os
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["AURA_DB"] = str(Path(TMP.name) / "aura.db")
os.environ["AURA_CONECTORES_DIR"] = str(Path(TMP.name) / "cfg")
os.environ["AURA_BOVEDA"] = "archivo"  # never the real keychain
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import conectores  # noqa: E402
from conectores import codigos, nativos, nucleo  # noqa: E402
import store  # noqa: E402
import tasks  # noqa: E402

FAILS = 0


def check(name, cond, extra=""):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra else ""))


# ------------------------------------------------------------------ the fake mailbox
BUZON: list[dict] = []  # {"id", "from", "subject", "body", "html", "ts"}; newest last
PEDIDOS: list[dict] = []  # the list queries Artemis made


def correo(remitente, asunto, cuerpo, hace_s=30, html=False) -> dict:
    m = {"id": f"m{len(BUZON) + 1}", "from": remitente, "subject": asunto, "body": cuerpo, "html": html,
         "ts": time.time() - hace_s}
    BUZON.append(m)
    return m


def _b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        nuevos = sorted(BUZON, key=lambda m: -m["ts"])
        if self.headers.get("Authorization") != "Bearer tok":
            return self._send(401, {"error": {"message": "sin token"}})
        if u.path == "/gmail/gmail/v1/users/me/messages":  # the window and the sender are checked by Artemis too
            PEDIDOS.append(q)
            return self._send(200, {"messages": [{"id": m["id"]} for m in nuevos]} if nuevos else {})
        if u.path.startswith("/gmail/gmail/v1/users/me/messages/"):
            m = next(x for x in BUZON if x["id"] == u.path.rsplit("/", 1)[1])
            parte = {"mimeType": "text/html" if m["html"] else "text/plain", "body": {"data": _b64(m["body"])}}
            return self._send(200, {"id": m["id"], "internalDate": str(int(m["ts"] * 1000)), "payload": {
                "mimeType": "multipart/alternative", "parts": [parte], "headers": [
                    {"name": "From", "value": m["from"]}, {"name": "Subject", "value": m["subject"]}]}})
        if u.path == "/graph/v1.0/me/messages":
            PEDIDOS.append(q)
            desde = q.get("$filter", "").split(" ge ")[-1]
            val = [{"id": m["id"], "subject": m["subject"],
                    "from": {"emailAddress": {"name": m["from"].split(" <")[0], "address":
                                              m["from"].split("<")[-1].rstrip(">")}},
                    "receivedDateTime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(m["ts"])),
                    "body": {"contentType": "html" if m["html"] else "text", "content": m["body"]}}
                   for m in nuevos if time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(m["ts"])) >= desde]
            return self._send(200, {"value": val})
        return self._send(404, {"error": {"message": "ruta falsa " + u.path}})


SRV = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
SRV.daemon_threads = True
threading.Thread(target=SRV.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{SRV.server_address[1]}"
nucleo.BASE_PRUEBAS.update({"https://gmail.googleapis.com": B + "/gmail", "https://graph.microsoft.com": B + "/graph"})
# connected without a consent flow: the flows themselves are covered by test_conectores.py
nucleo.conectado = lambda sid: sid in ("gmail", "outlook")
nucleo._token = lambda svc, forzar=False: "tok"
codigos.CADA = 0.2


def codigo(args: dict, servicio: str = "gmail", cancel=None) -> dict:
    a = {"servicio": servicio, "accion": "codigo", "args": json.dumps({"espera": 0, **args})}
    if cancel is not None:
        a["_cancel"] = cancel
    return conectores.herramienta(a)


VERCEL = "Vercel <notifications@vercel.com>"
NOTION = "Notion Team <notify@mail.notion.so>"
PIE = "Vercel Inc., 440 N Barranca Ave #4133, Covina, CA 91723. © 2026 Vercel"


# ------------------------------------------------------------------ extraction
def test_extraccion():
    casos = [
        ("digits in the subject and alone in the body", "Your Vercel security code: 482913",
         f"Hi,\nYour Vercel security code is:\n\n482913\n\n{PIE}", "482913"),
        ("mixed-case letters (Notion), with Notion/Login around it", "Your temporary Notion login code",
         "Notion\nLogin code\nhcpVzL\nOr continue: https://www.notion.so/loginwithemail?t=ABC123xyz\n"
         "© 2026 Notion Labs, Inc.", "hcpVzL"),
        ("CamelCase-like letter code on the line after «code»", "Your temporary Notion login code",
         "Copy and paste this temporary login code:\n\nabcDef\n\nNotion Labs, Inc., 2300 Harrison St, CA 94110",
         "abcDef"),
        ("«Your code is 123-456» (3-3)", "Sign in", "Your code is 123-456", "123456"),
        ("4-4 letters with a dash", "Device", "Enter the code ABCD-EFGH on the page", "ABCD-EFGH"),
        ("Spanish", "Bienvenido", "Hola, tu código de acceso es 482913. Caduca en 10 minutos.", "482913"),
        ("code first, «code» after it (subject)", "123456 is your Instagram code", "Don't share it.", "123456"),
        ("German compound word", "Ihr Bestätigungscode", "Ihr Bestätigungscode lautet: 7G4KQ2", "7G4KQ2"),
        ("4 digits after «Security code:»", "Microsoft account", "Security code: 1234\nThanks", "1234"),
        ("Japanese", "コード", "確認コード：918273", "918273"),
        ("HTML-ish text with a footer zip and a year", "Your code", f"<p>Your code:</p><p><b>550912</b></p>{PIE}",
         "550912"),
    ]
    for nombre, asunto, cuerpo, esperado in casos:
        cuerpo = nativos._texto_html(cuerpo) if cuerpo.startswith("<") else cuerpo
        got = codigos.extraer(asunto, cuerpo)
        check(f"extract: {nombre}", got == esperado, f"{got!r}")
    nada = [
        ("a welcome mail (address, zip, order number, year)", "Welcome to Vercel",
         f"Your account is ready. Order 12345678 shipped. {PIE}"),
        ("brand names and plain words, even alone on a line", "GitHub",
         "Sign in to GitHub\nUse this code to sign in to GitHub.\nYouTube\nLinkedIn\nFAQs\nNotion\nLogin"),
        ("units and durations", "Code", "Your code expires in 10min. It is valid for 24h."),
        ("links, addresses and phone numbers", "Login", "Open https://x.com/a/123456 or write to 654321@x.com, "
                                                         "call +1 (555) 123-4567"),
    ]
    for nombre, asunto, cuerpo in nada:
        got = codigos.extraer(asunto, cuerpo)
        check(f"no code: {nombre}", got is None, f"{got!r}")


# ------------------------------------------------------------------ the action, end to end
def test_gmail_codigo():
    BUZON.clear()
    correo(VERCEL, "Your Vercel security code: 111111", f"Your Vercel security code is:\n\n111111\n\n{PIE}",
           hace_s=30 * 60)
    r = codigo({"de": "vercel"})
    check("gmail: a code older than the window (10 min) is not used", r["ok"] and "No hay ningún código de vercel"
          in r["text"] and "111111" not in r["text"], r["text"])
    check("gmail: the search asks Gmail for the window and the service",
          "after:" in PEDIDOS[-1].get("q", "") and "from:vercel" in PEDIDOS[-1].get("q", ""), str(PEDIDOS[-1]))
    r = codigo({"de": "vercel", "minutos": 60})
    check("gmail: with a wider window (minutos=60) it is found", r["ok"] and "111111" in r["text"], r["text"])
    correo(VERCEL, "Your Vercel security code: 482913", f"Hi,\nYour Vercel security code is:\n\n482913\n\n{PIE}")
    correo(NOTION, "Your temporary Notion login code", "Notion\nLogin code\nhcpVzL\nNotion Labs, Inc.", hace_s=10)
    r = codigo({"de": "vercel"})
    check("gmail: the newest code of that service (digits), its sender and age", r["ok"] and "Código: 482913" in
          r["text"] and "Vercel (vercel.com)" in r["text"] and "hace" in r["text"], r["text"])
    check("gmail: never the rest of the mail", not any(w in r["text"] for w in ("Barranca", "Hi,", "Covina", "111111")),
          r["text"])
    r = codigo({"de": "notion"})
    check("gmail: letters (Notion) by sender, not the plain words around it", r["ok"] and "Código: hcpVzL" in r["text"]
          and "Login" not in r["text"].split("(")[0], r["text"])
    r = codigo({})
    check("gmail: without «de» the newest code of any service", "hcpVzL" in r["text"], r["text"])
    correo("Banco <alertas@banco.es>", "Acceso a tu banca", "Hola, tu código de acceso es 730415. No lo compartas.",
           hace_s=5)
    r = codigo({"de": "banco"})
    check("gmail: a Spanish mail", "Código: 730415" in r["text"], r["text"])
    correo("Shop <no-reply@shop.com>", "Sign in to Shop", "Your code is 123-456", hace_s=3)
    r = codigo({"de": "shop.com"})
    check("gmail: «Your code is 123-456» comes back as 123456 (a domain as «de»)", "Código: 123456" in r["text"],
          r["text"])
    correo("Render <no-reply@render.com>", "Welcome to Render", f"Your account is ready. {PIE}", hace_s=2)
    r = codigo({"de": "render"})
    check("gmail: a mail without a code says so", r["ok"] and "No hay ningún código de render" in r["text"], r["text"])


def test_espera_y_para():
    BUZON.clear()
    threading.Timer(0.6, lambda: correo(VERCEL, "Your Vercel security code: 902114",
                                        "Your Vercel security code is:\n\n902114", hace_s=0)).start()
    t0 = time.monotonic()
    r = codigo({"de": "vercel", "espera": 5})
    dt_ = time.monotonic() - t0
    check("wait: a mail that comes a moment later is found while waiting", "902114" in r["text"] and dt_ < 3,
          f"{dt_:.1f}s {r['text']}")
    BUZON.clear()
    ev = threading.Event()
    threading.Timer(0.5, ev.set).start()
    t0 = time.monotonic()
    r = codigo({"de": "vercel", "espera": 30}, cancel=ev.is_set)
    dt_ = time.monotonic() - t0
    check("wait: «para» (the task's cancel) stops it at once", "Dejé de esperar" in r["text"] and dt_ < 2,
          f"{dt_:.1f}s {r['text']}")
    t0 = time.monotonic()
    r = codigo({"de": "vercel"})
    check("wait: espera=0 does not wait", time.monotonic() - t0 < 1 and "No hay" in r["text"], r["text"])
    check("wait: the default wait is short and capped at 60 s", codigos.ESPERA <= codigos.ESPERA_MAX == 60)
    codigos.ESPERA_MAX, viejo = 0.5, codigos.ESPERA_MAX
    try:
        t0 = time.monotonic()
        codigo({"de": "vercel", "espera": 999})
        check("wait: the cap applies to what the model asks", time.monotonic() - t0 < 2)
    finally:
        codigos.ESPERA_MAX = viejo


def test_outlook_codigo():
    BUZON.clear()
    correo(VERCEL, "Your Vercel security code: 333444", "<p>Your Vercel security code is:</p><h2>333444</h2>"
           f"<p>{PIE}</p>", hace_s=20, html=True)
    correo(VERCEL, "Your Vercel security code: 555666", "code: 555666", hace_s=40 * 60)
    r = codigo({"de": "vercel"}, servicio="outlook")
    check("outlook: the code from an HTML mail, inside the window", r["ok"] and "Código: 333444" in r["text"]
          and "555666" not in r["text"], r["text"])
    check("outlook: Graph is asked for the window, newest first", "receivedDateTime ge" in PEDIDOS[-1].get("$filter", "")
          and PEDIDOS[-1].get("$orderby") == "receivedDateTime desc", str(PEDIDOS[-1]))


# ------------------------------------------------------------------ approval and the engine tool's text
def test_categoria_y_descripcion():
    g = {"servicio": "gmail", "accion": "codigo", "args": '{"de": "vercel"}'}
    check("approval: codigo is a read (lectura)", nucleo.categoria(g) == "lectura")
    check("approval: never asks, even in manual", all(tasks.needs_confirm("conector", g, m, "read") is None
                                                       for m in ("manual", "normal", "auto")))
    check("approval: outlook codigo too", nucleo.categoria({**g, "servicio": "outlook"}) == "lectura")
    orig = conectores.conectados
    try:
        conectores.conectados = lambda: [nucleo.servicio("github")]
        sin = conectores.descripcion()
        conectores.conectados = lambda: [nucleo.servicio("gmail")]
        con = conectores.descripcion()
    finally:
        conectores.conectados = orig
    check("description: the code rule only while a mailbox is connected", conectores.CODIGO not in sin and
          conectores.CODIGO not in conectores.DESCRIPCION and con.endswith(conectores.CODIGO), con)
    check("description: gmail lists codigo(de?,minutos=10)", "codigo(de?,minutos=10)" in con, con)
    crece = len(con) - len(con.replace(conectores.CODIGO, "").replace(" codigo(de?,minutos=10)", ""))
    print(f"  description grows {crece} chars (~{crece / 3.5:.0f} tokens) only while Gmail/Outlook is connected")
    check("description: the addition stays small (<= 160 chars)", crece <= 160, str(crece))


# ------------------------------------------------------------------ privacy: the code is masked everywhere
def test_mascara():
    BUZON.clear()
    correo(VERCEL, "Your Vercel security code: 864209", "Your Vercel security code is:\n\n864209")
    r = codigo({"de": "vercel"})
    code = "864209"
    check("mask: the model gets the code (to type it)", code in r["text"])
    store.tool("t1", "conector", {"servicio": "gmail", "accion": "codigo"}, r, 12.0)
    store.tool("t1", "navegador", {"accion": "escribir", "n": 7, "texto": code}, {"text": f"Escribí {code}", "ok": True})
    store.event("log", None, f"  [t1] [ok] navegador {{\"texto\": \"{code}\"}} -> 'Escribí {code}'")
    store.task_state("t1", "done", text="entra en vercel", result=f"Listo, entré con el código {code}.")
    store.flush()
    filas = store.query("SELECT text, data FROM events WHERE kind IN ('tool', 'log')")
    todo = json.dumps(filas, ensure_ascii=False) + json.dumps(store.query("SELECT result FROM tasks"),
                                                              ensure_ascii=False)
    check("mask: tool events, args, logs and task results never hold the code", code not in todo and
          codigos.MASCARA in todo, todo[:300])
    check("mask: a clean()ed dict (telemetry, recipes) and a text", store.clean({"texto": code})["texto"] ==
          codigos.MASCARA and store.redact(f"código {code}.") == f"código {codigos.MASCARA}.")
    check("mask: only whole tokens (1864209 or a time are left alone)", store.mask_codes("1864209 y 10:45") ==
          "1864209 y 10:45")
    bench = store.mask_codes({"tareas": [{"secuencia": [{"args": {"texto": code}, "ms": 864209,
                                                         "resultado": f"Escribí {code}"}]}]})
    check("mask: the benchmark's saved results (strings only; numbers untouched)",
          code not in json.dumps(bench["tareas"][0]["secuencia"][0]["args"]) and code not in
          bench["tareas"][0]["secuencia"][0]["resultado"] and bench["tareas"][0]["secuencia"][0]["ms"] == 864209)
    try:
        import memory
    except Exception as exc:  # noqa: BLE001
        check(f"mask: memory importable ({exc})", False)
        return
    mid = memory.remember(f"El código de Vercel era {code}", "fact", data={"hice": f"escribir {code}"})
    rid = memory.record_recipe("entra en mi cuenta de vercel", [
        {"name": "conector", "args": {"servicio": "gmail", "accion": "codigo", "args": '{"de": "vercel"}'}, "ok": True},
        {"name": "navegador", "args": {"accion": "escribir", "n": 7, "texto": code}, "ok": True}], "Listo, entré.")
    store.flush()
    mem = json.dumps(store.query("SELECT text, data FROM memories"), ensure_ascii=False)
    rec = json.dumps(store.query("SELECT steps FROM recipes"), ensure_ascii=False)
    check("mask: memory (text and data) never holds the code", mid is not None and code not in mem and
          codigos.MASCARA in mem, mem[:200])
    check("mask: a recipe never holds the code", rid is not None and code not in rec, rec[:200])
    check("mask: a recipe step with a masked code is never replayed", not memory.replayable(
        "navegador", {"accion": "escribir", "texto": codigos.MASCARA}))


def test_dicho_y_mostrado():
    """engine.clean_speech (what she says and shows) and the interface's step label mask it too."""
    store.add_codes(["Qz7pLm"])
    try:
        import engine
    except Exception as exc:  # noqa: BLE001  (no desktop bindings in this interpreter: the store check above covers it)
        print(f"  (engine no importable aquí: {type(exc).__name__}; se comprueba con mask_codes)")
        dicho = store.mask_codes("Listo, entré con el código Qz7pLm.")
    else:
        dicho = engine.clean_speech("Listo, entré con el código Qz7pLm.")
    check("said/shown: the answer never says the code", "Qz7pLm" not in dicho and codigos.MASCARA in dicho, dicho)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} raised {type(exc).__name__}: {exc}", False)
    SRV.shutdown()
    store.flush()
    print("FAILS:", FAILS)
    sys.exit(1 if FAILS else 0)
