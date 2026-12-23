#!/usr/bin/python3
"""The life of a job Artemis hands to another AI, with fake agents (no membership, no network, temp DB and project):
the queue, private copies, repair, another agent when one cannot, talking both ways, merging, resuming after a restart."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="aura-mej-"))
os.environ.update(AURA_DB=str(TMP / "aura.db"), AURA_MEJORAS_DIR=str(TMP / "copias"), AURA_CLAUDE_BIN=str(TMP / "claude"),
                  AURA_GROK_BIN=str(TMP / "grok"), FALSO=str(TMP / "falso"))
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


# 1. a private copy; the real code changes at the end, and it can be undone
guion('import shutil\nassert not Path(".env").exists()\nPath("aura/a.py").write_text("x = 2\\n")\n'
      'Path("aura/nuevo.py").write_text("z = 1\\n")\ntime.sleep(1)\nfin("cambié x")')
m = mejoras.start("cambia x", "x")
espera(lambda: llamadas())
time.sleep(0.4)
check("while it works, her code is untouched", A.read_text() == BASE)
check("done", fin(m) == ["done"], mejoras.status(m)["text"])
check("the change is in place", A.read_text() == "x = 2\n" and (ROOT / "aura/nuevo.py").exists())
check("its copy is gone", not (TMP / f"copias/m{m}").exists())
check("nobody holds the lock", mejoras.lock_info() is None)
print("   ", mejoras.revert(m))
check("reverted", A.read_text() == BASE and not (ROOT / "aura/nuevo.py").exists())

# 2. nothing is refused: several at once, the rest wait, in order
mejoras.SETTINGS["max_jobs"] = 2
guion('time.sleep(0.8)\nn2 = prompt.split("escribe ")[1][0]\nPath(f"aura/n{n2}.py").write_text("v = 1\\n")\nfin()')
ids = [mejoras.start(f"escribe {i}", f"escribe {i}") for i in range(4)]
check("the same request twice is one job", mejoras.start("escribe 3", "escribe 3") == ids[3])
time.sleep(0.6)
check("two at work, two waiting", [mejoras.RUNS[i].state for i in ids] == ["running", "running", "waiting", "waiting"],
      [mejoras.RUNS[i].state for i in ids])
check("all four done", fin(*ids) == ["done"] * 4 and all((ROOT / f"aura/n{i}.py").exists() for i in range(4)))

# 3. broken work goes back to the same agent, in the same session
guion('Path("aura/a.py").write_text("x = 3\\n" if "--resume" in a else "x = (\\n")\nfin()')
m = mejoras.start("rompe y arregla", "r")
st = fin(m)
c = llamadas()
check("it repaired its own work", st == ["done"] and A.read_text() == "x = 3\n" and len(c) == 2, (st, len(c)))
check("same session, and it was told what failed", "--resume" in c[1]["args"] and "s0" in c[1]["args"]
      and "a.py" in c[1]["prompt"], c[-1])
guion('Path("aura/a.py").write_text("x = (\\n")\nfin()')
m = mejoras.start("rompe siempre", "rs")
check("never good: her code stays as it was", fin(m) == ["reverted"] and A.read_text() == "x = 3\n", mejoras.status(m)["text"])

# 4. one agent cannot: another goes on with what it left
guion('if yo == "claude":\n    Path("aura/mitad.py").write_text("m = 1\\n")\n    print("capacity", file=sys.stderr); sys.exit(1)\n'
      'assert Path("aura/mitad.py").exists()\nPath("aura/resto.py").write_text("r = 1\\n")\nfin()')
m = mejoras.start("a medias", "am")
st = fin(m)
check("the second finished it", st == ["done"] and [x["yo"] for x in llamadas()] == ["claude", "grok"]
      and (ROOT / "aura/mitad.py").exists() and (ROOT / "aura/resto.py").exists(), (st, llamadas()))
guion('if "--resume" not in a: fin("", subtype="error_max_turns", is_error=True)\nelse:\n'
      '    Path("aura/turnos.py").write_text("t = 1\\n"); fin()')
m = mejoras.start("largo", "la")
check("out of turns: the same session goes on", fin(m) == ["done"] and [x["yo"] for x in llamadas()] == ["claude"] * 2)

# 5. two-way: it asks and gets the answer; she speaks to it while it works
guion('r = subprocess.run([sys.executable, os.environ["AURA_MEJORAS"], "preguntar", "¿qué color?"], capture_output=True, text=True)\n'
      'Path("aura/color.txt").write_text(r.stdout)\nfin(r.stdout)')
m = mejoras.start("pregunta", "p")
check("its question arrives", espera(lambda: any(k == "question" and "color" in d["question"] for _, k, d in ev)), ev[-3:])
check("and she knows what it waits for", "¿qué color?" in mejoras.active_rows()[0]["text"]
      and "¿qué color?" in mejoras.status(m)["text"])
print("   ", mejoras.encargo_tool({"accion": "decir", "id": f"m{m}", "pedido": "azul"})["text"])
check("the answer reaches it", fin(m) == ["done"] and "azul" in (ROOT / "aura/color.txt").read_text())
guion('di(type="assistant", message={"content": []})\nfor ln in sys.stdin:\n    m = json.loads(ln)["message"]["content"]\n'
      '    Path("aura/dicho.txt").write_text(m); break\nfin()')
m = mejoras.start("escucha", "es")
espera(lambda: llamadas())
time.sleep(0.3)
ok, txt = mejoras.hablar(m, "y ponlo en verde")
check("said while it works", ok and fin(m) == ["done"] and "verde" in (ROOT / "aura/dicho.txt").read_text(), txt)

# 6. somebody else changes the same file meanwhile: both changes stay; the same line: it is given back to be joined
A.write_text(BASE)
guion('time.sleep(1)\nPath("aura/a.py").write_text(Path("aura/a.py").read_text().replace("y = 1", "y = 9"))\nfin()')
m = mejoras.start("cambia y", "y")
espera(lambda: llamadas())
A.write_text(BASE.replace("x = 1", "x = 7"))
check("both changes stay", fin(m) == ["done"] and "x = 7" in A.read_text() and "y = 9" in A.read_text(), A.read_text())
A.write_text(BASE)
guion('p = Path("aura/a.py")\nif Path(".git/mi.patch").exists(): p.write_text(p.read_text().replace("x = 7", "x = 78"))\n'
      'else:\n    time.sleep(1); p.write_text(p.read_text().replace("x = 1", "x = 8"))\nfin()')
m = mejoras.start("cambia x otra vez", "x2")
espera(lambda: llamadas())
A.write_text(BASE.replace("x = 1", "x = 7"))
check("the same line: joined by the agent", fin(m) == ["done"] and "x = 78" in A.read_text(), (A.read_text(), mejoras.status(m)["text"]))

# 7. somebody holds the code: it works meanwhile and waits only to put it in place
mejoras.acquire_lock("otro", 5, "algo", pid=None)
guion('Path("aura/candado.py").write_text("c = 1\\n")\nfin()')
m = mejoras.start("con candado", "cc")
check("done but not in place yet", espera(lambda: mejoras.RUNS[m].state == "waiting" and "hecha" in mejoras.RUNS[m].last)
      and not (ROOT / "aura/candado.py").exists())
mejoras.release_lock("otro")
check("in place when the other finishes", fin(m) == ["done"] and (ROOT / "aura/candado.py").exists())

# 8. cancelled; and a restart in the middle: it goes on from its copy
guion('Path("aura/no.py").write_text("n = 1\\n")\ntime.sleep(30)')
m = mejoras.start("cancela", "ca")
espera(lambda: llamadas())
time.sleep(0.3)
mejoras.cancel(m)
check("cancelled, nothing left", fin(m) == ["cancelled"] and not (ROOT / "aura/no.py").exists())
guion('Path("aura/medio.py").write_text("n = 1\\n") if "reinició" not in prompt else fin()\n'
      'if "reinició" not in prompt: time.sleep(30)')
m = mejoras.start("sobrevive", "so")
espera(lambda: (TMP / f"copias/m{m}/aura/medio.py").exists())
viejo = mejoras.RUNS.pop(m)
viejo.cancelled = True  # as if that process of hers were gone: nobody finishes that run
mejoras_work_end = viejo.thread
hecho = store.query("SELECT state FROM improvements WHERE id = ?", (m,))[0]["state"]
copia = TMP / f"copias/m{m}"
guarda = TMP / "guarda"
subprocess.run(["cp", "-a", copia, guarda], check=True)
mejoras._kill(viejo)
mejoras_work_end.join(10)
subprocess.run(["rm", "-rf", str(copia)], check=True)
subprocess.run(["mv", guarda, copia], check=True)
mejoras._update(m, state=hecho, pid=None)
store.flush(2)
print("   ", mejoras.recover())
check("after a restart it goes on and finishes", m in mejoras.RUNS and fin(m) == ["done"]
      and (ROOT / "aura/medio.py").exists(), mejoras.status(m)["text"])

# 9. work that is not about her code: in its folder, also queued, also two at once
guion('Path("sale.txt").write_text(prompt[-3:])\nfin("listo")')
otra = TMP / "otra"
otra.mkdir()
e = mejoras.delegate("haz un archivo", str(otra))
check("an errand works in its own folder", fin(e) == ["done"] and (otra / "sale.txt").exists(), mejoras.status(e)["text"])
check("no copies left behind", [f.name for f in (TMP / "copias").glob("[me][0-9]*")] == [], os.listdir(TMP / "copias"))

print("FALLOS:", fails)
import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if fails else 0)
