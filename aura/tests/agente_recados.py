"""What she writes when he sends a message to somebody (another AI in a terminal, a person in a chat): her engine and the
REAL model on a made-up desktop where nothing is really typed. Spends calls (cents), so it is not a test_*.

    AURA_ENV=/path/.env MODO=manual ~/.cache/aura/copias/aislado.sh 61 /usr/bin/python3 aura/tests/agente_recados.py ["order"…]

Prints, for each order, what would have been typed where, and which approvals he would have been asked for."""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
ORDENES = ["escríbele a Nora y Teo en la terminal claude, que mueva las tareas de Nora, Teo y Almacén a en curso",
           "dile a Claude que revise por qué falla el login y que no toque la base de datos",
           "tell Claude in the terminal to run the tests again and to tell me which ones fail",
           "pregúntale a Claude si ya terminó lo de los informes",
           "escribe en la terminal de Claude literalmente: hola, ¿sigues ahí?",
           "escribe en la terminal de claude /compact"]
VENTANAS = os.environ.get("VENTANAS") or """Ventana al frente: navegador Brave-browser con la pestaña web «Tablero» [brave pid 900, xid 0x1c00003]
Otras ventanas (de más a menos reciente):
- terminal «✳ Claude Code» [gnome-terminal- pid 901, xid 0x2c00007]
- app de escritorio Nemo «Descargas» [nemo pid 902, xid 0x3c00009]"""
ESCRIBEN = {"terminal_escribir": "texto", "agente_terminal": "mensaje", "canal": "texto", "encargo": "pedido", "escribir": "texto"}


def main():
    if not os.environ.get("XDG_RUNTIME_DIR", "").startswith("/tmp/aura-"):
        sys.exit("run it inside aislado.sh")
    import canal
    import desktop
    import engine
    import intent
    import idioma
    import mejoras
    import self_tools
    from tasks import Task
    env = {k.removeprefix("export ").strip(): v.strip().strip("\"'") for k, _, v in (ln.partition("=") for ln in open(os.environ["AURA_ENV"]))
           if v and k.strip().endswith("DEEPSEEK_API_KEY")}
    intent.warm()
    for _ in range(60):
        if idioma.of_text("open the window and close the door", 0.3):
            break
        time.sleep(0.25)
    engine.vocab = engine.memory = engine.rutinas = None
    getattr(mejoras, "register", lambda _d: None)(desktop)
    hechas, pidio, actual = [], [], [""]

    def run(name, args, *a, **k):
        args = {x: y for x, y in args.items() if x[0] != "_"}
        hechas.append((name, args))
        if name == "terminal_escribir":
            return {"text": canal.ENTREGADO if args["texto"][0] not in "!/" else "Escribí en la terminal.", "ok": True}
        if name == "agente_terminal" and str(args.get("modo", "")).startswith(("decir", "respond")):
            return self_tools.agente_terminal({**args, "_dicho": actual[0]})
        if name == "agente_terminal" and str(args.get("modo", "")).startswith("ver"):
            return {"text": "claude (la abrió él) en ~/tablero: esperando que le digan algo.", "ok": True}
        if name == "leer":
            return {"text": "> " + next((a["texto"] for n, a in reversed(hechas) if n == "terminal_escribir"), "") + "\n✽ Thinking… (4s)\n> ", "ok": True}
        return {"text": "Hecho.", "ok": True}
    desktop.run, desktop.snapshot = run, lambda: VENTANAS
    desktop.terminales = lambda: [(int(x, 16), t) for t, x in re.findall(r"terminal «(.*?)».*?xid (0x[0-9a-f]+)", VENTANAS)]
    desktop.terminal_escribir = lambda a: run("terminal_escribir", a)
    desktop._resolve = lambda a, named_only=False: ({"title": desktop.terminales()[0][1], "terminal": True}, "")
    eng = engine.Engine(env, {"modo": os.environ.get("MODO") or "auto"}, lambda *a: None, lambda *a: True)
    eng.post = lambda fn: fn()
    eng._snapshot = lambda: VENTANAS
    eng._confirm_fn = lambda task: (lambda summary, info=None: pidio.append(f"{(info or {}).get('cat')}: {summary}") or True)
    for n, orden in enumerate(sys.argv[1:] or ORDENES):
        for v in range(int(os.environ.get("VECES") or 1)):
            hechas.clear(), pidio.clear(), eng.history.clear()
            t = Task(id=f"r{n}{v}", text=orden)
            actual[0] = orden
            t.state, t0 = "running", time.monotonic()
            eng._loop(t)
            print(f"R ({time.monotonic() - t0:.1f} s) «{orden}»")
            for name, args in hechas:
                print("R    ", name, "→" if name in ESCRIBEN else "", json.dumps(args, ensure_ascii=False)[:420])
            print(f"R     permisos: {pidio or 'ninguno'}\nR     dijo: {str(t.result)[:200]}", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
