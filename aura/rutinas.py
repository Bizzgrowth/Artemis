"""Artemis's routines: background jobs, monitors, downloads and installs that never hang and report themselves.

Everything runs on ONE reactor thread (selectors + a timer heap): job exits arrive through pidfds, job output
and file/log changes through one inotify fd, timers through the heap. Nothing polls while idle (thresholds
sample /proc every 30-60 s; URLs back off 15 s -> 5 min). No LLM is involved while waiting: state changes are
pushed to Artemis through callbacks.

Lifecycle ("semáforo"): queued, running, waiting (an armed monitor), done, failed, cancelled, timed_out.

Jobs (`start`): own session/process group (setsid), nice 10, stdin=/dev/null, `timeout -k 5` around the
command (so the hard limit holds even if Artemis dies), output appended to ~/.local/share/aura/jobs/<id>.log
(read through inotify into a 200-line ring buffer; the file is deleted at the end unless it is large), idle
watchdog (no output -> probe CPU/IO of the whole session -> "posible cuelgue" -> kill if the policy says so),
the whole session killed on cancel/timeout (TERM, then KILL after 3 s), children reaped (no zombies), the job
table persisted (rutinas.json) and re-attached by pid + start time after an Artemis restart.

Push to Artemis (all called from one notifier thread, never the reactor; marshal to GTK yourself):
    set_notifier(fn)  fn(id, kind, text_es, data): what Artemis should learn/say (end/fail/match/fire/stalled),
                      coalesced (per id+kind >= 4 s apart; > 5 urgent in 5 s -> one "batch")
    set_listener(fn)  same signature, every state change (semáforo UI), not rate-limited
    watch(..., on_event=fn) fn(kind, data) per monitor
Permissions: set_permit(fn(category, summary, task) -> bool); categories in CATEGORY / category(name, args).
Store: store.task_state("rutina:<id>", state, ...) and store.event("rutina", ...) when store.py imports.
"""

from __future__ import annotations

import ctypes
import heapq
import itertools
import json
import os
import re
import selectors
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prioridad  # noqa: E402
import textos  # noqa: E402

try:
    import store as _store
except Exception:  # noqa: BLE001  (store.py is optional: rutinas works without it)
    _store = None

HERE = Path(__file__).resolve().parent
WORKER = HERE / "rutinas_worker.py"
PY = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable
HOME = Path.home()

# ------------------------------------------------------------------ settings
MAX_RUNNING = 4  # jobs running at once; more wait "queued"
MAX_MONITORS = 40
RING = 200  # lines kept per job
LINE_MAX = 300
LOG_KEEP = 64 * 1024  # a log smaller than this is deleted at the end (the ring buffer has it all)
LOG_MAX = 20 * 1024 * 1024  # a log bigger than this is truncated (the child appends: O_APPEND)
LOG_SKIP = 4 * 1024 * 1024  # more new output than this in one read: skip to the last 64 KB
DEFAULT_TIMEOUT = 30 * 60
MAX_TIMEOUT = 24 * 3600
DEFAULT_IDLE = 300  # no output for this long -> probe -> "posible cuelgue"
KILL_GRACE = 3.0
MONITOR_LIFE = 24 * 3600
MAX_LIFE = 30 * 24 * 3600
DOWNLOAD_MAX = 4 * 1024 ** 3
URL_BASE, URL_MAX = 15.0, 300.0
KEEP_ENDED = 60  # ended jobs/monitors kept in the table (newest)
NOTIFY_GAP = 4.0
BURST = (5, 5.0)

SEMAFORO = {"queued": "gris", "running": "azul", "waiting": "ámbar", "done": "verde", "failed": "rojo",
            "cancelled": "gris", "timed_out": "rojo"}
STATE_ES = {"queued": "en cola", "running": "en curso", "waiting": "vigilando", "done": "terminada",
            "failed": "falló", "cancelled": "cancelada", "timed_out": "agotó el tiempo"}
ENDED = ("done", "failed", "cancelled", "timed_out")

# Permission categories (MOTOR's table): the worst case per tool; category(name, args) refines per call.
CATEGORIES = ("download", "install_user", "install_system", "command_readonly", "command_modify",
              "routine_create", "routine_stop")
CATEGORY = {"rutina": "command_modify", "descargar": "download", "instalar": "install_system"}
DEFAULT_ALLOW = {"command_readonly", "download", "install_user", "routine_create", "routine_stop"}

_NOTIFIER = None
_LISTENER = None
_PERMIT = None
_WINDOW_HOOK = None


def set_notifier(fn) -> None:
    """fn(id, kind, text_es, data) for what Artemis should know/say. Called from the notifier thread."""
    global _NOTIFIER
    _NOTIFIER = fn


def set_listener(fn) -> None:
    """fn(id, kind, text_es, data) for every state change (semáforo/UI). Called from the notifier thread."""
    global _LISTENER
    _LISTENER = fn


def set_permit(fn) -> None:
    """fn(category, summary_es, task_id) -> bool. Without it: command_modify and install_system are refused."""
    global _PERMIT
    _PERMIT = fn


def set_window_hook(fn) -> None:
    """fn(title_regex, on_match(title)) -> cancel(): MANOS/MOTOR wire Wnck 'window-opened' on the GTK thread."""
    global _WINDOW_HOOK
    _WINDOW_HOOK = fn


# ------------------------------------------------------------------ small helpers

def _dur(s: float) -> str:
    s = max(0, int(s))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    h, m = divmod(s // 60, 60)
    return f"{h} h {m} min" if m else f"{h} h"


def _short(t: str, n: int = 40) -> str:
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


_DUR = re.compile(r"(\d+(?:[.,]\d+)?)\s*(s|seg\w*|m|min\w*|h|hora\w*|d|d[ií]a\w*)?\b", re.I)


def parse_duration(text, default: float | None = None) -> float | None:
    """'30m', '2 horas', '45 s', 'media hora', 'una hora', 90 -> seconds."""
    if text is None or text == "":
        return default
    if isinstance(text, (int, float)):
        return float(text)
    t = str(text).lower().strip()
    t = t.replace("media hora", "30 min").replace("un cuarto de hora", "15 min")
    t = re.sub(r"\bun[ao]?\b", "1", t)
    m = _DUR.search(t)
    if not m:
        return default
    n = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "m")[0]
    return n * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


def _starttime(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            rest = f.read().rsplit(b")", 1)[1].split()
        return int(rest[19])
    except (OSError, IndexError, ValueError):
        return None


def _proc_stat(pid: int) -> list[bytes] | None:
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            return f.read().rsplit(b")", 1)[1].split()
    except OSError:
        return None


def session_pids(sid: int) -> list[int]:
    """Every live process whose session id is sid (the job leader's pid)."""
    out = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        st = _proc_stat(int(name))
        if st and len(st) > 3 and int(st[3]) == sid and st[0] != b"Z":
            out.append(int(name))
    return out


def _activity(pids: list[int]) -> int:
    """CPU ticks + I/O bytes of these processes (a hung job shows no change)."""
    total = 0
    for pid in pids:
        st = _proc_stat(pid)
        if st:
            total += int(st[11]) + int(st[12])
        try:
            with open(f"/proc/{pid}/io") as f:
                for line in f:
                    if line.startswith(("rchar", "wchar")):
                        total += int(line.split()[1]) // 4096
        except OSError:
            pass
    return total


def _alive(pid: int, start: int | None) -> bool:
    st = _starttime(pid)
    return st is not None and (start is None or st == start)


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\x1b[()][0-9A-Za-z]")


def _clean_line(raw: bytes) -> str:
    s = raw.decode("utf-8", "replace")
    if "\r" in s:
        s = [p for p in s.split("\r") if p.strip()][-1:] or [""]
        s = s[0]
    return _ANSI.sub("", s).strip()[:LINE_MAX]


def downloads_dir() -> Path:
    try:
        txt = (HOME / ".config/user-dirs.dirs").read_text()
        m = re.search(r'^XDG_DOWNLOAD_DIR="([^"]+)"', txt, re.M)
        if m:
            p = Path(m.group(1).replace("$HOME", str(HOME)))
            if p.is_dir():
                return p
    except OSError:
        pass
    for n in ("Descargas", "Downloads"):
        if (HOME / n).is_dir():
            return HOME / n
    return HOME


def _expand(p: str) -> Path:
    p = os.path.expandvars(os.path.expanduser(str(p).strip().strip('"').strip("'")))
    if not os.path.isabs(p):
        p = os.path.join(str(HOME), p)
    return Path(os.path.normpath(p))


# ------------------------------------------------------------------ read-only heuristic (point 5)

_SECRET = re.compile(
    r"\.env|\.ssh\b|id_rsa|id_ed25519|id_ecdsa|credential|secret|token|passw|\.netrc|\.pgpass|keyring|shadow|"
    r"\.gnupg|cookies|login\s*\\?\s*data|web\s*\\?\s*data|\bhistory\b|_history|key[34]\.db|logins\.json|"
    r"\.password-store|\.aws\b|\.kube\b|\.docker/config|\.git-credentials|\.pypirc|\.npmrc|rclone\.conf|"
    r"hosts\.yml|/environ\b|wallet|\.local/share/aura|\.config/aura", re.I)
# Mirrors desktop.SAFE (MANOS's allow-list): nothing here that SAFE would not run on its own.
_RO_CMDS = {"ls", "pwd", "head", "tail", "grep", "rg", "which", "whereis", "ps", "df", "du", "free", "uptime",
            "uname", "whoami", "date", "echo", "wc", "file", "stat", "lsblk", "nproc", "lscpu",
            "sleep", "true", "false"}  # the last three touch nothing: for "sleep 5 && ..." in routines
_RO_SUB = {"git": {"status", "log", "diff", "show", "remote", "branch"}, "ip": {"a", "addr", "address"},
           "pactl": {"info", "list"}, "systemctl": {"--user"}, "journalctl": {"--user"}}
# Flags that run programs, write files or change state even under a read-only command.
_BAD_FLAG = re.compile(r"^(--pre(-glob)?|--ext-diff|--textconv|--output|--exec|--set|--vacuum.*|--rotate|--flush|"
                       r"--setup-keys|--config-env)(=.*)?$")


def _segment_ro(words: list[str]) -> bool:
    if not words:
        return True
    cmd, args = words[0], words[1:]
    if "/" in cmd or "=" in cmd:  # ./script, /usr/bin/x, VAR=x cmd
        return False
    if any(_BAD_FLAG.match(a) for a in args):
        return False
    if cmd in _RO_CMDS:
        if cmd == "date" and any(a in ("-s", "--set") or a.startswith("-s") for a in args):
            return False
        if cmd == "ps" and any(not a.startswith("-") and "e" in a for a in args):  # BSD "e": shows environments
            return False
        return True
    subs = _RO_SUB.get(cmd)
    if not subs or not args or args[0] not in subs:
        return False
    rest = args[1:]
    if cmd == "git":
        if args[0] == "remote":
            return rest == ["-v"]
        if args[0] == "branch":
            return all(a in ("-a", "-v", "-vv", "--list") for a in rest)
        return True
    if cmd == "ip":  # "ip a add ..." changes the network (SAFE lets it through: reported to MANOS)
        return all(a not in ("add", "del", "delete", "change", "replace", "flush", "set", "save", "restore")
                   for a in rest)
    if cmd == "pactl":
        return True
    if cmd == "systemctl":
        return rest[:1] == ["status"]
    if cmd == "journalctl":
        return rest[:1] == ["-n"] or (rest and rest[0].startswith("-n"))
    return False


def is_readonly(cmd: str) -> bool:
    """Conservative (at least as strict as desktop.SAFE): every piece must be on SAFE's list; no redirection,
    no variables, no substitution, no escapes, no secrets/history/browser profiles, no network tools, no pagers,
    no program-running flags. Pieces may be joined with |, && or ; (each one checked). Unknown = modifies."""
    if not cmd or not cmd.strip():
        return False
    if _SECRET.search(cmd):
        return False
    if re.search(r"[`$><\\\n\r]", cmd):
        return False
    if re.search(r"(^|[^|&])&($|[^&])", cmd):  # a background "&"
        return False
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return False
    seg: list[str] = []
    for tok in tokens + [";"]:
        if tok in (";", "&&", "||", "|"):
            if not _segment_ro(seg):
                return False
            seg = []
        elif set(tok) <= set(";&|"):
            return False
        else:
            seg.append(tok)
    return True


# ------------------------------------------------------------------ inotify (ctypes)

IN_MODIFY, IN_ATTRIB, IN_CLOSE_WRITE = 0x2, 0x4, 0x8
IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x40, 0x80, 0x100, 0x200
IN_DELETE_SELF, IN_MOVE_SELF, IN_IGNORED, IN_ISDIR = 0x400, 0x800, 0x8000, 0x40000000
IN_Q_OVERFLOW = 0x4000
DIR_MASK = (IN_MODIFY | IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE |
            IN_DELETE_SELF | IN_MOVE_SELF)
_EV = struct.Struct("iIII")


class Inotify:
    def __init__(self):
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")

    def add(self, path: str) -> int:
        wd = self.libc.inotify_add_watch(self.fd, os.fsencode(path), DIR_MASK)
        if wd < 0:
            raise OSError(ctypes.get_errno(), f"inotify_add_watch {path}")
        return wd

    def rm(self, wd: int) -> None:
        self.libc.inotify_rm_watch(self.fd, wd)

    def read(self) -> list[tuple[int, int, str]]:
        out = []
        while True:
            try:
                buf = os.read(self.fd, 65536)
            except BlockingIOError:
                break
            i = 0
            while i + _EV.size <= len(buf):
                wd, mask, _cookie, ln = _EV.unpack_from(buf, i)
                name = buf[i + _EV.size:i + _EV.size + ln].split(b"\0", 1)[0]
                out.append((wd, mask, os.fsdecode(name)))
                i += _EV.size + ln
            if len(buf) < 65536 - 4096:
                break
        return out


# ------------------------------------------------------------------ notifier thread (coalescing)

class _Notifier:
    """Delivers listener/callback/notifier calls off the reactor; coalesces bursts of notifier calls."""

    def __init__(self, mgr: "Manager"):
        self.mgr = mgr
        self.cv = threading.Condition()
        self.q: deque = deque()
        self.pending: dict = {}  # key -> [due, rid, kind, text, data, extra_count]
        self.last: dict = {}
        self.sent: deque = deque()
        self.batch: list = []
        self.batch_due = 0.0
        self.stop = False
        self.t = threading.Thread(target=self._run, name="rutinas-notify", daemon=True)
        self.t.start()

    def push(self, item: tuple) -> None:
        with self.cv:
            self.q.append(item)
            self.cv.notify()

    def _run(self) -> None:
        while not self.stop:
            with self.cv:
                due = [p[0] for p in self.pending.values()] + ([self.batch_due] if self.batch else [])
                wait = None if not due else max(0.0, min(due) - time.time())
                if not self.q:
                    self.cv.wait(wait)
                items = list(self.q)
                self.q.clear()
            for it in items:
                self._deliver(it)
            self._flush()

    def _call(self, fn, *args) -> None:
        if fn is None:
            return
        try:
            fn(*args)
        except Exception as exc:  # noqa: BLE001
            self.mgr.log(f"callback {getattr(fn, '__name__', fn)}: {type(exc).__name__}: {exc}")

    def _deliver(self, it: tuple) -> None:
        what, rid, kind, text, data, urgent, cb = it
        if what == "listen":
            self._call(_LISTENER, rid, kind, text, data)
            return
        if what == "cb":
            self._call(cb, kind, data)
            return
        now = time.time()
        if urgent:
            while self.sent and now - self.sent[0] > BURST[1]:
                self.sent.popleft()
            if len(self.sent) < BURST[0]:
                self.sent.append(now)
                self._send(rid, kind, text, data)
            else:
                self.batch.append((rid, kind, text, data))
                self.batch_due = self.batch_due or (self.sent[0] + BURST[1])
            return
        key = (rid, kind)
        if now - self.last.get(key, 0) >= NOTIFY_GAP and key not in self.pending:
            self.last[key] = now
            self._send(rid, kind, text, data)
        else:
            p = self.pending.get(key)
            if p:
                p[3], p[4], p[5] = text, data, p[5] + 1
            else:
                self.pending[key] = [self.last.get(key, now) + NOTIFY_GAP, rid, kind, text, data, 0]

    def _flush(self) -> None:
        now = time.time()
        for key, p in list(self.pending.items()):
            if p[0] <= now:
                del self.pending[key]
                self.last[key] = now
                text = p[3] + (f" (y {p[5]} más parecidos)" if p[5] else "")
                self._send(p[1], p[2], text, {**(p[4] or {}), "coalesced": p[5] + 1})
        if self.batch and self.batch_due <= now:
            items, self.batch, self.batch_due = self.batch, [], 0.0
            text = f"{len(items)} avisos: " + "; ".join(_short(i[2], 70) for i in items)
            self._send("*", "batch", text[:400], {"items": [{"id": i[0], "kind": i[1], "text": i[2],
                                                             **(i[3] or {})} for i in items]})

    def _send(self, rid, kind, text, data) -> None:
        self.mgr.sent_log.append((time.time(), rid, kind, text))
        self._call(_NOTIFIER, rid, kind, text, data)


# ------------------------------------------------------------------ the manager

class Manager:
    def __init__(self, base: Path | None = None):
        self.base = Path(base or os.environ.get("AURA_RUTINAS_DIR") or HOME / ".local/share/aura")
        self.jobs_dir = self.base / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.table_path = self.base / "rutinas.json"
        self.venv = self.base / "venv"
        self.npm_dir = self.base / "npm"
        self.items: dict[str, dict] = {}  # id -> job or monitor record (persisted)
        self.rt: dict[str, dict] = {}  # id -> runtime (Popen, pidfd, ring, timers, cleanups)
        self.plans: dict[str, dict] = {}
        self.cbs: dict[str, object] = {}
        self.job_hooks: dict[str, list[str]] = {}
        self.next_n = 1
        self.events: deque = deque(maxlen=500)  # fallback when store.py is missing
        self.errors: deque = deque(maxlen=100)
        self.sent_log: deque = deque(maxlen=200)
        self.sel = selectors.DefaultSelector()
        self.timers: list = []
        self.tseq = itertools.count()
        self.calls: deque = deque()
        self.lock = threading.RLock()
        self.wake_r, self.wake_w = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.sel.register(self.wake_r, selectors.EVENT_READ, self._drain_wake)
        try:
            self.ino = Inotify()
            self.sel.register(self.ino.fd, selectors.EVENT_READ, self._on_inotify)
        except OSError as exc:
            self.ino = None
            self.log(f"sin inotify: {exc}")
        self.watches: dict[str, list] = {}  # dir -> [wd, {sub_id: cb}]
        self.wd_dir: dict[int, str] = {}
        self.subseq = itertools.count()
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="rutinas-io")
        self.notify = _Notifier(self)
        self.dirty = False  # save within 2 s
        self.save_now = False  # save at once (state changes: a crash must not lose a pid)
        self.saved_at = 0.0
        self.stopping = False
        self.thread = threading.Thread(target=self._loop, name="rutinas-reactor", daemon=True)
        self._load()
        self.thread.start()
        self.call(self._startup, wait=True)

    # ---- reactor plumbing
    def log(self, msg: str) -> None:
        self.errors.append(f"{time.strftime('%H:%M:%S')} {msg}")

    def call(self, fn, *args, wait: bool = True, timeout: float = 5.0):
        """Run fn(*args) on the reactor thread (inline if already there); wait for its result."""
        if threading.current_thread() is self.thread:
            return fn(*args)
        box: dict = {}
        done = threading.Event()

        def run():
            try:
                box["r"] = fn(*args)
            except Exception as exc:  # noqa: BLE001
                box["e"] = exc
            done.set()

        self.calls.append(run)
        try:
            os.write(self.wake_w, b"x")
        except BlockingIOError:
            pass
        if not wait:
            return None
        if not done.wait(timeout):
            raise TimeoutError("rutinas: el reactor no respondió")
        if "e" in box:
            raise box["e"]
        return box.get("r")

    def _drain_wake(self) -> None:
        try:
            while os.read(self.wake_r, 4096):
                pass
        except BlockingIOError:
            pass

    def later(self, delay: float, fn, *args) -> list:
        h = [time.time() + max(0.0, delay), next(self.tseq), fn, args, False]
        heapq.heappush(self.timers, h)
        return h

    @staticmethod
    def cancel_timer(h) -> None:
        if h:
            h[4] = True

    def _loop(self) -> None:
        while not self.stopping:
            while self.timers and self.timers[0][4]:
                heapq.heappop(self.timers)
            wait = 30.0 if not self.dirty else 2.0  # wall clock re-checked every <= 30 s (suspend-safe)
            if self.timers:
                wait = min(wait, max(0.0, self.timers[0][0] - time.time()))
            if self.calls:
                wait = 0
            try:
                ready = self.sel.select(wait)
            except (OSError, ValueError) as exc:
                self.log(f"select: {exc}")
                time.sleep(0.2)
                ready = []
            for key, _mask in ready:
                self._safe(key.data)
            now = time.time()
            while self.timers and (self.timers[0][4] or self.timers[0][0] <= now):
                h = heapq.heappop(self.timers)
                if not h[4]:
                    self._safe(h[2], *h[3])
            while self.calls:
                self._safe(self.calls.popleft())
            if self.save_now or (self.dirty and time.time() - self.saved_at >= 2.0):
                self._save()

    def _safe(self, fn, *args) -> None:
        try:
            fn(*args)
        except Exception as exc:  # noqa: BLE001
            import traceback
            self.log(f"{getattr(fn, '__name__', fn)}: {type(exc).__name__}: {exc} "
                     f"{traceback.format_exc(limit=3)[-400:]}")

    def shutdown(self) -> None:
        """Stop watching (jobs keep running; a new Manager re-attaches them)."""
        self.call(self._save)
        self.stopping = True
        try:
            os.write(self.wake_w, b"x")
        except OSError:
            pass
        self.thread.join(2)
        self.notify.stop = True
        with self.notify.cv:
            self.notify.cv.notify()
        self.pool.shutdown(wait=False, cancel_futures=True)

    # ---- persistence
    def _load(self) -> None:
        try:
            data = json.loads(self.table_path.read_text())
        except (OSError, ValueError):
            return
        self.items = {i["id"]: i for i in data.get("items", [])}
        self.next_n = int(data.get("next", 1))

    def _save(self) -> None:
        self.dirty = self.save_now = False
        self.saved_at = time.time()
        ended = sorted((i for i in self.items.values() if i["state"] in ENDED), key=lambda i: i.get("ended") or 0)
        for old in ended[:-KEEP_ENDED]:
            self.items.pop(old["id"], None)
            self.rt.pop(old["id"], None)
            self.cbs.pop(old["id"], None)
            if old.get("log"):
                try:
                    os.unlink(old["log"])
                except OSError:
                    pass
        with self.lock:
            nxt = self.next_n
        items = []
        for i in self.items.values():
            row = dict(i)
            rt = self.rt.get(i["id"]) or {}
            if "ring" in rt:
                row["tail"] = list(rt["ring"])[-30:]
            items.append(row)
        tmp = self.table_path.with_suffix(".tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"next": nxt, "items": items}, f, ensure_ascii=False)
            os.replace(tmp, self.table_path)
        except OSError as exc:
            self.log(f"guardar: {exc}")

    def new_id(self, prefix: str) -> str:
        with self.lock:
            n, self.next_n = self.next_n, self.next_n + 1
            self.dirty = True
            return f"{prefix}{n}"

    # ---- events out
    def _db(self, rec: dict, state: str | None = None, text: str = "", data: dict | None = None) -> None:
        key = f"rutina:{rec['id']}"
        try:
            if _store is not None:
                if state:
                    st = "failed" if state == "timed_out" else state
                    f = {"kind": "rutina", "text": rec.get("name", "")}
                    if state in ENDED and text:
                        f["result"] = text[:300]
                    if state == "timed_out":
                        f["last"] = "timed_out"
                    _store.task_state(key, st, **f)
                else:
                    _store.event("rutina", {"id": rec["id"], **(data or {})}, text or None, task=key)
                return
        except Exception as exc:  # noqa: BLE001
            self.log(f"store: {exc}")
        self.events.append({"ts": time.time(), "id": rec["id"], "state": state, "text": text, "data": data})

    def _set_state(self, rec: dict, state: str, text: str = "", notify: bool = False, urgent: bool = True,
                   kind: str | None = None, data: dict | None = None) -> None:
        rec["state"] = state
        rec["updated"] = time.time()
        if state in ENDED and not rec.get("ended"):
            rec["ended"] = time.time()
        if text:
            rec["summary"] = text
        self.save_now = True
        self._db(rec, state, text)
        d = {"state": state, "color": SEMAFORO[state], "name": rec.get("name"), "type": rec.get("type"),
             "task": rec.get("task"), **(data or {})}
        self.notify.push(("listen", rec["id"], kind or state, text or STATE_ES[state], d, False, None))
        if notify:
            self.notify.push(("notify", rec["id"], kind or state, text, d, urgent, None))

    def _emit(self, rec: dict, kind: str, text: str, data: dict | None = None, notify: bool = True,
              urgent: bool = False) -> None:
        """A non-state event (line match, progress, stall, monitor fire)."""
        self._db(rec, None, text, {"kind": kind, **(data or {})})
        d = {"state": rec["state"], "color": SEMAFORO[rec["state"]], "name": rec.get("name"),
             "type": rec.get("type"), "task": rec.get("task"), **(data or {})}
        self.notify.push(("listen", rec["id"], kind, text, d, False, None))
        cb = self.cbs.get(rec["id"])
        if cb:
            self.notify.push(("cb", rec["id"], kind, text, {"text": text, **d}, False, cb))
        if notify:
            self.notify.push(("notify", rec["id"], kind, text, d, urgent, None))

    # ---- startup / re-attach
    def _startup(self) -> None:
        if self.ino:
            self._watch_dir(str(self.jobs_dir), self._on_jobs_dir)
        for rec in sorted(self.items.values(), key=lambda r: r.get("created", 0)):
            try:
                if rec["type"] == "job":
                    if rec["state"] == "running":
                        self._reattach(rec)
                    elif rec["state"] == "queued":
                        self.rt[rec["id"]] = {"ring": deque(rec.get("tail") or [], maxlen=RING)}
                elif rec["state"] == "waiting":
                    self._arm(rec, restart=True)
            except Exception as exc:  # noqa: BLE001
                self.log(f"restaurar {rec.get('id')}: {exc}")
        self._pump()
        self.dirty = True

    def _reattach(self, rec: dict) -> None:
        rt = self.rt[rec["id"]] = {"ring": deque(rec.get("tail") or [], maxlen=RING), "partial": b""}
        pid = rec.get("pid")
        if pid and _alive(pid, rec.get("start_ticks")):
            try:
                fd = os.pidfd_open(pid)
            except OSError:
                fd = None
            if fd is not None:
                rt["pidfd"] = fd
                self.sel.register(fd, selectors.EVENT_READ, lambda i=rec["id"]: self._on_exit(i))
                rec["reattached"] = rec.get("reattached", 0) + 1
                self._arm_job_timers(rec)
                self._job_read(rec)
                self._emit(rec, "reattached", f"Retomé la rutina «{_short(rec['name'])}» ({rec['id']}), sigue en "
                                              "curso.", notify=False)
                return
        self._job_read(rec, final=True)
        rc = self._rc_file(rec)
        self._finish(rec, rc, orphan=True)

    # ---- inotify plumbing
    def _watch_dir(self, d: str, cb) -> int | None:
        if not self.ino:
            return None
        sub = next(self.subseq)
        if d not in self.watches:
            wd = self.ino.add(d)
            self.watches[d] = [wd, {}]
            self.wd_dir[wd] = d
        self.watches[d][1][sub] = cb
        return sub

    def _unwatch_dir(self, d: str, sub) -> None:
        w = self.watches.get(d)
        if not w:
            return
        w[1].pop(sub, None)
        if not w[1]:
            self.watches.pop(d, None)
            self.wd_dir.pop(w[0], None)
            try:
                self.ino.rm(w[0])
            except Exception:  # noqa: BLE001
                pass

    def _on_inotify(self) -> None:
        evs = self.ino.read()
        seen_jobs: set = set()
        for wd, mask, name in evs:
            if mask & IN_Q_OVERFLOW:
                for rec in self.items.values():
                    if rec["type"] == "job" and rec["state"] == "running":
                        self._job_read(rec)
                continue
            d = self.wd_dir.get(wd)
            if d is None:
                continue
            if d == str(self.jobs_dir):  # job output: read each log once per batch
                if name.endswith(".log") and mask & IN_MODIFY:
                    seen_jobs.add(name[:-4])
                continue
            for cb in list(self.watches.get(d, [0, {}])[1].values()):
                self._safe(cb, mask, name)
            if mask & IN_IGNORED:
                w = self.watches.pop(d, None)
                self.wd_dir.pop(wd, None)
                if w:
                    for cb in list(w[1].values()):
                        self._safe(cb, IN_IGNORED, "")
        for jid in seen_jobs:
            rec = self.items.get(jid)
            if rec and rec["state"] == "running":
                self._job_read(rec)

    def _on_jobs_dir(self, mask, name) -> None:  # handled inline in _on_inotify
        pass

    # ================================================================== JOBS
    def start(self, cmd: str | None = None, argv: list[str] | None = None, name: str | None = None,
              cwd: str | None = None, timeout: float | None = DEFAULT_TIMEOUT, notify: str = "end",
              pattern: str | None = None, env: dict | None = None, category: str | None = None,
              idle: float | None = DEFAULT_IDLE, idle_kill: float | None = None, task: str | None = None,
              kind: str = "cmd", prefix: str = "r", keep_children: bool = False, proto: bool = False,
              extra: dict | None = None) -> str:
        """Start a background job; returns its id. notify: end | fail | each_line_match | none."""
        if not cmd and not argv:
            raise ValueError("falta el comando")
        if argv is None:
            argv = ["bash", "-c", cmd]
        if pattern and notify == "end":
            notify = "each_line_match"
        if pattern:
            re.compile(pattern)
        timeout = min(float(timeout or MAX_TIMEOUT), MAX_TIMEOUT)
        rid = self.new_id(prefix)
        rec = {"id": rid, "type": "job", "kind": kind, "name": name or _short(cmd or shlex.join(argv), 50),
               "cmd": cmd or shlex.join(argv), "argv": argv, "cwd": str(_expand(cwd)) if cwd else str(HOME),
               "timeout": timeout, "notify": notify, "pattern": pattern, "env": env or {},
               "category": category or (("command_readonly" if is_readonly(cmd) else "command_modify") if cmd
                                        else "command_modify"),
               "idle": idle, "idle_kill": idle_kill, "task": task, "state": "queued", "created": time.time(),
               "keep_children": keep_children, "proto": proto, "bytes": 0, "offset": 0, "matches": 0,
               **(extra or {})}

        def add():
            self.items[rid] = rec
            self.rt[rid] = {"ring": deque(maxlen=RING), "partial": b""}
            self._set_state(rec, "queued", f"«{rec['name']}» en cola")
            self._pump()
        self.call(add)
        return rid

    def adopt(self, p: subprocess.Popen, cmd: str, log: str, rc_path: str, cwd: str, started: float,
              timeout: float = MAX_TIMEOUT, task: str | None = None) -> str:
        """A command already running (desktop.comando) goes on in the background as a job, as it is: nothing is
        started again. It survives a restart of Artemis and tells how it ended, like any routine."""
        rid = self.new_id("c")
        rec = {"id": rid, "type": "job", "kind": "fondo", "name": _short(" ".join(cmd.split()), 50), "cmd": cmd,
               "argv": ["bash", "-lc", cmd], "cwd": cwd, "timeout": min(float(timeout), MAX_TIMEOUT), "notify": "end",
               "pattern": None, "env": {}, "category": "command_modify", "idle": DEFAULT_IDLE, "idle_kill": None,
               "task": task, "state": "running", "created": started, "started": started, "last_out": time.time(),
               "keep_children": True, "proto": False, "bytes": 0, "offset": 0, "matches": 0, "log": log,
               "rc_path": rc_path, "pid": p.pid, "start_ticks": _starttime(p.pid)}

        try:  # the folder the reactor listens to, with its id: every new line is read as it comes
            os.rename(log, self.jobs_dir / f"{rid}.log")
            rec["log"] = str(self.jobs_dir / f"{rid}.log")
        except OSError:
            pass

        def add():
            self.items[rid] = rec
            rt = self.rt[rid] = {"ring": deque(maxlen=RING), "partial": b"", "popen": p, "act": None}
            self._set_state(rec, "running", f"«{rec['name']}» sigue en segundo plano")
            self._job_read(rec)
            self._arm_job_timers(rec)
            try:
                rt["pidfd"] = os.pidfd_open(p.pid)
                self.sel.register(rt["pidfd"], selectors.EVENT_READ, lambda: self._on_exit(rid))
            except OSError:  # it ended this very moment, or a very old kernel
                rt["poll"] = True
                self._poll_exit(rid)
        self.call(add)
        return rid

    def _pump(self) -> None:
        running = sum(1 for r in self.items.values() if r["type"] == "job" and r["state"] == "running" and r["kind"] != "fondo")
        for rec in sorted((r for r in self.items.values() if r["type"] == "job" and r["state"] == "queued"),
                          key=lambda r: r["created"]):
            if running >= MAX_RUNNING:
                break
            self._spawn(rec)
            running += 1

    def _env(self, extra: dict) -> dict:
        env = {k: v for k, v in os.environ.items()
               if not re.search(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", k, re.I)}
        env.update({"DEBIAN_FRONTEND": "noninteractive", "PIP_NO_INPUT": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                    "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes", "PYTHONUNBUFFERED": "1",
                    "NPM_CONFIG_YES": "true", "CI": "1", "TERM": "dumb", "NO_COLOR": "1", "PAGER": "cat",
                    "SYSTEMD_PAGER": "", "GIT_PAGER": "cat"})
        env.pop("SUDO_ASKPASS", None)
        env.update({str(k): str(v) for k, v in (extra or {}).items()})
        return env

    def _spawn(self, rec: dict) -> None:
        rid = rec["id"]
        rt = self.rt.setdefault(rid, {"ring": deque(maxlen=RING), "partial": b""})
        rt["partial"] = b""
        logp = self.jobs_dir / f"{rid}.log"
        rcp = self.jobs_dir / f"{rid}.rc"
        rcp.unlink(missing_ok=True)
        rec.update(log=str(logp), rc_path=str(rcp), offset=0, bytes=0)
        cwd = rec["cwd"]
        if not os.path.isdir(cwd):
            self._finish(rec, None, error=f"no existe la carpeta {cwd}")
            return
        wrapped = ["nice", "-n", "10"]
        if shutil.which("timeout"):
            wrapped += ["timeout", "-k", "5", f"{int(rec['timeout'])}s"]
        wrapped += ["sh", "-c", '"$@"; rc=$?; echo $rc > "$0"; exit $rc', str(rcp), *rec["argv"]]
        fd = os.open(logp, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_TRUNC, 0o600)
        try:
            p = subprocess.Popen(wrapped, stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.STDOUT, cwd=cwd,
                                 env=self._env(rec.get("env")), start_new_session=True, close_fds=True)
            prioridad.suelta(p.pid)
        except OSError as exc:
            os.close(fd)
            self._finish(rec, None, error=f"no se pudo lanzar: {exc}")
            return
        os.close(fd)
        rt["popen"] = p
        try:
            rt["pidfd"] = os.pidfd_open(p.pid)
            self.sel.register(rt["pidfd"], selectors.EVENT_READ, lambda: self._on_exit(rid))
        except OSError as exc:  # very old kernel: poll every second instead
            self.log(f"pidfd: {exc}")
            rt["poll"] = True
            self._poll_exit(rid)
        rec.update(pid=p.pid, start_ticks=_starttime(p.pid), started=time.time(), last_out=time.time())
        rt["act"] = None
        self._set_state(rec, "running", f"«{rec['name']}» en curso")
        self._arm_job_timers(rec)

    def _poll_exit(self, rid: str) -> None:
        rec = self.items.get(rid)
        rt = self.rt.get(rid) or {}
        if not rec or rec["state"] != "running":
            return
        p = rt.get("popen")
        if p is not None and p.poll() is not None:
            self._on_exit(rid)
        else:
            rt["poll_t"] = self.later(1.0, self._poll_exit, rid)

    def _arm_job_timers(self, rec: dict) -> None:
        rt = self.rt[rec["id"]]
        left = rec["started"] + rec["timeout"] + 8 - time.time()  # `timeout` acts first; this is the backstop
        rt["deadline"] = self.later(max(0.5, left), self._on_deadline, rec["id"])
        if rec.get("idle"):
            rt["idle_t"] = self.later(max(2.0, min(rec["idle"] / 2, 60)), self._idle_check, rec["id"])

    def _on_deadline(self, rid: str) -> None:
        rec = self.items.get(rid)
        if rec and rec["state"] == "running":
            rec["timeout_hit"] = True
            self._kill(rec)

    def _idle_check(self, rid: str) -> None:
        rec = self.items.get(rid)
        if not rec or rec["state"] != "running":
            return
        rt = self.rt[rid]
        idle = rec["idle"]
        rt["idle_t"] = self.later(max(2.0, min(idle / 2, 60)), self._idle_check, rid)
        self._job_read(rec)
        now = time.time()
        quiet = now - rec.get("last_out", rec["started"])
        if quiet < idle:
            rt["act"] = None
            return
        act = _activity(session_pids(rec["pid"]) or [rec["pid"]])
        prev, rt["act"] = rt.get("act"), act
        if prev is None or act != prev:  # first sample, or working silently (CPU or disk/network I/O moved)
            if rec.get("stalled"):
                rec["stalled_at"] = now  # postpone the kill
            return
        if not rec.get("stalled"):
            rec["stalled"] = True
            rec["stalled_at"] = now
            self._emit(rec, "stalled", f"La rutina «{_short(rec['name'])}» ({rid}) lleva {_dur(quiet)} sin salida "
                                       "ni actividad: posible cuelgue." +
                       (f" La paro en {_dur(rec['idle_kill'])} si sigue así." if rec.get("idle_kill") else ""),
                       {"quiet": round(quiet)}, notify=rec["notify"] != "none", urgent=True)
        elif rec.get("idle_kill") and now - rec["stalled_at"] >= rec["idle_kill"]:
            rec["idle_killed"] = True
            self._kill(rec)

    def _job_read(self, rec: dict, final: bool = False) -> None:
        rid = rec["id"]
        rt = self.rt.setdefault(rid, {"ring": deque(maxlen=RING), "partial": b""})
        path = rec.get("log")
        if not path:
            return
        try:
            size = os.path.getsize(path)
        except OSError:
            return
        off = rec.get("offset", 0)
        if size < off:  # truncated
            off = 0
        if size - off > LOG_SKIP:
            skipped = size - 65536 - off
            off = size - 65536
            rt["partial"] = b""
            rt["ring"].append(f"[… {skipped // 1024} KB de salida omitidos …]")
        data = b""
        if size > off:
            with open(path, "rb") as f:
                f.seek(off)
                data = f.read(size - off)
        rec["offset"] = off + len(data)
        rec["bytes"] = rec.get("bytes", 0) + len(data)
        buf = rt.get("partial", b"") + data
        lines = buf.split(b"\n")
        rt["partial"] = lines.pop()
        if final and rt["partial"]:
            lines.append(rt["partial"])
            rt["partial"] = b""
        elif len(rt["partial"]) > 8192:
            lines.append(rt["partial"])
            rt["partial"] = b""
        for raw in lines:
            self._job_line(rec, raw)
        if data:
            rec["last_out"] = time.time()
            rt["act"] = None
            if rec.get("stalled"):
                rec["stalled"] = False
                self._emit(rec, "resumed", f"«{_short(rec['name'])}» ({rid}) vuelve a dar señales.", notify=False)
        if rec.get("offset", 0) > LOG_MAX and rec["state"] == "running":
            try:
                os.truncate(path, 0)
                rec["offset"] = 0
                rec["truncated"] = True
            except OSError:
                pass

    def _job_line(self, rec: dict, raw: bytes) -> None:
        line = _clean_line(raw)
        if not line:
            return
        if rec.get("proto") and line.startswith("@@"):
            try:
                ev = json.loads(line[2:])
            except ValueError:
                ev = None
            if isinstance(ev, dict):
                self._job_proto(rec, ev)
                return
        self.rt[rec["id"]]["ring"].append(line)
        pat = rec.get("pattern")
        if pat and re.search(pat, line, re.I):
            rec["matches"] = rec.get("matches", 0) + 1
            rec["last_match"] = line
            self._emit(rec, "match", f"«{_short(rec['name'], 30)}» ({rec['id']}): {_short(line, 160)}",
                       {"line": line}, notify=rec["notify"] == "each_line_match")

    def _job_proto(self, rec: dict, ev: dict) -> None:
        if "progress" in ev:
            rec["progress"] = int(ev["progress"])
            if ev.get("total"):
                rec["total"] = ev["total"]
            if rec["progress"] < 100:
                what = "descarga" if rec["kind"] == "download" else "instalación"
                self._emit(rec, "progress", f"La {what} «{_short(rec['name'], 40)}» ({rec['id']}) va al "
                                            f"{rec['progress']}%.", {"progress": rec["progress"]},
                           notify=rec["notify"] == "progress")  # UI/semáforo only by default: no LLM cost
        if "done" in ev:
            rec["result_path"] = ev["done"]
            rec["result_bytes"] = ev.get("bytes")
        if "installed" in ev:
            rec["result_path"] = ev["installed"]
        if "error" in ev:
            rec["error"] = str(ev["error"])[:200]

    def _on_exit(self, rid: str) -> None:
        rec = self.items.get(rid)
        rt = self.rt.get(rid) or {}
        fd = rt.pop("pidfd", None)
        if fd is not None:
            try:
                self.sel.unregister(fd)
            except (KeyError, ValueError):
                pass
            os.close(fd)
        rc = None
        p = rt.get("popen")
        if p is not None:
            try:
                rc = p.wait(timeout=2)  # reaps: no zombie
            except subprocess.TimeoutExpired:
                self.later(0.5, self._on_exit, rid)
                return
        else:
            try:  # re-attached: not our child (normally), but reap if it is
                _pid, status = os.waitpid(rec["pid"], os.WNOHANG)
                if _pid:
                    rc = os.waitstatus_to_exitcode(status)
            except (ChildProcessError, OSError):
                pass
            if rc is None:
                rc = self._rc_file(rec)
        if rec and rec["state"] == "running":
            self._job_read(rec, final=True)
            self._finish(rec, rc)

    def _rc_file(self, rec: dict) -> int | None:
        try:
            return int(Path(rec.get("rc_path") or "").read_text().strip())
        except (OSError, ValueError):
            return None

    def _kill(self, rec: dict, sig_first=signal.SIGTERM) -> None:
        pid = rec.get("pid")
        if not pid or not _alive(pid, rec.get("start_ticks")) and not session_pids(pid):
            return
        self._signal_session(pid, sig_first, rec.get("start_ticks"))
        self.later(KILL_GRACE, self._kill_hard, rec["id"], pid, rec.get("start_ticks"))

    def _signal_session(self, sid: int, sig, start: int | None) -> int:
        n = 0
        if _alive(sid, start):
            try:
                os.killpg(sid, sig)
                n += 1
            except OSError:
                pass
        for pid in session_pids(sid):
            try:
                if sig in (signal.SIGTERM,):
                    os.kill(pid, signal.SIGCONT)
                os.kill(pid, sig)
                n += 1
            except OSError:
                pass
        return n

    def _kill_hard(self, rid: str, sid: int, start: int | None) -> None:
        self._signal_session(sid, signal.SIGKILL, start)
        rec = self.items.get(rid)
        if rec and rec["state"] == "running" and self.rt.get(rid, {}).get("popen") is None \
                and not _alive(sid, start):
            self._on_exit(rid)  # re-attached job whose pidfd went missing

    def _finish(self, rec: dict, rc: int | None, error: str | None = None, orphan: bool = False) -> None:
        rid = rec["id"]
        rt = self.rt.setdefault(rid, {"ring": deque(maxlen=RING)})
        for k in ("deadline", "idle_t", "poll_t"):
            self.cancel_timer(rt.pop(k, None))
        elapsed = time.time() - (rec.get("started") or time.time())
        rec["rc"] = rc
        name = _short(rec["name"])
        last = next((ln for ln in reversed(rt["ring"]) if not ln.startswith("[…")), "")
        if error:
            state, text = "failed", textos.t("rt_no_start", name=name, id=rid, why=error)
        elif rec.get("cancel_req"):
            state, text = "cancelled", textos.t("rt_cancelled", name=name, id=rid, time=_dur(elapsed))
        elif rec.get("idle_killed"):
            state = "timed_out"
            text = textos.t("rt_hung", name=name, id=rid, time=_dur(elapsed))
        elif rec.get("timeout_hit") or (rc in (124, 137, -9) and elapsed >= rec["timeout"] - 2):
            state = "timed_out"
            text = textos.t("rt_timeout", name=name, id=rid, time=_dur(rec["timeout"]))
        elif rc == 0:
            state = "done"
            if rec["kind"] == "download" and rec.get("result_path"):
                what = rec["result_path"] + (f" ({_human(rec['result_bytes'])})" if rec.get("result_bytes") else "")
                text = textos.t("rt_download_ok", name=name, id=rid, what=what)
            elif rec["kind"] == "install":
                text = textos.t("rt_install_ok", name=name, id=rid) + \
                       (f": {rec['result_path']}." if rec.get("result_path") else ".")
            else:
                text = textos.t("rt_ok", name=name, id=rid, time=_dur(elapsed)) + \
                       (textos.t("rt_last_line", line=_short(last, 120)) if last else "")
        elif rc is None and elapsed >= rec["timeout"] - 2:  # killed by `timeout` while Artemis was away
            state = "timed_out"
            text = textos.t("rt_timeout_away", name=name, id=rid, time=_dur(rec["timeout"]))
        elif rc is None:  # no exit code and no rc file: the wrapper was killed (signal) or Artemis missed it
            state = "failed"
            text = textos.t("rt_orphan" if orphan else "rt_no_code", name=name, id=rid) + \
                (textos.t("rt_last_line", line=_short(last, 120)) if last else "")
        else:
            state = "failed"
            why = rec.get("error") or last
            if rec.get("category") == "install_system" and rc in (126, 127) and "pkexec" in rec.get("cmd", ""):
                why = "no se autorizó (ventana de contraseña cancelada o sin permiso)"
            text = textos.t("rt_failed", name=name, id=rid, rc=rc, time=_dur(elapsed)) + \
                   (f": {_short(why, 160)}" if why else ".")
            if rec["kind"] == "download":
                text = textos.t("rt_download_failed", name=name, id=rid, why=_short(why or f"código {rc}", 160))
        if rec["kind"] == "fondo":
            for a, b in (("La rutina", "El comando"), ("la rutina", "el comando"), ("y la paré", "y lo paré"),
                         ("colgada", "colgado"), ("¿la mataron?", "¿lo mataron?")):
                text = text.replace(a, b)
        if not rec.get("keep_children") and rec.get("pid"):
            sid = rec["pid"]
            left = [p for p in session_pids(sid) if p != sid]
            if left:
                rec["children_killed"] = len(left)
                for p in left:
                    try:
                        os.kill(p, signal.SIGTERM)
                    except OSError:
                        pass
                self.later(KILL_GRACE, self._signal_session, sid, signal.SIGKILL, -1)
        # keep the log only if it is large (the ring buffer and the summary are in the table / store)
        if rec.get("log") and rec.get("bytes", 0) < LOG_KEEP and not rec.get("truncated"):
            try:
                os.unlink(rec["log"])
            except OSError:
                pass
            rec["log"] = None
        if rec.get("rc_path"):
            try:
                os.unlink(rec["rc_path"])
            except OSError:
                pass
        rt.pop("popen", None)
        rec["tail"] = list(rt["ring"])[-30:]
        want = rec.get("notify", "end")
        notify = (want in ("end", "each_line_match", "progress") or (want == "fail" and state != "done")) \
            and state != "cancelled"  # the cancel reply already said it: UI/listener only
        self._set_state(rec, state, text, notify=notify, data={"rc": rc, "secs": round(elapsed, 2),
                                                              "path": rec.get("result_path")})
        for mid in self.job_hooks.pop(rid, []):
            m = self.items.get(mid)
            if m and m["state"] == "waiting":
                self._fire(m, f"Aviso «{_short(m['name'])}»: {text}", {"job": rid, "job_state": state})
        self._pump()

    def cancel(self, rid: str) -> str:
        """Cancel a job or a monitor (or 'todas'). Returns a short Spanish text."""
        def do():
            ids = [rid]
            if rid in ("todas", "todo", "all", "*"):
                ids = [i for i, r in self.items.items() if r["state"] not in ENDED]
            out = []
            for i in ids:
                rec = self.items.get(i) or self._find(i)
                if not rec:
                    out.append(f"No encuentro la rutina {i}.")
                    continue
                if rec["state"] in ENDED:
                    out.append(f"{rec['id']} ya estaba {STATE_ES[rec['state']]}.")
                    continue
                if rec["type"] == "job":
                    rec["cancel_req"] = True
                    if rec["state"] == "queued":
                        self._finish(rec, None)
                    else:
                        self._kill(rec)
                    out.append(f"Cancelo {rec['id']} «{_short(rec['name'])}».")
                else:
                    self._disarm(rec)
                    self._set_state(rec, "cancelled", f"Quité la vigilancia «{_short(rec['name'])}» ({rec['id']}).")
                    out.append(f"Quité {rec['id']} «{_short(rec['name'])}».")
            return " ".join(out) or "No había rutinas activas."
        return self.call(do)

    def _find(self, key: str) -> dict | None:
        key = (key or "").strip().lower()
        if not key:
            return None
        if key in self.items:
            return self.items[key]
        cands = [r for r in self.items.values() if key in r.get("name", "").lower()]
        live = [r for r in cands if r["state"] not in ENDED]
        pick = live or cands
        return max(pick, key=lambda r: r.get("created", 0)) if pick else None

    # ================================================================== MONITORS
    def watch(self, kind: str, spec: dict, name: str | None = None, repeat: bool = False,
              lifetime: float | None = None, task: str | None = None, notify: bool = True,
              on_event=None) -> str:
        """Arm a monitor. kind: timer, job, pid, proc, file, log, url, downloads, window, threshold."""
        lifetime = min(float(lifetime or MONITOR_LIFE), MAX_LIFE)
        rid = self.new_id("v")
        rec = {"id": rid, "type": "monitor", "kind": kind, "spec": dict(spec), "name": name or kind,
               "repeat": bool(repeat), "notify": notify, "task": task, "state": "waiting", "created": time.time(),
               "expires": time.time() + lifetime, "fired": 0}

        def add():
            live = sum(1 for r in self.items.values() if r["type"] == "monitor" and r["state"] == "waiting")
            if live >= MAX_MONITORS:
                raise RuntimeError(f"ya hay {live} vigilancias activas (máx. {MAX_MONITORS})")
            self.items[rid] = rec
            if on_event:
                self.cbs[rid] = on_event
            self._set_state(rec, "waiting", f"Vigilando: {rec['name']}")
            self._arm(rec)
        self.call(add)
        return rid

    def _arm(self, rec: dict, restart: bool = False) -> None:
        rid = rec["id"]
        mrt = self.rt[rid] = {"cleanup": []}
        left = rec["expires"] - time.time()
        if left <= 0:
            self._expire(rid)
            return
        mrt["cleanup"].append(lambda h=self.later(left, self._expire, rid): self.cancel_timer(h))
        getattr(self, f"_arm_{rec['kind']}")(rec, mrt, restart)

    def _disarm(self, rec: dict) -> None:
        mrt = self.rt.pop(rec["id"], None) or {}
        for fn in mrt.get("cleanup", []):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                self.log(f"disarm {rec['id']}: {exc}")

    def _expire(self, rid: str) -> None:
        rec = self.items.get(rid)
        if not rec or rec["state"] != "waiting":
            return
        self._disarm(rec)
        if rec["fired"]:
            self._set_state(rec, "done", f"La vigilancia «{_short(rec['name'])}» ({rid}) llegó a su vida máxima "
                                         f"tras {rec['fired']} avisos.", notify=False)
        else:
            self._set_state(rec, "timed_out", f"La vigilancia «{_short(rec['name'])}» ({rid}) caducó sin novedades "
                                              f"tras {_dur(time.time() - rec['created'])}.", notify=rec["notify"],
                            urgent=False)

    def _fire(self, rec: dict, text: str, data: dict | None = None, final: bool | None = None) -> None:
        if rec["state"] != "waiting":
            return
        rec["fired"] += 1
        rec["last"] = text
        rec["last_ts"] = time.time()
        self.dirty = True
        run = rec["spec"].get("run")
        if run:
            try:
                jid = self.start(cmd=run, name=rec["name"], task=rec.get("task"),
                                 timeout=rec["spec"].get("timeout") or DEFAULT_TIMEOUT,
                                 notify=rec["spec"].get("notify") or "end",
                                 category=rec["spec"].get("category"))
                text = f"{text} Lancé {jid}."
                data = {**(data or {}), "job": jid}
            except Exception as exc:  # noqa: BLE001
                text = f"{text} No pude lanzar el comando: {exc}"
        done = (not rec["repeat"]) if final is None else final
        if done:
            self._disarm(rec)
            self._set_state(rec, "done", text, notify=rec["notify"] and not run, kind="fired",
                            data={"fired": rec["fired"], **(data or {})})
            cb = self.cbs.pop(rec["id"], None)
            if cb:
                self.notify.push(("cb", rec["id"], "fired", text, {"text": text, **(data or {})}, False, cb))
        else:
            self._emit(rec, "fired", text, {"fired": rec["fired"], **(data or {})},
                       notify=rec["notify"] and not run, urgent=False)

    # ---- timer
    def _arm_timer(self, rec, mrt, restart) -> None:
        sp = rec["spec"]
        now = time.time()
        at = sp["at"]
        if sp.get("every"):
            if at < now - 1:
                missed = int((now - at) // sp["every"]) + 1
                at += missed * sp["every"]
                sp["at"] = at
        elif at < now and restart:  # came due while Artemis was closed
            mrt["timer"] = self.later(0.5, self._timer_fire, rec["id"], True)
            mrt["cleanup"].append(lambda: self.cancel_timer(mrt.get("timer")))
            return
        mrt["timer"] = self.later(max(0.0, at - now), self._timer_fire, rec["id"], False)
        mrt["cleanup"].append(lambda: self.cancel_timer(mrt.get("timer")))

    def _timer_fire(self, rid: str, late: bool) -> None:
        rec = self.items.get(rid)
        if not rec or rec["state"] != "waiting":
            return
        sp = rec["spec"]
        text = sp.get("text") or f"Recordatorio: {rec['name']}"
        if late:
            text += " (con retraso: yo estaba cerrada)"
        if sp.get("every"):
            sp["at"] = sp["at"] + sp["every"]
            while sp["at"] <= time.time():
                sp["at"] += sp["every"]
            mrt = self.rt.get(rid)
            if mrt is not None:
                mrt["timer"] = self.later(sp["at"] - time.time(), self._timer_fire, rid, False)
            self._fire(rec, text, {"next": sp["at"]}, final=False)
        else:
            self._fire(rec, text, final=True)

    # ---- job end
    def _arm_job(self, rec, mrt, restart) -> None:
        jid = rec["spec"]["job"]
        job = self.items.get(jid)
        if not job:
            self._fire(rec, f"No existe la rutina {jid}.", final=True)
            return
        if job["state"] in ENDED:
            self._fire(rec, f"La rutina {jid} ya había terminado: {job.get('summary') or STATE_ES[job['state']]}",
                       {"job": jid, "job_state": job["state"]})
            return
        self.job_hooks.setdefault(jid, []).append(rec["id"])
        mrt["cleanup"].append(lambda: self.job_hooks.get(jid, []) and rec["id"] in self.job_hooks[jid]
                              and self.job_hooks[jid].remove(rec["id"]))

    # ---- process by pid / name
    def _arm_proc(self, rec, mrt, restart) -> None:
        sp = rec["spec"]
        if not sp.get("pids"):
            sp["pids"] = [[p, _starttime(p)] for p in find_pids(sp["name"])]
        self._arm_pid(rec, mrt, restart)

    def _arm_pid(self, rec, mrt, restart) -> None:
        sp = rec["spec"]
        live = [(p, s) for p, s in sp.get("pids", []) if _alive(p, s)]
        label = sp.get("name") or ", ".join(str(p) for p, _ in sp.get("pids", []))
        if not live:
            self._fire(rec, f"«{label}» ya no estaba corriendo.", {"pids": [p for p, _ in sp.get("pids", [])]},
                       final=True)
            return
        mrt["left"] = set()
        for pid, _s in live:
            try:
                fd = os.pidfd_open(pid)
            except OSError:
                continue
            mrt["left"].add(fd)

            def gone(fd=fd, rid=rec["id"]):
                m = self.rt.get(rid)
                try:
                    self.sel.unregister(fd)
                except (KeyError, ValueError):
                    pass
                os.close(fd)
                if m is None:
                    return
                m["left"].discard(fd)
                r = self.items.get(rid)
                if r and not m["left"]:
                    self._fire(r, f"«{label}» terminó.", {"pids": [p for p, _ in sp["pids"]]}, final=True)
            self.sel.register(fd, selectors.EVENT_READ, gone)

            def clean(fd=fd, m=mrt):
                if fd in m["left"]:
                    m["left"].discard(fd)
                    try:
                        self.sel.unregister(fd)
                    except (KeyError, ValueError):
                        pass
                    os.close(fd)
            mrt["cleanup"].append(clean)
        if not mrt["left"]:
            self._fire(rec, f"«{label}» ya no estaba corriendo.", final=True)

    # ---- files and folders
    def _arm_file(self, rec, mrt, restart) -> None:
        sp = rec["spec"]
        target = Path(sp["path"])
        when = sp.get("when", "aparece")
        is_dir_watch = sp.get("dir", False)
        watch_dir = str(target if is_dir_watch else target.parent)
        if when == "aparece" and not is_dir_watch and target.exists() and not restart:
            self._fire(rec, f"«{target.name}» ya existe.", {"path": str(target)}, final=True)
            return
        if when == "desaparece" and not target.exists():
            self._fire(rec, f"«{target.name}» no existe (ya no está).", {"path": str(target)}, final=True)
            return
        if self.ino is None or not os.path.isdir(watch_dir):
            self._arm_file_poll(rec, mrt)
            return
        mrt["names"] = []

        def on(mask, name):
            if mask & IN_IGNORED:  # the folder went away: fall back to polling
                self._arm_file_poll(rec, mrt)
                return
            if not is_dir_watch and name != target.name:
                return
            if mask & (IN_DELETE_SELF | IN_MOVE_SELF):
                return
            if when == "aparece":
                hit = mask & (IN_CLOSE_WRITE | IN_MOVED_TO) or (mask & IN_CREATE and mask & IN_ISDIR)
                if is_dir_watch and hit and _temp_or_placeholder(target / name):
                    hit = False
            elif when == "desaparece":
                hit = mask & (IN_DELETE | IN_MOVED_FROM)
            else:
                hit = mask & (IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE | IN_DELETE | IN_MOVED_FROM | IN_MODIFY)
            if not hit:
                return
            if name not in mrt["names"]:
                mrt["names"].append(name)
            if not mrt.get("deb"):
                mrt["deb"] = self.later(0.2, flush)

        def flush():
            mrt["deb"] = None
            names, mrt["names"] = mrt["names"], []
            r = self.items.get(rec["id"])
            if not r or not names:
                return
            what = {"aparece": "apareció", "desaparece": "desapareció"}.get(when, "cambió")
            shown = ", ".join(_short(n, 50) for n in names[:3]) + (f" y {len(names) - 3} más" if len(names) > 3
                                                                   else "")
            where = f" en {target.name}" if is_dir_watch else ""
            self._fire(r, f"Aviso «{_short(r['name'])}»: {shown} {what}{where}.",
                       {"path": str(target), "names": names})
        sub = self._watch_dir(watch_dir, on)
        mrt["cleanup"].append(lambda: self._unwatch_dir(watch_dir, sub))
        mrt["cleanup"].append(lambda: self.cancel_timer(mrt.get("deb")))

    def _arm_file_poll(self, rec, mrt) -> None:
        sp = rec["spec"]
        target = Path(sp["path"])
        when = sp.get("when", "aparece")

        def snap():
            try:
                st = target.stat()
                return (True, st.st_mtime_ns, st.st_size)
            except OSError:
                return (False, 0, 0)
        mrt["snap"] = snap()

        def tick():
            r = self.items.get(rec["id"])
            if not r or r["state"] != "waiting":
                return
            now = snap()
            old, mrt["snap"] = mrt["snap"], now
            hit = ((when == "aparece" and now[0] and not old[0]) or (when == "desaparece" and old[0] and not now[0])
                   or (when == "cambia" and now != old))
            if hit:
                self._fire(r, f"Aviso «{_short(r['name'])}»: {target.name} "
                              f"{ {'aparece': 'apareció', 'desaparece': 'desapareció'}.get(when, 'cambió') }.",
                           {"path": str(target)})
            if r["state"] == "waiting":
                mrt["poll"] = self.later(5.0, tick)
        mrt["poll"] = self.later(5.0, tick)
        mrt["cleanup"].append(lambda: self.cancel_timer(mrt.get("poll")))

    # ---- log lines (tail -F)
    def _arm_log(self, rec, mrt, restart) -> None:
        sp = rec["spec"]
        path = Path(sp["path"])
        rx = re.compile(sp.get("regex") or r"error|fail|fallo|exception|traceback", re.I)
        if "offset" not in sp:
            try:
                sp["offset"] = path.stat().st_size
            except OSError:
                sp["offset"] = 0
        mrt["partial"] = b""

        def read():
            r = self.items.get(rec["id"])
            if not r or r["state"] != "waiting":
                return
            try:
                size = path.stat().st_size
            except OSError:
                return
            if size < sp["offset"]:  # truncated / rotated in place
                sp["offset"] = 0
                mrt["partial"] = b""
            if size - sp["offset"] > LOG_SKIP:
                sp["offset"] = size - 65536
            if size == sp["offset"]:
                return
            with open(path, "rb") as f:
                f.seek(sp["offset"])
                data = f.read(size - sp["offset"])
            sp["offset"] += len(data)
            self.dirty = True
            lines = (mrt["partial"] + data).split(b"\n")
            mrt["partial"] = lines.pop()[-8192:]
            for raw in lines:
                line = _clean_line(raw)
                if line and rx.search(line):
                    self._fire(r, f"«{_short(r['name'], 30)}»: {_short(line, 160)}", {"line": line, "path": str(path)})
                    if r["state"] != "waiting":
                        return

        def on(mask, name):
            if name != path.name:
                return
            if mask & (IN_CREATE | IN_MOVED_TO):  # rotated: a new file with the same name
                sp["offset"] = 0
                mrt["partial"] = b""
            if mask & (IN_MODIFY | IN_CLOSE_WRITE | IN_CREATE | IN_MOVED_TO):
                read()
        if self.ino is None or not path.parent.is_dir():
            def tick():
                read()
                r = self.items.get(rec["id"])
                if r and r["state"] == "waiting":
                    mrt["poll"] = self.later(2.0, tick)
            mrt["poll"] = self.later(2.0, tick)
            mrt["cleanup"].append(lambda: self.cancel_timer(mrt.get("poll")))
            return
        sub = self._watch_dir(str(path.parent), on)
        mrt["cleanup"].append(lambda: self._unwatch_dir(str(path.parent), sub))
        if restart:
            read()  # lines written while Artemis was closed

    # ---- URL reachable / status change (low frequency, backoff, off-reactor HTTP)
    def _arm_url(self, rec, mrt, restart) -> None:
        sp = rec["spec"]
        mrt["interval"] = float(sp.get("interval") or URL_BASE)

        def check():
            r = self.items.get(rec["id"])
            if not r or r["state"] != "waiting":
                return
            mrt["fut"] = self.pool.submit(http_status, sp["url"])
            mrt["fut"].add_done_callback(lambda f: self.call(result, f, wait=False))

        def result(fut):
            r = self.items.get(rec["id"])
            if not r or r["state"] != "waiting" or self.rt.get(rec["id"]) is not mrt:
                return
            try:
                code = fut.result()
            except Exception:  # noqa: BLE001
                code = None
            when = sp.get("when", "responde")
            prev = sp.get("last", "?")
            sp["last"] = code
            up = code is not None and code < 500
            hit = ((when == "responde" and up) or (when == "cae" and not up) or
                   (when == "cambia" and prev != "?" and code != prev) or
                   (when.isdigit() and code == int(when)))
            label = f"HTTP {code}" if code is not None else "sin respuesta"
            if hit:
                self._fire(r, f"Aviso «{_short(r['name'])}»: {sp['url']} → {label}.", {"url": sp["url"],
                                                                                       "status": code})
            if self.items.get(rec["id"], {}).get("state") == "waiting":
                if code != prev:
                    mrt["interval"] = float(sp.get("interval") or URL_BASE)
                else:
                    mrt["interval"] = min(mrt["interval"] * 1.5, float(sp.get("max_interval") or URL_MAX))
                mrt["t"] = self.later(mrt["interval"], check)
        mrt["t"] = self.later(0.0, check)
        mrt["cleanup"].append(lambda: self.cancel_timer(mrt.get("t")))

    # ---- browser downloads finishing in a folder
    def _arm_downloads(self, rec, mrt, restart) -> None:
        rec["spec"].setdefault("path", str(downloads_dir()))
        rec["spec"]["dir"] = True
        rec["spec"]["when"] = "aparece"
        self._arm_file(rec, mrt, restart)

    # ---- windows (hook marshalled from the GTK thread)
    def _arm_window(self, rec, mrt, restart) -> None:
        if _WINDOW_HOOK is None:
            self._disarm(rec)
            self._set_state(rec, "failed", "Vigilar ventanas aún no está conectado.", notify=False)
            return
        title = rec["spec"]["title"]

        def matched(t):
            self.call(lambda: self._fire(self.items[rec["id"]], f"Apareció la ventana «{_short(t, 60)}».",
                                         {"title": t}), wait=False)
        try:
            cancel = _WINDOW_HOOK(title, matched)
        except Exception as exc:  # noqa: BLE001
            self._disarm(rec)
            self._set_state(rec, "failed", f"No pude vigilar ventanas: {exc}", notify=False)
            return
        if callable(cancel):
            mrt["cleanup"].append(cancel)

    # ---- battery / disk / cpu / ram thresholds (edge-triggered, hysteresis 5 points)
    def _arm_threshold(self, rec, mrt, restart) -> None:
        sp = rec["spec"]
        period = float(sp.get("period") or (30 if sp["metric"] == "cpu" else 60))
        mrt["armed"] = True

        def tick():
            r = self.items.get(rec["id"])
            if not r or r["state"] != "waiting":
                return
            val = metric(sp["metric"], sp.get("path"), mrt)
            if val is not None:
                lim = float(sp["value"])
                hit = val < lim if sp["op"] == "<" else val > lim
                back = val > lim + 5 if sp["op"] == "<" else val < lim - 5
                if hit and mrt["armed"]:
                    mrt["armed"] = False
                    unit = "%"
                    self._fire(r, f"Aviso: {METRIC_ES[sp['metric']]} {sp['op']} {lim:g}{unit} (ahora {val:.0f}{unit}).",
                               {"metric": sp["metric"], "value": val})
                elif back:
                    mrt["armed"] = True
            if self.items.get(rec["id"], {}).get("state") == "waiting":
                mrt["t"] = self.later(period, tick)
        mrt["t"] = self.later(0.0 if sp["metric"] != "cpu" else 1.0, tick)
        if sp["metric"] == "cpu":
            metric("cpu", None, mrt)  # first sample
        mrt["cleanup"].append(lambda: self.cancel_timer(mrt.get("t")))

    # ================================================================== DOWNLOADS
    def download(self, url: str, dest_dir: str | None = None, checksum: str | None = None,
                 max_bytes: int | None = None, name: str | None = None, task: str | None = None,
                 timeout: float = 4 * 3600) -> str:
        u = urllib.parse.urlparse(url or "")
        if u.scheme not in ("http", "https") or not u.netloc:
            raise ValueError("la URL debe empezar por http:// o https://")
        dest = _expand(dest_dir) if dest_dir else downloads_dir()
        argv = [PY, "-I", str(WORKER), "download", url, "--dir", str(dest),
                "--max-bytes", str(int(max_bytes or DOWNLOAD_MAX))]
        if checksum:
            argv += ["--sha256", checksum]
        if name:
            argv += ["--name", name]
        label = name or Path(u.path).name or u.netloc
        return self.start(argv=argv, name=label, cwd=str(HOME), timeout=timeout, notify="end", category="download",
                          idle=120, idle_kill=600, task=task, kind="download", prefix="d", proto=True,
                          extra={"url": url, "dest": str(dest)})

    # ================================================================== INSTALLS
    def install(self, name: str, method: str | None = None) -> dict:
        """Resolve how to install `name` (least privilege first). Read-only: nothing is installed here."""
        return plan_install(self, name, method)

    def install_run(self, plan, method: str | None = None, task: str | None = None) -> str:
        if isinstance(plan, str):
            plan = self.plans.get(plan) or plan_install(self, plan, method)
        cands = plan.get("candidates") or []
        if method:
            cands = [c for c in cands if c["method"] == method] or cands
        if not cands:
            raise ValueError(plan.get("text") or "no hay forma de instalarlo")
        c = cands[0]
        if plan.get("chosen") and not method:
            c = next((x for x in cands if x["method"] == plan["chosen"]), c)
        script = " && ".join(shlex.join(step) for step in c["steps"])
        system = c["category"] == "install_system"
        return self.start(argv=["bash", "-c", script], name=plan["name"], cwd=str(HOME), timeout=3600, notify="end",
                          category=c["category"], idle=600 if system else 300, idle_kill=None if system else 1800,
                          task=task, kind="install", prefix="i", proto=c["method"] in ("appimage", "tar"),
                          extra={"method": c["method"], "plan": plan.get("id")})

    # ================================================================== views
    def get(self, rid: str) -> dict | None:
        def do():
            rec = self.items.get(rid) or self._find(rid)
            if not rec:
                return None
            out = dict(rec)
            rt = self.rt.get(rec["id"]) or {}
            if "ring" in rt:
                out["tail"] = list(rt["ring"])
            return out
        return self.call(do)

    def active(self) -> list[dict]:
        return self.call(lambda: [dict(r) for r in self.items.values() if r["state"] not in ENDED])

    def all(self) -> list[dict]:
        return self.call(lambda: [dict(r) for r in self.items.values()])

    def line(self, r: dict, now: float | None = None) -> str:
        now = now or time.time()
        st = STATE_ES[r["state"]]
        if r["type"] == "job":
            if r["state"] == "running":
                st += f" {_dur(now - r.get('started', now))}"
                if r.get("progress") is not None:
                    st += f" {r['progress']}%"
                if r.get("stalled"):
                    st += " (¿colgada?)"
        elif r["state"] == "waiting" and r.get("fired"):
            st += f", {r['fired']} avisos"
        return f"{r['id']} «{_short(r['name'], 34)}»: {st}"

    def summary(self, limit: int = 200) -> str:
        """Compact text of active routines for the engine's [Tareas ahora] block (<= limit chars, '' if none)."""
        act = sorted(self.active(), key=lambda r: r["created"])
        if not act:
            return ""
        now = time.time()
        parts, out = [], "Rutinas: "
        for i, r in enumerate(act):
            piece = self.line(r, now)
            rest = len(act) - i - 1
            tail = f" +{rest} más" if rest else ""
            if len(out) + len("; ".join(parts + [piece])) + len(tail) > limit:
                more = len(act) - i
                return (out + "; ".join(parts) + f" +{more} más")[:limit]
            parts.append(piece)
        return (out + "; ".join(parts))[:limit]

    def list_text(self) -> str:
        rows = self.all()
        act = sorted((r for r in rows if r["state"] not in ENDED), key=lambda r: r["created"])
        ended = sorted((r for r in rows if r["state"] in ENDED), key=lambda r: r.get("ended") or 0)[-3:]
        if not act and not ended:
            return "No hay rutinas ni vigilancias."
        now = time.time()
        out = [self.line(r, now) for r in act]
        if ended:
            out.append("Recientes: " + "; ".join(self.line(r, now) for r in ended))
        return "\n".join(out)

    def status_text(self, key: str) -> str:
        r = self.get(key) if key else None
        if not r:
            return self.list_text()
        out = self.line(r)
        if r.get("summary") and r["state"] in ENDED:
            out += f"\n{r['summary']}"
        tail = [ln for ln in (r.get("tail") or []) if ln][-5:]
        if tail:
            out += "\nÚltimas líneas:\n" + "\n".join(_short(ln, 160) for ln in tail)
        if r["type"] == "monitor" and r.get("last"):
            out += f"\nÚltimo aviso: {r['last']}"
        if r.get("log"):
            out += f"\nRegistro completo: {r['log']}"
        return out


def _temp_or_placeholder(p: Path) -> bool:
    """A download still in progress: temp names, or the empty placeholder Firefox creates next to x.part."""
    if p.name.endswith((".part", ".crdownload", ".download", ".tmp", ".swp", "~")) or p.name.startswith(".goutput"):
        return True
    if any(p.with_name(p.name + ext).exists() for ext in (".part", ".crdownload")):
        return True
    try:
        return p.is_file() and p.stat().st_size == 0
    except OSError:
        return True


def _human(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


# ------------------------------------------------------------------ probes used by monitors

def http_status(url: str, timeout: float = 8.0) -> int | None:
    """HTTP status of url (HEAD, then a 1-byte GET if HEAD is refused); None if unreachable."""
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        return None
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": "Artemis/1.0", "Range": "bytes=0-0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (405, 501):
                continue
            return exc.code
        except Exception:  # noqa: BLE001
            return None
    return None


def find_pids(name: str) -> list[int]:
    """Pids whose process name or executable basename matches name (case-insensitive), not ours."""
    name = name.lower().strip()
    me = {os.getpid(), os.getppid()}
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) in me:
            continue
        try:
            with open(f"/proc/{d}/comm") as f:
                comm = f.read().strip().lower()
            if comm == name or comm == name[:15]:
                out.append(int(d))
                continue
            with open(f"/proc/{d}/cmdline", "rb") as f:
                argv0 = f.read().split(b"\0", 1)[0]
            if os.path.basename(os.fsdecode(argv0)).lower() == name:
                out.append(int(d))
        except OSError:
            continue
    return out


METRIC_ES = {"bateria": "batería", "disco": "disco libre", "cpu": "CPU", "ram": "RAM libre"}


def metric(kind: str, path: str | None = None, state: dict | None = None) -> float | None:
    if kind == "bateria":
        for bat in sorted(Path("/sys/class/power_supply").glob("BAT*")):
            try:
                cap = float((bat / "capacity").read_text())
                status = (bat / "status").read_text().strip()
            except (OSError, ValueError):
                continue
            return None if status == "Charging" else cap
        return None
    if kind == "disco":
        st = os.statvfs(path or "/")
        return 100.0 * st.f_bavail / st.f_blocks if st.f_blocks else None
    if kind == "ram":
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0])
        return 100.0 * info.get("MemAvailable", 0) / info["MemTotal"]
    if kind == "cpu":
        with open("/proc/stat") as f:
            vals = [int(x) for x in f.readline().split()[1:]]
        idle, total = vals[3] + vals[4], sum(vals)
        prev = (state or {}).get("cpu_prev")
        if state is not None:
            state["cpu_prev"] = (idle, total)
        if not prev or total == prev[1]:
            return None
        return 100.0 * (1 - (idle - prev[0]) / (total - prev[1]))
    return None


# ------------------------------------------------------------------ install planning

def _run(argv: list[str], timeout: float = 15) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, "LC_ALL": "C", "LANG": "C"})
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 124, str(exc)


_PKG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_\-]{0,80}$")


def plan_install(mgr: Manager, name: str, method: str | None = None) -> dict:
    name = (name or "").strip()
    method = (method or "").strip().lower() or None
    method = {"pip": "pip", "pipx": "pipx", "python": "pip", "apt": "apt", "sistema": "apt", "flatpak": "flatpak",
              "npm": "npm", "node": "npm", "appimage": "appimage", "tar": "tar", "snap": "snap"}.get(method or "",
                                                                                                     method)
    pid = mgr.new_id("p")
    plan = {"id": pid, "name": name, "candidates": [], "installed": None}
    home = HOME
    bin_dir, opt_dir = home / ".local/bin", home / ".local/opt"
    if re.match(r"^https?://", name):
        u = urllib.parse.urlparse(name)
        base = Path(u.path).name
        kind = "appimage" if base.lower().endswith(".appimage") else (
            "tar" if re.search(r"\.(tar\.(gz|xz|bz2|zst)|tgz|zip)$", base.lower()) else None)
        short = re.sub(r"(\.appimage|\.tar\..*|\.tgz|\.zip)$", "", base, flags=re.I) or "programa"
        plan["name"] = short
        if base.lower().endswith(".deb"):
            deb = f"/tmp/aura-{re.sub(r'[^A-Za-z0-9._-]', '_', base)}"
            plan["candidates"].append({
                "method": "deb", "category": "install_system", "label": "paquete .deb (sistema, pide contraseña)",
                "steps": [[PY, "-I", str(WORKER), "download", name, "--dir", "/tmp", "--name", Path(deb).name],
                          ["pkexec", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "-q",
                           "-o", "DPkg::Lock::Timeout=120", deb]]})
        elif kind:
            plan["candidates"].append({
                "method": kind, "category": "install_user",
                "label": f"{'AppImage en ~/.local/bin' if kind == 'appimage' else 'archivo en ~/.local/opt'} "
                         "(usuario, sin contraseña)",
                "steps": [[PY, "-I", str(WORKER), "fetch", name, "--kind", kind, "--name", short, "--bin",
                           str(bin_dir), "--opt", str(opt_dir)]]})
        else:
            plan["text"] = "No sé instalar ese enlace: sirve .AppImage, .tar.gz/.tar.xz/.zip o .deb."
        return _finish_plan(mgr, plan, method)
    if not _PKG.match(name):
        plan["text"] = f"Nombre de paquete no válido: «{name}»."
        return _finish_plan(mgr, plan, method)

    results: dict = {}

    def chk_installed():
        if shutil.which(name):
            return f"ya está en el PATH ({shutil.which(name)})"
        rc, out = _run(["dpkg-query", "-W", "-f=${Status} ${Version}", name], 5)
        if rc == 0 and "install ok installed" in out:
            return f"ya instalado por apt ({out.split()[-1]})"
        if shutil.which("flatpak"):
            rc, out = _run(["flatpak", "list", "--app", "--columns=application,name"], 8)
            for ln in out.splitlines():
                if name.lower() in ln.lower():
                    return f"ya instalado por flatpak ({ln.split()[0]})"
        return None

    def chk_apt():
        if not shutil.which("apt-cache"):
            return None
        rc, out = _run(["apt-cache", "policy", name], 10)
        m = re.search(r"Candidate:\s*(\S+)", out)
        return m.group(1) if m and m.group(1) != "(none)" else None

    def chk_flatpak():
        if not shutil.which("flatpak"):
            return None
        rc, out = _run(["flatpak", "search", "--columns=application,name,version,remotes", name], 20)
        best = None
        for ln in out.splitlines():
            cols = ln.split("\t")
            if len(cols) < 2 or cols[0].lower() in ("application id", "no matches found"):
                continue
            app, nm = cols[0].strip(), cols[1].strip()
            score = 2 if nm.lower() == name.lower() or app.lower().endswith("." + name.lower()) else (
                1 if name.lower() in (nm + app).lower() else 0)
            if score and (not best or score > best[0]):
                best = (score, app, nm, cols[2].strip() if len(cols) > 2 else "",
                        (cols[3].split(",")[0].strip() if len(cols) > 3 else "flathub") or "flathub")
        return best

    def chk_pypi():
        try:
            req = urllib.request.Request(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json", method="HEAD",
                                         headers={"User-Agent": "Artemis/1.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                return r.status == 200
        except Exception:  # noqa: BLE001
            return False

    def chk_npm():
        if not shutil.which("npm"):
            return None
        rc, out = _run(["npm", "view", name, "version"], 20)
        return out.strip().splitlines()[-1] if rc == 0 and out.strip() else None

    checks = {"installed": chk_installed}
    if method in (None, "apt"):
        checks["apt"] = chk_apt
    if method in (None, "flatpak"):
        checks["flatpak"] = chk_flatpak
    if method in ("pip", "pipx"):
        checks["pip"] = chk_pypi
    if method == "npm":
        checks["npm"] = chk_npm
    if method == "snap" and shutil.which("snap"):
        checks["snap"] = lambda: True
    with ThreadPoolExecutor(max_workers=len(checks)) as ex:
        futs = {k: ex.submit(fn) for k, fn in checks.items()}
        for k, f in futs.items():
            try:
                results[k] = f.result(timeout=25)
            except Exception:  # noqa: BLE001
                results[k] = None
    if method is None and not results.get("apt") and not results.get("flatpak"):
        results["pip"] = chk_pypi()  # last resort: maybe a Python tool or library
    plan["installed"] = results.get("installed")
    c = plan["candidates"]
    fp = results.get("flatpak")
    if fp:
        _score, app, nm, ver, remote = fp
        steps = []
        rc, out = _run(["flatpak", "remotes", "--user", "--columns=name"], 5)
        if remote not in out.split():
            steps.append(["flatpak", "remote-add", "--user", "--if-not-exists", "flathub",
                          "https://dl.flathub.org/repo/flathub.flatpakrepo"])
            remote = "flathub"
        steps.append(["flatpak", "install", "--user", "-y", "--noninteractive", remote, app])
        c.append({"method": "flatpak", "category": "install_user", "version": ver, "id": app,
                  "label": f"flatpak de usuario {app} {ver}".strip() + " (sin contraseña)", "steps": steps})
    if results.get("pip"):
        if shutil.which("pipx"):
            c.append({"method": "pipx", "category": "install_user", "label": f"pipx {name} (usuario)",
                      "steps": [["pipx", "install", name]]})
        steps = []
        if not (mgr.venv / "bin/pip").exists():
            steps.append([PY, "-m", "venv", str(mgr.venv)])
        # --isolated: ignore the user's pip.conf / PIP_* (e.g. user=true breaks a venv install)
        steps.append([str(mgr.venv / "bin/python"), "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                      name])
        c.append({"method": "pip", "category": "install_user",
                  "label": f"pip en el entorno de Artemis {mgr.venv} (usuario; no toca el Python del sistema)",
                  "steps": steps})
    if results.get("npm"):
        c.append({"method": "npm", "category": "install_user", "version": results["npm"],
                  "label": f"npm {name} {results['npm']} en {mgr.npm_dir} (usuario)",
                  "steps": [["npm", "install", "--prefix", str(mgr.npm_dir), name]]})
    if results.get("apt"):
        c.append({"method": "apt", "category": "install_system", "version": results["apt"],
                  "label": f"apt {name} {results['apt']} (sistema: pedirá tu contraseña)",
                  "steps": [["pkexec", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "-q",
                             "-o", "DPkg::Lock::Timeout=120", name]]})
    if results.get("snap"):
        c.append({"method": "snap", "category": "install_system", "label": f"snap {name} (sistema, contraseña)",
                  "steps": [["pkexec", "snap", "install", name]]})
    return _finish_plan(mgr, plan, method)


def _finish_plan(mgr: Manager, plan: dict, method: str | None) -> dict:
    c = plan["candidates"]
    if method:
        c[:] = [x for x in c if x["method"] == method] or c
    order = {"install_user": 0, "install_system": 1}
    c.sort(key=lambda x: order.get(x["category"], 2))
    plan["chosen"] = c[0]["method"] if c else None
    name = plan["name"]
    if plan.get("text") and not c:
        pass
    elif not c:
        plan["text"] = f"No encontré «{name}» en apt ni en flatpak" + (" ni en PyPI/npm" if method else "") + \
            ". Prueba con otro nombre o con metodo=pip|npm o un enlace."
    else:
        first = c[0]
        alt = "; ".join(x["label"] for x in c[1:3])
        plan["text"] = (f"Plan {plan['id']} «{name}»: {first['label']}." + (f" Otras: {alt}." if alt else "") +
                        (f" Ojo: {plan['installed']}." if plan.get("installed") else "") +
                        f" Para instalar: instalar accion=ejecutar plan={plan['id']}.")
    mgr.plans[plan["id"]] = plan
    return plan


# ------------------------------------------------------------------ "que_vigilar" / "cuando" parsing (tool layer)

def parse_when(text: str | None, now: float | None = None) -> dict | None:
    """'en 5m' / 'dentro de 2 horas' -> {at}; 'cada 10m' / 'cada hora' -> {at, every}; 'a las 14:30' -> {at}."""
    if not text:
        return None
    t = str(text).lower().strip()
    now = now or time.time()
    m = re.search(r"\ba\s+las?\s+(\d{1,2})(?:[:.h](\d{2}))?|\b(\d{1,2})[:.](\d{2})\b", t)
    if m:
        hh = int(m.group(1) or m.group(3))
        mm = int(m.group(2) or m.group(4) or 0)
        if "tarde" in t or "noche" in t:
            hh = hh + 12 if hh < 12 else hh
        lt = time.localtime(now)
        at = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hh, mm, 0, 0, 0, -1))
        if at <= now:
            at += 86400
        out = {"at": at}
        if re.search(r"\bcada\s+d[ií]a|\btodos\s+los\s+d[ií]as|\bdiari", t):
            out["every"] = 86400
        return out
    if re.search(r"\bcada\b", t):
        rest = t.split("cada", 1)[1]
        every = parse_duration(rest if re.search(r"\d", rest) else "1 " + rest.strip(), None)
        if every:
            every = max(every, 10.0)
            return {"at": now + every, "every": every}
    if re.search(r"\ben\b|\bdentro\b|\d", t):
        d = parse_duration(t, None)
        if d:
            return {"at": now + d}
    return None


def parse_watch(what: str, when: str | None = None) -> tuple[str, dict, bool]:
    """que_vigilar (+cuando) -> (kind, spec, repeat)."""
    w = (what or "").strip()
    low = w.lower()
    whenl = (when or "").lower()
    repeat = bool(re.search(r"siempre|cada vez|todas las veces|repet", whenl))
    m = re.match(r"^(bater[ií]a|disco|cpu|ram|memoria)(?::(\S+?))?\s*([<>])\s*(\d+(?:[.,]\d+)?)\s*%?$", low)
    if m:
        kind = {"batería": "bateria", "memoria": "ram"}.get(m.group(1), m.group(1))
        return "threshold", {"metric": kind, "path": m.group(2), "op": m.group(3),
                             "value": float(m.group(4).replace(",", "."))}, True
    if ":" in w and not re.match(r"^https?://", low):
        pre, arg = w.split(":", 1)
        pre = pre.strip().lower()
        arg = arg.strip()
    elif re.match(r"^https?://", low):
        pre, arg = "url", w
    elif re.match(r"^[rdiv]\d+$", low):
        pre, arg = "rutina", w
    elif low in ("descargas", "descarga", "downloads"):
        pre, arg = "descargas", ""
    elif w.startswith(("/", "~")):
        pre, arg = ("carpeta" if os.path.isdir(_expand(w)) else "archivo"), w
    elif re.match(r"^\d+$", low):
        pre, arg = "pid", w
    else:
        pre, arg = "proceso", w
    if pre in ("proceso", "programa", "app"):
        return "proc", {"name": arg}, False
    if pre == "pid":
        pids = [int(x) for x in re.findall(r"\d+", arg)]
        return "pid", {"pids": [[p, _starttime(p)] for p in pids], "name": f"pid {arg}"}, False
    if pre in ("rutina", "trabajo", "job"):
        return "job", {"job": arg.lower()}, False
    if pre in ("archivo", "fichero", "carpeta", "directorio"):
        path = str(_expand(arg))
        ev = "desaparece" if re.search(r"desaparec|borr|elimin", whenl) else (
            "cambia" if re.search(r"cambi|modific", whenl) else "aparece")
        return "file", {"path": path, "dir": pre in ("carpeta", "directorio") or os.path.isdir(path), "when": ev}, \
            repeat or ev == "cambia"
    if pre in ("log", "registro"):
        m2 = re.match(r"^(.+?)~(?!/)(.*)$", arg)
        path, rx = (m2.group(1), m2.group(2)) if m2 else (arg, "")
        rx = rx.strip() or (when if when and not parse_when(when) else "") or ""
        return "log", {"path": str(_expand(path.strip())), "regex": rx or None}, not re.search(r"una vez|primera",
                                                                                             whenl)
    if pre in ("url", "web"):
        url = arg if re.match(r"^https?://", arg, re.I) else "https://" + arg
        ev = "cae" if re.search(r"\bcae|caíd|caid|deja de|no responde", whenl) else (
            "cambia" if re.search(r"cambi", whenl) else (re.search(r"\b(\d{3})\b", whenl).group(1)
                                                         if re.search(r"\b\d{3}\b", whenl) else "responde"))
        return "url", {"url": url, "when": ev}, repeat or ev == "cambia"
    if pre in ("descargas", "descarga"):
        return "downloads", {"path": str(_expand(arg)) if arg else str(downloads_dir())}, repeat
    if pre in ("ventana", "window"):
        return "window", {"title": arg}, repeat
    raise ValueError(f"no sé vigilar «{w}»")


# ------------------------------------------------------------------ module-level API (singleton)

_MGR: Manager | None = None
_MGR_LOCK = threading.Lock()


def get() -> Manager:
    global _MGR
    with _MGR_LOCK:
        if _MGR is None:
            _MGR = Manager()
        return _MGR


def init(notifier=None, listener=None, permit=None, window_hook=None) -> Manager:
    """Call once at Artemis start-up (re-attaches jobs left by the previous run)."""
    if notifier:
        set_notifier(notifier)
    if listener:
        set_listener(listener)
    if permit:
        set_permit(permit)
    if window_hook:
        set_window_hook(window_hook)
    return get()


def start(cmd=None, name=None, cwd=None, timeout=DEFAULT_TIMEOUT, notify="end", pattern=None, env=None,
          category=None, argv=None, **kw) -> str:
    if isinstance(cmd, (list, tuple)):
        argv, cmd = list(cmd), None
    return get().start(cmd=cmd, argv=argv, name=name, cwd=cwd, timeout=timeout, notify=notify, pattern=pattern,
                       env=env, category=category, **kw)


def watch(kind, spec=None, **kw) -> str:
    """watch("proc", {"name": "firefox"}) or watch("archivo:~/x.txt", when="cambia") (que_vigilar syntax)."""
    if spec is None:
        when = kw.pop("when", None)
        tm = parse_when(when) if not kind else None
        if tm:
            kind, spec = "timer", tm
        else:
            kind, spec, rep = parse_watch(kind, when)
            kw.setdefault("repeat", rep)
    return get().watch(kind, spec, **kw)


def adopt(*a, **kw) -> str:
    return get().adopt(*a, **kw)


def en_marcha() -> list[dict]:
    """Jobs running now ({id, name, secs, last}); nothing is started just to answer."""
    m = _MGR
    if m is None:
        return []
    now = time.time()
    return [{"id": r["id"], "name": r["name"], "secs": now - (r.get("started") or now),
             "last": next(iter(reversed((m.rt.get(r["id"]) or {}).get("ring") or [])), "")}
            for r in list(m.items.values()) if r.get("type") == "job" and r.get("state") == "running"]


def cancel(rid: str) -> str:
    return get().cancel(rid)


def status(rid: str) -> dict | None:
    return get().get(rid)


def summary(limit: int = 200) -> str:
    return get().summary(limit) if _MGR is not None else ""


def download(url, dest_dir=None, checksum=None, max_bytes=None, name=None, task=None) -> str:
    return get().download(url, dest_dir, checksum, max_bytes, name, task)


def install(name: str, method: str | None = None) -> dict:
    return get().install(name, method)


def install_run(plan, method=None, task=None) -> str:
    return get().install_run(plan, method, task)


def shutdown() -> None:
    global _MGR
    with _MGR_LOCK:
        if _MGR is not None:
            _MGR.shutdown()
            _MGR = None


# ------------------------------------------------------------------ permissions

def category(name: str, args: dict | None = None) -> str:
    """Permission category of one call (for MOTOR's mode table)."""
    a = args or {}
    acc = _acc(a)
    if name == "rutina":
        if acc == "cancelar":
            return "routine_stop"
        if acc in ("lista", "estado"):
            return "command_readonly"
        if acc == "vigilar":
            return "routine_create"
        cmd = a.get("comando") or ""
        ro = is_readonly(cmd)
        if parse_when(a.get("cuando")):  # a scheduled command: creating the routine is the decision
            return "routine_create" if ro else "command_modify"
        return "command_readonly" if ro else "command_modify"
    if name == "descargar":
        return "download"
    if name == "instalar":
        if _acc(a, "plan") == "plan":
            return "command_readonly"
        plan = get().plans.get(str(a.get("plan") or "")) if _MGR else None
        if plan and plan.get("candidates"):
            meth = a.get("metodo")
            c = next((x for x in plan["candidates"] if x["method"] == meth), None) or next(
                (x for x in plan["candidates"] if x["method"] == plan.get("chosen")), plan["candidates"][0])
            return c["category"]
        return "install_user" if (a.get("metodo") or "") in ("pip", "pipx", "flatpak", "npm", "appimage", "tar") \
            else "install_system"
    return CATEGORY.get(name, "command_modify")


# MOTOR's table uses Spanish names.
MOTOR_NAMES = {"download": "descarga", "install_user": "instalar_usuario", "install_system": "instalar_sistema",
               "command_readonly": "comando_lectura", "command_modify": "comando", "routine_create": "rutina_crear",
               "routine_stop": "rutina_parar"}
_DELETE = re.compile(r"(^|[;&|(]\s*)(rm|shred|wipefs|mkfs\S*|dd|srm)\b|\s-delete\b|\btruncate\s+-s\s*0\b")
_SYS_INSTALL = re.compile(r"\b(apt|apt-get|aptitude|dpkg|snap)\s+(install|remove|purge|-i)\b|\bpkexec\b|\bsudo\b")
_USER_INSTALL = re.compile(r"\b(pip3?|pipx|npm|flatpak|cargo|gem)\s+install\b")


def categoria(name: str, args: dict | None = None) -> str:
    """category() in MOTOR's names, refining a routine's command by the worst thing it does."""
    cat = category(name, args)
    if name == "rutina" and cat == "command_modify":
        cmd = (args or {}).get("comando") or ""
        if _SECRET.search(cmd):
            return "credenciales"
        if _DELETE.search(cmd):
            return "borrado_permanente"
        if _SYS_INSTALL.search(cmd):
            return "instalar_sistema"
        if _USER_INSTALL.search(cmd):
            return "instalar_usuario"
    return MOTOR_NAMES.get(cat, "desconocida")


def _permitted(cat: str, summary_es: str, task) -> bool:
    if _PERMIT is not None:
        try:
            return bool(_PERMIT(cat, summary_es, task))
        except Exception:  # noqa: BLE001
            return False
    return cat in DEFAULT_ALLOW


# ------------------------------------------------------------------ TOOLS (same format as self_tools.TOOLS)

def R(text: str, ok: bool = True, **kw) -> dict:
    return {"text": text, "ok": ok, **kw}


def P(**props):
    req = [k for k, v in props.items() if not v.startswith("?")]
    out = {k: ({"type": "string", "description": v.lstrip("?")} if v.lstrip("?") else {"type": "string"})
           for k, v in props.items()}
    sch = {"type": "object", "properties": out}
    if req:
        sch["required"] = req
    return sch


def _acc(a: dict, default: str = "") -> str:
    acc = str(a.get("accion") or "").lower().strip()
    if not acc:
        if default:
            return default
        acc = "iniciar" if a.get("comando") else ("vigilar" if a.get("que_vigilar") or a.get("cuando") else "lista")
    for k, v in (("inic", "iniciar"), ("lanz", "iniciar"), ("ejecut", "iniciar"), ("vigil", "vigilar"),
                 ("list", "lista"), ("esta", "estado"), ("cancel", "cancelar"), ("par", "cancelar"),
                 ("quit", "cancelar"), ("plan", "plan")):
        if acc.startswith(k):
            return v
    return acc


def _notify_of(cuando: str) -> str:
    c = (cuando or "").lower()
    if re.search(r"fall|error", c):
        return "fail"
    if re.search(r"nunca|sin avis|silenc", c):
        return "none"
    return "end"


def t_rutina(a: dict) -> dict:
    m = get()
    task = a.get("_task")
    acc = _acc(a)
    nombre = (a.get("nombre") or "").strip()
    if acc == "lista":
        return R(m.list_text())
    if acc == "estado":
        return R(m.status_text(nombre or (a.get("que_vigilar") or "")))
    if acc == "cancelar":
        key = nombre or a.get("que_vigilar") or ""
        if not key:
            return R("Dime qué rutina cancelar (id o nombre, o «todas»).", False)
        if not _permitted("routine_stop", f"Parar la rutina {key}", task):
            return R("Sin permiso para parar rutinas.", False)
        return R(m.cancel(key))
    life = parse_duration(a.get("tiempo_max"), None)
    if acc == "iniciar":
        cmd = (a.get("comando") or "").strip()
        if not cmd:
            return R("Falta el comando.", False)
        if re.search(r"(^|[;&|]\s*)sudo\b", cmd):
            return R("Sin sudo (se quedaría esperando la contraseña). Para instalar usa instalar; para lo demás, "
                     "el comando sin sudo.", False)
        cat = "command_readonly" if is_readonly(cmd) else "command_modify"
        sched = parse_when(a.get("cuando"))
        if not _permitted(cat, f"Ejecutar en segundo plano: {cmd[:80]}" + (f" ({a.get('cuando')})" if sched else ""),
                          task):
            return R("El usuario no dio permiso para ese comando; no lo lancé.", False)
        pattern = (a.get("que_vigilar") or "").strip() or None
        if pattern:
            try:
                re.compile(pattern)
            except re.error:
                pattern = re.escape(pattern)
        timeout = min(life or DEFAULT_TIMEOUT, MAX_TIMEOUT)
        if sched:
            if not _permitted("routine_create", f"Programar: {cmd[:60]}", task):
                return R("Sin permiso para crear rutinas.", False)
            spec = {**sched, "run": cmd, "timeout": timeout, "notify": _notify_of(a.get("cuando")), "category": cat}
            life_m = (sched["at"] - time.time() + 120) if not sched.get("every") else None
            rid = m.watch("timer", spec, name=nombre or _short(cmd, 40), repeat=bool(sched.get("every")),
                          lifetime=life_m or (life if life and life > 3600 else None) or 7 * 86400, task=task,
                          notify=False)
            when_txt = time.strftime("%H:%M", time.localtime(sched["at"]))
            every = f", y luego cada {_dur(sched['every'])} (7 días)" if sched.get("every") else ""
            return R(f"{rid} programada: «{_short(cmd, 50)}» a las {when_txt}{every}. Cada ejecución avisa al terminar "
                     "o fallar.")
        rid = m.start(cmd=cmd, name=nombre or None, cwd=a.get("carpeta"), timeout=timeout,
                      notify=_notify_of(a.get("cuando")), pattern=pattern, category=cat, task=task)
        rec = m.get(rid) or {}
        state = "en cola" if rec.get("state") == "queued" else "en marcha"
        what = {"end": "al terminar o si falla", "fail": "solo si falla", "none": "sin avisos"}[
            _notify_of(a.get("cuando"))]
        extra = f"; y cada línea con «{_short(pattern, 30)}»" if pattern else ""
        return R(f"{rid} {state}: «{_short(cmd, 60)}» (máx. {_dur(timeout)}). Aviso {what}{extra}; no hace falta "
                 "preguntar.", id=rid)
    if acc == "vigilar":
        what = (a.get("que_vigilar") or "").strip()
        when = a.get("cuando")
        if not _permitted("routine_create", f"Vigilar {what or when}", task):
            return R("Sin permiso para crear vigilancias.", False)
        try:
            if not what:
                sched = parse_when(when)
                if not sched:
                    return R("Falta que_vigilar o un cuando válido (en 5m | cada 1h | a las 9:00).", False)
                text = f"Recordatorio: {nombre}" if nombre else "Recordatorio."
                life_m = (sched["at"] - time.time() + 120) if not sched.get("every") else (life or 7 * 86400)
                rid = m.watch("timer", {**sched, "text": text}, name=nombre or "recordatorio",
                              repeat=bool(sched.get("every")), lifetime=life_m, task=task)
                t = time.strftime("%H:%M", time.localtime(sched["at"]))
                return R(f"{rid}: aviso a las {t}" + (f" y luego cada {_dur(sched['every'])}" if sched.get("every")
                                                      else "") + ".", id=rid)
            kind, spec, rep = parse_watch(what, when)
        except ValueError as exc:
            return R(f"No entiendo qué vigilar: {exc}. Formatos: proceso:X, archivo:R, log:R~regex, url:U, "
                     "descargas, ventana:T, rutina:id, bateria<N.", False)
        if kind == "window" and _WINDOW_HOOK is None:
            return R("Vigilar ventanas aún no está disponible.", False)
        try:
            rid = m.watch(kind, spec, name=nombre or _short(what, 40), repeat=rep, lifetime=life, task=task)
        except RuntimeError as exc:
            return R(str(exc), False)
        rec = m.get(rid) or {}
        if rec.get("state") != "waiting":
            return R(f"{rid}: {rec.get('summary') or rec.get('last') or STATE_ES.get(rec.get('state'), '')}", id=rid)
        life_s = rec["expires"] - rec["created"]
        return R(f"{rid} vigilando «{_short(what, 50)}» ({'cada vez' if rep else 'una vez'}, caduca en {_dur(life_s)})."
                 " Te aviso sola cuando pase.", id=rid)
    return R("accion: iniciar | vigilar | lista | estado | cancelar.", False)


def t_descargar(a: dict) -> dict:
    url = (a.get("url") or "").strip()
    task = a.get("_task")
    if not re.match(r"^https?://", url):
        return R("Falta una URL http(s).", False)
    if not _permitted("download", f"Descargar {url[:80]}", task):
        return R("Sin permiso para descargar.", False)
    m = get()
    try:
        rid = m.download(url, a.get("carpeta") or None, a.get("sha256") or None, task=task)
    except ValueError as exc:
        return R(str(exc), False)
    rec = m.get(rid) or {}
    return R(f"{rid} descargando en {rec.get('dest')} (reanuda si se corta). Aviso al 25/50/75% y al terminar; no "
             "ejecuto nada de lo bajado.", id=rid)


def t_instalar(a: dict) -> dict:
    m = get()
    task = a.get("_task")
    acc = _acc(a, "plan")
    name = (a.get("nombre") or "").strip()
    meth = (a.get("metodo") or "").strip().lower() or None
    if acc == "plan" or (not a.get("plan") and acc not in ("ejecutar", "iniciar")):
        if not name:
            return R("Falta el nombre (o un enlace .AppImage/.tar.gz/.deb).", False)
        plan = m.install(name, meth)
        return R(plan["text"], bool(plan["candidates"]), plan=plan["id"])
    plan = m.plans.get(str(a.get("plan") or "")) if a.get("plan") else None
    if plan is None:
        if not name:
            return R("Falta plan (id) o nombre.", False)
        plan = m.install(name, meth)
    if not plan["candidates"]:
        return R(plan["text"], False)
    c = next((x for x in plan["candidates"] if x["method"] == meth), None) or next(
        (x for x in plan["candidates"] if x["method"] == plan.get("chosen")), plan["candidates"][0])
    if not _permitted(c["category"], f"Instalar {plan['name']}: {c['label']}", task):
        return R("El usuario no dio permiso para instalar; no lo hice.", False)
    rid = m.install_run(plan, c["method"], task)
    pw = " Saldrá la ventana del sistema para tu contraseña (no la veo ni la guardo)." \
        if c["category"] == "install_system" else ""
    return R(f"{rid} instalando «{plan['name']}» por {c['method']}.{pw} Aviso al terminar o si falla.", id=rid)


# Kept short: these specs are sent (and paid) on every model call.
TOOLS = {
    "rutina": (t_rutina, "En 2º plano; avisa sola al acabar/fallar (no consultes).",
               P(accion="iniciar|vigilar|lista|estado|cancelar", comando="?", cuando="?en 5m|cada 1h|a las 9|si falla",
                 que_vigilar="?proceso:X|archivo:R|log:R~regex|url:U|descargas|ventana:T|rutina:id|bateria<N",
                 nombre="?id", tiempo_max="?")),
    "descargar": (t_descargar, "Descarga en 2º plano (reanuda, avisa al acabar).",
                  P(url="", carpeta="?", sha256="?")),
    "instalar": (t_instalar, "Instala con mínimo privilegio (usuario antes que sistema): plan y ejecutar.",
                 P(accion="plan|ejecutar", nombre="?", metodo="?apt|flatpak|pip|npm", plan="?id")),
}
TOOL_CLASS = {"rutina": "read", "descargar": "read", "instalar": "read"}  # no keyboard/mouse: run in parallel
THREAD_SAFE = set(TOOLS)
