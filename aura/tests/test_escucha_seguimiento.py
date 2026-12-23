#!/usr/bin/python3
"""How long she listens without her name (Linux 1.0.12, ported): the follow-up window after her answer, longer when
she asked something, plus the reading time when she has no voice; a lone «Artemis» gets «¿Sí?» at once and opens the
window; a long sentence that STARTED inside the window counts. No window, no API, no microphone."""
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace as NS

os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(), "aura.db"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aura_app as g  # noqa: E402

fails = 0
App = g.App


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"))


def f(said="", ago=1.0, heard=None, quota=0, **st):
    now = time.monotonic()
    return App._followup(NS(settings={"followup_s": 5, **st}, _last_said=(said, now - ago) if said else None,
                            _heard_at=now - heard if heard is not None else 0.0, voice_out=NS(quota_until=quota)))


check("his setting, as is, after a plain answer", f("Listo, abrí YouTube.") == 5)
check("longer after her own question", f("¿Quieres que lo abra?") == 15)
check("adjustable", f("¿Lo abro?", followup_pregunta_s=30) == 30)
check("once he answered it, back to normal", f("¿Lo abro?", ago=5, heard=1) == 5)
check("an old question does not count", f("¿Lo abro?", ago=90) == 5)
check("mute: he gets the time to read it",
      9 <= f("una frase de doce palabras que él tiene que leer en la pantalla", quota=time.time() + 99) <= 11)
check("0 turns it off", f("¿Lo abro?", followup_s=0) == 0)


# a lone «Artemis»: «¿Sí?» at once (no router, no model) and the window opens for his request
class Fake:
    pass


said, utt = [], []
a = Fake()
a.settings = dict(g.DEFAULTS)
a.stt_pending, a.pending_parts, a.conversation_until, a.followup_armed = 1, [], 0.0, False
a.voice_out = NS(speaking=False, hush=lambda: said.append("HUSH"), quota_until=0)
a.voice_speaking = False
a.engine = NS(busy=False)
a.companion = NS(heard=lambda t, hint="": None, woke=lambda: said.append("WOKE"), state="idle",
                 set_state=lambda *x: None)
a._heard_local = ""
a._is_echo = lambda t: False
a._utter = lambda t, fa, why="", **kw: utt.append((t, fa, why))
a._reply = lambda t, show=False, remember=True: (said.append(t), setattr(a, "_last_said", (t, time.monotonic())))
a._followup = lambda: App._followup(a)
a._sync_ear = lambda: None
a._unduck = a._resume_parts = lambda: None
a._woke = lambda: App._woke(a)
App._transcribed(a, "Oye, Artemis.", None, complete=True)
check("lone name: «¿Sí?» at once", said[-1:] == ["¿Sí?"] and "WOKE" in said, said)
check("it counts as said to her", utt and utt[-1][1] is True and utt[-1][2] == "named", utt)
left = a.conversation_until - time.monotonic()
check("and he has the question's window to ask (15 s + her voice)", 14 < left <= 19, left)

# her name while she talks: she stops (hush), not only ducks
said.clear()
a.voice_out.speaking = True
a.conversation_until, a.stt_pending = 0.0, 1
App._transcribed(a, "Artemis.", None, complete=True)
check("her name over her voice stops her", "HUSH" in said and said[-1] == "¿Sí?", said)

# her own «Soy Artemis» back through the speakers never stops her nor gets «¿Sí?»
said.clear()
utt.clear()
a.voice_out.said, a.last_said = "Hola, soy Artemis, tu asistente.", ""
a._her_words = lambda t: App._her_words(a, t)
a._heard_echo = True
a.conversation_until, a.stt_pending = 0.0, 1
App._transcribed(a, "Soy Artemis.", None, complete=True)
check("her own name in her echo: ignored", "HUSH" not in said and "¿Sí?" not in said
      and utt and utt[-1][2] == "eco de su voz", (said, utt))
a._heard_echo = False
print("FAILS", fails, flush=True)
sys.exit(bool(fails))
