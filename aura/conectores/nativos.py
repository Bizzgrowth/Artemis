"""Native adapters for services without a usable remote MCP server: a few high-value actions each, called through
their REST APIs (Google, Microsoft Graph, GitHub, Render, Vercel) or the local disk (Obsidian).

ACCIONES[adaptador][accion] = (categoría de riesgo, función, parámetros, descripción). The category is one of
tasks.CATEGORIES (lectura, cuenta_cambio, enviar, papelera, borrado_permanente, descarga, archivos…); categoria()
refines it by the arguments (an event with guests sends invitations). Each function gets (c: Ctx, a: dict) and
returns the text for the model (short; ids first so the next call can use them)."""

from __future__ import annotations

import base64
import concurrent.futures
import datetime as dt
import difflib
import email.message
import email.utils
import html
import json
import os
import re
import time
import unicodedata
import urllib.parse
from pathlib import Path

from . import codigos
from .red import ErrorConector, Resp, explica, pedir

LIM = 6000


class Ctx:
    """What an action needs: authenticated HTTP (token refreshed by nucleo) and the service's local settings."""

    cancelar = None  # the task's «para» (engine), for actions that wait (codigo)

    def __init__(self, svc: dict, token_fn=None, ajustes: dict | None = None, renovar_fn=None, base: dict | None = None):
        self.svc = svc
        self._token = token_fn
        self._renovar = renovar_fn
        self.ajustes = ajustes or {}
        self.base = base or {}  # test hook: {"https://gmail.googleapis.com": "http://127.0.0.1:port"}

    def url(self, u: str) -> str:
        for real, falso in self.base.items():
            if u.startswith(real):
                return falso + u[len(real):]
        return u

    def pedir(self, method: str, url: str, *, params=None, json_body=None, data=None, headers=None,
              auth: str = "Bearer") -> Resp:
        u = self.url(url)
        if params:
            u += ("&" if "?" in u else "?") + urllib.parse.urlencode(
                {k: v for k, v in params.items() if v is not None and v != ""}, doseq=True)
        for intento in (0, 1):
            h = dict(headers or {})
            if self._token is not None:
                h["Authorization"] = f"{auth} {self._token()}"
            r = pedir(method, u, json_body=json_body, data=data, headers=h)
            if r.status == 401 and intento == 0 and self._renovar is not None:
                self._renovar()  # the access token was refused before its time: refresh once
                continue
            return r
        return r

    def json(self, method: str, url: str, que: str = "", **kw):
        r = self.pedir(method, url, **kw)
        if not r.ok:
            raise ErrorConector(explica(r, que or self.svc.get("nombre", "")))
        return r.json()


# ------------------------------------------------------------------ helpers
def _n(a: dict, k: str, d: int, hi: int = 50) -> int:
    try:
        return max(1, min(hi, int(a.get(k) or d)))
    except (TypeError, ValueError):
        return d


def _req(a: dict, *ks: str) -> str:
    for k in ks:
        v = a.get(k)
        if v not in (None, ""):
            return str(v)
    raise ErrorConector(f"Falta «{ks[0]}».")


def _lista(v) -> list[str]:
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r"[;,]", str(v or "")) if x.strip()]


def _texto_html(s: str) -> str:
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>|</h\d>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def _cuando(v: str) -> dt.datetime:
    """«2026-12-21 10:00», «2026-12-21T10:00», ISO with offset; local time when no offset."""
    s = str(v or "").strip().replace(" ", "T", 1)
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        raise ErrorConector(f"No entendí la fecha «{v}» (usa AAAA-MM-DD HH:MM).") from None
    return d if d.tzinfo else d.astimezone()


def _es_dia(v: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v or "").strip()))


def _local(s: str) -> str:
    """An API timestamp shown in the user's local time, short."""
    if not s:
        return ""
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return s[:16]


def _descargas() -> Path:
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        import rutas
        d = getattr(rutas, "DOWNLOADS", None)
        if d:
            return Path(d)
    except Exception:  # noqa: BLE001
        pass
    try:
        import subprocess
        x = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=2).stdout.strip()
        if x:
            return Path(x)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.home() / "Downloads" if (Path.home() / "Downloads").exists() else Path.home() / "Descargas"


def _guardar(nombre: str, datos: bytes, carpeta: str = "") -> Path:
    d = Path(carpeta).expanduser() if carpeta else _descargas()
    d.mkdir(parents=True, exist_ok=True)
    limpio = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nombre).strip() or "archivo"
    f = d / limpio
    i = 1
    while f.exists():
        f = d / f"{Path(limpio).stem} ({i}){Path(limpio).suffix}"
        i += 1
    f.write_bytes(datos)
    return f


def _paralelo(fn, items, n: int = 8) -> list:
    with concurrent.futures.ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(fn, items))


# ------------------------------------------------------------------ Gmail
GM = "https://gmail.googleapis.com/gmail/v1/users/me"


def _mime(a: dict, original: dict | None = None) -> str:
    m = email.message.EmailMessage()
    para = _lista(a.get("para"))
    if original is None and not para:
        raise ErrorConector("Falta «para» (correo del destinatario).")
    hdr = {h["name"].lower(): h["value"] for h in (original or {}).get("payload", {}).get("headers", [])}
    if original is not None:
        para = para or [hdr.get("reply-to") or hdr.get("from", "")]
        asunto = hdr.get("subject", "")
        m["Subject"] = asunto if asunto.lower().startswith("re:") else f"Re: {asunto}"
        if hdr.get("message-id"):
            m["In-Reply-To"] = hdr["message-id"]
            m["References"] = (hdr.get("references", "") + " " + hdr["message-id"]).strip()
    else:
        m["Subject"] = str(a.get("asunto") or "")
    m["To"] = ", ".join(para)
    if a.get("cc"):
        m["Cc"] = ", ".join(_lista(a["cc"]))
    if not str(a.get("texto") or "").strip():
        raise ErrorConector("Falta «texto» (el cuerpo del correo).")
    m.set_content(str(a["texto"]))
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


def _gm_cabeceras(msg: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}


_DIR = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_AVISADAS: dict[str, float] = {}  # address -> when it was named as doubtful: only then «confirmada» counts
_ESCRITAS: dict[str, tuple[float, set]] = {}  # account -> (when, addresses he wrote to before today)


def _suena(t: str) -> str:
    """How an address sounds, roughly: what a transcriber confuses (y/i, c/k/q, v/b, z/s, a mute h) is one letter."""
    t = unicodedata.normalize("NFD", t.lower())
    t = re.sub(r"[^a-z0-9]", "", t).replace("h", "")
    t = t.translate(str.maketrans("yckqvz", "ikkkbs"))
    return re.sub(r"(.)\1+", r"\1", t)


def _parecida(x: str, otras) -> str:
    """The address among `otras` that sounds like x, or ""."""
    u, _, d = x.lower().partition("@")
    mejor, p = "", 0.0
    for o in otras:
        ou, _, od = o.partition("@")
        if o == x.lower() or difflib.SequenceMatcher(None, _suena(d), _suena(od)).ratio() < 0.8:
            continue
        r = difflib.SequenceMatcher(None, _suena(u), _suena(ou)).ratio()
        if r > p:
            mejor, p = o, r
    return mejor if p >= 0.8 else ""


def _gm_escritas(c: Ctx) -> set:
    cta = str(c.ajustes.get("usuario") or "")
    t, dirs = _ESCRITAS.get(cta, (0.0, set()))
    if time.time() - t < 900:
        return dirs
    j = c.json("GET", f"{GM}/messages", params={"q": "in:sent older_than:1d", "maxResults": 200})
    dirs = {cta.lower()} if cta else set()

    def para(m):
        return c.json("GET", f"{GM}/messages/{m['id']}", params={"format": "metadata", "metadataHeaders": ["To", "Cc"]})
    for m in _paralelo(para, j.get("messages") or []):
        h = _gm_cabeceras(m)
        dirs |= {x.lower() for x in _DIR.findall(f"{h.get('to', '')} {h.get('cc', '')}")}
    _ESCRITAS[cta] = (time.time(), dirs)
    return dirs


def _gm_destino(c: Ctx, a: dict) -> None:
    """A dictated address is easily misheard and a mail cannot be called back (two tests went to
    strangers). An address with no mail before today that SOUNDS like one he writes to is not used: the known one
    is named, and «confirmada» sends to the new one when it really is another."""
    si = str(a.get("confirmada") or "").strip().lower() in ("si", "sí", "true", "1")
    for x in [y.lower() for y in _DIR.findall(f"{a.get('para') or ''} {a.get('cc') or ''}")]:
        if si and time.time() - _AVISADAS.get(x, 0) < 900:
            continue
        try:
            j = c.json("GET", f"{GM}/messages", params={"q": f"{{from:{x} to:{x}}} older_than:1d", "maxResults": 1})
            if j.get("messages"):
                continue
            otra = _parecida(x, _gm_escritas(c))
        except ErrorConector:
            continue  # the check never stops a mail by itself
        if otra:
            _AVISADAS[x] = time.time()
            raise ErrorConector(
                f"No hice nada: {x} no aparece en su correo y suena igual que {otra}, a la que sí ha escrito. Lo más "
                f"probable es que se oyera mal: usa {otra}. Solo si él dejó claro que es otra persona, repite con "
                f"confirmada=si.")


def gm_buscar(c: Ctx, a: dict) -> str:
    q = str(a.get("q") or a.get("buscar") or "in:inbox")
    j = c.json("GET", f"{GM}/messages", params={"q": q, "maxResults": _n(a, "max", 8, 25)})
    ids = [m["id"] for m in j.get("messages") or []]
    if not ids:
        return f"Ningún correo para «{q}»."

    def meta(i):
        return c.json("GET", f"{GM}/messages/{i}", params={"format": "metadata",
                                                            "metadataHeaders": ["From", "To", "Subject", "Date"]})
    out = []
    for m in _paralelo(meta, ids):
        h = _gm_cabeceras(m)
        nl = " · NO LEÍDO" if "UNREAD" in (m.get("labelIds") or []) else ""
        if "SENT" in (m.get("labelIds") or []):  # a copy in «sent» is not a mail that arrived
            nl += f" · ENVIADO desde esta cuenta a {h.get('to', '')[:80]} (salió; si llegó no se ve desde aquí)"
        fecha = ""
        try:
            fecha = email.utils.parsedate_to_datetime(h.get("date", "")).astimezone().strftime("%d/%m %H:%M")
        except (TypeError, ValueError):
            pass
        out.append(f"{m['id']} · {fecha} · {h.get('from', '')[:60]} · {h.get('subject', '')[:90]}{nl}\n"
                   f"   {html.unescape(m.get('snippet', ''))[:140]}")
    return "\n".join(out)


def gm_contar(c: Ctx, a: dict) -> str:
    """How many: unread in the inbox exactly (the inbox label's counters: one call, no message read), else Gmail's
    estimate for a search. «¿cuántos correos sin leer tengo?» must not be answered by counting a page of 8."""
    q = " ".join(str(a.get("q") or a.get("buscar") or "").split())
    if _fold_q(q) in ("", "is:unread", "is:unread in:inbox", "in:inbox is:unread", "label:unread",
                      "label:inbox is:unread"):
        j = c.json("GET", f"{GM}/labels/INBOX")
        return (f"Sin leer en la bandeja de entrada: {j.get('messagesUnread', 0)} correos "
                f"({j.get('threadsUnread', 0)} conversaciones) de {j.get('messagesTotal', 0)}.")
    j = c.json("GET", f"{GM}/messages", params={"q": q, "maxResults": 500, "fields": "resultSizeEstimate,"
                                                                                       "nextPageToken,messages/id"})
    n = len(j.get("messages") or [])
    if j.get("nextPageToken"):
        return f"Más de {n} correos para «{q}» (Gmail estima {j.get('resultSizeEstimate', n)})."
    return f"{n} correos para «{q}»."


def _fold_q(q: str) -> str:
    return " ".join(q.lower().split())


def _gm_cuerpo(p: dict) -> tuple[str, list[str]]:
    texto, htmls, adj = [], [], []

    def walk(x):
        mt = x.get("mimeType", "")
        if x.get("filename"):
            adj.append(x["filename"])
        data = (x.get("body") or {}).get("data")
        if data and not x.get("filename"):
            raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            (texto if mt == "text/plain" else htmls if mt == "text/html" else texto).append(raw)
        for sub in x.get("parts") or []:
            walk(sub)
    walk(p)
    return ("\n".join(texto).strip() or _texto_html("\n".join(htmls))), adj


def gm_leer(c: Ctx, a: dict) -> str:
    i = _req(a, "id")
    m = c.json("GET", f"{GM}/messages/{i}", params={"format": "full"})
    h = _gm_cabeceras(m)
    cuerpo, adj = _gm_cuerpo(m.get("payload") or {})
    cab = (f"De: {h.get('from', '')}\nPara: {h.get('to', '')}\nFecha: {h.get('date', '')}\n"
           f"Asunto: {h.get('subject', '')}\nHilo: {m.get('threadId', '')}")
    if adj:
        cab += "\nAdjuntos: " + ", ".join(adj)
    return (cab + "\n\n" + cuerpo)[:LIM]


def _cancelado(c: Ctx) -> bool:
    f = getattr(c, "cancelar", None)
    return bool(f is not None and f())


def gm_codigo(c: Ctx, a: dict) -> str:
    """The newest verification code e-mailed in the last «minutos» (by «de»: the service or sender), waiting for it up
    to «espera» s. Only the code, its sender and age come back (see codigos.py), never the mail."""
    de = str(a.get("de") or a.get("servicio") or "").strip()
    w = codigos.claves_de(de)

    def buscar(desde: float):
        q = f"after:{int(desde)}" + (f" {{from:{w[0]} subject:{w[0]}}}" if w else "")
        j = c.json("GET", f"{GM}/messages", params={"q": q, "maxResults": 10})
        for i in [m["id"] for m in j.get("messages") or []][:8]:
            m = c.json("GET", f"{GM}/messages/{i}", params={"format": "full"})
            ts = int(m.get("internalDate") or 0) / 1000
            if ts and ts < desde:
                continue
            h = _gm_cabeceras(m)
            if not codigos.del_servicio(de, h.get("from", ""), h.get("subject", "")):
                continue
            code = codigos.extraer(h.get("subject", ""), _gm_cuerpo(m.get("payload") or {})[0])
            if code:
                return code, h.get("from", ""), ts or None
        return None
    return codigos.esperar(buscar, a, lambda: _cancelado(c))


def gm_borrador(c: Ctx, a: dict) -> str:
    _gm_destino(c, a)
    orig = None
    msg = {}
    if a.get("responde_a"):
        orig = c.json("GET", f"{GM}/messages/{a['responde_a']}", params={"format": "metadata"})
        msg["threadId"] = orig.get("threadId")
    msg["raw"] = _mime(a, orig)
    j = c.json("POST", f"{GM}/drafts", json_body={"message": msg})
    return f"Borrador guardado (id {j.get('id')}). Para enviarlo: accion=enviar, args={{\"borrador\": \"{j.get('id')}\"}}."


def gm_enviar(c: Ctx, a: dict) -> str:
    if a.get("borrador"):
        j = c.json("POST", f"{GM}/drafts/send", json_body={"id": str(a["borrador"])})
    else:
        _gm_destino(c, a)
        j = c.json("POST", f"{GM}/messages/send", json_body={"raw": _mime(a)})
    a_quien = f" a {', '.join(_lista(a.get('para')))}" if a.get("para") else ""
    return f"Enviado{a_quien} (id {j.get('id')}). Salió de su cuenta; si llegó no se ve desde aquí."


def gm_responder(c: Ctx, a: dict) -> str:
    i = _req(a, "id")
    orig = c.json("GET", f"{GM}/messages/{i}", params={"format": "metadata"})
    j = c.json("POST", f"{GM}/messages/send", json_body={"raw": _mime(a, orig), "threadId": orig.get("threadId")})
    return f"Respuesta enviada (id {j.get('id')})."


LOTE = 1000  # Gmail's own limit of one batchModify
TOPE = 5000  # mails moved by one order; it says so if there are more


def _gm_ids(c: Ctx, q: str, tope: int = TOPE) -> tuple[list[str], bool]:
    """The ids of every mail of a search, and whether there are more than «tope»."""
    ids, pag = [], None
    while len(ids) < tope and not _cancelado(c):
        j = c.json("GET", f"{GM}/messages", params={"q": q, "maxResults": 500, "fields": "nextPageToken,messages/id",
                                                    **({"includeSpamTrash": "true"} if re.search(r"\bin:(spam|trash)\b", q) else {}),
                                                    **({"pageToken": pag} if pag else {})})
        ids += [m["id"] for m in j.get("messages") or []]
        pag = j.get("nextPageToken")
        if not pag:
            return ids, False
    return ids[:tope], True


def _gm_mover(c: Ctx, a: dict, pon: list, quita: list) -> tuple[int, bool]:
    """id | ids | q: those mails, in as few calls as Gmail allows (one by one it took a minute for 40)."""
    mas = False
    if a.get("q"):
        ids, mas = _gm_ids(c, str(a["q"]))
    else:
        ids = _lista(a.get("ids") or _req(a, "id", "ids"))
    n = 0
    for k in range(0, len(ids), LOTE):
        if _cancelado(c):
            return n, True
        r = c.pedir("POST", f"{GM}/messages/batchModify",
                    json_body={"ids": ids[k:k + LOTE], "addLabelIds": pon, "removeLabelIds": quita})
        if not r.ok:
            raise ErrorConector((f"Ya van {n}; después: " if n else "") + explica(r, "Gmail"))
        n += len(ids[k:k + LOTE])
    return n, mas


def gm_papelera(c: Ctx, a: dict) -> str:
    n, mas = _gm_mover(c, a, ["TRASH"], ["INBOX"])
    if not n:
        return "Ningún correo coincide: no moví nada."
    return (f"{n} a la papelera de Gmail (30 días para recuperarlos: accion=recuperar con lo mismo; con q, añádele "
            "in:trash)." + (" Quedan más: repítelo para seguir." if mas else ""))


def gm_recuperar(c: Ctx, a: dict) -> str:
    n, mas = _gm_mover(c, a, ["INBOX"], ["TRASH"])
    return f"{n} de vuelta en la bandeja." + (" Quedan más: repítelo." if mas else "")


def gm_leido(c: Ctx, a: dict) -> str:
    c.json("POST", f"{GM}/messages/{_req(a, 'id')}/modify", json_body={"removeLabelIds": ["UNREAD"]})
    return "Marcado como leído."


# ------------------------------------------------------------------ Google Calendar
CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def _ev_hora(e: dict) -> str:
    s = e.get("start") or {}
    return s.get("date") or _local(s.get("dateTime", ""))


def cal_proximos(c: Ctx, a: dict) -> str:
    ahora = dt.datetime.now(dt.timezone.utc)
    j = c.json("GET", CAL, params={"timeMin": ahora.isoformat(), "timeMax": (ahora + dt.timedelta(
        days=_n(a, "dias", 7, 366))).isoformat(), "singleEvents": "true", "orderBy": "startTime",
        "maxResults": _n(a, "max", 15, 50), "q": a.get("q")})
    ev = j.get("items") or []
    if not ev:
        return "No hay eventos en ese plazo."
    return "\n".join(f"{e.get('id')} · {_ev_hora(e)} · {e.get('summary', '(sin título)')}"
                     + (f" · {e['location'][:50]}" if e.get("location") else "") for e in ev)


def _rango(a: dict) -> tuple[dict, dict]:
    ini = _req(a, "inicio")
    if _es_dia(ini):
        fin = a.get("fin") or (dt.date.fromisoformat(ini) + dt.timedelta(days=1)).isoformat()
        return {"date": ini}, {"date": str(fin)}
    d0 = _cuando(ini)
    d1 = _cuando(a["fin"]) if a.get("fin") else d0 + dt.timedelta(minutes=_n(a, "minutos", 60, 1440))
    return {"dateTime": d0.isoformat()}, {"dateTime": d1.isoformat()}


def cal_crear(c: Ctx, a: dict) -> str:
    s, e = _rango(a)
    body = {"summary": _req(a, "titulo"), "start": s, "end": e}
    if a.get("descripcion"):
        body["description"] = str(a["descripcion"])
    if a.get("lugar"):
        body["location"] = str(a["lugar"])
    inv = _lista(a.get("invitados"))
    if inv:
        body["attendees"] = [{"email": x} for x in inv]
    j = c.json("POST", CAL, json_body=body, params={"sendUpdates": "all" if inv else "none"})
    return f"Evento creado (id {j.get('id')}): {_ev_hora(j)} {j.get('summary', '')}" + (
        f"; invitaciones enviadas a {', '.join(inv)}" if inv else "")


def cal_borrar(c: Ctx, a: dict) -> str:
    r = c.pedir("DELETE", f"{CAL}/{_req(a, 'id')}")
    if not r.ok and r.status != 410:
        raise ErrorConector(explica(r, "Calendar"))
    return "Evento borrado (queda en la papelera de Calendar 30 días)."


# ------------------------------------------------------------------ Google Drive / Docs / Sheets
DRV = "https://www.googleapis.com/drive/v3/files"
EXPORT = {"application/vnd.google-apps.document": ("text/plain", "application/pdf", ".pdf"),
          "application/vnd.google-apps.spreadsheet": ("text/csv", "application/vnd.openxmlformats-officedocument"
                                                                  ".spreadsheetml.sheet", ".xlsx"),
          "application/vnd.google-apps.presentation": ("text/plain", "application/pdf", ".pdf")}


def drv_buscar(c: Ctx, a: dict) -> str:
    t = str(a.get("q") or a.get("nombre") or "").replace("\\", "\\\\").replace("'", "\\'")
    q = "trashed=false" + (f" and (name contains '{t}' or fullText contains '{t}')" if t else "")
    j = c.json("GET", DRV, params={"q": q, "pageSize": _n(a, "max", 10, 50), "orderBy": None if t else
                                   "modifiedTime desc", "fields": "files(id,name,mimeType,modifiedTime)"})
    fs = j.get("files") or []
    if not fs:
        return "No encontré archivos."
    return "\n".join(f"{f['id']} · {f['name']} · {f['mimeType'].rsplit('.', 1)[-1].rsplit('/', 1)[-1]} · "
                     f"{_local(f.get('modifiedTime', ''))}" for f in fs)


def drv_leer(c: Ctx, a: dict) -> str:
    i = _req(a, "id")
    m = c.json("GET", f"{DRV}/{i}", params={"fields": "id,name,mimeType,size"})
    mt = m.get("mimeType", "")
    if mt in EXPORT:
        r = c.pedir("GET", f"{DRV}/{i}/export", params={"mimeType": EXPORT[mt][0]})
    elif mt.startswith("text/") or mt in ("application/json", "application/xml"):
        r = c.pedir("GET", f"{DRV}/{i}", params={"alt": "media"})
    else:
        return f"«{m.get('name')}» es {mt}: no es texto. Usa accion=descargar."
    if not r.ok:
        raise ErrorConector(explica(r, "Drive"))
    return f"{m.get('name')}:\n{r.text()[:LIM]}"


def drv_descargar(c: Ctx, a: dict) -> str:
    i = _req(a, "id")
    m = c.json("GET", f"{DRV}/{i}", params={"fields": "id,name,mimeType"})
    mt, nombre = m.get("mimeType", ""), m.get("name", "archivo")
    if mt in EXPORT:
        r = c.pedir("GET", f"{DRV}/{i}/export", params={"mimeType": EXPORT[mt][1]})
        nombre += EXPORT[mt][2]
    else:
        r = c.pedir("GET", f"{DRV}/{i}", params={"alt": "media"})
    if not r.ok:
        raise ErrorConector(explica(r, "Drive"))
    f = _guardar(nombre, r.body, str(a.get("carpeta") or ""))
    return f"Descargado en {f}"


def docs_leer(c: Ctx, a: dict) -> str:
    d = c.json("GET", f"https://docs.googleapis.com/v1/documents/{_req(a, 'id')}")
    out = []
    for blk in (d.get("body") or {}).get("content") or []:
        for el in (blk.get("paragraph") or {}).get("elements") or []:
            out.append((el.get("textRun") or {}).get("content", ""))
    return f"{d.get('title', '')}:\n" + "".join(out)[:LIM]


def docs_crear(c: Ctx, a: dict) -> str:
    titulo = _req(a, "titulo")
    meta = json.dumps({"name": titulo, "mimeType": "application/vnd.google-apps.document"})
    limite = "aura" + os.urandom(8).hex()
    cuerpo = (f"--{limite}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n--{limite}\r\n"
              f"Content-Type: text/plain; charset=UTF-8\r\n\r\n{a.get('texto') or ''}\r\n--{limite}--").encode()
    j = c.json("POST", "https://www.googleapis.com/upload/drive/v3/files", data=cuerpo,
               params={"uploadType": "multipart", "fields": "id,webViewLink"},
               headers={"Content-Type": f"multipart/related; boundary={limite}"})
    return f"Documento creado (id {j.get('id')}) {j.get('webViewLink', '')}"


def sh_leer(c: Ctx, a: dict) -> str:
    rango = str(a.get("rango") or "A1:Z60")
    j = c.json("GET", f"https://sheets.googleapis.com/v4/spreadsheets/{_req(a, 'id')}/values/"
                      f"{urllib.parse.quote(rango)}")
    filas = j.get("values") or []
    return (f"{j.get('range', rango)}:\n" + "\n".join(" | ".join(map(str, f)) for f in filas))[:LIM] if filas \
        else "Rango vacío."


def sh_anadir(c: Ctx, a: dict) -> str:
    f = a.get("filas")
    if isinstance(f, str):
        f = [[x.strip() for x in fila.split(",")] for fila in f.split(";") if fila.strip()]
    if not f:
        raise ErrorConector("Falta «filas» (lista de filas, o «a,b;c,d»).")
    rango = str(a.get("rango") or "A1")
    j = c.json("POST", f"https://sheets.googleapis.com/v4/spreadsheets/{_req(a, 'id')}/values/"
                       f"{urllib.parse.quote(rango)}:append", params={"valueInputOption": "USER_ENTERED"},
               json_body={"values": f})
    return f"Añadidas {len(f)} filas en {(j.get('updates') or {}).get('updatedRange', rango)}."


# ------------------------------------------------------------------ Google People / Tasks
def ct_buscar(c: Ctx, a: dict) -> str:
    q = str(a.get("q") or a.get("nombre") or "")
    mask = "names,emailAddresses,phoneNumbers"
    if q:
        c.pedir("GET", "https://people.googleapis.com/v1/people:searchContacts", params={"query": "",
                                                                                          "readMask": mask})
        j = c.json("GET", "https://people.googleapis.com/v1/people:searchContacts",
                   params={"query": q, "readMask": mask, "pageSize": _n(a, "max", 10, 30)})
        gente = [r.get("person") or {} for r in j.get("results") or []]
    else:
        j = c.json("GET", "https://people.googleapis.com/v1/people/me/connections",
                   params={"personFields": mask, "pageSize": _n(a, "max", 20, 100), "sortOrder": "LAST_MODIFIED_DESCENDING"})
        gente = j.get("connections") or []
    if not gente:
        return "Ningún contacto."
    out = []
    for p in gente:
        nom = ((p.get("names") or [{}])[0]).get("displayName", "")
        mails = ", ".join(e.get("value", "") for e in p.get("emailAddresses") or [])
        tels = ", ".join(t.get("value", "") for t in p.get("phoneNumbers") or [])
        out.append(" · ".join(x for x in (nom, mails, tels) if x))
    return "\n".join(out)


TK = "https://tasks.googleapis.com/tasks/v1"


def tk_listas(c: Ctx, a: dict) -> str:
    j = c.json("GET", f"{TK}/users/@me/lists")
    return "\n".join(f"{x['id']} · {x.get('title', '')}" for x in j.get("items") or []) or "Sin listas."


def tk_tareas(c: Ctx, a: dict) -> str:
    lista = str(a.get("lista") or "@default")
    j = c.json("GET", f"{TK}/lists/{lista}/tasks", params={"showCompleted": "true" if a.get("todas") else "false",
                                                           "maxResults": _n(a, "max", 30, 100)})
    it = j.get("items") or []
    return "\n".join(f"{t['id']} · {'✓ ' if t.get('status') == 'completed' else ''}{t.get('title', '')}"
                     + (f" · vence {t['due'][:10]}" if t.get("due") else "") for t in it) or "Sin tareas pendientes."


def tk_crear(c: Ctx, a: dict) -> str:
    body = {"title": _req(a, "titulo")}
    if a.get("notas"):
        body["notes"] = str(a["notas"])
    if a.get("fecha"):
        body["due"] = f"{str(a['fecha'])[:10]}T00:00:00.000Z"
    j = c.json("POST", f"{TK}/lists/{a.get('lista') or '@default'}/tasks", json_body=body)
    return f"Tarea creada (id {j.get('id')})."


def tk_completar(c: Ctx, a: dict) -> str:
    c.json("PATCH", f"{TK}/lists/{a.get('lista') or '@default'}/tasks/{_req(a, 'id')}",
           json_body={"status": "completed"})
    return "Tarea completada."


# ------------------------------------------------------------------ Microsoft Graph
MG = "https://graph.microsoft.com/v1.0/me"


def _ms_dest(v) -> list[dict]:
    return [{"emailAddress": {"address": x}} for x in _lista(v)]


def ol_buscar(c: Ctx, a: dict) -> str:
    q = str(a.get("q") or a.get("buscar") or "")
    p = {"$top": _n(a, "max", 10, 25), "$select": "id,subject,from,receivedDateTime,bodyPreview,isRead"}
    if q:
        p["$search"] = f'"{q}"'
        url = f"{MG}/messages"
    else:
        p["$orderby"] = "receivedDateTime desc"
        url = f"{MG}/mailFolders/inbox/messages"
    j = c.json("GET", url, params=p)
    ms = j.get("value") or []
    if not ms:
        return "Ningún correo."
    return "\n".join(f"{m['id']} · {_local(m.get('receivedDateTime', ''))} · "
                     f"{((m.get('from') or {}).get('emailAddress') or {}).get('address', '')} · "
                     f"{(m.get('subject') or '')[:90]}{'' if m.get('isRead') else ' · NO LEÍDO'}\n"
                     f"   {(m.get('bodyPreview') or '')[:140]}" for m in ms)


def ol_leer(c: Ctx, a: dict) -> str:
    m = c.json("GET", f"{MG}/messages/{_req(a, 'id')}", params={
        "$select": "subject,from,toRecipients,receivedDateTime,body,hasAttachments,conversationId"},
        headers={"Prefer": 'outlook.body-content-type="text"'})
    de = ((m.get("from") or {}).get("emailAddress") or {}).get("address", "")
    para = ", ".join((r.get("emailAddress") or {}).get("address", "") for r in m.get("toRecipients") or [])
    return (f"De: {de}\nPara: {para}\nFecha: {_local(m.get('receivedDateTime', ''))}\nAsunto: {m.get('subject', '')}"
            f"{' (con adjuntos)' if m.get('hasAttachments') else ''}\n\n"
            f"{(m.get('body') or {}).get('content', '')}")[:LIM]


def ol_codigo(c: Ctx, a: dict) -> str:
    """Outlook's codigo (as gm_codigo). Untested against a real account until Microsoft is connected."""
    de = str(a.get("de") or a.get("servicio") or "").strip()

    def buscar(desde: float):
        j = c.json("GET", f"{MG}/messages", params={
            "$filter": f"receivedDateTime ge {codigos.utc_iso(desde)}", "$orderby": "receivedDateTime desc",
            "$top": 10, "$select": "subject,from,receivedDateTime,body"},
            headers={"Prefer": 'outlook.body-content-type="text"'})
        for m in (j.get("value") or [])[:8]:
            fr = (m.get("from") or {}).get("emailAddress") or {}
            remitente = f"{fr.get('name', '')} <{fr.get('address', '')}>"
            try:
                ts = dt.datetime.fromisoformat(str(m.get("receivedDateTime") or "").replace("Z", "+00:00")).timestamp()
            except ValueError:
                ts = 0
            if ts and ts < desde:
                continue
            if not codigos.del_servicio(de, remitente, m.get("subject") or ""):
                continue
            cuerpo = (m.get("body") or {}).get("content", "")
            if (m.get("body") or {}).get("contentType", "").lower() == "html":
                cuerpo = _texto_html(cuerpo)
            code = codigos.extraer(m.get("subject") or "", cuerpo)
            if code:
                return code, remitente, ts or None
        return None
    return codigos.esperar(buscar, a, lambda: _cancelado(c))


def _ol_msg(a: dict) -> dict:
    para = _ms_dest(a.get("para"))
    if not para:
        raise ErrorConector("Falta «para».")
    m = {"subject": str(a.get("asunto") or ""), "body": {"contentType": "Text", "content": str(a.get("texto") or "")},
         "toRecipients": para}
    if a.get("cc"):
        m["ccRecipients"] = _ms_dest(a["cc"])
    return m


def ol_borrador(c: Ctx, a: dict) -> str:
    if a.get("responde_a"):
        j = c.json("POST", f"{MG}/messages/{a['responde_a']}/createReply", json_body={"comment": str(a.get("texto") or "")})
    else:
        j = c.json("POST", f"{MG}/messages", json_body=_ol_msg(a))
    return f"Borrador guardado (id {j.get('id')}). Para enviarlo: accion=enviar, args={{\"borrador\": \"{j.get('id')}\"}}."


def ol_enviar(c: Ctx, a: dict) -> str:
    if a.get("borrador"):
        r = c.pedir("POST", f"{MG}/messages/{a['borrador']}/send")
    else:
        r = c.pedir("POST", f"{MG}/sendMail", json_body={"message": _ol_msg(a), "saveToSentItems": True})
    if not r.ok:
        raise ErrorConector(explica(r, "Outlook"))
    return "Enviado."


def ol_responder(c: Ctx, a: dict) -> str:
    r = c.pedir("POST", f"{MG}/messages/{_req(a, 'id')}/reply", json_body={"comment": str(a.get("texto") or "")})
    if not r.ok:
        raise ErrorConector(explica(r, "Outlook"))
    return "Respuesta enviada."


def ol_papelera(c: Ctx, a: dict) -> str:
    c.json("POST", f"{MG}/messages/{_req(a, 'id')}/move", json_body={"destinationId": "deleteditems"})
    return "Movido a Elementos eliminados."


def oc_proximos(c: Ctx, a: dict) -> str:
    ahora = dt.datetime.now(dt.timezone.utc)
    j = c.json("GET", f"{MG}/calendarView", params={
        "startDateTime": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDateTime": (ahora + dt.timedelta(days=_n(a, "dias", 7, 366))).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "$orderby": "start/dateTime", "$top": _n(a, "max", 15, 50), "$select": "id,subject,start,location,isAllDay"},
        headers={"Prefer": 'outlook.timezone="UTC"'})
    ev = j.get("value") or []
    return "\n".join(f"{e['id']} · {_local((e.get('start') or {}).get('dateTime', '') + 'Z')} · "
                     f"{e.get('subject', '')}" for e in ev) or "No hay eventos en ese plazo."


def oc_crear(c: Ctx, a: dict) -> str:
    s, e = _rango(a)

    def utc(x):
        if "date" in x:
            return {"dateTime": f"{x['date']}T00:00:00", "timeZone": "UTC"}
        return {"dateTime": dt.datetime.fromisoformat(x["dateTime"]).astimezone(dt.timezone.utc)
                .strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"}
    body = {"subject": _req(a, "titulo"), "start": utc(s), "end": utc(e), "isAllDay": "date" in s}
    if a.get("descripcion"):
        body["body"] = {"contentType": "Text", "content": str(a["descripcion"])}
    if a.get("lugar"):
        body["location"] = {"displayName": str(a["lugar"])}
    inv = _lista(a.get("invitados"))
    if inv:
        body["attendees"] = [{"emailAddress": {"address": x}, "type": "required"} for x in inv]
    j = c.json("POST", f"{MG}/events", json_body=body)
    return f"Evento creado (id {j.get('id')})" + (f"; invitaciones enviadas a {', '.join(inv)}" if inv else "")


def od_buscar(c: Ctx, a: dict) -> str:
    q = str(a.get("q") or a.get("nombre") or "").replace("'", "''")
    url = f"{MG}/drive/root/search(q='{urllib.parse.quote(q)}')" if q else f"{MG}/drive/recent"
    j = c.json("GET", url, params={"$top": _n(a, "max", 10, 50)})
    fs = j.get("value") or []
    return "\n".join(f"{f['id']} · {f.get('name', '')} · {'carpeta' if 'folder' in f else (f.get('file') or {}).get('mimeType', '')}"
                     f" · {_local(f.get('lastModifiedDateTime', ''))}" for f in fs) or "No encontré archivos."


def od_descargar(c: Ctx, a: dict) -> str:
    i = _req(a, "id")
    m = c.json("GET", f"{MG}/drive/items/{i}", params={"$select": "name"})
    r = c.pedir("GET", f"{MG}/drive/items/{i}/content")
    if not r.ok:
        raise ErrorConector(explica(r, "OneDrive"))
    return f"Descargado en {_guardar(m.get('name', 'archivo'), r.body, str(a.get('carpeta') or ''))}"


def od_leer(c: Ctx, a: dict) -> str:
    i = _req(a, "id")
    m = c.json("GET", f"{MG}/drive/items/{i}", params={"$select": "name,file,size"})
    mt = (m.get("file") or {}).get("mimeType", "")
    if not (mt.startswith("text/") or mt in ("application/json", "application/xml")):
        return f"«{m.get('name')}» es {mt or 'binario'}: usa accion=descargar."
    r = c.pedir("GET", f"{MG}/drive/items/{i}/content")
    if not r.ok:
        raise ErrorConector(explica(r, "OneDrive"))
    return f"{m.get('name')}:\n{r.text()[:LIM]}"


def _todo_lista(c: Ctx, a: dict) -> str:
    if a.get("lista"):
        return str(a["lista"])
    j = c.json("GET", f"{MG}/todo/lists")
    for x in j.get("value") or []:
        if x.get("wellknownListName") == "defaultList":
            return x["id"]
    v = j.get("value") or []
    if not v:
        raise ErrorConector("No hay listas en To Do.")
    return v[0]["id"]


def td_listas(c: Ctx, a: dict) -> str:
    j = c.json("GET", f"{MG}/todo/lists")
    return "\n".join(f"{x['id']} · {x.get('displayName', '')}" for x in j.get("value") or []) or "Sin listas."


def td_tareas(c: Ctx, a: dict) -> str:
    lid = _todo_lista(c, a)
    p = {"$top": _n(a, "max", 30, 100)}
    if not a.get("todas"):
        p["$filter"] = "status ne 'completed'"
    j = c.json("GET", f"{MG}/todo/lists/{lid}/tasks", params=p)
    return "\n".join(f"{t['id']} · {t.get('title', '')}" + (
        f" · vence {(t.get('dueDateTime') or {}).get('dateTime', '')[:10]}" if t.get("dueDateTime") else "")
        for t in j.get("value") or []) or "Sin tareas pendientes."


def td_crear(c: Ctx, a: dict) -> str:
    body = {"title": _req(a, "titulo")}
    if a.get("fecha"):
        body["dueDateTime"] = {"dateTime": f"{str(a['fecha'])[:10]}T00:00:00", "timeZone": "UTC"}
    if a.get("notas"):
        body["body"] = {"content": str(a["notas"]), "contentType": "text"}
    j = c.json("POST", f"{MG}/todo/lists/{_todo_lista(c, a)}/tasks", json_body=body)
    return f"Tarea creada (id {j.get('id')})."


def td_completar(c: Ctx, a: dict) -> str:
    c.json("PATCH", f"{MG}/todo/lists/{_todo_lista(c, a)}/tasks/{_req(a, 'id')}", json_body={"status": "completed"})
    return "Tarea completada."


def on_buscar(c: Ctx, a: dict) -> str:
    p = {"$top": _n(a, "max", 10, 50), "$orderby": "lastModifiedDateTime desc", "$select": "id,title,lastModifiedDateTime"}
    q = str(a.get("q") or "").replace("'", "''")
    if q:
        p["$filter"] = f"contains(tolower(title),'{q.lower()}')"
    j = c.json("GET", f"{MG}/onenote/pages", params=p)
    return "\n".join(f"{x['id']} · {x.get('title', '')} · {_local(x.get('lastModifiedDateTime', ''))}"
                     for x in j.get("value") or []) or "Ninguna página."


def on_leer(c: Ctx, a: dict) -> str:
    r = c.pedir("GET", f"{MG}/onenote/pages/{_req(a, 'id')}/content")
    if not r.ok:
        raise ErrorConector(explica(r, "OneNote"))
    return _texto_html(r.text())[:LIM]


def on_crear(c: Ctx, a: dict) -> str:
    t = html.escape(_req(a, "titulo"))
    cuerpo = "".join(f"<p>{html.escape(p)}</p>" for p in str(a.get("texto") or "").split("\n"))
    doc = f"<!DOCTYPE html><html><head><title>{t}</title></head><body>{cuerpo}</body></html>"
    j = c.json("POST", f"{MG}/onenote/pages", data=doc.encode("utf-8"),
               headers={"Content-Type": "text/html; charset=utf-8"})
    return f"Página creada (id {j.get('id')})."


def tm_chats(c: Ctx, a: dict) -> str:
    j = c.json("GET", f"{MG}/chats", params={"$top": _n(a, "max", 15, 50), "$expand": "members"})
    out = []
    for ch in j.get("value") or []:
        nombres = ", ".join(m.get("displayName") or "" for m in ch.get("members") or [])[:80]
        out.append(f"{ch['id']} · {ch.get('topic') or nombres} · {ch.get('chatType', '')}")
    return "\n".join(out) or "Sin chats."


def tm_leer(c: Ctx, a: dict) -> str:
    j = c.json("GET", f"{MG}/chats/{_req(a, 'chat', 'id')}/messages", params={"$top": _n(a, "max", 15, 50)})
    out = []
    for m in reversed(j.get("value") or []):
        de = (((m.get("from") or {}).get("user")) or {}).get("displayName", "")
        out.append(f"{_local(m.get('createdDateTime', ''))} {de}: {_texto_html((m.get('body') or {}).get('content', ''))[:300]}")
    return "\n".join(out)[:LIM] or "Sin mensajes."


def tm_enviar(c: Ctx, a: dict) -> str:
    c.json("POST", f"{MG}/chats/{_req(a, 'chat', 'id')}/messages",
           json_body={"body": {"contentType": "text", "content": _req(a, "texto")}})
    return "Mensaje enviado en Teams."


AZ = "https://management.azure.com"


def az_suscripciones(c: Ctx, a: dict) -> str:
    j = c.json("GET", f"{AZ}/subscriptions", params={"api-version": "2022-12-01"})
    return "\n".join(f"{s['subscriptionId']} · {s.get('displayName', '')} · {s.get('state', '')}"
                     for s in j.get("value") or []) or "Sin suscripciones."


def az_recursos(c: Ctx, a: dict) -> str:
    sub = str(a.get("suscripcion") or "")
    if not sub:
        subs = c.json("GET", f"{AZ}/subscriptions", params={"api-version": "2022-12-01"}).get("value") or []
        if not subs:
            return "Sin suscripciones."
        sub = subs[0]["subscriptionId"]
    url = f"{AZ}/subscriptions/{sub}" + (f"/resourceGroups/{a['grupo']}" if a.get("grupo") else "") + "/resources"
    j = c.json("GET", url, params={"api-version": "2021-04-01", "$top": _n(a, "max", 30, 200)})
    return "\n".join(f"{r.get('name', '')} · {r.get('type', '')} · {r.get('location', '')}"
                     for r in j.get("value") or []) or "Sin recursos."


# ------------------------------------------------------------------ GitHub
GH = "https://api.github.com"
GHH = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}


def _gh(c: Ctx, method: str, path: str, **kw):
    return c.json(method, GH + path, headers=GHH, que="GitHub", **kw)


def gh_repos(c: Ctx, a: dict) -> str:
    j = _gh(c, "GET", "/user/repos", params={"sort": "updated", "per_page": _n(a, "max", 15, 100)})
    return "\n".join(f"{r['full_name']} · {'privado' if r.get('private') else 'público'} · ★{r.get('stargazers_count', 0)}"
                     f" · {r.get('open_issues_count', 0)} abiertos · {_local(r.get('pushed_at', ''))}" for r in j) or "Sin repos."


def gh_issues(c: Ctx, a: dict) -> str:
    p = {"state": a.get("estado") or "open", "per_page": _n(a, "max", 15, 100)}
    j = _gh(c, "GET", f"/repos/{a['repo']}/issues" if a.get("repo") else "/issues", params=p)
    j = [i for i in j if "pull_request" not in i]
    return "\n".join(f"#{i['number']} · {i.get('title', '')} · {(i.get('user') or {}).get('login', '')} · "
                     f"{_local(i.get('updated_at', ''))}" for i in j) or "Sin issues."


def gh_prs(c: Ctx, a: dict) -> str:
    j = _gh(c, "GET", f"/repos/{_req(a, 'repo')}/pulls", params={"state": a.get("estado") or "open",
                                                                   "per_page": _n(a, "max", 15, 100)})
    return "\n".join(f"#{p['number']} · {p.get('title', '')} · {(p.get('user') or {}).get('login', '')} · "
                     f"{p.get('head', {}).get('ref', '')}→{p.get('base', {}).get('ref', '')}" for p in j) or "Sin PRs."


def gh_leer(c: Ctx, a: dict) -> str:
    repo, n = _req(a, "repo"), _req(a, "numero", "id")
    i = _gh(c, "GET", f"/repos/{repo}/issues/{n}")
    cs = _gh(c, "GET", f"/repos/{repo}/issues/{n}/comments", params={"per_page": 100})
    out = [f"#{n} {i.get('title', '')} ({i.get('state', '')}) por {(i.get('user') or {}).get('login', '')}",
           (i.get("body") or "")[:2500]]
    out += [f"— {(x.get('user') or {}).get('login', '')}: {(x.get('body') or '')[:600]}" for x in cs[-6:]]
    return "\n".join(out)[:LIM]


def gh_crear_issue(c: Ctx, a: dict) -> str:
    j = _gh(c, "POST", f"/repos/{_req(a, 'repo')}/issues", json_body={"title": _req(a, "titulo"),
                                                                        "body": str(a.get("texto") or "")})
    return f"Issue #{j.get('number')} creada: {j.get('html_url', '')}"


def gh_comentar(c: Ctx, a: dict) -> str:
    j = _gh(c, "POST", f"/repos/{_req(a, 'repo')}/issues/{_req(a, 'numero', 'id')}/comments",
            json_body={"body": _req(a, "texto")})
    return f"Comentario publicado: {j.get('html_url', '')}"


def gh_notificaciones(c: Ctx, a: dict) -> str:
    tope = _n(a, "max", 15, 50)
    j = _gh(c, "GET", "/notifications", params={"per_page": tope})
    txt = "\n".join(f"{n.get('repository', {}).get('full_name', '')} · {n.get('subject', {}).get('type', '')} · "
                    f"{n.get('subject', {}).get('title', '')} · {n.get('reason', '')}" for n in j) or "Sin notificaciones."
    return txt + (f"\n(Mostré {tope}: puede haber más.)" if len(j) >= tope else "")  # never «tienes 10» for 40


# ------------------------------------------------------------------ Render, Vercel (personal key)
RD = "https://api.render.com/v1"


def _rd_servicio(c: Ctx, nombre: str) -> str:
    if nombre.startswith("srv-"):
        return nombre
    j = c.json("GET", f"{RD}/services", params={"limit": 100, "name": nombre}, que="Render")
    for x in j:
        s = x.get("service") or {}
        if s.get("name", "").lower() == nombre.lower() or nombre.lower() in s.get("name", "").lower():
            return s["id"]
    raise ErrorConector(f"No encontré el servicio «{nombre}» en Render.")


def rd_servicios(c: Ctx, a: dict) -> str:
    j = c.json("GET", f"{RD}/services", params={"limit": _n(a, "max", 20, 100)}, que="Render")
    out = []
    for x in j:
        s = x.get("service") or {}
        url = (s.get("serviceDetails") or {}).get("url", "")
        out.append(f"{s.get('id')} · {s.get('name')} · {s.get('type')} · "
                   f"{'suspendido' if s.get('suspended') == 'suspended' else 'activo'} {url}".strip())
    return "\n".join(out) or "Sin servicios."


def rd_despliegues(c: Ctx, a: dict) -> str:
    sid = _rd_servicio(c, _req(a, "servicio"))
    j = c.json("GET", f"{RD}/services/{sid}/deploys", params={"limit": _n(a, "max", 5, 20)}, que="Render")
    return "\n".join(f"{(d.get('deploy') or {}).get('id')} · {(d.get('deploy') or {}).get('status')} · "
                     f"{_local((d.get('deploy') or {}).get('createdAt', ''))} · "
                     f"{(((d.get('deploy') or {}).get('commit') or {}).get('message') or '')[:70]}" for d in j) or "Sin despliegues."


def rd_desplegar(c: Ctx, a: dict) -> str:
    sid = _rd_servicio(c, _req(a, "servicio"))
    j = c.json("POST", f"{RD}/services/{sid}/deploys", json_body={}, que="Render")
    return f"Despliegue iniciado ({j.get('id', '')}, {j.get('status', '')})."


VC = "https://api.vercel.com"


def vc_proyectos(c: Ctx, a: dict) -> str:
    j = c.json("GET", f"{VC}/v9/projects", params={"limit": _n(a, "max", 20, 100)}, que="Vercel")
    return "\n".join(f"{p.get('id')} · {p.get('name')} · {p.get('framework') or ''}" for p in j.get("projects") or []) \
        or "Sin proyectos."


def vc_despliegues(c: Ctx, a: dict) -> str:
    j = c.json("GET", f"{VC}/v6/deployments", params={"limit": _n(a, "max", 10, 50), "projectId": a.get("proyecto")},
               que="Vercel")
    return "\n".join(f"{d.get('uid')} · {d.get('name')} · {d.get('state') or d.get('readyState')} · {d.get('url', '')} · "
                     f"{dt.datetime.fromtimestamp((d.get('created') or 0) / 1000).strftime('%Y-%m-%d %H:%M')}"
                     for d in j.get("deployments") or []) or "Sin despliegues."


# ------------------------------------------------------------------ Obsidian (a local folder of Markdown files)
def _boveda_obs(c: Ctx) -> Path:
    p = Path(str(c.ajustes.get("carpeta") or "")).expanduser()
    if not p.is_dir():
        raise ErrorConector("La bóveda de Obsidian ya no está en su carpeta: vuelve a conectarla en Ajustes.")
    return p.resolve()  # one spelling of the path (Windows 8.3 names, links) for the «inside the vault» checks


def _notas(raiz: Path):
    for dp, dns, fns in os.walk(raiz):
        dns[:] = [d for d in dns if not d.startswith(".")]
        for f in fns:
            if f.endswith(".md"):
                yield Path(dp) / f


def _nota(c: Ctx, nombre: str) -> Path:
    raiz = _boveda_obs(c)
    n = nombre.strip().removesuffix(".md")
    p = (raiz / (n + ".md")).resolve()
    if raiz.resolve() not in p.parents:
        raise ErrorConector("Esa nota está fuera de la bóveda.")
    if p.exists():
        return p
    for f in _notas(raiz):
        if f.stem.lower() == Path(n).name.lower():
            return f
    raise ErrorConector(f"No encontré la nota «{nombre}».")


def obs_buscar(c: Ctx, a: dict) -> str:
    raiz = _boveda_obs(c)
    q = str(a.get("q") or a.get("texto") or "").lower()
    out = []
    for f in _notas(raiz):
        rel = f.relative_to(raiz).as_posix()
        if not q:
            out.append((f.stat().st_mtime, rel, ""))
            continue
        if q in rel.lower():
            out.append((2e12, rel, ""))
            continue
        try:
            for ln in f.read_text("utf-8", "replace").splitlines():
                if q in ln.lower():
                    out.append((1e12, rel, ln.strip()[:120]))
                    break
        except OSError:
            continue
    out.sort(reverse=True)
    return "\n".join(f"{rel}" + (f" — {ln}" if ln else "") for _m, rel, ln in out[:_n(a, "max", 15, 100)]) or \
        "Ninguna nota."


def obs_leer(c: Ctx, a: dict) -> str:
    f = _nota(c, _req(a, "nota", "titulo"))
    return f"{f.relative_to(_boveda_obs(c)).as_posix()}:\n{f.read_text('utf-8', 'replace')[:LIM]}"


def obs_crear(c: Ctx, a: dict) -> str:
    raiz = _boveda_obs(c)
    titulo = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", _req(a, "titulo")).strip()
    d = (raiz / str(a.get("carpeta") or "")).resolve()
    if d != raiz.resolve() and raiz.resolve() not in d.parents:
        raise ErrorConector("Esa carpeta está fuera de la bóveda.")
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{titulo}.md"
    if f.exists():
        raise ErrorConector(f"Ya existe «{f.relative_to(raiz).as_posix()}»: usa accion=anadir.")
    f.write_text(str(a.get("texto") or ""), "utf-8", newline="\n")
    return f"Nota creada: {f.relative_to(raiz).as_posix()}"


def obs_anadir(c: Ctx, a: dict) -> str:
    f = _nota(c, _req(a, "nota", "titulo"))
    with f.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(("\n" if f.stat().st_size else "") + str(a.get("texto") or "") + "\n")
    return f"Añadido a {f.name}."


def obsidian_bovedas() -> list[str]:
    """Vaults Obsidian knows (its own obsidian.json), most recently opened first: one click, no folder picker."""
    cands = []
    if os.name == "nt":
        cands.append(Path(os.environ.get("APPDATA", "")) / "obsidian" / "obsidian.json")
    else:
        cands += [Path.home() / ".config" / "obsidian" / "obsidian.json",
                  Path.home() / ".var" / "app" / "md.obsidian.Obsidian" / "config" / "obsidian" / "obsidian.json",
                  Path.home() / "snap" / "obsidian" / "current" / ".config" / "obsidian" / "obsidian.json",
                  Path.home() / "Library" / "Application Support" / "obsidian" / "obsidian.json"]
    out = []
    for f in cands:
        try:
            d = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        vs = sorted((d.get("vaults") or {}).values(), key=lambda v: -(v.get("ts") or 0))
        out += [v["path"] for v in vs if v.get("path") and Path(v["path"]).is_dir()]
    return out


# ------------------------------------------------------------------ the tables
ACCIONES: dict[str, dict[str, tuple]] = {
    "gmail": {
        "buscar": ("lectura", gm_buscar, "q (sintaxis de Gmail: from:, is:unread…), max", "busca correos"),
        "contar": ("lectura", gm_contar, "q? (sin q: sin leer de la bandeja)", "cuántos correos (exacto sin leer)"),
        "leer": ("lectura", gm_leer, "id", "lee un correo"),
        "codigo": ("lectura", gm_codigo, "de? (servicio), minutos=10", "solo el último código de verificación recibido"),
        "borrador": ("cuenta_cambio", gm_borrador, "para, asunto, texto, cc?, responde_a?", "guarda un borrador"),
        "enviar": ("enviar", gm_enviar, "para, asunto, texto, cc? | borrador", "envía un correo o un borrador"),
        "responder": ("enviar", gm_responder, "id, texto", "responde a un correo"),
        "papelera": ("papelera", gm_papelera, "id | ids | q (todos los de esa búsqueda, de una vez)", "a la papelera"),
        "recuperar": ("cuenta_cambio", gm_recuperar, "id | ids | q (con in:trash)", "los saca de la papelera"),
        "marcar_leido": ("cuenta_cambio", gm_leido, "id", "marca como leído"),
    },
    "gcalendar": {
        "proximos": ("lectura", cal_proximos, "dias=7, max, q?", "eventos próximos"),
        "crear": ("cuenta_cambio", cal_crear, "titulo, inicio (AAAA-MM-DD HH:MM), fin?|minutos?, lugar?, "
                                              "descripcion?, invitados?", "crea un evento (con invitados los avisa)"),
        "borrar": ("papelera", cal_borrar, "id", "borra un evento"),
    },
    "gdrive": {
        "buscar": ("lectura", drv_buscar, "q, max", "busca archivos"),
        "leer": ("lectura", drv_leer, "id", "lee el texto (Docs, Sheets como CSV, txt)"),
        "descargar": ("descarga", drv_descargar, "id, carpeta?", "descarga a Descargas"),
    },
    "gdocs": {
        "leer": ("lectura", docs_leer, "id", "lee un documento"),
        "crear": ("cuenta_cambio", docs_crear, "titulo, texto", "crea un documento"),
    },
    "gsheets": {
        "leer": ("lectura", sh_leer, "id, rango=A1:Z60", "lee celdas"),
        "anadir": ("cuenta_cambio", sh_anadir, "id, filas (a,b;c,d), rango?", "añade filas al final"),
    },
    "gcontactos": {"buscar": ("lectura", ct_buscar, "q?, max", "busca contactos (nombre, correo, teléfono)")},
    "gtasks": {
        "listas": ("lectura", tk_listas, "", "listas de tareas"),
        "tareas": ("lectura", tk_tareas, "lista?, todas?", "tareas pendientes"),
        "crear": ("cuenta_cambio", tk_crear, "titulo, notas?, fecha?, lista?", "crea una tarea"),
        "completar": ("cuenta_cambio", tk_completar, "id, lista?", "marca hecha"),
    },
    "outlook": {
        "buscar": ("lectura", ol_buscar, "q?, max", "busca correos (sin q: bandeja de entrada)"),
        "leer": ("lectura", ol_leer, "id", "lee un correo"),
        "codigo": ("lectura", ol_codigo, "de? (servicio), minutos=10", "solo el último código de verificación recibido"),
        "borrador": ("cuenta_cambio", ol_borrador, "para, asunto, texto, cc? | responde_a, texto", "guarda un borrador"),
        "enviar": ("enviar", ol_enviar, "para, asunto, texto, cc? | borrador", "envía"),
        "responder": ("enviar", ol_responder, "id, texto", "responde"),
        "papelera": ("papelera", ol_papelera, "id", "a Elementos eliminados"),
    },
    "outlook_calendario": {
        "proximos": ("lectura", oc_proximos, "dias=7, max", "eventos próximos"),
        "crear": ("cuenta_cambio", oc_crear, "titulo, inicio, fin?|minutos?, lugar?, descripcion?, invitados?",
                  "crea un evento"),
    },
    "onedrive": {
        "buscar": ("lectura", od_buscar, "q?, max", "busca (sin q: recientes)"),
        "leer": ("lectura", od_leer, "id", "lee un archivo de texto"),
        "descargar": ("descarga", od_descargar, "id, carpeta?", "descarga a Descargas"),
    },
    "todo": {
        "listas": ("lectura", td_listas, "", "listas"),
        "tareas": ("lectura", td_tareas, "lista?, todas?", "tareas pendientes"),
        "crear": ("cuenta_cambio", td_crear, "titulo, fecha?, notas?, lista?", "crea una tarea"),
        "completar": ("cuenta_cambio", td_completar, "id, lista?", "marca hecha"),
    },
    "onenote": {
        "buscar": ("lectura", on_buscar, "q?, max", "páginas por título"),
        "leer": ("lectura", on_leer, "id", "lee una página"),
        "crear": ("cuenta_cambio", on_crear, "titulo, texto", "crea una página"),
    },
    "teams": {
        "chats": ("lectura", tm_chats, "max", "tus chats"),
        "leer": ("lectura", tm_leer, "chat, max", "mensajes de un chat"),
        "enviar": ("enviar", tm_enviar, "chat, texto", "escribe en un chat"),
    },
    "azure": {
        "suscripciones": ("lectura", az_suscripciones, "", "suscripciones"),
        "recursos": ("lectura", az_recursos, "suscripcion?, grupo?", "recursos"),
    },
    "github": {
        "repos": ("lectura", gh_repos, "max", "tus repos"),
        "issues": ("lectura", gh_issues, "repo? (dueño/nombre), estado?", "issues"),
        "prs": ("lectura", gh_prs, "repo, estado?", "pull requests"),
        "leer": ("lectura", gh_leer, "repo, numero", "issue o PR con comentarios"),
        "crear_issue": ("enviar", gh_crear_issue, "repo, titulo, texto", "abre una issue"),
        "comentar": ("enviar", gh_comentar, "repo, numero, texto", "comenta"),
        "notificaciones": ("lectura", gh_notificaciones, "max", "notificaciones"),
    },
    "render": {
        "servicios": ("lectura", rd_servicios, "max", "servicios"),
        "despliegues": ("lectura", rd_despliegues, "servicio (id o nombre)", "últimos despliegues"),
        "desplegar": ("enviar", rd_desplegar, "servicio", "lanza un despliegue"),
    },
    "vercel": {
        "proyectos": ("lectura", vc_proyectos, "max", "proyectos"),
        "despliegues": ("lectura", vc_despliegues, "proyecto?", "despliegues"),
    },
    "obsidian": {
        "buscar": ("lectura", obs_buscar, "q?, max", "busca notas (sin q: recientes)"),
        "leer": ("lectura", obs_leer, "nota", "lee una nota"),
        "crear": ("archivos", obs_crear, "titulo, texto, carpeta?", "crea una nota"),
        "anadir": ("archivos", obs_anadir, "nota, texto", "añade al final"),
    },
}


def categoria(adaptador: str, accion: str, a: dict) -> str | None:
    fila = (ACCIONES.get(adaptador) or {}).get(accion)
    if fila is None:
        return None
    cat = fila[0]
    if accion == "crear" and adaptador in ("gcalendar", "outlook_calendario") and _lista(a.get("invitados")):
        return "enviar"  # the guests get an invitation
    return cat


# Asana, HubSpot, Figma (personal keys) and Spotify live in nativos_extra.py; same table, merged here.
from .nativos_extra import ACCIONES as _ACCIONES_EXTRA  # noqa: E402

for _k, _v in _ACCIONES_EXTRA.items():
    ACCIONES.setdefault(_k, _v)
