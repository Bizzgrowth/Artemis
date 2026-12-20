"""Providers and the mix: Gemini's thought signatures go back with their tool calls, prices for every default model,
the escalation to a more capable model (after N steps or N failed tools, then it stays), and the bench runner's
provider/model/mix options with its key loader (never prints a key). No network, no desktop, no paid API: the fake
LLM and fake desktop of test_engine_latency. AURA_DB is a temp file.

Run: /usr/bin/python3 aura/tests/test_engine_proveedores.py
"""
import json
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_engine_latency as L  # noqa: E402  (sets AURA_DB to a temp file before anything imports store)

import desktop  # noqa: E402
import engine  # noqa: E402

check = L.check
BANCO = Path(__file__).resolve().parents[1] / "banco"


def fresh(settings=None, env=None):
    L.RESULTS.clear()
    eng, llm, events = L.new_engine()
    eng.settings.update(settings or {})
    if env is not None:
        eng.env = env
    return eng, llm


# ------------------------------------------------------------------ Gemini: thought signatures
def test_sse_keeps_thought_signature():
    sig = {"google": {"thought_signature": "c2ln"}}
    evs = [{"choices": [{"delta": {"tool_calls": [{"id": "a", "type": "function", "extra_content": sig,
                                                   "function": {"name": "abrir_app", "arguments": "{\"nombre\":\"x\"}"}}]}}]},
           {"choices": [{"delta": {"tool_calls": [{"id": "b", "type": "function",
                                                   "function": {"name": "abrir_app", "arguments": "{\"nombre\":\"y\"}"}}]}}]},
           {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}]
    msg = engine.read_sse([f"data: {json.dumps(e)}".encode() for e in evs] + [b"data: [DONE]"])
    calls = msg.get("tool_calls") or []
    check("gemini: two index-less calls stay two calls", len(calls) == 2 and [c["id"] for c in calls] == ["a", "b"],
          str(calls))
    check("gemini: the signature stays on its call", calls[0].get("extra_content") == sig
          and "extra_content" not in calls[1], str(calls))


class SigLLM(L.FakeLLM):
    """A fake Gemini: the first tool call of each response carries a thought signature."""

    def reply(self, body):
        resp = super().reply(body)
        lines = []
        for raw in resp._it:
            line = raw.decode()
            if line.startswith("data: {") and "tool_calls" in line:
                ev = json.loads(line[6:])
                for tc in ev["choices"][0]["delta"]["tool_calls"]:
                    if tc["index"] == 0:
                        tc["extra_content"] = {"google": {"thought_signature": f"sig{len(self.bodies)}"}}
                line = f"data: {json.dumps(ev)}\n"
            lines.append(line.encode())
        return L.FakeResp(lines)


def test_signature_goes_back_with_the_call():
    eng, _ = fresh()
    llm = SigLLM()
    eng.pool = L.FakePool(llm)
    llm.script = [{"calls": [("leer", {"ventana": "Notas"})]}, {"content": "Dice hola."}]
    L.run_task(eng, "¿qué dicen las notas?")
    sent = [m for m in llm.bodies[1]["messages"] if m.get("role") == "assistant" and m.get("tool_calls")]
    check("gemini: the next request repeats the call with its signature", bool(sent)
          and sent[-1]["tool_calls"][0].get("extra_content") == {"google": {"thought_signature": "sig1"}}, str(sent))


def test_unsigned_calls_get_the_stand_in():
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "a", "type": "function", "function": {"name": "x", "arguments": "{}"}},
                {"id": "b", "type": "function", "function": {"name": "y", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "a", "content": "ok"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c", "type": "function", "function": {"name": "x", "arguments": "{}"},
                 "extra_content": {"google": {"thought_signature": "real"}}}]}]
    before = json.dumps(msgs)
    body = engine.Engine._body("gemini-3.8-flash", engine.PROVIDERS["gemini"], msgs)
    sent = [m for m in body["messages"] if m.get("tool_calls")]
    check("gemini: an unsigned response gets the stand-in on its first call",
          sent[0]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == engine.NO_SIGNATURE
          and "extra_content" not in sent[0]["tool_calls"][1], str(sent[0]))
    check("gemini: a real signature is kept", sent[1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"]
          == "real")
    check("gemini: the task's messages are not changed", json.dumps(msgs) == before)
    body = engine.Engine._body("deepseek-flash", engine.PROVIDERS["deepseek"], msgs)
    check("deepseek: messages go as they are", body["messages"] is msgs)


# ------------------------------------------------------------------ prices
def test_prices():
    missing = [p["model"] for p in engine.PROVIDERS.values() if p["model"] not in engine.PRICES]
    check("prices: every provider's default model has a price", not missing, str(missing))
    for model in ("deepseek-v4-pro", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
        check(f"prices: {model} priced", model in engine.PRICES)
    us = {"prompt_tokens": 1_000_000, "prompt_cache_hit_tokens": 900_000, "completion_tokens": 100_000}
    c = engine.cost_of("deepseek-flash", us)
    p = engine.PRICES["deepseek-flash"]
    check("prices: cache hits and misses priced apart", abs(c - (0.1 * p[0] + 0.9 * p[1] + 0.1 * p[2])) < 1e-6, str(c))
    gem = {"prompt_tokens": 1000, "prompt_tokens_details": {"cached_tokens": 400}, "completion_tokens": 10}
    p = engine.PRICES["gemini-3.8-flash"]
    check("prices: Gemini's cached_tokens count as hits",
          abs(engine.cost_of("gemini-3.8-flash", gem) - (600 * p[0] + 400 * p[1] + 10 * p[2]) / 1e6) < 1e-9)


# ------------------------------------------------------------------ the mix (escalation)
MIX = {"engine": {"provider": "deepseek", "escalate": {"provider": "deepseek", "model": "deepseek-v4-pro",
                                                       "after_steps": 2, "after_fails": 2}}}


def test_escalation_config():
    eng, _ = fresh()
    check("mix: default follows engine.ESCALATE", (eng.escalation() is None) == (engine.ESCALATE is None))
    eng, _ = fresh(MIX)
    e = eng.escalation()
    check("mix: configured -> capable model, its key, thresholds", e is not None and e[0] == "deepseek"
          and e[2] == "deepseek-v4-pro" and e[3] == "test" and e[4:] == (2, 2), str(e))
    eng, _ = fresh({"engine": {"provider": "deepseek", "escalate": False}})
    check("mix: escalate False turns it off", eng.escalation() is None)
    eng, _ = fresh({"engine": {"provider": "deepseek", "escalate": {"model": "deepseek-flash"}}})
    check("mix: the same model as the main one is no mix", eng.escalation() is None)
    eng, _ = fresh({"engine": {"provider": "deepseek", "escalate": {"provider": "gemini"}}},
                   env={"DEEPSEEK_API_KEY": "test"})
    check("mix: no key for the capable provider -> no mix", eng.escalation() is None)
    eng, _ = fresh({"engine": {"provider": "deepseek", "escalate": {"provider": "nadie"}}})
    check("mix: unknown provider -> no mix", eng.escalation() is None)


def test_escalates_after_steps_and_stays():
    eng, llm = fresh(MIX)
    llm.script = [{"calls": [("elementos", {"ventana": "Calculadora"})]},
                  {"calls": [("pulsar", {"id": "1"})]},
                  {"calls": [("pulsar", {"id": "2"})]},
                  {"content": "Da 42."}]
    task = L.run_task(eng, "suma 12 más 30 en la calculadora")
    models = [b["model"] for b in llm.bodies]
    check("mix: two fast steps, then the capable model to the end",
          models == ["deepseek-flash", "deepseek-flash", "deepseek-v4-pro", "deepseek-v4-pro"], str(models))
    check("mix: the task still finishes with its answer", task.result == "Da 42.", str(task.result))


def test_short_task_stays_fast():
    eng, llm = fresh(MIX)
    llm.script = [{"calls": [("leer", {"ventana": "Notas"})]}, {"content": "Dice hola."}]
    L.run_task(eng, "¿qué dicen las notas?")
    check("mix: a two-step task never leaves the fast model",
          [b["model"] for b in llm.bodies] == ["deepseek-flash", "deepseek-flash"], str([b["model"] for b in llm.bodies]))


def test_escalates_after_failures():
    eng, llm = fresh({"engine": {**MIX["engine"], "escalate": {**MIX["engine"]["escalate"], "after_steps": 9}}})
    L.RESULTS["leer"] = {"text": "No encontré esa ventana.", "ok": False}
    L.RESULTS["elementos"] = {"text": "No hay ninguna ventana «Bloc».", "ok": False}  # different: no loop guard
    llm.script = [{"calls": [("leer", {"ventana": "Notas"}), ("elementos", {"ventana": "Bloc"})]},
                  {"content": "No encuentro las notas."}]
    L.run_task(eng, "¿qué dicen las notas?")
    models = [b["model"] for b in llm.bodies]
    check("mix: two failed tools move the task up", models == ["deepseek-flash", "deepseek-v4-pro"], str(models))


def test_no_mix_no_change():
    eng, llm = fresh({"engine": {"provider": "deepseek", "escalate": False}})
    llm.script = [{"calls": [("elementos", {"ventana": "Calculadora"})]}, {"calls": [("pulsar", {"id": "1"})]},
                  {"calls": [("pulsar", {"id": "2"})]}, {"content": "Da 42."}]
    L.run_task(eng, "suma 12 más 30 en la calculadora")
    check("no mix: every call on the main model", {b["model"] for b in llm.bodies} == {"deepseek-flash"})


# ------------------------------------------------------------------ the bench runner's options
def test_runner_options_and_keys():
    sys.path.insert(0, str(BANCO))
    import correr
    a = types.SimpleNamespace(proveedor="gemini", modelo="gemini-3.8-flash", mezcla=None, mezcla_pasos=0)
    check("runner: provider and model go to settings", correr.ajustes_motor(a) == {"provider": "gemini",
                                                                                 "model": "gemini-3.8-flash"})
    a = types.SimpleNamespace(proveedor="deepseek", modelo=None, mezcla="deepseek:deepseek-v4-pro", mezcla_pasos=5)
    check("runner: --mezcla proveedor:modelo and --mezcla-pasos", correr.ajustes_motor(a) == {
        "provider": "deepseek", "escalate": {"provider": "deepseek", "model": "deepseek-v4-pro", "after_steps": 5}})
    a = types.SimpleNamespace(proveedor="deepseek", modelo=None, mezcla="no", mezcla_pasos=0)
    check("runner: --mezcla no turns the mix off", correr.ajustes_motor(a)["escalate"] is False)
    with tempfile.TemporaryDirectory() as d:
        env = Path(d) / ".env"
        env.write_text("# comentario\nA_API_KEY=\"uno\"\nB_API_KEY=\nC_API_KEY='tres'\nOTRA=x\n", encoding="utf-8")
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = correr.claves_api(env)
        check("runner: only the non-empty *_API_KEY, quotes stripped", {k: v for k, v in got.items()
                                                                       if k in ("A_API_KEY", "B_API_KEY", "C_API_KEY")}
              == {"A_API_KEY": "uno", "C_API_KEY": "tres"}, str(sorted(got)))
        check("runner: the key loader prints nothing", out.getvalue() == "")


if __name__ == "__main__":
    L.setup_module_fakes()
    desktop._resolve = lambda args: (None, "")
    desktop._element = lambda args: (None, None, "sin elementos")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} raised {type(exc).__name__}: {exc}", False)
    print("FAILS:", L.FAILS)
    sys.exit(1 if L.FAILS else 0)
