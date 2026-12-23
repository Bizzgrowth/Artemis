"""Engine latency: stable cache prefix, single-call path, fallbacks, token sizes. No network, no desktop, no paid API.

A fake HTTP connection plays the LLM (SSE) and a fake desktop.run plays the tools; DeepSeek's prefix cache is
simulated on the rendered prompt (tools, then messages). AURA_DB is a temp file.

Run: /usr/bin/python3 aura/tests/test_engine_latency.py
"""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(_tmp.name) / "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import desktop  # noqa: E402
import engine  # noqa: E402
from tasks import Task  # noqa: E402

FAILS = 0


def check(name, cond, extra=""):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra else ""))


def toks(text) -> float:
    return len(text) / 3.5  # rough token count (chars / 3.5)


# ------------------------------------------------------------------ fake LLM provider
class FakeResp:
    status = 200

    def __init__(self, lines):
        self._it = iter(lines)

    def getheader(self, name, default=None):
        return "text/event-stream" if name == "Content-Type" else default

    def readline(self):
        return next(self._it, b"")

    def read(self):
        return b""


class FakeLLM:
    """Replies from a script; keeps every request body and simulates the prefix cache."""

    def __init__(self):
        self.script: list[dict] = []
        self.bodies: list[dict] = []
        self.rendered: list[str] = []
        self.usages: list[dict] = []

    @staticmethod
    def render(body: dict) -> str:  # what the provider's cache sees: tool specs first, then the messages
        return json.dumps(body["tools"], ensure_ascii=False) + "\n" + json.dumps(body["messages"], ensure_ascii=False)

    def reply(self, body: dict) -> FakeResp:
        r = self.render(body)
        best = 0
        for prev in self.rendered:  # longest common prefix with any earlier request
            n = 0
            for a, b in zip(prev, r):
                if a != b:
                    break
                n += 1
            best = max(best, n)
        self.bodies.append(body)
        self.rendered.append(r)
        hit = int(toks(r[:best]) // 64 * 64)
        total = int(toks(r))
        us = {"prompt_tokens": total, "prompt_cache_hit_tokens": hit, "prompt_cache_miss_tokens": total - hit,
              "completion_tokens": 20}
        self.usages.append(us)
        step = self.script.pop(0) if self.script else {"content": "Listo."}
        evs = []
        if step.get("content"):
            for i in range(0, len(step["content"]), 12):
                evs.append({"choices": [{"delta": {"content": step["content"][i:i + 12]}}]})
        for i, (name, args) in enumerate(step.get("calls") or []):
            evs.append({"choices": [{"delta": {"tool_calls": [{"index": i, "id": f"c{len(self.bodies)}_{i}",
                                                                "function": {"name": name,
                                                                             "arguments": json.dumps(args)}}]}}]})
        evs.append({"choices": [], "usage": us})
        lines = [f"data: {json.dumps(e)}\n".encode() for e in evs] + [b"data: [DONE]\n"]
        return FakeResp(lines)


class FakeConn:
    def __init__(self, llm):
        self.llm = llm
        self.resp = None

    def request(self, method, path, body=None, headers=None):
        self.resp = self.llm.reply(json.loads(body))

    def getresponse(self):
        return self.resp

    def close(self):
        pass


class FakePool:
    def __init__(self, llm):
        self.llm = llm

    def get(self, host, timeout=60):
        return FakeConn(self.llm)

    def put(self, c):
        pass

    def warm(self, host):
        pass


# ------------------------------------------------------------------ the rig
SNAP_LINES = [f"ventana {i}: app de escritorio Ejemplo{i} xid=0x{i:06x} «documento de prueba {i}»" for i in range(16)]
CLOCK = {"t": "10:00"}
RESULTS: dict[str, dict] = {}  # tool name -> result the fake desktop returns
CALLED: list[str] = []


def fake_run(name, args, confirm=None, task=None):
    CALLED.append(name)
    return dict(RESULTS.get(name, {"text": f"{name} hecho", "ok": True}))


def new_engine():
    llm = FakeLLM()
    events = []
    eng = engine.Engine({"DEEPSEEK_API_KEY": "test"}, {"modo": "auto"}, lambda tid, kind, data: events.append(
        (kind, data)), lambda *a: True)
    eng.pool = FakePool(llm)
    eng.post = lambda fn: fn()  # no GTK main loop: run in place
    eng._snap = (0.0, "")
    return eng, llm, events


def run_task(eng, text, tid="t1"):
    desktop.snapshot = lambda: f"Hora {CLOCK['t']}\n" + "\n".join(SNAP_LINES)
    task = Task(id=tid, text=text)
    task.state = "running"
    eng.sched.hands.last_owner = None
    CALLED.clear()
    eng._snap = (0.0, "")
    eng._loop(task)
    return task


def setup_module_fakes():
    engine.vocab = engine.memory = engine.mejoras = engine.rutinas = None
    desktop.run = fake_run
    desktop._target_xid = 0
    desktop.windows_for = lambda name, args: set()


# ------------------------------------------------------------------ tests
def test_tool_order_is_deterministic():
    base = [s["function"]["name"] for s in desktop.specs()]
    saved = dict(desktop.TOOLS)
    try:  # a tool registered late, in any order, goes to the end and does not move the others
        for n in ("zeta_nueva", "navegador", "alfa_nueva"):
            desktop.TOOLS[n] = (lambda a: None, f"{n}.", {"type": "object", "properties": {}})
        after = [s["function"]["name"] for s in desktop.specs()]
        check("tool order: core prefix unchanged by new tools", after[:len(base)] == base)
        check("tool order: late tools in fixed order", after[len(base):] == ["navegador", "alfa_nueva", "zeta_nueva"],
              str(after[len(base):]))
        a = json.dumps(desktop.specs(), sort_keys=False)
        desktop.TOOLS.pop("navegador")
        desktop.TOOLS["navegador"] = (lambda a: None, "navegador.", {"type": "object", "properties": {}})  # re-register
        check("tool order: re-registering does not reshuffle", json.dumps(desktop.specs(), sort_keys=False) == a)
    finally:
        desktop.TOOLS.clear()
        desktop.TOOLS.update(saved)


def test_prefix_stable_between_tasks():
    eng, llm, _ = new_engine()
    llm.script = [{"content": "Hola."}, {"content": "Son las diez."}]
    CLOCK["t"] = "10:00"
    run_task(eng, "hola", "t1")
    CLOCK["t"] = "10:01"  # a minute later: the clock inside the snapshot changed
    run_task(eng, "qué hora es", "t2")
    a, b = llm.rendered
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    share = n / len(b)
    check("two tasks a minute apart: shared prefix > 85% of the 2nd request", share > 0.85, f"{share:.1%}")
    check("cache hit share of the 2nd task's first call", llm.usages[1]["prompt_cache_hit_tokens"]
          / llm.usages[1]["prompt_tokens"] > 0.80, f"{llm.usages[1]['prompt_cache_hit_tokens']}/"
          f"{llm.usages[1]['prompt_tokens']}")
    sys_msg = llm.bodies[0]["messages"][0]
    check("system prompt is first and identical", sys_msg == llm.bodies[1]["messages"][0] and sys_msg["role"] == "system")
    check("no dynamic text before the user message", "10:0" not in json.dumps(llm.bodies[1]["tools"])
          and "10:0" not in sys_msg["content"])
    check("tools come before messages in the body", list(llm.bodies[0]).index("tools") < list(llm.bodies[0]).index("messages"))
    check("tool_choice stays after the static part", list(llm.bodies[0]).index("tool_choice") > list(llm.bodies[0]).index(
        "messages"))


def test_second_call_in_a_task_is_nearly_all_cached():
    eng, llm, _ = new_engine()
    llm.script = [{"calls": [("elementos", {})]}, {"content": "Hay un botón."}]
    run_task(eng, "qué botones hay", "t1")
    u = llm.usages[1]
    share = u["prompt_cache_hit_tokens"] / u["prompt_tokens"]
    check("2nd call of a task: > 90% cached", share > 0.90, f"{share:.1%}")


def test_single_call_on_success():
    eng, llm, events = new_engine()
    RESULTS.clear()
    llm.script = [{"content": "Listo, abrí YouTube.", "calls": [("abrir_web", {"url_o_busqueda": "youtube.com"})]}]
    task = run_task(eng, "abre youtube", "t1")
    check("single call: one LLM request", len(llm.bodies) == 1, str(len(llm.bodies)))
    check("single call: the tool ran", CALLED == ["abrir_web"])
    check("single call: answer is the content", task.result == "Listo, abrí YouTube." and task.state == "done",
          str(task.result))
    done = [d for k, d in events if k == "done"]
    check("single call: done event carries the answer to be spoken", bool(done) and done[-1]["answer"] == task.result)
    check("single call: nothing was spoken before the tool ran", not [1 for k, d in events if k == "say"])


def test_single_call_several_actions():
    eng, llm, _ = new_engine()
    RESULTS.clear()
    llm.script = [{"content": "Listo, volumen al 30.", "calls": [("volumen", {"accion": "fijar", "valor": "30"}),
                                                                ("media", {"accion": "pause"})]}]
    run_task(eng, "baja el volumen y pausa", "t1")
    check("single call: two independent actions in one turn", len(llm.bodies) == 1 and CALLED == ["volumen", "media"])


def test_fallback_on_tool_failure():
    eng, llm, events = new_engine()
    RESULTS.clear()
    RESULTS["abrir_web"] = {"text": "No pude abrir", "ok": False}
    llm.script = [{"content": "Listo, abrí YouTube.", "calls": [("abrir_web", {"url_o_busqueda": "youtube.com"})]},
                  {"content": "No pude abrir YouTube."}]
    task = run_task(eng, "abre youtube", "t1")
    RESULTS.clear()
    check("failure: second call happens", len(llm.bodies) == 2, str(len(llm.bodies)))
    check("failure: final answer comes from the 2nd call", task.result == "No pude abrir YouTube.", str(task.result))
    check("failure: the optimistic ack was never spoken", not [d for k, d in events if k == "say"
                                                              and "abrí" in d.get("text", "")])


def test_fallback_on_read_tool():
    eng, llm, _ = new_engine()
    RESULTS.clear()
    llm.script = [{"content": "Listo.", "calls": [("ventanas", {})]}, {"content": "Tienes dos ventanas."}]
    task = run_task(eng, "qué ventanas tengo", "t1")
    check("read tool: second call happens", len(llm.bodies) == 2)
    check("read tool: answer from 2nd call", task.result == "Tienes dos ventanas.", str(task.result))
    eng, llm, _ = new_engine()
    llm.script = [{"content": "Listo.", "calls": [("volumen", {"accion": "estado"})]}, {"content": "Está al 40."}]
    task = run_task(eng, "cómo está el volumen", "t1")
    check("read action of an action tool (volumen estado): second call", len(llm.bodies) == 2 and task.result == "Está al 40.")
    eng, llm, _ = new_engine()
    llm.script = [{"content": "Listo.", "calls": [("comando", {"comando": "ls"})]}, {"content": "Hecho."}]
    run_task(eng, "lista", "t1")
    check("tool outside the ack set (comando): second call", len(llm.bodies) == 2)


def test_fallback_when_content_empty_or_unfit():
    for label, content in (("empty", ""), ("announcement", "Voy a abrir YouTube."), ("too long", "Listo. " * 40),
                           ("ignore", "[ignorar]")):
        eng, llm, _ = new_engine()
        RESULTS.clear()
        llm.script = [{"content": content, "calls": [("abrir_web", {"url_o_busqueda": "youtube.com"})]},
                      {"content": "Abrí YouTube."}]
        # a request with a second part: the tool's own result never closes it (test_engine_lotes: when it does)
        task = run_task(eng, "abre youtube y pon el primer vídeo", "t1")
        check(f"content {label}: second call happens", len(llm.bodies) == 2, str(len(llm.bodies)))
        check(f"content {label}: answer from the 2nd call", task.result == "Abrí YouTube.", str(task.result))


def test_plain_answers_still_work():
    eng, llm, events = new_engine()
    llm.script = [{"content": "Son las diez y diez."}]
    task = run_task(eng, "qué hora es", "t1")
    check("plain answer: one call, answer kept", len(llm.bodies) == 1 and task.result == "Son las diez y diez.")
    eng, llm, _ = new_engine()
    llm.script = [{"content": "[ignorar]"}]
    task = run_task(eng, "oye Valentina", "t1")
    check("[ignorar] stays silent", task.result == "")
    # he said her name (cut from the text): the model is told it is for her (21/12 «Artemis, sí me estás escuchando
    # bien» ended in [ignorar])
    eng, llm, _ = new_engine()
    llm.script = [{"content": "Sí, te oigo."}]
    desktop.snapshot = lambda: f"Hora {CLOCK['t']}\n" + "\n".join(SNAP_LINES)
    task = Task(id="t1", text="sí me estás escuchando bien", named=True)
    task.state = "running"
    eng.sched.hands.last_owner = None
    eng._snap = (0.0, "")
    eng._loop(task)
    sent = json.dumps(llm.bodies[0], ensure_ascii=False) if llm.bodies else ""
    check("named: the model is told she was called by name", "Te llamó por tu nombre" in sent)
    eng, llm, _ = new_engine()
    llm.script = [{"content": "Son las diez."}]
    run_task(eng, "qué hora es", "t1")
    check("not named: no such note", "Te llamó por tu nombre" not in json.dumps(llm.bodies[0], ensure_ascii=False))


def test_claude_source_never_closes_early():
    eng, llm, _ = new_engine()
    RESULTS.clear()
    llm.script = [{"content": "Listo.", "calls": [("abrir_web", {"url_o_busqueda": "x.com"})]}, {"content": "No puedo."}]
    task = Task(id="t9", text="abre x", source="claude")
    task.state = "running"
    desktop.snapshot = lambda: "Hora"
    eng._loop(task)
    check("claude-sourced task: action refused, second call, no hands", len(llm.bodies) == 2 and "abrir_web" not in CALLED)


def test_loop_guards_keep_working():
    eng, llm, _ = new_engine()
    RESULTS.clear()
    RESULTS["elementos"] = {"text": "igual", "ok": True}
    llm.script = [{"calls": [("elementos", {})]} for _ in range(5)] + [{"content": "Nada nuevo."}]
    task = run_task(eng, "mira", "t1")
    check("same read result twice triggers wrap-up (<= 4 calls)", len(llm.bodies) <= 4 and task.state == "done",
          str(len(llm.bodies)))
    RESULTS.clear()


def test_token_sizes():
    sp = engine.system_prompt()
    specs = desktop.specs()
    sizes = sorted(((len(json.dumps(s, ensure_ascii=False, separators=(",", ":"))), s["function"]["name"])
                    for s in specs), reverse=True)
    tools_chars = sum(c for c, _ in sizes)
    print(f"  system prompt: {len(sp)} chars ~ {toks(sp):.0f} tokens")
    print(f"  tool specs: {len(specs)} tools, {tools_chars} chars ~ {toks('x' * tools_chars):.0f} tokens")
    print("  top tool specs: " + ", ".join(f"{n} {c / 3.5:.0f}" for c, n in sizes[:6]))
    print(f"  static prefix total ~ {toks(sp) + tools_chars / 3.5:.0f} tokens")
    # Before: system 6081 chars, tools 10896. +230 navegador rule, +210 verify-before-claiming rule, +100 identity from perfil.json (20/12). Tools +90: virtual desktops in ventana (20/12). +140 autoplay rule (20/12). +60 feminine rule. +50 medios rule. +60 own project path.
    # +134 (21/12): elementos/leer read any window, games too (local OCR), and the app's interface, not its files/chat;
    # Linux's SISTEMA line («Linux (Cinnamon, X11)») is 14 chars longer than «Windows»
    check("system prompt not larger than before + the one-call rule (<= 7420 chars)", len(sp) <= 7420, str(len(sp)))  # +20 (23/12): pulsar/escribir con nombre= where pulsar takes it (engine.BY_NAME)  # +140 «vamos a ver», +70 creators only when asked (20/12)
    # +23 (20/12): comando admin=si, run as administrator through UAC / pkexec (the system asks the user)
    lim = 11570  # 23/12: pulsar/escribir nombre= and senalar ventana= (+130): a click or a field by name without a model turn first;  mejora accion=mostrar (+8, the agents window); señalar icono= and dibujar elemento=xid (+30), its own mejora m1; Linux 2.1 tool wording (+25); 20/12: comando admin=si (+23) and the Windows wording of comando / install texts; +251 paralelo; +36 archivos contiene= (21/12)
    check(f"tool specs not larger than before (<= {lim} chars)", tools_chars <= lim, str(tools_chars))
    check("safety rules still in the prompt", all(k in sp for k in ("[ignorar]", "No pidas permiso", "privado",
                                                                  "Nunca ctrl+w", "nunca «el usuario dice»", "manual")))


if __name__ == "__main__":
    setup_module_fakes()
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} raised {type(exc).__name__}: {exc}", False)
    print("FAILS:", FAILS)
    sys.exit(1 if FAILS else 0)
