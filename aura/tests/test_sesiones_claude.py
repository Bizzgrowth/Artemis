"""A Claude Code terminal says which folder its session works in, and whether that folder is Artemis's own code."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import sesiones_claude as sc  # noqa: E402

mio = str(Path(sc.__file__).resolve().parent.parent)
with tempfile.TemporaryDirectory() as d:
    sc.ROOT = Path(d)
    a, b, viejo = Path(d, "p1", "s1.jsonl"), Path(d, "p2", "s2.jsonl"), Path(d, "p3", "s3.jsonl")
    for f, cwd, title in ((a, mio + "/aura", "Repositorio de la asistente"), (b, "/home/ana/Otro", "Despliegue de rama"),
                          (viejo, "/home/ana/Viejo", "Sesión vieja")):
        f.parent.mkdir()
        f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in (
            {"type": "user", "cwd": cwd, "message": "hola"},
            {"type": "ai-title", "aiTitle": "título anterior"},
            {"type": "assistant", "cwd": cwd},
            {"type": "ai-title", "aiTitle": title})) + "\n")
    os.utime(viejo, (time.time() - 3 * 86400,) * 2)
    m = sc.escanear()
    assert sc._clave("◐ Repositorio de la asistente") in m and sc._clave("Sesión vieja") not in m, m
    sc._hilo = object()  # no background thread in the test
    assert "quien trabaja en mi propio código" in sc.describir("◐ Repositorio de la asistente")
    d2 = sc.describir("✳ Despliegue de rama")
    assert "«/home/ana/Otro»" in d2 and "mi propio" not in d2, d2
    assert sc.describir("bash — ana@pc") == ""
print("ok")
