"""comando streams (20/12 13:13: a 40 s ffmpeg showed nothing and could not be stopped): progress while it runs,
«para» kills the whole process group, output keeps the last state of a progress bar, and it is not a hands tool."""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if sys.platform == "win32":  # bash commands; the Windows shell tool is covered by test_windows_desktop.py
    print("skip: solo Linux")
    sys.exit(0)
import desktop  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


prog = []
t0 = time.monotonic()
r = desktop.comando({"comando": "for i in 1 2 3 4 5; do printf 'frame=%d\\r' $i; sleep 1; done; echo; echo fin",
                     "_progress": lambda s, ln: prog.append((round(s), ln))}, confirm=lambda s: True)
check("ok and exit code", r["ok"] and "(código 0)" in r["text"], r["text"][:80])
check("progress came while running", len(prog) >= 1 and any(ln.startswith("frame=") for _s, ln in prog), str(prog))
check("progress bar collapsed to its last state", "frame=5" in r["text"] and "frame=1" not in r["text"], r["text"])

stop = threading.Event()
threading.Timer(1.0, stop.set).start()
t0 = time.monotonic()
r = desktop.comando({"comando": "sleep 30 & sleep 30; echo nunca", "_cancel": stop.is_set}, confirm=lambda s: True)
dt = time.monotonic() - t0
check("cancel stops within 3 s", dt < 3 and not r["ok"] and "paré" in r["text"], f"{dt:.1f}s {r['text'][:60]}")
time.sleep(0.3)
import subprocess  # noqa: E402
left = subprocess.run(["pgrep", "-f", "^sleep 30$"], capture_output=True, text=True).stdout.split()
check("its children were killed too", not left, str(left))

r = desktop.comando({"comando": "sleep 5", "timeout": 1}, confirm=lambda s: True)
check("timeout", not r["ok"] and "Tardó más de 1 s" in r["text"], r["text"][:60])
check("not a hands tool", desktop.tool_class("comando", {"comando": "ffmpeg -i a b"}) != "hands")

# A command never sees Artemis's keys, never waits on a pager or a prompt, and sudo asks with the system's own dialog
# (sudo -A + SUDO_ASKPASS). A fake zenity and a fake sudo (first in PATH): no real password prompt, no display.
import os  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import desktop_comun as comun  # noqa: E402

os.environ["DEEPSEEK_API_KEY"] = "secreto-de-prueba"
os.environ["AURA_PRUEBA_TOKEN"] = "secreto-de-prueba"
fake = Path(tempfile.mkdtemp(prefix="aura-test-sudo-"))
(fake / "bin").mkdir()
(fake / "bin" / "zenity").write_text("#!/bin/sh\necho clave-de-prueba\n")
(fake / "bin" / "sudo").write_text(
    '#!/bin/sh\n[ "$1" = "-A" ] || { echo "sudo sin -A: $*"; exit 1; }\nshift\n'
    'pw=$("$SUDO_ASKPASS" "[sudo] contraseña") || exit 1\n'
    '[ "$pw" = clave-de-prueba ] && echo "sudo-ok $*" || { echo "sudo: mala clave"; exit 1; }\n')
for f in ("zenity", "sudo"):
    (fake / "bin" / f).chmod(0o755)
old_path = os.environ["PATH"]
os.environ["PATH"] = f"{fake / 'bin'}:{old_path}"
comun.ASKPASS = fake / "askpass.sh"
try:
    env = comun.comando_env()
    check("no API keys in a command's environment", "DEEPSEEK_API_KEY" not in env and "AURA_PRUEBA_TOKEN" not in env)
    check("no pager, no prompts", env.get("PAGER") == "cat" and env.get("GIT_PAGER") == "cat"
          and env.get("GIT_TERMINAL_PROMPT") == "0" and env.get("DEBIAN_FRONTEND") == "noninteractive")
    r = desktop.comando({"comando": "env; git var GIT_PAGER"}, confirm=lambda s: True)
    check("…not in what `env` prints either", r["ok"] and "secreto-de-prueba" not in r["text"]
          and "GIT_TERMINAL_PROMPT=0" in r["text"], r["text"][-200:])
    check("git's pager is off", r["text"].rstrip().endswith("cat"), r["text"][-60:])
    t0 = time.monotonic()
    r = desktop.comando({"comando": "read -p '¿Seguro? [S/n] ' r; echo \"r=$r\"; python3 -c 'input()' 2>&1 | "
                                    "tail -1"}, confirm=lambda s: True)
    check("a «[S/n]» prompt does not wait", time.monotonic() - t0 < 3 and "r=" in r["text"]
          and "EOFError" in r["text"], r["text"])
    cmd, extra = comun.sudo_askpass("sudo apt update && ls | sudo tee /tmp/x; git commit -m 'usa sudo aquí'")
    check("sudo -A in every sudo of the command (not in a quoted text)",
          cmd.count("sudo -A ") == 2 and "'usa sudo aquí'" in cmd and extra.get("SUDO_ASKPASS"), cmd)
    check("the askpass script is the system's dialog, private",
          "zenity --password" in comun.ASKPASS.read_text() and (comun.ASKPASS.stat().st_mode & 0o777) == 0o700)
    check("sudo -n / -S / -A as given stay as they are", comun.sudo_askpass("sudo -n true")[0] == "sudo -n true"
          and comun.sudo_askpass("sudo -A x")[0] == "sudo -A x")
    r = desktop.comando({"comando": "sudo echo hola-root"}, confirm=lambda s: True)
    check("sudo works through the dialog (fake zenity, fake sudo)", r["ok"] and "sudo-ok echo hola-root" in r["text"],
          r["text"])
    real = comun.askpass
    comun.askpass = lambda: ""
    try:
        check("without a dialog program sudo becomes sudo -n (fails at once, never waits)",
              comun.sudo_askpass("sudo apt update") == ("sudo -n apt update", {}))
    finally:
        comun.askpass = real
finally:
    os.environ["PATH"] = old_path
    shutil.rmtree(fake, ignore_errors=True)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
