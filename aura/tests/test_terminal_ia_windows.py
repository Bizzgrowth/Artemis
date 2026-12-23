"""Windows: an agent in a terminal he sees (ConPTY): it reaches the point of working, whatever it asks first, and is
spoken to later in the same session, without the real keyboard. A fake agent of this test (a Python console program
with start dialogs; also behind a .cmd shim, like npm's), never a real one: Claude Code, Grok or Codex are never
started and no credential is read.

By default the terminal window is replaced by a hidden console whose keyboard is a pipe of this test. With
VENTANA=1 (or --ventana) it also opens visible windows of its own: one conhost and, if installed, one Windows Terminal
window (wt -w new), each running terminal_ia.py; and a conhost window that plays «his» Claude Code session, read with
UI Automation (read only). Every process opened here is closed by PID at the end (never WindowsTerminal.exe itself).

Run alone with the project venv: .venv\\Scripts\\python.exe aura\\tests\\test_terminal_ia_windows.py [--ventana]
Skips (exit 0) on other systems.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if sys.platform != "win32":
    print("SKIP: solo Windows")
    sys.exit(0)

TMP = Path(tempfile.mkdtemp(prefix="aura-tiaw-"))
os.environ.update(AURA_DB=str(TMP / "aura.db"), AURA_TERMINALES_DIR=str(TMP / "t"), CLAUDE_CONFIG_DIR=str(TMP / "conf"),
                  AURA_CANAL_DIR=str(TMP / "canal"), PYTHONUTF8="1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import canal  # noqa: E402
import proc_win  # noqa: E402
import pty_win  # noqa: E402
import self_tools as st  # noqa: E402
import sesiones_claude as sc  # noqa: E402

sc.OTRAS_CUENTAS = False  # only the folder this test builds, never his real sessions
import terminal_ia as ti  # noqa: E402

VENTANA = os.environ.get("VENTANA") == "1" or "--ventana" in sys.argv
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("[PASS] " if ok else "[FAIL] ") + name + ("" if ok else f"  -> {extra}"), flush=True)


# A full-screen agent in a Windows console. DIALOGOS: menus before it starts, each [question, options, good one];
# FACTS: it records its session as Claude Code does. It notes what it was told in recibido.txt.
FALSO = r'''
import ctypes, json, os, sys, time
from ctypes import wintypes as WT
from pathlib import Path
k = ctypes.WinDLL("kernel32")
k.GetStdHandle.restype = WT.HANDLE
hin, hout = k.GetStdHandle(-10 & 0xFFFFFFFF), k.GetStdHandle(-11 & 0xFFFFFFFF)
k.SetConsoleMode(WT.HANDLE(hin), 0x200)  # raw VT keys: no line, no echo, Ctrl+C is a key
k.SetConsoleMode(WT.HANDLE(hout), 0x1 | 0x4 | 0x8)
k.SetConsoleOutputCP(65001); k.SetConsoleCP(65001)
a = [x for x in sys.argv[1:] if not x.startswith("-")]
cfg = json.loads(Path(os.environ.get("FALSO_CFG") or Path(__file__).with_name("cfg.json")).read_text(encoding="utf-8"))
def W(s):
    b = s.encode("utf-8"); n = WT.DWORD()
    k.WriteFile(WT.HANDLE(hout), b, len(b), ctypes.byref(n), None)
pend = ""
def leer(espera):
    global pend
    if espera is not None and k.WaitForSingleObject(WT.HANDLE(hin), int(espera * 1000)) != 0:
        return False
    buf = ctypes.create_unicode_buffer(512); n = WT.DWORD()
    k.ReadConsoleW(WT.HANDLE(hin), buf, 512, ctypes.byref(n), None)
    pend += buf[:n.value]
    return True
SEQ = ("\x1b[200~", "\x1b[201~", "\x1b[A", "\x1b[B", "\x1bOA", "\x1bOB")
def tecla():
    global pend
    while not pend:
        leer(None)
    if pend[0] == "\x1b":
        while any(s.startswith(pend) and s != pend for s in SEQ) and leer(0.08):
            pass
        for s in SEQ:
            if pend.startswith(s):
                pend = pend[len(s):]
                return s
    c, pend = pend[0], pend[1:]
    return c
def facts(st):
    if cfg.get("facts"):
        d = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "sessions"; d.mkdir(parents=True, exist_ok=True)
        (d / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": "ses-1", "cwd": os.getcwd(),
            "kind": "interactive", "entrypoint": "cli", "status": st, "promptedAt": time.time() * 1000,
            "updatedAt": time.time() * 1000}), encoding="utf-8")
if cfg.get("pegado", True):
    W("\x1b[?2004h")
W("\x1b[?25l")
for preg, ops, buena in cfg["dialogos"]:
    i, quieto = 0, cfg.get("sin_flechas")
    W("\x1b[2J\x1b[H" + "─" * 40 + "\r\n " + preg.replace("\n", "\r\n ") + "\r\n\r\n")
    n = len(ops)
    def pinta():
        for j, o in enumerate(ops):
            num = f"{j+1}. " if cfg.get("num", True) else ""
            if cfg.get("inverso"): W("   " + ("\x1b[7m" + num + o + "\x1b[27m" if j == i else num + o) + "\x1b[K\r\n")
            else: W(" " + ("\x1b[36m❯\x1b[39m\x1b[1C" if j == i else "  ") + num + o.replace(" ", "\x1b[1C") + "\x1b[K\r\n")
        W("\r\n Enter to confirm · Esc to cancel")
    pinta()
    while True:
        t = tecla()
        if t == "\r": break
        j = i
        if t in ("\x1b[B", "\x1bOB") and not quieto: i = min(n - 1, i + 1)
        if t in ("\x1b[A", "\x1bOA") and not quieto: i = max(0, i - 1)
        if t.isdigit() and 0 < int(t) <= n: i = int(t) - 1
        if i != j: W(f"\r\x1b[{n+1}A"); pinta()
    if i != buena: W("\x1b[?2004l\r\nadios\r\n"); sys.exit(1)
W("\x1b[2J\x1b[H")
def trabaja(m):
    with open("recibido.txt", "a", encoding="utf-8") as f: f.write(m + "\n--\n")
    facts("busy")
    W("\r\n❯ " + m.replace("\n", "\r\n  ") + "\r\n")
    for j in range(cfg.get("pasos", 30)): W(f"\r✳ Pensando… {j}s\x1b[K"); time.sleep(0.12)
    facts("idle"); W("\r\x1b[Khecho\r\n")
if a and not cfg.get("mudo"): trabaja(a[-1])
facts("idle")
W("─" * 40 + "\r\n❯ ")
buf, pega = "", False
while True:
    t = tecla()
    if t == "\x1b[200~": pega = True; continue
    if t == "\x1b[201~": pega = False; continue
    if t == "\x03": break
    if t == "\r" and not pega: trabaja(buf); buf = ""; W("❯ "); continue
    if t == "\r": t = "\n"
    buf += t; W(t.replace("\n", "\r\n  "))
W("\x1b[?2004l\x1b[?25h")
'''
(TMP / "falso.py").write_text(FALSO, encoding="utf-8")
PY = sys.executable
(TMP / "grok.cmd").write_text(f'@"{PY}" "{TMP / "falso.py"}" %*\r\n', encoding="ascii")
# By absolute path, and nothing else is ever opened. claude: a console program (python.exe), like claude.exe;
# grok: a .cmd shim, like npm's (cmd.exe in between).
st.SETTINGS["agent_cmds"] = {"claude": {"nueva": f'"{PY}" "{TMP / "falso.py"}" --opcion'},
                             "grok": {"nueva": f'"{TMP / "grok.cmd"}" --opcion'}}
os.environ["FALSO_CFG"] = str(TMP / "cfg.json")
abiertos, teclado, runners = [], [], []  # our processes, his keyboard in each, terminal_ia.py of each terminal


def oculta(cwd, cmd, tab):
    """The terminal window's place: a hidden console whose keyboard is a pipe of this test."""
    assert isinstance(cmd, list) and cmd[1].endswith("terminal_ia.py"), cmd  # never a real agent
    orden = (Path(os.environ["AURA_TERMINALES_DIR"]) / f"{cmd[3]}.orden").read_text(encoding="utf-8")
    assert str(TMP) in orden, orden
    return cmd


real_cmd, st._terminal_cmd = st._terminal_cmd, oculta
_popen = subprocess.Popen


def popen(*a, **k):
    if VENTANA_AHORA:
        p = _popen(*a, **k)
    else:
        e, s = os.pipe()
        p = _popen(*a, **{**k, "stdin": e, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                          "creationflags": proc_win.CREATE_NO_WINDOW})
        os.close(e)
        teclado.append(s)
    abiertos.append(p)
    return p


VENTANA_AHORA = False
st.subprocess.Popen = popen
CONF = ["¿Confías en esta carpeta?\nTe da igual lo que diga", ["Yes, I trust this folder", "No, exit"], 0]
MODO = ["WARNING: modo sin permisos", ["No, exit", "Yes, I accept"], 1]


def caso(nombre, agente="claude", mensaje="arregla el teclado y di qué era", **cfg):
    d = TMP / f"c{len(os.listdir(TMP))}"
    d.mkdir()
    (TMP / "cfg.json").write_text(json.dumps({"dialogos": [], **cfg}), encoding="utf-8")
    t0 = time.time()
    r = st.agente_terminal({"agente": agente, "carpeta": str(d), "mensaje": mensaje})
    print(f"    [{nombre}, {time.time() - t0:.1f} s] {r['text'][:260]}", flush=True)
    e = ti._pide(r.get("id") or "")
    if e:
        runners.append(e["runner"])
    return d, r


def recibido(d):
    f = d / "recibido.txt"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def cerrar(tid, s=8):
    end = time.time() + s
    while time.time() < end and ti._pide(tid):
        ti._pide(tid, "\x03")
        time.sleep(0.3)
    return ti._pide(tid) is None


def mata_arbol(pid):
    for p in reversed(pty_win.descendientes(pid)):
        h = proc_win._open(p, proc_win.PROCESS_TERMINATE)
        if h:
            proc_win.k32.TerminateProcess(h, 1)
            proc_win.k32.CloseHandle(h)


try:
    # 0. pieces: the command line for a .cmd shim keeps the message on one line, without a quote of its own
    ln = pty_win.linea([str(TMP / "grok.cmd"), "--opcion", 'di "hola"\ny 50%'])
    check("a .cmd shim runs in cmd.exe, message on one line", "/d /s /c" in ln and "\n" not in ln and '\\"' not in ln, ln)
    check("his keys from Windows Terminal (win32-input) are text", ti._escritas(
        b"\x1b[65;30;97;1;0;1_\x1b[65;30;97;0;0;1_\x1b[13;28;13;1;0;1_\x1b[A\x1b[I") == "a\r")

    # 1. two dialogs, the second with «no» first: each is told and answered, and it ends up working
    for facts in (True, False):
        d, r = caso("dos preguntas", facts=facts, dialogos=[CONF, MODO])
        check("the question is found, not «listo»", "aún no empezó" in r["text"] and r.get("opciones") == CONF[1] and "Confías" in r["text"], r)
        check("nothing was sent yet", recibido(d) == "")
        r = st.agente_terminal({"modo": "responder", "id": r.get("id"), "mensaje": "1"})
        check("the next question is told too", r.get("opciones") == MODO[1], r)
        r = st.agente_terminal({"modo": "responder", "mensaje": "2"})
        check(f"at work, and it has the message (facts={facts})", r["ok"] and "trabajando" in r["text"] and "teclado" in recibido(d), (r, recibido(d)))
        tid = r.get("id")
        # 2. the same session later
        end = time.time() + 8
        while time.time() < end and "hecho" not in "".join((ti._pide(tid) or {}).get("filas") or []):
            time.sleep(0.1)
        r = st.agente_terminal({"modo": "decir", "mensaje": "ahora lo otro:\n- la ñ\n- el ratón"})
        print("   ", r["text"][:200])
        check("«ahora lo otro» goes to that session, whole", r["ok"] and r.get("id") == tid and "- la ñ\n- el ratón" in recibido(d), (r, recibido(d)))
        v = st.agente_terminal({"modo": "ver"})
        check("she sees it among the open ones", tid in v["text"] and str(d) in v["text"], v)
        check("closed: no longer open", cerrar(tid) and tid not in st.agente_terminal({"modo": "ver"})["text"])

    # 3. other shapes of menu: reverse video without numbers (behind a .cmd shim); one the arrows do not move
    d, r = caso("vídeo inverso", agente="grok", dialogos=[["Elige", ["Salir", "Seguir aquí"], 1]], inverso=True, num=False)
    check("reverse video is a pointer too", r.get("opciones") == ["Salir", "Seguir aquí"], r)
    r = st.agente_terminal({"modo": "responder", "id": r.get("id"), "mensaje": "seguir"})
    check("answered by its words (agent behind cmd.exe)", r["ok"] and "teclado" in recibido(d), r)
    d, r = caso("sin flechas", dialogos=[MODO], sin_flechas=True)
    r = st.agente_terminal({"modo": "responder", "id": r.get("id"), "mensaje": "2"})
    check("arrows ignored: the number is used", r["ok"] and "teclado" in recibido(d), r)
    # 4. the wrong answer closes it: said, not claimed
    d, r = caso("respuesta mala", dialogos=[MODO])
    r = st.agente_terminal({"modo": "responder", "id": r.get("id"), "mensaje": "1"})
    check("it closed: she says so", not r["ok"] and "se cerró" in r["text"], r)
    # 5. a message that is itself a list is not a menu; an agent that ignores the message is not «trabajando»
    d, r = caso("mensaje con lista", mensaje="1. una cosa\n2. otra", agente="claude")
    check("a list in her own message is not a question", r["ok"] and "1. una cosa\n2. otra" in recibido(d), r)
    d, r = caso("lista por un .cmd", mensaje="1. una cosa\n2. otra", agente="grok")
    check("through a .cmd shim the list arrives on one line", r["ok"] and "1. una cosa 2. otra" in recibido(d), r)
    ti_tope = ti.arranque.__defaults__
    ti.arranque.__defaults__ = ("", 5.0, 0.0, None)
    d, r = caso("mudo", mudo=True)
    check("not confirmed: said", not r["ok"] and "no pude comprobar" in r["text"], r)
    ti.arranque.__defaults__ = ti_tope
    # 6. he is writing there: she does not mix with him
    d, r = caso("borrador", mensaje="", agente="grok")
    check("open and ready, said as such", r["ok"] and "listo" in r["text"], r)
    os.write(teclado[-1], "estoy escribiendo ñ".encode())
    time.sleep(0.4)
    r2 = st.agente_terminal({"modo": "decir", "id": r.get("id"), "mensaje": "hola"})
    check("she does not mix with what he is writing", not r2["ok"] and "medio escribir" in r2["text"] and "hola" not in recibido(d), r2)
    os.write(teclado[-1], b"\r")
    time.sleep(0.3)
    check("his keys reached the agent (pipe keyboard)", "estoy escribiendo ñ" in recibido(d), recibido(d))
    # a stranger without the key gets nothing
    m = json.loads(ti._marca(r["id"]).read_text(encoding="utf-8"))
    import socket
    with socket.create_connection(("127.0.0.1", m["puerto"]), timeout=3) as s:
        s.settimeout(3)
        s.sendall(b'{"clave": "x", "teclas": "intruso\\r"}\n')
        check("without the key: no answer, nothing typed", s.makefile("rb").readline() == b"" and "intruso" not in recibido(d))
    # his window closed (its program ends): the agent in it ends too, and the terminal is no longer listed
    e = ti._pide(r["id"])
    h_runner = proc_win._open(e["runner"], proc_win.PROCESS_TERMINATE)
    proc_win.k32.TerminateProcess(h_runner, 1)
    proc_win.k32.CloseHandle(h_runner)
    end = time.time() + 8
    while time.time() < end and proc_win.alive(e["pid"]):
        time.sleep(0.2)
    check("window gone: the agent in it ends too", not proc_win.alive(e["pid"]), e["pid"])
    check("window gone: not among the open ones", r["id"] not in [t["id"] for t in ti.abiertas()])
    # 7. his own session (she did not open it): what he wrote and what it answered, also through canal
    p = TMP / "conf/projects/-x"
    p.mkdir(parents=True)
    (p / "suya.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in (
        {"type": "user", "message": {"role": "user", "content": "que Artemis escuche mejor"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Listo, cambié el filtro."}]}},
        {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "x"}]}},
        {"type": "user", "isMeta": True, "message": {"role": "user", "content": "interno"}})), encoding="utf-8")
    ses = TMP / "conf/sessions"
    ses.mkdir(parents=True, exist_ok=True)
    (ses / f"{os.getpid()}.json").write_text(json.dumps(
        {"pid": os.getpid(), "sessionId": "suya", "cwd": "C:\\Users\\ana\\Cosa", "kind": "interactive", "entrypoint": "cli",
         "status": "idle", "updatedAt": 1, "procStart": str(proc_win.start_time(os.getpid()))}), encoding="utf-8")
    v = st.agente_terminal({"modo": "ver"})["text"]
    check("what he wrote to his Claude", "que Artemis escuche mejor" in v and "cambié el filtro" in v and "suya:" in v, v)
    check("canal leer tells it too", "que Artemis escuche mejor" in canal.t_canal({"accion": "leer"})["text"])
    # a session file whose pid is another program now (other start time) is not open, and nothing is signalled
    (ses / f"{os.getpid()}.json").write_text(json.dumps(
        {"pid": os.getpid(), "sessionId": "suya", "cwd": "C:\\x", "kind": "interactive", "procStart": "123"}), encoding="utf-8")
    check("a reused pid is not his session", sc.vivas() == [], sc.vivas())
    (ses / f"{os.getpid()}.json").unlink()

    # 8. visible windows of its own
    if VENTANA:
        VENTANA_AHORA = True
        import desktop_windows as dw  # noqa: E402  (UI Automation, read only)
        st._terminal_cmd = lambda cwd, cmd, tab: ["conhost.exe", *oculta(cwd, cmd, tab)]
        d, r = caso("ventana conhost", dialogos=[CONF])
        r = st.agente_terminal({"modo": "responder", "id": r.get("id"), "mensaje": "1"})
        check("conhost window: answered, at work", r["ok"] and "teclado" in recibido(d), r)
        check("conhost window: closed by itself", cerrar(r.get("id") or ""))
        if shutil.which("wt.exe"):
            st._terminal_cmd = lambda cwd, cmd, tab: real_cmd(cwd, oculta(cwd, cmd, tab), tab)[:1] + ["-w", "new"] + \
                real_cmd(cwd, cmd, tab)[1:]
            d, r = caso("ventana Windows Terminal", dialogos=[CONF], mensaje="hola; con punto y coma")
            r = st.agente_terminal({"modo": "responder", "id": r.get("id"), "mensaje": "1"})
            check("Windows Terminal: answered, at work, «;» intact", r["ok"] and "hola; con punto y coma" in recibido(d), r)
            r = st.agente_terminal({"modo": "decir", "id": r.get("id"), "mensaje": "segunda cosa"})
            check("Windows Terminal: spoken to again", r["ok"] and "segunda cosa" in recibido(d), (r, recibido(d)))
            check("Windows Terminal: closed", cerrar(r.get("id") or ""))
        # «his» Claude Code session in a terminal window of his (conhost, Windows Terminal): its screen is read through
        # UI Automation, nothing is typed. The program in it ends by itself (exit 0: Windows Terminal closes the window).
        (TMP / "suya.py").write_text(
            "import ctypes, os, sys, time\n"
            "open(sys.argv[2], 'w').write(str(os.getpid()))\n"
            "ctypes.windll.kernel32.SetConsoleTitleW(sys.argv[1])\n"
            "print('Do you want to proceed?'); print(' > 1. Yes'); print('   2. No')\n"
            "end = time.time() + 60\n"
            "while time.time() < end and not os.path.exists(sys.argv[3]): time.sleep(0.2)\n", encoding="utf-8")
        for como in ("conhost", "wt") if shutil.which("wt.exe") else ("conhost",):
            titulo, fpid, ffin = f"✳ Prueba de Artemis {como} {os.getpid()}", TMP / f"pid-{como}", TMP / f"fin-{como}"
            argv = [PY, str(TMP / "suya.py"), titulo, str(fpid), str(ffin)]
            abiertos.append(_popen(["conhost.exe", *argv] if como == "conhost" else ["wt.exe", "-w", "new", "-d", str(TMP), *argv],
                                   cwd=str(TMP)))
            end = time.time() + 10
            while time.time() < end and not (fpid.exists() and fpid.read_text()):
                time.sleep(0.2)
            hijo = int(fpid.read_text())
            runners.append(hijo)
            time.sleep(1.0)
            (ses / f"{hijo}.json").write_text(json.dumps(
                {"pid": hijo, "sessionId": "suya", "cwd": str(TMP), "kind": "interactive", "entrypoint": "cli",
                 "status": "waiting", "name": titulo[2:], "updatedAt": 2, "procStart": str(proc_win.start_time(hijo))}),
                encoding="utf-8")
            v = st.agente_terminal({"modo": "ver"})["text"]
            check(f"his terminal ({como}): what its window shows, read with UI Automation",
                  "Do you want to proceed?" in v and "suya:" in v and "En su ventana" in v, v)
            print("   ", dw.wdesc(next(w for w in dw.st.windows() if (w.get_name() or "") == titulo))[:160])
            ffin.write_text("1")
            end = time.time() + 8
            while time.time() < end and proc_win.alive(hijo):
                time.sleep(0.2)
            check(f"his terminal ({como}): its program ended by itself", not proc_win.alive(hijo))
            (ses / f"{hijo}.json").unlink()
finally:
    for t in ti.abiertas():
        ti._pide(t["id"], "\x03")
    time.sleep(0.5)
    for pid in runners:  # the shell left in a visible window after the agent, then the window's own program
        for p in pty_win.descendientes(pid)[1:]:
            mata_arbol(p)
    time.sleep(0.5)
    for pid in runners:
        if proc_win.alive(pid):
            mata_arbol(pid)
    for p in abiertos:
        if p.poll() is None:
            mata_arbol(p.pid)
    for f in teclado:
        try:
            os.close(f)
        except OSError:
            pass
    time.sleep(0.3)
    vivos = [pid for pid in runners + [p.pid for p in abiertos] if proc_win.alive(pid)]
    check("every process opened here is closed", not vivos, vivos)
    shutil.rmtree(TMP, ignore_errors=True)
print("FALLOS:", fails)
sys.exit(1 if fails else 0)
