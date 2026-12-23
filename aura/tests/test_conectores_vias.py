"""Conectores: the routes added for the services that had none (20/12/2026). An MCP server that answers without a
token until the user connects and accepts Artemis by its client metadata document (CIMD, no registration: Shopify's
setup.shopify.com/mcp), personal keys for Asana (Bearer), HubSpot (service key, Bearer) and Figma (X-Figma-Token),
Spotify's OAuth + PKCE (public client, no secret) and its player, and the catalogue entries of the nine services
(sources, reasons, what BizzGrowth must register, no secret). One fake server on 127.0.0.1 plays every service; the
«browser» fetches the consent URL and the fake consents at once. No real account, no network beyond 127.0.0.1.

Run: .venv\\Scripts\\python.exe aura\\tests\\test_conectores_vias.py   (Linux: python3 aura/tests/test_conectores_vias.py)
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(TMP.name) / "aura.db")
os.environ["AURA_CONECTORES_DIR"] = str(Path(TMP.name) / "cfg")
os.environ["AURA_BOVEDA"] = "archivo"  # never the real keychain
os.environ["AURA_SPOTIFY_CLIENT_ID"] = "cliente-spotify-prueba"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import conectores  # noqa: E402
from conectores import boveda, nativos, nucleo  # noqa: E402
from conectores.red import ErrorConector  # noqa: E402
import tasks  # noqa: E402

FAILS = 0
CIMD = "https://bizzgrowth.example/aura/cliente.json"


def check(name, cond, extra=""):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra else ""))


S = {"codes": {}, "access": {}, "refresh": {}, "auth": [], "token_calls": [], "api": [], "sin_dispositivo": False,
     "sonando": False}


def _s256(v: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()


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

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            return json.loads(raw) if raw.strip() else {}
        except ValueError:
            return dict(urllib.parse.parse_qsl(raw.decode()))

    def _bearer(self):
        h = self.headers.get("Authorization", "")
        return h[7:] if h.startswith("Bearer ") else ""

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        p = u.path
        if p == "/.well-known/oauth-protected-resource/shop/mcp":
            return self._send(200, {"resource": self.base + "/shop/mcp", "authorization_servers": [self.base + "/shopauth"],
                                    "scopes_supported": ["read_all_orders", "write_products"]})
        if p == "/.well-known/oauth-authorization-server/shopauth":
            b = self.base + "/shopauth"
            return self._send(200, {"issuer": b, "authorization_endpoint": b + "/oauth/authorize",
                                    "token_endpoint": b + "/oauth/token", "revocation_endpoint": b + "/oauth/revoke",
                                    "client_id_metadata_document_supported": True,
                                    "token_endpoint_auth_methods_supported": ["none"],
                                    "code_challenge_methods_supported": ["S256"]})  # no registration_endpoint
        if p in ("/shopauth/oauth/authorize", "/spaccounts/authorize"):
            return self._authorize(q)
        return self._api("GET", p, q, {})

    def do_PUT(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        return self._api("PUT", u.path, dict(urllib.parse.parse_qsl(u.query)), self._body())

    def do_POST(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        p = u.path
        d = self._body()
        if p in ("/shopauth/oauth/token", "/spaccounts/api/token"):
            S["token_calls"].append(d)
            return self._token(d)
        if p == "/shop/mcp":
            return self._mcp(d)
        return self._api("POST", p, dict(urllib.parse.parse_qsl(u.query)), d)

    # ------------------------------------------------------------ OAuth (authorization server)
    def _authorize(self, q):
        S["auth"].append(q)
        if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
            return self._send(400, {"error": "pkce_required"})
        red = q.get("redirect_uri", "")
        code = "code-" + secrets.token_hex(4)
        S["codes"][code] = {"challenge": q["code_challenge"], "redirect": red, "client_id": q.get("client_id"),
                            "scope": q.get("scope", ""), "resource": q.get("resource", "")}
        self.send_response(302)
        self.send_header("Location", f"{red}?code={code}&state={urllib.parse.quote(q.get('state', ''))}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _token(self, f):
        if "client_secret" in f or self.headers.get("Authorization"):
            return self._send(400, {"error": "invalid_client", "error_description": "public client: no secret"})
        if f.get("grant_type") == "authorization_code":
            c = S["codes"].pop(f.get("code", ""), None)
            if not c or _s256(f.get("code_verifier", "")) != c["challenge"] or f.get("redirect_uri") != c["redirect"] \
                    or f.get("client_id") != c["client_id"]:
                return self._send(400, {"error": "invalid_grant"})
            at = "at-" + secrets.token_hex(6)
            S["access"][at] = c
            return self._send(200, {"access_token": at, "refresh_token": "rt-" + secrets.token_hex(6),
                                    "token_type": "Bearer", "expires_in": 3600, "scope": c["scope"]})
        return self._send(400, {"error": "unsupported_grant_type"})

    # ------------------------------------------------------------ a Shopify-like MCP: public until you connect
    def _mcp(self, msg):
        tok = self._bearer()
        con = tok in S["access"]
        m = msg.get("method")
        if tok and not con:
            return self._send(401, {}, headers={"WWW-Authenticate": f'Bearer resource_metadata="{self.base}'
                                                                     f'/.well-known/oauth-protected-resource/shop/mcp"'})
        if "id" not in msg:
            return self._send(202, b"")
        if m == "initialize":
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {
                "protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "tienda"}}})
        if m == "tools/list":
            tools = [{"name": "create_store", "description": "Crea una tienda.", "inputSchema": {"type": "object"}}]
            if con:
                tools.append({"name": "graphql_query", "description": "Consulta la tienda.", "inputSchema": {
                    "type": "object", "properties": {"query": {}}}, "annotations": {"readOnlyHint": True}})
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": tools}})
        if m == "tools/call":
            if not con:
                return self._send(401, {}, headers={"WWW-Authenticate": f'Bearer resource_metadata="{self.base}'
                                                                         f'/.well-known/oauth-protected-resource/shop/mcp"'})
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": {
                "content": [{"type": "text", "text": "3 pedidos abiertos"}]}})
        return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "no"}})

    # ------------------------------------------------------------ REST APIs
    def _api(self, method, p, q, d):
        S["api"].append((method, p, q, d))
        if p.startswith("/asana/"):
            return self._asana(method, p[len("/asana/api/1.0"):], q, d)
        if p.startswith("/hubspot/"):
            return self._hubspot(method, p[len("/hubspot"):], q, d)
        if p.startswith("/figma/"):
            return self._figma(method, p[len("/figma"):], q, d)
        if p.startswith("/spapi/"):
            return self._spotify(method, p[len("/spapi/v1"):], q, d)
        return self._send(404, {"error": "ruta falsa " + p})

    def _asana(self, method, p, q, d):
        if self._bearer() != "clave-asana":
            return self._send(401, {"errors": [{"message": "Not Authorized"}]})
        if p == "/workspaces":
            return self._send(200, {"data": [{"gid": "11", "name": "BizzGrowth"}]})
        if p == "/tasks" and method == "GET":
            ok = q.get("assignee") == "me" and q.get("workspace") == "11" and q.get("completed_since") == "now"
            return self._send(200, {"data": [{"gid": "101", "name": "Enviar propuesta", "due_on": "2026-12-22",
                                              "projects": [{"name": "Ventas"}]}] if ok else []})
        if p == "/workspaces/11/typeahead":
            return self._send(200, {"data": [{"gid": "102", "name": f"Factura {q.get('query', '')}"}]})
        if p == "/tasks/101" and method == "GET":
            return self._send(200, {"data": {"gid": "101", "name": "Enviar propuesta", "notes": "Con precios 2027",
                                             "assignee": {"name": "Ana"}, "permalink_url": "https://app.asana.com/x"}})
        if p == "/tasks/101/stories" and method == "GET":
            return self._send(200, {"data": [{"type": "system", "text": "cambió la fecha"},
                                             {"type": "comment", "text": "Listo el borrador", "created_by": {"name": "Luis"}}]})
        if p == "/projects":
            return self._send(200, {"data": [{"gid": "201", "name": "Ventas"}]})
        if p == "/tasks" and method == "POST":
            S["asana_creada"] = d
            return self._send(201, {"data": {"gid": "103", "name": d["data"]["name"]}})
        if p == "/tasks/101" and method == "PUT":
            S["asana_put"] = d
            return self._send(200, {"data": {"gid": "101", "name": "Enviar propuesta", "completed": True}})
        if p == "/tasks/101/stories" and method == "POST":
            S["asana_comentario"] = d
            return self._send(201, {"data": {"gid": "301"}})
        return self._send(404, {"errors": [{"message": "no"}]})

    def _hubspot(self, method, p, q, d):
        if self._bearer() != "clave-hubspot":
            return self._send(401, {"status": "error", "message": "Authentication credentials not found."})
        base = "/crm/objects/2026-09"
        c1 = {"id": "501", "properties": {"firstname": "Ana", "lastname": "Ruiz", "email": "ana@x.com"}}
        if p == base + "/contacts" and method == "GET":
            return self._send(200, {"results": [c1][:int(q.get("limit") or 10)]})
        if p == base + "/contacts/search":
            S["hs_busqueda"] = d
            return self._send(200, {"results": [c1]})
        if p == base + "/companies/search":
            return self._send(200, {"results": [{"id": "601", "properties": {"name": "Acme", "domain": "acme.com"}}]})
        if p == base + "/contacts/501" and method == "GET":
            return self._send(200, c1)
        if p == base + "/contacts" and method == "POST":
            S["hs_contacto"] = d
            return self._send(201, {"id": "502", "properties": d["properties"]})
        if p == base + "/notes" and method == "POST":
            S["hs_nota"] = d
            return self._send(201, {"id": "701"})
        return self._send(404, {"message": "no"})

    def _figma(self, method, p, q, d):
        if self.headers.get("Authorization") or self.headers.get("X-Figma-Token") != "clave-figma":
            return self._send(403, {"status": 403, "err": "Invalid token"})
        if p == "/v1/me":
            return self._send(200, {"handle": "ana", "email": "ana@x.com"})
        if p == "/v1/files/AbC123":
            return self._send(200, {"name": "Landing", "lastModified": "2026-12-20T10:00:00Z", "editorType": "figma",
                                    "document": {"children": [{"name": "Portada", "children": [
                                        {"id": "1:2", "name": "Hero"}, {"id": "1:3", "name": "Pie"}]}]}})
        if p == "/v1/files/AbC123/comments" and method == "GET":
            return self._send(200, {"comments": [{"id": "c1", "message": "Sube el logo", "user": {"handle": "luis"}},
                                                 {"id": "c2", "message": "viejo", "resolved_at": "2026-01-01"}]})
        if p == "/v1/files/AbC123/comments" and method == "POST":
            S["fg_comentario"] = d
            return self._send(200, {"id": "c3"})
        if p == "/v1/images/AbC123":
            return self._send(200, {"err": None, "images": {q.get("ids", ""): "https://img/x." + q.get("format", "")}})
        return self._send(404, {"status": 404, "err": "Not found"})

    def _spotify(self, method, p, q, d):
        if self._bearer() not in S["access"]:
            return self._send(401, {"error": {"status": 401, "message": "Invalid access token"}})
        if p == "/me":
            return self._send(200, {"display_name": "Ana", "id": "ana1"})
        if p == "/me/player/currently-playing":
            if not S["sonando"]:
                return self._send(204, b"")
            return self._send(200, {"is_playing": True, "item": {"uri": "spotify:track:t1", "name": "Bamboleo",
                                                                 "artists": [{"name": "Gipsy Kings"}]}})
        if p == "/search":
            return self._send(200, {"tracks": {"items": [{"uri": "spotify:track:t1", "name": "Bamboleo",
                                                          "artists": [{"name": "Gipsy Kings"}]}]}})
        if p == "/me/player/play" and method == "PUT":
            if S["sin_dispositivo"]:
                return self._send(404, {"error": {"status": 404, "message": "Player command failed: No active device "
                                                  "found", "reason": "NO_ACTIVE_DEVICE"}})
            S["sp_play"] = d
            S["sonando"] = True
            return self._send(204, b"")
        if p == "/me/player/pause" and method == "PUT":
            S["sonando"] = False
            return self._send(204, b"")
        return self._send(404, {"error": {"status": 404, "message": "no"}})


SRV = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
SRV.daemon_threads = True
threading.Thread(target=SRV.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{SRV.server_address[1]}"
nucleo.BASE_PRUEBAS.update({"https://app.asana.com": B + "/asana", "https://api.hubapi.com": B + "/hubspot",
                            "https://api.figma.com": B + "/figma", "https://accounts.spotify.com": B + "/spaccounts",
                            "https://api.spotify.com": B + "/spapi"})


def navegador(url: str) -> None:
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            r.read()
    except urllib.error.HTTPError as e:
        e.read()


REAL = json.loads((Path(conectores.__file__).parent / "catalogo.json").read_text("utf-8"))
cat = json.loads(json.dumps(REAL))
cat["cimd_url"] = CIMD
cat["servicios"].append({"id": "falso_tienda", "nombre": "Tienda de prueba", "grupo": "Pruebas", "via": "mcp",
                         "url": B + "/shop/mcp", "auth": "cimd"})
_f = Path(TMP.name) / "catalogo.json"
_f.write_text(json.dumps(cat), "utf-8")
os.environ["AURA_CONECTORES_CATALOGO"] = str(_f)
nucleo.recargar_catalogo()
nucleo.ABRIR = lambda url: None  # never the real browser


# ------------------------------------------------------------------ tests
def test_mcp_cimd_sin_registro():
    c = nucleo.catalogo()
    c["cimd_url"] = ""
    ok, por = nucleo.disponible(nucleo.servicio("shopify"))
    check("shopify: waits for BizzGrowth's client document (CIMD) and says so", not ok and "CIMD" in por, por)
    c["cimd_url"] = CIMD
    check("shopify: available once the CIMD url is in the catalogue", nucleo.disponible(nucleo.servicio("shopify"))[0])
    msg = nucleo.conectar("falso_tienda", abrir=navegador, timeout=20)
    a = S["auth"][-1] if S["auth"] else {}
    check("cimd: a server that answers without a token still gets the OAuth flow (no registration, client_id = "
          "the CIMD url)", a.get("client_id") == CIMD and a.get("redirect_uri", "").startswith("http://127.0.0.1:"),
          str(a))
    check("cimd: scopes from the resource metadata, resource indicator sent", a.get("scope") ==
          "read_all_orders write_products" and a.get("resource") == B + "/shop/mcp", str(a))
    tc = S["token_calls"][-1]
    check("cimd: public client (no secret) with the PKCE verifier", tc.get("client_id") == CIMD and
          "client_secret" not in tc and tc.get("code_verifier"), str(tc))
    st = nucleo._st("falso_tienda")
    check("cimd: connected, tools listed with the token (store tools appear)", nucleo.conectado("falso_tienda") and
          [t["n"] for t in st.get("herramientas", [])] == ["create_store", "graphql_query"], msg)
    r = conectores.herramienta({"servicio": "falso_tienda", "accion": "graphql_query", "args": '{"query": "{orders}"}'})
    check("cimd: a store tool answers with the user's token", r["ok"] and "3 pedidos" in r["text"], r["text"])
    nucleo.desconectar("falso_tienda")
    check("cimd: disconnect forgets the token", boveda.leer_json("falso_tienda") is None)


def test_asana_clave():
    try:
        nucleo.conectar("asana", clave="mala")
        check("asana: bad key refused", False)
    except ErrorConector as e:
        check("asana: a bad key fails its check (401) and is not kept", "401" in str(e) and
              boveda.leer_json("asana") is None, str(e))
    nucleo.conectar("asana", clave="clave-asana")
    r = conectores.herramienta({"servicio": "asana", "accion": "tareas"})
    check("asana tareas: mine, pending, first workspace", r["ok"] and "101 · Enviar propuesta · vence 2026-12-22 · "
          "Ventas" in r["text"], r["text"])
    r = conectores.herramienta({"servicio": "asana", "accion": "buscar", "args": '{"q": "enero"}'})
    check("asana buscar (typeahead, free plans too)", r["ok"] and "Factura enero" in r["text"], r["text"])
    r = conectores.herramienta({"servicio": "asana", "accion": "leer", "args": '{"id": "101"}'})
    check("asana leer: notes and only real comments", r["ok"] and "precios 2027" in r["text"] and "Luis" in r["text"]
          and "cambió la fecha" not in r["text"], r["text"])
    r = conectores.herramienta({"servicio": "asana", "accion": "crear", "args": json.dumps(
        {"titulo": "Llamar a Acme", "fecha": "2026-12-23", "proyecto": "ventas"})})
    d = (S.get("asana_creada") or {}).get("data") or {}
    check("asana crear: assigned to me, project found by name, due date", r["ok"] and d.get("assignee") == "me" and
          d.get("projects") == ["201"] and d.get("due_on") == "2026-12-23" and d.get("workspace") == "11", str(d))
    r = conectores.herramienta({"servicio": "asana", "accion": "completar", "args": '{"id": "101"}'})
    check("asana completar", r["ok"] and S.get("asana_put") == {"data": {"completed": True}}, r["text"])
    r = conectores.herramienta({"servicio": "asana", "accion": "comentar", "args": '{"id": "101", "texto": "Hecho"}'})
    check("asana comentar", r["ok"] and S.get("asana_comentario") == {"data": {"text": "Hecho"}}, r["text"])
    nucleo.desconectar("asana")


def test_hubspot_clave():
    nucleo.conectar("hubspot", clave="clave-hubspot")
    r = conectores.herramienta({"servicio": "hubspot", "accion": "buscar", "args": '{"q": "ana"}'})
    check("hubspot buscar contactos (search API, chosen properties)", r["ok"] and "501 · Ana · Ruiz · ana@x.com" in
          r["text"] and S.get("hs_busqueda", {}).get("query") == "ana", r["text"])
    r = conectores.herramienta({"servicio": "hubspot", "accion": "buscar", "args": '{"q": "acme", "tipo": "empresa"}'})
    check("hubspot buscar empresas", r["ok"] and "601 · Acme · acme.com" in r["text"], r["text"])
    r = conectores.herramienta({"servicio": "hubspot", "accion": "crear_contacto", "args": json.dumps(
        {"email": "luis@x.com", "nombre": "Luis"})})
    check("hubspot crear_contacto", r["ok"] and S.get("hs_contacto") == {"properties": {"email": "luis@x.com",
                                                                                       "firstname": "Luis"}}, r["text"])
    r = conectores.herramienta({"servicio": "hubspot", "accion": "nota", "args": '{"contacto": "501", "texto": "Llamó"}'})
    n = S.get("hs_nota") or {}
    check("hubspot nota: associated to the contact (type 202)", r["ok"] and n.get("associations", [{}])[0].get("to")
          == {"id": "501"} and n["associations"][0]["types"][0]["associationTypeId"] == 202, str(n))
    nucleo.desconectar("hubspot")


def test_figma_clave():
    try:
        nucleo.conectar("figma", clave="mala")
        check("figma: bad key refused", False)
    except ErrorConector as e:
        check("figma: a bad key is refused (403) and not kept", "403" in str(e) and boveda.leer_json("figma") is None,
              str(e))
    nucleo.conectar("figma", clave="clave-figma")
    check("figma: key checked with X-Figma-Token (no Authorization header)", nucleo.conectado("figma"))
    url = "https://www.figma.com/design/AbC123/Landing?node-id=1-2"
    r = conectores.herramienta({"servicio": "figma", "accion": "archivo", "args": json.dumps({"archivo": url})})
    check("figma archivo: from a link, pages and frames", r["ok"] and "Landing" in r["text"] and "1:2 Hero" in r["text"],
          r["text"])
    r = conectores.herramienta({"servicio": "figma", "accion": "comentarios", "args": '{"archivo": "AbC123"}'})
    check("figma comentarios: open ones only", r["ok"] and "Sube el logo" in r["text"] and "viejo" not in r["text"],
          r["text"])
    r = conectores.herramienta({"servicio": "figma", "accion": "comentar", "args": '{"archivo": "AbC123", "texto": "ok"}'})
    check("figma comentar", r["ok"] and S.get("fg_comentario") == {"message": "ok"}, r["text"])
    r = conectores.herramienta({"servicio": "figma", "accion": "exportar", "args": '{"archivo": "AbC123", "nodos": "1:2"}'})
    check("figma exportar: image links", r["ok"] and "1:2: https://img/x.png" in r["text"], r["text"])
    nucleo.desconectar("figma")


def test_spotify_oauth_pkce():
    os.environ["AURA_SPOTIFY_CLIENT_ID"] = ""
    prov = nucleo.catalogo()["proveedores"]["spotify"]
    publico, prov["client_id"] = prov["client_id"], ""
    ok, por = nucleo.disponible(nucleo.servicio("spotify"))
    prov["client_id"] = publico
    check("spotify: without BizzGrowth's app it says it is pending", not ok and "Spotify" in por, por)
    os.environ["AURA_SPOTIFY_CLIENT_ID"] = "cliente-spotify-prueba"
    msg = nucleo.conectar("spotify", abrir=navegador, timeout=20)
    a = S["auth"][-1]
    check("spotify: PKCE public client on 127.0.0.1/callback (path Spotify matches)", a.get("client_id") ==
          "cliente-spotify-prueba" and a.get("redirect_uri", "").startswith("http://127.0.0.1:") and
          a.get("redirect_uri", "").endswith("/callback"), str(a))
    check("spotify: connected as the profile's name", nucleo.conectado("spotify") and "Ana" in msg, msg)
    r = conectores.herramienta({"servicio": "spotify", "accion": "sonando"})
    check("spotify sonando: nothing (204)", r["ok"] and "No suena" in r["text"], r["text"])
    r = conectores.herramienta({"servicio": "spotify", "accion": "reproducir", "args": '{"q": "bamboleo"}'})
    check("spotify reproducir: search, then play that track", r["ok"] and S.get("sp_play") ==
          {"uris": ["spotify:track:t1"]}, r["text"])
    r = conectores.herramienta({"servicio": "spotify", "accion": "sonando"})
    check("spotify sonando: the track", r["ok"] and "Bamboleo · Gipsy Kings" in r["text"], r["text"])
    S["sin_dispositivo"] = True
    r = conectores.herramienta({"servicio": "spotify", "accion": "reproducir"})
    check("spotify: no active device is explained", not r["ok"] and "dispositivo" in r["text"], r["text"])
    nucleo.desconectar("spotify")


def test_categorias():
    def nc(args, mode):
        return tasks.needs_confirm("conector", args, mode, "read")
    check("approval: asana comentar = enviar", nc({"servicio": "asana", "accion": "comentar"}, "normal") == "enviar")
    check("approval: hubspot buscar never asks", nc({"servicio": "hubspot", "accion": "buscar"}, "manual") is None)
    check("approval: figma comentar = enviar", nc({"servicio": "figma", "accion": "comentar"}, "normal") == "enviar")
    check("approval: spotify pausar does not ask in normal", nc({"servicio": "spotify", "accion": "pausar"},
                                                                "normal") is None)


def test_catalogo_nueve():
    ids = ["gkeep", "figma", "slack", "asana", "hubspot", "zoom", "box", "shopify", "spotify"]
    por_id = {s["id"]: s for s in REAL["servicios"]}
    malos = []
    for i in ids:
        s = por_id.get(i) or {}
        if not str(s.get("fuente", "")).startswith("https://") or not s.get("bizzgrowth"):
            malos.append(i + ": fuente/bizzgrowth")
        if s.get("via") == "no" and not s.get("motivo"):
            malos.append(i + ": motivo")
        if s.get("via") == "clave" and not (s.get("clave_url") and s.get("clave_pasos") and s.get("prueba") in
                                            (nativos.ACCIONES.get(s.get("adaptador")) or {})):
            malos.append(i + ": clave")
        if s.get("via") == "oauth" and s.get("proveedor") not in REAL["proveedores"]:
            malos.append(i + ": proveedor")
    check("catalogue: the nine services have a route or a reason, sources and what BizzGrowth must do", not malos,
          str(malos))
    check("catalogue: vías as verified on 20/12/2026", [por_id[i]["via"] for i in ids] ==
          ["no", "clave", "no", "clave", "clave", "no", "no", "mcp", "oauth"])
    check("catalogue: Shopify by CIMD (no registration), no provider with a secret in the repo",
          por_id["shopify"].get("auth") == "cimd" and "client_secret" not in json.dumps(REAL))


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
