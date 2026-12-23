"""Background commands run as routines (REQUISITOS, Plan «super asistente» item 4): a `comando` that goes on in the
background after fondo_s survives an Artemis restart, like a routine, and «para» still stops it.

The engine runs the command as a job of the REAL routines reactor (rutinas.py, kind «fondo»; on Windows under
rutinas_worker.py exec) from the start, so nothing is restarted or run twice at the hand-off. Checked with real
processes (a sleep, then a word), a fake LLM, and a restart simulated as the app does it (rutinas.shutdown() leaves
the jobs running; a new engine and a new reactor re-attach them):
  1. a short command answers like comando ((código 0) + output) and leaves nothing behind;
  2. a long one: the task answers at fondo_s, «¿cómo vas?» lists it, one «fondo» notice when it ends, and no routine
     card, routine notice or «rutina:» row (it is the engine's command, not a routine the user made);
  3. «para» (cancel_fondo) stops it: its whole process tree, the notice says cancelled;
  4. restart while it runs: the new engine has it again (store row, status), and «para» still stops it;
  5. it ends while Artemis is closed: after the restart the notice arrives once, with its output.
Windows: only commands with a time limit past the default go this way (a job starts a cold PowerShell, ~2.5 s), so
the commands here ask for timeout=120. AURA_DB and AURA_RUTINAS_DIR are temp folders. No network, no paid API.

Run: python aura/tests/test_comando_rutina.py   (Windows: .venv\\Scripts\\python.exe; Linux: /usr/bin/python3)
"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_engine_latency as L  # noqa: E402  (sets AURA_DB to a temp file before anything imports store)

TMP = tempfile.mkdtemp(prefix="aura-cmdrut-")
os.environ["AURA_RUTINAS_DIR"] = TMP

import test_orquesta as O  # noqa: E402
import desktop  # noqa: E402
import engine  # noqa: E402
import rutinas  # noqa: E402
import store  # noqa: E402

check = L.check
WIN = sys.platform == "win32"
FONDO_S = 6.0 if WIN else 0.8  # Windows: a job's PowerShell alone takes ~2.5 s to start
EXTRA = {"timeout": 120} if WIN else {}
CORTO = ("Write-Output hola; Write-Output '    sangría'; Write-Output ('x' * 400)" if WIN
         else "echo hola; printf '    sangría\\n'; printf 'x%.0s' $(seq 400); echo")
NOTICES: list = []  # what the routines reactor told the app (notifier) or its UI (listener)


def sleep_echo(secs: float, word: str) -> str:
    if WIN:
        return f"Start-Sleep -Milliseconds {int(secs * 1000)}; Write-Output {word}"
    return f"sleep {secs}; echo {word}"


def reactor() -> None:
    rutinas.init(notifier=lambda rid, kind, text, data: NOTICES.append(("notify", rid, kind, text)),
                 listener=lambda rid, kind, text, data: NOTICES.append(("listen", rid, kind, text)),
                 permit=lambda cat, summary, task: True)


def run(eng, text: str, timeout: float = 30.0):
    t0 = time.monotonic()
    t = eng.submit(text, "parallel", "voice")
    O.wait_all([t], timeout)
    return t, time.monotonic() - t0


def tool_text(t) -> str:
    return "\n".join(str(m.get("content") or "") for m in (t.messages or []) if m.get("role") == "tool")


def fondo_notes(events, rid: str | None = None) -> list[dict]:
    return [d for _t, _i, k, d in events if k == "fondo" and (rid is None or d.get("id") == rid)]


def wait_for(pred, secs: float) -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        if pred():
            return True
        time.sleep(0.05)
    return bool(pred())


def detached_id(eng) -> str:
    ids = [k for k, j in eng.fondo.items() if j.get("rutina") and j.get("state") == "running"]
    return ids[-1] if ids else ""


def test_short_and_long():
    eng, _llm, events = O.new_engine({
        "corto": [{"calls": [("comando", {"comando": CORTO, **EXTRA})]}, {"content": "Dice hola."}],
        "compila": [{"calls": [("comando", {"comando": sleep_echo(FONDO_S + 1.5, "compilado"), **EXTRA})]},
                    {"content": "Sigue de fondo; te aviso."}],
        "para eso": [{"calls": [("comando", {"comando": sleep_echo(90, "nunca"), **EXTRA})]},
                     {"content": "Sigue de fondo."}],
    }, settings={"fondo_s": FONDO_S})
    t, took = run(eng, "corto")
    out = tool_text(t)
    print(f"  corto: {took:.2f} s")
    check("short command: comando's result ((código 0) and its output)", "(código 0)" in out and "hola" in out, out)
    check("…the whole output as comando gave it (indentation, a line of 400 characters)",
          "\n    sangría" in out and "x" * 400 in out, out[:300])
    check("short command: nothing in the background", not eng.fondo, str(eng.fondo))
    check("short command: it ran as a routine of kind fondo", any(r.get("kind") == "fondo" and r.get("state") == "done"
                                                                   for r in rutinas.get().all()))

    t, took = run(eng, "compila")
    rid = detached_id(eng)
    print(f"  compila: la tarea respondió en {took:.2f} s (fondo_s {FONDO_S}); rutina {rid}")
    check("long command: the task answers at fondo_s", t.state == "done" and took < FONDO_S + 1.5, f"{t.state} {took:.2f}")
    check("long command: background job with the routine's id", rid.startswith("c") and rid in tool_text(t), tool_text(t))
    check("long command: the routines reactor runs it", (rutinas.status(rid) or {}).get("state") == "running")
    check("status lists it", "compilado" in eng.status_text() or "Start-Sleep" in eng.status_text()
          or "sleep" in eng.status_text(), eng.status_text())
    live = {r["task"] for r in store.live()}
    check("store: a «fondo:» row, no «rutina:» row", f"fondo:{rid}" in live and f"rutina:{rid}" not in live, str(live))
    check("one notice when it ends, with its output", wait_for(lambda: fondo_notes(events, rid), 15)
          and fondo_notes(events, rid)[0]["state"] == "done" and "compilado" in fondo_notes(events, rid)[0]["result"],
          str(fondo_notes(events, rid)))
    time.sleep(0.3)
    check("exactly one notice", len(fondo_notes(events, rid)) == 1, str(fondo_notes(events, rid)))
    store.flush(2)
    check("the store has it ended", f"fondo:{rid}" not in {r["task"] for r in store.live()})

    t, _took = run(eng, "para eso")
    rid = detached_id(eng)
    pid = (rutinas.status(rid) or {}).get("pid")
    tc = time.monotonic()
    stopped = eng.cancel_fondo()
    ok = wait_for(lambda: (rutinas.status(rid) or {}).get("state") == "cancelled", 10)
    print(f"  «para»: rutina parada en {time.monotonic() - tc:.2f} s")
    check("«para» stops it (cancel_fondo -> the routine)", stopped == [rid] and ok, f"{stopped} {rutinas.status(rid)}")
    check("…and its notice says cancelled", wait_for(lambda: fondo_notes(events, rid), 5)
          and fondo_notes(events, rid)[0]["state"] == "cancelled", str(fondo_notes(events, rid)))
    check("…and its process is gone", pid and not rutinas._alive(pid, None) or wait_for(
        lambda: not rutinas._alive(pid, None), 5))
    mine = [n for n in NOTICES if str(n[1]).startswith("c")]
    check("no routine notice nor routine card for the engine's commands", not mine, str(mine))


def test_restart():
    eng, _llm, _events = O.new_engine({
        "larga": [{"calls": [("comando", {"comando": sleep_echo(90, "nunca"), **EXTRA})]}, {"content": "Sigue."}],
        "media": [{"calls": [("comando", {"comando": sleep_echo(FONDO_S + 2.0, "terminado"), **EXTRA})]},
                  {"content": "Sigue."}],
    }, settings={"fondo_s": FONDO_S})
    run(eng, "larga")
    rid_larga = detached_id(eng)
    run(eng, "media")
    rid_media = detached_id(eng)
    check("two commands in the background before the restart", rid_larga and rid_media and rid_larga != rid_media,
          str(list(eng.fondo)))
    # the restart: the reactor stops watching (jobs keep running), a new engine and a new reactor
    rutinas.shutdown()
    t_down = time.monotonic()
    eng2, _llm2, events2 = O.new_engine({}, settings={"fondo_s": FONDO_S})  # the hook is set before the reactor
    reactor()
    ok = wait_for(lambda: rid_larga in eng2.fondo, 5)
    print(f"  reinicio: retomado en {time.monotonic() - t_down:.2f} s")
    check("after the restart the new engine has the running command again", ok, str(list(eng2.fondo)))
    check("…in the store (live row) and in the status", f"fondo:{rid_larga}" in {r["task"] for r in store.live()}
          and eng2.fondo[rid_larga]["text"][:25] in eng2.status_text(), eng2.status_text())
    check("…and the command that ends after the restart gives its notice", wait_for(
        lambda: fondo_notes(events2, rid_media), FONDO_S + 10) and fondo_notes(events2, rid_media)[0]["state"] == "done"
        and "terminado" in fondo_notes(events2, rid_media)[0]["result"], str(fondo_notes(events2, rid_media)))
    stopped = eng2.cancel_fondo()
    check("«para» after the restart still stops it", rid_larga in stopped and wait_for(
        lambda: (rutinas.status(rid_larga) or {}).get("state") == "cancelled", 10), f"{stopped}")
    check("…with its notice", wait_for(lambda: fondo_notes(events2, rid_larga), 5)
          and fondo_notes(events2, rid_larga)[0]["state"] == "cancelled", str(fondo_notes(events2, rid_larga)))


def test_ended_while_closed():
    eng, _llm, _events = O.new_engine({
        "breve": [{"calls": [("comando", {"comando": sleep_echo(FONDO_S + 1.0, "listo"), **EXTRA})]},
                  {"content": "Sigue."}],
    }, settings={"fondo_s": FONDO_S})
    run(eng, "breve")
    rid = detached_id(eng)
    rutinas.shutdown()  # Artemis closed...
    time.sleep(3.0 if WIN else 1.6)  # ...while the command ends
    reactor()  # the reactor first, the engine later: the event waits for its hook
    eng3, _llm3, events3 = O.new_engine({}, settings={"fondo_s": FONDO_S})
    ok = wait_for(lambda: fondo_notes(events3, rid), 5)
    notes = fondo_notes(events3, rid)
    check("a command that ended while Artemis was closed: its notice after the restart, once, with its output",
          ok and len(notes) == 1 and notes[0]["state"] == "done" and "listo" in notes[0]["result"], str(notes))


def test_sudo_and_env():
    """Linux: the user's comando run as a routine asks sudo's password with the system's dialog (sudo -A; a fake
    zenity and a fake sudo first in PATH, no real prompt), never sees Artemis's keys; the routines the model
    schedules (rutina iniciar) still refuse sudo."""
    os.environ["AURA_PRUEBA_API_KEY"] = "secreto-de-prueba"
    env = rutinas.get()._env({})
    check("a routine's environment: no keys, nothing asks (every system)", "AURA_PRUEBA_API_KEY" not in env
          and env.get("GIT_TERMINAL_PROMPT") == "0" and env.get("GCM_INTERACTIVE") == "never"
          and "SUDO_ASKPASS" not in env, sorted(k for k in env if "PROMPT" in k or "GCM" in k))
    os.environ.pop("AURA_PRUEBA_API_KEY", None)
    if WIN:
        return
    import desktop_comun
    fake = Path(tempfile.mkdtemp(prefix="aura-test-sudo-"))
    (fake / "bin").mkdir()
    (fake / "bin" / "zenity").write_text("#!/bin/sh\necho clave-de-prueba\n")
    (fake / "bin" / "sudo").write_text(
        '#!/bin/sh\n[ "$1" = "-A" ] || { echo "sudo sin -A: $*"; exit 1; }\nshift\n'
        'pw=$("$SUDO_ASKPASS" "[sudo] contraseña") || exit 1\n'
        '[ "$pw" = clave-de-prueba ] && echo "sudo-ok $*" || { echo "sudo: mala clave"; exit 1; }\n')
    for f in ("zenity", "sudo"):
        (fake / "bin" / f).chmod(0o755)
    old_path, old_ap = os.environ["PATH"], desktop_comun.ASKPASS
    os.environ["PATH"] = f"{fake / 'bin'}:{old_path}"
    os.environ["AURA_PRUEBA_API_KEY"] = "secreto-de-prueba"
    desktop_comun.ASKPASS = fake / "askpass.sh"
    try:
        eng, _llm, _events = O.new_engine({
            "con sudo": [{"calls": [("comando", {"comando": "sudo echo hola-root; env | grep -c secreto-de-prueba "
                                                             "|| true"})]}, {"content": "Hecho."}],
        }, settings={"fondo_s": 10.0})
        asked = []
        eng.confirm = lambda summary, reply, tid, info: (asked.append(info.get("cat")), reply(True))  # sudo asks
        t, _took = run(eng, "con sudo")
        out = tool_text(t)
        print(f"  sudo: aprobación pedida como {asked}")
        check("comando as a routine: sudo asks with the system's dialog (sudo -A, SUDO_ASKPASS)",
              "sudo-ok echo hola-root" in out, out)
        check("…and the command does not see Artemis's keys", out.rstrip().endswith("\n0"), out[-80:])
        check("…it did run as a routine", any(r.get("kind") == "fondo" and "sudo -A" in str(r.get("cmd"))
                                               for r in rutinas.get().all()))
        r = rutinas.t_rutina({"accion": "iniciar", "comando": "sudo apt update"})
        check("routines the model schedules still refuse sudo", not r["ok"] and "sudo" in r["text"], r["text"])
    finally:
        os.environ["PATH"] = old_path
        os.environ.pop("AURA_PRUEBA_API_KEY", None)
        desktop_comun.ASKPASS = old_ap
        shutil.rmtree(fake, ignore_errors=True)


def main() -> int:
    L.setup_module_fakes()
    engine.rutinas = rutinas  # the real routines reactor (setup_module_fakes took it away)
    desktop.run = O.fake_run  # nothing here may reach a real desktop tool
    desktop.snapshot = lambda: "Ventanas abiertas: ninguna"
    reactor()
    try:
        for name, fn in (("test_short_and_long", test_short_and_long), ("test_restart", test_restart),
                         ("test_ended_while_closed", test_ended_while_closed),
                         ("test_sudo_and_env", test_sudo_and_env)):
            print(f"-- {name}", flush=True)
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} raised {type(exc).__name__}: {exc}", False)
    finally:
        try:
            rutinas.get().cancel("todas")
            time.sleep(1.0)
        except Exception:  # noqa: BLE001
            pass
        rutinas.shutdown()
        shutil.rmtree(TMP, ignore_errors=True)
    print("FAILS:", L.FAILS)
    return 1 if L.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
