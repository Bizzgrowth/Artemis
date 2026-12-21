"""More native adapters, same contract as nativos.ACCIONES (nativos merges this table at the end of its import):
services whose official remote MCP server does not admit a desktop app without a secret, reached by their REST API
with a personal key the user pastes once (Asana personal access token, HubSpot service key, Figma personal access
token), and Spotify (OAuth + PKCE with BizzGrowth's public client id, no secret).

Each function gets (c: nativos.Ctx, a: dict) and returns short text for the model, ids first."""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse

from .nativos import LIM, Ctx, _local, _n, _req
from .red import ErrorConector, explica, pedir


# ------------------------------------------------------------------ Asana (personal access token, Bearer)
AS = "https://app.asana.com/api/1.0"


def _as(c: Ctx, method: str, path: str, **kw):
    j = c.json(method, AS + path, que="Asana", **kw)
    return j.get("data") if isinstance(j, dict) else j


def _as_espacio(c: Ctx, a: dict) -> str:
    w = str(a.get("workspace") or a.get("espacio") or "").strip()
    if w.isdigit():
        return w
    ws = _as(c, "GET", "/workspaces", params={"limit": 100}) or []
    if not ws:
        raise ErrorConector("Tu cuenta de Asana no tiene espacios de trabajo.")
    if w:
        for x in ws:
            if w.lower() in str(x.get("name", "")).lower():
                return x["gid"]
        raise ErrorConector(f"No encontré el espacio «{w}» en Asana.")
    return ws[0]["gid"]


def _as_proyecto(c: Ctx, a: dict, espacio: str) -> str:
    p = str(a.get("proyecto") or "").strip()
    if not p or p.isdigit():
        return p
    for x in _as(c, "GET", "/projects", params={"workspace": espacio, "archived": "false", "limit": 100,
                                                  "opt_fields": "name"}) or []:
        if p.lower() in str(x.get("name", "")).lower():
            return x["gid"]
    raise ErrorConector(f"No encontré el proyecto «{p}» en Asana.")


def _as_linea(t: dict) -> str:
    pr = ", ".join(str(p.get("name", "")) for p in t.get("projects") or [] if p.get("name"))
    return " · ".join(x for x in (t.get("gid", ""), t.get("name", ""), f"vence {t['due_on']}" if t.get("due_on")
                                  else "", pr, "hecha" if t.get("completed") else "") if x)


def as_espacios(c: Ctx, a: dict) -> str:
    ws = _as(c, "GET", "/workspaces", params={"limit": _n(a, "max", 20, 100)}) or []
    return "\n".join(f"{w.get('gid')} · {w.get('name', '')}" for w in ws) or "Sin espacios de trabajo."


def as_tareas(c: Ctx, a: dict) -> str:
    ts = _as(c, "GET", "/tasks", params={"assignee": "me", "workspace": _as_espacio(c, a), "completed_since": "now",
                                         "limit": _n(a, "max", 20, 100),
                                         "opt_fields": "name,due_on,completed,projects.name"}) or []
    return "\n".join(_as_linea(t) for t in ts) or "Sin tareas pendientes asignadas a ti."


def as_buscar(c: Ctx, a: dict) -> str:
    ts = _as(c, "GET", f"/workspaces/{_as_espacio(c, a)}/typeahead", params={
        "resource_type": "task", "query": _req(a, "q", "buscar", "texto"), "count": _n(a, "max", 10, 100),
        "opt_fields": "name,due_on,completed,projects.name"}) or []
    return "\n".join(_as_linea(t) for t in ts) or "Sin resultados."


def as_leer(c: Ctx, a: dict) -> str:
    gid = _req(a, "id", "tarea")
    t = _as(c, "GET", f"/tasks/{gid}", params={
        "opt_fields": "name,notes,completed,due_on,assignee.name,projects.name,permalink_url"}) or {}
    ss = _as(c, "GET", f"/tasks/{gid}/stories", params={"opt_fields": "type,text,created_by.name,created_at",
                                                        "limit": 100}) or []
    out = [_as_linea(t), f"asignada a {(t.get('assignee') or {}).get('name', 'nadie')} · {t.get('permalink_url', '')}",
           (t.get("notes") or "")[:2500]]
    out += [f"— {(s.get('created_by') or {}).get('name', '')} {_local(s.get('created_at', ''))}".rstrip() +
            f": {(s.get('text') or '')[:600]}" for s in ss if s.get("type") == "comment"][-8:]
    return "\n".join(x for x in out if x)[:LIM]


def as_proyectos(c: Ctx, a: dict) -> str:
    ps = _as(c, "GET", "/projects", params={"workspace": _as_espacio(c, a), "archived": "false",
                                            "limit": _n(a, "max", 30, 100), "opt_fields": "name"}) or []
    return "\n".join(f"{p.get('gid')} · {p.get('name', '')}" for p in ps) or "Sin proyectos."


def as_crear(c: Ctx, a: dict) -> str:
    esp = _as_espacio(c, a)
    d = {"name": _req(a, "titulo", "nombre"), "workspace": esp, "assignee": "me"}
    if a.get("notas") or a.get("texto"):
        d["notes"] = str(a.get("notas") or a.get("texto"))
    if a.get("fecha"):
        d["due_on"] = str(a["fecha"])[:10]
    pr = _as_proyecto(c, a, esp)
    if pr:
        d["projects"] = [pr]
    t = _as(c, "POST", "/tasks", json_body={"data": d}) or {}
    return f"Tarea creada: {t.get('gid', '')} · {t.get('name', d['name'])}"


def as_completar(c: Ctx, a: dict) -> str:
    t = _as(c, "PUT", f"/tasks/{_req(a, 'id', 'tarea')}", json_body={"data": {"completed": True}}) or {}
    return f"Hecha: {t.get('name', '')}".strip()


def as_comentar(c: Ctx, a: dict) -> str:
    s = _as(c, "POST", f"/tasks/{_req(a, 'id', 'tarea')}/stories", json_body={"data": {"text": _req(a, "texto")}}) or {}
    return f"Comentario publicado ({s.get('gid', '')})."


# ------------------------------------------------------------------ HubSpot (service key, Bearer; CRM objects API)
HS = "https://api.hubapi.com"
HSV = "2026-09"  # date-based API version (HubSpot supports each for 18 months)
HS_TIPOS = {
    "contactos": ("contacts", ["firstname", "lastname", "email", "phone", "company"]),
    "empresas": ("companies", ["name", "domain", "city", "phone"]),
    "negocios": ("deals", ["dealname", "amount", "dealstage", "closedate"]),
}
HS_ALIAS = {"contacto": "contactos", "contact": "contactos", "contacts": "contactos", "empresa": "empresas",
            "company": "empresas", "companies": "empresas", "negocio": "negocios", "deal": "negocios",
            "deals": "negocios", "oportunidades": "negocios"}


def _hs_tipo(a: dict) -> tuple[str, list[str]]:
    t = str(a.get("tipo") or "contactos").strip().lower()
    t = HS_ALIAS.get(t, t)
    if t not in HS_TIPOS:
        raise ErrorConector("tipo: contactos, empresas o negocios.")
    return HS_TIPOS[t]


def _hs_linea(o: dict, props: list[str]) -> str:
    p = o.get("properties") or {}
    return " · ".join([str(o.get("id", ""))] + [str(p[k]) for k in props if p.get(k)])


def hs_buscar(c: Ctx, a: dict) -> str:
    obj, props = _hs_tipo(a)
    n = _n(a, "max", 10, 100)
    q = str(a.get("q") or a.get("buscar") or "").strip()
    if q:
        j = c.json("POST", f"{HS}/crm/objects/{HSV}/{obj}/search", que="HubSpot",
                   json_body={"query": q, "limit": n, "properties": props})
    else:
        j = c.json("GET", f"{HS}/crm/objects/{HSV}/{obj}", que="HubSpot",
                   params={"limit": n, "properties": ",".join(props), "archived": "false"})
    return "\n".join(_hs_linea(o, props) for o in j.get("results") or []) or "Sin resultados."


def hs_leer(c: Ctx, a: dict) -> str:
    obj, props = _hs_tipo(a)
    j = c.json("GET", f"{HS}/crm/objects/{HSV}/{obj}/{_req(a, 'id')}", que="HubSpot",
               params={"properties": ",".join(props + ["createdate", "lastmodifieddate"])})
    p = j.get("properties") or {}
    return "\n".join([f"id {j.get('id', '')}"] + [f"{k}: {v}" for k, v in p.items() if v not in (None, "")])[:LIM]


def hs_crear_contacto(c: Ctx, a: dict) -> str:
    props = {"email": _req(a, "email", "correo")}
    for k, campo in (("nombre", "firstname"), ("apellido", "lastname"), ("telefono", "phone"), ("empresa", "company")):
        if a.get(k):
            props[campo] = str(a[k])
    j = c.json("POST", f"{HS}/crm/objects/{HSV}/contacts", que="HubSpot", json_body={"properties": props})
    return f"Contacto creado: {j.get('id', '')} · {props['email']}"


def hs_nota(c: Ctx, a: dict) -> str:
    cid = _req(a, "contacto", "id")
    ahora = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    j = c.json("POST", f"{HS}/crm/objects/{HSV}/notes", que="HubSpot", json_body={
        "properties": {"hs_note_body": _req(a, "texto"), "hs_timestamp": ahora},
        "associations": [{"to": {"id": cid}, "types": [{"associationCategory": "HUBSPOT_DEFINED",
                                                         "associationTypeId": 202}]}]})  # 202 = note → contact
    return f"Nota añadida al contacto {cid} ({j.get('id', '')})."


# ------------------------------------------------------------------ Figma (personal access token: X-Figma-Token)
FG = "https://api.figma.com"


def _fg(c: Ctx, method: str, path: str, params: dict | None = None, json_body=None):
    u = c.url(FG + path)
    if params:
        u += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    r = pedir(method, u, json_body=json_body, headers={"X-Figma-Token": c._token()})
    if not r.ok:
        raise ErrorConector(explica(r, "Figma"))
    return r.json()


def _fg_archivo(v: str) -> str:
    """The file key from a Figma link (figma.com/design/<key>/…) or the key itself."""
    m = re.search(r"figma\.com/(?:file|design|proto|board|slides|make)/([A-Za-z0-9]+)", v or "")
    return m.group(1) if m else str(v or "").strip()


def fg_yo(c: Ctx, a: dict) -> str:
    j = _fg(c, "GET", "/v1/me")
    return f"{j.get('handle', '')} ({j.get('email', '')})"


def fg_archivo(c: Ctx, a: dict) -> str:
    j = _fg(c, "GET", f"/v1/files/{_fg_archivo(_req(a, 'archivo', 'id', 'url'))}", {"depth": 2})
    out = [f"{j.get('name', '')} · modificado {_local(j.get('lastModified', ''))} · {j.get('editorType', '')}"]
    for pg in ((j.get("document") or {}).get("children") or [])[:20]:
        hijos = pg.get("children") or []
        out.append(f"Página «{pg.get('name', '')}» ({len(hijos)}): " + ", ".join(
            f"{h.get('id')} {h.get('name', '')}" for h in hijos[:25]))
    return "\n".join(out)[:LIM]


def fg_comentarios(c: Ctx, a: dict) -> str:
    j = _fg(c, "GET", f"/v1/files/{_fg_archivo(_req(a, 'archivo', 'id', 'url'))}/comments")
    cs = [x for x in j.get("comments") or [] if a.get("todos") or not x.get("resolved_at")]
    return "\n".join(" · ".join(v for v in (x.get("id", ""), (x.get("user") or {}).get("handle", ""),
                                           _local(x.get("created_at", ""))) if v) + f": {(x.get('message') or '')[:400]}"
                     for x in cs[-_n(a, 'max', 20, 100):]) or "Sin comentarios abiertos."


def fg_comentar(c: Ctx, a: dict) -> str:
    body = {"message": _req(a, "texto")}
    if a.get("responde_a"):
        body["comment_id"] = str(a["responde_a"])
    j = _fg(c, "POST", f"/v1/files/{_fg_archivo(_req(a, 'archivo', 'id', 'url'))}/comments", json_body=body)
    return f"Comentario publicado ({j.get('id', '')})."


def fg_exportar(c: Ctx, a: dict) -> str:
    fmt = str(a.get("formato") or "png").lower()
    if fmt not in ("png", "jpg", "svg", "pdf"):
        raise ErrorConector("formato: png, jpg, svg o pdf.")
    j = _fg(c, "GET", f"/v1/images/{_fg_archivo(_req(a, 'archivo', 'url'))}", {
        "ids": _req(a, "nodos", "ids", "id"), "format": fmt, "scale": a.get("escala") or None})
    if j.get("err"):
        raise ErrorConector(f"Figma: {j['err']}")
    return "\n".join(f"{k}: {v}" for k, v in (j.get("images") or {}).items()) or "Figma no devolvió imágenes."


def fg_proyectos(c: Ctx, a: dict) -> str:
    t = re.search(r"team/(\d+)", str(a.get("equipo") or ""))
    team = t.group(1) if t else _req(a, "equipo")
    j = _fg(c, "GET", f"/v1/teams/{team}/projects")
    return "\n".join(f"{p.get('id')} · {p.get('name', '')}" for p in j.get("projects") or []) or "Sin proyectos."


def fg_archivos(c: Ctx, a: dict) -> str:
    j = _fg(c, "GET", f"/v1/projects/{_req(a, 'proyecto', 'id')}/files")
    return "\n".join(f"{f.get('key')} · {f.get('name', '')} · {_local(f.get('last_modified', ''))}"
                     for f in j.get("files") or []) or "Sin archivos."


# ------------------------------------------------------------------ Spotify (OAuth + PKCE, Web API)
SP = "https://api.spotify.com/v1"
SP_TIPOS = {"cancion": "track", "canción": "track", "track": "track", "artista": "artist", "artist": "artist",
            "album": "album", "álbum": "album", "lista": "playlist", "playlist": "playlist"}


def _sp(c: Ctx, method: str, path: str, **kw):
    r = c.pedir(method, SP + path, **kw)
    if r.status == 204:
        return {}
    if r.ok:
        return r.json()
    j = r.json() if r.body else {}
    razon = str(((j.get("error") or {}) if isinstance(j, dict) else {}).get("reason") or "")
    if razon == "NO_ACTIVE_DEVICE" or (r.status == 404 and path.startswith("/me/player")):
        raise ErrorConector("Spotify: no hay ningún dispositivo activo. Abre Spotify (en el equipo o el móvil) y "
                            "vuelve a pedirlo.")
    if razon == "PREMIUM_REQUIRED" or (r.status == 403 and path.startswith("/me/player")):
        raise ErrorConector("Spotify: controlar la reproducción por su API necesita Spotify Premium.")
    raise ErrorConector(explica(r, "Spotify"))


def _sp_item(x: dict) -> str:
    if not x:
        return ""
    quien = ", ".join(ar.get("name", "") for ar in x.get("artists") or [])
    return " · ".join(v for v in (x.get("uri", ""), x.get("name", ""), quien) if v)


def sp_sonando(c: Ctx, a: dict) -> str:
    j = _sp(c, "GET", "/me/player/currently-playing")
    if not j or not j.get("item"):
        return "No suena nada en Spotify."
    return ("Sonando: " if j.get("is_playing") else "En pausa: ") + _sp_item(j["item"])


def sp_buscar(c: Ctx, a: dict) -> str:
    tipo = SP_TIPOS.get(str(a.get("tipo") or "cancion").lower(), "track")
    j = _sp(c, "GET", "/search", params={"q": _req(a, "q", "buscar"), "type": tipo, "limit": _n(a, "max", 5, 10)})
    items = (j.get(tipo + "s") or {}).get("items") or []
    return "\n".join(_sp_item(x) for x in items if x) or "Sin resultados."


def sp_reproducir(c: Ctx, a: dict) -> str:
    uri = str(a.get("uri") or "").strip()
    q = str(a.get("q") or a.get("buscar") or "").strip()
    if not uri and q:
        tipo = SP_TIPOS.get(str(a.get("tipo") or "cancion").lower(), "track")
        items = (_sp(c, "GET", "/search", params={"q": q, "type": tipo, "limit": 1}).get(tipo + "s") or {}).get(
            "items") or []
        if not items or not items[0]:
            return f"No encontré «{q}» en Spotify."
        uri = items[0]["uri"]
    body = None
    if uri.startswith("spotify:track:"):
        body = {"uris": [uri]}
    elif uri:
        body = {"context_uri": uri}
    _sp(c, "PUT", "/me/player/play", json_body=body if body is not None else {})
    return f"Reproduciendo {uri}." if uri else "Reanudado."


def sp_pausar(c: Ctx, a: dict) -> str:
    _sp(c, "PUT", "/me/player/pause", json_body={})
    return "En pausa."


def sp_siguiente(c: Ctx, a: dict) -> str:
    _sp(c, "POST", "/me/player/next", json_body={})
    return "Siguiente."


def sp_anterior(c: Ctx, a: dict) -> str:
    _sp(c, "POST", "/me/player/previous", json_body={})
    return "Anterior."


def sp_listas(c: Ctx, a: dict) -> str:
    j = _sp(c, "GET", "/me/playlists", params={"limit": _n(a, "max", 20, 50)})
    return "\n".join(f"{p.get('uri')} · {p.get('name', '')} · {(p.get('tracks') or p.get('items') or {}).get('total', '')}"
                     for p in j.get("items") or [] if p) or "Sin listas."


# ------------------------------------------------------------------ the table (merged into nativos.ACCIONES)
ACCIONES: dict[str, dict[str, tuple]] = {
    "asana": {
        "espacios": ("lectura", as_espacios, "max", "tus espacios de trabajo"),
        "tareas": ("lectura", as_tareas, "workspace?, max", "tus tareas pendientes"),
        "buscar": ("lectura", as_buscar, "q, workspace?, max", "busca tareas"),
        "leer": ("lectura", as_leer, "id", "tarea con comentarios"),
        "proyectos": ("lectura", as_proyectos, "workspace?, max", "proyectos"),
        "crear": ("cuenta_cambio", as_crear, "titulo, notas?, fecha? (AAAA-MM-DD), proyecto?, workspace?",
                  "crea una tarea (asignada a ti)"),
        "completar": ("cuenta_cambio", as_completar, "id", "marca hecha"),
        "comentar": ("enviar", as_comentar, "id, texto", "comenta en una tarea"),
    },
    "hubspot": {
        "buscar": ("lectura", hs_buscar, "tipo? (contactos|empresas|negocios), q?, max", "busca en el CRM"),
        "leer": ("lectura", hs_leer, "id, tipo?", "ficha de un registro"),
        "crear_contacto": ("cuenta_cambio", hs_crear_contacto, "email, nombre?, apellido?, telefono?, empresa?",
                           "crea un contacto"),
        "nota": ("cuenta_cambio", hs_nota, "contacto (id), texto", "añade una nota a un contacto"),
    },
    "figma": {
        "yo": ("lectura", fg_yo, "", "tu cuenta"),
        "archivo": ("lectura", fg_archivo, "archivo (enlace o clave)", "páginas y marcos de un archivo"),
        "comentarios": ("lectura", fg_comentarios, "archivo, todos?, max", "comentarios abiertos"),
        "comentar": ("enviar", fg_comentar, "archivo, texto, responde_a?", "comenta en un archivo"),
        "exportar": ("lectura", fg_exportar, "archivo, nodos (ids), formato? (png|jpg|svg|pdf), escala?",
                     "enlaces de imagen de unos nodos"),
        "proyectos": ("lectura", fg_proyectos, "equipo (id o enlace del equipo)", "proyectos de un equipo"),
        "archivos": ("lectura", fg_archivos, "proyecto (id)", "archivos de un proyecto"),
    },
    "spotify": {
        "sonando": ("lectura", sp_sonando, "", "qué suena"),
        "buscar": ("lectura", sp_buscar, "q, tipo? (cancion|artista|album|lista), max", "busca en Spotify"),
        "reproducir": ("cuenta_cambio", sp_reproducir, "uri? | q, tipo?", "reproduce (sin args: reanuda)"),
        "pausar": ("cuenta_cambio", sp_pausar, "", "pausa"),
        "siguiente": ("cuenta_cambio", sp_siguiente, "", "siguiente"),
        "anterior": ("cuenta_cambio", sp_anterior, "", "anterior"),
        "listas": ("lectura", sp_listas, "max", "tus listas"),
    },
}
