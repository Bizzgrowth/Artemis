"""The follow-up window: a follow-up inside it re-opens it (the chain goes on) and it counts from when he STARTED
talking; «baja un poco más» without a voice knob goes to the engine; an approval to delete says WHAT, never the
command. A fake app over aura_app.App's own methods: no window, no voice, no API.
Run: python aura/tests/test_conversacion_cadena.py"""
import os
import sys
import tempfile
import time
import types
from pathlib import Path

os.environ["AURA_DB"] = str(Path(tempfile.mkdtemp()) / "t.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import aura_app as g  # noqa: E402
except Exception as exc:  # noqa: BLE001
    print(f"SKIP: aura_app no se importa aquí ({type(exc).__name__}: {exc})")
    sys.exit(0)

FAILS = 0


def check(name, ok, extra=""):
    global FAILS
    if not ok:
        FAILS += 1
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  -> {extra}"))


def app(**kw):
    a = types.SimpleNamespace(one_shot=False, confirm_current=None, settings={"open_mic": True}, pending_parts=[],
                              voice_out=types.SimpleNamespace(speaking=False), voice_speaking=False,
                              followup_armed=False, conversation_until=0.0, last_utt=None, vocab_names="")
    a.__dict__.update(kw)
    a._real_busy = lambda: False
    a._session_open = lambda: False
    return a


why = lambda a, t="y ábreme el correo": g.App._addressed_why(a, t, False)  # noqa: E731
now = time.monotonic()
check("inside the window: a conversation", why(app(conversation_until=now + 5)) == "conversation")
a = app(conversation_until=now - 1.0, _utt_start=now - 4.0)
check("started inside the window, ended after it: heard", why(a) == "conversation", why(a))
a = app(conversation_until=now - 1.0, _utt_start=float("inf"))
check("no start recorded: closed", why(a) != "conversation", why(a))
a = app(conversation_until=now - 1.0, _utt_start=now - 0.5)
check("started after the window closed: closed", why(a) != "conversation", why(a))
check("a follow-up inside the window re-opens it (the chain goes on)", g.followup_ok("conversation"))
check("a session / vocabulary match does not", not g.followup_ok("session") and not g.followup_ok("vocab:Grok"))

st = g.spoken_target
check("a delete says what it deletes", st("Ejecutar: rm -rf /tmp/gb") == " «/tmp/gb»", st("Ejecutar: rm -rf /tmp/gb"))
check("relative to the folder it went to", st("Ejecutar: cd /tmp && rm -r gb") == " «/tmp/gb»")
check("PowerShell", st('Ejecutar: Remove-Item -Recurse -Force "C:\\Users\\x\\Mi carpeta"') == " «C:\\Users\\x\\Mi carpeta»")
check("cmd del with switches", st("Ejecutar: del /s /q C:\\tmp\\a.txt") == " «C:\\tmp\\a.txt»")
check("any other command is never read aloud", st("Ejecutar: curl -X POST https://x.test -d a=1") == "")

# «baja un poco más» with no knob on her voice: the engine decides what it is about (a page, a video...)
src = Path(g.__file__).read_text(encoding="utf-8")
check("no voice knob: the request goes to the engine",
      "not any(callable(getattr(self.voice_out, k, None)) for k in (\"louder\"" in src and
      not any(callable(getattr(g.tts.Speaker, k, None)) for k in ("louder", "softer")))
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
