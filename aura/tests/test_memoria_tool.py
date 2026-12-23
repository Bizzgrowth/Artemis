"""Artemis's memory tool: guardar, buscar, actualizar and olvidar on a throwaway database (never the real one)."""
import os
import sys
import tempfile
import time

os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "aura.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import memory  # noqa: E402


def t(a):
    return memory.memoria_tool(a)


def main():
    memory.start() if hasattr(memory, "start") else None
    r = t({"accion": "guardar", "texto": "El café favorito de quien usa este PC es el americano", "tipo": "preferencia"})
    assert r["ok"], r
    mid = int(r["text"].split("#")[1].split(")")[0])
    time.sleep(0.3)
    r = t({"accion": "actualizar", "id": str(mid), "texto": "El café favorito de quien usa este PC es el capuchino"})
    assert r["ok"] and "americano" in r["text"], r
    r = t({"accion": "actualizar", "texto": "sin id"})
    assert not r["ok"], r
    rows = memory.store.query("SELECT text, active FROM memories ORDER BY id")
    act = [x["text"] for x in rows if x["active"]]
    assert any("capuchino" in x for x in act) and not any("americano" in x for x in act), rows
    new = [x for x in rows if "capuchino" in x["text"]][0]
    nid = memory.store.query("SELECT id FROM memories WHERE text LIKE '%capuchino%'")[0]["id"]
    r = t({"accion": "olvidar", "id": str(nid)})
    assert r["ok"] and r["text"].startswith("Olvidado"), r
    assert not memory.store.query("SELECT 1 FROM memories WHERE active = 1 AND text LIKE '%café%'")
    import tasks
    assert tasks.classify("memoria", {"accion": "actualizar"}, "") == "archivos"
    print("ok", new["text"][:40])


if __name__ == "__main__":
    main()
