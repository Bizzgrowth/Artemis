#!/usr/bin/python3
"""aura_diagnostico que=registro / oido: what she was asked, what she did and why she ignored something, in one look.
Temp DB, no window, no API."""
import os, sys, tempfile, time
from pathlib import Path

os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import self_tools as s  # noqa: E402
import store  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {extra}"))


def pide(tid, text, source, tools=(), result="Listo.", state="done"):
    store.task_state(tid, "running", text=text, source=source, created=time.time())
    for name, args, ok in tools:
        store.tool(tid, name, args, {"ok": ok, "text": "x"}, 5)
    store.task_state(tid, state, result=result)
    store.flush()


ver = lambda **a: s.aura_diagnostico({"que": "registro", **a})["text"]  # noqa: E731
check("nothing yet: says so", "ningún pedido" in ver())
pide("t1", "abre la carpeta de fotos", "voice", [("abrir_app", {"nombre": "nemo"}, True)], "Abrí la carpeta.")
pide("t2", "ciérrala", "voice", [("ventana", {"accion": "cerrar", "ventana": "0x1"}, False)], "No pude.")
pide("t3", "[Mensaje de Claude Code, id 1.] ¿qué hay?", "claude", [("ventanas", {}, True)])
for i in range(30):
    store.tool("t3", "aura_diagnostico", {"que": "registro"}, {"ok": True, "text": "abre la carpeta de fotos " * 9}, 3)
    store.event("log", None, "[t3] [ok] aura_diagnostico abre la carpeta de fotos")
store.flush()
t = ver()
check("one line per request, in order", [ln.split("«")[1].split("»")[0] for ln in t.splitlines()] ==
      ["abre la carpeta de fotos", "ciérrala"], t)
check("what she did and how it went", "abrir_app(nemo)" in t and "ventana(cerrar 0x1) FALLÓ" in t, t)
check("her own looking and Claude's messages do not cover it", "aura_diagnostico" not in t and "Claude" not in t, t)
t = ver(buscar="carpeta fotos")
check("searching: not her earlier looks, not the copies", "aura_diagnostico" not in t and " log" not in t and "fotos" in t, t)
ayer = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 86400))
manana = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 86400))
check("desde: from that moment on", "carpeta de fotos" in ver(desde=ayer) and "Ningún pedido" in ver(desde=manana), ver(desde=manana))
check("desde that is not a moment: she is told, never ignored", "No entiendo" in ver(desde="el otro día"))
check("only the time means today", s._desde("08:15") == time.mktime(time.strptime(time.strftime("%Y-%m-%d") + " 08:15", "%Y-%m-%d %H:%M")))
for i in range(40):
    pide(f"m{i}", f"pedido largo número {i} " * 5, "typed", result="respuesta " * 20)
t = ver(desde=ayer, lineas="60")
sigue = t.rsplit("desde=", 1)[-1].rstrip(")")
check("too much: says where to go on, within the limit", len(t) <= s.MAX_OUT and s._desde(sigue) is not None, t[-120:])
check("without desde: the newest", "número 39" in ver() and len(ver()) <= s.MAX_OUT, ver()[-200:])
store.event("utterance", {"text": "ciérralo", "for_aura": False, "why": "libre y no dirigido a Artemis"}, "ciérralo")
store.event("utterance", {"text": "Artemis, la hora", "for_aura": True, "why": "named"}, "Artemis, la hora")
store.flush()
t = ver()
check("the log of requests also says what she left out", "NO atendiste" in t and "«ciérralo»" in t and len(t) <= s.MAX_OUT, t[-300:])
check("the same from a moment on", "«ciérralo»" in ver(desde=ayer) and len(ver(desde=ayer, lineas="60")) <= s.MAX_OUT)
check("and nothing from before it", "«ciérralo»" not in ver(desde=manana))
t = s.aura_diagnostico({"que": "oido"})["text"]
check("why she ignored something", "«ciérralo» NO atendida: libre y no dirigido" in t and "«Artemis, la hora» atendida" in t, t)

# he says the same again: her old answer is not in front of her, and she is told to look
from types import SimpleNamespace as NS  # noqa: E402
import engine  # noqa: E402
H = [{"role": "user", "content": "abre el correo de Ana\n(registro interno, no lo repitas: hecha; hice: x)"}, {"role": "assistant", "content": "Listo."},
     {"role": "user", "content": "¿Por qué ignoraste lo que dije?\n(registro interno, no lo repitas: hecha)"},
     {"role": "assistant", "content": "No ignoré nada."}]
otra = lambda x, source="voice": engine.Engine._otra_vez(NS(text=x, source=source), H)  # noqa: E731
h, n = otra("¿por qué ignoraste lo que dije?")
check("the same again: her old answer is taken out, the rest stays", h == H[:2] and "Compruébalo" in n, (h, n))
check("with a word more too", "Compruébalo" in otra("oye, ¿por qué ignoraste lo que dije?")[1])
check("another person's mail is not the same", otra("abre el correo de Eva") == (H, ""))
check("something else: untouched", otra("¿qué hora es en Tokio ahora mismo?") == (H, ""))
H2 = [{"role": "user", "content": "súbele"}, {"role": "assistant", "content": "Listo."}]
check("a short order is repeated because it worked", engine.Engine._otra_vez(NS(text="súbele", source="voice"), H2) == (H2, ""))
print("FAILS", fails, flush=True)
os._exit(bool(fails))
