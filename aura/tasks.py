"""Artemis's tasks: several requests at once, one pair of hands.

- Task: id, text, state, cancel/resume events, an inbox for corrections, its own LLM messages.
- HandsLock: one task at a time drives the keyboard and mouse; read/net tools run in parallel.
- Scheduler: at most MAX_RUNNING running (or paused) and MAX_QUEUED queued; a queued task starts when the
  tasks that were active when it was queued have ended (FIFO "después de esto").

Pure Python (no GTK): engine.py runs the tasks, tests drive this with fakes.
"""

from __future__ import annotations

import queue
import re
import threading
import time
from dataclasses import dataclass, field

MAX_RUNNING = 3
MAX_QUEUED = 6
ACTIVE = ("queued", "running", "paused")
ENDED = ("done", "cancelled", "failed")

# Tools that drive the keyboard/mouse (used when desktop.TOOL_CLASS does not say).
HANDS_DEFAULT = {"pulsar", "escribir", "teclas", "clic", "desplazar", "abrir_app", "abrir_web", "enfocar", "ventana",
                 "cambiar_pestana", "cerrar_pestana", "anclar", "desanclar", "mover_icono", "terminal_escribir",
                 "agente_terminal", "comando", "abrir_archivo", "pantalla_completa_video", "mover_ventana",
                 "aura_reiniciar"}
READ_DEFAULT = {"ventanas", "elementos", "leer", "pestanas", "procesos", "apps_instaladas", "buscar_archivos",
                "portapapeles", "barra_tareas", "senalar", "aura_diagnostico", "leer_pagina", "monitores",
                "esperar", "notificar", "dibujar", "borrar_dibujos", "media", "volumen", "snapshot",
                "rutina", "descargar", "instalar", "canal"}  # no keyboard/mouse: they run in parallel
NET_DEFAULT = {"ver_pantalla"}


def tool_class(name: str, table: dict | None = None) -> str:
    """read | hands | net. Unknown tools count as hands (the safe side)."""
    if table and name in table:
        return table[name]
    if name in READ_DEFAULT:
        return "read"
    if name in NET_DEFAULT:
        return "net"
    return "hands"


class Cancelled(Exception):
    pass


class Redirected(Exception):
    """He corrected this task: what was being done of the old plan stops here and she thinks again."""


@dataclass
class Task:
    id: str
    text: str
    source: str = "voice"
    mode: str = "parallel"
    state: str = "queued"  # queued|running|paused|done|cancelled|failed
    cancel: threading.Event = field(default_factory=threading.Event)
    resume: threading.Event = field(default_factory=threading.Event)
    inbox: "queue.Queue[tuple[str, str]]" = field(default_factory=queue.Queue)
    messages: list = field(default_factory=list)
    needs_hands: bool = False
    windows: set = field(default_factory=set)
    actions: list = field(default_factory=list)
    result: str | None = None
    after: set = field(default_factory=set)  # task ids that must end before this one starts
    paused_by: str | None = None  # a priority task paused this one
    acted: bool = False  # a state-changing tool already ran
    last: str = ""  # last step, for status
    window = None  # its working window (Wnck.Window), restored when it takes the hands back
    conn = None  # the HTTP connection of the LLM call in flight (closed on cancel)
    tokens_in: int = 0  # prompt tokens this task has cost so far
    tokens_eff: float = 0.0  # cost-weighted: uncached + cached/10 (what the caps compare: cached is ~10x cheaper)
    results: dict = field(default_factory=dict)  # tool+result fingerprint -> times seen (same answer twice = stop)
    redirect: threading.Event = field(default_factory=threading.Event)  # a correction is waiting in the inbox
    hold_until: float = 0.0  # he said something while it runs: no new step until it is known what (monotonic)
    fixes: list = field(default_factory=list)  # his corrections to this task, in his words, oldest first
    fails: list = field(default_factory=list)  # what failed and the tool's own reason (for an honest answer)
    seen: set = field(default_factory=set)  # lines of tool results already seen (a new one = progress)
    did: list = field(default_factory=list)  # acting calls that ran since his last correction
    rejected: set = field(default_factory=set)  # those of them he corrected: not repeated as they were
    stall: int = 0  # turns in a row that brought nothing new
    stall_was: int = 0  # the count before an action that said it worked (it comes back if the page is the same)
    undone: bool = False  # this turn's look found the page exactly as it was before
    changed: bool = False  # this turn's look found a page not seen before
    looked: bool = False  # this turn's look brought new content
    mark: int = 0  # tokens_in when it last advanced
    wrap_up: str = ""  # why it must answer now with what it has (no more tools)
    t_first: float = 0.0  # monotonic time of the first LLM token (latency report)
    t0: float = field(default_factory=time.monotonic)
    started: float = 0.0
    ended: float = 0.0
    thread: threading.Thread | None = None

    def __post_init__(self):
        self.resume.set()

    @property
    def active(self) -> bool:
        return self.state in ACTIVE

    def short(self, n: int = 40) -> str:
        t = self.text.strip().rstrip(".")
        return t if len(t) <= n else t[: n - 1].rstrip() + "…"

    def row(self) -> dict:
        return {"id": self.id, "state": self.state, "text": self.text, "hands": self.needs_hands, "last": self.last}


class HandsLock:
    """One owner of the keyboard and mouse. acquire() waits at cancellation points (checkpoint may raise)."""

    def __init__(self):
        self.cond = threading.Condition()
        self.owner: str | None = None
        self.last_owner: str | None = None

    def acquire(self, task: Task, checkpoint=None, on_wait=None) -> None:
        waited = False
        while True:
            if checkpoint is not None:
                checkpoint(task)
            with self.cond:
                if self.owner in (None, task.id):
                    self.owner = task.id
                    return
                if not waited and on_wait is not None:
                    waited = True
                    try:
                        on_wait(self.owner)
                    except Exception:  # noqa: BLE001
                        pass
                self.cond.wait(0.1)

    def release(self, task: Task) -> None:
        with self.cond:
            if self.owner == task.id:
                self.owner = None
                self.last_owner = task.id
                self.cond.notify_all()

    def held_by(self, task: Task) -> bool:
        return self.owner == task.id


class Scheduler:
    """Bookkeeping of tasks; `start(task)` is the engine's callback that runs one in a thread."""

    def __init__(self, start):
        self._start = start
        self.lock = threading.RLock()
        self.tasks: dict[str, Task] = {}
        self.order: list[str] = []  # creation order
        self.n = 0
        self.hands = HandsLock()

    # ------------------------------------------------------------ queries
    def get(self, tid: str | None) -> Task | None:
        return self.tasks.get(tid) if tid else None

    def active(self) -> list[Task]:
        with self.lock:
            return [self.tasks[i] for i in self.order if self.tasks[i].active]

    def running(self) -> list[Task]:
        return [t for t in self.active() if t.state in ("running", "paused")]

    def queued(self) -> list[Task]:
        return [t for t in self.active() if t.state == "queued"]

    def recent(self) -> Task | None:
        """What "eso" refers to: the newest task she is on; one still waiting in the queue only if nothing runs, and
        a message from Claude Code only if there is nothing of his."""
        act = self.active()
        return max(act, key=lambda t: (t.source != "claude", t.state != "queued", t.t0)) if act else None

    def last_ended(self) -> Task | None:
        with self.lock:
            ended = [self.tasks[i] for i in self.order if self.tasks[i].state in ENDED]
        return max(ended, key=lambda t: t.ended) if ended else None

    def rows(self) -> list[dict]:
        return [t.row() for t in self.active()]

    # ------------------------------------------------------------ changes
    def submit(self, text: str, mode: str = "parallel", source: str = "voice") -> Task | None:
        """None when the queue is full."""
        with self.lock:
            act = self.active()
            running = [t for t in act if t.state in ("running", "paused")]
            queued = [t for t in act if t.state == "queued"]
            want_queue = (mode == "queue" and act) or len(running) >= MAX_RUNNING or (queued and mode == "queue")
            if want_queue and len(queued) >= MAX_QUEUED:
                return None
            self.n += 1
            t = Task(id=f"t{self.n}", text=text.strip(), source=source, mode=mode)
            self.tasks[t.id] = t
            self.order.append(t.id)
            if want_queue:
                t.after = {x.id for x in act} if mode == "queue" else set()
            # prune old ended tasks (keep the last 20)
            ended = [i for i in self.order if self.tasks[i].state in ENDED]
            for i in ended[:-20]:
                self.order.remove(i)
                self.tasks.pop(i, None)
        if not want_queue:
            self._run(t)
        return t

    def _run(self, t: Task) -> None:
        with self.lock:
            if t.state != "queued":
                return
            t.state = "running"
            t.started = time.monotonic()
        self._start(t)

    def pump(self) -> list[Task]:
        """Start queued tasks whose turn has come. Returns the ones started."""
        started = []
        with self.lock:
            n_running = len(self.running())
            for t in self.queued():
                if n_running >= MAX_RUNNING:
                    break
                if any(self.tasks.get(a) is not None and self.tasks[a].active for a in t.after):
                    continue
                started.append(t)
                n_running += 1
        for t in started:
            self._run(t)
        return started

    def finished(self, t: Task, state: str) -> list[Task]:
        """A task ended: free its hands, resume what it paused, start what waited for it."""
        with self.lock:
            if t.state in ACTIVE:
                t.state = state
            t.ended = time.monotonic()
            woken = [x for x in self.active() if x.paused_by == t.id]
            for x in woken:
                x.paused_by = None
                x.resume.set()
        self.hands.release(t)
        return self.pump()

    def cancel(self, tid: str | None = None) -> list[Task]:
        """Cancel one task (or all with None). Queued ones end at once; running ones at their next checkpoint."""
        with self.lock:
            targets = self.active() if tid is None else [t for t in self.active() if t.id == tid]
            for t in targets:
                t.cancel.set()
                t.resume.set()  # a paused task must wake up to see the cancel
                conn = t.conn
                if conn is not None:
                    _abort(conn)
            queued = [t for t in targets if t.state == "queued"]
            for t in queued:
                t.state = "cancelled"
                t.ended = time.monotonic()
        if queued:
            self.pump()
        return targets

    def pause(self, tid: str | None = None) -> list[Task]:
        targets = [t for t in self.running() if tid is None or t.id == tid]
        for t in targets:
            t.resume.clear()
        return targets

    def resume(self, tid: str | None = None) -> list[Task]:
        targets = [t for t in self.active() if (tid is None or t.id == tid) and not t.resume.is_set()]
        for t in targets:
            t.paused_by = None
            t.resume.set()
        return targets

    def prioritize(self, tid: str) -> Task | None:
        """Run this one first: a queued task starts now (cap allows +1); the other running tasks pause until it ends."""
        t = self.get(tid)
        if t is None or not t.active:
            return None
        with self.lock:
            if t.state == "queued":
                t.after = set()
                self.order.remove(t.id)
                first_q = next((i for i, x in enumerate(self.order) if self.tasks[x].state == "queued"),
                               len(self.order))
                self.order.insert(first_q, t.id)
            for x in self.running():  # "primero esto": the others wait at their next safe point
                if x.id != t.id and x.resume.is_set():
                    x.paused_by = t.id
                    x.resume.clear()
        if t.state == "queued":
            self._run(t)
        elif not t.resume.is_set():
            t.paused_by = None
            t.resume.set()
        return t

    def inject(self, tid: str, text: str, kind: str = "modify") -> bool:
        with self.lock:
            t = self.get(tid)
            if t is None or not t.active or t.cancel.is_set():
                return False
            t.inbox.put((kind, text))
            if kind != "rutina":
                t.hold_until = 0.0
            if kind == "modify":  # the answer it is waiting for belongs to the old plan: drop it now
                t.redirect.set()
                if t.conn is not None:
                    _abort(t.conn)
        return True

    def seal(self, t: Task) -> bool:
        """The task is about to give its last answer. False when he said something meanwhile (it must go on with
        that); True closes it at once, so a later correction is never put in the inbox of a finished task."""
        with self.lock:
            if any(k != "rutina" for k, _x in list(t.inbox.queue)):
                return False
            t.state = "done"
            return True

    def hold(self, secs: float) -> None:
        """No running task starts another step for up to `secs` (0 = go on): he is saying something."""
        until = time.monotonic() + secs if secs > 0 else 0.0
        for t in self.running():
            t.hold_until = until


def _abort(conn) -> None:
    """Unblock a read on an HTTP connection from another thread."""
    import socket
    try:
        sock = getattr(conn, "sock", None)
        if sock is not None:
            sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


# ------------------------------------------------------------------ modes: what needs a "¿lo hago?"
# One place: every tool call is put in ONE category (classify), and the category's row says, per mode, whether
# Artemis asks first. Manual asks for everything that is not read-only; Normal for the sensitive; Auto only for
# money, credentials, permanent deletion of user data and system-level installs (there the system's own
# password dialog, pkexec, is the approval: Artemis never sees or stores the password).
MODES = ("manual", "normal", "auto")
MODE_ES = {"manual": "manual", "normal": "normal", "auto": "automático"}

# category: (spoken/shown risk, manual, normal, auto, "Siempre" allowed)
CATEGORIES: dict[str, tuple[str, bool, bool, bool, bool]] = {
    "lectura":            ("solo mirar o leer",                   False, False, False, True),
    "interfaz":           ("navegar o pulsar en una ventana",     True,  False, False, True),
    "escribir":           ("escribir en un campo",                True,  False, False, True),
    "media":              ("reproductor o volumen",               True,  False, False, True),
    "apps":               ("abrir o cerrar apps y ventanas",      True,  False, False, True),
    "cerrar_sin_guardar": ("cerrar algo sin guardar",             True,  True,  False, True),
    "archivos":           ("crear o cambiar archivos",            True,  False, False, True),
    "papelera":           ("borrar (a la papelera)",              True,  True,  False, True),
    "borrado_permanente": ("borrar para siempre",                 True,  True,  True,  False),
    "descarga":           ("descargar a Descargas",               True,  False, False, True),
    "instalar_usuario":   ("instalar para tu usuario",            True,  True,  False, True),
    "instalar_sistema":   ("instalar en el sistema (contraseña)", True,  True,  False, False),
    "comando_lectura":    ("comando que solo lee",                False, False, False, True),
    "comando":            ("comando que cambia algo",             True,  True,  False, True),
    "rutina_crear":       ("crear una rutina en segundo plano",   True,  True,  False, True),
    "rutina_parar":       ("parar una rutina",                    True,  False, False, True),
    "enviar":             ("enviar o publicar",                   True,  True,  False, True),
    "credenciales":       ("cuentas, contraseñas o inicio de sesión", True, True, True, False),
    "boveda_cuenta":      ("entrar con una cuenta de tu bóveda",  True,  False, False, True),
    "boveda_tarjeta":     ("usar una tarjeta de tu bóveda",       True,  True,  True,  False),
    "dinero":             ("pagar o comprar",                     True,  True,  True,  False),
    "cuenta_cambio":      ("crear o cambiar algo en una cuenta conectada", True, False, False, True),
    "ajustes_sistema":    ("ajustes del sistema",                 True,  True,  False, True),
    "automodificacion":   ("modificarme o reiniciarme",           True,  True,  False, True),
    "agente":             ("lanzar Claude Code u otro agente",    True,  True,  False, True),
    "desconocida":        ("acción desconocida",                  True,  True,  False, True),
}
# Auto mode and system installs: the pkexec/polkit dialog asks for the password itself (Artemis never types it).
PKEXEC_IS_APPROVAL = True


def _fold(text: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFD", (text or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _rx(p: str) -> re.Pattern:
    return re.compile(p)


L_MONEY = _rx(r"\b(pag[ao]r?|pagos?|compr[ao]r?|compras?|checkout|buy|pay|payment|tarjeta|transferi[rd]|donar|"
              r"suscribir(me|se)?|subscribe|realizar pedido|place order|confirmar pedido|finalizar compra|"
              r"anadir al carrito|add to cart|cvv|cvc|iban)\b")
L_CRED = _rx(r"(contrasena|password|passwd|clave|\bpin\b|iniciar sesion|inicia sesion|sign in|log ?in|acceder|"
             r"entrar con|token|api key|2fa|codigo de verificacion|verification code|otp)")
L_PERM = _rx(r"(definitiv|permanent|para siempre|vaciar (la )?papelera|empty trash|delete forever|"
             r"(borrar|eliminar|cerrar) (la |mi )?cuenta|delete account)")
L_SEND = _rx(r"\b(enviar|envia|send|publicar|publica|post|tuitear|tweet|responder|reply|compartir|share|submit|"
             r"mandar|manda|comentar|twittear)\b")
L_MSG = _rx(r"(mensaje|message|correo|email|comentario|comment|responder|reply|chat|tweet|post|publica|"
            r"escribe algo|que estas pensando|what.s on your mind)")
L_DELETE = _rx(r"\b(borrar|borra|eliminar|elimina|delete|remove|suprimir|descartar|discard|desinstalar|"
               r"uninstall|papelera|trash)\b")
L_INSTALL = _rx(r"\b(instalar|install|actualizar sistema)\b")
L_DOWNLOAD = _rx(r"\b(descargar|download)\b")
L_UNSAVED = _rx(r"(^\s*\*|●|•|sin guardar|unsaved|modificado|\(modified\))")
L_SETTINGS = _rx(r"(configuracion del sistema|ajustes del sistema|system settings|cinnamon-settings)")

# commands (comando, terminal_escribir): first the worst thing they could do
C_SUDO = _rx(r"(^|[;&|(]\s*|\s)(sudo|pkexec|su -c|doas)\s")
C_SYS_INSTALL = _rx(r"\b(apt(-get)?|dpkg|snap|dnf|yum|pacman|zypper)\s+(install|remove|purge|-i\b|upgrade|"
                    r"dist-upgrade|refresh)|\bflatpak\s+(install|uninstall)(?!.*--user)|\bmake install\b")
C_USER_INSTALL = _rx(r"\b(pip3?|pipx|uv pip|uv tool)\s+install\b|\bnpm\s+(i|install|ci)\b|\bpnpm (i|add|install)\b|"
                     r"\byarn (add|install)\b|\bflatpak\s+install\b.*--user|--user\b.*\bflatpak\s+install|"
                     r"\bcargo install\b|\bgo install\b|\.appimage\b|python3? -m venv\b|\bpip3? install\b")
C_PERM = _rx(r"(^|[;&|(]\s*|\s)(rm|shred|wipefs|mkfs\S*|dd|srm)\s|--delete\b|\s-delete\b|"
             r"git\s+(reset\s+--hard|clean\s+-\w*f|push\s+(-f|--force)|branch\s+-D)|\bdrop\s+(table|database)\b|"
             r"\btruncate\b|>\s*/dev/sd")
C_TRASH = _rx(r"\b(gio (trash|remove)|trash-put|trash|kioclient5? move .* trash:/)\b")
C_SEND = _rx(r"\bgit push\b|\bcurl\b.*(-X\s*(POST|PUT|DELETE|PATCH)|--data|-d\s|-F\s)|\b(mail|sendmail|mutt|"
             r"msmtp)\s|\bgh (pr|issue|release) (create|comment|merge)|\bscp\s|\brsync\b.*:|\bwget\b.*--post")
C_DOWNLOAD = _rx(r"\b(wget|curl\s.*(-o|-O|--output)|yt-dlp|youtube-dl|aria2c)\b")
C_SETTINGS = _rx(r"\b(gsettings set|dconf (write|reset)|systemctl(?!.*--user)\s+(enable|disable|start|stop|restart|"
                 r"mask)|ufw|iptables|nmcli\s+\S+\s+(modify|delete|down|up)|timedatectl set|hostnamectl set|"
                 r"update-alternatives|xrandr\s.*--(mode|rotate|off)|pactl set-default)")
C_ROUTINE = _rx(r"\b(crontab\s+-[er]|systemctl --user\s+(enable|start)|nohup\s|at\s+now|\bsetsid\b|disown)\b")
C_SECRET = _rx(r"\.env\b|\.ssh|id_rsa|id_ed25519|credential|secret|passw|\.netrc|keyring|secret-tool|"
               r"gnome-keyring|pass show|gpg\s+(-d|--decrypt)")
C_FILES = _rx(r"(^|[;&|]\s*|\s)(mkdir|touch|cp|mv|ln|chmod|chown|tee|sed -i|unzip|tar\s+-?x|7z x|>{1,2})")

READ_TOOLS = {"ventanas", "monitores", "reproduciendo", "elementos", "leer", "leer_pagina", "esperar", "senalar",
              "dibujar", "borrar_dibujos", "procesos", "apps_instaladas", "buscar_archivos", "aura_diagnostico",
              "ver_pantalla", "notificar", "uso_membresia"}
NAV_TOOLS = {"enfocar", "mover_ventana", "cambiar_pestana", "desplazar", "pantalla_completa_video", "clic", "pulsar",
             "teclas"}
APP_TOOLS = {"abrir_app", "reabrir", "abrir_web", "abrir_archivo", "cerrar_pestana", "anclar", "desanclar", "mover_icono"}
SELF_TOOLS = {"aura_reiniciar"}  # mejora(iniciar|revertir) is classified below


def classify_command(cmd: str, safe_cmd=None) -> str:
    c = (cmd or "").strip()
    f = _fold(c)
    if not c:
        return "comando"
    if C_SECRET.search(f):  # first: even a «read-only» head ~/.ssh/id_rsa reads a secret
        return "credenciales"
    if safe_cmd is not None and safe_cmd(c):
        return "comando_lectura"
    if C_PERM.search(f):
        return "borrado_permanente"
    if C_SYS_INSTALL.search(f) or (C_SUDO.search(f) and L_INSTALL.search(f)):
        return "instalar_sistema"
    if C_SUDO.search(f) or C_SETTINGS.search(f):
        return "ajustes_sistema"
    if C_USER_INSTALL.search(f):
        return "instalar_usuario"
    if C_SEND.search(f):
        return "enviar"
    if C_TRASH.search(f):
        return "papelera"
    if C_ROUTINE.search(f):
        return "rutina_crear"
    if C_DOWNLOAD.search(f):
        return "descarga"
    return "comando"


def _a_un_agente(titulo: str, texto: str, safe_cmd=None) -> bool:
    """A message for the AI of that terminal, not a command: asks as writing does. «!…» runs in the shell, and a text
    that carries a risky command is still judged as that command."""
    import canal
    return canal.es_agente(titulo) and not texto.lstrip().startswith("!") \
        and classify_command(texto, safe_cmd) in ("comando", "comando_lectura")


def classify(name: str, args: dict | None, label: str = "", safe_cmd=None, cls: str = "") -> str:
    """The one category of this call. label: the name of the element or window it acts on («Enviar»,
    «Escribe un mensaje», «● informe.txt - gedit»)."""
    a = args or {}
    act = _fold(str(a.get("accion") or "")).replace(" ", "_")
    lab = _fold(label)
    if name in READ_TOOLS:
        return "lectura"
    if name == "terminal_escribir" and _a_un_agente(label, str(a.get("texto") or ""), safe_cmd):
        return "escribir"
    if name in ("comando", "terminal_escribir"):
        cat = classify_command(str(a.get("comando") or a.get("texto") or ""), safe_cmd)
        return cat
    if name == "agente_terminal":
        modo = _fold(str(a.get("modo") or ""))
        if modo.startswith(("ver", "list", "leer", "estado")):
            return "lectura"
        if modo.startswith("decir") and _a_un_agente("claude code", str(a.get("mensaje") or ""), safe_cmd):
            return "escribir"  # one more message in a session already open: nothing is launched
        return "agente"
    if name in SELF_TOOLS:
        return "automodificacion"
    if name == "mejora":
        return "automodificacion" if act in ("iniciar", "revertir", "") else "lectura"
    if name == "memoria":
        return "lectura" if act in ("buscar", "") else ("papelera" if act == "olvidar" else "archivos")
    if name == "encargo":  # a job for a membership agent (mejoras.py): starting one spends the membership
        return "agente" if act in ("iniciar", "") else "lectura"
    if name == "canal":  # a message to Claude Code (canal.py): rate-limited, redacted
        return "lectura"
    if name == "aura_interfaz":  # her own menu/Ajustes (aura_ui.py): the SEGURIDAD section asks
        try:
            import aura_ui
            return aura_ui.categoria(a)
        except Exception:  # noqa: BLE001
            return "automodificacion"
    if name == "novedades":
        return "lectura"
    if name == "boveda":  # his saved accounts and cards (boveda.py): the entry decides
        try:
            import boveda
            return boveda.categoria(a)
        except Exception:  # noqa: BLE001
            return "credenciales"
    if name == "conector":  # online services by API (conectores/): the service's action decides
        try:
            import conectores
            cat = conectores.categoria(a)
            return cat if cat in CATEGORIES else "desconocida"
        except Exception:  # noqa: BLE001
            return "desconocida"
    if name == "medios":  # yt-dlp / gallery-dl (medios.py): info reads, descargar downloads
        try:
            import medios
            return medios.categoria(a)
        except Exception:  # noqa: BLE001
            return "descarga"
    if name == "navegador":  # extension bridge (aura_browser.py): the element's label decides send/pay/delete
        try:
            import aura_browser
            return aura_browser.categoria(a)
        except Exception:  # noqa: BLE001
            return "interfaz"
    if name in ("rutina", "descargar", "instalar"):  # RUTINAS names its own calls in this table's names
        try:
            import rutinas
            cat = rutinas.categoria(name, {k: v for k, v in a.items() if not str(k).startswith("_")})
            if cat in CATEGORIES:  # lista/estado/plan -> comando_lectura: never asks
                return cat
        except Exception:  # noqa: BLE001
            pass
        if name == "descargar":
            return "descarga"
        if name == "instalar":
            return "instalar_sistema"
    if name.startswith("rutina"):  # rutinas.py (RUTINAS front): crear/iniciar, parar/borrar, listar/estado
        if act in ("listar", "estado", "ver", ""):
            return "lectura"
        return "rutina_parar" if act in ("parar", "detener", "pausar", "borrar", "cancelar") else "rutina_crear"
    # the element it acts on decides first: money, credentials, permanent deletion
    if name in ("pulsar", "clic", "escribir", "teclas"):
        if L_MONEY.search(lab):
            return "dinero"
        if L_CRED.search(lab):
            return "credenciales"
        if L_PERM.search(lab):
            return "borrado_permanente"
    if name in ("pulsar", "clic"):
        if L_SEND.search(lab):
            return "enviar"
        if L_DELETE.search(lab):
            return "papelera"
        if L_INSTALL.search(lab):
            return "instalar_usuario"
        if L_DOWNLOAD.search(lab):
            return "descarga"
        return "interfaz"
    if name == "escribir":
        if str(a.get("enter") or "").lower() in ("si", "sí", "true", "1", "yes") and L_MSG.search(lab):
            return "enviar"
        return "escribir"
    if name == "teclas":
        k = _fold(str(a.get("teclas") or a.get("tecla") or ""))
        if re.search(r"ctrl\+(return|enter)", k):
            return "enviar"
        if re.search(r"shift\+(delete|supr)", k):
            return "borrado_permanente"
        if re.search(r"(^|\+)(delete|supr)$", k) and L_DELETE.search(lab + " papelera"):
            return "papelera"
        return "interfaz"
    if name == "portapapeles":
        return "escribir" if a.get("texto") else "lectura"
    if name in ("volumen", "media"):
        return "lectura" if act in ("", "estado", "status") else "media"
    if name == "ventana":
        if act in ("monitores", "listar"):
            return "lectura"
        if act == "cerrar":
            return "cerrar_sin_guardar" if L_UNSAVED.search(label or "") else "apps"
        return "interfaz"
    if name == "pestanas":
        if act in ("listar", ""):
            return "lectura"
        return "apps" if act.startswith("cerr") else "interfaz"
    if name == "barra_tareas":
        return "lectura" if act in ("listar", "") else "apps"
    if name == "archivos":
        return "apps" if a.get("abrir") else "lectura"
    if name in NAV_TOOLS:
        return "interfaz"
    if name in APP_TOOLS:
        return "ajustes_sistema" if L_SETTINGS.search(_fold(str(a.get("nombre") or ""))) else "apps"
    if cls == "read":
        return "lectura"
    return "desconocida"


# A task from Claude Code (canal.py, source "claude") runs while the user may sleep: text only, nothing that acts,
# makes sound, costs money or needs the user (no approvals). Only what only looks.
CLAUDE_OK = {"lectura", "comando_lectura"}
CLAUDE_DENY = {"boveda", "conector", "ver_pantalla", "notificar", "senalar", "dibujar", "borrar_dibujos"}


def claude_allowed(name: str, args: dict | None, label: str = "", safe_cmd=None, cls: str = "") -> bool:
    if name in CLAUDE_DENY or name == "terminal_escribir":
        return False
    if name == "canal":  # her final answer already goes back to him by itself (one reply per message)
        return _fold(str((args or {}).get("accion") or "")).startswith("le")
    if name in ("rutina", "descargar", "instalar"):
        act = _fold(str((args or {}).get("accion") or ""))
        return act in ("lista", "estado") or (name == "instalar" and act == "plan")
    return classify(name, args, label, safe_cmd, cls) in CLAUDE_OK


def rule_key(name: str, args: dict | None, cat: str, label: str = "") -> str:
    """What «Siempre» remembers: the category, the tool and the exact kind of thing (the command's program, the
    button's name, the app), never the free text."""
    a = args or {}
    if cat == "escribir" and name in ("terminal_escribir", "agente_terminal"):
        detail = "ia"  # «Siempre» for messages to an AI, whatever they say
    elif name in ("comando", "terminal_escribir"):
        words = str(a.get("comando") or a.get("texto") or "").split()
        detail = " ".join(words[:2] if words[:1] in (["git"], ["npm"], ["pip"], ["flatpak"]) else words[:1])
    elif name == "conector":  # «Siempre» for one action of one service (gmail.enviar), never all of them
        detail = _fold(f"{a.get('servicio') or ''}.{a.get('accion') or ''}")[:40]
    elif label:
        detail = _fold(label)[:40]
    else:
        detail = _fold(str(a.get("nombre") or a.get("app") or a.get("accion") or a.get("agente") or ""))[:40]
    return f"{cat}|{name}|{detail}"


def needs_confirm(name: str, args: dict | None, mode: str, cls: str = "hands", label: str = "",
                  safe_cmd=None) -> str | None:
    """The category when this call must be approved in this mode, else None."""
    mode = mode if mode in MODES else "manual"
    cat = classify(name, args, label, safe_cmd, cls)
    row = CATEGORIES[cat]
    return cat if row[1 + MODES.index(mode)] else None


def risk_text(cat: str) -> str:
    return CATEGORIES.get(cat, CATEGORIES["desconocida"])[0]


def can_always(cat: str) -> bool:
    return CATEGORIES.get(cat, CATEGORIES["desconocida"])[4]


def table_md() -> str:
    """The decision table, for Ajustes."""
    yn = {True: "pregunta", False: "—"}
    rows = ["| Categoría | Qué es | Manual | Normal | Auto | «Siempre» |", "|---|---|---|---|---|---|"]
    for k, (txt, m, n, a, al) in CATEGORIES.items():
        auto = yn[a] if k != "instalar_sistema" else "lo pide el diálogo de contraseña del sistema"
        rows.append(f"| {k} | {txt} | {yn[m]} | {yn[n]} | {auto} | {'sí' if al else 'no'} |")
    return "\n".join(rows)
