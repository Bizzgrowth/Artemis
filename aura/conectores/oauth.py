"""OAuth 2.1 from the desktop, with no secret in the code: authorization code + PKCE (S256) with the answer coming
back to a tiny server on 127.0.0.1 (random port, state checked, time limit), device-code flow (GitHub), refresh,
revoke (RFC 7009), and what MCP servers need: protected-resource metadata (RFC 9728), authorization-server
metadata (RFC 8414 / OpenID discovery) and dynamic client registration (RFC 7591).

The browser opens the provider's own consent page; Artemis never sees the password. Tokens are returned to the
caller (nucleo), which keeps them only in the system's keychain (boveda)."""

from __future__ import annotations

import base64
import hashlib
import html
import http.server
import re
import secrets
import socket
import threading
import time
import urllib.parse
import webbrowser

from .red import ErrorConector, explica, pedir

PAGINA_OK = ("<!doctype html><html lang=es><meta charset=utf-8><title>Artemis</title>"
             "<body style='font-family:system-ui,sans-serif;background:#0f1115;color:#e8e8ea;display:grid;"
             "place-items:center;height:100vh;margin:0'><div style='text-align:center'>"
             "<div style='font-size:42px'>✓</div><h2 style='font-weight:600'>Conectado, ya puedes cerrar esta pestaña"
             "</h2><p style='opacity:.7'>{servicio} quedó conectado a Artemis.</p></div></body></html>")
PAGINA_MAL = ("<!doctype html><html lang=es><meta charset=utf-8><title>Artemis</title>"
              "<body style='font-family:system-ui,sans-serif;background:#0f1115;color:#e8e8ea;display:grid;"
              "place-items:center;height:100vh;margin:0'><div style='text-align:center'><h2>No se conectó</h2>"
              "<p style='opacity:.7'>{motivo}</p><p style='opacity:.7'>Puedes cerrar esta pestaña y volver a "
              "intentarlo desde Artemis.</p></div></body></html>")
PAGINA_DUDA = ("<!doctype html><html lang=es><meta charset=utf-8><title>Artemis</title>"
               "<body style='font-family:system-ui,sans-serif;background:#0f1115;color:#e8e8ea;display:grid;"
               "place-items:center;height:100vh;margin:0'><div style='text-align:center'><h2>Permiso recibido</h2>"
               "<p style='opacity:.7'>Vuelve a Artemis: ella te dirá si {servicio} quedó conectado.</p></div></body>"
               "</html>")


def pkce() -> tuple[str, str]:
    """(code_verifier, code_challenge S256)."""
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def con_caducidad(tok: dict) -> dict:
    """The token response plus expires_at (epoch seconds) so a later call knows when to refresh."""
    tok = dict(tok)
    try:
        if tok.get("expires_in"):
            tok["expires_at"] = int(time.time()) + int(tok["expires_in"])
    except (TypeError, ValueError):
        pass
    return tok


# ------------------------------------------------------------------ loopback redirect
class Loopback:
    """A one-shot HTTP server on 127.0.0.1 (and ::1 when the redirect says «localhost») that waits for the
    provider's redirect: ?code=…&state=… . Anything else gets a 404; a wrong state is refused.

    The page for a code is held until the caller says how it ended (responder): the code is exchanged and the token
    checked (e.g. the permissions really granted) first, so the browser never says «Conectado» for a connection
    that then fails."""

    def __init__(self, host: str = "127.0.0.1", ruta: str = "/callback", servicio: str = "El servicio",
                 puerto: int = 0):
        self.host_redirect = host if host in ("127.0.0.1", "localhost") else "127.0.0.1"
        self.ruta = ruta if ruta.startswith("/") else "/" + ruta
        self.servicio = servicio
        self.state = ""
        self.espera_pagina = 120.0  # how long the browser's page waits for the caller's verdict
        self._ev = threading.Event()
        self._res: dict = {}
        self._veredicto = threading.Event()
        self._pagina = ""
        self._servida = threading.Event()
        padre = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):  # noqa: D102  (never log: the URL carries the code)
                pass

            def do_GET(self):  # noqa: N802
                u = urllib.parse.urlsplit(self.path)
                if u.path != padre.ruta:
                    self.send_response(404)
                    self.end_headers()
                    return
                q = dict(urllib.parse.parse_qsl(u.query))
                if q.get("state") != padre.state or not padre.state:
                    self._html(400, PAGINA_MAL.format(motivo="La respuesta no corresponde a esta conexión."))
                    padre._fin({"error": "state", "motivo": "La respuesta no corresponde a esta conexión "
                                                            "(state distinto). Por seguridad no la usé."})
                    return
                if q.get("error"):
                    motivo = ("Cancelaste el permiso." if q["error"] == "access_denied"
                              else f"El servicio respondió: {q.get('error_description') or q['error']}")
                    self._html(200, PAGINA_MAL.format(motivo=html.escape(motivo)))
                    padre._fin({"error": q["error"], "motivo": motivo})
                    return
                if not q.get("code"):
                    self._html(400, PAGINA_MAL.format(motivo="Faltó el código de autorización."))
                    return
                padre._fin({"code": q["code"], "iss": q.get("iss", "")})
                padre._veredicto.wait(padre.espera_pagina)  # exchange + checks first (autorizar → responder)
                try:
                    self._html(200, padre._pagina or PAGINA_DUDA.format(servicio=html.escape(padre.servicio)))
                finally:
                    padre._servida.set()

            def _html(self, code: int, body: str):
                b = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(b)

        self._srvs = [http.server.HTTPServer(("127.0.0.1", puerto), H)]
        self.puerto = self._srvs[0].server_address[1]
        if self.host_redirect == "localhost":  # browsers may try ::1 first for «localhost»
            try:
                class S6(http.server.HTTPServer):
                    address_family = socket.AF_INET6
                self._srvs.append(S6(("::1", self.puerto), H))
            except OSError:
                pass
        for s in self._srvs:
            s.timeout = 0.5
            threading.Thread(target=self._servir, args=(s,), daemon=True, name="aura-oauth-loopback").start()

    @property
    def redirect_uri(self) -> str:
        return f"http://{self.host_redirect}:{self.puerto}{self.ruta}"

    def _servir(self, s):
        while not self._ev.is_set():
            s.handle_request()

    def _fin(self, res: dict):
        if not self._ev.is_set():
            self._res = res
            self._ev.set()

    def responder(self, ok: bool, motivo: str = "") -> None:
        """The page the browser gets for the code: «Conectado» only when ok (once; later calls are ignored)."""
        if self._veredicto.is_set():
            return
        self._pagina = (PAGINA_OK.format(servicio=html.escape(self.servicio)) if ok else
                        PAGINA_MAL.format(motivo=html.escape(motivo or "No se completó la conexión.")))
        self._veredicto.set()

    def esperar_pagina(self, timeout: float = 3.0) -> bool:
        """True once the browser got its page (after responder)."""
        return self._servida.wait(timeout)

    def esperar(self, timeout: float, cancelar=None) -> dict:
        fin = time.monotonic() + timeout
        try:
            while not self._ev.wait(0.2):
                if cancelar is not None and cancelar():
                    raise ErrorConector("Conexión cancelada.")
                if time.monotonic() > fin:
                    raise ErrorConector("Se acabó el tiempo para dar permiso en el navegador. Vuelve a pulsar "
                                        "Conectar cuando quieras.")
            return dict(self._res)
        finally:
            self.cerrar()

    def cerrar(self):
        self._ev.set()
        for s in self._srvs:
            try:
                s.server_close()
            except OSError:
                pass


def autorizar(meta: dict, client_id: str, scopes: list[str] | str, *, servicio: str = "El servicio",
              client_secret: str = "", recurso: str = "", extra: dict | None = None, abrir=None,
              timeout: float = 300.0, host: str = "127.0.0.1", loop: Loopback | None = None, cancelar=None,
              validar=None) -> dict:
    """Authorization code + PKCE. meta: {authorization_endpoint, token_endpoint}. abrir(url) shows the consent page
    (default: the system browser; called on its own thread, so a browser that waits for the page never blocks the
    exchange). validar(tok) may raise ErrorConector (e.g. fewer permissions than asked): the browser's page then says
    why instead of «Conectado». Returns the token response with expires_at."""
    if not meta.get("authorization_endpoint") or not meta.get("token_endpoint"):
        raise ErrorConector("El servicio no publica dónde pedir permiso (faltan los endpoints de OAuth).")
    loop = loop or Loopback(host=host, servicio=servicio)
    loop.state = secrets.token_urlsafe(24)
    verifier, challenge = pkce()
    scope = scopes if isinstance(scopes, str) else " ".join(s for s in scopes if s)
    q = {"response_type": "code", "client_id": client_id, "redirect_uri": loop.redirect_uri, "state": loop.state,
         "code_challenge": challenge, "code_challenge_method": "S256"}
    if scope:
        q["scope"] = scope
    if recurso:
        q["resource"] = recurso
    q.update(extra or {})
    sep = "&" if "?" in meta["authorization_endpoint"] else "?"
    url = meta["authorization_endpoint"] + sep + urllib.parse.urlencode(q)
    fallo: list[Exception] = []

    def _abrir():
        try:
            (abrir or webbrowser.open)(url)
        except Exception as e:  # noqa: BLE001
            fallo.append(e)
    hilo = threading.Thread(target=_abrir, daemon=True, name="aura-oauth-abrir")
    hilo.start()
    try:
        res = loop.esperar(timeout, lambda: bool(fallo) or (cancelar is not None and cancelar()))
    except ErrorConector:
        if fallo:
            raise ErrorConector(f"No pude abrir el navegador: {fallo[0]}") from None
        raise
    if res.get("error"):
        raise ErrorConector(res.get("motivo") or "No se dio el permiso.")
    ok = False
    try:
        if res.get("iss") and meta.get("issuer") and res["iss"] != meta["issuer"]:  # RFC 9207 mix-up defence
            raise ErrorConector("La respuesta vino de otro servidor de autorización; no la usé.")
        form = {"grant_type": "authorization_code", "code": res["code"], "redirect_uri": loop.redirect_uri,
                "client_id": client_id, "code_verifier": verifier}
        if client_secret:
            form["client_secret"] = client_secret
        if recurso:
            form["resource"] = recurso
        r = pedir("POST", meta["token_endpoint"], form=form)
        tok = r.json()
        if not r.ok or not isinstance(tok, dict) or not tok.get("access_token"):
            raise ErrorConector(explica(r, "No pude canjear el permiso"))
        tok = con_caducidad(tok)
        if validar is not None:
            validar(tok)
        ok = True
        return tok
    except ErrorConector as e:
        loop.responder(False, str(e))
        raise
    except Exception as e:  # noqa: BLE001  (never a token in the page: only the type)
        loop.responder(False, f"Falló la conexión ({type(e).__name__}).")
        raise
    finally:
        if ok:
            loop.responder(True)
        loop.esperar_pagina(3.0)  # the browser shows the truth before Artemis says it
        hilo.join(2.0)


def dispositivo(meta: dict, client_id: str, scopes: list[str] | str, *, avisar=None, timeout: float = 600.0,
                cancelar=None, abrir=None) -> dict:
    """Device-code flow (RFC 8628): avisar(user_code, verification_uri) tells the user the code; abrir(url) opens
    the page. Polls until the user approves. No secret needed (GitHub OAuth apps)."""
    scope = scopes if isinstance(scopes, str) else " ".join(scopes)
    r = pedir("POST", meta["device_authorization_endpoint"], form={"client_id": client_id, "scope": scope})
    d = r.json()
    if not r.ok or not d.get("device_code"):
        raise ErrorConector(explica(r, "El servicio no dio un código de dispositivo"))
    uri = d.get("verification_uri_complete") or d.get("verification_uri") or d.get("verification_url", "")
    if avisar is not None:
        avisar(d.get("user_code", ""), d.get("verification_uri") or uri)
    if abrir is not None and uri:
        try:
            abrir(uri)
        except Exception:  # noqa: BLE001
            pass
    intervalo = max(1.0, float(d.get("interval") or 5))
    fin = time.monotonic() + min(timeout, float(d.get("expires_in") or timeout))
    while time.monotonic() < fin:
        t = time.monotonic() + intervalo
        while time.monotonic() < t:
            if cancelar is not None and cancelar():
                raise ErrorConector("Conexión cancelada.")
            time.sleep(min(0.2, intervalo))
        r = pedir("POST", meta["token_endpoint"], form={
            "client_id": client_id, "device_code": d["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        j = r.json()
        if j.get("access_token"):
            return con_caducidad(j)
        err = j.get("error", "")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            intervalo += 5
            continue
        if err == "access_denied":
            raise ErrorConector("Cancelaste el permiso.")
        if err == "expired_token":
            break
        raise ErrorConector(explica(r, "No se completó la conexión"))
    raise ErrorConector("Se acabó el tiempo para escribir el código. Vuelve a pulsar Conectar.")


def renovar(meta: dict, tok: dict, client_id: str, *, client_secret: str = "", recurso: str = "",
            scopes: list[str] | str | None = None) -> dict:
    """A fresh access token from the refresh token. Keeps the old refresh token unless the provider rotates it."""
    if not tok.get("refresh_token"):
        raise ErrorConector("El permiso caducó y el servicio no dio forma de renovarlo: vuelve a conectarlo.")
    form = {"grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": client_id}
    if client_secret:
        form["client_secret"] = client_secret
    if recurso:
        form["resource"] = recurso
    if scopes:
        form["scope"] = scopes if isinstance(scopes, str) else " ".join(scopes)
    r = pedir("POST", meta["token_endpoint"], form=form)
    j = r.json()
    if not r.ok or not j.get("access_token"):
        if j.get("error") == "invalid_grant":
            raise ErrorConector("El servicio retiró el permiso (o caducó): vuelve a conectarlo en Ajustes → "
                                "Conectores.")
        raise ErrorConector(explica(r, "No pude renovar el permiso"))
    nuevo = dict(tok)
    nuevo.update(con_caducidad(j))
    if not j.get("refresh_token"):
        nuevo["refresh_token"] = tok["refresh_token"]
    return nuevo


def revocar(url: str, tok: dict, client_id: str = "", client_secret: str = "") -> bool:
    """RFC 7009: revoke the refresh token (that also ends its access tokens) and the access token. True if the
    provider accepted."""
    if not url:
        return False
    ok = False
    for kind in ("refresh_token", "access_token"):
        if not tok.get(kind):
            continue
        form = {"token": tok[kind], "token_type_hint": kind}
        if client_id:
            form["client_id"] = client_id
        if client_secret:
            form["client_secret"] = client_secret
        try:
            r = pedir("POST", url, form=form, timeout=10)
            ok = ok or r.ok
        except ErrorConector:
            pass
        if ok and kind == "refresh_token":
            break
    return ok


# ------------------------------------------------------------------ discovery (MCP authorization spec)
def _www_auth(h: str) -> dict:
    """Parameters of a «Bearer k=v, k2="v2"» WWW-Authenticate header."""
    return {m.group(1).lower(): m.group(2) if m.group(2) is not None else m.group(3)
            for m in re.finditer(r'(\w+)=(?:"([^"]*)"|([^\s,]+))', h or "")}


def _bien_conocidas(base: str, nombre: str) -> list[str]:
    u = urllib.parse.urlsplit(base)
    raiz = f"{u.scheme}://{u.netloc}"
    ruta = u.path.rstrip("/")
    out = []
    if ruta:
        out.append(f"{raiz}/.well-known/{nombre}{ruta}")
    out.append(f"{raiz}/.well-known/{nombre}")
    return out


def _get_json(url: str) -> dict | None:
    try:
        r = pedir("GET", url, timeout=15)
    except ErrorConector:
        return None
    j = r.json() if r.ok else None
    return j if isinstance(j, dict) and j else None


def metadatos_recurso(servidor: str, www_authenticate: str = "") -> dict:
    """RFC 9728 protected-resource metadata: from the 401's resource_metadata, else the well-known URLs."""
    p = _www_auth(www_authenticate)
    urls = ([p["resource_metadata"]] if p.get("resource_metadata") else []) + _bien_conocidas(
        servidor, "oauth-protected-resource")
    for u in urls:
        j = _get_json(u)
        if j and j.get("authorization_servers"):
            j.setdefault("_scope_401", p.get("scope", ""))
            return j
    return {"_scope_401": p.get("scope", "")}


def metadatos_autorizacion(emisor: str) -> dict:
    """RFC 8414 / OpenID discovery for an authorization server, in the MCP spec's order."""
    u = urllib.parse.urlsplit(emisor)
    raiz = f"{u.scheme}://{u.netloc}"
    ruta = u.path.rstrip("/")
    cands = []
    if ruta:
        cands += [f"{raiz}/.well-known/oauth-authorization-server{ruta}", f"{raiz}/.well-known/openid-configuration{ruta}",
                  f"{raiz}{ruta}/.well-known/openid-configuration"]
    cands += [f"{raiz}/.well-known/oauth-authorization-server", f"{raiz}/.well-known/openid-configuration"]
    for c in cands:
        j = _get_json(c)
        if j and j.get("authorization_endpoint") and j.get("token_endpoint"):
            return j
    return {}


def descubrir_mcp(servidor: str, www_authenticate: str = "") -> tuple[dict, dict]:
    """(resource metadata, authorization-server metadata) for an MCP server that answered 401. Older servers
    (spec 2025-03-26) without resource metadata: the server's own origin is the authorization server, with the
    default /authorize, /token and /register paths."""
    prm = metadatos_recurso(servidor, www_authenticate)
    servidores = prm.get("authorization_servers") or []
    meta = {}
    for s in servidores:
        meta = metadatos_autorizacion(s)
        if meta:
            break
    if not meta:
        u = urllib.parse.urlsplit(servidor)
        raiz = f"{u.scheme}://{u.netloc}"
        meta = metadatos_autorizacion(raiz) or {"issuer": raiz, "authorization_endpoint": raiz + "/authorize",
                                                "token_endpoint": raiz + "/token",
                                                "registration_endpoint": raiz + "/register", "_supuesto": True}
    if "S256" not in (meta.get("code_challenge_methods_supported") or ["S256"]):
        raise ErrorConector("El servidor no admite PKCE (S256): no es seguro conectarlo así.")
    return prm, meta


def registrar(meta: dict, redirect_uri: str, nombre: str = "Artemis (BizzGrowth)", scope: str = "") -> dict:
    """RFC 7591 dynamic client registration as a public client (no secret). Returns the registration
    (client_id, maybe client_secret for servers that hand one out per install)."""
    url = meta.get("registration_endpoint")
    if not url:
        raise ErrorConector("Este servidor no permite que Artemis se registre sola (sin registro dinámico): "
                            "hace falta un cliente registrado por BizzGrowth o una clave personal.")
    body = {"client_name": nombre, "redirect_uris": [redirect_uri], "grant_types": ["authorization_code",
                                                                                     "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none",
            "client_uri": "https://bizzgrowth.com", "software_id": "com.bizzgrowth.aura"}
    if scope:
        body["scope"] = scope
    r = pedir("POST", url, json_body=body)
    j = r.json()
    if not r.ok or not j.get("client_id"):
        raise ErrorConector(explica(r, "El servidor no aceptó registrar a Artemis"))
    return j
