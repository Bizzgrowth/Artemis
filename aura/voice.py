"""What was heard, judged without a model: is it for her, is the thought complete, is it an invention of the
transcriber; plus the voice spectrum the waves draw. Used by the ear (ear_worker.py) and the app."""

from __future__ import annotations

import re

RATE = 16_000
FRAME = RATE // 50 * 2  # 20 ms of PCM16

# Whisper says these on noise or silence; never a request.
HALLUCINATIONS = (
    "gracias por ver",
    "subtítulos",
    "subtitulos",
    "suscríbete",
    "suscribete",
    "thanks for watching",
    "thank you for watching",
    "amara.org",
    "música",
    "[música]",
    "(música)",
    "you",
)


def looks_real(text: str) -> bool:
    t = text.strip().lower().strip(".!?¡¿ ")
    if len(t) < 2:
        return False
    if re.fullmatch(r"[\(\[\*].*[\)\]\*]", t):  # (howling), [music], *laughs*
        return False
    if not re.search(r"[a-záéíóúñü]", t):  # no Latin letters: not Spanish
        return False
    # Only a whole phrase that is a known hallucination ("Gracias por ver", "[Música]") is dropped:
    # "busca música para concentrarse" is a real request.
    return not any(t == h or (h in t and len(t) <= len(h) + 4 and h != "you") for h in HALLUCINATIONS)


# ------------------------------------------------------------------ turn-taking helpers
# Used by ear_worker.py (adaptive end of turn) and by the GUI. Pure functions, stdlib only.

def _words(text: str) -> list[str]:
    return re.sub(r"[^\wáéíóúñü ]", " ", (text or "").lower()).split()


def strip_name(text: str) -> str:
    """'Artemis, abre YouTube' -> 'abre YouTube'. Only the whole word at the start (not 'ura' inside a word)."""
    t = re.sub(r"^\s*(?:(?:oye|hola|hey)[\s,.!¡]+)?a?ura\b[\s,.:;!¡¿?]*", "", text or "", flags=re.I).strip()
    return t or (text or "").strip()


def _intent():
    """The semantic classifier (intent.py), or None when it cannot be imported."""
    try:
        import intent
        return intent
    except Exception:  # noqa: BLE001
        return None


def is_stop(text: str, speaking: bool = False) -> bool:
    """A whole, short order to stop, in any language, by meaning (intent.py), never by a word list."""
    m = _intent()
    return bool(m and (text or "").strip() and m.is_stop(text, speaking))


def is_short_answer(text: str) -> bool:
    """A complete reply of at most 3 words ('Sí.', 'no', 'thanks', 'para'), judged by meaning."""
    m = _intent()
    return bool(m and m.is_short_reply(text))


# Non-lexical hesitation sounds ('eh', 'mmm', 'ahh', 'hmm', 'um', 'uh', 'er'): they are noises, not words of any
# one language, so a regex on the sound is language-agnostic. Words like 'este', 'pues' or 'o sea' are NOT here.
_HUM = re.compile(r"(?:e+h+m*|e+m+|e+r+|a+h+m*|a+m+|h+m+|m{2,}|u+h*m+|u+h+)")


def is_filler_word(w: str) -> bool:
    """'eh', 'mmm', 'ahh', 'amm', 'hmmm', 'umm': a sound made while thinking."""
    return bool(_HUM.fullmatch(w))


def ends_in_filler(text: str) -> bool:
    """The transcript ends in a pure hesitation sound: the speaker is still thinking."""
    w = _words(text)
    return bool(w) and is_filler_word(w[-1])


_OPEN_END = ("...", "…", ",", "-", "—", ";", ":")  # the transcriber's own punctuation says the sentence goes on


def is_filler_end(text: str) -> bool:
    """The draft stops on a hesitation sound or on punctuation that announces more ('abre, eh...')."""
    t = (text or "").strip()
    return bool(t) and (t.endswith(_OPEN_END) or ends_in_filler(t))


def is_complete(text: str) -> bool:
    """A finished sentence by language-agnostic signals: terminal punctuation from the transcriber (. ? !) and 2+
    words, or a whole short reply recognised by meaning ('Sí', 'vale', 'para'), and no trailing hesitation."""
    t = (text or "").strip()
    if not t or is_filler_end(t):
        return False
    if t[-1] in ".!?" and len(_words(t)) >= 2:
        return True
    return is_short_answer(t)


END_MS = 1000        # silence that closes a finished-looking thought ('¿qué hora es?')
THINK_MS = 2000      # ... one that ends in a hesitation / connector, has no words yet, or a hum
MAX_PAUSE_MS = 2500  # never wait longer than this
STOP_MS = 350        # 'para', 'cancela': closes fast


def turn_budget(text: str, short_ok: bool = False, thinking: bool = False, end_ms: int = END_MS,
                think_ms: int = THINK_MS, max_ms: int = MAX_PAUSE_MS) -> tuple[int, str]:
    """(ms of silence that close the turn, why), from a draft transcript of everything said so far.
    One thought is ONE utterance: a 1-2 s pause to think ('abre... mmm... YouTube') must not cut it.
    thinking: the last voiced stretch added no words (a hum Canary drops or hears as 'mm')."""
    t = (text or "").strip()
    w = _words(t)
    if w and is_stop(t):
        ms, why = STOP_MS, "orden de parar"
    elif not w:
        ms, why = think_ms, "sin palabras aún"
    elif thinking:
        ms, why = think_ms, "sonido sin palabras (pensando)"
    elif is_filler_end(t):
        ms, why = think_ms, "acaba en muletilla o puntuación abierta"
    elif is_complete(t):
        ms, why = end_ms, "frase completa"
    else:
        ms, why = (end_ms + think_ms) // 2, "frase sin terminar"
    return int(min(ms, max_ms)), why


def end_budget_ms(text: str, secs: float = 0.0, short_ok: bool = False) -> int:
    """Old name: turn_budget() with the default settings (secs is no longer used)."""
    return turn_budget(text, short_ok)[0]


def is_echo(text: str, said: str) -> bool:
    """Artemis's own words heard back (no echo cancellation): at least 4 words and 70% of the word
    trigrams (or words, for short phrases) found in what she said. 'sí' or 'no' are never echo."""
    a, b = _words(text), _words(said)
    if len(a) < 4 or not b:
        return False
    n = 3 if len(a) >= 6 else 2
    grams = {tuple(b[i:i + n]) for i in range(len(b) - n + 1)}
    mine = [tuple(a[i:i + n]) for i in range(len(a) - n + 1)]
    return bool(mine) and sum(g in grams for g in mine) / len(mine) >= 0.7


# ------------------------------------------------------------------ is it for Artemis? (cloud cost gate)
_NAME = re.compile(r"^\W*(?:(?:oye|hola|hey|eh)\W+)?(?:a?ura|ahora)\b|\baura\b", re.IGNORECASE)


def _phon(text: str) -> str:
    """A rough Spanish sound key: 'Grogbot' ~ 'Grok Bot', 'Valentyna' ~ 'Valentina', 'Breiv' !~ 'Brave' (spelling
    variants, not different words). Letters only, no spaces."""
    import unicodedata

    t = unicodedata.normalize("NFD", (text or "").lower())
    t = "".join(c for c in t if c.isalpha())
    for a, b in (("ch", "x"), ("ll", "y"), ("qu", "k"), ("ce", "se"), ("ci", "si"), ("ge", "je"), ("gi", "ji"),
                 ("ph", "f"), ("sh", "x"), ("th", "t")):
        t = t.replace(a, b)
    t = t.translate(str.maketrans({"v": "b", "z": "s", "c": "k", "q": "k", "g": "k", "w": "u", "h": "",
                                   "y": "i", "x": "s"}))
    out = []
    for c in t:
        if not out or out[-1] != c:
            out.append(c)
    return "".join(out)


def _lev1(a: str, b: str) -> bool:
    """Edit distance <= 1."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i + (len(a) == len(b)):] == b[i + 1:]


def opener_sounds_like_aura(text: str) -> int:
    """If the utterance opens (after an optional «hola/oye/eh») with a word that SOUNDS like «Artemis» (one sound
    off: «Auda», «Ahora», «Laura», «Aula»), the index where the rest starts; else -1. The transcribers write her
    name so when it is said fast («Auda, vamos a Netflix» / «Ahora vamos a Netflix»)."""
    words = list(re.finditer(r"[^\W\d_]+", text or ""))
    for k, m in enumerate(words[:3]):
        p = _phon(m.group(0))
        if len(p) >= 3 and _lev1(p, "aura"):
            return m.end()
        if k >= 2 or len(p) > 4:  # up to two short openers («eh, oye, …», «hola», «oye») before her name
            break
    return -1


def calls_aura(text: str) -> bool:
    """An order or question that opens with her name or a word that sounds like it («Ahora vamos a Netflix»):
    a real «ahora …» that is not an order («ahora vamos a comer») stays out."""
    i = opener_sounds_like_aura(text)
    if i < 0:
        return False
    rest = text[i:].strip(" ,.;:¿?¡!")
    if not looks_real(rest):
        return False
    m = _intent()
    r = m.classify(rest, {}, wait=0.35) if m is not None else None
    if r is None:  # the PC is too busy to judge it: he may be calling her, the router decides
        return True
    # after a name-like opener the bar is lower than for a bare order: only clear chatter stays out (the
    # router still decides what it is)
    return not (r.label == "not_for_aura" and r.p >= 0.8)


def mentions_vocab(text: str, vocab: str) -> bool:
    """A name of this PC's vocabulary ('Grok Bot, Brave, Ana Pérez') heard in the text, by sound.
    Names shorter than 4 sounds are ignored (too many false hits)."""
    if not text or not vocab:
        return False
    key = _phon(text)
    for name in vocab.split(","):
        n = _phon(name)
        if len(n) >= 4 and n in key:
            return True
        first = _phon(name.split()[0]) if name.split() else ""
        if len(first) >= 5 and first in key:  # 'Valentina' of 'Valentina Pérez'
            return True
    return False


def is_command(text: str) -> bool:
    """An order or question for her (new task, status, stop...), by meaning: the intent head, not word lists."""
    m = _intent()
    return bool(m and (text or "").strip() and m.addressed_to_aura(text))


def for_aura(text: str, vocab: str = "") -> bool:
    """The (rough) text looks addressed to Artemis: her name, an order for her (semantic), or one of this PC's names.
    Decides whether an idle utterance (nobody is talking with her) is worth a cloud transcription."""
    t = (text or "").strip()
    if not looks_real(t):
        return False
    return bool(_NAME.search(t)) or opener_sounds_like_aura(t) >= 0 or mentions_vocab(t, vocab) or is_command(t)


# ------------------------------------------------------------------ cloud STT hallucinations
_FILE_EXT = re.compile(r"\b[\w-]+\.(?:py|pyc|js|ts|tsx|jsx|json|txt|md|sh|html?|css|wav|mp3|mp4|png|jpe?g|gif|pdf|"
                       r"log|conf|cfg|ini|ya?ml|toml|exe|zip|tar|gz|deb|desktop|onnx|csv|xml|sql|c|h|cpp|rs|go)\b",
                       re.IGNORECASE)


def is_stt_hallucination(text: str, local: str, vocab: str = "") -> bool:
    """Gemini invented text where Canary heard nothing: with Canary EMPTY, a result that is only a name of
    the vocabulary hint (or a file name), a single word that is not a short answer ('sí', 'no', 'dale',
    'para'...), or anything with a file extension ('aura_app.py') is dropped."""
    if (local or "").strip():
        return False
    t = (text or "").strip()
    if not t:
        return False
    if _FILE_EXT.search(t):
        return True
    norm = re.sub(r"[^\wáéíóúñü]+", " ", t.lower()).strip()
    if _phon(norm) == "aura":  # him calling her, alone, and Canary missed it: never «invented»
        return False
    names = {re.sub(r"[^\wáéíóúñü]+", " ", n.lower()).strip() for n in (vocab or "").split(",")}
    if norm and norm in names:
        return True
    w = _words(t)
    m = _intent()
    return len(w) == 1 and m is not None and not m.meaningful_word(t)


def cloud_dropped_words(text: str, local: str) -> bool:
    """Gemini kept less than half of a sentence Canary heard whole (4+ words): it answered a name of its hint or one
    stray word for the whole turn (7 s of «…puedes leer bien las terminales y saber dónde…» came back as
    «Artemis»; 19:42 «Ah, sí sabes cuál es mi chat» as «Claude»). Then Canary's text is the one heard."""
    lw, cw = _words(local or ""), _words(text or "")
    return len(lw) >= 4 and len(cw) < len(lw) / 2


# ------------------------------------------------------------------ voice spectrum for the HUD
class Spectrum:
    """hud.spectrum_bands() with everything precomputed: n log-spaced bands (90 Hz .. 7 kHz), each
    0..1 in steps of 0.01 (-60 dBFS -> 0, -18 dBFS -> 1), low to high frequency. Per frame: one real
    FFT and ~8 small numpy calls (their fixed overhead is most of the cost, so no logs: the band
    power is looked up in a table of the 100 step thresholds). frames(...) does several at once."""

    def __init__(self, rate: int, size: int, n: int = 16, scale: float = 1.0):
        """scale: what turns frames(...) samples into -1..1 (1/32768 for int16-valued floats)."""
        import numpy as np

        self._np = np
        self.size = size
        self.win = np.hanning(size).astype(np.float32)
        df = rate / size
        edges = np.geomspace(90.0, min(7000.0, rate / 2 - df), n + 1)
        lo = np.array([max(1, int(edges[i] / df)) for i in range(n)])
        hi = np.maximum(lo + 1, np.array([int(edges[i + 1] / df) for i in range(n)]))
        # |X|^2 summed over bins lo..hi-1, on the interleaved (re, im) floats: one reduceat when the
        # bands touch (they do for 16 bands at 16/24 kHz), else differences of a cumulative sum
        self.touch = bool((lo[1:] == hi[:-1]).all())
        self.starts, self.end = 2 * (lo - lo[0]), 2 * int(hi[-1])
        self.lo0 = 2 * int(lo[0])
        self.a, self.b = 2 * hi - 1, 2 * lo - 1
        self.k = (2.0 / float(self.win.sum())) ** 2 / (hi - lo)  # -> mean amplitude^2 (hud's scale)
        self.scale = scale
        self.win *= np.float32(scale)
        # value j/100 <=> power between the thresholds of j-0.5 and j+0.5 (same as rounding)
        self.thr = 10.0 ** ((42.0 * (np.arange(100) + 0.5) / 100.0 - 60.0) / 10.0)
        self.lut = [j / 100 for j in range(101)]

    def frames(self, x) -> list[list[float]]:
        """x: float32 array (k, size), samples in -1..1 (times 1/scale) -> k lists of n bands."""
        np = self._np
        v = np.fft.rfft(x * self.win, axis=-1).view(np.float32 if x.dtype == np.float32 else np.float64)
        if self.touch:
            v = v[:, self.lo0:self.end]
            e = np.add.reduceat(v * v, self.starts, axis=-1) * self.k
        else:
            c = np.cumsum(v * v, axis=-1, dtype=np.float64)
            e = (c[:, self.a] - c[:, self.b]) * self.k
        lut = self.lut
        return [[lut[j] for j in row] for row in np.searchsorted(self.thr, e).tolist()]

    def __call__(self, x) -> list[float]:
        """One frame of `size` samples: a float array (in -1..1 times 1/scale) or int16 PCM bytes."""
        np = self._np
        if isinstance(x, (bytes, bytearray, memoryview)):
            x = np.frombuffer(x, np.int16).astype(np.float32) * np.float32(1 / 32768 / self.scale)
        if len(x) != self.size:
            y = np.zeros(self.size, np.float32)
            k = min(len(x), self.size)
            y[:k] = x[:k]
            x = y
        return self.frames(np.asarray(x, np.float32)[None, :])[0]
