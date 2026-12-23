"""Aura's router: what an utterance means while Aura is busy (or idle).

Two stages:
- `rules(text, ctx)`: deterministic, < 5 ms. Confirm yes/no, a bare stop word, status, repeat, speech
  control, pause/resume, local time/date, "luego…"/"mientras…" and, when nothing runs, a plain request.
- `llm_route(text, ctx, cfg)`: a small JSON call (deepseek-flash, 1.5 s). On timeout or error it falls back
  to a safe `new_task` (in parallel: the hands are shared step by step): it never cancels by default.

ctx (dict): busy (bool, tasks running or queued), speaking (Aura sounds), confirm (summary or None),
tasks (list of {id, state, text, hands, last}), hands_owner (task id or None), recent (most recent active id),
recent_age (s since that task started), recent_acted (bool), recent_source ("voice"|"typed"),
hint (vocab.hint line: names from this PC that sound like words in the text),
fondo (her mejoras/encargos running or just ended, one line), mode (manual|normal|auto).
"""

from __future__ import annotations

import http.client
import json
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import urlparse

import intent
import textos

INTENTS = ("set_mode", "cancel_all", "cancel_one", "pause", "resume", "modify", "add_step", "new_task", "quick_answer",
           "status", "chitchat", "not_for_aura", "repeat", "speech_ctl", "undo", "clarify", "priority",
           "confirm_yes", "confirm_no")
ROUTER_TIMEOUT = 1.5


@dataclass
class Decision:
    intent: str
    target: str | None = None
    mode: str | None = None  # parallel | queue
    text: str = ""
    reply: str = ""
    conf: float = 1.0
    source: str = "rules"  # rules | llm | fallback
    extra: dict = field(default_factory=dict)

    def __str__(self) -> str:
        bits = [self.intent]
        if self.target:
            bits.append(f"target={self.target}")
        if self.mode:
            bits.append(f"mode={self.mode}")
        if self.text:
            bits.append(f"text={self.text[:60]!r}")
        if self.reply:
            bits.append(f"reply={self.reply[:40]!r}")
        bits.append(f"conf={self.conf:.2f}")
        bits.append(self.source)
        return " ".join(bits)


# ------------------------------------------------------------------ text helpers
def _fold(text: str) -> str:
    """lower case, no accents, only letters/digits/spaces (keeps ñ as n)."""
    t = unicodedata.normalize("NFD", text.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]", " ", t)).strip()


def _words(text: str) -> list[str]:
    return _fold(text).split()


<<<<<<< nuestro
=======
# «¿te puedes automejorar sola?» — a yes/no about her own code. A complaint («acabas de… lo contrario»)
# or a why («¿por qué?») is not this: the engine looks at the log.
_SELF_TOPIC = re.compile(
    r"auto ?mejor|mejor\w{0,6} (?:tu |el |su |mi )?codigo|modific\w{0,8} (?:tu |el |su |mi |sola )?codigo")
_SELF_WHETHER = re.compile(
    r"\b(?:puedes|puede|sabes|eres capaz|sin que|por tu cuenta|por su cuenta|tu sola|sola|sin ped)\b")
_SELF_COMPLAINT = re.compile(
    r"\b(?:por que|porque|acabas de|acabo de|lo contrario|arruina|dijiste|mentiste|negaste)\b")
_SELF_OTHER = re.compile(r"\b(?:abre|cierra|pon |busca|ejecuta|escribe|borra|arregla)\b")
# A quick_answer that denies self-modification. Only these shapes: «no modifico esa ventana» must not match.
_DENIES_SELF = re.compile(
    r"\bno\b.{0,24}(?:me modific|auto ?mejor)|solo hago lo que me pides|solo si me lo pides|"
    r"no por mi cuenta|no lo hago por mi cuenta|no empiezo por mi cuenta|"
    r"no me (?:modifico|mejoro) por mi cuenta")
_FONDO_RUN = re.compile(r"\b(?:running|starting|waiting|checking)\b")


def asks_self_improve(text: str) -> bool:
    """True when he asks whether she changes her own code without being asked. Not a complaint, not an order."""
    folded = _fold(text or "")
    if not _SELF_TOPIC.search(folded) or not _SELF_WHETHER.search(folded):
        return False
    if _SELF_COMPLAINT.search(folded) or _SELF_OTHER.search(folded):
        return False
    return True


def fondo_fact(fondo: str) -> str:
    """One true sentence from the fondo line (m6 mejora running: …). Empty if there is nothing to say."""
    first = (fondo or "").split(";")[0].strip()
    if not first:
        return ""
    tag = first.split()[0]
    if _FONDO_RUN.search(first):
        return textos.t("self_doing", tag=tag)
    return textos.t("self_done", tag=tag)


def self_improve_reply(text: str, ctx: dict | None = None) -> str | None:
    """The answer to «¿te automejoras sola?», from the live jobs and the mode. None = not that question.
    Never a denial while a mejora is running (she had just started one and said she does not)."""
    if not asks_self_improve(text):
        return None
    ctx = ctx or {}
    fact = fondo_fact(ctx.get("fondo") or "")
    if fact:
        return fact
    mode = ctx.get("mode") or ""
    if mode == "auto":
        return textos.t("self_auto")
    if mode == "manual":
        return textos.t("self_manual")
    return textos.t("self_ask")


def ground(dec: Decision, ctx: dict | None = None) -> Decision:
    """A quick_answer that denies self-modification is replaced with the fact when one is running, or when
    mode is auto (she does it on her own). The small router said the opposite of a mejora it had just started."""
    ctx = ctx or {}
    if dec.intent != "quick_answer" or not dec.reply or not _DENIES_SELF.search(_fold(dec.reply)):
        return dec
    fondo = (ctx.get("fondo") or "").strip()
    fact = fondo_fact(fondo) if fondo else ""
    if not fact and ctx.get("mode") == "auto":
        fact = textos.t("self_auto")
    if not fact:
        return dec
    dec.reply = fact
    dec.extra = {**(dec.extra or {}), "grounded": "self"}
    return dec


>>>>>>> linux
# ------------------------------------------------------------------ stage 0
def rules(text: str, ctx: dict | None = None) -> Decision | None:
    """Semantic routing, no LLM: intent.verdict() embeds the utterance (local e5, ~10 ms) and a small trained
    head decides, with the context (confirmation pending, she just asked, busy, speaking, paused, seconds since
    her last answer) as features. None = not sure enough: ask the LLM router (only when busy or a confirm is
    pending). Idle and unsure: a plain request, exactly as before (the engine understands it)."""
    ctx = ctx or {}
    raw = (text or "").strip()
    if not re.search(r"\w", raw):
        return Decision("not_for_aura", text=raw)
    v = intent.verdict(raw, ctx)
    if v is not None and v.intent == "not_for_aura" and ctx.get("conversation"):
        # Mid-conversation the small head may not drop him on its own («Sí, ábrela, porfa» right
        # after her «¿Quieres que la abra?» was called not_for_aura at 0.98): the LLM router, which sees what she
        # last said, decides. Idle, its verdict stands (cheap filter for the house's chatter).
        return None
    if v is not None:
        d = Decision(v.intent, target=v.target, mode=v.mode, text=raw, reply=v.reply, conf=v.p,
                     extra=dict(v.extra or {}))
        d.extra.setdefault("label", v.label)
        return d
    if ctx.get("busy") or ctx.get("confirm"):
        return None  # the LLM router
    return Decision("new_task", mode="parallel", text=raw)


# ------------------------------------------------------------------ stage 1
PROMPT = """Eres el router de Aura, asistente de voz de escritorio. Clasifica la frase del usuario mientras Aura \
trabaja. Responde SOLO un objeto JSON.
Intenciones: cancel_all, cancel_one, pause, resume, modify, add_step, new_task, quick_answer, status, chitchat, \
not_for_aura, repeat, clarify, undo, priority, confirm_yes, confirm_no.
Reglas:
- modify (corrige lo que hace una tarea: "no, en Brave", "mejor el rojo"), add_step ("y luego guárdalo") y \
cancel_one llevan "target" (id de tarea); si dice "eso" o no nombra nada, la tarea activa más reciente.
- new_task: algo nuevo e independiente. mode=parallel (el teclado y el ratón se turnan solos paso a paso); queue \
solo si pide hacerlo después de lo que está en marcha («luego», «cuando acabes»).
- status: SOLO preguntas sobre lo que Aura está haciendo o sus tareas («¿cómo vas?», «¿qué estás haciendo?»). Preguntas sobre la pantalla, una página o una app («¿qué tenemos aquí?», «¿qué hay en la bandeja?») son new_task.
- quick_answer: se responde sin tocar el escritorio y solo con lo que ya sabes aquí; pon la respuesta en "reply" \
(máx 25 palabras). Lo que pida mirar algo (qué pasó, por qué falló una mejora o un encargo, su registro) es new_task. \
Si te pregunta si Aura se mejora o modifica sola: si «Trabajos de fondo» muestra una mejora en marcha o recién \
terminada, di que sí, que la está haciendo (o la acaba de hacer) y cuál; si no, según el modo: auto = sí, sola \
cuando él lleva un rato sin hablarle; normal = la propone y pregunta; manual = solo si él se lo pide. Nunca lo \
niegues mientras una corre.
- not_for_aura: la frase va dirigida a otra persona (por su nombre o apelativo en cualquier idioma), una orden \
para alguien de la casa en el mundo físico («trae el agua»), charla entre personas, la tele, vídeos, frases sin \
sentido o sueltas. Las personas de la casa (si las hay) se listan en «Personas de la casa».
- Si la frase contesta o sigue a lo último que dijo Aura («Aura dijo»), es para ella: no es not_for_aura.
- Si una tarea está en curso (running) y la frase habla de ELLA: él repite o aclara su orden («sí, te estoy \
diciendo, crea…»), la corrige, se queja de cómo la hace o pregunta por lo que está haciendo («¿le escribiste en \
vez de hacerlo tú?») -> modify con target esa tarea y "text" la instrucción completa corregida. Si se queja o \
pregunta qué hace SIN dar una orden nueva («¿por qué te metes ahí?», «¿qué haces?»), además "parar":true: Aura \
se detiene y le contesta. Nunca new_task \
en cola detrás de ella: sería la misma tarea dos veces y él oiría «después de esto lo hago».
- Si la frase cambia o repite un paso del MISMO objetivo que la tarea running (misma página, app o trámite: \
«olvídalo, revisa otra vez el correo», «el código ya lo pego yo») -> modify de esa tarea, no una nueva en cola. Un \
trozo suelto que por sí solo no pide nada («la ventana») -> modify si completa la orden; si no, not_for_aura.
- Una queja o corrección sobre lo que Aura hizo o dejó a medias, sin tarea en curso («no lo aceptaste», «te \
salió otro aviso», «no seleccionas bien») es para ella: new_task que lo arregla, nunca not_for_aura. Si Aura dijo \
que falta algo y él insiste, confirma o repite la orden («que sí», «te estoy diciendo que…»), new_task que lo \
termina: nunca clarify ni quick_answer.
- speech_ctl: cómo habla Aura (más alto, más despacio) o que se calle. «No digas nada», «quédate callada \
mientras comparto pantalla» -> speech_ctl con "callada":true: no habla hasta que él la vuelva a nombrar.
- Si hay confirmación pendiente: sí -> confirm_yes, no -> confirm_no; si es ambiguo, confirm_no.
- Si dudas entre cancelar y otra cosa, NO canceles: usa clarify con una pregunta corta en "reply".
- "text": la instrucción limpia; para modify/add_step, reescrita como frase completa ("Hazlo en Brave, no en \
Firefox").
Formato: {"intent":"","target":null,"mode":null,"text":"","reply":"","conf":0.0,"parar":false}"""


def _table(ctx: dict) -> str:
    rows = []
    for t in ctx.get("tasks") or []:
        if t.get("state") in ("done", "cancelled", "failed"):
            continue
        rows.append(f"{t['id']}|{t.get('state')}|{'sí' if t.get('hands') else '-'}|"
                    f"\"{(t.get('text') or '')[:80]}\"|{(t.get('last') or '-')[:40]}")
    return "\n".join(rows) or "(ninguna)"


def build_user(text: str, ctx: dict) -> str:
    pers = intent.personas()
    return ((f"Personas de la casa: {', '.join(pers)}\n" if pers else "") + f"Estado: hablando={'sí' if ctx.get('speaking') else 'no'}; "
            f"confirmación_pendiente={json.dumps(ctx.get('confirm') or None, ensure_ascii=False)}\n"
            f"Tareas (id|estado|manos|objetivo|último paso):\n{_table(ctx)}\n"
            + (f"Aura dijo hace {int(ctx.get('since_said') or 0)} s: {json.dumps(ctx['last_said'][:200], ensure_ascii=False)}\n"
               if ctx.get("last_said") else "")
            + (f"Trabajos de fondo de Aura (mejoras de su código, encargos): {ctx['fondo']}\n" if ctx.get("fondo") else "")
<<<<<<< nuestro
            + (f"Modo de Aura: {ctx['mode']}\n" if ctx.get("mode") else "")
=======
            + (f"Él está en una llamada (el micrófono también lo usa {ctx['llamada']}): lo que dice sin nombrar a Aura "
               "suele ser para las personas de la llamada (explica, comenta, pide a otros): not_for_aura salvo que "
               "conteste a Aura o le pida algo claramente a ella. Nunca escribas ni hables por él en la llamada sin que "
               "lo pida.\n" if ctx.get("llamada") else "")
>>>>>>> linux
            +
            f"Frase: {json.dumps(text, ensure_ascii=False)}"
            + ("\nLa dijo sin nombrar a Aura y un rato después de que ella hablara: solo es para ella si continúa eso o "
               "le pide algo relacionado; si puede ser charla, una llamada, la tele o un vídeo, not_for_aura."
               if ctx.get("sin_nombre") else "")
            + (f"\n{ctx['hint']}" if ctx.get("hint") else ""))


def fallback(text: str, ctx: dict, why: str = "") -> Decision:
    """Router down or too slow: never cancel. A quick continuation of a voice task that has not acted yet is
    folded into it (the old 8 s merge); everything else is a new task that runs at once (the hands are shared
    step by step: a keyboard/mouse step waits only for the other task's current step, not for the whole task)."""
    if ctx.get("confirm"):
        return Decision("confirm_no", text=text, source="fallback", conf=0.5, extra={"why": why})
    rid = ctx.get("recent")
    if rid and ctx.get("recent_source") == "voice" and not ctx.get("recent_acted") \
            and (ctx.get("recent_age") or 99) < 8:
        return Decision("modify", target=rid, text=text, source="fallback", conf=0.5, extra={"why": why})
<<<<<<< nuestro
    return Decision("new_task", mode="parallel", text=text, source="fallback", conf=0.5, extra={"why": why})
=======
    task = next((t for t in ctx.get("tasks") or [] if t.get("id") == rid and t.get("state") == "running"), None)
    if task is not None:  # «te estoy diciendo incógnito» and no router: a complaint about what she is doing goes to it
        if intent.es_queja(intent.relacion(text, ctx.get("last_said") or "", (task.get("text") or "")[:300], wait=0.2)):
            return Decision("modify", target=rid, text=text, source="fallback", conf=0.5, extra={"why": why})
    mode = "queue" if ctx.get("hands_owner") else "parallel"
    return Decision("new_task", mode=mode, text=text, source="fallback", conf=0.5, extra={"why": why})
>>>>>>> linux


def parse(raw: str, text: str, ctx: dict) -> Decision:
    try:
        m = re.search(r"\{.*\}", raw, re.S)
        d = json.loads(m.group(0) if m else raw)
    except (ValueError, AttributeError):
        return fallback(text, ctx, "json")
    intent = str(d.get("intent") or "").strip()
    if intent not in INTENTS:
        return fallback(text, ctx, f"intent {intent!r}")
    try:
        conf = float(d.get("conf") if d.get("conf") is not None else 0.8)
    except (TypeError, ValueError):
        conf = 0.8
    ids = {t["id"] for t in ctx.get("tasks") or []}
    target = d.get("target")
    target = str(target) if target not in (None, "", "null") else None
    if target and target not in ids:
        target = None
    if intent in ("modify", "add_step", "cancel_one", "priority") and target is None:
        target = ctx.get("recent")
    mode = d.get("mode") if d.get("mode") in ("parallel", "queue") else None
    dec = Decision(intent, target=target, mode=mode, text=str(d.get("text") or "").strip() or text,
                   reply=str(d.get("reply") or "").strip(), conf=conf, source="llm")
    if intent == "speech_ctl" and d.get("callada") is True:
        dec.extra = {**(dec.extra or {}), "callada": True}
    if intent == "modify" and d.get("parar") is True:
        dec.extra = {**(dec.extra or {}), "parar": True}
    if intent in ("confirm_yes", "confirm_no") and not ctx.get("confirm"):
        return fallback(text, ctx, "confirm sin confirmación")
    if conf < 0.6 and intent not in ("not_for_aura", "clarify", "confirm_no"):
        return Decision("clarify", target=target, text=text, reply=dec.reply if intent == "clarify" else "",
                        conf=conf, source="llm", extra={"was": intent})
    if intent == "new_task" and mode is None:
        dec.mode = "parallel"
    return dec


class LLMRouter:
    """One persistent HTTPS connection; a call is abandoned after ROUTER_TIMEOUT."""

    def __init__(self):
        self.conn: http.client.HTTPSConnection | None = None
        self.host = ""
        self.lock = threading.Lock()
        self.log = lambda line: None

    def _request(self, cfg: dict, body: dict, timeout: float) -> dict:
        u = urlparse(cfg["base"])
        path = u.path.rstrip("/") + "/chat/completions"
        data = json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {cfg['key']}", "Content-Type": "application/json"}
        if not self.lock.acquire(blocking=False):  # another route in flight: a throwaway connection
            conn = http.client.HTTPSConnection(u.netloc, timeout=timeout)
            try:
                conn.request("POST", path, body=data, headers=headers)
                r = conn.getresponse()
                return self._read(r)
            finally:
                conn.close()
        try:
            for attempt in range(2):
                if self.conn is None or self.host != u.netloc:
                    self.conn = http.client.HTTPSConnection(u.netloc, timeout=timeout)
                    self.host = u.netloc
                self.conn.timeout = timeout
                if self.conn.sock is not None:
                    self.conn.sock.settimeout(timeout)
                try:
                    self.conn.request("POST", path, body=data, headers=headers)
                    return self._read(self.conn.getresponse())
                except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError,
                        http.client.CannotSendRequest, http.client.ResponseNotReady):
                    self.conn.close()
                    self.conn = None
                    if attempt:
                        raise
                except Exception:
                    if self.conn is not None:
                        self.conn.close()
                    self.conn = None
                    raise
            raise RuntimeError("sin conexión")
        finally:
            self.lock.release()

    @staticmethod
    def _read(r) -> dict:
        raw = r.read()
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status}: {raw[:200]!r}")
        return json.loads(raw)

    def warm(self, cfg: dict) -> None:
        """Open the TLS connection ahead of time (no request, no cost)."""
        try:
            u = urlparse(cfg["base"])
            with self.lock:
                if self.conn is None:
                    self.conn = http.client.HTTPSConnection(u.netloc, timeout=5)
                    self.host = u.netloc
                    self.conn.connect()
        except Exception:  # noqa: BLE001
            self.conn = None

    def route(self, text: str, ctx: dict, cfg: dict, timeout: float = ROUTER_TIMEOUT) -> Decision:
        """cfg: {base, key, model, extra}. Always returns within ~timeout."""
        if not cfg.get("key"):
            return fallback(text, ctx, "sin clave")
        body = {"model": cfg["model"], "temperature": 0, "max_tokens": 120,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": build_user(text, ctx)}],
                **(cfg.get("extra") or {})}
        box: dict = {}

        def work():
            t0 = time.monotonic()
            try:
                data = self._request(cfg, body, timeout + 0.5)
                box["raw"] = data["choices"][0]["message"].get("content") or ""
                u = data.get("usage") or {}
                box["ms"] = (time.monotonic() - t0) * 1000
                box["usage"] = (u.get("prompt_cache_hit_tokens"), u.get("prompt_cache_miss_tokens"))
                try:  # every LLM call is an event (tokens and an estimated cost)
                    import engine as _e
                    import store
                    store.llm_call(None, cfg["model"], u, box["ms"], _e.cost_of(cfg["model"], u), provider="router")
                except Exception:  # noqa: BLE001
                    pass
            except Exception as exc:  # noqa: BLE001
                box["err"] = f"{type(exc).__name__}: {exc}"

        th = threading.Thread(target=work, daemon=True)
        th.start()
        th.join(timeout)
        if "raw" in box:
            d = parse(box["raw"], text, ctx)
            self.log(f"  router {box.get('ms', 0):.0f} ms cache={box.get('usage')} -> {d}")
            return d
        why = box.get("err") or "timeout"
        self.log(f"  router falló ({why}): uso el plan seguro")
        return fallback(text, ctx, why)


_ROUTER = LLMRouter()


def llm_route(text: str, ctx: dict, cfg: dict, timeout: float = ROUTER_TIMEOUT) -> Decision:
    return _ROUTER.route(text, ctx, cfg, timeout)


def warm(cfg: dict) -> None:
    _ROUTER.warm(cfg)


def set_log(fn) -> None:
    _ROUTER.log = fn
