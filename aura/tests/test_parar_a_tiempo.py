"""Stopping in time: a complaint about what she is doing stops the task before she answers, and «para» /
«cancela» stop her while he is still talking (the live draft), only when the local classifier is sure."""
import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import router  # noqa: E402

CTX = {"tasks": [{"id": "t1", "state": "running", "text": "manda los mensajes"}], "recent": "t1", "busy": True}


def test_router_flag():
    d = router.parse('{"intent":"modify","target":"t1","text":"¿por qué te metes ahí?","conf":0.9,"parar":true}', "x", CTX)
    assert d.intent == "modify" and d.extra.get("parar") is True, d
    d = router.parse('{"intent":"modify","target":"t1","text":"en Brave","conf":0.9,"parar":false}', "x", CTX)
    assert not d.extra.get("parar"), d
    d = router.parse('{"intent":"new_task","text":"abre algo","conf":0.9,"parar":true}', "x", CTX)
    assert not d.extra.get("parar"), d  # only a correction of a running task stops it


def _app(busy=True, engaged=True, label="cancel_all", p=0.97):
    import aura_app as g
    a = g.App.__new__(g.App)
    log = []
    a.engine = types.SimpleNamespace(busy=busy)
    a.voice_out = types.SimpleNamespace(speaking=False)
    a.voice_speaking = False
    a.confirm_current = None
    a._route_ctx = lambda: {"busy": busy, "speaking": False}
    a._engaged = lambda: engaged
    a.stop_all = lambda: log.append("stop")
    g.intent.classify = lambda text, ctx, wait=0.35: types.SimpleNamespace(label=label, p=p)
    g.bucle.post = lambda fn, *args: fn(*args)  # the interface loop (GTK or Qt): run at once
    if getattr(g, "GLib", None) is not None:
        g.GLib.idle_add = lambda fn, *args: fn(*args)
    g.sev = lambda *a, **k: None
    return a, log


def _run(a, draft):
    before = set(threading.enumerate())
    a._parar_en_vivo(draft)
    for t in set(threading.enumerate()) - before:
        t.join(2)


def test_live_stop():
    a, log = _app()
    _run(a, "cancela, cancela")
    assert log == ["stop"], log
    _run(a, "cancela otra vez")  # once is enough: no second stop right after
    assert log == ["stop"], log
    for kw in ({"busy": False}, {"engaged": False}, {"p": 0.6}, {"label": "new_task"}):
        a, log = _app(**kw)
        _run(a, "para")
        assert log == [], (kw, log)
    a, log = _app()
    _run(a, " ".join(["palabra"] * 13))  # a long sentence is not a stop said in passing
    assert log == [], log


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except Exception as exc:  # noqa: BLE001
                fails += 1
                print("FAIL", name, exc)
    sys.exit(1 if fails else 0)
