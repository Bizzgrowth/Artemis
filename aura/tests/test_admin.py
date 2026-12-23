"""comando admin=si: administrator commands go through the system's own prompt (UAC on Windows, polkit/pkexec on
Linux) and Artemis's modes. Never shows a real UAC/polkit dialog: the elevated launch is faked.
- it is classified as a system change (ajustes_sistema), so manual/normal ask first;
- the approval text says «como administrador»;
- a cancelled UAC / polkit prompt is reported plainly, not as a crash."""

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

import desktop  # noqa: E402
import desktop_comun as comun  # noqa: E402
import tasks  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


check("admin = cambio del sistema", tasks.classify("comando", {"comando": "whoami", "admin": "si"}) == "ajustes_sistema")
check("sin admin, una lectura sigue siendo lectura",
      tasks.classify("comando", {"comando": "whoami"}) in ("comando", "comando_lectura"))
check("un borrado como admin sigue siendo borrado permanente",
      tasks.classify("comando", {"comando": "rm -rf /tmp/x", "admin": "si"}) == "borrado_permanente")
check("la herramienta ofrece admin", "admin" in desktop.TOOLS["comando"][2]["properties"])

asked = []
r = desktop.comando({"comando": "whoami", "admin": "si"}, confirm=lambda s: asked.append(s) or False)
check("pregunta «como administrador» y respeta el no", not r["ok"] and asked and "administrador" in asked[0], str(asked))

real = comun.run_streamed
if sys.platform == "win32":
    comun.run_streamed = lambda *a, **k: comun.R("AURA_UAC_CANCELADO", False)
    r = desktop.comando({"comando": "whoami", "admin": "si"}, confirm=lambda s: True)
    check("UAC cancelado: lo dice claro", not r["ok"] and "aviso de administrador" in r["text"], r["text"])
else:
    import subprocess
    real_popen = subprocess.Popen

    class FakePk:  # pkexec dismissed: exit 126
        def __init__(self, argv, **kw):
            check("usa pkexec", argv[0] == "pkexec", str(argv[:3]))
            self.p = real_popen(["bash", "-c", "exit 126"], **kw)
            self.stdout, self.pid, self.returncode = self.p.stdout, self.p.pid, None

        def poll(self):
            self.returncode = self.p.poll()
            return self.returncode

        def wait(self, *a, **k):
            return self.p.wait(*a, **k)

    subprocess.Popen = FakePk
    try:
        r = desktop.comando({"comando": "whoami", "admin": "si"}, confirm=lambda s: True)
    finally:
        subprocess.Popen = real_popen
    check("polkit cancelado: lo dice claro", not r["ok"] and "administrador" in r["text"], r["text"])
comun.run_streamed = real
print("FAILS:", fails)
sys.exit(1 if fails else 0)
