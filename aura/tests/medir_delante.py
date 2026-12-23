"""«Vamos a la terminal», «no lo veo»: does the real model bring that window to the front? It RUNS NOTHING.

    /usr/bin/python3 aura/tests/medir_delante.py 4 ["new line of the prompt|the line it replaces"]

Not a test_*: it spends calls (cents). Judged by the effect: which window would be in front at the end."""
import json, os, sys, time, urllib.request, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import engine, desktop
p = engine.PROVIDERS["deepseek"]
env = os.environ.get("AURA_ENV") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env")
key = next((l.split("=", 1)[1].strip().strip("\"'") for l in open(env) if l.strip().removeprefix("export ").startswith(p["key"] + "=")), "")
T, N, C = "0x4a00001", "0x5c00004", "0x6e00009"
VENT = f"""[Escritorio] Delante: carpeta «Descargas» [nemo, xid {C}].
Ventanas: carpeta «Descargas» [nemo, xid {C}] (delante) · terminal «Montar el proyecto», Claude Code en la carpeta «/home/u/planos» [gnome-terminal-server, xid {T}] (detrás) · navegador Brave con la pestaña web «Drawing1 – Planos» (127.0.0.1:4731) [brave, xid {N}] (detrás)
[Modo] auto"""
# (what he says, the window he must end up seeing; None: nothing moves)
CASOS = [("+ahora por si acaso no estoy viendo la página, sigo viendo la terminal", N), ("+estoy viendo la terminal, no estoy viendo el navegador", N), ("+I don't see it", N), ("+usa la herramienta de línea", None),
         ("vamos a la terminal donde está el proyecto", T), ("llévame al navegador", N), ("let's go to the terminal", T), ("muéstrame la terminal de Claude", T), ("no estoy viendo el navegador", N),
         ("I can't see the browser, I'm still looking at the folder", N), ("vamos a la terminal y dime en qué va Claude", T), ("on va sur le navigateur", N), ("mira, vamos a irnos a la terminal en la que tenemos el proyecto y me lees lo último que puso", T), ("go to the browser and tell me what page it is", N),
         ("vamos al navegador y mira qué plano hay", N), ("¿qué dice la terminal?", None), ("¿qué página tengo abierta en Brave?", None)]
base = desktop.specs()
sy = engine.system_prompt()
if len(sys.argv) > 2:
    nuevo, viejo = sys.argv[2].split("|")
    assert viejo in sy, "that line is not in the prompt"
    sy = sy.replace(viejo, nuevo)
print("prompt:", len(sy))


MEDIO = "+"  # said in the middle of a task that works behind


def una(caso):
    t, quiere = caso
    ms = [{"role": "system", "content": sy}, {"role": "user", "content": f"{VENT}\n\n{t}"}]
    if t.startswith(MEDIO):
        ms = [ms[0], {"role": "user", "content": f"{VENT}\n\nmaneja el plano que tengo en Brave: abre su menú de dibujo"},
              {"role": "assistant", "content": "", "tool_calls": [{"id": "a1", "type": "function", "function": {"name": "navegador", "arguments": '{"accion": "leer"}'}}]},
              {"role": "tool", "tool_call_id": "a1", "content": "Drawing1 – Planos | 1 menuitem \"File\" 8 menuitem \"Draw\" 35 \"Drawing canvas\""},
              {"role": "user", "content": f"[Corrección del usuario mientras trabajas] {t[1:]}"}]
    delante, hist, t0 = C, [], time.time()
    for _ in range(4):
        b = {"model": p["model"], "tools": base, "messages": ms, "tool_choice": "auto", "temperature": 0.2, **p.get("extra", {})}
        r = urllib.request.Request(p["base"] + "/chat/completions", json.dumps(b).encode(), {"Content-Type": "application/json", "Authorization": "Bearer " + key})
        try:
            m = json.load(urllib.request.urlopen(r, timeout=40))["choices"][0]["message"]
        except Exception as exc:  # noqa: BLE001
            return t, None, [type(exc).__name__], 0
        tc = m.get("tool_calls") or []
        ms.append({"role": "assistant", "content": m.get("content") or "", **({"tool_calls": tc} if tc else {})})
        for c in tc:
            n = c["function"]["name"]
            a = desktop.alias(n, json.loads(c["function"]["arguments"] or "{}"))
            s = json.dumps(a, ensure_ascii=False)
            hist.append(n + s)
            acc = str(a.get("accion") or "").replace("ñ", "n")
            que = T if T in s or "erminal" in s or "laude" in s else N if N in s or "rave" in s or "avegador" in s or "127.0" in s else C
            pone = (n == "ventana" and acc in ("enfocar", "", "activar", "maximizar")) or (n == "navegador" and acc in ("abrir", "ir_pestana")) or n in ("abrir_web", "abrir_app")
            if pone:
                delante = N if n in ("navegador", "abrir_web") else que
            ms.append({"role": "tool", "tool_call_id": c["id"], "content": "Delante: esa ventana." if pone else "Claude: «Montando el plano, 60 %». Página: Drawing1 – Planos." + ("\n(Solo la leí, él no la ve: si dijo «vamos» o «muéstrame», ventana accion=enfocar.)" if n == "agente_terminal" else "")})
        if not tc or m.get("content"):
            hist.append("dice: " + str(m.get("content"))[:90].replace("\n", " "))
            break
    return t, delante == (quiere or C), hist, time.time() - t0


n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
R = collections.defaultdict(list)
with ThreadPoolExecutor(16) as ex:
    for t, ok, h, s in ex.map(una, CASOS * n):
        R[t].append((ok, h, s))
for t, v in R.items():
    print(f"{sum(bool(x[0]) for x in v)}/{len(v)}  {t}")
    mal = next((x[1] for x in v if not x[0]), None)
    if mal:
        print("       mal:", " → ".join(mal)[:330])
v = [x for y in R.values() for x in y]
print(f"TOTAL {sum(bool(x[0]) for x in v)}/{len(v)}, {sum(x[2] for x in v) / len(v):.1f} s")
