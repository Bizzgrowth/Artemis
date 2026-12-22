#!/usr/bin/python3
"""How long she listens without her name, and that saving settings never makes the window wait. No window, no API."""
import json, os, sys, tempfile, threading, time
from pathlib import Path
from types import SimpleNamespace as NS

os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aura_app as g  # noqa: E402
import store  # noqa: E402

fails = 0
App = next(c for c in vars(g).values() if isinstance(c, type) and "_followup" in vars(c))


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"))


def f(said="", ago=1.0, heard=None, quota=0, **st):
    now = time.monotonic()
    return App._followup(NS(settings={"followup_s": 5, **st}, _last_said=(said, now - ago) if said else None,
                            _heard_at=now - heard if heard is not None else 0.0, voice_out=NS(quota_until=quota)))


check("his setting, as is, after a plain answer", f("Listo, abrí YouTube.") == 5)
check("longer after her own question", f("¿Quieres que lo abra?") == 15)
check("adjustable", f("¿Lo abro?", followup_pregunta_s=30) == 30)
check("once he answered it, back to normal", f("¿Lo abro?", ago=5, heard=1) == 5)
check("an old question does not count", f("¿Lo abro?", ago=90) == 5)
check("mute: he gets the time to read it", 9 <= f("una frase de doce palabras que él tiene que leer en la pantalla", quota=time.time() + 99) <= 11)
check("0 turns it off", f("¿Lo abro?", followup_s=0) == 0)

g.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
gate, real = threading.Event(), g.os.replace
g.os.replace = lambda *a: (gate.wait(5), real(*a))  # a disk that takes its time
try:
    app = NS(settings={"n": 0})
    t0 = time.monotonic()
    for i in range(40):
        app.settings["n"] = i
        App.save(app)
    ms = (time.monotonic() - t0) * 1000
    check("40 saves with the disk stuck: the window does not wait", ms < 100, ms)
finally:
    gate.set()
for _ in range(100):
    if g._SAVE["data"] is None:
        break
    time.sleep(0.02)
g.os.replace = real
check("the last value is what is on disk", json.loads(g.CONFIG_FILE.read_text())["n"] == 39)
check("only for him", g.CONFIG_FILE.stat().st_mode & 0o77 == 0, oct(g.CONFIG_FILE.stat().st_mode))
check("nothing left behind", not list(g.CONFIG_DIR.glob("*.nuevo")))

store.event("utterance", {}, "hola")
store.query("SELECT 1")
flush, store._S.flush = store._S.flush, lambda *_a: (_ for _ in ()).throw(AssertionError("waited"))
check("a read for the window never waits for the writer", store.query("SELECT text FROM events", fresh=False)[0]["text"] == "hola")
store._S.flush = flush
print("FAILS", fails, flush=True)
os._exit(bool(fails))
