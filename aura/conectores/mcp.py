"""A small MCP client for remote servers over the streamable HTTP transport (spec 2025-06-18 / 2025-11-25): JSON-RPC
POSTs answered with JSON or an SSE stream, the Mcp-Session-Id session, tools/list (paged) and tools/call. A 401
raises NecesitaPermiso with the WWW-Authenticate header so nucleo can run the OAuth discovery (oauth.descubrir_mcp).

    c = Cliente("https://mcp.example.com/mcp", token=lambda: "…")
    c.herramientas()  -> [{"name", "description", "inputSchema", "annotations"}]
    c.llamar("search", {"query": "x"})  -> {"content": [...], "isError": bool}
"""

from __future__ import annotations

import itertools
import json
import threading

from .red import ErrorConector, abrir_stream

VERSIONES = ("2025-11-25", "2025-06-18", "2025-03-26")
CLIENTE = {"name": "Artemis", "title": "Artemis (BizzGrowth)", "version": "1.4.0"}


class NecesitaPermiso(ErrorConector):
    def __init__(self, www_authenticate: str, status: int = 401):
        super().__init__("El servidor pide permiso (OAuth).")
        self.www_authenticate = www_authenticate
        self.status = status


def _sse(resp, id_):
    """The JSON-RPC message with this id from an SSE stream (other messages, e.g. notifications, are skipped)."""
    data: list[str] = []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
            continue
        if line == "" and data:
            txt = "\n".join(data)
            data = []
            try:
                msg = json.loads(txt)
            except ValueError:
                continue
            for m in (msg if isinstance(msg, list) else [msg]):
                if isinstance(m, dict) and m.get("id") == id_ and ("result" in m or "error" in m):
                    return m
    if data:
        try:
            m = json.loads("\n".join(data))
            if isinstance(m, dict) and m.get("id") == id_:
                return m
        except ValueError:
            pass
    return None


class Cliente:
    def __init__(self, url: str, token=None, cabeceras: dict | None = None, timeout: float = 60.0):
        self.url = url
        self.token = token  # callable -> str (fresh access token) or None
        self.cabeceras = dict(cabeceras or {})
        self.timeout = timeout
        self.sesion = ""
        self.version = ""
        self.info: dict = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def _headers(self) -> dict:
        h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        h.update(self.cabeceras)
        if self.token is not None:
            t = self.token() if callable(self.token) else self.token
            if t:
                h["Authorization"] = f"Bearer {t}"
        if self.sesion:
            h["Mcp-Session-Id"] = self.sesion
        if self.version:
            h["MCP-Protocol-Version"] = self.version
        return h

    def _post(self, msg: dict, espera: bool = True):
        st, hd, resp = abrir_stream("POST", self.url, json_body=msg, headers=self._headers(), timeout=self.timeout)
        if st in (401, 403) and "bearer" in (hd.get("www-authenticate", "").lower()):
            raise NecesitaPermiso(hd.get("www-authenticate", ""), st)
        if st == 401:
            raise NecesitaPermiso("", st)
        if st == 404 and self.sesion:
            self.sesion = ""
            raise _SesionCaducada()
        if resp is None:
            body = hd.get("_body", b"")[:300].decode("utf-8", "replace")
            raise ErrorConector(f"El servidor MCP respondió {st}: {body[:160]}")
        try:
            if hd.get("mcp-session-id"):
                self.sesion = hd["mcp-session-id"]
            if not espera or st == 202:
                return None
            ctype = hd.get("content-type", "")
            if "text/event-stream" in ctype:
                m = _sse(resp, msg.get("id"))
            else:
                raw = resp.read()
                m = json.loads(raw.decode("utf-8", "replace")) if raw.strip() else None
                if isinstance(m, list):
                    m = next((x for x in m if isinstance(x, dict) and x.get("id") == msg.get("id")), None)
            if m is None:
                raise ErrorConector("El servidor MCP no respondió a la petición.")
            if "error" in m:
                e = m["error"] or {}
                raise ErrorConector(f"El servidor MCP dio un error: {str(e.get('message') or e)[:200]}")
            return m.get("result") or {}
        finally:
            resp.close()

    def _rpc(self, method: str, params: dict | None = None):
        msg = {"jsonrpc": "2.0", "id": next(self._ids), "method": method}
        if params is not None:
            msg["params"] = params
        return self._post(msg)

    def iniciar(self) -> dict:
        with self._lock:
            if self.version:
                return self.info
            self.version = ""
            res = self._rpc("initialize", {"protocolVersion": VERSIONES[0], "capabilities": {},
                                           "clientInfo": CLIENTE})
            v = str(res.get("protocolVersion") or VERSIONES[-1])
            self.version = v
            self.info = res
            try:
                self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, espera=False)
            except _SesionCaducada:
                pass
            return res

    def _con_sesion(self, method: str, params: dict | None = None):
        self.iniciar()
        try:
            return self._rpc(method, params)
        except _SesionCaducada:
            self.version = ""
            self.iniciar()
            return self._rpc(method, params)

    def herramientas(self) -> list[dict]:
        out, cursor = [], None
        for _ in range(20):  # pages
            res = self._con_sesion("tools/list", {"cursor": cursor} if cursor else {})
            out += [t for t in res.get("tools") or [] if isinstance(t, dict) and t.get("name")]
            cursor = res.get("nextCursor")
            if not cursor:
                break
        return out

    def llamar(self, nombre: str, argumentos: dict | None = None) -> dict:
        return self._con_sesion("tools/call", {"name": nombre, "arguments": argumentos or {}})


class _SesionCaducada(ErrorConector):
    def __init__(self):
        super().__init__("La sesión MCP caducó.")


def texto_resultado(res: dict, limite: int = 6000) -> tuple[str, bool]:
    """(text for the model, ok) from a tools/call result: text parts, structured content, resource links."""
    partes = []
    for c in res.get("content") or []:
        t = c.get("type")
        if t == "text":
            partes.append(str(c.get("text") or ""))
        elif t == "resource":
            r = c.get("resource") or {}
            partes.append(str(r.get("text") or r.get("uri") or ""))
        elif t == "resource_link":
            partes.append(f"[{c.get('name') or ''}] {c.get('uri') or ''}")
        elif t in ("image", "audio"):
            partes.append(f"({t} {c.get('mimeType') or ''} omitido)")
    if not partes and res.get("structuredContent") is not None:
        partes.append(json.dumps(res["structuredContent"], ensure_ascii=False)[:limite])
    txt = "\n".join(p for p in partes if p).strip() or "Hecho (sin texto)."
    return txt[:limite], not res.get("isError")
