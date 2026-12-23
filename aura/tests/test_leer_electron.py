#!/usr/bin/python3
"""leer on Electron/Chromium: the renderer tree stays empty unless the app is started with the
accessibility flag. abrir_app must add that flag, and a window already open must still yield the
file or the project it shows. No desktop, no API, no real launch."""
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


def test_editor_text():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        project = root / "Proyecto"
        nested = project / "aura"
        nested.mkdir(parents=True)
        (project / "AGENTS.md").write_text("hola aura\n", encoding="utf-8")
        (nested / "aura_app.py").write_text("print('gui')\n", encoding="utf-8")
        (project / ".env").write_text("GEMINI_API_KEY=sekreto\n", encoding="utf-8")
        (project / "credentials.json").write_text('{"token":"sekreto"}\n', encoding="utf-8")
        other = root / "Other"
        other.mkdir()
        (other / "aura_app.py").write_text("no\n", encoding="utf-8")
        store = root / "workspaceStorage" / "abc"
        store.mkdir(parents=True)
        (store / "workspace.json").write_text(
            '{"folder": "file://' + str(project).replace(" ", "%20") + '"}\n', encoding="utf-8")
        (store / "state.vscdb").write_text("", encoding="utf-8")
        spaced = root / "Aura - BizzGrowth"
        spaced.mkdir()
        (spaced / "nota.md").write_text("nota\n", encoding="utf-8")
        store2 = root / "workspaceStorage" / "def"
        store2.mkdir()
        (store2 / "workspace.json").write_text(
            '{"folder": "file://' + str(spaced).replace(" ", "%20") + '"}\n', encoding="utf-8")
        folders = st.workspaces_from_open([str(store / "state.vscdb"), str(store2 / "state.vscdb")])
        check("two projects", set(folders) == {str(project), str(spaced)})

        title = "aura_app.py - Proyecto - Visual Studio Code - Insiders"
        text = st.editor_window_text(title, folders)
        check("reads the open file", "print('gui')" in text and str(nested / "aura_app.py") in text)
        check("not the other copy", "\nno\n" not in text)

        welcome = st.editor_window_text("Welcome - Proyecto - Visual Studio Code - Insiders", folders)
        check("project listing", "AGENTS.md" in welcome and "aura/" in welcome)
        check("listing hides secrets", "sekreto" not in welcome and ".env" not in welcome)

        check("no guess", st.editor_window_text("Welcome - Visual Studio Code - Insiders", folders) == "")

        secret = st.editor_window_text(".env - Proyecto - Visual Studio Code - Insiders", folders)
        check("refuses .env", "sekreto" not in secret and "no lo leo" in secret)

        note = st.editor_window_text("nota.md - Aura - BizzGrowth - Visual Studio Code - Insiders", folders)
        check("folder name with dash", "nota" in note and str(spaced / "nota.md") in note)

        cred = st.editor_window_text("credentials.json - Proyecto - Visual Studio Code - Insiders", folders)
        check("refuses credentials", "sekreto" not in cred and "no lo leo" in cred)


def test_meaningful():
    raw = "Cerrar\nProyecto\nclass App\nProyecto - Visual Studio Code - Insiders"
    got = desktop._meaningful(raw, "Proyecto - Visual Studio Code - Insiders")
    check("drops chrome and the title", got == "Proyecto\nclass App")
    check("chrome only is empty", desktop._meaningful("Minimizar\nCerrar", "x") == "")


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


def test_empty_page_is_not_an_answer():
    """Electron publishes its document first and fills it later: elementos said «ok» with only the title bar's
    buttons, and told to close an app that was just minimised."""
    cap = ["[1] botón «Cerrar»", "[2] botón «Minimizar»"]
    info = {"xid": 1, "pid": 1, "desc": "app X", "title": "X", "browser": False, "min": False}
    looks, seen = [], []
    keep = {k: getattr(desktop, k) for k in ("_resolve", "set_target", "atspi", "_elements_ax", "_app_of", "_ocr_list")}
    keep_st = {k: getattr(st, k) for k in ("chromium_argv", "renderer_a11y_off")}
    desktop._resolve = lambda a: (info, "")
    desktop.set_target = lambda x: None
    desktop.atspi = lambda fn, *a, timeout=0: fn(*a)
    desktop._app_of = lambda pid: None
    desktop._elements_ax = lambda i, q, z, n: {"late": False, **(looks.pop(0) if len(looks) > 1 else looks[0])}
    desktop._ocr_list = lambda i, q, n: seen.append(1) or []
    st.chromium_argv, st.renderer_a11y_off = (lambda pid: ["x"]), (lambda pid: True)
    empty = {"page": [], "chrome": cap, "docs": 1}
    try:
        looks[:] = [dict(empty), dict(empty), {"page": ["[3] botón «Artemis»"], "chrome": cap, "docs": 1}]
        r = desktop.elementos({})
        check("waits for the page to fill", r["ok"] and "«Artemis»" in r["text"] and not seen)
        looks[:] = [dict(empty)]
        r = desktop.elementos({})
        check("still empty: its picture is read, and no false ok", not r["ok"] and seen and "Cerrar" not in r["text"])
        check("opened without accessibility: says to reopen it", "accion=cerrar" in r["text"])
        info["min"] = True
        r = desktop.elementos({})
        check("minimised: says so, never to close it", not r["ok"] and "minimizada" in r["text"]
              and "accion=enfocar" in r["text"] and "accion=cerrar" not in r["text"])
    finally:
        for k, v in keep.items():
            setattr(desktop, k, v)
        for k, v in keep_st.items():
            setattr(st, k, v)


if __name__ == "__main__":
    test_empty_page_is_not_an_answer()
    test_argv()
    test_chromium_detect()
    test_editor_text()
    test_meaningful()
    test_installed_insiders()
    print("FAILS:", fails)
    sys.exit(1 if fails else 0)
