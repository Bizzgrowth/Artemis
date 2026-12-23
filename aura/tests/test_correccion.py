#!/usr/bin/python3
"""He corrects her once and she changes course («incógnito» said three times, 264k tokens on the same page).
A correction reaches the model; B what she learns from it; C lines without her name; D honest failures and a leash by
progress; E the old plan stops at once. A fake model and a fake desktop: no network, no paid API, no window.

Run: aislado.sh <N> /usr/bin/python3 aura/tests/test_correccion.py
"""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (sustituye las herramientas de desktop_linux): se salta en Windows")
    _sys.exit(0)
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

_tmp = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(_tmp.name) / "aura.db")
os.environ.setdefault("XDG_CONFIG_HOME", _tmp.name)
os.environ.setdefault("AURA_INTENT_DIR", str(Path(_tmp.name) / "intent"))
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import desktop  # noqa: E402
import engine  # noqa: E402
import intent  # noqa: E402
import memory  # noqa: E402
import store  # noqa: E402

FAILS = 0
SNAP = {"text": "ventana 1: navegador con «Bandeja de entrada»"}
CALLED: list = []
RESULT = {}  # name -> fn(args) -> dict


def check(name, cond, extra=""):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name + (f"  {str(extra)[:400]}" if extra and not cond else ""), flush=True)


class Resp:
    status = 200

    def __init__(self, lines, conn, wait):
        self.lines, self.conn, self.wait = iter(lines), conn, wait

    def getheader(self, name, default=None):
        return "text/event-stream" if name == "Content-Type" else default

    def readline(self):
        end = time.monotonic() + self.wait
        while time.monotonic() < end:
            if self.conn.shut.is_set():
                raise ConnectionResetError("cortado")
            time.sleep(0.01)
        self.wait = 0
        return next(self.lines, b"")

    def read(self):
        return b""


class Conn:
    """A connection whose socket can be shut from another thread, like the real one."""

    def __init__(self, llm):
        self.llm, self.shut = llm, threading.Event()
        self.sock = NS(shutdown=lambda _how: self.shut.set(), settimeout=lambda _t: None)

    def request(self, _m, _p, body=None, headers=None):
        body = json.loads(body)
        self.llm.bodies.append(body)
        step = self.llm.next(body)
        evs = []
        if step.get("content"):
            evs.append({"choices": [{"delta": {"content": step["content"]}}]})
        for i, (name, args) in enumerate(step.get("calls") or []):
            evs.append({"choices": [{"delta": {"tool_calls": [{"index": i, "id": f"c{len(self.llm.bodies)}_{i}",
                                     "function": {"name": name, "arguments": json.dumps(args)}}]}}]})
        evs.append({"choices": [], "usage": {"prompt_tokens": self.llm.tokens, "prompt_cache_hit_tokens":
                                             int(self.llm.tokens * .9), "completion_tokens": 20}})
        self.resp = Resp([f"data: {json.dumps(e)}\n".encode() for e in evs] + [b"data: [DONE]\n"], self,
                         step.get("wait", 0))

    def getresponse(self):
        return self.resp

    def close(self):
        pass


class LLM:
    def __init__(self, script):
        self.script, self.bodies, self.tokens = script, [], 9000

    def next(self, body):
        if callable(self.script):
            return self.script(body, len(self.bodies))
        return self.script.pop(0) if self.script else {"content": "Listo."}

    def get(self, host, timeout=60):
        return Conn(self)

    def put(self, c):
        pass


def fake_run(name, args, confirm=None, task=None):
    CALLED.append((name, dict(args)))
    fn = RESULT.get(name)
    return dict(fn(args)) if fn else {"text": f"{name} hecho: {args}", "ok": True}


def new_engine(script):
    llm, events = LLM(script), []
    eng = engine.Engine({"DEEPSEEK_API_KEY": "x"}, {"modo": "auto"},
                        lambda tid, kind, data: events.append((time.monotonic(), kind, data)), lambda *a: a[1](True))
    eng.pool, eng.post = llm, lambda fn: fn()
    CALLED.clear()
    RESULT.clear()
    return eng, llm, events


def wait_for(fn, secs=5.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.01)
    return False


def ended(t, secs=8.0):
    return wait_for(lambda: not t.active and t.ended, secs)


def users(body):
    return [m["content"] for m in body["messages"] if m["role"] == "user"]


def valid_calls(body):
    """Every tool call has its answer right after it (or the real API answers 400)."""
    need = []
    for m in body["messages"]:
        if m["role"] == "tool":
            if m["tool_call_id"] not in need:
                return False
            need.remove(m["tool_call_id"])
        else:
            if need:
                return False
            need = [c["id"] for c in m.get("tool_calls") or []]
    return not need


# ------------------------------------------------------------------ A + E
def test_correction_while_the_model_thinks():
    eng, llm, _ev = new_engine([{"calls": [("abrir_web", {"url_o_busqueda": "https://correo.ejemplo"})]},
                                {"wait": 5, "calls": [("abrir_web", {"url_o_busqueda": "https://correo.ejemplo"})]},
                                {"content": "Abrí la ventana privada.", "calls": [("teclas", {"teclas": "ctrl+shift+n"})]},
                                {"content": "Ya está en la ventana privada."}])
    t = eng.submit("abre una ventana de incógnito y entra a mi correo")
    wait_for(lambda: len(llm.bodies) == 2)
    t0 = time.monotonic()
    check("the correction is accepted", eng.inject(t.id, "te dije una pestaña en incógnito", "modify"))
    ok = wait_for(lambda: len(llm.bodies) >= 3, 3)
    ms = (time.monotonic() - t0) * 1000
    if not ok:  # seen once in 8 with the machine at load 22: where each thread was
        import faulthandler
        faulthandler.dump_traceback(all_threads=True)
    check("E: the model gets his words in < 1 s, not when the old answer ends (5 s)", ok and ms < 1000, f"{ms:.0f} ms")
    ended(t)
    last = llm.bodies[2]["messages"][-1]
    check("A: his words are the last message", last["role"] == "user" and "te dije una pestaña en incógnito" in last["content"], last)
    check("A: it says what was asked first and what was already done", "abre una ventana de incógnito y entra" in last["content"]
          and "abrir_web" in last["content"], last["content"])
    check("A: with the desktop as it is now", SNAP["text"] in last["content"])
    check("E: the page of the old plan was not opened again", [n for n, _a in CALLED].count("abrir_web") == 1, CALLED)
    check("every tool call has its answer", all(valid_calls(b) for b in llm.bodies))
    check("history keeps the correction", "incógnito»)" in eng.history[-2]["content"], eng.history[-2:])


def test_said_while_it_connects():
    """No socket to shut yet (DNS, TLS): «para» and a correction must not wait for the answer."""
    for kind in ("modify", "para"):
        eng, llm, _ev = new_engine([{"wait": 4, "content": "viejo"}, {"content": "Hecho."}])
        conectando, sigue = threading.Event(), threading.Event()

        class Lenta(Conn):
            def __init__(self, x):
                super().__init__(x)
                self.sock, self.real = None, self.sock

            def request(self, *a, **k):
                if not conectando.is_set():
                    conectando.set()
                    sigue.wait(3)
                self.sock = self.real
                super().request(*a, **k)
        llm.get = lambda *_a, **_k: Lenta(llm)
        t = eng.submit("abre una ventana")
        conectando.wait(3)
        t0 = time.monotonic()
        eng.inject(t.id, "en incógnito", "modify") if kind == "modify" else eng.sched.cancel(t.id)
        sigue.set()
        ok = wait_for(lambda: len(llm.bodies) >= 2 if kind == "modify" else not t.active, 3)
        ms = (time.monotonic() - t0) * 1000
        check(f"E: {kind} said while it connects: at once", ok and ms < 1000, f"{ms:.0f} ms")
        ended(t)


def test_correction_over_a_real_connection():
    """The same with a real socket: a server that has said nothing yet, and one in the middle of its answer."""
    import http.client
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    got = []

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_POST(self):
            got.append((time.monotonic(), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            n = len(got)
            if n == 1:
                time.sleep(3)  # thinking: not even the headers
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for w in (["Abrí "] * 40 if n == 2 else ["Hecho."]):
                try:
                    self.wfile.write(f"data: {json.dumps({'choices': [{'delta': {'content': w}}]})}\n\n".encode())
                    self.wfile.flush()
                except OSError:
                    return
                time.sleep(.1 if n == 2 else 0)
            self.wfile.write(b"data: [DONE]\n\n")
            self.close_connection = True
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    eng, _llm, _ev = new_engine([])
    eng.pool = NS(get=lambda host, timeout=60: http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=20),
                  put=lambda c: c.close())
    t = eng.submit("abre la página")
    for n, pause in ((1, .3), (2, .6)):
        wait_for(lambda n=n: len(got) >= n)
        time.sleep(pause)
        t0 = time.monotonic()
        eng.inject(t.id, f"no, la otra {n}", "modify")
        wait_for(lambda n=n: len(got) >= n + 1, 4)
        ms = (got[-1][0] - t0) * 1000
        check(f"E: real socket, {'no answer yet' if n == 1 else 'answer half way'}: his words arrive in {ms:.0f} ms", 0 < ms < 500, ms)
    ended(t)
    srv.shutdown()
    check("E: and the task ends well", t.result == "Hecho." and t.state == "done", (t.state, t.result))


def test_correction_between_tools():
    eng, llm, _ev = new_engine([{"calls": [("abrir_web", {"url_o_busqueda": "a.ejemplo"}), ("abrir_app", {"nombre": "Notas"}),
                                           ("volumen", {"accion": "subir"})]}, {"content": "Hecho en la otra."}])
    gate = threading.Event()
    RESULT["abrir_web"] = lambda a: (gate.wait(5), {"text": "abierta", "ok": True})[1]
    t = eng.submit("abre la página y las notas")
    wait_for(lambda: CALLED)
    eng.inject(t.id, "no, en la otra ventana", "modify")
    gate.set()
    ended(t)
    check("E: the steps not started are dropped", [n for n, _a in CALLED] == ["abrir_web"], CALLED)
    check("E: and every call of that turn is answered", valid_calls(llm.bodies[1]), llm.bodies[1]["messages"][-5:])
    check("E: the model knows what did run", "abrir_web" in users(llm.bodies[1])[-1])


def test_correction_does_not_wait_for_a_look():
    eng, llm, _ev = new_engine([{"calls": [("esperar", {"texto": "x"})]}, {"content": "Vale, paré."}])
    old = desktop.THREAD_SAFE
    desktop.THREAD_SAFE = set(old) | {"esperar"}
    try:
        RESULT["esperar"] = lambda a: (time.sleep(3), {"text": "nada", "ok": False})[1]
        t = eng.submit("espera a que cargue y avísame")
        wait_for(lambda: CALLED)
        t0 = time.monotonic()
        eng.inject(t.id, "deja eso, mira la otra página", "modify")
        wait_for(lambda: len(llm.bodies) >= 2, 4)
        check("E: a wait of the old plan is left at once", time.monotonic() - t0 < 1, time.monotonic() - t0)
        ended(t)
        # an action is not: it really happens, so its real result is what the model gets
        eng, llm, _ev = new_engine([{"calls": [("volumen", {"accion": "fijar", "valor": "30"})]}, {"content": "Vale."}])
        desktop.THREAD_SAFE = set(old) | {"volumen"}
        RESULT["volumen"] = lambda a: (time.sleep(.4), {"text": "Volumen al 30", "ok": True})[1]
        t = eng.submit("pon el volumen a 30")
        wait_for(lambda: CALLED)
        eng.inject(t.id, "no, a 50", "modify")
        ended(t)
        check("E: an action already running is told as it ended", "Volumen al 30" in json.dumps(llm.bodies[-1]["messages"]))
    finally:
        desktop.THREAD_SAFE = old


def test_repeating_what_he_corrected():
    page = {"url_o_busqueda": "https://correo.ejemplo"}
    eng, llm, _ev = new_engine([{"calls": [("abrir_web", page)]}, {"wait": 2}, {"calls": [("abrir_web", page)]},
                                {"calls": [("teclas", {"teclas": "ctrl+shift+n"})]}, {"content": "Abrí la privada."}])
    t = eng.submit("abre incógnito")
    wait_for(lambda: len(llm.bodies) == 2)
    eng.inject(t.id, "te estoy diciendo incógnito", "modify")
    ended(t)
    check("A: the same call he corrected is not run again", [n for n, _a in CALLED] == ["abrir_web", "teclas"], CALLED)
    check("A: and she is told why", "él te corrigió" in json.dumps(llm.bodies[3]["messages"][-1], ensure_ascii=False))


def test_second_correction_says_so():
    eng, llm, _ev = new_engine([{"wait": 2}, {"wait": 2}, {"content": "Hecho."}])
    t = eng.submit("abre incógnito")
    wait_for(lambda: len(llm.bodies) == 1)
    eng.inject(t.id, "te dije incógnito", "modify")
    wait_for(lambda: len(llm.bodies) == 2)
    eng.inject(t.id, "Artemis, incógnito", "modify")
    ended(t)
    txt = users(llm.bodies[2])[-1]
    check("A: the second time she knows he is repeating himself", "te dije incógnito" in txt and "Cambia de vía" in txt, txt)


def test_correction_at_the_very_end_is_not_lost():
    eng, llm, _ev = new_engine([{"content": "Listo, abrí la página."}, {"content": "Abrí la privada."}])
    t = None
    rec, hit = eng.sched.seal, []

    def seal(task):  # he speaks in the instant the answer is being closed
        if not hit:
            hit.append(eng.inject(task.id, "no, en incógnito", "modify"))
        return rec(task)
    eng.sched.seal = seal
    t = eng.submit("abre la página")
    ended(t)
    check("E: a correction in the last instant is still obeyed", hit == [True] and t.result == "Abrí la privada.", (hit, t.result))
    check("E: after the end it is refused (a new task takes it)", eng.inject(t.id, "otra cosa", "modify") is False)


def test_hold_while_he_is_being_understood():
    eng, llm, _ev = new_engine([{"wait": .3, "calls": [("abrir_web", {"url_o_busqueda": "a.ejemplo"})]}, {"content": "Vale."}])
    t = eng.submit("abre la página")
    wait_for(lambda: llm.bodies)
    eng.sched.hold(1.5)  # his words are at the router
    time.sleep(.8)
    check("E: no new step starts while his words are being routed", not CALLED, CALLED)
    eng.inject(t.id, "no la abras", "modify")
    ended(t)
    check("E: and the old step never runs", not CALLED, CALLED)


# ------------------------------------------------------------------ D
def test_stuck_task_stops_early_and_says_why():
    RES = {"text": "No pude abrir la ventana privada: el atajo no respondió", "ok": False}
    notes = []

    def script(body, n):
        notes.append(users(body)[-1])
        if body["tool_choice"] == "none":
            return {"content": ""}
        return {"calls": [("abrir_web", {"url_o_busqueda": f"https://correo.ejemplo/{n}"})]}
    eng, llm, _ev = new_engine(script)
    RESULT["abrir_web"] = lambda a: RES
    t = eng.submit("abre incógnito")
    ended(t)
    check("D: a stuck task costs a few calls, not 264k tokens", len(llm.bodies) <= 6 and t.tokens_in <= 60_000,
          (len(llm.bodies), t.tokens_in))
    check("D: after two failures she is told to change her way", any("Usa otra distinta" in x for x in notes))
    check("D: the closing order gives the real cause and forbids excuses", "el atajo no respondió" in notes[-1]
          and "no culpes al navegador" in notes[-1], notes[-1])
    check("D: even with no words from the model, the true cause is said", "atajo no respondió" in (t.result or ""), t.result)


def test_same_page_again_and_again():
    def script(body, n):  # the real loop: it opens the same page and reads it, for ever
        if body["tool_choice"] == "none":
            return {"content": "No pude."}
        return {"calls": [("abrir_web", {"url_o_busqueda": "https://correo.ejemplo"})] if n % 2 else [("leer", {"que": "web"})]}
    eng, llm, _ev = new_engine(script)
    RESULT["abrir_web"] = lambda a: {"text": "Abrí correo.ejemplo", "ok": True}
    RESULT["leer"] = lambda a: {"text": f"Hora 10:0{len(CALLED) % 10}\nBandeja\nRedactar\nEnviados", "ok": True}
    t = eng.submit("abre incógnito")
    ended(t)
    check("D: opening the same page again is not progress", len(llm.bodies) <= 10, len(llm.bodies))


def test_other_addresses_and_always_the_same_page():
    def script(body, n):  # each time another address («it opened»), and the page behind is always the same
        if body["tool_choice"] == "none":
            return {"content": "No pude."}
        return {"calls": [("abrir_web", {"url_o_busqueda": f"https://{'abcdefghijklmnopqrstuvwxyz'[n // 2 % 26]}.ejemplo"})
                          if n % 2 else ("leer", {"que": "web"})]}
    eng, llm, _ev = new_engine(script)
    RESULT["abrir_web"] = lambda a: {"text": f"Abrí {a['url_o_busqueda']}", "ok": True}
    RESULT["leer"] = lambda a: {"text": "\n".join(["Iniciar sesión", f"Hora 10:0{len(CALLED) % 10}"] + [f"enlace {c}" for c in
                                "abcdefgh"]), "ok": True}
    t = eng.submit("entra al correo en privado")
    ended(t)
    check("D: other addresses, always the same page: she stops early", len(llm.bodies) <= 11, (len(llm.bodies), t.tokens_in))


def test_deleting_one_by_one_is_progress():
    left = [f"proyecto {c}" for c in "abcdefghijkl"]

    def script(body, n):
        if not left:
            return {"content": "Borré los doce."}
        return {"calls": [("pulsar", {"id": "9"})] if n % 2 else [("leer", {"que": "web"})]}
    eng, llm, _ev = new_engine(script)
    RESULT["pulsar"] = lambda a: (left.pop(), {"text": "Pulsé «Eliminar».", "ok": True})[1]
    RESULT["leer"] = lambda a: {"text": "\n".join(["Proyectos", "Nuevo", "Cuenta", "Ayuda"] + left), "ok": True}
    t = eng.submit("borra los doce proyectos")
    ended(t)
    check("D: the same button, a shorter list each time: it goes on to the end", not left and t.result == "Borré los doce.",
          (left, t.result, t.wrap_up))


def test_long_useful_work_is_not_cut():
    n_items = 24

    def script(body, n):
        if n > n_items:
            return {"content": "Borré los doce."}
        return {"calls": [("escribir", {"id": "5", "texto": f"proyecto-{'abcdefghijklmnopqrstuvwxyz'[n // 2]}"})
                          if n % 2 else ("pulsar", {"id": "9"})]}
    eng, llm, _ev = new_engine(script)
    RESULT["pulsar"] = lambda a: {"text": "Pulsé «Eliminar».", "ok": True}
    RESULT["escribir"] = lambda a: {"text": f"Escribí {a['texto']}", "ok": True}
    t = eng.submit("borra los doce proyectos")
    ended(t)
    check("D: a long chain that advances runs to its end", t.result == "Borré los doce." and len(CALLED) == n_items,
          (len(CALLED), t.result))


def test_complaint_is_checked_not_answered_from_memory():
    eng, llm, _ev = new_engine([{"content": "Ya estás dentro del correo."}, {"content": "Ya estás dentro del correo."},
                                {"calls": [("leer", {"que": "web"})]}, {"content": "No has entrado: la página pide la clave."}])
    t1 = eng.submit("entra a mi correo")
    ended(t1)
    real, intent.relacion = intent.relacion, lambda *a, **k: {"nada": .02, "sigue": .1, "queja": .88}
    try:
        t2 = eng.submit("después de veinte mil llamados y no estoy dentro")
        ended(t2)
    finally:
        intent.relacion = real
    check("D: she looks before saying it is done", CALLED == [("leer", {"que": "web"})], CALLED)
    check("D: and says what is really there", t2.result == "No has entrado: la página pide la clave.", t2.result)


# ------------------------------------------------------------------ B
def test_what_she_learns():
    obs = memory._OBS
    q = []
    store.subscribe(q.append, kinds={"utterance", "route", "tool", "task_state", "correction"})

    def pump():
        while q:
            obs.handle_event(q.pop(0))
        store.flush()

    def mems():
        return store.query("SELECT id, text, source FROM memories WHERE kind = 'correction' AND active = 1 ORDER BY id")

    def said(text, task=None, intent_="modify", **kw):
        store.event("utterance", {"text": text, "for_aura": True, "why": "busy"}, text)
        store.event("route", {"intent": intent_, "target": task, "text": text, **kw}, text, task=task)
        if intent_ == "modify":
            store.event("correction", {"text": text, "task": task, "intent": "modify", "conf": 1, **kw}, text, task=task)
        pump()
    store.task_state("t1", "running", text="¿puedes cerrar esa ventana?")
    store.task_state("t1", "done", result="Listo, cerré la ventana de la bóveda")
    store.task_state("t2", "running", text="abre incógnito y entra al correo")
    store.tool("t2", "abrir_web", {"url_o_busqueda": "correo.ejemplo"}, {"text": "Abrí la pestaña", "ok": True})
    for x in ("No, te dije una pestaña en incógnito", "te estoy diciendo incógnito", "no, te dije una pestaña en incógnito"):
        said(x, "t2")
    store.task_state("t2", "done", result="Abrí la ventana privada")
    pump()
    m = mems()
    check("B: one lesson for the task he corrected", len(m) == 1 and m[0]["source"].endswith(":t2"), m)
    check("B: it says what she did, his words once and how it ended", m and m[0]["text"].count("pestaña en incógnito") == 1
          and "abrir_web" in m[0]["text"] and "Abrí la ventana privada" in m[0]["text"], m)
    store.task_state("t3", "running", text="pon música")
    said("no, mejor jazz", "t3")
    store.task_state("t3", "done", result="Puse jazz")
    pump()
    check("B: nothing had been done yet: no lesson", len(mems()) == 1, mems())
    store.task_state("t4", "running", text="busca un hotel")
    store.tool("t4", "abrir_web", {"url_o_busqueda": "hoteles"}, {"text": "Abrí", "ok": True})
    said("no, eso no", "t4", source="fallback", conf=0.5)
    store.task_state("t4", "done", result="Encontré uno")
    pump()
    check("B: the router was guessing: nothing is learnt", len(mems()) == 1, mems())
    real, intent.relacion = intent.relacion, lambda *a, **k: {"nada": .1, "sigue": .1, "queja": .8}
    try:
        said("No, eso no era un hotel", None, "new_task")
        n = len(mems())
        store.task_state("t5", "running", text="otra cosa")
        said("No, eso está mal", None, "new_task")
        check("B: idle, it goes to the task that has just ended; with another running, to none", n == 2 and len(mems()) == 2, mems())
    finally:
        intent.relacion = real
    store.task_state("t5", "done", result="ok")
    # the false ones already stored: the shape the old code wrote
    store.task_state("t6", "running", text="¿puedes cerrar esa ventana?")
    store.task_state("t6", "done", result="Listo, cerré la ventana")
    time.sleep(.02)
    store.task_state("t7", "running", text="abre incógnito")
    key6 = store.task_key("t6")
    for x in ("te dije una pestaña en incógnito", "Artemis, incógnito"):
        store.event("route", {"intent": "modify", "target": "t7", "text": x}, x, task="t7")
        memory.remember(f"Corrección: a «¿puedes cerrar esa ventana?» respondí/hice «Listo, cerré la ventana» y el usuario dijo «{x}»",
                        "correction", source=key6)
    before = mems()
    bad = memory.correcciones_falsas()
    check("B: the false ones already stored are found, the true ones are not", len(bad) == 2 and all("t7" in b["why"] for b in bad), bad)
    check("B: looking does not change anything", mems() == before)
    memory.correcciones_falsas(aplicar=True)
    total = store.query("SELECT count(*) AS n FROM memories WHERE kind = 'correction'")[0]["n"]
    check("B: set aside, never deleted", len(mems()) == len(before) - 2 and total == len(before), (mems(), total))
    memory.restaurar_correcciones()
    check("B: and they can come back", len(mems()) == len(before))


# ------------------------------------------------------------------ C
def _app(g, late, armed=True, media=(), charla=0, **st):
    now = time.monotonic()
    a = NS(settings={**g.DEFAULTS, **st}, conversation_until=now - late, followup_armed=armed, _utt_start=now,
           last_said="Listo.", media_playing=media, _charla=[now] * charla,
           engine=NS(sched=NS(last_ended=lambda: None)))
    a._seguir_open = lambda: g.App._seguir_open(a)
    a._para_asistente = g.App._para_asistente
    return a


def test_lines_without_her_name():
    import aura_app as g
    if not hasattr(g, "App"):
        g.App = next(c for c in vars(g).values() if isinstance(c, type) and "_sigue" in vars(c))
    real, p = intent.relacion, {"v": .95}
    intent.relacion = lambda *a, **k: {"nada": 1 - p["v"], "sigue": p["v"], "queja": 0.0}
    sig = lambda **k: g.App._sigue(_app(g, **k), "la otra ya la puedes cerrar")  # noqa: E731
    try:
        check("C: a clear continuation 16 s later is hers", sig(late=16).startswith("sigue:"))
        check("C: 40 s later it is not judged", sig(late=40) == "")
        check("C: his setting", sig(late=16, seguir_s=0) == "" and sig(late=40, seguir_s=60).startswith("sigue:"))
        check("C: no conversation just before: only her name", sig(late=5, armed=False) == "")
        a = _app(g, 16)
        a._real_busy, a.voice_out, a.voice_speaking = lambda: False, NS(speaking=False), False
        g.App._charla_cierra(a)  # the app's own tick, seconds after the window: it used to end this too
        check("C: after the app closes the window, his next line is still judged",
              not a.followup_armed and g.App._sigue(a, "la otra ya la puedes cerrar").startswith("sigue:"))
        a._charla_hasta = None
        check("C: and not once something else came in between", g.App._sigue(a, "la otra ya la puedes cerrar") == "")
        check("C: the follow-up window turned off turns this off too", sig(late=5, followup_s=0) == "")
        check("C: with a video playing the bar is higher", sig(late=16, media=("brave",)) == "")
        check("C: and with other people talking", sig(late=16, charla=2) == "")
        p["v"] = .5
        check("C: unsure: the router decides", sig(late=16).startswith("duda:"))
        check("C: unsure with a video playing: silence, no call", sig(late=16, media=("brave",)) == "")
        check("C: unsure about ONE word («ciérralo»): the router decides too",
              g.App._sigue(_app(g, 4), "ciérralo").startswith("duda:"))
        p["v"] = .95
        check("C: one or two words are never taken without asking («osito, pero»)",
              g.App._sigue(_app(g, 4), "osito, pero").startswith("duda:"))
        p["v"] = .05
        check("C: house talk: silence, no call", sig(late=16) == "")
        rc, nada = intent.classify, {"v": .005}
        intent.classify = lambda *a, **k: NS(probs={"not_for_aura": nada["v"]})
        check("C: another subject, clearly said to an assistant: the router decides", sig(late=16).startswith("duda:"))
        check("C: not with a video playing", sig(late=16, media=("brave",)) == "")
        nada["v"] = .3
        check("C: not so clear: silence", sig(late=16) == "")
        intent.classify = rc
        intent.relacion = lambda *a, **k: None
        check("C: classifier not ready: silence", sig(late=16) == "")
    finally:
        intent.relacion = real
    store.flush()
    rows = store.query("SELECT data FROM events WHERE kind = 'seguimiento'")
    check("C: every decision is logged with its reason", len(rows) >= 8 and all("razon" in str(r["data"]) for r in rows), len(rows))
    import router
    u = router.build_user("ciérrala", {"last_said": "Listo", "since_said": 14, "sin_nombre": True})
    check("C: the router knows he did not say her name", "sin nombrar a Artemis" in u and "hace 14 s" in u, u)


def test_the_app_end_to_end():
    """The app's own path (no window): a line without her name -> judged -> router -> task; a correction -> engine."""
    import aura_app as g
    from gi.repository import GLib
    import router
    log = []
    any_ = type("Any", (), {"__getattr__": lambda s, n: (lambda *a, **k: log.append((n, a)))})
    eng, llm, _ev = new_engine([])
    eng.submit = lambda text, mode, source: log.append(("task", text)) or None
    a = g.App.__new__(g.App)
    a.__dict__.update(settings={**g.DEFAULTS, "open_mic": True}, engine=eng, companion=any_(), pop=any_(), hud=None,
                      voice_out=NS(speaking=False, say=lambda *x, **k: None, hush=lambda: None, fade_out=lambda: None,
                                   drop=lambda t: log.append(("drop", t)), unduck=lambda: None, said=""),
                      voice_speaking=False, speaker=None, confirm_current=None, one_shot=False, pending_parts=[], pending_timer=0,
                      stt_pending=0, speaking_now=False, routing=0, task_ui={}, tts_v2=True, vocab_names="", part_open=False,
                      followup_armed=True, conversation_until=time.monotonic() - 13, last_said="Tus datos quedaron guardados.",
                      _last_said=("Tus datos quedaron guardados.", time.monotonic() - 16), duck_until=0.0, media_playing=())
    a._hud_sync = a._feed_soon = a._pop_refresh = a._sync_ear = lambda *x: None
    a._is_echo, a._fondo, a._start_task = lambda t: False, lambda: "", lambda text, mode, src: log.append(("task", text))
    old = intent.relacion, router.llm_route
    val = {"p": .5, "route": router.Decision("new_task", mode="parallel", text="x", source="llm")}
    intent.relacion = lambda *x, **k: {"nada": 1 - val["p"], "sigue": val["p"], "queja": 0.0}
    seen = []
    router.llm_route = lambda text, ctx, cfg: seen.append((text, ctx)) or val["route"]

    def say(text, late=13):
        log.clear(), seen.clear()
        store.flush()
        dichas = lambda: store.query("SELECT count(*) AS n FROM events WHERE kind='utterance'")[0]["n"]  # noqa: E731
        antes = dichas()
        a.conversation_until = time.monotonic() - late
        a._utt_start = time.monotonic()
        a._transcribed(text, None, complete=True)
        t0 = time.monotonic()
        while time.monotonic() < t0 + 15:  # until it is decided, however busy the PC is
            GLib.MainContext.default().iteration(False)
            time.sleep(.005)
            if time.monotonic() > t0 + .3 and not a.routing:
                store.flush()
                if dichas() > antes:
                    break
        store.flush()
        return [x[1] for x in log if x[0] == "task"], store.query("SELECT data FROM events WHERE kind='utterance' ORDER BY id DESC LIMIT 1")[0]["data"]
    line = "Okay, entonces ahora si yo no lo relleno puedes usarlo en cualquiera"
    try:
        got, ut = say(line)
        check("C: doubtful, the router says yes: she does it", got == ["x"] and re.search(r"for_aura\W+true", str(ut), re.I), (got, ut))
        check("C: the router was told he did not name her", seen and seen[0][1].get("sin_nombre") is True, seen)
        val["route"] = router.Decision("not_for_aura", text=line, source="llm")
        got, ut = say(line)
        check("C: the router says no: silence", got == [] and "libre y no dirigido" in str(ut), (got, ut))
        val["route"] = router.Decision("new_task", text=line, source="fallback")
        check("C: no router and not sure: silence", say(line)[0] == [])
        dichos = []
        a._reply = lambda text, **k: dichos.append(text)
        g.llamada.en_llamada = lambda: []
        remark = "Okey, ¿sabes qué me pareció gracioso? Que te estaba viendo desde la oficina, cómo Claude te entrenaba"
        val.update(p=.68, route=router.Decision("chitchat", text=remark, reply="¡Qué risa vernos desde allá!", source="llm"))
        say(remark)
        check("C: a remark that goes on with the conversation is answered", dichos == ["¡Qué risa vernos desde allá!"], dichos)
        dichos.clear()
        val["p"] = .4
        check("C: less sure: she does not chat with the room", say(remark)[0] == [] and not dichos, dichos)
        log.clear()
        a.dispatch(router.Decision("chitchat", text="x", source="llm"), "Okay, pero es raro que sueñe que te toca", "voice")
        check("C: a remark and no answer from the router: the engine answers", [x for x in log if x[0] == "task"] != [], log)
        log.clear()
        a.dispatch(router.Decision("chitchat", text="x", source="llm"), "Okay, pues, gracias.", "voice")
        g.llamada.en_llamada = lambda: ["Meet"]
        a.dispatch(router.Decision("chitchat", text="x", source="llm"), "Okay, pero es raro que sueñe que te toca", "voice")
        check("C: «ok, gracias», or a remark in a call: nothing", not [x for x in log if x[0] == "task"], log)
        g.llamada.en_llamada = lambda: []
        val["p"] = .05
        check("C: house talk: silence and no call", say("cierra la llave del agua que se riega")[0] == [] and not seen)
        val["p"] = .95
        check("C: a clear one acts", len(say("la otra terminal que tú abriste ya la puedes cerrar")[0]) == 1)
        # a correction from the app: it reaches the task he means, the old speech is dropped, his own words arrive
        eng.submit = type(eng).submit.__get__(eng)
        llm.script = [{"wait": 3}, {"content": "Hecho en incógnito."}]
        t = eng.submit("abre la página", "parallel", "voice")
        a.task_ui[t.id] = {"live": True, "followup": True, "speech": ["Abrí la"], "spoken": ["Abrí la"], "blocks": 1}
        wait_for(lambda: llm.bodies)
        log.clear()
        a.dispatch(router.Decision("modify", target=t.id, text="Hazlo en incógnito", source="llm"), "te dije incógnito", "voice")
        ended(t)
        check("E: her words of the old plan are dropped", ("drop", t.id) in log and a.task_ui[t.id]["speech"] == [], log)
        check("A: the model reads his words and what they mean", "te dije incógnito (es decir: Hazlo en incógnito)" in
              users(llm.bodies[-1])[-1], users(llm.bodies[-1])[-1])
        log.clear()
        a.dispatch(router.Decision("modify", target=t.id, text="en incógnito"), "en incógnito", "voice")
        check("A: too late for that task: a new one, never another task's", ("task", "en incógnito") in log, log)
    finally:
        intent.relacion, router.llm_route = old


def test_measure_on_heldout():
    import aura_app as g
    intent._embed_batch(["calentar"])
    if not wait_for(lambda: intent.relacion("hola", "hola", "hola", 1.0) is not None, 100):
        print("[SKIP] no hay modelo local de embeddings")
        return
    rows = [json.loads(x) for x in (HERE / "seguir_heldout.jsonl").read_text(encoding="utf-8").splitlines()]
    train = intent.SEGUIR.read_text(encoding="utf-8")
    pos = [(t, r["a"], r["k"], k) for r in rows for k in "sq" for t in r.get(k, [])]
    neg = [t for r in rows for t in r.get("n", [])]
    neg += [r["t"] for r in map(json.loads, (HERE / "intent_heldout.jsonl").read_text(encoding="utf-8").splitlines())
            if r["l"] == "not_for_aura"]
    ctx = [(r["a"], r["k"]) for r in rows if "a" in r]
    check("held-out lines are not in the examples", not [t for t in [x[0] for x in pos] + neg if json.dumps(t, ensure_ascii=False) in train])
    yes = [1 - intent.relacion(t, a, k, 1)["nada"] for t, a, k, _l in pos]
    no = [1 - intent.relacion(t, a, k, 1)["nada"] for t in neg for a, k in ctx]
    share = lambda xs, lo, hi=2: sum(lo <= x < hi for x in xs) / len(xs)  # noqa: E731
    print(f"  {len(pos)} continuations, {len(neg)} background lines x {len(ctx)} conversations")
    print(f"  his: before 0% heard; now {share(yes, g.SIGUE_SI):.0%} at once, {share(yes, g.SIGUE_DUDA, g.SIGUE_SI):.0%} to the "
          f"router, {share(yes, 0, g.SIGUE_DUDA):.0%} lost")
    print(f"  background: {share(no, g.SIGUE_SI):.2%} accepted, {share(no, g.SIGUE_DUDA, g.SIGUE_SI):.0%} to the router; "
          f"with noise {share(no, g.SIGUE_SI_RUIDO):.2%}")
    check("C: background accepted without asking <= 1%", share(no, g.SIGUE_SI) <= 0.01)
    check("C: with a video or people talking, <= 0.2%", share(no, g.SIGUE_SI_RUIDO) <= 0.002)
    check("C: at most a third of the background costs a small call", share(no, g.SIGUE_DUDA, g.SIGUE_SI) <= 0.34)
    check("C: at least 85% of his lines are heard or judged", share(yes, g.SIGUE_DUDA) >= 0.85)
    real = [x for x in pos if x[0].startswith(("Okay, entonces ahora", "Estamos en la pantalla", "la otra terminal de Claude"))]
    check("C: his three lines of 20/12 are not lost", len(real) == 3 and all(1 - intent.relacion(t, a, k, 1)["nada"] >= g.SIGUE_DUDA
                                                                             for t, a, k, _l in real))
    cortas = [json.loads(x) for x in (HERE / "seguir_cortas_heldout.jsonl").read_text(encoding="utf-8").splitlines()]
    si = [(t, 1 - intent.relacion(t, r["a"], r["k"], 1)["nada"]) for r in cortas for k in "sq" for t in r.get(k, [])]
    ru = [1 - intent.relacion(t, r["a"], r["k"], 1)["nada"] for t in cortas[-1]["n"] for r in cortas if "a" in r]
    check("held-out short lines are not in the examples", not [t for t, _p in si if json.dumps(t, ensure_ascii=False) in train])
    print(f"  short orders in 6 languages: {sum(p >= g.SIGUE_DUDA for _t, p in si)}/{len(si)} heard or judged; "
          f"short background to the router {share(ru, g.SIGUE_DUDA):.0%}, accepted {share(ru, g.SIGUE_SI):.1%}")
    check("C: short orders are heard or judged", share([p for _t, p in si], g.SIGUE_DUDA) >= 0.95, [t for t, p in si if p < g.SIGUE_DUDA])
    check("C: short background is never accepted without asking", share(ru, g.SIGUE_SI) <= 0.01)
    check("C: and seldom asks", share(ru, g.SIGUE_DUDA) <= 0.25)
    qs = [intent.es_queja(intent.relacion(t, a, k, 1)) for t, a, k, l in pos if l == "q"]
    ss = [intent.es_queja(intent.relacion(t, a, k, 1)) for t, a, k, l in pos if l == "s"]
    print(f"  complaints seen as such {sum(qs)}/{len(qs)}; next steps taken for a complaint {sum(ss)}/{len(ss)}")
    check("D: complaints are told from next steps", sum(qs) / len(qs) >= 0.75 and sum(ss) / len(ss) <= 0.15)
    ctx1 = {"tasks": [{"id": "t1", "state": "running", "text": "abre una ventana de incógnito y entra al correo"}], "recent": "t1",
            "hands_owner": "t1", "recent_age": 30, "recent_acted": True, "recent_source": "voice"}
    import router
    for t in ("Artemis, te dije una pestaña en incógnito", "te estoy diciendo incógnito"):
        d = router.fallback(t, ctx1, "timeout")
        check(f"A: the router did not answer: «{t}» still corrects the task", d.intent == "modify" and d.target == "t1", d)
    check("A: and an unrelated request is still a new one", router.fallback("pon música", ctx1, "timeout").intent == "new_task")
    cada = []
    for i in range(20):
        t0 = time.perf_counter()
        intent.relacion(f"y la carpeta número {i} también ciérrala", ctx[0][0], ctx[0][1], 1)
        cada.append((time.perf_counter() - t0) * 1000)
    ms = sorted(cada)[5]  # its own cost: the slow ones are the machine's load, not hers
    check("C: judged in < 60 ms", ms < 60, ms)
    print(f"  {ms:.0f} ms per line")


if __name__ == "__main__":
    engine.vocab = engine.memory = engine.mejoras = engine.rutinas = None
    desktop.run, desktop.snapshot = fake_run, lambda: SNAP["text"]
    desktop.browser_map.refrescar = lambda *_a, **_k: None  # no GTK loop here to look at the windows
    desktop._target_xid, desktop.windows_for = 0, lambda name, args: set()
    only = sys.argv[1:]
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and (not only or any(o in name for o in only)):
            print(f"-- {name}")
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name}: {type(exc).__name__}: {exc}", False)
    print("FAILS:", FAILS, flush=True)
    os._exit(1 if FAILS else 0)
