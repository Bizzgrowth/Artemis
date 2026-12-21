"""leer on Electron/Chromium editors (VS Code and the like). On Linux the renderer tree stays empty unless the app
is started with the accessibility flag: abrir_app must add that flag. On every system a window must still yield the
file or the project it shows (its editor never shows its text to accessibility), never a secret. No desktop, no API,
no real launch. Run: python aura/tests/test_leer_electron.py (Linux: /usr/bin/python3; Windows: the project venv).
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("NO_AT_BRIDGE", "1")
os.environ.setdefault("AURA_DB", str(Path(tempfile.mkdtemp()) / "aura.db"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import system_tools as st  # noqa: E402
import desktop  # noqa: E402

fails = 0
WIN = sys.platform == "win32"


def check(name, ok):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name)


def test_argv():
    got = st.command_argv("/usr/share/code-insiders/code-insiders %F")
    check("field code dropped", got == ["/usr/share/code-insiders/code-insiders"])
    got = st.command_argv("env FOO=1 /opt/app/code --new-window %U")
    check("env prefix dropped", got == ["/opt/app/code", "--new-window"])
    check("flag not doubled", st.a11y_launch_argv("app --force-renderer-accessibility %F") is None)


def test_chromium_detect():
    with tempfile.TemporaryDirectory() as tmp:
        real = Path(tmp) / "real"
        real.mkdir()
        exe = real / "code"
        exe.write_text("", encoding="utf-8")
        exe.chmod(0o755)
        (real / "chrome-sandbox").write_text("", encoding="utf-8")
        wrap = Path(tmp) / "wrap"
        wrap.write_text("#!/bin/sh\nexec " + str(exe) + ' "$@"\n', encoding="utf-8")
        wrap.chmod(0o755)
        plain = Path(tmp) / "mousepad"
        plain.write_text("#!/bin/sh\n", encoding="utf-8")
        plain.chmod(0o755)
        check("binary beside chrome-sandbox", st.chromium_dir(str(exe)) == str(real))
        check("wrapper script", st.chromium_dir(str(wrap)) == str(real))
        check("not chromium", st.chromium_dir(str(plain)) is None)
        flagged = st.a11y_launch_argv(str(exe) + " %F")
        check("flag added", flagged == [str(exe), "--force-renderer-accessibility"])
        check("already flagged", st.a11y_launch_argv(" ".join(flagged)) is None)
        check("snap left alone", st.a11y_launch_argv("snap run code %F") is None)
        check("needs flag", st.chromium_needs_a11y_flag([str(exe)]))
        check("flag satisfies", not st.chromium_needs_a11y_flag([str(exe), "--force-renderer-accessibility"]))
        check("this process is not electron", not st.renderer_a11y_off(os.getpid()))


def _uri(p: Path) -> str:
    if WIN:  # the way VS Code writes it on Windows: file:///c%3A/Users/...
        s = str(p).replace("\\", "/")
        return "file:///" + s[0].lower() + "%3A" + s[2:].replace(" ", "%20")
    return "file://" + str(p).replace(" ", "%20")


def test_editor_text():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        project = root / "FreeFall"
        nested = project / "linux-ui"
        nested.mkdir(parents=True)
        (project / "AGENTS.md").write_text("hola aura\n", encoding="utf-8")
        (nested / "freefall_gui.py").write_text("print('gui')\n", encoding="utf-8")
        (project / ".env").write_text("GEMINI_API_KEY=sekreto\n", encoding="utf-8")
        (project / "credentials.json").write_text('{"token":"sekreto"}\n', encoding="utf-8")
        other = root / "Other"
        other.mkdir()
        (other / "freefall_gui.py").write_text("no\n", encoding="utf-8")
        store = root / "workspaceStorage" / "abc"
        store.mkdir(parents=True)
        (store / "workspace.json").write_text('{"folder": "' + _uri(project) + '"}\n', encoding="utf-8")
        (store / "state.vscdb").write_text("", encoding="utf-8")
        spaced = root / "Aura - BizzGrowth"
        spaced.mkdir()
        (spaced / "nota.md").write_text("nota\n", encoding="utf-8")
        store2 = root / "workspaceStorage" / "def"
        store2.mkdir()
        (store2 / "workspace.json").write_text('{"folder": "' + spaced.as_uri() + '"}\n', encoding="utf-8")
        folders = st.workspaces_from_open([str(store / "state.vscdb"), str(store2 / "state.vscdb")])
        check("two projects (both URI spellings)", {os.path.normcase(f) for f in folders} ==
              {os.path.normcase(str(project)), os.path.normcase(str(spaced))})

        title = "freefall_gui.py - FreeFall - Visual Studio Code - Insiders"
        text = st.editor_window_text(title, folders)
        check("reads the open file", "print('gui')" in text and
              os.path.normcase(str(nested / "freefall_gui.py")) in os.path.normcase(text))
        check("not the other copy", "\nno\n" not in text)

        welcome = st.editor_window_text("Welcome - FreeFall - Visual Studio Code - Insiders", folders)
        check("project listing", "AGENTS.md" in welcome and "linux-ui/" in welcome)
        check("listing hides secrets", "sekreto" not in welcome and ".env" not in welcome)

        check("no guess", st.editor_window_text("Welcome - Visual Studio Code - Insiders", folders) == "")

        secret = st.editor_window_text(".env - FreeFall - Visual Studio Code - Insiders", folders)
        check("refuses .env", "sekreto" not in secret and "no lo leo" in secret)

        note = st.editor_window_text("nota.md - Aura - BizzGrowth - Visual Studio Code - Insiders", folders)
        check("folder name with dash", "nota" in note and
              os.path.normcase(str(spaced / "nota.md")) in os.path.normcase(note))

        cred = st.editor_window_text("credentials.json - FreeFall - Visual Studio Code - Insiders", folders)
        check("refuses credentials", "sekreto" not in cred and "no lo leo" in cred)

        direct = st.editor_window_text(f"{project / 'AGENTS.md'} - Mousepad", [])
        check("an absolute path in the title is read", "hola aura" in direct)
        check("an absolute secret path is not", "sekreto" not in
              st.editor_window_text(f"{project / '.env'} - Mousepad", []))


def test_meaningful():
    raw = "Cerrar\nFreeFall\nclass App\nFreeFall - Visual Studio Code - Insiders"
    got = desktop._meaningful(raw, "FreeFall - Visual Studio Code - Insiders")
    check("drops chrome and the title", got == "FreeFall\nclass App")
    check("chrome only is empty", desktop._meaningful("Minimizar\nCerrar", "x") == "")
    check("English caption buttons too", desktop._meaningful("Minimize\nMaximize\nClose\nhola", "x") == "hola")


def test_installed_insiders():
    app, _mis = st.find_app_ex("Visual Studio Code")
    cmd = app.get_commandline() if app is not None else ""
    if not cmd or "code-insiders" not in cmd:
        print("ok   skip: Visual Studio Code is not code-insiders here")
        return
    got = st.a11y_launch_argv(cmd)
    check("abrir Visual Studio Code adds the flag",
          bool(got) and got[0].endswith("code-insiders") and "--force-renderer-accessibility" in got
          and "--open-url" not in got)


if __name__ == "__main__":
    if not WIN:
        test_argv()
        test_chromium_detect()
    test_editor_text()
    test_meaningful()
    if not WIN:
        test_installed_insiders()
    print("FAILS:", fails)
    sys.exit(1 if fails else 0)
