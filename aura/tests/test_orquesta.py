"""Orchestration (REQUISITOS, Plan «super asistente» item 4): she stays available while she works.

Several requests at once on the engine's real scheduler threads, a fake LLM that answers per request (with a
latency, and that a cancel cuts like a real socket), and a fake desktop whose tools take time. Measured: requests
accepted at once, the question answered while a long command runs, total ≈ the longest request (not the sum), the
hands held only during the keyboard/mouse steps, «para» ending everything (even a step stuck in a tool) within
0.5 s, a crash never leaving the hands locked, long commands going to the background, parts of one request run at
once with ONE answer, a status that lists everything running, and the interface-thread watchdog.
No network, no desktop, no paid API. AURA_DB is a temp file (test_engine_latency sets it).

Run: python aura/tests/test_orquesta.py   (Windows: .venv\\Scripts\\python.exe; Linux: /usr/bin/python3)
"""
import json
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_engine_latency as L  # noqa: E402  (sets AURA_DB to a temp file before anything imports store)

import bucle  # noqa: E402
import desktop  # noqa: E402
import engine  # noqa: E402
import store  # noqa: E402
from tasks import ENDED  # noqa: E402

check = L.check


# ------------------------------------------------------------------ fake provider: one script per request
class Sock:
    def __init__(self):
        self.ev = threading.Event()

    def shutdown(self, how):  # tasks._abort(conn) on cancel: the read in flight ends at once
        self.ev.set()


class LLM:
    """Replies by the request's own text (the user message it starts with), after `delay` s."""

    def __init__(self, scripts: dict, delay: float = 0.15, eng=None):
        self.scripts = scripts
        self.delay = delay
        self.eng = eng
        self.lock = threading.Lock()
        self.calls: list[tuple] = []  # (key, step, t, hands owner during the call)

    def reply(self, body: dict, sock: Sock):
        msgs = body["messages"]
        key, start = None, 0
        for i, m in enumerate(msgs):
            if m.get("role") == "user":
                c = str(m.get("content") or "")
                k = next((k for k in sorted(self.scripts, key=len, reverse=True) if c.startswith(k)), None)
                if k is not None:
                    key, start = k, i
        n = sum(1 for m in msgs[start:] if m.get("role") == "assistant")
        steps = self.scripts.get(key) or []
        step = dict(steps[n]) if n < len(steps) else {"content": "Listo."}
        if body.get("tool_choice") == "none" and step.get("calls"):
            step = {"content": step.get("content") or "Listo."}
        owner = self.eng.sched.hands.owner if self.eng is not None else None
        with self.lock:
            self.calls.append((key, n, time.monotonic(), owner))
        if sock.ev.wait(step.get("delay", self.delay)):
            raise OSError("conexión cortada")
        content = step.get("content") or ""
        if callable(content):
            content = content(msgs[start:])
        evs = [{"choices": [{"delta": {"content": content}}]}] if content else []
        for i, (name, args) in enumerate(step.get("calls") or []):
            evs.append({"choices": [{"delta": {"tool_calls": [{"index": i, "id": f"c{len(self.calls)}_{i}",
                                                                "function": {"name": name,
                                                                             "arguments": json.dumps(args)}}]}}]})
        evs.append({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10}})
        return L.FakeResp([f"data: {json.dumps(e)}\n".encode() for e in evs] + [b"data: [DONE]\n"])


class Conn:
    def __init__(self, llm):
        self.llm = llm
        self.sock = Sock()
        self.resp = None

    def request(self, method, path, body=None, headers=None):
        self.resp = self.llm.reply(json.loads(body), self.sock)

    def getresponse(self):
        return self.resp

    def close(self):
        pass


class Pool:
    def __init__(self, llm):
        self.llm = llm

    def get(self, host, timeout=60):
        return Conn(self.llm)

    def put(self, c):
        pass

    def warm(self, host):
        pass


# ------------------------------------------------------------------ fake desktop: tools that take time
DUR = {"pulsar": 0.1, "escribir": 0.1, "elementos": 0.05}
RAN: list[tuple] = []  # (name, task, start, end, hands owner while it ran)
ENG: list = [None]


def fake_run(name, args, confirm=None, task=None):
    t0 = time.monotonic()
    owner = ENG[0].sched.hands.owner if ENG[0] is not None else None
    try:
        if name == "comando":  # «sleep N»: streamed, and its own _cancel kills it (like the real one)
            secs = float(str(args.get("comando", "sleep 0")).split()[-1])
            cancel, progress = args.get("_cancel"), args.get("_progress")
            while time.monotonic() - t0 < secs:
                if cancel is not None and cancel():
                    return {"text": "(cancelado)", "ok": False}
                if progress is not None:
                    progress(time.monotonic() - t0, "trabajando")
                time.sleep(0.02)
            return {"text": "(código 0)\ncompilado", "ok": True}
        if name == "colgar":  # a keyboard/mouse step stuck inside the OS: it ignores every cancel
            time.sleep(float(args.get("s", 2)))
            return {"text": "colgar volvió", "ok": True}
        if name == "romper":
            raise RuntimeError("se rompió a mitad")
        time.sleep(DUR.get(name, 0.0))
        return {"text": f"{name} hecho", "ok": True}
    finally:
        RAN.append((name, task, t0, time.monotonic(), owner))


def new_engine(scripts: dict, delay: float = 0.15, settings: dict | None = None):
    events: list[tuple] = []
    eng = engine.Engine({"DEEPSEEK_API_KEY": "test"}, {"modo": "auto", **(settings or {})},
                        lambda tid, kind, data: events.append((time.monotonic(), tid, kind, data)),
                        lambda *a: True)
    llm = LLM(scripts, delay, eng)
    eng.pool = Pool(llm)
    eng.post = lambda fn: fn()  # the interface thread: in place (the tests below drive real worker threads)
    ENG[0] = eng
    RAN.clear()
    store.kv_set("fresco_desde", time.time())  # no turns of the tests before (the history comes from the store)
    store.flush(2)
    return eng, llm, events


def wait_all(tasks_, timeout: float) -> float:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout and any(t.state not in ENDED for t in tasks_):
        time.sleep(0.005)
    return time.monotonic() - t0


def kinds(events, tid):
    return [k for _t, i, k, _d in events if i == tid]


# ------------------------------------------------------------------ 1. three requests 0.5 s apart
def test_three_requests_at_once():
    eng, llm, events = new_engine({
        "compila el proyecto": [{"calls": [("comando", {"comando": "sleep 2.0"})]}, {"content": "Compilado."}],
        "pulsa guardar en el formulario": [{"calls": [("elementos", {"ventana": "Formulario"})]},
                                           {"calls": [("pulsar", {"id": "1"}), ("pulsar", {"id": "2"})]},
                                           {"content": "Guardado."}],
        "¿qué hora es?": [{"content": "Son las diez."}],
    })
    t0 = time.monotonic()
    acc, ts, sent = [], [], []
    for i, text in enumerate(("compila el proyecto", "pulsa guardar en el formulario", "¿qué hora es?")):
        if i:
            time.sleep(0.5)
        a = time.monotonic()
        t = eng.submit(text, "parallel", "voice")
        acc.append((time.monotonic() - a) * 1000)
        sent.append(a - t0)
        ts.append(t)
        check(f"request {i + 1} accepted at once and running (not queued)", t is not None and t.state == "running",
              t.state if t else "rechazada")
    wait_all(ts, 8)
    fin = [t.ended - t0 for t in ts]
    print(f"  accepted in {[round(x, 1) for x in acc]} ms; ended at {[round(x, 2) for x in fin]} s")
    check("every request accepted in < 20 ms", max(acc) < 20, str(acc))
    check("all three done", [t.state for t in ts] == ["done"] * 3, str([t.state for t in ts]))
    check("the question is answered while the long command still runs", fin[2] < fin[0], str(fin))
    check("the question takes one model call, not the command's time", fin[2] - sent[2] < 0.6,
          f"{fin[2] - sent[2]:.2f} s")
    durs = [f - s for f, s in zip(fin, sent)]
    longest, total = max(durs), max(fin)
    print(f"  total {total:.2f} s; longest {longest:.2f} s; in a row it would be {sum(durs):.2f} s")
    check("total ≈ the longest request, not the sum", total - longest < 0.4 and total < sum(durs) - 0.3,
          f"total {total:.2f} longest {longest:.2f} sum {sum(durs):.2f}")
    hs = [eng.hands_stats(t.id) for t in ts]
    print(f"  hands: {hs}")
    check("the long command never held the hands", hs[0]["holds"] == 0, str(hs[0]))
    check("the question never held the hands", hs[2]["holds"] == 0, str(hs[2]))
    check("the two presses of one response are one hold (a burst is not split)", hs[1]["holds"] == 1, str(hs[1]))
    check("that hold lasts the presses only (~0.2 s), not the task (~0.7 s)", 150 <= hs[1]["max_hold_ms"] <= 350,
          str(hs[1]))
    presses = [r for r in RAN if r[0] == "pulsar"]
    check("each press ran with the hands held by its task", all(r[4] == ts[1].id for r in presses), str(presses))
    during = [c for c in llm.calls if c[0] == "pulsa guardar en el formulario"]
    check("no model call of that task ran while it held the hands", all(c[3] != ts[1].id for c in during),
          str(during))
    check("the hands are free at the end", eng.sched.hands.owner is None)
    check("each task told its end once", all(kinds(events, t.id).count("done") == 1 for t in ts))


# ------------------------------------------------------------------ 2. «para» during all of it
def test_para_stops_everything_fast():
    eng, llm, events = new_engine({
        "compila el proyecto": [{"calls": [("comando", {"comando": "sleep 5"})]}, {"content": "Compilado."}],
        "pulsa el botón atascado": [{"calls": [("colgar", {"s": 2.5})]}, {"content": "Pulsado."}],
        "explícame la relatividad": [{"content": "La relatividad…", "delay": 3.0}],
    })
    ts = []
    for i, text in enumerate(("compila el proyecto", "pulsa el botón atascado", "explícame la relatividad")):
        if i:
            time.sleep(0.3)
        ts.append(eng.submit(text, "parallel", "voice"))
    time.sleep(0.6)
    check("before «para»: all three running", all(t.state == "running" for t in ts), str([t.state for t in ts]))
    check("before «para»: the stuck step holds the hands", eng.sched.hands.owner == ts[1].id,
          str(eng.sched.hands.owner))
    tp = time.monotonic()
    eng.cancel(None)
    took = wait_all(ts, 3)
    free = eng.sched.hands.owner is None
    print(f"  «para» ended everything in {took * 1000:.0f} ms (stuck step included); hands free: {free}")
    check("«para» ends all three within 0.5 s", took <= 0.5 and all(t.state == "cancelled" for t in ts),
          f"{took * 1000:.0f} ms {[t.state for t in ts]}")
    check("the hands are free at once (even with a step stuck in the OS)", free)
    check("the command process was told to stop (not left running)",
          any(r[0] == "comando" and r[3] - tp < 0.3 for r in RAN), str([r for r in RAN if r[0] == "comando"]))
    time.sleep(2.4)  # the stuck step comes back by itself now
    check("the stuck thread came back quietly: one «cancelled», no «done»",
          kinds(events, ts[1].id).count("cancelled") == 1 and "done" not in kinds(events, ts[1].id),
          str(kinds(events, ts[1].id)))
    check("nothing holds the hands after it came back", eng.sched.hands.owner is None)
    check("every task told «cancelled» exactly once", all(kinds(events, t.id).count("cancelled") == 1 for t in ts),
          str([kinds(events, t.id) for t in ts]))
    ev_ = [k for _t, _i, k, _d in events if k in ("say",)]
    check("nothing was said after «para»", not [e for e in events if e[0] > tp and e[2] == "say"], str(ev_))


# ------------------------------------------------------------------ 3. a crash never leaves the hands locked
def test_crash_frees_the_hands():
    eng, llm, events = new_engine({"rompe algo": [{"calls": [("pulsar", {"id": "1"}), ("romper", {}),
                                                              ("pulsar", {"id": "2"})]}]})
    t = eng.submit("rompe algo", "parallel", "voice")
    wait_all([t], 3)
    check("a step that raises mid-burst: the task fails", t.state == "failed", t.state)
    check("a step that raises mid-burst: the hands are free", eng.sched.hands.owner is None,
          str(eng.sched.hands.owner))
    check("a step that raises: the UI is told (error)", "error" in kinds(events, t.id), str(kinds(events, t.id)))
    t2 = eng.submit("rompe algo", "parallel", "voice")  # the next one is not blocked
    wait_all([t2], 3)
    check("the next task gets the hands right away", eng.hands_stats(t2.id)["wait_ms"] == 0,
          str(eng.hands_stats(t2.id)))


# ------------------------------------------------------------------ 4. hands free while it waits for the model
def test_hands_free_during_model_wait():
    eng, llm, events = new_engine({
        "primero": [{"calls": [("pulsar", {"id": "1"})]}, {"calls": [("pulsar", {"id": "2"})], "delay": 0.5},
                    {"content": "Hecho A."}],
        "segundo": [{"calls": [("pulsar", {"id": "9"})], "delay": 0.4}, {"content": "Hecho B."}],
    })
    a = eng.submit("primero", "parallel", "voice")
    b = eng.submit("segundo", "parallel", "voice")
    wait_all([a, b], 5)
    seq = [(r[1], r[2]) for r in RAN if r[0] == "pulsar"]
    order = [tid for tid, _t in sorted(seq, key=lambda x: x[1])]
    print(f"  presses in order: {order}")
    check("another task pressed between this task's two steps (the hands were free while it thought)",
          order == [a.id, b.id, a.id], str(order))
    hs = eng.hands_stats(a.id)
    check("two short holds, none spanning the model call", hs["holds"] == 2 and hs["max_hold_ms"] < 250, str(hs))


# ------------------------------------------------------------------ 5. long commands go to the background
def test_long_command_goes_background():
    eng, llm, events = new_engine({
        "compila todo": [{"calls": [("comando", {"comando": "sleep 1.2"})]},
                         {"content": "Sigue de fondo; te aviso al terminar."}],
        "otra compilación": [{"calls": [("comando", {"comando": "sleep 5"})]}, {"content": "Sigue de fondo."}],
    }, settings={"fondo_s": 0.4})
    t0 = time.monotonic()
    t = eng.submit("compila todo", "parallel", "voice")
    wait_all([t], 3)
    took = time.monotonic() - t0
    check("past fondo_s the task answers (it does not wait the whole command)", t.state == "done" and took < 0.9,
          f"{t.state} {took:.2f} s")
    check("the model was told it goes on in the background", "f1" in json.dumps(t.messages, ensure_ascii=False))
    check("the command is a background job", eng.fondo.get("f1", {}).get("state") == "running",
          str(eng.fondo.get("f1")))
    check("status lists it", "sleep 1.2" in eng.status_text(), eng.status_text())
    time.sleep(1.1)
    notes = [d for _t, i, k, d in events if k == "fondo"]
    check("when it ends: one notice with its result", len(notes) == 1 and notes[0]["state"] == "done"
          and "compilado" in notes[0]["result"], str(notes))
    store.flush(2)
    check("the store has it ended (not live any more)", not any(r["task"] == "fondo:f1" for r in store.live()))
    t = eng.submit("otra compilación", "parallel", "voice")
    wait_all([t], 3)
    time.sleep(0.1)
    tc = time.monotonic()
    stopped = eng.cancel_fondo()
    while time.monotonic() - tc < 1 and eng.fondo.get("f2", {}).get("state") == "running":
        time.sleep(0.01)
    check("a background command can be stopped (cancel_fondo) at once", stopped == ["f2"]
          and eng.fondo["f2"]["state"] == "cancelled" and time.monotonic() - tc < 0.3,
          f"{stopped} {eng.fondo.get('f2', {}).get('state')}")


# ------------------------------------------------------------------ 6. one request, independent parts at once
def test_parts_run_at_once_one_answer():
    def combined(msgs):
        tool = [m for m in msgs if m.get("role") == "tool"][-1]["content"]
        return "Juntos: " + " / ".join(ln.split("): ", 1)[1] for ln in tool.splitlines() if "): " in ln)

    eng, llm, events = new_engine({
        "cuenta los archivos y mientras tanto pulsa guardar": [
            {"calls": [("paralelo", {"partes": ["cuenta los archivos de Informes", "pulsa guardar ahora"]})]},
            {"content": combined}],
        "cuenta los archivos de Informes": [{"calls": [("comando", {"comando": "sleep 0.6"})]},
                                            {"content": "Hay 4."}],
        "pulsa guardar ahora": [{"calls": [("pulsar", {"id": "1"})]}, {"content": "Guardado."}],
    })
    t0 = time.monotonic()
    t = eng.submit("cuenta los archivos y mientras tanto pulsa guardar", "parallel", "voice")
    wait_all([t], 5)
    took = time.monotonic() - t0
    kids = [eng.sched.get(k) for k in getattr(t, "children", [])]
    print(f"  parts: {[(k.id, k.state, k.result) for k in kids if k]}; answer: {t.result!r}; {took:.2f} s")
    check("two parts, each its own task with this one as parent", len(kids) == 2
          and all(k is not None and k.parent == t.id and k.state == "done" for k in kids))
    check("ONE answer that joins both parts", t.state == "done" and "Hay 4" in (t.result or "")
          and "Guardado" in (t.result or ""), str(t.result))
    cmd = next(r for r in RAN if r[0] == "comando")
    press = next(r for r in RAN if r[0] == "pulsar")
    check("the parts ran at the same time (the press happened during the command)",
          cmd[2] < press[2] < cmd[3], f"cmd {cmd[2] - t0:.2f}-{cmd[3] - t0:.2f} press {press[2] - t0:.2f}")
    check("only the request is a turn of the conversation (its parts are not)",
          sum(1 for m in eng.history if m["role"] == "user") == 1
          and eng.history[0]["content"].startswith("cuenta los archivos y mientras"), str(eng.history[:2]))
    check("the parts never speak by themselves", not any(k == "say" and i in [x.id for x in kids]
                                                          for _t, i, k, _d in events))


def test_parts_do_not_deadlock_the_cap():
    scripts = {}
    for n in range(3):
        scripts[f"pedido {n} con dos partes"] = [{"calls": [("paralelo", {"partes": [f"parte {n}a", f"parte {n}b"]})]},
                                                {"content": f"Hecho {n}."}]
        scripts[f"parte {n}a"] = [{"content": "a"}]
        scripts[f"parte {n}b"] = [{"content": "b"}]
    eng, llm, events = new_engine(scripts)
    ts = [eng.submit(f"pedido {n} con dos partes", "parallel", "voice") for n in range(3)]  # the cap is full
    took = wait_all(ts, 5)
    check("three requests at the cap, each with parts: no deadlock", all(t.state == "done" for t in ts) and took < 2,
          f"{[t.state for t in ts]} {took:.2f} s")


# ------------------------------------------------------------------ 7. status lists every running thing
def test_status_lists_everything():
    eng, llm, events = new_engine({"escribe un poema largo": [{"content": "…", "delay": 1.5}]})
    t = eng.submit("escribe un poema largo", "parallel", "voice")
    store.task_state("rutina:r9", "running", kind="rutina", text="descarga ubuntu.iso")
    store.task_state("rutina:r10", "waiting", kind="rutina", text="avisa si se cae la web")
    store.task_state("encargo:7", "running", kind="encargo", text="arreglar el login de la web")
    try:
        time.sleep(0.2)
        s = eng.status_text()
        print(f"  status: {s}")
        check("status: the task", "escribe un poema largo" in s, s)
        check("status: the routine and the monitor", "descarga ubuntu.iso" in s and "vigilando" in s, s)
        check("status: the encargo", "arreglar el login" in s, s)
        t0 = time.perf_counter()
        for _ in range(100):
            eng.status_text()
        ms = (time.perf_counter() - t0) * 10
        check("status is instant (in memory, no disk)", ms < 5, f"{ms:.2f} ms")
    finally:
        for k in ("rutina:r9", "rutina:r10", "encargo:7"):
            store.task_state(k, "done")
        eng.cancel(None)
        wait_all([t], 2)
    check("nothing running: says so", eng.status_text() == "Ahora mismo no estoy haciendo nada.", eng.status_text())


# ------------------------------------------------------------------ 8. nothing waits on the interface thread
def test_no_wait_on_the_interface_thread():
    eng, _llm, _ev = new_engine({})
    eng.post = lambda fn: None  # an interface loop that never runs what is posted
    t0 = time.monotonic()
    v = eng._main(lambda: 5)  # this test runs on the main thread = the interface thread
    check("_main on the interface thread runs at once (it used to wait 60 s for itself)",
          v == 5 and time.monotonic() - t0 < 0.05, f"{time.monotonic() - t0:.2f} s")
    box = {}

    def worker():
        try:
            eng._main(lambda: 5, timeout=0.2)
        except TimeoutError as exc:
            box["e"] = exc

    th = threading.Thread(target=worker)
    th.start()
    th.join(2)
    check("_main from a worker with a stuck interface: TimeoutError, not a silent None", "e" in box)
    task = engine.Task(id="tx", text="x")
    t0 = time.monotonic()
    ok = eng._confirm_blocking(task, "Pulsar «Borrar»", True, {"tool": "pulsar"})
    check("an approval asked from the interface thread never spins it (answers no at once)",
          ok is False and time.monotonic() - t0 < 0.05, f"{time.monotonic() - t0:.2f} s")


def test_watchdog_reports_stalls():
    class Loop:
        name = "falso"

        def __init__(self):
            self.q = queue.SimpleQueue()

        def post(self, fn):
            self.q.put(fn)

    saved = bucle._backend
    loop = Loop()
    bucle._backend = loop
    got = []
    try:
        vig = bucle.vigilar(lambda ms, stack: got.append((ms, stack)), umbral_ms=100, cada_ms=20)

        def bloquea_la_interfaz():
            time.sleep(0.35)

        end = time.monotonic() + 1.2
        posted = False
        while time.monotonic() < end:  # this (main) thread is the interface loop
            if not posted and time.monotonic() > end - 0.9:
                loop.post(bloquea_la_interfaz)
                posted = True
            try:
                loop.q.get(timeout=0.01)()
            except queue.Empty:
                pass
        vig.stop()
    finally:
        bucle._backend = saved
    print(f"  watchdog: {len(got)} stall(s): {[round(ms) for ms, _s in got]} ms; {vig.beats} beats")
    check("watchdog: the 350 ms stall is reported once", len(got) == 1 and 300 <= got[0][0] <= 500, str(got[:1]))
    check("watchdog: with the stack of where the interface was stuck",
          bool(got) and "bloquea_la_interfaz" in got[0][1], got[0][1][-300:] if got else "")
    check("watchdog: normal heartbeats are not stalls", vig.beats > 20, str(vig.beats))


def test_app_routes_off_the_interface_thread():
    """aura_app: stage 0 of the router (the semantic head, up to 0.35 s when the embedder is busy) runs on its own
    thread, in the order he spoke; the interface thread only posts and dispatches. On a fake app (no window)."""
    try:
        import aura_app
    except Exception as exc:  # noqa: BLE001
        print(f"[SKIP] aura_app no se importa aquí ({type(exc).__name__}: {exc})")
        return
    import types
    import router
    App = aura_app.App
    posted: queue.SimpleQueue = queue.SimpleQueue()
    saved_bucle, saved_rules = aura_app.bucle, router.rules
    aura_app.bucle = types.SimpleNamespace(post=posted.put, after=lambda ms, fn: None)
    slow = {"«para»": 0.0, "abre la calculadora": 0.3}

    def rules(text, ctx):
        time.sleep(slow.get(text, 0.0))
        return router.Decision("cancel_all" if text == "«para»" else "new_task", text=text, mode="parallel")
    router.rules = rules
    got = []

    class Fake:
        MERGE_GAP, NO_MERGE = App.MERGE_GAP, App.NO_MERGE
        last_utt = None
        _utt_cur = None
        routing = 0
        engine = types.SimpleNamespace(ready=lambda: None)

        def _route_ctx(self):
            return {"busy": True}

        def _hud_sync(self):
            pass

        def _asking(self):
            return False

        def dispatch(self, d, text, source="voice"):
            got.append((d.intent, text, threading.current_thread() is threading.main_thread()))
    for name in ("route_and_dispatch", "_router_loop", "_routed", "_merge_backup"):
        setattr(Fake, name, App.__dict__[name])
    app = Fake()
    app._route_q = queue.SimpleQueue()
    threading.Thread(target=app._router_loop, daemon=True).start()
    try:
        t0 = time.monotonic()
        app.route_and_dispatch("abre la calculadora", "typed")
        app.route_and_dispatch("«para»", "typed")
        took = (time.monotonic() - t0) * 1000
        check("the interface thread does not wait for the semantic head", took < 20, f"{took:.1f} ms")
        end = time.monotonic() + 3
        while len(got) < 2 and time.monotonic() < end:  # this thread is the interface loop
            try:
                posted.get(timeout=0.02)()
            except queue.Empty:
                pass
        check("both are dispatched, in the order he spoke, on the interface thread",
              got == [("new_task", "abre la calculadora", True), ("cancel_all", "«para»", True)], str(got))
        check("the HUD knew at once that she was on it, and the counter came back", app.routing == 0,
              str(app.routing))
    finally:
        aura_app.bucle, router.rules = saved_bucle, saved_rules


if __name__ == "__main__":
    L.setup_module_fakes()
    desktop.run = fake_run
    desktop._resolve = lambda args: (None, "")
    desktop._element = lambda args: (None, None, "sin elementos")
    desktop.snapshot = lambda: "Ventanas abiertas: Formulario de prueba"
    engine.REAP_S = engine.REAP_S  # (the real value: the 0.5 s budget is checked with it)
    for name, fn in list(globals().items()):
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
