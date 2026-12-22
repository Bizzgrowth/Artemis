"""«¿Cómo estás?» routed as status with nothing in progress is answered as conversation, not «no estoy haciendo nada»."""
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import aura_app as g  # noqa: E402

said, started = [], []


class Eng:
    def __init__(self, act):
        self.act = act

    def tasks(self):
        return self.act

    def status_text(self):
        return "Estoy con «algo»." if self.act else "Ahora mismo no estoy haciendo nada."


def run(act, reply):
    said.clear(), started.clear()
    app = types.SimpleNamespace(engine=Eng(act), _reply=lambda t, **k: said.append(t),
                                _start_task=lambda t, m, s: started.append(t))
    d = types.SimpleNamespace(intent="status", text="cómo estás?", reply=reply, extra={}, target=None, mode=None,
                              conf=0.9, source="rules")
    branch(app, d)


src = open(g.__file__, encoding="utf-8").read()
i = src.index('        elif i == "status" and not self.engine.tasks():')
j = src.index('        elif i == "repeat":', i)
body = "def branch(self, d, text='cómo estás?', source='voice'):\n    i = d.intent\n    if False:\n        pass\n" + \
    "\n".join(line[4:] for line in src[i:j].splitlines()) + "\n"
ns = {}
exec(body, ns)
branch = ns["branch"]
run([], None)
assert started == ["cómo estás?"] and not said, (said, started)
run([], "Bien, gracias.")
assert said == ["Bien, gracias."] and not started, (said, started)
run(["t1"], None)
assert said == ["Estoy con «algo»."] and not started, (said, started)
print("ok")
