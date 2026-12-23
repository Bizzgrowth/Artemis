"""Artemis's voice out: text -> speech, streamed to the speakers as it arrives.

Providers: gemini (TTS models, prebuilt voices like Zephyr), openai (/audio/speech), local (espeak-ng,
only if the user picks it). Everything goes through the same pacat -> echo-cancel sink (self.device).

Artemis's voice is her identity: she never switches to another voice. If every model of her voice fails
(quota or network) she does not speak that sentence: the text stays in her bubble and `error` says why
(`on_error(msg)` is called once per new reason).

Cost (Gemini TTS has 100 requests/day per model): at most 2 requests per answer (the first sentence
alone, then the rest batched into ONE request), short repeated phrases come from a cache
(~/.cache/aura/tts_cache), a per-model chain on a quota 429 (gemini-3.8-flash-lite-tts ->
gemini-3.8-flash-tts, same voice), per-model quota_until and requests per day kept in
~/.cache/aura/tts_quota.json (the day resets at midnight Pacific). A network error gets one quick retry
on a fresh connection.

Public API:
  say(text, level=1, append=False, tag="")
      level 0 = direct answer to the user (cuts anything), 1 = end of a task (cuts 1/2, waits behind a
      playing 0), 2 = progress (dropped if a 0/1 is queued or playing). append=True queues without
      cutting (sentence streaming). Same level plays in order; lower level numbers play first.
  ack(kind) -> bool     instant pre-synthesized clip ("voy", "listo", "vale", "un momento"), cached in
                        ~/.cache/aura/acks/*.pcm; False when not cached yet (then it is made in background)
  prepare_acks()        synthesize the missing ack clips in background (once per provider+voice)
  warm()                open the HTTPS connection to Gemini now and prepare the acks (non-blocking)
  hush()                stop at once (never blocks)
  duck() / unduck()     quiet down while the user talks, even before audio arrives; a duck without
                        user_talking expires after 3 s (a cough never leaves her whispering)
  fade_out()            short fade then silence; before any audio arrived it stops at once
  drop(tag)             forget queued/playing speech of one task
  end(tag="")           the answer is complete: send the batched rest now (optional; else after 0.8 s
                        without new text, at most 4 s after the batch started)
  requests_today        {model: requests} today (Pacific day); quota_until: epoch until the configured
                        Gemini model is out of quota (0 = fine); quota_note() -> "voz: 37/100 hoy"
  speaking (bool), busy (bool), chars (int), device (str sink), user_talking (bool, set by the GUI),
  on_level = fn(0..1)   Artemis's output level ~20/s while she sounds (called from a worker thread)
  on_spectrum = fn([16 x 0..1])  her voice spectrum (low -> high, hud.spectrum_bands scale) for each
                        32 ms (768 samples) of audio as it actually plays; one all-zero list when she
                        stops. Worker thread. None (default) = not computed at all.
  said (str)            what this turn has said so far (for echo checks)
"""

from __future__ import annotations

import base64
import hashlib
import ctypes
import http.client
import json
import os

import rutas  # noqa: E402
import queue
import re
import subprocess
import threading
import sys
import time
import urllib.request
from collections import deque

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import idioma  # noqa: E402
import textos  # noqa: E402

RATE = 24_000
PIECE = 480  # 20 ms: the gain can change every piece
FADE_STEP = 0.12  # per piece: full volume to silence in ~170 ms
DUCK = 0.22  # while you start talking, Artemis drops to this volume
DUCK_SAFETY_S = 3.0  # a duck nobody confirms (user_talking) is undone after this long
GRACE_S = 0.3  # between queued sentences "speaking" stays true this long
LINGER_S = 1.5  # the turn's pacat stays open this long for streamed sentences
LEVEL_HZ = 20
SPEC_N = 768  # 32 ms at 24 kHz: one HUD spectrum frame
GEMINI_HOST = "generativelanguage.googleapis.com"
ACK_DIR = str(rutas.cache("acks"))
ACKS = {"voy": "ack_voy", "listo": "ack_listo", "vale": "ack_vale", "un momento": "ack_momento"}  # keys of textos.py
ACK_ALIASES = {"momento": "un momento", "ok": "vale", "hecho": "listo"}

VOICES = {
    "gemini": ["Zephyr", "Kore", "Puck", "Aoede", "Leda", "Callirrhoe", "Autonoe", "Charon", "Fenrir", "Orus"],
    "openai": ["coral", "nova", "shimmer", "alloy", "sage", "ash", "verse", "ballad"],
    "local": ["es"],
}
MODELS = {"gemini": "gemini-3.8-flash-tts", "openai": "gpt-4o-mini-tts", "local": ""}
# Separate daily quotas, same voices. flash-tts follows the style prefix (one neutral Latin American
# accent, the prefix is not read aloud); flash-lite-tts READS a prefix aloud, so it gets the bare text
# and is only a fallback (its accent may differ: it is never mixed with flash-tts inside one answer).
# Each Gemini TTS model has its own 100 requests/day per project, even on a paid tier (AI Studio «Límite de
# frecuencia», Nivel 1): same voice (Zephyr) on four models = 400 a day. Lite last (it sounded deeper).
GEMINI_CHAIN = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts",
                "gemini-3.8-flash-lite-tts"]
# Gemini's documented style-control form ("Say <how>: <text>"). The Spanish "Lee en voz alta…" prefix was
# sometimes READ ALOUD by flash-tts too (20/12 live); this English form passed every check.
# OFF: flash-tts read BOTH the Spanish and the English prefix aloud live. Artemis sends only the bare
# text, exactly as before; one accent per answer comes from one request per answer. Never re-enable it
# without a listening test with the user.
STYLE = ""
LANG_CODES = {"es": "es-US", "en": "en-US", "pt": "pt-BR", "fr": "fr-FR", "it": "it-IT", "de": "de-DE",
              "ar": "ar-EG", "bn": "bn-BD", "hi": "hi-IN", "id": "id-ID", "ja": "ja-JP", "ko": "ko-KR",
              "mr": "mr-IN", "nl": "nl-NL", "pl": "pl-PL", "ro": "ro-RO", "ru": "ru-RU", "ta": "ta-IN",
              "te": "te-IN", "th": "th-TH", "tr": "tr-TR", "uk": "uk-UA", "vi": "vi-VN"}  # Gemini TTS's list
STYLE_READ_S = 2.5  # audio this much longer than the text needs (and 60% longer): the prefix was read
SHORT_CHARS = 160  # an answer up to this long (and up to 2 sentences) is ONE request
SHORT_SENTENCES = 2
FIRST_QUIET_S = 0.35  # a streamed answer's first sentence waits this long for the next one (or end())
FIRST_MAX_S = 1.2
DAILY_LIMIT = 100  # requests per day per model (Gemini TTS): shown only, a model is left only on a 429
QUOTA_FILE = str(rutas.cache("tts_quota.json"))
BATCH_QUIET_S = 0.8  # the rest of an answer is sent when no new sentence came for this long...
BATCH_MAX_S = 4.0  # ... or this long after the batch started (a very long stream)
CACHE_DIR = str(rutas.cache("tts_cache"))  # short repeated phrases: no request
CACHE_MAX_CHARS = 60
CACHE_KEEP = 400


class QuotaError(RuntimeError):
    """Gemini said 429 (quota). until: epoch when this model may be used again."""

    def __init__(self, model: str, until: float, daily: bool):
        super().__init__(f"cuota de Gemini agotada ({model}) hasta {time.strftime('%H:%M', time.localtime(until))}")
        self.model, self.until, self.daily = model, until, daily


_PACIFIC: list = []  # the zone, looked up once (on Windows the lookup searches tzdata: ~0.7 s)


def _pacific_zone():
    if not _PACIFIC:
        from datetime import timedelta, timezone
        try:
            from zoneinfo import ZoneInfo
            _PACIFIC.append(ZoneInfo("America/Los_Angeles"))
        except Exception:  # noqa: BLE001
            _PACIFIC.append(timezone(timedelta(hours=-8)))
    return _PACIFIC[0]


threading.Thread(target=_pacific_zone, daemon=True, name="aura-tz").start()  # warm it off the interface thread


class SaldoError(QuotaError):
    """402: the project has no credit left (or the key was refused). Every model of the voice is out at once."""

    def __init__(self, model: str, until: float, status: int = 402):
        super().__init__(model, until, False)
        self.args = (SIN_SALDO if status == 402 else SIN_CLAVE,)


SIN_SALDO = "se acabó el saldo de Gemini; se recarga en aistudio.google.com/billing"
SIN_CLAVE = "Gemini rechazó la clave de la voz"


def _pacific_day_and_midnight() -> tuple[str, float]:
    """Today's date in the Pacific time zone (where the Gemini daily quota resets) and the epoch of
    the next Pacific midnight."""
    from datetime import datetime, timedelta

    now = datetime.now(_pacific_zone())
    nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return now.strftime("%Y-%m-%d"), nxt.timestamp()


def _quota_info(body: bytes) -> tuple[float | None, bool]:
    """(retryDelay seconds or None, is it a per-day quota) from a Gemini 429 body."""
    retry, daily = None, False
    try:
        err = json.loads(body).get("error") or {}
    except ValueError:
        return None, b"PerDay" in body
    for d in err.get("details") or []:
        rd = d.get("retryDelay")
        if rd:
            try:
                retry = float(str(rd).rstrip("s"))
            except ValueError:
                pass
        for v in d.get("violations") or []:
            if "PerDay" in str(v.get("quotaId", "")):
                daily = True
    return retry, daily or "PerDay" in str(err.get("message", ""))


# ------------------------------------------------------------------ local voice (espeak-ng, in process)
class _Espeak:
    lock = threading.Lock()
    lib = None
    rate = 0
    failed = False
    voice = ""
    _cb = None
    _buf: list[bytes] = []

    @classmethod
    def _init(cls) -> bool:
        if cls.lib is not None or cls.failed:
            return cls.lib is not None
        try:
            lib = ctypes.CDLL("libespeak-ng.so.1")
            lib.espeak_Initialize.restype = ctypes.c_int
            rate = lib.espeak_Initialize(2, 0, None, 0)  # AUDIO_OUTPUT_SYNCHRONOUS
            if rate <= 0:
                raise OSError("espeak_Initialize")
            cb_t = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)

            def cb(wav, n, _events):
                if wav and n > 0:
                    cls._buf.append(ctypes.string_at(wav, n * 2))
                return 0

            cls._cb = cb_t(cb)
            lib.espeak_SetSynthCallback(cls._cb)
            lib.espeak_SetParameter(1, 170, 0)  # espeakRATE, words per minute
            cls.lib, cls.rate = lib, rate
        except (OSError, AttributeError):
            cls.failed = True
        return cls.lib is not None

    @classmethod
    def render(cls, text: str, voice: str = "es") -> bytes:
        """16-bit mono PCM at RATE, or b"" when espeak-ng is not available."""
        with cls.lock:
            if not cls._init():
                return b""
            if voice != cls.voice:
                cls.lib.espeak_SetVoiceByName(voice.encode())
                cls.voice = voice
            cls._buf = []
            data = text.encode("utf-8") + b"\0"
            cls.lib.espeak_Synth(data, len(data), 0, 1, 0, 1, None, None)  # POS_CHARACTER, espeakCHARS_UTF8
            cls.lib.espeak_Synchronize()
            raw = b"".join(cls._buf)
            cls._buf = []
            src = cls.rate
        if not raw:
            return b""
        x = np.frombuffer(raw, np.int16).astype(np.float32)
        if src != RATE:
            n = int(len(x) * RATE / src)
            x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
        return np.clip(x, -32768, 32767).astype(np.int16).tobytes()


def expected_s(text: str) -> float:
    """How long Gemini takes to say this Spanish text: 13 letters/s, +0.35 s per sentence end or '...',
    +0.15 s per comma (calibrated on 8 Gemini clips: real/expected 0.71..1.34)."""
    letters = len(re.sub(r"[^\wáéíóúñü]", "", text or ""))
    pauses = len(re.findall(r"\.\.\.|…|[.?!](?=\s|$)", text or ""))
    return letters / 13.0 + 0.35 * pauses + 0.15 * len(re.findall(r"[,;:]", text or ""))


def voiced_s(pcm: bytes) -> float:
    """Seconds from the first to the last clearly audible sample (16-bit mono at RATE)."""
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16)
    nz = np.flatnonzero(np.abs(x.astype(np.int32)) > 300)
    return float(nz[-1] - nz[0]) / RATE if len(nz) > 1 else 0.0


def _trim_silence(pcm: bytes, thr: int = 300) -> bytes:
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16)
    loud = np.nonzero(np.abs(x) > thr)[0]
    if not len(loud):
        return b""
    a = max(0, loud[0] - RATE // 50)
    b = min(len(x), loud[-1] + RATE // 10)
    return x[a:b].tobytes()


# ------------------------------------------------------------------ queue items
class _Fetch:
    """Downloads one sentence's audio in its own thread (prefetch), chunk by chunk."""

    def __init__(self, gen_fn):
        self.q: queue.Queue = queue.Queue()
        self.cancelled = False
        self.finished = False
        threading.Thread(target=self._run, args=(gen_fn,), daemon=True).start()

    def _run(self, gen_fn) -> None:
        try:
            for chunk in gen_fn(lambda: self.cancelled):
                if self.cancelled:
                    break
                if chunk:
                    self.q.put(chunk)
            self.q.put(None)
        except Exception as exc:  # noqa: BLE001 - handed to the player
            self.q.put(exc)
        finally:
            self.finished = True

    def chunks(self, alive):
        while True:
            try:
                c = self.q.get(timeout=0.1)
            except queue.Empty:
                if not alive():
                    return
                continue
            if c is None:
                return
            if isinstance(c, Exception):
                raise c
            yield c

    def cancel(self) -> None:
        self.cancelled = True


class _Item:
    __slots__ = ("text", "level", "tag", "seq", "pcm", "fetch", "net", "voice", "deferred", "last_add", "turn",
                 "first", "go", "parts")

    def __init__(self, text: str, level: int, tag: str, seq: int, pcm: bytes | None = None):
        self.text, self.level, self.tag, self.seq, self.pcm = text, level, tag, seq, pcm
        self.fetch: _Fetch | None = None
        self.net = False
        self.voice: tuple[str, str, str] = ("local", "", "es")  # chosen once per answer
        self.deferred = False  # the batched rest of an answer: fetched later, as one request
        self.last_add = 0.0
        self.turn: dict | None = None
        self.first = False  # the held first part of a streamed answer (short answers: all of it)
        self.go = False  # request it now
        self.parts = 1  # sentences merged into it


# ------------------------------------------------------------------ the speaker
def _player_cmd(device: str) -> list[str]:
    """The pipe her voice is written into: pacat on Linux (PipeWire/PulseAudio), winmm on Windows (audio_win.py)."""
    if sys.platform == "win32":
        return [sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "audio_win.py"),
                "reproduce", "--rate", str(RATE), "--device", device or ""]
    dev = [f"--device={device}"] if device else []
    return ["pacat", "--raw", f"--rate={RATE}", "--channels=1", "--format=s16le", "--latency-msec=60",
            "--client-name=Artemis", *dev]


def _small_pipe(p: subprocess.Popen) -> None:
    """A small pipe: volume changes and a stop are heard within ~0.1 s (Linux; winmm's queue is short already)."""
    if sys.platform == "win32":
        return
    try:
        import fcntl
        fcntl.fcntl(p.stdin.fileno(), 1031, 4096)  # F_SETPIPE_SZ
    except (ImportError, OSError):
        pass


class Speaker:
    def __init__(self, env: dict, settings: dict, on_speaking, on_level=None):
        self.env = env
        self.settings = settings
        self.on_speaking = on_speaking  # bool, called from worker threads
        self.on_level = on_level  # fn(0..1), called from a worker thread ~20/s while she sounds
        self.on_spectrum = None  # fn([16 floats]), per 32 ms of audio as it plays (worker thread)
        self._spec = None  # voice.Spectrum, made on first use
        self._specs: deque = deque()  # (play time, bands)
        self._spec_buf: list = []  # pieces not yet in a whole 32 ms frame
        self._spec_n = 0  # samples in them
        self._spec_t = 0.0  # play time of _spec_buf[0]
        self.gen = 0
        self.proc: subprocess.Popen | None = None  # this turn's pacat
        self._spare: subprocess.Popen | None = None  # Windows: a player started ahead (see _spare_soon)
        self.lock = threading.Lock()  # guards proc
        self.speaking = False
        self.chars = 0  # characters sent to a paid voice (cost)
        self.device = ""  # the echo-cancel sink, so the ear does not hear Artemis
        self.gain = 1.0
        self.target = 1.0
        self.user_talking = False  # the GUI keeps this in step with the ear's speech events
        self.ducked_at = 0.0
        self.said = ""
        self.error = ""
        self.on_silent = None  # fn(text): this sentence will not sound (voice off, quota, network): show it instead
        self.on_error = None  # fn(msg): a new reason she cannot speak (quota, network); worker thread
        self._cv = threading.Condition()
        self._q: list[_Item] = []
        self._cur: _Item | None = None
        self._seq = 0
        self._rest = b""
        self._ends = 0.0  # when the audio written so far finishes playing
        self._levels: deque = deque()
        self._spd: subprocess.Popen | None = None
        self._net_fail_until = 0.0
        self._pool: list[tuple[http.client.HTTPSConnection, float]] = []
        self._pool_lock = threading.Lock()
        self._acks_busy: set[str] = set()
        self._worker: threading.Thread | None = None
        self._turn: dict | None = None  # the answer being spoken: its voice, its pending batch
        self._ended: set[str] = set()
        self._qlock = threading.Lock()
        self._save_lock = threading.Lock()  # one quota file write at a time (they run on worker threads)
        self._quota = {"day": "", "requests": {}, "until": {}}
        try:
            with open(QUOTA_FILE, encoding="utf-8") as f:
                self._quota.update(json.load(f))
        except (OSError, ValueError):
            pass
        fp = hashlib.sha1(self._key().encode()).hexdigest()[:10]  # the key's fingerprint, never the key
        if self._quota.get("key") != fp:  # another key = another quota: old blocks and counts do not apply
            self._quota.update({"key": fp, "requests": {}, "until": {}})
            self._quota.pop("sin", None)

    def _key(self) -> str:
        """Her voice's own key (GEMINI_TTS_API_KEY) when there is one: its quota is not the ear's."""
        return self.env.get("GEMINI_TTS_API_KEY") or self.env.get("GEMINI_API_KEY") or ""

    # -------------------------------------------------------------- quota (Gemini TTS: requests per day)
    def _quota_day(self) -> None:
        day, _ = _pacific_day_and_midnight()
        if self._quota.get("day") != day:
            self._quota["day"], self._quota["requests"] = day, {}

    def _quota_save(self) -> None:
        """Written on a worker thread: say() runs on the interface thread, and a disk write there froze it
        253 ms on Windows (20/12, «interfaz bloqueada … _quota_save»). Callers hold _qlock: the copy is current."""
        snap = json.loads(json.dumps(self._quota))

        def work():
            with self._save_lock:
                try:
                    os.makedirs(os.path.dirname(QUOTA_FILE), exist_ok=True)
                    with open(QUOTA_FILE + ".tmp", "w", encoding="utf-8") as f:
                        json.dump(snap, f)
                    os.replace(QUOTA_FILE + ".tmp", QUOTA_FILE)
                except OSError:
                    pass
        threading.Thread(target=work, daemon=True, name="aura-voz-cupo").start()

    def _count_request(self, model: str) -> None:
        with self._qlock:
            self._quota_day()
            r = self._quota["requests"]
            r[model] = r.get(model, 0) + 1
            self._quota_save()

    def _block(self, model: str, until: float) -> None:
        with self._qlock:
            self._quota["until"][model] = until
            self._quota_save()

    def _quota_ok(self, model: str) -> bool:
        """Not blocked by a 429 (the local count is only shown: the real limits are Google's). A block is
        re-checked with one real request every voice.reprobar_min minutes (default 10): billing turned on, or a
        new key, gives her voice back at once instead of at Google's midnight."""
        with self._qlock:
            now = time.time()
            if now >= self._quota["until"].get(model, 0):
                return True
            every = float((self.settings.get("voice") or {}).get("reprobar_min", 10)) * 60
            if self._quota.get("sin"):  # no credit: a refused request costs nothing, and he may have just paid
                every = min(every, 60) if every > 0 else 60  # (23/12: recargó y siguió muda hasta 10 min)
            probe = self._quota.setdefault("probe", {})
            if every > 0 and now - probe.get(model, 0) >= every:
                probe[model] = now
                self._quota_save()
                return True
            return False

    @property
    def requests_today(self) -> dict:
        with self._qlock:
            self._quota_day()
            return dict(self._quota["requests"])

    @property
    def quota_until(self) -> float:
        """Epoch until the configured Gemini model is out of quota (0 when it is usable)."""
        prov, model, _ = self.cfg()
        if prov != "gemini":
            return 0.0
        until = self._quota["until"].get(model, 0)
        return until if until > time.time() else 0.0

    def por_que_muda(self) -> str:
        """Why nothing she says will sound right now ('' if it will). It only looks: no quota is tried again for this."""
        if not self.enabled():
            return "el usuario apagó «Leer las respuestas en voz alta» en Ajustes"
        return self.quota_note() if self.quota_until else ""

    def quota_note(self) -> str:
        req = self.requests_today
        parts = [f"{m.replace('gemini-', '').replace('-preview', '')} {req.get(m, 0)}/{DAILY_LIMIT}" for m in GEMINI_CHAIN]
        if self._quota.get("sin"):
            return "sin saldo en Gemini" if self._quota["sin"] == 402 else "clave de Gemini rechazada"
        out = "voz hoy: " + ", ".join(parts)
        if self.quota_until:
            out += f" (cuota agotada hasta {time.strftime('%H:%M', time.localtime(self.quota_until))})"
        return out

    def _choose(self) -> tuple[str, str, str]:
        """The voice for a new answer: the configured model (flash-tts) all day; the next one in the
        chain (same voice) only while a 429 blocks it. The whole answer keeps what it starts with."""
        prov, model, voice = self.cfg()
        if prov == "gemini":
            for m in [model] + [x for x in GEMINI_CHAIN if x != model]:
                if self._quota_ok(m):
                    return "gemini", m, voice
        return prov, model, voice

    def style(self, model: str) -> str:
        """The spoken-style prefix for this model ("" for flash-lite-tts, which would read it aloud, and
        for a model caught reading it today)."""
        if "lite" in model or self._quota.get("nostyle", {}).get(model) == _pacific_day_and_midnight()[0]:
            return ""
        st = (self.settings.get("voice") or {}).get("style")
        st = STYLE if st is None else str(st)
        return st if not st or st.endswith(" ") else st + " "

    def _fail(self, msg: str) -> None:
        """She cannot speak (quota, network): say why once, the text stays in her bubble."""
        new = msg != self.error
        self.error = msg
        print(time.strftime("%H:%M:%S"), "voz: sin voz para esta frase:", msg, file=sys.stderr, flush=True)
        if new and self.on_error is not None:
            try:
                self.on_error(msg)
            except Exception:  # noqa: BLE001
                pass

    # -------------------------------------------------------------- config
    def cfg(self) -> tuple[str, str, str]:
        v = self.settings.get("voice") or {}
        prov = v.get("provider", "gemini")  # a missing key does not change her voice: she stays silent
        if prov not in MODELS:
            prov = "local"
        voice = v.get("voice") or VOICES[prov][0]
        if voice not in VOICES[prov] and any(voice in v for k, v in VOICES.items() if k != prov):
            voice = VOICES[prov][0]  # a voice of another provider (it was switched): use this one's default
        return prov, v.get("model") or MODELS[prov], voice

    def enabled(self) -> bool:
        return bool((self.settings.get("voice") or {}).get("enabled", True))

    @property
    def busy(self) -> bool:
        """Something is playing, being fetched or queued."""
        return self.speaking or self._cur is not None or bool(self._q)

    def muda(self) -> bool:
        """Known right now: nothing she says will sound (voice off, or no model with quota left)."""
        if not self.enabled():
            return True
        prov, model, _voice = self.cfg()
        return prov == "gemini" and not any(self._quota_ok(m) for m in (model, *GEMINI_CHAIN))

    def _silent(self, text: str) -> None:
        if self.on_silent is not None:
            try:
                self.on_silent(text)
            except Exception:  # noqa: BLE001
                pass

    # -------------------------------------------------------------- public API
    def say(self, text: str, level: int = 1, append: bool = False, tag: str = "") -> None:
        text = (text or "").strip()
        if text and not self.enabled():
            self._silent(text)
        if not text or not self.enabled():
            return
        level = max(0, min(2, int(level)))
        went_quiet = False
        with self._cv:
            important = [i for i in [self._cur, *self._q] if i is not None and i.level < 2]
            if level == 2 and important:
                return  # progress never delays an answer
            if not append:
                cur = self._cur
                if level == 0 or cur is None or cur.level >= level:
                    went_quiet = self._cut_locked()
                else:  # a more important answer is playing: this one waits behind it
                    self._q = [i for i in self._q if i.level < level or self._cancel_item(i)]
            if level < 2:
                self._q = [i for i in self._q if i.level < 2 or self._cancel_item(i)]
            now = time.monotonic()
            turn = self._turn
            if not append or turn is None or turn.get("tag") != tag or (
                    self._cur is None and not self._q and not self.speaking):
                turn = self._turn = {"tag": tag, "voice": self._choose(), "batch": None}
                self._ended.discard(tag)
            self._seq += 1
            item = _Item(text, level, tag, self._seq)
            item.voice, item.turn = turn["voice"], turn
            paid = turn["voice"][0] in ("gemini", "openai")
            if append and paid and turn.get("started"):
                # A paid voice: a short answer is ONE request (its first part is held for it); a longer
                # one is two: the first part, then ALL the rest in one more request.
                b = turn.get("batch")
                if b is not None and b.fetch is None and not b.go and b.level == level and \
                        (b in self._q or b is self._cur):
                    if not b.first or (not self._whole_only() and len(b.text) + 1 + len(text) <= SHORT_CHARS
                                       and b.parts < SHORT_SENTENCES):
                        b.text += " " + text
                        b.parts += 1
                        b.last_add = now
                        self._ensure_fetches_locked()
                        self._cv.notify_all()
                        return
                    b.go = True  # a long answer: its first part goes now, this starts the rest
                item.deferred, item.last_add = True, now
                turn["batch"], turn["batch_t0"] = item, now
            elif paid and tag and not turn.get("started") and level < 2 and len(text) < SHORT_CHARS \
                    and not self._whole_only():
                # The first sentence of a streamed answer: wait a moment for the next one (or end()).
                item.deferred = item.first = True
                item.last_add = now
                turn["batch"], turn["batch_t0"] = item, now
            turn["started"] = True
            self._q.append(item)
            self._q.sort(key=lambda i: (i.level, i.seq))
            self._ensure_fetches_locked()
            self._cv.notify_all()
        if went_quiet:
            self._set(False)
        self._start_worker()

    def _whole_only(self) -> bool:
        """Only the voices that send the audio in one piece are left (gemini-2.5-*: 3-5 s before a sound, more
        for a long text; the gemini-3.x ones stream it). Then the first sentence goes alone and at once, and
        the rest downloads while it plays: one more request per answer, seconds less of silence (20/12:
        5.8 s before her first word)."""
        try:
            return self.cfg()[0] == "gemini" and not any(
                self._quota_ok(m) for m in GEMINI_CHAIN if m.startswith("gemini-3"))
        except Exception:  # noqa: BLE001
            return False

    def ack(self, kind: str = "vale") -> bool:
        """Play a short cached clip at once. False if she is already talking or the clip is not ready
        (it is then synthesized in background for next time)."""
        if not self.enabled():
            return False
        kind = ACK_ALIASES.get((kind or "vale").lower(), (kind or "vale").lower())
        text = textos.t(ACKS[kind]) if kind in ACKS else kind
        path = self._ack_path(kind)
        try:
            with open(path, "rb") as f:
                pcm = f.read()
        except OSError:
            self._prepare_acks_bg([kind])
            return False
        if not pcm:
            return False
        with self._cv:
            if self.speaking or self._cur is not None or self._q:
                return False
            self._seq += 1
            self._q.append(_Item(text, 0, "ack", self._seq, pcm=pcm))
            self._cv.notify_all()
        self._start_worker()
        return True

    def prepare_acks(self) -> None:
        self._prepare_acks_bg(list(ACKS))

    def warm(self) -> None:
        """Open (TLS) the Gemini connection now and make sure the ack clips exist; on Windows start the player
        for the first answer. Non-blocking."""
        self._spare_soon()

        def work():
            prov = self.cfg()[0]
            if prov == "gemini":
                try:
                    c = http.client.HTTPSConnection(GEMINI_HOST, timeout=20)
                    c.connect()
                    self._release(c)
                except OSError:
                    pass
        threading.Thread(target=work, daemon=True).start()

    @property
    def baja_al_oir(self) -> bool:
        """Ajustes «Bajar mi voz cuando hablas» (voice.bajar_al_oir, on by default)."""
        return bool((self.settings.get("voice") or {}).get("bajar_al_oir", True))

    def duck(self) -> None:
        """You started talking: Artemis gets quiet at once (not cut: a cough should not cut her).
        Works before her audio arrives too: the next sound starts quiet. Not with «Bajar mi voz…» off."""
        if not self.baja_al_oir:
            return
        self.ducked_at = time.monotonic()
        if self.target > 0:
            self.target = DUCK

    def unduck(self) -> None:
        self.ducked_at = 0.0
        if self.target > 0:
            self.target = 1.0

    def fade_out(self) -> None:
        """You really are talking: a short fade, then silence. Before any audio: silence now."""
        if not self.speaking:
            if self.busy:
                self.hush()
            return
        self.target = 0.0
        gen = self.gen
        threading.Timer(0.32, lambda: gen == self.gen and self.hush()).start()

    def hush(self) -> None:
        """Stop at once. Never blocks (no subprocess wait)."""
        with self._cv:
            self._cut_locked()
            self._cv.notify_all()
        self._set(False)

    def end(self, tag: str = "") -> None:
        """The answer is complete: the batched rest is requested now."""
        with self._cv:
            self._ended.add(tag)
            self._ensure_fetches_locked()
            self._cv.notify_all()

    def drop(self, tag: str) -> None:
        """Forget what one task queued; cut it if it is the one sounding."""
        if not tag:
            return
        with self._cv:
            if self._cur is not None and self._cur.tag == tag:
                self._cut_locked(keep_queue=True)
            self._q = [i for i in self._q if i.tag != tag or self._cancel_item(i)]
            self._cv.notify_all()

    # -------------------------------------------------------------- internals
    @staticmethod
    def _cancel_item(item: _Item) -> bool:
        if item.fetch is not None:
            item.fetch.cancel()
        return False

    def _cut_locked(self, keep_queue: bool = False) -> bool:
        """Under _cv: stop the sentence playing (and the queue). Returns whether she was speaking."""
        self.gen += 1
        if self._cur is not None:
            self._cancel_item(self._cur)
        self._cur = None
        if not keep_queue:
            for i in self._q:
                self._cancel_item(i)
            self._q = []
        self.target = DUCK if self.user_talking and self.baja_al_oir else 1.0
        self._rest = b""
        self._levels.clear()
        self._specs.clear()
        self._spec_buf, self._spec_n = [], 0
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                self.proc.kill()
                self._spare_soon()
            self.proc = None
            spd, self._spd = self._spd, None
        if spd is not None and spd.poll() is None:
            spd.kill()
        if spd is not None:  # only when speech-dispatcher was really used (last-resort local voice)
            threading.Thread(target=lambda: subprocess.run(["spd-say", "-C"], stdout=subprocess.DEVNULL,
                                                           stderr=subprocess.DEVNULL), daemon=True).start()
        self._ends = 0.0
        return self.speaking

    def _ensure_fetches_locked(self) -> None:
        """The sentence playing and the next one download at the same time (prefetch). The batched
        rest of an answer waits until the answer is complete (end(), no new text for BATCH_QUIET_S)
        or the audio playing is about to end."""
        now = time.monotonic()
        cur = self._cur
        for item in [cur, *self._q[:1]]:
            if item is None or item.pcm is not None or item.fetch is not None:
                continue
            if item.deferred and not self._batch_due(item, now):
                continue
            item.deferred = False
            item.fetch = self._fetch(item)

    def _batch_due(self, item: _Item, now: float) -> bool:
        """A held first part goes when the answer is complete (end()), grows too long for one request,
        or no new sentence came for FIRST_QUIET_S. The batched rest goes once the answer is complete
        (end(), or no new sentence for BATCH_QUIET_S), or BATCH_MAX_S after it started."""
        if item.tag in self._ended or item.go:
            return True
        if item.first:
            return now - item.last_add >= FIRST_QUIET_S or now - item.turn.get("batch_t0", now) >= FIRST_MAX_S
        return now - item.last_add >= BATCH_QUIET_S or now - item.turn.get("batch_t0", now) >= BATCH_MAX_S

    def _fetch(self, item: _Item) -> _Fetch:
        prov, model, voice = item.voice
        text = item.text
        if prov == "gemini":
            turn = item.turn if item.turn is not None else {}
            model = turn.get("fixed") or (turn.get("voice") or item.voice)[1]
            # a saved clip of this model, unless a 429 is about to move the whole answer to another one
            usable = turn.get("fixed") or self._quota_ok(model) or not any(map(self._quota_ok, GEMINI_CHAIN))
            cached = self._cache_get(model, voice, text) if usable else None
            if cached:
                turn.setdefault("fixed", model)
                return _Fetch(lambda cancel: iter([cached]))
            item.net = True
            return _Fetch(lambda cancel: self._gemini_chain(item, cancel))
        if prov == "openai":
            item.net = True
            self.chars += len(text)
            return _Fetch(lambda cancel: self._openai(model, voice, text, cancel))
        return _Fetch(lambda cancel: self._local(text, cancel))

    def _gemini_chain(self, item: _Item, cancel):
        """The answer's model. A quota 429 before any audio of the answer moves the WHOLE answer to the
        next model (same voice); once the answer has sounded in one model it never changes (one
        accent per answer): a later 429 leaves the rest text only. A network error gets one quick
        retry on a fresh connection; then this part stays text only."""
        turn = item.turn if item.turn is not None else {}
        voice = item.voice[2]
        if not self._key():
            raise RuntimeError("falta GEMINI_API_KEY")
        quota: QuotaError | None = None
        tried: set[str] = set()
        while True:
            model = turn.get("fixed") or (turn.get("voice") or item.voice)[1]
            if model in tried or not self._quota_ok(model):
                if turn.get("fixed"):
                    break  # this answer already spoke in that model: never another accent
                model = next((m for m in GEMINI_CHAIN if m not in tried and self._quota_ok(m)), "")
                if not model:
                    break
                turn["voice"] = ("gemini", model, voice)
            tried.add(model)
            styled = self.style(model)
            pcm = bytearray()
            try:
                for attempt in (0, 1):
                    try:
                        for chunk in self._gemini(model, voice, item.text, cancel, fresh=attempt > 0):
                            if not pcm:
                                fixed = turn.setdefault("fixed", model)
                                if fixed != model:  # another part of this answer already sounds in fixed
                                    raise QuotaError(model, 0, False)
                            pcm += chunk
                            yield chunk
                        break
                    except (OSError, http.client.HTTPException, ValueError):
                        if pcm or attempt or cancel():
                            raise
                    except QuotaError:
                        raise
                    except RuntimeError as exc:
                        # a 400 «Model tried to generate text…» / a 5xx is the service's whim on this sentence:
                        # once more on the same model (three sentences silent in a row)
                        if pcm or attempt or cancel() or "HTTP " not in str(exc):
                            raise
            except QuotaError as exc:
                if pcm:
                    raise
                quota = exc
                continue  # the whole answer moves to the next model (nothing of it sounded yet)
            except RuntimeError as exc:
                if pcm or cancel() or "HTTP " not in str(exc) or turn.get("fixed"):
                    raise
                try:
                    import store as st
                    st.event("log", {"where": "voz", "model": model}, f"voz: {model} falló dos veces "
                             f"({str(exc)[:80]}); la respuesta pasa al siguiente modelo")
                except Exception:  # noqa: BLE001
                    pass
                continue  # nothing of this answer sounded yet: the next model in the chain says it
            self.chars += len(item.text)
            short = False
            if pcm and not cancel():
                exp, got = expected_s(item.text), voiced_s(bytes(pcm))
                short = exp > 2.5 and got < 0.55 * exp  # the service ended the audio early: never cache it
                if short:
                    try:
                        import store as st
                        st.event("voz_cortada", {"model": model, "audio_s": round(got, 2), "expected_s": round(exp, 2)},
                                 item.text[:200])
                    except Exception:  # noqa: BLE001
                        pass
            if pcm and not cancel() and not short and not (styled and self._style_was_read(model, item.text,
                                                                                          bytes(pcm))):
                self._cache_put(model, voice, item.text, bytes(pcm))
            return
        if quota is None or not quota.until:
            until = min([self._quota["until"].get(x, 0) for x in GEMINI_CHAIN] or [0])
            sin = self._quota.get("sin")
            quota = SaldoError(item.voice[1], until, sin) if sin else QuotaError(item.voice[1], max(until, time.time()),
                                                                                True)
        raise quota

    def _style_was_read(self, model: str, text: str, pcm: bytes) -> bool:
        """The audio is much longer than the text needs: the model read the style prefix aloud. Then no
        prefix for that model for the rest of the (Pacific) day, persisted in the quota file."""
        exp, got = expected_s(text), voiced_s(pcm)
        if got - exp <= max(STYLE_READ_S, 0.6 * exp):
            return False
        msg = f"voz: el modelo {model} parece haber leído la instrucción de estilo"
        print(time.strftime("%H:%M:%S"), msg, f"({got:.1f} s de audio para {exp:.1f} s de texto: {text[:60]!r});"
              " sin instrucción de estilo para ese modelo hasta mañana", file=sys.stderr, flush=True)
        with self._qlock:
            self._quota.setdefault("nostyle", {})[model] = _pacific_day_and_midnight()[0]
            self._quota_save()
        st = sys.modules.get("store")  # the GUI's event store, when it is loaded (never opened from here)
        if st is not None:
            try:
                st.event("voz", {"model": model, "audio_s": round(got, 2), "expected_s": round(exp, 2),
                                 "style_off_until": "mañana"}, msg)
            except Exception:  # noqa: BLE001
                pass
        return True

    # -------------------------------------------------------------- phrase cache (no request for repeats)
    def _cache_key(self, model: str, voice: str, text: str) -> str | None:
        """Model + style prefix + voice + text: a clip made another way never plays."""
        import hashlib

        t = re.sub(r"\s+", " ", (text or "").strip().lower())
        if not t or len(t) > CACHE_MAX_CHARS:
            return None
        return hashlib.sha1(f"{model}|{self.style(model)}|{voice.lower()}|{self.lang_code()}|{t}".encode()).hexdigest()

    def _cache_get(self, model: str, voice: str, text: str) -> bytes | None:
        k = self._cache_key(model, voice, text)
        if not k:
            return None
        try:
            with open(os.path.join(CACHE_DIR, k + ".pcm"), "rb") as f:
                data = f.read()
            os.utime(os.path.join(CACHE_DIR, k + ".pcm"))
            return data or None
        except OSError:
            return None

    def _cache_put(self, model: str, voice: str, text: str, pcm: bytes) -> None:
        k = self._cache_key(model, voice, text)
        if not k or len(pcm) < RATE // 5:
            return
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            path = os.path.join(CACHE_DIR, k + ".pcm")
            with open(path + ".tmp", "wb") as f:
                f.write(pcm)
            os.replace(path + ".tmp", path)
            files = sorted(os.scandir(CACHE_DIR), key=lambda e: e.stat().st_mtime)
            for e in files[:-CACHE_KEEP]:
                os.remove(e.path)
        except OSError:
            pass

    def _start_worker(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._loop, daemon=True)
            self._worker.start()
            threading.Thread(target=self._level_loop, daemon=True).start()

    def _set(self, on: bool) -> None:
        if on != self.speaking:
            self.speaking = on
            try:
                self.on_speaking(on)
            except Exception:  # noqa: BLE001
                pass

    def _loop(self) -> None:
        while True:
            with self._cv:
                item = None
                if self._q and not (self._q[0].deferred and not self._batch_due(self._q[0], time.monotonic())):
                    item = self._q.pop(0)
                    self._cur = item
                    gen = self.gen
                    self._ensure_fetches_locked()
                else:
                    self._cv.wait(0.05)
            if item is None:
                now = time.monotonic()
                if self.speaking and now > self._ends + GRACE_S and self._cur is None and not self._q:
                    self._set(False)
                if now > self._ends + LINGER_S and self._cur is None and not self._q and sys.platform != "win32":
                    # (Windows keeps its player open: starting one is a whole Python process, 0.3-3 s)
                    with self.lock:
                        p, self.proc = self.proc, None
                    if p is not None:
                        try:
                            p.stdin.close()  # pacat plays what it has and exits
                        except OSError:
                            pass
                continue
            try:
                self._play_item(item, gen)
            finally:
                with self._cv:
                    if self._cur is item:
                        self._cur = None
                        self._ensure_fetches_locked()

    def _play_item(self, item: _Item, gen: int) -> None:
        def alive() -> bool:
            return gen == self.gen

        played = False
        same_turn = self.proc is not None and time.monotonic() <= self._ends + LINGER_S  # (Windows keeps proc)
        self.said = (self.said + " " + item.text).strip() if same_turn else item.text
        try:
            src = [item.pcm] if item.pcm is not None else item.fetch.chunks(alive)
            for chunk in src:
                if not alive() or not self._write(chunk, gen):
                    return
                played = True
            self._flush(gen)
        except Exception as exc:  # noqa: BLE001  (quota or network: she stays silent, never another voice)
            if not alive():
                return
            if isinstance(exc, SaldoError):
                self._fail(str(exc))
            elif isinstance(exc, QuotaError):
                self._fail("cuota de Gemini agotada para la voz" + (
                    f" hasta las {time.strftime('%H:%M', time.localtime(exc.until))}" if exc.until else ""))
            else:
                self._fail(f"la voz no responde ({type(exc).__name__}: {str(exc)[:120]})")
            if not played:
                self._silent(item.text)
            self._flush(gen)

    def _player(self, gen: int) -> subprocess.Popen | None:
        new = False
        with self.lock:
            if gen != self.gen:
                return None
            if self.proc is not None and self.proc.poll() is None \
                    and getattr(self.proc, "aura_device", self.device) != self.device:
                self.proc.kill()  # another output device was chosen
            if self.proc is None or self.proc.poll() is not None:
                sp, self._spare = self._spare, None
                if sp is not None and sp.poll() is None and getattr(sp, "aura_device", None) == self.device:
                    p = sp  # started ahead: her first sound does not wait for a new process
                else:
                    if sp is not None and sp.poll() is None:
                        sp.kill()
                    try:
                        p = self._spawn_player()
                    except OSError as exc:
                        self.error = f"altavoz: {exc}"
                        return None
                self.proc = p
                new = True
            p = self.proc
        if new:
            self._spare_soon()
        if new:  # a new turn: start ducked if the user is talking (or just started)
            oye = self.user_talking and self.baja_al_oir
            if self.target < 1.0 and not (oye or time.monotonic() - self.ducked_at < DUCK_SAFETY_S):
                self.target = 1.0
            if oye:
                self.target = min(self.target, DUCK) if self.target > 0 else 0.0
            self.gain = self.target
            self._rest = b""
        return p

    def _spawn_player(self) -> subprocess.Popen:
        p = subprocess.Popen(_player_cmd(self.device), stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        _small_pipe(p)
        p.aura_device = self.device
        return p

    def _spare_soon(self) -> None:
        """Windows: have a player process ready for the next answer. Starting `audio_win.py reproduce` is a
        whole Python process (0.3 s idle, 2.8-3.7 s measured on a busy PC, 20/12), and it was paid at the start
        of every answer before her first sound. Linux's pacat starts in milliseconds: nothing to do there."""
        if sys.platform != "win32":
            return

        def work():
            with self.lock:
                sp = self._spare
                if sp is not None and sp.poll() is None and getattr(sp, "aura_device", None) == self.device:
                    return
            try:
                p = self._spawn_player()
            except OSError:
                return
            with self.lock:
                old, self._spare = self._spare, p
            if old is not None and old.poll() is None:
                old.kill()
        threading.Thread(target=work, daemon=True, name="aura-voz-reserva").start()

    def _write(self, data: bytes, gen: int) -> bool:
        p = self._player(gen)
        if p is None:
            return False
        if not self.speaking:
            self._set(True)
        data = self._rest + data
        cut = len(data) - len(data) % (PIECE * 2)
        self._rest = data[cut:]
        for i in range(0, cut, PIECE * 2):
            if gen != self.gen:
                return False
            if not self._piece(p, data[i:i + PIECE * 2]):
                return False
        return True

    def _flush(self, gen: int) -> None:
        if self._rest and gen == self.gen:
            p = self._player(gen)
            rest, self._rest = self._rest, b""
            if p is not None:
                self._piece(p, rest[: len(rest) // 2 * 2])
        if gen == self.gen:
            self._spectrum_run()  # the last frames of this sentence

    def _piece(self, p: subprocess.Popen, piece: bytes) -> bool:
        if not piece:
            return True
        now = time.monotonic()
        if 0 < self.target < 1.0 and not self.user_talking and now - self.ducked_at > DUCK_SAFETY_S:
            self.target = 1.0  # safety: nobody confirmed the user is still talking
        x = np.frombuffer(piece, np.int16).astype(np.float32)
        if self.gain != self.target:
            step = FADE_STEP if self.target < self.gain else FADE_STEP / 2
            g0 = self.gain
            self.gain = max(self.target, g0 - step) if self.target < g0 else min(self.target, g0 + step)
            x = x * np.linspace(g0, self.gain, len(x), dtype=np.float32)
        elif self.gain < 0.999:
            x = x * self.gain
        out = x.astype(np.int16).tobytes()
        try:
            p.stdin.write(out)
            p.stdin.flush()
        except (OSError, ValueError):
            return False
        start = max(self._ends, time.monotonic())
        self._ends = start + len(x) / RATE
        if self.on_level is not None:
            self._levels.append((start, float(np.sqrt(np.mean(x * x))) / 32768))
        if self.on_spectrum is not None:
            self._spectrum_add(x, start)
        return True

    def _spectrum_add(self, x, start: float) -> None:
        """Cut what was just written into 32 ms frames, each stamped with when it will sound. Frames
        are analysed two at a time (numpy's per-call overhead is most of the cost) unless the first
        one is due to sound within 20 ms; the writer runs ~50 ms ahead of the speaker."""
        if not self._spec_n or abs(start - (self._spec_t + self._spec_n / RATE)) > 0.02:
            self._spec_buf, self._spec_n, self._spec_t = [], 0, start  # a gap in playback: start afresh
        self._spec_buf.append(x)  # int16-valued floats: Spectrum scales them
        self._spec_n += len(x)
        if self._spec_n >= 2 * SPEC_N or (self._spec_n >= SPEC_N and self._spec_t - time.monotonic() < 0.02):
            self._spectrum_run()

    def _spectrum_run(self) -> None:
        n = self._spec_n // SPEC_N
        if not n or self.on_spectrum is None:
            return
        buf = np.concatenate(self._spec_buf)
        if self._spec is None:
            try:
                from voice import Spectrum

                self._spec = Spectrum(RATE, SPEC_N, scale=1 / 32768)
            except Exception:  # noqa: BLE001  never break playback for the HUD
                self.on_spectrum = None
                return
        t = self._spec_t
        try:
            out = self._spec.frames(buf[: n * SPEC_N].reshape(n, SPEC_N))
        except Exception:  # noqa: BLE001  never break playback for the HUD
            out = [[0.0] * 16] * n
        for b in out:
            self._specs.append((t, b))
            t += SPEC_N / RATE
        self._spec_t = t
        rest = buf[n * SPEC_N:]
        self._spec_buf, self._spec_n = ([rest], len(rest)) if len(rest) else ([], 0)

    def _level_loop(self) -> None:
        last = -1.0
        spec_zero = True
        next_lv = 0.0
        while True:
            if self.on_spectrum is not None and (self._specs or not spec_zero or time.monotonic() < self._ends):
                # wake when the next 32 ms frame starts to sound
                try:
                    due = self._specs[0][0] - time.monotonic()
                except IndexError:
                    due = SPEC_N / RATE / 2  # the next frame is still being analysed
                time.sleep(min(SPEC_N / RATE, max(0.004, due)))
            else:
                time.sleep(1 / LEVEL_HZ)
            if self._q and self._q[0].deferred:  # the batched rest of an answer may be due
                with self._cv:
                    self._ensure_fetches_locked()
            scb = self.on_spectrum
            if scb is not None:
                now = time.monotonic()
                bands = None
                while self._specs and self._specs[0][0] <= now:
                    try:
                        t, b = self._specs.popleft()
                    except IndexError:
                        break
                    bands = b
                    if now - t < 4 * SPEC_N / RATE:
                        break  # up to 128 ms late: send this one, the next soon after (none skipped)
                if bands is None and not spec_zero and now >= self._ends and not self._specs:
                    bands = [0.0] * 16  # she stopped: let the HUD settle at once
                if bands is not None:
                    spec_zero = not any(bands)
                    try:
                        scb(bands)
                    except Exception:  # noqa: BLE001
                        pass
            now = time.monotonic()
            if now < next_lv:
                continue  # on_level keeps its ~20/s
            next_lv = now + 1 / LEVEL_HZ - 0.005
            cb = self.on_level
            if cb is None:
                continue
            now = time.monotonic()
            lv = None
            while self._levels and self._levels[0][0] <= now:
                try:
                    v = self._levels.popleft()[1]
                except IndexError:
                    break
                lv = v if lv is None else max(lv, v)
            if lv is None:
                if now < self._ends:
                    continue  # still playing what was reported
                lv = 0.0
            lv = round(min(1.0, lv * 5), 3)
            if lv == 0.0 and last == 0.0:
                continue
            last = lv
            try:
                cb(lv)
            except Exception:  # noqa: BLE001
                pass

    # -------------------------------------------------------------- acks
    def _ack_path(self, kind: str) -> str:
        """Per provider, model, style prefix and voice: the clip is in today's accent."""
        import hashlib

        prov, model, voice = self._choose()
        slug = re.sub(r"[^a-z0-9]+", "_", kind.lower()).strip("_") or "ack"
        how = hashlib.sha1(f"{model}|{self.style(model) if prov == 'gemini' else ''}".encode()).hexdigest()[:10]
        lang = idioma.current()
        tail = "" if lang == "es" else f"-{lang}"  # Spanish keeps the clips it already has
        return os.path.join(ACK_DIR, f"{prov}-{how}-{voice.lower()}-{slug}{tail}.pcm")

    def _prepare_acks_bg(self, kinds: list[str]) -> None:
        todo = [k for k in kinds if k not in self._acks_busy and not os.path.exists(self._ack_path(k))]
        if not todo:
            return
        self._acks_busy.update(todo)

        def work():
            for kind in todo:
                try:
                    self._make_ack(kind)
                except Exception as exc:  # noqa: BLE001
                    self.error = f"ack {kind}: {type(exc).__name__}: {exc}"[:300]
                finally:
                    self._acks_busy.discard(kind)
        threading.Thread(target=work, daemon=True).start()

    def _make_ack(self, kind: str) -> None:
        path = self._ack_path(kind)
        prov, model, voice = self._choose()
        text = textos.t(ACKS[kind]) if kind in ACKS else kind
        if prov == "gemini":
            self.chars += len(text)
            pcm = b"".join(self._gemini(model, voice, text, lambda: False))
        elif prov == "openai":
            self.chars += len(text)
            pcm = b"".join(self._openai(model, voice, text, lambda: False))
        else:
            pcm = b"".join(self._local(text))
        pcm = _trim_silence(pcm)
        if not pcm:
            return
        os.makedirs(ACK_DIR, exist_ok=True)
        with open(path + ".tmp", "wb") as f:
            f.write(pcm)
        os.replace(path + ".tmp", path)

    # -------------------------------------------------------------- providers
    def _conn(self) -> tuple[http.client.HTTPSConnection, bool]:
        with self._pool_lock:
            while self._pool:
                c, t = self._pool.pop()
                if time.monotonic() - t < 50:
                    return c, True
                c.close()
        return http.client.HTTPSConnection(GEMINI_HOST, timeout=8), False

    def _release(self, c: http.client.HTTPSConnection) -> None:
        with self._pool_lock:
            if len(self._pool) < 2:
                self._pool.append((c, time.monotonic()))
                return
        c.close()

    def lang_code(self) -> str:
        """BCP-47 language for her voice: the language he spoke last (intent's language head), mapped by
        voice.idiomas (UI-editable); without it the model guesses per request and an answer came out in English
        or half English (flash-lite-tts)."""
        v = self.settings.get("voice") or {}
        base = v.get("idioma_base") or idioma.main_language()
        lang = idioma.current() if not v.get("idioma_base") else (getattr(sys.modules.get("intent"), "LAST_LANG", "") or base)
        codes = {**LANG_CODES, **(v.get("idiomas") or {})}
        if lang in codes:
            return codes[lang]
        # a real language her voice has no code for: none is sent (the model reads it as written), never another's
        return "" if lang in idioma.NAMES else codes.get(base, "es-US")

    def _gemini(self, model: str, voice: str, text: str, cancel, fresh: bool = False):
        body = json.dumps({"contents": [{"parts": [{"text": self.style(model) + text}]}],
                           "generationConfig": {"responseModalities": ["AUDIO"],
                                                "speechConfig": {**({"languageCode": code} if (code := self.lang_code()) else {}), "voiceConfig": {
                                                    "prebuiltVoiceConfig": {"voiceName": voice}}}}}).encode()
        path = f"/v1beta/models/{model}:streamGenerateContent?alt=sse"
        headers = {"x-goog-api-key": self._key(), "Content-Type": "application/json"}
        for attempt in (0, 1):
            conn, reused = (http.client.HTTPSConnection(GEMINI_HOST, timeout=8), False) if fresh else self._conn()
            try:
                conn.request("POST", path, body=body, headers=headers)
                r = conn.getresponse()
                break
            except (OSError, http.client.HTTPException):
                conn.close()
                if not reused or attempt:
                    raise
        if r.status == 429:
            body = r.read()
            conn.close()
            retry, daily = _quota_info(body)
            until = time.time() + (retry if retry else 600)
            if daily:
                until = max(until, _pacific_day_and_midnight()[1])
            self._block(model, until)
            raise QuotaError(model, until, daily)
        if r.status in (401, 402, 403):
            r.read()
            conn.close()
            until = time.time() + 86400  # looked at again every reprobar_min: a top-up gives her voice back by itself
            now = time.time()
            with self._qlock:
                for m in {model, *GEMINI_CHAIN}:
                    self._quota["until"][m] = until
                    self._quota.setdefault("probe", {})[m] = now
                self._quota["sin"] = r.status
                self._quota_save()
            raise SaldoError(model, until, r.status)
        if r.status != 200:
            msg = r.read()[:300]
            conn.close()
            raise RuntimeError(f"gemini HTTP {r.status}: {msg!r}")
        if self._quota.get("sin"):  # the credit is back: every model is usable again
            with self._qlock:
                self._quota.pop("sin", None)
                self._quota["until"] = {}
                self._quota_save()
        self._count_request(model)
        ok = False
        try:
            while True:
                if cancel():
                    return
                line = r.readline()
                if not line:
                    break
                if not line.startswith(b"data:"):
                    continue
                d = json.loads(line[5:])
                for part in ((d.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []:
                    data = (part.get("inlineData") or {}).get("data")
                    if data:
                        yield base64.b64decode(data)
            ok = True
        finally:
            if ok and not r.will_close:
                self._release(conn)
            else:
                conn.close()

    def _openai(self, model: str, voice: str, text: str, cancel):
        body = {"model": model, "voice": voice, "input": text, "response_format": "pcm",
                "instructions": f"Habla en {idioma.name(idioma.current())}, natural, cálida y con ritmo ágil."}
        req = urllib.request.Request("https://api.openai.com/v1/audio/speech", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.env['OPENAI_API_KEY']}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            while not cancel():
                chunk = r.read(4800)
                if not chunk:
                    break
                yield chunk

    @staticmethod
    def _local(text: str, cancel=lambda: False):
        """Only when the user chose the "local" voice (espeak-ng). Never a fallback."""
        pcm = _Espeak.render(text)
        if not pcm:
            raise RuntimeError("espeak-ng no disponible")
        yield pcm
