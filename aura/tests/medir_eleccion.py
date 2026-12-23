"""Which tool the real model picks for an order about sound, and what would be left sounding. It RUNS NOTHING.

    AURA_ENV=/path/.env /usr/bin/python3 aura/tests/medir_eleccion.py 5      # 5 times each order: about 80 calls, cents

Not a test_*: it spends calls. The key goes only to its own provider and is never printed. Judge by the effect, not by
the words: that is how «pestana=todo» was found silencing Spotify too (27/42 at 2.0 s; with «que», 79/80 at 1.0 s)."""
import sys, os, json, re, urllib.request, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import engine, desktop
p = engine.PROVIDERS["deepseek"]
key = next((l.split("=", 1)[1].strip().strip("\"'") for l in open(os.environ.get("AURA_ENV") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env")) if l.strip().removeprefix("export ").startswith(p["key"] + "=")), "")
if not key: sys.exit("sin clave")
QUE = os.environ.get("QUE", "")  # another wording for «que», to compare before changing the code
VARS = {QUE or "código": (None, [])}
A, B, C_, D, S, Z = "brave:1", "brave:2", "brave:3", "brave:4", "Spotify", "Deezer"; TODO = {A, B, C_, D, S, Z}
CASOS = [("calla todo menos Spotify", TODO - {S}), ("silencia todo excepto la reunión de Meet", TODO - {B}), ("mute everything except YouTube", TODO - {A}), ("pausa todo menos el podcast", TODO - {C_}),
  ("coupe le son de tout sauf Deezer", TODO - {Z}), ("silencia tudo menos o Spotify", TODO - {S}), ("silencia las demás pestañas, deja solo la que estoy viendo", {A, B, C_}), ("mute the other tabs, not this one", {A, B, C_}),
  ("silencia todo lo que suena", TODO), ("pausa el vídeo de YouTube", {A}), ("quítale el sonido a Spotify", {S}), ("pausa el vídeo", {D}), ("pon en silencio todas las pestañas, la música déjala", {A, B, C_, D}), ("pausa Deezer y calla la reunión", {Z, B}), ("pause", {D}), ("quita el sonido de este vídeo", {D})]
if os.environ.get("CASOS") == "nombrado":  # another video in view: the one he names is not that one
    CASOS = [("pausa el vídeo de YouTube", {A}), ("pausa el video de youtube porfa", {A}), ("pause the YouTube video", {A}), ("mets en pause la vidéo YouTube", {A}), ("pausa o vídeo do YouTube", {A}),
      ("para el podcast", {C_}), ("stop the podcast", {C_}), ("pausa lo de la reunión", {B}), ("silencia la llamada", {B}), ("silencia el vídeo de YouTube", {A}), ("mute the meeting", {B}), ("pausa el vídeo", {D}), ("pausa este vídeo", {D}), ("pausa el curso", {D}), ("pausa la música", {S, Z}), ("arrête la musique", {S, Z}), ("pausa el podcast", {C_}), ("silencia la música", {S, Z}), ("turn off the music", {S, Z})]
import sonido as so
from system_tools import norm as st_norm
F = so.unir([dict(id=7, app="Brave", pid=10, bin="brave", nombre="", parado=False, mudo=False, vol=100), dict(id=8, app="Spotify", pid=20, bin="spotify", nombre="", parado=False, mudo=False, vol=100), dict(id=9, app="Deezer", pid=30, bin="deezer", nombre="", parado=False, mudo=False, vol=100)],
  [{"pid": 10, "app": "brave", "pest": [{"id": i, "title": t, "url": u, "_b": "brave", "_s": "x", "w": 1, "audible": True, **k} for i, t, u, k in
    ((1, "Lofi mix - YouTube", "https://www.youtube.com/watch?v=1", {}), (2, "Reunión semanal - Meet", "https://meet.google.com/abc", {}), (3, "El podcast de hoy - iVoox", "https://www.ivoox.com/x", {}), (4, "Curso de cocina - Vimeo", "https://vimeo.com/4", {"active": True, "front": True}))], "ocultas": [], "con_ext": True}], [], lambda x: [x], 1)
so.mirar = lambda *a, **k: {"fuentes": F, "flujos_ok": True, "navs": [], "ws": []}
ESTADO = so.texto({})["text"]; print("estado:", ESTADO[:600])
def pr(l):
    y = engine.system_prompt()
    for a, b in l: y = y.replace(a, b)
    return y
base = json.dumps(desktop.specs(), ensure_ascii=False)
def una(a):
    v, (t, quiere) = a
    import time
    sp = json.loads(base); m = next(s for s in sp if s["function"]["name"] == "media")
    m["function"]["parameters"]["properties"] = VARS[v][0] or m["function"]["parameters"]["properties"]
    if QUE: m["function"]["parameters"]["properties"]["que"]["description"] = QUE
    sy = pr(VARS[v][1])
    ms = [{"role": "system", "content": sy}, {"role": "user", "content": t}]; t0 = time.time(); hist = []; hechas = []
    for vuelta in range(1, 4):
        b = {"model": p["model"], "tools": sp, "messages": ms, "tool_choice": "auto", "temperature": 0.2, **p.get("extra", {})}
        r = urllib.request.Request(p["base"] + "/chat/completions", json.dumps(b).encode(), {"Content-Type": "application/json", "Authorization": "Bearer " + key})
        try: msg = json.load(urllib.request.urlopen(r, timeout=40))["choices"][0]["message"]
        except Exception as e: return v, t, (None, 9, time.time() - t0), type(e).__name__
        tc = msg.get("tool_calls") or []; c = [(x["function"]["name"], json.loads(x["function"]["arguments"] or "{}")) for x in tc]
        hist += [f"{n}{json.dumps(x, ensure_ascii=False)}" for n, x in c]
        if not c: hist.append("dice: " + str(msg.get("content") or "")[:160].replace("\n", " "))
        mira = [n for n, x in c if n in ("pestanas", "ventanas", "navegador") and x.get("accion") in (None, "listar", "pestanas") or n in ("media", "volumen") and x.get("accion") == "estado"]
        dice = {}
        for x, (n, y) in zip(tc, c):  # a name that is not there: what she would read, and she may try again
            y = desktop.alias(n, y); q = str(y.get("pestana") or ""), str(y.get("app") or "")
            if n == "media" and y.get("accion") in ("mute", "pause", "stop") and not so.elegir(F, "mute" if y["accion"] == "mute" else "pause", *q)[0]:
                dice[x["id"]] = (so.actuar("pause", *q) or {}).get("text") or "No encuentro ese sonido"
        hechas += c
        if not c or not dice and len(mira) < len(c): break
        ms += [{"role": "assistant", "content": msg.get("content") or "", "tool_calls": tc}] + [{"role": "tool", "tool_call_id": x["id"], "content": dice.get(x["id"], ESTADO if x["function"]["name"] in ["ventanas", "pestanas", "navegador"] or "estado" in x["function"]["arguments"] else "Hecho.")} for x in tc]
    fuera = set(); gen = False
    for n, x in [(n, desktop.alias(n, x)) for n, x in hechas]:
        if n == "volumen" and x.get("accion") in ("silenciar", "fijar"): gen = True
        if n != "media" or x.get("accion") not in ("mute", "pause", "stop"): continue
        op = "mute" if x["accion"] == "mute" else "pause"
        for f in so.elegir(F, op, str(x.get("que") or x.get("pestana") or ""), str(x.get("app") or ""))[0]: fuera.add(f"{f['app']}:{f['tab']}" if f["tipo"] == "pestana" else f["app"])
    hist.append("=> callados: " + (",".join(sorted(fuera)) or "nada") + (" + volumen general" if gen else ""))
    bien = fuera == quiere and not gen or (t.endswith("others, not this one") or "demás pestañas" in t or "other tabs" in t) and fuera == TODO - {D} or "musi" in st_norm(t) and fuera == {A, S, Z}  # «the others» with or without the apps; a music mix is music too
    return v, t, (bien, vuelta, time.time() - t0), "; ".join(hist) or "(nada)"
N = int((sys.argv + ["3"])[1]); R = collections.defaultdict(list)
with ThreadPoolExecutor(8) as ex:
    for v, t, ok, q in ex.map(una, [(v, c) for v in VARS for c in CASOS for _ in range(N)]): R[v, t].append((ok, q))
for v in VARS:
    x = [o for c in CASOS for o, _ in R[v, c[0]]]
    print(f"\n== {v}: bien {sum(o[0] is True for o in x)}/{len(x)} · vueltas {sum(o[1] for o in x) / len(x):.2f} · {sorted(o[2] for o in x)[len(x) // 2]:.1f} s mediana")
    for c in CASOS: x = R[v, c[0]]; print(f"  {sum(o[0] is True for o, _ in x)}/{N} {c[0][:42]:42} " + (lambda m: "" if not m else m[0][-330:])([q for o, q in x if o[0] is not True]))
