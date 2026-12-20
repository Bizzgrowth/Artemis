"""Her prompt never carries her creators' names (20/12 13:00: told «only when asked», she still named them in
every self-introduction); she says her company, and looks the names up (aura_diagnostico origen) only when asked."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import perfil  # noqa: E402
import self_tools  # noqa: E402

d = perfil.load()
ident = perfil.identidad()
fails = 0
for c in d["creadores"]:
    for part in c["nombre"].split():
        if part.lower() in ident.lower():
            print("[FAIL] name in the prompt:", part); fails += 1
if d.get("empresa") and d["empresa"] not in ident:
    print("[FAIL] company missing from the prompt"); fails += 1
orig = self_tools.aura_diagnostico({"que": "origen"})["text"]
for c in d["creadores"]:
    if c["nombre"] not in orig:
        print("[FAIL] origen lacks", c["nombre"]); fails += 1
print("FAILS:", fails)
sys.exit(1 if fails else 0)
