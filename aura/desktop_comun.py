"""What every system's hands-and-eyes module shares: the tool registry the model sees (names, descriptions,
parameters, classes), the result shape, the paid screen-vision call and the streamed shell runner.

desktop_linux / desktop_windows define the tool functions and call instalar(globals(), ...) at their end, which
fills in TOOLS, EXTRA, TOOL_CLASS, THREAD_SAFE, specs(), tool_class(), windows_for(), alias() and run(). The specs
are the same on every system (the prompt cache and the tests rely on their exact text and order), except where a
system overrides one on purpose: a description (the shell: bash on Linux, PowerShell on Windows), or a description and
its parameters while only that system has them (Linux 2.1: pulsar como=/a=, escribir reemplazar=frase, media que=...).
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV: dict = {}  # the app's environment (keys): the app fills it (desktop.ENV.update(env))


def R(text: str, ok: bool = True, **kw) -> dict:
    return {"text": text, "ok": ok, **kw}


def yes(v) -> bool:
    return str(v or "").strip().lower() in ("si", "sí", "true", "1", "yes", "y")


# ------------------------------------------------------------------ a message for someone else, never his order to her
def _plano(t: str) -> list[str]:
    import unicodedata
    t = unicodedata.normalize("NFD", (t or "").lower())
    return re.findall(r"\w+", "".join(c for c in t if unicodedata.category(c) != "Mn"))


def copia_su_frase(texto: str, dicho: str = "", recientes=None) -> str:
    """His own sentence to her, typed whole as the message for someone else: the sentence it repeats, else "".
    «escríbele a Norte en la terminal de Claude que mueva las tareas a en curso» reached Claude word for word, order
    to her included (23/12), instead of «mueve las tareas a en curso». By shape, in any language: the text holds
    almost all of one of his recent sentences AND opens the way that sentence opens (a relayed message drops the part
    that was for her). recientes: his sentences (tests); else his last ones from the store."""
    try:
        import nombre  # noqa: PLC0415
        quita = nombre.sin_nombre  # «Artemis, …» at the start is the call, not the sentence
    except Exception:  # noqa: BLE001
        quita = lambda s: s  # noqa: E731
    t = _plano(quita(texto))
    if len(t) < 6:
        return ""
    frases = [dicho] if dicho else []
    if recientes is None:
        try:
            import store  # noqa: PLC0415
            frases += [r["text"] for r in store.query(
                "SELECT text FROM events WHERE kind = 'utterance' AND ts > ? ORDER BY id DESC LIMIT 12",
                (time.time() - 300,), fresh=False)]
        except Exception:  # noqa: BLE001
            pass
    else:
        frases += list(recientes)
    import difflib  # noqa: PLC0415
    for f in frases:
        u = _plano(quita(str(f or "")))
        if len(u) < 6 or t[:3] != u[:3]:
            continue
        m = difflib.SequenceMatcher(None, u, t, autojunk=False)
        if sum(b.size for b in m.get_matching_blocks()) >= 0.85 * len(u):
            return str(f)
    return ""


def no_copies(texto: str, dicho: str = "", literal=None) -> dict | None:
    """The refusal when texto is his sentence to her (copia_su_frase), unless he asked for it word for word."""
    if yes(literal):
        return None
    f = copia_su_frase(texto, dicho)
    if not f:
        return None
    return R(f"No lo escribí: es su frase tal cual, con lo que te pedía a ti («{f[:90]}»). Escribe solo el mensaje "
             "para quien lo recibe, redactado para él (lo que debe hacer, en segunda persona). Si él pidió su frase "
             "literal, repite con literal=si.", False)


# ------------------------------------------------------------------ what an action left on screen (read back)
def cambio_visible(antes: list | None, despues: list | None) -> str:
    """What a press changed in its window's fields and labels, as ' («Pantalla» dice ahora «12+2»)', or ''.
    antes/despues: [(es_campo, nombre, texto)] in tree order. Each press says what the display shows now: the
    model meant «3», pressed the id of «2», and a bare «Pulsé «2»» hid it until the end (banco 20/12 19:47:
    12+20 = 32)."""
    if not antes or not despues:
        return ""
    if len(antes) == len(despues):
        changed = [b for a, b in zip(antes, despues) if a != b]
    else:
        pool = list(antes)
        changed = []
        for b in despues:
            if b in pool:
                pool.remove(b)
            else:
                changed.append(b)
    changed = [c for c in changed if (c[2] if c[0] else c[2] or c[1]).strip()]
    if not changed or len(changed) > 3:  # nothing, or the whole window changed (elementos/leer tell that)
        return ""
    parts = []
    for campo, nombre, texto in changed[:2]:
        t = re.sub(r"\s+", " ", (texto if campo else texto or nombre).replace("\ufffc", "")).strip()[:80]
        parts.append(f"«{nombre}» dice ahora «{t}»" if campo and nombre else f"ahora se ve «{t}»")
    return f" ({'; '.join(parts)})"


def texto_ok(escrito: str, campo: str | None, inicio: bool = False) -> bool:
    """Whether a field that was typed into shows the typed text (spaces and object marks aside): anywhere in it, or
    at its start when it should hold only that (replaced; an autocompleted tail is fine). None = unknown."""
    if campo is None or "\n" in escrito:
        return True
    norm = lambda s: re.sub(r"\s+", " ", s.replace("\ufffc", "").replace("\xa0", " ")).strip()  # noqa: E731
    return norm(campo).startswith(norm(escrito)) if inicio else norm(escrito) in norm(campo)


# ------------------------------------------------------------------ registry (OpenAI tool format)
def P(**props):
    """Parameters: every value is a short description; "?" first = optional; "" = no description."""
    req = [k for k, v in props.items() if not v.startswith("?")]
    out = {}
    for k, v in props.items():
        d = v.lstrip("?")
        out[k] = {"type": "string", "description": d} if d else {"type": "string"}
    sch = {"type": "object", "properties": out}
    if req:
        sch["required"] = req
    return sch


W = "?"  # window: app, title or xid (the snapshot lists xids)
DRAW_SCHEMA = {
    "type": "object",
    "properties": {
        "formas": {"type": "array", "items": {"type": "object"},
                   "description": "[{forma: circulo|rect|resaltar|flecha|etiqueta|paso|nota|linea, elemento (id|xid)|caja|x,y,w,h, texto?}]"},
        "accion": {"type": "string", "description": "borrar"}}}

# The specs the model sees, in this order (kept small: every token here is paid on every call).
SPECS: dict[str, tuple[str, dict]] = {
    "ventanas": ("Lista ventanas con xid (vale como ventana=).", P()),
    "ventana": ("enfocar, maximizar, minimizar, restaurar, pantalla_completa (no vídeo), "
                "salir_pantalla_completa, cerrar, mitad_izquierda|derecha, mover, monitores, "
                "escritorios, ir_escritorio, mover_escritorio.",
                P(accion="", ventana=W, posicion="?izquierda|derecha|arriba|abajo|centro|completa",
                  monitor="?", escritorio="?n", ancho="?px o %", alto="?")),
    "abrir_app": ("Abre o trae delante una app de escritorio (no webs).", P(nombre="", nueva="?si")),
    "abrir_web": ("Abre web o búsqueda; si ya está abierta, va a su pestaña.", P(url_o_busqueda="", nueva="?si", navegador="?")),
    "pestanas": ("Pestañas: listar, cambiar o cerrar.", P(accion="?listar|cambiar|cerrar", titulo="?")),
    "media": ("Sonido de apps y pestañas: estado, play, pause, next, prev, seek, mute, unmute, volume.",
              P(accion="", que="?app o título|actual|pestañas|todo|-X=todo menos X", valor="?")),
    "pantalla_completa_video": ("Vídeo web a pantalla completa (f, verificado) o salir=si.",
                                P(pestana="?", ventana=W, salir="?si")),
    "volumen": ("Volumen: estado, subir, bajar, fijar, silenciar, activar.", P(accion="", valor="?%")),
    "notificar": ("Notificación de escritorio.", P(titulo="", texto="?")),
    "barra_tareas": ("Barra de tareas: listar, anclar, desanclar, mover.", P(accion="?", app="?", posicion="?1=primera")),
    "elementos": ("Botones, campos, enlaces visibles con id.", P(ventana=W, filtro="?", zona="?pagina|ventana")),
    "pulsar": ("Pulsa elemento por id.", P(id="", doble="?si", ventana_entera="?si")),
    "escribir": ("Escribe en campo id o en el cursor. No terminales.",
                 P(texto="", id="?", reemplazar="?no", enter="?si", ventana=W)),
    "teclas": ("Pulsa teclas (ctrl+t, Return...) en una ventana existente.", P(teclas="", ventana=W)),
    "desplazar": ("Desplaza ventana o lleva id a la vista.", P(direccion="?abajo|arriba", cantidad="?", id="?", ventana=W)),
    "leer": ("Lee id o ventana (web: estructurada, con ids).", P(id="?", ventana=W, desde="?")),
    "esperar": ("Espera ventana, elemento o texto.", P(que="ventana|elemento|texto", valor="", timeout="?s", ventana=W)),
    "senalar": ("Señala y marca algo en pantalla.", P(que="?", id="?", icono="?si")),
    "dibujar": ("Dibuja sobre la pantalla; accion=borrar las quita.", DRAW_SCHEMA),
    "ver_pantalla": ("ÚLTIMO RECURSO, de pago: visión con cajas en px.", P(pregunta="", ventana=W)),
    "clic": ("Clic en x,y de pantalla.", P(x="", y="", boton="?derecho", doble="?si")),
    "procesos": ("Procesos por CPU.", P(filtro="?")),
    "apps_instaladas": ("Apps instaladas.", P(filtro="?")),
    "archivos": ("buscar=palabras o contiene=texto (al instante); abrir=ruta.", P(buscar="?", contiene="?", abrir="?")),
    "portapapeles": ("Lee o copia (texto) el portapapeles.", P(texto="?")),
    "comando": ("Comando bash; si cambia algo pide confirmación; admin=si como administrador.",
                P(comando="", carpeta="?", timeout="?", admin="?")),
    "terminal_escribir": ("Teclea en la terminal que él nombró (+Intro); a su IA, tu mensaje para ella. "
                          "No a quien te programa (canal).", P(texto="", ventana="", enter="?no")),
}

# For the scheduler: "hands" = needs the keyboard/mouse/focus (one task at a time); "read" = can run in
# parallel with anything (no keyboard, mouse or focus; may still change something, e.g. volume or media);
# "net" = a paid/remote call. tool_class(name, args) refines it per action.
TOOL_CLASS_BASE: dict[str, str] = {
    **{n: "read" for n in (
        "ventanas", "monitores", "reproduciendo", "volumen", "notificar", "elementos", "leer", "leer_pagina",
        "esperar", "senalar", "dibujar", "borrar_dibujos", "procesos", "apps_instaladas", "buscar_archivos",
        "aura_diagnostico", "memoria", "mejora", "uso_membresia", "encargo")},
    **{n: "hands" for n in (
        "ventana", "enfocar", "mover_ventana", "abrir_app", "abrir_web", "pestanas", "cambiar_pestana",
        "cerrar_pestana", "media", "pantalla_completa_video", "barra_tareas", "anclar", "desanclar", "mover_icono",
        "pulsar", "escribir", "teclas", "desplazar", "clic", "archivos", "abrir_archivo", "portapapeles",
        "terminal_escribir", "agente_terminal", "aura_mejorar", "aura_reiniciar")},
    # a shell command never touches the keyboard or mouse: holding the hands made every other request wait
    # behind a 40 s ffmpeg (20/12 13:13)
    "comando": "read",
    "ver_pantalla": "net",
}
READ_ACTIONS = {"ventana": ("monitores", "escritorios"), "pestanas": ("listar", ""), "barra_tareas": ("listar", ""),
                "media": ("estado", "status", ""), "archivos": (), "mejora": ("estado", "lista", "")}
LATE_ORDER = ("canal", "aura_interfaz", "navegador")

FAIL_RE = re.compile(r"^(No |Falló|Falta)|\b(no pude|no encontré|no existe|pero no|no cerré|no abrí)\b", re.I)


def wrap(fn):
    """A system_tools function (returns text, or a Msg with .ok) as a tool (returns R)."""
    def tool(a: dict) -> dict:
        text = fn(a)
        ok = getattr(text, "ok", None)
        ok = (not FAIL_RE.search(str(text))) if ok is None else bool(ok)
        return R(str(text), ok)
    tool.__name__ = getattr(fn, "__name__", "tool")
    return tool


def alias(name: str, args: dict) -> dict:
    """The name she is given for an argument -> the one the code uses. media: «pestana=todo» read as «every tab» silenced
    Spotify too, so (where media has it) she sees «que»; inside it stays «pestana», which the history already treats as
    private."""
    if name == "media" and isinstance(args, dict) and args.get("que") not in (None, ""):
        args = {**{k: v for k, v in args.items() if k != "que"}, "pestana": args["que"]}
    return args


def instalar(g: dict, funcs: dict, extra: dict, norm, comando, ver_pantalla, overrides: dict | None = None,
             privado=None) -> None:
    """Fill a desktop module's globals (g) with the registry: funcs = {tool name: function} for every name in
    SPECS (a missing one is left out of the specs), extra = older names that run() still accepts.
    norm: the system's text normaliser (st.norm). comando/ver_pantalla: the two tools run() calls with more
    than the arguments. overrides: {name: description, or (description, parameters)} where this system says it
    differently. privado(name, args) -> True: what that call read or did belongs to a private (incognito) window,
    so the history keeps neither its text nor its arguments (res["privado"])."""
    overrides = overrides or {}

    def spec(n: str, d: str, p: dict) -> tuple[str, dict]:
        o = overrides.get(n)
        return o if isinstance(o, tuple) else (o or d, p)

    tools = {n: (funcs[n], *spec(n, d, p)) for n, (d, p) in SPECS.items() if n in funcs}
    ex = dict(extra)
    import self_tools  # noqa: PLC0415  (tools for herself; they import desktop lazily)
    tools.update(self_tools.TOOLS)
    ex.update(getattr(self_tools, "EXTRA", {}))
    rut_class = {}
    for mod in ("memory", "mejoras", "rutinas"):  # optional fronts: Artemis still starts without them
        try:
            m = __import__(mod)
            tools.update(m.TOOLS)
            if mod == "rutinas":
                rut_class = dict(getattr(m, "TOOL_CLASS", {}))
        except Exception as exc:  # noqa: BLE001
            print(f"desktop: {mod} no disponible: {exc}", file=sys.stderr)
    tool_class_map = dict(TOOL_CLASS_BASE)
    tool_class_map.update(rut_class)
    core_order = tuple(tools)

    def tool_class(name: str, args: dict | None = None) -> str:
        """TOOL_CLASS refined by the action: e.g. pestanas(listar) or media(estado) only read."""
        args = args or {}
        if name == "navegador" and "aura_browser" in sys.modules:  # with the extension it needs no keyboard
            return sys.modules["aura_browser"].clase(args)
        if name == "agente_terminal" and norm(args.get("modo") or "") in ("ver", "decir", "responder"):
            return "read"  # it talks to that terminal from inside: no keyboard, no focus
        acts = READ_ACTIONS.get(name)
        if acts is not None:
            act = norm(args.get("accion") or "")
            if act in acts or (name == "archivos" and (args.get("buscar") or args.get("contiene"))
                               and not args.get("abrir")):
                return "read"
            if name == "media" and not args.get("pestana"):
                return "read"  # no keyboard needed unless it must go to a tab
        return tool_class_map.get(name, "hands")

    def spec_order() -> list[str]:
        # Tool specs are part of the cached prompt prefix: their order must not depend on who registered when.
        core = [n for n in core_order if n in tools]
        late = [n for n in LATE_ORDER if n in tools and n not in core]
        rest = sorted(n for n in tools if n not in core and n not in late)
        return core + late + rest

    def specs() -> list[dict]:
        return [{"type": "function", "function": {"name": n, "description": tools[n][1], "parameters": tools[n][2]}}
                for n in spec_order()]

    def windows_for(name: str, args: dict) -> set[str]:
        """Which windows a call will touch (for the scheduler's conflict check): xids as hex strings, or names."""
        out = set()
        if args.get("xid"):
            out.add(str(args["xid"]).lower())
        for k in ("ventana", "nombre", "pestana", "titulo", "app"):
            if args.get(k):
                out.add(norm(str(args[k])))
        target = g.get("_target_xid") or 0
        if not out and tool_class_map.get(name) == "hands" and target:
            out.add(f"{target:#x}")
        return out

    def run(name: str, args: dict, confirm=None, task=None) -> dict:
        fn = tools[name][0] if name in tools else ex.get(name)
        if fn is None:
            return R(f"Herramienta desconocida: {name}", False)
        try:
            if name == "comando":
                res = comando(args or {}, confirm)
            elif name == "ver_pantalla":
                res = ver_pantalla(args or {}, task)
            else:
                res = fn(args or {})
        except Exception as exc:  # noqa: BLE001
            return R(f"Falló {name}: {type(exc).__name__}: {exc}", False)
        opened = name in ("abrir_app", "abrir_web", "abrir_archivo", "cambiar_pestana") or (
            name == "pestanas" and norm((args or {}).get("accion") or "").startswith("camb")) or (
            name == "archivos" and (args or {}).get("abrir"))
        if opened and res.get("ok", True):
            res["settle"] = True  # a window is coming: wait for it before the next step
        res["text"] = res["text"][:6000]
        if privado is not None:
            try:
                if privado(name, args or {}):
                    res["privado"] = True  # store.tool keeps neither its text nor its arguments
            except Exception:  # noqa: BLE001
                pass
        return res

    g.update(TOOLS=tools, EXTRA=ex, TOOL_CLASS=tool_class_map, READ_ACTIONS=READ_ACTIONS, tool_class=tool_class,
             THREAD_SAFE=set(tools) | set(ex), CORE_ORDER=core_order, LATE_ORDER=LATE_ORDER, spec_order=spec_order,
             specs=specs, windows_for=windows_for, run=run, alias=alias)


# ------------------------------------------------------------------ files (her own index: milliseconds)
def buscar_archivos(a: dict, walk) -> dict:
    """archivos(buscar=palabras | contiene=texto, tipo?, en?) from her index (buscar.py). walk: the system's
    bounded walk by name (st.buscar_archivos), used only while the very first index is still being built."""
    import buscar  # noqa: PLC0415
    q, cont = str(a.get("buscar") or ""), str(a.get("contiene") or "")
    try:
        text, found = buscar.resultado(q, str(a.get("tipo") or ""), str(a.get("en") or ""), cont)
        return R(text, found)
    except buscar.NotReady:
        if q and not cont:
            return walk({"nombre": q})
        return R("Aún estoy creando el índice de tus archivos (la primera vez tarda un poco); pruébalo en un "
                 "minuto o busca por nombre.", False)
    except Exception as exc:  # noqa: BLE001
        return R(f"La búsqueda falló: {type(exc).__name__}: {exc}", False)


# ------------------------------------------------------------------ vision (last resort, paid)
VISION_MODEL = "gemini-3.5-flash"
VISION_PER_TASK = 20  # default of Ajustes «capturas_max»: with 5, an app without accessible elements (a game) went blind
VISION_PER_DAY = 200  # default of Ajustes «capturas_dia»
SETTINGS: dict = {}  # the app's live settings (aura_app sets desktop_comun.SETTINGS = its settings): read on every call
_vlock = threading.Lock()
_vision: dict = {"day": "", "today": 0, "tasks": {}}


def gemini_key() -> str:
    k = ENV.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or ""
    if k:
        return k
    for f in (HERE.parent / ".env", HERE / ".env"):
        try:
            for ln in f.read_text().splitlines():
                m = re.match(r"\s*(?:export\s+)?GEMINI_API_KEY\s*=\s*['\"]?([^'\"\s#]+)", ln)
                if m:
                    return m.group(1)
        except OSError:
            continue
    return ""


def _vision_limit(key: str, default: int) -> int:
    """A capture limit from Ajustes, read on every call (a change needs no restart); 0 = no limit."""
    try:
        return max(0, int(SETTINGS.get(key, default)))
    except (TypeError, ValueError):
        return default


def vision_budget(task) -> str:
    """'' if a call is allowed now (and counts it), else why not. Limits: Ajustes «capturas_max» per task and
    «capturas_dia» per day (0 = no limit), read live."""
    per_task = _vision_limit("capturas_max", VISION_PER_TASK)
    per_day = _vision_limit("capturas_dia", VISION_PER_DAY)
    with _vlock:
        day = time.strftime("%Y-%m-%d")
        if _vision["day"] != day:
            _vision.update(day=day, today=0, tasks={})
        key = task if task is not None else "_"
        used, last = _vision["tasks"].get(key, (0, 0.0))
        if task is None and time.monotonic() - last > 120:
            used = 0  # no task id: a pause of 2 min starts a new budget
        if per_task and used >= per_task:
            return f"Ya miré la pantalla {used} veces en esta tarea (máximo {per_task}; se cambia en Ajustes)."
        if per_day and _vision["today"] >= per_day:
            return f"Ya llegué al máximo de {per_day} capturas hoy (se cambia en Ajustes)."
        _vision["tasks"][key] = (used + 1, time.monotonic())
        _vision["today"] += 1
    return ""


def ask_vision(jpeg: bytes, question: str, key: str, system: str = "Linux") -> dict:
    prompt = (f"Captura de un escritorio {system}. Pregunta: {question}\nResponde SOLO JSON: "
              '{"respuesta": "frase corta en español", "elementos": [{"etiqueta": "qué es", '
              '"box_2d": [ymin, xmin, ymax, xmax]}]} con coordenadas normalizadas 0-1000 sobre la imagen. '
              "Máximo 12 elementos, solo los relevantes para la pregunta (botones, campos, textos). Si no está, "
              "dilo en respuesta y deja elementos vacío.")
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "image/jpeg",
                                                     "data": base64.b64encode(jpeg).decode()}},
                                    {"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0,
                                 "thinkingConfig": {"thinkingLevel": "low"}}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{VISION_MODEL}:generateContent"
    data: dict = {}
    for attempt in range(2):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read())
            break
        except urllib.error.HTTPError as exc:
            msg = exc.read().decode(errors="ignore")[:300]
            if attempt == 0 and exc.code == 400 and "thinking" in msg.lower():
                body["generationConfig"].pop("thinkingConfig", None)
                continue
            raise RuntimeError(f"HTTP {exc.code}: {msg}") from None
    parts = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    txt = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    m = re.search(r"\{.*\}", txt, re.S)
    return json.loads(m.group(0)) if m else {"respuesta": txt.strip(), "elementos": []}


def vision_rows(out: dict, rect: tuple, boxes: dict) -> list[str]:
    """The model's normalised boxes as screen pixels (kept in boxes: n -> (x, y, w, h, label))."""
    rx, ry, rw, rh = rect
    rows = []
    boxes.clear()
    for k, el in enumerate((out.get("elementos") or [])[:12], 1):
        try:
            y0, x0, y1, x1 = [float(v) for v in el.get("box_2d")]
        except (TypeError, ValueError):
            continue
        x, y = rx + int(x0 / 1000 * rw), ry + int(y0 / 1000 * rh)
        w, h = max(1, int((x1 - x0) / 1000 * rw)), max(1, int((y1 - y0) / 1000 * rh))
        label = str(el.get("etiqueta") or "")[:60]
        boxes[k] = (x, y, w, h, label)
        rows.append(f"[caja {k}] «{label}» en x={x}, y={y}, {w}x{h} (centro {x + w // 2}, {y + h // 2})")
    return rows


# ------------------------------------------------------------------ shell, streamed
def run_streamed(argv: list[str], cwd: str | None, timeout: int, cancel=None, progress=None, kill=None,
                 **popen) -> dict:
    """Run argv, reading its output as it comes: progress(seconds, last line) every 2 s; cancel() -> stop;
    kill(proc) stops it and everything it started (the system's way). Returns the comando tool's result."""
    p = subprocess.Popen(argv, cwd=cwd if cwd and os.path.isdir(cwd) else None, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **popen)
    buf = bytearray()

    def pump():
        while True:
            chunk = p.stdout.read1(65536)
            if not chunk:
                return
            buf.extend(chunk)
            if len(buf) > 400_000:
                del buf[:len(buf) - 200_000]

    reader = threading.Thread(target=pump, daemon=True, name="aura-comando")
    reader.start()
    t0 = time.monotonic()
    next_prog = t0 + 2.0
    why = ""
    while p.poll() is None:
        time.sleep(0.15)
        now = time.monotonic()
        if cancel is not None and cancel():
            why = "Lo paré porque me lo pediste."
        elif now - t0 > timeout:
            why = f"Tardó más de {timeout} s y lo paré (si debe durar más, sube timeout)."
        if why:
            (kill or (lambda q: q.kill()))(p)
            break
        if progress is not None and now >= next_prog:
            next_prog = now + 2.0
            try:
                progress(now - t0, last_line(bytes(buf[-4000:])))
            except Exception:  # noqa: BLE001
                pass
    reader.join(1.0)
    return shell_result(bytes(buf), p.returncode, why)


# A command Artemis runs never sees her own keys (the model reads its output: `env` / `Get-ChildItem env:` would have
# sent them) and never waits on a keyboard nobody is at: no pager, git / pip / apt never ask (git's own window,
# Git Credential Manager, included), sudo asks through the system's own password dialog (Linux, see sudo_askpass).
# comando (both systems) and the routines (rutinas._env) start from this.
SECRET_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", re.I)
NO_PROMPT_ENV = {"PAGER": "cat", "GIT_PAGER": "cat", "LESS": "-FRX", "GIT_TERMINAL_PROMPT": "0",
                 "GCM_INTERACTIVE": "never", "GIT_EDITOR": ":", "PIP_NO_INPUT": "1", "PYTHONUNBUFFERED": "1",
                 "TERM": "dumb", "NO_COLOR": "1"}
NO_PROMPT_ENV_LINUX = {"MANPAGER": "cat", "SYSTEMD_PAGER": "", "DEBIAN_FRONTEND": "noninteractive"}


def comando_env(base: dict | None = None) -> dict:
    """The environment of a command: `base` (os.environ) without any variable named like a key, token, secret,
    password or credential, plus the never-prompt variables. GIT_EDITOR=: keeps git's default message (merge)
    or gives up (commit without -m) instead of opening an editor nobody sees."""
    import shutil
    env = {k: v for k, v in (os.environ if base is None else base).items() if not SECRET_ENV.search(k)}
    env.update(NO_PROMPT_ENV)
    if sys.platform == "win32":
        if not shutil.which("cat"):  # Git for Windows brings cat; without it, more.com (it never pages into a pipe)
            env["PAGER"] = "more"
    else:
        env.update(NO_PROMPT_ENV_LINUX)
    if "GIT_SSH_COMMAND" not in env and "GIT_SSH" not in env:  # an ssh key's passphrase is never asked for either
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return env


ASKPASS: Path | None = None  # Linux: the askpass script (default: <data>/askpass.sh); tests point it elsewhere
_SUDO = re.compile(r"(^|[;&|({!]\s*|\b(?:then|do|else|time|nice|xargs|env|exec|command)\s+)sudo\s+"
                   r"(?!-[a-zA-Z]*[AnS]|--askpass|--non-interactive|--stdin)")


def askpass(dada: bool = False) -> str:
    """Linux: the script `sudo -A` runs to ask the password with the SYSTEM's own dialog (zenity; else kdialog or
    ssh-askpass): the password goes from the dialog to sudo, never through Artemis (she neither sees nor stores it).
    dada: he already told her the password for this one command: the script only repeats $AURA_SUDO, which lives in
    that command's environment only (never on disk, a command line or `ps`). '' when there is no such program (or on
    Windows)."""
    import shutil
    if sys.platform == "win32":
        return ""
    path = ASKPASS
    if path is None:
        import rutas
        path = rutas.data("askpass.sh")
    if dada:
        f = path.with_name("askpass-dada.sh")
        body = '#!/bin/sh\nprintf "%s\\n" "$AURA_SUDO"\n'
        try:
            if not f.exists() or f.read_text() != body:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(body)
            f.chmod(0o700)
            return str(f)
        except OSError:
            return ""
    title = "Artemis: contraseña de administrador"
    if shutil.which("zenity"):
        body = f'#!/bin/sh\nexec zenity --password --title="{title}" --timeout=120 2>/dev/null\n'
    elif shutil.which("kdialog"):
        body = f'#!/bin/sh\nexec kdialog --title "{title}" --password "${{1:-Contraseña}}" 2>/dev/null\n'
    else:
        prog = next((p for p in (shutil.which("ssh-askpass"), "/usr/lib/ssh/x11-ssh-askpass",
                                 "/usr/lib/openssh/gnome-ssh-askpass", "/usr/bin/ksshaskpass")
                     if p and os.access(p, os.X_OK)), "")
        if not prog:
            return ""
        body = f'#!/bin/sh\nexec "{prog}" "$@"\n'
    try:
        if not path.exists() or path.read_text() != body:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        path.chmod(0o700)
        return str(path)
    except OSError:
        return ""


def sudo_askpass(cmd: str, clave: str = "") -> tuple[str, dict]:
    """Linux: (command, extra environment) so that a `sudo` in the command the user's tool call runs asks with the
    system's dialog (`sudo -A`, SUDO_ASKPASS), or, when he gave the password for it (clave), repeats it from that
    command's own environment. Without a dialog program it becomes `sudo -n`: it fails at once instead of waiting on
    a terminal. Only for comando: the routines the model schedules refuse sudo."""
    if sys.platform == "win32" or not _SUDO.search(cmd or ""):
        return cmd, {}
    if clave:
        ap = askpass(True)
        if ap:
            return _SUDO.sub(r"\1sudo -A ", cmd), {"SUDO_ASKPASS": ap, "AURA_SUDO": clave}
    ap = askpass()
    if ap:
        return _SUDO.sub(r"\1sudo -A ", cmd), {"SUDO_ASKPASS": ap}
    return _SUDO.sub(r"\1sudo -n ", cmd), {}


def shell_result(raw: bytes, code: int | None, why: str = "") -> dict:
    """The comando tool's result from a command's whole output, its exit code, and why it was stopped (if it was)."""
    out = decode_output(raw).replace("\r\n", "\n")
    out = "\n".join(ln.split("\r")[-1] for ln in out.split("\n")).strip()  # progress bars: their last state
    if why:
        return R(f"{why} Salida parcial: {out[-1500:]}", False)
    return R(f"(código {code})\n{out[-5000:]}" if out else f"(código {code}, sin salida)", code == 0)


def _oem() -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        return f"cp{ctypes.windll.kernel32.GetOEMCP()}"
    except Exception:  # noqa: BLE001
        return None


def decode_output(raw: bytes) -> str:
    """UTF-8, else (line by line) the console's code page: on Windows PowerShell prints UTF-8 while classic tools
    (ipconfig, ping...) still print in the OEM code page, both in one output. A UTF-8 BOM is dropped."""
    raw = raw.removeprefix(b"\xef\xbb\xbf")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    oem = _oem()
    out = []
    for ln in raw.split(b"\n"):
        try:
            out.append(ln.decode("utf-8"))
        except UnicodeDecodeError:
            out.append(ln.decode(oem or "utf-8", errors="ignore" if oem is None else "replace"))
    return "\n".join(out)


def last_line(raw: bytes) -> str:
    """The last non-empty line of a command's output; a progress bar redraws with \\r, so its newest state."""
    for ln in reversed(re.split(r"[\r\n]+", decode_output(raw))):
        ln = " ".join(ln.split())
        if ln:
            return ln[:90]
    return ""
