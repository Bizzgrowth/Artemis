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
check("named", why(fake(), "Artemis, abre YouTube", True) == "named")
check("idle order without name: ignored", why(fake(), "abre YouTube", False) == "", why(fake(), "abre YouTube", False))
check("room talk: ignored", why(fake(), "Y luego me dice desconectado y yo pero para la computadora", False) == "")
check("«Ahora, …» order counts", why(fake(), "Ahora hola, puedes funcionar", False) == "named_like",
      why(fake(), "Ahora hola, puedes funcionar", False))
check("follow-up window", why(fake(conversation_until=time.monotonic() + 5), "y bórralo también", False)
      == "conversation")
s = fake()
s._real_busy = lambda: True
check("while she works", why(s, "no, el otro", False) == "busy")
check("switch off: name-less orders again", why(fake(settings={**g.DEFAULTS, "open_mic": True, "solo_nombre": False}),
                                                "abre YouTube", False) in ("command", "for_aura", "session"))
# 20/12 20:29-20:30: her name written as something that sounds like it, and «Artemis» undone by the guard
check("«Auda, vamos a Netflix» counts", why(fake(), "Auda, vamos a Netflix.", False) == "named_like")
check("«Ahora vamos a comer» does not", why(fake(), "Ahora vamos a comer", False) == "")
check("guard keeps her name", g.vocab_guard("Hola Artemis, bien.", "Hola, Laura, bien.", "Artemis, Dani") == "Hola Artemis, bien.")
print("FAILS:", fails)
sys.exit(1 if fails else 0)
