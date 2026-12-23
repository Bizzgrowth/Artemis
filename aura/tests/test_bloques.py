"""Several conversations open at once: no block is lost or crossed, in her history, after a restart and in the panel."""
import os
import sys
import tempfile
import threading
from types import SimpleNamespace

os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "aura.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import store  # noqa: E402
import engine  # noqa: E402
import aura_app as gui  # noqa: E402
from tasks import Scheduler  # noqa: E402


def motor():
    e = engine.Engine.__new__(engine.Engine)
    e.history, e.last_turn, e.log, e.hist_lock = [], 0.0, lambda *_: None, threading.Lock()
    e.sched = Scheduler(lambda t: None)  # tasks stay «running»: several open
    e.post, e.on_event = lambda fn: None, None
    return e


def turnos(e):
    return [m["content"].split("\n")[0] for m in e.history]


def reanudar():
    old = f"{store.session() + 7}"  # another process's tasks
    store.task_state(f"{old}:t1", "queued", text="abre el correo")
    store.task_state(f"{old}:t2", "running", text="(charla de la tele)")
    store.task_state(f"{old}:t2", "done", result="")  # silent: not for her
    store.task_state("mejora:14", "running", text="mejora: arregla el historial")
    store.task_state("mejora:14", "done", result="hecha")
    e = motor()
    now = e.sched.submit("lo que digo ahora")
    store.task_state(now.id, "running", text=now.text)
    e._seed_history()
    assert turnos(e)[::2] == ["abre el correo"], e.history


def varias_a_la_vez():
    e = motor()
    a = e.submit("pon música")
    b = e.submit("busca vuelos")
    c = e.submit("escribe a Ana", "queue")
    assert c.state == "queued"
    e.sched.inject(a.id, "mejor salsa")  # a correction it never gets to read
    e._finish(b, "Hay tres vuelos.", "")
    e.cancel(c.id)
    e._record(a, "Lo dejé porque me lo cancelaste.", "cancelada por el usuario")
    said = turnos(e)[::2]
    for want in ("busca vuelos", "escribe a Ana", "pon música (luego corrigió: «mejor salsa»)"):
        assert said.count(want) == 1, (want, e.history)
    assert [m["role"] for m in e.history] == ["user", "assistant"] * (len(e.history) // 2)
    assert e.history[e.history.index(next(m for m in e.history if "busca vuelos" in m["content"])) + 1][
        "content"] == "Hay tres vuelos."


def refresca(feed):
    """_feed_refresh reads the store on a worker and fills the panel on the interface thread: here, both at once."""
    def post(fn, *a):
        fn(*a)
    gui.bucle.post, antes, hilo = post, gui.bucle.post, threading.Thread
    try:
        ns = SimpleNamespace(pop=SimpleNamespace(set_feed=feed.extend), _feed_soon=lambda: None)
        ns._feed_fill = lambda rows: gui.App._feed_fill(ns, rows)
        threading.Thread = lambda target, **kw: SimpleNamespace(start=target)  # the worker runs right here
        gui.App._feed_refresh(ns)
    finally:
        gui.bucle.post, threading.Thread = antes, hilo


def panel():
    def say(text, task, append):
        store.event("say", {"level": 0, "append": append}, text, task=task)

    def yo(text):
        store.event("utterance", {"for_aura": True}, text)

    for n in range(5):
        yo(f"relleno {n}")
    say("A1.", "t1", False)
    say("B1.", "t2", False)
    say("A2.", "t1", True)
    yo("otra cosa")
    say("B2.", "t2", True)
    say("A3.", "t1", True)
    store.flush()
    feed = []
    refresca(feed)
    assert [i["text"] for i in feed if i["who"] == "aura"] == ["A1. A2. A3.", "B1. B2."], feed
    # the oldest reply that fits keeps its first part
    say("C1.", "t3", False)
    say("C2.", "t3", True)
    for n in range(7):
        yo(f"nuevo {n}")
    store.flush()
    feed.clear()
    refresca(feed)
    assert len(feed) == 8 and feed[-1]["text"] == "C1. C2.", feed


def no_hablada_queda():
    seen = []
    app = SimpleNamespace(last_utt={"tid": "t9", "t": 10.0}, _feed_soon=lambda: seen.append(1))
    gui.App._speech_flush(app, "t1", {"speech": ["Tu vuelo sale a las ocho."], "t0": 0.0, "source": "voice"}, True)
    store.flush()
    r = store.recent("say", limit=1)[0]
    assert r["text"] == "Tu vuelo sale a las ocho." and r["data"]["muda"] and seen, r


if __name__ == "__main__":
    reanudar()
    varias_a_la_vez()
    panel()
    no_hablada_queda()
    print("ok")
