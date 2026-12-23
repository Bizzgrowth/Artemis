#!/usr/bin/python3
"""One conversation per matter: what he adds goes to the session that has the context, working or finished; pieces and
subagents are told; each improvement knows its base and is tested again once joined with what others did; what failed is
said in plain words, and what passes by itself is waited for. Fake agents, temp DB and project."""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (CLIs falsos con shebang): se salta en Windows")
    _sys.exit(0)
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="aura-ses-"))
os.environ.update(AURA_DB=str(TMP / "aura.db"), AURA_MEJORAS_DIR=str(TMP / "copias"), AURA_CLAUDE_BIN=str(TMP / "claude"),
                  AURA_GROK_BIN=str(TMP / "grok"), AURA_TERMINALES_DIR=str(TMP / "t"), FALSO=str(TMP / "falso"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
(TMP / "falso").mkdir()

AGENTE = r'''#!/usr/bin/python3
import json, os, subprocess, sys, time
from pathlib import Path
yo, a, d = Path(sys.argv[0]).name, sys.argv, Path(os.environ["FALSO"])
if "-p" not in a: sys.exit(0)
def di(**k): print(json.dumps(k), flush=True)
if yo == "claude": prompt = json.loads(sys.stdin.readline())["message"]["content"]
else: prompt = a[a.index("-p") + 1]
n = len(list(d.glob("llamada*"))); (d / f"llamada{n}").write_text(json.dumps({"yo": yo, "args": a[1:], "prompt": prompt, "t": time.time()}))
di(type="system", subtype="init", session_id=f"s{n}", model="falso", apiKeySource="none")
def fin(txt="hecho", **k): di(**{"type": "result", "subtype": "success", "is_error": False, "result": txt, **k})
exec((d / "guion.py").read_text())
if yo == "claude":
    for ln in sys.stdin:
        m = json.loads(ln)["message"]["content"]; Path("oido.txt").write_text(m); fin("oí " + m)
'''
for n in ("claude", "grok"):
    (TMP / n).write_text(AGENTE)
    (TMP / n).chmod((TMP / n).stat().st_mode | stat.S_IXUSR)

import mejoras  # noqa: E402
import store  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("[PASS] " if ok else "[FAIL] ") + name + ("" if ok else f"  -> {extra}"), flush=True)


ROOT = TMP / "proyecto"
(ROOT / "aura").mkdir(parents=True)
mejoras.ROOT, mejoras.CODE = ROOT.resolve(), (ROOT / "aura").resolve()
mejoras.SETTINGS.update(lock_poll_s=0.1, retry_s=0.2)


def git(*a):
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", *a], cwd=ROOT, check=True, capture_output=True)


A = ROOT / "aura/a.py"
BASE = "x = 1\n\n\n\n\n\n\n\ny = 1\n"
A.write_text(BASE)
(ROOT / ".gitignore").write_text(".env\n")
(ROOT / ".env").write_text("CLAVE=secreta\n")
git("init", "-q")
git("add", "-A")
git("commit", "-qm", "base")
ORDEN = ["claude", "grok"]


def plan(text, kind=None, **k):
    chain = [{"provider": p, "model": None, "effort": None, "max_turns": 9, "brief_tokens": 6000, "score": 1,
              "mode": "edit", "kind": "feature", "ctx": None} for p in ([k["provider"]] if k.get("provider") else ORDEN)]
    return {"chain": chain, "reason": "prueba", "mode": "edit", "kind": "feature", "pref_note": ""}


mejoras.plan_delegation = plan
ev = []
mejoras.HOOKS["on_event"] = lambda i, k, d: ev.append((i, k, d))


def guion(txt):
    for f in (TMP / "falso").glob("llamada*"):
        f.unlink()
    (TMP / "falso/guion.py").write_text(txt)
    ev.clear()


def llamadas():
    fs = sorted((TMP / "falso").glob("llamada*"), key=lambda f: int(f.name[7:]))
    out = []
    for f in fs:
        try:
            out.append(json.loads(f.read_text()))
        except ValueError:  # still being written: the next look has it
            pass
    return out


def fin(*ids, s=25):
    end = time.time() + s
    while time.time() < end and any(mejoras.RUNS[i].thread.is_alive() for i in ids):
        time.sleep(0.05)
    return [mejoras.RUNS[i].state for i in ids]


def espera(fn, s=10):
    end = time.time() + s
    while time.time() < end and not fn():
        time.sleep(0.05)
    return bool(fn())


mejoras._hay_red = lambda: True
mejoras.SETTINGS["pausa_s"] = 0.1


def texto(i):
    return mejoras.status(i)["text"]


# 1. «pídele también…» when the job is done: the same session, the same folder, and it is said which one
guion('Path("aura/uno.py").write_text("a = 1\\n")\nfin("puse uno")')
r = mejoras.mejora_tool({"accion": "iniciar", "pedido": "haz uno"})
m = mejoras._resolve(None, "mejora")
check("a new session is called new", "sesión nueva" in r["text"], r)
fin(m)
guion('assert Path("aura/uno.py").exists()\nPath("aura/dos.py").write_text("b = 1\\n")\nfin("puse dos")')
r = mejoras.encargo_tool({"accion": "decir", "pedido": "y ahora haz también dos"})
print("   ", r["text"])
m2 = mejoras._resolve(None)
check("«también» goes on with that session", r["ok"] and "misma sesión" in r["text"] and f"m{m}" in r["text"] and m2 != m, r)
c = (fin(m2), llamadas())[1]
check("resumed by its id, with only what is new", c and c[0]["args"][c[0]["args"].index("--resume") + 1] == "s0"
      and "haz también dos" in c[0]["prompt"] and "LEE PRIMERO" not in c[0]["prompt"], c)
check("in the folder of the first", mejoras.RUNS[m2].raiz == f"m{m}" and (ROOT / "aura/dos.py").exists(), texto(m2))
r = mejoras.mejora_tool({"accion": "decir", "id": f"m{m}", "pedido": "y tres"})
check("naming the first one reaches the last chapter", f"m{m2}" in r["text"], r)
fin(mejoras._resolve(None))
# 1b. that conversation is gone: a new one, told what was done; and it says so
guion('if "--resume" in a: print("No conversation found", file=sys.stderr); sys.exit(1)\nPath("aura/cuatro.py").write_text("c = 1\\n")\nfin()')
m = mejoras.continuar(m2, "haz cuatro")
st = fin(m)
c = llamadas()
check("session gone: another one that knows the story", st == ["done"] and "--resume" not in c[-1]["args"] and "haz también dos" in c[-1]["prompt"]
      and "haz cuatro" in c[-1]["prompt"], (st, c[-1]["prompt"][-900:]))
check("it was announced", any("No pude retomar" in d["text"] for _, k, d in ev))
# 1c. nothing recent
store.call(lambda con: con.execute("UPDATE improvements SET ts = ts - 200000, ended = ended - 200000")).result(5)
r = mejoras.encargo_tool({"accion": "decir", "pedido": "y otra cosa"})
check("too old to guess: she asks for which", not r["ok"] and "id=" in r["text"], r)

# 2. pieces and subagents, with what came of each
guion("""di(type="system", subtype="task_started", task_id="a1", tool_use_id="u2", task_type="local_agent", description="la ñ", is_backgrounded=True)
di(type="assistant", message={"content": [{"type": "tool_use", "id": "u1", "name": "Agent", "input": {"description": "el teclado", "prompt": "x"}}]})
di(type="user", message={"content": [{"type": "tool_result", "tool_use_id": "u1", "content": [{"type": "text", "text": "teclado arreglado"}]}]})
fin("a medias")
time.sleep(4)
di(type="system", subtype="task_notification", task_id="a1", tool_use_id="u2", status="completed", summary="ñ lista")
subprocess.run([sys.executable, os.environ["AURA_MEJORAS"], "parte", "2", "ñ puesta y probada"])
time.sleep(1)
fin("todo")""")
r = mejoras.mejora_tool({"accion": "iniciar", "pedido": "Arregla:\n1. el teclado\n2. la ñ\n3. el ratón"})
m = mejoras._resolve(None)
check("a big job is split, and said", "subagentes" in r["text"] and espera(llamadas) and "herramienta Agent" in llamadas()[0]["prompt"], r)
check("while it works: who does what", espera(lambda: "«el teclado» terminó (teclado arreglado)" in texto(m) and "«la ñ» trabajando" in texto(m)), texto(m))
check("its input stays open while a subagent works", fin(m) == ["done"] and "ñ lista" in texto(m) and "ñ puesta y probada" in texto(m), texto(m))
guion("fin()")
m = mejoras.start("cambia un color", "color")
fin(m)
check("a small one is not", "sin subagentes" in llamadas()[0]["prompt"])
guion('time.sleep(1.2)\nfin()')
m = mejoras.start("trabajo", "trabajo")
espera(llamadas)
time.sleep(0.3)
r = mejoras.encargo_tool({"accion": "decir", "pedido": "y también el volumen"})
check("added while it works: same job, one more piece", f"m{m}" in r["text"] and len(mejoras.RUNS[m].partes) == 2 and mejoras._resolve(None) == m, r)
r = mejoras.mejora_tool({"accion": "iniciar", "pedido": "otra cosa distinta"})
check("a new one beside it: said which other is going", f"aparte de m{m}" in r["text"], r)
fin(*[i for i in mejoras.RUNS])

# 3. two agents never write in the same folder of his: it is one session
otra = TMP / "otra"
otra.mkdir()
guion('time.sleep(1.5)\nfin()')
e = mejoras.delegate("crea una web", str(otra))
espera(llamadas)
time.sleep(0.3)
r = mejoras.encargo_tool({"accion": "iniciar", "pedido": "crea también el logo", "carpeta": str(otra)})
check("same folder: joined to who is there", f"e{e}" in r["text"] and "misma sesión" in r["text"] and len(llamadas()) == 1, r)
fin(e)

# a file changed within the same second and with the same size is seen by the next check (Python kept the old .pyc)
import types  # noqa: E402
rep = TMP / "rep"
(rep / ".git").mkdir(parents=True)
(rep / ".git/aura-pruebas").write_text(f"{sys.executable} -c \"import sys; sys.path.insert(0, '.'); import dep; assert dep.x == 1\"")
r0 = types.SimpleNamespace(cwd=rep, copia=True, provider="claude", tests=[], task="")
visto = []
for v in (1, 5):
    (rep / "dep.py").write_text(f"x = {v}\n")
    os.utime(rep / "dep.py", (1_700_000_000, 1_700_000_000))
    visto.append([t["ok"] for t in mejoras._run_tests(r0)])
check("a check never uses what was compiled before", visto == [[True], [False]], visto)

# 4. good alone, bad with what another put in place meanwhile: found before touching her code, and given back
A.write_text(BASE)
PRUEBA = f"{sys.executable} -c \"import sys; sys.path.insert(0, 'aura'); import a, b; assert a.x == b.x\""
(ROOT / "aura/b.py").write_text("x = 1\n")
guion('if "--resume" in a: Path("aura/a.py").write_text(Path("aura/a.py").read_text().replace("y = 9", "y = 10").replace("x = 1", "x = 5"))\n'
      f'else:\n    t = time.time()\n    while "5" not in Path({str(ROOT / "aura/b.py")!r}).read_text() and time.time() - t < 15: time.sleep(0.1)\n'  # the other's change is in
      '    Path("aura/a.py").write_text(Path("aura/a.py").read_text().replace("y = 1", "y = 9"))\n'
      f'Path(".git/aura-pruebas").write_text({PRUEBA!r})\nfin()')
m = mejoras.start("cambia y con cuidado", "yc")
espera(llamadas)
time.sleep(0.4)
(ROOT / "aura/b.py").write_text("x = 5\n")
st = fin(m)
c = llamadas()
check("tested again once joined, repaired by the same session", st == ["done"] and len(c) == 2 and "--resume" in c[1]["args"] and "x = 5" in A.read_text()
      and "y = 10" in A.read_text(), (st, A.read_text(), texto(m)))
lin = mejoras.mejora_tool({"accion": "lista"})["text"].splitlines()[0]
print("   ", lin)
check("one line: in place, base, files, tests", all(x in lin for x in (f"m{m} puesta", "base ", "1 archivo (a.py)", "pruebas 1/1")), lin)
guion('p = Path("aura/a.py")\nif Path(".git/mi.patch").exists():\n    r = subprocess.run(["git", "apply", "--3way", ".git/mi.patch"], capture_output=True, text=True)\n'
      '    assert "<<<<<<<" in p.read_text(), r.stderr\n    p.write_text(BASE_)\nelse:\n    time.sleep(1); p.write_text(p.read_text().replace("x = 5", "x = 8"))\nfin()'.replace("BASE_", repr(BASE.replace("x = 1", "x = 78"))))
m = mejoras.start("misma línea", "ml")
espera(llamadas)
time.sleep(0.4)
A.write_text(A.read_text().replace("x = 5", "x = 7"))
check("conflict: back to the session that wrote it, with a patch git can place", fin(m) == ["done"] and "--resume" in llamadas()[1]["args"] and "x = 78" in A.read_text(), (texto(m), len(llamadas())))

# 5. what never reached her code is kept and can go on; what is not hers is not touched
guion('Path("aura/roto.py").write_text("x = (\\n")\nfin()')
m = mejoras.start("siempre rota", "sr")
fin(m)
p = TMP / f"copias/parches/m{m}.patch"
check("not in place: its work is kept, and said", p.exists() and "guardado, sin poner" in texto(m) and "sin poner" in mejoras.linea({"id": m}), texto(m))
guion('assert "parches" in prompt\nPath("aura/roto.py").write_text("x = 1\\n")\nfin()')
mejoras.decir(f"m{m}", "arréglalo")
n = mejoras._resolve(None)
check("it goes on and ends well: nothing left behind", fin(n) == ["done"] and not p.exists() and not (TMP / f"copias/m{m}").exists(), texto(n))
ajena = TMP / "copias/m999"
ajena.mkdir()
(ajena / "suyo.txt").write_text("de él")
vieja = TMP / "copias/m998"
subprocess.run(["git", "init", "-q", str(vieja)], check=True)
for d in (ajena, vieja):
    os.utime(d, (time.time() - 9 * 86400,) * 2)
mejoras._limpiar_copias()
check("folders she did not make stay", (ajena / "suyo.txt").exists() and (vieja / ".git").is_dir())
subprocess.run(["rm", "-rf", str(ajena), str(vieja)], check=True)

# 6. why it failed, in plain words; and what passes by itself is waited for
ORDEN[:] = ["claude"]
guion('di(type="assistant", error="authentication_failed", message={"content": []})\nfin("Please run /login", is_error=True, subtype="error_during_execution"); sys.exit(1)')
m = mejoras.start("sin sesión", "ss")
check("not signed in", fin(m) == ["failed"] and "sesión iniciada" in texto(m) and len(llamadas()) == 1, texto(m))
hay = [False]
mejoras._hay_red = lambda: hay[0]
guion('if "--resume" in a: fin("listo")\nelse: print("fetch failed", file=sys.stderr); sys.exit(1)')
m = mejoras.start("sin internet", "si")
check("no internet: it waits, and says for what", espera(lambda: "internet" in texto(m) and mejoras.RUNS[m].state == "waiting"), texto(m))
m2 = mejoras.start("otro mientras", "om")
check("nobody is held behind it", espera(lambda: mejoras.RUNS[m2].pausa))
hay[0] = True
check("internet is back: the same session ends it", fin(m, m2) == ["done", "done"], (texto(m), texto(m2)))
mejoras._hay_red = lambda: True
guion('if "--resume" in a: fin("listo")\nelse:\n    di(type="rate_limit_event", rate_limit_info={"status": "rejected", "rateLimitType": "five_hour", "resetsAt": time.time() + 2, "utilization": 1})\n'
      '    fin("limit", is_error=True, subtype="error"); sys.exit(1)')
m = mejoras.start("al límite", "al")
check("limit: she knows when it renews", espera(lambda: "se renueve" in texto(m)), texto(m))
check("and it goes on by itself then", fin(m) == ["done"] and "--resume" in llamadas()[-1]["args"], texto(m))
guion('di(type="system", subtype="api_retry", error="overloaded", attempt=1)\nfin("", is_error=True, subtype="error"); sys.exit(1)')
m = mejoras.start("saturado", "sat")
check("busy service: three goes, then said", fin(m) == ["failed"] and "saturado" in texto(m) and len(llamadas()) == 3, (texto(m), len(llamadas())))
mejoras.CLAUDE_BIN = str(TMP / "noexiste")
real_cmd = mejoras._cmd_claude
mejoras.RUNNERS["claude"] = lambda run: [str(TMP / "noexiste")]
m = mejoras.start("sin programa", "sp")
check("not installed", fin(m) == ["failed"] and "no está instalado" in texto(m), texto(m))
print("   ", mejoras.encargo_tool({"accion": "lista"})["text"].replace("\n", "\n    "))

print("FALLOS:", fails)
import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if fails else 0)
