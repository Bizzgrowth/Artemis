"""A message for another AI: one permission at most, never his order copied word for word, and it goes to the terminal he
opened when none of hers is open. No model, no windows, nothing typed."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE)]
os.environ["AURA_TERMINALES_DIR"] = tempfile.mkdtemp(prefix="aura-rec-")
import canal  # noqa: E402
import desktop  # noqa: E402
import self_tools  # noqa: E402
import tasks  # noqa: E402

fails = 0


def check(what, got, want=True):
    global fails
    ok = got == want
    fails += not ok
    print("ok  " if ok else "FAIL", what, "" if ok else f"-> {got!r}")


DICHO = "escríbele a Nora en la terminal claude, que mueva las tareas de Nora, Teo y Almacén a en curso"
check("his words as they are", canal.copia_literal("que mueva las tareas de Nora, Teo y almacen a en curso", DICHO))
check("the whole order", canal.copia_literal(DICHO, DICHO))
check("in her words", canal.copia_literal("Mueve a «En curso» las tareas de Nora, Teo y Almacén.", DICHO), False)
check("English too", canal.copia_literal("to run the tests again", "tell Claude to run the tests again"))
check("something short he dictated", canal.copia_literal("hola, ¿sigues ahí?", "escribe en la terminal: hola, ¿sigues ahí?"), False)

CLAUDE, SHELL = "✳ Rediseño del tablero", "ana@pc: ~/proyecto"
for t, si in ((CLAUDE, True), ("⠐ Rediseño del tablero", True), ("Claude Code", True), ("grok", True), (SHELL, False), ("", False)):
    check(f"an AI's terminal: {t!r}", canal.es_agente(t), si)


def cat(name, titulo="", **a):
    return tasks.classify(name, a, titulo)


check("a message is not a command", cat("terminal_escribir", CLAUDE, texto="Mueve las tareas a «En curso»."), "escribir")
check("in a shell it is", cat("terminal_escribir", SHELL, texto="make todo"), "comando")
check("«!» runs in the shell", cat("terminal_escribir", CLAUDE, texto="! make todo"), "comando")
check("a risky command inside still asks as that", cat("terminal_escribir", CLAUDE, texto="sudo rm -rf /srv") != "escribir")
check("reading his terminals asks nothing", cat("agente_terminal", modo="ver"), "lectura")
check("one more message to an open one", cat("agente_terminal", modo="decir", mensaje="Sigue con lo otro."), "escribir")
check("answering its permission question is not that", cat("agente_terminal", modo="responder", mensaje="1"), "agente")
check("opening one is launching it", cat("agente_terminal", modo="nueva", agente="claude"), "agente")
check("normal mode does not ask for a message", tasks.needs_confirm("terminal_escribir", {"texto": "Mueve las tareas."}, "normal", label=CLAUDE), None)
check("«Siempre» covers any message", tasks.rule_key("terminal_escribir", {"texto": "Hola"}, "escribir", CLAUDE), "escribir|terminal_escribir|ia")

escrito = []
desktop.terminal_escribir = lambda a: escrito.append(a) or {"text": "Escribí.", "ok": True}
desktop.terminales = lambda: [(0x10, SHELL), (0x20, CLAUDE)]
r = self_tools.agente_terminal({"modo": "decir", "mensaje": "Mueve las tareas.\nTodas.", "_dicho": DICHO})
check("to the one he opened, in one call", (r["ok"], [(e["xid"], e["texto"]) for e in escrito]), (True, [("0x20", "Mueve las tareas. Todas.")]))
desktop.terminales = lambda: [(0x20, CLAUDE), (0x30, "✳ Otro proyecto")]
r = self_tools.agente_terminal({"modo": "decir", "mensaje": "Sigue."})
check("two: she is told which, nothing typed", (r["ok"], "0x30" in r["text"], len(escrito)), (False, True, 1))
desktop.terminales = lambda: [(0x10, SHELL)]
r = self_tools.agente_terminal({"modo": "decir", "mensaje": "Sigue."})
check("never into a plain shell", (r["ok"], len(escrito)), (False, 1))
check("typing in his takes the keyboard", desktop.tool_class("agente_terminal", {"modo": "decir"}), "hands")
check("naming the AI is naming its terminal", canal.destino_terminal("Haz que valga en cualquier página", "dile a Claude que valga en cualquier página", CLAUDE), "teclear")
print("FAILS:", fails)
sys.exit(bool(fails))
