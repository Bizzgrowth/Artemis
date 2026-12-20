"""Aura's ear: microphone -> voice activity (Silero VAD) -> Spanish text (Canary).

Run by the GUI with the venv's Python: `ear_worker.py [pulse source | file:/path.wav]`.
- Captures with parec from the given source (the GUI passes the PipeWire
  echo-cancel source: WebRTC noise suppression + Aura's own voice removed).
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
- Barge-in: 420 ms of continuous speech; while Aura is talking ({"tts": true}) it
  needs p >= 0.75 for 240 ms and a level clearly above the playback residual.
- Text: Canary always; Gemini (CloudSTT, AURA_STT_MODEL, default gemini-flash-lite-latest) is used when
  its text arrives within 1.8 s of the request. Cost gate (stdin "cloud", default "conversation"):
    engaged (GUI says {"engaged": true}, or short_ok, or cloud=always): every utterance goes to Gemini,
      at most one speculative request (sent 0.4 s before a finished-looking turn closes) + one final;
    idle (open mic, nobody talking with Aura): Gemini only if the audio is >= 0.35 s with mean Silero
      p >= 0.5 AND Canary's text looks addressed to her (voice.for_aura: name, an order, a vocab name);
      noise or empty Canary text never goes to the cloud;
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
  {"transcribing": true}                           a final text is coming (exactly one "text" follows)
  {"text": str, "secs": float, "final": true, "complete": bool, "stt": "gemini"|"local", "local": str,
   "ms": int, "wait_ms"?: int, "draft"?: true, "part"?: true, "empty"?: true}
      complete: a finished sentence (the GUI can act at once); part: a >30 s monologue was split here
      (more follows); local: Canary's text; empty: no words (noise) -> treat as rejected, unduck;
      hallucination: what Gemini invented (Canary heard nothing; a vocab/file name or one stray word)
  {"text": "", "final": true, "complete": false, "failed": true, "error": str}   no decoder gave a text
  {"cloud_stats": {"calls": n, "audio_s": s, "est_tokens": n, "tokens": n, "skipped": n}}
      on every cloud call / skipped idle utterance and every 60 s (tokens: as reported by the API)
  {"error": str}
stdin, one JSON per line (keys can be combined):
  {"pause": bool} | {"end": true} | {"sensitivity": "normal"|"alta"|"baja"}
  | {"tts": bool}       Aura is sounding: stricter barge-in, her playback residual is not speech
  | {"short_ok": bool}  a confirmation/conversation is open: "sí"/"no" (180 ms of speech) count
  | {"vocab": str}      comma-separated names on this PC (apps, people, projects): a hint for Gemini
  | {"cloud": "conversation"|"always"|"off"}   cloud transcription policy (see above)
  | {"engaged": bool}   Aura is in a conversation / waiting for an answer / working on a task
  | {"spectrum": bool}  add "bands" to level events, ~15/s (default off: costs nothing then)
  | {"end_ms": n, "think_ms": n, "max_pause_ms": n}   end-of-turn silences (settings ear.*), 300..5000
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rutas  # noqa: E402
import voice  # noqa: E402  (stdlib only: end-of-turn rules)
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
SPEC_LEAD_MS = 700      # the speculative cloud request goes this long before the turn would close
MIN_SPEECH_MS = 320     # less real speech than this = a cough, a knock: dropped
SHORT_SPEECH_MS = 180   # ... while the GUI expects a short answer ("sí", "no", "dale")
BARGE_MS = 420          # continuous speech needed to interrupt Aura (no TTS flag)
TTS_BARGE_MS = 240      # while Aura sounds: this long at p >= TTS_BARGE_P and above the residual
TTS_BARGE_P = 0.75
BARGE_WIN = -(-TTS_BARGE_MS // HOP_MS)  # 8 hops = 256 ms
TTS_LEARN_HOPS = 24     # her first ~0.8 s: learn the playback residual, no new utterance starts
PREROLL_HOPS = 12       # 384 ms kept from before the start (first syllable)
TAIL_HOPS = 6           # silence kept at the end for the decoder (~190 ms)
LONG_S = 15             # a split (at MAX_S) looks for a quiet spot after this
MAX_S = 30              # hard split, at the quietest ~200 ms after LONG_S
QUIET_WIN = 6           # hops in the split window
LEVELS = {"baja": (0.65, 0.40), "normal": (0.55, 0.35), "alta": (0.45, 0.28)}
UTT_DIR = str(rutas.cache("utterances"))
UTT_KEEP = 30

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


def save_utterance(pcm: bytes, text: str) -> None:
    """Keep the last UTT_KEEP utterances (16 kHz mono wav + its text) for real A/B tests."""
    try:
        os.makedirs(UTT_DIR, exist_ok=True)
        now = time.time()
        name = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1000) % 1000:03d}"
        path = os.path.join(UTT_DIR, name)
        with wave.open(path + ".wav", "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm)
        with open(path + ".txt", "w", encoding="utf-8") as f:
            f.write(text + "\n")
        wavs = sorted(x for x in os.listdir(UTT_DIR) if x.endswith(".wav"))
        for old in wavs[:-UTT_KEEP]:
            for ext in (".wav", ".txt"):
                try:
                    os.remove(os.path.join(UTT_DIR, old[:-4] + ext))
                except OSError:
                    pass
    except OSError:
        pass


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

    def __init__(self, key: str, ctl: dict):
        self.key = key
        self.ctl = ctl
        self.ok = bool(key) and os.environ.get("AURA_STT", "gemini") != "local"
        self.pool: list = []
        self.lock = threading.Lock()
        self.stats = {"calls": 0, "audio_s": 0.0, "est_tokens": 0, "tokens": 0, "skipped": 0}
        self.stats_at = 0.0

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
        import http.client
        import io

        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm)
        vocab = (self.ctl.get("vocab") or "").strip()
        prompt = ("Transcribe literalmente lo que dice la persona (habla español; puede mezclar palabras en "
                  "inglés). Devuelve solo el texto, sin comillas ni comentarios. Si no hay voz humana clara, "
                  "devuelve vacío." + (f" Nombres que puede decir: {vocab}. Nunca devuelvas un nombre de la "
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
        if self.ok:
            threading.Thread(target=run, daemon=True).start()


def main() -> int:
    source = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        import stt_models

        lang = os.environ.get("AURA_SPEECH_LANGUAGE", "es")
        stt = stt_models.ear_model(lang)
        stt(b"\0" * 32000)
        vad = Vad()
    except Exception as exc:  # noqa: BLE001
        out({"error": f"{type(exc).__name__}: {exc}"})
        return 1

    if source.startswith("file:"):  # tests: a recording played in real time
        cmd = ["ffmpeg", "-loglevel", "error", "-re", "-i", source[5:], "-ar", str(RATE), "-ac", "1", "-f", "s16le",
               "-"]
    elif sys.platform == "win32":  # winmm through a small pipe that behaves like parec
        cmd = [sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "audio_win.py"),
               "captura", "--rate", str(RATE), "--device", source.removeprefix("eco:")]
        if source.startswith("eco:"):  # echo cancelled by Windows' voice processor
            cmd.append("--eco")
    else:
        cmd = ["parec", f"--rate={RATE}", "--channels=1", "--format=s16le", "--latency-msec=30",
               "--client-name=Aura (oído)"]
        if source:
            cmd.append(f"--device={source}")
    try:
        rec = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError as exc:
        out({"error": f"micrófono: {exc}"})
        return 1

    ctl = {"pause": False, "end": False, "levels": LEVELS["normal"], "tts": False, "short_ok": False,
           "vocab": os.environ.get("AURA_STT_VOCAB", ""), "cloud": os.environ.get("AURA_STT_CLOUD", "conversation"),
           "engaged": False, "spectrum": False, "live_drafts": os.environ.get("AURA_EAR_LIVE", "1") != "0",
           "end_ms": _env_ms("AURA_EAR_END_MS", voice.END_MS), "think_ms": _env_ms("AURA_EAR_THINK_MS", voice.THINK_MS),
           "max_pause_ms": _env_ms("AURA_EAR_MAX_PAUSE_MS", voice.MAX_PAUSE_MS)}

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
            if "live_drafts" in m:
                ctl["live_drafts"] = bool(m["live_drafts"])
            for k in ("end_ms", "think_ms", "max_pause_ms"):
                if isinstance(m.get(k), (int, float)) and not isinstance(m.get(k), bool):
                    ctl[k] = int(min(5000, max(300, m[k])))
        rec.kill()

    threading.Thread(target=commands, daemon=True).start()

    jobs: queue.Queue = queue.Queue()  # Canary work, in order: drafts, finals, commits of a draft
    finals: queue.Queue = queue.Queue()  # texts waiting for Gemini, in the same order
    lock = threading.Lock()
    live = {"key": None}  # the (utterance, last voiced hop) a draft must match to be useful
    draft = {"key": None, "text": None, "budget": voice.END_MS, "why": "", "complete": False}
    cloud = CloudSTT(os.environ.get("GEMINI_API_KEY", ""), ctl)
    cloud.warm()
    gfuts: dict = {}  # draft key -> Gemini request sent when Canary's draft looked final (speculative)
    spec_uids: list = []  # utterances that already had their one speculative request
    draft_words: dict = {}  # utterance id -> words in its last draft

    def policy() -> str:
        """off: Canary only. engaged: Aura is in a conversation, waiting for an answer or working (or
        cloud=always): Gemini for every utterance. idle: open mic with nobody talking to her: Gemini only
        for what Canary already hears as addressed to her."""
        if not cloud.ok or ctl["cloud"] == "off":
            return "off"
        if ctl["cloud"] == "always" or ctl["engaged"] or ctl["short_ok"]:
            return "engaged"
        return "idle"

    def transcriber():
        while True:
            job = jobs.get()
            try:
                handle(*job)
            finally:
                jobs.task_done()

    def handle(kind, key, pcm, secs, extra):
        if kind == "save":
            save_utterance(pcm, extra)
            return
        if kind == "draft" and live["key"] != key:
            return  # speech went on (or the turn closed): this draft is stale
        if kind == "commit":  # the turn closed on a draft: Canary's text is known already
            finals.put((pcm, secs, extra["local"], extra.get("gfut"), False, 0, extra["pol"]))
            return
        t0 = time.monotonic()
        try:
            text = stt_long(pcm)
        except Exception as exc:  # noqa: BLE001
            if kind == "final":
                if (extra or {}).get("pol", {}).get("mode") == "engaged":  # Gemini may still give the text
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
                out({"draft": text, "complete": complete, "wait_ms": budget, "ms": ms})
            return
        extra = extra or {}
        finals.put((pcm, secs, text, extra.get("gfut"), bool(extra.get("part")), ms, extra.get("pol") or {}))

    def finalizer():
        """Gemini's text if it arrives within CloudSTT.DEADLINE of its request, else Canary's."""
        while True:
            pcm, secs, local, gfut, part, ms, pol = finals.get()
            try:
                mode = pol.get("mode", "off")
                if gfut is None and (mode == "engaged" or (
                        mode == "idle" and pol.get("idle_ok") and voice.for_aura(local or "", ctl["vocab"]))):
                    gfut = cloud.submit(pcm)
                elif gfut is None and mode == "idle":
                    with cloud.lock:
                        cloud.stats["skipped"] += 1
                    cloud.report()
                g = gfut.wait(cloud.DEADLINE) if gfut is not None else None
                if g is not None and voice.is_stt_hallucination(g, local or "", ctl["vocab"]):
                    # Canary heard nothing and Gemini answered a name / a file / one stray word: invented.
                    out({"error": f"stt: descarto texto inventado por Gemini (Canary no oyó nada): {g!r}"})
                    hall, g = g, ""
                else:
                    hall = None
                if g is not None:
                    text, src = g, "gemini"
                elif local is not None:
                    text, src = local, "local"
                else:
                    out({"text": "", "final": True, "complete": False, "failed": True, "secs": round(secs, 2),
                         "error": "sin texto (Canary falló y Gemini no respondió)", "local": ""})
                    continue
                ev = {"text": text, "secs": round(secs, 2), "final": True,
                      "complete": (not part) and voice.is_complete(text), "ms": ms, "stt": src,
                      "local": local or ""}
                if gfut is not None:
                    ev["wait_ms"] = int((time.monotonic() - gfut.t0) * 1000)
                if part:
                    ev["part"] = True
                if not text.strip():
                    ev["empty"] = True
                if hall:
                    ev["hallucination"] = hall
                out(ev)
                if text.strip():
                    save_utterance(pcm, text if src == "local" else f"{text}\n# canary: {local or ''}")
            finally:
                finals.task_done()

    def stt_long(pcm: bytes) -> str:
        """Canary on the whole utterance; past CHUNK_S in pieces cut at quiet spots (never inside a word
        if there is any pause), because the model sometimes gives nothing for long inputs."""
        n = len(pcm) // 2
        if n <= CHUNK_S * RATE:
            return stt(pcm)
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
    out({"ready": True, "source": source or "default"})

    pre: list[bytes] = []
    utt: list[bytes] = []
    rms_hist: list[float] = []
    in_speech = False
    run_on = run_off = 0
    speech_hops = 0
    cont_hops = 0    # continuous speech in a row (for barge-in)
    win: list[tuple[float, float]] = []  # last hops (p, rms): barge-in and residual gate while Aura sounds
    barged = False
    level_tick = 0
    uid = 0
    last_voiced = 0  # len(utt) at the last hop with p >= off
    draft_sent = None
    floor = 0.002    # background level (EMA of non-speech hops)
    resid = 0.002    # same, measured while Aura sounds: what is left of her voice after echo cancel
    was_tts = False
    tts_hops = 0
    p_sum, p_n = 0.0, 1
    spec = None  # voice.Spectrum, made when the GUI first asks for bands

    def reset_turn():
        nonlocal in_speech, run_on, pre, utt, rms_hist, draft_sent
        in_speech, run_on = False, 0
        pre, utt, rms_hist = [], [], []
        draft_sent = None
        live["key"] = None

    while True:
        raw = rec.stdout.read(HOP * 2)
        if len(raw) < HOP * 2:  # the source ended (a test file): let pending texts come out first
            deadline = time.monotonic() + 15
            while (jobs.unfinished_tasks or finals.unfinished_tasks) and time.monotonic() < deadline:
                time.sleep(0.05)
            return 0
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
        tts = ctl["tts"]
        if tts and not was_tts:
            resid, tts_hops = max(resid, floor), 0
        was_tts = tts
        if p < off:
            floor = 0.95 * floor + 0.05 * rms
        win.append((p, rms))
        del win[:-BARGE_WIN]
        if tts:
            # What is left of Aura's voice after echo cancel (an upper envelope: Silero may call it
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
                uid += 1
                last_voiced = len(utt)
                live["key"] = (uid, last_voiced)
                with lock:
                    livest.update(uid=uid, frozen=0, text="", next=len(utt) + LIVE_EVERY_MS // HOP_MS)
                out({"speech": True})
            continue
        utt.append(raw)
        rms_hist.append(rms)
        if p_raw >= off or run_off == 0:  # mean speech probability while talking (not the closing silence)
            p_sum, p_n = p_sum + p_raw, p_n + 1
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
            out({"barge": True, "tts": tts})

        secs = len(utt) * HOP / RATE
        min_ms = SHORT_SPEECH_MS if ctl["short_ok"] else MIN_SPEECH_MS
        key = (uid, last_voiced)
        # Live draft while he talks (not in a pause: the pause draft below covers that).
        if ctl["live_drafts"] and run_off == 0 and len(utt) >= livest["next"] and not livest["busy"]:
            with lock:
                frozen = min(livest["frozen"], len(utt))
                if (len(utt) - frozen) * HOP_MS > LIVE_CHUNK_MS:
                    lo = frozen + (LIVE_CHUNK_MS // 2) // HOP_MS
                    cut = quietest_cut(rms_hist[: len(utt) - LIVE_KEEP_MS // HOP_MS], lo)
                    job = (uid, livest["gen"], "chunk", b"".join(utt[frozen:cut]), cut)
                else:
                    job = (uid, livest["gen"], "tail", b"".join(utt[frozen:]), None)
                livest["busy"] = True
                livest["next"] = len(utt) + LIVE_EVERY_MS // HOP_MS
            live_q.put(job)
        # Speculative draft during the pause.
        if run_off * HOP_MS >= DRAFT_MS and draft_sent != key and speech_hops * HOP_MS >= min_ms:
            draft_sent = key
            pcm = b"".join(utt)
            jobs.put(("draft", key, pcm, len(pcm) / 2 / RATE, None))
        with lock:
            d = dict(draft) if draft["key"] == key else None
        if d:
            budget, why = d["budget"], d["why"]
        else:  # its draft is not back yet
            budget, why = min(ctl["think_ms"], ctl["max_pause_ms"]), "sin borrador aún"
        # One speculative cloud request per utterance, just before a finished-looking turn closes (if the
        # user goes on after it, that thought costs a 2nd call: rare this late in the pause).
        if d and d["complete"] and uid not in spec_uids and run_off * HOP_MS >= max(DRAFT_MS, budget - SPEC_LEAD_MS) \
                and policy() == "engaged":
            spec_uids.append(uid)
            del spec_uids[:-8]
            gfuts.clear()
            gfuts[key] = cloud.submit(b"".join(utt[: max(1, len(utt) - max(0, run_off - TAIL_HOPS))]))

        if secs >= MAX_S:
            # Too long without a pause: split at the quietest spot after LONG_S, keep listening.
            cut = quietest_cut(rms_hist, int(LONG_S * RATE / HOP))
            cut = max(1, min(cut, len(utt) - 1))
            pcm = b"".join(utt[:cut])
            out({"transcribing": True})
            pol = {"mode": policy(), "idle_ok": len(pcm) / 2 / RATE >= 0.35 and p_sum / max(1, p_n) >= 0.5}
            jobs.put(("final", None, pcm, len(pcm) / 2 / RATE, {"part": True, "pol": pol}))
            utt, rms_hist = utt[cut:], rms_hist[cut:]
            uid += 1
            with lock:
                livest.update(uid=uid, frozen=0, text="", next=len(utt) + LIVE_EVERY_MS // HOP_MS)
            last_voiced = max(0, last_voiced - cut)
            speech_hops = min(speech_hops, len(utt))
            live["key"] = (uid, last_voiced)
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
            # Canary hears it as addressed to Aura (decided in the finalizer).
            pol = {"mode": mode, "idle_ok": secs >= 0.35 and p_sum / max(1, p_n) >= 0.5}
            if d is not None and d["text"] is not None and not d["text"].strip() and mode != "engaged":
                # Canary found no words in it (a cough, a laugh, a door): it never was a request.
                out({"speech": False, "dropped": True, "empty": True})
            elif d is not None and d["text"] is not None:
                out({"speech": False})
                out({"transcribing": True})
                if mode != "off":
                    jobs.put(("commit", key, pcm, secs, {"local": d["text"], "gfut": gfut, "pol": pol}))
                else:  # Canary only: its draft is the final text, at once
                    text = d["text"]
                    out({"text": text, "secs": secs, "final": True, "complete": voice.is_complete(text), "ms": 0,
                         "draft": True, "stt": "local", "local": text})
                    jobs.put(("save", None, pcm, secs, text))
            else:
                out({"speech": False})
                out({"transcribing": True})
                jobs.put(("final", None, pcm, secs, {"gfut": gfut, "pol": pol}))
            reset_turn()


if __name__ == "__main__":
    sys.exit(main())
