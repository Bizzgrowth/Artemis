"""El modelo de mentira del modo --seco: responde con el guion de cada tarea (llamadas a herramientas y texto),
por el mismo camino que un proveedor real (SSE sobre la conexión del motor), así el banco entero se prueba gratis.

El guion de una tarea es una lista de pasos; el paso n responde a la n-ésima llamada al modelo de esa petición:
    {"llamadas": [["elementos", {"ventana": "Formulario de prueba"}]], "texto": ""}
    {"texto": "Listo, guardé el nombre."}
En los argumentos y el texto se sustituye, con lo que las herramientas REALES devolvieron antes:
    {id:NOMBRE} / {id:ROL:NOMBRE}   el id de la última lista de elementos con ese nombre («[12] botón «Guardar»»)
    {xid:TEXTO}                     el xid de la ventana cuyo renglón contiene TEXTO (estado o ventanas)
    {re:PATRÓN}                     el grupo 1 del patrón en el último resultado de herramienta que lo contenga
    {casa} {pruebas} {url}          rutas y url del banco
Lo que no se puede resolver queda como «<sin resolver: …>» (la herramienta fallará y la tarea también: es una señal).

Los tokens son una ESTIMACIÓN (caracteres / 3,5) con la caché de prefijo simulada como en test_engine_latency.
"""
from __future__ import annotations

import json
import re
import threading


def toks(n_chars: int) -> int:
    return int(n_chars / 3.5)


class _Resp:
    status = 200

    def __init__(self, lines):
        self._it = iter(lines)

    def getheader(self, name, default=None):
        return "text/event-stream" if name == "Content-Type" else default

    def readline(self):
        return next(self._it, b"")

    def read(self):
        return b""


class FalsoLLM:
    def __init__(self):
        self.guiones: dict[str, list] = {}  # texto de la petición -> pasos
        self.ctx: dict[str, str] = {}
        self.previos: list[str] = []
        self.lock = threading.Lock()
        self.llamadas = 0
        self.cuerpos: list[dict] = []  # para depurar (--depurar)

    def cargar(self, guiones: dict[str, list], ctx: dict[str, str]) -> None:
        with self.lock:
            self.guiones = guiones
            self.ctx = ctx

    # -------------------------------------------------------------- sustitución
    def _resolver(self, s: str, msgs: list[dict]) -> str:
        tools = [str(m.get("content") or "") for m in msgs if m.get("role") == "tool"]
        user = next((str(m.get("content") or "") for m in msgs if m.get("role") == "user"), "")

        def uno(m: re.Match) -> str:
            kind, _, arg = m.group(1).partition(":")
            if kind in self.ctx and not arg:
                return self.ctx[kind]
            if kind == "id":
                rol, _, nombre = arg.rpartition(":")
                pat = re.compile(r"\[(\d+)\] " + (re.escape(rol) + r" " if rol else r"[^«\n]*") + "«" + re.escape(nombre)
                                 + "»")
                for t in reversed(tools):
                    found = pat.findall(t)
                    if found:
                        return found[-1]
            elif kind == "xid":
                for t in reversed(tools + [user]):
                    for line in t.splitlines():
                        if arg.lower() in line.lower():
                            x = re.search(r"xid (0x[0-9a-f]+)", line)
                            if x:
                                return x.group(1)
            elif kind == "re":
                for t in reversed(tools):
                    x = re.search(arg, t, re.S | re.I)
                    if x and x.group(1) is not None:
                        return x.group(1)
            return f"<sin resolver: {m.group(1)}>"

        return re.sub(r"\{((?:id|xid|re):[^{}]+|casa|pruebas|url)\}", uno, s)

    def _sust(self, v, msgs):
        if isinstance(v, str):
            return self._resolver(v, msgs)
        if isinstance(v, dict):
            return {k: self._sust(x, msgs) for k, x in v.items()}
        if isinstance(v, list):
            return [self._sust(x, msgs) for x in v]
        return v

    # -------------------------------------------------------------- una respuesta
    def responder(self, body: dict) -> _Resp:
        msgs = body.get("messages") or []
        with self.lock:
            self.cuerpos.append(body)
            pasos, inicio = None, 0
            for i, m in enumerate(msgs):  # el mensaje de esta petición (antes puede haber historia)
                if m.get("role") == "user":
                    g = next((g for t, g in sorted(self.guiones.items(), key=lambda kv: -len(kv[0]))
                              if str(m.get("content") or "").startswith(t)), None)
                    if g is not None:
                        pasos, inicio = g, i
        msgs_tarea = msgs[inicio:]
        n = sum(1 for m in msgs_tarea if m.get("role") == "assistant")
        final = body.get("tool_choice") == "none"
        paso = (pasos[n] if pasos and n < len(pasos) else {"texto": "Listo."})
        if final and paso.get("llamadas"):
            paso = {"texto": paso.get("texto") or "Listo."}
        texto = self._sust(paso.get("texto") or "", msgs_tarea)
        llamadas = [(nm, self._sust(a, msgs_tarea)) for nm, a in (paso.get("llamadas") or [])]

        # uso estimado, con la caché de prefijo simulada (herramientas y luego mensajes, como el proveedor)
        r = json.dumps(body.get("tools"), ensure_ascii=False) + "\n" + json.dumps(msgs, ensure_ascii=False)
        with self.lock:
            best = 0
            for prev in self.previos[-40:]:
                lo, hi = 0, min(len(prev), len(r))  # prefijo común más largo (búsqueda binaria)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if prev[:mid] == r[:mid]:
                        lo = mid
                    else:
                        hi = mid - 1
                best = max(best, lo)
            self.previos.append(r)
            self.llamadas += 1
            sid = self.llamadas
        hit = toks(best) // 64 * 64
        total = toks(len(r))
        out = toks(len(texto) + len(json.dumps(llamadas, ensure_ascii=False))) + 5
        us = {"prompt_tokens": total, "prompt_cache_hit_tokens": hit, "prompt_cache_miss_tokens": total - hit,
              "completion_tokens": out, "_estimado": True}
        evs = []
        for i in range(0, len(texto), 16):
            evs.append({"choices": [{"delta": {"content": texto[i:i + 16]}}]})
        for i, (nm, a) in enumerate(llamadas):
            evs.append({"choices": [{"delta": {"tool_calls": [{"index": i, "id": f"s{sid}_{i}", "function": {
                "name": nm, "arguments": json.dumps(a, ensure_ascii=False)}}]}}]})
        evs.append({"choices": [], "usage": us})
        return _Resp([f"data: {json.dumps(e, ensure_ascii=False)}\n".encode() for e in evs] + [b"data: [DONE]\n"])


class _Conn:
    def __init__(self, llm):
        self.llm = llm
        self.resp = None
        self.sock = None

    def request(self, method, path, body=None, headers=None):
        self.resp = self.llm.responder(json.loads(body))

    def getresponse(self):
        return self.resp

    def close(self):
        pass


class Pool:
    """Sustituye a engine.ConnPool: el motor no sale a la red."""

    def __init__(self, llm: FalsoLLM):
        self.llm = llm

    def get(self, host, timeout=60):
        return _Conn(self.llm)

    def put(self, c):
        pass

    def warm(self, host):
        pass
