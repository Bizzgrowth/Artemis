"""Fewer model calls per task: several tool calls in one response (hands in order, reads at once), the single-call
path on more tools, the progress-aware step limit, history seeding after a start, and the cold-start warm-up.
No network, no desktop, no paid API: the fake LLM and fake desktop of test_engine_latency. AURA_DB is a temp file.

Run: /usr/bin/python3 aura/tests/test_engine_lotes.py
"""
import sys
import threading
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_engine_latency as L  # noqa: E402  (sets AURA_DB to a temp file before anything imports store)

import desktop  # noqa: E402
import engine  # noqa: E402
import store  # noqa: E402
from tasks import Task  # noqa: E402

check = L.check
DELAY: dict[str, float] = {}  # tool name -> seconds it takes
TIMES: list[tuple[str, float, float]] = []  # (tool, start, end)


def timed_run(name, args, confirm=None, task=None):
    t0 = time.monotonic()
    time.sleep(DELAY.get(name, 0.0))
    res = L.fake_run(name, args, confirm, task)
    TIMES.append((name, t0, time.monotonic()))
    return res


def fresh():
    L.RESULTS.clear()
    DELAY.clear()
    TIMES.clear()
    return L.new_engine()


def tool_msgs(task):
    return [m for m in task.messages if m.get("role") == "tool"]


# ------------------------------------------------------------------ several actions per response
def test_batch_hands_in_order_and_one_call():
    eng, llm, _ = fresh()
    llm.script = [{"calls": [("elementos", {"ventana": "Formulario"})]},
                  {"content": "Listo, guardé el nombre Dayanne.",
                   "calls": [("escribir", {"id": "18", "texto": "Dayanne"}), ("pulsar", {"id": "22"})]}]
    task = L.run_task(eng, "pon el nombre Dayanne y pulsa guardar")
    check("form: elementos, then escribir+pulsar in one response = 2 model calls", len(llm.bodies) == 2,
          str(len(llm.bodies)))
    check("form: tools ran in order", L.CALLED == ["elementos", "escribir", "pulsar"], str(L.CALLED))
    check("form: the ack is the answer", task.result == "Listo, guardé el nombre Dayanne.", str(task.result))


def test_batch_stops_hands_after_a_failure():
    eng, llm, _ = fresh()
    L.RESULTS["escribir"] = {"text": "No pude poner el cursor en «Nombre»; no escribí nada.", "ok": False}
    llm.script = [{"content": "Listo, guardado.", "calls": [("escribir", {"id": "18", "texto": "Dayanne"}),
                                                            ("pulsar", {"id": "22"})]},
                  {"content": "No pude escribir el nombre."}]
    task = L.run_task(eng, "pon Dayanne y guarda")
    check("failed step: the next hands step of that response did not run", L.CALLED == ["escribir"], str(L.CALLED))
    msgs = [m["content"] for m in llm.bodies[1]["messages"] if m.get("role") == "tool"]
    check("failed step: every call still has its answer", len(msgs) == 2 and "No ejecutado" in msgs[1], str(msgs))
    check("failed step: no early close, the 2nd call answers", len(llm.bodies) == 2
          and task.result == "No pude escribir el nombre.", str(task.result))


def test_batch_stops_hands_after_a_refusal():
    eng, llm, _ = fresh()
    eng.settings["modo"] = "manual"  # every change is asked
    eng._confirm_fn = lambda task: (lambda summary, info=None: False)  # the user says no
    llm.script = [{"calls": [("escribir", {"id": "18", "texto": "hola"}), ("pulsar", {"id": "22"})]},
                  {"content": "No lo envié."}]
    L.run_task(eng, "escribe hola y envía")
    msgs = [m["content"] for m in llm.bodies[1]["messages"] if m.get("role") == "tool"]
    check("not approved: the steps after it in that response are not run", L.CALLED == [] and len(msgs) == 2
          and "No ejecutado" in msgs[1], f"{L.CALLED} {msgs}")


def test_reads_run_at_once_results_in_order():
    eng, llm, _ = fresh()
    saved = set(getattr(desktop, "THREAD_SAFE", ()) or ())
    desktop.THREAD_SAFE = saved | {"leer", "elementos", "ventanas", "pulsar"}
    try:
        DELAY.update(leer=0.4, elementos=0.4, ventanas=0.4)
        L.RESULTS.update(leer={"text": "texto leído", "ok": True}, elementos={"text": "[1] botón «Ok»", "ok": True},
                         ventanas={"text": "2 ventanas", "ok": True})
        llm.script = [{"calls": [("leer", {"ventana": "A"}), ("elementos", {"ventana": "B"}), ("ventanas", {})]},
                      {"content": "Hecho."}]
        t0 = time.monotonic()
        task = L.run_task(eng, "mira las dos ventanas")
        took = time.monotonic() - t0
        check("three reads of 0.4 s in one response take ~0.4 s, not 1.2 s", took < 0.9, f"{took:.2f} s")
        msgs = tool_msgs(task)
        check("read results go back in the order of the calls",
              [m["content"] for m in msgs] == ["texto leído", "[1] botón «Ok»", "2 ventanas"]
              and [m["tool_call_id"] for m in msgs] == ["c1_0", "c1_1", "c1_2"], str(msgs))
        check("each read recorded once", [a.split("(")[0] for a in task.actions] == ["leer", "elementos", "ventanas"],
              str(task.actions))

        eng, llm, _ = fresh()
        DELAY.update(pulsar=0.2, leer=0.2, elementos=0.2)
        llm.script = [{"calls": [("pulsar", {"id": "3"}), ("leer", {"ventana": "A"}), ("elementos", {})]},
                      {"content": "Hecho."}]
        L.run_task(eng, "pulsa y mira")
        start = {n: (a, b) for n, a, b in TIMES}
        check("reads after a hands step start only when it ended", start["leer"][0] >= start["pulsar"][1]
              and start["elementos"][0] >= start["pulsar"][1])
        check("those reads still overlap each other", start["elementos"][0] < start["leer"][1])
    finally:
        desktop.THREAD_SAFE = saved


def test_wait_reads_not_parallel():
    eng, _llm, _ = fresh()
    saved = set(getattr(desktop, "THREAD_SAFE", ()) or ())
    desktop.THREAD_SAFE = saved | {"esperar", "elementos", "comando", "memoria"}
    try:
        call = lambda n, a: {"id": "x", "function": {"name": n, "arguments": engine.json.dumps(a)}}  # noqa: E731
        task = Task(id="t1", text="x")
        check("esperar is never run in parallel (the next step depends on it)",
              not eng._parallel_ok(task, call("esperar", {"que": "ventana"})))
        check("memoria guardar is not a parallel read", not eng._parallel_ok(task, call("memoria", {"accion": "guardar"})))
        check("elementos is a parallel read", eng._parallel_ok(task, call("elementos", {})))
    finally:
        desktop.THREAD_SAFE = saved


# ------------------------------------------------------------------ single-call path on more tools
def test_single_call_on_more_tools():
    cases = [("ventana", {"accion": "cerrar", "ventana": "Ventana de prueba 2"}, "Listo, cerré la ventana.", 1),
             ("ventana", {"accion": "mitad_izquierda"}, "Listo, a la izquierda.", 1),
             ("archivos", {"abrir": "C:/x/informe.txt"}, "Listo, abrí el informe.", 1),
             ("memoria", {"accion": "guardar", "texto": "casillero 4417"}, "Anotado.", 1),
             ("pestanas", {"accion": "cerrar", "titulo": "YouTube"}, "Listo, cerré la pestaña.", 1),
             ("portapapeles", {"texto": "hola"}, "Copiado.", 1),
             ("archivos", {"buscar": "informe"}, "Listo.", 2),
             ("memoria", {"accion": "buscar", "texto": "casillero"}, "Listo.", 2),
             ("portapapeles", {}, "Listo.", 2)]
    for name, args, content, want in cases:
        eng, llm, _ = fresh()
        llm.script = [{"content": content, "calls": [(name, args)]}, {"content": "Respuesta leída."}]
        L.run_task(eng, "haz algo")
        check(f"{name} {args}: {want} model call(s)", len(llm.bodies) == want, str(len(llm.bodies)))
    eng, llm, _ = fresh()
    llm.script = [{"content": "Listo, cerré la ventana.", "calls": [("ventana", {"accion": "cerrar"})]}]
    task = L.run_task(eng, "cierra la ventana 2")
    store.flush(2.0)
    one = store.query("SELECT COUNT(*) AS n FROM events WHERE kind = 'one_call' AND task = ?", (store.task_key(task.id),))
    check("the single-call event is recorded (the banco counts it)", bool(one) and one[0]["n"] >= 1, str(one))


# ------------------------------------------------------------------ closed by the tool's own result (no 2nd call)
CERRADA = "Cerrada: app de escritorio Python «Ventana de prueba 2» [python pid 28268, xid 0xbe018c]."


def events_of(task, kind):
    store.flush(2.0)
    return store.query("SELECT data, text FROM events WHERE kind = ? AND task = ?", (kind, store.task_key(task.id)))


def test_tool_closes_a_single_action():
    eng, llm, _ = fresh()
    L.RESULTS["ventana"] = {"text": CERRADA, "ok": True}
    llm.script = [{"calls": [("ventana", {"accion": "cerrar", "ventana": "0xbe018c"})]}, {"content": "NO"}]
    task = L.run_task(eng, "cierra la ventana de prueba 2", "cl1")
    check("close: one model call, no content needed", len(llm.bodies) == 1, str(len(llm.bodies)))
    check("close: the answer comes from the tool's result", task.result == "Listo: cerré «Ventana de prueba 2».",
          str(task.result))
    check("close: counted as a single-call task", len(events_of(task, "one_call")) == 1)

    eng, llm, _ = fresh()
    L.RESULTS["memoria"] = {"text": "Guardado (#2).", "ok": True}
    llm.script = [{"calls": [("memoria", {"accion": "guardar", "texto": "El código del casillero de prueba es 4417.",
                                          "tipo": "fact"})]}, {"content": "NO"}]
    task = L.run_task(eng, "recuerda que el código del casillero de prueba es 4417")
    check("memoria guardar: one call, says what it noted", len(llm.bodies) == 1
          and task.result == "Anotado: el código del casillero de prueba es 4417.", str(task.result))

    eng, llm, _ = fresh()  # a look first (it changes nothing), then the one action
    path = "C:\\Users\\x\\Pruebas\\Informes\\informe de ventas.txt"
    L.RESULTS.update(archivos={"text": f"1 resultado(s):\n{path}", "ok": True})
    llm.script = [{"calls": [("archivos", {"buscar": "informe de ventas"})]},
                  {"calls": [("archivos", {"abrir": path})]}, {"content": "NO"}]

    def run_arch(name, args, confirm=None, task=None):
        L.CALLED.append(name)
        return {"text": f"Abrí {path}." if args.get("abrir") else f"1 resultado(s):\n{path}", "ok": True}

    saved = desktop.run
    desktop.run = run_arch
    try:
        task = L.run_task(eng, "abre el informe de ventas de pruebas", "cl2")
    finally:
        desktop.run = saved
    check("look then act: 2 model calls, not 3", len(llm.bodies) == 2, str(len(llm.bodies)))
    check("look then act: says the file's name, not its path", task.result == "Listo: abrí informe de ventas.txt.",
          str(task.result))
    check("look then act: not counted as single-call (it took two)", not events_of(task, "one_call")
          and len(events_of(task, "tool_closes")) == 1)


def test_tool_never_closes_when_more_is_needed():
    cases = [  # (request, tool, args, result, ok)
        ("abre la calculadora de prueba y suma 12 más 30", "abrir_app", {"nombre": "Calculadora de prueba"},
         "Abrí «Calculadora de prueba».", True),  # a second thing asked
        ("cierra la ventana de prueba 2 y dime qué queda", "ventana", {"accion": "cerrar", "ventana": "x"}, CERRADA,
         True),  # information asked
        ("cierra la ventana de prueba 2 y la 3", "ventana", {"accion": "cerrar", "ventana": "x"}, CERRADA, True),
        ("¿puedes cerrar la ventana de prueba 2?", "ventana", {"accion": "cerrar", "ventana": "x"}, CERRADA, True),
        ("cierra la ventana de prueba 2", "ventana", {"accion": "cerrar", "ventana": "x"},
         "No encontré esa ventana.", False),  # it failed
        ("cierra la ventana de prueba 2", "ventana", {"accion": "cerrar", "ventana": "x"},
         "Pedí cerrar «Ventana de prueba 2»; sigue abierta (quizá pregunta si guardar).", True),  # unexpected
        ("abre la calculadora", "abrir_app", {"nombre": "calculadora"},
         "Abrí calculadora (no puedo comprobar su ventana: el menú Inicio no dice qué programa es).", True),
        ("pulsa guardar", "pulsar", {"id": "22"}, "Pulsé «Guardar».", True),  # a press does not check its effect
        ("pon un vídeo de gatos en youtube", "abrir_web", {"url_o_busqueda": "youtube.com/results?search_query=gatos"},
         "Abrí youtube.com/results?search_query=gatos en Edge (pestaña nueva).", True),  # «vídeo»: one more step
        ("mira qué ventanas hay", "ventanas", {}, "2 ventanas", True),  # a look
    ]
    for text, name, args, result, ok in cases:
        eng, llm, _ = fresh()
        L.RESULTS[name] = {"text": result, "ok": ok}
        llm.script = [{"calls": [(name, args)]}, {"content": "Respuesta del modelo."}]
        task = L.run_task(eng, text)
        check(f"no close: «{text}» -> {result[:30]}…: the model answers", len(llm.bodies) == 2
              and task.result == "Respuesta del modelo.", f"{len(llm.bodies)} {task.result}")

    eng, llm, _ = fresh()  # focus first (not what was asked), then maximize: two actions, the model sums up
    saved = desktop.run
    desktop.run = lambda name, args, confirm=None, task=None: (L.CALLED.append(name) or {
        "text": ("Delante: " if args.get("accion") == "enfocar" else "Hecho (maximizar): ")
        + "app de escritorio Python «Notas de prueba».", "ok": True})
    llm.script = [{"calls": [("ventana", {"accion": "enfocar", "ventana": "Notas de prueba"})]},
                  {"calls": [("ventana", {"accion": "maximizar", "ventana": "Notas de prueba"})]},
                  {"content": "Respuesta del modelo."}]
    try:
        task = L.run_task(eng, "maximiza la ventana de notas de prueba")
    finally:
        desktop.run = saved
    check("no close: the action done is not the one asked (enfocar for «maximiza»), then two actions",
          len(llm.bodies) == 3, str(len(llm.bodies)))

    eng, llm, _ = fresh()  # a correction arrived: what was asked is no longer the request alone
    L.RESULTS["ventana"] = {"text": CERRADA, "ok": True}
    llm.script = [{"calls": [("ventana", {"accion": "cerrar", "ventana": "x"})]}, {"content": "Respuesta del modelo."}]
    task = Task(id="t1", text="cierra la ventana de prueba 2")
    task.state = "running"
    task.inbox.put(("modify", "mejor la de notas"))
    eng._loop(task)
    check("no close: after a correction", len(llm.bodies) == 2, str(len(llm.bodies)))


def test_tool_close_keeps_the_approval_modes():
    for said_yes, want in ((True, 1), (False, 2)):
        eng, llm, _ = fresh()
        eng.settings["modo"] = "manual"  # every change is asked
        asked = []
        eng._confirm_fn = lambda task, y=said_yes: (lambda summary, info=None: asked.append(summary) or y)
        L.RESULTS["ventana"] = {"text": CERRADA, "ok": True}
        llm.script = [{"calls": [("ventana", {"accion": "cerrar", "ventana": "x"})]}, {"content": "No lo cerré."}]
        task = L.run_task(eng, "cierra la ventana de prueba 2")
        check(f"manual mode, user says {'yes' if said_yes else 'no'}: asked, {want} model call(s)",
              len(asked) == 1 and len(llm.bodies) == want, f"{asked} {len(llm.bodies)} {task.result}")


def test_ack_text_and_coverage():
    cases = [("ventana", {"accion": "maximizar"}, "Hecho (maximizar): app de escritorio X «Notas de prueba».",
              "Listo: maximicé «Notas de prueba»."),
             ("abrir_web", {}, "Abrí youtube.com/results?search_query=gatos en Edge (pestaña nueva).",
              "Listo: abrí youtube.com en Edge (pestaña nueva)."),
             ("abrir_app", {}, "Abrí Calculadora: su ventana es «Calculadora» (xid 0x1a2b).",
              "Listo: abrí Calculadora: su ventana es «Calculadora»."),
             ("media", {"accion": "pause"}, "Hecho: ya no suena nada.", "Listo: ya no suena nada."),
             ("volumen", {"accion": "subir"}, "Volumen 60%.", "Listo: volumen 60%."),
             ("pestanas", {"accion": "cambiar"}, "Cambié a la pestaña 2 «Noticias» de Edge (ventana xid 0x1).",
              "Listo: cambié a la pestaña 2 «Noticias» de Edge."),
             ("archivos", {"abrir": "/home/u/Pruebas/a b.txt"}, "Abrí /home/u/Pruebas/a b.txt.", "Listo: abrí a b.txt."),
             ("media", {"accion": "next"}, "Pulsé la tecla de pista siguiente. No suena nada ahora mismo.", None),
             ("ventana", {"accion": "cerrar"}, "Pedí cerrar «X»; sigue abierta.", None)]
    for name, args, result, want in cases:
        got = engine.ack_text(name, args, result)
        check(f"ack_text {name}: {result[:40]}", got == want, repr(got))
    cov = [("cierra la ventana de prueba 2", "ventana accion cerrar " + CERRADA, True),
           ("Artemis, maximiza las notas", "ventana accion maximizar ventana Notas de prueba", True),
           ("busca el informe y ábrelo", "archivos buscar informe archivos abrir x Abrí x", True),
           ("abre la calculadora y suma 12 más 30", "abrir_app nombre Calculadora Abrí «Calculadora»", False),
           ("cierra la ventana 2 y la 3", "ventana accion cerrar ventana 2 Cerrada «Ventana 2»", False),
           ("cierra la ventana de notas", "ventana accion cerrar Cerrada «Ventana»", False),
           ("maximiza la ventana de notas", "ventana accion enfocar ventana Notas Delante «Notas»", False)]  # other act
    for text, have, want in cov:
        check(f"covered «{text}»: {want}", engine.request_covered(text, have) is want)
    mem = ("recuerda que el código es 4417", "memoria accion guardar texto El código es 4417. Guardado (#2).")
    check("covered: a one-purpose action needs no verb match", engine.request_covered(*mem, verb_free=True)
          and not engine.request_covered(*mem))


def test_hints_in_tool_results():
    eng, llm, _ = fresh()
    L.RESULTS["elementos"] = {"text": "[18] campo «Nombre»\n[22] botón «Guardar»", "ok": True}
    llm.script = [{"calls": [("elementos", {"ventana": "Formulario"})]}, {"content": "Hecho."}]
    task = L.run_task(eng, "pon Dayanne en el nombre y guarda", "hi1")
    msgs = tool_msgs(task)
    check("hint: after elementos with ids, one line asking for the steps together",
          msgs[0]["content"].endswith("\n" + engine.HINT_IDS), msgs[0]["content"])
    check("hint: never more than one line of ~40 tokens", all("\n" not in h and len(h) <= 160 for h in
                                                              (engine.HINT_IDS, engine.HINT_OPENED, engine.HINT_FOUND)))
    check("hint: recorded (the banco counts its tokens)", len(events_of(task, "pista")) == 1)

    eng, llm, _ = fresh()  # the model already acted in that response: no hint
    llm.script = [{"calls": [("elementos", {}), ("pulsar", {"id": "22"})]}, {"content": "Hecho."}]
    task = L.run_task(eng, "pulsa guardar")
    check("hint: not when the response already acted", not any("[Pista]" in m["content"] for m in tool_msgs(task)))

    eng, llm, _ = fresh()  # a launch, and the request goes on: a hint to send the rest together
    L.RESULTS["abrir_app"] = {"text": "Abrí «Calculadora de prueba».", "ok": True, "settle": True}
    llm.script = [{"calls": [("abrir_app", {"nombre": "Calculadora de prueba"})]}, {"content": "Hecho."}]
    saved = engine.Engine._settle
    engine.Engine._settle = lambda self, task, name, args, res: None
    try:
        task = L.run_task(eng, "abre la calculadora de prueba y suma 12 más 30")
    finally:
        engine.Engine._settle = saved
    check("hint: after a launch when more was asked", tool_msgs(task)[0]["content"].endswith(engine.HINT_OPENED),
          tool_msgs(task)[0]["content"])
    check("the hint is never spoken", engine.clean_speech("Listo. [Pista] pide más") == "Listo.")


# ------------------------------------------------------------------ the step limit
def test_steps_continue_while_progressing():
    eng, llm, _ = fresh()
    llm.script = [{"calls": [("procesos", {"filtro": f"p{i}"})]} for i in range(40)]
    saved = L.fake_run
    L.fake_run = lambda name, args, confirm=None, task=None: {"text": f"{name} {args}", "ok": True}  # a new result each
    try:
        task = L.run_task(eng, "mira muchos procesos")
    finally:
        L.fake_run = saved
    n = len(llm.bodies)
    check(f"looking only: past MAX_STEPS ({engine.MAX_STEPS}) but never past {engine.MAX_STEPS_PROGRESS}",
          engine.MAX_STEPS < n <= engine.MAX_STEPS_PROGRESS, str(n))
    check("progress: the last call cannot call tools and the task ends", llm.bodies[-1]["tool_choice"] == "none"
          and task.state == "done", str(task.state))
    eng, llm, _ = fresh()
    llm.script = [{"calls": [("pulsar", {"id": str(i)})]} for i in range(60)]
    task = L.run_task(eng, "pulsa muchas teclas")
    n = len(llm.bodies)
    check(f"acting: chains up to pasos_max ({engine.MAX_STEPS_ACTING}), not 10", n == engine.MAX_STEPS_ACTING, str(n))
    eng, llm, _ = fresh()
    eng.settings["pasos_max"] = 12
    llm.script = [{"calls": [("pulsar", {"id": str(i)})]} for i in range(60)]
    L.run_task(eng, "pulsa muchas teclas")
    check("acting: pasos_max from Ajustes is the ceiling", len(llm.bodies) == 12, str(len(llm.bodies)))
    eng.settings.pop("pasos_max", None)


def test_steps_stop_at_limit_without_progress():
    eng, llm, _ = fresh()
    L.RESULTS["pulsar"] = {"text": "No existe ese id.", "ok": False}
    llm.script = [{"calls": [("pulsar", {"id": str(i)})]} for i in range(30)]
    L.run_task(eng, "pulsa")
    # Linux 2.1: stops for lack of progress (STALL_MAX turns with nothing new), long before MAX_STEPS
    check("no progress (every step fails): stops for lack of progress", 2 <= len(llm.bodies) <= engine.STALL_MAX + 1,
          str(len(llm.bodies)))
    eng, llm, _ = fresh()
    llm.script = [{"calls": [("pulsar", {"id": "1"})]} for _ in range(30)]
    L.run_task(eng, "pulsa")
    check("the same press again and again: the loop guard stops it early", len(llm.bodies) <= 6, str(len(llm.bodies)))


# ------------------------------------------------------------------ history after a start
def test_seed_skips_the_current_request():
    eng, llm, _ = fresh()
    sess = store.session()
    old = f"{sess - 1 if sess > 1 else sess + 100}:t5"
    store.task_state(old, "running", text="pon música", source="voice")
    store.task_state("t1", "running", text="qué hora es", source="voice")  # this process's request, just started
    store.flush(2.0)
    store.kv_set("fresco_desde", 0)
    eng.last_turn = 0.0
    engine.store = store
    llm.script = [{"content": "Son las diez."}]
    task = Task(id="t1", text="qué hora es")
    task.state = "running"
    desktop.snapshot = lambda: "Hora 10:00"
    eng._loop(task)
    hist = [m for m in task.messages if m["role"] in ("user", "assistant")][:-1]
    check("seed: the turn cut by the restart is kept as unanswered", any(m["content"] == "pon música" for m in hist)
          and any("reiniciaron" in str(m["content"]) for m in hist), str(hist))
    check("seed: the request being answered is not a turn from before", not any(
        m["role"] == "user" and m["content"] == "qué hora es" for m in hist), str(hist))


# ------------------------------------------------------------------ cold start
def fake_vocab(gather_s: float):
    v = types.SimpleNamespace(TTL=20.0, _cache={"t": 0.0, "items": []}, gathers=[])

    def _gather():
        time.sleep(gather_s)
        v.gathers.append(time.monotonic())
        return [("Calculadora de prueba", "ventana abierta"), (f"nuevo{len(v.gathers)}", "app instalada")]

    def vocabulary():
        if time.monotonic() - v._cache["t"] > v.TTL:
            v._cache["items"] = _gather()
            v._cache["t"] = time.monotonic()
        return v._cache["items"]

    v._gather, v.vocabulary = _gather, vocabulary
    v.hint = lambda text: "[pista] " + ", ".join(n for n, _k in vocabulary())
    return v


def test_warm_and_stale_names_off_the_path():
    eng, llm, _ = fresh()
    warmed = []
    eng.pool.warm = lambda host: warmed.append(host)
    v = fake_vocab(0.5)
    engine.vocab = v
    try:
        eng.warm()
        check("warm: two TLS connections for two tasks at once", len(warmed) == 2, str(warmed))
        check("warm: the names of this PC are built at startup", len(v.gathers) == 1 and v._cache["items"])
        check("warm: the system prompt is ready", eng._system is not None)
        eng.post = lambda fn: threading.Thread(target=fn, daemon=True).start()  # an interface thread of its own
        v._cache["t"] = time.monotonic() - 100  # stale (two idle minutes)
        t0 = time.monotonic()
        _snap, hint = eng._context("abre la calculadora")
        took = time.monotonic() - t0
        check("stale names: the request does not wait for the rebuild", took < 0.3, f"{took:.2f} s")
        check("stale names: the hint uses the names it had", "nuevo1" in hint, hint)
        time.sleep(0.8)
        check("stale names: rebuilt in the background", len(v.gathers) == 2 and v._cache["items"][1][0] == "nuevo2",
              str(v._cache["items"]))
    finally:
        engine.vocab = None


def test_prompt_teaches_batching():
    sp = engine.system_prompt()
    check("prompt: several known steps in one response", "en UN mensaje" in sp and "tecla a tecla" in sp)
    check("prompt: no read-back when the result confirms", "Ahora dice" in sp)
    check("prompt: names the system it runs on", ("Windows" in sp) == (sys.platform == "win32"))


if __name__ == "__main__":
    L.setup_module_fakes()
    desktop.run = timed_run
    desktop._resolve = lambda args: (None, "")  # the confirm policy's label lookups: never the real desktop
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
