"""The mejora lifecycle with FAKE membership CLIs (nothing real runs: no Claude Code, Grok or agy, no API, no desktop):
diagnose -> change -> verify -> retry with the failure in view -> finished -> restart moment -> confirm it runs.

    python3 aura/tests/test_mejoras_ciclo.py                    (Linux)
    .venv\\Scripts\\python.exe aura\\tests\\test_mejoras_ciclo.py   (Windows)

A temp copy of a tiny project plays Artemis's code (mejoras.ROOT / CODE point at it: the real aura/ and its edit lock are
never touched); a fake agent replays Claude Code / Grok stream-json and edits files there, one scripted step per call.
Paths: success first try; fail then succeed; max turns without changes then retry with more turns (learned); a
change that fails its test is undone and retried with the diff in view; every attempt exhausted -> ONE report; a
change to docs only is applied at once; the restart moment (restart_due); post-restart confirmation with recorded
hashes (applied / stale twice -> precise report); a restart that never happened; notices not told are repeated;
an interrupted mejora found at startup; the router context and the status text come from the store.
"""
import atexit
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
sys.path.insert(0, str(AURA))
TMP = Path(tempfile.mkdtemp(prefix="aura-mejoras-ciclo-")).resolve()
atexit.register(shutil.rmtree, TMP, True)  # registered first: runs after store.py closes the DB
os.environ["AURA_DB"] = str(TMP / "aura.db")
os.environ["AURA_RUTINAS_DIR"] = str(TMP / "rutinas")
os.environ["AURA_GROK_BIN"] = str(TMP / "no-grok")  # never the real CLI (usage lookups)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import mejoras  # noqa: E402
import store  # noqa: E402

WINDOWS = sys.platform == "win32"
FAILS: list[str] = []
PROJ = TMP / "proj"
SCEN = TMP / "scenario.json"
CALLS = TMP / "calls"
EVENTS: list[tuple] = []
LESSONS: list[tuple] = []

BUGGY = "def suma(a, b):\n    return a - b\n"
FIXED = "def suma(a, b):\n    return a + b\n"
WRONG = "def suma(a, b):\n    return a * b\n"
BROKEN = "def suma(a, b):\n    return a +\n"
CHECK = ("import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent.parent))\n"
         "import modulo\nok = modulo.suma(2, 3) == 5\nprint('suma bien' if ok else f'suma(2, 3) = {modulo.suma(2, 3)}')\n"
         "sys.exit(0 if ok else 1)\n")


def check(name: str, ok, detail="") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def test_cmd(arg: str = "") -> str:
    """A TEST line that works in bash (Linux) and PowerShell (Windows)."""
    script = Path("aura") / "tests" / "check_modulo.py"
    if WINDOWS:
        return f"& '{sys.executable}' '{script}'" + (f" '{arg}'" if arg else "")
    return f"'{sys.executable}' '{script.as_posix()}'" + (f" '{arg}'" if arg else "")


# ------------------------------------------------------------------ the fake agent (one scripted step per call)

FAKE = r'''
import json, sys
from pathlib import Path
scen, calls, provider = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.stdout.reconfigure(encoding="utf-8")  # like the real CLIs (node): UTF-8 on every system
steps = json.loads(scen.read_text(encoding="utf-8"))
n = len(list(calls.glob("call*.json"))) - 1   # the runner recorded this call just before
step = steps[min(n, len(steps) - 1)]
def out(d):
    print(json.dumps(d, ensure_ascii=False), flush=True)
if provider == "grok":
    out({"type": "system", "subtype": "init", "apiKeySource": "login", "session_id": None, "model": "fake-grok"})
else:
    out({"type": "system", "subtype": "init", "apiKeySource": "none", "session_id": f"s{n}", "model": "fake-claude"})
for i, (path, text) in enumerate((step.get("edit") or {}).items()):
    if provider == "grok":
        out({"type": "tool_call", "subtype": "started", "call_id": f"c{i}", "tool_call": {"editToolCall": {"args": {"path": path}}}})
    else:
        out({"type": "assistant", "message": {"id": f"m{n}-{i}", "content": [
            {"type": "tool_use", "id": f"t{n}-{i}", "name": "Edit", "input": {"file_path": path}}]}})
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if provider == "grok":
        out({"type": "tool_call", "subtype": "completed", "call_id": f"c{i}", "tool_call": {"editToolCall": {"args": {"path": path}, "result": {}}}})
    else:
        out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{n}-{i}"}]}})
res = step.get("result", "success")
if res != "none":
    d = {"type": "result", "subtype": res, "is_error": res != "success", "result": step.get("summary", "")}
    if step.get("error"):
        d["error"] = step["error"]
    if step.get("num_turns"):
        d["num_turns"] = step["num_turns"]
    out(d)
sys.exit(step.get("rc", 0))
'''


def runner(provider: str):
    def cmd(run) -> list[str]:
        k = len(list(CALLS.glob("call*.json")))
        (CALLS / f"call{k}.json").write_text(json.dumps({
            "provider": provider, "max_turns": run.plan.get("max_turns"), "effort": run.plan.get("effort"),
            "prompt": run.prompt(), "modulo": (PROJ / "aura" / "modulo.py").read_text(encoding="utf-8")},
            ensure_ascii=False), encoding="utf-8")
        return [sys.executable, str(TMP / "fake_agent.py"), str(SCEN), str(CALLS), provider]
    return cmd


def fake_plan(task_text, kind=None, *, provider=None, model=None, effort=None, auto=False, exclude=(), record=True,
              job="encargo"):
    provs = [provider] if provider else [p for p in ("claude", "grok") if p not in exclude]
    kind = kind or "bug_investigation"
    chain = [{"provider": p, "model": f"fake-{p}", "effort": "medium", "max_turns": 10, "mode": "edit", "kind": kind,
              "ctx": None, "brief_tokens": 6000, "score": 1.0} for p in provs]
    return {"provider": chain[0]["provider"] if chain else None, "model": None, "effort": "medium", "max_turns": 10,
            "mode": "edit", "kind": kind, "ctx": None, "brief_tokens": 6000, "chain": chain, "reason": "prueba",
            "preferred": None, "pref_note": ""}


def setup() -> None:
    write(PROJ / "AGENTS.md", "# proyecto de prueba\n")
    write(PROJ / "aura" / "CAMBIOS.md", "# Cambios\n\n## 0.0.1 · 2026-12-20\n- [prueba] inicio\n")
    write(PROJ / "aura" / "tests" / "check_modulo.py", CHECK)
    write(TMP / "fake_agent.py", FAKE)
    mejoras.ROOT, mejoras.CODE = PROJ, PROJ / "aura"
    mejoras.plan_delegation = fake_plan
    mejoras.catalog = lambda refresh=False: {}
    mejoras._grok_session_usage = lambda sid: None
    mejoras._remember = lambda text, kind, source, data=None: LESSONS.append((kind, text))
    mejoras.RUNNERS.clear()
    mejoras.RUNNERS.update({"claude": runner("claude"), "grok": runner("grok")})
    mejoras.HOOKS["on_event"] = lambda imp, kind, data: EVENTS.append((imp, kind, data))
    mejoras.SETTINGS["mejora_retries"] = 2
    mejoras.SETTINGS["lock_poll_s"] = 0.2


def reset(steps: list[dict], modulo: str = BUGGY) -> None:
    write(PROJ / "aura" / "modulo.py", modulo)
    shutil.rmtree(CALLS, ignore_errors=True)
    CALLS.mkdir()
    write(SCEN, json.dumps(steps, ensure_ascii=False))


def calls() -> list[dict]:
    return [json.loads((CALLS / f"call{i}.json").read_text(encoding="utf-8"))
            for i in range(len(list(CALLS.glob("call*.json"))))]


def run_mejora(brief: str, **kw) -> int:
    imp = mejoras.start(brief, brief.splitlines()[0], **kw)
    mejoras.RUNS[imp].thread.join(120)
    store.flush(2)
    return imp


def evs(imp: int, kind: str | None = None) -> list[dict]:
    return [d for i, k, d in EVENTS if i == imp and (kind is None or k == kind)]


def said(imp: int) -> list[str]:
    return [d["say"] for i, k, d in EVENTS if i == imp and d.get("say")]


def modulo() -> str:
    return (PROJ / "aura" / "modulo.py").read_text(encoding="utf-8")


def fix(summary="Ahora la suma da el resultado correcto. Cambié modulo.py y pasé su prueba.") -> dict:
    return {"edit": {str(PROJ / "aura" / "modulo.py"): FIXED}, "summary": summary}


BRIEF = "Arregla la suma: suma(2, 3) da -1\nTEST: {t}\n"


# ------------------------------------------------------------------ the paths

def test_success_first_try() -> int:
    reset([fix()])
    imp = run_mejora(BRIEF.format(t=test_cmd()))
    row = mejoras._row(imp)
    d = mejoras._row_data(imp)
    check("éxito: terminada al primer intento", row["state"] == "done" and len(d.get("attempts") or []) == 1,
          f"{row['state']} {d.get('attempts')}")
    check("éxito: el arreglo está en disco", modulo() == FIXED)
    check("éxito: pruebas en las comprobaciones", (row.get("checks") or {}).get("tests", [{}])[0].get("ok") is True,
          str(row.get("checks")))
    fin = evs(imp, "finished")
    check("éxito: «finished» pide reinicio y no dice nada aún", fin and fin[0].get("needs_restart") and not said(imp),
          f"{fin} {said(imp)}")
    check("éxito: queda pendiente de aplicar", (d.get("apply") or {}).get("state") == "pending", str(d.get("apply")))
    check("éxito: ni «failed» ni «retrying»", not evs(imp, "failed") and not evs(imp, "retrying"))
    kinds = [r["kind"] for r in store.query(
        "SELECT json_extract(data, '$.ev') AS kind FROM events WHERE task = ? AND kind = 'improvement'",
        (f"mejora:{imp}",))]
    check("semáforo: cada estado es un evento del almacén",
          all(k in kinds for k in ("started", "checking", "finished")), str(kinds))
    check("aprende: lección de un arreglo", any(k == "lesson" and "se arregló así" in t for k, t in LESSONS),
          str(LESSONS))
    return imp


def test_fail_then_succeed() -> int:
    reset([{"result": "error_during_execution", "rc": 1, "summary": "Se rompió la herramienta de edición."}, fix()])
    imp = run_mejora(BRIEF.format(t=test_cmd()))
    d = mejoras._row_data(imp)
    att = d.get("attempts") or []
    check("falla y luego sale: 2 intentos, terminada", mejoras._row(imp)["state"] == "done" and len(att) == 2,
          str(att))
    check("falla y luego sale: no avisa del fallo", not evs(imp, "failed") and not said(imp), str(said(imp)))
    r = evs(imp, "retrying")
    check("falla y luego sale: el semáforo dice que reintenta", len(r) == 1 and "Lo intento otra vez" in r[0]["text"],
          str(r))
    c = calls()
    check("falla y luego sale: el 2º intento ve el error", len(c) == 2 and "Se rompió la herramienta" in c[1]["prompt"]
          and "## Intento 1" in c[1]["prompt"], c[1]["prompt"][-800:] if len(c) > 1 else str(c))
    check("falla y luego sale: «Empiezo…» una sola vez", len(evs(imp, "started")) == 1
          and len(evs(imp, "relaunched")) == 1, str([k for i, k, d in EVENTS if i == imp]))
    check("falla y luego sale: más turnos y esfuerzo", c[1]["max_turns"] == 20 and c[1]["effort"] == "high",
          f"{c[1]['max_turns']} {c[1]['effort']}")
    return imp


def test_max_turns_then_retry() -> int:
    LESSONS.clear()
    reset([{"result": "error", "rc": 1, "error": "Reached max turns (10)"},
           {**fix(), "summary": "Ahora la suma suma.\nPRUEBA: " + test_cmd("otra")}])
    imp = run_mejora(BRIEF.format(t=test_cmd()), provider="grok")
    d = mejoras._row_data(imp)
    att = d.get("attempts") or []
    check("sin turnos: el 1º se clasifica como turnos", att and att[0]["kind"] == "turns"
          and "se le acabaron los turnos (10)" in att[0]["why"] and "no dejó cambios" in att[0]["why"], str(att))
    c = calls()
    check("sin turnos: reintenta con Grok (lo pidió) y el doble de turnos",
          [x["provider"] for x in c] == ["grok", "grok"] and c[1]["max_turns"] == 20, str([(x["provider"], x["max_turns"]) for x in c]))
    check("sin turnos: el brief pide ir directo", "no repitas la exploración" in c[1]["prompt"])
    check("sin turnos: terminada", mejoras._row(imp)["state"] == "done" and modulo() == FIXED)
    check("sin turnos: aprende los turnos para la próxima",
          (store.kv_get("mejora_turnos") or {}).get("grok:bug_investigation") == 20, str(store.kv_get("mejora_turnos")))
    check("sin turnos: la lección cuenta qué falló y cómo salió",
          any("se le acabaron los turnos" in t and "20 turnos" in t for k, t in LESSONS), str(LESSONS))
    ck = mejoras._row(imp).get("checks") or {}
    check("verifica también la PRUEBA que nombró el agente", ck.get("agent_tests") == [test_cmd("otra")]
          and all(t["ok"] for t in ck.get("tests") or []) and len(ck.get("tests") or []) == 2, str(ck))
    return imp


def test_verify_fail_restore_retry() -> int:
    reset([{"edit": {str(PROJ / "aura" / "modulo.py"): WRONG}, "summary": "Cambié la suma."}, fix()])
    imp = run_mejora(BRIEF.format(t=test_cmd()))
    att = mejoras._row_data(imp).get("attempts") or []
    c = calls()
    check("prueba falla: el 1º intento se deshace", att and att[0]["kind"] == "tests"
          and att[0]["restored"] == [str(Path("aura") / "modulo.py")], str(att))
    check("prueba falla: el 2º intento empieza desde el original", len(c) == 2 and c[1]["modulo"] == BUGGY,
          c[1]["modulo"] if len(c) > 1 else "")
    check("prueba falla: el 2º ve la salida de la prueba y el diff",
          "suma(2, 3) = 6" in c[1]["prompt"] and "```diff" in c[1]["prompt"] and "a * b" in c[1]["prompt"],
          c[1]["prompt"][-1200:] if len(c) > 1 else "")
    check("prueba falla: luego terminada con el arreglo", mejoras._row(imp)["state"] == "done" and modulo() == FIXED)
    return imp


def test_killed_empty_then_other_agent() -> int:
    reset([{"result": "none", "rc": 143}, {"summary": "Listo, revisado."}, fix()])
    imp = run_mejora(BRIEF.format(t=test_cmd()))
    att = mejoras._row_data(imp).get("attempts") or []
    c = calls()
    why0 = att[0]["why"] if att else ""
    check("cortado (143): se dice por qué, no «sin resultado» a secas", "143" in why0
          and ("SIGTERM" in why0 if not WINDOWS else "sin dar ningún resultado" in why0), why0)
    check("sin cambios: cuenta como fallo y se reintenta", len(att) == 3 and att[1]["kind"] == "empty", str(att))
    check("sin cambios: el siguiente brief lo explica", len(c) == 3 and "SIN CAMBIOS" in c[2]["prompt"]
          and "no cambió ningún archivo" in c[2]["prompt"])
    check("tras 2 con Claude, otro agente lo termina", [x["provider"] for x in c] == ["claude", "claude", "grok"]
          and mejoras._row(imp)["state"] == "done" and modulo() == FIXED, str([x["provider"] for x in c]))
    return imp


def test_nothing_needed() -> None:
    reset([{"summary": "SIN CAMBIOS: la suma ya estaba bien."}], modulo=FIXED)
    imp = run_mejora("Revisa la suma\n")
    s = said(imp)
    check("«SIN CAMBIOS»: un aviso honesto, sin reinicio",
          s == [f"Revisé lo de m{imp} y no hacía falta cambiar nada: la suma ya estaba bien."]
          and mejoras._row(imp)["state"] == "done" and not evs(imp, "retrying"), str(s))


def test_exhausted() -> int:
    LESSONS.clear()
    reset([{"edit": {str(PROJ / "aura" / "modulo.py"): BROKEN}, "summary": "Hecho."},
           {"edit": {str(PROJ / "aura" / "modulo.py"): WRONG}, "summary": "Hecho otra vez."},
           {"result": "error", "rc": 1, "error": "max turns reached"}])
    imp = run_mejora(BRIEF.format(t=test_cmd()))
    row = mejoras._row(imp)
    att = mejoras._row_data(imp).get("attempts") or []
    c = calls()
    check("agotado: 3 intentos (compila, prueba, turnos)", [a["kind"] for a in att] == ["compile", "tests", "turns"],
          str([(a["kind"], a["why"]) for a in att]))
    check("agotado: tras 2 con Claude prueba con otro agente (Grok)",
          [x["provider"] for x in c] == ["claude", "claude", "grok"], str([x["provider"] for x in c]))
    s = said(imp)
    check("agotado: UN solo aviso hablado", len(s) == 1 and len(evs(imp, "failed")) == 1, str(s))
    txt = s[0] if s else ""
    check("agotado: dice qué falló, qué probó y qué sigue",
          "no quedó" in txt and "se le acabaron los turnos" in txt and "Lo intenté 3 veces" in txt
          and "Claude Code 2 veces y Grok CLI una vez" in txt and "reintenta la mejora" in txt, txt)
    check("agotado: el aviso son una o dos frases", txt.count(". ") <= 1 and len(txt) < 420, txt)
    print("    dice:", txt)
    check("agotado: el código queda como estaba", modulo() == BUGGY)
    check("agotado: estado y motivo en la fila", row["state"] in ("failed", "reverted") and "turnos" in (row["error"] or ""),
          f"{row['state']} {row['error']}")
    check("agotado: se guarda como fallo en la memoria", any(k == "failure" and "no quedó" in t for k, t in LESSONS),
          str(LESSONS))
    st = mejoras.status(imp, "mejora")["text"]
    check("estado desde el almacén: intentos y motivo", "Intentos: 1) Claude Code" in st and "no compila" in st
          and "Motivo:" in st, st)
    fondo = mejoras.fondo_text(limit=10)
    check("contexto del router: falló con la causa", f"m{imp} mejora falló: " in fondo and "turnos" in fondo, fondo)
    return imp


def test_docs_only_applied_at_once() -> int:
    reset([{"edit": {str(PROJ / "aura" / "CAMBIOS.md"): "# Cambios\n\n## 0.0.2 · 2026-12-20\n- [prueba] doc\n"},
            "summary": "Ahora el registro de cambios explica la suma. Lo comprobé leyéndolo."}])
    imp = run_mejora("Documenta la suma en el registro de cambios\n")
    s = said(imp)
    check("solo documentos: «Hecho y aplicado» al momento, sin reiniciar",
          s == ["Hecho y aplicado: ahora el registro de cambios explica la suma."]
          and (mejoras._row_data(imp).get("apply") or {}).get("state") == "applied", str(s))
    return imp


def test_encargo_unchanged() -> None:
    """An encargo (not Artemis's code) keeps its one-attempt lifecycle: finished with the agent's summary."""
    work = TMP / "trabajo"
    work.mkdir(exist_ok=True)
    reset([{"edit": {str(work / "nota.txt"): "hola\n"}, "summary": "Creé nota.txt en la carpeta."}])
    imp = mejoras.delegate("Crea una nota en la carpeta", carpeta=str(work), provider="claude")
    mejoras.RUNS[imp].thread.join(60)
    store.flush(2)
    r = mejoras._row(imp)
    check("encargo: una sola pasada, terminado", r["state"] == "done" and r["job"] == "encargo"
          and evs(imp, "finished") and len(calls()) == 1 and (work / "nota.txt").exists(), str(r))


def test_restart_due() -> None:
    now = 10000.0
    due = lambda **c: mejoras.restart_due({"last_talk": now - c.pop("quiet", 0), **c}, now)[0]  # noqa: E731
    check("reinicio: libre y 30 s sin hablar -> ya", due(quiet=30))
    check("reinicio: hace 5 s que hablamos -> espera", not due(quiet=5))
    check("reinicio: nunca con una tarea", not due(quiet=1000, busy=True))
    check("reinicio: nunca con una pregunta pendiente", not due(quiet=1000, confirm=True))
    check("reinicio: nunca mientras ella habla", not due(quiet=1000, she_speaking=True))
    check("reinicio: nunca con otro trabajo de fondo", not due(quiet=1000, jobs=1))
    check("reinicio: conversando a los 60 s -> espera", not due(quiet=60, in_conversation=True))
    check("reinicio: plazo de 2 min sin conversación -> ya", due(quiet=130, in_conversation=True))
    check("reinicio: alguien habla (tele) a los 130 s -> espera", not due(quiet=130, user_speaking=True))
    check("reinicio: alguien habla pero 4 min sin conversación -> ya", due(quiet=250, user_speaking=True))


def test_confirm(applied_imp: int, stale_imp: int) -> None:
    EVENTS.clear()
    write(PROJ / "aura" / "modulo.py", FIXED)  # on disk: what both mejoras left
    now_shas = mejoras._py_shas()  # a process started now would run this
    out = mejoras.confirm_applied(boot=now_shas, boot_ts=0.0)
    check("confirmar: lo terminado después de arrancar no se toca", not out, str(out))
    old = dict(now_shas)
    rel = str(Path("aura") / "modulo.py")
    old[rel] = mejoras._sha(BUGGY.encode())  # a process still running the code from before
    # only stale_imp pending: the running code is the old one -> restart again (once), then a precise report
    pend = [r["id"] for r in store.query("SELECT id FROM improvements WHERE json_valid(data) AND "
                                         "json_extract(data, '$.apply.state') IN ('pending', 'restarting')")]
    for imp in pend:
        if imp != stale_imp:
            mejoras._data_set(imp, "$.apply.state", "applied")
    mejoras.confirm_applied(boot=old, boot_ts=time.time() + 1)
    r1 = evs(stale_imp, "apply_retry")
    check("confirmar: no está en marcha -> otro reinicio", r1 and r1[0].get("needs_restart") and not said(stale_imp),
          str(EVENTS))
    mejoras.mark_restarting(stale_imp)
    mejoras.mark_restarting(stale_imp)
    mejoras.confirm_applied(boot=old, boot_ts=time.time() + 1)
    s = said(stale_imp)
    ap = mejoras._row_data(stale_imp).get("apply") or {}
    check("confirmar: tras 2 reinicios, aviso preciso de que no está en marcha",
          ap.get("state") == "not_applied" and s and "no en marcha" in s[0] and "modulo.py" in s[0], f"{ap} {s}")
    print("    dice:", s[0] if s else "")
    # applied_imp again pending, and the running code is the new one -> «Hecho y aplicado: …»
    mejoras._data_set(applied_imp, "$.apply.state", "restarting")
    mejoras.confirm_applied(boot=now_shas, boot_ts=time.time() + 1)
    s = said(applied_imp)
    check("confirmar: en marcha -> «Hecho y aplicado: …»",
          s == ["Hecho y aplicado: ahora la suma da el resultado correcto."], str(s))
    check("confirmar: queda como aplicada", (mejoras._row_data(applied_imp).get("apply") or {}).get("state") == "applied")
    fondo = mejoras.fondo_text(limit=20)
    check("contexto del router: aplicada / no en marcha", f"m{applied_imp} mejora hecha y aplicada" in fondo
          and f"m{stale_imp} mejora hecha pero NO en marcha" in fondo, fondo)
    st = mejoras.status(applied_imp, "mejora")["text"]
    check("estado: dice que está aplicada y comprobada", "Aplicada y en marcha" in st and "Comprobado: compila" in st, st)


def test_restart_missed(imp: int) -> None:
    EVENTS.clear()
    mejoras._data_set(imp, "$.apply", {"state": "pending", "files": {}, "restarts": 0, "missed": 0, "what": "x"})
    again = mejoras.restart_missed(imp, "lancé el reinicio pero sigo en el mismo proceso")
    check("reinicio perdido: lo intenta otra vez", again and evs(imp, "apply_retry"))
    again = mejoras.restart_missed(imp, "lancé el reinicio pero sigo en el mismo proceso")
    s = said(imp)
    check("reinicio perdido 2 veces: aviso preciso", not again and s and "no está en marcha" in s[0]
          and "sigo en el mismo proceso" in s[0], str(s))


def test_notices(imp: int) -> None:
    EVENTS.clear()
    p = [n for n in mejoras.pending_notices() if n["id"] == imp]
    check("avisos: lo no dicho queda pendiente", len(p) == 1, str(mejoras.pending_notices()))
    mejoras.renotify(min_age=0)
    check("avisos: se repite por el gancho de la app", [k for i, k, d in EVENTS if i == imp] == ["notice"]
          and said(imp), str(EVENTS))
    mejoras.mark_told(imp)
    check("avisos: dicho -> ya no se repite", not [n for n in mejoras.pending_notices() if n["id"] == imp])


def test_recover_interrupted() -> None:
    reset([], modulo=BUGGY)
    rel = str(Path("aura") / "modulo.py")
    imp = store.call(lambda con: con.execute(
        "INSERT INTO improvements(ts, reason, brief, state, job, cwd) VALUES (?,?,?,?,?,?)",
        (time.time(), "suma", BRIEF.format(t=test_cmd()), "running", "mejora", str(PROJ))).lastrowid).result(5)
    mejoras._save_versions(imp, "before", {rel: BUGGY.encode()})
    store.event("improvement", {"id": imp, "ev": "file_edited", "key": rel}, "edit", task=f"mejora:{imp}")
    write(PROJ / "aura" / "modulo.py", WRONG)  # half done when Artemis restarted: compiles, fails its test
    store.flush(2)
    import self_tools
    self_tools.crash_scan = lambda paths=None: []  # never the user's real gui.log
    out = mejoras.recover()
    a = mejoras._row_data(imp).get("aviso") or {}
    check("arranque: la mejora cortada a medias se deshace (fallaban sus pruebas)", modulo() == BUGGY, str(out))
    check("arranque: y se avisa con la causa y qué hacer", "se cortó porque me reinicié" in (a.get("say") or "")
          and "reintenta la mejora" in a.get("say", "") and not a.get("told"), str(a))


def test_app_handlers(failed_imp: int, done_imp: int) -> None:
    """The app's side (aura_app.App's mejora handlers) on a fake app: what is said, what goes to the conversation,
    the restart (precheck, mark, launch) and a restart that never happened. No window, no voice, no real restart."""
    try:
        import aura_app
    except Exception as exc:  # noqa: BLE001
        print(f"[SKIP] manejadores de la app: aura_app no se importa aquí ({type(exc).__name__}: {exc})")
        return
    import threading
    import types
    App = aura_app.App
    spoken, notes, restarts = [], [], []
    aura_app.bucle = types.SimpleNamespace(post=lambda fn: fn(), after=lambda ms, fn: fn())
    aura_app.sistema = types.SimpleNamespace(reiniciar=lambda: restarts.append(time.time()) or True)
    real_pre = mejoras.restart_precheck
    mejoras.restart_precheck = lambda: (True, "")

    class Fake:
        MEJORA_SAY, MEJORA_FEED = App.MEJORA_SAY, App.MEJORA_FEED
        mejora_restart = None
        engine = types.SimpleNamespace(busy=False, mode=lambda: "normal")
        companion = types.SimpleNamespace(say=lambda t: None)
        pop = types.SimpleNamespace(engine_note=types.SimpleNamespace(set_text=notes.append))

        def _say(self, text, level=1, append=False, tag=""):
            spoken.append(text)

        def _feed_soon(self):
            pass

        def _mejora_restart_ctx(self):
            return {"last_talk": time.time() - 60}
    for name in ("_mejora_event", "_mejora_event_do", "_mejora_feed", "_mejora_told", "_mejora_restart_offer",
                 "_mejora_restart_arm", "_mejora_restart_due", "_mejora_restart_go", "_mejora_restart_launched",
                 "_mejora_restart_missed"):
        setattr(Fake, name, App.__dict__[name])
    app = Fake()
    hook = mejoras.HOOKS["on_event"]
    mejoras.HOOKS["on_event"] = lambda imp, kind, data: (hook(imp, kind, data), app._mejora_event(imp, kind, data))
    try:
        app._mejora_event(done_imp, "finished", {"tag": f"m{done_imp}", "job": "mejora", "needs_restart": True,
                                                 "text": f"La mejora m{done_imp} lista y comprobada."})
        silent = store.query("SELECT text FROM events WHERE kind = 'say' AND json_extract(data, '$.silent') = 1 "
                             "AND task = ?", (f"mejora:{done_imp}",))
        check("app: «lista» va a la conversación sin voz y arma el reinicio",
              not spoken and silent and app.mejora_restart == done_imp, f"{spoken} {silent} {app.mejora_restart}")
        say = mejoras._row_data(failed_imp)["aviso"]["say"]
        app._mejora_event(failed_imp, "failed", {"tag": f"m{failed_imp}", "job": "mejora", "say": say, "text": say})
        check("app: el resultado se dice tal cual", spoken == [say], str(spoken))
        ok = wait_until(lambda: (mejoras._row_data(failed_imp).get("aviso") or {}).get("told") == 1)
        check("app: y queda marcado como dicho", ok)
        mejoras._data_set(done_imp, "$.apply.state", "pending")
        app._mejora_restart_due()  # idle 60 s: precheck (thread) -> mark + restart (thread) -> wait for it
        ok = wait_until(lambda: getattr(app, "mejora_restart_wait", None) is not None)
        ap = mejoras._row_data(done_imp).get("apply") or {}
        check("app: momento tranquilo -> comprueba, anota y se reinicia", ok and len(restarts) == 1
              and ap.get("state") == "restarting" and app.mejora_restart is None, f"{restarts} {ap}")
        EVENTS.clear()
        app.mejora_restart_wait = (done_imp, time.monotonic() - 1)  # 90 s later and still the same process
        app._mejora_restart_due()
        ok = wait_until(lambda: evs(done_imp, "apply_retry"))
        check("app: el reinicio no ocurrió -> lo arma otra vez (en un minuto)", ok and app.mejora_restart == done_imp
              and app.mejora_restart_after > time.monotonic() + 30, str(EVENTS))
    finally:
        mejoras.restart_precheck = real_pre
        mejoras.HOOKS["on_event"] = hook
        for t in threading.enumerate():
            if t.name.startswith("aura-mejoras"):
                t.join(10)


def wait_until(fn, timeout=10.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if fn():
            return True
        time.sleep(0.05)
    return bool(fn())


def main() -> int:
    setup()
    t0 = time.monotonic()
    ok_imp = test_success_first_try()
    test_fail_then_succeed()
    turns_imp = test_max_turns_then_retry()
    test_verify_fail_restore_retry()
    test_killed_empty_then_other_agent()
    test_nothing_needed()
    failed_imp = test_exhausted()
    docs_imp = test_docs_only_applied_at_once()
    test_encargo_unchanged()
    test_restart_due()
    test_confirm(applied_imp=ok_imp, stale_imp=turns_imp)
    test_restart_missed(docs_imp)
    test_notices(ok_imp)
    test_recover_interrupted()
    test_app_handlers(failed_imp, ok_imp)
    check("el cerrojo real de Artemis no se tocó", mejoras.lock_path().parent == PROJ / "aura")
    print(f"{'FAILS: ' + ', '.join(FAILS) if FAILS else 'ok'} ({time.monotonic() - t0:.1f} s)")
    store.flush(2)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
