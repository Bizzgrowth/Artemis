"""Artemis's ear: microphone -> voice activity (Silero VAD) -> Spanish text (Canary).

Run by the GUI with the venv's Python: `ear_worker.py [pulse source | file:/path.wav]`.
- Captures with parec from the given source (the GUI passes the PipeWire
  echo-cancel source: WebRTC noise suppression + Artemis's own voice removed; on Linux the DeepFilterNet suppressor
  and the noise gate run in PipeWire, mic_chain.py). On Windows: audio_win.py (the system's voice processor
  cancels her echo) and then, here, the same DeepFilterNet3 suppressor + noise gate (supresor.Cadena), so VAD,
  transcription and «Escucharme» get exactly what the Linux chain would give.
- Silero VAD (a small neural network) decides what is speech, 32 ms at a time,
  so coughs, knocks, keyboard and fans do not count as talking.
- An utterance needs real speech (MIN_SPEECH_MS, or SHORT_SPEECH_MS while the GUI
  waits for a "sí"/"no") to be transcribed; shorter bursts are dropped.
- End of turn: one thought = ONE utterance (a 1-2 s pause to think does not cut it). After ~300 ms
  of silence a draft is decoded (Canary, ~0.2 s); a finished sentence closes the turn after 1 s of
  silence, a trailing "eh", "mmm", "y", "de"..., no words yet or a hum that added no words wait 2 s,
  anything else 1.5 s; never more than 2.5 s; "para"/"cancela" 0.35 s (voice.turn_budget, settings
  via stdin). Speech inside the pause continues the same utterance. Each close is logged to stderr.
  When the turn closes on a valid draft, that draft is Canary's final text (no second decode).
- Barge-in: 420 ms of continuous speech; while Artemis is talking ({"tts": true}) it
  needs p >= 0.75 for 240 ms and a level clearly above the playback residual.
- Text: Canary always; Gemini (CloudSTT, AURA_STT_MODEL, default gemini-flash-lite-latest) is used when
  its text arrives within 1.8 s of the request (8 s when Canary heard no words: nothing else to give). Cost gate (stdin "cloud", default "conversation"):
    engaged (GUI says {"engaged": true}, or short_ok, or cloud=always): every utterance goes to Gemini,
      at most one speculative request (sent 0.4 s before a finished-looking turn closes) + one final;
    idle (open mic, nobody talking with Artemis): Gemini only if the audio is >= 0.35 s with mean Silero
      p >= 0.5 AND Canary's text looks addressed to her (voice.for_aura: name, an order, a vocab name) OR is short
      (<= idle_short words, 0 included: Canary writes «Hola, Artemis» as «Hola, o» and loses whole turns) and does
      not carry her name already; never a turn of her own echo, never longer than CLOUD_MAX_S;
    off (cloud=off, AURA_STT=local or no GEMINI_API_KEY): Canary only.
  Only utterances are sent, never a continuous stream.
- Transcription runs in threads: capture never stops, nothing you say is lost. Texts come out in order.
- The last 30 utterances are kept in ~/.cache/aura/utterances/ (wav + txt) for A/B tests.

stdout, one JSON per line:
  {"ready": true, "source": str}
  {"level": 0..1, "p": 0..1}                       ~10 per second
  {"level": .., "p": .., "bands": [16 x 0..1]}     instead, every 2nd 32 ms hop (~15/s) while stdin
      "spectrum" is on: the voice spectrum of that 512-sample frame, low -> high (hud.spectrum_bands scale)
  {"speech": true}                                 an utterance starts
  {"speech": false, "dropped"?: true, "empty"?: true}  it ends (dropped: too short, or no words in it)
  {"barge": true, "tts": bool}                     real speech for a while (once per utterance)
  {"draft": str, "complete": bool, "wait_ms": int, "ms": int}   Canary's speculative text during a pause
  {"draft": str, "complete": false, "wait_ms": 0, "ms": int, "live": true}   ~every 1.8 s while he talks
      (local only, never a cloud call; stdin {"live_drafts": false} turns it off)
      with the live dictation («dictado»: siempre | conversacion | no) these come several times a second, word by word
  {"transcribing": true}                           a final text is coming (exactly one "text" follows)
  {"text": str, "secs": float, "final": true, "complete": bool, "stt": "gemini"|"local", "local": str,
   "ms": int, "wait_ms"?: int, "draft"?: true, "part"?: true, "empty"?: true}
      complete: a finished sentence (the GUI can act at once); part: a >30 s monologue was split here
      (more follows); local: Canary's text; empty: no words (noise) -> treat as rejected, unduck;
      hallucination: what Gemini invented (Canary heard nothing; a vocab/file name or one stray word)
  {"text": "", "final": true, "complete": false, "failed": true, "error": str}   no decoder gave a text
  {"cloud_stats": {"calls": n, "audio_s": s, "est_tokens": n, "tokens": n, "skipped": n}}
      on every cloud call / skipped idle utterance and every 60 s (tokens: as reported by the API)
  {"cloud_down": "saldo"|"clave"|"cuota"|"red"|""}   the cloud transcriber is out ("" = back): local only meanwhile
  {"error": str}
stdin, one JSON per line (keys can be combined):
  {"pause": bool} | {"end": true} | {"sensitivity": "normal"|"alta"|"baja"}
  | {"tts": bool}       Artemis is sounding: stricter barge-in, her playback residual is not speech
  | {"short_ok": bool}  a confirmation/conversation is open: "sí"/"no" (180 ms of speech) count
  | {"vocab": str}      comma-separated names on this PC (apps, people, projects): a hint for Gemini
  | {"cloud": "conversation"|"always"|"off"}   cloud transcription policy (see above)
  | {"engaged": bool}   Artemis is in a conversation / waiting for an answer / working on a task
  | {"spectrum": bool}  add "bands" to level events, ~15/s (default off: costs nothing then)
  | {"end_ms": n, "think_ms": n, "max_pause_ms": n}   end-of-turn silences (settings ear.*), 300..5000
  | {"idle_short": n}   idle: phrases of up to n words are confirmed with the cloud (default 4; 0 = never)
  | {"supresor": {mic.* settings}}   Windows: the in-ear suppressor + gate, live (supresor.Cadena.set)
"""

from __future__ import annotations

import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import wave

try:  # glibc: big blocks always apart, so what loading frees goes back to the system (200 MB less). Before any model
    _libc = ctypes.CDLL("libc.so.6")
    _libc.mallopt(-3, 4 << 20), _libc.mallopt(-1, 4 << 20)  # M_MMAP_THRESHOLD, M_TRIM_THRESHOLD
except (OSError, AttributeError):
    pass

import numpy as np  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rutas  # noqa: E402
import voice  # noqa: E402  (stdlib only: end-of-turn rules)
import idioma  # noqa: E402
import intent  # noqa: E402  (semantic intent head, in-process e5: stop / short reply / addressed)

intent.warm()  # loads the head and the embedder in the background; until then voice.* falls back to no-guess

RATE = 16_000
HOP = 512  # 32 ms: Silero's frame at 16 kHz
HOP_MS = HOP * 1000 // RATE
CTX = 64
VAD_PATH = str(rutas.model("silero-vad", "silero_vad.onnx"))

START_HOPS = 4          # 128 ms of speech opens an utterance
DRAFT_MS = 288          # silence before the speculative draft decode
# Silence that closes a turn (one thought = ONE utterance = one cloud call): voice.turn_budget() from the
# draft text, with these defaults (env AURA_EAR_END_MS / AURA_EAR_THINK_MS / AURA_EAR_MAX_PAUSE_MS or
# stdin end_ms / think_ms / max_pause_ms): 1000 ms after a finished-looking sentence, 2000 ms after a
# hesitation, a connector, a hum or no words yet, never more than 2500 ms; 'para' / 'cancela' 350 ms.
LIVE_EVERY_MS = 2000    # while he talks: a local Canary draft this often (his words show as he speaks)...
LIVE_CHUNK_MS = 3000    # ... of at most this much audio: past it, a chunk up to a quiet spot is decoded
CHUNK_S = 10            # Canary returns "" on some long inputs (25 s: empty): longer audio is decoded in
CHUNK_MIN_S = 6         # pieces of CHUNK_MIN_S..CHUNK_S cut at the quietest spot, and joined
LIVE_KEEP_MS = 500      # once and frozen (the newest 0.5 s never goes into a frozen chunk)
SPEC_NO_DRAFT_MS = 480  # no local draft after this much silence: the cloud is asked without waiting for it
SPEC_LEAD_MS = 700      # the speculative cloud request goes this long before the turn would close
MIN_SPEECH_MS = 320     # less real speech than this = a cough, a knock: dropped
SHORT_SPEECH_MS = 180   # ... while the GUI expects a short answer ("sí", "no", "dale")
BARGE_MS = 420          # continuous speech needed to interrupt Artemis (no TTS flag)
TTS_BARGE_MS = 240      # while Artemis sounds: this long at p >= TTS_BARGE_P and above the residual
TTS_BARGE_P = 0.75
BARGE_WIN = -(-TTS_BARGE_MS // HOP_MS)  # 8 hops = 256 ms
TTS_LEARN_HOPS = 24     # her first ~0.8 s: learn the playback residual, no new utterance starts
PREROLL_HOPS = 12       # 384 ms kept from before the start (first syllable)
TAIL_HOPS = 6           # silence kept at the end for the decoder (~190 ms)
LONG_S = 15             # a split (at MAX_S) looks for a quiet spot after this
MAX_S = 30              # hard split, at the quietest ~200 ms after LONG_S
QUIET_WIN = 6           # hops in the split window
FIJA_MS = 2500          # a stretch this long that ended in a pause is decoded once: later drafts start after it
NOMBRE_S = 3.0          # idle: this much of what is said goes to the live dictation to see if it is for her
LEVELS = {"baja": (0.65, 0.40), "normal": (0.55, 0.35), "alta": (0.45, 0.28)}
TTS_TAIL_MS = 300      # after she stops sounding, her voice still counts as echo this long (room, buffers)
ECHO_FRAC = 0.5        # an utterance with at least this share of its voiced hops while she sounds = echo risk
CLOUD_MAX_S = 12       # longer turns Canary heard nothing in are never sent to the cloud (cost)
RESCUE_MIN_S = 0.5     # Canary sometimes returns "" on clear speech: one re-decode of turns this long or longer...
RESCUE_MAX_S = 12      # ... up to this long, with a gently brightened copy (measured on his 20/12 turns)
IDLE_SHORT = 4         # idle: phrases of up to this many words (or none) are confirmed with the cloud
UTT_DIR = str(rutas.cache("utterances"))
UTT_KEEP = 200         # every closed turn is kept (Ajustes → «Lo que oí»): the newest 200, at most UTT_MAX_BYTES
UTT_MAX_BYTES = 50 * 1024 * 1024

_out_lock = threading.Lock()


def _env_ms(name: str, default: int) -> int:
    try:
        return int(min(5000, max(300, int(os.environ.get(name) or default))))
    except ValueError:
        return default


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), "ear:", msg, file=sys.stderr, flush=True)


def out(obj: dict) -> None:
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    with _out_lock:
        sys.stdout.write(line)
        sys.stdout.flush()


class Vad:
    def __init__(self):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        opts.log_severity_level = 3
        self.s = ort.InferenceSession(VAD_PATH, opts, providers=["CPUExecutionProvider"])
        self.reset()

    def reset(self):
        self.state = np.zeros((2, 1, 128), np.float32)
        self.ctx = np.zeros((1, CTX), np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        x = np.concatenate((self.ctx, frame[None, :]), axis=1)
        prob, self.state = self.s.run(["output", "stateN"], {"input": x, "state": self.state,
                                                             "sr": np.array(RATE, np.int64)})
        self.ctx = frame[None, -CTX:]
        return float(prob.reshape(-1)[0])


def save_utterance(pcm: bytes, text: str, meta: dict | None = None) -> str:
    """Keep every closed turn (16 kHz mono wav + its text + what each transcriber heard, json): the newest
    UTT_KEEP, at most UTT_MAX_BYTES. Returns the file stem ("" if it could not be written)."""
    try:
        os.makedirs(UTT_DIR, exist_ok=True)
        now = time.time()
        name = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"
        k = 0
        while os.path.exists(os.path.join(UTT_DIR, name + ".wav")):  # two turns in the same millisecond
            k += 1
            name = name[:19] + f"{k}"
        path = os.path.join(UTT_DIR, name)
        with wave.open(path + ".wav", "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm)
        with open(path + ".txt", "w", encoding="utf-8") as f:
            f.write(text + "\n")
        if meta:
            with open(path + ".json", "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False)
        wavs = sorted((x for x in os.listdir(UTT_DIR) if x.endswith(".wav")), reverse=True)
        total, keep = 0, 0
        for x in wavs:
            try:
                total += os.path.getsize(os.path.join(UTT_DIR, x))
            except OSError:
                continue
            if keep >= UTT_KEEP or (total > UTT_MAX_BYTES and keep > 0):
                for ext in (".wav", ".txt", ".json"):
                    try:
                        os.remove(os.path.join(UTT_DIR, x[:-4] + ext))
                    except OSError:
                        pass
            else:
                keep += 1
        return name
    except OSError:
        return ""


def brighten(pcm: bytes, k: float = 0.7) -> bytes:
    """A first-difference pre-emphasis (y = x - k·x[-1]): Canary's empty answers on his muffled, echo-cancelled
    voice («Hola, Artemis, ¿por qué hay tanta latencia?» -> "") came back right with it (20/12)."""
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32)
    if len(x) < 2:
        return pcm
    y = np.concatenate((x[:1], x[1:] - k * x[:-1]))
    r = float(np.sqrt(np.mean(y * y))) or 1.0
    y *= min(4.0, float(np.sqrt(np.mean(x * x))) / r)  # same loudness as before
    return np.clip(y, -32768, 32767).astype(np.int16).tobytes()


class HighPass:
    """A first-order high-pass (100 Hz) over the whole stream, state kept between frames: removes rumble and
    the low hum the voice processor leaves («Mejora de voz» on Windows). ~4 ms of CPU per second of audio."""

    def __init__(self, fc: float = 100.0):
        self.a = float(np.exp(-2 * np.pi * fc / RATE))
        self.px = self.py = 0.0

    def __call__(self, raw: bytes) -> bytes:
        x = np.frombuffer(raw, np.int16).astype(np.float32).tolist()
        a, px, py = self.a, self.px, self.py
        out = [0.0] * len(x)
        for i, v in enumerate(x):
            py = a * (py + v - px)
            px = v
            out[i] = py
        self.px, self.py = px, py
        return np.clip(np.asarray(out, np.float32), -32768, 32767).astype(np.int16).tobytes()


class Monitor:
    """«Escucharme en tiempo real» on Windows: exactly what the ear gets, to the speakers (waveOut, ~60 ms), in
    its own thread so the ear's loop never waits for the sound card. Old audio is dropped, never queued up."""

    def __init__(self):
        import audio_win

        self.player = audio_win.Reproductor(RATE, os.environ.get("AURA_MONITOR_DEVICE", ""), ahead=3)
        self.q: queue.Queue = queue.Queue(maxsize=4)
        self.alive = True
        threading.Thread(target=self._run, daemon=True, name="ear-monitor").start()

    def put(self, raw: bytes) -> None:
        try:
            self.q.put_nowait(raw)
        except queue.Full:
            pass

    def _run(self) -> None:
        try:
            while self.alive:
                try:
                    raw = self.q.get(timeout=0.2)
                except queue.Empty:
                    continue
                if raw is None:
                    break
                self.player.write(raw)
        except OSError:
            pass
        finally:  # only this thread touches the device: no write can race the close
            try:
                self.player.close()
            except OSError:
                pass

    def close(self) -> None:
        self.alive = False
        try:
            self.q.put_nowait(None)
        except queue.Full:
            pass


def idle_short_check(local: str, n: int) -> bool:
    """Idle, a turn the cloud should confirm: at most n words (none included) and not already carrying her name
    (then Canary's text is enough). n = 0: never."""
    if n <= 0:
        return False
    return len(voice._words(local)) <= n and not voice.is_named(local) and voice.calls_her(local) < 0


def quietest_cut(rms: list[float], start: int) -> int:
    """Hop index in the middle of the quietest QUIET_WIN window at or after `start`."""
    if len(rms) - start < QUIET_WIN:
        return len(rms)
    a = np.asarray(rms[start:], np.float32)
    win = np.convolve(a, np.ones(QUIET_WIN, np.float32), "valid")
    return start + int(np.argmin(win)) + QUIET_WIN // 2


class _Future:
    def __init__(self):
        self.t0 = time.monotonic()
        self.done = threading.Event()
        self.text: str | None = None

    def wait(self, deadline_s: float) -> str | None:
        """The text if it came within deadline_s of the request (None: failed or late)."""
        self.done.wait(max(0.0, deadline_s - (time.monotonic() - self.t0)))
        return self.text if self.done.is_set() else None


class CloudSTT:
    """One utterance -> text with Gemini (far better than Canary on names, shouting and short replies),
    with this PC's names as a hint. Only utterances are sent, never a continuous stream (~100-170 tokens
    each). Persistent keep-alive HTTPS connections, one reconnect. AURA_STT=local turns it off."""

    MODEL = os.environ.get("AURA_STT_MODEL", "gemini-flash-lite-latest")
    HOST = "generativelanguage.googleapis.com"
    DEADLINE = 1.8  # seconds from the request: later than this, Canary's text is used
    # ...unless Canary has no words to give: then waiting is free and the turn would be lost (a busy PC:
    # 5 s of speech, Canary empty, Gemini answered after the 1.8 s and the phrase vanished).
    LATE = 8.0

    @classmethod
    def wait_for(cls, local: str | None) -> float:
        """How long to wait for Gemini's text, given what the local model heard."""
        return cls.DEADLINE if (local or "").strip() else cls.LATE

    def __init__(self, key: str, ctl: dict):
        self.key = key
        self.ctl = ctl
        self.on = bool(key) and os.environ.get("AURA_STT", "gemini") != "local"
        self.down_until = 0.0  # out of service until then: nobody waits for it
        self.down_why = ""
        self.fails = 0
        self.pool: list = []
        self.lock = threading.Lock()
        self.stats = {"calls": 0, "audio_s": 0.0, "est_tokens": 0, "tokens": 0, "skipped": 0}
        self.stats_at = 0.0

    @property
    def ok(self) -> bool:
        return self.on and time.monotonic() >= self.down_until

    DOWN = {"saldo": 60, "clave": 600, "cuota": 60, "red": 30}  # s until it is tried again (saldo: refused = free)

    def _down(self, why: str) -> None:
        """It cannot answer now (no credit, bad key, quota, network): the local model works alone and at once,
        instead of every sentence waiting 2-8 s for nothing (out of credit, 25 sentences in a row)."""
        first = why != self.down_why
        self.down_why, self.down_until = why, time.monotonic() + self.DOWN[why]
        if first:
            out({"cloud_down": why, **({"only": True} if self.ctl.get("cloud_only") else {})})

    def _status(self, status: int) -> None:
        if status == 200:
            self.fails = 0
            if self.down_why:
                self.down_why = ""
                out({"cloud_down": ""})
        elif status == 402:
            self._down("saldo")
        elif status in (401, 403):
            self._down("clave")
        elif status == 429:
            self._down("cuota")
        else:  # 0 = no answer at all
            self.fails += 1
            if self.fails >= 3:
                self._down("red")

    def report(self) -> None:
        with self.lock:
            st = dict(self.stats, audio_s=round(self.stats["audio_s"], 1))
            self.stats_at = time.monotonic()
        out({"cloud_stats": st})

    def submit(self, pcm: bytes) -> _Future:
        f = _Future()

        def run():
            try:
                f.text = self(pcm)
            finally:
                f.done.set()
        threading.Thread(target=run, daemon=True).start()
        return f

    def _conn(self):
        import http.client

        with self.lock:
            if self.pool:
                return self.pool.pop(), True
        return http.client.HTTPSConnection(self.HOST, timeout=6), False

    def __call__(self, pcm: bytes) -> str | None:
        import base64
        import io

        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm)
        vocab = (self.ctl.get("vocab") or "").strip()
        prompt = (f"Transcribe literalmente lo que dice la persona ({idioma.cloud_hint(idioma.configured())}). Devuelve "
                  "solo el texto, sin comillas ni comentarios. Si no hay voz humana clara, devuelve vacío." + (f" Nombres que puede decir: {vocab}. Nunca devuelvas un nombre de la "
                                       "lista si no se oye claramente." if vocab else ""))
        body = json.dumps({"contents": [{"parts": [
            {"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(buf.getvalue()).decode()}},
            {"text": prompt}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 200}})
        headers = {"x-goog-api-key": self.key, "Content-Type": "application/json"}
        secs = len(pcm) / 2 / RATE
        with self.lock:  # ~32 tokens per second of audio + the prompt
            self.stats["calls"] += 1
            self.stats["audio_s"] += secs
            self.stats["est_tokens"] += int(32 * secs + len(prompt) / 3.5)
        try:
            return self._post(body, headers)
        finally:
            self.report()

    def _post(self, body: str, headers: dict) -> str | None:
        import http.client

        for attempt in range(2):
            conn, reused = self._conn()
            try:
                conn.request("POST", f"/v1beta/models/{self.MODEL}:generateContent", body, headers)
                r = conn.getresponse()
                d = json.loads(r.read() or b"{}")
            except (OSError, ValueError, http.client.HTTPException):
                conn.close()  # a stale keep-alive connection: one reconnect
                if attempt or not reused:
                    self._status(0)
                    return None
                continue
            if r.will_close:
                conn.close()
            else:
                with self.lock:
                    if len(self.pool) < 2:
                        self.pool.append(conn)
                    else:
                        conn.close()
            self._status(r.status)
            if r.status != 200:
                return None
            u = d.get("usageMetadata") or {}
            with self.lock:
                self.stats["tokens"] += int(u.get("totalTokenCount") or 0)
            parts = ((d.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            text = " ".join(p.get("text", "") for p in parts).strip().strip('"').strip()
            return "" if text.lower().strip(".") in ("vacío", "vacio", "(vacío)", "[vacío]") else text
        return None

    def warm(self) -> None:
        def run():
            conn, _ = self._conn()
            try:
                conn.connect()
                with self.lock:
                    self.pool.append(conn)
            except OSError:
                conn.close()
        if self.on:
            threading.Thread(target=run, daemon=True).start()


def _record(source: str, server: str = "", diag: bool = False):
    """(the process that gives 16 kHz mono PCM, "") or (None, why). server: another sound server (remoto.py,
    Linux only). diag: its stderr is kept for capture_diag (Windows says there whether the echo canceller runs)."""
    if source.startswith("file:"):  # tests: a recording played in real time
        cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-re", "-i", source[5:], "-ar", str(RATE), "-ac", "1",
               "-f", "s16le", "-"]
    elif sys.platform == "win32":  # winmm through a small pipe that behaves like parec
        cmd = [sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "audio_win.py"),
               "captura", "--rate", str(RATE), "--device", source.removeprefix("eco:")]
        if source.startswith("eco:"):  # echo cancelled by WebRTC like Linux (aec_webrtc.py), or Windows' processor
            cmd += ["--eco", "--ns", os.environ.get("AURA_MIC_NS", "1"), "--agc", os.environ.get("AURA_MIC_AGC", "0"),
                    "--motor", os.environ.get("AURA_MIC_MOTOR", "windows"),
                    "--ref", os.environ.get("AURA_MIC_REF", "proceso"), "--pid", os.environ.get("AURA_REF_PID", "0"),
                    "--hpf", os.environ.get("AURA_MIC_WEBRTC_HPF", "1")]
    else:
        cmd = ["parec", f"--rate={RATE}", "--channels=1", "--format=s16le", "--latency-msec=30",
               "--client-name=Artemis (oído)"]
        if source:
            cmd.append(f"--device={source}")
        if server:  # if that mic goes away it must END: moved to the default source it would hear the PC itself
            cmd += [f"--server={server}", "--property=node.dont-reconnect=true"]
    try:
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE if diag else subprocess.DEVNULL), ""
    except OSError as exc:
        return None, str(exc)


class Lejos:
    """The microphone of whoever is connected from another computer (remoto.py), next to the one of the house. That one
    gives exact zeros while its owner has it closed: it is listened to from its first real sound until HOLD_S after the
    last one, and only one of the two mics reaches the ear at a time. Linux only for now (PipeWire/PulseAudio server of
    the remote session); on Windows a request is logged and ignored."""
    HOLD_S = 20.0
    CERO = 8  # int16: what counts as "nobody opened it" (codec noise around zero)

    def __init__(self, audio: queue.Queue, avisa=lambda _m: None):
        self.audio, self.avisa = audio, avisa
        self.rec = None
        self.last = -1e9

    def vivo(self) -> bool:
        return self.rec is not None and time.monotonic() - self.last < self.HOLD_S

    def usa(self, server: str) -> None:
        """Listen to that server's mic ("" = no more)."""
        old, self.rec = self.rec, None
        if old is not None:
            old.kill()
        if server and sys.platform == "win32" and not server.startswith("file:"):
            log("micrófono remoto: aún no disponible en Windows")
            return
        if server:
            rec, why = _record("crd_audio_input" if not server.startswith("file:") else server,
                               "" if server.startswith("file:") else server)
            if rec is None:
                log(f"micrófono remoto: {why}")
                return
            self.rec = rec
            threading.Thread(target=self._lee, args=(rec,), daemon=True, name="captura-remota").start()

    def _lee(self, rec) -> None:
        antes = False
        while True:
            raw = rec.stdout.read(HOP * 2)
            if len(raw) < HOP * 2 or self.rec is not rec:
                break
            if np.abs(np.frombuffer(raw, np.int16).astype(np.int32)).max() > self.CERO:
                self.last = time.monotonic()
            v = self.vivo()
            if v:
                self.audio.put(raw)
            if v != antes:
                antes = v
                self.avisa({"remoto": v})
        if self.rec is rec:
            self.rec = None
        rec.wait()
        if antes:
            self.avisa({"remoto": False})


def main() -> int:
    source = sys.argv[1] if len(sys.argv) > 1 else ""
    # The mic opens BEFORE the models load (3-12 s on a busy PC): what he says meanwhile is kept and heard right after.
    rec, why = _record(source, diag=True)
    if rec is None:
        out({"error": f"micrófono: {why}"})
        return 1
    audio: queue.Queue = queue.Queue()
    lejos = Lejos(audio, out)

    def capture():
        while True:
            raw = rec.stdout.read(HOP * 2)
            if not lejos.vivo() or len(raw) < HOP * 2:
                audio.put(raw)
            if len(raw) < HOP * 2:
                return

    threading.Thread(target=capture, daemon=True, name="captura").start()
    hpf = HighPass() if os.environ.get("AURA_MIC_HPF") == "1" else None
    chain = None  # Windows: DeepFilterNet3 + gate after the system's echo canceller (Linux: PipeWire does it)
    want_chain = os.environ.get("AURA_EAR_CADENA") or ("0" if source.startswith("file:") else
                                                         "1" if sys.platform == "win32" else "0")
    chain_cfg: dict = {}
    try:
        chain_cfg = json.loads(os.environ.get("AURA_MIC_CADENA") or "{}")  # the app's mic.* settings at start
    except ValueError:
        pass

    def dfn_wanted(cfg: dict) -> bool:
        v = cfg.get("mic.supresor")
        return bool(cfg.get("mic.ruido", True)) and float(85 if v is None else v) > 0

    def make_chain(cfg: dict):
        """DeepFilterNet3 + gate (supresor.Cadena). With the suppressor off, only the gate: no model, no delay."""
        try:
            import supresor
            c = supresor.Cadena(cfg, log=log, modelo=dfn_wanted(cfg))
            log(f"cadena del micrófono: {c.estado()}")
            return c
        except Exception as exc:  # noqa: BLE001
            log(f"cadena del micrófono no arrancó: {type(exc).__name__}: {exc}")
            out({"error": f"supresor: {type(exc).__name__}: {exc}"})
            return None

    if want_chain == "1":
        chain = make_chain(chain_cfg)
    aec = (("pedida a WebRTC (como en Linux)" if os.environ.get("AURA_MIC_MOTOR") == "webrtc" else
            "pedida al procesador de voz de Windows") if source.startswith("eco:") else
           "del sistema" if source else "NO")
    log(f"micrófono: {source or 'el de siempre'}; cancelación de eco {aec}; supresor de ruido "
        f"{os.environ.get('AURA_MIC_NS', '1') == '1'}; corte de graves {hpf is not None}")

    def capture_diag():
        """What the capture pipe says on stderr: whether Windows' echo canceller really runs (it falls back to
        the plain microphone when it cannot start, and that must be loud, never silent)."""
        for line in iter(rec.stderr.readline, b""):
            msg = line.decode("utf-8", "replace").strip()
            if not msg:
                continue
            log(msg)
            if "sin cancelación de eco" in msg:
                out({"aec": False, "error": msg})
            elif "cancelación de eco activa" in msg:
                out({"aec": True})

    threading.Thread(target=capture_diag, daemon=True, name="ear-capture-diag").start()

    try:
        import stt_models

        stt = stt_models.ear_model(os.environ.get("AURA_SPEECH_LANGUAGE") or idioma.main_language())
        cloud_only = stt is None  # no local model for his languages: every sentence goes to the cloud
        if not cloud_only:
            stt(b"\0" * 32000)
        vad = Vad()
    except Exception as exc:  # noqa: BLE001
        out({"error": f"{type(exc).__name__}: {exc}"})
        return 1

    ctl = {"pause": os.environ.get("AURA_EAR_ABIERTO") != "1", "end": False, "levels": LEVELS["normal"], "tts": False, "short_ok": False,
           "vocab": os.environ.get("AURA_STT_VOCAB", ""), "cloud": os.environ.get("AURA_STT_CLOUD", "conversation"),
           "engaged": False, "spectrum": False, "dictado": os.environ.get("AURA_DICTADO", "no"), "live_drafts": os.environ.get("AURA_EAR_LIVE", "1") != "0",
           "end_ms": _env_ms("AURA_EAR_END_MS", voice.END_MS), "think_ms": _env_ms("AURA_EAR_THINK_MS", voice.THINK_MS),
           "max_pause_ms": _env_ms("AURA_EAR_MAX_PAUSE_MS", voice.MAX_PAUSE_MS), "monitor": False,
           "idle_short": IDLE_SHORT, "supresor": None}

    def commands():
        for line in sys.stdin:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if not isinstance(m, dict):
                continue
            if "pause" in m:
                ctl["pause"] = bool(m["pause"])
            if isinstance(m.get("remoto"), str):
                lejos.usa(m["remoto"])
            if m.get("end"):
                ctl["end"] = True
            if m.get("sensitivity") in LEVELS:
                ctl["levels"] = LEVELS[m["sensitivity"]]
            if "tts" in m:
                ctl["tts"] = bool(m["tts"])
            if "short_ok" in m:
                ctl["short_ok"] = bool(m["short_ok"])
            if isinstance(m.get("vocab"), str):
                ctl["vocab"] = m["vocab"][:1500]
            if m.get("cloud") in ("conversation", "always", "off"):
                ctl["cloud"] = m["cloud"]
            if "engaged" in m:
                ctl["engaged"] = bool(m["engaged"])
            if "spectrum" in m:
                ctl["spectrum"] = bool(m["spectrum"])
            if m.get("dictado") in ("siempre", "conversacion", "no"):
                ctl["dictado"] = m["dictado"]
            if "live_drafts" in m:
                ctl["live_drafts"] = bool(m["live_drafts"])
            if isinstance(m.get("idle_short"), (int, float)) and not isinstance(m.get("idle_short"), bool):
                ctl["idle_short"] = max(0, min(20, int(m["idle_short"])))
            if isinstance(m.get("supresor"), dict):
                ctl["supresor"] = dict(m["supresor"])  # applied by the capture loop (one thread touches the chain)
            if "monitor" in m:
                ctl["monitor"] = bool(m["monitor"]) and sys.platform == "win32"
            for k in ("end_ms", "think_ms", "max_pause_ms"):
                if isinstance(m.get(k), (int, float)) and not isinstance(m.get(k), bool):
                    ctl[k] = int(min(5000, max(300, m[k])))
        rec.kill()
        lejos.usa("")

    threading.Thread(target=commands, daemon=True).start()

    jobs: queue.Queue = queue.Queue()  # Canary work, in order: finals, commits of a draft
    drafts: queue.Queue = queue.Queue()  # pause drafts, on their own thread: never behind a long final decode
    finals: queue.Queue = queue.Queue()  # texts waiting for Gemini, in the same order
    lock = threading.Lock()
    live = {"key": None}  # the (utterance, last voiced hop) a draft must match to be useful
    draft = {"key": None, "text": None, "budget": voice.END_MS, "why": "", "complete": False}
    ctl["cloud_only"] = cloud_only
    several = len(idioma.configured()) > 1  # Canary is told one language: the cloud hears the others
    cloud = CloudSTT(os.environ.get("GEMINI_API_KEY", ""), ctl)
    cloud.warm()
    dic = None  # the live dictation (dictado.py): his words as he says them, and the whole text when he stops
    dicho: dict = {}  # utterance id -> its words so far

    def enciende():
        nonlocal dic
        import dictado

        def se_oye(uid_, texto):
            dicho[uid_] = texto
            if texto and live["key"] is not None and live["key"][0] == uid_:
                out({"draft": texto, "complete": False, "wait_ms": 0, "ms": 0, "live": True})

        dic = dictado.Dictado(dictado.idiomas(idioma.main_language()), se_oye, log)
        dic.arranca()

    if ctl["dictado"] != "no":
        enciende()
    trozo = {"uid": 0, "bytes": 0, "text": ""}  # what the local model has decoded for good of the utterance in course
    gfuts: dict = {}  # draft key -> Gemini request sent when Canary's draft looked final (speculative)
    spec_uids: list = []  # utterances that already had their one speculative request
    draft_words: dict = {}  # utterance id -> words in its last draft

    def policy() -> str:
        """off: Canary only. always (cloud=always): Gemini for every utterance, as before 20/12. engaged: Artemis is
        in a conversation, waiting for an answer or working: Gemini only when Canary's text is not good enough
        (voice.local_ok). idle: open mic with nobody talking to her: Gemini only for what Canary already hears as
        addressed to her and is not sure of. Never for a turn that sounded while she was speaking (her echo).
        No local model for his language (cloud_only) or several languages (Canary is told one): engaged, and every
        utterance goes to the cloud (every_turn)."""
        if not cloud.ok or (ctl["cloud"] == "off" and not cloud_only):
            return "off"
        if ctl["cloud"] == "always":
            return "always"
        if cloud_only or several or ctl["engaged"] or ctl["short_ok"]:
            return "engaged"
        return "idle"

    def every_turn(mode: str) -> bool:
        """Every utterance of this mode goes to the cloud (not only those Canary is unsure of)."""
        return mode == "always" or (mode == "engaged" and (cloud_only or several))

    def drafter():
        while True:
            job = drafts.get()
            try:
                handle(*job)
            except Exception as exc:  # noqa: BLE001
                out({"error": f"draft: {type(exc).__name__}: {exc}"})

    haciendo = {"k": ""}

    def transcriber():
        while True:
            job = jobs.get()
            haciendo["k"] = job[0]
            try:
                handle(*job)
            finally:
                haciendo["k"] = ""
                jobs.task_done()

    def a_su_turno(fin: tuple):
        """The dictation's text needs no decoding: straight out, unless something said before is still being decoded."""
        if haciendo["k"] in ("final", "commit") or any(j[0] in ("final", "commit") for j in list(jobs.queue)):
            jobs.put(("dictado", None, None, 0, fin))
        else:
            finals.put(fin)

    def handle(kind, key, pcm, secs, extra):
        if kind == "dictado":
            finals.put(extra)
            return
        if kind == "save":  # a dropped turn that did sound like a voice: kept to be listened to and measured
            save_utterance(pcm, extra, {"text": "", "secs": round(secs, 2), "dropped": True})
            return
        if kind == "draft" and live["key"] != key and (live["key"] is None or live["key"][0] != key[0] or dicho.get(key[0])
                                                       or len(pcm) - (trozo["bytes"] if trozo["uid"] == key[0] else 0) < FIJA_MS * RATE // 500):
            return  # speech went on (or the turn closed): this draft is stale (a long stretch is worth keeping done)
        if kind == "commit":  # the turn closed on a draft: Canary's text is known already
            finals.put((pcm, secs, extra["local"], extra.get("gfut"), False, 0, extra["pol"]))
            return
        if cloud_only:
            if kind == "final":
                extra = extra or {}
                pol = extra.get("pol") or {}
                if pol.get("idle_ok", True):  # real speech, not a cough: only that is worth a call
                    finals.put((pcm, secs, None, extra.get("gfut"), bool(extra.get("part")), 0, pol))
                else:
                    out({"speech": False, "dropped": True, "empty": True})
            return
        t0 = time.monotonic()
        try:
            text = por_trozos(key[0] if kind == "draft" else (extra or {}).get("uid"), pcm, kind == "draft")
        except Exception as exc:  # noqa: BLE001
            if kind == "final":
                if (extra or {}).get("pol", {}).get("mode") in ("engaged", "always"):  # Gemini may give it
                    finals.put((pcm, secs, None, extra.get("gfut"), bool(extra.get("part")), 0, extra["pol"]))
                else:
                    out({"text": "", "final": True, "complete": False, "failed": True, "secs": round(secs, 2),
                         "error": f"{type(exc).__name__}: {exc}"})
            else:
                out({"error": f"draft: {type(exc).__name__}: {exc}"})
            return
        ms = int((time.monotonic() - t0) * 1000)
        if kind == "draft":
            # The last voiced stretch added no words (a hum, 'mmm' that Canary drops): still thinking.
            n = len(voice._words(text))
            prev = draft_words.get(key[0])
            draft_words[key[0]] = n
            if len(draft_words) > 8:
                draft_words.pop(next(iter(draft_words)))
            thinking = prev is not None and n <= prev
            budget, why = voice.turn_budget(text, ctl["short_ok"], thinking, ctl["end_ms"], ctl["think_ms"],
                                            ctl["max_pause_ms"])
            complete = voice.is_complete(text) and not thinking
            with lock:
                draft.update(key=key, text=text, budget=budget, why=why, complete=complete)
            if live["key"] == key:
                with lock:
                    livest["gen"] += 1  # a live draft decoded before this pause must not overwrite it
                out({"draft": dicho.get(key[0]) or text, "complete": complete, "wait_ms": budget, "ms": ms})
            return
        extra = extra or {}
        finals.put((pcm, secs, text, extra.get("gfut"), bool(extra.get("part")), ms, extra.get("pol") or {}))

    def finalizer():
        """Canary's text when it is good (voice.local_ok: no cloud, no wait); else Gemini's if it arrives within
        CloudSTT.DEADLINE of its request; else Canary's. An empty Canary text is re-decoded once (brighten)."""
        while True:
            pcm, secs, local, gfut, part, ms, pol = finals.get()
            try:
                df = pol.get("dicta")
                txt = df.wait(0.6) if df is not None else ""
                if txt:
                    txt = txt[:1].upper() + txt[1:]
                    out({"text": txt, "secs": round(secs, 2), "final": True, "complete": not part and not voice.is_filler_end(txt), "ms": 0, "stt": "dictado",
                         "local": local, "wait_ms": int((time.monotonic() - df.t0) * 1000), "mode": pol.get("mode", "off"),
                         "db": pol.get("db"), "echo": bool(pol.get("echo")), **({"part": True} if part else {})})
                    save_utterance(pcm, f"{txt}\n# canary: {local or ''}")
                    continue
                mode = pol.get("mode", "off")
                echo = bool(pol.get("echo"))
                rescued = False
                if local is not None and not local.strip() and RESCUE_MIN_S <= secs <= RESCUE_MAX_S \
                        and pol.get("idle_ok"):
                    t1 = time.monotonic()
                    try:
                        again = stt(brighten(pcm))
                    except Exception:  # noqa: BLE001
                        again = ""
                    ms += int((time.monotonic() - t1) * 1000)
                    if again.strip():
                        local, rescued = again, True
                good = voice.local_ok(local or "")
                if every_turn(mode):  # cloud=always, no local model, or several languages
                    want = True
                elif mode == "off" or good or (echo and not (pol.get("barge") and not (local or "").strip())):
                    # A good local text needs no cloud. Her own voice never goes to it: only a turn over her voice
                    # that was clearly louder than her (a barge-in) and that Canary could not read at all.
                    want = False
                elif mode == "engaged":
                    want = secs <= CLOUD_MAX_S and (bool((local or "").strip()) or bool(pol.get("idle_ok")))
                else:  # idle
                    want = bool(pol.get("idle_ok")) and voice.for_aura(local or "", ctl["vocab"])
                if mode == "idle" and not want and not echo and pol.get("idle_ok") and secs <= CLOUD_MAX_S \
                        and idle_short_check(local or "", ctl["idle_short"]):
                    # nobody talking with her and a SHORT phrase (or no words at all): the cloud confirms it, even
                    # when Canary's text looks finished: «Hola, o.» / «Oh, ¿ah, o?» were «Hola, Artemis» (20/12)
                    want = True
                if want and echo and secs > CLOUD_MAX_S:
                    want = False
                if gfut is not None and not want and not every_turn(mode):
                    gfut = None  # a speculative request is not waited for when Canary's text is good
                if gfut is None and want:
                    gfut = cloud.submit(pcm)
                elif gfut is None and mode != "off":
                    with cloud.lock:
                        cloud.stats["skipped"] += 1
                    cloud.report()
                g = gfut.wait(cloud.wait_for(local)) if gfut is not None else None
                if g is not None and not cloud_only and voice.is_stt_hallucination(g, local or "", ctl["vocab"]):
                    # Canary heard nothing and Gemini answered a name / a file / one stray word: invented.
                    out({"error": f"stt: descarto texto inventado por Gemini (Canary no oyó nada): {g!r}"})
                    hall, g = g, ""
                elif g is not None and voice.cloud_dropped_words(g, local or ""):
                    out({"error": f"stt: la nube devolvió {g!r} para una frase que el modelo local oyó entera: uso la local"})
                    hall, g = g, None
                else:
                    hall = None
                if g is not None:
                    text, src = g, "gemini"
                elif local is not None:
                    text, src = local, "local"
                else:
                    why = (f"no puedo transcribir {idioma.name(idioma.main_language())}: la nube no responde y no hay "
                           "modelo local para ese idioma" if cloud_only else
                           "sin texto (Canary falló y Gemini no respondió)")
                    out({"text": "", "final": True, "complete": False, "failed": True, "secs": round(secs, 2),
                         "error": why, "local": ""})
                    continue
                ev = {"text": text, "secs": round(secs, 2), "final": True,
                      "complete": (not part) and voice.is_complete(text), "ms": ms, "stt": src,
                      "local": None if cloud_only else local or "",  # None: there is no local model
                      "echo": echo, "db": pol.get("db"), "mode": mode}
                if gfut is not None:
                    ev["wait_ms"] = int((time.monotonic() - gfut.t0) * 1000)
                if part:
                    ev["part"] = True
                if not text.strip():
                    ev["empty"] = True
                if hall:
                    ev["hallucination"] = hall
                if rescued:
                    ev["rescued"] = True
                ev["wav"] = save_utterance(pcm, text if src == "local" else f"{text}\n# canary: {local or ''}", {
                    "text": text, "stt": src, "local": local or "", "cloud": g, "secs": round(secs, 2),
                    "db": pol.get("db"), "echo": echo, "echo_frac": pol.get("echo_frac"), "mode": mode,
                    "rescued": rescued, "hallucination": hall})
                out(ev)
            finally:
                finals.task_done()

    def por_trozos(uid_, pcm: bytes, pausa: bool) -> str:
        """Linky's way (dictation.ts, Segmenter): each stretch between pauses is decoded once and joined. Decoding the
        whole sentence again at every pause took 4-6 s for 20 s of talking on a busy PC, with nothing on screen."""
        from dictado import junta
        ya, hecho = (trozo["text"], trozo["bytes"]) if uid_ and trozo["uid"] == uid_ and trozo["bytes"] < len(pcm) else ("", 0)
        text = junta(ya, stt_long(pcm[hecho:]))
        if pausa and uid_ and len(pcm) - hecho >= FIJA_MS * RATE // 500:
            trozo.update(uid=uid_, bytes=len(pcm) - 4 * HOP * 2, text=text)  # the last 128 ms may already be the next word
        return text

    def stt_pieces(pcm: bytes) -> str:
        """The model gave NOTHING. It does that with audio that does have words, above all several sentences with
        pauses (9.4 s of clear orders came back empty and he was «ignored»): once more in pieces of
        ~3 s cut at quiet spots, each brought to a normal level with a little silence around it."""
        pad = np.zeros(RATE // 5, np.float32)
        x = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32)
        hops = len(x) // HOP
        rms = np.sqrt(np.mean(x[: hops * HOP].reshape(hops, HOP) ** 2, axis=1))
        parts, a, step = [], 0, 3 * RATE // HOP
        while a < hops:
            cut = hops if hops - a <= step * 3 // 2 else quietest_cut(rms[: a + step].tolist(), a + step // 2)
            seg, loud = x[a * HOP: cut * HOP], float(np.percentile(rms[a:cut], 90))
            if loud > 60 and len(seg) >= RATE // 3:  # below that there is no voice in it
                seg = np.concatenate([pad, seg * min(8.0, 3000 / loud), pad])
                parts.append(stt(np.clip(seg, -32767, 32767).astype(np.int16).tobytes()))
            a = max(cut, a + 1)
        return " ".join(p for p in parts if p.strip()).strip()

    def stt_long(pcm: bytes) -> str:
        """Canary on the whole utterance; past CHUNK_S in pieces cut at quiet spots (never inside a word
        if there is any pause), because the model sometimes gives nothing for long inputs."""
        n = len(pcm) // 2
        if n <= CHUNK_S * RATE:
            text = stt(pcm)
            return text if text.strip() or n < RATE // 3 else stt_pieces(pcm)
        x = np.frombuffer(pcm[: n * 2], np.int16).astype(np.float32)
        hops = len(x) // HOP
        rms = np.sqrt(np.mean(x[: hops * HOP].reshape(hops, HOP) ** 2, axis=1)).tolist()
        parts, a = [], 0
        while (hops - a) * HOP > CHUNK_S * RATE:
            lo, hi = a + CHUNK_MIN_S * RATE // HOP, a + CHUNK_S * RATE // HOP
            cut = quietest_cut(rms[:hi], lo)
            parts.append(stt(pcm[a * HOP * 2: cut * HOP * 2]))
            a = cut
        parts.append(stt(pcm[a * HOP * 2:]))
        return " ".join(p for p in parts if p).strip()

    # Live drafts while he talks: own thread and ONE slot (a draft is skipped while the last one decodes),
    # so they never delay a final text. Each decodes <= LIVE_CHUNK_MS of audio: the part not frozen yet
    # (tail), or a chunk up to a quiet spot that is then frozen (decoded once). Local Canary only.
    livest = {"uid": 0, "frozen": 0, "text": "", "next": 0, "busy": False, "gen": 0}
    live_q: queue.Queue = queue.Queue(maxsize=1)

    def live_worker():
        while True:
            uid_, gen_, kind_, pcm, cut = live_q.get()
            t0 = time.monotonic()
            try:
                text = stt(pcm)
            except Exception:  # noqa: BLE001  (only a preview: the final text decodes everything again)
                text = ""
            ms = int((time.monotonic() - t0) * 1000)
            with lock:
                livest["busy"] = False
                livest["every"] = max(LIVE_EVERY_MS, 4 * ms)  # a preview never takes the CPU the real text needs
                if livest["uid"] != uid_:
                    continue
                if kind_ == "chunk":
                    livest["text"] = (livest["text"] + " " + text).strip()
                    livest["frozen"] = cut
                    shown = livest["text"]
                else:
                    shown = (livest["text"] + " " + text).strip()
                fresh = livest["gen"] == gen_ and live["key"] is not None and live["key"][0] == uid_
            if shown and fresh:
                out({"draft": shown, "complete": False, "wait_ms": 0, "ms": ms, "live": True})

    threading.Thread(target=live_worker, daemon=True).start()
    threading.Thread(target=finalizer, daemon=True).start()
    threading.Thread(target=transcriber, daemon=True).start()
    threading.Thread(target=drafter, daemon=True).start()
    out({"ready": True, "source": source or "default"})

    pre: list[bytes] = []
    utt: list[bytes] = []
    rms_hist: list[float] = []
    in_speech = False
    run_on = run_off = 0
    speech_hops = 0
    cont_hops = 0    # continuous speech in a row (for barge-in)
    win: list[tuple[float, float]] = []  # last hops (p, rms): barge-in and residual gate while Artemis sounds
    barged = False
    level_tick = 0
    uid = 0
    last_voiced = 0  # len(utt) at the last hop with p >= off
    draft_sent = None
    floor = 0.002    # background level (EMA of non-speech hops)
    resid = 0.002    # same, measured while Artemis sounds: what is left of her voice after echo cancel
    was_tts = False
    tts_hops = 0
    tail_until = 0.0  # her voice counts as still sounding until then (TTS_TAIL_MS after she stops)
    p_sum, p_n = 0.0, 1
    voiced_n = echo_n = 0  # this utterance's voiced hops, and those while she sounded
    barge_tts = False  # this utterance barged in over her voice (strong: louder than her residual)
    e_sum, e_n = 0.0, 0  # its speech energy (hops with p >= 0.5): its level in dBFS
    spec = None  # voice.Spectrum, made when the GUI first asks for bands
    mon = None  # Monitor while «Escucharme en tiempo real» is on (Windows)

    def utt_pol(mode: str, secs_: float) -> dict:
        """What the finalizer needs to decide about the cloud, and what the GUI needs to judge the turn."""
        frac = echo_n / max(1, voiced_n)
        db = round(10 * float(np.log10(max(e_sum / max(1, e_n), 1e-10))), 1) if e_n else None
        return {"mode": mode, "idle_ok": secs_ >= 0.35 and p_sum / max(1, p_n) >= 0.5,
                "echo": frac >= ECHO_FRAC, "echo_frac": round(frac, 2), "db": db, "barge": barge_tts}

    rescues: list[float] = []

    def rescue_ok() -> bool:
        """Idle and the local model has no words for a real voice: the cloud listens too, at most 6 times a minute
        (a TV on all evening must not become a bill)."""
        now = time.monotonic()
        rescues[:] = [t for t in rescues if now - t < 60]
        if len(rescues) >= 6:
            return False
        rescues.append(now)
        return True

    juicio: dict = {}  # the utterance being judged (idle) -> is it for her? None while it is not known
    dicta = 0        # the utterance the live dictation is hearing (0: none)

    def para_ella() -> bool:
        return ctl["dictado"] == "siempre" or ctl["engaged"] or ctl["short_ok"]

    def dicta_ya():
        """The live dictation hears this utterance from its first syllable."""
        nonlocal dicta
        if dic is None and ctl["dictado"] != "no":  # turned on in Settings
            enciende()
        if dic is not None and dic.ok and ctl["dictado"] != "no" and not lejos.vivo():
            dicta = uid
            dic.empieza(uid)
            for k in range(0, len(utt), 3):
                dic.oye(uid, b"".join(utt[k: k + 3]))

    def suelta():
        nonlocal dicta
        if dicta:
            dic.tira(dicta)
        dicta = 0

    def reset_turn():
        nonlocal in_speech, run_on, pre, utt, rms_hist, draft_sent
        suelta()
        dicho.clear()
        in_speech, run_on = False, 0
        pre, utt, rms_hist = [], [], []
        draft_sent = None
        live["key"] = None

    while True:
        raw = audio.get()
        if len(raw) < HOP * 2:  # the source ended (a test file): let pending texts come out first
            deadline = time.monotonic() + 15
            while (jobs.unfinished_tasks or finals.unfinished_tasks) and time.monotonic() < deadline:
                time.sleep(0.05)
            return 0
        if hpf is not None:
            raw = hpf(raw)
        if chain is not None:
            new, ctl["supresor"] = ctl["supresor"], None
            if new is not None:
                if dfn_wanted(new) != (chain.df is not None):  # the suppressor switched on/off: rebuilt (one jump)
                    chain = make_chain(new) or chain
                else:
                    chain.set(new)
                    log(f"cadena del micrófono: {chain.estado()}")
            raw = chain.process(raw)
        if ctl["monitor"]:  # his live test: what the ear gets, to the speakers (the GUI pauses the ear too)
            if mon is None:
                try:
                    mon = Monitor()
                except Exception as exc:  # noqa: BLE001
                    out({"error": f"escucharme: {type(exc).__name__}: {exc}"})
                    ctl["monitor"] = False
            if mon is not None:
                mon.put(raw)
        elif mon is not None:
            mon.close()
            mon = None
        if ctl["pause"]:
            if in_speech:
                out({"speech": False, "dropped": True})
            reset_turn()
            cont_hops = 0
            win = []
            ctl["end"] = False
            continue
        frame = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
        p = vad(frame)
        rms = float(np.sqrt(np.mean(frame * frame)))
        p_raw = p
        on, off = ctl["levels"]
        now_m = time.monotonic()
        if ctl["tts"]:
            tail_until = now_m + TTS_TAIL_MS / 1000
        tts = ctl["tts"] or now_m < tail_until  # her voice (or its tail) may be in the mic
        if tts and not was_tts:
            resid, tts_hops = max(resid, floor), 0
        was_tts = tts
        if p < off:
            floor = 0.95 * floor + 0.05 * rms
        win.append((p, rms))
        del win[:-BARGE_WIN]
        if tts:
            # What is left of Artemis's voice after echo cancel (an upper envelope: Silero may call it
            # speech). Learnt fast in her first ~0.8 s (no utterance starts then); afterwards it follows
            # levels up to 2.5x itself and decays slowly, and is frozen while the last 128 ms are clearly
            # louder (the user). Below 1.5x it nothing counts as speech.
            tts_hops += 1
            near = sum(r for _, r in win[-4:]) / len(win[-4:])
            if tts_hops <= TTS_LEARN_HOPS:
                resid += (0.3 if rms > resid else 0.02) * (rms - resid)
            elif near <= 1.8 * resid:
                if rms <= resid:
                    resid += 0.02 * (rms - resid)
                elif rms < 2.5 * resid:
                    resid += 0.1 * (rms - resid)
            if near <= max(1.5 * resid, resid + 0.0015) or (tts_hops <= TTS_LEARN_HOPS and not in_speech):
                p = 0.0
            # Barge-in while she sounds: 240 ms of strong speech, clearly louder than her residual.
            loud = sum(r for _, r in win) / len(win) > max(2.0 * resid, resid + 0.003, 0.004)
            strong = len(win) == BARGE_WIN and sum(pp >= TTS_BARGE_P for pp, _ in win) >= BARGE_WIN - 1 and loud
        else:
            strong = False
        level_tick += 1
        if cloud.ok and time.monotonic() - cloud.stats_at > 60:
            cloud.report()
        if ctl["spectrum"] and level_tick % 2 == 0:
            if spec is None:
                spec = voice.Spectrum(RATE, HOP)
            out({"level": round(min(1.0, rms * 12), 3), "p": round(p_raw, 2), "bands": spec(frame)})
        elif not ctl["spectrum"] and level_tick % 3 == 0:
            out({"level": round(min(1.0, rms * 12), 3), "p": round(p_raw, 2)})
        if not in_speech:
            ctl["end"] = False  # an "end" meant for an utterance that is already over must not kill the next
            pre.append(raw)
            pre = pre[-PREROLL_HOPS:]
            run_on = run_on + 1 if p >= on else 0
            if run_on >= START_HOPS:
                in_speech, utt = True, list(pre)
                rms_hist = [rms] * len(utt)
                speech_hops, cont_hops, run_off, barged = run_on, run_on, 0, False
                p_sum, p_n = p_raw * run_on, run_on
                voiced_n, echo_n = run_on, run_on if tts else 0
                barge_tts = False
                e_sum, e_n = rms * rms * run_on, run_on
                uid += 1
                last_voiced = len(utt)
                live["key"] = (uid, last_voiced)
                with lock:
                    livest.update(uid=uid, frozen=0, text="", next=len(utt) + LIVE_EVERY_MS // HOP_MS)
                out({"speech": True})
                dicta_ya()
            continue
        utt.append(raw)
        rms_hist.append(rms)
        if p_raw >= off or run_off == 0:  # mean speech probability while talking (not the closing silence)
            p_sum, p_n = p_sum + p_raw, p_n + 1
        if p_raw >= off:
            voiced_n += 1
            echo_n += 1 if tts else 0
        if p_raw >= 0.5:
            e_sum, e_n = e_sum + rms * rms, e_n + 1
        if p >= off:
            run_off = 0
            last_voiced = len(utt)
            live["key"] = (uid, last_voiced)
        if p >= on:
            speech_hops += 1
            cont_hops += 1
        elif p < off:
            run_off += 1
            cont_hops = 0
        else:
            cont_hops = max(0, cont_hops - 1)
        if not barged and (strong if tts else cont_hops * HOP_MS >= BARGE_MS):
            barged = True
            barge_tts = tts  # he spoke over her, clearly louder than her residual
            out({"barge": True, "tts": tts})

        secs = len(utt) * HOP / RATE
        if dicta:
            dic.oye(dicta, raw, p >= off)
            if secs > NOMBRE_S and dicho.get(dicta) and dicta not in juicio:
                juicio.clear()
                juicio[dicta] = True if para_ella() else None
                if juicio[dicta] is None:  # judging it may take a moment: not here, where he is being heard
                    threading.Thread(target=lambda u, t: juicio.__setitem__(u, voice.for_aura(t, ctl["vocab"])),
                                     args=(dicta, dicho[dicta]), daemon=True).start()
            if juicio.get(dicta) is False and not para_ella():
                suelta()  # people talking among themselves: not one word more of it leaves this PC
                dicho.clear()
        vivo = dicho.get(dicta, "") if dicta else ""
        min_ms = SHORT_SPEECH_MS if ctl["short_ok"] else MIN_SPEECH_MS
        key = (uid, last_voiced)
        # Live draft while he talks (not in a pause: the pause draft below covers that).
        if ctl["live_drafts"] and not cloud_only and not vivo and run_off == 0 and len(utt) >= livest["next"] and not livest["busy"]:
            with lock:
                frozen = min(livest["frozen"], len(utt))
                if (len(utt) - frozen) * HOP_MS > LIVE_CHUNK_MS:
                    lo = frozen + (LIVE_CHUNK_MS // 2) // HOP_MS
                    cut = quietest_cut(rms_hist[: len(utt) - LIVE_KEEP_MS // HOP_MS], lo)
                    job = (uid, livest["gen"], "chunk", b"".join(utt[frozen:cut]), cut)
                else:
                    job = (uid, livest["gen"], "tail", b"".join(utt[frozen:]), None)
                livest["busy"] = True
                livest["next"] = len(utt) + livest.get("every", LIVE_EVERY_MS) // HOP_MS
            live_q.put(job)
        # Speculative draft during the pause.
        if run_off * HOP_MS >= DRAFT_MS and draft_sent != key and speech_hops * HOP_MS >= min_ms:
            draft_sent = key
            pcm = b"".join(utt)
            drafts.put(("draft", key, pcm, len(pcm) / 2 / RATE, None))
        with lock:
            d = dict(draft) if draft["key"] == key else None
        g = gfuts.get(key)
        if d:
            budget, why = d["budget"], d["why"]
        elif vivo:  # the dictation is ahead of the local model
            budget, why = voice.turn_budget(vivo, ctl["short_ok"], False, ctl["end_ms"], ctl["think_ms"], ctl["max_pause_ms"])
            why += ", dictado"
        elif g is not None and g.done.is_set() and (g.text or "").strip():  # the cloud was faster than the local model
            budget, why = voice.turn_budget(g.text, ctl["short_ok"], False, ctl["end_ms"], ctl["think_ms"],
                                            ctl["max_pause_ms"])
            why += ", texto de la nube"
        else:  # its draft is not back yet
            budget, why = min(ctl["think_ms"], ctl["max_pause_ms"]), "sin borrador aún"
        # One speculative cloud request per utterance, just before a finished-looking turn closes (if the
        # user goes on after it, that thought costs a 2nd call: rare this late in the pause).
        # Only when every utterance goes to the cloud anyway (every_turn): in a conversation the cloud is asked only
        # when Canary's text is not good enough (cost first). The local draft is late on a busy PC (0.7-1.3 s): then
        # the request does not wait for it, and the cloud's text closes the turn («sin borrador aún» made him wait
        # the full 2 s, 273 times).
        if not vivo and key not in gfuts and spec_uids.count(uid) < 2 and every_turn(policy()) and speech_hops * HOP_MS >= min_ms \
                and ((d and d["complete"] and run_off * HOP_MS >= max(DRAFT_MS, budget - SPEC_LEAD_MS))
                     or (d is None and run_off * HOP_MS >= SPEC_NO_DRAFT_MS)):
            spec_uids.append(uid)
            del spec_uids[:-16]
            gfuts.clear()
            gfuts[key] = cloud.submit(b"".join(utt[: max(1, len(utt) - max(0, run_off - TAIL_HOPS))]))

        if secs >= (4 * MAX_S if vivo else MAX_S):
            # Too long without a pause: split at the quietest spot after LONG_S, keep listening.
            cut = quietest_cut(rms_hist, int(LONG_S * RATE / HOP))
            cut = max(1, min(cut, len(utt) - 1))
            pcm = b"".join(utt[:cut])
            out({"transcribing": True})
            pol = utt_pol(policy(), len(pcm) / 2 / RATE)
            if vivo:
                pol["dicta"], dicta, cut = dic.fin(dicta), 0, len(utt)
                a_su_turno((b"".join(utt), secs, None if cloud_only else "", None, True, 0, pol))
            else:
                jobs.put(("final", None, pcm, len(pcm) / 2 / RATE, {"part": True, "pol": pol, "uid": uid}))
                suelta()
            utt, rms_hist = utt[cut:], rms_hist[cut:]
            uid += 1
            with lock:
                livest.update(uid=uid, frozen=0, text="", next=len(utt) + LIVE_EVERY_MS // HOP_MS)
            last_voiced = max(0, last_voiced - cut)
            speech_hops = min(speech_hops, len(utt))
            live["key"] = (uid, last_voiced)
            dicta_ya()
            continue

        if run_off * HOP_MS >= budget or ctl["end"]:
            log(f"turno cerrado: {run_off * HOP_MS} ms de silencio, presupuesto {budget} ms "
                f"({'fin pedido por la GUI' if ctl['end'] else why}), {secs:.1f} s, borrador "
                f"{(d or {}).get('text')!r}")
            ctl["end"] = False
            vad.reset()
            if speech_hops * HOP_MS < min_ms:
                out({"speech": False, "dropped": True})
                reset_turn()
                continue
            keep = utt[: max(1, len(utt) - max(0, run_off - TAIL_HOPS))]
            pcm = b"".join(keep)
            secs = round(len(pcm) / 2 / RATE, 2)
            gfut = gfuts.pop(key, None)
            gfuts.clear()
            mode = policy()
            # Idle: only real speech (>= 0.35 s, mean Silero p >= 0.5) may go to the cloud, and only if
            # Canary hears it as addressed to Artemis (decided in the finalizer). Echo: never.
            pol = utt_pol(mode, secs)
            if vivo:  # the dictation heard it: its text, in its place in the queue, and no decoding or cloud call
                pol["dicta"], dicta = dic.fin(dicta), 0
                out({"speech": False})
                out({"transcribing": True})
                a_su_turno((pcm, secs, d["text"] if d is not None else None if cloud_only else "", gfut, False, 0, pol))
            elif d is not None and d["text"] is not None and not d["text"].strip() \
                    and (not pol["idle_ok"] or (mode == "idle" and not rescue_ok())):
                # Canary found no words in it and it hardly sounds like speech (a cough, a laugh, a door), or idle with
                # the rescue budget spent (a TV on all evening must not become a bill). When it did sound like a voice
                # («voz»: seconds of it) the GUI may say that it did not understand: never a silent nothing.
                out({"speech": False, "dropped": True, "empty": True,
                     "voz": round(speech_hops * HOP_MS / 1000, 1) if pol["idle_ok"] else 0})
                if pol["idle_ok"]:
                    jobs.put(("save", None, pcm, secs, f"# sin palabras ({secs:.1f} s, solo local, en reposo)"))
            elif d is not None and d["text"] is not None:
                out({"speech": False})
                out({"transcribing": True})
                # Canary's draft is its final text (no second decode); the finalizer decides about the cloud
                jobs.put(("commit", key, pcm, secs, {"local": d["text"], "gfut": gfut, "pol": pol}))
            else:
                out({"speech": False})
                out({"transcribing": True})
                jobs.put(("final", None, pcm, secs, {"gfut": gfut, "pol": pol, "uid": uid}))
            reset_turn()


if __name__ == "__main__":
    sys.exit(main())
