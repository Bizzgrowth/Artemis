"""Memoria «lugares»: the file, folder, app or site a tool opened or found is kept with the user's words, offered
before a similar request, checked before use (gone -> «búscalo; si no aparece, pregunta») and hidden by fresco().
No LLM, no desktop: tasks are played as store events (what the engine writes). AURA_DB is a temp file; without
the e5 model the words fallback decides (that is what runs here unless AURA_EMBED_DIR has the model).

Run: /usr/bin/python3 aura/tests/test_memoria_lugares.py
"""
import os
import shutil
import statistics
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
    """Wait until the memory observer has handled every event so far."""
    store.flush(2)
    for _ in range(200):
        if memory._OBS.q.empty():
            break
        time.sleep(0.01)
    time.sleep(0.05)
    store.flush(2)


N = [0]


def play(text, tools, result="Listo.", state="done", source="voice"):
    """One task as the engine records it: running, its tool calls (name, args, (ok, text)), the end."""
    N[0] += 1
    tid = f"t{N[0]}"
    store.task_state(tid, "running", text=text, source=source)
    for name, args, (ok, body) in tools:
        store.tool(tid, name, args, {"ok": ok, "text": body}, 5.0)
    store.task_state(tid, state, result=result)
    settle()
    return tid


def mkfile(*parts):
    p = os.path.join(_TMP, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write("x")
    return p


def places():
    return store.query("SELECT * FROM places ORDER BY id")


def test_file_place_offered_and_checked():
    ventas = mkfile("Documentos", "Ventas_2026.xlsx")
    play("abre el informe de ventas", [("archivos", {"abrir": ventas}, (True, f"Abrí {ventas}."))],
         "Listo, abrí el informe de ventas.")
    rows = [p for p in places() if p["kind"] == "file"]
    check("file place saved with the user's words", len(rows) == 1 and rows[0]["target"] == ventas
          and "informe ventas" in rows[0]["names"], str(rows))
    ctx = memory.context_for("ábreme el informe de ventas")
    check("offered before a similar request (its path in the memory block, once)",
          ctx.count(memory._short_path(ventas)) == 1, ctx)
    check("the place line itself, when no recipe shows that path", "lugar «informe ventas»" in memory.context_for(
        "el informe de ventas de diciembre"))
    ctx2 = memory.context_for("el informe de ventas de diciembre")
    check("other wording with most words still finds it", memory._short_path(ventas) in ctx2, ctx2)
    check("unrelated request: no place", "lugar" not in memory.context_for("pon música tranquila"))
    # gone: said once, with what to do, and made inactive (never deleted)
    os.remove(ventas)
    ctx = memory.context_for("abre el informe de ventas")
    check("gone file: «ya no está; búscalo … si no aparece, pregunta»", "ya no está" in ctx and "búscalo" in ctx
          and "pregunta" in ctx, ctx)
    row = store.query("SELECT active, missing FROM places WHERE target = ?", (ventas,))
    check("gone file: kept but inactive", row and row[0]["active"] == 0 and row[0]["missing"] == 1, str(row))
    ctx = memory.context_for("abre el informe de ventas")
    check("gone file: never offered as there again (only as gone)", f"{memory._short_path(ventas)} (archivo)" not in ctx
          and f"abrir={memory._short_path(ventas)})" not in ctx and "ya no está" in ctx, ctx)
    # found elsewhere: the new place takes over
    moved = mkfile("Archivo", "2026", "Ventas_2026.xlsx")
    play("abre el informe de ventas", [("archivos", {"buscar": "ventas"}, (True, f"1 resultado(s):\n{moved}")),
                                       ("archivos", {"abrir": moved}, (True, f"Abrí {moved}."))], "Listo.")
    ctx = memory.context_for("abre el informe de ventas")
    check("moved file: the new path is offered", memory._short_path(moved) in ctx, ctx)


def test_labels_when_several_places():
    compras = mkfile("Compras.xlsx")
    play("abre excel y el informe de compras",
         [("abrir_app", {"nombre": "excel"}, (True, "Abrí la app de escritorio Excel: su ventana es «Libro1» (xid "
                                                     "0x1a2b).")),
          ("archivos", {"abrir": compras}, (True, f"Abrí {compras}."))], "Listo.")
    rows = {p["kind"]: p for p in places() if p["target"] in (compras, "Excel")}
    check("app place: its real name from the tool's answer", rows.get("app", {}).get("target") == "Excel", str(rows))
    check("file place: another place's name is not its name", "excel" not in rows["file"]["names"]
          and "compras" in rows["file"]["names"], rows["file"]["names"])
    memory.APP_CHECK = lambda name: False
    try:
        ctx = memory.context_for("abre excel")
        check("app no longer installed: said, with what to do", "ya no está instalada" in ctx
              and "apps_instaladas" in ctx, ctx)
    finally:
        memory.APP_CHECK = None
    play("abre excel", [("abrir_app", {"nombre": "excel"}, (True, "Abrí la app de escritorio Excel: su ventana "
                                                                  "es «Libro1» (xid 0x1a2b)."))], "Listo.")
    memory.APP_CHECK = lambda name: True
    try:
        ctx = memory.context_for("abre excel")
        check("an app the request already names: no line (no tokens wasted)", "lugar" not in ctx, ctx)
    finally:
        memory.APP_CHECK = None


def test_webs_searches_and_finds():
    play("abre mi banco", [("abrir_web", {"url_o_busqueda": "https://www.bancolombia.com/personas"},
                            (True, "Abrí bancolombia."))], "Listo.")
    ctx = memory.context_for("entra a mi banco")
    check("site named in the user's words is offered", "bancolombia.com/personas" in ctx, ctx)
    play("abre youtube", [("abrir_web", {"url_o_busqueda": "youtube.com"}, (True, "Abrí YouTube."))], "Listo.")
    check("site the request names by its own name: no line", "lugar" not in memory.context_for("abre youtube"))
    play("busca recetas de arroz", [("abrir_web", {"url_o_busqueda": "google.com/search?q=recetas+de+arroz"},
                                     (True, "Abrí la búsqueda."))], "Listo.")
    check("a search is not a place", not [p for p in places() if "google" in p["target"]])
    a, b = mkfile("Fotos", "boda.jpg"), mkfile("Fotos", "boda2.jpg")
    play("busca la foto de la boda", [("archivos", {"buscar": "boda"}, (True, f"2 resultado(s):\n{a}\n{b}"))],
         "Hay dos fotos.")
    check("several results: none is «the» place", not [p for p in places() if "boda" in p["target"]])
    contrato = mkfile("Legal", "contrato_arriendo.pdf")
    play("dónde está el contrato de arriendo", [("archivos", {"buscar": "contrato"},
                                                 (True, f"1 resultado(s):\n{contrato}"))], "Está en Legal.")
    check("exactly one result: that is the place", [p for p in places() if p["target"] == contrato])
    play("abre el contrato secreto", [("archivos", {"abrir": mkfile("secreto.pdf")}, (True, "Abrí."))], "Listo.",
         source="claude")
    check("a task from Claude Code teaches no places", not [p for p in places() if "secreto" in p["target"]])


def test_fresco_hides_places():
    ctx = memory.context_for("abre el contrato de arriendo")
    check("before fresco: offered", "contrato_arriendo" in ctx, ctx)
    memory.fresco()
    check("after fresco: not offered", "contrato_arriendo" not in memory.context_for("abre el contrato de arriendo"))
    check("after fresco: rows kept (inactive)", store.query("SELECT count(*) AS n FROM places")[0]["n"] > 0)
    memory.restaurar_fresco()
    check("restaurar_fresco: offered again", "contrato_arriendo" in memory.context_for("abre el contrato de arriendo"))


def test_lookup_speed():
    for i in range(800):
        memory.remember_place("file", mkfile("relleno", f"documento_{i}_proyecto_{i % 37}.txt"),
                              f"documento {i} del proyecto {i % 37}", "archivos", {}, wait=5)
    store.flush(5)
    for _ in range(3):  # warm
        memory.places_for("abre el documento 412 del proyecto 5")
        memory.context_for("abre el documento 412 del proyecto 5")
    ts, tc = [], []
    for _ in range(15):
        t0 = time.perf_counter()
        hits = memory.places_for("abre el documento 412 del proyecto 5")
        ts.append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        memory.context_for("abre el documento 412 del proyecto 5")
        tc.append((time.perf_counter() - t0) * 1000)
    check("the right place among 800+ comes first", hits and "documento_412_" in hits[0]["target"],
          str([h["target"][-30:] for h in hits]))
    check("places_for warm < 30 ms (median)", statistics.median(ts) < 30, f"{statistics.median(ts):.1f} ms")
    check("context_for warm < 30 ms (median)", statistics.median(tc) < 30, f"{statistics.median(tc):.1f} ms")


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
