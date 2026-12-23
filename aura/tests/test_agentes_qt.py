"""Her agents' window (ui_qt/agentes.py): he sees each agent with the name she gave it, what it does, thinks, edits,
asks and what she tells it, and he can write to the one that is working (23/12: «que yo pueda ver qué están
haciendo, pensando, diciendo, qué se hablan»). Offscreen, a store of its own, no real agent."""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "aura.db")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
import bucle  # noqa: E402

bucle.usar_qt()
import mejoras  # noqa: E402
import store  # noqa: E402
from ui_qt import agentes  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


def pump(s):
    end = time.time() + s
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


store.call(lambda con: con.execute(
    "INSERT INTO improvements(id, ts, reason, state, provider, model, job, effort, started) VALUES "
    "(1, ?, 'Corregir el marcado en la segunda pantalla', 'running', 'claude', 'claude-opus-5-5', 'mejora', 'high', ?), "
    "(2, ?, 'Resumir el informe de ventas', 'done', 'codex', 'gpt-5', 'encargo', '', ?)",
    (time.time() - 300, time.time() - 300, time.time() - 900, time.time() - 900))).result(10)
EV = [("started", "Claude Code (claude-opus-5-5) empezó la mejora m1", {}),
      ("system", "ui_invalidate", {}),
      ("thinking", "La causa está en que señalar buscaba el icono antes que la ventana.", {"full": "La causa está en que señalar buscaba el icono antes que la ventana."}),
      ("tool", "Read aura/desktop_windows.py", {"tool": "Read", "input": "{'file_path': 'aura/desktop_windows.py'}"}),
      ("file_edited", "Editando aura/desktop_windows.py", {"path": "aura/desktop_windows.py"}),
      ("question", "¿Marco también el icono si lo pide?", {"question": "¿Marco también el icono si lo pide?"}),
      ("said", "Artemis a Claude Code: solo si lo pide", {"full": "solo si lo pide"})]
for k, t, d in EV:
    store.event("improvement", {"id": 1, "job": "mejora", "tag": "m1", "ev": k, "text": t, **d}, f"[{k}] {t}", task="mejora:1")
store.flush(2)


class App:
    agentes_win = None


a = App()
w = agentes.abrir(a)
pump(2.5)
items = [w.lista.item(i).text() for i in range(w.lista.count())]
check("each agent with the name she gave it and who it is", any(t.startswith("m1 · Claude Code") for t in items)
      and any(t.startswith("e2 · ") for t in items), items)
check("and what it is doing", "trabajando" in items[0] and "segunda pantalla" in items[0], items[0])
txt = w.vista.toPlainText()
check("what it thinks", "piensa" in txt and "señalar buscaba el icono" in txt, txt[:300])
check("what it uses and edits", "usa Read" in txt and "edita aura/desktop_windows.py" in txt)
check("what it asks her, and what she tells it", "pregunta ¿Marco también" in txt and "Artemis le dice solo si lo pide" in txt)
check("bookkeeping is left out", "ui_invalidate" not in txt)
check("he can write to a working agent", w.campo.isEnabled() and w.boton.isEnabled())
store.event("improvement", {"id": 1, "job": "mejora", "tag": "m1", "ev": "thinking", "text": "Ya está; pruebo.",
                            "full": "Ya está; pruebo."}, "[thinking] Ya está; pruebo.", task="mejora:1")
store.flush(2)
pump(2.2)
check("new events appear by themselves, once", w.vista.toPlainText().count("Ya está; pruebo.") == 1)
dicho = []
mejoras.hablar = lambda imp, text: (dicho.append((imp, text)), (True, "Se lo sumé a Claude Code (m1)."))[1]
w.campo.setText("márcala con un recuadro, no un círculo")
w._enviar()
pump(1.0)
check("what he writes reaches that agent, marked as his", dicho == [(1, "(de él) márcala con un recuadro, no un círculo")], dicho)
check("and he is told it arrived", "Se lo sumé" in w.aviso.text(), w.aviso.text())
w.lista.setCurrentRow(1)
pump(2.0)
check("a finished agent: nothing to write to", not w.campo.isEnabled(), w.titulo.text())
check("her tool can open it («enséñame tus agentes»)", "mostrar" in mejoras.TOOLS["mejora"][2]["properties"]["accion"]["description"])
w.close()
pump(0.3)
check("closing forgets it", a.agentes_win is None)
print("FALLOS:", fails)
sys.exit(1 if fails else 0)
