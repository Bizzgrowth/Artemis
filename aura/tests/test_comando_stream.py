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
print("FAILS:", fails)
sys.exit(1 if fails else 0)
