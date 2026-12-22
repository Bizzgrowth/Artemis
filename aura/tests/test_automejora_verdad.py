"""20/12: she started a self-improvement on her own during a recording and the router
answered «no me modifico por mi cuenta». The reply has to follow the live job, and a job
does not start while he is talking. No API, no desktop."""
import json
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(_tmp.name) / "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mejoras  # noqa: E402
import router  # noqa: E402

Q = "¡Guau! ¿Ahora te puedes automejorar sin que yo te lo pida?"
FONDO = "m6 mejora running: comando falló 2 veces con «(sin destino)»"
COMPLAINT = ("Te acabas de mandar automejorar y me acabas de decir lo contrario. "
             "¿Sabes cómo acabas de arruinar el video?")
DENIAL = "No: solo hago lo que me pides; no me modifico por mi cuenta."


def test_running_mejora_is_not_denied():
    d = router.rules(Q, {"fondo": FONDO, "mode": "auto"})
    assert d is not None and d.intent == "quick_answer", d
    assert d.reply.startswith("Sí") and "m6" in d.reply, d.reply
    assert "modifico" not in d.reply.lower()
    assert d.extra.get("label") == "self_improve"


def test_complaint_is_not_a_canned_yes():
    assert router.self_improve_reply(COMPLAINT, {"fondo": FONDO, "mode": "auto"}) is None


def test_llm_denial_is_replaced():
    raw = json.dumps({"intent": "quick_answer", "reply": DENIAL, "conf": 0.9})
    d = router.parse(raw, Q, {"fondo": FONDO, "mode": "auto"})
    assert d.reply.startswith("Sí") and "m6" in d.reply, d.reply
    assert d.extra.get("grounded") == "self"


def test_auto_without_a_job_does_not_deny():
    d = router.rules(Q, {"mode": "auto"})
    assert d.reply.startswith("Sí"), d.reply
    lied = router.Decision("quick_answer", reply=DENIAL, source="llm")
    g = router.ground(lied, {"mode": "auto"})
    assert g.reply.startswith("Sí") and "m6" not in g.reply, g.reply


def test_manual_says_only_if_asked():
    d = router.rules(Q, {"mode": "manual"})
    assert d.reply.startswith("No por mi cuenta"), d.reply


def test_an_order_or_a_why_is_not_this_question():
    assert router.self_improve_reply("mejora tu código, el leer falla", {"mode": "auto"}) is None
    assert router.self_improve_reply("¿Por qué te automejoraste?", {"fondo": FONDO}) is None
    assert router.self_improve_reply("¿Cómo va tu automejora?", {"fondo": FONDO}) is None


def test_unrelated_no_is_kept():
    raw = json.dumps({"intent": "quick_answer", "reply": "No, esa ventana no la toco.", "conf": 0.9})
    d = router.parse(raw, "¿tocas esa ventana?", {"fondo": FONDO, "mode": "auto"})
    assert d.reply.startswith("No, esa ventana"), d.reply


def test_silence_gate():
    now = 1_000_000.0
    assert mejoras.puede_empezar(now - 30, now, 15) is False  # spoke 30 s ago: a recording
    assert mejoras.puede_empezar(now - 15 * 60, now, 15) is True
    assert mejoras.puede_empezar(now - 10, now, 0) is True  # 0 = whenever
    assert mejoras.puede_empezar(0, now, 15) is True  # never spoke to her


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("ALL OK")
