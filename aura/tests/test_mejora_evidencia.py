#!/usr/bin/python3
"""Which tool failures are worth a paid improvement: only those of the code there is now, and not settled since, even
if the window was named another way (m12 was launched for failures two versions had already fixed).
No API, no desktop, temp DB."""
import os
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ["AURA_DB"] = str(TMP / "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mejoras  # noqa: E402
import store  # noqa: E402

fails = 0
WIN = "app de escritorio grok-bot «Grok Bot» [grok-bot pid 7, xid 0x5c00004]"


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"))


def tool(target, ok, text):
    store.event("tool", {"name": "elementos", "target": target, "ok": ok}, f"elementos({target}) {text}")


def reason():
    p = mejoras.should_improve()
    return p["reason"] if p else None


code = TMP / "code"
code.mkdir()
(code / "desktop.py").write_text("")
mejoras.CODE = code
mejoras.lock_info = lambda: None


def edited(ago):
    t = time.time() - ago
    os.utime(code / "desktop.py", (t, t))


edited(60)
store.event("startup", {}, "Artemis arranca")
for _ in range(2):
    tool("0x5c00004", False, f"FALLO: {WIN}: no encontré elementos.")
check("two failures with this code: proposed", reason() == "elementos falló 2 veces con «0x5c00004»", reason())
tool("Sign in", True, "ok: No encontré la ventana. Ventanas abiertas:\n1. " + WIN)
check("a window that is only listed settles nothing", reason() is not None)
tool("grok-bot", True, f"ok: Elementos de {WIN}:\n[1] botón «Artemis»")
check("the same window working under another name settles them", reason() is None, reason())
for _ in range(2):
    tool("grok-bot", False, f"FALLO: {WIN}: no encontré elementos.")
check("failing again: proposed again, with the name she used", reason() == "elementos falló 2 veces con «grok bot»", reason())
time.sleep(0.05)
edited(0)
check("the code changed and she has not restarted: nothing", reason() is None, reason())
time.sleep(0.05)
store.event("startup", {}, "Artemis arranca")
check("restarted with the new code: the old failures do not count", reason() is None, reason())
for _ in range(2):
    tool("grok-bot", False, f"FALLO: {WIN}: no encontré elementos.")
check("still broken with the new code: proposed", reason() is not None)
tool("grok-bot", True, f"ok: Elementos de {WIN}:\n[1] botón «Artemis»")

# his corrections («me corrigió 37 veces» were 12 said to older versions, most of them next steps)
import intent  # noqa: E402
import memory  # noqa: E402

intent.relacion = lambda text, *a, **k: ({"nada": .2, "sigue": .03, "queja": .77} if "estoy diciendo" in text else
                                         {"nada": .95, "sigue": .04, "queja": .01})
obs = memory.Observer()
memory.remember = lambda *a, **k: None
store.subscribe(obs.handle_event, kinds={"route", "tool", "task_state", "correction"})


def modify(text, task="t1", **kw):
    store.event("correction", {"text": text, "task": task, "intent": "modify", "conf": 1, **kw}, text, task=task)


def count():
    return store.query("SELECT count(*) AS n FROM events WHERE kind = 'correction'")[0]["n"]


store.task_state("t1", "running", text="abre el correo en incógnito")
store.tool("t1", "abrir_web", {"url_o_busqueda": "correo"}, {"text": "Abrí la pestaña", "ok": True})
for x in ("Dale, le vamos a hacer login completo.", "Crea tu mundo Artemis.", "Listo, eh, dale en vamos."):
    modify(x)
modify("No, eso no", source="fallback", conf=0.5)
modify("no, y cierra la otra", intent="add_step")
check("next steps and the router's guesses are not corrections", reason() is None, reason())
modify("te estoy diciendo incógnito")
check("one correction is not enough", reason() is None, reason())
modify("No, te dije una pestaña en incógnito")
check("two real ones: proposed, counting only those", reason() == "el usuario me corrigió 2 veces", reason())
n = count()
store.task_state("t1", "done", result="Abrí la ventana privada")
check("when the task ends its corrections are not written again", count() == n, (n, count()))
time.sleep(0.05)
edited(0)
time.sleep(0.05)
store.event("startup", {}, "Artemis arranca")
check("what he corrected in an older version does not count", reason() is None, reason())

intent.relacion = lambda *a, **k: None  # the local model is not ready: the words alone
n = count()
for said, want in (("No, ya está bien, por favor, revisa tus cambios", 0), ("No, no, no, está bien, ¿en qué estado estamos?", 0),
                   ("No ya está bien", 0), ("No, no está bien", 1),
                   ("No, eso no era", 1)):
    store.task_state("t2", "running", text="revisa la voz")
    store.task_state("t2", "done", result=f"Sí, está activa ({said})")
    store.event("route", {"intent": "new_task", "text": said}, said)
    check(f"said with nothing running, {'a' if want else 'not a'} correction: «{said}»", count() - n == want, count() - n)
    n = count()

# asking for an improvement is not the same as talking about them («me parece increíble» was launched as a job)
HABLA = ("lo que yo te estaba diciendo ahora era que del tus automejoras, es decir, que me parece supercurioso ver desde la "
         "oficina cómo discutías con Claude. Me parece increíble.",
         "Guau, en serio, ahora tienes auto mejoras que se autovalidan.",
         "Te acabas de mandar automejorar y me acabas de decir lo contrario.",
         "¡Guau! ¿Ahora te puedes automejorar sin que yo te lo pida?",
         "¿cuál es tu IA por defecto cuando tienes que automejorarte?",
         "no te estoy diciendo ahora de la auto mejora que te mandé a su momento, ¿recuerdas cuál fue?",
         "no quiero que te automejores mientras grabo", "¿cómo va la automejora?")
PIDE = ("revisa los logs de los últimos 10 mensajes para que puedas hacer tu automejora", "automejórate", "Artemis, mejórate",
        "auto mejórate con eso", "quiero que te automejores", "haz una automejora de la voz", "mándate a automejorar",
        "necesito que hagas una automejora", "deberías poder abrir eso", "arréglate", "aprende a usar MiCad")
for t in HABLA:
    check(f"only talks about it: «{t[:60]}»", not mejoras.RX_EXPLICIT.search(t), mejoras.RX_EXPLICIT.search(t))
for t in PIDE:
    check(f"asks for it: «{t[:60]}»", bool(mejoras.RX_EXPLICIT.search(t)))
time.sleep(0.05)
edited(0)
time.sleep(0.05)
store.event("startup", {}, "Artemis arranca")  # the corrections above are no longer pending
store.event("utterance", {}, HABLA[0])
check("a remark starts no improvement", reason() is None, reason())
store.event("utterance", {}, "Artemis, automejórate con lo de la voz")
check("a request does", (reason() or "").startswith("el usuario lo pidió"), reason())
store.tool("t9", "mejora", {"accion": "lista"}, {"text": "m1", "ok": True})
check("looking at the list is not doing it", reason() is not None)
store.tool("t9", "mejora", {"accion": "iniciar", "pedido": "la voz"}, {"text": "Empecé la mejora", "ok": True})
check("she already sent it when he asked: not paid for twice", reason() is None, reason())
print("FAILS:", fails)
sys.exit(bool(fails))
