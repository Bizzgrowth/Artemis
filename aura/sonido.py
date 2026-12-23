"""What is sounding, all of it at once, and quieting exactly the right thing.

Three witnesses, joined by process: the sound server (every app's stream: muted, stopped, volume), Artemis's extension
(every tab: sounding, muted, in view, private) and MPRIS (what a player says it plays). None is enough alone: MPRIS
shows one session per browser, often a stale one; the sound server knows «Brave», not which tab; the extension does
not see desktop apps nor the private windows it was not allowed into. What nobody can place is told as such.

`media` (desktop.py) and `navegador accion=media` (aura_browser.py) act through here. Order for a tab: its own player,
in any frame -> the tab's mute -> MPRIS -> the app's stream, this last one only when nothing else of that app sounds.
Never activates a tab, never moves the focus, never touches the general volume.

Another system: rewrite the functions under «the system» (list/change an app's stream, parents of a process), its players
and its browser windows. Windows: sonido_win.py (WASAPI sessions per process, the system's media sessions)."""
from __future__ import annotations

import json
import os
import re
import select
import subprocess
import threading
import time

import sistema

WINDOWS = sistema.WINDOWS

# ------------------------------------------------------------------ the system (Linux: PulseAudio / PipeWire)


def _pactl(*args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=3, env={**os.environ, "LC_ALL": "C"})
        return p.returncode, p.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def flujos_so() -> list[dict] | None:
    """Every app stream going to the speakers: [{id, app, pid, mudo, vol, parado, nombre}]; None = it cannot be known."""
    rc, out = _pactl("-f", "json", "list", "sink-inputs")
    if rc:  # a busy PC: it answers the second time
        rc, out = _pactl("-f", "json", "list", "sink-inputs")
    try:
        rows = json.loads(out or "[]") if rc == 0 else None
    except ValueError:
        rows = None
    if rows is None:
        return None
    res = []
    for r in rows:
        p = r.get("properties") or {}
        if not p.get("application.name") and not p.get("application.process.id"):
            continue  # a loopback or a filter of the sound server itself
        try:
            pid = int(p.get("application.process.id") or 0)
        except ValueError:
            pid = 0
        exe = p.get("application.process.binary") or ""
        try:  # inside a sandbox (Flatpak) the number is of another count: then only the name is worth something
            pid = pid if not exe or os.path.basename(os.readlink(f"/proc/{pid}/exe")).split(" ")[0] == exe else 0
        except OSError:
            pid = 0
        vols = [int(m.group()) for v in (r.get("volume") or {}).values() if (m := re.match(r"\d+", str(v.get("value_percent"))))]
        res.append({"id": r.get("index"), "app": p.get("application.name") or exe, "exe": exe, "pid": pid, "mudo": bool(r.get("mute")),
                    "vol": max(vols, default=100), "parado": bool(r.get("corked")), "nombre": p.get("media.name") or ""})
    return res


def cambiar_so(sid, op: str, val: str = "") -> bool:
    """One app stream: op mute | unmute | volume (val «50%», «+10%», «-10%»). The other apps are not touched."""
    return _pactl(*(("set-sink-input-volume", str(sid), val) if op == "volume" else
                    ("set-sink-input-mute", str(sid), "1" if op == "mute" else "0")))[0] == 0


def pasa_sonido(sid, secs: float = 0.3) -> bool | None:
    """Is anything but silence going through that stream now? (Many apps keep it open when they are quiet.) Only a level:
    nothing is kept. None = it cannot be measured."""
    try:  # the id of the volume control: the desktop does not take a level meter for somebody using the microphone
        p = subprocess.Popen(["parec", f"--monitor-stream={sid}", "--raw", "--rate=8000", "--channels=1", "--format=s16le", "--latency-msec=20",
                              "--client-name=Artemis", "--property=application.id=org.PulseAudio.pavucontrol"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    end, got = time.monotonic() + 1.5, False  # a loaded computer takes its time to give the first piece: counted from it
    try:
        while (left := end - time.monotonic()) > 0 and select.select([p.stdout], [], [], left)[0]:
            b = os.read(p.stdout.fileno(), 4096)
            if not b:
                break
            if not got:
                got, end = True, time.monotonic() + secs
            if any(abs(x) > 6 for x in memoryview(b[:len(b) // 2 * 2]).cast("h")):
                return True
        return False if got else None
    finally:
        p.kill()
        p.wait()


def general_mudo() -> bool:
    return "yes" in _pactl("get-sink-mute", "@DEFAULT_SINK@")[1]


def cadena(pid: int) -> list[int]:
    """The process and its parents."""
    out = []
    while pid > 1 and len(out) < 12:
        out.append(pid)
        try:
            with open(f"/proc/{pid}/stat") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return out


def _suyo(f: dict) -> bool:
    """Artemis's own voice and chimes: started by her in her own session. What she opened for him (own session) is his."""
    me, ch = os.getpid(), cadena(f["pid"]) if f["pid"] else []
    if f["app"] == "Artemis":
        return True
    if me not in ch:
        return False
    try:
        return all(os.getsid(p) == os.getsid(me) for p in ch[:ch.index(me)])
    except OSError:
        return True


if WINDOWS:  # the same, by Windows' own means
    from sonido_win import cadena, cambiar_so, flujos_so, general_mudo, pasa_sonido  # noqa: F811
    from sonido_win import suyo as _suyo  # noqa: F811


def _so():
    """Who is asked for the players (MPRIS / media sessions) and the browser windows."""
    if WINDOWS:
        import sonido_win
        return sonido_win, sonido_win
    import browser_map
    import system_tools
    return system_tools, browser_map


# ------------------------------------------------------------------ joining the witnesses (any system)

def _n(s) -> str:
    import aura_browser as ab
    return ab._plano(s)  # any alphabet, not only the Latin one


def _oye(f: dict) -> bool:
    return not f["parado"] and not f["mudo"] and f["vol"] > 0 and f.get("nivel") is not False


def _parecido(a: str, b: str) -> bool:
    a, b = _n(a), _n(b)
    return bool(a and b) and (a == b or len(a) >= 4 and a in b or len(b) >= 4 and b in a)


def unir(flujos: list | None, navs: list, mpris: list, padres=cadena, frente: int = 0) -> list[dict]:
    """The sources, each {tipo: pestana|navegador|app, app, titulo, suena, por (why it is not heard), delante, ...}.
    navs: [{pid, app, pest: [tabs of the extension], ocultas: [windows it does not see], con_ext}]. Pure."""
    out, usados, buses = [], set(), set()
    flujos_ = flujos or []
    ch = {f["id"]: padres(f["pid"]) if f["pid"] else [] for f in flujos_}
    for nv in navs:
        mine = [f for f in flujos_ if nv["pid"] in ch[f["id"]] or not f["pid"] and _parecido(f["app"], nv["app"])]
        usados |= {f["id"] for f in mine}
        abiertos = [f for f in mine if not f["parado"] and f.get("nivel") is not False]
        oye = [f for f in abiertos if _oye(f)]
        ps = [p for p in mpris if p["pid"] == nv["pid"]]
        buses |= {p["bus"] for p in ps}
        base = {"flujos": [f["id"] for f in mine], "pid": nv["pid"], "nav": nv}
        for t in nv["pest"]:
            au, mu = bool(t.get("audible")), bool(t.get("muted"))
            tapada = bool(abiertos) and not oye  # the whole browser is silenced in the mixer
            out.append({**base, "tipo": "pestana", "app": t["_b"], "titulo": t.get("title") or "", "url": t.get("full") or t.get("url") or "",
                        "tab": t["id"], "sock": t.get("_s"), "suena": au and not mu and not tapada, "priv": bool(t.get("inc")),
                        "por": "silenciada" if mu else "navegador silenciado en el mezclador" if au and tapada else "", "mudo": mu or tapada and au,
                        "vista": bool(t.get("active")), "foco": bool(t.get("front")),
                        "delante": bool(t.get("front")) and nv["pid"] == frente and not any(w.get("front") for w in nv["ocultas"]),
                        "bus": next((p["bus"] for p in ps if _parecido(p["title"], t.get("title") or "")), "")})
        if oye and not any(t.get("audible") for t in nv["pest"]) and (nv["ocultas"] or not nv["pest"] or any(f.get("nivel") for f in oye)):
            p = next((p for p in ps if p["status"] == "Playing" and not any(_parecido(p["title"], t.get("title") or "") for t in nv["pest"])), None)
            w = nv["ocultas"][0] if len(nv["ocultas"]) == 1 else {}
            out.append({**base, "tipo": "navegador", "app": nv["app"], "titulo": (p or {}).get("title") or w.get("title") or "", "suena": True, "por": "", "mudo": False,
                        "priv": any(w.get("priv") for w in nv["ocultas"]), "delante": any(w.get("front") for w in nv["ocultas"]), "bus": (p or {}).get("bus") or ""})
        elif not nv["pest"]:
            for p in ps:
                out.append({**base, "tipo": "navegador", "app": nv["app"], "titulo": p["title"], "suena": flujos is None and p["status"] == "Playing",
                            "por": "en pausa" if p["status"] != "Playing" else "sin sonido", "mudo": bool(abiertos) and not oye, "bus": p["bus"],
                            "priv": bool(nv["ocultas"]) and all(w.get("priv") for w in nv["ocultas"]), "delante": nv["pid"] == frente})
    apps: dict = {}
    for f in flujos_:
        if f["id"] not in usados:
            apps.setdefault(_n(f["app"]), []).append(f)
    for fs in apps.values():
        pids = {q for f in fs for q in ch[f["id"]]}
        p = next((p for p in mpris if p["bus"] not in buses and (p["pid"] in pids or _parecido(p["identity"], fs[0]["app"]))), None)
        buses |= {p["bus"]} if p else set()
        oye = [f for f in fs if _oye(f)]
        por = "" if oye else "en pausa" if all(f["parado"] for f in fs) else "silenciada" if any(f["mudo"] or not f["vol"] for f in fs) else "abierta, pero callada ahora mismo"
        if oye and p and p["status"] in ("Paused", "Stopped") and not any(f.get("nivel") for f in oye):  # it keeps its stream open, but plays nothing
            por, oye = "en pausa", []
        if not oye and all(f.get("quieta") for f in fs):  # Windows: a session left open since it last sounded says nothing
            por = "en pausa" if p and p["status"] == "Paused" else "silenciada" if any(f["mudo"] or not f["vol"] for f in fs) else ""
        out.append({"tipo": "app", "app": p["identity"] if p else fs[0]["app"], "titulo": _titulo(p) if p else fs[0]["nombre"] if " " in fs[0]["nombre"] else "",
                    "suena": bool(oye), "por": por, "mudo": any(f["mudo"] or not f["vol"] for f in fs), "flujos": [f["id"] for f in fs], "pid": fs[0]["pid"],
                    "bus": p["bus"] if p else "", "delante": bool(frente) and frente in pids, "priv": False})
    for p in mpris:
        if p["bus"] not in buses:
            pl = p["status"] == "Playing"
            out.append({"tipo": "app", "app": p["identity"], "titulo": _titulo(p), "suena": pl and flujos is None, "flujos": [], "pid": p["pid"], "bus": p["bus"], "mudo": False,
                        "por": "" if pl and flujos is None else "dice que reproduce, pero no saca sonido en este equipo" if pl else "en pausa",
                        "delante": p["pid"] == frente, "priv": False})
    return out


def _titulo(p: dict) -> str:
    return p["title"] + (f" — {p['artist']}" if p.get("artist") and p["title"] else "")


def mirar() -> dict:
    """{fuentes, navs, frente (window in front if it is a browser's), flujos_ok}. ~50 ms, in parallel."""
    import aura_browser as ab
    import system_tools as st
    so, bm = _so()
    box: dict = {}

    def one(k, fn):
        def run():
            try:
                box[k] = fn()
            except Exception:  # noqa: BLE001  (a witness that does not answer)
                box[k] = None
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t
    hs = ab.hosts()
    ths = [one("flujos", flujos_so), one("mpris", so.players), *(one(h["sock"], lambda h=h: ab.call("tabs", sock=h["sock"])) for h in hs)]
    try:
        ws = bm.ventanas()
        frente = st.on_main(lambda: (lambda w: w.get_pid() if w else 0)(st._screen().get_active_window())) or 0
    except Exception:  # noqa: BLE001  (no display)
        ws, frente = [], 0
    for t in ths:
        t.join(6.5)  # flujos_so may need its second reading
    navs: dict = {}
    for h in hs:
        nv = navs.setdefault(h["pid"], {"pid": h["pid"], "app": h["label"].partition("#")[0], "pest": [], "ocultas": [], "con_ext": True})
        r = box.get(h["sock"]) or {}
        ya = time.monotonic()
        nv["pest"] += [{**t, "_b": h["label"], "_s": h["sock"], "audible": bool(t.get("audible")) and ya - _callada.get((h["sock"], t["id"]), -9.0) > 3}
                       for t in (r.get("data") or [])] if r.get("ok") else []
    if WINDOWS:  # each window shows its active tab's title: the ones no tab of the extension explains
        for nv in navs.values():
            nv["ocultas"] = bm.ocultas([w for w in ws if w["pid"] == nv["pid"]], nv["pest"])
    elif any(len([w for w in ws if w["pid"] == nv["pid"]]) > len({(t["_s"], t.get("w")) for t in nv["pest"]}) for nv in navs.values()):
        try:
            ws = bm.asegurar()  # a window the extension does not tell: which one, and is it private?
        except Exception:  # noqa: BLE001
            pass
        for nv in navs.values():
            nv["ocultas"] = [w for w in ws if w["pid"] == nv["pid"] and not bm.por_extension(w)]
    for w in ws:
        if w["pid"] not in navs:
            navs[w["pid"]] = {"pid": w["pid"], "app": w["kind"], "pest": [], "ocultas": [x for x in ws if x["pid"] == w["pid"]], "con_ext": False}
    fl = box.get("flujos")
    fl = None if fl is None else [f for f in fl if not _suyo(f)]
    # a stream nobody vouches for (no tab of that browser that sounds): is there sound in it, or is it only open?
    fia = {nv["pid"] for nv in navs.values() if any(t.get("audible") for t in nv["pest"])}
    ths = [one(("nivel", f["id"]), lambda f=f: pasa_sonido(f["id"])) for f in fl or [] if _oye(f) and not fia & set(cadena(f["pid"]))]
    for t in ths:
        t.join(2)
    for f in fl or []:
        f["nivel"] = box.get(("nivel", f["id"]))
    return {"fuentes": unir(fl, list(navs.values()), box.get("mpris") or [], cadena, frente), "navs": list(navs.values()), "ws": ws, "flujos_ok": fl is not None}


# ------------------------------------------------------------------ telling

def _di(f: dict, larga: bool = True) -> str:
    app = f["app"][:1].upper() + f["app"][1:]
    tit = f"«{f['titulo'][:60]}»" if f["titulo"] else ""
    if f["tipo"] == "pestana":
        s = f"pestaña {tit or 'sin título'} de {app}" + (f" ({f['app']}:{f['tab']})" if larga else "")
        return s + (", privada" if f["priv"] else "") + ((", la que tiene delante" if f["delante"] else ", a la vista" if f["vista"] else ", en segundo plano") if larga else "")
    if f["tipo"] == "navegador":
        donde = "su ventana privada" if f["priv"] else "una ventana suya"
        cab = f"{app}: {tit}, " if tit else f"{app}: "
        if not f["nav"]["con_ext"]:
            return cab + "sin la extensión no sé en qué pestaña" + ("; tiene ventana privada" if f["priv"] else "")
        return cab + (f"en {donde}, que la extensión no ve" if f["nav"]["ocultas"] else "algo que no es ninguna pestaña que vea")
    return f"app {app}" + (f" {tit}" if tit else "")


def texto(_a: dict | None = None) -> dict:
    """The answer to «what is sounding?»."""
    m = mirar()
    fs, L = m["fuentes"], []
    on = sorted((f for f in fs if f["suena"]), key=lambda f: not f["delante"])
    off = [f for f in fs if not f["suena"] and f["por"]]
    if not m["flujos_ok"]:
        L.append("(No pude leer el sonido del sistema: solo cuento lo que dicen los reproductores y las pestañas.)")
    if on:
        pst, aps = sum(f["tipo"] != "app" for f in on), sum(f["tipo"] == "app" for f in on)
        L.append(f"Suena{'n' if len(on) > 1 else ''} {len(on)}: {pst} de navegador, {aps} de escritorio.")
        L += [f"{i}. {_di(f)}" for i, f in enumerate(on[:12], 1)]
        if general_mudo():
            L.append("El volumen general está silenciado: ahora no se oye nada.")
    else:
        L.append("No suena nada.")
    if off:
        L.append("Sin sonar: " + "; ".join(f"{_di(f, False)}: {f['por']}" for f in off[:6]) + (f" (+{len(off) - 6})" if len(off) > 6 else "") + ".")
    for nv in m["navs"]:  # a sound that may be hidden behind the ones that are seen
        if nv["pest"] and any(w.get("priv") for w in nv["ocultas"]) and not any(f["tipo"] == "navegador" and f["nav"] is nv for f in fs):
            L.append(f"La ventana privada de {nv['app'].capitalize()} no la ve la extensión: de ella no sé si suena.")
    w = next((w for w in m["ws"] if w.get("front")), None)
    d = next((f for f in fs if f["tipo"] == "pestana" and f["delante"]), None)
    if d:
        n = len({f["tab"] for f in fs if f["tipo"] == "pestana" and f["app"] == d["app"]})
        L.append(f"Está en: {_di(d, False)} ({'suena' if d['suena'] else 'no suena'}; {n} abierta{'s' if n > 1 else ''}).")
    elif w:
        L.append(f"Está en: ventana {'privada ' if w.get('priv') else ''}de {w['kind'].capitalize()} «{(w.get('title') or '')[:50]}».")
    else:
        L += [f"A la vista en {f['app'].capitalize()}: «{f['titulo'][:50]}»." for f in fs if f["tipo"] == "pestana" and f["foco"]][:2]
    priv = any(f["priv"] for f in on + off + ([d] if d else [])) or bool(w and w.get("priv"))
    return {"text": "\n".join(L), "ok": True, **({"privado": True} if priv else {})}


# ------------------------------------------------------------------ choosing

_callada: dict = {}  # (sock, tab) -> when its player was paused: Chromium goes on saying «audible» for two seconds more
_ult: dict[str, list] = {"pause": [], "mute": []}  # what she quieted last: «play» / «unmute» without a name give it back


def _clave(f: dict) -> tuple:
    return (f["tipo"], f["app"], f.get("tab"))


def _casa(q: str, f: dict) -> bool:
    if f["tipo"] == "pestana" and str(q).strip() in (f"{f['app']}:{f['tab']}", str(f["tab"])):
        return True
    toks = _n(q).split()
    hay = _n(f"{f['titulo']} {re.sub(r'^[a-z]+://|[?#].*', ' ', f.get('url') or '')} {f['app']}")
    return bool(toks) and all(t in hay for t in toks) or bool(f["titulo"]) and _parecido(q, f["titulo"])


def _menos_actual(q: str) -> bool:
    return _n(q) in ("otras", "otros", "otra", "las otras", "los otros") or any(_n(x) == "actual" for x in _partes(q)[1])


def _partes(q: str) -> tuple[str, list[str]]:
    """«pestañas -Meet -YouTube» -> what is meant, and what is left out of it. A « - » inside a title separates nothing."""
    base, *menos = re.split(r"(?:^|[\s,;|]+)-(?=[^\s-])", str(q or "").strip())
    return base.strip(" ,;|"), [m.strip(" ,;|") for m in menos if m.strip(" ,;|")]


def _actual(fs: list[dict]) -> dict | None:
    return next((f for f in fs if f["delante"]), None) or next((f for f in fs if f.get("foco")), None)


def elegir(fs: list[dict], op: str, q: str = "", app: str = "") -> tuple[list[dict], str]:
    """Which sources this order is about -> (targets, why none). By structure: what sounds first, then what is in front.
    q: a title, site, app or browser:id; «actual» (the one in front); «pestañas»; «todo»; «-X» (all but X, also -actual).
    «otras» = -actual, still understood but not offered to her: she used it for «all but Spotify» too."""
    q, app = str(q or "").strip(), _n(app)
    pool = [f for f in fs if not app or app in _n(f["app"]) or _n(f["app"]).partition("#")[0] in app]
    if app and not pool:
        return [], f"«{app}» no tiene ningún sonido abierto."
    if _menos_actual(q) and not _partes(q)[1]:
        q = "-actual"
    q, menos = _partes(q)
    k = _n(q)
    if k == "actual" or any(_n(x) == "actual" for x in menos):
        cur = _actual(fs)
        if cur is None:
            return [], "No sé cuál es la que tiene delante: dime cuál."
    for x in menos:
        keep = [cur] if _n(x) == "actual" else [f for f in fs if f["tipo"] != "app"] if _n(x) in ("pestanas", "tabs") else [f for f in fs if _casa(x, f)]
        if not keep:
            return [], f"No encuentro «{x}» entre lo que hay: no toqué nada."
        pool = [f for f in pool if f not in keep]
    if k == "actual":
        pool, k, q = [f for f in pool if f is cur], "todo", ""
    elif k in ("pestanas", "tabs"):
        pool, k, q = [f for f in pool if f["tipo"] != "app"], "todo", ""
    elif menos and not q:
        k = "todo"
    todo = k in ("todo", "todas", "todos", "all")
    if q and not todo:
        pool = [f for f in pool if _casa(q, f)]
        if not pool:
            return [], ""
    on = [f for f in pool if f["suena"]]
    if op in ("pause", "mute", "volume", "seek"):
        if on:
            front = [f for f in on if f["delante"]] or [f for f in on if f.get("foco")]  # he looks at another app: the tab left in view
            return (on if todo or q or not front else front)[:1 if op == "seek" else None], ""
        if todo or not q:
            return [], "No suena nada" + (" más" if not todo and app else "") + "."
        cand = sorted(pool, key=lambda f: (not f["delante"], not f.get("vista"), f["por"] == ""))
        return (cand if len(cand) == 1 else cand[:1] if cand[0]["delante"] or cand[0]["por"] else cand[:0]), \
            f"Hay {len(cand)} que coinciden con «{q}» y ninguna suena."
    last = _ult["mute" if op == "unmute" else "pause"]
    mine = [f for f in pool if _clave(f) in last]
    if op == "unmute":
        mu = [f for f in pool if f["mudo"]]
        return ([f for f in mine if f["mudo"]] if not todo and not q else []) or mu or (pool[:1] if q and len(pool) == 1 else []), "No hay nada silenciado" + (f" que coincida con «{q}»" if q else "") + "."
    # play
    if mine and not q:
        return mine, ""
    if on and q:
        return on[:1], ""
    can = [f for f in pool if f["tipo"] == "pestana" or f["bus"] or f in mine]
    can.sort(key=lambda f: (f not in mine, not (f["por"] == "en pausa" or f["bus"]), not f["delante"], not f.get("foco"), not f.get("vista")))
    if not q:
        can = [f for f in can if f["bus"] or f["delante"] or f.get("foco")]
    return can[:1], "No hay nada en pausa que pueda reanudar."


# ------------------------------------------------------------------ acting

# what a plain success begins with; anything else (silenced instead of paused, it was already so, others go on) carries
# «contar»: the engine then lets her read it before she speaks (no «Listo» on credit)
LISO = {"pause": "en pausa", "play": "reproduciendo", "mute": "silencia", "unmute": "con sonido", "volume": "volumen", "seek": "salté"}

TAB_OP = {"pause": ("pause", None), "mute": ("silencio", "si"), "unmute": ("silencio", "no"), "play": ("play", None)}


def _mpris(bus: str, metodo: str, quiere: str) -> bool:
    st = _so()[0]
    if not bus or not st.player_call(bus, metodo):
        return False
    end = time.monotonic() + 1.5
    while time.monotonic() < end:
        if st.player_status(bus) == quiere:
            return True
        time.sleep(0.06)
    return False


def _pct(val) -> str:
    m = re.fullmatch(r"\s*([+-]?)(\d{1,3})\s*%?\s*", str(val if val is not None else ""))
    return f"{m.group(1)}{min(int(m.group(2)), 100)}%" if m else ""


def _flujo(f: dict, op: str, val="") -> tuple[bool, str]:
    """The app's own streams, checked by listing them again."""
    if not f["flujos"]:
        return False, "no tiene ningún sonido abierto"
    v = _pct(val) if op == "volume" else ""
    if op == "volume" and not v:
        return False, "falta valor: 0-100, +10 o -10"
    if v[:1] in ("+", "-"):  # from where each one is, never over 100
        ya = {x["id"]: x["vol"] for x in flujos_so() or []}
        for i in f["flujos"]:
            v2 = max(0, min(100, ya.get(i, 100) + int(v[:-1])))
            cambiar_so(i, op, f"{v2}%")
        v = f"{v2}%"
    else:
        [cambiar_so(i, op, v) for i in f["flujos"]]
    now = [x for x in flujos_so() or [] if x["id"] in f["flujos"]]
    if not now:
        return False, "su sonido se cerró mientras lo cambiaba"
    if op == "volume":
        ok = abs(now[-1]["vol"] - int(v[:-1])) <= 1
        return ok, f"volumen de esa app al {now[0]['vol']}%" + (" (sigue silenciada)" if now[0]["mudo"] else "")
    ok = all(x["mudo"] == (op == "mute") for x in now)
    return ok, ("silenciada solo esa app" if op == "mute" else "con sonido otra vez") if ok else "el sistema no aceptó el cambio"


def _pestana(f: dict, op: str, val, fs: list[dict]) -> tuple[bool, str]:
    import aura_browser as ab
    o, v = TAB_OP.get(op) or ({"volume": "volumen"}.get(op, op), val)
    r = ab.call("media", {"op": o, "valor": v, "tab": f["tab"]}, timeout=9.0, sock=f["sock"])
    if r.get("ok"):
        if op in ("pause", "play"):
            _callada[(f["sock"], f["tab"])] = time.monotonic() if op == "pause" and str((r.get("data") or {}).get("text") or "").startswith("en pausa") else 0.0
        if op == "unmute" and f["por"].startswith("navegador silenciado"):
            ok, t = _flujo(f, "unmute")
            return ok, t
        return True, str((r.get("data") or {}).get("text") or "hecho")
    why = ab._bare(r.get("error"))
    if op == "pause" and f["bus"] and _mpris(f["bus"], "Pause", "Paused"):
        return True, "en pausa por el mando de medios del sistema"
    solo = not any(x["suena"] and x["pid"] == f["pid"] and x is not f for x in fs) and not f["nav"]["ocultas"]
    if op in ("pause", "mute", "volume") and f["suena"] and f["flujos"]:
        if solo:
            ok, t = _flujo(f, "mute" if op == "pause" else op, val)
            return ok, f"la página no dejó ({why}); {t} (era lo único suyo que sonaba)"
        why += "; no toco el sonido de todo el navegador porque hay más cosas suyas"
    return False, why


def _app(f: dict, op: str, val) -> tuple[bool, str]:
    if op in ("pause", "play"):
        if op == "pause" and not f["suena"] and f["por"] == "en pausa":
            return True, "ya estaba en pausa"
        if op == "play" and f["suena"]:
            return True, "ya estaba sonando"
        if op == "play" and f["mudo"] and not f["bus"] and _clave(f) in _ult["pause"]:  # her pause had to silence it
            ok, t = _flujo(f, "unmute")
            return ok, ("no tiene mando de pausa: " + t) if ok else t
        if _mpris(f["bus"], *(("Pause", "Paused") if op == "pause" else ("Play", "Playing"))):
            return True, "en pausa" if op == "pause" else "reproduciendo"
        if op == "play":
            return False, "no tiene mando para reproducir"
        ok, t = _flujo(f, "mute")
        return ok, "no tiene mando de pausa: " + t
    if op == "seek":
        return False, "no se puede saltar ahí"
    return _flujo(f, op, val)


def actuar(op: str, q: str = "", app: str = "", val=None, solo=None) -> dict | None:
    """op pause|play|toggle|mute|unmute|volume|seek on what q/app name (elegir). None: nothing here has that name (the
    caller may know another way). solo: a filter of the sources that count."""
    m = mirar()
    fs = [f for f in m["fuentes"] if solo is None or solo(f)]
    if op == "toggle":
        ts, _ = elegir(fs, "pause", q, app)
        op = "pause" if any(t["suena"] for t in ts) else "play"
    ts, why = elegir(fs, op, q, app)
    suenan = [f for f in fs if f["suena"]]
    if not ts:
        if not why:
            why = f"Ningún título ni app dice «{q}»: no toqué nada. Si no nombró una en concreto («el vídeo»), es la que tiene a la vista: actual. Si es otra, repite con su nombre. Si encajan varias (una app de música y una mezcla son música las dos), todas: una llamada por cada una, a la vez."
            if not suenan or any(f["tipo"] == "navegador" and not f["nav"]["con_ext"] for f in suenan):
                return None  # a browser without the extension: its tabs are known elsewhere (session files)
        elif op in ("play", "seek"):
            return None
        if not m["flujos_ok"] and not suenan:  # not knowing is not silence
            return {"text": "No pude leer el sonido del sistema, así que no sé si suena algo: no toqué nada. Prueba otra vez.", "ok": False}
        return {"text": why + (_siguen(suenan) if op != "play" else ""), "ok": why.startswith(("No suena nada", "No hay nada silenciado")) and not suenan, "contar": True}
    if op == "seek" and ts[0]["tipo"] != "pestana":
        return None
    res = [None] * len(ts)

    def run(i, f):
        try:
            res[i] = (_pestana(f, op, val, fs) if f["tipo"] == "pestana" else _app(f, op, val))
        except Exception as exc:  # noqa: BLE001
            res[i] = (False, f"falló ({type(exc).__name__})")
    ths = [threading.Thread(target=run, args=(i, f), daemon=True) for i, f in enumerate(ts)]
    [t.start() for t in ths]
    [t.join(12) for t in ths]
    res = [r or (False, "no respondió") for r in res]
    good = [f for f, r in zip(ts, res) if r[0]]
    if op in ("pause", "mute") and good:
        _ult[op] = [_clave(f) for f in good]
    L = [("" if r[0] else "NO: ") + _di(f, False) + ": " + r[1].split(" · «")[0] for f, r in zip(ts, res)]
    resto = [f for f in suenan if f not in ts] if op in ("pause", "mute") else []
    cur = _actual(fs) if _menos_actual(q) else None
    fuera = "" if cur is None or cur in resto else f"\nLa que tiene delante, {_di(cur, False)}, no sonaba."  # did he mean another one?
    return {"text": (f"{len(good)} de {len(ts)}. " if len(ts) > 1 else "") + "\n".join(L) + _siguen(resto) + fuera, "ok": len(good) == len(ts),
            "contar": bool(resto or fuera) or not all(r[1].startswith(LISO[op]) for r in res),
            **({"privado": True} if any(f["priv"] for f in ts + resto) else {})}


def _siguen(fs: list[dict]) -> str:
    return "" if not fs else "\nSigue sonando: " + "; ".join(_di(f, False) + (f" ({f['app']}:{f['tab']}{', a la vista' if f['delante'] or f.get('foco') else ''})" if f["tipo"] == "pestana" else "") for f in fs[:8]) + (
        f" (+{len(fs) - 8})" if len(fs) > 8 else "") + "."
