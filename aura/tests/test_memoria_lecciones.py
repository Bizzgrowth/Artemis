"""Memoria «lecciones»: what failed, why and what worked (a failure then a success in a task, or the user's
correction then a task that worked) is kept as a memory of kind 'lesson' and consulted FIRST before a similar
request (inside the budgeted memory block). memory.remember(text, "lesson"/"leccion") stays the API other parts
(mejoras) use. fresco() hides them. No LLM, no desktop: tasks are played as store events. AURA_DB is a temp
file; without the e5 model the words fallback decides.

Run: /usr/bin/python3 aura/tests/test_memoria_lecciones.py
"""
import os
import shutil
import sys
import tempfile
import time

_TMP = tempfile.mkdtemp()
os.environ["AURA_DB"] = os.path.join(_TMP, "aura.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import memory  # noqa: E402
import store  # noqa: E402

FAILS = 0
memory.EMB.failed = "pruebas: sin modelo de embeddings"  # never start (or download) the e5 worker here
memory.attach()


def check(name, cond, extra=""):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra else ""))


def settle():
    store.flush(2)
    for _ in range(200):
        if memory._OBS.q.empty():
            break
        time.sleep(0.01)
    time.sleep(0.05)
    store.flush(2)


N = [0]


def play(text, tools, result="Listo.", state="done", source="voice"):
    N[0] += 1
    tid = f"t{N[0]}"
    store.task_state(tid, "running", text=text, source=source)
    for name, args, (ok, body) in tools:
        store.tool(tid, name, args, {"ok": ok, "text": body}, 5.0)
    store.task_state(tid, state, result=result)
    settle()
    return store.task_key(tid)


def lessons():
    return store.query("SELECT id, text, data, source, active FROM memories WHERE kind = 'lesson' ORDER BY id")


def test_failure_then_success_is_a_lesson():
    play("abre grok", [("abrir_app", {"nombre": "grok"}, (False, "No encontré una app instalada que sea «grok». "
                                                                 "Algunas instaladas: Edge, Excel.")),
                       ("abrir_web", {"url_o_busqueda": "grok.com"}, (True, "Abrí grok.com."))],
         "Listo, abrí Grok en el navegador.")
    rows = lessons()
    check("lesson saved: what failed, why, what worked", len(rows) == 1 and "abrir_app(grok) falló" in rows[0]["text"]
          and "No encontré" in rows[0]["text"] and "funcionó abrir_web(grok.com)" in rows[0]["text"], str(rows))
    d = rows[0]["data"] if rows else {}
    check("lesson has its parts as data", isinstance(d, dict) and d.get("worked") == "abrir_web(grok.com)"
          and d.get("request") == "abre grok", str(d))
    ctx = memory.context_for("ábreme grok porfa")
    check("consulted before a similar request", "- lección: Para «abre grok»: abrir_app(grok) falló" in ctx, ctx)


def test_correction_then_success_is_a_lesson():
    play("pon música relajante", [("abrir_web", {"url_o_busqueda": "youtube.com/results?search_query=rock"},
                                   (True, "Abrí la búsqueda."))], "Listo, puse rock en YouTube.")
    store.event("utterance", {"for_aura": True, "text": "no, eso no, quiero música relajante de piano"},
                "no, eso no, quiero música relajante de piano")
    settle()
    play("pon música relajante de piano",
         [("abrir_web", {"url_o_busqueda": "youtube.com/results?search_query=musica+relajante+piano"},
           (True, "Abrí la búsqueda."))], "Listo, puse música relajante de piano.")
    rows = [r for r in lessons() if "corrigió" in r["text"]]
    check("correction + a task that worked = a lesson", len(rows) == 1 and "puse rock" in rows[0]["text"]
          and "piano" in rows[0]["text"] and "funcionó: abrir_web(" in rows[0]["text"], str(rows))
    ctx = memory.context_for("pon música relajante")
    check("…consulted next time (once: not also as the bare correction)", "corrigió" in ctx
          and "- corrección:" not in ctx, ctx)
    check("the correction itself is kept too", store.query("SELECT 1 FROM memories WHERE kind = 'correction'"))


def test_mejoras_api_and_order():
    mid = memory.remember("Para «el micrófono no responde»: reiniciar Artemis no basta; hay que soltar el dispositivo "
                          "de audio antes de abrirlo otra vez", "leccion", source="mejora:7",
                          data={"why": "el driver lo retiene"})
    mid2 = memory.remember("El micrófono del usuario es un Shure MV7", "fact", source="usuario")
    mid3 = memory.remember("Para «micrófono»: probar primero el de la webcam", "lesson", source="mejora:8")
    kinds = {r["id"]: r["kind"] for r in store.query("SELECT id, kind FROM memories WHERE id IN (?,?,?)",
                                                      (mid, mid2, mid3))}
    check("remember(..., 'leccion' | 'lesson') keeps kind 'lesson' (the API mejoras uses)",
          kinds.get(mid) == "lesson" and kinds.get(mid3) == "lesson" and kinds.get(mid2) == "fact", str(kinds))
    ctx = memory.context_for("el micrófono no responde")
    lines = ctx.splitlines()
    li = [i for i, ln in enumerate(lines) if ln.startswith("- lección")]
    fi = [i for i, ln in enumerate(lines) if ln.startswith("- dato")]
    check("lessons come before other memories", li and (not fi or max(li) < min(fi)), ctx)
    r = memory.memoria_tool({"accion": "guardar", "texto": "Para «abrir Teams»: usar la versión web", "tipo": "lección"})
    row = store.query("SELECT kind FROM memories WHERE text LIKE '%versión web%'")
    check("memoria tool: tipo «lección» is a lesson", r["ok"] and row and row[0]["kind"] == "lesson", str(row))


def test_budget_and_failure_kept():
    play("descarga el reporte del banco", [("abrir_web", {"url_o_busqueda": "banco.com"}, (False, "Sin conexión"))],
         "No pude: sin conexión.", state="failed")
    check("a task that only failed is still a «fallo» memory", store.query(
        "SELECT 1 FROM memories WHERE kind = 'failure' AND text LIKE '%reporte del banco%'"))
    for i in range(12):
        memory.remember(f"Para «descarga el reporte del banco {i}»: el botón Descargar está en Extractos, no en Inicio "
                        f"(probado {i})", "lesson", source="prueba")
    ctx = memory.context_for("descarga el reporte del banco", budget_tokens=80)
    check("small budget respected", len(ctx) <= 80 * 3.5 + 20, f"{len(ctx)} chars")
    check("…and lessons still go in", "lección" in ctx, ctx)


def test_fresco_hides_lessons():
    memory.fresco()
    check("after fresco: no lessons", "lección" not in memory.context_for("abre grok"))
    memory.restaurar_fresco()
    check("restaurar_fresco: lessons back", "lección" in memory.context_for("abre grok"))


if __name__ == "__main__":
    print("embeddings:", "palabras (sin modelo e5)" if memory.EMB.failed else "e5")
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} raised {type(exc).__name__}: {exc}", False)
    store._S.close()
    shutil.rmtree(_TMP, ignore_errors=True)
    print("FAILS:", FAILS)
    sys.exit(1 if FAILS else 0)
