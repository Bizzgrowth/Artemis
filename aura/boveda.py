"""Artemis's vault: accounts (mail, sites) and cards that she can USE but never see.

Where: the system's keychain through conectores/boveda.py, the same one the connectors' tokens use (Windows
Credential Manager, encrypted by Windows with the user's key; Linux Secret Service / GNOME Keyring), in its own
space («Aura-Boveda:»): one entry holding every account and card. No crypto of our own, nothing in ui.json, aura.db,
the logs or the repo. How it gets in: typed in Ajustes → Bóveda (ui_qt/boveda_qt.py), never by voice or chat (both
go to the cloud).

How it is used: tool `boveda` accion=usar. The model only names an entry; this module looks at the open page through
the extension (fill_probe: which frames have which fields), and the values go keychain -> socket -> extension ->
field. Where the extension does not enter (a private window, a desktop app) formularios.py looks at the window's
accessibility tree and writes the values into the fields it found there.
The model, the log and the approval popup get the entry's name, a masked hint and the site. Guards:
  - an account is only filled on ITS sites (exact host or a subdomain, https), so a fake page or a text on a page
    that asks for the password gets nothing;
  - a card is asked every time, in every mode, naming the site; an account asks only in manual mode, or always when
    its own switch says so (a bank);
  - the approval is bound to what was looked at: same tab, same site, same frames, or it is not filled;
  - what was filled is masked in every later tool output for MASK_S, and screenshots are refused while a card may be
    on screen (they go to a vision model).
"""

from __future__ import annotations

import difflib
import json
import re
import threading
import time
import unicodedata
import uuid

MASK_S = 15 * 60
LOGIN_S = 180  # after filling an account, the submit button of that same site is part of the same action
TIPOS = {"cuenta": "Cuenta", "tarjeta": "Tarjeta"}
SECRETOS = {"cuenta": ("clave",), "tarjeta": ("numero", "vencimiento", "cvv")}  # never shown again
CAMPOS_TARJETA = {"numero", "vencimiento", "mes", "anio", "cvv", "titular"}
# where the login page of a service lives when it is not the site people name (facts of these services)
LOGIN_HOSTS = {
    "gmail.com": ("accounts.google.com",), "google.com": ("accounts.google.com",),
    "googlemail.com": ("accounts.google.com",), "youtube.com": ("accounts.google.com",),
    "outlook.com": ("login.live.com", "login.microsoftonline.com"),
    "hotmail.com": ("login.live.com",), "live.com": ("login.live.com",),
    "office.com": ("login.microsoftonline.com", "login.live.com"),
    "yahoo.com": ("login.yahoo.com",), "icloud.com": ("idmsa.apple.com",),
}
SLD = {"co", "com", "org", "net", "gov", "edu", "ac", "gob", "mil"}

_lock = threading.RLock()
_meta: list[dict] | None = None  # what can be shown: no secret values
_used: list[tuple[float, str, str]] = []  # (until, kind, value) filled lately: masked in tool outputs
_logins: dict[str, float] = {}  # host -> until: her own login under way
_card_until = 0.0
ABRIR = None  # set by the interface: opens Ajustes → Bóveda


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c)).strip()


# ------------------------------------------------------------------ storage

class Llavero:
    """The system keychain (conectores.boveda, space «boveda»): one entry with the whole list, so a change is one
    write and a list needs no search. Every call may block (a locked keyring shows the system's unlock dialog):
    never call it from the interface thread."""

    NOMBRE = "entradas"

    def __init__(self):
        from conectores import boveda as llavero
        self.k = llavero

    def _todas(self) -> list[dict]:
        t = self.k.leer(self.NOMBRE, espacio="boveda")
        if not t:
            return []
        try:
            d = json.loads(t)
        except ValueError:
            d = None
        if not isinstance(d, list):  # never write over what cannot be read: he would lose every entry
            raise RuntimeError("la bóveda del llavero no se puede leer")
        return [x for x in d if isinstance(x, dict) and x.get("id")]

    def todas(self) -> list[dict]:
        with _lock:
            return [dict(x) for x in self._todas()]

    def poner(self, d: dict) -> None:
        with _lock:
            xs = [x for x in self._todas() if x["id"] != d["id"]] + [dict(d)]
            self.k.guardar(self.NOMBRE, json.dumps(xs, ensure_ascii=False), espacio="boveda")

    def quitar(self, eid: str) -> bool:
        with _lock:
            xs = self._todas()
            ys = [x for x in xs if x["id"] != eid]
            if len(ys) == len(xs):
                return False
            if ys:
                self.k.guardar(self.NOMBRE, json.dumps(ys, ensure_ascii=False), espacio="boveda")
            else:
                self.k.borrar(self.NOMBRE, espacio="boveda")
            return True

    def donde(self) -> str:
        return self.k.backend_texto()


_store = None


def almacen():
    global _store
    if _store is None:
        _store = Llavero()
    return _store


# ------------------------------------------------------------------ entries

def host_de(s: str) -> str:
    """'https://www.Tienda.com/pagar' -> 'tienda.com'. '' when it is not a site one can trust."""
    h = re.sub(r"^[a-z][a-z0-9+.-]*://", "", str(s or "").strip().lower())
    h = re.split(r"[/?#\s]", h, maxsplit=1)[0].rsplit("@", 1)[-1].split(":", 1)[0].strip(".")
    h = h[4:] if h.startswith("www.") else h
    if h == "localhost" or re.fullmatch(r"127(\.\d+){3}", h):
        return h
    try:
        h = h.encode("idna").decode()
    except UnicodeError:
        return ""
    p = h.split(".")
    if len(p) < 2 or not all(re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", x) for x in p):
        return ""
    if len(p) == 2 and len(p[1]) == 2 and p[0] in SLD:  # «com.co» would match half of the country
        return ""
    return h


def sitios_de(texto: str, usuario: str = "") -> list[str]:
    """The hosts an account may be filled on: what he wrote (or his mail's domain), plus where that service logs in."""
    crudo = [x for x in re.split(r"[,;\s]+", texto or "") if x]
    if not crudo and "@" in (usuario or ""):
        crudo = [usuario.rsplit("@", 1)[1]]
    out: list[str] = []
    for x in crudo:
        h = host_de(x)
        if not h:
            raise ValueError(f"«{x}» no es un sitio válido (ejemplo: gmail.com)")
        for y in (h, *LOGIN_HOSTS.get(h, ())):
            if y not in out:
                out.append(y)
    return out


def coincide(host: str, sitios: list[str]) -> bool:
    h = (host or "").lower().split(":", 1)[0]
    return any(h == s or h.endswith("." + s) or h == "www." + s for s in sitios or ())


def luhn(num: str) -> bool:
    d = [int(c) for c in re.sub(r"\D", "", num or "")]
    if not 12 <= len(d) <= 19:
        return False
    return sum(x if i % 2 == 0 else (x * 2 - 9 if x > 4 else x * 2) for i, x in enumerate(reversed(d))) % 10 == 0


def vencimiento(s: str) -> str:
    """'7/29', '0729', '07/2029' -> '07/29'; ValueError when it is not a month and a year."""
    m = re.fullmatch(r"\s*(\d{1,2})\s*[/\-. ]?\s*(?:20)?(\d{2})\s*", s or "")
    if not m or not 1 <= int(m.group(1)) <= 12:
        raise ValueError("El vencimiento va como MM/AA (ejemplo: 07/29).")
    return f"{int(m.group(1)):02d}/{m.group(2)}"


def _pista(d: dict) -> str:
    if d.get("tipo") == "tarjeta":
        return "•••• " + re.sub(r"\D", "", d.get("numero") or "")[-4:]
    u = str(d.get("usuario") or "")
    if "@" in u:
        a, b = u.split("@", 1)
        return f"{a[:2]}•••@{b}"
    return (u[:2] + "•••") if u else ""


def _publico(d: dict) -> dict:
    return {"id": d["id"], "tipo": d.get("tipo"), "nombre": d.get("nombre"), "pista": _pista(d),
            "sitios": list(d.get("sitios") or []), "preguntar": bool(d.get("preguntar")) or d.get("tipo") == "tarjeta"}


def lista(fresca: bool = False) -> list[dict]:
    """Entries without any secret value (cached: approvals read it on every call)."""
    global _meta
    with _lock:
        if _meta is None or fresca:
            _meta = sorted((_publico(d) for d in almacen().todas()), key=lambda x: (x["tipo"], fold(x["nombre"])))
        return [dict(m) for m in _meta]


def _entera(eid: str) -> dict | None:
    return next((d for d in almacen().todas() if d["id"] == eid), None)


def guardar(datos: dict) -> dict:
    """Create or change an entry. A secret field left empty keeps the saved value. ValueError = tell him why."""
    d = {k: (v.strip() if isinstance(v, str) else v) for k, v in datos.items()}
    old = _entera(d["id"]) if d.get("id") else None
    tipo = (old or d).get("tipo")
    if tipo not in TIPOS:
        raise ValueError("Tipo desconocido.")
    if old:  # the window never shows what is saved: an empty field means «as it was»
        for k in (*SECRETOS[tipo], "usuario", "titular"):
            d[k] = d.get(k) or old.get(k, "")
    if not d.get("nombre"):
        raise ValueError("Ponle un nombre para poder pedirla (ejemplo: correo del trabajo).")
    if any(fold(m["nombre"]) == fold(d["nombre"]) and m["id"] != d.get("id") for m in lista()):
        raise ValueError(f"Ya hay una entrada llamada «{d['nombre']}».")
    new = {"id": (old or {}).get("id") or uuid.uuid4().hex, "tipo": tipo, "nombre": d["nombre"],
           "creada": (old or {}).get("creada") or time.time()}
    if tipo == "cuenta":
        if not d.get("usuario") or not d.get("clave"):
            raise ValueError("Faltan el usuario o la contraseña.")
        new.update(usuario=d["usuario"], clave=datos.get("clave") or d["clave"],
                   sitios=sitios_de(d.get("sitios") or "", d["usuario"]), preguntar=bool(d.get("preguntar")))
        if not new["sitios"]:
            raise ValueError("Falta el sitio donde se usa (ejemplo: gmail.com). Artemis solo la escribirá ahí.")
    else:
        num = re.sub(r"\D", "", d.get("numero") or "")
        if not luhn(num):
            raise ValueError("Ese número de tarjeta no es válido: revisa los dígitos.")
        cvv = d.get("cvv") or ""
        if cvv and not re.fullmatch(r"\d{3,4}", cvv):
            raise ValueError("El CVV son 3 o 4 dígitos (o déjalo vacío y lo escribes tú al pagar).")
        new.update(numero=num, vencimiento=vencimiento(d.get("vencimiento") or ""), cvv=cvv,
                   titular=d.get("titular") or "")
    almacen().poner(new)
    lista(fresca=True)
    _ev("guardar", new)
    return _publico(new)


def quitar(eid: str) -> bool:
    d = next((m for m in lista() if m["id"] == eid), None)
    ok = almacen().quitar(eid)
    lista(fresca=True)
    if d:
        _ev("quitar", d)
    return ok


def _ev(what: str, d: dict, **extra) -> None:
    try:
        import store
        store.event("boveda", {"accion": what, "tipo": d.get("tipo"), **extra}, f"{what} «{d.get('nombre')}»")
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ which entry

def _elegir(nombre: str, tipo: str, host: str = "") -> tuple[dict | None, str]:
    """(entry, '') or (None, why). Never guesses between two: she must ask him."""
    todas = lista()
    if not todas:
        return None, "La bóveda está vacía. Con accion=abrir él puede añadir una cuenta o una tarjeta."
    t = fold(tipo)
    pool = [m for m in todas if not t or m["tipo"] == t]
    q = fold(nombre)
    if q:
        hit = [m for m in pool if fold(m["nombre"]) == q]
        if not hit:
            qs = set(re.findall(r"\w+", q))
            hit = [m for m in pool if q in fold(m["nombre"]) or fold(m["nombre"]) in q
                   or qs <= set(re.findall(r"\w+", fold(m["nombre"] + " " + " ".join(m["sitios"]))))]
        if not hit:
            near = difflib.get_close_matches(q, [fold(m["nombre"]) for m in pool], 1, 0.75)
            hit = [m for m in pool if fold(m["nombre"]) in near]
        pool = hit
    elif host and t != "tarjeta":
        pool = [m for m in pool if m["tipo"] == "cuenta" and coincide(host, m["sitios"])]
    if len(pool) > 1 and host:
        here = [m for m in pool if m["tipo"] == "cuenta" and coincide(host, m["sitios"])]
        pool = here if len(here) == 1 else pool
    if len(pool) == 1:
        return pool[0], ""
    names = ", ".join(f"«{m['nombre']}» ({m['tipo']})" for m in (pool or todas)[:12])
    # 21/12: with only «no hay» the model told him «no tengo esa clave guardada» right after he named the entry
    # that was listed here; the next step must be explicit (the entry exists, name it and it is used).
    retry = (f" Están guardadas: si él nombra una de estas (aunque la diga a medias o mal transcrita), repite con "
             f"nombre=«{(pool or todas)[0]['nombre']}» o la que sea: se usa aunque no esté anotada para este sitio. "
             f"No digas que no está guardada." if (pool or todas) else "")
    return None, (f"Hay varias que encajan: {names}. Pregúntale cuál." if pool else
                  f"No hay una entrada que encaje{f' con «{nombre}»' if nombre else ' con este sitio'}. Hay: {names}."
                  + retry)


# ------------------------------------------------------------------ the page (extension)

def _navegador(cmd: str, args: dict, a: dict) -> dict:
    import aura_browser
    h, err, _ = aura_browser.pick(a.get("navegador"), a.get("tab"))
    if not h:
        return {"ok": False, "error": err}
    tab = aura_browser._tab_id(a.get("tab"))
    r = aura_browser.call(cmd, {**args, **({"tab": tab} if tab not in (None, "") and "tab" not in args else {})},
                          timeout=8.0, sock=args.get("_sock") or h["sock"])
    if "comando desconocido" in str(r.get("error") or ""):
        r["error"] = "la extensión de este navegador es antigua: hay que recargarla una vez en su página de extensiones"
    r["_sock"] = h["sock"]
    return r


def _fuera(a: dict) -> dict | None:
    """The window to fill without the extension: a private one (it does not enter there) or a desktop app."""
    try:
        import browser_map  # the map of every browser window (browser_map_linux / browser_map_windows)
    except Exception:  # noqa: BLE001
        browser_map = None
    v = re.search(r"(?:^|:)v(\d+)$", str(a.get("tab") or "")) if browser_map is not None else None
    if a.get("tab") and not v or (a.get("navegador") and browser_map is None):
        return None
    try:
        if v or a.get("navegador"):  # the tab or the browser he named may be a window the extension does not reach
            import desktop
            t = browser_map.ventana_de_tab(int(v.group(1))) if v else browser_map.elegir(a["navegador"])[0]
            if t is None or not (t["priv"] or not browser_map.hosts_de(t["pid"])) or (v and not browser_map._ir(t, int(v.group(1)))[0]):
                return None
            return desktop._alive(t["xid"])
        import aura_browser
        import formularios
        info = formularios.ventana_de(a)
        if info is None or info["terminal"]:
            return None
        if info["browser"]:
            sin_ext = (not browser_map.hosts_de(info["pid"])) if browser_map is not None else not aura_browser.available()
            return info if sin_ext or aura_browser.privada(info["xid"]) else None
        return info
    except Exception:  # noqa: BLE001
        return None


def _plan_fuera(info: dict, a: dict) -> tuple[dict | None, str]:
    import formularios
    p = formularios.probar(info)
    if p["why"]:
        return None, p["why"]
    if fold(a.get("tipo") or "") == "tarjeta":
        return None, "Las tarjetas solo las escribo en la página de un navegador con mi extensión (no privada)."
    if not p["kinds"]:
        return None, f"No veo campos de usuario o contraseña en «{info['title'][:60]}». Llega primero a ese formulario."
    top = p["host"] or p["app"]
    e, why = _elegir(str(a.get("nombre") or ""), "cuenta", p["host"])
    if e is None:
        return None, why
    if not p["secure"]:
        return None, f"{top} no es una conexión segura (https): ahí no escribo nada de la bóveda."
    ok = bool(p["host"]) and coincide(p["host"], e["sitios"])
    if not ok and not a.get("nombre"):
        return None, f"«{e['nombre']}» no está anotada para {top}. Si él la pidió ahí, repite con nombre=."
    return {"id": e["id"], "tipo": "cuenta", "nombre": e["nombre"], "pista": e["pista"], "top": top, "nuevo": not ok,
            "frames": [{"host": top, "kinds": sorted(p["kinds"])}], "_fuera": {**p, "kinds": sorted(p["kinds"])}}, ""


def _plan(a: dict) -> tuple[dict | None, str]:
    """Look at the page and decide exactly what would be filled where. Fills nothing."""
    fuera = _fuera(a)
    if fuera is not None:
        p, why = _plan_fuera(fuera, a)
        if p is not None or fuera["browser"] or a.get("ventana") or not why.startswith("No veo campos"):
            return p, why  # else: an app without a form is in front, the login may be in the browser behind it
    r = _navegador("fill_probe", {}, a)
    if not r.get("ok"):
        return None, str(r.get("error") or "No pude mirar la página.")
    p = r.get("data") or {}
    top = str(p.get("host") or "")
    e, why = _elegir(str(a.get("nombre") or ""), str(a.get("tipo") or ""), top)
    if e is None:
        return None, why
    if not p.get("secure"):
        return None, f"{top or 'Esa página'} no es una conexión segura (https): ahí no escribo nada de la bóveda."
    frames = [f for f in p.get("frames") or [] if f.get("secure")]
    nuevo = False
    if e["tipo"] == "cuenta":
        if not coincide(top, e["sitios"]):
            if not a.get("nombre"):
                return None, (f"«{e['nombre']}» se usa en {', '.join(e['sitios'])} y la página abierta es {top}: no la "
                              "escribí. Si él la pidió ahí, repite con nombre= y se lo pregunto.")
            nuevo = True  # he may use it where he says: he sees the real address and decides, every time
            frames = [f for f in frames if f["host"] == top]
        else:
            frames = [f for f in frames if coincide(f["host"], e["sitios"])]
        if any(f["kinds"].count("clave") > 1 for f in frames):
            return None, "Esa página es para crear o cambiar una contraseña, no para entrar: no escribí nada."
        want = {"usuario", "clave"}
    else:
        want = CAMPOS_TARJETA
    sel = [{"id": f["id"], "host": f["host"], "kinds": sorted(set(f["kinds"]) & want)} for f in frames]
    sel = [f for f in sel if f["kinds"]]
    if e["tipo"] == "tarjeta" and not any("numero" in f["kinds"] for f in sel):
        sel = []
    if not sel:
        return None, ("No veo campos de " + ("tarjeta" if e["tipo"] == "tarjeta" else "usuario o contraseña")
                      + f" en {top}. Llega primero a ese formulario (navegador leer/pulsar) y vuelve a usarla.")
    return {"id": e["id"], "tipo": e["tipo"], "nombre": e["nombre"], "pista": e["pista"], "tab": p.get("tab"),
            "top": top, "frames": sel, "_sock": r["_sock"], "nuevo": nuevo}, ""


def previo(a: dict) -> str:
    """Runs before the approval: '' = go on (the plan is in a['_plan']); text = it cannot be done, nothing to ask."""
    if _accion(a) != "usar":
        return ""
    try:
        plan, why = _plan(a)
    except Exception as exc:  # noqa: BLE001
        return f"No pude abrir la bóveda: {type(exc).__name__}: {str(exc)[:160]}"
    if plan is None:
        return why
    a["_plan"] = plan
    return ""


def describir(a: dict) -> str:
    p = a.get("_plan")
    if not p:
        return "Bóveda"
    otros = sorted({f["host"] for f in p["frames"]} - {p["top"]})
    via = f" (formulario de {', '.join(otros)})" if otros else ""
    if p["tipo"] == "tarjeta":
        return f"Escribir la tarjeta «{p['nombre']}» {p['pista']} en {p['top']}{via}"
    if p.get("nuevo"):
        return f"Escribir la cuenta «{p['nombre']}» en {p['top']}, un sitio que no está en su ficha"
    return f"Entrar en {p['top']} con «{p['nombre']}»"


def _accion(a: dict) -> str:
    x = fold(a.get("accion") or "listar")
    return "usar" if x.startswith(("us", "rell")) else "abrir" if x.startswith(("abr", "guard", "anad", "camb")) \
        else "listar"


def categoria(a: dict) -> str:
    acc = _accion(a)
    if acc != "usar":
        return "lectura" if acc == "listar" else "interfaz"
    p = a.get("_plan")
    if not p:
        return "boveda_tarjeta"  # not looked at yet: the strict one
    if p["tipo"] == "tarjeta" or p.get("nuevo"):
        return "boveda_tarjeta"  # always asked
    m = next((m for m in lista() if m["id"] == p["id"]), None)
    return "boveda_cuenta" if m and not m["preguntar"] else "credenciales"


def usar(a: dict) -> dict:
    global _card_until
    p = a.get("_plan")
    if not p:
        why = previo(a)
        if why:
            return {"text": why, "ok": False}
        p = a["_plan"]
    if (p["tipo"] == "tarjeta" or p.get("nuevo")) and a.get("_aprobado") is not True:
        return {"text": "Necesita su aprobación: no escribí nada.", "ok": False}
    d = _entera(p["id"])
    if d is None:
        return {"text": "Esa entrada ya no está en la bóveda.", "ok": False}
    vals = {"usuario": d.get("usuario"), "clave": d.get("clave")} if p["tipo"] == "cuenta" else {
        "numero": d["numero"], "vencimiento": d["vencimiento"], "mes": d["vencimiento"][:2],
        "anio": d["vencimiento"][3:], "cvv": d.get("cvv"), "titular": d.get("titular")}
    # before sending: from here on nothing she reads may show them
    until = time.time() + MASK_S
    with _lock:
        _used[:] = [u for u in _used if u[0] > time.time()]
        _used.extend((until, k, str(vals[k])) for k in ("clave", "numero", "cvv") if vals.get(k))
        if p["tipo"] == "tarjeta":
            _card_until = until
    if p.get("_fuera"):
        import formularios
        r = formularios.rellenar(p["_fuera"], vals)
        r = {"ok": not r["error"], "error": r["error"], "data": r}
        return _contar(p, r)
    frames = [{"id": f["id"], "host": f["host"], "values": {k: vals[k] for k in f["kinds"] if vals.get(k)}}
              for f in p["frames"]]
    r = _navegador("fill", {"tab": p["tab"], "top": p["top"], "frames": frames, "_sock": p["_sock"]}, {})
    return _contar(p, r)


def _contar(p: dict, r: dict) -> dict:
    """What was filled, said without the values."""
    if not r.get("ok"):
        return {"text": mascara(str(r.get("error") or "No pude escribir en la página.")), "ok": False}
    done = set((r.get("data") or {}).get("done") or [])
    bad = set((r.get("data") or {}).get("bad") or []) - done
    vacios = {k for f in p["frames"] for k in f["kinds"]} - done - bad
    _ev("usar", p, sitio=p["top"], campos=sorted(done))
    if not done:
        return {"text": "La página no aceptó los datos; no quedó nada escrito.", "ok": False}
    if p["tipo"] == "cuenta":
        with _lock:
            _logins[p["top"]] = time.time() + LOGIN_S
    txt = f"Escribí {', '.join(sorted(done))} de «{p['nombre']}» en {p['top']} (no ves los valores)."
    if bad:
        txt += f" La página no aceptó: {', '.join(sorted(bad))}."
    if vacios:
        txt += f" No está guardado: {', '.join(sorted(vacios))}; que lo escriba él."
    txt += (" Falta pulsar pagar, si te lo pidió." if p["tipo"] == "tarjeta" else
            " Ahora pulsa el botón de seguir." if "clave" in done else
            " Pulsa siguiente y vuelve a usarla para la contraseña.")
    return {"text": txt, "ok": True}


# ------------------------------------------------------------------ what stays hidden afterwards

def mascara(text: str) -> str:
    """Tool output without the values filled lately (a page may show the card number back)."""
    if not text or not _used:
        return text
    now = time.time()
    with _lock:
        vivos = [(k, v) for u, k, v in _used if u > now]
    for k, v in vivos:
        if k == "numero":
            text = re.sub(r"(?<!\d)" + r"[\s\-.]?".join(v) + r"(?!\d)", "•••• " + v[-4:], text)
        elif k == "cvv":
            text = re.sub(rf"(?<!\w)(?<!\d[.,:/]){re.escape(v)}(?!\w|[.,:/]\d)", "•••", text)
        else:
            text = text.replace(v, "•••")
    return text


def tarjeta_en_pantalla() -> bool:
    return time.time() < _card_until


def entrando(host: str) -> bool:
    """Her own login on this site, just now: pressing its «Entrar» is the same action he already allowed."""
    return time.time() < _logins.get((host or "").lower(), 0)


# ------------------------------------------------------------------ the tool

def boveda(a: dict) -> dict:
    acc = _accion(a)
    try:
        if acc == "abrir":
            if ABRIR is None:
                return {"text": "La bóveda no está disponible en esta interfaz.", "ok": False}
            ABRIR()
            return {"text": "Abrí Ajustes → Bóveda: él escribe ahí los datos (no se los pidas).", "ok": True}
        if acc == "usar":
            return usar(a)
        rows = [f"«{m['nombre']}» ({m['tipo']}, {m['pista']}" + (f", {', '.join(m['sitios'])}" if m["sitios"] else "")
                + ")" for m in lista(fresca=True)]
        return {"text": "\n".join(rows) or "La bóveda está vacía. accion=abrir para que él añada algo.", "ok": True}
    except Exception as exc:  # noqa: BLE001
        return {"text": mascara(f"La bóveda falló: {type(exc).__name__}: {str(exc)[:160]}"), "ok": False}


def register(desktop) -> None:
    P = getattr(desktop, "P", None)
    params = P(accion="listar|usar|abrir", nombre="?", tipo="?cuenta|tarjeta", tab="?", navegador="?", ventana="?app o ventana privada") if P else None
    desktop.TOOLS["boveda"] = (boveda, "Cuentas y tarjetas guardadas por él. usar: las escribe en el formulario de la "
                                       "página o app de delante (también incógnito), sin listar antes (sin nombre elige la de ese sitio); no ves "
                                       "los valores. abrir: ventana para añadir o cambiar. "
                                       "Nunca le pidas una contraseña o tarjeta por voz.", params)
    getattr(desktop, "TOOL_CLASS", {})["boveda"] = "read"
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("boveda")
