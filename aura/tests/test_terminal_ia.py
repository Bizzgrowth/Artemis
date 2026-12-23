#!/usr/bin/python3
"""An agent in a terminal he sees: it reaches the point of working, whatever it asks first, and is spoken to later in the
same session. A fake agent with start dialogs, in a pseudo-terminal of this test (and in the real terminal program with
VENTANA=1, on a private display). No membership, no desktop."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if sys.platform == "win32":  # pty is Linux/macOS; Windows has its own: test_terminal_ia_windows.py
    print("SKIP: en Windows se prueba con test_terminal_ia_windows.py")
    sys.exit(0)
TMP = Path(tempfile.mkdtemp(prefix="aura-tia-"))
os.environ.update(AURA_DB=str(TMP / "aura.db"), AURA_TERMINALES_DIR=str(TMP / "t"), CLAUDE_CONFIG_DIR=str(TMP / "conf"),
                  AURA_CANAL_DIR=str(TMP / "canal"), PATH=f"{TMP}:{os.environ['PATH']}")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import canal  # noqa: E402
import prioridad  # noqa: E402
import self_tools as st  # noqa: E402
import terminal_ia as ti  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("[PASS] " if ok else "[FAIL] ") + name + ("" if ok else f"  -> {extra}"), flush=True)


# A full-screen agent. DIALOGO: menus before it starts, each [question, options, good one]; FACTS=1: it records its
# session as Claude Code does. It notes what it was told in recibido.txt.
FALSO = r'''#!/usr/bin/python3
import json, os, sys, termios, time, tty, select
from pathlib import Path
a = [x for x in sys.argv[1:] if not x.startswith("-")]
cfg = json.loads(Path(os.environ["FALSO_CFG"]).read_text())
W = lambda s: (sys.stdout.write(s), sys.stdout.flush())
tty.setraw(0)
def tecla():
    b = os.read(0, 1)
    if b == b"\x1b":
        while select.select([0], [], [], 0.05)[0]: b += os.read(0, 1); 
    return b
def facts(st):
    if cfg.get("facts"):
        d = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "sessions"; d.mkdir(parents=True, exist_ok=True)
        (d / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": "ses-1", "cwd": os.getcwd(), "kind": "interactive",
            "entrypoint": "cli", "status": st, "promptedAt": time.time() * 1000, "updatedAt": time.time() * 1000}))
W("\x1b[?2004h\x1b[?25l")
for preg, ops, buena in cfg["dialogos"]:
    i, quieto = 0, cfg.get("sin_flechas")
    W("\x1b[2J\x1b[H" + "─" * 40 + "\r\n " + preg.replace("\n", "\r\n ") + "\r\n\r\n")
    n = len(ops)
    def pinta():
        for k, o in enumerate(ops):
            num = f"{k+1}. " if cfg.get("num", True) else ""
            if cfg.get("inverso"): W("   " + ("\x1b[7m" + num + o + "\x1b[27m" if k == i else num + o) + "\x1b[K\r\n")
            else: W(" " + ("\x1b[36m❯\x1b[39m\x1b[1C" if k == i else "  ") + num + o.replace(" ", "\x1b[1C") + "\x1b[K\r\n")
        W("\r\n Enter to confirm · Esc to cancel")
    pinta()
    while True:
        t = tecla()
        if t == b"\r": break
        j = i
        if t == b"\x1b[B" and not quieto: i = min(n - 1, i + 1)
        if t == b"\x1b[A" and not quieto: i = max(0, i - 1)
        if t.isdigit() and 0 < int(t) <= n: i = int(t) - 1
        if i != j: W(f"\r\x1b[{n+1}A"); pinta()
    if i != buena: W("\x1b[?2004l\r\nadios\r\n"); sys.exit(1)
W("\x1b[2J\x1b[H")
def trabaja(m):
    with open("recibido.txt", "a") as f: f.write(m + "\n--\n")
    facts("busy")
    W("\r\n❯ " + m.replace("\n", "\r\n  ") + "\r\n")
    for k in range(cfg.get("pasos", 30)): W(f"\r✳ Pensando… {k}s\x1b[K"); time.sleep(0.12)
    facts("idle"); W("\r\x1b[Khecho\r\n")
if a and not cfg.get("mudo"): trabaja(a[-1])
facts("idle")
W("─" * 40 + "\r\n❯ ")
buf, pega = "", False
while True:
    t = tecla()
    if t == b"\x1b[200~": pega = True; continue
    if t == b"\x1b[201~": pega = False; continue
    if t == b"\x03": break
    if t == b"\r" and not pega: trabaja(buf); buf = ""; W("❯ "); continue
    try: s = t.decode()
    except UnicodeDecodeError:
        while True:
            t += os.read(0, 1)
            try: s = t.decode(); break
            except UnicodeDecodeError: pass
    buf += s; W(s.replace("\r", "\n").replace("\n", "\r\n  "))
W("\x1b[?2004l\x1b[?25h")
'''
for n in ("claude", "grok"):
    (TMP / n).write_text(FALSO)
    (TMP / n).chmod(0o755)
# By absolute path, and nothing else is ever opened: a login shell puts the real programs first in PATH.
st.SETTINGS["agent_cmds"] = {n: {"nueva": f"{TMP}/{n} --opcion"} for n in ("claude", "grok")}
os.environ["FALSO_CFG"] = str(TMP / "cfg.json")
VENTANA = os.environ.get("VENTANA") == "1"
abiertos, teclado = [], []  # the programs, and his keyboard in each


def en_pty(cwd, cmd, tab):
    """The terminal program's place: a pseudo-terminal somebody reads."""
    assert f"-- '{TMP}/" in cmd or f"-- {TMP}/" in cmd, cmd  # never a real agent
    if VENTANA:
        return real(cwd, cmd, tab)
    return [sys.executable, "-c", "import pty,sys,os,fcntl,termios,struct\n"
            "p,f=pty.fork()\n"
            "if p==0:\n os.chdir(sys.argv[1]); os.execvp('bash',['bash','-c',sys.argv[2]])\n"
            "fcntl.ioctl(f,termios.TIOCSWINSZ,struct.pack('HHHH',30,100,0,0))\n"
            "import threading\n"
            "def el():\n  while True:\n   d=os.read(0,999)\n   if not d: return\n   os.write(f,d)\n"
            "threading.Thread(target=el,daemon=True).start()\n"
            "try:\n while os.read(f,65536): pass\nexcept OSError: pass\n", cwd, cmd]


real, st._terminal_cmd = st._terminal_cmd, en_pty
_popen = subprocess.Popen


def popen(*a, **k):
    e, s = os.pipe()
    p = _popen(*a, **{**k, "stdin": e})
    teclado.append(s)
    abiertos.append(p)
    return p


st.subprocess.Popen = popen
CONF = ["¿Confías en esta carpeta?\nTe da igual lo que diga", ["Yes, I trust this folder", "No, exit"], 0]
MODO = ["WARNING: modo sin permisos", ["No, exit", "Yes, I accept"], 1]


def caso(nombre, agente="claude", mensaje="arregla el teclado y di qué era", **cfg):
    d = TMP / f"c{len(os.listdir(TMP))}"
    d.mkdir()
    (TMP / "cfg.json").write_text(json.dumps({"dialogos": [], **cfg}))
    t0 = time.time()
    r = st.agente_terminal({"agente": agente, "carpeta": str(d), "mensaje": mensaje})
    print(f"    [{nombre}, {time.time() - t0:.1f} s] {r['text'][:260]}")
    return d, r


def recibido(d):
    f = d / "recibido.txt"
    return f.read_text() if f.exists() else ""


try:
    # 1. two dialogs, the second with «no» first: each is told and answered, and it ends up working
    for facts in (True, False):
        d, r = caso("dos preguntas", facts=facts, dialogos=[CONF, MODO])
        check("the question is found, not «listo»", "aún no empezó" in r["text"] and r.get("opciones") == CONF[1] and "Confías" in r["text"], r)
        check("nothing was sent yet", recibido(d) == "")
        r = st.agente_terminal({"modo": "responder", "id": r.get("id"), "mensaje": "1"})
        check("the next question is told too", r.get("opciones") == MODO[1], r)
        r = st.agente_terminal({"modo": "responder", "mensaje": "2"})
        check(f"at work, and it has the message (facts={facts})", r["ok"] and "trabajando" in r["text"] and "teclado" in recibido(d), (r, recibido(d)))
        tid = r["id"]
        # 2. the same session later
        end = time.time() + 8
        while time.time() < end and "hecho" not in "".join(ti._pide(tid)["filas"]):
            time.sleep(0.1)
        r = st.agente_terminal({"modo": "decir", "mensaje": "ahora lo otro:\n- la ñ\n- el ratón"})
        print("   ", r["text"][:200])
        check("«ahora lo otro» goes to that session, whole", r["ok"] and r["id"] == tid and "- la ñ\n- el ratón" in recibido(d), (r, recibido(d)))
        v = st.agente_terminal({"modo": "ver"})
        check("she sees it among the open ones", tid in v["text"] and str(d) in v["text"], v)
        end = time.time() + 8
        while time.time() < end and ti._pide(tid):
            ti._pide(tid, "\x03")
            time.sleep(0.3)
        check("closed: no longer open", ti._pide(tid) is None and tid not in st.agente_terminal({"modo": "ver"})["text"])

    # 3. other shapes of menu: reverse video without numbers; one the arrows do not move
    d, r = caso("vídeo inverso", agente="grok", dialogos=[["Elige", ["Salir", "Seguir aquí"], 1]], inverso=True, num=False)
    check("reverse video is a pointer too", r.get("opciones") == ["Salir", "Seguir aquí"], r)
    r = st.agente_terminal({"modo": "responder", "id": r["id"], "mensaje": "seguir"})
    check("answered by its words", r["ok"] and "teclado" in recibido(d), r)
    d, r = caso("sin flechas", dialogos=[MODO], sin_flechas=True)
    r = st.agente_terminal({"modo": "responder", "id": r["id"], "mensaje": "2"})
    check("arrows ignored: the number is used", r["ok"] and "teclado" in recibido(d), r)
    pan = ti.Pantalla(12, 60)
    pan.come("Elige tema\r\n\r\n ❯ 1. Auto\r\n   2. Oscuro ✔\r\n   3. Claro\r\n".encode() + b"".join(b" ~~ %d\r\n" % i for i in range(11)))
    check("a menu taller than the window is found too", (ti.menu(pan.lineas()) or {}).get("opciones") == ["Auto", "Oscuro ✔", "Claro"], pan.lineas())
    # 4. the wrong answer closes it: said, not claimed
    d, r = caso("respuesta mala", dialogos=[MODO])
    r = st.agente_terminal({"modo": "responder", "id": r["id"], "mensaje": "1"})
    check("it closed: she says so", not r["ok"] and "se cerró" in r["text"], r)
    # 5. a message that is itself a list is not a menu; an agent that ignores the message is not «trabajando»
    d, r = caso("mensaje con lista", mensaje="1. una cosa\n2. otra", agente="grok")
    check("a list in her own message is not a question", r["ok"] and "1. una cosa\n2. otra" in recibido(d), r)
    ti_tope = ti.arranque.__defaults__
    ti.arranque.__defaults__ = ("", 5.0, 0.0, None)
    d, r = caso("mudo", mudo=True)
    check("not confirmed: said", not r["ok"] and "no pude comprobar" in r["text"], r)
    ti.arranque.__defaults__ = ti_tope
    # 6. he is writing there: she does not mix with him
    d, r = caso("borrador", mensaje="", agente="grok")
    check("open and ready, said as such", r["ok"] and "listo" in r["text"], r)
    if not VENTANA:  # (there his keyboard is the window's)
        os.write(teclado[-1], b"estoy escribiendo")
        time.sleep(0.3)
        r2 = st.agente_terminal({"modo": "decir", "id": r["id"], "mensaje": "hola"})
        check("she does not mix with what he is writing", not r2["ok"] and "medio escribir" in r2["text"] and "hola" not in recibido(d), r2)
    # 7. his own session (she did not open it): what he wrote and what it answered, also through canal
    p = TMP / "conf/projects/-x"
    p.mkdir(parents=True)
    (p / "suya.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in (
        {"type": "user", "message": {"role": "user", "content": "que Artemis escuche mejor"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Listo, cambié el filtro."}]}},
        {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "x"}]}},
        {"type": "user", "isMeta": True, "message": {"role": "user", "content": "interno"}})))
    (TMP / "conf/sessions" / f"{os.getpid()}.json").write_text(json.dumps(
        {"pid": os.getpid(), "sessionId": "suya", "cwd": "/home/ana/Cosa", "kind": "interactive", "entrypoint": "cli", "status": "idle", "updatedAt": 1}))
    v = st.agente_terminal({"modo": "ver"})["text"]
    check("what he wrote to his Claude", "que Artemis escuche mejor" in v and "cambié el filtro" in v and "suya:" in v, v)
    check("canal leer tells it too", "que Artemis escuche mejor" in canal.t_canal({"accion": "leer"})["text"])
finally:
    for t in ti.abiertas():
        ti._pide(t["id"], "\x03")
    time.sleep(0.3)
    for p in abiertos:
        p.poll() is None and p.terminate()
    shutil.rmtree(TMP, ignore_errors=True)
print("FALLOS:", fails)
sys.exit(1 if fails else 0)
