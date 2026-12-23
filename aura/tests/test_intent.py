"""Semantic intent classifier (intent.py + router.rules + the ear's helpers). No paid API calls, no desktop.

Run:  /usr/bin/python3 aura/tests/test_intent.py        (prints per-intent held-out accuracy and the latency)
      /usr/bin/python3 -m pytest aura/tests/test_intent.py
Needs the local embedder (memory.EMB starts embed_worker.py in the venv); the trained head is cached in
~/.local/share/aura/intent/ and rebuilt (about 15 s) when intent_examples.jsonl changes.
"""
import collections
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(_tmp.name) / "aura.db")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import intent  # noqa: E402
import router  # noqa: E402
import voice  # noqa: E402

HELD = HERE / "intent_heldout.jsonl"
MIN_OVERALL = 0.88
MIN_PER_INTENT = 0.5  # tiny classes (4-6 phrases): a floor against a class that does not work at all


def _warm():
    intent._embed_batch(["calentar"])
    assert intent.ready() or _wait_ready(), "the head could not be built or loaded"


def _wait_ready(secs=120):
    t0 = time.time()
    while time.time() - t0 < secs:
        if intent.ready():
            return True
        time.sleep(0.5)
    return False


def _held():
    return [json.loads(line) for line in HELD.read_text(encoding="utf-8").splitlines() if line.strip()]


def _ctx_for(row):
    ctx = dict(row.get("ctx") or {})
    ctx.setdefault("busy", 1 if row["l"] in intent.NEEDS_BUSY else 0)
    return ctx


def evaluate():
    _warm()
    ok, n, conf = collections.Counter(), collections.Counter(), collections.Counter()
    for r in _held():
        c = intent.classify(r["t"], _ctx_for(r))
        n[r["l"]] += 1
        if c.label == r["l"]:
            ok[r["l"]] += 1
        else:
            conf[(r["l"], c.label, r["t"])] += 1
    return ok, n, conf


def test_data_is_clean_and_heldout_is_not_in_training():
    rows, meta = intent.load_examples()
    assert rows and meta.get("personas")
    assert {r["l"] for r in rows} == set(intent.LABELS), "every intent needs training examples"
    train = {r["t"] for r in rows}
    leaked = [r["t"] for r in _held() if r["t"] in train]
    assert not leaked, f"held-out phrases found in the training data: {leaked}"
    assert {r["lang"] for r in rows} >= {"es", "en", "pt"}


def test_heldout_accuracy_per_intent():
    ok, n, conf = evaluate()
    total = sum(n.values())
    acc = sum(ok.values()) / total
    for lab in intent.LABELS:
        if n[lab]:
            assert ok[lab] / n[lab] >= MIN_PER_INTENT, f"{lab}: {ok[lab]}/{n[lab]}"
    assert acc >= MIN_OVERALL, f"overall {acc:.3f}"


def _rule(text, **ctx):
    return router.rules(text, ctx)


def test_replay_20_12_real_utterances():
    # the video dialogue (DB ids ~1471-1570): never for her
    video = ["Soy la diosa del sol. Solo necesito meditar en silencio para recuperar todo mi poder. Nadie en esta "
             "escuela puede guiarme.",
             "Vaya, vaya, vaya, Narciso. Estás amenazando a mi alumna, soy un archimago, mago de nivel leve.",
             "Tengo un elixir que puede subirte de nivel como Mago. Entrégame a la señorita Solaria y será tuyo.",
             "Morning Star serán mías.", "porque tiene tantas ganas de morir.",
             "este duelo ¿Se atreverá a aceptarlo?", "Decano Luciano"]
    wrong = [t for t in video if (_rule(t).intent != "not_for_aura")]
    assert len(wrong) <= 1, f"video lines taken for her: {wrong}"
    # "Ya." / "bien" after an answer: nothing to do, nothing to say
    for t in ("Ya.", "bien"):
        d = _rule(t, since_said=5.0)
        assert d.intent == "chitchat" and not d.reply, (t, str(d))
    d = _rule("Artemis, bien, ¿qué tenemos aquí en la bandeja?")
    assert d.intent == "new_task", str(d)  # a question about the screen, not about her work
    d = _rule("Ya preparé el agua. Rápido, pon agua a llenar el tanque.")
    assert d.intent == "not_for_aura", str(d)
    d = _rule("Artemis, abre mi navegador")
    assert d.intent == "new_task", str(d)
    d = _rule("Sacá la ropa que te vas a tostar.")
    assert d.intent == "not_for_aura", str(d)


def test_context_decides_yes_no():
    assert _rule("sí", confirm="¿Lo hago?").intent == "confirm_yes"
    assert _rule("dale", confirm="¿Lo hago?").intent == "confirm_yes"
    assert _rule("no, mejor no", confirm="¿Lo hago?").intent == "confirm_no"
    assert _rule("go ahead", confirm="Send it?").intent == "confirm_yes"
    d = _rule("sí", asked=True, since_said=4.0)  # a bare sí answers her question: the engine continues
    assert d.intent == "new_task"
    d = _rule("ok", since_said=3.0)
    assert d.intent == "chitchat" and not d.reply


def test_barge_in_and_control_while_busy():
    tasks = [{"id": "t1", "state": "running", "text": "abre YouTube"}]
    for t in ("para", "stop", "basta ya", "cancela todo", "pare tudo"):
        assert _rule(t, busy=True, speaking=True, tasks=tasks).intent == "cancel_all", t
    assert _rule("espera un momento", busy=True, tasks=tasks).intent == "pause"
    assert _rule("¿cómo vas?", busy=True, tasks=tasks).intent == "status"
    assert _rule("más despacio", speaking=True).extra["action"] == "slower"
    assert _rule("modo manual").extra["mode"] == "manual"
    assert _rule("don't ask me anymore").extra["mode"] == "auto"
    d = _rule("what time is it?")
    assert d.intent == "quick_answer" and d.reply.startswith("It")  # answers in the user's language
    # busy and not sure: the LLM router decides, never a guess
    assert _rule("abre Gmail y luego revisa el calendario", busy=True, tasks=tasks) is None


def test_mid_conversation_the_head_never_drops_him_alone():
    """20/12: she asked «¿Quieres que la abra?», he said «Sí, ábrela, porfa» and was dropped as
    not_for_aura. In a live conversation the LLM router (with her last words) decides instead."""
    import router
    ctx = {"asked": True, "since_said": 7, "conversation": True, "last_said": "¿Quieres que la abra?"}
    for t in ("Sí, ábrela, porfa.", "sí, yo también lo vi", "Eh, ahora sí, ábrela."):
        d = router.rules(t, ctx)
        assert d is None or d.intent != "not_for_aura", (t, d)
    d = router.rules("Pedro, ¿trajiste el pan?", {})  # idle: the cheap filter still works
    assert d is not None and d.intent == "not_for_aura", d
    assert "Artemis dijo hace 7 s" in router.build_user("Sí, ábrela", ctx)


def test_people_of_the_house_come_from_settings_not_code():
    import perfil
    root = Path(intent.__file__).parent
    names = {w.lower() for n in perfil.nombres() for w in n.split() if len(w) >= 4} or {"nadie-configurado"}
    for f in root.glob("*.py"):  # Artemis's code only: tests may use real names as sample data
        low = f.read_text(errors="ignore").lower()
        for name in names:  # names live in perfil.json / personas.json, never hardcoded as "the" user
            assert name not in low, (f.name, name)
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "personas.json").write_text(json.dumps({"personas": ["Valentina"]}))
        old = intent.CONFIG_DIR
        intent.CONFIG_DIR = Path(d)
        intent._PERS.update(t=0.0, sig=None)
        try:
            assert intent.personas() == ["Valentina"]
            assert intent.persona_hits("Oye Valentina, ¿vienes?", ["Valentina"]) == (1, 1)
            assert intent.persona_hits("Dile a Valentina que abra la puerta", ["Valentina"]) == (0, 1)
        finally:
            intent.CONFIG_DIR = old
            intent._PERS.update(t=0.0, sig=None)


def test_ear_helpers_are_language_agnostic():
    _warm()
    for t in ("para", "stop", "Artemis, basta ya", "pare"):
        assert voice.is_stop(t), t
    assert not voice.is_stop("¿para qué sirve esto?")
    assert not voice.is_stop("alto contraste en la pantalla")
    assert voice.turn_budget("stop")[0] == voice.STOP_MS
    assert voice.turn_budget("eh...")[0] == voice.THINK_MS
    assert voice.turn_budget("abre YouTube y busca música.")[0] == voice.END_MS
    assert voice.turn_budget("abre YouTube y busca música", thinking=True)[0] == voice.THINK_MS
    assert voice.is_complete("Sí.") and voice.is_complete("yes") and not voice.is_complete("mmm")
    assert voice.is_stt_hallucination("zorro", "", "") and not voice.is_stt_hallucination("stop", "", "")


def test_latency_of_the_fast_path():
    _warm()
    texts = [f"abre la carpeta número {i} y busca el archivo {i * 7}" for i in range(40)]
    ms = []
    for t in texts:  # distinct texts: no cache hit, embedding included
        t0 = time.perf_counter()
        router.rules(t, {})
        ms.append((time.perf_counter() - t0) * 1000)
    med, p95 = statistics.median(ms), sorted(ms)[int(len(ms) * 0.95)]
    print(f"fast path: median {med:.1f} ms, p95 {p95:.1f} ms")
    assert sorted(ms)[len(ms) // 4] <= 30, med  # what it costs when the machine lets it run (load 25 is not her)


def test_head_cache_matches_examples():
    _warm()
    import numpy as np
    assert str(np.load(intent.CACHE_DIR / "head.npz")["sig"]) == intent._signature()


if __name__ == "__main__":
    ok, n, conf = evaluate()
    print(f"{'intent':<16}{'ok':>4}{'n':>4}   acc")
    for lab in intent.LABELS:
        if n[lab]:
            print(f"{lab:<16}{ok[lab]:>4}{n[lab]:>4}   {ok[lab] / n[lab]:.2f}")
    print(f"overall {sum(ok.values())}/{sum(n.values())} = {sum(ok.values()) / sum(n.values()):.3f}")
    print("confusions (true, predicted, text):")
    for (a, b, t), k in conf.most_common():
        print(f"  {a} -> {b}: {t}")
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except AssertionError as exc:
                fails += 1
                print("FAIL", name, exc)
    sys.exit(bool(fails))  # it used to say FAIL and end as if all was well
