"""HTTP for the connectors: one small urllib wrapper (stdlib only). Never logs bodies or headers: they may carry
tokens. Errors come back as a Resp with the status, not as exceptions, except when the network itself fails."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

UA = "Artemis-Conectores/1.0"


class ErrorConector(Exception):
    """A failure to tell the user (Spanish, no secrets)."""


class Resp:
    def __init__(self, status: int, headers: dict, body: bytes):
        self.status = status
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.body = body or b""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self):
        if not self.body.strip():
            return {}
        try:
            return json.loads(self.body.decode("utf-8", "replace"))
        except ValueError:
            return {}

    def header(self, name: str, default: str = "") -> str:
        return self.headers.get(name.lower(), default)


class _SinRedirigir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # noqa: D102
        return None


class _Redirigir(urllib.request.HTTPRedirectHandler):
    """urllib repeats every header on a redirect: the token must not reach another host (or plain http)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        a, b = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if new is not None and (a.scheme, a.netloc.lower()) != (b.scheme, b.netloc.lower()):
            for h in [h for h in new.headers if h.lower() in ("authorization", "cookie", "x-figma-token", "mcp-session-id")]:
                del new.headers[h]
        return new


_OPENER = urllib.request.build_opener(_Redirigir())
_OPENER_SIN = urllib.request.build_opener(_SinRedirigir)


def pedir(method: str, url: str, *, form: dict | None = None, json_body=None, data: bytes | None = None,
          headers: dict | None = None, timeout: float = 25.0, redirigir: bool = True) -> Resp:
    """One request. form = application/x-www-form-urlencoded; json_body = JSON; data = raw bytes."""
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    body = data
    if form is not None:
        body = urllib.parse.urlencode({k: v for k, v in form.items() if v is not None}).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif json_body is not None:
        body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, headers=h, method=method.upper())
    opener = _OPENER if redirigir else _OPENER_SIN
    try:
        with opener.open(req, timeout=timeout) as r:
            return Resp(r.status, dict(r.headers), r.read())
    except urllib.error.HTTPError as e:
        try:
            body = e.read()
        except Exception:  # noqa: BLE001
            body = b""
        return Resp(e.code, dict(e.headers or {}), body)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        host = urllib.parse.urlsplit(url).netloc
        raise ErrorConector(f"No pude conectar con {host}: {getattr(e, 'reason', e)}") from None


def abrir_stream(method: str, url: str, *, json_body=None, headers: dict | None = None, timeout: float = 60.0):
    """A request whose response is read as it arrives (MCP over SSE). Returns (status, headers, response or None);
    on an HTTP error the body is in headers['_body']."""
    h = {"User-Agent": UA}
    h.update(headers or {})
    body = None
    if json_body is not None:
        body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, headers=h, method=method.upper())
    try:
        r = _OPENER.open(req, timeout=timeout)
        return r.status, {k.lower(): v for k, v in dict(r.headers).items()}, r
    except urllib.error.HTTPError as e:
        hd = {k.lower(): v for k, v in dict(e.headers or {}).items()}
        try:
            hd["_body"] = e.read()
        except Exception:  # noqa: BLE001
            hd["_body"] = b""
        return e.code, hd, None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        host = urllib.parse.urlsplit(url).netloc
        raise ErrorConector(f"No pude conectar con {host}: {getattr(e, 'reason', e)}") from None


def explica(resp: Resp, que: str = "") -> str:
    """A short Spanish reason for a failed API call (never the token, never the whole body)."""
    j = resp.json() if resp.body else {}
    msg = ""
    if isinstance(j, dict):
        err = j.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message") or err.get("code") or "")
        elif err:
            msg = str(j.get("error_description") or err)
        msg = msg or str(j.get("message") or j.get("detail") or "")
    pre = f"{que}: " if que else ""
    if resp.status == 401:
        return f"{pre}el servicio ya no acepta el permiso (401). Vuelve a conectarlo en Ajustes → Conectores."
    if resp.status == 403:
        return f"{pre}sin permiso para eso (403){': ' + msg[:160] if msg else ''}."
    if resp.status == 404:
        return f"{pre}no existe (404){': ' + msg[:160] if msg else ''}."
    if resp.status == 429:
        return f"{pre}demasiadas peticiones (429); prueba en un momento."
    return f"{pre}error {resp.status}{': ' + msg[:200] if msg else ''}."
