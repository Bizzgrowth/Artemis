"""Electron/Chromium apps and their accessibility. No desktop, no API, no real launch.

Linux: the renderer-accessibility flag counts only before «--», and Electron's one-string /proc cmdline is parsed.
Windows: no flag is needed (Chromium builds its tree for UI Automation); a program is recognised as Chromium by its
files and another process's command line is read as argv.
Run: python aura/tests/test_electron_flag.py (Linux: /usr/bin/python3; Windows: the project venv).
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("NO_AT_BRIDGE", "1")
os.environ.setdefault("AURA_DB", str(Path(tempfile.mkdtemp()) / "aura.db"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import system_tools as s  # noqa: E402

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


def linux():
    d = tempfile.mkdtemp(prefix="Grok Bot ")
    exe = os.path.join(d, "grok-bot")
    Path(exe).write_text("")
    Path(d, "chrome-sandbox").write_text("")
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


def windows():
    with tempfile.TemporaryDirectory() as tmp:
        flat = Path(tmp, "Docker Desktop")
        flat.mkdir()
        exe = flat / "Docker Desktop.exe"
        for f in (exe, flat / "resources.pak", flat / "v8_context_snapshot.bin"):
            f.write_bytes(b"")
        check("Electron beside its resources.pak", s.chromium_dir(str(exe)) == str(flat))
        nested = Path(tmp, "Microsoft VS Code")
        (nested / "b0a88f1ae0").mkdir(parents=True)
        code = nested / "Code.exe"
        for f in (code, nested / "b0a88f1ae0" / "resources.pak", nested / "b0a88f1ae0" / "snapshot_blob.bin"):
            f.write_bytes(b"")
        check("VS Code's launcher with its files in a version folder", s.chromium_dir(str(code)) ==
              str(nested / "b0a88f1ae0"))
        plain = Path(tmp, "plain")
        plain.mkdir()
        (plain / "app.exe").write_bytes(b"")
        (plain / "resources.pak").write_bytes(b"")  # a .pak alone is not Chromium
        check("not Chromium", s.chromium_dir(str(plain / "app.exe")) is None)
        check("missing exe", s.chromium_dir(str(plain / "nada.exe")) is None)

        udd = Path(tmp, "datos con espacios")
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "--user-data-dir", str(udd),
                              "dos palabras"])
        try:
            time.sleep(0.3)
            argv = s.proc_cmdline(p.pid)
            check("another process's command line as argv", argv[-3:] == ["--user-data-dir", str(udd),
                                                                         "dos palabras"])
            proj = Path(tmp, "MiProyecto")
            proj.mkdir()
            ws = udd / "User" / "workspaceStorage" / "abc"
            ws.mkdir(parents=True)
            (ws / "workspace.json").write_text('{"folder": "file:///' + str(proj).replace("\\", "/")
                                               .replace(":", "%3A", 1).replace(" ", "%20") + '"}',
                                               encoding="utf-8")
            (ws / "state.vscdb").write_bytes(b"")
            got = s.editor_workspaces(p.pid)
            check("the editor's projects from its own --user-data-dir", [os.path.normcase(x) for x in got] ==
                  [os.path.normcase(str(proj))])
        finally:
            p.kill()
        check("no process: no command line", s.proc_cmdline(0) == [])
    check("Windows never asks to reopen an Electron app", not s.renderer_a11y_off(os.getpid()))
    check("this console is not a Chromium window", not s.is_chromium_window(0))


if sys.platform == "win32":
    windows()
else:
    linux()
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
