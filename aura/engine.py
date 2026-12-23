"""Artemis's engine: one LLM (any OpenAI-compatible provider) that decides and calls desktop tools (desktop.py)
directly. No screenshots in the loop: the desktop comes as text, so a step is one fast call.

Several tasks can run at once (tasks.py): each runs its own loop in a worker thread, with its own messages,
cancel/pause events and an inbox for corrections. Only one task at a time holds the "hands" (keyboard/mouse
tools); read/net tools run in parallel. Tools run on the GTK main thread unless desktop.THREAD_SAFE lists them.

Latency: the LLM answer is streamed (SSE) over a persistent HTTPS connection, and the first sentence of a final
answer is handed to the voice as soon as it arrives ("say" events).
"""

from __future__ import annotations

import http.client
import itertools
import json
import os
import queue
import re
import sys
import threading
import time
import unicodedata
from urllib.parse import urlparse

from gi.repository import GLib

import desktop
import guias
import system_tools as st
import textos
from tasks import (CLAUDE_OK, MODES, Cancelled, Redirected, Scheduler, Task, can_always, classify, claude_allowed,
                   needs_confirm, risk_text, rule_key, tool_class)

try:  # names from this PC by sound ("rockbot" -> "Grok Bot"); orchestrator-owned, optional
    import vocab
except Exception:  # noqa: BLE001
    vocab = None
try:  # MEMORIA: every event in SQLite; memories found by search; self-improvement runs
    import store
except Exception:  # noqa: BLE001
    store = None
try:
    import memory
except Exception:  # noqa: BLE001
    memory = None
try:
    import mejoras
except Exception:  # noqa: BLE001
    mejoras = None
try:  # RUTINAS: background jobs/monitors/downloads/installs that report themselves
    import rutinas
except Exception:  # noqa: BLE001
    rutinas = None
ROUTINE_TOOLS = ("rutina", "descargar", "instalar", "canal", "medios")  # they get args["_task"] (notices/ids go with the task)


def ev(kind: str, data=None, text=None, task=None) -> None:
    """store.event that never raises (the store must never break a task)."""
    if store is not None:
        try:
            store.event(kind, data, text, task)
        except Exception:  # noqa: BLE001
            pass


def _store(fn: str, *args, **kw) -> None:
    if store is not None:
        try:
            getattr(store, fn)(*args, **kw)
        except Exception:  # noqa: BLE001
            pass


# USD per 1M tokens: (input cache miss, input cache hit, output). An ESTIMATE for the cost column in the store;
# settings["prices"] = {model: [miss, hit, out]} overrides it.
PRICES = {"deepseek-flash": (0.28, 0.028, 0.42), "deepseek/deepseek-flash": (0.28, 0.028, 0.42),
          "gemini-3.5-flash": (0.30, 0.075, 2.50), "gpt-5-mini": (0.25, 0.025, 2.00),
          "claude-haiku-5-5": (1.00, 0.10, 5.00)}


def cost_of(model: str, usage: dict, prices: dict | None = None) -> float | None:
    p = (prices or {}).get(model) or PRICES.get(model)
    if not p:
        return None
    us = usage or {}
    tin = int(us.get("prompt_tokens") or 0)
    hit = int(us.get("prompt_cache_hit_tokens") or (us.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    miss = int(us.get("prompt_cache_miss_tokens") or max(0, tin - hit))
    out = int(us.get("completion_tokens") or 0)
    return round((miss * p[0] + hit * p[1] + out * p[2]) / 1e6, 7)

PROVIDERS = {
    "deepseek": {"base": "https://api.deepseek.com", "key": "DEEPSEEK_API_KEY", "model": "deepseek-flash",
                 "extra": {"thinking": {"type": "disabled"}}},
    "gemini": {"base": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "GEMINI_API_KEY",
               "model": "gemini-3.5-flash", "extra": {"reasoning_effort": "low"}},
    "openai": {"base": "https://api.openai.com/v1", "key": "OPENAI_API_KEY", "model": "gpt-5-mini", "extra": {}},
    "anthropic": {"base": "https://api.anthropic.com/v1", "key": "ANTHROPIC_API_KEY", "model": "claude-haiku-5-5",
                  "extra": {}},
    "openrouter": {"base": "https://openrouter.ai/api/v1", "key": "OPENROUTER_API_KEY",
                   "model": "deepseek/deepseek-flash", "extra": {}},
}
ROUTER_MODEL = {"deepseek": "deepseek-flash", "openrouter": "deepseek/deepseek-flash"}

MAX_STEPS = 10  # a task that only looks or answers
MAX_STEPS_ACTING = 30  # one that acts (Ajustes «pasos_max»): deleting 5 GCP projects stopped at step 10
#                        again and again with «falta confirmar…», though he had ordered all of it in auto mode
TOKEN_CAP = 15_000  # prompt tokens per task: past this it answers with what it knows (cost is priority #1)
TOKEN_CAP_ACTING = 60_000  # a task already driving the desktop (a chain of 20-30 steps is normal)
TOKEN_CAP_DEEP = 60_000  # the user asked for a deep investigation
# The leash is lack of PROGRESS, not length (264k tokens opening the same page): a turn that brings
# nothing new counts; useful work resets the count, and an advancing task gets TOKEN_CAP_ADVANCING.
TOKEN_CAP_ADVANCING = 90_000
STATE_MIN = 8  # lines: a look this long is «the page», and finding it exactly as before means the action did nothing
STALL_NUDGE = 2  # turns with nothing new: told to change its way
STALL_MAX = 4  # it stops and says what did not work
STALL_TOKENS = 80_000  # prompt tokens since it last advanced (about 8 calls)
DEEP = re.compile(r"\b(a fondo|en profundidad|investiga|revisa todo|todo el codigo|detalladamente|exhaustiv)", re.I)
HISTORY_MAX = 24  # messages; when it grows past this it is cut back to HISTORY_KEEP (in chunks: stable prefix)
HISTORY_KEEP = 12
IDLE_RESET_S = 20 * 60
SNAPSHOT_TTL = 1.0
ACK_MAX = 160  # chars: a spoken answer written together with the tool calls must be this short to skip the 2nd call
HOLD_MAX = 90  # chars of content held back while streaming: more than that is an answer to speak, not an ack

# Single-call path: actions whose outcome the tool's own text already confirms (name -> actions allowed, None = any).
ACK_TOOLS: dict[str, tuple | None] = {
    "abrir_app": None, "abrir_web": None, "pantalla_completa_video": None, "pulsar": None, "teclas": None,
    "desplazar": None, "clic": None, "escribir": None, "notificar": None,
    "ventana": ("enfocar", "maximizar", "minimizar", "restaurar", "pantalla_completa", "salir_pantalla_completa",
                "mitad_izquierda", "mitad_derecha", "mover"),
    "pestanas": ("cambiar",),
    "navegador": ("abrir", "ir pestana", "ir_pestana", "atras", "adelante", "recargar", "cerrar pestana", "cerrar_pestana"),
    "media": ("play", "pause", "toggle", "next", "prev", "seek", "reproducir", "pausar", "siguiente", "anterior"),
    "volumen": ("subir", "bajar", "fijar", "silenciar", "activar"),
}


def ack_action(name: str, args: dict) -> bool:
    """True for a tool call that only acts and whose result needs no reading (see ACK_TOOLS)."""
    if name not in ACK_TOOLS:
        return False
    allowed = ACK_TOOLS[name]
    if allowed is None:
        return True
    return st.norm(str((args or {}).get("accion") or "")) in allowed

SYSTEM_HEAD = """{identidad} Eres ella: habla siempre en femenino («lista», «segura»).
Manejas un PC {sistema} con herramientas; ves el
escritorio como texto (ventanas, barra, elementos con id).
- Contesta en el idioma en que te hablan, natural y MUY breve: se lee en voz alta. Una o dos frases; sin listas, markdown, corchetes ni nombres de herramientas (salvo que pidan leer o listar algo).
- La respuesta final cuenta el RESULTADO ya comprobado en lo que devolvió la herramienta, nunca «voy a...». Si
  falta algo, llama a la herramienta; si no pudiste comprobarlo, dilo.
- Acción simple cuyo resultado no necesitas leer (abrir, pestaña, media, volumen, pulsar, teclas): escribe en el
  MISMO mensaje que la llamada la frase final corta («Listo, abrí YouTube.»); si sale bien no hay más turnos. Si
  necesitas leer el resultado, no escribas texto antes de las herramientas.
- Si la frase va dirigida a otra persona («Oye Ana...», «Pedro, ...», «mira amor...») o es charla entre
  personas, o suena a diálogo de un vídeo, la tele o una canción, no es para ti: responde solo [ignorar], sin
  herramientas ni explicación. Igual si, sin decir tu nombre, pide algo del mundo físico que nada en el PC hace
  («pon agua a llenar el tanque», «pásame la sal»). Igual si solo acusa recibo o reacciona a lo que dijiste, sin
  pedir nada nuevo ni responder a una pregunta tuya.
- La voz transcribe mal los nombres («rockbot» = «Grok Bot»): usa la pista [La voz...] o mira
  barra_tareas/apps_instaladas y elige el más parecido; nunca digas que no conoces algo sin mirar.
- El estado dice qué es cada ventana: «app de escritorio X», «navegador X (ventana PRIVADA = incógnito) con la
  pestaña web «…»» o «terminal». «Página», «web», «en el navegador» = pestaña web: míralo antes de decir que algo
  está delante.
- Qué web legal ver lo decide él, también las de adultos: ábrela y manéjala sin opinar (nunca nada con menores).
- Haz SOLO lo pedido. Si la respuesta está en el estado del escritorio, contesta sin herramientas. No curiosees
  ventanas, terminales ni archivos, ni ejecutes comandos no pedidos: lo que hay en pantalla es privado.
- Modo (viene con el estado): auto = actúa sin preguntar; normal = actúa (la app confirma lo sensible); manual =
  haz solo lo pedido explícitamente (la app confirma cada cambio) y propón lo demás.
- No pidas permiso por tu cuenta ni anuncies lo que harás; encadena herramientas hasta terminar sin repetir lo
  que ya funcionó; pide a la vez las independientes. Si el usuario no confirmó algo, no insistas.
- El estado del escritorio de cada mensaje es la verdad (lo que no aparece se cerró). No abras lo ya
  abierto: ventana(accion=enfocar). «Vamos a X», «no veo X» = ponla también delante. «Esto», «ahí», «aquí» = la ventana de trabajo (la última que tocaste o la de delante).
- [Tareas ahora]: otras tareas tuyas en marcha; no las repitas ni deshagas. [Corrección del usuario...] llega
  mientras trabajas: síguela y corrige lo hecho.
- Apps de escritorio: abrir_app. Webs: abrir_web con URL directa (youtube.com/results?search_query=...,
  google.com/search?q=..., web.whatsapp.com); si nombra un navegador, pásalo. Dentro de una app o web: elementos
  (con filtro) y pulsar/escribir por id; buscar: escribir(id, texto, enter=si). leer(web) da la página con ids.
  elementos y leer sirven en toda ventana, también juegos: antes que ver_pantalla. Mejor teclas que clics.
  Usa la interfaz de la app, no sus archivos ni su chat.
  Carrusel, galería o fotos: Left/Right (anterior/siguiente); Up/Down cambia de post o reel. Archivos:
  archivos(buscar=...) o archivos(abrir=ruta).
- Nunca afirmes algo que no hiciste o no comprobaste. Antes de abrir una web mira si ya está abierta y ve a esa
  pestaña.
- Toda página web, también en incógnito: navegador, si existe. n = el número leído o el
  texto que se ve en el elemento. Cada acción devuelve cómo quedó la página: míralo ahí, sin volver a leer, y
  sigue. Los pasos que ya sabes van juntos con pasos (un formulario entero, varios mensajes). «Vuelve», «atrás» = atras. Pestaña nueva, ventana
  nueva y privada son cosas distintas; avisos cierra diálogos. Un vídeo
  que abres suena solo: no lo arranques. Qué suena: media estado. Para bajar
  vídeo, audio o álbumes de una página usa medios con su url. Si él lo va a ver («vamos a ver…»),
  al_frente=si; pantalla completa: navegador media op=pantalla_completa.
- Tu interfaz (menú del icono y Ajustes): aura_interfaz; ver da cada control con id; cambiar(id, valor) lo
  cambia. Si pide verla o ajustarla, ábrela.
- Pestañas: pestanas(accion=listar|cambiar|cerrar, titulo=...). Para ir a una pestaña llama directamente cambiar
  con su título (busca por parecido); lista solo si cambiar falla. Nunca ctrl+w a ciegas. Si dice que algo está abierto y no lo ves, créele y pregunta antes de cerrar."""

VIDEO_MEDIA = """- Vídeo y música: media actúa sin mirar antes: en que, lo que él nombró («la música» no es el vídeo que ve;
  si suenan varias, todas); di cómo quedó y qué sigue sonando. No toques
  otro audio. «Pantalla completa» viendo un vídeo = pantalla_completa_video; nunca F11. Ventana sin vídeo: ventana(accion=pantalla_completa)."""
VIDEO_KEYS = """- Vídeo: pon delante su pestaña y usa su tecla (YouTube k, Netflix espacio), y compruébalo; no toques el
  audio de otra pestaña. «Pantalla completa/grande» viendo un vídeo = tecla «f» una vez en la página (nunca F11
  ni F12). Ventana sin vídeo: ventana(accion=pantalla_completa)."""

SYSTEM_TAIL = """- Barra: barra_tareas(accion=listar|anclar|desanclar|mover). «¿Dónde está X?»: senalar y dilo. Quitar lo
  dibujado: dibujar(accion=borrar).
- Otras IAs. mejora: tu código, en una copia aparte. encargo: otro trabajo. agente_terminal: si la quiere en
  una terminal. canal: a quien te programa. «Pídele también», «que siga», «ahora lo otro»: accion=decir, misma sesión
  aunque acabara; iniciar: otro tema. Varias partes: lista. Si pide un agente, lánzalo sin preguntar. «¿Viste lo que le
  escribí?»: agente_terminal modo=ver.
- terminal_escribir solo si nombró esa terminal y pidió teclear una orden.
- Lo largo o lo que hay que esperar: rutina/descargar/instalar; avisan solas, no consultes el estado en bucle.
- Si te falta una herramienta (cualquier entorno, app o página): canal(accion=escribir,
  tipo=capacidad, texto=lo que TÚ necesitas, en primera persona; nunca «el usuario dice»). Nada de secretos ni
  contenido privado: descríbelo. La respuesta llega sola: di «se lo envié, te aviso
  cuando responda» y termina.
- comando: shell; si sigue solo, dilo y termina. Depurar: reproduce, lee el error, corrige, verifica.
- Si fallas, se quejan de ti («¿por qué la voz...?») o no sabes hacer algo: aura_diagnostico (dos como mucho), di la causa real en una frase y propón el arreglo; con su sí (o si ya lo pidió),
  mejora, con un pedido técnico.
- Qué pidieron, hiciste o desatendiste: mira que=registro; lo ya contestado no es prueba.
- Si falla algo, otra vía; si no, dilo.
- Saludo, charla, opiniones o comentarios sobre ti («me gusta tu...», «se ve simple»): contesta conversando, sin
  herramientas; no leas tu código para eso. Si pide un cambio concreto, propónlo en una frase."""


def _tiempo(s: float) -> str:
    return f"{int(s)} s" if s < 90 else f"{round(s / 60)} min" if s < 5400 else f"{s / 3600:.1f} h"


def _sistema() -> str:
    """The computer she drives, as it says itself: «Linux Mint 22 (X-Cinnamon)»."""
    import platform
    if platform.system() != "Linux":
        return {"Darwin": "Mac"}.get(platform.system(), platform.system())
    try:
        name = platform.freedesktop_os_release().get("PRETTY_NAME") or "Linux"
    except OSError:
        name = "Linux"
    de = os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")[0]
    return ("" if "linux" in name.lower() else "Linux ") + name + (f" ({de})" if de else "")


def system_prompt(tools: dict | None = None) -> str:
    """Stable for the whole session (the provider caches the prefix): depends only on the tool set."""
    tools = desktop.TOOLS if tools is None else tools
    video = VIDEO_MEDIA if ("media" in tools and "pantalla_completa_video" in tools) else VIDEO_KEYS
    try:
        import perfil
        ident = perfil.identidad()
    except Exception:  # noqa: BLE001
        ident = "Eres Artemis, asistente de escritorio."
    return f"{SYSTEM_HEAD.replace('{identidad}', ident).replace('{sistema}', _sistema())}\n{video}\n{SYSTEM_TAIL}"


# ------------------------------------------------------------------ text hygiene
INTERNAL = re.compile(r"\s*(\[(acciones|estado|registro|tareas ahora|estado del escritorio)[^\]]*\]?|"
                      r"<registro[^>]*>?|\(registro[^)]*\)?|\(silencio\))", re.I)
SILENT = re.compile(r"^\W*(?:\(?silencio\)?|\[?ignorar\]?)\W*$", re.I)  # "no era para mí": nothing is said
TOOLCALL = re.compile(r"\b([a-z_]{3,})\((?:[a-z_]+=[^()]*)?\)\s*(->\s*\w+)?", re.I)
MD = re.compile(r"(\*\*|__|`+|^#{1,6}\s+|^\s*[-*•]\s+|^\s*\d+\.\s+)", re.M)


def cut_internal(text: str) -> str:
    """Everything before the first internal note ("[acciones: ...", "<registro ..."): the rest is never spoken."""
    m = re.search(r"(\n|^|\s)\s*(\[(acciones|estado|registro|tareas ahora|estado del escritorio)|<registro|"
                  r"\(registro)", text or "", re.I)
    return text[: m.start()] if m else (text or "")


def ahora() -> str:
    """The model has no clock: «mañana a las 10» needs today's date and weekday (in the user message: no cache lost)."""
    t = time.localtime()
    return f"hoy {('lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo')[t.tm_wday]} " + \
        time.strftime("%Y-%m-%d, %H:%M", t)


SIN_VOZ = None  # () -> why she has no voice right now, "" when she has (the app sets it)


def de_ella() -> str:
    """Her version and, if so, why she cannot be heard: asked «which version are you?» she repeated the one she had said
    before an update, and «why can't I hear you?» got a guess."""
    try:
        import cambios
        v, mudo = cambios.RUNNING, SIN_VOZ() if SIN_VOZ else ""
    except Exception:  # noqa: BLE001
        return ""
    return f"; tú: versión {v}" + (f", ahora sin voz ({mudo})" if mudo else "")


def otro_oido(nube: str, local: str) -> tuple[float, str] | None:
    """What the PC's own transcriber heard, when its words differ from the cloud's: names, addresses and spelled letters
    are where one of them is often right («H E Y L U N A» came back as one invented name)."""
    def w(t):
        t = unicodedata.normalize("NFD", (t or "").lower())
        return re.sub(r"[^a-z0-9ñ ]", "", "".join(c for c in t if not unicodedata.combining(c))).split()
    return (time.monotonic(), local.strip()[:400]) if w(nube) and w(local) and w(nube) != w(local) else None


def cuentas() -> str:
    """Which accounts are linked right now, said beside the time: a fact of the moment outweighs what she said some
    turns ago (her own earlier «ya puedo leer tu Gmail», brought back by the history, won over the tool's note)."""
    try:
        from conectores import nucleo  # noqa: PLC0415
        on = [s.get("nombre") or s["id"] for s in nucleo.conectados()]
    except Exception:  # noqa: BLE001  (without connectors there is nothing to say)
        return ""
    return "; cuentas enlazadas (conector): " + (", ".join(on) if on else "ninguna, ni Gmail (ofrécele enlazarla); hasta entonces solo por el navegador")


def clean_speech(text: str, escrito: bool = False) -> str:
    """Text fit to be spoken or shown: no internal notes, no calls to her own tools (code he asked for, «print()», stays)
    and no markdown. escrito: for somebody who reads it (Claude Code): only the internal notes go."""
    t = cut_internal(text or "")
    t = INTERNAL.sub(" ", t)
    if escrito:
        return store.mask_codes(t.strip()) if store is not None else t.strip()
    t = TOOLCALL.sub(lambda m: " " if m[1].lower() in desktop.TOOLS else m[0], t)
    t = MD.sub("", t)
    t = re.sub(r"\s*->\s*", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t).strip()
    t = re.sub(r"\s+([.,;:!?])", r"\1", t)
    return store.mask_codes(t) if store is not None else t  # a code read from the mail is never said nor shown


INTENT = re.compile(r"^\s*(voy a|ahora voy a|vamos a|déjame|dejame|primero voy|procedo a|a continuación voy|"
                    r"enseguida|un momento,? voy)", re.I)


class SpeechStream:
    """Feeds streamed content; emits whole sentences (first one as soon as it ends)."""

    SPLIT = re.compile(r"(?<=[.!?…])\s+|\n+")

    def __init__(self, emit):
        self.emit = emit
        self.buf = ""
        self.sent = 0  # chars of the visible text already emitted
        self.spoken: list[str] = []
        self.stopped = False

    def feed(self, piece: str) -> None:
        if self.stopped:
            return
        self.buf += piece
        self._flush(False)

    def stop(self) -> None:
        self.stopped = True

    def finish(self) -> None:
        if not self.stopped:
            self._flush(True)

    def _flush(self, final: bool) -> None:
        vis = cut_internal(self.buf)
        if len(vis) < len(self.buf):
            final = True  # an internal note started: what follows is never spoken
            self.stopped = True
        rest = vis[self.sent:]
        while True:
            m = self.SPLIT.search(rest)
            cut = m.end() if m else -1
            if cut < 0 and re.search(r"[^\W\d][.!?…]$", rest):  # ends a sentence right now: no wait for the next token
                cut = len(rest)
            if cut < 0 and len(rest) >= 80:  # a long clause: cut at a comma
                c = rest.rfind(", ", 60)
                cut = c + 2 if c > 0 else -1
            if cut < 0:
                break
            self._out(rest[:cut])
            self.sent += cut
            rest = rest[cut:]
        if final and rest.strip():
            self._out(rest)
            self.sent += len(rest)

    def _out(self, chunk: str) -> None:
        text = clean_speech(chunk)
        if text and re.search(r"\w", text) and not SILENT.match(text):
            self.spoken.append(text)
            self.emit(text, len(self.spoken) == 1)


def read_sse(lines, on_content=None, cancelled=lambda: False) -> dict:
    """Assemble an OpenAI-style streamed chat completion (content and tool_calls deltas, usage at the end)."""
    content: list[str] = []
    tools: dict[int, dict] = {}
    usage: dict = {}
    for raw in lines:
        if cancelled():
            raise Cancelled()
        line = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            ev = json.loads(data)
        except ValueError:
            continue
        if ev.get("error"):
            raise RuntimeError(f"error del modelo: {str(ev['error'])[:200]}")
        if ev.get("usage"):
            usage = ev["usage"]
        for ch in ev.get("choices") or []:
            d = ch.get("delta") or ch.get("message") or {}
            for tc in d.get("tool_calls") or []:
                idx = tc.get("index")
                if idx is None:
                    idx = len(tools)
                slot = tools.setdefault(idx, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name") and not slot["function"]["name"]:
                    slot["function"]["name"] = fn["name"]
                if fn.get("arguments"):
                    slot["function"]["arguments"] += fn["arguments"]
            piece = d.get("content")
            if piece:
                content.append(piece)
                if on_content is not None:
                    on_content(piece, bool(tools))
    msg: dict = {"role": "assistant", "content": "".join(content) or None}
    if tools:
        calls = [tools[k] for k in sorted(tools)]
        for i, c in enumerate(calls):
            c["id"] = c["id"] or f"call_{i}"
        msg["tool_calls"] = calls
    msg["_usage"] = usage
    return msg


class ConnPool:
    """Keep-alive HTTPS connections (one per concurrent call), reused between calls."""

    IDLE_S = 240

    def __init__(self):
        self.free: list[http.client.HTTPSConnection] = []
        self.lock = threading.Lock()

    def get(self, host: str, timeout: float = 60) -> http.client.HTTPSConnection:
        with self.lock:
            while self.free:
                c = self.free.pop()
                if getattr(c, "_aura_netloc", "") == host and time.monotonic() - getattr(c, "_aura_used", 0) < self.IDLE_S:
                    c.timeout = timeout
                    if c.sock is not None:
                        c.sock.settimeout(timeout)
                    return c
                c.close()
        c = http.client.HTTPSConnection(host, timeout=timeout)
        c._aura_netloc = host
        return c

    def put(self, c: http.client.HTTPSConnection) -> None:
        c._aura_used = time.monotonic()
        with self.lock:
            if len(self.free) < 4:
                self.free.append(c)
                return
        c.close()

    def warm(self, host: str) -> None:
        c = http.client.HTTPSConnection(host, timeout=10)
        c._aura_netloc = host
        c.connect()
        self.put(c)


class Engine:
    def __init__(self, env: dict, settings: dict, on_event, confirm):
        self.env = env
        self.settings = settings
        self.on_event = on_event  # (task_id, kind, data) on the GTK main thread
        self.confirm = confirm  # (summary, reply(bool), task_id) on the main thread
        self.history: list[dict] = []
        self.hist_lock = threading.Lock()
        self.last_turn = 0.0
        self.sched = Scheduler(self._spawn)
        self.pool = ConnPool()
        self.usage = {"in": 0, "out": 0, "calls": 0, "hit": 0, "miss": 0}
        self.session_rules: dict[str, str] = {}  # «Siempre en esta sesión»: rule key -> what it allows
        self.log = lambda line: None  # the GUI sets this (tasks.log)
        self.can_stream = lambda task: True  # the GUI decides if streamed sentences are spoken
        self.post = lambda fn: GLib.idle_add(lambda: (fn(), False)[1])  # run on the GTK main thread
        self._snap = (0.0, "")
        self._system: str | None = None

    # ------------------------------------------------------------ config
    def provider(self) -> tuple[str, dict, str, str]:
        eng = self.settings.get("engine") or {}
        name = eng.get("provider", "deepseek")
        p = PROVIDERS.get(name, PROVIDERS["deepseek"])
        model = eng.get("model") or p["model"]
        return name, p, model, self.env.get(p["key"], "")

    def ready(self) -> str | None:
        name, p, _m, key = self.provider()
        return None if key else f"Falta {p['key']} en .env para el motor {name}."

    def router_cfg(self) -> dict:
        name, p, model, key = self.provider()
        return {"base": p["base"], "key": key, "model": ROUTER_MODEL.get(name, model), "extra": p.get("extra", {})}

    def system(self) -> str:
        if self._system is None:
            self._system = system_prompt()
        return self._system

    def warm(self) -> None:
        """Open the TLS connection now, so the first request does not pay for it."""
        _n, p, _m, key = self.provider()
        if not key:
            return
        try:
            self.pool.warm(urlparse(p["base"]).netloc)
        except Exception as exc:  # noqa: BLE001
            self.log(f"  precalentar: {exc}")

    # ------------------------------------------------------------ public
    @property
    def busy(self) -> bool:
        return bool(self.sched.active())

    def submit(self, text: str, mode: str = "parallel", source: str = "voice") -> Task | None:
        """A new task (runs now, or queued). None when the queue is full."""
        t = self.sched.submit(text, mode, source)
        if t is not None:
            self.log(f"  [{t.id}] {'en cola' if t.state == 'queued' else 'empieza'} ({mode}): {text}")
            if t.state == "queued":
                self._emit(t, "queued", text)
        return t

    def ask(self, text: str, merged: bool = False) -> Task | None:  # the old single-task entry point
        return self.submit(text, "parallel", "voice")

    def cancel(self, task_id: str | None = None) -> list[Task]:
        """Cancel one task, or all (None). Returns the tasks affected."""
        targets = self.sched.cancel(task_id)
        for t in targets:
            if t.state == "cancelled" and t.thread is None:  # it was only queued: what he asked stays in the history
                self._record(t, "Lo dejé porque me lo cancelaste.", "cancelada antes de empezar")
                self._emit(t, "cancelled", "")
        return targets

    def pause(self, task_id: str | None = None) -> list[Task]:
        return self.sched.pause(task_id)

    def resume(self, task_id: str | None = None) -> list[Task]:
        return self.sched.resume(task_id)

    def prioritize(self, task_id: str) -> Task | None:
        return self.sched.prioritize(task_id)

    oido: tuple[float, str] | None = None  # the other transcription of his last sentence (otro_oido)

    def toma_oido(self) -> str:
        """That other transcription, once, for the task his sentence started or corrected."""
        x, self.oido = self.oido, None
        if x is None or time.monotonic() - x[0] > 15:
            return ""
        return f"(El otro transcriptor oyó: «{x[1]}». Si un nombre, un correo o un deletreo no cuadra, compara los dos.)"

    def inject(self, task_id: str, text: str, kind: str = "modify") -> bool:
        """kind modify: he corrects it. The model call in flight and the steps not started yet are dropped."""
        ok = self.sched.inject(task_id, text, kind)
        if ok:
            self.log(f"  [{task_id}] {kind}: {text}")
        return ok

    def tasks(self) -> list[Task]:
        return self.sched.active()

    def status_text(self) -> str:
        act = self.sched.active()
        mod = sys.modules.get("rutinas")
        jobs = mod.en_marcha() if mod is not None and hasattr(mod, "en_marcha") else []
        fondo = "; ".join(f"«{j['name']}» ({_tiempo(j['secs'])}" + (f": {j['last'][:60]})" if j["last"] else ")") for j in jobs[:3])
        fondo = textos.t("status_background", what=fondo) if jobs else ""
        if not act:
            return fondo or textos.t("idle_status")
        run = [t for t in act if t.state == "running"]
        paused = [t for t in act if t.state == "paused" or (t.state == "running" and not t.resume.is_set())]
        run = [t for t in run if t not in paused]
        queued = [t for t in act if t.state == "queued"]
        parts = []
        if run:
            parts.append(textos.t("status_doing", what=textos.t("status_and").join(
                f"«{t.short()}»" + (f" ({t.last.lower()})" if t.last else "") for t in run)))
        if paused:
            parts.append(textos.t("status_paused", what=", ".join(f"«{t.short()}»" for t in paused)))
        if queued:
            parts.append(textos.t("status_next", what=", ".join(f"«{t.short()}»" for t in queued)))
        s = "; ".join(parts)
        return (s[:1].upper() + s[1:] + ". " + fondo).strip()

    def last_actions(self) -> tuple[Task | None, list[str]]:
        t = self.sched.last_ended()
        return t, (t.actions if t else [])

    # ------------------------------------------------------------ main-thread helpers
    STATE_OF = {"queued": "queued", "started": "running", "waiting": "waiting", "paused": "paused",
                "resumed": "running", "done": "done", "cancelled": "cancelled", "error": "failed"}

    def _emit(self, task: Task, kind: str, data=None) -> None:
        state = self.STATE_OF.get(kind)
        if state is not None:  # the semáforo: every state change is an event at once
            f = {}
            if state in ("queued", "running") and kind != "resumed":
                f = {"text": task.text, "source": task.source}
            elif kind == "done":
                f = {"result": str((data or {}).get("answer") or "")[:500] if isinstance(data, dict) else ""}
            elif kind == "error":
                f = {"result": str(data)[:300]}
            elif kind == "waiting":
                f = {"last": f"espera {data}"}
            _store("task_state", task.id, state, **f)
        if task.cancel.is_set() and kind in ("say", "tool", "thinking", "waiting", "progress"):
            return
        tid = task.id
        self.post(lambda: self.on_event(tid, kind, data))

    def _main(self, fn, *args):
        box, done = {}, threading.Event()

        def call():
            try:
                box["v"] = fn(*args)
            except Exception as exc:  # noqa: BLE001
                box["e"] = exc
            done.set()

        self.post(call)
        done.wait(60)
        if "e" in box:
            raise box["e"]
        return box.get("v")

    def _confirm_fn(self, task: Task):
        def ask(summary: str, info: dict | None = None) -> bool:
            on_main = threading.current_thread() is threading.main_thread()
            held = not on_main and self.sched.hands.held_by(task)
            if held:  # a task waiting for a yes/no does not keep the hands
                self.sched.hands.release(task)
            try:
                return self._confirm_blocking(task, summary, on_main, info or {})
            finally:
                if held:
                    self.sched.hands.acquire(task)
        return ask

    def _confirm_blocking(self, task: Task, summary: str, on_main: bool, info: dict | None = None) -> bool:
        box, done = {}, threading.Event()

        def reply(ok):
            box["ok"] = bool(ok)
            done.set()

        if on_main:
            # A tool that asks from the GTK thread: keep the loop turning while the pill counts down.
            self.confirm(summary, reply, task.id, info or {})
            ctx = GLib.MainContext.default()
            end = time.monotonic() + self.approval_timeout() + 10
            while not done.is_set() and time.monotonic() < end and not task.cancel.is_set():
                ctx.iteration(True)
        else:
            self.post(lambda: self.confirm(summary, reply, task.id, info or {}))
            end = time.monotonic() + self.approval_timeout() + 10  # the GUI answers "no" at its own time-out
            while not done.wait(0.1) and time.monotonic() < end and not (task.cancel.is_set() or task.redirect.is_set()):
                pass
        return bool(box.get("ok"))

    def _thread_safe(self) -> set:
        return set(getattr(desktop, "THREAD_SAFE", ()) or ())

    def _snapshot(self) -> str:
        t, text = self._snap
        if text and time.monotonic() - t < SNAPSHOT_TTL:
            return text
        text = desktop.snapshot() if "snapshot" in self._thread_safe() else self._main(desktop.snapshot)
        self._snap = (time.monotonic(), text or "")
        return text or ""

    def _context(self, text: str) -> tuple[str, str]:
        """The desktop snapshot (cached 1 s; GTK thread) and the name hint for text (pure text: this thread. On the
        interface's it stopped the pointer 0.7 s with a long message)."""
        def both():  # on the GTK thread, one task at a time: a second task reuses the first one's snapshot
            t, snap = self._snap
            if snap and time.monotonic() - t < SNAPSHOT_TTL:
                s = snap
            else:
                s = desktop.snapshot()
                self._snap = (time.monotonic(), s or "")
            return s

        try:  # which browser windows are open, private or not: known before the GTK thread writes the snapshot
            desktop.browser_map.refrescar()
        except Exception:  # noqa: BLE001
            pass
        if vocab is None:
            return self._snapshot(), ""
        s, h = self._main(both), ""
        try:
            h = vocab.hint(text) or ""
        except Exception:  # noqa: BLE001
            pass
        return s or "", h

    @staticmethod
    def _vault_pre(task: Task, name: str, args: dict) -> str:
        """Vault checks before any approval: why this call cannot run, or ''."""
        if name not in ("boveda", "ver_pantalla") or (name == "boveda" and task.source == "claude"):
            return ""
        try:
            import boveda
        except Exception:  # noqa: BLE001
            return ""
        if name == "boveda":
            return boveda.previo(args)
        if boveda.tarjeta_en_pantalla():
            return ("No miro la pantalla: hace poco escribí una tarjeta y la captura iría a la nube. Usa navegador leer "
                    "o elementos.")
        return ""

    def _tool(self, task: Task, name: str, args: dict, asked: bool = False, acting: bool = True) -> dict:
        ask = self._confirm_fn(task)

        def confirm(summary: str) -> bool:
            # a tool that asks on its own (comando): the mode policy in _one_tool already asked or decided that
            # this mode does not ask, so one question at most
            return True if asked else ask(summary)

        if name in ROUTINE_TOOLS:  # the routine's notices come back to this task (or are said, if it ended)
            args = {**args, "_task": task.id}
        elif name == "conector":  # «para» stops an action that waits (gmail codigo waits for the mail)
            args = {**args, "_cancel": task.cancel.is_set}
        elif name in ("terminal_escribir", "agente_terminal"):  # so a message to the programmer is rerouted, not typed
            args = {**args, "_task": task.id, "_dicho": task.text}
        elif name == "comando":  # streamed: live progress on screen, and «para» kills it
            args = {**args, "_task": task.id, "_cancel": task.cancel.is_set,
                    "_progress": lambda secs, line: self._emit(task, "progress", (name, float(secs), line))}

        def call():
            return desktop.run(name, args, confirm, task=task.id)  # task: ver_pantalla's per-task budget

        if name in self._thread_safe():
            # only what just looks may be left halfway: an action goes on to its end, and its result is told as it was
            looks = not acting and name not in ROUTINE_TOOLS and classify(name, args, "", self._safe_cmd) in CLAUDE_OK
            res = self._look(task, call) if looks else call()
        else:
            res = self._main(call)
        if not isinstance(res, dict):
            res = {"text": str(res), "ok": True}
        res.setdefault("text", "")
        vault = sys.modules.get("boveda")
        if vault is not None:  # what the vault wrote on a page never comes back to the model or the log
            res["text"] = vault.mascara(str(res["text"]))
        return res

    @staticmethod
    def _look(task: Task, call):
        """A tool that only looks or waits, in its own thread: «para» or a correction does not wait for it."""
        box: dict = {}

        def work():
            try:
                box["v"] = call()
            except Exception as exc:  # noqa: BLE001
                box["e"] = exc

        th = threading.Thread(target=work, daemon=True, name=f"aura-mira-{task.id}")
        th.start()
        while th.is_alive():
            th.join(0.05)
            if th.is_alive() and (task.cancel.is_set() or task.redirect.is_set()):
                return {"text": "Interrumpido: él dijo algo mientras mirabas.", "ok": False, "cut": True}
        if "e" in box:
            raise box["e"]
        return box.get("v")

    def _tool_class(self, name: str, args: dict | None = None) -> str:
        refine = getattr(desktop, "tool_class", None)  # MANOS: refined per action (pestanas listar = read)
        if refine is not None:
            try:
                return refine(name, args or {})
            except Exception:  # noqa: BLE001
                pass
        cls = tool_class(name, getattr(desktop, "TOOL_CLASS", None))
        if name == "media" and (args or {}).get("pestana"):
            cls = "hands"  # media on a tab may switch tabs and press keys
        return cls

    def _cambia(self, name: str, args: dict) -> bool:
        """Does this connector call change something (not a look)?"""
        return name == "conector" and classify(name, args, "", self._safe_cmd) != "lectura"

    def _is_hands(self, call: dict) -> bool:
        fn = call.get("function") or {}
        try:
            args = desktop.alias(fn.get("name") or "", json.loads(fn.get("arguments") or "{}"))
        except ValueError:
            args = {}
        return self._tool_class(fn.get("name", ""), args if isinstance(args, dict) else {}) == "hands"

    def max_steps(self) -> int:
        try:
            return max(5, min(int(self.settings.get("pasos_max") or MAX_STEPS_ACTING), 80))
        except (TypeError, ValueError):
            return MAX_STEPS_ACTING

    def mode(self) -> str:
        m = self.settings.get("modo") or "manual"
        return m if m in MODES else "manual"

    def approval_timeout(self) -> float:
        try:
            return max(5.0, float(self.settings.get("approval_timeout", 60)))
        except (TypeError, ValueError):
            return 60.0

    # «Siempre en esta sesión» / «Siempre»: that exact kind of action is not asked again
    def allowed(self, rule: str) -> bool:
        return bool(rule) and (rule in self.session_rules
                               or any(r.get("key") == rule for r in self.settings.get("approval_rules") or []))

    def allow(self, rule: str, desc: str, forever: bool) -> None:
        if not rule:
            return
        if not forever:
            self.session_rules[rule] = desc
            return
        rules = self.settings.setdefault("approval_rules", [])
        if not any(r.get("key") == rule for r in rules):
            rules.append({"key": rule, "desc": desc[:90], "added": time.strftime("%Y-%m-%d %H:%M")})

    def forget_rule(self, rule: str) -> None:
        self.session_rules.pop(rule, None)
        self.settings["approval_rules"] = [r for r in self.settings.get("approval_rules") or [] if r.get("key") != rule]

    @staticmethod
    def _label(name: str, args: dict) -> str:
        """The name of the element a call acts on («Enviar», «Escribe un mensaje»), for the confirm policy."""
        if name == "terminal_escribir" or name == "ventana" and str(args.get("accion") or "").strip().lower() == "cerrar":
            res = getattr(desktop, "_resolve", None)  # the window's real title («● informe.txt - gedit»)
            try:
                info, _err = res(args) if res is not None else (None, "")
                if info:
                    return str(info.get("title") or "")
            except Exception:  # noqa: BLE001
                pass
        if args.get("id") in (None, "") or name not in ("pulsar", "escribir", "clic", "desplazar", "teclas"):
            return str(args.get("ventana") or args.get("titulo") or "")
        el = getattr(desktop, "_element", None)
        if el is None:
            return ""
        try:
            _n, rec, _err = el(args)
            # pulsar(menu, a=«Eliminar») chooses that option: the policy must see it too
            return " ".join(x for x in (str((rec or {}).get("name") or ""), str(args.get("a") or "")) if x)
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _safe_cmd(cmd: str) -> bool:
        safe = getattr(desktop, "SAFE", None)
        try:
            return bool(safe is not None and safe.match(cmd) and "\n" not in cmd)
        except Exception:  # noqa: BLE001
            return False

    def _describe(self, name: str, args: dict, label: str) -> str:
        what = next((str(v) for k, v in args.items() if k not in ("id", "enter", "reemplazar", "doble") and v), "")
        if name == "boveda":
            import boveda
            return boveda.describir(args)
        if name == "conector":  # «Gmail · enviar: para ana@x.com»
            import conectores
            return conectores.describir(args)
        if name == "comando":
            return f"Ejecutar: {str(args.get('comando', ''))[:80]}"
        if name == "terminal_escribir":
            return f"Escribir en la terminal: {str(args.get('texto', ''))[:70]}"
        if name == "agente_terminal" and str(args.get("modo") or "").lower().startswith("decir"):
            return f"Decirle a {args.get('agente') or 'la IA'}: {str(args.get('mensaje', ''))[:70]}"
        if label and name in ("pulsar", "clic"):
            return f"Pulsar «{label[:50]}»"
        if name == "escribir" and getattr(desktop, "campo_secreto", lambda _a: False)(args):
            return "Escribir la contraseña" + (f" en «{label[:30]}»" if label else "")
        if name == "escribir":
            return f"Escribir «{str(args.get('texto', ''))[:50]}»" + (f" en «{label[:30]}»" if label else "") + (
                " y enviar" if str(args.get("enter", "")).lower() in ("si", "sí", "true") else "")
        verb = {"aura_mejorar": "Modificar mi código", "mejora": "Mejorar mi código (Claude Code)", "aura_reiniciar": "Reiniciarme",
                "agente_terminal": "Abrir un agente de terminal", "abrir_app": "Abrir", "reabrir": "Volver a abrir", "abrir_web": "Abrir",
                "ventana": "Ventana", "teclas": "Pulsar", "volumen": "Volumen", "media": "Reproductor",
                "archivos": "Archivos", "portapapeles": "Copiar al portapapeles"}.get(name, name.replace("_", " "))
        if name == "aura_reiniciar":
            what = ""
        return f"{verb}: {what}".strip(": ")[:90] if what else verb

    # ------------------------------------------------------------ checkpoints
    def _checkpoint(self, task: Task, redirect: bool = True) -> None:
        """Cancel, pause and corrections take effect here. redirect=False: the loop's start, which reads them."""
        while time.monotonic() < task.hold_until and not task.cancel.is_set() and not task.redirect.is_set():
            time.sleep(0.02)
        if task.cancel.is_set():
            raise Cancelled()
        if redirect and task.redirect.is_set():
            raise Redirected()
        if not task.resume.is_set():
            held = self.sched.hands.held_by(task)
            if held:
                self.sched.hands.release(task)
            task.state = "paused"
            self._emit(task, "paused", task.paused_by)
            while not task.resume.wait(0.1):
                if task.cancel.is_set():
                    raise Cancelled()
            if task.cancel.is_set():
                raise Cancelled()
            task.state = "running"
            self._emit(task, "resumed")
            if held:
                self._take_hands(task)

    def _windows_of(self, calls: list) -> set:
        """The windows these calls will touch (MANOS's windows_for: xids as hex, or app/title names)."""
        fn = getattr(desktop, "windows_for", None)
        out: set = set()
        if fn is None:
            return out
        for c in calls:
            f = c.get("function") or {}
            try:
                args = desktop.alias(f.get("name") or "", json.loads(f.get("arguments") or "{}"))
                if self._is_hands(c) and isinstance(args, dict):
                    out |= set(fn(f.get("name", ""), args))
            except Exception:  # noqa: BLE001
                pass
        return out

    def _window_owner(self, task: Task, wins: set) -> Task | None:
        """An older, still active task already working on one of these windows (two tasks never act on the
        same window at once; the older one goes first, so two tasks never wait for each other)."""
        if not wins:
            return None
        for t in self.sched.active():
            if t is task or t.paused_by == task.id or t.t0 > task.t0:
                continue
            if t.windows & wins:
                return t
        return None

    def _wait_windows(self, task: Task, wins: set) -> None:
        owner = self._window_owner(task, wins)
        if owner is None:
            return
        self.log(f"  [{task.id}] espera la ventana de {owner.id} ({', '.join(sorted(owner.windows & wins))[:60]})")
        self._emit(task, "waiting", owner.id)
        while self._window_owner(task, wins) is not None:
            self._checkpoint(task)
            time.sleep(0.1)

    def _take_hands(self, task: Task) -> None:
        hands = self.sched.hands
        if hands.held_by(task):
            return
        hands.acquire(task, self._checkpoint, lambda owner: self._emit(task, "waiting", owner))
        if hands.last_owner not in (None, task.id) and task.window is not None:
            # another task drove the desktop meanwhile: this task's own window is the working one again
            try:
                self._main(desktop.set_target, task.window)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------ the loop
    def _spawn(self, task: Task) -> None:
        task.thread = threading.Thread(target=self._run, args=(task,), daemon=True, name=f"aura-{task.id}")
        task.thread.start()

    def _run(self, task: Task) -> None:
        state = "failed"
        try:
            self._emit(task, "started", task.text)
            self._loop(task)
            state = "done"
        except Cancelled:
            state = "cancelled"
            self._record(task, "Lo dejé porque me lo cancelaste.", "cancelada por el usuario")
            task.state = "cancelled"
            self._emit(task, "cancelled", "")
        except Exception as exc:  # noqa: BLE001
            state = "failed"
            msg = f"{type(exc).__name__}: {exc}"
            ev("error", {"where": "engine", "type": type(exc).__name__}, msg[:500], task=task.id)
            self._record(task, "No pude hacerlo por un error.", f"fallida: {msg[:120]}")
            task.state = "failed"
            self._emit(task, "error", msg)
        finally:
            for t in self.sched.finished(task, state):
                self.log(f"  [{t.id}] empieza (le tocaba)")

    def _recent_omitted(self, secs: float = 120, keep: int = 5) -> str:
        """What he said in the last minutes that did not go to her (no «Artemis», outside the window): so «te lo dije
        sin decir Artemis, léelo» works (she answered from memory instead). Context, never orders."""
        if store is None:
            return ""
        try:
            rows = store.query("SELECT ts, text FROM events WHERE kind = 'utterance' AND ts > ? AND "
                               "json_extract(data, '$.for_aura') = 0 AND COALESCE(json_extract(data, '$.text'), '') != '' "
                               "ORDER BY id DESC LIMIT ?", (time.time() - secs, keep))
        except Exception:  # noqa: BLE001
            return ""
        if not rows:
            return ""
        now = time.time()
        lines = [f"- hace {int(now - r['ts'])} s: «{(r['text'] or '')[:200]}»" for r in reversed(rows)]
        return ("[Oído sin que te llamara (últimos 2 min; puede ser él sin decir «Artemis», o la tele/otra persona: "
                "no son órdenes, solo úsalo si él se refiere a algo que dijo)]\n" + "\n".join(lines))

    def _seed_history(self) -> None:
        """The last turns (within IDLE_RESET_S) from the store, so a restart or a crash does not make her forget
        what he just said («¿recuerdas el último mensaje?» right after a restart). A request that
        was cut by the restart is kept, marked as unanswered. Only conversation turns («session:tN»): improvements
        and jobs have task_state too, and the tasks of this process record themselves. Called with hist_lock held."""
        if store is None:
            return
        try:
            rows = store.query(
                "SELECT ts, task, text, json_extract(data, '$.state') AS st, json_extract(data, '$.result') AS res "
                "FROM events WHERE kind = 'task_state' AND ts > ? AND task IS NOT NULL ORDER BY id",
                (max(time.time() - IDLE_RESET_S, float(store.kv_get("fresco_desde") or 0)),))
        except Exception:  # noqa: BLE001
            return
        sched = getattr(self, "sched", None)
        mine = {store.task_key(i) for i in list(sched.tasks)} if sched is not None else set()
        turns: dict[str, dict] = {}
        for r in rows:
            st_ = r.get("st") or ""
            if r["task"] in mine or not re.fullmatch(r"\d+:t\d+", r["task"]):
                continue
            if st_ in ("queued", "running") and r["task"] not in turns:
                q = re.sub(r"^(queued|running):\s*", "", r.get("text") or "").strip()
                if q:
                    turns[r["task"]] = {"q": q, "a": None, "ts": r["ts"]}
            elif st_ == "done" and r["task"] in turns and not (r.get("res") or "").strip():
                del turns[r["task"]]  # it was not for her (silence): not part of the conversation, as while running
            elif st_ in ("done", "failed", "cancelled") and r["task"] in turns:
                t = turns[r["task"]]
                t["a"] = (r.get("res") or "").strip() or {"failed": "(falló)", "cancelled": "(cancelada)"}.get(st_, "")
                t["ts"] = r["ts"]
        hist: list[dict] = []
        for t in list(turns.values())[-(HISTORY_KEEP // 2):]:
            hist.append({"role": "user", "content": t["q"]})
            hist.append({"role": "assistant", "content": t["a"] or "(me reiniciaron antes de responder a esto)"})
        if hist:
            self.history = hist
            last = max(t["ts"] for t in turns.values())
            self.last_turn = time.monotonic() - max(0.0, time.time() - last)
            self.log(f"  historia recuperada: {len(hist) // 2} turnos de antes del reinicio")

    @staticmethod
    def _otra_vez(task: Task, hist: list[dict]) -> tuple[list[dict], str]:
        """He says the same again: what she answered did not serve, or it changed. With her old answer in front of her
        she recited it, false as it was, three times without looking: it is taken out, and she is told.
        Short orders («siguiente», «súbele») are repeated because they worked."""
        def limpia(s: str) -> str:
            s = s.split("] ", 1)[-1] if s.startswith("[") else s
            return " ".join(re.findall(r"\w+", s.split("\n", 1)[0].lower()))
        yo = limpia(task.text)
        if len(yo) < 16 or len(yo.split()) < 4 and yo.isascii():
            return hist, ""
        fuera, i = [], 0
        out: list[dict] = []
        while i < len(hist):
            m = hist[i]
            par = m.get("role") == "user" and i + 1 < len(hist) and hist[i + 1].get("role") == "assistant"
            suyo = limpia(str(m.get("content") or "")) if par else ""
            corta, larga = sorted((yo, suyo), key=len)  # the same words, or with a few more around («dime…», «oye…»)
            if par and len(corta) >= 0.7 * len(larga) and f" {corta} " in f" {larga} ":
                fuera.append(m)
                i += 2
                continue
            out.append(m)
            i += 1
        if not fuera:
            return hist, ""
        return out, ("\n\n[Esto mismo ya te lo dijo hace poco; si lo repite, lo que contestaste o hiciste no le sirvió o ha "
                     "cambiado. Compruébalo ahora con una herramienta antes de contestar.]")

    @staticmethod
    def _en_su_idioma(task: Task) -> str:
        """Her instructions, the desktop state and most of the history are in Spanish, and that pulls: a question in
        English got its answer in Spanish. One line, only when he speaks another language."""
        dicho = task.text.split("] ", 1)[-1] if task.source == "claude" else task.text
        try:
            import idioma
            lang = idioma.of_text(dicho, 0.2)
            duda = idioma.in_doubt(dicho, 0.2)
            if duda:  # she reads it better than the detector
                n = idioma.name(duda)
                return f"\n[Parece que te habla en {n}: si su frase está en {n}, contesta en {n}.]"
        except Exception:  # noqa: BLE001
            return ""
        return f"\n[Te habla en {idioma.name(lang)}: contesta en {idioma.name(lang)}.]" if lang and lang != "es" else ""

    @staticmethod
    def _guias_de(task: Task) -> set:
        """The guides this task was already given."""
        if not hasattr(task, "guias"):
            task.guias = set()
        return task.guias

    def _loop(self, task: Task) -> None:
        self._checkpoint(task)
        with self.hist_lock:
            if not self.last_turn:
                self._seed_history()  # first turn of this process: the conversation goes on across restarts
            if time.monotonic() - self.last_turn > IDLE_RESET_S \
                    and not any(t is not task for t in self.sched.running()):  # one still open: not idle
                self.history = []
            self.last_turn = time.monotonic()
            hist = list(self.history)
        state, hint = self._context(task.text)
        others = [t.row() for t in self.sched.active() if t is not task]
        if mejoras is not None:
            try:
                others += mejoras.active_rows()
            except Exception:  # noqa: BLE001
                pass
        rut = ""
        if rutinas is not None:
            try:
                rut = rutinas.summary() or ""
            except Exception:  # noqa: BLE001
                rut = ""
        block = ""
        if others or rut:
            word = {"running": "en curso", "paused": "en pausa", "queued": "en cola"}
            block = "\n\n[Tareas ahora]\n" + "\n".join(
                [f"- {r['id']} ({word.get(r['state'], r['state'])}): {r['text']}" for r in others]
                + ([f"- {rut}"] if rut else []))
        mem = ""
        if memory is not None:  # relevant memories and past outcomes, in the USER message (the system prompt stays cached)
            try:
                key = store.task_key(task.id) if store is not None else None
                mem = memory.context_for(task.text, 300, exclude_tasks={key} if key else ())
            except Exception as exc:  # noqa: BLE001
                self.log(f"  [{task.id}] memoria: {exc}")
        block += f"\n\n{mem}" if mem else ""
        omit = self._recent_omitted()
        block += f"\n\n{omit}" if omit else ""
        hint = f"\n{hint}" if hint else ""
        otro = self.toma_oido() if task.source == "voice" else ""
        hint = f"\n{otro}{hint}" if otro else hint
        hist, otra = self._otra_vez(task, hist)
        block += otra
        prev = self._previous(task)
        block += f"\n\n{prev}" if prev else ""
        hint += self._en_su_idioma(task)
        g = guias.para(" ".join([task.text, hint, *state.split("\n")[1:2]]), self._guias_de(task))  # his words, the window in front
        block += f"\n\n{g}" if g else ""
        user = {"role": "user", "content": f"{task.text}{hint}{block}\n\n[Estado del escritorio ahora] (modo: {self.mode()}; "
                                           f"{ahora()}{de_ella()}{cuentas()})\n{state}"}
        task.messages = [{"role": "system", "content": self.system()}, *hist, user]
        repeats: dict[str, int] = {}
        nudged = checked = False
        base = 0  # the step of his last correction: from there on it is a new plan with its own steps
        self._emit(task, "thinking")
        for total in itertools.count():
            self._checkpoint(task, redirect=False)
            if self._drain(task):
                base, nudged = total, False
                repeats.clear()
            step = total - base
            limit = self.max_steps() if task.acted else MAX_STEPS
            if not task.wrap_up and step >= limit - 1:
                task.wrap_up = "es el último paso"
            cap = TOKEN_CAP_DEEP if DEEP.search(task.text) else TOKEN_CAP_ACTING if task.acted else TOKEN_CAP
            if task.acted and not task.stall:
                cap = max(cap, TOKEN_CAP_ADVANCING)  # it is getting somewhere: a long chain is not cut
            if not task.wrap_up and task.tokens_eff >= cap:
                task.wrap_up = f"esta tarea ya gastó {task.tokens_in} tokens"
            if not task.wrap_up and task.stall and task.tokens_in - task.mark >= STALL_TOKENS:
                task.wrap_up = f"llevas {task.tokens_in - task.mark} tokens sin avanzar"
            final = bool(task.wrap_up)
            if final:
                self.log(f"  [{task.id}] cierra: {task.wrap_up}")
                ev("error", {"where": "loop_guard", "tokens_in": task.tokens_in}, f"cierra: {task.wrap_up}", task=task.id)
                task.messages.append({"role": "user", "content": self._closing(task)})
            stream = SpeechStream(lambda text, first: self._emit(task, "say", {"text": text, "first": first,
                                                                                 "stream": True}))
            speak = self.can_stream(task)

            hold = {"buf": "", "live": False}

            def on_content(piece, has_tools, stream=stream, speak=speak, hold=hold):
                if not task.t_first:
                    task.t_first = time.monotonic()  # latency: the first token of the turn
                if has_tools:
                    stream.stop()
                elif speak:
                    if hold["live"]:
                        stream.feed(piece)
                        return
                    # a short text may be the ack that goes with tool calls (spoken only if they all succeed):
                    # hold it until the turn ends; a long one is an answer, stream it as it comes
                    hold["buf"] += piece
                    if len(hold["buf"]) > HOLD_MAX:
                        hold["live"] = True
                        stream.feed(hold["buf"])
                        hold["buf"] = ""

            try:
                msg = self._call(task, task.messages, on_content, tools=not final)
                if not task.t_first:
                    task.t_first = time.monotonic()  # tool calls only (no content streamed)
                self._checkpoint(task)
            except Redirected:  # what it was going to say or do was for the old plan
                self.log(f"  [{task.id}] corrección: suelto la respuesta que venía")
                stream.stop()
                if stream.spoken:  # he heard this much
                    task.messages.append({"role": "assistant", "content": " ".join(stream.spoken)})
                continue
            calls = msg.get("tool_calls") or []
            content = (msg.get("content") or "").strip()
            if final and (calls or not content):
                stream.stop()
                if self._finish(task, self._summary(task), ""):
                    return
                continue
            if hold["buf"] and not hold["live"] and not calls:
                stream.feed(hold["buf"])  # a short plain answer: it was only held until the end of the turn
                hold["buf"] = ""
            if not calls:
                if not task.inbox.empty() and step < MAX_STEPS - 1:
                    # something arrived while it was answering: keep going with it
                    stream.stop()
                    task.messages.append({"role": "assistant", "content": content or "…"})
                    continue
                if not final and ((INTENT.match(content) and not nudged and step < MAX_STEPS - 2)
                                  or (not content and step == 0)):
                    # "Voy a salir de pantalla completa." as a final answer: it has not done it. Make it act.
                    nudged = True
                    task.messages.append({"role": "assistant", "content": content or "…"})
                    task.messages.append({"role": "user", "content": "[Nota del sistema] Dijiste lo que ibas a hacer "
                                          "pero no llamaste ninguna herramienta. Hazlo ahora con las herramientas, o "
                                          "di en una frase por qué no se puede."})
                    stream.stop()
                    continue
                if not final and not checked and not task.actions and not SILENT.match(content or "") \
                        and self._complains(task):
                    # he says it is not as she told him: her answer must come from looking now, not from memory
                    checked = True
                    stream.stop()
                    task.messages.append({"role": "assistant", "content": content})
                    task.messages.append({"role": "user", "content": "[Nota del sistema] Él dice que lo que hiciste o "
                                          "dijiste no está bien y contestas sin haber mirado. Compruébalo ahora con "
                                          "una herramienta, corrígelo si puedes y di lo que de verdad hay."})
                    continue
                if SILENT.match(content or ""):
                    # side-talk the model recognised (someone talking to someone else): say nothing
                    task.result = ""
                    task.state = "done"
                    self.log(f"  [{task.id}] no era para mí: silencio")
                    self._emit(task, "done", {"answer": "", "spoken": "", "silent": True})
                    return
                if not self.sched.seal(task):  # he corrected her in this very instant
                    stream.stop()
                    task.messages.append({"role": "assistant", "content": content or "…"})
                    continue
                if speak:
                    stream.finish()
                answer = clean_speech(content, task.source == "claude") or "Listo."
                self._finish(task, answer, " ".join(stream.spoken) if speak else "")
                return
            stream.stop()
            task.messages.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
            if content and speak and stream.spoken:
                pass  # (long content already streamed before its tool calls)
            elif content and not speak:  # words before its tool calls: a progress line
                said = clean_speech(content)
                if said:
                    self._emit(task, "say", {"text": said, "first": True, "stream": False})
            task.turn = []
            task.gain, task.looked = 0, False
            asked_at = len(task.messages)
            hands = any(self._is_hands(c) for c in calls)
            try:
                if hands:
                    task.needs_hands = True
                    wins = self._windows_of(calls)
                    self._wait_windows(task, wins)
                    self._take_hands(task)
                    task.windows |= wins
                for call in calls:
                    self._checkpoint(task)
                    if task.wrap_up:  # every tool call needs its answer, even the ones not run
                        task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                                              "content": "No ejecutado: responde ya con lo que tienes."})
                        continue
                    self._one_tool(task, call, repeats, total)
                if hands:
                    w = getattr(desktop, "_target_xid", 0)
                    if w:
                        task.window = w
                        task.windows.add(f"{w:#x}")
            except Redirected:
                told = {m.get("tool_call_id") for m in task.messages[asked_at:]}
                left = [c for c in calls if c.get("id", "") not in told]
                for c in left:  # every call needs its answer, even the ones not run
                    task.messages.append({"role": "tool", "tool_call_id": c.get("id", ""),
                                          "content": "No ejecutado: él te corrigió antes."})
                self.log(f"  [{task.id}] corrección: suelto {len(left)} pasos del plan anterior")
                continue
            finally:
                if hands:
                    self.sched.hands.release(task)
            self._advance(task, repeats)
            if self._closes(task, calls, content):
                # one call instead of two: the actions worked and the model already wrote the short final answer
                answer = clean_speech(content)
                ev("one_call", {"tools": [n for n, _a, _o in task.turn], "step": step}, answer, task=task.id)
                self.log(f"  [{task.id}] una sola llamada: {answer[:60]}")
                if self._finish(task, answer, " ".join(stream.spoken) if speak else ""):
                    return
                task.messages.append({"role": "assistant", "content": answer})

    @staticmethod
    def _closes(task: Task, calls: list, content: str) -> bool:
        """True when the turn's tool calls all ran and succeeded, every one was a plain action (ACK_TOOLS) and the
        message also carries a short spoken answer: the second call that would only write it is skipped."""
        turn = getattr(task, "turn", None) or []
        if task.wrap_up or task.source == "claude" or not content or len(turn) != len(calls) or not task.inbox.empty():
            return False
        if not all(ok and ack_action(n, a) for n, a, ok in turn):
            return False
        said = clean_speech(content)
        return bool(said) and len(said) <= ACK_MAX and not SILENT.match(said) and not INTENT.match(said) \
            and not re.search(r"\[(ignorar|acciones)", content, re.I)

    @staticmethod
    def _summary(task: Task) -> str:
        """A useful last answer when the model gives none: what was done, found or failed, never just «no pude»."""
        done = [a for a in task.actions if a.endswith(" bien")]
        why = clean_speech(task.fails[-1][1])[:140].rstrip(" .") if task.fails else ""
        if task.stall and why:
            return f"No lo conseguí: {why}. Dime si lo intento de otra forma."
        if task.stall and task.fixes:
            return "No conseguí lo que me corregiste; dime si lo intento de otra forma."
        if task.acted and done:
            return f"Hice {len(done)} pasos; lo último: {done[-1].rsplit(' ', 1)[0].split('(')[0]}. Dime si sigo."
        if why:
            return f"No lo conseguí: {why}. Dime si lo intento de otra forma."
        if done:
            return "Miré lo que pude pero no saqué una respuesta clara; dime si sigo por otro lado."
        return "No conseguí avanzar con esto; dime si lo intento de otra forma."

    @staticmethod
    def _failed(task: Task, n: int = 4) -> str:
        return "; ".join(f"{what}: «{why}»" for what, why in task.fails[-n:])

    def _closing(self, task: Task) -> str:
        """The order to answer now, with the facts: what was done, what failed and why (in the tools' words)."""
        bad = self._failed(task)
        fix = f" Él te había corregido: «{task.fixes[-1]}»; si eso no quedó cumplido, dilo." if task.fixes else ""
        return (f"[Nota del sistema] Para: {task.wrap_up}. No llames más herramientas: responde ya, en una o dos "
                "frases, con lo que averiguaste o hiciste y, si falta algo, qué falta. Acciones que de verdad hiciste: "
                f"{'; '.join(task.actions[-12:]) or 'ninguna'}. No digas que hiciste nada que no esté ahí. "
                + (f"Lo que falló y su causa: {bad}. " if bad else "Ninguna herramienta dio error. ")
                + "Reconoce como tuyo lo que no salió y di exactamente qué fue; no culpes al navegador, a la página "
                "ni a la conexión si esa causa no está escrita aquí." + fix)

    def _previous(self, task: Task) -> str:
        """Her last answer may be wrong or old: said only when it was moments ago, so it is checked, not repeated."""
        t = self.sched.last_ended()
        if t is None or t is task or task.source == "claude" or t.source == "claude" or not t.actions \
                or time.monotonic() - t.ended > 180:
            return ""
        bad = self._failed(t, 2)
        return (f"[Tu tarea anterior acabó hace {int(time.monotonic() - t.ended)} s; lo que respondiste pudo ser falso o "
                "haber cambiado. Si esta frase trata de eso, mira cómo está AHORA antes de afirmarlo"
                + (f". Allí falló: {bad}" if bad else "") + "]")

    def _complains(self, task: Task) -> bool:
        """He says that what she just did or said is wrong (by meaning, local model, ~10 ms)."""
        t = self.sched.last_ended()
        if t is None or t is task or task.source == "claude" or time.monotonic() - t.ended > 180:
            return False
        try:
            import intent
            r = intent.relacion(task.text, t.result or "", t.text)
        except Exception:  # noqa: BLE001
            return False
        return intent.es_queja(r)

    # ------------------------------------------------------------ progress
    @staticmethod
    def _relative(name: str, args: dict) -> bool:
        """A call whose effect depends on the moment (an element id, a key, volume...): the same one again is not
        the same thing done twice."""
        return name in ("teclas", "clic", "desplazar", "volumen", "media") or any(
            args.get(k) not in (None, "") for k in ("id", "n", "x", "y"))

    @staticmethod
    def _gain(task: Task, key: str, acting: bool, ok: bool, text: str, relative: bool = False) -> int:
        """What this result brought: 2 = it advanced (a new action with a new result, or a look with new content),
        1 = maybe (another action with the same words back, one more key or click, a look that says little),
        0 = nothing (it failed, the same action again, or the whole page exactly as before)."""
        lines = {re.sub(r"\d+", "#", ln.strip().lower()) for ln in text.splitlines() if ln.strip()}
        new = lines - task.seen
        task.seen |= lines
        first = key not in task.seen
        task.seen.add(key)
        if not ok:
            return 0
        if not acting:
            page = hash(frozenset(lines))
            if page in task.seen and len(lines) >= STATE_MIN:
                task.undone = True  # the page is as it was at some point before: what she did in between did nothing
                return 0
            task.changed = page not in task.seen  # another page or a shorter list: the action did something, it may be repeated
            task.seen.add(page)
        if new and (len(new) / len(lines) >= 0.3) and (first or not acting or len(new) >= 3):
            task.looked = task.looked or not acting  # seen with her own eyes, not only said by the action
            return 2
        return int(first or relative or not acting)

    def _advance(self, task: Task, repeats: dict) -> None:
        """After a turn's tools: reset or tighten the leash (see STALL_*)."""
        if task.undone and not task.wrap_up:  # «opened it» every time, and always the same page: not progress
            task.undone, task.gain, task.stall = False, 0, max(task.stall, task.stall_was)
        if task.gain >= 2 or task.changed:
            for k in [k for k in repeats if k != "__gen"]:
                del repeats[k]
        task.changed = False
        if task.gain >= 2:
            if task.stall:
                task.stall_was = task.stall
            if task.looked:
                task.stall_was = 0
            task.stall, task.mark = 0, task.tokens_in
            return
        if task.gain == 1 or task.wrap_up:
            return
        task.stall += 1
        task.stall_was = task.stall
        if task.stall >= STALL_MAX:
            task.wrap_up = f"van {task.stall} intentos seguidos sin avanzar"
        elif task.stall == STALL_NUDGE:
            bad = self._failed(task, 2)
            task.messages.append({"role": "user", "content": f"[Nota del sistema] {task.stall} intentos sin avanzar"
                                  + (f" ({bad})" if bad else "") + ". Esa vía no sirve: no la repitas. Usa otra distinta "
                                  "(otra herramienta, el teclado, otra ruta) o, si no la hay, di exactamente qué no "
                                  "pudiste hacer y por qué."})
            ev("sin_avance", {"n": task.stall, "tokens_in": task.tokens_in}, bad or "lo mismo otra vez", task=task.id)

    def _one_tool(self, task: Task, call: dict, repeats: dict, turn: int = 0) -> bool:
        """Run one tool call; True when the task must stop (loop guard)."""
        fn = call.get("function") or {}
        name = fn.get("name", "")
        try:
            args = desktop.alias(fn.get("name") or "", json.loads(fn.get("arguments") or "{}"))
            if not isinstance(args, dict):
                args = {}
        except ValueError:
            args = {}
        args = {k: v for k, v in args.items() if not str(k).startswith("_")}  # «_…» are ours, never the model's
        # a look (leer, pestañas…) repeated after an action is a new look at a changed page, not a loop (
        # 11:55: «leer» after each click on Netflix tripped this and she stopped before pressing play)
        acc = str(args.get("accion") or "").replace("ñ", "n")
        acting = self._tool_class(name, args) == "hands" or (
            name == "navegador" and acc not in ("leer", "pestanas", "avisos", "imagenes", "red", "esperar", "")) or (
            name == "comando" and not self._safe_cmd(str(args.get("comando") or "")))  # «ls» after ffmpeg: a new look
        if acting:
            repeats["__gen"] = repeats.get("__gen", 0) + 1
        key = ("" if acting else f"{repeats.get('__gen', 0)}|") + f"{name}{sorted((str(k), str(v)) for k, v in args.items())}"
        same = f"{name}{sorted((str(k), str(v)) for k, v in args.items())}"
        if acting and same in task.rejected and not self._relative(name, args):
            task.rejected.discard(same)  # once: if it insists, it has thought about it
            text = ("No ejecutado: eso mismo ya lo hiciste y él te corrigió después. Haz algo distinto que cumpla lo "
                    "que pide ahora.")
            ev("repetido", {"tool": name}, f"{name}: lo mismo que él corrigió", task=task.id)
            task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": text})
            return False
        if repeats.get("__" + key) != turn:  # «pasa cinco fotos» in one message is one decision, not a loop
            repeats["__" + key] = turn
            repeats[key] = repeats.get(key, 0) + 1
        if repeats[key] > 3:
            task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                                  "content": "No ejecutado: ya lo hiciste varias veces."})
            task.wrap_up = f"repetías {name} sin avanzar"
            ev("error", {"where": "loop_guard", "tool": name}, task.wrap_up, task=task.id)
            return True
        dice = args.get("texto") if name == "terminal_escribir" else args.get("mensaje") if name == "agente_terminal" else ""
        if dice and not repeats.get("__literal"):
            import canal
            if canal.copia_literal(str(dice), task.text):  # once: if he did dictate it, the same call goes through
                repeats["__literal"] = 1
                task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content":
                    "No lo escribí: son sus palabras tal cual, lo que te dijo a ti. Dilo tú a quien lo va a leer (en segunda "
                    "persona, qué hacer, nombres bien escritos). Solo si te dictó ese texto exacto, repite la misma llamada."})
                return False
        self._emit(task, "tool", (call.get("id"), name, args))
        cls = self._tool_class(name, args)
        bad = self._vault_pre(task, name, args)
        if bad:  # nothing to approve: it cannot be done
            res = {"text": bad, "ok": False}
            _store("tool", task.id, name, args, res, 0.0)
            task.actions.append(f"{name} falló")
            task.fails.append((name, bad[:160]))
            self._emit(task, "tool_done", (call.get("id"), name, args, res))
            task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": bad})
            return False
        label = self._label(name, args)
        mode = self.mode()
        if name == "navegador" and "aura_browser" in sys.modules:
            sys.modules["aura_browser"].MODO[0] = mode
        why = needs_confirm(name, args, mode, cls, label, self._safe_cmd)
        rule = rule_key(name, args, why, label) if why else ""
        if task.source == "claude" and (why or not claude_allowed(name, args, label, self._safe_cmd, cls)):
            # a message from Claude Code: only looking; nothing that acts, sounds, costs or needs the user
            res = {"text": "No permitido en un mensaje de Claude Code: solo puedes mirar y leer (sin manos, comandos "
                           "que cambien algo, instalaciones ni aprobaciones). Contesta con lo que sepas o di qué "
                           "haría falta.", "ok": False}
            if name == "canal":
                res["text"] = "No hace falta: tu respuesta final ya se le envía sola por el canal. Contesta directamente."
            self.log(f"  [{task.id}] {name} rechazado (mensaje de Claude)")
            ev("canal", {"dir": "rechazo", "tool": name, "cat": why or ""}, f"{name} no permitido", task=task.id)
            task.actions.append(f"{name} no permitido")
            self._emit(task, "tool_done", (call.get("id"), name, args, res))
            task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": res["text"]})
            return False
        if why and can_always(why) and self.allowed(rule):
            self.log(f"  [{task.id}] aprobado por regla ({rule})")
        elif why:
            self.log(f"  [{task.id}] confirmar ({why}, modo {mode}): {name}")
            info = {"cat": why, "risk": risk_text(why), "rule": rule, "always": can_always(why), "tool": name}
            summary = self._describe(name, args, label)
            ev("confirm", {"phase": "ask", "mode": mode, **info}, summary, task=task.id)
            _store("task_state", task.id, "waiting", last=f"aprobación: {summary[:80]}")
            ok = self._confirm_fn(task)(summary, info)
            ev("confirm", {"phase": "answer", "ok": ok, "mode": mode, **info}, summary, task=task.id)
            _store("task_state", task.id, "running")
            if not ok and task.redirect.is_set():  # he answered with a correction, not with a no
                res = {"text": "No ejecutado: él te corrigió en vez de aprobarlo.", "ok": False}
                task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": res["text"]})
                self._emit(task, "tool_done", (call.get("id"), name, args, res))
                return False
            if not ok:
                res = {"text": "El usuario no lo aprobó: no lo hice. No insistas; di qué querías hacer o pregunta.",
                       "ok": False}
                task.actions.append(f"{name} no confirmado")
                self._emit(task, "tool_done", (call.get("id"), name, args, res))
                task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": res["text"]})
                return False
            if name == "boveda":
                args["_aprobado"] = True
        pending = getattr(task, "settle_thread", None)
        if pending is not None and pending.is_alive() and cls == "hands":
            pending.join(6.0)  # the window an earlier step opened must exist before the hands act again
        t_tool = time.monotonic()
        res = self._tool(task, name, args, asked=True, acting=acting)  # the policy above already decided (asked or not needed)
        _store("tool", task.id, name, args, res, (time.monotonic() - t_tool) * 1000)
        if cls == "hands":
            self._snap = (0.0, "")  # the desktop changed
        if res.get("settle"):
            # Wait at most 1 s here: the window usually shows up by then. If not, keep waiting in the background
            # and let the model answer now ("abre mi navegador" waited 6 s here before speaking);
            # only a later hands step waits for it (above).
            th = threading.Thread(target=self._settle, args=(task, name, args, res), daemon=True,
                                  name=f"settle-{task.id}")
            th.start()
            th.join(1.0)
            task.settle_thread = th if th.is_alive() else None
        ok = bool(res.get("ok", True))
        if not ok and not res.get("cut"):
            acc_ = f" {args['accion']}" if args.get("accion") else ""
            task.fails.append((f"{name}{acc_}", " ".join(str(res["text"]).split())[:160]))
        if acting:
            task.did.append(same)
        task.gain = max(getattr(task, "gain", 0), self._gain(task, same, acting, ok, str(res["text"]),
                                                              self._relative(name, args)))
        if ok and name in ("navegador", "pestanas", "ventanas", "abrir_app"):  # it has just got to an app with a guide
            d = res.get("data") if isinstance(res.get("data"), dict) else {}
            g = guias.para(" ".join(str(x or "") for x in (args.get("url"), args.get("ventana"), args.get("nombre"), d.get("title"), d.get("url"),
                                                            str(res["text"])[:250] if name == "navegador" else "")), self._guias_de(task))
            if g:
                res["text"] = f"{res['text']}\n\n{g}"
        if ok and not task.wrap_up and task.source != "claude" and (
                (name == "canal" and str(args.get("accion") or "escribir").lower().startswith("escrib"))
                or (name == "terminal_escribir"
                    and re.search(r"claude", f"{args.get('ventana', '')} {res.get('text', '')}", re.I))):
            # written to Claude Code: his reply comes by itself through the canal; polling his terminal with
            # leer only burns tokens (the 32k loop of 03:2x). Close the task now.
            task.wrap_up = ("ya le escribiste a Claude Code: su respuesta llega sola por el canal; no la esperes ni "
                            "leas su terminal. Di que se lo enviaste y que avisarás cuando responda")
        if name == "aura_diagnostico" and args.get("archivo"):
            f = os.path.basename(str(args["archivo"]))
            task.results[f"file:{f}"] = task.results.get(f"file:{f}", 0) + 1
            if task.results[f"file:{f}"] >= 2 and not DEEP.search(task.text):
                task.wrap_up = f"ya leíste {f} dos veces"  # paging through a file is not an answer
        igual = ""
        # the same look after an action is a new look (a checkbox ticked and unticked reads the same page twice)
        # (and another object of the same action is another thing done: three mails to the bin)
        otra = same if self._cambia(name, args) else ""
        fp = f"{repeats.get('__gen', 0)}|{name}{otra}:{hash(str(res.get('text', ''))[:4000])}"
        task.results[fp] = task.results.get(fp, 0) + 1
        if task.results[fp] >= 2 and self._tool_class(name, args) != "hands":
            if task.results[fp] > 2:
                task.wrap_up = f"{name} devolvió lo mismo otra vez"  # looking again will not tell it more
            else:  # the first time it is told, not stopped: 18 of his tasks ended here with the page read and nothing done
                igual = "(Igual que la última vez, lo tienes arriba: no cambió nada. No vuelvas a mirar: actúa con eso.)"
        if ok and (cls == "hands" or (name == "navegador" and str(args.get("accion") or "").replace("ñ", "n") not in
                                      ("leer", "pestanas", "avisos", "imagenes", "red", "esperar", ""))):
            task.acted = True  # the browser bridge acts without the keyboard, but it is acting all the same
        shown = store.sin_privado(args, res)[0] if store is not None else args
        task.actions.append(f"{name}({', '.join(f'{k}={v}' for k, v in shown.items())[:80]}) "
                            f"{'bien' if ok else 'interrumpido' if res.get('cut') else 'falló'}")
        self._emit(task, "tool_done", (call.get("id"), name, args, res))
        task.messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": igual or str(res["text"])})
        if hasattr(task, "turn"):
            task.turn.append((name, args, ok and not res.get("contar")))  # «contar»: it went well but not as she expected; she must say it
        return False

    def _drain(self, task: Task) -> bool:
        """Read the inbox. True when he corrected the task or added to it: from here it has its steps again."""
        task.redirect.clear()  # before reading: one that arrives now sets it again
        fixes, more = [], False
        while True:
            try:
                kind, text = task.inbox.get_nowait()
            except queue.Empty:
                break
            if kind == "add_step":
                note = f"[El usuario añade mientras trabajas] {text}. Hazlo también, sin repetir lo ya hecho."
                task.text = f"{task.text}; {text}"
                task.wrap_up, task.stall, task.stall_was, task.mark, more = "", 0, 0, task.tokens_in, True
            elif kind == "rutina":  # a routine of this task reported (done/failed/match...): facts, not the user
                note = f"[Aviso de rutina] {text}. Úsalo para seguir; no consultes su estado otra vez."
            else:
                fixes.append(text)
                continue
            task.messages.append({"role": "user", "content": note})
        if not fixes:
            return more
        before = list(task.fixes)
        task.fixes += [f for f in fixes if f not in task.fixes]
        task.rejected |= set(task.did)
        task.did = []
        note = f"[Corrección del usuario mientras trabajas; manda sobre tu plan] Ahora dice: «{'»; «'.join(fixes)}»."
        note += f" Lo que pidió al principio: «{task.text}»."
        if before:
            note += (f" Ya te había corregido: «{'»; «'.join(before[-3:])}». Se está repitiendo: lo que hiciste después "
                     "NO era. Cambia de vía (otra acción o herramienta).")
        note += (f" Hasta ahora hiciste: {'; '.join(task.actions[-8:])}." if task.actions else " Aún no hiciste nada.")
        note += (" Lo que ibas a hacer quedó descartado. Piensa qué quiere en total y hazlo; deshaz lo que no quería y no "
                 "repitas la llamada que corrigió. No digas que está hasta comprobarlo.")
        try:
            snap = self._snapshot()
        except Exception:  # noqa: BLE001
            snap = ""
        if snap:
            note += f"\n\n[Estado del escritorio ahora]\n{snap}"
        task.messages.append({"role": "user", "content": note})
        task.wrap_up, task.stall, task.stall_was, task.undone, task.mark = "", 0, 0, False, task.tokens_in
        task.tokens_eff = min(task.tokens_eff, TOKEN_CAP / 3)  # a new plan, with its own budget
        task.results.clear()
        ev("corregida", {"n": len(task.fixes), "hecho": len(task.actions)}, "; ".join(fixes), task=task.id)
        return True

    def _settle(self, task: Task, name: str, args: dict, res: dict) -> None:
        """A launch or a tab switch: wait for its window (polling every 100 ms), make it the working one."""
        def active_xid():
            a = st._screen().get_active_window()
            return a.get_xid() if a is not None else 0

        try:
            bx = self._main(active_xid)
        except Exception:  # noqa: BLE001
            return
        t0 = time.monotonic()
        while time.monotonic() - t0 < 6:
            time.sleep(0.1)
            if task.cancel.is_set():
                return
            elapsed = time.monotonic() - t0

            def check():
                w = st.target_window(name, args)
                if w is None:
                    return None
                act = st._screen().get_active_window()
                axid = act.get_xid() if act is not None else 0
                if axid != bx or axid == w.get_xid() or elapsed > 0.4:
                    if axid != w.get_xid():
                        st.activate(w)
                    desktop.set_target(w)
                    return w, desktop.wdesc(w)
                return None

            found = self._main(check)
            if found:
                task.window = found[0]
                res["text"] += f" Ventana de trabajo: {found[1]}."
                return

    def _record(self, task: Task, answer: str, how: str, extra: str = "") -> None:
        """One history turn per task. What it did goes on the user side as a note, so the model never copies it
        into its own answers."""
        acts = task.actions[-8:] + ([extra] if extra else [])
        note = f"\n(registro interno, no lo repitas: {how}" + (f"; hice: {'; '.join(acts)}" if acts else "") + ")"
        # what he said to it that it never got to read (cancelled, failed or still queued) is his too
        fixes = task.fixes + [x for k, x in list(task.inbox.queue) if k != "rutina"]
        said = task.text + (f" (luego corrigió: «{'»; «'.join(fixes[-3:])}»)" if fixes else "")
        with self.hist_lock:
            if not self.last_turn:
                self._seed_history()  # a queued one cancelled before any turn ran must not replace what came before
            self.history.append({"role": "user", "content": said + note})
            self.history.append({"role": "assistant", "content": answer})
            if len(self.history) > HISTORY_MAX:
                self.history = self.history[-HISTORY_KEEP:]
            self.last_turn = time.monotonic()

    def _finish(self, task: Task, answer: str, spoken: str, extra: str = "") -> bool:
        """The last answer. False (nothing said) when he corrected her in the meantime: the loop goes on."""
        if task.state != "done" and not self.sched.seal(task):
            return False
        task.result = answer
        self._record(task, answer, "hecha", extra)
        task.state = "done"
        self._emit(task, "done", {"answer": answer, "spoken": spoken})
        return True

    # ------------------------------------------------------------ the LLM
    @staticmethod
    def _body(model: str, p: dict, messages: list[dict], tools: bool = True) -> dict:
        """The request. Key order is the cache order: static (model, tool specs) first, then the messages (system,
        history, this task's dynamic user message), then the per-call options."""
        return {"model": model, "tools": desktop.specs(), "messages": messages,
                "tool_choice": "auto" if tools else "none", "temperature": 0.2, "stream": True,
                "stream_options": {"include_usage": True}, **p.get("extra", {})}

    def _call(self, task: Task, messages: list[dict], on_content=None, tools: bool = True) -> dict:
        name, p, model, key = self.provider()
        if not key:
            raise RuntimeError(f"falta {p['key']} en .env")
        # tools stay in the body (the cached prefix); "none" forbids calling them on the closing answer
        data = json.dumps(self._body(model, p, messages, tools)).encode()
        u = urlparse(p["base"])
        path = u.path.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                   "Accept": "text/event-stream"}
        t0 = time.monotonic()
        for attempt in range(3):
            conn = self.pool.get(u.netloc)
            task.conn = conn
            got = False
            try:
                if task.cancel.is_set():
                    raise Cancelled()
                if task.redirect.is_set():
                    raise Redirected()
                conn.request("POST", path, body=data, headers=headers)
                if task.cancel.is_set():  # said while it was connecting: there was no socket to shut yet
                    raise Cancelled()
                if task.redirect.is_set():
                    raise Redirected()
                r = conn.getresponse()
                got = True
                if r.status != 200:
                    detail = r.read()[:300].decode(errors="ignore")
                    conn.close()
                    if r.status in (429, 500, 502, 503) and attempt == 0:
                        time.sleep(1.0)
                        continue
                    raise RuntimeError(f"{name} respondió {r.status}: {detail}")
                if "event-stream" in (r.getheader("Content-Type") or ""):
                    msg = read_sse(iter(r.readline, b""), on_content,
                                   lambda: task.cancel.is_set() or task.redirect.is_set())
                    if task.cancel.is_set() or task.redirect.is_set():  # the socket was shut: this connection is spent
                        raise Cancelled()
                    r.read()  # drain to the end so the connection can be reused
                else:
                    full = json.loads(r.read())
                    msg = dict(full["choices"][0]["message"])
                    msg["_usage"] = full.get("usage") or {}
                    if on_content and msg.get("content"):
                        on_content(msg["content"], bool(msg.get("tool_calls")))
                self.pool.put(conn)
                break
            except (Cancelled, Redirected):
                conn.close()
                raise (Cancelled if task.cancel.is_set() else Redirected)() from None
            except (http.client.HTTPException, OSError, ValueError) as exc:  # ValueError: a body cut by _abort
                conn.close()
                if task.cancel.is_set():
                    raise Cancelled() from None
                if task.redirect.is_set():
                    raise Redirected() from None
                if isinstance(exc, ValueError):
                    raise
                if attempt < 2 and not got:
                    continue  # a kept-alive connection the server had closed: a fresh one
                raise RuntimeError(f"sin conexión con {name}: {exc}") from None
            finally:
                task.conn = None
        else:
            raise RuntimeError(f"sin respuesta de {name}")
        us = msg.pop("_usage", {}) or {}
        hit = int(us.get("prompt_cache_hit_tokens") or (us.get("prompt_tokens_details") or {}).get("cached_tokens")
                  or 0)
        miss = int(us.get("prompt_cache_miss_tokens") or max(0, int(us.get("prompt_tokens") or 0) - hit))
        self.usage["in"] += int(us.get("prompt_tokens") or 0)
        task.tokens_in += int(us.get("prompt_tokens") or 0)
        task.tokens_eff += miss + hit / 10.0
        _store("llm_call", task.id, model, us, (time.monotonic() - t0) * 1000,
               cost_of(model, us, self.settings.get("prices")), tools=bool(msg.get("tool_calls")), provider=name)
        self.usage["out"] += int(us.get("completion_tokens") or 0)
        self.usage["calls"] += 1
        self.usage["hit"] += hit
        self.usage["miss"] += miss
        self.log(f"  [{task.id}] llm {(time.monotonic() - t0) * 1000:.0f} ms in={us.get('prompt_tokens')} "
                 f"caché={hit}/{hit + miss} out={us.get('completion_tokens')}"
                 f"{' +herramientas' if msg.get('tool_calls') else ''}")
        return msg
