"""The renderer-accessibility flag counts only before «--», and Electron's one-string cmdline is parsed."""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import system_tools as s

FAILS = 0


def check(name, ok):
    global FAILS
    if not ok:
        FAILS += 1
    print(("ok   " if ok else "FAIL ") + name)


F = s.RENDERER_A11Y
check("after -- it does not apply", not s.has_a11y_flag(["/opt/App/app", "--", F]))
check("before -- it applies", s.has_a11y_flag(["/opt/App/app", F, "--"]))
check("no -- at all", s.has_a11y_flag(["/opt/App/app", F]))
d = tempfile.mkdtemp(prefix="Grok Bot ")
exe = os.path.join(d, "grok-bot")
Path(exe).write_text("")
for n in ("chrome-sandbox",):
    Path(d, n).write_text("")
os.chmod(exe, 0o755)
check("launcher «app -- %U» gets the flag before --", s.a11y_launch_argv(f"'{exe}' -- %U") == [exe, F, "--"])
check("already right: nothing to add", s.a11y_launch_argv(f"'{exe}' {F} -- %U") is None)
orig = s.Path


class FakeProc:
    def __init__(self, p):
        self.p = str(p)

    def read_bytes(self):
        return f"{exe} -- {F}".encode()

    def read_text(self):
        raise OSError


s.Path = lambda p: FakeProc(p) if str(p).startswith("/proc/") else orig(p)
try:
    check("Electron's space-joined cmdline (path with spaces) is split", s._argv(1) == [exe, "--", F])
    check("so the app counts as opened WITHOUT accessibility", s.renderer_a11y_off(1))
finally:
    s.Path = orig
print("FAILS:", FAILS)
