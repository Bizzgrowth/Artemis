"""Idle, only her name wakes her (20/12 20:13: talk in the room minutes later was taken as orders); «Ahora, …» at
the start (how the transcriber often writes «Artemis, …») counts when it is an order; follow-up windows still work."""
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(), "aura.db"))
import aura_app as g  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


def fake(**kw):
    s = SimpleNamespace(one_shot=False, confirm_current=None, pending_parts=[], pending_why="", conversation_until=0.0,
                        last_utt=None, followup_armed=False, vocab_names="", MERGE_GAP=1.5,
                        voice_out=SimpleNamespace(speaking=False), voice_speaking=False,
                        settings={**g.DEFAULTS, "open_mic": True})
    s._real_busy = lambda: False
    s._session_open = lambda: True  # even an open session must not bypass the name rule
    for k, v in kw.items():
        setattr(s, k, v)
    return s


why = g.App._addressed_why
g.intent._embed_batch(["x"]) if hasattr(g, "intent") else __import__("intent")._embed_batch(["x"])  # warm the intent head
import intent
import voice  # noqa: E402

end = time.monotonic() + 60  # a new PC trains the head once: judged only when it is there
while intent.classify("abre YouTube", {}, wait=0.35) is None and time.monotonic() < end:
    time.sleep(0.2)
check("named", why(fake(), "Aura, abre YouTube", True) == "named")
check("idle order without name: ignored", why(fake(), "abre YouTube", False) == "", why(fake(), "abre YouTube", False))
check("room talk: ignored", why(fake(), "Y luego me dice desconectado y yo pero para la computadora", False) == "")
check("«Ahora, …» is not her name any more", why(fake(), "Ahora hola, puedes funcionar", False) == "",
      why(fake(), "Ahora hola, puedes funcionar", False))
check("follow-up window", why(fake(conversation_until=time.monotonic() + 5), "y bórralo también", False)
      == "conversation")
s = fake()
s._real_busy = lambda: True
check("while she works", why(s, "no, el otro", False) == "busy")
check("switch off: name-less orders again", why(fake(settings={**g.DEFAULTS, "open_mic": True, "solo_nombre": False}),
                                                "abre YouTube", False) in ("command", "for_aura", "session"))
# her name written as something that sounds like it, and «Aura» undone by the guard
check("«Arte mis, vamos a Netflix» counts, by its sound", voice.names_her("Arte mis, vamos a Netflix.") and not voice.names_her("Vamos a Netflix."))
check("«Ahora vamos a comer» does not", why(fake(), "Ahora vamos a comer", False) == "")
check("guard keeps her name", g.vocab_guard("Hola Aura, bien.", "Hola, Laura, bien.", "Artemis, Dani") == "Hola Aura, bien." and
      g.vocab_guard("Hola Artemis, bien.", "Hola, arte y, bien.", "Artemis, Dani") == "Hola Artemis, bien.")
print("FAILS:", fails)
sys.exit(1 if fails else 0)
