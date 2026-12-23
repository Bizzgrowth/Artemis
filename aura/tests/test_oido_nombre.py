"""Hearing 1.6.0 (ported from Linux 1.0.10–1.0.12): her name by sound («Auda, …», «Hola, Laura»), a lone name,
short idle phrases confirmed with the cloud, what he said without her name in the last 2 minutes reaching the
model as context, the LLM router never silencing a named request, and her voice retrying a Gemini 400 then moving
to the next model / asking for the first sentence alone when only the slow voices are left. No network, no audio.

    python3 aura/tests/test_oido_nombre.py      (Windows: .venv\\Scripts\\python.exe aura\\tests\\test_oido_nombre.py)
"""
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace as NS

os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import voice  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, "" if ok else info)
    fails += 0 if ok else 1


# ------------------------------------------------------------------ her name by sound (no word lists)
for t in ("Artemis", "Oye Artemis.", "Hola, Laura.", "Eh, hola, Artemis"):
    check(f"lone name: {t!r}", voice.only_her_name(t))
for t in ("Artemis, abre YouTube", "Ahora vamos a comer", "hola o", "Hola, ¿qué tal?", "Laurita ven"):
    check(f"not a lone name: {t!r}", not voice.only_her_name(t))
check("«Eh, oye, Artemis, ¿conoces…?» opens with her name",
      voice.opener_sounds_like_aura("Eh, oye, Artemis, ¿conoces Netflix?") > 0)
check("«Auda, vamos a Netflix» opens with her name", voice.opener_sounds_like_aura("Auda, vamos a Netflix") == 4)
check("a long first word is not an opener", voice.opener_sounds_like_aura("Buenísimo, Artemis") == -1)
check("for_aura sees «Auda, …» (cloud cost gate)", voice.for_aura("Auda, vamos a Netflix", ""))
check("the cloud saying only «Artemis» is never an invention",
      not voice.is_stt_hallucination("Artemis.", "", "Artemis, Brave"))

# ------------------------------------------------------------------ the ear: short idle phrases go to the cloud
try:
    import ear_worker  # noqa: E402  (the venv: numpy)
except ImportError as exc:
    print("skip the ear's part (no numpy here):", exc)
else:
    c = ear_worker.idle_short_check
    check("«Hola, o.» (Canary's «Hola, Artemis») is confirmed", c("Hola, o.", 4))
    check("no words at all is confirmed", c("", 4))
    check("a long sentence is not", not c("y luego le dije que no era para tanto la verdad", 4))
    check("already named: Canary's text is enough", not c("Hola, Artemis.", 4))
    check("0 turns it off", not c("Hola, o.", 0))

# ------------------------------------------------------------------ the model sees what he said without «Artemis»
import store  # noqa: E402
import engine  # noqa: E402

store.event("utterance", {"text": "el informe está en la carpeta azul", "for_aura": False,
                          "why": "libre y no dirigido a Artemis"}, "el informe está en la carpeta azul")
store.event("utterance", {"text": "Ábreme la ventana por 17", "for_aura": False,
                          "why": "alucinación: solo la nube oyó palabras"}, "Ábreme la ventana por 17")
store.event("utterance", {"text": "Por qué tengo", "for_aura": False, "why": "eco: sonaba ella"}, "Por qué tengo")
store.event("utterance", {"text": "", "for_aura": False, "why": "sin palabras"}, "(sonido sin palabras · 1.2 s)")
store.event("utterance", {"text": "Artemis, ¿qué te dije?", "for_aura": True, "why": "named"}, "Artemis, ¿qué te dije?")
try:
    store.flush(2)
except Exception:  # noqa: BLE001
    pass
txt = engine.Engine._recent_omitted(NS())
check("his words without her name reach the model", "carpeta azul" in txt, txt)
check("…as context, not orders", "no son órdenes" in txt, txt)
check("not the cloud's inventions, her echo, sounds without words or what was for her",
      not any(w in txt for w in ("ventana por 17", "Por qué tengo", "sonido sin palabras", "qué te dije")), txt)

# ------------------------------------------------------------------ her voice: Gemini 400 / slow voices
import tts  # noqa: E402

S = tts.Speaker
fast = [m for m in tts.GEMINI_CHAIN if m.startswith("gemini-3")]
w = lambda ok: S._whole_only(NS(cfg=lambda: ("gemini", "", "Zephyr"), _quota_ok=ok))  # noqa: E731
check("streaming voices left: a streamed answer is batched as before", not w(lambda m: True))
check("only the slow voices left: the first sentence goes alone", w(lambda m: m not in fast))
check("not Gemini: never", not S._whole_only(NS(cfg=lambda: ("local", "", "es"), _quota_ok=lambda m: False)))


class FakeSpeaker:
    chars = 0

    def __init__(self, fail):
        self.fail, self.calls = dict(fail), []
        self._quota = {"until": {}, "requests": {}}

    def _key(self):
        return "k"

    def _quota_ok(self, m):
        return True

    def style(self, m):
        return ""

    def _style_was_read(self, *a):
        return False

    def _cache_put(self, *a):
        pass

    def _quota_save(self):
        pass

    def _gemini(self, model, voice, text, cancel, fresh=False):
        self.calls.append(model)
        if self.fail.get(model, 0) > 0:
            self.fail[model] -= 1
            raise RuntimeError(f"gemini HTTP 400: 'Model tried to generate text'")
        yield b"\0\0" * 2400


def run(fail):
    sp = FakeSpeaker(fail)
    it = tts._Item("Hola.", 0, "t", 1)
    it.voice = ("gemini", tts.GEMINI_CHAIN[0], "Zephyr")
    it.turn = {}
    try:
        got = b"".join(S._gemini_chain(sp, it, lambda: False))
    except Exception as exc:  # noqa: BLE001
        got = exc
    return sp, got


sp, got = run({tts.GEMINI_CHAIN[0]: 1})
check("a 400 once: retried on the same model, it speaks", isinstance(got, bytes) and got
      and sp.calls == [tts.GEMINI_CHAIN[0]] * 2, (sp.calls, got))
sp, got = run({tts.GEMINI_CHAIN[0]: 2})
check("a 400 twice: the next voice model says it", isinstance(got, bytes) and got
      and sp.calls[-1] == tts.GEMINI_CHAIN[1], (sp.calls, got))

# ------------------------------------------------------------------ the LLM router never silences her name
src = (Path(__file__).resolve().parent.parent / "aura_app.py").read_text(encoding="utf-8")
check("a named request the LLM router calls not_for_aura becomes a task",
      'dec.intent == "not_for_aura" and why in ("named", "named_like")' in src)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
