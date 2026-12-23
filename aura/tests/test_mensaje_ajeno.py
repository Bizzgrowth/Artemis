"""A message for someone else is written for them, and one request asks once (23/12 08:34: «escríbele a Norte en la
terminal de Claude que mueva las tareas a en curso» reached Claude word for word, order to her included, after four
approval questions: three «abrir un agente» (one of them only to look) and one «escribir en la terminal»)."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(), "aura.db"))
import desktop_comun as dc  # noqa: E402
import tasks  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


SU = "escríbele a Norte, desde la terminal de Claude, que pase en curso las tareas de Norte y facturación."
check("his sentence typed whole is caught",
      dc.copia_su_frase("Escríbele a Norte, desde la terminal de Claude, que pase en curso las tareas de Norte "
                        "y facturación.", "", [SU]) == SU)
check("also when it came from a turn before the one that named her (the task text is another)",
      dc.copia_su_frase("Escríbele a Norte, desde la terminal de Claude, que pase en curso las tareas de Norte"
                        " y facturación", "Ahora sí, Artemis.", [SU]) == SU)
check("the message written for Claude passes",
      dc.copia_su_frase("Pasa a «en curso» las tareas de Norte y de Facturación.", "", [SU]) == "")
LARGO = "dile a Claude: revisa por qué fallan los tests de pagos, corrige lo que falle y súbelo a la rama dev cuando pasen"
check("a long message without the order to her passes, even if it is most of his words",
      dc.copia_su_frase("Revisa por qué fallan los tests de pagos, corrige lo que falle y súbelo a la rama dev cuando "
                        "pasen", "", [LARGO]) == "")
check("with her name at the start, the order is still caught",
      dc.copia_su_frase("Artemis, dile a Claude: revisa por qué fallan los tests de pagos, corrige lo que falle y súbelo a "
                        "la rama dev cuando pasen", "", ["Artemis, " + LARGO]) != "")
check("a short command he dictated is typed", dc.copia_su_frase("git status", "", ["git status"]) == "")
check("literal=si: he asked for his words as they are",
      dc.no_copies(SU, SU, "si") is None and dc.no_copies(SU, SU) is not None and not dc.no_copies(SU, SU)["ok"])
check("in any language", dc.copia_su_frase("Write to Claude in the Norte terminal that it should move the tasks to in "
                                           "progress", "", ["write to Claude in the Norte terminal that it should move "
                                                            "the tasks to in progress"]) != "")

# approvals
check("looking at an agent's terminal asks nothing",
      tasks.needs_confirm("agente_terminal", {"agente": "claude", "modo": "ver"}, "manual") is None)
check("writing to an agent is «agente»",
      tasks.needs_confirm("agente_terminal", {"agente": "claude", "modo": "decir", "mensaje": "x"}, "manual") == "agente")
check("typing to the AI of a terminal is the same kind of step (one yes covers both)",
      tasks.needs_confirm("terminal_escribir", {"texto": "mueve las tareas", "ventana": "Norte"}, "manual",
                          label="ia: Norte") == "agente")
check("a plain terminal is still judged by its command",
      tasks.needs_confirm("terminal_escribir", {"texto": "rm -rf build", "ventana": "PowerShell"}, "manual")
      not in (None, "agente"))
t = tasks.Task(id="t1", text="x")
check("a task remembers what he approved", hasattr(t, "aprobadas") and t.aprobadas == set())

# the engine: one question per request
import engine  # noqa: E402

src = Path(engine.__file__).read_text(encoding="utf-8")
check("the engine skips a second question for a category already approved in the task",
      "why in task.aprobadas" in src and "task.aprobadas.add(why)" in src)
check("money, passwords and deleting forever are never covered by an earlier yes",
      not tasks.can_always("dinero") and not tasks.can_always("credenciales") and not tasks.can_always("borrado_permanente"))
d = engine.Engine._describe(None, "agente_terminal", {"agente": "claude", "modo": "decir", "mensaje": "mueve las tareas"}, "")
check("the question says what it is: writing to Claude, not opening an agent", d.startswith("Escribirle a claude"), d)

print("FALLOS:", fails)
sys.exit(1 if fails else 0)
