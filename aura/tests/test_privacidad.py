#!/usr/bin/python3
"""What must not stay in her memory: a password said aloud, and everything about a task done in a private window."""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ["AURA_DB"] = str(T / "a.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import store  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("[PASS] " if ok else "[FAIL] ") + name + ("" if ok else f"  -> {extra}"))


for t, v in {"La contraseña es ROSA@P1234.": "ROSA@P1234", "the password is hunter2!x ok": "hunter2!x", "clave Ab#12345, gracias": "Ab#12345",
             "escribe a ana.perez2@gmail.com": None, "abre https://a.com/x?y=1&z=2": None, "sube el volumen al 50%": None,
             "el modelo RTX3090 cuesta 500$": None, "¿qué hora es a las 10?": None, "abre el archivo foto_2.png": None, "busca C++20 en la web": None,
             "canal #general2 de Slack": None}.items():
    check(f"password by its shape: {t}", store.clave_dicha(t) == v, store.clave_dicha(t))

pide = "busca regalos sorpresa para mi pareja"
store.event("utterance", {"text": pide, "for_aura": True}, pide)
store.event("log", None, f"  ruta «{pide}» -> new_task")
store.task_state("t1", "running", text=pide, last="mirando")
store.event("say", {"level": 1}, "Encontré anillos", task="t1")
store.tool("t1", "navegador", {"accion": "leer", "texto": "anillos"}, {"ok": True, "text": "anillos caros", "privado": True})
store.event("say", {"level": 1}, "El más barato es de oro", task="t1")
store.task_state("t1", "done", result="El más barato es de oro")
store.event("log", None, f"=== [aura t1] {pide} -> El más barato es de oro")
store.task_state("t2", "running", text="abre la calculadora")
store.event("say", {"level": 1}, "Abierta", task="t2")
check("she knows it is private", store.es_privada("t1") and not store.es_privada("t2"))
store.flush(3)
con = sqlite3.connect(os.environ["AURA_DB"])
todo = "\n".join(str(r) for tb in ("events", "tasks") for r in con.execute(f"SELECT * FROM {tb}"))
for w in ("regalos", "anillos", "oro", "pareja"):
    check(f"nothing left of «{w}»", w not in todo, [ln for ln in todo.split("\n") if w in ln][:2])
check("not even in the search", not store.query("SELECT rowid FROM events_fts WHERE events_fts MATCH 'regalos OR anillos OR oro'"))
check("that it happened stays", con.execute("SELECT count(*) FROM events WHERE task LIKE '%t1'").fetchone()[0] >= 4)
check("the other task keeps its own", "calculadora" in todo and "Abierta" in todo)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
