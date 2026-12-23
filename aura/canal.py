"""Two-way message channel between Artemis and Claude Code (the session that builds her).

Files (dir chmod 700, on Windows the user-only %LOCALAPPDATA%; AURA_CANAL_DIR overrides): ~/.local/share/aura/canal/
    a_claude.jsonl   Artemis -> Claude      a_aura.jsonl   Claude -> Artemis
One JSON object per line: {"id", "ts", "de": "aura"|"claude", "tipo": "pedido"|"respuesta"|"info"|"pregunta",
"texto", "ref"?: id it answers, "evento"?: store task/event id}. Each line is one write() of the whole line
(O_APPEND: atomic for a line this size), secrets redacted with store.redact. Both directions are store events
of kind "canal".

Artemis -> Claude: the tool `canal` (escribir | leer). At most RATE messages per hour; extra ones wait and are
merged into the next message that may go (flush_pending(), called by the watcher). Replies to a message from
Claude (tipo respuesta with ref) are not rate-limited: he asked.
Claude -> Artemis: Watcher polls a_aura.jsonl every 2 s (offset kept in a_aura.offset) and calls on_message(msg)
for each new complete line; MOTOR turns it into a text-only task (source "claude", restricted tools).
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path

import rutas  # noqa: E402

try:
    import store
except Exception:  # noqa: BLE001
    store = None

TIPOS = ("pedido", "respuesta", "info", "pregunta", "capacidad")
RATE = 6  # messages per hour, Artemis -> Claude, on her own
WINDOW = 3600.0
TEXT_MAX = 4000
POLL = 2.0

# A line for the agent who programs her, not a slash command to type in a terminal.
_SLASH = re.compile(
    r"^\s*/(?:resume|clear|compact|model|cost|help|login|logout|status|config|bug|review|memory|init)\b",
    re.I)
_AURA_VOZ = re.compile(r"(?i)^\s*\((?:aura|artemis)\)\b")
# "<alguien> dice que le pidas…" is her own need, mis-attributed. Also a plain self-request.
_PEDIDO = re.compile(
    r"(?i)\b(?:\w+|el usuario)\s+dice\s+que\s+(?:le\s+)?pidas?\b"
    r"|\bte\s+pido\b|\bautomejor|\bcapacidad\s+que\b"
    r"|\blo\s+que\s+(?:yo\s+|tú\s+|tu\s+)?necesite\b"
    r"|\bcualquier\s+(?:entorno|aplicaci\w*|p[aá]gina|app)\b")
# The terminal TITLE of a live coding agent (Claude/Grok spinners, the CLI's name). Not the process of
# every tab: gnome-terminal-server is one pid for all of them, so the title is what names THIS window.
_AGENT_TITLE = re.compile(r"[◐◑◒◓]|claude\s*code|\bgrok\b|\bcodex\b|\bantigravity\b|\bagy\b", re.I)
_GENERIC_TITLE = {"terminal", "linux", "gnome", "repositorio", "bash", "shell"}


def base() -> Path:
    return Path(os.environ.get("AURA_CANAL_DIR") or rutas.data("canal"))


def to_claude() -> Path:
    return base() / "a_claude.jsonl"


def to_aura() -> Path:
    return base() / "a_aura.jsonl"


_lock = threading.Lock()
_sent: list[float] = []  # when Artemis's own messages went (rate limit)
_pending: list[dict] = []  # over the limit: merged into the next one


def _redact(s: str) -> str:
    if store is not None:
        try:
            return store.redact(s)
        except Exception:  # noqa: BLE001
            pass
    return s


def _ev(direction: str, msg: dict) -> None:
    if store is not None:
        try:
            store.event("canal", {"dir": direction, **{k: v for k, v in msg.items() if k != "texto"}},
                        msg.get("texto"), task=msg.get("evento") or None)
        except Exception:  # noqa: BLE001
            pass


def append(msg: dict, path: Path | None = None) -> dict:
    """Write one message line (atomic append). Returns the message as written."""
    path = path or to_claude()
    m = {"id": msg.get("id") or uuid.uuid4().hex[:10], "ts": round(float(msg.get("ts") or time.time()), 3),
         "de": msg.get("de") or "aura", "tipo": msg.get("tipo") if msg.get("tipo") in TIPOS else "info",
         "texto": _redact(str(msg.get("texto") or ""))[:TEXT_MAX]}
    for k in ("ref", "evento"):
        if msg.get(k):
            m[k] = str(msg[k])
    path.parent.mkdir(parents=True, exist_ok=True)
    win = sys.platform == "win32"
    try:
        if not win:  # Windows: no mode bits; the folder inherits the user-only ACL of %LOCALAPPDATA%
            os.chmod(path.parent, 0o700)
    except OSError:
        pass
    line = (json.dumps(m, ensure_ascii=False) + "\n").encode()
    if win:  # an append-only handle: the line lands at the end in one write even with Claude writing too
        import proc_win
        fd = proc_win.open_append(path, truncate=False)
    else:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
    _ev("a_claude" if m["de"] == "aura" else "a_aura", m)
    return m


def read_lines(path: Path) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def leer(n: int = 6) -> list[dict]:
    """The last n messages both ways, oldest first."""
    rows = read_lines(to_claude())[-n:] + read_lines(to_aura())[-n:]
    return sorted(rows, key=lambda m: m.get("ts") or 0)[-n:]


def _allowed(now: float) -> bool:
    _sent[:] = [t for t in _sent if now - t < WINDOW]
    return len(_sent) < RATE


def escribir(texto: str, tipo: str = "pedido", ref: str | None = None, evento: str | None = None,
             now: float | None = None) -> tuple[dict | None, str]:
    """Artemis's own message (rate-limited). -> (message written or None if it waits, Spanish status)."""
    now = now or time.time()
    msg = {"de": "aura", "tipo": tipo, "texto": texto, "ref": ref, "evento": evento}
    if tipo == "respuesta" and ref:
        return append(msg), "Enviado."
    with _lock:
        if not _allowed(now):
            _pending.append(msg)
            return None, (f"Ya mandé {RATE} mensajes en la última hora: este irá junto con el próximo "
                          f"({len(_pending)} en espera).")
        merged = _merge([*_pending, msg])
        _pending.clear()
        _sent.append(now)
    return append(merged), "Enviado a Claude Code."


def _merge(msgs: list[dict]) -> dict:
    if len(msgs) == 1:
        return msgs[0]
    last = msgs[-1]
    texto = "\n---\n".join(str(m.get("texto") or "") for m in msgs)
    tipo = next((m["tipo"] for m in msgs if m.get("tipo") == "pedido"), last.get("tipo"))
    return {**last, "tipo": tipo, "texto": texto, "evento": last.get("evento") or msgs[0].get("evento")}


def flush_pending(now: float | None = None) -> dict | None:
    """Send what waited for the rate limit, merged, as soon as the hour allows one more."""
    now = now or time.time()
    with _lock:
        if not _pending or not _allowed(now):
            return None
        merged = _merge(list(_pending))
        _pending.clear()
        _sent.append(now)
    return append(merged)


# ------------------------------------------------------------------ Claude -> Artemis

class Watcher:
    """Polls a_aura.jsonl (POLL s) from its own thread; on_message(msg) for each new complete line."""

    def __init__(self, on_message, poll: float = POLL):
        self.on_message = on_message
        self.poll = poll
        self.stop_ev = threading.Event()
        self.thread: threading.Thread | None = None

    @property
    def offset_path(self) -> Path:
        return base() / "a_aura.offset"

    def _offset(self) -> int:
        try:
            return int(self.offset_path.read_text().strip() or 0)
        except (OSError, ValueError):
            try:  # first run: what is already there was before Artemis listened; start at the end (decided once)
                off = to_aura().stat().st_size
            except OSError:
                off = 0
            try:
                self.offset_path.parent.mkdir(parents=True, exist_ok=True)
                self._save(off)
            except OSError:
                pass
            return off

    def _save(self, off: int) -> None:
        tmp = self.offset_path.with_suffix(".tmp")
        tmp.write_text(str(off))
        os.replace(tmp, self.offset_path)

    def check(self) -> list[dict]:
        """One poll: the new complete lines (the offset moves past them)."""
        path = to_aura()
        off = self._offset()
        try:
            size = path.stat().st_size
        except OSError:
            return []
        if size < off:  # the file was truncated/replaced: start again from its beginning
            off = 0
        if size == off:
            return []
        with open(path, "rb") as f:
            f.seek(off)
            data = f.read(size - off)
        end = data.rfind(b"\n")
        if end < 0:
            return []  # a line still being written
        out = []
        for raw in data[:end].splitlines():
            try:
                m = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(m, dict) and str(m.get("texto") or "").strip():
                out.append(m)
        self._save(off + end + 1)
        for m in out:
            _ev("a_aura", {**m, "de": m.get("de") or "claude"})
        return out

    def _run(self) -> None:
        while not self.stop_ev.wait(self.poll):
            try:
                for m in self.check():
                    self.on_message(m)
                flush_pending()
            except Exception as exc:  # noqa: BLE001
                print("canal:", type(exc).__name__, exc, flush=True)

    def start(self) -> "Watcher":
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, name="aura-canal", daemon=True)
            self.thread.start()
        return self

    def stop(self) -> None:
        self.stop_ev.set()


# ------------------------------------------------------------------ her own voice

def _norm(s: str) -> str:
    t = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", t).strip()


def es_pedido_capacidad(texto: str) -> bool:
    """She is asking for something she lacks (or repeating that ask as if the user had said it)."""
    return bool(_PEDIDO.search(texto or ""))


def _nucleo(texto: str) -> str:
    """Drop the attribution ('<alguien> dice que le pidas…', '(Artemis)', 'corrección') and keep the need."""
    t = str(texto or "").strip()
    t = re.sub(r"(?i)^\s*\((?:aura|artemis)\)\s*", "", t)
    prev = None
    while t and t != prev:
        prev = t
        t = re.sub(r"(?i)^correcci[oó]n:\s*", "", t).strip()
        t = re.sub(r"(?i)^el pedido es m[ií]o[^.]*\.\s*", "", t).strip()
        t = re.sub(r"(?i)^(?:\w+|el usuario)\s+dice\s+que\s+(?:le\s+)?pidas?\s+a\s+\S+\s*", "", t).strip()
        t = re.sub(r"(?i)^lo que (?:tú |tu )?necesites[:,]?\s*", "", t).strip()
        t = re.sub(r"(?i)^yo,?\s*(?:aura|artemis),?\s*", "", t).strip()
        t = re.sub(r"(?i)^te pido que\s*", "", t).strip()
    t = re.sub(r"(?i)[,:]?\s*p[ií]desela\.?\s*$", "", t).strip(" .:")
    return t or str(texto or "").strip()


def plantilla_capacidad(texto: str) -> str:
    """First person, and general: any environment, app or page of the same kind, not one case."""
    nucleo = _nucleo(texto)
    if nucleo.lower().startswith("yo, artemis, te pido una capacidad"):
        return nucleo[:TEXT_MAX]
    return (
        "Yo, Artemis, te pido una capacidad que me falta para cumplir con quien me usa. "
        "Hazla de forma general: que sirva en cualquier entorno, cualquier aplicación y cualquier página "
        "del mismo tipo, no solo en un caso. "
        f"Qué necesito: {nucleo}"
    )[:TEXT_MAX]


def preparar(texto: str, tipo: str) -> tuple[str, str]:
    """A reply stays as written. A need is rewritten in Artemis's voice (never '<alguien> dice que le pidas')."""
    tipo = tipo if tipo in TIPOS else "pedido"
    raw = str(texto or "").strip()
    if tipo == "respuesta":
        return raw, tipo
    if tipo == "capacidad" or _PEDIDO.search(raw):
        return plantilla_capacidad(raw), "capacidad"
    raw = re.sub(r"(?i)^\s*\((?:aura|artemis)\)\s*", "", raw).strip()
    return raw, tipo


# How Claude Code titles its terminal: its status glyph and the session's summary («✳ Despliegue de rama»)
_GLIFO = re.compile(r"^\s*[✢✳✶✻✽◐◑◒◓⠁-⣿]\s*\S")
AGENTES = re.compile(r"\b(claude|codex|grok|gemini|antigravity|agy|aider)\b")  # names of programs


def es_agente(titulo: str) -> bool:
    """This terminal's title is that of a coding agent: what is typed there is a message, not a shell command."""
    if _GLIFO.match(titulo or "") or _AGENT_TITLE.search(titulo or ""):
        return True
    try:  # a title he gave it himself («Linky y Vera»), without the glyph: its Claude Code session knows it (any account)
        import sesiones_claude
        return bool(titulo and sesiones_claude.carpeta(titulo))
    except Exception:  # noqa: BLE001
        return False


ENTREGADO = ("Se lo escribí a la IA de esa terminal y ya lo tiene: no lo repitas ni te quedes leyendo. Tardará, y su respuesta no "
             "te llega sola (no prometas avisar): di que está enviado. Si él pregunta qué contestó: agente_terminal modo=ver.")


def copia_literal(texto: str, dicho: str) -> bool:
    """The message is a piece of his order word for word («que mueva las tareas de Ana a en curso»): what he said to
    her, not what the other one must read. Four words or more; in any language."""
    a, b = (re.findall(r"\w+", _norm(x)) for x in (texto, dicho))
    return len(a) >= 4 and any(b[i:i + len(a)] == a for i in range(len(b) - len(a) + 1))


def usuario_nombro_terminal(dicho: str, titulo: str) -> bool:
    """The user named this terminal (a distinctive word of its title, or 'en la/esa terminal')."""
    u = _norm(dicho)
    if not u:
        return False
    if re.search(r"\b(en la terminal|en esa terminal|en esta terminal|en la ventana)\b", u) or AGENTES.search(u):
        return True
    words = [w for w in _norm(titulo).split() if len(w) >= 5 and w not in _GENERIC_TITLE]
    return any(w in u for w in words)


_ATRIB = re.compile(r"(?i)\b(?:\w+|el usuario)\s+dice\s+que\s+(?:le\s+)?pidas?\b")


def destino_terminal(texto: str, dicho: str = "", titulo: str = "") -> str:
    """Where a terminal_escribir line goes: 'teclear', 'canal' (her own voice) or 'no' (do not type).

    Slash commands are typed. A line she speaks as herself, or that she attributes to the user, never is:
    that need goes out on the canal. Prose into a live agent terminal the user did not name is refused.
    A line the user dictated into a terminal he named is typed, even if it says «te pido».
    """
    raw = str(texto or "")
    if _SLASH.match(raw.strip()):
        return "teclear"
    named = usuario_nombro_terminal(dicho, titulo)
    if _AURA_VOZ.search(raw) or _ATRIB.search(raw) or (_PEDIDO.search(raw) and not named):
        return "canal"
    if _AGENT_TITLE.search(titulo or "") and not named:
        return "no"
    return "teclear"


# ------------------------------------------------------------------ the tool

def R(text: str, ok: bool = True, **kw) -> dict:
    return {"text": text, "ok": ok, **kw}


def _terminales() -> str:
    """What he writes to Claude himself is not in this channel but in his terminals: «did you see what I wrote to Claude?»"""
    try:
        import terminal_ia
        r = terminal_ia.ver()
        return "\nEn las terminales abiertas:\n" + r["text"][:1200] if ":" in r["text"] else ""
    except Exception:  # noqa: BLE001
        return ""


def t_canal(a: dict) -> dict:
    acc = str(a.get("accion") or "escribir").strip().lower()
    if acc.startswith("le"):
        try:
            n = max(1, min(20, int(a.get("n") or 6)))
        except ValueError:
            n = 6
        rows = leer(n)
        otras = _terminales()
        if not rows:
            return R("No hay mensajes con Claude Code por el canal." + otras)
        return R(otras.lstrip() + "\nPor el canal:\n" * bool(otras) + "\n".join(f"{time.strftime('%d/%m %H:%M', time.localtime(m.get('ts') or 0))} "
                           f"{m.get('de')} [{m.get('tipo')}{' a ' + m['ref'] if m.get('ref') else ''}] "
                           f"{' '.join(str(m.get('texto') or '').split())[:300]}" for m in rows))
    texto = str(a.get("texto") or "").strip()
    if not texto:
        return R("Falta el texto.", False)
    tipo = str(a.get("tipo") or "pedido").strip().lower()
    texto, tipo = preparar(texto, tipo)
    task = a.get("_task")
    evento = None
    if task and store is not None:
        try:
            evento = store.task_key(task)
        except Exception:  # noqa: BLE001
            evento = str(task)
    m, status = escribir(texto, tipo, a.get("ref") or None, evento or task)
    return R(status + (f" (id {m['id']})" if m else "") + " No leas una terminal para esperarlo: el canal avisa.",
             True, id=(m or {}).get("id"), tipo=tipo)


TOOLS = {
    "canal": (t_canal, "A quien te programa. tipo=capacidad: lo que TÚ necesitas, para cualquier entorno, app o página. Nunca secretos.",
              {"type": "object", "properties": {
                  "accion": {"type": "string", "description": "escribir|leer"},
                  "tipo": {"type": "string", "description": "capacidad|pedido|pregunta|info|respuesta"},
                  "texto": {"type": "string"}, "ref": {"type": "string"}}, "required": ["accion"]}),
}


def register(desktop) -> None:
    """Add the tool to desktop's registry at startup (read class: no keyboard/mouse, runs off GTK)."""
    desktop.TOOLS.update(TOOLS)
    getattr(desktop, "TOOL_CLASS", {})["canal"] = "read"
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("canal")
