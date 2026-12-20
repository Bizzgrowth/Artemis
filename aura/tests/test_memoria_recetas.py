"""Memoria «recetas»: what solved a request is kept (tool calls, user-specific parts as slots). The same request
made only of safe acts is replayed by the engine WITHOUT the model (each step through the same mode policy,
checked; the first difference falls back to the model with what was done); a close one gets a one-line hint.
Measures the model calls saved. No network, no desktop, no paid API: a fake LLM (SSE) and a fake desktop.run
play the model and the tools (the pattern of test_engine_latency.py). AURA_DB is a temp file; without the e5
model the words fallback decides.

Run: /usr/bin/python3 aura/tests/test_memoria_recetas.py
"""
import json
import os
import shutil
import statistics
import sys
import tempfile
import time

_TMP = tempfile.mkdtemp()
os.environ["AURA_DB"] = os.path.join(_TMP, "aura.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import desktop  # noqa: E402
import engine  # noqa: E402
import memory  # noqa: E402
import store  # noqa: E402
from tasks import Task  # noqa: E402

FAILS = 0
memory.EMB.failed = "pruebas: sin modelo de embeddings"  # never start (or download) the e5 worker here
memory.attach()


def check(name, cond, extra=""):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra else ""))


def settle():
    store.flush(2)
    for _ in range(200):
        if memory._OBS.q.empty():
            break
        time.sleep(0.01)
    time.sleep(0.05)
    store.flush(2)


# ------------------------------------------------------------------ fake LLM provider (as test_engine_latency)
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
    def __init__(self):
        self.script: list[dict] = []
        self.bodies: list[dict] = []

    def reply(self, body: dict) -> FakeResp:
        self.bodies.append(body)
        n = int(len(json.dumps(body, ensure_ascii=False)) / 3.5)
        us = {"prompt_tokens": n, "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": n, "completion_tokens": 20}
        step = self.script.pop(0) if self.script else {"content": "Listo."}
        evs = []
        if step.get("content"):
            evs.append({"choices": [{"delta": {"content": step["content"]}}]})
        for i, (name, args) in enumerate(step.get("calls") or []):
            evs.append({"choices": [{"delta": {"tool_calls": [{"index": i, "id": f"c{len(self.bodies)}_{i}",
                                                                "function": {"name": name,
                                                                             "arguments": json.dumps(args)}}]}}]})
        evs.append({"choices": [], "usage": us})
        return FakeResp([f"data: {json.dumps(e)}\n".encode() for e in evs] + [b"data: [DONE]\n"])


class FakeConn:
    def __init__(self, llm):
        self.llm, self.resp = llm, None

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
CALLED: list[tuple] = []
FAIL_NEXT: dict[str, str] = {}  # tool name -> error text (once)


def fake_run(name, args, confirm=None, task=None):
    CALLED.append((name, dict(args)))
    if name in FAIL_NEXT:
        return {"text": FAIL_NEXT.pop(name), "ok": False}
    if name == "archivos" and args.get("buscar"):
        return {"text": f"1 resultado(s):\n{VENTAS}", "ok": True}
    if name == "archivos" and args.get("abrir"):
        return {"text": f"Abrí {args['abrir']}.", "ok": True}
    return {"text": f"{name} hecho", "ok": True}


CONFIRMS: list[str] = []
ANSWER = {"ok": True}


def confirm(summary, reply, tid, info=None):
    CONFIRMS.append(summary)
    reply(ANSWER["ok"])


def new_engine(mode="auto"):
    llm = FakeLLM()
    eng = engine.Engine({"DEEPSEEK_API_KEY": "test"}, {"modo": mode}, lambda tid, kind, data: None, confirm)
    eng.pool = FakePool(llm)
    eng.post = lambda fn: fn()
    return eng, llm


N = [0]


def run(eng, text, source="voice"):
    N[0] += 1
    task = Task(id=f"t{N[0]}", text=text, source=source)
    task.state = "running"
    eng._snap = (0.0, "")
    CALLED.clear()
    t0 = time.perf_counter()
    eng._run(task)
    task.ms = (time.perf_counter() - t0) * 1000
    settle()
    return task


def user_msg(body) -> str:
    return next(m["content"] for m in body["messages"] if m["role"] == "user" and "[Estado del escritorio" in
                str(m["content"]))


def setup():
    global VENTAS
    engine.vocab = engine.mejoras = engine.rutinas = None
    engine.memory = memory
    desktop.run = fake_run
    desktop.snapshot = lambda: "Hora 10:00\nventana 1: app de escritorio Ejemplo xid=0x000001"
    desktop._target_xid = 0
    desktop.windows_for = lambda name, args: set()
    os.makedirs(os.path.join(_TMP, "Documentos"), exist_ok=True)
    VENTAS = os.path.join(_TMP, "Documentos", "Ventas_2026.xlsx")
    with open(VENTAS, "w") as f:
        f.write("x")


VENTAS = ""
MEASURE: dict = {}


# ------------------------------------------------------------------ tests
def test_exact_replay_without_the_model():
    eng, llm = new_engine()
    llm.script = [{"calls": [("archivos", {"buscar": "ventas"})]}, {"calls": [("archivos", {"abrir": VENTAS})]},
                  {"content": "Listo, abrí el informe de ventas."}]
    t1 = run(eng, "abre el informe de ventas")
    first_calls = len(llm.bodies)
    rec = store.query("SELECT * FROM recipes WHERE tmpl = 'abre el informe de ventas'")
    check("1st time: the model needed 3 calls", first_calls == 3 and t1.result == "Listo, abrí el informe de ventas.",
          f"{first_calls} {t1.result}")
    check("recipe saved: only the act (the search was how she found it), with its model calls",
          rec and json.loads(rec[0]["steps"]) == [["archivos", {"abrir": VENTAS}]] and rec[0]["llm_calls"] == 3,
          str(rec and (rec[0]["steps"], rec[0]["llm_calls"])))
    t2 = run(eng, "Abre el informe de ventas, por favor")
    check("2nd time: replayed with 0 model calls", len(llm.bodies) == first_calls, str(len(llm.bodies)))
    check("2nd time: the same act ran once", [c[0] for c in CALLED] == ["archivos"], str(CALLED))
    check("2nd time: answer from the recipe", t2.result == "Listo, abrí el informe de ventas." and t2.state == "done",
          str(t2.result))
    ev = store.query("SELECT data FROM events WHERE kind = 'replay' ORDER BY id DESC LIMIT 1")
    check("replay event counts the model calls saved", ev and ev[0]["data"]["ok"] and ev[0]["data"]["saved_calls"] == 3,
          str(ev))
    MEASURE["exact"] = {"llm_before": first_calls, "llm_after": 0, "ms_replay": round(t2.ms, 1)}
    print(f"  medido: 1ª vez {first_calls} llamadas al modelo; repetida 0 llamadas, {t2.ms:.1f} ms (tools falsas)")


def test_first_difference_falls_back_to_the_model():
    eng, llm = new_engine()
    FAIL_NEXT["archivos"] = "No pude abrirlo: el archivo está bloqueado por otro programa."
    llm.script = [{"content": "No pude abrir el informe: está bloqueado por otro programa."}]
    t = run(eng, "abre el informe de ventas")
    check("fallback: the model was called once, after the failed step", len(llm.bodies) == 1, str(len(llm.bodies)))
    msgs = llm.bodies[0]["messages"] if llm.bodies else []
    tool_msgs = [m for m in msgs if m["role"] == "tool"]
    check("fallback: the model sees the replayed call and its failure", tool_msgs and tool_msgs[0]["tool_call_id"] ==
          "receta_0" and "bloqueado" in tool_msgs[0]["content"], str(tool_msgs))
    check("fallback: told to go on from there", "[Memoria] Repetí lo que funcionó" in str(msgs[-1]["content"]))
    check("fallback: answer from the model", "bloqueado" in (t.result or ""), str(t.result))
    rec = store.query("SELECT replay, fails FROM recipes WHERE tmpl = 'abre el informe de ventas'")[0]
    check("fallback: that recipe is not replayed again until it works again", rec["replay"] == 0 and rec["fails"] == 1,
          str(rec))
    eng, llm = new_engine()
    llm.script = [{"calls": [("archivos", {"abrir": VENTAS})]}, {"content": "Listo, abrí el informe de ventas."}]
    run(eng, "abre el informe de ventas")
    check("demoted recipe: the model is used (no replay)", len(llm.bodies) == 2, str(len(llm.bodies)))
    check("demoted recipe: still given as a hint", "Lo resolviste así antes" in user_msg(llm.bodies[0]),
          user_msg(llm.bodies[0])[:300])
    rec = store.query("SELECT replay, ok FROM recipes WHERE tmpl = 'abre el informe de ventas'")[0]
    check("it worked again: replay allowed again", rec["replay"] == 1, str(rec))


def test_slots_fill_the_new_values():
    eng, llm = new_engine()
    llm.script = [{"content": "Listo, busqué gatos en YouTube.",
                   "calls": [("abrir_web", {"url_o_busqueda": "youtube.com/results?search_query=gatos"})]}]
    run(eng, "abre youtube y busca gatos")
    rec = store.query("SELECT tmpl FROM recipes WHERE request LIKE '%gatos%'")
    check("template keeps the site, the search words are a slot", rec and rec[0]["tmpl"] == "abre youtube y busca {0}",
          str(rec))
    n = len(llm.bodies)
    t = run(eng, "abre youtube y busca perros negros")
    check("slot replay: 0 model calls", len(llm.bodies) == n, str(len(llm.bodies) - n))
    check("slot replay: the new words in the URL", CALLED == [("abrir_web", {"url_o_busqueda":
                                                                           "youtube.com/results?search_query=perros+negros"})],
          str(CALLED))
    check("slot replay: the answer says the new words", t.result == "Listo, busqué perros negros en YouTube.",
          str(t.result))
    t = run(eng, "abre netflix y busca perros")
    check("other literal words (netflix): no replay", len(llm.bodies) == n + 1, str(len(llm.bodies) - n))


def test_volume_number_slot():
    eng, llm = new_engine()
    llm.script = [{"content": "Listo, volumen al 30.", "calls": [("volumen", {"accion": "fijar", "valor": 30})]}]
    run(eng, "pon el volumen al 30")
    n = len(llm.bodies)
    t = run(eng, "pon el volumen al 55")
    check("number slot: replayed with the new level", len(llm.bodies) == n and
          CALLED == [("volumen", {"accion": "fijar", "valor": 55})] and t.result == "Listo, volumen al 55.",
          f"{CALLED} {t.result}")


def test_context_dependent_requests_are_not_replayed():
    eng, llm = new_engine()
    llm.script = [{"content": "Listo, lo abrí otra vez.", "calls": [("archivos", {"abrir": VENTAS})]}]
    run(eng, "ábrelo otra vez")
    check("«ábrelo otra vez» names nothing: no recipe", not store.query(
        "SELECT 1 FROM recipes WHERE tmpl = 'abrelo otra vez'"))
    llm.script = [{"content": "Listo, maximicé la ventana.", "calls": [("ventana", {"accion": "maximizar",
                                                                                   "ventana": "Google Chrome"})]}]
    run(eng, "maximiza la ventana")
    n = len(llm.bodies)
    llm.script = [{"content": "Listo."}]
    run(eng, "maximiza la ventana")
    check("«la ventana» meant the one in front then: not replayed on another", len(llm.bodies) == n + 1,
          str(len(llm.bodies) - n))
    llm.script = [{"content": "Listo, siguiente: ahora suena Bohemian Rhapsody de Queen.",
                   "calls": [("media", {"accion": "siguiente"})]}]
    run(eng, "pon la siguiente canción")
    n = len(llm.bodies)
    t = run(eng, "pon la siguiente canción")
    check("replay never repeats what she read that time (the old song name)", len(llm.bodies) == n
          and t.result == "Listo.", str(t.result))


def test_unsafe_recipes_are_only_hints():
    eng, llm = new_engine()
    llm.script = [{"calls": [("abrir_web", {"url_o_busqueda": "web.whatsapp.com"})]},
                  {"calls": [("elementos", {"filtro": "Ana"})]}, {"calls": [("pulsar", {"id": 5})]},
                  {"calls": [("escribir", {"id": 9, "texto": "hola", "enter": "si"})]},
                  {"content": "Listo, le mandé hola a Ana."}]
    run(eng, "mándale hola a Ana por WhatsApp")
    n = len(llm.bodies)
    llm.script = [{"content": "Listo, le mandé hola a Ana."}]
    run(eng, "mándale hola a Ana por WhatsApp")
    check("sending a message is never replayed: the model decides", len(llm.bodies) == n + 1, str(len(llm.bodies) - n))
    um = user_msg(llm.bodies[-1])
    check("…but it gets the hint, element ids marked as changing", "Lo resolviste así antes" in um and "pulsar(id=…)" in um
          and "escribir(id=…, texto=hola, enter=si)" in um, um[:400])
    tok = len(um.split("[Memoria]")[1].split("[Estado")[0]) / 3.5 if "[Memoria]" in um else 0
    print(f"  bloque de memoria de esta tarea: ~{tok:.0f} tokens")


def test_same_mode_rules_and_claude():
    eng, llm = new_engine("manual")
    CONFIRMS.clear()
    ANSWER["ok"] = True
    n = len(llm.bodies)
    t = run(eng, "abre el informe de ventas")
    check("manual mode: the replayed step asks like any call, and runs", len(CONFIRMS) == 1 and len(llm.bodies) == n
          and t.result == "Listo, abrí el informe de ventas.", f"{CONFIRMS} {t.result}")
    CONFIRMS.clear()
    ANSWER["ok"] = False
    llm.script = [{"content": "Vale, no lo abro."}]
    t = run(eng, "abre el informe de ventas")
    ANSWER["ok"] = True
    check("manual mode, «no»: nothing ran, the model answers", len(CONFIRMS) == 1 and not CALLED
          and len(llm.bodies) == n + 1 and t.result == "Vale, no lo abro.", f"{CALLED} {t.result}")
    eng, llm = new_engine()
    llm.script = [{"calls": [("archivos", {"abrir": VENTAS})]}, {"content": "Listo."}]
    run(eng, "abre el informe de ventas")  # it works again (replay allowed again)
    eng, llm = new_engine()
    llm.script = [{"content": "Solo puedo mirar."}]
    run(eng, "abre el informe de ventas", source="claude")
    check("a message from Claude Code is never replayed", len(llm.bodies) == 1 and not CALLED, str(CALLED))


def test_fresco_and_correction():
    eng, llm = new_engine()
    memory.fresco()
    llm.script = [{"content": "¿Qué informe?"}]
    run(eng, "abre el informe de ventas")
    check("after fresco: no replay", len(llm.bodies) == 1 and not CALLED, str(CALLED))
    check("after fresco: no hint", "Lo resolviste" not in user_msg(llm.bodies[0]))
    memory.restaurar_fresco()
    eng, llm = new_engine()
    run(eng, "abre el informe de ventas")
    check("restaurar_fresco: replayed again", len(llm.bodies) == 0 and CALLED, str(CALLED))
    # the user corrects what she did: that task's recipe is no longer used
    eng, llm = new_engine()
    llm.script = [{"content": "Listo, abrí Spotify.", "calls": [("abrir_app", {"nombre": "spotify"})]}]
    run(eng, "pon música para trabajar")
    store.event("utterance", {"for_aura": True, "text": "no, eso no, quería la lista de YouTube"},
                "no, eso no, quería la lista de YouTube")
    settle()
    rec = store.query("SELECT active FROM recipes WHERE tmpl = 'pon musica para trabajar'")
    check("corrected task: its recipe is made inactive (kept)", rec and rec[0]["active"] == 0, str(rec))
    llm.script = [{"content": "¿Qué música?"}]
    n = len(llm.bodies)
    run(eng, "pon música para trabajar")
    check("corrected task: never replayed", len(llm.bodies) == n + 1, str(len(llm.bodies) - n))


def test_prompt_block_and_speed():
    for i in range(600):
        memory.record_recipe(f"abre el proyecto número {i} del cliente {i % 41}",
                             [{"name": "abrir_web", "args": {"url_o_busqueda": f"crm{i}.example.com"}, "ok": True}],
                             "Listo.", f"x:{i}", 2, wait=5)
    memory.remember("Para «abre el informe de ventas»: abrir_app(excel) falló (no abre .xlsx viejos); funcionó "
                    "archivos(abrir=…)", "lesson", source="prueba")
    store.flush(5)
    q = "abre el informe de ventas"
    for _ in range(3):
        memory.context_for(q)
    tr, tc = [], []
    for _ in range(15):
        memory._RECIPE_CACHE.clear()
        t0 = time.perf_counter()
        memory.recipe_for(q)
        tr.append((time.perf_counter() - t0) * 1000)
        memory._RECIPE_CACHE.clear()
        t0 = time.perf_counter()
        block = memory.context_for(q)
        tc.append((time.perf_counter() - t0) * 1000)
    check("recipe_for warm < 30 ms among 600+ recipes (median)", statistics.median(tr) < 30,
          f"{statistics.median(tr):.1f} ms")
    check("context_for warm < 30 ms (median)", statistics.median(tc) < 30, f"{statistics.median(tc):.1f} ms")
    check("block within its budget (300 tokens)", len(block) / 3.5 <= 300, f"~{len(block) / 3.5:.0f} tokens")
    print("  ejemplo de bloque:\n    " + block.replace("\n", "\n    "))
    print(f"  ~{len(block) / 3.5:.0f} tokens ({len(block)} caracteres)")
    print("  ahorro total:", memory.savings())
    s = memory.savings()
    check("savings() counts replays and model calls saved", s.get("repeticiones", 0) >= 4
          and s.get("llamadas_ahorradas", 0) >= 4, str(s))


def test_vector_path_with_stand_in_embedder():
    if memory.np is None:
        print("  (sin numpy: se salta)")
        return
    np = memory.np

    def vec(text):
        v = np.zeros(64, dtype="<f4")
        for w in memory._content_words(text):
            v[hash(w) % 64] += 1
        n = float(np.linalg.norm(v)) or 1.0
        return v / n

    saved = memory.EMB.query_vec, memory.EMB.submit
    memory.EMB.query_vec = lambda text, wait: vec(text)
    memory.EMB.submit = lambda texts, cb=None: (cb(np.vstack([vec(t) for t in texts])) if cb else None, [None])[1]
    try:
        rid = memory.record_recipe("enciende la luz del estudio", [{"name": "abrir_app", "args": {"nombre": "Hue"},
                                                                     "ok": True}], "Listo.", "v:1", 2, wait=5)
        top = memory._INDEX.top("recipe", vec("enciende la luz del estudio ya"), 3)
        check("vector index: the recipe is found by meaning", top and int(top[0][0]) == rid, str(top))
        r = memory.recipe_for("luz del estudio enciende ya")
        check("vector + words: a reordered request gets the hint (not a replay)", r and r["id"] == rid and not r["exact"],
              str(r and (r["id"], r["exact"])))
    finally:
        memory.EMB.query_vec, memory.EMB.submit = saved


if __name__ == "__main__":
    print("embeddings:", "palabras (sin modelo e5)" if memory.EMB.failed else "e5")
    setup()
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} raised {type(exc).__name__}: {exc}", False)
    print("medidas:", json.dumps(MEASURE, ensure_ascii=False))
    store._S.close()
    shutil.rmtree(_TMP, ignore_errors=True)
    print("FAILS:", FAILS)
    sys.exit(1 if FAILS else 0)
