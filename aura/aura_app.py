#!/usr/bin/python3
<<<<<<< nuestro
"""Aura: the desktop app (Qt on every system; GTK 3 on X11 stays as the Linux fallback: AURA_UI=gtk).
=======
"""Aura: the desktop app (GTK 3 on X11).
>>>>>>> linux

- Tray icon and the command box (popover.py).
- The Drop (companion.py): follows the pointer, flies to where Aura acts, shows the state, what you said and what
  Aura answers. Approvals (per mode: manual / normal / auto) on a card with a countdown (time-out means no).
- Hearing (ear_worker.py: Silero VAD + Canary on this computer, the cloud only for what is said to her), routing of
  each utterance (router.py), the LLM loop that acts through the OS APIs (engine.py, desktop.py), her voice (tts.py).

<<<<<<< nuestro
Linux: runs with the interface venv (the system Python with its PyGObject plus PySide6, made by aura/install.sh),
or with the system Python alone (then GTK). Qt and GTK share one loop there: Qt's xcb event dispatcher is GLib's
default main context, so Wnck, Gdk, Keybinder and the GLib sources of the Linux tools run inside it.
=======
Runs with the system Python (/usr/bin/python3), which has PyGObject.
>>>>>>> linux
"""

from __future__ import annotations

import inspect
import json
import os
import queue
import re
<<<<<<< nuestro
=======
import secrets
import shutil
>>>>>>> linux
import signal
import socket
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path

# GTK's own accessibility bridge (atk-bridge) drives libatspi on the GTK thread, while Aura's AT-SPI reader
# (system_tools, its own thread and main context) drives the same library: two threads in one non-thread-safe
# library -> heap corruption ("corrupted double-linked list", segfaults in Gtk.main, 20/12).
# Aura reads OTHER apps' accessibility; her own windows do not need to export theirs.
os.environ["NO_AT_BRIDGE"] = "1"

import faulthandler  # noqa: E402

try:  # `kill -USR1 <pid>`: every thread's Python stack to gui.log (ptrace is off on this PC: no gdb/py-spy)
    faulthandler.register(signal.SIGUSR1, all_threads=True)
except (AttributeError, ValueError, RuntimeError):
    pass


<<<<<<< nuestro

def _qt_wanted() -> bool:
    """The interface: Qt on every system. Linux keeps GTK for one release as the fallback: AURA_UI=gtk, or a Python
    without PySide6 (the system one, before aura/install.sh made the interface venv)."""
    if sys.platform != "linux":
        return True
    if (os.environ.get("AURA_UI") or "qt").strip().lower() == "gtk":
        return False
    import importlib.util
    if importlib.util.find_spec("PySide6") is None:
        print("Aura: este Python no tiene PySide6; uso la interfaz GTK (aura/install.sh prepara la de Qt).",
              file=sys.stderr)
        return False
    return True


QT = _qt_wanted()
if QT:
    from PySide6.QtWidgets import QApplication  # noqa: E402

    class AppIndicator:  # the tray status names the app uses (the Qt tray reads ACTIVE / ATTENTION)
        class IndicatorStatus:
            ACTIVE, ATTENTION = "ACTIVE", "ATTENTION"
    Gdk = GLib = Gtk = Keybinder = None
else:
    import gi  # noqa: E402

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("AyatanaAppIndicator3", "0.1")
    gi.require_version("Keybinder", "3.0")
    from gi.repository import AyatanaAppIndicator3 as AppIndicator  # noqa: E402
    from gi.repository import Gdk, GLib, Gtk, Keybinder  # noqa: E402
=======
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
gi.require_version("Keybinder", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import AyatanaAppIndicator3 as AppIndicator  # noqa: E402
from gi.repository import Gdk, GLib, Gtk, Keybinder  # noqa: E402
>>>>>>> linux

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

<<<<<<< nuestro
import bucle  # noqa: E402
import rutas  # noqa: E402
=======
import gtk_safe  # noqa: E402
import reinicio  # noqa: E402
import remoto  # noqa: E402
import system_tools  # noqa: E402
>>>>>>> linux
import theme  # noqa: E402
import idioma  # noqa: E402
import textos  # noqa: E402
import engine
<<<<<<< nuestro
import desktop_comun  # noqa: E402  (its SETTINGS: the capture limits, read live)
=======
import intent
>>>>>>> linux
import router
import tasks as tasks_mod
try:  # MEMORIA: events in SQLite, memories by search, self-improvement (optional: Aura runs without them)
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
try:  # RUTINAS: background jobs/monitors/downloads/installs that report themselves (no LLM while waiting)
    import rutinas
except Exception:  # noqa: BLE001
    rutinas = None
try:  # the message channel with Claude Code (the session that builds Aura)
    import canal
except Exception:  # noqa: BLE001
    canal = None
import self_tools
<<<<<<< nuestro
import sistema
=======
>>>>>>> linux
import tts
try:
    import mic_chain
except Exception:  # noqa: BLE001
    mic_chain = None
import voice  # noqa: E402
import llamada  # noqa: E402

if QT:
    from ui_qt import atajo, ajustes, bandeja  # noqa: E402
    from ui_qt import dibujo as overlay_mod  # noqa: E402  (the tools draw through it)
    from ui_qt import ondas as hud_mod  # noqa: E402
    from ui_qt.aprobacion import ApprovalCard  # noqa: E402
    from ui_qt.gota import Companion  # noqa: E402
    from ui_qt.popover import Popover  # noqa: E402
    label = opt_label = None
else:
    try:  # the HUD: optional, Aura works without it
        import hud as hud_mod
    except Exception:  # noqa: BLE001
        hud_mod = None
    try:  # drawings on screen: the tools call overlay.get(); created on the GTK thread at start
        import overlay as overlay_mod
    except Exception:  # noqa: BLE001
        overlay_mod = None
    from companion import Companion  # noqa: E402
    from popover import Popover, label, opt_label  # noqa: E402
    from ui_gtk import ApprovalCard, _XAppTray  # noqa: E402

ROOT = HERE.parent
<<<<<<< nuestro
VENV_PY = rutas.VENV_PY
ENV_FILE = Path(os.environ.get("AURA_ENV_FILE") or ROOT / ".env")  # tests point it at a file without keys
ICON_DIR = HERE / "icons"
CONFIG_DIR = rutas.CONFIG
CONFIG_FILE = CONFIG_DIR / "ui.json"

HOTKEY = "<Primary>space"
MAX_STEPS = 25  # a task that needs more is stopped: each step costs model tokens
=======
VENV_PY = ROOT / ".venv" / "bin" / "python"


ENV_FILE = ROOT / ".env"
ICON_DIR = HERE / "icons"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "aura"
CONFIG_FILE = CONFIG_DIR / "ui.json"


HOTKEY = "<Primary>space"

>>>>>>> linux

DEFAULTS = {
    "open_mic": True,
<<<<<<< nuestro
=======
    "speak": False,
>>>>>>> linux
    "engine": {"provider": "deepseek", "model": ""},
    "voice": {"provider": "gemini", "voice": "Zephyr", "model": "", "enabled": True},
    "show_buddy": True,
    "follow": True,
    "wake_word": False,
    "modo": "manual",  # manual | normal | auto: what Aura asks before doing (tasks.needs_confirm)
    "approval_timeout": 60,  # s to approve; no answer = no (announced)
    "followup_s": 5,  # after her answer ENDS sounding, a follow-up within this time needs no «Aura» (UI: 0–60 s)
    "followup_pregunta_s": 15,  # the same when she has just asked him something (UI: 0–60 s)
<<<<<<< nuestro
    "solo_nombre": True,  # idle, only her name wakes her (no name-less «orders» from the room); Ajustes
    "stt_idle_corto": 4,  # idle: phrases of up to this many words are confirmed with the cloud (0 = never; Ajustes)
    "aviso_lento_s": 12,  # a command running this long: she says once that it takes a while (0 = never; Ajustes)
    "mejora_silencio_min": 15,  # no self-improvement starts or is proposed until he has not talked to her this
    #                             long (UI: Ajustes, 0–120 min)
    "pasos_max": 30,  # model steps of a task that acts (engine.max_steps; Ajustes 5–80)
    "capturas_max": 20,  # paid screenshots (ver_pantalla) per task; 0 = no limit (Ajustes, read live)
    "capturas_dia": 200,  # and per day; 0 = no limit (Ajustes, read live)
    "arranque_sesion": False,  # start Aura when the user logs in (sistema.fijar_arranque_con_sesion; Ajustes)
=======
    "seguir_s": 30,  # after that window, for this long, a line without «Aura» is judged by its MEANING: only one that
    #                  goes on with what they were doing is for her (0 = off; UI: 0–60 s)
    "cintillo": "sin_voz",  # her words pass under the HUD: sin_voz = when they will not sound | siempre | nunca
    "cintillo_vel": 180,  # px per second (UI: 60–400)
    "cintillo_letra": 22,  # px (UI: 14–40)
    "aviso_lento_s": 12,  # a command running this long: she says once that it takes a while (0 = never; Ajustes)
    "mejora_silencio_min": 15,  # no self-improvement starts or is proposed until he has not talked to her this
    #                             long (UI: Ajustes, 0–120 min)
    "escape_para": True,  # Escape twice (three times in a terminal) stops everything she is doing; Ajustes
    "solo_nombre": True,  # idle, only her name wakes her (no name-less «orders» from the room); Ajustes
    "pasos_max": 30,  # steps a task that acts may chain before it stops and says what is left (Ajustes)
    "capturas_max": 20,  # paid screenshots (ver_pantalla) per task; 0 = no limit (Ajustes)
    "capturas_dia": 200,  # and per day; 0 = no limit (Ajustes)
>>>>>>> linux
    "sesion_s": 0,  # he talked to her this recently: a request without «Aura» is not dropped blind, the LLM router
    #                 decides (house talk stays silent). 0 = off (UI: 0–600 s). Only with solo_nombre off.
    "approval_rules": [],  # «Siempre»: [{"key", "desc", "added"}] (engine.allow), removable in Ajustes
    "countdown": 10,
    "recent": [],
}

<<<<<<< nuestro
=======
VENDORS = {
    "deepseek": "DeepSeek", "openai": "OpenAI", "openai-realtime": "OpenAI", "anthropic": "Anthropic",
    "gemini": "Google", "gemini-live": "Google", "gemini-computer-use": "Google", "openrouter": "OpenRouter",
    "ai-gateway": "Vercel AI Gateway", "chatgpt": "OpenAI (ChatGPT)",
}


>>>>>>> linux
# Utterances that act at once when Aura is busy/talking/asking (no debounce, no merge with other pieces).
CONTROL = {"cancel_all", "confirm_yes", "confirm_no", "pause", "resume", "speech_ctl"}
# Also at once (no debounce) while Aura is busy or talking: "¿cómo vas?", "¿qué?".
QUICK = {"status", "repeat"}


# ------------------------------------------------------------------ helpers
def load_env() -> dict[str, str]:
    """The repo's .env (non-empty values only) on top of this environment."""
    env = dict(os.environ)
    if ENV_FILE.is_file():
        for raw in ENV_FILE.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip('"').strip("'")
            if value:
                env[key] = value
            else:
                env.pop(key, None)
    env["PYTHONNOUSERSITE"] = "1"
<<<<<<< nuestro
    env.setdefault("AURA_SPEECH_LANGUAGE", "es")
    return env




=======
    env.setdefault("AURA_STT_LANGUAGE", idioma.main_language())
    env.setdefault("AURA_SPEECH_LANGUAGE", idioma.main_language())
    env.setdefault("AURA_LANGUAGES", ",".join(idioma.configured()))
    return env


>>>>>>> linux
def log_task(line: str) -> None:
    """The activity log: an event in the store (aura_diagnostico reads it there). Only if the store is not
    available does it fall back to the old tasks.log. Crashes still go to gui.log (stderr)."""
    if store is not None:
        try:
            store.event("log", None, line)
            return
        except Exception:  # noqa: BLE001
            pass
    try:
        with open(CONFIG_DIR / "tasks.log", "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


ONE_BLOCK = 250  # an answer up to this long goes to the voice as ONE request (one accent, one breath)
FIRST_MIN = 120  # a longer one: first block cut at a sentence end at or after this, the rest as one more block
_SENT_END = re.compile(r"(?<=[.!?…:;])\s+")


def speech_blocks(text: str, one: int = ONE_BLOCK, first_min: int = FIRST_MIN) -> list[str]:
    """The TTS requests for one spoken answer: [text] if short, else [first sentences >= first_min, the rest]."""
    text = " ".join((text or "").split())
    if len(text) <= one:
        return [text] if text else []
    pos = 0
    for m in _SENT_END.finditer(text):
        if m.start() >= first_min:
            pos = m.start()
            break
    if not pos or pos >= len(text) - 1:
        return [text]  # no sentence end after first_min: one block (never cut inside a sentence)
    return [text[:pos].strip(), text[pos:].strip()]


# Why an utterance went to Aura (utterance event "why"). Only these open/extend the follow-up window when she
# answers: a name-less match of this PC's vocabulary (a video saying its own title) never starts a conversation.
<<<<<<< nuestro
# «conversation» (a follow-up inside the window) and «named_like» re-open it too: the chain goes on as long as he
# keeps answering in time (20/12 22:33: «¿puedes abrirlo?» worked, her answer to it opened nothing, and «¿sabes manejar
# la app?» right after was dropped). The noise gate keeps the TV out and only her name wakes her (solo_nombre), so the
# chain no longer feeds on background talk (20/12 09:43: «a desayunar» -> «Que aproveches»...).
=======
# "conversation" is NOT here: an answer to something said inside the window must not reopen it, or background talk
# chains forever (20/12: «a desayunar» -> «Que aproveches», «Ayer leí ese artículo» -> «¿Y qué te
# pareció?»...). One follow-up after a named request, then her name again — like Alexa/Siri.
# «conversation» (a follow-up inside the window) and «named_like» re-open it too: the chain goes on as long as he keeps
# answering in time («¿puedes abrirlo?» worked, her answer to it opened nothing, and «¿sabes manejar la
# app?» right after was dropped). The noise gate keeps the TV out, so the chain no longer feeds on it.
>>>>>>> linux
FOLLOWUP_WHYS = {"named", "named_like", "conversation", "one_shot", "mic_closed", "confirm", "busy", "speaking",
                 "command", "merge", "typed", "sigue", "duda"}
SIGUE_SI = 0.92  # a name-less line shortly after the window: this sure that it goes on with the conversation = hers
SIGUE_SI_RUIDO = 0.97  # the same with a player sounding or other people talking (then nobody else is asked)
# what a doubtful line may start; a chat reply, a question back or a pause would be answering the room
SIGUE_INTENTS = {"new_task", "modify", "add_step", "quick_answer", "undo", "status", "repeat"}
SIGUE_ORDEN = 0.02  # another subject, but said to an assistant this surely (P of «not for her»): the router decides, too
SIGUE_DUDA = 0.15  # between this and SIGUE_SI the router (one small cheap call) decides; below, not for her
# Her answer says the speech was not for her (a video, the TV, people talking): dropped silently, no voice.
NOT_FOR_ME = re.compile(
    r"\b(?:audio|di[aá]logo|sonido|voces?)\s+de\s+(?:un|una|la|el|algún|alguna)\s+(?:v[ií]deo|pel[ií]cula|serie|"
    r"anime|tele|televisi[oó]n|canci[oó]n|programa|doblaje)|\bno\s+(?:era|es|iba)\s+(?:algo\s+|una\s+petici[oó]n\s+)?"
    r"(?:para\s+m[ií]|dirigid[oa]\s+a\s+m[ií])|\bno\s+(?:era|es)\s+una\s+petici[oó]n", re.I)


def vocab_guard(cloud: str, local: str, vocab: str) -> str:
    """The cloud transcriber gets this PC's names as a hint and sometimes swaps a heard word for one of them
    (a name he said came back as a name from the hint list). Where the local transcript, aligned word by word,
    has another word in that spot and no such name, the local word is kept. Language-free: just alignment."""
    if not cloud or not local or not vocab:
        return cloud
    import difflib
    # her own name is never undone: the hint is right there (20/12 cloud «Hola Aura» became the local
    # «Hola Laura» and he was ignored)
    names = {w for n in vocab.lower().split(",") for w in re.findall(r"\w{3,}", n)} - {"aura"}
    cw = cloud.split()
    key = lambda w: re.sub(r"\W+", "", w.lower())  # noqa: E731
    ck, lk = [key(w) for w in cw], [key(w) for w in local.split()]
    lw = local.split()
    out = list(cw)
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ck, lk, autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 == j2 - j1 and any(k in names for k in ck[i1:i2]) \
                and not any(k in names for k in lk[j1:j2]):
            for n in range(i2 - i1):
                tail = re.search(r"\W*$", cw[i1 + n]).group(0)
                out[i1 + n] = re.sub(r"\W+$", "", lw[j1 + n]) + tail
    return " ".join(out)


# Deleting commands, by their syntax (POSIX and PowerShell/cmd): what follows them is what goes away.
_DELETERS = {"rm", "rmdir", "rd", "del", "erase", "shred", "unlink", "ri", "remove-item"}


def spoken_target(summary: str) -> str:
<<<<<<< nuestro
    """What an approval is about, short enough to say: «Borrar para siempre: ¿lo hago?» alone left him guessing
    WHAT (20/12 22:37: a scratch folder in /tmp). A shell command is never read aloud: only the paths it deletes
    («Borrar para siempre «/tmp/gb»: ¿lo hago?»); the card shows the whole command."""
=======
    """What the approval is about, short enough to say: «Borrar para siempre: ¿lo hago?» alone left him guessing
    WHAT (it was a scratch folder in /tmp). A shell command is never read aloud: only what it deletes."""
>>>>>>> linux
    s = (summary or "").strip()
    if not s.startswith("Ejecutar:"):
        return f" ({s[:60]})" if s else ""
    import shlex
    cmd = s.split(":", 1)[1]
    for sep in ("&&", "||", ";", "|"):
        cmd = cmd.replace(sep, " ; ")
    try:
        toks = [t.strip("'\"") for t in shlex.split(cmd, posix=False)]  # posix=False keeps C:\ paths whole
    except ValueError:
        toks = cmd.split()
    cwd, gone, i = "", [], 0
    while i < len(toks):
        low = toks[i].lower()
        if low in ("cd", "set-location", "sl", "pushd") and i + 1 < len(toks):
            cwd = toks[i + 1]
        if low in _DELETERS or os.path.basename(low) in _DELETERS:
            j = i + 1
            while j < len(toks) and toks[j] != ";":
                t = toks[j]
                switch = t.startswith("-") or (t.startswith("/") and len(t) <= 3 and "/" not in t[1:])  # /s /q
                if not switch:
                    absolute = t.startswith(("/", "~", "\\")) or re.match(r"^[A-Za-z]:", t) or t.startswith("$env:")
                    base = cwd.rstrip("/\\")
                    gone.append(t if absolute or not cwd else f"{base}/{t}")
                j += 1
            i = j
        i += 1
    return f" «{', '.join(gone)[:60]}»" if gone else ""


def _solo_mencion(text: str) -> bool:
    """Her name in the middle of a sentence («luego, lo de la Aura»): he talks ABOUT her, he is not calling her. A
    call puts it first or last («Aura, …», «…, Aura»)."""
    w = re.sub(r"[^\wáéíóúñü ]", " ", (text or "").lower()).split()
    at = [i for i, x in enumerate(w) if x in ("aura", "ura")]
    return bool(at) and all(2 < i < len(w) - 2 for i in at)


def followup_ok(why: str) -> bool:
    """An answer to an utterance that went to her for this reason may open the follow-up window."""
    why = why or ""
    if why.startswith("pending:"):
        why = why.split(":", 1)[1]
    return why.split(":", 1)[0] in FOLLOWUP_WHYS


def sev(kind: str, data=None, text=None, task=None) -> None:
    """store.event that never raises."""
    if store is not None:
        try:
            store.event(kind, data, text, task)
        except Exception:  # noqa: BLE001
            pass


<<<<<<< nuestro
# ------------------------------------------------------------------ brain
=======
>>>>>>> linux
AEC_SOURCE, AEC_SINK = "aura_mic", "aura_out"


def aec_args(settings: dict) -> str:
    """The WebRTC processing of the mic, from the MICRÓFONO settings: noise suppression (normal / strong),
    voice enhancement (automatic gain + low-cut), echo cancellation is the module itself."""
    ns = bool(settings.get("mic.ruido", True))
    strong = ns and bool(settings.get("mic.ruido_fuerte", True))
    boost = bool(settings.get("mic.mejora", True))
    kv = {"webrtc.noise_suppression": ns, "webrtc.experimental_ns": strong, "webrtc.high_pass_filter": True,
          "webrtc.gain_control": boost, "webrtc.experimental_agc": boost, "webrtc.extended_filter": True,
          "webrtc.delay_agnostic": True}
    return 'aec_args="' + " ".join(f"{k}={'true' if v else 'false'}" for k, v in kv.items()) + '"'


def _pactl(*args: str) -> str:
    try:
        return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def real_device(kind: str, settings: dict | None = None) -> str:
    """The real speaker ('sink') or mic ('source') under Aura's filters: the default if it is not one of hers,
    else the one remembered in settings (mic.sink_real / mic.source_real), else the first real one."""
    settings = settings if settings is not None else {}
    key = f"mic.{kind}_real"
    cur = _pactl(f"get-default-{kind}")
    names = [ln.split("\t")[1] for ln in _pactl("list", "short", f"{kind}s").splitlines() if "\t" in ln]
    names = [n for n in names if not n.startswith("aura_") and not n.endswith(".monitor")]
    if cur and cur in names:
        settings[key] = cur
        return cur
    if settings.get(key) in names:
        return settings[key]
    return names[0] if names else ""


def route_all_audio(settings: dict, on: bool) -> None:
    """mic.eco_todo: everything the PC plays goes through Aura's echo canceller (aura_out -> the real speaker),
    so music and videos are removed from the mic like her own voice. Off: back to the real speaker."""
    real = real_device("sink", settings)
    if not real:
        return
    target = AEC_SINK if on else real
    sinks = {ln.split("\t")[1]: ln.split("\t")[0] for ln in _pactl("list", "short", "sinks").splitlines()
             if "\t" in ln}
    if target not in sinks:
        return
    _pactl("set-default-sink", target)
    try:
        streams = json.loads(_pactl("-f", "json", "list", "sink-inputs") or "[]")
    except ValueError:
        streams = []
    for st_ in streams:
        p = st_.get("properties") or {}
        if p.get("media.name") == "Echo-Cancel Playback" or str(p.get("application.process.binary")) in (
                "pacat", "paplay") or "loopback" in str(p.get("media.name", "")).lower():
            continue  # the canceller's own output, Aura's voice, the "escucharme" monitor: never moved
        if str(st_.get("sink")) != sinks[target]:
            _pactl("move-sink-input", str(st_.get("index")), target)


def _aec_modules() -> list[tuple[str, str]]:
    """(id, args) of every echo-cancel module that makes Aura's mic."""
    try:
        out = subprocess.run(["pactl", "list", "short", "modules"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[1] == "module-echo-cancel" and f"source_name={AEC_SOURCE}" in parts[2]:
            rows.append((parts[0], parts[2]))
    return rows


def load_clean_mic(settings: dict | None = None) -> int | None:
    """PipeWire's echo-cancel filter (WebRTC): Aura's own voice (played into its sink) removed from what the ear
    hears, plus noise suppression and voice enhancement as set in MICRÓFONO. A module left by an earlier run is
    kept if its settings match, else replaced. None: no clean mic (echo cancellation off, or it failed).
    Returns the module id when this run loaded it (to unload at exit), 0 when an equal one was already there."""
    settings = settings if settings is not None else {}
    want = aec_args(settings)
    try:
        old = _aec_modules()
        if not settings.get("mic.eco", True):
            route_all_audio(settings, False)
            for mid, _ in old:
                subprocess.run(["pactl", "unload-module", mid], capture_output=True, timeout=5)
            return None
        # pinned to the real devices: with everything routed into aura_out, a canceller that followed the
        # default speaker would feed itself
        sink_m, src_m = real_device("sink", settings), real_device("source", settings)
        pins = ([f"sink_master={sink_m}"] if sink_m else []) + ([f"source_master={src_m}"] if src_m else [])
        if old and all(want in args and all(p in args for p in pins) for _, args in old):
            route_all_audio(settings, bool(settings.get("mic.eco_todo", False)))
            return 0
        for mid, _ in old:
            subprocess.run(["pactl", "unload-module", mid], capture_output=True, timeout=5)
        r = subprocess.run(["pactl", "load-module", "module-echo-cancel", "aec_method=webrtc", want, *pins,
                            f"source_name={AEC_SOURCE}", f"sink_name={AEC_SINK}",
                            "source_properties=device.description=Aura-microfono",
                            "sink_properties=device.description=Aura-voz"],
                           capture_output=True, text=True, timeout=8)
        mid = int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else None
        if mid is not None:
            time.sleep(0.2)
            route_all_audio(settings, bool(settings.get("mic.eco_todo", False)))
        return mid
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


class Ear:
    """ear_worker.py (Silero VAD + Canary) behind a listener / transcriber interface."""

    def __init__(self, env: dict[str, str], on_event):
        self.env = env
        self.on_event = on_event
        self.proc: subprocess.Popen | None = None
        self.ready = False
        self.error = ""
        self.running = False
        self._paused = False
        self.source = ""
        self.closing = False  # Aura is quitting: a dead ear is expected, not respawned

    remoto = ""  # the sound server of whoever is connected from another computer (remoto.py): its mic is heard too

    def usa_remoto(self, server: str) -> None:
        self.remoto = server
        self._send({"remoto": server})

    abierto = False  # the mic is open from the start: what he says while the models load is heard too

    @staticmethod
    def prioridad() -> bool:
        """The user's systemd can give the ear the CPU before anything else (a render, an encode): nice does nothing
        across terminals (autogroup). False where that is not possible: it runs as always."""
        if not shutil.which("systemd-run") or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            return False
        try:
            return subprocess.run(["systemd-run", "--user", "--scope", "-q", "--collect", "-p", "CPUWeight=10000", "--",
                                   "true"], capture_output=True, timeout=4).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def start_process(self, source: str) -> None:
        self.source = source
        cmd = [str(VENV_PY), "-I", str(HERE / "ear_worker.py"), source]
        if self.prioridad():
            import prioridad
            cmd = ["systemd-run", "--user", "--scope", "-q", "--collect", "-p", "CPUWeight=10000",
                   *prioridad.sin_swap(), "--", *cmd]
        env = dict(self.env, AURA_EAR_ABIERTO="1") if self.abierto else self.env
        try:
            self.proc = subprocess.Popen(
                cmd, env=env, text=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
            threading.Thread(target=self._read_err, args=(self.proc,), daemon=True, name="aura-ear-stderr").start()
            first = json.loads(self.proc.stdout.readline() or '{"error": "el oído no arrancó"}')
        except (OSError, ValueError) as exc:
            first = {"error": str(exc)}
        self.ready = bool(first.get("ready"))
        self.error = first.get("error", "")
        if self.ready:
<<<<<<< nuestro
            self._send({"pause": True})
            threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
=======
            if not self.abierto:
                self._send({"pause": True})
            if self.remoto:
                self._send({"remoto": self.remoto})
            threading.Thread(target=self._read, daemon=True).start()
>>>>>>> linux

    def _read(self, proc) -> None:
        for line in proc.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
<<<<<<< nuestro
            bucle.post(partial(self.on_event, m))
        if proc is not self.proc:  # replaced on purpose (MICRÓFONO changes): the new one is already starting
            return
=======
            if m.get("final") and m.get("text"):
                intent.adelanta(m["text"])  # here it may wait; on the interface's thread it froze her pointer
            GLib.idle_add(self.on_event, m)
>>>>>>> linux
        self.ready = False
        try:
            code = proc.wait(3)
        except subprocess.TimeoutExpired:
            code = None
        if not self.closing:  # it died on its own (the PC slept and the mic went away, a crash): say so
            bucle.post(partial(self.on_event, {"died": code}))

    EAR_ERR = re.compile(r"(?i)\b(error|fallo|falló|traceback|exception)\b")

    @classmethod
    def _read_err(cls, proc) -> None:
        """The ear's diagnostics (stderr): every line to gui.log; errors as store events; the end-of-turn
        budget lines ("turno cerrado") as cheap debug events."""
        for line in proc.stderr:
            line = line.rstrip()
            if not line:
                continue
            print(f"ear: {line}", file=sys.stderr, flush=True)
            if cls.EAR_ERR.search(line):
                sev("error", {"where": "oido_worker"}, line[:300])
            elif "turno cerrado" in line:
                sev("ear_debug", None, line[:300])

    def _send(self, obj: dict) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(json.dumps(obj) + "\n")
                self.proc.stdin.flush()
            except OSError:
                pass

    # Listener interface
    def start(self) -> bool:
        if not self.ready:
            self.error = self.error or "el oído no está listo"
            return False
        self.running = True
        self._send({"pause": self._paused})
        return True

    def stop(self) -> None:
        self.running = False
        self._send({"pause": True})

    @property
    def paused(self) -> bool:
        return self._paused

    @paused.setter
    def paused(self, value: bool) -> None:
        self._paused = bool(value)
        if self.running:
            self._send({"pause": self._paused})

    def end_utterance(self) -> None:
        self._send({"end": True})

    def kill(self) -> None:
        self.closing = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


# ------------------------------------------------------------------ the app
def tray_icon_svg(active: bool) -> str:
    """The tray mark, from aura_icon.svg's design (three waves rising into an "A", a small wave as its crossbar),
    simplified for 22 px: no tile, no gradients. Idle: soft, panel-friendly blues; active: bright."""
    if active:
        outer, mid, core, line = ("#7CC4FA", 0.75), ("#8FD3FF", 1.0), ("#1E8FFF", 1.0), "#FFFFFF"
    else:
        outer, mid, core, line = ("#9CC3E0", 0.55), ("#9CC3E0", 0.85), ("#5E95C2", 1.0), "#E8F2FA"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="34 27 188 188">
<path d="M24,160 C58,160 66,150 80,138 C98,120 112,66 128,56 C144,66 158,120 176,138 C190,150 198,160 232,160
C198,160 188,168 174,174 C156,182 142,186 128,186 C114,186 100,182 82,174 C68,168 58,160 24,160 Z"
fill="{outer[0]}" fill-opacity="{outer[1]}"/>
<path d="M40,160 C70,160 78,146 92,134 C106,122 116,86 128,78 C140,86 150,122 164,134 C178,146 186,160 216,160
C186,160 176,166 162,170 C150,174 138,176 128,176 C118,176 106,174 94,170 C80,166 70,160 40,160 Z"
fill="{mid[0]}" fill-opacity="{mid[1]}"/>
<path d="M62,160 C86,160 94,150 104,138 C114,126 120,104 128,98 C136,104 142,126 152,138 C162,150 170,160 194,160
C170,160 160,164 150,166 C142,168 134,169 128,169 C122,169 114,168 106,166 C96,164 86,160 62,160 Z"
fill="{core[0]}" fill-opacity="{core[1]}"/>
<path d="M104,142 C113,134 120,148 128,141 C136,134 143,148 152,142" fill="none" stroke="{line}"
stroke-width="9" stroke-linecap="round"/>
</svg>"""


def load_settings(path: Path | None = None) -> dict:
    """DEFAULTS, then the user's ui.json on top: a value the user chose (e.g. "modo": "auto") always wins over
    the code's default; keys the file lacks get the default."""
    settings = json.loads(json.dumps(DEFAULTS))  # deep copy: lists/dicts in DEFAULTS are never shared
    try:
        saved = json.loads((path or CONFIG_FILE).read_text())
        if isinstance(saved, dict):
            settings.update(saved)
            if "mic.rn_umbral" in saved and "mic.supresor" not in saved and sys.platform != "win32":
                # one strength knob for any suppressor (Linux: his RNNoise setting carries over)
                settings["mic.supresor"] = saved["mic.rn_umbral"]
            if not saved.get("_m_sesion"):  # 120 s was a code default he never chose: the name rule wins
                settings["sesion_s"] = 0
                settings["_m_sesion"] = 1
<<<<<<< nuestro
            if sys.platform == "win32" and not saved.get("_m_webrtc"):
                # 21/12: Windows now runs the Linux chain (WebRTC + DeepFilterNet + gate). The gate/suppressor "off"
                # in his file was the old Windows default written back by setdefault, never his choice.
                for k in ("mic.puerta", "mic.supresor"):
                    settings.pop(k, None)
                settings["mic.motor"] = "webrtc"
                settings["_m_webrtc"] = 1
=======
            for r in settings.get("recent") or []:  # a password said aloud before she knew how to spot one
                if store is not None and isinstance(r, dict) and (c := store.clave_dicha(str(r.get("title") or ""))):
                    r["title"] = r["title"].replace(c, "‹secreto›")
>>>>>>> linux
    except (OSError, ValueError):
        pass
    return settings


<<<<<<< nuestro
=======
_SAVE: dict = {"data": None}
_SAVE_LOCK = threading.Lock()


def _save_work() -> None:
    while True:
        with _SAVE_LOCK:
            data = _SAVE["data"]
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
            real = CONFIG_FILE.resolve()
            tmp = real.with_name(real.name + ".nuevo")
            tmp.write_text(data)
            os.chmod(tmp, (real.stat().st_mode & 0o777) if real.exists() else 0o600)
            os.replace(tmp, real)  # never half a file
        except OSError as exc:
            print("ajustes:", exc, file=sys.stderr)
        with _SAVE_LOCK:
            if _SAVE["data"] is data:
                _SAVE["data"] = None
                return


class ApprovalCard(Gtk.Window):
    """The approval card next to the Drop: what she will do, the risk, Aprobar / Rechazar / Siempre en esta
    sesión / Siempre, and the seconds left. Always on top, does not take the focus when it appears (a click
    gives it the keyboard: Alt+A, Alt+R, Esc = Rechazar). Answered here or by voice, whichever comes first."""

    def __init__(self, on_answer):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.on_answer = on_answer  # fn(approved: bool, always: str | None)  always: None | "session" | "forever"
        self.set_title("Aura: ¿lo hago?")
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_focus_on_map(False)
        self.set_accept_focus(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_resizable(False)
        self.stick()
        self.get_style_context().add_class("au-root")  # opaque, the panel's colours (never the GTK theme grey)
        self.set_size_request(380, -1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for c in ("au-pop", "au-flat", "au-approval"):
            box.get_style_context().add_class(c)
        head = Gtk.Box(spacing=8)
        title = Gtk.Label(label="¿Lo hago?", xalign=0)
        title.get_style_context().add_class("au-headline")
        head.pack_start(title, True, True, 0)
        self.risk = Gtk.Label(xalign=1)
        self.risk.get_style_context().add_class("au-chip")
        self.risk.set_ellipsize(3)
        self.risk.set_max_width_chars(30)
        head.pack_end(self.risk, False, False, 0)
        self.what = Gtk.Label(xalign=0)
        self.what.set_line_wrap(True)
        self.what.set_line_wrap_mode(2)  # Pango.WrapMode.WORD_CHAR
        self.what.set_lines(3)
        self.what.set_ellipsize(3)  # Pango.EllipsizeMode.END after 3 lines
        self.what.set_max_width_chars(46)
        self.what.get_style_context().add_class("au-body")
        row = Gtk.Box(spacing=8)
        self.btn = {}
        for key, text, cls in (("yes", "_Aprobar", "au-primary"), ("no", "_Rechazar", "au-secondary")):
            b = Gtk.Button.new_with_mnemonic(text)
            b.get_style_context().add_class(cls)
            b.connect("clicked", lambda _b, k=key: self._clicked(k))
            row.pack_start(b, False, False, 0)
            self.btn[key] = b
        self.left = Gtk.Label(xalign=1)
        self.left.get_style_context().add_class("au-caption")
        row.pack_end(self.left, False, False, 0)
        always = Gtk.Box(spacing=4)
        for key, text in (("session", "Siempre en esta _sesión"), ("forever", "Siem_pre")):
            b = Gtk.Button.new_with_mnemonic(text)
            b.get_style_context().add_class("au-link")
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.connect("clicked", lambda _b, k=key: self._clicked(k))
            always.pack_start(b, False, False, 0)
            self.btn[key] = b
        self.bar = Gtk.ProgressBar()
        self.total = 1.0
        box.pack_start(head, False, False, 0)
        box.pack_start(self.what, False, False, 0)
        box.pack_start(row, False, False, 2)
        box.pack_start(always, False, False, 0)
        box.pack_start(self.bar, False, False, 0)
        self.add(box)
        self.connect("key-press-event", self._key)
        self.connect("delete-event", lambda *_: (self._clicked("no"), True)[1])
        self.showing = False

    def show_for(self, summary: str, risk: str, always: bool, seconds: float, near=None) -> None:
        self.what.set_text(summary)
        self.risk.set_text(risk[:1].upper() + risk[1:])
        self.risk.set_tooltip_text(risk)
        self.total = max(1.0, float(seconds))
        self.set_left(seconds)
        self.show_all()
        for k in ("session", "forever"):
            self.btn[k].set_visible(always)  # money, credentials, permanent deletion: always asked
        self._place(near)
        self.present_with_time(Gdk.CURRENT_TIME) if False else None  # never steals the focus
        self.showing = True

    def set_left(self, seconds: float) -> None:
        self.left.set_text(f"{int(max(0, seconds))} s · o di «sí» / «no»")
        self.bar.set_fraction(max(0.0, min(1.0, seconds / getattr(self, "total", 1.0) if self.total else 0)))

    def hide_card(self) -> None:
        self.showing = False
        self.hide()

    def _place(self, near) -> None:
        try:
            w, h = self.get_size()
            scr = Gdk.Display.get_default()
            mon = scr.get_monitor_at_window(near.get_window()) if near is not None and near.get_window() else \
                scr.get_primary_monitor() or scr.get_monitor(0)
            geo = mon.get_workarea()
            if near is not None and near.get_visible():
                x, y = near.get_position()
                nw, nh = near.get_size()
                px = x - w - 12 if x - w - 12 >= geo.x else x + nw + 12
                py = y + nh // 2 - h // 2
            else:
                px, py = geo.x + geo.width - w - 24, geo.y + geo.height - h - 24
            self.move(max(geo.x, min(px, geo.x + geo.width - w)), max(geo.y, min(py, geo.y + geo.height - h)))
        except Exception:  # noqa: BLE001
            pass

    def _key(self, _w, ev) -> bool:
        if ev.keyval == Gdk.KEY_Escape:
            self._clicked("no")
            return True
        return False

    def _clicked(self, key: str) -> None:
        if not self.showing:
            return
        self.hide_card()
        self.on_answer(key != "no", key if key in ("session", "forever") else None)


>>>>>>> linux
class App:
    def __init__(self):
        self.env = load_env()
        self.settings = load_settings()
<<<<<<< nuestro
        self.settings.setdefault("mic.puerta", bool(self._chain_settings().get("mic.puerta", True)))  # menu + Ajustes
=======
>>>>>>> linux
        self.aec_module = None
        self.ear = Ear(self.env, self._ear_event)
        self.stt = self.ear
        self_tools.SETTINGS = self.settings
        engine.desktop.ENV.update(self.env)  # MANOS: keys for ver_pantalla etc.
        desktop_comun.SETTINGS = self.settings  # capturas_max / capturas_dia, read live by ver_pantalla
        self_tools.HOOKS["restart"] = self.quit
        self.engine = engine.Engine(self.env, self.settings, self._engine_event, self._engine_confirm)
        self.engine.log = log_task
        router.set_log(log_task)
        self.voice_out = tts.Speaker(self.env, self.settings, lambda on: bucle.post(partial(self._voice_speaking, on)))
        try:  # VOZ: a reason she cannot speak (quota, network): told once, in TEXT (worker thread -> GTK)
            self.voice_out.on_error = lambda msg: bucle.post(partial(self._voice_error, str(msg)))
        except Exception:  # noqa: BLE001
            pass
        self._memoria_start()
        try:  # the agreed voice API: say(text, level, append, tag); older tts.py only has say(text)
            self.tts_v2 = "append" in inspect.signature(self.voice_out.say).parameters
        except (TypeError, ValueError):
            self.tts_v2 = False
        self.engine.can_stream = self._can_stream
        self.aura_level = 0.0
        self._aura_level_pending = False
        try:
            self.voice_out.on_level = self._aura_level  # HUD: Aura's voice level while she talks
            self.voice_out.on_spectrum = lambda bands: self._hud("set_aura_spectrum", bands)  # thread-safe setter
        except Exception:  # noqa: BLE001
            pass
        self.task_ui: dict[str, dict] = {}  # per task: title, steps, spoken text...
        self.confirm_queue: list = []  # (summary, reply, task_id): one visible at a time
        self.confirm_current = None
        self.duck_until = 0.0  # safety: Aura's volume comes back after 3 s whatever happened
        self.one_shot_close_at = 0.0
        self._ear_flags: dict = {}
        self._hud_mode = ""
        self._hud_warned = False
        self.routing = 0  # LLM router calls in flight
        self.part_open = False  # the last piece was a split monologue: wait for the rest
        self._usage_seen: dict = {}
        self._chars_seen = 0
        self.stt_pending = 0
        self.pending_parts: list[str] = []
        self.pending_timer = 0
        self.parts_since = 0.0
        self.voice_speaking = False
<<<<<<< nuestro
        self.tool_busy = False
=======
>>>>>>> linux
        self.voice_quiet_at = 0.0
        self.last_said = ""
        self.conversation_until = 0.0  # a follow-up within this time needs no request words
        self.listener = self.ear
        self.ear_level = 0.0
        self.one_shot = False  # Ctrl+Space with the open mic off: one request, then close
        self.one_shot_deadline = 0.0
        self.speaking_now = False
<<<<<<< nuestro
=======
        self.speaker: subprocess.Popen | None = None
>>>>>>> linux
        self.settings_win: Gtk.Window | None = None

        ICON_DIR.mkdir(exist_ok=True)
        for name, active in (("aura-tray", False), ("aura-tray-active", True)):
            (ICON_DIR / f"{name}.svg").write_text(tray_icon_svg(active))
        new_icon = HERE / "aura_icon.svg"  # the app icon: waves forming an "A"
        (ICON_DIR / "aura.svg").write_text(new_icon.read_text() if new_icon.exists() else theme.app_svg())

        self.companion = Companion(self._confirm_answer, self.stop_all)
        self._win_until, self._win_total = 0.0, 0.0
        bucle.after(150, self._window_tick)  # the pointer's ring: may he talk without her name right now?
        self._start_visuals()
        self.companion.enabled = self.settings["show_buddy"]
        self.companion.follow = self.settings["follow"]
        self.pop = Popover(self)
        self._feed_refresh()
        self._update_live()
<<<<<<< nuestro
        self._build_tray()
        if QT:
            self.hotkey_ok = atajo.registrar(lambda: bucle.post(self.talk), HOTKEY)
        else:
            Keybinder.init()
            self.hotkey_ok = Keybinder.bind(HOTKEY, lambda *_: bucle.post(self.talk))
        bucle.after(200, self._tick)
        # ORQUESTACIÓN: nothing may block the interface thread; any stall > vigia_ms is a store event with its stack
        self.vigia = bucle.vigilar(self._stall, umbral_ms=float(self.settings.get("vigia_ms", 100) or 100))
        # ARCHIVOS: her own file index (buscar.py) is rebuilt in the background, low priority, every 30 min
        bucle.after(20_000, lambda: self._index_tick() and False)
        bucle.after(600_000, self._index_tick)
        self._route_q: queue.SimpleQueue = queue.SimpleQueue()  # stage 0 of the router, in order, off this thread
        threading.Thread(target=self._router_loop, daemon=True, name="aura-ruta").start()
=======
        self._update_sending()
        self._build_tray()
        Keybinder.init()
        self.hotkey_ok = Keybinder.bind(HOTKEY, lambda *_: GLib.idle_add(self.talk))
        import manos
        self.manos = manos.Manos(lambda n: GLib.idle_add(self._escape_para, n))
        GLib.timeout_add(200, self._tick)
>>>>>>> linux
        threading.Thread(target=self._start_services, daemon=True).start()

    def _index_tick(self) -> bool:
        """Her file index: refresh() only looks at its age here and, when due, builds it on its own thread."""
        try:
            import buscar
            buscar.refresh()
        except Exception as exc:  # noqa: BLE001
            log_task(f"índice de archivos: {exc}")
        return True

    def _stall(self, ms: float, stack: str) -> None:
        """The interface thread was stuck ms (called on the watchdog's thread): one store event with where it was
        (the innermost frame of Aura's own code), so it can be found and fixed."""
        files = [ln.strip() for ln in stack.splitlines() if ln.strip().startswith("File ")]
        ours = [ln for ln in files if re.search(r"[\\/]aura[\\/][^\\/]+\.py", ln) and "bucle.py" not in ln]
        where = (ours or files or [""])[-1]
        sev("stall", {"ms": round(ms), "where": where[-200:], "stack": stack[-2000:]},
            f"interfaz bloqueada {ms:.0f} ms: {where[-120:]}")
        log_task(f"  interfaz bloqueada {ms:.0f} ms en {where[-160:]}")

    # ---------------------------------------------------------------- setup
    def _start_visuals(self) -> None:
        """The HUD and the drawing overlay, created here on the GTK thread (both optional)."""
        self.hud = None
        if hud_mod is not None:
            try:
                self.hud = hud_mod.Hud()
                self._cintillo_estilo()
                self.hud.cintillo.on_change = self._hud_sync
                self.companion.desvio = self._al_cintillo
                self.voice_out.on_silent = lambda text: GLib.idle_add(self._sin_sonar, text)
            except Exception as exc:  # noqa: BLE001
                log_task(f"hud: no arrancó: {exc}")
        if overlay_mod is not None:
            try:
                overlay_mod.get()  # its window is created now, on this (the GTK) thread
            except Exception as exc:  # noqa: BLE001
                log_task(f"overlay: no arrancó: {exc}")

    def _build_tray(self) -> None:
        """Left click on her icon opens her panel directly; right click shows the short menu. Mint's XApp
        status icon tells the two clicks apart (an AppIndicator only ever shows a menu: it made three layers,
        tray menu -> "Abrir Aura" -> panel). AppIndicator stays as the fallback. Qt: its own tray (bandeja.py)."""
        if QT:
            self.indicator = bandeja.Bandeja(self)
            return
        menu = self._tray_menu()
        try:
            gi.require_version("XApp", "1.0")
            from gi.repository import XApp

            icon = XApp.StatusIcon.new()
            icon.set_name("aura")
            icon.set_tooltip_text("Aura")
            icon.set_icon_name(str(ICON_DIR / "aura-tray.svg"))
            icon.set_secondary_menu(menu)
            icon.connect("activate", lambda _i, button, _t: button == 1 and self._tray_click())
            self.pop.connect("hide", lambda *_: setattr(self.pop, "hidden_at", time.monotonic()))
            self.indicator = _XAppTray(icon)
            return
        except Exception as exc:  # noqa: BLE001
            log_task(f"bandeja: XApp no disponible ({exc}); uso AppIndicator")
        self._build_tray_appindicator(menu)

    def _tray_click(self) -> None:
        # the click that hides the panel (focus-out) must not reopen it at once
        if time.monotonic() - getattr(self.pop, "hidden_at", 0.0) < 0.4:
            return
        self.pop.toggle()

    def _tray_menu(self):
        menu = Gtk.Menu()
        for text, fn in (("Abrir Aura", self.pop.toggle), ("Hablar (Ctrl+Espacio)", self.talk),
                         ("Detener", self.stop_all), (None, None), ("MODOS", None), (None, None),
                         ("Ajustes", self.open_settings), ("Salir", self.quit)):
            if text is None:
                menu.append(Gtk.SeparatorMenuItem())
                continue
            if text == "MODOS":
                self._build_mode_items(menu)
                continue
            item = Gtk.MenuItem(label=text)
            item.connect("activate", lambda _i, f=fn: f())
            menu.append(item)
        menu.show_all()
        return menu

    def _build_tray_appindicator(self, menu) -> None:
        ind = AppIndicator.Indicator.new("aura", "aura-tray", AppIndicator.IndicatorCategory.APPLICATION_STATUS)
        ind.set_icon_theme_path(str(ICON_DIR))
        ind.set_icon_full("aura-tray", "Aura")
        ind.set_attention_icon_full("aura-tray-active", "Aura trabajando")
        ind.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        ind.set_title("Aura")
        ind.set_menu(menu)
        ind.set_secondary_activate_target(menu.get_children()[0])
        self.indicator = ind

    MODE_LABELS = {"manual": "Modo manual (pregunta todo)", "normal": "Modo normal (pregunta lo sensible)",
                   "auto": "Modo automático (casi no pregunta)"}

    def _build_mode_items(self, menu) -> None:
        self.mode_items: dict = {}
        group = None
        for m in tasks_mod.MODES:
            item = Gtk.RadioMenuItem.new_with_label_from_widget(group, self.MODE_LABELS[m])
            group = item
            item.set_active(self.engine.mode() == m)
            item.connect("toggled", lambda it, mm=m: it.get_active() and self.set_modo(mm))
            menu.append(item)
            self.mode_items[m] = item

    def set_modo(self, mode: str, spoken: bool = False) -> None:
        """manual / normal / auto, from Ajustes, the tray or the voice."""
        if mode not in tasks_mod.MODES:
            return
        changed = self.engine.mode() != mode
        self.settings["modo"] = mode
        if changed:
            self.save()
            log_task(f"  modo: {mode}")
            sev("mode", {"mode": mode}, f"modo {mode}")
        for m, item in (getattr(self, "mode_items", None) or {}).items():
            if item.get_active() != (m == mode):
                item.set_active(m == mode)
        combo = getattr(self, "mode_combo", None)
        if combo is not None and combo.get_active_id() != mode:
            combo.set_active_id(mode)
        self._show_mode()
        if spoken:
            self._reply(textos.t(f"mode_{mode}"))
        elif changed:
            self.companion.set_state("idle", f"Modo {tasks_mod.MODE_ES[mode]}")

    def _show_mode(self) -> None:
        parts = []
        try:
            name, _p, model, _k = self.engine.provider()
            parts.append(f"Motor: {name} ({model})")
            v = self.voice_out.cfg()
            parts.append(f"Voz: {v[0]} ({v[2]})")
        except Exception:  # noqa: BLE001
            pass
        parts.append(f"Modo: {tasks_mod.MODE_ES[self.engine.mode()]}")
        try:
            self.pop.engine_note.set_text(" · ".join(parts))
        except Exception:  # noqa: BLE001
            pass

    SECRET_KEY = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASS)")
    reinicio_at = 0.0  # next look at a pending restart
    mejora_check_at = float("inf")  # next idle mejoras.decide()
    mejora_deciding = False
    rutinas_ui: dict = {}  # replaced per instance in _memoria_start
    media_playing: tuple = ()  # MPRIS players Playing now (refreshed off the GTK thread by _media_loop)
    media_at = 0.0
    pending_why = ""  # why the pieces in pending_parts went to her (the first piece's reason)
    followup_armed = False  # her next silence opens the follow-up window (only after a real exchange)

    def _memoria_start(self) -> None:
        """GTK thread, at startup: what must exist before the first event (cheap, no I/O wait)."""
        self.mejora_check_at = time.monotonic() + 600
        reinicio.al_arrancar()
        self.rutinas_ui = {}  # routine id -> {state, color, name, task, text}: the semáforo
        if store is None:
            return
        try:
            store.add_secrets(v for k, v in self.env.items() if self.SECRET_KEY.search(k))
            sid = store.session()
            store.event("startup", {"session": sid, "modo": self.engine.mode(), "pid": os.getpid()}, "Aura arranca")
            store.subscribe(lambda e: bucle.post(partial(self._semaforo, e)), kinds={"task_state", "improvement"})
        except Exception as exc:  # noqa: BLE001
            print("store:", exc, file=sys.stderr)
        if mejoras is not None:
            mejoras.HOOKS["on_event"] = lambda imp, kind, data: bucle.post(partial(self._mejora_event, imp, kind, data))
            mejoras.HOOKS["setting"] = lambda k, v: bucle.post(partial(self._set_setting, k, v))  # e.g. "delegar"
            try:  # ui.json "mejora_reintentos": retries of a failed mejora before she tells (default 2)
                mejoras.SETTINGS["mejora_retries"] = int(self.settings.get("mejora_reintentos", 2))
            except (TypeError, ValueError):
                pass

    def _rutinas_start(self) -> None:
        """Services thread: the routines reactor (re-attaches jobs a previous Aura left). Its callbacks come from
        its notifier thread and are marshalled to GTK here. The mode table already decided (needs_confirm in the
        engine), so its own permit says yes."""
        if rutinas is None:
            return
        try:
            rutinas.init(notifier=lambda rid, kind, text, data: bucle.post(partial(self._rutina_notice, rid, kind, text, data)),
                         listener=lambda rid, kind, text, data: bucle.post(partial(self._rutina_state, rid, kind, text, data)),
                         permit=lambda cat, summary, task: True,
                         window_hook=getattr(engine.desktop, "window_hook", None))  # MANOS: Wnck window-opened
        except Exception as exc:  # noqa: BLE001
            log_task(f"rutinas: no arrancó: {exc}")

    RUTINA_KINDS = ("done", "failed", "timed_out", "fired", "match", "stalled")
    RUTINA_STATUS = {"queued": "active", "running": "active", "waiting": "waiting", "done": "done",
                     "failed": "failed", "cancelled": "failed", "timed_out": "failed"}

    def _rutina_notice(self, rid, kind: str, text: str, data) -> bool:
        """What a routine wants Aura to know (GTK thread). If its task is still live, it goes into that task's
        conversation (engine.inject kind="rutina"); otherwise it is said as is (level 1, zero LLM tokens).
        A "batch" carries several notices in data["items"]: each one is routed the same way; the ones to say
        are said together in one sentence."""
        data = data if isinstance(data, dict) else {}
        items = data.get("items") if kind == "batch" else None
        if not isinstance(items, list):
            items = [{"id": rid, "kind": kind, "text": text, **data}]
        say = []
        for it in items:
            rid_i, kind_i, text_i = it.get("id"), str(it.get("kind") or ""), str(it.get("text") or "").strip()
            tid = it.get("task")
            log_task(f"  rutina {rid_i} [{kind_i}] {text_i[:200]}")
            sev("rutina_aviso", {"id": rid_i, "kind": kind_i, "task": tid, "state": it.get("state")}, text_i, task=tid)
            if not text_i:
                continue
            t = self.engine.sched.get(tid) if tid else None
            if t is not None and t.active and self.engine.inject(tid, text_i, kind="rutina"):
                continue
            if kind_i in self.RUTINA_KINDS or kind == "batch":
                say.append(text_i)
        if say:
            line = say[0] if len(say) == 1 else textos.t("notices", n=len(say), items="; ".join(say))
            line = engine.clean_speech(line)
            self.last_said = line
            self.companion.say(line)
            self._say(line, level=1, append=True, tag=f"rutina:{rid}")
        return False

    def _rutina_state(self, rid, kind: str, text: str, data) -> bool:
        """Every routine state change (the semáforo): state + color per routine, shown as a step of its task's
        card while that task is live, else as the popover note."""
        data = data if isinstance(data, dict) else {}
        state = str(data.get("state") or kind)
        ui = self.rutinas_ui.setdefault(str(rid), {})
        ui.update({"state": state, "color": data.get("color") or "", "name": data.get("name") or ui.get("name") or rid,
                   "task": data.get("task"), "text": text, "at": time.time()})
        label = f"Rutina {ui['name']}: {text}"[:120]
        status = self.RUTINA_STATUS.get(state, "active")
        step = f"rutina:{rid}"
        tid = ui["task"]
        live = bool(tid) and tid in self._live() and getattr(self.pop, "task", None) is not None
        try:
            if live:
                if not ui.get("step"):
                    ui["step"] = True
                    self.pop.add_step(step, label)
                else:
                    self.pop.rename_step(step, label)
                if status in ("done", "failed"):
                    self.pop.finish_step(step, status == "done")
            else:
                self.pop.engine_note.set_text(label)
        except Exception:  # noqa: BLE001
            pass
        ended = [k for k, v in self.rutinas_ui.items() if v.get("state") in ("done", "failed", "cancelled", "timed_out")]
        for k in ended[:-20]:  # keep the table small
            self.rutinas_ui.pop(k, None)
        return False

    def _set_setting(self, key: str, value) -> bool:
        """A setting changed by another module (mejoras: the preferred agent "delegar"): kept in ui.json."""
        self.settings[key] = value
        self.save()
        return False

    def _memoria_services(self) -> None:
        """Services thread: the memory observer + embedder, and improvements a previous Aura left running."""
        self._rutinas_start()
        try:
            if QT:  # her own menu / Ajustes as a tool
                from ui_qt import interfaz
                interfaz.register(engine.desktop, self)
            else:
                import aura_ui
                aura_ui.register(engine.desktop, self)
        except Exception as exc:  # noqa: BLE001
            log_task(f"aura_ui: no se registró: {exc}")
        try:
            import aura_browser  # fast browser bridge (extension); listed only while connected
            aura_browser.register(engine.desktop)
        except Exception as exc:  # noqa: BLE001
            log_task(f"aura_browser: no se registró: {exc}")
        try:
            import medios  # yt-dlp / gallery-dl downloads (local, no API)
            medios.register(engine.desktop)
        except Exception as exc:  # noqa: BLE001
            log_task(f"medios: no se registró: {exc}")
        try:
            import conectores  # online services by their official APIs (Gmail, GitHub, Notion…)
            conectores.register(engine.desktop)
            if QT:  # Ajustes' Conectores section, imported here: opening Ajustes never waits for the disk
                import conectores.ajustes_qt  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            log_task(f"conectores: no se registró: {exc}")
        try:
            import boveda  # his accounts and cards (system keychain): she types them in, never sees them
            if QT:
                boveda.ABRIR = lambda: bucle.post(lambda: ajustes.abrir(self, seccion="boveda"))
            boveda.register(engine.desktop)
        except Exception as exc:  # noqa: BLE001
            log_task(f"boveda: no se registró: {exc}")
        try:
            import conectores  # online services by their official APIs (Gmail, Calendar, GitHub, Notion…)
            conectores.nucleo.VENTANA = lambda sid="": GLib.idle_add(self.open_connectors, sid)
            conectores.nucleo.AVISO = lambda msg: GLib.idle_add(self._rutina_notice, "conector", "done", msg, {})
            conectores.register(engine.desktop)
        except Exception as exc:  # noqa: BLE001
            log_task(f"conectores: no se registró: {exc}")
        try:
            import reabrir  # what was closed, and how to open it again
            reabrir.register(engine.desktop)
            GLib.idle_add(lambda: reabrir.vigilar() and False)
        except Exception as exc:  # noqa: BLE001
            log_task(f"reabrir: no se registró: {exc}")
        try:
            import cambios  # her own change log (CAMBIOS.md)
            cambios.register(engine.desktop)
        except Exception as exc:  # noqa: BLE001
            log_task(f"cambios: no se registró: {exc}")
        self._canal_start()
        threading.Thread(target=self._media_loop, daemon=True, name="aura-media").start()
        if memory is not None:
            try:
                memory.attach()
            except Exception as exc:  # noqa: BLE001
                log_task(f"memoria: no arrancó: {exc}")
        if mejoras is not None:
            try:
                mejoras.self_locate()  # the project may have been moved/renamed: launcher, venv .pth, location.json
            except Exception as exc:  # noqa: BLE001
                log_task(f"mejoras: self_locate falló: {exc}")
            def recover():
                try:
                    for line in mejoras.recover():
                        log_task(f"mejoras: {line}")
                except Exception as exc:  # noqa: BLE001
                    log_task(f"mejoras: recover falló: {exc}")
                time.sleep(4)  # her voice and the panel first: then «Hecho y aplicado» / what was not told yet
                try:
                    mejoras.renotify(min_age=0)  # outcomes the previous run never told (before the new ones below)
                    for line in mejoras.confirm_applied():  # is the code a mejora left on disk the one running now?
                        log_task(f"mejoras: {line}")
                except Exception as exc:  # noqa: BLE001
                    log_task(f"mejoras: comprobar al arrancar falló: {exc}")
            threading.Thread(target=recover, daemon=True, name="aura-mejoras-recover").start()

    # ---------------------------------------------------------------- MEMORIA: semáforo and self-improvement
    def _semaforo(self, ev: dict) -> bool:
        """Store subscription (task_state / improvement), on the GTK thread: the visible task state follows
        the event log at once (tasks and improvements)."""
        self.semaforo_last = ev
        self._pop_refresh()
        self._hud_sync()
        return False

<<<<<<< nuestro
    MEJORA_SAY = {"started": "Empiezo a mejorar mi código: {reason}."}  # outcomes come ready in data["say"]
    # the semáforo of a mejora: every state change goes to the conversation (silent line); outcomes are spoken
    MEJORA_FEED = {"waiting", "resumed", "fallback", "retrying", "finished", "cancelled", "restarting", "apply_retry",
                   "waiting_restart", "applied", "failed", "reverted"}
=======
    MEJORA_SAY = {"started": "improve_started", "finished": "improve_finished",  # keys of textos.py
                  "failed": "improve_failed", "reverted": "improve_reverted"}
>>>>>>> linux

    def _mejora_event(self, imp, kind: str, data: dict) -> bool:
        """mejoras.HOOKS["on_event"] (via bucle.post). Never raises: a lost semáforo is what failed before."""
        try:
            self._mejora_event_do(imp, kind, data)
        except Exception as exc:  # noqa: BLE001
            log_task(f"  mejora m{imp} [{kind}]: no pude mostrarlo: {type(exc).__name__}: {exc}")
        return False

    def _mejora_event_do(self, imp, kind: str, data: dict) -> None:
        """Outcomes (data["say"]: «Hecho y aplicado: …», what failed and what next) are spoken and marked told;
        other state changes are a silent line in the conversation; thinking/tool/file_edited… only the note."""
        data = data if isinstance(data, dict) else {}
        text = engine.clean_speech(str(data.get("text") or ""))
        tag = str(data.get("tag") or f"m{imp}")
        log_task(f"  {data.get('job') or 'mejora'} {tag} [{kind}] {text[:200]}")
        if kind == "question":
            self._agente_pregunta(tag, data)
            return False
        if data.get("job") == "encargo":  # a delegated job (not Aura's own code): its result is what matters
            if kind in ("finished", "failed"):
                result = engine.clean_speech(str(data.get("result") or text or ""))
                head = textos.t("job_done" if kind == "finished" else "job_failed", tag=tag)
                line = head + (f": {result[:220].rstrip('. ')}." if result else ".")
                self.companion.say(line)
                self._say(line, level=1, append=True, tag=f"encargo:{tag}")
            elif text:
                try:
                    self.pop.engine_note.set_text(f"Encargo {tag}: {text[:140]}")
                except Exception:  # noqa: BLE001
                    pass
<<<<<<< nuestro
            return
        say = engine.clean_speech(str(data.get("say") or ""))
        if kind == "started":
            reason = str(data.get("reason") or "") or text.split(":", 1)[-1].strip()
            line = self.MEJORA_SAY[kind].format(reason=reason[:90].rstrip(". ")).replace(": .", ".")
            if not self.engine.busy:  # asked in a task: the task's own answer says it
=======
            return False
        if kind in self.MEJORA_SAY:
            reason = ""
            if kind == "started":
                reason = str(data.get("reason") or "") or text.split(":", 1)[-1].strip()
            line = textos.t(self.MEJORA_SAY[kind], reason=reason[:90].rstrip(". ")).replace(": .", ".")
            if kind == "failed" and text:  # never «falló» alone: why, in its own words (max turns, tests…)
                why = re.sub(r"\(\d+ archivos? los cambió otro[^)]*\)", "", text.split("no terminó bien", 1)[-1])
                why = why.strip(" .:()")
                if re.search(r"max(imum)? turns", why, re.I):
                    why = textos.t("out_of_turns")
                line = textos.t("improve_failed_why", imp=imp, why=why[:160].rstrip(". "))
            if kind == "started" and data.get("solo") and not self._mejora_quiet():
                # she decided it alone and he is talking or recording: the work can run, the voice stays out
                log_task(f"  mejora {tag}: no la anuncio, le estás hablando")
                try:
                    self.pop.engine_note.set_text(line[:140])
                except Exception:  # noqa: BLE001
                    pass
                return False
            if kind == "finished" and data.get("needs_restart") and self.engine.mode() == "auto":
                # told once, when it is true and he can answer: after the restart (_reinicio_aviso)
                self._mejora_restart_offer(imp, str(data.get("result") or ""))
                try:
                    self.pop.engine_note.set_text("Terminé la mejora. Me reinicio cuando no estemos hablando.")
                except Exception:  # noqa: BLE001
                    pass
                return False
            if kind == "reverted" and text:
                self.companion.say(text)
            elif kind != "started" or not self.engine.busy:  # asked in a task: the task's own answer says it
>>>>>>> linux
                self.companion.say(line)
                self._say(line, level=1, append=True, tag=f"mejora:{imp}")
<<<<<<< nuestro
            else:
                self._mejora_feed(imp, line)
        elif say:  # an outcome: spoken once, in the conversation, and marked told (else renotify repeats it)
            self.companion.say(say)
            self._say(say, level=1, append=True, tag=f"mejora:{imp}")
            threading.Thread(target=self._mejora_told, args=(imp,), daemon=True).start()
        elif kind in self.MEJORA_FEED and text:
            self._mejora_feed(imp, text)
=======
            if kind == "finished" and data.get("needs_restart"):
                self._mejora_restart_offer(imp, str(data.get("result") or ""))
>>>>>>> linux
        elif text:
            try:
                self.pop.engine_note.set_text(f"Mejora m{imp}: {text[:140]}")
            except Exception:  # noqa: BLE001
                pass
        if kind in ("finished", "apply_retry") and data.get("needs_restart"):
            self._mejora_restart_offer(imp, again=kind == "apply_retry")

    def _mejora_feed(self, imp, text: str) -> None:
        """A state change of a mejora as a silent line of the conversation (the semáforo; nothing is spoken)."""
        sev("say", {"level": 2, "append": False, "silent": True, "mejora": imp}, text, task=f"mejora:{imp}")
        self._feed_soon()
        try:
            self.pop.engine_note.set_text(f"Mejora m{imp}: {text[:140]}")
        except Exception:  # noqa: BLE001
            pass

<<<<<<< nuestro
    @staticmethod
    def _mejora_told(imp) -> None:
        try:
            mejoras.mark_told(imp)
        except Exception:  # noqa: BLE001
            pass

    def _mejora_restart_offer(self, imp, again: bool = False) -> None:
        """A verified mejora changed code: restart at the next quiet moment (normal/auto: it was asked for or
        approved when it started); manual asks first (never alone). confirm_applied() then says «Hecho y aplicado»."""
        if self.engine.mode() != "manual":
            self._mejora_restart_arm(imp, 60 if again else 0)  # again: give whatever failed a minute
=======
    def _agente_pregunta(self, tag: str, data: dict) -> None:
        """An agent working for her asks something: she answers from what she knows (a reading-only task); only what
        the user alone can decide is asked aloud, and whatever they answer goes to the agent (encargo decir)."""
        q = str(data.get("question") or "")
        prompt = (f"[Un agente que trabaja para ti ({tag}: {str(data.get('reason') or '')[:160]}) te pregunta esto y espera. "
                  f"Contéstale por escrito, breve y concreto, con lo que sabes o puedas mirar y leer; las decisiones "
                  f"técnicas tómalas tú. Si solo el usuario puede saberlo o decidirlo, contesta únicamente [usuario] y la "
                  f"pregunta en una frase corta, en el idioma del usuario.] {q}")
        t = self.engine.submit(prompt, "parallel", "claude")
        self.companion.say(f"{tag}: {q[:200]}")
        if t is None:
            self._agente_respuesta(tag, f"[usuario] {q}")
            return
        self.task_ui[t.id] = {"title": f"{tag}: {q[:60]}", "t0": time.monotonic(), "steps": {}, "n": 0,
                              "source": "claude", "spoken": [], "acked": False, "live": True, "agente": tag, "pregunta": q}
        self._pop_refresh()

    def _agente_respuesta(self, tag: str, answer: str) -> None:
        if answer.lstrip().startswith("[usuario]"):
            line = engine.clean_speech(answer.split("[usuario]", 1)[1])
            self.companion.say(line)
            self._say(line, level=1, append=True, tag=f"pregunta:{tag}")
            return
        threading.Thread(target=mejoras.hablar, args=(tag, answer), daemon=True).start()

    def _mejora_restart_offer(self, imp, result: str = "") -> None:
        """A finished improvement changed code: auto restarts by itself when nobody talks; manual/normal ask first."""
        what = reinicio.frase(engine.clean_speech(result))
        decir = textos.t("restarted_with", what=what) if what else textos.t("restarted")
        if self.engine.mode() == "auto":
            reinicio.pedir(f"mejora:{imp}", decir)
            log_task(f"  mejora m{imp}: me reinicio cuando no estemos hablando")
>>>>>>> linux
            return

        def reply(ok: bool) -> None:
            if ok:
<<<<<<< nuestro
                self._mejora_restart_arm(imp, 60 if again else 0)
            else:
                threading.Thread(target=mejoras.apply_declined, args=(imp,), daemon=True).start()
        self._engine_confirm(f"Reiniciarme para aplicar la mejora m{imp}", reply, None,
=======
                reinicio.pedir(f"mejora:{imp}", decir, pronto=True)
        self._engine_confirm(f"Reiniciarme para usar la mejora m{imp}", reply, None,
>>>>>>> linux
                             {"cat": "automodificacion", "risk": "para usar la mejora tengo que reiniciarme",
                              "always": False, "tool": "aura_reiniciar"})

    def _mejora_restart_arm(self, imp, delay: float = 0) -> None:
        self.mejora_restart = imp
        self.mejora_restart_since = time.monotonic()
        self.mejora_restart_after = time.monotonic() + delay
        self.mejora_restart_told = False
        log_task(f"  mejora m{imp}: me reinicio en el próximo momento tranquilo")

    def _idle_now(self) -> bool:
        return not (self.engine.busy or self.routing or self.confirm_current is not None or self.confirm_queue
                    or self.speaking_now or self.stt_pending or self.pending_parts or self.voice_speaking
                    or self.voice_out.speaking or getattr(self.voice_out, "busy", False)  # queued, not sounding yet
                    or self._cintillo_vivo())  # he is reading her

<<<<<<< nuestro
    def _mejora_restart_ctx(self) -> dict:
        """What mejoras.restart_due() needs to pick the moment (never during a task, a question or her voice)."""
        try:
            jobs = len(mejoras._active())
        except Exception:  # noqa: BLE001
            jobs = 0
        return {"busy": bool(self.engine.busy or self.routing or self._real_busy()),
                "confirm": self.confirm_current is not None or bool(self.confirm_queue),
                "she_speaking": bool(self.voice_speaking or self.voice_out.speaking),
                "user_speaking": bool(self.speaking_now or self.stt_pending or self.pending_parts),
                "in_conversation": time.monotonic() < self.conversation_until, "jobs": jobs,
                "last_talk": float(getattr(self, "_last_for_aura", 0) or 0)}

    def _mejora_restart_due(self) -> None:
        """Every tick: a pending restart for a finished mejora (with a deadline: restart_due), a restart that never
        happened (still this process 90 s later), and what was not told yet (renotify, every 2 min)."""
        now = time.monotonic()
        if now > getattr(self, "mejora_notify_at", 0.0):
            self.mejora_notify_at = now + 120
            threading.Thread(target=lambda: mejoras.renotify(min_age=90), daemon=True,
                             name="aura-mejoras-avisos").start()
        wait = getattr(self, "mejora_restart_wait", None)
        if wait and now > wait[1]:  # the restart was launched long ago and we are still here: it did not happen
            self.mejora_restart_wait = None
            self._mejora_restart_missed(wait[0], "lancé el reinicio pero sigo en el mismo proceso (mira gui.log)")
        if self.mejora_restart is None or getattr(self, "mejora_restart_checking", False) \
                or now < getattr(self, "mejora_restart_after", 0.0):
            return
        ok, _why = mejoras.restart_due(self._mejora_restart_ctx())
        if not ok:
            since = getattr(self, "mejora_restart_since", now)
            if not getattr(self, "mejora_restart_told", False) and now - since > 1800:
                self.mejora_restart_told = True  # half an hour without a quiet moment: say it once
                line = (f"La mejora m{self.mejora_restart} está lista, pero no encuentro un momento tranquilo para "
                        "reiniciarme y aplicarla; dime «reiníciate» cuando te venga bien.")
                self._mejora_feed(self.mejora_restart, line)
                self._say(line, level=1, append=True, tag=f"mejora:{self.mejora_restart}")
            return
        imp = self.mejora_restart
        self.mejora_restart_checking = True

        def check():
            try:
                good, err = mejoras.restart_precheck()  # all her code compiles (the restart scripts refuse otherwise)
            except Exception as exc:  # noqa: BLE001
                good, err = False, f"no pude comprobar mi código ({exc})"
            bucle.post(partial(self._mejora_restart_go, imp, good, err))
        threading.Thread(target=check, daemon=True, name="aura-mejoras-reinicio").start()
=======
    def _reinicio_due(self) -> None:
        """On the tick: a restart somebody asked for (an improvement, him, Claude Code) happens when it cuts nobody."""
        now = time.monotonic()
        if now < self.reinicio_at:
            return
        self.reinicio_at = now + 0.5
        d = reinicio.pendiente()
        if d is None:
            self._reinicio_espera = None
            return
        if str(d.get("por") or "").startswith("mejora") and not d.get("pronto") and mejoras is not None \
                and mejoras.active_rows():
            self.reinicio_at = now + 10  # other agents are working for her: one restart when they finish, not one each
            return
        espera = getattr(self, "_reinicio_espera", None)
        if espera is None:
            espera = self._reinicio_espera = reinicio.Espera()
            log_task(f"  reinicio pedido por {d.get('por')}: espero a que no estemos hablando")
        if not espera.libre(now, not self._idle_now(), self.conversation_until, bool(d.get("pronto"))):
            return
        self.reinicio_at = now + 30  # the script takes over; if it refuses (a syntax error), look again later
        sev("restart", {"por": d.get("por")}, "me reinicio")
        try:
            subprocess.Popen(["bash", str(Path(__file__).resolve().parent / "restart_aura.sh")], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        except OSError as exc:
            log_task(f"  no pude reiniciarme: {exc}")

    def _reinicio_aviso(self) -> bool:
        """She is back and can hear him: say it now, once."""
        text = reinicio.aviso()
        if text:
            self.companion.say(text)
            self._say(text, level=1, append=True, tag="reinicio")
        return False

    def _last_spoke(self) -> float:
        """Unix time of the last utterance that was for her (0 if never), also from before a restart."""
        last = getattr(self, "_last_for_aura", None)
        if last is None:
            self._session_open()
            last = getattr(self, "_last_for_aura", 0) or 0
        return float(last or 0)
>>>>>>> linux

    def _mejora_restart_go(self, imp, good: bool, err: str) -> bool:
        self.mejora_restart_checking = False
        if self.mejora_restart != imp:
            return False
        if not good:
            self.mejora_restart = None
            self._mejora_restart_missed(imp, err)
            return False
        ok, _why = mejoras.restart_due(self._mejora_restart_ctx())
        if not ok:
            return False  # he started talking meanwhile: still armed, the next quiet moment
        self.mejora_restart = None
        log_task(f"  mejora m{imp}: me reinicio para aplicarla")
        sev("restart", {"improvement": imp, "why": "mejora"}, "reinicio para aplicar una mejora")

        def go():  # off the interface thread: the DB write + flush and launching the restart script
            try:
                mejoras.mark_restarting(imp)  # counted: after the restart, confirm_applied() knows it was tried
            except Exception as exc:  # noqa: BLE001
                log_task(f"  mejora m{imp}: no pude anotar el reinicio: {exc}")
            bucle.post(partial(self._mejora_restart_launched, imp, sistema.reiniciar()))
        threading.Thread(target=go, daemon=True, name="aura-mejoras-reinicio").start()
        return False

    def _mejora_restart_launched(self, imp, ok: bool) -> bool:
        if ok:  # if this process is still here in 90 s, the restart did not happen (_mejora_restart_due)
            self.mejora_restart_wait = (imp, time.monotonic() + 90)
        else:
            self._mejora_restart_missed(imp, "no pude lanzar el reinicio")
        return False

    def _mejora_restart_missed(self, imp, why: str) -> None:
        def work():
            try:
                if mejoras.restart_missed(imp, why):
                    pass  # its apply_retry event arms the restart again
            except Exception as exc:  # noqa: BLE001
                log_task(f"  mejora m{imp}: {exc}")
        threading.Thread(target=work, daemon=True, name="aura-mejoras-reinicio").start()

    def _mejora_check(self, why: str) -> None:
        """After a failed task, or every ~10 idle minutes: mejoras.decide(mode) off the GTK thread (it may read
        the membership usage). start (auto) / propose (ask) / none."""
        if mejoras is None or getattr(self, "mejora_deciding", False):
            return
<<<<<<< nuestro
        if not mejoras.puede_empezar(float(getattr(self, "_last_for_aura", 0) or 0), time.time(),
                                     self.settings.get("mejora_silencio_min", 15)):
            # he is with her (talking, recording): never start or ask about a self-improvement now (20/12 12:55
=======
        if not self._mejora_quiet():
            # he is with her (talking, recording): never start or ask about a self-improvement now (20/12
>>>>>>> linux
            # one started mid-recording); look again later
            self.mejora_check_at = time.monotonic() + 300
            return
        self.mejora_deciding = True
        self.mejora_check_at = time.monotonic() + 600
        mode = self.engine.mode()

        def work():
            try:
                dec = mejoras.decide(mode)
            except Exception as exc:  # noqa: BLE001
                dec = {"action": "none", "proposal": None, "why": f"error: {exc}"}
            bucle.post(partial(self._mejora_decided, dec, why))

        threading.Thread(target=work, daemon=True, name="aura-mejoras-decide").start()

    def _mejora_decided(self, dec: dict, why: str = "") -> bool:
        self.mejora_deciding = False
        action, p = dec.get("action"), dec.get("proposal") or {}
        log_task(f"  mejoras.decide ({why}): {action} — {dec.get('why', '')}")
        if action == "start" and p:
            self._mejora_start(p, auto=True)  # its "started" event says it in one sentence
        elif action == "propose" and p:
            def reply(ok: bool) -> None:
                if ok:
                    self._mejora_start(p, auto=False)
                else:
                    threading.Thread(target=self._mejora_handled, args=(p,), daemon=True).start()
            self._engine_confirm(f"Mejorar mi código: {p.get('reason', '')}", reply, None,
                                 {"cat": "automodificacion",
                                  "risk": f"quiero mejorar mi código ({str(p.get('reason', ''))[:80]})",
                                  "always": False, "tool": "mejora"})
        return False

    @staticmethod
    def _mejora_handled(p: dict) -> None:
        try:
            mejoras.mark_handled(p["signature"])
        except Exception:  # noqa: BLE001
            pass

    def _mejora_start(self, p: dict, auto: bool) -> None:
        def work():
            try:
                imp = mejoras.start_proposal(p, on_event=None, auto=auto)  # None: HOOKS["on_event"] gets the events
                log_task(f"  mejora m{imp} empezada ({'por mi cuenta' if auto else 'aprobada'})")
            except Exception as exc:  # noqa: BLE001  (RuntimeError in Spanish: budget, one at a time…)
                bucle.post(partial(self._mejora_refused, str(exc)))
        threading.Thread(target=work, daemon=True, name="aura-mejoras-start").start()

    def _mejora_refused(self, msg: str) -> bool:
        log_task(f"  mejora no empezada: {msg}")
        try:
            self.pop.engine_note.set_text(f"Mejora no empezada: {msg[:140]}")
        except Exception:  # noqa: BLE001
            pass
        return False

    def _start_services(self) -> None:
        self._memoria_services()
<<<<<<< nuestro
        # Aura acts through the desktop APIs: the old screenshot brain is not started.
        bucle.post(partial(self._engine_ready, self.engine.ready()))
=======
        # before she says she is back: whoever is connected from another computer hears that too
        self.remoto = remoto.Remoto(self.settings, self.ear.usa_remoto, self._remoto_cambio)
        self.remoto.start()
        GLib.idle_add(self._engine_started, self.engine.ready())
>>>>>>> linux
        self.aec_module = load_clean_mic(self.settings)
        clean = self.aec_module is not None
        self.voice_out.device = AEC_SINK if clean else ""
        warm = getattr(self.voice_out, "warm", None)
        if warm is not None:  # Gemini TLS + the "voy"/"vale" clips, in the background
            try:
                warm()
            except Exception as exc:  # noqa: BLE001
                log_task(f"voz: warm falló: {exc}")
<<<<<<< nuestro
        if not os.environ.get("AURA_SIN_MICRO"):  # tests: the whole app without opening the microphone
            self.ear.start_process(self._ear_source(clean))
=======
        self.ear.abierto = bool(self.settings.get("open_mic", True))
        self.ear.start_process(self._ear_source(clean))
>>>>>>> linux
        a11y = getattr(engine.desktop, "enable_a11y", None)
        if a11y is not None:  # browsers expose their pages to AT-SPI (D-Bus, off the GTK thread: this thread)
            try:
                log_task(f"a11y: {a11y()}")
            except Exception as exc:  # noqa: BLE001
                log_task(f"a11y: falló: {exc}")
<<<<<<< nuestro
        bucle.post(self._send_vocab)
        bucle.post(self._stt_started)
=======
        GLib.idle_add(self._send_vocab)
        GLib.idle_add(self._stt_started)
        GLib.idle_add(lambda: self.ear._send({"idle_short": int(self.settings.get("stt_idle_corto", 4))}) and False)
        intent.warm_seguir()
>>>>>>> linux
        # Open the HTTPS connections now (TLS only, no request): the first order does not pay for them.
        if not self.engine.ready():
            self.engine.warm()
            router.warm(self.engine.router_cfg())
<<<<<<< nuestro
            bucle.post(self._send_vocab)  # the names warm() just gathered (the first round had none yet)
=======
        t = threading.Timer(90, mejoras.precalentar)  # who can improve her: known before he asks
        t.daemon = True
        t.start()

    @staticmethod
    def _remoto_cambio(d: dict) -> None:
        """Somebody connected from another computer, or left (remoto.py, its own thread)."""
        log_task("a distancia: " + (f"conectado; sonido {'sí' if d['sonido'] else 'no'}, micrófono "
                                    f"{'sí' if d['micro'] else 'no'}" if d["cliente"] else "nadie conectado"))
        sev("remoto", d)
>>>>>>> linux

    VOCAB_ORDER = {"en la barra de tareas": 0, "ventana abierta": 1, "web abierta en una pestaña": 2,
                   "app instalada": 3}
    VOCAB_PEOPLE = ["Aura", "Claude Code"]  # + perfil.nombres() and the company (perfil.json: data, not code)

    # ---------------------------------------------------------------- MICRÓFONO: what the ear hears
    def _mic_settings(self, inner, section, switch) -> None:
        section("MICRÓFONO (lo que oye Aura)")
        for k in ("mic.eco", "mic.ruido", "mic.ruido_fuerte", "mic.mejora"):
            self.settings.setdefault(k, True)
        self.settings.setdefault("mic.puerta", bool(self._chain_settings().get("mic.puerta", True)))
        # off by default: with music always in the canceller's reference, WebRTC treats every moment as double
        # talk and suppresses his voice too (he had to shout and could not talk over her)
        self.settings.setdefault("mic.eco_todo", False)
        apply_now = lambda _v: bucle.post(lambda: (self._mic_apply(), False)[1])  # noqa: E731
        switch("Cancelación de eco", "mic.eco", apply_now,
               "Quita su propia voz de lo que oye. Apágala solo para probar.")
        switch("Quitar también la música y los vídeos del PC", "mic.eco_todo",
               lambda v: threading.Thread(target=route_all_audio, args=(
                   self.settings, bool(v) and bool(self.settings.get("mic.eco", True))), daemon=True).start(),
               "Todo lo que suena en el PC pasa por el cancelador de eco: Aura no confunde la letra de una "
               "canción o un vídeo con tu voz. Se oye igual, por tus mismos altavoces.")
        switch("Supresor de ruido", "mic.ruido", apply_now,
               "Supresor neuronal (DeepFilterNet) más el de WebRTC: ventilador, calle, teclado, eco del cuarto.")
        switch("Puerta de ruido", "mic.puerta", lambda v: self.mic_param("mic.puerta", int(bool(v))),
               "Corta todo lo que llega más bajo que el umbral: la tele, gente lejos. Solo pasa la voz cerca "
               "del micrófono. Súbele el umbral si aún entra la tele; bájalo si te corta a ti.")
        switch("Supresor de ruido fuerte", "mic.ruido_fuerte", apply_now,
               "Más agresivo con ruidos de fondo continuos.")
        switch("Mejora de voz", "mic.mejora", apply_now,
               "Ganancia automática y corte de graves: tu voz llega clara aunque hables bajo o lejos.")
        for k in ("remoto.sonido", "remoto.micro"):
            self.settings.setdefault(k, True)
        switch("Oír este PC a distancia", "remoto.sonido", None,
               "Con Chrome Remote Desktop, lo que suena aquí (su voz, los vídeos) se oye donde estés.")
        switch("Hablarle a distancia", "remoto.micro", None,
               "Con Chrome Remote Desktop, Aura escucha el micrófono del computador desde el que te conectas.")
        from popover import MIC_KNOBS, mic_knob
        for key, name, lo, hi, step, unit in MIC_KNOBS:
            mic_knob(inner, self, key, name, lo, hi, step, unit)
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Escucharme en tiempo real", "au-body"), False, False, 0)
        col.pack_start(label("Oyes tu voz tal como le llega, ya limpia. Mientras está activo, Aura no te "
                             "transcribe ni responde. Con altavoces puede acoplarse: usa audífonos.", ("au-caption",),
                             wrap=True), False, False, 0)
        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        sw.set_active(bool(getattr(self, "_monitor_want", False)))
        sw.connect("notify::active", lambda s, _p: s.get_active() != bool(getattr(self, "_monitor_want", False))
                   and self._mic_monitor(s.get_active()))
        self.monitor_switch_settings = sw
        row.pack_start(col, True, True, 0)
        row.pack_end(sw, False, False, 0)
        inner.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=8)
        prev_b = Gtk.Button(label=textos.ui("◀ Anterior"))
        last_b = Gtk.Button(label=textos.ui("▶ Repetir mi última frase"))
        self._utt_label = opt_label("", ("au-caption",), wrap=True)
        prev_b.connect("clicked", lambda _b: self._play_heard(+1))
        last_b.connect("clicked", lambda _b: self._play_heard(0))
        row.pack_start(last_b, False, False, 0)
        row.pack_start(prev_b, False, False, 0)
        inner.pack_start(row, False, False, 0)
        inner.pack_start(self._utt_label, False, False, 0)

    def _mic_apply(self) -> None:
        """Rebuild the mic filter with the new settings, live: the filter is reloaded and the ear restarted on it
        (about 3 s without hearing); Aura herself keeps running."""
        self.save()
        if getattr(self, "_mic_reloading", False):
            return
        self._mic_reloading = True
        monitor_on = bool(getattr(self, "_monitor_want", False))
        self._mic_monitor(False, keep_switch=monitor_on)  # the filter changes; his live test stays on

        def work():
            try:
                old = self.ear.proc
                if old is not None and old.poll() is None:
                    old.terminate()
                    try:
                        old.wait(3)
                    except subprocess.TimeoutExpired:
                        old.kill()
                mod = load_clean_mic(self.settings)
                self.aec_module = mod
                clean = mod is not None
                self.voice_out.device = AEC_SINK if clean else ""
                if not os.environ.get("AURA_SIN_MICRO"):  # tests: the whole app without opening the microphone
                    self.ear.start_process(self._ear_source(clean))
            except Exception as exc:  # noqa: BLE001
                log_task(f"micrófono: no pude aplicar los cambios: {exc}")
            bucle.post(done)

        def done():
            self._mic_reloading = False
            self._ear_flags = {}
            self._ear_configured = False
            self._send_vocab()
            if self.settings.get("open_mic") and self.ear.ready:
                self._start_listening()
            if monitor_on:
                self._mic_monitor(True, tries=8)  # the new mic source may take a moment to appear
            log_task(f"micrófono: filtros aplicados ({aec_args(self.settings)})")
            return False

        threading.Thread(target=work, daemon=True, name="aura-mic-apply").start()

    def mic_toggle(self, key: str, on: bool) -> None:
        """A filter switch (menu or settings): saved and applied at once."""
        if bool(self.settings.get(key, True)) == bool(on):
            return
        if key == "mic.puerta":  # the gate is a live knob of the running filter (Linux) / of the ear (Windows)
            self.mic_param(key, int(bool(on)))
            return
        self.settings[key] = bool(on)
        self._mic_apply()

    def _ear_source(self, clean: bool) -> str:
        """Start (or restart) the neural noise suppressor on top of the echo-cancelled mic; the source the ear
        and the live test use. Worker thread (it waits for the filter to appear)."""
        if sys.platform == "win32":  # Windows: the system's voice processor cancels the echo (aec_win.py)
            # MICRÓFONO on Windows: «Supresor de ruido» = the voice processor's noise suppressor, «Mejora de voz» =
            # the ear's high-pass (rumble/hum out; its automatic gain stays off: it raised her echo as much as his
            # voice). «Supresor fuerte» has no Windows equivalent and Ajustes says so.
            # mic.motor "webrtc" (default, 21/12): the Linux chain, WebRTC (echo + noise + high-pass + gain as
            # aec_args sets them there) with Aura's own sound as reference (all the PC's with mic.eco_todo), then
            # DeepFilterNet and the gate in the ear. "windows": the system's voice processor as before.
            webrtc = self.settings.get("mic.motor", "webrtc") == "webrtc"
            boost = bool(self.settings.get("mic.mejora", True))
            self.ear.env = dict(self.ear.env, AURA_MIC_NS="1" if self.settings.get("mic.ruido", True) else "0",
                                AURA_MIC_HPF="0" if webrtc else "1" if boost else "0",
                                AURA_MIC_AGC="1" if webrtc and boost else "0",
                                AURA_MIC_MOTOR="webrtc" if webrtc else "windows",
                                AURA_MIC_REF="todo" if self.settings.get("mic.eco_todo", False) else "proceso",
                                AURA_REF_PID=str(os.getpid()), AURA_MIC_WEBRTC_HPF="1",
                                AURA_MIC_CADENA=json.dumps(self._chain_settings()))
            return "eco:" if self.settings.get("mic.eco", True) else ""
        chain = getattr(self, "mic_chain", None)
        if chain is None and mic_chain is not None:
            chain = self.mic_chain = mic_chain.Chain()
        if chain is not None:
            chain.stop()
        if clean and chain is not None and self.settings.get("mic.ruido", True) and chain.start(self.settings):
            log_task("micrófono: supresor de ruido neuronal activo")
            return mic_chain.SOURCE
        return AEC_SOURCE if clean else ""

    def _heard_source(self) -> str:
        chain = getattr(self, "mic_chain", None)
        if chain is not None and chain.running():
            return mic_chain.SOURCE
        return AEC_SOURCE if self.aec_module is not None else "@DEFAULT_SOURCE@"

    def mic_param(self, key: str, value: float) -> None:
        """A slider moved (menu or Ajustes): applied LIVE on the running filter / mic, no reload, no gap.
        Debounced: only the last value of a drag is sent."""
        self.settings[key] = bool(value) if key == "mic.puerta" else int(value)
        pend = self.__dict__.setdefault("_mic_param_pending", {})
        first = not pend
        pend[key] = int(value)
        if first:
            bucle.after(120, self._mic_param_flush)

    def _mic_param_flush(self) -> bool:
        pend, self._mic_param_pending = dict(self._mic_param_pending), {}
        self.save()

        if sys.platform == "win32":  # the suppressor and the gate live in the ear: one line on its stdin
            self.ear._send({"supresor": self._chain_settings()})
            if "mic.ganancia" in pend and mic_chain is not None:  # the mic's own volume (past 100 %: the ear)
                threading.Thread(target=mic_chain.set_gain, args=(pend["mic.ganancia"],), daemon=True,
                                 name="aura-mic-gain").start()
            return False

        def work():
            chain = getattr(self, "mic_chain", None)
            live = [k for k in pend if k in mic_chain.LIVE_KEYS] if mic_chain is not None else []
            if chain is not None and chain.running() and live:
                chain.set(self.settings, live)
            if "mic.ganancia" in pend and mic_chain is not None:
                mic_chain.set_gain(pend["mic.ganancia"])
        threading.Thread(target=work, daemon=True, name="aura-mic-param").start()
        return False

    def mic_param_value(self, key: str) -> int:
        if key == "mic.ganancia" and mic_chain is not None:
            g = mic_chain.get_gain()
            if g is not None:
                saved = self.settings.get("mic.ganancia")
                if sys.platform == "win32" and g >= 100 and isinstance(saved, (int, float)) and saved > 100:
                    return int(saved)  # Windows stops at 100: the rest is the ear's software gain
                return g
        v = self.settings.get(key)
        return int((mic_chain.defaults(motor=self.settings.get("mic.motor", "webrtc")) if mic_chain else {})
                   .get(key, 0) if v is None else v)

    def _chain_settings(self) -> dict:
        """The suppressor/gate settings (mic.*) with this system's defaults: what the Windows ear's chain gets."""
        out = mic_chain.defaults(motor=self.settings.get("mic.motor", "webrtc")) if mic_chain is not None else {}
        out.update({k: v for k, v in self.settings.items() if isinstance(k, str) and k.startswith("mic.")})
        out.setdefault("mic.ruido", True)
        return out

    def _idle_short(self) -> int:
        try:
            return max(0, int(self.settings.get("stt_idle_corto", 4)))
        except (TypeError, ValueError):
            return 4

    def _mic_monitor(self, on: bool, keep_switch: bool = False, tries: int = 1) -> None:
        """Mic test: his cleaned voice (exactly what the ear gets), live, to the real speakers/headphones (a
        loopback into Aura's own sink is refused by PipeWire: a loop through the echo canceller). While it is
        on, Aura neither transcribes nor answers. The pactl work runs off the GTK thread: the UI never freezes."""
        for sw in (getattr(self.pop, "monitor_switch", None), getattr(self, "monitor_switch_settings", None)):
            try:
                if sw is not None and sw.get_active() != bool(on) and not keep_switch:
                    sw.set_active(bool(on))
            except Exception:  # noqa: BLE001
                pass
        if on:  # deaf at once: nothing he says during the test goes to the model
            if not getattr(self, "_monitor_paused_ear", False):
                self._monitor_paused_ear = not self.ear.paused
            self.ear.paused = True
            self._callar()
            self.companion.set_state("idle")
        elif not keep_switch and getattr(self, "_monitor_paused_ear", False):
            self._monitor_paused_ear = False
            self.ear.paused = False
            self.companion.set_state("idle")
        if sys.platform == "win32":  # the ear itself plays what it gets (ear_worker.Monitor): no second microphone
            self._monitor_mod = None
            self._monitor_want = bool(on)
            self.ear._send({"monitor": bool(on)})
            return
        mod = getattr(self, "_monitor_mod", None)
        self._monitor_mod = None
        self._monitor_want = bool(on)
        src = self._heard_source()

        def work():
            if mod:
                subprocess.run(["pactl", "unload-module", str(mod)], capture_output=True, timeout=5)
            if not on:
                return
            got = None
            try:
                sink = real_device("sink", self.settings)  # the real speaker (the default may be aura_out)
                for _ in range(max(1, tries)):
                    r = subprocess.run(["pactl", "load-module", "module-loopback", f"source={src}", f"sink={sink}",
                                        "latency_msec=30", "source_dont_move=true", "sink_dont_move=true"],
                                       capture_output=True, text=True, timeout=8)
                    m = r.stdout.strip() if r.returncode == 0 else ""
                    time.sleep(0.25)
                    if m and m in subprocess.run(["pactl", "list", "short", "modules"], capture_output=True,
                                                 text=True, timeout=5).stdout.split():
                        got = m
                        break
            except (OSError, subprocess.TimeoutExpired):
                got = None
            bucle.post(partial(done, got))

        def done(got):
            if not self._monitor_want:  # switched off meanwhile
                if got:
                    subprocess.Popen(["pactl", "unload-module", str(got)], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
                return False
            self._monitor_mod = got
            if not got:
                log_task("micrófono: no pude activar la escucha en tiempo real")
                self._mic_monitor(False)
            return False

        threading.Thread(target=work, daemon=True, name="aura-mic-monitor").start()

    def heard_list(self, n: int = 40) -> list[dict]:
        """Ajustes → «Lo que oí»: the turns the ear kept (every closed one, also the ignored ones), newest first:
        time, text, what each transcriber heard, and what she did with it (utterance events name their wav).
        Any thread (reads files and the store)."""
        d = str(rutas.cache("utterances"))
        try:
            stems = sorted((x[:-4] for x in os.listdir(d) if x.endswith(".wav")), reverse=True)[:n]
        except OSError:
            return []
        seen: dict = {}
        try:
            rows = store.query("SELECT data FROM events WHERE kind = 'utterance' AND ts > ? AND "
                               "json_extract(data, '$.wav') IS NOT NULL ORDER BY id DESC LIMIT 600",
                               (time.time() - 3 * 86400,))
        except Exception:  # noqa: BLE001
            rows = []
        for r in rows:
            dd = r["data"]
            if not isinstance(dd, dict):
                try:
                    dd = json.loads(dd or "{}")
                except (TypeError, ValueError):
                    continue
            seen.setdefault(dd.get("wav"), dd)
        out = []
        for st in stems:
            meta: dict = {}
            try:
                with open(os.path.join(d, st + ".json"), encoding="utf-8") as f:
                    meta = json.load(f)
            except (OSError, ValueError):
                try:
                    with open(os.path.join(d, st + ".txt"), encoding="utf-8") as f:
                        meta = {"text": f.read().split("\n# canary:")[0].strip()}
                except OSError:
                    pass
            u = seen.get(st) or {}
            text = (meta.get("text") or u.get("text") or "").strip()
            out.append({"wav": st, "hora": f"{st[9:11]}:{st[11:13]}:{st[13:15]}", "text": text,
                        "local": meta.get("local"), "stt": meta.get("stt"), "para_ella": u.get("for_aura"),
                        "why": u.get("why") or ("" if text else "sin palabras"), "db": meta.get("db"),
                        "eco": meta.get("echo")})
        return out

    def _play_heard_file(self, stem: str) -> None:
        """▶ in «Lo que oí»: exactly the audio that reached her for that turn."""
        path = os.path.join(str(rutas.cache("utterances")), f"{stem}.wav")
        if stem and os.path.exists(path):
            sistema.reproducir_wav(path, AEC_SINK if self.aec_module is not None else "")

    def _play_heard(self, step: int) -> None:
        """Play what the ear actually captured for a turn (newest, or one older per ◀) and show what it
        understood: the audio the transcriber got, to see why a phrase failed."""
        d = str(rutas.cache("utterances"))
        try:
            wavs = sorted((x for x in os.listdir(d) if x.endswith(".wav")), reverse=True)
        except OSError:
            wavs = []
        if not wavs:
            self._utt_label.set_text("Aún no hay nada grabado.")
            return
        self._heard_i = 0 if step == 0 else min(getattr(self, "_heard_i", 0) + step, len(wavs) - 1)
        name = wavs[self._heard_i]
        try:
            with open(os.path.join(d, name[:-4] + ".txt"), encoding="utf-8") as f:
                text = f.read().strip()
        except OSError:
            text = "?"
        hhmm = f"{name[9:11]}:{name[11:13]}:{name[13:15]}" if len(name) > 15 else ""
        self._utt_label.set_text(f"{hhmm} ({self._heard_i + 1}/{len(wavs)}) entendió: «{text[:200]}»")
        sistema.reproducir_wav(os.path.join(d, name), AEC_SINK if self.aec_module is not None else "")

    def _send_vocab(self) -> bool:
        """This PC's names (taskbar > windows > open sites > installed apps) to the ear, every 90 s: its
        transcriber gets them as a hint, so «Grok Bot» is not heard as «rockbot»."""
        vocab_listo = True
        try:
            import vocab

            c = getattr(vocab, "_cache", None)
            if isinstance(c, dict):
                # the names already gathered; never gather here: vocabulary() rebuilt a stale list ON this thread
                # (Windows: 1.9 s of frozen interface every 90 s, 20/12). Stale: rebuilt off this thread (the
                # engine's refresh), the next round sends the new ones.
                items = list(c.get("items") or [])
                if time.monotonic() - float(c.get("t") or 0.0) > float(getattr(vocab, "TTL", 20.0)):
                    self.engine._vocab_refresh()
            else:
                items = vocab.vocabulary()
            names, seen = [], set()
<<<<<<< nuestro
            for name, kind in sorted(items, key=lambda it: self.VOCAB_ORDER.get(it[1], 9)):
=======
            now_known = vocab.vocabulary()
            vocab_listo = vocab.listo()
            for name, kind in sorted(now_known, key=lambda it: self.VOCAB_ORDER.get(it[1], 9)):
>>>>>>> linux
                if kind in self.VOCAB_ORDER and name and len(name) <= 30 and name.lower() not in seen:
                    seen.add(name.lower())
                    names.append(name)
            self.vocab_names = ", ".join([p for p in self.VOCAB_PEOPLE + vocab.gente() if p] + names)[:1500]
            self.ear._send({"vocab": self.vocab_names})
        except Exception as exc:  # noqa: BLE001
            log_task(f"vocab: {exc}")
        if not getattr(self, "_ear_configured", False):  # once per ear start: HUD spectrum + pause budgets
            self._ear_configured = True
            cfg = {"spectrum": self.hud is not None, "idle_short": self._idle_short()}
            if sys.platform == "win32":  # the suppressor and gate run inside the ear there (supresor.py)
                cfg["supresor"] = self._chain_settings()
            for k in ("end_ms", "think_ms", "max_pause_ms"):  # optional user settings ear.end_ms etc.
                v = self.settings.get(f"ear.{k}")
                if isinstance(v, (int, float)):
                    cfg[k] = int(v)
            try:
                self.ear._send(cfg)
            except Exception as exc:  # noqa: BLE001
                log_task(f"ear config: {exc}")
        if not vocab_listo and not getattr(self, "_vocab_pronto", 0):  # just started: the names are still being read
            self._vocab_pronto = GLib.timeout_add(700, lambda: (setattr(self, "_vocab_pronto", 0), self._send_vocab())[1])
        if not getattr(self, "_vocab_timer", 0):
            self._vocab_timer = bucle.after((90) * 1000, lambda: (self._send_vocab(), True)[1])
        return False

<<<<<<< nuestro
    def _engine_ready(self, err: str | None) -> None:
=======
    def _engine_started(self, err: str | None) -> None:
>>>>>>> linux
        self._show_mode()
        if err:
            self.pop.set_connection(False, "Falta la clave")
            self.pop.show_answer(err, problem=True)
            return
        self.pop.set_connection(True)

    RETOMA_S = 90  # an exchange this recent when she starts: a crash or a restart cut it, and it goes on

    def _retoma(self) -> None:
        """She was restarted in the middle of a conversation: he goes on talking and must not have to call her again
        (she fell, came back in 4 s and dropped his next order as «not for me»)."""
        try:
            r = store.query("SELECT max(ts) AS t FROM events WHERE kind = 'say' OR (kind = 'utterance' AND "
                            "json_extract(data, '$.for_aura') = 1)", fresh=False)
            hace = time.time() - float(r[0]["t"] or 0)
        except Exception as exc:  # noqa: BLE001
            log_task(f"retoma: {exc}")
            return
        if hace < self.RETOMA_S:
            def abrir() -> bool:
                self.followup_armed = True
                self.conversation_until = max(self.conversation_until, time.monotonic() + 20)
                log_task(f"  retomo la conversación de hace {hace:.0f} s")
                return False
            GLib.idle_add(abrir)

    def _stt_started(self) -> None:
        GLib.timeout_add(400, self._reinicio_aviso)
        self._oido_desde = time.monotonic()
        threading.Thread(target=self._retoma, name="aura-retoma", daemon=True).start()  # it asks the database
        if not self.stt.ready:
            self.pop.show_answer(f"La voz no está disponible: {self.stt.error}", problem=True)
            return
        if self.settings["open_mic"]:
            self._start_listening()

    # ---------------------------------------------------------------- settings
    _save_lock = threading.Lock()
    _save_text: str | None = None
    _save_busy = False

    def save(self) -> None:
<<<<<<< nuestro
        """The settings as they are now (serialised here, a consistent copy), written off the interface thread:
        atomically (temp file + replace) and the latest version wins."""
        text = json.dumps(self.settings, indent=2, ensure_ascii=False)
        with self._save_lock:
            self._save_text = text
            if self._save_busy:
                return
            self._save_busy = True
        threading.Thread(target=self._save_writer, daemon=True, name="aura-ajustes").start()

    def _save_writer(self) -> None:
        while True:
            with self._save_lock:
                text, self._save_text = self._save_text, None
                if text is None:
                    self._save_busy = False
                    return
            try:
                CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
                tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
                tmp.write_text(text, encoding="utf-8")
                os.replace(tmp, CONFIG_FILE)
            except OSError as exc:
                log_task(f"ajustes: no pude guardar: {exc}")

    def save_now(self) -> None:
        """Synchronously (on quit): whatever is pending, then the current settings."""
        with self._save_lock:
            self._save_text = None
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
            CONFIG_FILE.write_text(json.dumps(self.settings, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            log_task(f"ajustes: no pude guardar: {exc}")
=======
        """The window's thread only makes the text; a worker writes it (a busy disk froze the interface 0.6 s)."""
        data = json.dumps(self.settings, indent=2, ensure_ascii=False)
        with _SAVE_LOCK:
            idle = _SAVE["data"] is None
            _SAVE["data"] = data
        if idle:
            threading.Thread(target=_save_work, name="aura-ajustes").start()  # not a daemon: it ends before she does
>>>>>>> linux

    def set_open_mic(self, on: bool) -> None:
        if on == self.settings["open_mic"]:
            return
        self.settings["open_mic"] = on
        self.save()
        if on:
            self._start_listening()
        elif not self.one_shot:
            self.listener.stop()
        self._update_live()

    def _update_live(self) -> None:
        on = self.settings["open_mic"]
        if on and self.settings["wake_word"]:
            sub = "Empieza con «Aura…» y di lo que quieras"
        elif on:
            sub = "Te escucho. Pídeme algo: «abre Brave», «busca…»"
        elif on:
            sub = "Te escucho; háblame cuando quieras"
        else:
            sub = "Háblale cuando quieras, sin pulsar nada"
        if on and self.listener.error and not self.listener.running:
            sub = f"Micrófono: {self.listener.error}"
        self.pop.set_live(on, sub)

<<<<<<< nuestro
=======
    def _update_sending(self) -> None:
        """What leaves this computer, said as it is."""
        who = VENDORS.get(self.engine.provider()[0], self.engine.provider()[0])
        self.pop.set_sending(f"Lo que le dices a Aura se transcribe en la nube y lo entiende {who}. "
                             "Tu pantalla solo se mira si hace falta; el resto se queda en este equipo.")

    def open_vault(self) -> bool:
        import boveda_ui
        self.pop.hide()
        return boveda_ui.abrir(str(ICON_DIR / "aura.svg"))

    def open_connectors(self, sid: str = "") -> bool:
        from conectores import ajustes_gtk
        self.pop.hide()
        return ajustes_gtk.abrir(str(ICON_DIR / "aura.svg"), sid)

>>>>>>> linux
    def open_settings(self) -> None:
        if QT:
            ajustes.abrir(self)
            return
        if self.settings_win is not None:
            self.settings_win.present()
            return
        self.pop.hide()
        w = Gtk.Window(title="Ajustes de Aura")
        # Scrollable and resizable: the content is taller than the screen (the bottom was unreachable).
        scr = Gdk.Screen.get_default()
        try:
            mon = Gdk.Display.get_default().get_primary_monitor() or Gdk.Display.get_default().get_monitor(0)
            work_h = mon.get_workarea().height
        except Exception:  # noqa: BLE001
            work_h = scr.get_height() if scr else 900
        w.set_default_size(520, max(420, int(work_h * 0.85)))
        w.set_resizable(True)
        w.set_position(Gtk.WindowPosition.CENTER)
        w.set_icon_from_file(str(ICON_DIR / "aura.svg"))
        w.connect("destroy", lambda *_: (setattr(self, "settings_win", None), setattr(self, "mode_combo", None),
                                         setattr(self, "rules_box", None)))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.get_style_context().add_class("au-pop")
        box.get_style_context().add_class("au-flat")
        box.set_border_width(0)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        inner.set_border_width(20)
        box.add(inner)
        sw_ = Gtk.ScrolledWindow()
        sw_.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw_.set_overlay_scrolling(False)  # a visible scrollbar: it is obvious there is more below
        sw_.add(box)
        w.add(sw_)

        def section(title: str):
            lb = label(title, "au-section", wrap=True)
            lb.set_margin_top(10 if inner.get_children() else 0)
            inner.pack_start(lb, False, False, 0)

        def switch(text: str, key: str, after=None, sub: str = ""):
            row = Gtk.Box(spacing=12)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            col.pack_start(label(text, "au-body", wrap=True), False, False, 0)
            if sub:
                col.pack_start(label(sub, ("au-caption",), wrap=True), False, False, 0)
            sw = Gtk.Switch()
            sw.set_valign(Gtk.Align.CENTER)
            sw.set_active(bool(self.settings[key]))

            def toggled(s, _p):
                value = s.get_active()
                if after is not None and after(value) is False:
                    s.set_active(not value)
                    return
                self.settings[key] = value
                self.save()

            sw.connect("notify::active", toggled)
            row.pack_start(col, True, True, 0)
            row.pack_end(sw, False, False, 0)
            inner.pack_start(row, False, False, 0)
            return sw

        section("IDIOMA")
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Idiomas que hablas", "au-body", wrap=True), False, False, 0)
        col.pack_start(label("Códigos separados por comas (es, en, fr). El primero es el de la interfaz. Vacío = el "
                             "del sistema. El oído cambia al reiniciar Aura.", ("au-caption",), wrap=True),
                       False, False, 0)
        row.pack_start(col, True, True, 0)
        langs = Gtk.Entry(text=", ".join(self.settings.get("idiomas") or []), width_chars=12)
        langs.set_placeholder_text(idioma.system_language())
        langs.set_valign(Gtk.Align.CENTER)

        def langs_changed(e):
            chosen = idioma.set_configured(e.get_text())
            self.settings["idiomas"] = chosen if e.get_text().strip() else []
            self.save()

        langs.connect("changed", langs_changed)
        row.pack_end(langs, False, False, 0)
        inner.pack_start(row, False, False, 0)
        section("COMPORTAMIENTO")
        switch("Mostrar la gota", "show_buddy", lambda v: setattr(self.companion, "enabled", v))
        switch("Mostrar la gota también cuando está libre", "follow",
               lambda v: setattr(self.companion, "follow", v), "Si está apagado, solo aparece mientras trabaja.")
<<<<<<< nuestro
        self.settings["arranque_sesion"] = sistema.arranque_con_sesion()
        switch("Abrir Aura al iniciar sesión", "arranque_sesion",
               lambda v: sistema.fijar_arranque_con_sesion(v) == v, "Arranca sola cuando entras en tu cuenta.")
=======
        switch("Leer las respuestas en voz alta", "speak")
        self._cintillo_settings(inner, section, label)
>>>>>>> linux
        self._engine_voice_settings(inner, section, label)
        switch("Micrófono abierto", "open_mic", lambda v: self.set_open_mic(v),
               "Escucha siempre; tu voz se transcribe aquí")
        switch("Solo si empiezo con «Aura»", "wake_word", lambda v: bucle.post(self._update_live) and None,
               "Opcional, si el ruido o tus conversaciones lanzan tareas.")
<<<<<<< nuestro
=======
        section("BÓVEDA")
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Tus cuentas y tarjetas", "au-body", wrap=True), False, False, 0)
        col.pack_start(label("Cifradas en el llavero de tu sistema. Aura las usa sin ver los valores; las tarjetas, "
                             "siempre con tu permiso.", ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        vb = Gtk.Button()
        vb.add(label("Abrir bóveda"))
        vb.get_style_context().add_class("au-secondary")
        vb.set_valign(Gtk.Align.CENTER)
        vb.connect("clicked", lambda *_: self.open_vault())
        row.pack_end(vb, False, False, 0)
        inner.pack_start(row, False, False, 0)
        section("CONECTORES")
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Tus servicios en línea", "au-body", wrap=True), False, False, 0)
        col.pack_start(label("Gmail, Calendar, Drive, GitHub, Notion y más, sin abrir el navegador.",
                             ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        cb = Gtk.Button()
        cb.add(label("Abrir conectores"))
        cb.get_style_context().add_class("au-secondary")
        cb.set_valign(Gtk.Align.CENTER)
        cb.connect("clicked", lambda *_: self.open_connectors())
        row.pack_end(cb, False, False, 0)
        inner.pack_start(row, False, False, 0)
>>>>>>> linux
        section("SEGURIDAD")
        mrow = Gtk.Box(spacing=12)
        mcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        mcol.pack_start(label("Modo", "au-body", wrap=True), False, False, 0)
        mcol.pack_start(label("Manual: pregunta antes de cada cambio. Normal: solo lo sensible (enviar, borrar, "
                              "pagar, terminal, instalar, ajustes, modificarse). Automático: solo dinero, "
                              "contraseñas/cuentas y borrados definitivos.", ("au-caption",), wrap=True),
                        False, False, 0)
        mc = Gtk.ComboBoxText()
        for m in tasks_mod.MODES:
            mc.append(m, tasks_mod.MODE_ES[m].capitalize())
        mc.set_active_id(self.engine.mode())
        mc.set_valign(Gtk.Align.CENTER)
        mc.connect("changed", lambda c: c.get_active_id() and self.set_modo(c.get_active_id()))
        self.mode_combo = mc
        mrow.pack_start(mcol, True, True, 0)
        mrow.pack_end(mc, False, False, 0)
        inner.pack_start(mrow, False, False, 0)
        row = Gtk.Box(spacing=12)
        row.pack_start(label("Tiempo para aprobar, en segundos (sin respuesta = no)", "au-body", wrap=True),
                       True, True, 0)
        spin = Gtk.SpinButton.new_with_range(10, 300, 5)
        spin.set_value(float(self.settings.get("approval_timeout", 60)))
        spin.connect("value-changed", lambda s: (self.settings.__setitem__("approval_timeout", int(s.get_value())),
                                                 self.save()))
        self.timeout_spin = spin
        spin.set_valign(Gtk.Align.CENTER)
        row.pack_end(spin, False, False, 0)
        inner.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        row.pack_start(label("Seguir hablando sin decir «Aura» (tras su respuesta), en segundos", "au-body",
                             wrap=True), True, True, 0)
        fspin = Gtk.SpinButton.new_with_range(0, 60, 1)
        fspin.set_value(float(self.settings.get("followup_s", 5) or 0))
        fspin.connect("value-changed", lambda s: (self.settings.__setitem__("followup_s", int(s.get_value())),
                                                  self.save()))
        self.followup_spin = fspin
        fspin.set_valign(Gtk.Align.CENTER)
        row.pack_end(fspin, False, False, 0)
        inner.pack_start(row, False, False, 0)
<<<<<<< nuestro
=======
        row = Gtk.Box(spacing=12)
        row.pack_start(label("Si ella te preguntó algo, esperar tu respuesta, en segundos", "au-body", wrap=True),
                       True, True, 0)
        qspin = Gtk.SpinButton.new_with_range(0, 60, 1)
        qspin.set_value(float(self.settings.get("followup_pregunta_s", 15) or 0))
        qspin.connect("value-changed", lambda s: (self.settings.__setitem__("followup_pregunta_s", int(s.get_value())),
                                                  self.save()))
        qspin.set_valign(Gtk.Align.CENTER)
        row.pack_end(qspin, False, False, 0)
        inner.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Después de ese tiempo, entender si sigues hablando con ella, en segundos", "au-body",
                             wrap=True), False, False, 0)
        col.pack_start(label("Una frase sin «Aura» solo cuenta si continúa lo que estaban haciendo. La charla, la "
                             "tele y los vídeos no. 0 = apagado.", ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        gspin = Gtk.SpinButton.new_with_range(0, 60, 5)
        gspin.set_value(float(self.settings.get("seguir_s", 30) or 0))
        gspin.connect("value-changed", lambda s: (self.settings.__setitem__("seguir_s", int(s.get_value())),
                                                  self.save()))
        gspin.set_valign(Gtk.Align.CENTER)
        row.pack_end(gspin, False, False, 0)
        inner.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Revisar en la nube las frases cortas (palabras)", "au-body", wrap=True), False, False, 0)
        col.pack_start(label("El transcriptor local a veces oye «Aura» como «o» u «hola». Las frases de hasta "
                             "estas palabras se confirman con el bueno (en la nube) para no perderte. 0 = nunca.",
                             ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        sspin = Gtk.SpinButton.new_with_range(0, 12, 1)
        sspin.set_value(float(self.settings.get("stt_idle_corto", 4)))
>>>>>>> linux

        def spin_row(title, sub, key, lo, hi, step, default, after=None):
            r = Gtk.Box(spacing=12)
            c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            c.pack_start(label(title, "ff-body", wrap=True), False, False, 0)
            if sub:
                c.pack_start(label(sub, ("ff-caption",), wrap=True), False, False, 0)
            r.pack_start(c, True, True, 0)
            sp = Gtk.SpinButton.new_with_range(lo, hi, step)
            sp.set_value(float(self.settings.get(key, default)))

            def changed(w):
                self.settings[key] = int(w.get_value())
                self.save()
                if after is not None:
                    after(int(w.get_value()))
            sp.connect("value-changed", changed)
            sp.set_valign(Gtk.Align.CENTER)
            r.pack_end(sp, False, False, 0)
            inner.pack_start(r, False, False, 0)

        spin_row("Si ella te preguntó algo, esperar tu respuesta, en segundos", "", "followup_pregunta_s", 0, 60, 1,
                 15)
        spin_row("Revisar en la nube las frases cortas (palabras)",
                 "El transcriptor local a veces oye «Aura» como «o» u «hola». Sin conversación abierta, las frases de "
                 "hasta estas palabras se confirman con el de la nube para no perderte. 0 = nunca.",
                 "stt_idle_corto", 0, 12, 1, 4, lambda v: self.ear._send({"idle_short": v}))
        switch("Solo despierta con su nombre", "solo_nombre", None,
               "Sin «Aura» solo te escucha mientras trabaja o en los segundos de seguimiento tras responderte. "
               "Apagado: también toma órdenes sueltas sin su nombre.")
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Sesión: si le hablaste hace menos de estos segundos, lo que digas sin «Aura» no se "
                             "descarta a ciegas", "au-body", wrap=True), False, False, 0)
        col.pack_start(label("El modelo decide si era para ella (la charla de la casa sigue en silencio). 0 = apagado.",
                             ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        sspin = Gtk.SpinButton.new_with_range(0, 600, 10)
        sspin.set_value(float(self.settings.get("sesion_s", 0)))
        sspin.connect("value-changed", lambda s: (self.settings.__setitem__("sesion_s", int(s.get_value())),
                                                  self.save()))
        sspin.set_valign(Gtk.Align.CENTER)
        row.pack_end(sspin, False, False, 0)
        inner.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Mejoras de su código por su cuenta: solo tras estos minutos sin hablarle", "au-body",
                             wrap=True), False, False, 0)
        col.pack_start(label("Así nunca empieza una mientras hablas con ella o grabas. 0 = cuando quiera.",
                             ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        mspin = Gtk.SpinButton.new_with_range(0, 120, 5)
        mspin.set_value(float(self.settings.get("mejora_silencio_min", 15)))
        mspin.connect("value-changed", lambda s: (self.settings.__setitem__("mejora_silencio_min", int(s.get_value())),
                                                  self.save()))
        mspin.set_valign(Gtk.Align.CENTER)
        row.pack_end(mspin, False, False, 0)
        inner.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Si un comando tarda, avisarlo en voz a los (segundos)", "au-body", wrap=True),
                       False, False, 0)
        col.pack_start(label("Una sola vez por tarea; en pantalla ves el tiempo y su última línea. 0 = nunca.",
                             ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        lspin = Gtk.SpinButton.new_with_range(0, 120, 1)
        lspin.set_value(float(self.settings.get("aviso_lento_s", 12)))
        lspin.connect("value-changed", lambda s: (self.settings.__setitem__("aviso_lento_s", int(s.get_value())),
                                                  self.save()))
        lspin.set_valign(Gtk.Align.CENTER)
        row.pack_end(lspin, False, False, 0)
        inner.pack_start(row, False, False, 0)
<<<<<<< nuestro
        inner.pack_start(label("Aprobaciones guardadas («Siempre»)", "ff-body", wrap=True), False, False, 0)
        self.rules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        inner.pack_start(self.rules_box, False, False, 0)
        self._fill_rules()
        self._mic_settings(inner, section, switch)
        section("CLAVES")
        envb = Gtk.Button(label="Cambiar claves (.env)")
        envb.get_style_context().add_class("ff-secondary")
        envb.connect("clicked", lambda *_: sistema.abrir(str(ENV_FILE)))
=======
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Solo despierta con su nombre", "au-body", wrap=True), False, False, 0)
        col.pack_start(label("Sin «Aura» solo te escucha mientras trabaja o en los segundos de seguimiento tras "
                             "responderte. Apagado: también toma órdenes sueltas sin su nombre.", ("au-caption",),
                             wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        nsw = Gtk.Switch()
        nsw.set_valign(Gtk.Align.CENTER)
        nsw.set_active(bool(self.settings.get("solo_nombre", True)))
        nsw.connect("notify::active", lambda w, _p: (self.settings.__setitem__("solo_nombre", w.get_active()),
                                                      self.save()))
        row.pack_end(nsw, False, False, 0)
        inner.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Pararla con la tecla Escape", "au-body", wrap=True), False, False, 0)
        col.pack_start(label("Escape dos veces seguidas detiene todo lo que esté haciendo, estés en la ventana que "
                             "estés. En una terminal, tres veces.", ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        esw = Gtk.Switch()
        esw.set_valign(Gtk.Align.CENTER)
        esw.set_active(bool(self.settings.get("escape_para", True)))
        esw.connect("notify::active", lambda w, _p: (self.settings.__setitem__("escape_para", w.get_active()),
                                                      self.save()))
        row.pack_end(esw, False, False, 0)
        inner.pack_start(row, False, False, 0)
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Pasos seguidos por tarea", "au-body", wrap=True), False, False, 0)
        col.pack_start(label("Cuántos pasos encadena sola antes de parar y decirte qué falta.", ("au-caption",),
                             wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        pspin = Gtk.SpinButton.new_with_range(5, 80, 5)
        pspin.set_value(float(self.settings.get("pasos_max", 30)))
        pspin.connect("value-changed", lambda s: (self.settings.__setitem__("pasos_max", int(s.get_value())),
                                                  self.save()))
        pspin.set_valign(Gtk.Align.CENTER)
        row.pack_end(pspin, False, False, 0)
        inner.pack_start(row, False, False, 0)
        for key, top, step, title, sub in (
                ("capturas_max", 100, 5, "Capturas de pantalla por tarea",
                 "Cuántas veces puede mirar la pantalla en una tarea. Cada captura es de pago. 0 = sin límite."),
                ("capturas_dia", 1000, 10, "Capturas de pantalla por día",
                 "Tope diario entre todas las tareas. 0 = sin límite.")):
            row = Gtk.Box(spacing=12)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            col.pack_start(label(title, "au-body", wrap=True), False, False, 0)
            col.pack_start(label(sub, ("au-caption",), wrap=True), False, False, 0)
            row.pack_start(col, True, True, 0)
            cspin = Gtk.SpinButton.new_with_range(0, top, step)
            cspin.set_value(float(self.settings.get(key, DEFAULTS[key])))
            cspin.connect("value-changed", lambda s, k=key: (self.settings.__setitem__(k, int(s.get_value())),
                                                             self.save()))
            cspin.set_valign(Gtk.Align.CENTER)
            row.pack_end(cspin, False, False, 0)
            inner.pack_start(row, False, False, 0)
        inner.pack_start(label("Aprobaciones guardadas («Siempre»)", "au-body", wrap=True), False, False, 0)
        self.rules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        inner.pack_start(self.rules_box, False, False, 0)
        self._fill_rules()
        inner.pack_start(label("Para detenerla: di «Aura, para» o pulsa el botón de parar de su menú.", ("au-caption",), wrap=True),
                         False, False, 0)
        self._mic_settings(inner, section, switch)
        section("MODELO")
        prov, _p, model, _k = self.engine.provider()
        inner.pack_start(label(f"{VENDORS.get(prov, prov)} · {model}", "au-body", wrap=True), False, False, 0)
        inner.pack_start(label("El oído: Canary en este equipo, y la nube solo para lo que le dices a Aura.",
                               ("au-caption",), wrap=True), False, False, 0)
        envb = Gtk.Button(label=textos.ui("Cambiar modelo o clave (.env)"))
        envb.get_style_context().add_class("au-secondary")
        envb.connect("clicked", lambda *_: subprocess.Popen(["xdg-open", str(ENV_FILE)]))
>>>>>>> linux
        bb = Gtk.Box()
        bb.pack_start(envb, False, False, 0)
        inner.pack_start(bb, False, False, 4)
        inner.pack_start(label("Tras cambiar .env, sal de Aura y ábrela de nuevo.", ("au-caption",), wrap=True),
                         False, False, 0)
        w.show_all()
        self.settings_win = w

    def _cintillo_settings(self, inner, section, label) -> None:
        """Her written answers, passing under the wave. Every change shows a sample at once."""
        section("TEXTO QUE PASA")

        def row(title: str, note: str, w) -> None:
            r, col = Gtk.Box(spacing=12), Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            col.pack_start(label(title, "au-body", wrap=True), False, False, 0)
            if note:
                col.pack_start(label(note, ("au-caption",), wrap=True), False, False, 0)
            r.pack_start(col, True, True, 0)
            w.set_valign(Gtk.Align.CENTER)
            r.pack_end(w, False, False, 0)
            inner.pack_start(r, False, False, 0)

        def change(key: str, value) -> None:
            self.settings[key] = value
            self.save()
            self._cintillo_estilo()
            c = self._cintillo()
            if c is not None and self.settings.get("cintillo") != "nunca":
                c.turno()
                c.say("Así pasan mis respuestas por escrito, de derecha a izquierda.")

        cb = Gtk.ComboBoxText()
        for k, t in (("sin_voz", "Cuando no tengo voz"), ("siempre", "Siempre"), ("nunca", "Nunca")):
            cb.append(k, textos.ui(t))
        cb.set_active_id(self.settings.get("cintillo", "sin_voz"))
        cb.connect("changed", lambda c: c.get_active_id() and change("cintillo", c.get_active_id()))
        row("Mostrar mis respuestas pasando bajo la onda", "En lugar del cuadro junto al puntero.", cb)
        for key, title, lo, hi, step in (("cintillo_vel", "Velocidad del texto (píxeles por segundo)", 60, 400, 20),
                                         ("cintillo_letra", "Tamaño de la letra", 14, 40, 1)):
            sp = Gtk.SpinButton.new_with_range(lo, hi, step)
            sp.set_value(float(self.settings.get(key) or DEFAULTS[key]))
            sp.connect("value-changed", lambda w, k=key: change(k, int(w.get_value())))
            row(title, "", sp)

    def _engine_voice_settings(self, inner, section, label) -> None:
        def combo(title: str, options: list[str], current: str, on_change, sub: str = ""):
            row = Gtk.Box(spacing=12)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            col.pack_start(label(title, "au-body", wrap=True), False, False, 0)
            if sub:
                col.pack_start(label(sub, ("au-caption",), wrap=True), False, False, 0)
            cb = Gtk.ComboBoxText.new_with_entry()
            cb.set_valign(Gtk.Align.CENTER)
            cb.get_child().set_width_chars(12)
            cb.get_child().set_max_width_chars(16)
            for o in options:
                cb.append_text(o)
            cb.get_child().set_text(current)
            cb.connect("changed", lambda c: on_change(c.get_active_text() or ""))
            row.pack_start(col, True, True, 0)
            row.pack_end(cb, False, False, 0)
            inner.pack_start(row, False, False, 0)

        eng = self.settings.setdefault("engine", {"provider": "deepseek", "model": ""})
        voice_cfg = self.settings.setdefault("voice", {"provider": "gemini", "voice": "Zephyr", "enabled": True})
        u = self.settings.get("engine_usage") or {}

        def set_eng(key, val):
            eng[key] = val.strip()
            self.save()
<<<<<<< nuestro
            self._engine_ready(self.engine.ready())
=======
            self._engine_started(self.engine.ready())
>>>>>>> linux

        def set_voice(key, val):
            voice_cfg[key] = val.strip()
            self.save()
<<<<<<< nuestro
            self._engine_ready(self.engine.ready())
=======
            self._engine_started(self.engine.ready())
>>>>>>> linux

        section("MOTOR (piensa y actúa)")
        keys = ", ".join(f"{n}: {'✓' if self.env.get(p['key']) else 'sin clave'}" for n, p in engine.PROVIDERS.items())
        combo("Proveedor", list(engine.PROVIDERS), eng.get("provider", "deepseek"), lambda v: set_eng("provider", v),
              keys)
        prov = engine.PROVIDERS.get(eng.get("provider", "deepseek"), engine.PROVIDERS["deepseek"])
        combo("Modelo", [prov["model"]], eng.get("model") or prov["model"], lambda v: set_eng("model", v),
              f"Gastado: {u.get('in', 0):,} tokens de entrada, {u.get('out', 0):,} de salida, "
              f"{u.get('calls', 0)} llamadas.")
        section("VOZ (escucha y habla)")
        combo("Voz de las respuestas", list(tts.VOICES), voice_cfg.get("provider", "gemini"),
              lambda v: set_voice("provider", v), "gemini, openai o local (la del sistema, gratis)")
        combo("Timbre", sum(tts.VOICES.values(), []), voice_cfg.get("voice", "Zephyr"), lambda v: set_voice("voice", v),
              f"Leídos en voz alta: {self.settings.get('tts_chars', 0):,} caracteres. " + self._quota_line()
              + self._stt_cost_line())
        row = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label("Si se acaba el cupo de la voz, volver a probar cada (minutos)", "au-body", wrap=True),
                       False, False, 0)
        col.pack_start(label("Una frase de prueba: con facturación o una clave nueva recupera la voz sola. 0 = esperar "
                             "a medianoche de Google.", ("au-caption",), wrap=True), False, False, 0)
        row.pack_start(col, True, True, 0)
        rspin = Gtk.SpinButton.new_with_range(0, 120, 5)
        rspin.set_value(float(voice_cfg.get("reprobar_min", 10)))
        rspin.connect("value-changed", lambda s: (voice_cfg.__setitem__("reprobar_min", int(s.get_value())), self.save()))
        rspin.set_valign(Gtk.Align.CENTER)
        row.pack_end(rspin, False, False, 0)
        inner.pack_start(row, False, False, 0)

    def _quota_line(self) -> str:
        try:
            note = str(self.voice_out.quota_note() or "")
            return f"{note[:1].upper()}{note[1:]}. " if note else ""
        except Exception:  # noqa: BLE001
            return ""

    def _fill_rules(self) -> None:
        """Ajustes: the «Siempre» rules (saved, and this session's), each with a Quitar button."""
        box = getattr(self, "rules_box", None)
        if box is None:
            return
        for ch in box.get_children():
            box.remove(ch)
        rows = [(r.get("key", ""), r.get("desc", ""), "") for r in self.settings.get("approval_rules") or []]
        rows += [(k, d, " (esta sesión)") for k, d in self.engine.session_rules.items()]
        if not rows:
            box.pack_start(label("Ninguna: pregunta según el modo.", ("au-caption",)), False, False, 0)
        for key, desc, when in rows:
            row = Gtk.Box(spacing=8)
            cat = key.split("|", 1)[0]
            row.pack_start(label(f"{desc[:60]} · {tasks_mod.risk_text(cat)}{when}", ("au-caption",), wrap=True),
                           True, True, 0)
            b = Gtk.Button(label=textos.ui("Quitar"))
            b.set_valign(Gtk.Align.CENTER)
            b.get_style_context().add_class("au-secondary")
            b.connect("clicked", lambda _b, k=key: self._remove_rule(k))
            row.pack_end(b, False, False, 0)
            box.pack_start(row, False, False, 0)
        box.show_all()

    def _remove_rule(self, key: str) -> None:
        self.engine.forget_rule(key)
        self.save()
        log_task(f"  regla de aprobación quitada: {key}")
        self._fill_rules()

    def _stt_cost_line(self) -> str:
        c = self.settings.get("stt_cloud") or {}
        calls = c.get("calls") or c.get("n") or 0
        if not c:
            return "Tu voz se transcribe en este PC (la nube solo cuando hablas con Aura)."
        toks = c.get("tokens") or 0
        cost = next((v for k, v in c.items() if ("usd" in k or "cost" in k) and isinstance(v, (int, float))), None)
        bits = [f"{int(calls):,} transcripciones en la nube"] if calls else ["Transcripción en la nube"]
        if toks:
            bits.append(f"{int(toks):,} tokens")
        if cost is not None:
            bits.append(f"~{cost:.2f} USD" if cost >= 0.01 else f"~{cost:.5f} USD")
        return ", ".join(bits) + "."

    # ---------------------------------------------------------------- voice
    def mic_open(self) -> bool:
        return self.listener.running and (self.settings["open_mic"] or self.one_shot)

    def _start_listening(self) -> None:
        if not self.listener.start():
            self.pop.show_answer(f"No puedo usar el micrófono: {self.listener.error}", problem=True)
        self._update_live()

    def talk(self) -> None:
        """Ctrl+Space or the mic button."""
        if not self.stt.ready:
            self.companion.set_state("error", "La voz aún está cargando")
            return
<<<<<<< nuestro
        self.voice_out.hush()
=======
        self._stop_speaking()
        self._callar()
>>>>>>> linux
        if self.speaking_now:
            self.listener.end_utterance()
            return
        self.one_shot_close_at = 0.0
        if not self.listener.running:
            self.one_shot = True
            self.one_shot_deadline = time.monotonic() + 8
            self._start_listening()
        else:
            self.one_shot = True  # the next sentence counts, whatever it is
            self.one_shot_deadline = time.monotonic() + 8
        self.companion.set_state("listening", "Escuchando")
        self.pop.set_state("listening")

    def _show_listening(self) -> bool:
        """With the wake word, every noise is heard: show it only once asked."""
        return self.one_shot or not (self.settings["open_mic"] and self.settings["wake_word"])

    def _level(self, level: float, speaking: bool) -> None:
        bucle.post(partial(self._level_ui, level, speaking))

    def _level_ui(self, level: float, speaking: bool) -> bool:
        self.companion.set_level(level)
        if speaking != self.speaking_now:
            self.speaking_now = speaking
            if speaking and not self.engine.busy and not self._asking() and self._show_listening():
                self.companion.set_state("listening", "Escuchando")
                self.pop.set_state("listening")
            self._hud_sync()
        return False

    EAR_RESPAWNS = 5  # at most this many in EAR_RESPAWN_S; past that the mic is really gone and she says so
    EAR_RESPAWN_S = 300

    def _ear_died(self, code) -> None:
        """The ear's process ended on its own (21/12: the PC slept at 01:23, the mic stream closed, and she was
        deaf until restarted by hand): started again on the same settings, listening again if she was."""
        if getattr(self, "_mic_reloading", False) or getattr(self, "_ear_respawning", False):
            return  # MICRÓFONO is restarting it already / a restart is on its way
        if self.ear.ready and self.ear.proc is not None and self.ear.proc.poll() is None:
            return
        now = time.monotonic()
        hist = [t for t in getattr(self, "_ear_deaths", []) if now - t < self.EAR_RESPAWN_S] + [now]
        self._ear_deaths = hist
        log_task(f"oído: el proceso terminó (código {code}); lo arranco de nuevo")
        if len(hist) > self.EAR_RESPAWNS:
            sev("error", {"where": "oido", "code": code}, "el oído se cae una y otra vez: no lo arranco más")
            self.ear.error = "el micrófono no responde (se cayó varias veces seguidas)"
            self.companion.set_state("error", "El micrófono no responde")
            return
        sev("error", {"where": "oido", "code": code}, "el oído se cayó; lo arranco de nuevo")
        self._ear_respawning = True
        was_running = self.ear.running

        def work():
            try:
                self.ear.start_process(self._ear_source(self.aec_module is not None))
            except Exception as exc:  # noqa: BLE001
                log_task(f"oído: no pude arrancarlo de nuevo: {exc}")
            bucle.post(done)

        def done():
            self._ear_respawning = False
            self._ear_flags = {}
            self._ear_configured = False
            self._send_vocab()
            if self.ear.ready:
                if was_running or self.settings.get("open_mic"):
                    self.ear.start()
                    self._update_live()
                log_task("oído: de nuevo en marcha")
            else:
                log_task(f"oído: no volvió ({self.ear.error}); otro intento en 5 s")
                bucle.after(5000, lambda: (self._ear_died("no arrancó"), False)[1])
            return False

        # a moment for the sound device to come back (after sleep Windows re-enumerates it)
        bucle.after(1500, lambda: (threading.Thread(target=work, daemon=True, name="aura-ear-respawn").start(),
                                   False)[1])

    def _ear_event(self, m: dict) -> bool:
        if "died" in m:
            self._ear_died(m["died"])
            return False
        if m.get("ready"):  # a (re)started ear forgets its config: send spectrum + pause budgets again
            self._ear_configured = False
            self._send_vocab()
        if "remoto" in m:
            sev("remoto", {"voz": bool(m["remoto"])})
        if "level" in m:
            self.ear_level = m["level"]
            self._level_ui(self.ear_level, self.speaking_now)
            self._hud("set_user_level", float(self.ear_level))
            if m.get("bands"):
                self._hud("set_user_spectrum", m["bands"])
        if "speech" in m:
            self._level_ui(self.ear_level, bool(m["speech"]))
            try:  # tts keeps her ducked while this is True; a duck nobody confirms expires after 3 s
                self.voice_out.user_talking = bool(m["speech"])
            except Exception:  # noqa: BLE001
                pass
            if m["speech"]:
                self.voice_out.duck()  # you start talking: she gets quiet at once
                self.duck_until = time.monotonic() + 3.0  # and comes back if nothing real follows
            elif m.get("dropped"):
                self._unduck()  # it was a cough or a knock: she goes on
            else:  # a real utterance ended: a new voice turn for the latency report
                self._lat_finish(None)
                self._lat = {"speech_end": time.monotonic()}
            if not m["speech"] and m.get("dropped") and self.companion.state == "listening" \
                    and not self.engine.busy:
                self.companion.set_state("idle")
                self.pop.set_state("idle")
        if m.get("barge") and self.voice_out.speaking:
            # Someone talks while she speaks: she only gets QUIET (ducked). She stops only if what was said turns
            # out to be for her (her name, "para", a new request: see _utter). Other voices in the house, the TV or
            # her own echo no longer cut her mid-sentence («te cortaste» with nobody talking to her).
            self.voice_out.duck()
            self.duck_until = time.monotonic() + 6.0
            sev("ear_debug", {"barge": True}, "barge: alguien habló mientras ella hablaba (la bajo, no la corto)")
        if m.get("transcribing"):
            self.stt_pending += 1
        if isinstance(m.get("draft"), str) and m["draft"].strip() and "text" not in m \
                and (self._engaged() or re.search(r"\baura\b", m["draft"], re.I)):
            # his words while he talks: his own bubble, live (never over what she is saying). Only when she is
            # listening to him (her name in it, or a conversation / task / question open): house talk and the TV
            # are not shown (the popup was full of other people's words).
            self.companion.transcript(m["draft"].strip(), live=True)
        if isinstance(m.get("draft"), str) and m["draft"].strip() and "text" not in m:
            self._parar_en_vivo(m["draft"].strip())
        if "text" in m and self._lat and "stt" not in self._lat:
            self._lat.update(stt=time.monotonic(), ear_ms=m.get("ms"), wait_ms=m.get("wait_ms"), via=m.get("stt"))
        if "text" in m and m.get("local") is not None and (m.get("local") or "") != (m.get("text") or ""):
            log_task(f"  oído: {m.get('stt')} «{m.get('text')}» (local decía «{m.get('local')}»)")
        if "aec" in m:
            self._aec_state(bool(m["aec"]), str(m.get("error") or ""))
        if "text" in m:
            # when he STARTED talking (the follow-up window counts from there, not from when he finished)
            self._utt_start = time.monotonic() - float(m.get("secs") or 0) - float(m.get("wait_ms") or 0) / 1000
            text = "" if m.get("empty") else (m["text"] or "")  # empty: noise with no words = rejected
            text = vocab_guard(text, m.get("local") or "", getattr(self, "vocab_names", ""))
<<<<<<< nuestro
            self._heard_wav = m.get("wav") or None  # every utterance event of this turn names its recording
            why = self._hallucination(text, m) or self._acoustic_drop(text, m)
=======
            self.engine.oido = engine.otro_oido(text, m.get("local") or "")
            why = self._hallucination(text, m)
>>>>>>> linux
            if why:
                log_task(f"  descartado ({why}): «{text[:80]}»")
                self._utter(text, False, why, stt=m.get("stt"), local=m.get("local"), db=m.get("db"),
                            echo=bool(m.get("echo")))
                text = ""
            elif not text.strip() and m.get("wav"):
                # nothing is lost without a trace: a real stretch of sound shows in the panel as «Omitido»
                secs = float(m.get("secs") or 0)
                sev("utterance", {"text": "", "for_aura": False, "why": "sin palabras", "wav": m.get("wav"),
                                  "db": m.get("db"), "echo": bool(m.get("echo")), "secs": m.get("secs"),
                                  "stt": m.get("stt")},
                    f"(sonido sin palabras · {secs:.1f} s)" if secs >= 0.8 and not m.get("echo") else "")
                if secs >= 0.8:
                    self._feed_soon()
            self._heard_echo = bool(m.get("echo"))  # it sounded while her voice was coming out of the speakers
            self._heard_local = m.get("local") or ""  # the local transcriber may have kept her name when the cloud
            self._transcribed(text, None, complete=bool(m.get("complete")), part=bool(m.get("part")))
            self._heard_local = ""
            self._heard_wav = None
            self._heard_echo = False
            self._utt_start = float("inf")  # only for this sentence: never a stale start for a later check
        elif m.get("failed"):  # the transcription failed: nothing is pending any more
            self._transcribed("", None)
        if "cloud_down" in m:
            self._nube_caida(str(m["cloud_down"] or ""), bool(m.get("only")))
        if m.get("voz") and m.get("dropped") and time.monotonic() - max(
                self.conversation_until, getattr(self, "_oido_desde", 0.0)) < 120:
            # seconds of a real voice and not one word understood, near a conversation or just after starting: he sees
            # it (he thought she was dead); in the house's normal noise nothing is shown
            self.companion.heard(textos.t("heard_unclear"), hint=textos.t("repeat_please"))
            sev("utterance", {"text": "", "for_aura": False, "why": "voz sin palabras", "secs": m["voz"]},
                f"(voz sin palabras · {float(m['voz']):.1f} s)")
        if m.get("cloud_stats") is not None:
            self._cloud_stats(m["cloud_stats"])
        if m.get("error"):
            log_task(f"oído: {m['error']}")
            self._status_error("oido_error", str(m["error"]))
        return False

<<<<<<< nuestro
    def _utterance(self, pcm: bytes) -> None:
        bucle.post(partial(self._heard, pcm))

    def _heard(self, pcm: bytes) -> bool:
        # The mic stays open while this transcribes (~0.3 s): nothing you say is lost.
        self.stt_pending += 1

        def work():
            try:
                text = self.stt.transcribe(pcm)
                bucle.post(partial(self._transcribed, text, None))
            except Exception as exc:  # noqa: BLE001
                bucle.post(partial(self._transcribed, "", str(exc)))

        threading.Thread(target=work, daemon=True).start()
        return False

=======
>>>>>>> linux
    HALLU = re.compile(r"^[\w./-]+\.(py|js|json|md|txt|sh|html|css)$|^[\d\s:.,-]+$|^(gracias|subtítulos.*|"
                       r"amara\.org.*|thank you\.?)$", re.I)

    def _hallucination(self, text: str, m: dict) -> str:
        """The cloud transcriber's inventions: it returned words where the local model heard nothing at all
        («aura_app.py», «00:00»). Real speech the local model missed is kept when it has 2+ words."""
        t = (text or "").strip()
        if not t or m.get("stt") in (None, "local") or m.get("local") is None or (m.get("local") or "").strip():
            return ""
        if self.HALLU.match(t) or (" " not in t and not re.fullmatch(r"(?i)a?ura[.!?]*", t)):
            return "alucinación: el modelo local no oyó nada"
        return ""

    HIS_LEVELS = 8  # his level = median of his last named turns (voice.drop_reason: far voices)

    def _his_level(self) -> float | None:
        lv = getattr(self, "_his_db", None) or []
        return sorted(lv)[len(lv) // 2] if len(lv) >= 2 else None

    def _acoustic_drop(self, text: str, m: dict) -> str:
        """voice.drop_reason with what the ear measured (her echo, the level) and his usual level: a cloud
        invention, her own voice back through the speakers, a far voice. Named turns teach his level."""
        if not (text or "").strip():
            return ""
        named = voice.is_named(text, m.get("local") or "") or voice.only_her_name(text) or voice.calls_aura(text)
        echo = bool(m.get("echo"))
        said = getattr(self, "_last_said", None)  # what she was saying (her echo would be made of these words)
        her = said[0] if said and time.monotonic() - said[1] < 60 else None
        why = voice.drop_reason(text, local=m.get("local"), stt=m.get("stt"), echo=echo, db=m.get("db"),
                                his_db=self._his_level(), named=named,
                                stop=echo and voice.is_stop(text, True), her=her,
                                engaged=m.get("mode") == "engaged" or self._in_conversation())
        if not why and named and isinstance(m.get("db"), (int, float)) and not echo:
            self._his_db = (list(getattr(self, "_his_db", None) or []) + [float(m["db"])])[-self.HIS_LEVELS:]
        return why

    def _aec_state(self, on: bool, err: str) -> None:
        """The ear says whether Windows' echo canceller really runs. A fallback to the plain microphone is told
        loud (event, log, Ajustes, a line in the panel), never silent: without it she hears her own voice."""
        prev = getattr(self, "aec_status", None)
        self.aec_status = "activa" if on else f"NO activa: {err[:200]}"
        if on:
            log_task("micrófono: cancelación de eco de Windows activa")
            return
        sev("error", {"where": "aec"}, f"cancelación de eco: {err[:300]}")
        log_task(f"micrófono: SIN cancelación de eco ({err[:200]})")
        if prev != self.aec_status:
            try:
                self.pop.show_answer("No pude activar la cancelación de eco de Windows: me oiré a mí misma por los "
                                     "altavoces. Usa audífonos o mira Ajustes → Micrófono.", problem=True)
            except Exception:  # noqa: BLE001
                pass

    def _utter(self, text: str, for_aura, why: str = "", **extra) -> None:
        """Every utterance is an event (memory derives facts/preferences from the ones for her)."""
        if not text:
            return
<<<<<<< nuestro
        if getattr(self, "_heard_wav", None) and "wav" not in extra:
            extra["wav"] = self._heard_wav  # Ajustes → «Lo que oí» plays it
=======
        if store is not None and (clave := store.clave_dicha(text)):
            store.olvidar(clave)  # a password said aloud reaches her, never her memory
>>>>>>> linux
        sev("utterance", {"text": text, "for_aura": for_aura, "why": why or None, **extra}, text)
        self._feed_soon()
        if for_aura is True:
            if self._cintillo() is not None:
                self._cintillo().turno()  # what she answers now replaces what was passing
            self._last_for_aura = time.time()
            self._heard_at = time.monotonic()  # _followup: her question was answered
        if for_aura is True and self.voice_out.speaking:
            self.voice_out.fade_out()  # he spoke TO her over her voice: she yields
        if for_aura and memory is not None:
            try:
                memory.prefetch(text)  # embed now: context_for() finds the vector ready
            except Exception:  # noqa: BLE001
                pass

    def _media_refresh(self) -> None:
        """Any thread: which players are Playing now (never raises)."""
        try:
            self.media_playing = sistema.sonando()
        except Exception:  # noqa: BLE001
            self.media_playing = ()
        self.media_at = time.monotonic()

    def _media_loop(self) -> None:
        while True:
            if self.settings.get("open_mic"):
                self._media_refresh()
            time.sleep(2.0)

<<<<<<< nuestro
=======
    def _index_tick(self) -> bool:
        try:
            import buscar
            buscar.refresh()  # throttled inside; a thread, never this one
        except Exception as exc:  # noqa: BLE001
            log_task(f"índice de archivos: {exc}")
        return True

    def _gtk_heartbeat(self) -> bool:
        self._gtk_beat = time.monotonic()
        return True

    def _gtk_watchdog(self) -> None:
        """The interface thread must never stop (the pointer, the ring, her bubble freeze with it). When it is
        silent for > 0.6 s, what it is doing is logged once per stall: the exact line that blocks it."""
        import prioridad
        import vigia  # never sys._current_frames(): it freed Wnck objects on this thread and crashed the app
        main_id = threading.main_thread().ident
        logged_for = 0.0
        visto, antes = 0.0, (0, 0, 0)
        while True:
            t0 = time.monotonic()
            time.sleep(0.25)
            parado = time.monotonic() - t0 - 0.25
            if parado > 0.6:  # this thread did not run either: the whole program was stopped (swap, no CPU, suspended)
                sev("proceso_parado", {"ms": int(parado * 1000)}, "todo el programa")
            beat = self._gtk_beat
            if logged_for and beat != logged_for:  # the stall that was logged is over: how long it really was
                sev("gtk_libre", {"ms": int((beat - logged_for) * 1000)}, "")
                logged_for = 0.0
            if beat != visto:  # it moved: what it has spent up to here, to tell why it stops if it does
                visto, antes = beat, prioridad.gastos(os.getpid())
            late = time.monotonic() - beat
            if late > 0.6 and logged_for != beat:
                logged_for = beat
                try:
                    nucleo = vigia.dormidos_en()  # first: it changes at once
                    dumped = vigia.pilas()
                    otros = vigia.otros(main_id, dumped)
                    cpu, cola, disco = (b - a for a, b in zip(antes, prioridad.gastos(os.getpid())))
                    sev("gtk_bloqueado", {"ms": int(late * 1000), "cpu_ms": cpu, "cola_ms": cola, "disco": disco,
                                          **({"nucleo": nucleo} if nucleo else {}),
                                          **({"otros": otros} if otros else {})},
                        vigia.donde(main_id, 5, dumped)[:900] or "?")
                except Exception:  # noqa: BLE001
                    pass

>>>>>>> linux
    def listen_window(self) -> tuple | None:
        """What the pointer shows: may he talk WITHOUT her name right now? The same tests as _addressed_why:
        ("busy", 0, 0) while she listens anyway (a task he asked for, her voice in a real exchange, a question,
        a sentence in progress), ("open", until, total) for the seconds after her voice, None when only her
        name wakes her. If he talks inside it and she does not answer, that is a bug."""
        now = time.monotonic()
        if self.one_shot or self.confirm_current is not None:
            return ("busy", 0.0, 0.0)
        if not self.settings.get("open_mic", True):
            return None
        if getattr(self, "pending_parts", None) or self._real_busy() or \
                ((self.voice_out.speaking or self.voice_speaking) and self.followup_armed):
            return ("busy", 0.0, 0.0)
        if now < self.conversation_until:
            if self.conversation_until != self._win_until:  # a new window (or a longer one): the ring refills
                self._win_until, self._win_total = self.conversation_until, self.conversation_until - now
            return ("open", self.conversation_until, max(0.1, self._win_total))
        return None

    def _window_tick(self) -> bool:
        try:
            fn = getattr(self.companion, "set_window", None)
            if fn is not None:
                fn(self.listen_window())
        except Exception as exc:  # noqa: BLE001
            if not getattr(self, "_win_warned", False):
                self._win_warned = True
                log_task(f"puntero: ventana falló: {exc}")
        return True

    def _woke(self) -> None:
        fn = getattr(self.companion, "woke", None)
        if fn is not None:
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def _real_busy(self) -> bool:
        """A task he really asked for is running (not a Claude message, not one a name-less match started)."""
        return any(ui.get("live") and ui.get("followup") for ui in self.task_ui.values())

    def _addressed_why(self, text: str, named: bool) -> str:
        """Why this utterance is for Aura ("" = it is not). Never empty for one that goes to her."""
        if self.one_shot:
            return "one_shot"
        if named:
            return "named"
        if self.confirm_current is not None:
            return "confirm"
        if not self.settings["open_mic"]:
            return "mic_closed"
        if self.pending_parts:
            return "pending:" + (self.pending_why or "?")
        if time.monotonic() < self.conversation_until or \
                getattr(self, "_utt_start", float("inf")) < self.conversation_until - 0.3:
            return "conversation"  # he started inside the window (a long sentence may end after it)
        if self._real_busy():
            return "busy"
        lu = self.last_utt
        if lu and lu.get("routing") and time.monotonic() - lu.get("t", 0.0) < self.MERGE_GAP \
                and followup_ok(lu.get("why", "")):
            return "merge:" + lu.get("why", "")  # the rest of what he just said to her (_merge_backup joins them)
        if (self.voice_out.speaking or self.voice_speaking) and self.followup_armed:
            return "speaking"
        if self.settings.get("solo_nombre", True):
            # he wakes her with her name; after that only the follow-up window (followup_s after her voice ends)
<<<<<<< nuestro
            # and a running task listen without it (20/12 20:13: background talk 2 min later was taken as orders).
            # A word that sounds like «Aura» at the start («Auda, …», «Ahora vamos a Netflix») counts if it is an
            # order or a question for her (by meaning: «ahora vamos a comer» does not).
=======
            # and a running task listen without it (background talk 2 min later was taken as orders).
            # «Ahora, …» at the start is how the transcriber often writes «Aura, …»: an order that starts so counts.
>>>>>>> linux
            if voice.calls_aura(text) or voice.calls_aura(getattr(self, "_heard_local", "") or ""):
                return "named_like"
            return ""
        if voice.is_command(text):
            return "command"
        fa = getattr(voice, "for_aura", None)
        vocab = getattr(self, "vocab_names", "")
        if fa is not None and fa(text, vocab):
            hit = next((n.strip() for n in vocab.split(",") if n.strip() and voice.mentions_vocab(text, n)), "")
            return f"vocab:{hit}" if hit else "for_aura"
        if self._session_open():
            return "session"
        return ""

    def _seguir_open(self) -> float | None:
        """Seconds since the follow-up window closed, while a name-less line may still be judged by its meaning
        («seguir_s»). None: not that moment (no real exchange just before, or he turned it off)."""
        try:
            lim, base = float(self.settings.get("seguir_s", 30) or 0), float(self.settings.get("followup_s", 5) or 0)
        except (TypeError, ValueError):
            return None
        if lim <= 0 or base <= 0 or not self.conversation_until or not (
                self.followup_armed or getattr(self, "_charla_hasta", None) == self.conversation_until):
            return None
        start = getattr(self, "_utt_start", float("inf"))
        late = (start if start != float("inf") else time.monotonic()) - self.conversation_until
        return max(0.0, late) if late <= lim else None

    @staticmethod
    def _para_asistente(text: str) -> bool:
        """A new subject right after talking («¿ya sabes manejar el incógnito?», 21/12, lost at p=0.01)."""
        try:
            r = intent.classify(text, None, wait=0.15)
        except Exception:  # noqa: BLE001
            return False
        return r is not None and r.probs.get("not_for_aura", 1.0) < SIGUE_ORDEN

    def _sigue(self, text: str) -> str:
        """Said without her name a little after the window: does it go on with OUR conversation? «sigue:p» = yes,
        «duda:p» = the router decides (it may stay silent), "" = no. Every decision is an event with its reason."""
        late = self._seguir_open()
        if late is None:
            return ""
        last = self.engine.sched.last_ended()
        pedido = last.text if last is not None and last.source != "claude" else ""
        try:
            r = intent.relacion(text, (self.last_said or "")[:300].strip(), pedido[:300].strip(), wait=0.15)
        except Exception as exc:  # noqa: BLE001
            log_task(f"  seguimiento: {exc}")
            r = None
        now = time.monotonic()
        self._charla = [t for t in getattr(self, "_charla", ()) if now - t < 45]  # other talk heard lately
        ruido = "suena " + ", ".join(self.media_playing) if self.media_playing else \
            "hay otra gente hablando" if len(self._charla) >= 2 else ""
        p = 1.0 - r["nada"] if r else 0.0
        if r is None:
            why, reason = "", "sin clasificador"
        elif p >= (SIGUE_SI_RUIDO if ruido else SIGUE_SI) and len(text.split()) > 2:  # «osito, pero» scored 0.95
            why, reason = f"sigue:{p:.2f}", "continúa la conversación"
        elif p >= SIGUE_DUDA and not ruido:  # one or two words, always: «ciérralo» was dropped
            why, reason = f"duda:{p:.2f}", "no es seguro: decide el router"
        elif not ruido and len(text.split()) >= 3 and self._para_asistente(text):
            why, reason = f"duda:{p:.2f}", "otro tema, pero parece dicho a mí: decide el router"
        else:
            why, reason = "", "no continúa la conversación" + (f" ({ruido})" if ruido else "")
        if not why and p < SIGUE_DUDA:
            self._charla.append(now)
        sev("seguimiento", {"p": round(p, 3), "queja": round(r["queja"], 3) if r else None, "tarde_s": round(late, 1),
                            "ruido": ruido or None, "why": why or None, "razon": reason}, text)
        log_task(f"  sin «Aura», {late:.0f} s tarde: {reason} (p={p:.2f}): «{text[:80]}»")
        return why

    def _feed_soon(self) -> None:
        """Refresh the panel's conversation once, shortly (many lines arrive together)."""
        if not getattr(self, "_feed_pending", False):
            self._feed_pending = True
            bucle.after(300, self._feed_refresh)

    def _feed_refresh(self) -> bool:
        """The panel's conversation: the store is read on a worker, the panel is filled on the interface thread."""
        self._feed_pending = False
        if getattr(self, "_feed_reading", False):
            self._feed_again = True
            return False
        self._feed_reading = True

        def work():
            try:
                rows = store.query("SELECT ts, kind, text, data FROM events WHERE kind IN ('utterance', 'say') "
                                   "AND ts > ? ORDER BY id DESC LIMIT 40", (time.time() - 3600,))
            except Exception:  # noqa: BLE001
                rows = []
            bucle.post(partial(self._feed_fill, rows))

        threading.Thread(target=work, daemon=True, name="aura-feed").start()
        return False

    def _feed_fill(self, rows: list) -> bool:
        self._feed_reading = False
        if getattr(self, "_feed_again", False):
            self._feed_again = False
            self._feed_soon()
        items = []
        for r in rows:
            d = r["data"]
            if not isinstance(d, dict):
                try:
                    d = json.loads(d or "{}")
                except (TypeError, ValueError):
                    d = {}
            text = (r["text"] or "").strip()
            if not text:
                continue
            if r["kind"] == "say":
                if items and items[-1]["who"] == "aura" and items[-1].get("_app"):  # one reply said in parts
                    items[-1]["text"] = text + " " + items[-1]["text"]
                    items[-1]["_app"] = bool(d.get("append"))
                    continue
                items.append({"who": "aura", "text": text, "at": r["ts"], "_app": bool(d.get("append"))})
            elif d.get("for_aura"):
                items.append({"who": "tu", "text": text, "at": r["ts"]})
            elif not str(d.get("why") or "").startswith("alucinación"):  # the transcriber's inventions: noise
                items.append({"who": "omit", "text": text, "at": r["ts"], "why": d.get("why") or ""})
            if len(items) >= 8:
                break
        try:
            self.pop.set_feed(items)
        except Exception:  # noqa: BLE001
            pass
        return False

    def _session_open(self) -> bool:
        """He spoke to her within sesion_s (also across a restart: the store remembers when)."""
        lim = float(self.settings.get("sesion_s", 0) or 0)
        if lim <= 0:
            return False
        last = getattr(self, "_last_for_aura", None)
        if last is None:
            last = 0.0
            try:
                rows = store.query("SELECT ts FROM events WHERE kind = 'utterance' AND "
                                   "json_extract(data, '$.for_aura') = 1 ORDER BY id DESC LIMIT 1")
                last = float(rows[0]["ts"]) if rows else 0.0
            except Exception:  # noqa: BLE001
                pass
            self._last_for_aura = last
        return time.time() - last < lim

    def _engaged(self) -> bool:
        """She is in a conversation, working, asking or talking: nothing he says may be dropped silently."""
        return bool(self._in_conversation() or self.one_shot or self.confirm_current is not None
                    or self.voice_out.speaking or self.voice_speaking)

    def _in_conversation(self) -> bool:
        return time.monotonic() < self.conversation_until or self.engine.busy

    def _unduck(self) -> None:
        self.duck_until = 0.0
        self.voice_out.unduck()

    def _transcribed(self, text: str, err: str | None, complete: bool = False, part: bool = False) -> bool:
        self.stt_pending = max(0, self.stt_pending - 1)
        if err:
            self._unduck()
            self.companion.set_state("error", "No te entendí")
            self._resume_parts()
            return False
        if self._is_echo(text) or not voice.looks_real(text):
            if text.strip():
                why = "eco de su voz" if self._is_echo(text) else "ruido"
                log_task(f"  descartado ({why}): «{text[:80]}»")
                self._utter(text, False, why)
            self._unduck()  # a cough, a knock, her own voice: she goes on at full volume
            self._resume_parts()
            if self.one_shot and not self.pending_parts and not self.one_shot_close_at:
                self.companion.set_state("error", "No te oí bien")
            elif self.companion.state == "listening" and not self.engine.busy:
                self.companion.set_state("idle")
                self.pop.set_state("idle")
            return False
<<<<<<< nuestro
        # her name in either transcript: 20/12 11:05 the cloud wrote «Okay, ahora pausa…» where the local model
        # heard «Okay, Aura, eh, pausa…», and the playing video's gate dropped his order as its dialogue.
        local = getattr(self, "_heard_local", "") or ""
        named = bool(voice.is_named(text, local)
                     or re.search(r"\b(?:aura|ura)\b", text, re.I)
                     or re.search(r"\baura\b", local, re.I)
                     or voice.calls_aura(text) or voice.calls_aura(local))
        busy = self.engine.busy
        talking = self.voice_out.speaking or self.voice_speaking
        if (named or voice.only_her_name(text)) and getattr(self, "_heard_echo", False) and self._her_words(text):
            # «Soy Aura» in HER voice, back through the speakers: her own name never stops her or answers «¿Sí?»
            log_task(f"  descartado (eco de su voz con su nombre): «{text[:80]}»")
            self._utter(text, False, "eco de su voz")
            self._unduck()
            return False
        if named or voice.only_her_name(text):
            self._woke()  # green flash on the pointer: she heard her name
        if named and talking:  # he calls her while she talks: she stops and listens (it only ducked before)
            self.voice_out.hush()
            talking = False
        if voice.only_her_name(text) and not self.pending_parts:
            # only her name («Aura», «Oye Aura»): answer at once, no model call, and listen (20/12 20:37: a lone
            # «Aura» got no answer at all). «¿Sí?» is a question: the window is followup_pregunta_s.
            self._utter(text, True, "named")
            self.companion.heard(text)
            self.followup_armed = True
            self._reply("¿Sí?")
=======
        words = re.sub(r"[^\wáéíóúñü ]", "", text.lower()).split()
        # her name in either transcript: 20/12 the cloud wrote «Okay, ahora pausa…» where the local model
        # heard «Okay, Aura, eh, pausa…», and the playing video's gate dropped his order as its dialogue.
        named = bool(re.search(r"\b(?:aura|ura)\b", text, re.I)
                     or re.search(r"\baura\b", getattr(self, "_heard_local", "") or "", re.I)
                     # «Ahora, …» sounds like her name; in a call it is what he tells the others
                     or (not llamada.en_llamada() and (voice.calls_aura(text)
                                                       or voice.calls_aura(getattr(self, "_heard_local", "") or ""))))
        busy = self.engine.busy
        talking = self.voice_out.speaking or self.voice_speaking
        if named:
            self.companion.woke()  # aqua flash on the pointer: she heard her name
            if getattr(self, "_muda", False) and not re.search(r"\b(?:no digas|no hables|calla|silencio)", text, re.I):
                self._muda = False
                sev("muda", {"on": False}, text)
        if named and talking:  # he calls her while she talks: she stops and listens (it only ducked before)
            self._callar()
            self._stop_speaking()
            talking = False
        i = voice.opener_sounds_like_aura(text)
        if i >= 0 and not voice._words(text[i:]) and not self.pending_parts:
            # only her name («Aura», «Oye Aura»): answer at once, no model call, and listen (a lone
            # «Aura» got no answer at all)
            self._utter(text, True, "named")
            self.companion.heard(text)
            self._reply(textos.t("yes"))
>>>>>>> linux
            self.conversation_until = max(self.conversation_until, time.monotonic() + self._followup() + 3)
            self._sync_ear()
            return False
        ctx = self._route_ctx()
        if self._seguir_open() is not None:
            ctx["conversation"] = True  # moments after an exchange: judged with what she said (_sigue), not alone
        d = router.rules(text, ctx)
        if d is not None and d.intent == "not_for_aura" and (d.extra or {}).get("why") in ("vocativo", "semantic") \
                and not named:
            # «Oye Ana, ...», «Pedro, ...»: someone talking to someone else. Silent, shown dim.
            self._unduck()
            self.companion.heard(text)
            log_task(f"  (no es para mí: {text[:80]})")
            self._utter(text, False, (d.extra or {}).get("why") or "vocativo")
            if self.companion.state == "listening" and not busy:
                self.companion.set_state("idle")
                self.pop.set_state("idle")
            return False
        if d is not None and d.intent == "set_mode" and not self.pending_parts:
            self.dispatch(d, text, "voice")  # «modo manual»: specific enough to act on at once
            return False
        if d is not None and (d.intent in CONTROL or (d.intent in QUICK and (busy or talking))) \
                and not self.pending_parts and (
                busy or talking or self.confirm_current is not None or named or self.one_shot):
            # "para", "sí", "espera", "cállate": at once, whole short utterances only (router.rules)
            self.dispatch(d, text, "voice")
            return False
        # A conversation, a task he asked for, a question, her voice: everything is routed (the router can still
        # say it was not for her). Idle: only the name, an order or one of this PC's names (or the mic button).
        why = self._addressed_why(text, named) or self._sigue(text)
        # The mic carries people (him or someone asking her), never "the system's audio": a player that is
        # playing no longer gets his words dropped as its dialogue. Listening to / playing the PC's own
        # sound is a separate thing (the media tools), not a filter on the mic.
        media = ""
        if media:
            # A video / the TV is playing and it is not her name nor a short order: its dialogue, never a task.
            log_task(f"  descartado (suena {media}; {why}): «{text[:80]}»")
            self._utter(text, False, f"media:{media}", was=why)
            self._unduck()
            if not busy:
                self.companion.heard(text, hint="suena un vídeo: dime «Aura»")
                if self.companion.state == "listening":
                    self.companion.set_state("idle")
                    self.pop.set_state("idle")
            self._resume_parts()
            return False
        if not why:
            # Chatter or noise, not for Aura: shown dim, nothing sent.
            log_task(f"  descartado (no era para mí, estaba libre): «{text[:80]}»")
            self._utter(text, False, "libre y no dirigido a Aura")
            hint = ""
            if len(text.split()) > 4 and time.monotonic() - self.conversation_until < 120:
                hint = "no me dijiste «Aura»"  # just after a conversation he probably meant her: never invisible
            self._unduck()
            if not busy or hint:
                self.companion.heard(text, hint=hint)
                if self.companion.state == "listening":
                    self.companion.set_state("idle")
                    self.pop.set_state("idle")
            return False
        if not self.pending_parts:
            self.pending_why = why
        if "duda:" not in why:  # a doubtful one is written once the router has decided (route_and_dispatch)
            self._utter(text, True, why)
        if talking:  # he is talking to her: her current speech fades out now
            try:
                self.voice_out.fade_out()
            except Exception:  # noqa: BLE001
                pass
        # Pieces of one sentence (you paused mid-way) are joined before Aura acts.
        self.pending_parts.append(text)
        self.parts_since = time.monotonic()
        joined = " ".join(self.pending_parts)
<<<<<<< nuestro
        self.companion.transcript(joined)
        self.pending_timer = bucle.cancel(self.pending_timer)
=======
        (self.companion.heard if "duda:" in why else self.companion.transcript)(joined)
        self.pending_timer = gtk_safe.source_remove(self.pending_timer)
>>>>>>> linux
        self.part_open = part
        if part:
            return False  # a >30 s monologue was split here: the rest follows, act on the whole at the end
        if complete and not self.speaking_now and not self.stt_pending:
            self._flush_parts()  # the ear closed the sentence: no extra wait
        else:
            self.pending_timer = bucle.after(280, self._flush_parts)
        return False

    def _resume_parts(self) -> None:
        """A rejected/failed piece after a split monologue: what was already heard still goes out."""
        if self.pending_parts and not self.pending_timer:
            self.part_open = False
            self.pending_timer = bucle.after(280, self._flush_parts)

    def _flush_parts(self) -> bool:
        waited = time.monotonic() - self.parts_since
        if (self.speaking_now or self.stt_pending) and waited < 1.5:
            return True  # still talking or transcribing: wait for the rest (never long: noise can look like talk)
        self.pending_timer = 0
        text = " ".join(self.pending_parts).strip()
        self.pending_parts = []
        why, self.pending_why = self.pending_why, ""
        if text:
            strip = getattr(voice, "strip_name", None)
            text = strip(text) if strip is not None else (
                re.sub(r"^\s*(?:oye\s+|hola\s+)?a?ura\b[\s,.:;!¡¿?]*", "", text, flags=re.I).strip() or text)
            if why == "named_like":  # «Auda, vamos a Netflix»: what sounded like her name is not part of the order
                i = voice.opener_sounds_like_aura(text)
                text = (text[i:].strip(" ,.;:") or text) if i >= 0 else text
            self.route_and_dispatch(text, source="voice", why=why or "?")
        if self.one_shot:
            # Ctrl+Space with the mic closed: keep it open a moment more, a second piece may follow.
            self.one_shot_close_at = time.monotonic() + 1.5
        return False

    def request(self, text: str, source: str = "typed") -> None:
        """Every request, typed or spoken."""
        self.route_and_dispatch(text, source)

    # ---------------------------------------------------------------- routing
    LIVE_STOP_P = 0.9  # how sure the local classifier must be that a half-said phrase means «stop everything»

    def _parar_en_vivo(self, draft: str) -> None:
        """«para», «cancela» while he is still talking: she stops at once, without waiting for the end of his turn and
        the cloud's text («cancela, cancela, cancela» arrived when the task had already finished). Only
        while she works or speaks and is listening to him; the meaning comes from the local classifier (any
        language), on a worker thread. GTK thread."""
        ctx = self._route_ctx()
        if not (ctx["busy"] or ctx["speaking"]) or not self._engaged() or len(draft.split()) > 12:
            return
        if time.monotonic() - getattr(self, "_paro_vivo", 0.0) < 3.0:
            return

        def work():
            try:
                r = intent.classify(draft, ctx, wait=0.35)
            except Exception:  # noqa: BLE001
                return
            if r is not None and r.label == "cancel_all" and r.p >= self.LIVE_STOP_P:
                GLib.idle_add(self._paro_vivo_ya, draft, r.p)

        threading.Thread(target=work, name="aura-paro-vivo", daemon=True).start()

    def _paro_vivo_ya(self, draft: str, p: float) -> bool:
        if not (self.engine.busy or self.voice_out.speaking or self.confirm_current is not None):
            return False
        self._paro_vivo = time.monotonic()
        sev("route", {"intent": "cancel_all", "text": draft, "conf": round(p, 3), "source": "en vivo", "from": "voice"},
            draft)
        self.stop_all()
        return False

    def _route_ctx(self) -> dict:
        sched = self.engine.sched
        recent = sched.recent()
        # one being cancelled is already gone; a message from Claude Code is not something he is talking about
        act = [t for t in sched.active() if not t.cancel.is_set() and t.source != "claude"]
        return {
            "busy": bool(act),
            "asked": bool(getattr(self, "_last_said", None) and self._last_said[0].rstrip().endswith("?")
                          and time.monotonic() - self._last_said[1] < 60),
            "speaking": bool(self.voice_out.speaking or self.voice_speaking),
            "since_said": (time.monotonic() - self._last_said[1]) if getattr(self, "_last_said", None) else None,
            "last_said": (self._last_said[0] if getattr(self, "_last_said", None)
                          and time.monotonic() - self._last_said[1] < 90 else None),
            "conversation": bool(self._in_conversation() or (getattr(self, "_last_said", None)
                                                             and time.monotonic() - self._last_said[1] < 30)
                                 or self._session_open()),
            "confirm": self.confirm_current[0] if self.confirm_current else None,
            "tasks": [t.row() for t in act if not t.parent]
            + [{"id": k, "state": "running", "text": f"comando de fondo: {j['text'][:60]}", "hands": False, "last": ""}
               for k, j in list(self.engine.fondo.items()) if j.get("state") == "running"],
            "hands_owner": sched.hands.owner,
            "recent": recent.id if recent else None,
            "recent_age": (time.monotonic() - recent.t0) if recent else None,
            "recent_acted": bool(recent.acted) if recent else False,
            "recent_source": recent.source if recent else "",
            "paused": any(not t.resume.is_set() for t in act),
            "fondo": self._fondo(),
            "mode": self.engine.mode(),
            "llamada": ", ".join(llamada.en_llamada()),
        }

    FONDO_TTL = 5.0

    def _fondo(self) -> str:
        """The last _fondo_read() (refreshed on a worker every FONDO_TTL s): reading the store here, on the
        interface thread, cost a query per utterance."""
        now = time.monotonic()
        cached = getattr(self, "_fondo_cache", None)
        if (cached is None or now - cached[0] > self.FONDO_TTL) and not getattr(self, "_fondo_busy", False):
            self._fondo_busy = True

            def work():
                try:
                    self._fondo_cache = (time.monotonic(), self._fondo_read())
                finally:
                    self._fondo_busy = False
            threading.Thread(target=work, daemon=True, name="aura-fondo").start()
        return cached[1] if cached else ""

    def _fondo_read(self) -> str:
        """Her background jobs (mejoras, encargos) running or ended in the last 10 min: the router must know,
<<<<<<< nuestro
        or it answers «no me modifico sola» while one runs (20/12 12:55). Running (attempt), applied or waiting to
        be applied, failed with the reason (mejoras.fondo_text: the store, never her memory)."""
        if mejoras is not None:
            try:
                return mejoras.fondo_text()
            except Exception:  # noqa: BLE001
                pass
=======
        or it answers «no me modifico sola» while one runs."""
>>>>>>> linux
        try:
            rows = store.query("SELECT id, coalesce(job, 'mejora') AS job, state, reason, error FROM improvements "
                               "WHERE state IN ('starting', 'waiting', 'running', 'checking') OR coalesce(ended, 0) > ? "
                               "ORDER BY id DESC LIMIT 3", (time.time() - 600,))
        except Exception:  # noqa: BLE001
            return ""
        return "; ".join(f"{'m' if r['job'] == 'mejora' else 'e'}{r['id']} {r['job']} {r['state']}: "
                         f"{str(r['reason'] or '')[:70]}" + (f" ({str(r['error'])[:40]})" if r.get("error") else "")
                         for r in rows)

    MERGE_GAP = 1.5  # s: a new utterance this soon after the last one may be the rest of the same thought
    NO_MERGE = {"cancel_all", "cancel_one", "pause", "resume", "confirm_yes", "confirm_no", "speech_ctl", "repeat",
                "status", "undo", "not_for_aura"}
    last_utt: dict | None = None
    _utt_cur: dict | None = None

    def _merge_backup(self, text: str, d=None, t_arr: float | None = None) -> str | None:
        """Backup for the ear's pause handling: «abre» … 1 s … «YouTube» = one thought. If the previous voice
        utterance closed < MERGE_GAP s ago and what it started has not spoken or acted yet (still routing or
        waiting for the LLM; no tool with side effects), that request is dropped and the two go as one.
        d: this utterance's stage-0 decision (already made off the interface thread). Returns the merged text, or
        None (then today's interruption taxonomy applies)."""
        prev = self.last_utt
        now = t_arr if t_arr is not None else time.monotonic()
        if not prev or now - prev["t"] > self.MERGE_GAP or prev.get("dropped") or self._asking():
            return None
        if d is not None and d.intent in self.NO_MERGE:
            return None
        tid = prev.get("tid")
        if tid is None:
            if not prev.get("routing"):
                return None  # it was answered by a rule (a reply, a cancel...): nothing to take back
        else:
            t = self.engine.sched.get(tid)
            ui = self.task_ui.get(tid) or {}
            if t is None or not t.active or ui.get("n") or ui.get("spoken") or ui.get("blocks") or ui.get("side") \
                    or ui.get("acted") or ui.get("status_said") or t.acted:  # n: past its first LLM call
                return None
            ui["merged"] = True
            self.engine.cancel(tid)
        prev["dropped"] = True
        merged = f"{prev['text'].rstrip(' .,…')} {text.strip()}"
        log_task(f"  junto «{prev['text'][:60]}» + «{text[:60]}» (pausa de {time.monotonic() - prev['t']:.1f} s)")
        sev("merge", {"prev": prev["text"], "text": text, "merged": merged, "task": tid,
                      "gap": round(time.monotonic() - prev["t"], 2), "was": "task" if tid else "routing"}, merged,
            task=tid)
        return merged

    def route_and_dispatch(self, text: str, source: str = "typed", why: str = "", merged: bool = False) -> None:
        """Every utterance. Stage 0 (the small semantic head: an embedding, ~10 ms but up to 0.35 s when the
        embedder is busy indexing memory) runs on its own thread, in order, so the interface never waits for it;
        the decision comes back here (_routed). When Aura is busy and no rule fits, the LLM router (its own
        thread too). «Para», «pausa», «¿cómo vas?» are decided by stage 0 and answered at once."""
        problem = self.engine.ready()
        if problem:
            self.pop.show_answer(problem + " Ábrelo en Ajustes → Motor.", problem=True)
            self.companion.set_state("error", "Falta la clave del motor")
            return
        why = why if source == "voice" else (why or source)
<<<<<<< nuestro
=======
        if source == "voice":
            text = self._merge_backup(text) or text
            utt = self.last_utt = {"text": text, "t": time.monotonic(), "tid": None, "routing": False, "why": why}
        # her answer may open the follow-up window only after a real exchange (never a video naming its title)
        self.followup_armed = source != "voice" or followup_ok(why)
        self._charla_hasta = None
>>>>>>> linux
        ctx = self._route_ctx()
        if why in ("named", "named_like", "conversation", "typed", "session") or source != "voice":
            # he called her by name (stripped from text by now) or typed it: never dropped by the small head alone
            # («Hola Aura, parece que ya te restauraron…» -> not_for_aura 0.83 once the name was cut)
            ctx["conversation"] = True
<<<<<<< nuestro
        self.routing += 1  # seen at once: she is on it
        self._hud_sync()
        self._route_q.put((text, source, why, ctx, time.monotonic(), merged))

    def _router_loop(self) -> None:
        """Stage 0 of the router, one utterance after another (the order he spoke in), off the interface thread."""
        while True:
            text, source, why, ctx, t_arr, merged = self._route_q.get()
            t0 = time.monotonic()
            try:
                d = router.rules(text, ctx)
            except Exception as exc:  # noqa: BLE001
                log_task(f"  ruta: {exc}")
                d = None
            ms = (time.monotonic() - t0) * 1000
            if ms > 150:
                log_task(f"  ruta lenta: {ms:.0f} ms («{text[:40]}»)")
            bucle.post(partial(self._routed, text, source, why, ctx, d, t_arr, merged))

    def _routed(self, text: str, source: str, why: str, ctx: dict, d, t_arr: float, merged: bool) -> bool:
        self.routing = max(0, self.routing - 1)
        utt = None
        if source == "voice":
            m = None if merged else self._merge_backup(text, d, t_arr)
            if m:  # the rest of the previous thought: route the whole sentence again
                self.route_and_dispatch(m, source, why, merged=True)
                return False
            utt = self.last_utt = {"text": text, "t": t_arr, "tid": None, "routing": False, "why": why}
        # her answer may open the follow-up window only after a real exchange (never a video naming its title)
        self.followup_armed = source != "voice" or followup_ok(why)
=======
        duda = "duda:" in why
        if duda:
            ctx.update(conversation=True, sin_nombre=True, last_said=self.last_said or ctx.get("last_said"))
        d = None if duda else router.rules(text, ctx)
        mencion = why == "named" and _solo_mencion(text)
        if ctx.get("llamada") and source == "voice" and (why != "named" or mencion) and (d is None or d.intent not in CONTROL):
            # in a call, a sentence without her name is usually for the others: the router decides, told so, and
            # may stay silent (what he explained to the other person became tasks)
            ctx["sin_nombre"], d = True, None
>>>>>>> linux
        if d is not None and why == "session" and "label" not in (d.extra or {}):
            d = None  # no name, outside the follow-up window, the head unsure: the LLM router (it may stay silent)
        if d is not None:
            self._utt_cur = utt
            try:
                self.dispatch(d, text, source)
            finally:
                self._utt_cur = None
            return False
        if utt is not None:
            utt["routing"] = True
        if source == "voice" and not duda:
            self.companion.transcript(text)
        if ctx.get("busy") and (why in ("named", "named_like") or source != "voice" or self._quiza_corrige(text)):
            # he is probably correcting her: no new step of the old plan until it is known (never for house talk)
            self.engine.sched.hold(router.ROUTER_TIMEOUT + 0.5)
        cfg = self.engine.router_cfg()
        self.routing += 1
        self._hud_sync()

        def work():
            try:  # names from this PC by sound, so the router can tell "rockbot" means an app (~0.2 s: not here)
                import vocab
                ctx["hint"] = vocab.hint(text)
            except Exception:  # noqa: BLE001
                pass
            dec = router.llm_route(text, ctx, cfg)
<<<<<<< nuestro
            if dec.intent == "not_for_aura" and why in ("named", "named_like"):
                # he said her name (cut from the text the router saw): never silence (20/12 22:59, twice). The
=======
            if duda and dec.intent != "not_for_aura":
                p = float(re.search(r"duda:([\d.]+)", why).group(1))
                if dec.intent not in SIGUE_INTENTS or (dec.source == "fallback" and p < 0.7):
                    dec = router.Decision("not_for_aura", text=text, source=dec.source, extra={"why": "duda"})
            if dec.intent == "not_for_aura" and why == "named" and not (mencion and ctx.get("llamada")):
                # he said her name (it was cut from the text the router saw): never silence (twice). The
>>>>>>> linux
                # engine answers, or stays quiet itself if it really was for someone else
                dec = router.Decision("new_task", mode="parallel", text=text, extra={"why": "nombrada"})

            def done():
                self.routing = max(0, self.routing - 1)
                if duda:
                    si = dec.intent != "not_for_aura"
                    self._utter(text, si, why if si else "libre y no dirigido a Aura", decide=f"router ({dec.source})")
                if utt is not None:
                    utt["routing"] = False
                    if utt.get("dropped"):  # merged into the next utterance while it was routing
                        log_task(f"  ruta «{text[:60]}» descartada: se juntó con lo siguiente")
                        return False
                self._utt_cur = utt
                try:
                    self.dispatch(dec, text, source)
                finally:
                    self._utt_cur = None
                    if not self.routing:
                        self.engine.sched.hold(0)
                return False

            bucle.post(done)

        threading.Thread(target=work, daemon=True).start()
        return False

    def _quiza_corrige(self, text: str) -> bool:
        """While she works: could this be about what she is doing? (local, ~10 ms; unknown = yes)"""
        t = self.engine.sched.recent()
        r = intent.relacion(text, (self.last_said or "")[:300].strip(), t.text[:300].strip() if t else "", wait=0.1)
        return r is None or r["nada"] < 0.9

    def dispatch(self, d, text: str, source: str = "voice") -> None:
        """One handler per intent. Runs on the GTK thread."""
        log_task(f"  ruta «{text[:80]}» -> {d}")
        lat = self._lat
        if source == "voice" and lat and "stt" in lat and "route" not in lat:
            lat.update(route=time.monotonic(), intent=d.intent, text=text[:120])
        sev("route", {"intent": d.intent, "target": d.target, "mode": d.mode, "text": text, "task_text": d.text,
                      "conf": d.conf, "source": d.source, "from": source}, text, task=d.target)
        if d.intent in ("modify", "add_step"):
            sev("correction", {"text": text, "task": d.target, "intent": d.intent, "conf": d.conf, "source": d.source},
                text, task=d.target)
        sched = self.engine.sched
        i = d.intent
        if i not in ("cancel_all", "speech_ctl"):
            self._unduck()
        if i == "set_mode":
            self.set_modo((d.extra or {}).get("mode", ""), spoken=True)
        elif i == "cancel_all":
            had = self.engine.busy or self.confirm_current is not None or any(
                j.get("state") == "running" for j in self.engine.fondo.values())
            self.stop_all()
            rest = [r for r in self.engine.background_rows() if r["kind"] != "fondo"]
            if had:
<<<<<<< nuestro
                self._reply("Paro todo." + (f" Sigue de fondo: {self._bg_names(rest)}; dime si lo paro también."
                                            if rest else ""))
        elif i == "cancel_one" and d.target and d.target in self.engine.fondo:
            self.engine.cancel_fondo(d.target)
            self._reply(f"Paro el comando de fondo: {self.engine.fondo[d.target]['text'][:40]}.")
=======
                self._reply(textos.t("stop_all"))
>>>>>>> linux
        elif i == "cancel_one":
            t = sched.get(d.target) or sched.recent()
            if t is None:
                self._reply(textos.t("idle"))
                return
            if self.confirm_current and self.confirm_current[2] == t.id:
                self._confirm_answer(False)
            self.engine.cancel(t.id)
            self._drop_speech(t.id)
            self._reply(textos.t("cancelled", what=t.short(36)))
        elif i == "pause":
            done = self.engine.pause(d.target)
            self._reply(textos.t("paused" if done else "idle"))
        elif i == "resume":
            done = self.engine.resume(d.target)
            self._reply(textos.t("resumed" if done else "nothing_paused"))
        elif i == "modify" and (d.extra or {}).get("parar") and (t := (sched.get(d.target) if d.target else sched.recent())) \
                is not None and t.active:
            # he complains about or questions what she is doing («¿qué haces metiéndote en otro chat?»):
            # she stops first, then answers him; she does not go on «fixing» it her own way
            self.engine.cancel(t.id)
            self._drop_speech(t.id)
            self._start_task(f"{text}\n[Paré «{t.short(50)}» porque él lo cuestionó: contéstale qué pasó y no sigas "
                             "actuando hasta que te diga qué hacer.]", "parallel", source)
        elif i in ("modify", "add_step"):
            t = sched.get(d.target) if d.target else sched.recent()  # never another task than the one he means
            said = text if router._fold(d.text or text) == router._fold(text) else f"{text} (es decir: {d.text})"
            otro = self.engine.toma_oido() if source == "voice" else ""
            if t is not None and t.active and self.engine.inject(
                    t.id, (said if i == "modify" else d.text or text) + (f"\n{otro}" if otro else ""), i):
                if i == "modify":  # what she was saying or asking belongs to the old plan
                    if self.confirm_current and self.confirm_current[2] == t.id:
                        self._confirm_answer(False)
                    self._drop_speech(t.id)
                    ui = self.task_ui.get(t.id) or {}
                    ui.update(speech=[], blocks=0, spoken=[])
                self.conversation_until = max(self.conversation_until, time.monotonic() + self._followup())
                if source == "voice":
                    self.companion.transcript(text)
            else:  # the task already ended: a new one (the history has what it did)
                self._start_task(d.text or text, "parallel", source)
        elif i == "new_task":
            self._start_task(d.text or text, d.mode or "parallel", source)
        elif i == "priority":
            t = sched.get(d.target)
            if t is None or not t.active:
                t = self._start_task(d.text or text, "parallel", source)
            if t is not None:
                self.engine.prioritize(t.id)
                self._reply(textos.t("that_first"))
        elif i in ("quick_answer", "chitchat"):
            if d.reply:
                self._reply(d.reply, show=True)
            elif i == "quick_answer":
                self._start_task(d.text or text, "parallel", source)
            else:
                self.companion.heard(text)
        elif i == "status" and not self.engine.tasks():
            # with nothing in progress it is not a question about her work: «¿cómo estás?», «estás lenta» (21/12,
            # 19:40: both answered «Ahora mismo no estoy haciendo nada»). The model answers it as conversation.
            if d.reply:
                self._reply(d.reply, show=True)
            else:
                self._start_task(d.text or text, "parallel", source)
        elif i == "status":
            self._reply(self.engine.status_text(), show=True)
        elif i == "repeat":
            self._reply(self.last_said or textos.t("nothing_said"), remember=False)
        elif i == "speech_ctl":
            what = router._fold((d.extra or {}).get("what") or d.text)
            if (d.extra or {}).get("label") == "speech_hush" or (d.extra or {}).get("callada") or \
                    any(w in what for w in ("call", "silencio", "shh", "chis", "no hables", "no digas")):
                self._callar()  # she goes quiet; the tasks go on
                self._muda = True  # and stays quiet (text only) until he calls her by name
                sev("muda", {"on": True}, text)
                self.companion.set_state("idle", "Callada hasta que digas «Aura»")
            elif not any(callable(getattr(self.voice_out, k, None)) for k in ("louder", "softer", "slower", "faster")):
                # her voice has no such quick knob, and «baja un poco más» may be about what she just did (20/12,
                # a page): the engine has the conversation and the settings
                self._start_task(text, "parallel", source)
            else:
                fn = None
                if "alto" in what or "fuerte" in what or "sube" in what:
                    fn = getattr(self.voice_out, "louder", None)
                elif "bajo" in what or "suave" in what or "baja" in what:
                    fn = getattr(self.voice_out, "softer", None)
                elif "despacio" in what or "lento" in what:
                    fn = getattr(self.voice_out, "slower", None)
                elif "rapido" in what:
                    fn = getattr(self.voice_out, "faster", None)
                if fn is not None:
                    fn()
                    self._reply(textos.t("better_now"))
                else:
                    self._unduck()
                    self._reply(textos.t("cannot_change"))
        elif i == "undo":
            undo = getattr(engine.desktop, "undo_last", None)
            if undo is not None:
                try:
                    res = undo()
                    self._reply(engine.clean_speech((res or {}).get("text", "")) if isinstance(res, dict)
                                else str(res or "Deshecho."))
                    return
                except Exception as exc:  # noqa: BLE001
                    log_task(f"  deshacer falló: {exc}")
            last, acts = self.engine.last_actions()
            if not acts:
                self._reply(textos.t("nothing_to_undo"))
                return
            self._start_task(f"Deshaz lo último que hiciste (fue: {'; '.join(acts[-3:])}). Si no se puede "
                             "deshacer, dilo en una frase.", "queue" if self.engine.busy else "parallel", source)
<<<<<<< nuestro
        elif i == "clarify":  # her question's window opens when her voice ends (followup_pregunta_s)
            self.followup_armed = True
            self._reply(d.reply or "¿A qué te refieres?", show=True)
=======
        elif i == "clarify":  # her answer's window opens when her voice ends (followup_s)
            if not d.reply and source == "voice" and followup_ok((self._utt_cur or {}).get("why", "")):
                # mid-conversation the router has no idea of what was being said; the engine has (he
                # was spelling his address and got «¿A qué te refieres?» twice)
                self._start_task(text, "parallel", source)
            else:
                self._reply(d.reply or textos.t("what_mean"), show=True)
>>>>>>> linux
        elif i in ("confirm_yes", "confirm_no"):
            self._answer_confirm(i == "confirm_yes")
        elif i == "not_for_aura":
            if not self.engine.busy:
                self.companion.heard(text)
        self._hud_sync()

    @staticmethod
    def _bg_names(rows: list) -> str:
        word = {"rutina": "la rutina", "mejora": "la mejora", "encargo": "el encargo"}
        return ", ".join(f"{word.get(r['kind'], r['kind'])} «{r['text'][:40]}»" for r in rows[:3])

    def _start_task(self, text: str, mode: str, source: str):
        was_busy = self.engine.busy
        if not was_busy and (self.voice_out.speaking or self.voice_speaking):
            # only what is SOUNDING is cut for a new request; an answer still being synthesized (3-5 s on the
<<<<<<< nuestro
            # slower voices) is kept, or every «buenas tardes»/«hmm» meanwhile left her mute (20/12 22:06)
            self.voice_out.hush()
=======
            # slower voices) is kept, or every «buenas tardes»/«hmm» meanwhile left her mute
            self._callar()
            self._stop_speaking()
>>>>>>> linux
        why = (self._utt_cur or {}).get("why", "") if source == "voice" else source
        real = source != "voice" or self._utt_cur is None or followup_ok(why)
        if real:  # while it runs, «busy» listens; after, followup_s from the end of her voice
            self.conversation_until = max(self.conversation_until, time.monotonic() + self._followup())
        t = self.engine.submit(text, mode, source, named=source == "voice" and why in ("named", "named_like"))
        if t is None:
            self._reply(textos.t("queue_full"))
            return None
        self.task_ui[t.id] = {"title": t.text, "t0": time.monotonic(), "steps": {}, "n": 0, "source": source,
                              "spoken": [], "acked": False, "live": True, "followup": real, "why": why}
        if self._utt_cur is not None and source == "voice":
            self._utt_cur["tid"] = t.id  # _merge_backup: the task this utterance started
        if source == "voice" and self._lat and "route" in self._lat and not self._lat.get("tid"):
            self._lat["tid"] = t.id
        if source == "voice":
            self.companion.transcript(text)
        if t.state == "queued":
<<<<<<< nuestro
            self._reply("Después de esto lo hago.")
        elif was_busy:  # accepted at once, next to what is already running (seen before its first step)
            n = len([x for x in self.engine.sched.active() if not x.parent and x is not t])
            if not self._asking():  # a pending «¿lo hago?» keeps its look
                self.companion.set_state("working", f"También: {t.short(30)}  +{n}")
            sev("accepted", {"task": t.id, "others": n, "mode": mode}, t.text[:200], task=t.id)
        self._pop_refresh()
=======
            self._reply(textos.t("after_this"))
        self._pop_refresh()
        self._update_sending()
>>>>>>> linux
        self.indicator.set_status(AppIndicator.IndicatorStatus.ATTENTION)
        self._sync_ear()
        return t

    # ---------------------------------------------------------------- speaking
    def _say(self, text: str, level: int = 1, append: bool = False, tag: str = "") -> None:
        text = engine.clean_speech(text)
        if not text:
            return
        sev("say", {"level": level, "append": append}, text, task=tag or None)
        self._feed_soon()
        if memory is not None and level < 2:
            memory.prefetch((self.last_said or text)[:300].strip())  # so judging what he says next (_sigue) does not wait
        if level == 0:
            self._last_said = (text, time.monotonic())  # router ctx "asked": a bare «sí/vale» answers her question
        if getattr(self, "_muda", False):
            return  # he asked for silence (21/12 «no digas nada, voy a compartir pantalla»): text only, until he
            # calls her by name again
        if self.tts_v2:
            try:
                self.voice_out.say(text, level=level, append=append, tag=tag)
                return
            except TypeError:
                self.tts_v2 = False
        self.voice_out.say(text)

    def _reply(self, text: str, show: bool = False, remember: bool = True) -> None:
        """A direct answer to what the user just said (level 0: it may cut task chatter)."""
        text = engine.clean_speech(text)
        if not text:
            return
        if remember:
            self.last_said = text
        self.companion.say(text)
        if show:
            self.pop.show_answer(text)
        self._say(text, level=0, append=True)

    def _can_stream(self, task) -> bool:
        """Speak a task's answer sentence by sentence while it streams: only with the queueing voice, and
        only when it is the only task (otherwise its answer is spoken whole, with its name)."""
        if not self.tts_v2 or not (self.settings.get("voice") or {}).get("enabled", True):
            return False
        if getattr(task, "source", "") == "claude":
            return False  # text only
        return len([t for t in self.engine.sched.active() if t.source != "claude"]) <= 1

    # ---------------------------------------------------------------- her written answers (cintillo.py, under the HUD)
    def _cintillo(self):
        return getattr(self.hud, "cintillo", None)

    def _cintillo_vivo(self) -> bool:
        c = self._cintillo()
        return bool(c is not None and c.active)

    def _cintillo_estilo(self) -> None:
        c = self._cintillo()
        if c is not None:
            c.style(self.settings.get("cintillo_vel"), self.settings.get("cintillo_letra"))

    def _al_cintillo(self, text: str) -> bool:
        """companion.say: does this text pass under the HUD instead of the box next to the pointer?"""
        c, cuando = self._cintillo(), self.settings.get("cintillo", "sin_voz")
        if c is None or cuando == "nunca" or (cuando != "siempre" and not self.voice_out.muda()):
            return False
        c.say(text)
        return True

    def _sin_sonar(self, text: str) -> bool:
        """A sentence of hers that will not sound (voice off, quota, network): it is read, not lost."""
        c = self._cintillo()
        if c is None or self.settings.get("cintillo", "sin_voz") == "nunca":
            return False
        text = " ".join(text.split())
        if text[-40:] not in c.text:  # the whole answer may be passing already
            c.say(text)
        self.companion.bubble = None
        return False

    def _callar(self) -> None:
        self.voice_out.hush()
        c = self._cintillo()
        if c is not None:
            c.clear()

    def _aura_level(self, level: float) -> None:
        """tts on_level (audio thread) -> hud.set_aura_level, which is thread-safe: called directly."""
        self.aura_level = float(level)
        if self.hud is not None:
            self._hud("set_aura_level", self.aura_level)

    def _hud(self, name: str, *args, **kw) -> None:
        if self.hud is None:
            return
        try:
            getattr(self.hud, name)(*args, **kw)
        except Exception as exc:  # noqa: BLE001
            if not self._hud_warned:
                self._hud_warned = True
                log_task(f"hud: {name} falló: {exc}")

    def _hud_sync(self) -> None:
        if self.hud is None:
            return
        if self.voice_speaking or self.voice_out.speaking or (self._cintillo_vivo() and not self.speaking_now):
            mode = "speaking"
        elif self.speaking_now and (self._in_conversation() or self.one_shot or self.confirm_current is not None):
            mode = "listening"
        elif self.engine.busy or self.routing:
            mode = "thinking"
        else:
            mode = "idle"
        if mode != self._hud_mode:
            self._hud_mode = mode
            self._hud("set_mode", mode)

    def _sync_ear(self) -> None:
        """What the ear needs to know: a short "sí"/"no" counts (short_ok), and Aura is engaged (a conversation,
        a question, a task or her voice): only then is the cloud transcriber worth paying for."""
        now = time.monotonic()
        confirm = self.confirm_current is not None
        self._ear_flag("short_ok", confirm or now < self.conversation_until)
        # Claude's messages and tasks a name-less match started: no ear cost; her voice only in a real exchange
        user_busy = self._real_busy()
        talking = (self.voice_speaking or self.voice_out.speaking) and self.followup_armed
        self._ear_flag("engaged", bool(confirm or now < self.conversation_until or user_busy or self.one_shot
                                       or talking))

    def _drop_speech(self, tid: str) -> None:
        drop = getattr(self.voice_out, "drop", None)
        if drop is not None:
            try:
                drop(tid)
            except Exception:  # noqa: BLE001
                pass

    NUBE = {"saldo": "se acabó el saldo de Gemini (se recarga en aistudio.google.com/billing)",
            "clave": "Gemini rechazó la clave", "cuota": "Gemini tiene la cuota al límite", "red": "no hay conexión con Gemini"}

    def _nube_caida(self, why: str, only: bool = False) -> None:
        """The cloud transcriber went out (or came back): she hears with the local model. Out of credit is told once,
        because only he can fix it; the rest is only noted."""
        antes, self._nube = getattr(self, "_nube", ""), why
        self._status()["oido_nube"] = self.NUBE.get(why, "") or "bien"
        log_task(f"  oído: la nube {'volvió' if not why else 'no está: ' + self.NUBE.get(why, why)}")
        sev("log", {"where": "oido", "nube": why or "ok"}, f"oído nube: {why or 'ok'}")
        if why and why != antes and (only or why in ("saldo", "clave")):  # only: no local model for his language
            text = textos.t("ear_none" if only else "ear_local", why=textos.t(f"cloud_{why}"))
            self.companion.say(text)
            self.pop.show_answer(text, problem=True)

    def _cloud_stats(self, stats) -> None:
        """The ear's cloud transcription use: logged, and a running total in settings (Ajustes shows it).
        The ear's numbers are CUMULATIVE for the life of its process (sent at startup, on every call or skip
        and every 60 s): only the growth since the last report is added. A new ear process (another pid, or
        a counter that went down) starts a new baseline."""
        if stats != self._status().get("cloud_stats"):  # it is sent every minute: once per change is enough
            log_task(f"  oído nube: {json.dumps(stats, ensure_ascii=False)[:300]}")
        if not isinstance(stats, dict):
            return
        self._status()["cloud_stats"] = dict(stats)  # aura_diagnostico(que=oido) reads the latest
        num = {k: float(v) for k, v in stats.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        pid = getattr(getattr(self.ear, "proc", None), "pid", None)
        last = getattr(self, "_cloud_last", None)
        if last is None or last.get("_pid") != pid or any(num.get(k, 0) < v for k, v in last.items() if k != "_pid"):
            last = {"_pid": pid}  # a new ear process: everything it reports is new
        d = {k: max(0.0, v - last.get(k, 0.0)) for k, v in num.items()}
        self._cloud_last = {"_pid": pid, **num}
        tok = d.get("tokens", 0.0) or d.get("est_tokens", 0.0)  # real tokens when the API gave them
        if not any(d.get(k) for k in ("calls", "audio_s", "skipped")) and not tok:
            return
        tot = self.settings.get("stt_cloud") or {}
        if tot.get("v") != 2:
            tot = {"v": 2}  # the old totals added cumulative reports up: start again
        for k in ("calls", "audio_s", "skipped"):
            tot[k] = round(tot.get(k, 0) + d.get(k, 0.0), 3)
        tot["tokens"] = round(tot.get("tokens", 0) + tok)
        self.settings["stt_cloud"] = tot
        sev("stt_cloud", {"calls": d.get("calls", 0), "audio_s": d.get("audio_s", 0), "tokens": tok,
                          "skipped": d.get("skipped", 0), "est": not d.get("tokens")})
        self.save()

    def _ear_flag(self, key: str, value: bool) -> None:
        """Tell the ear what the GUI knows: Aura is sounding ("tts"), a short answer is expected ("short_ok")."""
        if not self.ear.ready or self._ear_flags.get(key) == value:
            return
        self._ear_flags[key] = value
        self.ear._send({key: value})

    def _escape_para(self, n: int) -> None:
        """He pressed Escape n times in a row: everything stops, if there is anything to stop. In a terminal it takes
        three: two are a normal gesture there (vim, Claude Code)."""
        if not self.settings.get("escape_para", True) or not (
                self.engine.busy or self.confirm_current is not None or self.confirm_queue or self.voice_speaking
                or self.voice_out.speaking):
            return
        w = system_tools._screen().get_active_window()
        if n < (3 if w is not None and system_tools.is_terminal(w) else 2):
            return
        sev("escape_para", {"n": n}, "Él pulsó Escape seguido: lo paré todo.")
        self.stop_all()

    def stop_all(self) -> None:
        self.engine.cancel(None)  # every task; one stuck in a step is ended by the engine's watcher in 0.4 s
        self.engine.cancel_fondo(None)  # and the commands they left running in the background
        self._hud("hide_now")
        pending, self.confirm_queue = self.confirm_queue, []
        for item in pending:
            item[1](False)
        if self.confirm_current is not None:
            self._confirm_answer(False)
<<<<<<< nuestro
        self.voice_out.hush()
=======
        self._callar()
        self.stop_task()
>>>>>>> linux
        self.pop.end_task()
        self.companion.set_state("paused", "Detenido")
        self.pop.set_state("idle")
        self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        bucle.after(2500, lambda: self.companion.state == "paused" and self.companion.set_state("idle"))

    # ---------------------------------------------------------------- engine events
    TOOL_WORDS = {
        "ventanas": "Mirando ventanas", "ventana": "Ventana", "abrir_app": "Abriendo", "reabrir": "Reabriendo", "abrir_web": "Abriendo",
        "pestanas": "Pestañas", "barra_tareas": "Barra de tareas", "elementos": "Mirando", "pulsar": "Pulsando",
        "escribir": "Escribiendo", "teclas": "Teclas", "desplazar": "Desplazando", "leer": "Leyendo",
        "senalar": "Señalando", "clic": "Clic", "procesos": "Mirando procesos", "apps_instaladas": "Buscando apps",
        "archivos": "Archivos", "portapapeles": "Portapapeles", "comando": "Ejecutando",
        "terminal_escribir": "Escribiendo en la terminal", "agente_terminal": "Abriendo un agente",
        "media": "Reproductor", "volumen": "Volumen", "pantalla_completa_video": "Pantalla completa",
        "dibujar": "Dibujando", "esperar": "Esperando", "ver_pantalla": "Mirando la pantalla",
        "notificar": "Avisando", "aura_diagnostico": "Mirándome por dentro", "aura_mejorar": "Mejorándome",
        "aura_reiniciar": "Reiniciándome", "navegador": "Navegador", "medios": "Descargas", "novedades": "Mis cambios",
        "memoria": "Memoria", "escritorio": "Escritorio", "conector": "Conectores",
        # still runnable through desktop.run, no longer offered to the model
        "enfocar": "Cambiando a", "cambiar_pestana": "Pestaña", "cerrar_pestana": "Cerrando pestaña",
        "anclar": "Anclando", "desanclar": "Quitando", "mover_icono": "Moviendo", "buscar_archivos": "Buscando",
        "abrir_archivo": "Abriendo", "leer_pagina": "Leyendo la página", "borrar_dibujos": "Borrando dibujos",
    }
    ACTION_WORDS = {
        ("ventana", "enfocar"): "Cambiando a", ("ventana", "cerrar"): "Cerrando", ("ventana", "maximizar"): "Maximizando",
        ("ventana", "minimizar"): "Minimizando", ("ventana", "monitores"): "Mirando pantallas",
        ("pestanas", "listar"): "Mirando pestañas", ("pestanas", "cambiar"): "Cambiando a la pestaña",
        ("pestanas", "cerrar"): "Cerrando la pestaña", ("barra_tareas", "listar"): "Mirando la barra",
        ("barra_tareas", "anclar"): "Anclando", ("barra_tareas", "desanclar"): "Quitando de la barra",
        ("barra_tareas", "mover"): "Moviendo en la barra", ("dibujar", "borrar"): "Borrando dibujos",
        ("archivos", "buscar"): "Buscando archivos", ("archivos", "abrir"): "Abriendo",
        ("navegador", "pestanas"): "Mirando pestañas", ("navegador", "ir_pestana"): "Cambiando de pestaña",
        ("navegador", "abrir"): "Abriendo", ("navegador", "cerrar_pestana"): "Cerrando la pestaña",
        ("navegador", "leer"): "Leyendo la página", ("navegador", "pulsar"): "Pulsando",
        ("navegador", "escribir"): "Escribiendo", ("navegador", "rellenar"): "Rellenando",
        ("navegador", "subir"): "Subiendo", ("navegador", "tecla"): "Tecla",
        ("navegador", "desplazar"): "Desplazando", ("navegador", "avisos"): "Mirando avisos",
        ("navegador", "imagenes"): "Mirando imágenes", ("navegador", "descargar"): "Descargando",
        ("navegador", "red"): "Mirando la red", ("navegador", "media"): "Vídeo",
        ("navegador", "recargar_extension"): "Recargando la extensión",
        ("medios", "info"): "Mirando el vídeo", ("medios", "descargar"): "Descargando",
        ("memoria", "buscar"): "Recordando", ("memoria", "guardar"): "Guardando en memoria",
        ("memoria", "actualizar"): "Actualizando un recuerdo", ("memoria", "olvidar"): "Olvidando",
    }

    def _tool_label(self, name: str, args: dict) -> str:
        act = str(args.get("accion") or "").strip().lower().replace("ñ", "n")
        if name == "archivos":
            act = "abrir" if args.get("abrir") else "buscar"
        word = self.ACTION_WORDS.get((name, act))
        skip = ("id", "reemplazar", "enter", "doble") + (("accion",) if word else ())
        what = next((str(v) for k, v in args.items() if k not in skip and v), "")
        if name == "navegador" and act == "media":
            what = str(args.get("op") or "")
        elif name == "navegador" and act == "rellenar":  # the fields' labels, never their values (may be private)
            campos = args.get("campos")
            if isinstance(campos, str):
                try:
                    campos = json.loads(campos)
                except ValueError:
                    campos = [p.split("=", 1)[0].split(":", 1)[0] for p in re.split(r"[;\n]", campos)]
            names = list(campos) if isinstance(campos, dict) else [
                str(c[0] if isinstance(c, (list, tuple)) and c else c) for c in (campos or [])]
            what = ", ".join(str(n).strip() for n in names if str(n).strip())[:60]
        elif name == "navegador" and act == "subir":
            what = Path(str(args.get("archivo") or "")).name
        out = f"{word or self.TOOL_WORDS.get(name, name)} {what}".strip()
        if store is not None:
            out = store.mask_codes(out)  # typing a code read from the mail: «Escribir ••••••»
        # internal names are ASCII (tool APIs); what he reads is Spanish: «pestana» → «pestaña», «_» → space
        return re.sub(r"(?i)\b(pesta)n(as?)\b", r"\1ñ\2", out.replace("_", " "))

    def _live(self) -> list[str]:
        return [tid for tid, ui in self.task_ui.items() if ui.get("live")]

    def _pop_refresh(self) -> None:
        """The popover has one "Now" card: the newest live task, with "(+N)" for the others."""
        live = self._live()
        if not live:
            if getattr(self.pop, "task", None) is not None:
                self.pop.end_task()
            return
        ui = self.task_ui[live[-1]]
        if getattr(self.pop, "task", None) is None:
            self.pop.clear_answer()
            self.pop.start_task(ui["title"])
        title = ui["title"] + (f"  (+{len(live) - 1})" if len(live) > 1 else "")
        try:
            self.pop.now_title.set_text(title)
        except Exception:  # noqa: BLE001
            pass

    def _engine_event(self, tid: str, kind: str, data) -> None:
        if kind == "fondo":  # a command that went on in the background ended: say so (its own line)
            self._fondo_notice(data)
            return
        t = self.engine.sched.get(tid)
        if t is not None and t.parent:  # a part of another request (paralelo): its steps show, its parent answers
            self._part_event(t, kind, data)
            return
        ui = self.task_ui.setdefault(tid, {"title": t.text if t else tid, "t0": time.monotonic(), "steps": {},
                                           "n": 0, "source": t.source if t else "voice", "spoken": [],
                                           "acked": False, "live": True})
        live = self._live()
        others = len(live) - (1 if tid in live else 0)
        busy_ui = not self._asking()
        if kind in ("queued", "started"):
            ui["live"] = True
            self._pop_refresh()
            self.indicator.set_status(AppIndicator.IndicatorStatus.ATTENTION)
            if kind == "queued":
                self.companion.transcript(f"{ui['title']} (en cola)")
        elif kind == "thinking":
            if busy_ui and not others:
                self.companion.set_state("thinking", "Pensando")
                self.pop.set_state("thinking")
        elif kind == "waiting":
            log_task(f"  [{tid}] espera las manos ({data})")
        elif kind == "paused":
            if busy_ui:
                self.companion.set_state("paused", "En pausa" if not others else f"En pausa (+{others})")
        elif kind == "resumed":
            if busy_ui:
                self.companion.set_state("working", "Sigo")
        elif kind == "tool":
            cid, name, args = data
            if ui.get("speech") and not ui.get("blocks"):  # streamed words before a tool call were progress
                ui["progress"] = " ".join(ui.pop("speech"))
            if tasks_mod.classify(name, args) != "lectura":
                ui["side"] = True  # it is acting: a quick next utterance is no longer the same request
            label = self._tool_label(name, args)
            label = label[:44] + ("…" if len(label) > 44 else "")
            if t is not None:
                t.last = label
            ui["n"] += 1
            step = f"{tid}:{ui['n']}"
            ui["steps"][cid] = step
            self.pop.add_step(step, f"{tid} · {label}" if others else label)
            if busy_ui:
                self.companion.set_state("working", label + (f"  +{others}" if others else ""))
                self.pop.set_state("working")
        elif kind == "progress":  # a long command: elapsed time and its last output line, live
            _name, secs, line = data
            step = next(reversed(ui["steps"].values()), None) if ui.get("steps") else None
            base = ((t.last if t is not None else "") or "Ejecutando").split(" · ")[0]
            lab = f"{base} · {int(secs)} s" + (f" · {line[:48]}" if line else "")
            if step:
                self.pop.rename_step(step, lab)
            if busy_ui:
                self.companion.set_state("working", lab[:60] + (f"  +{others}" if others else ""))
            warn = float(self.settings.get("aviso_lento_s", 12) or 0)
            if warn and secs >= warn and not ui.get("slow_said") and ui.get("source") == "voice":
                ui["slow_said"] = True  # once per task; a fixed line, so its audio comes from the cache
                self._say(textos.t("taking_long"), level=1, append=True, tag=tid)
        elif kind == "tool_done":
            cid, name, args, res = data
            step = ui["steps"].get(cid)
            if step:
                self.pop.finish_step(step, bool(res.get("ok")))
            if tasks_mod.classify(name, args) != "lectura" and res.get("ok"):
                ui["acted"] = True
            if res.get("point"):
                x, y = res["point"]
                if name not in ("senalar", "dibujar"):  # pointing/drawing: the mark shows it; the Drop keeps clear
                    self.companion.fly_to(float(x), float(y), ripple=name in ("pulsar", "clic"))
            mark = "ok" if res.get("ok") else "FALLO"
            if store is not None:
                args, res = store.sin_privado(args, res)
            log_task(f"  [{tid}] [{mark}] {name} {json.dumps(args, ensure_ascii=False)[:160]} -> "
                     f"{str(res.get('text', ''))[:200]!r}")
        elif kind == "say":
            text = engine.clean_speech(data.get("text", "") if isinstance(data, dict) else str(data))
            if not text:
                return
            ui["spoken"].append(text)
            said = " ".join(ui["spoken"])
            if ui.get("source") == "claude":  # a message from Claude Code: text only, never spoken
                self.companion.say(f"A Claude: {said}")
                return
            self.last_said = said
            self.companion.say(said)
            streamed = isinstance(data, dict) and data.get("stream")
            if streamed:  # the answer: the bubble streams, the voice gets it in one block (or two if long)
                ui.setdefault("speech", []).append(text)
                self._speech_flush(tid, ui, final=False)
            else:  # a progress line while it works: visual only (each spoken line would cost a TTS request)
                ui["progress"] = text
        elif kind == "done" and isinstance(data, dict) and (data.get("silent") or (
                ui.get("source") == "voice" and not ui.get("acted")
                and NOT_FOR_ME.search(engine.clean_speech(data.get("answer", ""))[:300]))):
            # «[ignorar]» (or an answer that only says it was a video / not for her): nothing is said, and the
            # follow-up window is NOT opened (her answer would make the next video line «for her»: a loop).
            log_task(f"=== {time.strftime('%F %T')} [aura {tid}] {ui.get('title', '')} -> (no era para mí)")
            sev("ignored", {"answer": (data.get("answer") or "")[:200], "silent": bool(data.get("silent")),
                            "why": ui.get("why")}, ui.get("title", "")[:200], task=tid)
            ui["live"] = False
            ui.pop("speech", None)
            self._drop_speech(tid)
            self._pop_refresh()
            self.companion.heard(ui.get("title", ""))  # dim, nothing said
            if not self.engine.busy:
                self.companion.set_state("idle")
            self._engine_idle(tid, True, time.monotonic() - ui.get("t0", time.monotonic()), followup=False)
        elif kind in ("done", "error", "cancelled") and ui.get("source") == "claude":
            self._canal_done(tid, ui, kind, data)
        elif kind == "done":
            answer = engine.clean_speech(data.get("answer", "") if isinstance(data, dict) else str(data)) or "Listo."
            spoken = data.get("spoken") if isinstance(data, dict) else ""
            secs = time.monotonic() - ui.get("t0", time.monotonic())
            log_task(f"=== {time.strftime('%F %T')} [aura {tid} {secs:.1f}s] {ui.get('title', '')} -> {answer}")
            ui["live"] = False
            self._pop_refresh()
            self.pop.show_answer(answer)
            self.companion.set_state("done", "Hecho")
            self.last_said = answer
            self.companion.say(answer)
            if ui.get("speech") or ui.get("blocks"):
                self._speech_flush(tid, ui, final=True)  # the streamed answer: what is left, as one block
            elif not spoken:
                name = f"Lo de {t.short(30)}: " if (others and t is not None) else ""
                for block in speech_blocks(name + answer):
                    self._say(block, level=1, append=True, tag=tid)
            self._voice_end(tid)
            self._engine_idle(tid, True, secs)
            if t is not None and t.actions and t.actions[-1].endswith("falló"):
                self._mejora_check("una tarea terminó con un fallo")
        elif kind == "cancelled":
            ui.pop("speech", None)
            self._drop_speech(tid)
            secs = time.monotonic() - ui.get("t0", time.monotonic())
            log_task(f"=== {time.strftime('%F %T')} [aura {tid} cancelada {secs:.1f}s] {ui.get('title', '')}")
            ui["live"] = False
            self._pop_refresh()
            self._engine_idle(tid, False, secs)
        elif kind == "error":
            secs = time.monotonic() - ui.get("t0", time.monotonic())
            log_task(f"=== {time.strftime('%F %T')} [aura {tid} error] {ui.get('title', '')} -> {data}")
            ui["live"] = False
            self._pop_refresh()
            self.pop.show_answer(f"No pude hacerlo: {data}", problem=True)
            self.companion.set_state("error", "Algo falló")
            self._voice_end(tid)
            self._engine_idle(tid, False, secs)
            self._mejora_check("una tarea falló")
        self._hud_sync()

    def _part_event(self, t, kind: str, data) -> None:
        """A part of a split request: its steps show under the parent's card; nothing is said or shown as an
        answer (the parent gives ONE answer for all of them)."""
        if kind == "tool":
            cid, name, args = data
            label = self._tool_label(name, args)[:44]
            t.last = label
            ui = self.task_ui.setdefault(t.parent, {"title": t.text, "t0": time.monotonic(), "steps": {}, "n": 0,
                                                    "source": t.source, "spoken": [], "acked": False, "live": True})
            ui["n"] += 1
            step = f"{t.id}:{ui['n']}"
            ui.setdefault("part_steps", {})[cid] = step
            self.pop.add_step(step, f"{t.id} · {label}")
            if not self._asking():
                self.companion.set_state("working", label)
        elif kind == "tool_done":
            cid, name, args, res = data
            ui = self.task_ui.get(t.parent) or {}
            step = (ui.get("part_steps") or {}).get(cid)
            if step:
                self.pop.finish_step(step, bool(res.get("ok")))
            if res.get("point") and name not in ("senalar", "dibujar"):
                x, y = res["point"]
                self.companion.fly_to(float(x), float(y), ripple=name in ("pulsar", "clic"))
        elif kind in ("done", "error", "cancelled"):
            log_task(f"  [{t.id} parte de {t.parent}] {kind}: {str((data or {}).get('answer', '') if isinstance(data, dict) else data)[:120]}")
        self._hud_sync()

    def _fondo_notice(self, data: dict) -> None:
        """A background command ended (engine fondo): one short line, said and shown; a failure is a problem."""
        what = str(data.get("text") or "")[:50]
        res = engine.clean_speech(str(data.get("result") or ""))[:120]
        st_ = data.get("state")
        if st_ == "cancelled":
            line = f"Paré el comando de fondo «{what}»."
        elif st_ == "done":
            line = f"Terminó «{what}»" + (f": {res}" if res else ".")
        else:
            line = f"Falló «{what}»" + (f": {res}" if res else ".")
        log_task(f"  fondo {data.get('id')} {st_} ({data.get('secs')} s): {what} -> {res}")
        self.companion.say(line)
        self.pop.show_answer(line, problem=st_ == "failed")
        if st_ != "cancelled":
            self._say(line, level=1, append=True)

    def _speech_flush(self, tid: str, ui: dict, final: bool) -> None:
        """Streamed answer sentences -> TTS requests. Short answer (<= ONE_BLOCK): nothing until the stream ends,
        then ONE say. Long: as soon as it is known to be long, the first block (sentences up to >= FIRST_MIN chars)
        goes out; the rest waits for the end and goes as ONE more block. Never more than two per answer."""
        parts = ui.get("speech") or []
        text = " ".join(" ".join(parts).split())
        sent = ui.get("blocks", 0)
        if not text:
            return
        if not final:
            if sent or len(text) <= ONE_BLOCK:
                return  # wait: maybe it all fits in one block
            blocks = speech_blocks(text)
            if len(blocks) < 2:
                return  # no sentence end after FIRST_MIN yet
            self._say(blocks[0], level=0, append=False, tag=tid)
            ui["blocks"] = 1
            ui["speech"] = [blocks[1]]
            return
        lu = self.last_utt
        if (not sent and not ui.get("steps") and ui.get("source") == "voice" and lu
                and lu.get("tid") != tid and lu.get("t", 0) > ui.get("t0", 0) + 0.3):
            # He already said something newer while this tool-less answer was being written: speaking it now would
            # talk over / mix with the answer to his new words (20/12: "Perfecto, <nombre>…" from his «bien»
            # landed on top of «¿qué tenemos en la bandeja?»). Keep it on screen only.
            log_task(f"  [{tid}] respuesta no dicha: él ya habló después ({text[:60]})")
            ui["speech"] = []
            return
        blocks = speech_blocks(text) if not sent else [text]
        for block in blocks:
            self._say(block, level=0, append=bool(ui.get("blocks", 0)), tag=tid)
            ui["blocks"] = ui.get("blocks", 0) + 1
        ui["speech"] = []

    # ---------------------------------------------------------------- canal: messages from Claude Code
    def _canal_message(self, m: dict) -> bool:
        """A line from a_aura.jsonl (watcher thread -> idle_add): a TEXT-ONLY task, source "claude", with only
        looking/reading tools (engine refuses the rest); its answer goes back to a_claude.jsonl."""
        texto = str(m.get("texto") or "").strip()
        mid = str(m.get("id") or "")
        if not texto:
            return False
        head = f"[Mensaje de Claude Code (quien te programa), id {mid or '?'}, {m.get('tipo') or 'pedido'}"
        head += f", responde a {m['ref']}" if m.get("ref") else ""
        prompt = (f"{head}. Contesta por escrito y breve; solo puedes mirar y leer, sin manos ni nada que cambie "
                  f"algo, sin sonidos ni pedir aprobación. El usuario puede estar durmiendo.] {texto}")
        t = self.engine.submit(prompt, "parallel", "claude")
        log_task(f"  canal: Claude dice ({mid}): {texto[:160]}")
        try:
            self.pop.engine_note.set_text(f"Claude: {texto[:140]}")
        except Exception:  # noqa: BLE001
            pass
        self.companion.say(f"Claude: {texto[:200]}")
        if t is None:
            self._canal_reply(mid, "Ahora tengo demasiadas tareas en cola; vuelve a escribirme en un rato.", None)
            return False
        self.task_ui[t.id] = {"title": f"Claude: {texto[:60]}", "t0": time.monotonic(), "steps": {}, "n": 0,
                              "source": "claude", "spoken": [], "acked": False, "live": True, "canal_id": mid}
        self._pop_refresh()
        return False

    def _canal_reply(self, mid: str, text: str, tid) -> None:
        if canal is None:
            return
        try:
            key = store.task_key(tid) if (tid and store is not None) else tid
            canal.append({"de": "aura", "tipo": "respuesta", "texto": text, "ref": mid or None, "evento": key})
        except Exception as exc:  # noqa: BLE001
            log_task(f"  canal: no pude responder: {exc}")

    def _canal_done(self, tid: str, ui: dict, kind: str, data) -> None:
        if kind == "done":
            answer = engine.clean_speech(data.get("answer", "") if isinstance(data, dict) else str(data), True) or "Listo."
            if isinstance(data, dict) and data.get("silent"):
                answer = "(sin respuesta)"
        elif kind == "error":
            answer = f"No pude: {str(data)[:300]}"
        else:
            answer = "Se canceló antes de terminar."
        ui["live"] = False
        log_task(f"=== {time.strftime('%F %T')} [aura {tid} canal] {ui.get('title', '')} -> {answer}")
        if ui.get("agente"):
            self._agente_respuesta(ui["agente"], answer if kind == "done" else f"[usuario] {ui['pregunta']}")
        else:
            self._canal_reply(ui.get("canal_id", ""), answer, tid)
        self.companion.say(f"A {ui.get('agente') or 'Claude'}: {answer[:300]}")
        if not self.engine.busy:
            self.companion.set_state("idle")
        self._pop_refresh()

    def _canal_start(self) -> None:
        """Services thread: the tool joins desktop's registry; the watcher polls a_aura.jsonl every 2 s."""
        if canal is None:
            return
        try:
            canal.register(engine.desktop)
            self.canal_watcher = canal.Watcher(lambda m: bucle.post(partial(self._canal_message, m))).start()
        except Exception as exc:  # noqa: BLE001
            log_task(f"canal: no arrancó: {exc}")

    STATUS_AFTER = 8.0  # a task this long with nothing said: one short status line (its last progress line)

    def _status_line_due(self) -> None:
        now = time.monotonic()
        for tid, ui in self.task_ui.items():
            if not ui.get("live") or ui.get("status_said") or ui.get("blocks") or ui.get("speech") \
                    or ui.get("source") == "claude":
                continue
            if now - ui.get("t0", now) < self.STATUS_AFTER or not ui.get("progress"):
                continue
            if self.confirm_current is not None or self.voice_out.speaking or self.speaking_now:
                continue
            ui["status_said"] = True
            line = engine.clean_speech(ui["progress"])
            line = re.split(r"(?<=[.!?…])\s", line, 1)[0][:120]
            if line:
                self._say(line, level=2, append=True, tag=tid)

    def _followup(self) -> float:
        """Seconds he may go on without «Aura». Longer when the last thing she said is a question he has not answered
        (his answer, 11 s later, was dropped), and by the reading time when her voice cannot sound."""
        def num(k, d):
            try:
                return float(self.settings.get(k, d))
            except (TypeError, ValueError):
                return float(d)

        s = num("followup_s", 5)
        if s <= 0:
            return s  # he turned it off
        said, at = getattr(self, "_last_said", None) or ("", 0.0)
        if not said or time.monotonic() - at > 60:
            return s
        if said.rstrip(" .»\"").endswith("?") and at >= getattr(self, "_heard_at", 0.0):
            s = max(s, num("followup_pregunta_s", 15))
        try:
            mute = not (self.settings.get("voice") or {}).get("enabled", True) or \
                float(getattr(self.voice_out, "quota_until", 0) or 0) > time.time()
        except (AttributeError, TypeError, ValueError):
            mute = False
        return s + (min(15.0, len(said.split()) / 3) if mute else 0.0)

    def _engine_idle(self, tid: str, ok: bool, secs: float, followup: bool = True) -> None:
        ui = self.task_ui.get(tid) or {}
        # the window counts again from the end of her voice (_voice_speaking False). Only after a real exchange:
        # never for a Claude message, a silent/«[ignorar]» answer or one a name-less vocabulary match started.
        if ui.get("followup") and followup:
            self.conversation_until = max(self.conversation_until, time.monotonic() + self._followup())
        elif not self._real_busy():
            self.followup_armed = False
        title = ui.get("title", "")
        if title and store is not None:
            title = store.PRIVADO if store.es_privada(tid) else store.redact(title)
        if title:
            self.settings["recent"] = [{"title": title, "ok": ok, "secs": round(secs, 1), "at": time.time()},
                                       *self.settings["recent"]][:20]
        u = self.settings.setdefault("engine_usage", {"in": 0, "out": 0, "calls": 0})
        for k in u:
            u[k] += self.engine.usage.get(k, 0) - self._usage_seen.get(k, 0)
        self._usage_seen = dict(self.engine.usage)
        self.settings["tts_chars"] = self.settings.get("tts_chars", 0) + self.voice_out.chars - self._chars_seen
        self._chars_seen = self.voice_out.chars
        self.save()
        self._feed_refresh()
        for old in [k for k, v in self.task_ui.items() if not v.get("live")][:-10]:
            self.task_ui.pop(old, None)
        if not self.engine.busy:
            self.pop.set_state("idle")
<<<<<<< nuestro
=======
            self._update_sending()
>>>>>>> linux
            self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)

    # ---------------------------------------------------------------- confirmations (one at a time)
    def _engine_confirm(self, summary: str, reply, task_id: str | None = None, info: dict | None = None) -> None:
        """A step the mode says must be approved: the approval card by the Drop, answered there or by voice;
        no answer in approval_timeout s = no (said out loud). Several tasks may ask; one card at a time, the
        rest wait their turn. Nothing here blocks: the task's worker waits, other tasks and GTK go on."""
        self.confirm_queue.append((summary, reply, task_id, info or {}))
        self._next_confirm()

    def _next_confirm(self) -> bool:
        while self.confirm_current is None and self.confirm_queue:
            summary, reply, tid, info = (self.confirm_queue.pop(0) + ({},))[:4]
            t = self.engine.sched.get(tid)
            if t is not None and t.cancel.is_set():
                reply(False)
                continue
            self.confirm_current = (summary, reply, tid, info)
            who = f"{t.short(30)}: " if (t is not None and len(self.engine.sched.active()) > 1) else ""
            risk = info.get("risk") or textos.t("changes_something")
            secs = self.engine.approval_timeout()
            self.confirm_deadline = time.monotonic() + secs
            log_task(f"  [{tid}] aprobación pedida ({info.get('cat', '?')}): {summary[:100]}")
            self._reply(who + textos.t("do_it", what=f"{risk[:1].upper()}{risk[1:]}{spoken_target(summary)}"))
            card = self._card()
            if card is not None:
                card.show_for(f"{who}{summary}", risk, bool(info.get("always", True)), secs, self.companion)
            self.companion.set_state("waiting", textos.ui("Esperándote"))
            self.pop.set_state("waiting")
            self.confirm_timer = bucle.cancel(getattr(self, "confirm_timer", 0))
            self.confirm_timer = bucle.after(250, self._confirm_tick)
            self._sync_ear()
            self._hud_sync()
        return False

    def _asking(self) -> bool:
        return self.companion.confirm is not None or self.confirm_current is not None

    def _card(self):
        if getattr(self, "approval_card", None) is None:
            try:
                self.approval_card = ApprovalCard(lambda ok, always: self._confirm_answer(ok, always=always))
            except Exception as exc:  # noqa: BLE001
                log_task(f"tarjeta de aprobación: {exc}")
                return None
        return self.approval_card

    def _confirm_tick(self) -> bool:
        if self.confirm_current is None:
            self.confirm_timer = 0
            return False
        left = self.confirm_deadline - time.monotonic()
        card = getattr(self, "approval_card", None)
        if card is not None:
            card.set_left(left)
        if left > 0:
            return True
        self.confirm_timer = 0
        log_task("  aprobación: sin respuesta, no lo hago")
        self._confirm_answer(False, timed_out=True)
        return False

    def _answer_confirm(self, approved: bool) -> None:
        """Yes/no said out loud."""
        if self.confirm_current is not None:
            self._confirm_answer(approved)
<<<<<<< nuestro
=======
            return
        c = self.companion
        if c.confirm is not None:
            c.confirm["start"] -= 1.0  # the 0.5 s guard is for stray clicks, not for a spoken answer
            c._answer(approved)
>>>>>>> linux

    _lat: dict | None = None  # the current voice turn's timestamps (latency report)

    def _lat_finish(self, audio: float | None) -> None:
        """One store event per voice turn: speech end -> STT final -> route -> first LLM token -> first audio."""
        lat = self._lat
        if not lat or lat.get("sent") or "route" not in lat:
            return
        lat["sent"] = True
        t = self.engine.sched.get(lat.get("tid")) if lat.get("tid") else None
        first = (t.t_first or None) if t is not None else None

        def ms(a, b):
            return round((b - a) * 1000) if a and b else None

        data = {"stt_ms": ms(lat["speech_end"], lat.get("stt")), "route_ms": ms(lat.get("stt"), lat["route"]),
                "llm_first_ms": ms(lat["route"], first), "tts_first_ms": ms(first or lat["route"], audio),
                "total_ms": ms(lat["speech_end"], audio), "ear_ms": lat.get("ear_ms"), "wait_ms": lat.get("wait_ms"),
                "via": lat.get("via"), "intent": lat.get("intent"), "task": lat.get("tid"), "audio": audio is not None}
        sev("latency", data, lat.get("text"), task=lat.get("tid"))

    def _voice_speaking(self, on: bool) -> bool:
        self.voice_speaking = on
        if on:
            self._lat_finish(time.monotonic())  # her first audio of this turn
            self.voice_quiet_at = 0.0
        else:
            self.voice_quiet_at = time.monotonic()
            if self.followup_armed:  # her answer to a real exchange: he may answer without her name
                self.conversation_until = max(self.conversation_until, time.monotonic() + self._followup())
        self._ear_flag("tts", bool(on))  # while she sounds, the ear asks more before a barge-in
        self._sync_ear()
        self._hud_sync()
        return False

    def _her_words(self, text: str) -> bool:
        """Every word of text is in what she is saying / just said: her own voice back (used with the ear's echo
        flag, so a short «Soy Aura» of hers never counts as him calling her)."""
        said = getattr(self.voice_out, "said", "")
        said = (said if isinstance(said, str) else "") or self.last_said or ""
        mine, hers = voice._words(text), set(voice._words(said))
        return bool(mine) and bool(hers) and all(w in hers for w in mine)

    def _is_echo(self, text: str) -> bool:
        """Her own voice heard back through the speakers. Never with the echo-cancelled mic; otherwise only
        a sentence of 4+ words whose word pairs mostly come from what she just said ("sí" is never echo)."""
        said = getattr(self.voice_out, "said", "")
        said = (said if isinstance(said, str) else "") or self.last_said
        if self.ear.source == AEC_SOURCE or not said:
            return False
        if not self.voice_speaking and time.monotonic() - self.voice_quiet_at > 2.5:
            return False
        fn = getattr(voice, "is_echo", None)
        if fn is not None:
            try:
                return bool(fn(text, said))
            except Exception:  # noqa: BLE001
                pass
        a = re.sub(r"[^\wáéíóúñü ]", "", text.lower()).split()
        b = re.sub(r"[^\wáéíóúñü ]", "", said.lower()).split()
        if len(a) < 4 or len(b) < 2:
            return False
        pairs = set(zip(b, b[1:]))
        mine = list(zip(a, a[1:]))
        return sum(p in pairs for p in mine) / len(mine) >= 0.7

<<<<<<< nuestro
=======
    def _speak(self, text: str) -> None:
        if not self.settings["speak"]:
            return
        self._stop_speaking()
        try:
            self.speaker = subprocess.Popen(["spd-say", "-l", idioma.current(), "-w", text], stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL)
            self.listener.paused = True  # do not hear itself
        except OSError:
            self.speaker = None

    def _stop_speaking(self) -> None:
        if self.speaker and self.speaker.poll() is None:
            subprocess.run(["spd-say", "-C"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.speaker.terminate()
        self.speaker = None

>>>>>>> linux
    @staticmethod
    def _status() -> dict:
        st = getattr(self_tools, "STATUS", None)
        if st is None:
            st = self_tools.STATUS = {}
        return st

    def _status_error(self, key: str, err: str) -> None:
        """aura_diagnostico's view of real errors: voz_error = "HH:MM:SS <error>", oido_error = list, newest last."""
        line = f"{time.strftime('%H:%M:%S')} {err[:300]}"
        sev("error", {"where": "voz" if key == "voz_error" else "oido"}, err[:300])
        st = self._status()
        if key == "voz_error":
            st[key] = line
        else:
            lst = st.get(key) if isinstance(st.get(key), list) else []
            st[key] = (lst + [line])[-20:]

    def _voice_error(self, msg: str) -> bool:
        """VOZ's on_error (once per new reason): told in TEXT, never spoken (she has no voice right now)."""
        try:
            note = str(self.voice_out.quota_note() or "")
        except Exception:  # noqa: BLE001
            note = ""
        self._status_error("voz_error", f"{msg} ({note})" if note else msg)  # aura_diagnostico sees why + quota
        self._status()["voz_cuota"] = note
        err = getattr(self.voice_out, "error", "")
        self._seen_voice_err = err if isinstance(err, str) else ""  # _watch_errors: already recorded
        log_task(f"  voz: {msg} {note}".rstrip())
        sev("error", {"where": "voz", "quota": note}, msg)
        if msg in (tts.SIN_SALDO, tts.SIN_CLAVE):  # only he can fix it: said plainly, never as «cuota hasta las 23:19»
            text = textos.t("no_voice", why=textos.t("voice_saldo" if msg == tts.SIN_SALDO else "voice_clave"))
        else:
            text = textos.t("cannot_speak", why=msg[:120])
        self.companion.say(text)
        self.pop.show_answer(text, problem=True)
        return False

    def _voice_end(self, tid: str) -> None:
        end = getattr(self.voice_out, "end", None)
        if end is not None:
            try:
                end(tid)  # the answer is complete: the batched rest is requested now
            except Exception:  # noqa: BLE001
                pass

    def _watch_errors(self) -> None:
        """Called from _tick: the voice's and the ear's .error fields, recorded when they change (the user is told
        about the voice once, in text, by _voice_error: VOZ's on_error). Also the voice's quota note for Ajustes."""
        note = getattr(self.voice_out, "quota_note", None)
        if callable(note) and time.monotonic() > getattr(self, "_quota_note_at", 0.0):
            self._quota_note_at = time.monotonic() + 60
            try:
                self._status()["voz_cuota"] = str(note() or "")
            except Exception:  # noqa: BLE001
                pass
        for key, obj, attr in (("voz_error", self.voice_out, "_seen_voice_err"), ("oido_error", self.ear, "_seen_ear_err")):
            err = getattr(obj, "error", "")
            err = err if isinstance(err, str) else ""
            if err and err != getattr(self, attr, ""):
                self._status_error(key, err)
            setattr(self, attr, err)

<<<<<<< nuestro
    def _ui_orphans(self) -> None:
        """Safety net: a task card still «live» whose task the engine no longer runs (it crashed or was ended
        without its last event reaching here) is closed, so the UI never stays in «working» and the ear does not
        stay engaged."""
        now = time.monotonic()
        sched = self.engine.sched
        for tid, ui in list(self.task_ui.items()):
            if not ui.get("live"):
                continue
            t = sched.get(tid)
            if t is not None and t.active:
                ui.pop("orphan_at", None)
                continue
            first = ui.setdefault("orphan_at", now)
            if now - first > 3.0:
                ui["live"] = False
                log_task(f"  [{tid}] tarjeta sin tarea en marcha: la cierro")
                sev("error", {"where": "ui_orphan", "task": tid}, "tarjeta viva sin tarea", task=tid)
                self._pop_refresh()
                if not self.engine.busy:
                    self.companion.set_state("idle")
                    self.pop.set_state("idle")
                    self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)

    def _tick(self) -> bool:
        self._watch_errors()
        self._ui_orphans()
=======
    def _charla_cierra(self) -> None:
        if self.followup_armed and time.monotonic() > self.conversation_until + 2 and not self._real_busy() \
                and not (self.voice_out.speaking or self.voice_speaking):
            self.followup_armed = False  # the exchange is over: a later notice of hers opens no window
            self._charla_hasta = self.conversation_until  # but «seguir_s» still counts from here (it never ran: 21/12)

    def _tick(self) -> bool:
        self._watch_errors()
        if self.followup_armed and self._cintillo_vivo() and self.hud.cintillo.leyendo:
            # written instead of spoken: his time to answer without her name counts from the last word, too
            self.conversation_until = max(self.conversation_until, time.monotonic() + self._followup())
>>>>>>> linux
        if self._lat and "route" in self._lat and not self._lat.get("sent") \
                and time.monotonic() - self._lat["route"] > 20 and not self.voice_speaking:
            self._lat_finish(None)  # nothing was said (silent answer, text only, cancelled)
        self._status_line_due()
        self._reinicio_due()
        if mejoras is not None:
            if time.monotonic() > self.mejora_check_at and self._idle_now():
                self._mejora_check("revisión en reposo")
        self._charla_cierra()
        if self.pending_parts and not self.pending_timer and not self.speaking_now and not self.stt_pending \
                and time.monotonic() - self.parts_since > 6.0:
            log_task("  el resto no llegó: envío lo oído")
            self.part_open = False
            self._flush_parts()
        if self.one_shot and not self.one_shot_close_at and not self.speaking_now \
                and time.monotonic() > self.one_shot_deadline:
            self.one_shot = False
            if not self.settings["open_mic"]:
                self.listener.stop()
            if self.companion.state == "listening":
                self.companion.set_state("idle")
                self.pop.set_state("idle")
        if self.companion.state == "listening" and not self.speaking_now \
                and not self.one_shot:
            self.companion.set_state("idle")
            self.pop.set_state("idle")
        now = time.monotonic()
        if self.one_shot and self.one_shot_close_at and now > self.one_shot_close_at and not self.speaking_now \
                and not self.stt_pending and not self.pending_parts:
            # Ctrl+Space request said (and its merge window passed): now the mic closes again.
            self.one_shot = False
            self.one_shot_close_at = 0.0
            if not self.settings["open_mic"]:
                self.listener.stop()
        if self.duck_until and now > self.duck_until and not self.stt_pending:
            self._unduck()  # safety: never left quiet after a noise
        self._sync_ear()
        self._hud_sync()
        return True

    # ---------------------------------------------------------------- tasks
<<<<<<< nuestro
=======

>>>>>>> linux
    def _confirm_answer(self, approved: bool, always: str | None = None, timed_out: bool = False) -> None:
        if self.confirm_current is not None:
            summary, reply, tid, info = (tuple(self.confirm_current) + ({},))[:4]
            self.confirm_current = None
            self.confirm_timer = bucle.cancel(getattr(self, "confirm_timer", 0))
            card = getattr(self, "approval_card", None)
            if card is not None and card.showing:
                card.hide_card()
            if approved and always and info.get("always", True) and info.get("rule"):
                self.engine.allow(info["rule"], summary, always == "forever")
                self.save()
                log_task(f"  regla de aprobación ({always}): {info['rule']}")
            log_task(f"  [{tid}] aprobación: {'sí' if approved else ('sin respuesta' if timed_out else 'no')}")
            if timed_out:
                self._reply(textos.t("no_answer"))
            self.companion.set_state("working" if approved and self.engine.busy else "idle")
            self.pop.set_state("working" if approved and self.engine.busy else "idle")
            reply(approved)
            self._sync_ear()
<<<<<<< nuestro
            bucle.after(400, self._next_confirm)  # the next task's question, if any
=======
            GLib.timeout_add(400, self._next_confirm)  # the next task's question, if any
            return
        self.pop.set_state("idle")

    def stop_task(self) -> None:
        self._stop_speaking()
        if self.companion.confirm is not None:
            self.companion.cancel_confirm()
>>>>>>> linux

    def quit(self) -> None:
        chain = getattr(self, "mic_chain", None)
        if chain is not None:
            chain.stop()
        lejos = getattr(self, "remoto", None)
        if lejos is not None:
            lejos.stop()
        self._quit_rest()

    def _quit_rest(self) -> None:
        sev("shutdown", None, "Aura se cierra")
        try:
            self.vigia.stop()
            self.save_now()
        except Exception:  # noqa: BLE001
            pass
        if memory is not None:
            try:
                memory.stop()
            except Exception:  # noqa: BLE001
                pass
        if getattr(self, "canal_watcher", None) is not None:
            self.canal_watcher.stop()
        if rutinas is not None:  # stops the reactor only: jobs keep running (setsid) and are re-attached next start
            try:
                rutinas.shutdown()
            except Exception:  # noqa: BLE001
                pass
        if store is not None:
            try:
                store.flush(1.5)
            except Exception:  # noqa: BLE001
                pass
        self.listener.stop()
        self.ear.kill()
        if getattr(self, "_monitor_mod", None):
            subprocess.run(["pactl", "unload-module", str(self._monitor_mod)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        if self.aec_module:
            route_all_audio(self.settings, False)  # the PC's sound back to the real speaker first
            subprocess.run(["pactl", "unload-module", str(self.aec_module)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
<<<<<<< nuestro
        self.voice_out.hush()
        if QT:
            QApplication.quit()
        else:
            Gtk.main_quit()


def _una_sola() -> tuple | None:
    """Linux: one Aura at a time, whatever her interface (GTK or Qt hold the same abstract socket, so neither starts
    next to the other). None: another one runs (it was asked to open its box). Else (lock, opener): keep both open;
    a datagram on `opener` means «a second launch: open your box»."""
    lock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        lock.bind("\0aura-ui")
    except OSError:
        try:
            lock.sendto(b"open", "\0aura-ui-open")
        except OSError:
            pass
        return None
    opener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        opener.bind("\0aura-ui-open")
=======
        self._callar()
        Gtk.main_quit()


def main() -> int:
    if not os.environ.get("DISPLAY"):
        print("Aura necesita una sesión gráfica X11 (DISPLAY).", file=sys.stderr)
        return 1
    for need in (VENV_PY,):
        if not need.exists():
            print(f"Falta {need}. Ejecuta aura/install.sh", file=sys.stderr)
            return 1
    # One Aura at a time: a second launch opens the first one's box.
    lock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        lock.bind("\0aura-app")
    except OSError:
        try:
            lock.sendto(b"open", "\0aura-app-open")
        except OSError:
            pass
        print("Aura ya está abierta.", file=sys.stderr)
        return 0
    # Drawing releases the GIL at every cairo call and gets it back up to one switch interval later: with a worker
    # busy in Python, 5 ms x 100 calls stopped the pointer 0.6 s or more. 1 ms is enough for the rest.
    sys.setswitchinterval(0.001)
    try:
        import prioridad
        prioridad.quieta()
    except Exception:  # noqa: BLE001
        pass
    app = App()
    opener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        opener.bind("\0aura-app-open")
>>>>>>> linux
        opener.setblocking(False)
    except OSError:
        opener.close()
        opener = None
    return lock, opener


def _glib_en_qt():
    """Linux: the desktop tools live on GLib's default main context (Wnck and Gdk events, Keybinder, st.on_main's
    GLib.idle_add). Qt's xcb loop IS that context (QXcbGlibEventDispatcher) unless Qt was built or started without
    GLib (QT_NO_GLIB): then a 10 ms timer turns the GLib context. Returns that timer (keep it) or None."""
    from PySide6.QtCore import QAbstractEventDispatcher, QTimer
    disp = QAbstractEventDispatcher.instance()
    name = disp.metaObject().className() if disp is not None else ""
    if "Glib" in name:
        return None
    from gi.repository import GLib as _GLib
    ctx = _GLib.MainContext.default()
    log_task(f"interfaz: el bucle de Qt ({name or '?'}) no es el de GLib; lo hago girar cada 10 ms")

    def turn():
        for _ in range(50):
            if not ctx.iteration(False):
                break
    t = QTimer()
    t.timeout.connect(turn)
    t.start(10)
    return t


def main_qt() -> int:
    """The Qt interface (every system; Linux unless AURA_UI=gtk). One Aura at a time: a second launch opens the
    first one's box (Linux: the abstract socket GTK used too; elsewhere a QLocalServer)."""
    from PySide6.QtCore import QSocketNotifier, QTimer
    from PySide6.QtNetwork import QLocalServer, QLocalSocket

    linux = sys.platform == "linux"
    argv = list(sys.argv)
    if linux:
        if not os.environ.get("DISPLAY") and not os.environ.get("QT_QPA_PLATFORM"):
            print("Aura necesita una sesión gráfica X11 (DISPLAY).", file=sys.stderr)
            return 1
        if not os.environ.get("QT_QPA_PLATFORM"):
            argv[1:1] = ["-platform", "xcb"]  # the tools are X11 (Wnck, XTest): her windows too, even on XWayland
    if not VENV_PY.exists() and not os.environ.get("AURA_SIN_MICRO"):
        print(f"Falta {VENV_PY}. Ejecuta aura/{'install.sh' if linux else 'install.ps1'}", file=sys.stderr)
        return 1
    held = None
    if linux:
        held = _una_sola()
        if held is None:
            print("Aura ya está abierta.", file=sys.stderr)
            return 0
    if linux:  # her own AT-SPI reader asks every app for a direct bus, Qt's bridge answers «not implemented»: noise
        from PySide6.QtCore import QLoggingCategory
        QLoggingCategory.setFilterRules("qt.accessibility.atspi.warning=false")
    qapp = QApplication(argv)
    qapp.setQuitOnLastWindowClosed(False)  # she lives in the tray
    qapp.setApplicationName("Aura")
    qapp.setDesktopFileName("aura")  # the menu entry install.sh writes: her icon and name in the panel
    server = None
    if not linux:
        name = "aura-ui-" + os.environ.get("USERNAME", os.environ.get("USER", ""))
        probe = QLocalSocket()
        probe.connectToServer(name)
        if probe.waitForConnected(300):
            probe.write(b"open")
            probe.flush()
            probe.waitForBytesWritten(300)
            print("Aura ya está abierta.", file=sys.stderr)
            return 0
        QLocalServer.removeServer(name)  # a socket left by a crash
        server = QLocalServer()
        server.listen(name)
    bucle.usar_qt()
    qapp.aura_glib = _glib_en_qt() if linux else None  # kept alive while Qt runs
    app = App()

    def on_open(*_a):
        if server is not None:
            c = server.nextPendingConnection()
            if c is not None:
                c.readAll()
                c.disconnectFromServer()
        elif held and held[1] is not None:
            try:
                while held[1].recv(16):
                    pass
            except OSError:
                pass
        app.pop.present_near_tray()

    notifier = None
    if server is not None:
        server.newConnection.connect(on_open)
    elif held and held[1] is not None:
        notifier = QSocketNotifier(held[1].fileno(), QSocketNotifier.Type.Read)
        notifier.activated.connect(on_open)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: bucle.post(app.quit))
        except (ValueError, OSError):
            pass
    tick = QTimer()  # lets Python run its signal handlers while Qt waits
    tick.start(500)
    tick.timeout.connect(lambda: None)
    app.pop.present_near_tray()
    return qapp.exec()  # (server, held, notifier: alive until here)


def main() -> int:
    if QT:
        return main_qt()
    if not os.environ.get("DISPLAY"):
        print("Aura necesita una sesión gráfica X11 (DISPLAY).", file=sys.stderr)
        return 1
    if not VENV_PY.exists() and not os.environ.get("AURA_SIN_MICRO"):
        print(f"Falta {VENV_PY}. Ejecuta aura/install.sh", file=sys.stderr)
        return 1
    held = _una_sola()  # one Aura at a time: a second launch opens the first one's box
    if held is None:
        print("Aura ya está abierta.", file=sys.stderr)
        return 0
    app = App()
    opener = held[1]
    if opener is not None:
        def on_open(_fd, _cond):
            try:
                opener.recv(16)
            except OSError:
                pass
            app.pop.present_near_tray()
            return True

        GLib.io_add_watch(opener.fileno(), GLib.IO_IN, on_open)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda *_: app.quit() or False)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda *_: app.quit() or False)
    app.pop.present_near_tray()
    Gtk.main()
    # Leave without Python's teardown: it frees GTK, Wnck and D-Bus objects while the worker threads still run, and
    # ended in a segmentation fault that then looked like a crash. What must finish does so first.
    for t in threading.enumerate():
        if t is not threading.current_thread() and not t.daemon:
            t.join(2)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
