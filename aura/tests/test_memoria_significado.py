"""Recall by meaning with the real local model (multilingual-e5-small): said with other words, the right memory is
found; unrelated questions bring nothing (no wasted tokens). 20/12: a paraphrase at cosine 0.86 was dropped.
Skips if the model is not downloaded.

    .venv\\Scripts\\python.exe aura\\tests\\test_memoria_significado.py
"""

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import memory  # noqa: E402
import store  # noqa: E402

if not memory.EMB.available():
    print("skip: sin el modelo local de memoria")
    sys.exit(0)
memory.EMB.start()
if not memory.EMB.ready.wait(30):
    print("skip: el modelo no arrancó:", memory.EMB.failed)
    sys.exit(0)

facts = ["El informe de ventas de 2026 está en Documentos/Trabajo/Ventas_2026.xlsx",
         "A Dayanne le gusta el café sin azúcar",
         "El servidor de pruebas se reinicia con el comando reiniciar-pruebas.ps1",
         "La reunión semanal con el equipo de diseño es los martes a las 10",
         "La contraseña del wifi de la oficina la tiene Dayanne"]
for f in facts:
    memory.remember(f, "fact")
store.flush(2)
deadline = time.time() + 20
while time.time() < deadline and store.query("SELECT count(*) AS n FROM vectors")[0]["n"] < len(facts):
    time.sleep(0.3)

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


cases = [("¿dónde guardé el excel de las ventas?", "informe de ventas"),
         ("¿cómo toma el tinto Dayanne?", "café"),
         ("reinicia el entorno de test", "servidor de pruebas"),
         ("¿cuándo nos vemos con los de diseño?", "reunión semanal")]
for q, want in cases:
    hits = memory.recall(q, k=1, wait=3)
    check(f"por significado: {q}", bool(hits) and want in hits[0]["text"], hits[0]["text"][:50] if hits else "(nada)")
for q in ("¿qué hora es en Tokio?", "pon música relajante", "abre la calculadora"):
    hits = memory.recall(q, k=1, wait=3)
    check(f"sin relación, nada: {q}", not hits, hits[0]["text"][:50] if hits else "")
memory.stop()
print("FAILS:", fails)
sys.exit(1 if fails else 0)
