"""Conectores (aura/conectores): OAuth + PKCE with the loopback redirect, state check, refusal, timeout, refresh
(by expiry and by a 401), revoke, device code (GitHub), MCP discovery + dynamic client registration + tools
list/call (JSON and SSE, pages, session), a pasted key, the Obsidian folder, the keychain round trip, the approval
categories of risky actions and the engine tool's size. No real account, no browser, no network beyond 127.0.0.1:
one fake server plays the authorization server, the MCP server and the REST APIs; the «browser» is a function that
fetches the consent URL (the fake consents at once and redirects to Artemis's loopback page).

Run: .venv\\Scripts\\python.exe aura\\tests\\test_conectores.py   (Linux: python3 aura/tests/test_conectores.py)
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(TMP.name) / "aura.db")
os.environ["AURA_CONECTORES_DIR"] = str(Path(TMP.name) / "cfg")
os.environ["AURA_BOVEDA"] = "archivo"  # flows never touch the real keychain (the round trip below does, by name)
os.environ["AURA_GOOGLE_CLIENT_ID"] = "cliente-google-prueba"
os.environ["AURA_MICROSOFT_CLIENT_ID"] = ""
os.environ["AURA_GITHUB_CLIENT_ID"] = "cliente-github-prueba"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import conectores  # noqa: E402
from conectores import boveda, nucleo, oauth  # noqa: E402
from conectores.red import ErrorConector  # noqa: E402
import tasks  # noqa: E402

FAILS = 0


def check(name, cond, extra=""):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra else ""))


# ------------------------------------------------------------------ the fake world
S = {"clients": {}, "codes": {}, "access": {}, "refresh": {}, "revoked": [], "registros": [], "token_calls": [],
     "auth_mode": "ok", "device": {}, "sesiones": set(), "rechazar_una": set(), "api": [], "scope_pedido": []}


def _s256(v: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()


def _nuevo_token(client_id, scope="", resource="") -> dict:
    at, rt = "at-" + secrets.token_hex(6), "rt-" + secrets.token_hex(6)
    S["access"][at] = {"client_id": client_id, "scope": scope, "resource": resource}
    S["refresh"][rt] = {"client_id": client_id, "scope": scope, "resource": resource}
    return {"access_token": at, "refresh_token": rt, "token_type": "Bearer", "expires_in": 3600, "scope": scope}


TOOLS = [{"name": "search_pages", "description": "Busca páginas. Devuelve títulos.", "inputSchema": {
    "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    "annotations": {"readOnlyHint": True}},
    {"name": "send_message", "description": "Envía un mensaje.", "inputSchema": {"type": "object", "properties": {
        "to": {}, "text": {}}}},
    {"name": "create_refund", "description": "Reembolsa un pago.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "fallar", "description": "Siempre falla.", "inputSchema": {"type": "object", "properties": {}}}]


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    @property
    def base(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def _send(self, code, body=b"", ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _bearer(self) -> str:
        h = self.headers.get("Authorization", "")
        return h[7:] if h.startswith("Bearer ") else ""

    def _token_ok(self) -> bool:
        t = self._bearer()
        if t in S["rechazar_una"]:
            S["rechazar_una"].discard(t)
            return False
        return t in S["access"] or t == "clave-buena"

    # ------------------------------------------------------------ GET
    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        p = u.path
        if p == "/.well-known/oauth-protected-resource/mcp":
            return self._send(200, {"resource": self.base + "/mcp", "authorization_servers": [self.base + "/as"],
                                    "scopes_supported": ["mcp:tools"]})
        if p == "/.well-known/oauth-authorization-server/as":
            b = self.base
            return self._send(200, {"issuer": b + "/as", "authorization_endpoint": b + "/authorize",
                                    "token_endpoint": b + "/token", "registration_endpoint": b + "/register",
                                    "revocation_endpoint": b + "/revoke", "code_challenge_methods_supported": ["S256"]})
        if p.endswith("/authorize") or p.endswith("/auth"):
            return self._authorize(q)
        if p == "/v1/userinfo":
            return self._send(200, {"email": "ana@example.com"}) if self._token_ok() else self._send(401, {})
        if p == "/gh/user":
            return self._send(200, {"login": "ana-gh"}) if self._token_ok() else self._send(401, {})
        return self._api("GET", p, q)

    def _authorize(self, q):
        cid = q.get("client_id", "")
        red = q.get("redirect_uri", "")
        if cid in S["clients"] and red not in S["clients"][cid]["redirect_uris"]:
            return self._send(400, {"error": "invalid_redirect_uri"})
        if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
            return self._send(400, {"error": "pkce_required"})
        S["scope_pedido"].append(q.get("scope", ""))
        state = q.get("state", "")
        if S["auth_mode"] == "deny":
            loc = f"{red}?error=access_denied&state={state}"
        else:
            if S["auth_mode"] == "badstate":
                state = "otro-" + state
            code = "code-" + secrets.token_hex(4)
            dado = "openid email" if S["auth_mode"] == "parcial" else q.get("scope", "")  # a box left unticked
            S["codes"][code] = {"challenge": q["code_challenge"], "redirect": red, "client_id": cid,
                                "scope": dado, "resource": q.get("resource", "")}
            loc = f"{red}?code={code}&state={urllib.parse.quote(state)}"
        self.send_response(302)
        self.send_header("Location", loc)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ------------------------------------------------------------ POST
    def do_POST(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        p = u.path
        raw = self._body()
        if p == "/register":
            d = json.loads(raw)
            cid = "dcr-" + secrets.token_hex(4)
            S["clients"][cid] = d
            S["registros"].append(d)
            return self._send(201, {"client_id": cid, **d})
        if p == "/token" or p == "/login/oauth/access_token":
            f = dict(urllib.parse.parse_qsl(raw.decode()))
            S["token_calls"].append(f)
            return self._token(f)
        if p == "/revoke":
            f = dict(urllib.parse.parse_qsl(raw.decode()))
            S["revoked"].append(f.get("token"))
            S["refresh"].pop(f.get("token"), None)
            S["access"].pop(f.get("token"), None)
            return self._send(200, {})
        if p == "/login/device/code":
            f = dict(urllib.parse.parse_qsl(raw.decode()))
            dc = "dev-" + secrets.token_hex(4)
            S["device"][dc] = {"ok": False, "client_id": f.get("client_id"), "scope": f.get("scope")}
            return self._send(200, {"device_code": dc, "user_code": "ABCD-1234", "interval": 1, "expires_in": 60,
                                    "verification_uri": self.base + "/login/device"})
        if p == "/login/device/aprobar":
            for d in S["device"].values():
                d["ok"] = True
            return self._send(200, {})
        if p == "/mcp":
            return self._mcp(raw)
        return self._api("POST", p, {}, raw)

    def _token(self, f):
        g = f.get("grant_type")
        if g == "authorization_code":
            c = S["codes"].pop(f.get("code", ""), None)
            if not c or _s256(f.get("code_verifier", "")) != c["challenge"] or f.get("redirect_uri") != c["redirect"] \
                    or f.get("client_id") != c["client_id"]:
                return self._send(400, {"error": "invalid_grant"})
            return self._send(200, _nuevo_token(c["client_id"], c["scope"], c["resource"]))
        if g == "refresh_token":
            r = S["refresh"].pop(f.get("refresh_token", ""), None)
            if not r:
                return self._send(400, {"error": "invalid_grant"})
            return self._send(200, _nuevo_token(r["client_id"], r["scope"], r["resource"]))
        if g == "urn:ietf:params:oauth:grant-type:device_code":
            d = S["device"].get(f.get("device_code", ""))
            if not d:
                return self._send(400, {"error": "expired_token"})
            d["polls"] = d.get("polls", 0) + 1
            if not d["ok"] or d["polls"] == 1:  # pending at least once, then approved by the «user»
                return self._send(200, {"error": "authorization_pending"})
            tok = _nuevo_token(d["client_id"], d["scope"])
            tok.pop("refresh_token")
            tok.pop("expires_in")
            return self._send(200, tok)
        return self._send(400, {"error": "unsupported_grant_type"})

    def _mcp(self, raw):
        if not self._token_ok():
            return self._send(401, {"error": "unauthorized"}, headers={
                "WWW-Authenticate": f'Bearer resource_metadata="{self.base}/.well-known/oauth-protected-resource/mcp",'
                                    f' scope="mcp:tools"'})
        msg = json.loads(raw)
        m = msg.get("method")
        if m == "initialize":
            sid = "ses-" + secrets.token_hex(4)
            S["sesiones"].add(sid)
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {
                "protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "falso"}}},
                headers={"Mcp-Session-Id": sid})
        if self.headers.get("Mcp-Session-Id") not in S["sesiones"]:
            return self._send(404, {"error": "sin sesión"})
        if "id" not in msg:
            return self._send(202, b"")
        if m == "tools/list":
            cur = (msg.get("params") or {}).get("cursor")
            if not cur:  # first page as an SSE stream, with a notification before the answer
                ev = (f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'method': 'notifications/message'})}\n\n"
                      f"data: {json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': {'tools': TOOLS[:2], 'nextCursor': 'p2'}})}\n\n")
                return self._send(200, ev, ctype="text/event-stream")
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": TOOLS[2:]}})
        if m == "tools/call":
            pa = msg.get("params") or {}
            if pa.get("name") == "fallar":
                return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {
                    "content": [{"type": "text", "text": "no se pudo"}], "isError": True}})
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {
                "content": [{"type": "text", "text": f"{pa.get('name')}: {json.dumps(pa.get('arguments'))}"}]}})
        return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "no"}})

    # ------------------------------------------------------------ fake REST APIs
    def do_DELETE(self):  # noqa: N802
        return self._api("DELETE", urllib.parse.urlsplit(self.path).path, {})

    def _api(self, method, p, q, raw=b""):
        if not self._token_ok():
            return self._send(401, {"error": {"message": "token inválido"}})
        S["api"].append((method, p, self._bearer()))
        if p == "/gmail/gmail/v1/users/me/messages" and method == "GET" and "older_than:1d" in str(q):
            if "in:sent" in str(q):
                return self._send(200, {"messages": [{"id": "m7"}]})
            return self._send(200, {"messages": [{"id": "m7"}]} if "martarey" in str(q) or "luis" in str(q) else {})
        if p == "/gmail/gmail/v1/users/me/messages/m7" and method == "GET":
            return self._send(200, {"id": "m7", "labelIds": ["SENT"], "payload": {"headers": [
                {"name": "To", "value": "Yo <martarey@example.com>"}, {"name": "Subject", "value": "Copia"}]}})
        if p == "/gmail/gmail/v1/users/me/messages" and method == "GET" and "copia" in str(q):
            return self._send(200, {"messages": [{"id": "m7"}]})
        if p == "/gmail/gmail/v1/users/me/messages" and method == "GET":
            return self._send(200, {"messages": [{"id": "m1"}, {"id": "m2"}]})
        if p == "/gmail/gmail/v1/users/me/labels/INBOX" and method == "GET":
            return self._send(200, {"id": "INBOX", "messagesTotal": 120, "messagesUnread": 37, "threadsUnread": 30})
        if p.startswith("/gmail/gmail/v1/users/me/messages/m") and method == "GET":
            i = p.rsplit("/", 1)[1]
            body = base64.urlsafe_b64encode("Hola Ana,\nla factura va adjunta.".encode()).decode()
            return self._send(200, {"id": i, "threadId": "t1", "labelIds": ["UNREAD"] if i == "m1" else [],
                                    "snippet": "la factura va", "payload": {"mimeType": "text/plain", "headers": [
                                        {"name": "From", "value": "Luis <luis@x.com>"},
                                        {"name": "Subject", "value": f"Factura {i}"},
                                        {"name": "Date", "value": "Sat, 20 Dec 2026 10:00:00 +0000"},
                                        {"name": "Message-ID", "value": f"<{i}@x>"}], "body": {"data": body}}})
        if p == "/gmail/gmail/v1/users/me/messages/send":
            d = json.loads(raw)
            S["enviado"] = base64.urlsafe_b64decode(d["raw"]).decode()
            return self._send(200, {"id": "s1"})
        if p == "/gapi/calendar/v3/calendars/primary/events" and method == "POST":
            d = json.loads(raw)
            S["evento"] = d
            return self._send(200, {"id": "e1", "summary": d["summary"], "start": d["start"]})
        if p == "/gh/user/repos":
            return self._send(200, [{"full_name": "ana/aura", "private": True, "stargazers_count": 3,
                                     "open_issues_count": 1, "pushed_at": "2026-12-20T10:00:00Z"}])
        if p == "/render/v1/services":
            return self._send(200, [{"service": {"id": "srv-1", "name": "web", "type": "web_service",
                                                 "suspended": "not_suspended", "serviceDetails": {"url": "https://w"}}}])
        return self._send(404, {"error": {"message": "ruta falsa " + p}})


SRV = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
SRV.daemon_threads = True
threading.Thread(target=SRV.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{SRV.server_address[1]}"
nucleo.BASE_PRUEBAS.update({"https://accounts.google.com": B, "https://oauth2.googleapis.com": B,
                            "https://openidconnect.googleapis.com": B, "https://gmail.googleapis.com": B + "/gmail",
                            "https://www.googleapis.com": B + "/gapi", "https://github.com": B,
                            "https://api.github.com": B + "/gh", "https://api.render.com": B + "/render"})


def navegador(url: str) -> None:
    """The user's browser, headless: open the consent URL; the fake consents and redirects to Artemis's loopback."""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            navegador.ultima = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:  # a browser just shows the error page
        navegador.ultima = e.read().decode("utf-8", "replace")


navegador.ultima = ""


def catalogo_de_prueba():
    """The real catalogue plus a fake MCP service pointing at the fake server."""
    cat = json.loads((Path(conectores.__file__).parent / "catalogo.json").read_text("utf-8"))
    cat["servicios"].append({"id": "falso_mcp", "nombre": "MCP de prueba", "grupo": "Pruebas", "via": "mcp",
                             "url": B + "/mcp", "auth": "dcr"})
    cat["servicios"].append({"id": "falso_clave", "nombre": "MCP con clave", "grupo": "Pruebas", "via": "mcp",
                             "url": B + "/mcp", "auth": "clave", "clave_url": B + "/claves"})
    f = Path(TMP.name) / "catalogo.json"
    f.write_text(json.dumps(cat), "utf-8")
    os.environ["AURA_CONECTORES_CATALOGO"] = str(f)
    nucleo.recargar_catalogo()


catalogo_de_prueba()
nucleo.ABRIR = lambda url: None  # never the real browser


# ------------------------------------------------------------------ tests
def test_pkce_y_loopback():
    v, c = oauth.pkce()
    check("pkce: verifier 43–128 chars, S256 challenge", 43 <= len(v) <= 128 and c == _s256(v))
    lp = oauth.Loopback(servicio="Prueba")
    check("loopback: 127.0.0.1 with a random port", lp.redirect_uri.startswith("http://127.0.0.1:") and lp.puerto > 0)
    lp.state = "s1"
    try:
        urllib.request.urlopen(lp.redirect_uri + "?code=x&state=malo", timeout=5)
        status = 200
    except urllib.error.HTTPError as e:
        status = e.code
    res = lp.esperar(5)
    check("loopback: a wrong state is refused (400) and reported", status == 400 and res.get("error") == "state")
    lp2 = oauth.Loopback()
    lp2.state = "s2"
    t0 = time.monotonic()
    try:
        lp2.esperar(1.0)
        check("loopback: time limit", False)
    except ErrorConector as e:
        check("loopback: time limit ends the wait with a Spanish reason", "tiempo" in str(e) and
              time.monotonic() - t0 < 3)


def test_google_oauth_pkce_refresh_revoke():
    S["auth_mode"] = "ok"
    reg = types.SimpleNamespace(TOOLS={}, TOOL_CLASS={}, THREAD_SAFE=set())
    conectores.register(reg)
    check("description: nothing connected = the base, and it says none is linked",
          reg.TOOLS["conector"][1] == conectores.DESCRIPCION + conectores.NINGUNO)
    msg = nucleo.conectar("gmail", abrir=navegador, timeout=20)
    check("google: Gmail connects through PKCE + loopback", nucleo.conectado("gmail") and "ana@example.com" in msg, msg)
    check("google: the loopback page says «Conectado, ya puedes cerrar esta pestaña»",
          "Conectado, ya puedes cerrar esta pestaña" in navegador.ultima)
    tc = [c for c in S["token_calls"] if c.get("grant_type") == "authorization_code"][-1]
    check("google: code exchanged with code_verifier, no secret", tc.get("code_verifier") and "client_secret" not in tc)
    tok = boveda.leer_json("google")
    check("google: token kept in the vault, with expires_at", bool(tok and tok.get("refresh_token") and tok.get("expires_at")))
    raw = b"".join(f.read_bytes() for f in (Path(TMP.name) / "cfg" / "boveda").glob("*.bin"))
    check("vault: no token in clear on disk", tok["access_token"].encode() not in raw and b"refresh" not in raw)
    est = (Path(TMP.name) / "cfg" / "conectores.json").read_text("utf-8")
    check("state file: no token in it", tok["access_token"] not in est and tok["refresh_token"] not in est)
    # Calendar on the same account: one consent with the union of scopes
    nucleo.conectar("gcalendar", abrir=navegador, timeout=20)
    sc = S["scope_pedido"][-1]
    check("google: second service asks the union of scopes", "gmail.modify" in sc and "calendar.events" in sc, sc)
    d = reg.TOOLS["conector"][1]
    check("description follows the connection: gmail and gcalendar with their read arguments, one call away",
          "gmail: buscar(q,max) contar(q?)" in d and "gcalendar: proximos(dias=7,max,q?)" in d and "enviar" in d, d)
    # actions
    r = conectores.herramienta({"servicio": "gmail", "accion": "contar", "args": '{"q": "is:unread"}'})
    check("gmail contar: unread in the inbox, exact, from the label (no message read)",
          r["ok"] and "37 correos" in r["text"] and S["api"][-1][1].endswith("/labels/INBOX"), r["text"])
    r = conectores.herramienta({"servicio": "gmail", "accion": "contar", "args": '{"q": "from:luis"}'})
    check("gmail contar: a search counts its ids", r["ok"] and r["text"].startswith("2 correos"), r["text"])
    r = conectores.herramienta({"servicio": "gmail", "accion": "buscar", "args": '{"q": "is:unread"}'})
    check("gmail buscar: lists ids, sender, subject, unread", r["ok"] and "m1" in r["text"] and "Factura m1" in r["text"]
          and "NO LEÍDO" in r["text"], r["text"][:200])
    r = conectores.herramienta({"servicio": "gmail", "accion": "leer", "args": {"id": "m1"}})
    check("gmail leer: headers and body", r["ok"] and "la factura va adjunta" in r["text"] and "Asunto: Factura m1" in r["text"])
    r = conectores.herramienta({"servicio": "gmail", "accion": "enviar",
                                "args": json.dumps({"para": "luis@x.com", "asunto": "Hola", "texto": "Gracias"})})
    check("gmail enviar: a MIME message to the recipient", r["ok"] and "To: luis@x.com" in S.get("enviado", "") and
          "Gracias" in S.get("enviado", ""), r["text"])
    def manda(para, accion="enviar", **k):
        S.pop("enviado", None)
        return conectores.herramienta({"servicio": "gmail", "accion": accion, "args": {
            "para": para, "asunto": "Prueba", "texto": "Hola", **k}})
    r = manda("martarrei@example.com", confirmada="si")
    check("gmail enviar: «confirmada» before being warned does not count", not r["ok"] and "enviado" not in S, r["text"])
    for mal in ("martarrei@example.com", "martarei@example.com", "Marta Rey <marttarey@example.com>"):
        r = manda(mal)
        check(f"gmail enviar: a misheard address ({mal}) goes nowhere and names the known one",
              not r["ok"] and "martarey@example.com" in r["text"] and "enviado" not in S, r["text"])
    r = manda("martarrei@example.com", "borrador")
    check("gmail borrador: the same check", not r["ok"] and "martarey@example.com" in r["text"], r["text"])
    r = manda("martarey@example.com")
    check("gmail enviar: the known one goes, said without claiming it arrived", r["ok"] and "enviado" in S and
          "si llegó no se ve" in r["text"], r["text"])
    r = manda("martarei@example.com", confirmada="si")
    check("gmail enviar: another person who sounds the same, once confirmed", r["ok"] and "enviado" in S, r["text"])
    r = manda("marta.ruiz@otra.com")
    check("gmail enviar: a new address that sounds like none goes at once", r["ok"] and "enviado" in S, r["text"])
    r = conectores.herramienta({"servicio": "gmail", "accion": "buscar", "args": {"q": "copia"}})
    check("gmail buscar: his own sent copy says so", "ENVIADO desde esta cuenta a" in r["text"], r["text"])
    r = conectores.herramienta({"servicio": "calendario de google", "accion": "crear",
                                "args": {"titulo": "Dentista", "inicio": "2026-12-22 10:00"}})
    ev = S.get("evento") or {}
    ini, fin = (ev.get("start") or {}).get("dateTime", ""), (ev.get("end") or {}).get("dateTime", "")
    check("calendar crear: local time with offset, 1 h by default", r["ok"] and ev.get("summary") == "Dentista" and
          bool(re.search(r"[+-]\d\d:\d\d$", ini)) and "T10:00" in ini and "T11:00" in fin, f"{ini} {fin}")
    # refresh by expiry
    tok = boveda.leer_json("google")
    tok["expires_at"] = int(time.time()) - 10
    boveda.guardar_json("google", tok)
    viejo = tok["access_token"]
    r = conectores.herramienta({"servicio": "gmail", "accion": "buscar"})
    nuevo = boveda.leer_json("google")
    check("refresh: an expired token is renewed before the call", r["ok"] and nuevo["access_token"] != viejo
          and S["api"][-1][2] == nuevo["access_token"])
    check("refresh: the rotated refresh token is stored", nuevo["refresh_token"] != tok["refresh_token"])
    # refresh after a 401 (revoked early by the provider)
    S["rechazar_una"].add(nuevo["access_token"])
    r = conectores.herramienta({"servicio": "gmail", "accion": "buscar"})
    check("refresh: a 401 refreshes once and retries", r["ok"] and boveda.leer_json("google")["access_token"] !=
          nuevo["access_token"], r["text"][:120])
    # disconnect: the account stays while Calendar uses it, then is revoked
    rt = boveda.leer_json("google")["refresh_token"]
    m1 = nucleo.desconectar("gmail")
    check("disconnect: Gmail off, the grant kept for Calendar", not nucleo.conectado("gmail") and
          boveda.leer_json("google") and "Google Calendar" in m1 and rt not in S["revoked"], m1)
    m2 = nucleo.desconectar("gcalendar")
    check("disconnect: last service revokes at the provider and deletes the vault entry",
          rt in S["revoked"] and boveda.leer_json("google") is None and "retiró" in m2, m2)
    r = conectores.herramienta({"servicio": "gmail", "accion": "buscar"})
    check("after disconnect: a call says it is not connected", not r["ok"] and "no está conectado" in r["text"])
    check("description: back to the base after disconnecting", reg.TOOLS["conector"][1] == conectores.DESCRIPCION + conectores.NINGUNO)
    import engine  # noqa: PLC0415
    check("live state: nothing linked is said each turn", "ninguna, ni Gmail" in engine.cuentas(), engine.cuentas())
    nucleo._set_st("gmail", {"conectado": True})
    check("live state: a linked account is named", "Gmail" in engine.cuentas() and "ninguna" not in engine.cuentas(), engine.cuentas())
    nucleo._set_st("gmail", None)


def test_oauth_rechazos():
    S["auth_mode"] = "deny"
    try:
        nucleo.conectar("gtasks", abrir=navegador, timeout=10)
        check("refusal: access_denied", False)
    except ErrorConector as e:
        check("refusal: «Cancelaste el permiso» and nothing stored", "Cancelaste" in str(e) and
              not nucleo.conectado("gtasks") and boveda.leer_json("google") is None, str(e))
    S["auth_mode"] = "badstate"
    try:
        nucleo.conectar("gtasks", abrir=navegador, timeout=10)
        check("state mismatch refused", False)
    except ErrorConector as e:
        check("state mismatch: refused, nothing exchanged", "no corresponde" in str(e) and not nucleo.conectado("gtasks"),
              str(e))
    S["auth_mode"] = "parcial"
    navegador.ultima = ""
    try:
        nucleo.conectar("gtasks", abrir=navegador, timeout=20)
        check("fewer permissions than asked: refused", False)
    except ErrorConector as e:
        check("fewer permissions than asked: refused, not connected", "no dio permiso" in str(e) and
              not nucleo.conectado("gtasks"), str(e))
    check("fewer permissions: the browser page tells the truth (no «Conectado»)",
          "No se conectó" in navegador.ultima and "no dio permiso" in navegador.ultima
          and "Conectado, ya puedes" not in navegador.ultima, navegador.ultima[-200:])
    boveda.borrar("google")
    S["auth_mode"] = "ok"
    try:
        nucleo.conectar("gtasks", abrir=lambda u: None, timeout=1.2)
        check("no answer: times out", False)
    except ErrorConector as e:
        check("no answer in the browser: times out cleanly", "tiempo" in str(e))
    ok, por = nucleo.disponible(nucleo.servicio("outlook"))
    check("no BizzGrowth app yet (Microsoft): the row says why", not ok and "Microsoft" in por, por)


def test_github_dispositivo():
    avisos = []

    def abrir(url):
        urllib.request.urlopen(urllib.request.Request(B + "/login/device/aprobar", data=b"", method="POST"), timeout=5)

    msg = nucleo.conectar("github", abrir=abrir, avisar=avisos.append, timeout=30)
    check("github: device flow tells the code", any("ABCD-1234" in a for a in avisos), str(avisos))
    check("github: connected as its login", nucleo.conectado("github") and "ana-gh" in msg, msg)
    tc = [c for c in S["token_calls"] if c.get("grant_type", "").endswith("device_code")]
    check("github: polled (pending, then token) with no secret", len(tc) >= 2 and all("client_secret" not in c for c in tc))
    r = conectores.herramienta({"servicio": "github", "accion": "repos"})
    check("github repos", r["ok"] and "ana/aura" in r["text"], r["text"])
    m = nucleo.desconectar("github")
    check("github: disconnect says where to remove the app (no revoke without secret)",
          "github.com/settings/applications" in m and boveda.leer_json("github") is None, m)


def test_mcp_dcr():
    S["registros"].clear()
    msg = nucleo.conectar("falso_mcp", abrir=navegador, timeout=20)
    reg = S["registros"][-1] if S["registros"] else {}
    check("mcp: 401 → resource metadata → AS metadata → dynamic registration", reg.get("token_endpoint_auth_method")
          == "none" and reg.get("redirect_uris", [""])[0].startswith("http://127.0.0.1:"), str(reg))
    check("mcp: connected", nucleo.conectado("falso_mcp"), msg)
    tc = [c for c in S["token_calls"] if c.get("grant_type") == "authorization_code"][-1]
    check("mcp: token request carries the resource (RFC 8707)", tc.get("resource") == B + "/mcp", tc.get("resource"))
    st = nucleo._st("falso_mcp")
    check("mcp: tool list (SSE page + JSON page) cached without secrets", [t["n"] for t in st.get("herramientas", [])]
          == ["search_pages", "send_message", "create_refund", "fallar"])
    r = conectores.herramienta({"servicio": "falso_mcp", "accion": "herramientas"})
    check("mcp: herramientas lists name(params): description", r["ok"] and "search_pages(query): Busca páginas." in r["text"],
          r["text"])
    r = conectores.herramienta({"servicio": "falso_mcp", "accion": "search_pages", "args": '{"query": "plan"}'})
    check("mcp: tools/call returns its text", r["ok"] and '"query": "plan"' in r["text"], r["text"])
    r = conectores.herramienta({"servicio": "falso_mcp", "accion": "fallar"})
    check("mcp: isError comes back as a failure", not r["ok"] and "no se pudo" in r["text"])
    S["sesiones"].clear()  # the server forgot the session: the client starts a new one
    r = conectores.herramienta({"servicio": "falso_mcp", "accion": "search_pages", "args": '{"query": "x"}'})
    check("mcp: expired session (404) → new initialize, same call works", r["ok"], r["text"])
    # an expired access token: refreshed with the registered client
    tok = boveda.leer_json("falso_mcp")
    tok["expires_at"] = 1
    boveda.guardar_json("falso_mcp", tok)
    nucleo._clientes_mcp.clear()
    r = conectores.herramienta({"servicio": "falso_mcp", "accion": "search_pages", "args": '{"query": "y"}'})
    check("mcp: expired token refreshed with the dynamic client", r["ok"] and
          boveda.leer_json("falso_mcp")["access_token"] != tok["access_token"])
    rt = boveda.leer_json("falso_mcp")["refresh_token"]
    nucleo.desconectar("falso_mcp")
    check("mcp: disconnect revokes at the AS's revocation endpoint", rt in S["revoked"])


def test_mcp_clave():
    try:
        nucleo.conectar("falso_clave", clave="clave-mala")
        check("mcp key: a bad key is refused", False)
    except ErrorConector as e:
        check("mcp key: a bad key is refused and not kept", "no aceptó" in str(e) and boveda.leer_json("falso_clave") is None)
    nucleo.conectar("falso_clave", clave="clave-buena")
    r = conectores.herramienta({"servicio": "falso_clave", "accion": "send_message", "args": {"to": "x", "text": "hola"}})
    check("mcp key: Bearer key works", r["ok"] and nucleo.conectado("falso_clave"), r["text"])
    m = nucleo.desconectar("falso_clave")
    check("mcp key: disconnect forgets it and says to delete it at the service", "bórrala" in m and
          boveda.leer_json("falso_clave") is None, m)


def test_render_clave():
    try:
        nucleo.conectar("render", clave="rnd_mala")
        check("render: bad key refused", False)
    except ErrorConector as e:
        check("render: a bad key fails its check (401) and is not kept", "401" in str(e) and
              boveda.leer_json("render") is None, str(e))
    nucleo.conectar("render", clave="clave-buena")
    r = conectores.herramienta({"servicio": "render", "accion": "servicios"})
    check("render servicios", r["ok"] and "srv-1 · web" in r["text"], r["text"])
    nucleo.desconectar("render")


def test_obsidian():
    v = Path(TMP.name) / "boveda obsidian"
    (v / "Proyectos").mkdir(parents=True)
    (v / "Proyectos" / "Artemis.md").write_text("Ideas para Artemis\nconectores por API\n", "utf-8")
    (v / ".obsidian").mkdir()
    (v / ".obsidian" / "secreto.md").write_text("no", "utf-8")
    nucleo.conectar("obsidian", carpeta=str(v))
    r = conectores.herramienta({"servicio": "obsidian", "accion": "buscar", "args": '{"q": "conectores"}'})
    check("obsidian buscar: finds the note and the line, skips .obsidian", r["ok"] and "Proyectos/Artemis.md" in r["text"]
          and "secreto" not in r["text"], r["text"])
    r = conectores.herramienta({"servicio": "obsidian", "accion": "crear", "args": {"titulo": "Compra", "texto": "pan"}})
    check("obsidian crear", r["ok"] and (v / "Compra.md").read_text("utf-8") == "pan")
    conectores.herramienta({"servicio": "obsidian", "accion": "anadir", "args": {"nota": "Compra", "texto": "leche"}})
    check("obsidian añadir", (v / "Compra.md").read_text("utf-8") == "pan\nleche\n")
    r = conectores.herramienta({"servicio": "obsidian", "accion": "leer", "args": {"nota": "../../fuera"}})
    check("obsidian: a note outside the vault is refused", not r["ok"])
    r = conectores.herramienta({"servicio": "obsidian", "accion": "crear",
                                "args": {"titulo": "x", "texto": "y", "carpeta": "../../fuera"}})
    check("obsidian: a folder outside the vault is refused", not r["ok"])
    nucleo.desconectar("obsidian")


def test_boveda_sistema():
    """The real keychain of this system, with a test-only name that is deleted at the end."""
    nombre = "prueba-conectores-" + secrets.token_hex(4)
    largo = "x" * 6100 + "ñ"  # more than two Credential Manager blobs
    if sys.platform == "win32":
        try:
            boveda._win_guardar(nombre, largo)
            check("credential manager: long value round trip (3 parts)", boveda._win_leer(nombre) == largo)
            boveda._win_guardar(nombre, "corto")
            check("credential manager: overwrite with a short value drops old parts",
                  boveda._win_leer(nombre) == "corto" and boveda._w_leer(boveda.PREFIJO + nombre + "/2") is None)
        finally:
            boveda._win_borrar(nombre)
        check("credential manager: deleted", boveda._win_leer(nombre) is None)
    elif boveda._secret_mod():
        try:
            boveda.ESPERA_LLAVERO = 4
            boveda._sec_guardar(nombre, largo)
            hay = True
        except Exception:  # noqa: BLE001  (a session whose keychain has no default collection)
            hay = False
        if hay:
            check("secret service: round trip", boveda._sec_leer(nombre) == largo)
            boveda._sec_borrar(nombre)
            check("secret service: deleted", boveda._sec_leer(nombre) is None)
        real, boveda._backend = boveda._backend, "secret"
        guarda, boveda._sec_guardar = boveda._sec_guardar, lambda *a: (_ for _ in ()).throw(OSError("sin colección"))
        try:
            boveda.guardar(nombre, largo)
            check("a keychain that refuses: the encrypted file keeps it", boveda.leer(nombre) == largo)
            boveda.borrar(nombre)
            check("and it is deleted", boveda._arch_leer(nombre) is None)
        finally:
            boveda._backend, boveda._sec_guardar = real, guarda
    else:
        print("  (sin Secret Service en este sistema: Artemis usa el archivo cifrado; probado abajo)")
    # the encrypted file (forced in this test run)
    boveda.guardar(nombre, largo)
    check("file vault: round trip", boveda.leer(nombre) == largo)
    f = boveda._archivo(nombre)
    if sys.platform != "win32":
        check("file vault: 0600 file, 0700 folder", (f.stat().st_mode & 0o777) == 0o600 and
              (f.parent.stat().st_mode & 0o777) == 0o700)
    b = bytearray(f.read_bytes())
    b[-5] ^= 1
    f.write_bytes(bytes(b))
    check("file vault: an altered file reads as missing", boveda.leer(nombre) is None)
    boveda.borrar(nombre)
    k = secrets.token_bytes(32)
    check("cipher: stdlib HMAC-CTR + MAC round trip", boveda.descifrar(k, boveda.cifrar(k, b"hola", False)) == b"hola")
    import importlib.util
    if importlib.util.find_spec("cryptography"):
        check("cipher: AES-GCM round trip", boveda.descifrar(k, boveda.cifrar(k, b"hola", True)) == b"hola")
    else:
        print("  (sin «cryptography»: solo el cifrado de la biblioteca estándar)")


def test_categorias_aprobacion():
    nucleo._set_st("falso_mcp", {"conectado": True, "herramientas": [nucleo._resumen_tool(t) for t in TOOLS]})

    def nc(args, mode):
        return tasks.needs_confirm("conector", args, mode, "read")
    g = {"servicio": "gmail"}
    check("approval: gmail buscar never asks (normal)", nc({**g, "accion": "buscar"}, "normal") is None)
    check("approval: gmail enviar asks in normal (enviar)", nc({**g, "accion": "enviar"}, "normal") == "enviar")
    check("approval: gmail enviar does not ask in auto", nc({**g, "accion": "enviar"}, "auto") is None)
    check("approval: gmail borrador asks only in manual (cuenta_cambio)", nc({**g, "accion": "borrador"}, "manual")
          == "cuenta_cambio" and nc({**g, "accion": "borrador"}, "normal") is None)
    check("approval: gmail papelera asks in normal", nc({**g, "accion": "papelera"}, "normal") == "papelera")
    cal = {"servicio": "gcalendar", "accion": "crear"}
    check("approval: event with guests = enviar", nc({**cal, "args": '{"invitados": "a@b.c"}'}, "normal") == "enviar")
    check("approval: event alone does not ask in normal", nc({**cal, "args": '{"titulo": "x"}'}, "normal") is None)
    check("approval: connecting only opens the page where he accepts (never an extra question outside manual)",
          nc({"servicio": "notion", "accion": "conectar"}, "normal") is None)
    f = {"servicio": "falso_mcp"}
    check("approval: MCP refund = dinero, asks in auto", nc({**f, "accion": "create_refund"}, "auto") == "dinero")
    check("approval: MCP send_message = enviar", nc({**f, "accion": "send_message"}, "normal") == "enviar")
    check("approval: MCP read-only tool never asks", nc({**f, "accion": "search_pages"}, "manual") is None)
    check("approval: MCP unknown tool asks in normal", nc({**f, "accion": "foo"}, "normal") == "desconocida")
    check("approval: MCP delete = borrado_permanente, asks in auto",
          nc({**f, "accion": "delete_page"}, "auto") == "borrado_permanente")
    check("approval: listing services never asks", nc({}, "manual") is None)
    check("approval: the Claude channel cannot use connectors",
          not tasks.claude_allowed("conector", {**g, "accion": "buscar"}))
    k1 = tasks.rule_key("conector", {**g, "accion": "enviar"}, "enviar")
    k2 = tasks.rule_key("conector", {"servicio": "outlook", "accion": "enviar"}, "enviar")
    check("«Siempre»: per service and action", k1 != k2 and "gmail.enviar" in k1, k1)
    check("approval card line", conectores.describir({**g, "accion": "enviar", "args": {"para": "ana@x.com"}})
          == "Gmail · enviar: para ana@x.com")
    nucleo._set_st("falso_mcp", None)


def test_herramienta_y_registro():
    spec = {"type": "function", "function": {"name": "conector", "description": conectores.DESCRIPCION,
                                             "parameters": conectores.PARAMS}}
    n = len(json.dumps(spec, ensure_ascii=False, separators=(",", ":")))
    print(f"  conector spec: {n} chars ~ {n / 3.5:.0f} tokens")
    check("engine tool: one compact spec (<= 330 chars)", n <= 330, str(n))
    d = types.SimpleNamespace(TOOLS={}, TOOL_CLASS={}, THREAD_SAFE=set())
    conectores.register(d)
    check("register: tool, read class, thread-safe", "conector" in d.TOOLS and d.TOOL_CLASS["conector"] == "read"
          and "conector" in d.THREAD_SAFE)
    r = conectores.herramienta({})
    check("no service: lists what can be connected", r["ok"] and "notion" in r["text"])
    r = conectores.herramienta({"servicio": "noexiste"})
    check("unknown service: says so", not r["ok"] and "No conozco" in r["text"])
    r = conectores.herramienta({"servicio": "notion", "accion": "buscar"})
    check("not connected: says how to connect", not r["ok"] and "conectar" in r["text"])
    r = conectores.herramienta({"servicio": "Google Keep", "accion": "conectar"})
    check("unavailable service: says why", not r["ok"] and "Keep" in r["text"])
    abiertas = []
    nucleo.ABRIR = abiertas.append
    r = conectores.herramienta({"servicio": "render", "accion": "conectar"})
    check("key service by voice: opens the key page, points to Ajustes, never asks the key aloud",
          "Ajustes" in r["text"] and "Nunca" in r["text"] and abiertas == [nucleo.servicio("render")["clave_url"]],
          r["text"])
    # every catalogue entry is well formed
    cat = nucleo.catalogo()
    malos = [s["id"] for s in cat["servicios"] if s["via"] not in ("mcp", "oauth", "clave", "local", "no")
             or (s["via"] == "mcp" and not s.get("url")) or (s["via"] == "oauth" and s.get("proveedor") not in
                                                               cat["proveedores"])
             or (s.get("adaptador") and s["adaptador"] not in __import__("conectores.nativos").nativos.ACCIONES)]
    check("catalogue: every service well formed", not malos, str(malos))
    check("catalogue: no client secret in the repo", "client_secret" not in json.dumps(cat) and
          all(not p.get("secreto") for p in cat["proveedores"].values()))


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
    print("FAILS:", FAILS)
    sys.exit(1 if FAILS else 0)
