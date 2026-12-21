"""The pointer's window ring follows the same rules as _addressed_why: open while he may talk without her name."""
import os
import sys
import tempfile
import time
import types
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(), "aura.db"))
import aura_app as g  # noqa: E402

FAILS = 0


def check(name, ok):
    global FAILS
    if not ok:
        FAILS += 1
    print(("ok   " if ok else "FAIL ") + name)


def app(**kw):
    a = types.SimpleNamespace(one_shot=False, confirm_current=None, settings={"open_mic": True}, pending_parts=[],
                              voice_out=types.SimpleNamespace(speaking=False), voice_speaking=False,
                              followup_armed=False, conversation_until=0.0, _win_until=0.0, _win_total=0.0,
                              task_ui={})
    a.__dict__.update(kw)
    a._real_busy = lambda: g.App._real_busy(a)
    return a


cls = g.App
lw = lambda a: cls.listen_window(a)
now = time.monotonic()
check("closed: only her name", lw(app()) is None)
w = lw(app(conversation_until=now + 5))
check("open after her voice, counting down", w and w[0] == "open" and 4.5 < w[2] <= 5.1)
check("her voice in a real exchange: listening", lw(app(voice_speaking=True, followup_armed=True))[0] == "busy")
check("her voice after a Claude message: not open", lw(app(voice_speaking=True, followup_armed=False)) is None)
check("a question pending", lw(app(confirm_current=object()))[0] == "busy")
check("a task he asked for", lw(app(task_ui={"t1": {"live": True, "followup": True}}))[0] == "busy")
check("a task a Claude message started: not open", lw(app(task_ui={"t1": {"live": True, "followup": False}})) is None)
check("open mic off: closed", lw(app(settings={"open_mic": False}, conversation_until=now + 5)) is None)
print("FAILS:", FAILS)


# the window counts from when he STARTED talking
a = app(conversation_until=time.monotonic() - 1.0, _utt_start=time.monotonic() - 4.0, settings={"open_mic": True})
a.one_shot = False; a.pending_parts = []; a.confirm_current = None
a._real_busy = lambda: False
a.last_utt = None
check("started inside the window, ended after it: heard", cls._addressed_why(a, "y ábreme el correo", False) == "conversation")
a._utt_start = float("inf")
a.settings["solo_nombre"] = True
check("no start recorded: closed", cls._addressed_why(a, "y ábreme el correo", False) != "conversation")
print("FAILS:", FAILS)


check("a follow-up inside the window re-opens it (the chain goes on)", g.followup_ok("conversation"))
check("a name-like call re-opens it", g.followup_ok("named_like"))
check("a session/vocab match does not", not g.followup_ok("session") and not g.followup_ok("vocab:Grok"))
print("FAILS:", FAILS)

# the Qt Drop draws it (both systems): green flash and ring, rendered off-screen
try:
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtWidgets import QApplication
    qa = QApplication.instance() or QApplication(["x", "-platform", "offscreen"])
    from ui_qt.gota import Companion
    c = Companion(lambda ok: None, lambda: None)
    c.tip, c.origin = (100.0, 100.0), (60, 60)

    def greens(win):
        c.window = win
        img = QImage(260, 260, QImage.Format.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        c.render_into(p, time.monotonic())
        p.end()
        n = 0
        for y in range(0, 260, 2):
            for x in range(0, 260, 2):
                col = img.pixelColor(x, y)
                n += col.alpha() > 60 and col.green() > 150 and col.red() < 140 and col.blue() < 170
        return n
    base = greens(None)
    check("ring drawn while the window is open", greens(("open", time.monotonic() + 4, 5)) > base + 10)
    check("ring drawn while she listens anyway", greens(("busy", 0, 0)) > base + 10)
    check("no ring when it closed", greens(("open", time.monotonic() - 1, 5)) <= base + 2)
    c.woke()
    check("flash when she hears her name", greens(None) > base + 5)
    c.t_woke = -99
    c.set_window(("open", time.monotonic() + 3, 5))
    check("a window wakes the Drop", c.timer.isActive())
except ImportError as exc:
    print("skip (no PySide6):", exc)
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
