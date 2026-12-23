"""comando streams (a 40 s ffmpeg showed nothing and could not be stopped): progress while it runs,
«para» kills the whole process group, output keeps the last state of a progress bar, and it is not a hands tool."""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import os  # noqa: E402
import tempfile  # noqa: E402

os.environ["AURA_RUTINAS_DIR"] = tempfile.mkdtemp(prefix="aura-cmd-")
import desktop  # noqa: E402
import rutinas  # noqa: E402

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

# a long one is never killed nor waited for: it goes on in the background, and it is known what it does and how it ended
avisos, t0 = [], time.monotonic()
rutinas.init(notifier=lambda rid, kind, text, data: avisos.append((rid, kind, text)))
r = desktop.comando({"comando": "echo uno; sleep 3; echo dos; exit 3", "espera": 1, "_task": "t9"}, confirm=lambda s: True)
rid = r.get("fondo", "")
check("it answers at once, still running", r["ok"] and rid and time.monotonic() - t0 < 1.8 and "segundo plano" in r["text"]
      and "uno" in r["text"], r["text"][:90])
j = rutinas.en_marcha()
check("known while it runs", len(j) == 1 and j[0]["id"] == rid and j[0]["last"] == "uno", str(j))
end = time.monotonic() + 6
while not avisos and time.monotonic() < end:
    time.sleep(0.05)
rec = rutinas.status(rid)
check("its end is told, with its code and last line", avisos and avisos[0][1] == "failed" and "El comando" in avisos[0][2]
      and "código 3" in avisos[0][2] and "dos" in avisos[0][2], str(avisos))
check("nothing done twice", rec["state"] == "failed" and rec["tail"] == ["uno", "dos"] and not rutinas.en_marcha(), str(rec["tail"]))
r = desktop.comando({"comando": "sleep 40", "espera": 1}, confirm=lambda s: True)
rutinas.cancel(r["fondo"])
end = time.monotonic() + 5
while rutinas.en_marcha() and time.monotonic() < end:
    time.sleep(0.05)
check("it can be stopped later", not rutinas.en_marcha() and rutinas.status(r["fondo"])["state"] == "cancelled")
t0 = time.monotonic()
for _ in range(5):
    desktop.comando({"comando": "true"}, confirm=lambda s: True)
check("a short command costs nothing extra", (time.monotonic() - t0) / 5 < 0.5, f"{(time.monotonic() - t0) / 5 * 1000:.0f} ms")
left = [f for f in os.listdir(os.path.join(os.environ["AURA_RUTINAS_DIR"], "jobs"))]
check("no leftovers", not left, str(left))
check("not a hands tool", desktop.tool_class("comando", {"comando": "ffmpeg -i a b"}) != "hands")
# a command never sees Artemis's keys, never waits on a pager, and sudo asks with the system dialog
import os as _os
_os.environ["DEEPSEEK_API_KEY"] = "secreto-de-prueba"
_env, _cmd = desktop._comando_env("sudo apt update && ls | sudo tee /tmp/x")
check("no API keys in a command's environment", "DEEPSEEK_API_KEY" not in _env)
check("no pager, no prompts", _env.get("PAGER") == "cat" and _env.get("GIT_TERMINAL_PROMPT") == "0")
if desktop.shutil.which("zenity"):
    ok = _cmd.count("sudo -A ") == 2 and _env.get("SUDO_ASKPASS")
    check("sudo asks with the system dialog (sudo -A)", bool(ok))

# a password he gave for one command: a fake sudo that asks as the real one does
import pathlib as _pl
_bin = _pl.Path(tempfile.mkdtemp())
(_bin / "sudo").write_text('#!/bin/bash\n[ "$1" = -A ] || { echo "sudo: se requiere una contraseña"; exit 1; }\nshift\n'
                           '[ "$($SUDO_ASKPASS)" = "cl@ve P1" ] || { echo "sudo: no password was provided"; exit 1; }\n"$@"\n')
(_bin / "sudo").chmod(0o755)
_c = f"PATH={_bin}:$PATH; "
desktop.ASKPASS = _bin / "askpass.sh"
_olv = []
desktop._olvidar = _olv.append
_r = desktop.comando({"comando": _c + "sudo -n echo hecho; env | grep -c nada", "clave_sudo": "cl@ve P1"}, confirm=lambda s: True)
check("sudo with the password he gave", "hecho" in _r["text"], _r["text"])
check("and it is masked in her log", _olv == ["cl@ve P1"], _olv)
_r = desktop.comando({"comando": _c + "sudo echo $AURA_SUDO", "clave_sudo": "cl@ve P1"}, confirm=lambda s: True)
check("never in the output", "cl@ve" not in _r["text"], _r["text"])
check("nor on disk", not any("cl@ve" in f.read_text(errors="replace") for f in _bin.glob("askpass*")))
_w, desktop.shutil.which = desktop.shutil.which, lambda n: None
_r = desktop.comando({"comando": _c + "sudo echo hecho"}, confirm=lambda s: True)
desktop.shutil.which = _w
check("without one she knows how to go on", not _r["ok"] and "clave_sudo" in _r["text"], _r["text"])

print("FAILS:", fails)
sys.exit(1 if fails else 0)
