#!/usr/bin/python3
"""Restarting never cuts anybody off, and she confirms once she is back (the sentence was queued and the
restart ordered 91 ms later). The app's own methods with stand-ins; no window, no API, never the real restart."""
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(AURA_DB=str(TMP / "aura.db"), XDG_CONFIG_HOME=str(TMP / "cfg"), XDG_DATA_HOME=str(TMP / "data"))
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import aura_app as gui  # noqa: E402
import reinicio  # noqa: E402
import self_tools  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"))


runs, said, clock = [], [], [1000.0]
menus = []  # AURA_MENU of each restart: her menu only comes back if it was open
gui.subprocess = types.SimpleNamespace(Popen=lambda a, **k: (runs.append(a), menus.append((k.get("env") or {}).get("AURA_MENU"))), DEVNULL=-3)
gui.time = types.SimpleNamespace(**{k: getattr(time, k) for k in dir(time) if not k.startswith("_")})
gui.time.monotonic = lambda: clock[0]
gui.log_task = lambda *a, **k: None


class Fake:
    MEJORA_SAY = gui.App.MEJORA_SAY
    reinicio_at = 0.0
    leyendo = False  # her written answer is still passing

    def __init__(self, mode="auto"):
        self.engine = types.SimpleNamespace(mode=lambda: mode, busy=False)
        self.voice_out = types.SimpleNamespace(speaking=False, busy=False)
        self.routing = self.confirm_queue = self.stt_pending = self.pending_parts = 0
        self.speaking_now = self.voice_speaking = False
        self.confirm_current, self.conversation_until, self.asked = None, 0.0, []
        self.companion = types.SimpleNamespace(say=lambda t: None)
        self.pop = types.SimpleNamespace(get_visible=lambda: False, engine_note=types.SimpleNamespace(set_text=lambda t: None))

    def _cintillo_vivo(self):
        return self.leyendo

    def _say(self, text, **k):
        said.append(text)

    def _engine_confirm(self, what, reply, *a):
        self.asked.append(reply)

    def tick(self, seconds):
        for _ in range(int(seconds / 0.2)):
            clock[0] += 0.2
            self._reinicio_due()


for n in ("_mejora_event", "_mejora_restart_offer", "_idle_now", "_reinicio_due", "_reinicio_aviso"):
    setattr(Fake, n, getattr(gui.App, n))

# The unified repo keeps its own restart after an improvement (mejoras.restart_due -> confirm_applied, tested in
# test_mejoras_ciclo.py); Linux 2.1 routed it through reinicio.pedir. These checks are that Linux flow.
MEJORA_POR_REINICIO = False
if MEJORA_POR_REINICIO:
    DONE = {"job": "mejora", "tag": "m12", "needs_restart": True, "text": "lista",
            "result": "Las ventanas minimizadas ya se leen bien. Lo comprobé en `desktop.py` con más casos."}

    a = Fake()
    a.voice_out.busy = True  # an answer is queued and has not sounded yet: exactly what was cut
    a._mejora_event(12, "finished", DONE)
    check("auto: says nothing that the restart would cut", said == [], said)
    a.tick(30)
    check("a sentence still in the queue: waits", not runs)
    a.voice_out.busy, a.speaking_now = False, True
    a.tick(30)
    check("he is talking: waits", not runs)
    a.speaking_now, a.leyendo = False, True
    a.tick(30)
    check("he is still reading her: waits", not runs)
    a.leyendo = False
    a.speaking_now, a.conversation_until = False, clock[0] + 5
    a.tick(4)
    check("his time to go on is still open: waits", not runs)
    a.tick(3)
    check("just closed: one more calm moment", not runs)
    a.speaking_now = True
    a.tick(1)
    a.speaking_now = False
    a.tick(2)
    check("he spoke again: the calm counts from zero", not runs)
    a.tick(3)
    check("nobody talks: restarts, once", len(runs) == 1 and runs[0][1].endswith("restart_aura.sh"), runs)
    a.tick(5)
    check("and does not repeat the order", len(runs) == 1, runs)
    check("her menu was closed: it stays closed", menus == ["0"], menus)

    reinicio.al_arrancar()
    b = Fake()
    b._reinicio_aviso()
    check("back: confirms it, with what changed",
          said == ["Terminé la mejora y ya me reinicié con ella: Las ventanas minimizadas ya se leen bien."], said)
    b._reinicio_aviso()
    reinicio.al_arrancar()
    b._reinicio_aviso()
    b.tick(10)
    check("only once, and no second restart", len(said) == 1 and len(runs) == 1, (said, runs))

said.clear(), runs.clear()
r = self_tools.aura_reiniciar({})
check("he asks for it: her answer does not claim it is done", r["ok"] and "ya está hecho" in r["text"], r)
c = Fake()
c.voice_out.busy, c.conversation_until = True, clock[0] + 60
c.tick(5)
check("waits for her own answer to end", not runs)
c.voice_out.busy = False
c.tick(2)
check("then goes, without waiting for his follow-up time", len(runs) == 1, runs)
reinicio.al_arrancar()
c._reinicio_aviso()
check("and confirms", said == ["Listo, ya me reinicié."], said)

if MEJORA_POR_REINICIO:
    said.clear(), runs.clear()
    n = Fake("normal")
    n._mejora_event(13, "finished", DONE)
    n.tick(20)
    check("normal mode: asks, and nothing happens before his yes", n.asked and not runs and len(said) == 1, (said, runs))
    n.asked[0](False)
    n.tick(20)
    check("his no is a no", not runs)
    n.asked[0](True)
    n.tick(3)
    check("his yes restarts", len(runs) == 1)


reinicio.pedir("mejora:1", "Terminé la mejora.")
reinicio.pedir("claude-code")
check("two requests: the news is kept", reinicio.pendiente()["decir"] == "Terminé la mejora.")
reinicio._pedido().write_text("{roto")
check("a broken file is no request", reinicio.pendiente() is None)
reinicio.al_arrancar()
check("and leaves nothing to say", reinicio.aviso() == "")

if sys.platform != "win32":  # restart_aura.sh (bash, pgrep/pkill stand-ins): Linux only
    # the script: with stand-ins for pgrep/pkill/setsid, so it can never touch a real Artemis
    stubs = TMP / "bin"
    stubs.mkdir()
    (stubs / "pgrep").write_text(f'#!/bin/bash\ncat "{TMP}/pid"\n')
    for name in ("pkill", "setsid"):
        (stubs / name).write_text(f'#!/bin/bash\necho {name} >> "{TMP}/calls"\n')
    for f in stubs.iterdir():
        f.chmod(0o755)
    (TMP / "pid").write_text("111\n")
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "ESPERA": "2"}
    script = ["bash", str(HERE / "restart_aura.sh"), "--cuando-libre", "Ya tengo los conectores."]
    p = subprocess.run(script, env=env, capture_output=True, text=True, timeout=40)
    check("script: busy Artemis is not killed, the request stays",
          p.returncode == 3 and not (TMP / "calls").exists() and reinicio.pendiente()["decir"] == "Ya tengo los conectores.",
          (p.returncode, p.stdout, p.stderr))
    q = subprocess.Popen(script, env={**env, "ESPERA": "20"}, stdout=subprocess.PIPE, text=True)
    for _ in range(200):  # the request is written after the compile
        time.sleep(0.05)
        if reinicio.pendiente() and time.time() - reinicio.pendiente()["ts"] < 0.3:
            break
    time.sleep(0.4)
    (TMP / "pid").write_text("222\n")
    out, _ = q.communicate(timeout=25)
    check("script: ends when the new Artemis is up", q.returncode == 0 and "reiniciada" in out, (q.returncode, out))
print("FAILS:", fails)
sys.exit(bool(fails))
