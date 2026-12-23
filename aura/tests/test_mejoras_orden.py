#!/usr/bin/python3
"""Who improves her: Claude Code, then Codex with the ChatGPT account, and the others only if neither can, saying so. And
Codex as an agent: its events, session, limits, and never with a paid key. The fake Codex speaks the format of
codex-rs/exec/src/exec_events.rs (0.179.0); the real one is not installed here. Temp DB and project, no network."""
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

TMP = Path(tempfile.mkdtemp(prefix="aura-ord-"))
os.environ.update(AURA_DB=str(TMP / "aura.db"), AURA_MEJORAS_DIR=str(TMP / "copias"), AURA_CLAUDE_BIN=str(TMP / "claude"),
                  AURA_GROK_BIN=str(TMP / "grok"), AURA_CODEX_BIN=str(TMP / "codex"),
                  AURA_AGY_BIN=str(TMP / "agy"), AURA_TERMINALES_DIR=str(TMP / "t"), OPENAI_API_KEY="sk-de-pago", CODEX_API_KEY="sk-otra", FALSO=str(TMP / "falso"))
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
mejoras._hay_red = lambda: True
mejoras.SETTINGS["pausa_s"] = 0.1
puede = {"claude": True, "codex": True, "grok": True, "agy": False}


def providers(refresh=False):
    out = {p: {"installed": ok, "usable": ok, "headless": True, "kind": "membership", "logged_in": ok} for p, ok in puede.items()}
    return {**out, "codex": mejoras._codex_info()}


mejoras.providers = providers
mejoras.catalog = lambda refresh=False: {k: v for k, v in mejoras.CATALOG_DEFAULT.items() if k != "codex"}  # as cached before Codex was known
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


CODEX = r"""#!/usr/bin/python3
import json, os, sys, time
from pathlib import Path
a, d = sys.argv[1:], Path(os.environ["FALSO"])
if a[:1] == ["--version"]: print("codex-cli 0.179.0"); sys.exit(0)
if a[:2] == ["login", "status"]:
    s = (d / "login").read_text(); print(s, file=sys.stderr); sys.exit(1 if s.startswith("Not") else 0)
assert a[0] == "exec" and "--json" in a and not [k for k in os.environ if "API_KEY" in k]
n = len(list(d.glob("llamada*"))); (d / f"llamada{n}").write_text(json.dumps({"yo": "codex", "args": a, "prompt": a[a.index("--") + 1], "t": time.time()}))
def di(**k): print(json.dumps(k), flush=True)
sid = a[a.index("resume") + 1] if "resume" in a else "hilo-1"
def item(t, i="i1", ev="completed", **k): di(type="item." + ev, item={"id": i, "type": t, **k})
def ok(txt="hecho"):
    item("agent_message", "m", text=txt); di(type="turn.completed", usage={"input_tokens": 100, "cached_input_tokens": 60, "output_tokens": 5, "reasoning_output_tokens": 1})
def mal(m): di(type="error", message=m); di(type="turn.failed", error={"message": m}); sys.exit(1)
exec((d / "codex.py").read_text())
"""
(TMP / "codex").write_text(CODEX)
(TMP / "codex").chmod(0o755)


def login(t):
    (TMP / "falso/login").write_text(t)


def codex(txt):
    (TMP / "falso/codex.py").write_text('di(type="thread.started", thread_id=sid)\ndi(type="turn.started")\n' + txt)


def quien():
    return [x["yo"] for x in llamadas()]


def texto(i):
    return mejoras.status(i)["text"]


OK = 'Path(f"aura/k{time.time_ns()}.py").write_text("v = 1\\n")\nfin("hecho")'
CHATGPT = "Logged in using ChatGPT"
login(CHATGPT)

# 1. the order, whatever the margin (headroom sent m9 and m10 to Grok)
store.kv_set("claude_rate_limit", {"seen_at": time.time(), "windows": {"seven_day": {"utilization": 0.93, "resets_at": time.time() + 9e5, "status": "allowed", "seen_at": time.time()}}})
p = mejoras.plan_delegation("arregla un fallo", "bug_investigation", job="mejora", record=False)
check("Claude at 93 %, then Codex, then the rest", [c["provider"] for c in p["chain"]] == ["claude", "codex", "grok"], p)
check("a choice for one job wins", mejoras.plan_delegation("x", job="mejora", provider="grok", record=False)["provider"] == "grok")
mejoras.preferred = lambda: "grok"
check("his stored preference wins", mejoras.plan_delegation("x", job="mejora", record=False)["provider"] == "grok")
mejoras.preferred = lambda: None
p = mejoras.plan_delegation("arregla", "bug_investigation", job="mejora", auto=True, record=False)
check("on her own, his margin in Claude is kept: Codex", p["provider"] == "codex", p["reason"])
login("Not logged in")
p = mejoras.plan_delegation("arregla", "bug_investigation", job="mejora", auto=True, record=False)
check("on her own, that does not send her to Grok", p["provider"] is None and mejoras.choose_provider(auto=True, record=False)["provider"] is None, p)
e = [mejoras.plan_delegation("arregla", "bug_investigation", job="encargo", record=False)["provider"] for _ in range(1)]
check("other jobs still go by margin", e == ["grok"], e)
login("API key configured - sk-proj-***\nBilling applies")
check("Codex with a paid key is not used", not mejoras._codex_info()["usable"] and "clave de pago" in mejoras._codex_info()["note"], mejoras._codex_info())
store.kv_set("claude_rate_limit", {})
login(CHATGPT)

# 2. Claude at its limit: Codex does it, with its session, and it goes on there
guion('fin("You hit your usage limit", is_error=True, subtype="error"); sys.exit(1)')
codex("""item("command_execution", "c1", "started", command="ls", aggregated_output="", status="in_progress")
item("command_execution", "c1", command="ls", aggregated_output="a.py", exit_code=0, status="completed")
item("collab_tool_call", "s1", "started", tool="spawn_agent", sender_thread_id="hilo-1", receiver_thread_ids=["h2"], prompt="mira la voz", agents_states={}, status="in_progress")
item("collab_tool_call", "s2", tool="wait", sender_thread_id="hilo-1", receiver_thread_ids=["h2"], prompt=None, agents_states={"h2": {"status": "completed", "message": "voz bien"}}, status="completed")
Path("aura/deg.py").write_text("v = %d\\n" % len(a))
item("file_change", "f1", changes=[{"path": os.path.abspath("aura/deg.py"), "kind": "add"}], status="completed")
ok("lo hizo codex")""")
m = mejoras.start("mejora uno", "uno")
check("Claude first, then Codex", fin(m) == ["done"] and quien() == ["claude", "codex"], (quien(), texto(m)))
r = mejoras._row(m)
check("its session, files, words, subagents and tokens", r["session_id"] == "hilo-1" and r["changed"] == ["aura/deg.py"] and "lo hizo codex" in r["result"]
      and "«mira la voz» terminó (voz bien)" in texto(m), (r, texto(m)))
check("Codex is no substitute: nothing to excuse", "porque" not in texto(m), texto(m))
print("   ", mejoras.linea({"id": m}))
check("where it lived, and that it was joined", f"rama aura/m{m}: ya unida" in texto(m).lower() and f"aura/m{m}: ya unida" in mejoras.linea({"id": m}), texto(m))
store.kv_set("claude_limited", {})
guion(OK)
ok_, txt, n = mejoras.decir(f"m{m}", "y ahora otra")
check("what follows goes on in Codex's session", fin(n) == ["done"] and quien() == ["codex"] and llamadas()[0]["args"][llamadas()[0]["args"].index("resume") + 1] == "hilo-1", (txt, llamadas()))

# 3. Codex's limit, and when it renews
hora = time.localtime(time.time() + 7200)
codex(f'mal("You’ve hit your usage limit. Upgrade to Pro (https://x), or try again at {hora.tm_hour % 12 or 12}:{hora.tm_min:02d} {"PM" if hora.tm_hour > 11 else "AM"}.")')
guion('fin("Please run /login", is_error=True, subtype="error") if di(type="assistant", error="authentication_failed", message={"content": []}) else fin("x", is_error=True, subtype="error"); sys.exit(1)\n'
      if False else 'if yo == "claude":\n    di(type="assistant", error="authentication_failed", message={"content": []}); fin("login", is_error=True, subtype="error"); sys.exit(1)\n' + OK)
r = mejoras.mejora_tool({"accion": "iniciar", "pedido": "mejora dos"})
m = mejoras._resolve(None)
st = fin(m)
print("   ", texto(m))
check("neither can: Grok, and it says why each could not", st == ["done"] and quien() == ["claude", "codex", "grok"] and "la hizo Grok CLI porque" in texto(m)
      and "sesión iniciada" in texto(m) and "se renueva" in texto(m), (quien(), texto(m)))
check("also in the list and in what she says", "porque" in mejoras.linea({"id": m}) and any(k == "finished" and "Grok CLI porque" in d["result"] for _, k, d in ev), mejoras.linea({"id": m}))
lim = mejoras._limited("codex") or {}
check("the time Codex gives is understood", 0 < lim.get("until", 0) - time.time() - 7000 < 400, lim)
t = mejoras._codex_hora("try again at Dec 23rd, 2026 9:05 AM.")
check("another day too", time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) == "2026-12-23 09:05")
# what follows a substitute's job goes back to the first ones
guion(OK)
ok_, txt, n = mejoras.decir(f"m{m}", "y otra más")
print("   ", txt)
check("back to Claude, told what was done", fin(n) == ["done"] and quien() == ["claude"] and "mejora dos" in llamadas()[0]["prompt"], (txt, quien()))
puede["claude"] = False
guion(OK)
r = mejoras.mejora_tool({"accion": "iniciar", "pedido": "mejora tres"})
print("   ", r["text"])
check("known from the start: said at once", "Grok CLI porque" in r["text"] and "no está instalado" in r["text"], r)
check("while it works, where", espera(lambda: "rama aura/m" in texto(mejoras._resolve(None))), texto(mejoras._resolve(None)))
fin(mejoras._resolve(None))
puede["claude"] = True
store.kv_set("codex_limited", {})

# 4. a busy model or used-up turns: again with the same one before going down
guion('if "--resume" in a or len(list(d.glob("llamada*"))) > 1:\n    ' + OK.replace("\n", "\n    ") + '\nelse:\n    di(type="system", subtype="api_retry", error="overloaded"); fin("", is_error=True, subtype="error"); sys.exit(1)')
m = mejoras.start("ocupado", "oc")
check("Claude busy: Claude again", fin(m) == ["done"] and quien() == ["claude", "claude"], quien())
puede["claude"] = False
guion(OK)
codex('if len(list(d.glob("llamada*"))) == 1: mal("Selected model is at capacity. Please try a different model.")\nok()')
m = mejoras.start("codex ocupado", "co")
check("Codex busy: Codex again, same session", fin(m) == ["done"] and quien() == ["codex", "codex"] and "resume" in llamadas()[1]["args"], (quien(), texto(m)))
puede["claude"] = True
# 5. signed out of ChatGPT between the plan and the launch: it does not start
guion(OK)
real = mejoras._codex_info
mejoras._codex_info = lambda: {"installed": True, "usable": True, "headless": True}
login("API key configured - sk-x")
m = mejoras.start("con clave", "cl", provider="codex")
check("a paid key at the last moment: refused", fin(m) == ["failed"] and quien() == [] and "ChatGPT" in texto(m), texto(m))
mejoras._codex_info = real

# who can work is not asked again while he waits (18 s to say «empecé»)
veces = []


def lenta():
    veces.append(1)
    time.sleep(0.5)
    return len(veces)


a = mejoras._cached("prueba", 60, lenta)
mejoras._cache["prueba"] = (time.time() - 3600, a)
t0 = time.time()
b = mejoras._cached("prueba", 60, lenta)
rapido = time.time() - t0
time.sleep(1)
check("something old is given at once and asked again behind", (a, b) == (1, 1) and rapido < 0.2 and mejoras._cached("prueba", 60, lenta) == 2, (a, b, rapido, veces))
mejoras._cache["prueba"] = (time.time() - 2 * 86400, 1)
check("older than a day: asked before answering", mejoras._cached("prueba", 60, lenta) == 3, veces)

print("FALLOS:", fails)
import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if fails else 0)
