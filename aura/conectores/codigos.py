"""One-time verification codes from the connected mailbox (Gmail, Outlook): when a sign-in or a link Artemis is doing
asks for a code sent by e-mail, the action `codigo` brings ONLY the newest code (with its sender and age) from the
mail of the last minutes, so she types it herself. The rest of the mail never leaves this module.

Every code returned is registered with store.add_codes: the event store, memory, recipes, logs, what the interface
shows and the benchmark's results show it as «••••••».

Extraction assumes no language. Candidates: digit runs (4–10, or 3-3 / 4-4 groups with a dash or a space), letter +
digit tokens and mixed-case letter tokens. Plain words never count: lowercase or Capitalised words are skipped, and
CamelCase names (GitHub, YouTube) or ALLCAPS words need a strong context. Score = shape + context: right after the
word «code» in some language (+3), right before it (+2), alone on its line (+2), after a colon (+1), in the subject
(+1). The best candidate with score >= 4 wins (subject first, then the body's order)."""

from __future__ import annotations

import datetime as dt
import email.utils
import re
import sys
import time
import unicodedata
from pathlib import Path

MASCARA = "••••••"
ESPERA = 45.0  # seconds it waits for the mail by default (the caller may ask up to 60)
ESPERA_MAX = 60.0
CADA = 4.0  # seconds between looks while waiting (tests lower it)
MINIMO = 4

# «code» in many languages. Only for scoring (a context), never to decide that a page asks for a code: that is the
# model's job, in any language.
_KW_LAT = re.compile(r"(?i)(?:c[oó]d(?:e|igo|ice|i)|k[oóő]{1,2}d)[^\W\d_]{0,5}(?![^\W\d_])|"  # Sicherheitscode, kodunuz
                     r"(?<![^\W\d_])(?:otp|pin|passcode|clave)(?![^\W\d_])")
_KW_OTRO = re.compile(r"κωδικ|код|קוד|رمز|कोड|コード|验证码|驗證碼|代码|代碼|인증|รหัส")
_QUITAR = re.compile(r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\+\d[\d\s().-]{7,}\d")
_INVISIBLES = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
_CAND = re.compile(r"(?<![\w#$€£@/.,])(\d{3,4}(?:[ -]\d{3,4}){1,2}|[A-Z0-9]{3,5}(?:-[A-Z0-9]{3,5}){1,2}|"
                   r"[A-Za-z0-9]{4,10})(?![\w%€$£@/-]|[.,]\d)")
_CAMEL = re.compile(r"[a-z]*(?:[A-Z][a-z]+)+")
_UNIDAD = re.compile(r"\d+[a-z]+|[A-Za-z][a-z]+\d+|[a-z]+\d+|[A-Z]{2,}s")  # 10min, 24h, Win11, mp4, URLs


def _forma(t: str) -> int | None:
    """Shape score of a candidate; None = never a code (a plain word, a unit, too short/long)."""
    s = re.sub(r"[ -]", "", t)
    agrupado = s != t
    if s.isdigit():
        if not 4 <= len(s) <= 10:
            return None
        if len(s) == 4 and not agrupado and re.fullmatch(r"(?:19|20)\d\d", s):
            return 0  # a year: only with a strong context
        return 2 if 6 <= len(s) <= 8 else 1
    if not s.isascii() or not s.isalnum():
        return None
    letras = any(ch.isalpha() for ch in s)
    digitos = any(ch.isdigit() for ch in s)
    if letras and digitos:
        if agrupado:
            return 2
        if _UNIDAD.fullmatch(s):
            return None
        return 2 if len(s) >= 5 else 1
    if agrupado:
        return 1 if s.isupper() else None
    if s.islower() or (s[0].isupper() and s[1:].islower()):
        return None  # a word
    if s.isupper() or _UNIDAD.fullmatch(s):
        return 0 if s.isupper() else None
    cambios = sum(1 for a, b in zip(s, s[1:]) if a.isupper() != b.isupper())
    if _CAMEL.fullmatch(s) or cambios < 2:
        return 0  # GitHub, YouTube, OAuth: only right after «code»
    return 2  # hcpVzL


def _kw_antes(texto: str, ini: int) -> bool:
    pre = texto[max(0, ini - 90):ini]
    ms = list(_KW_LAT.finditer(pre)) + list(_KW_OTRO.finditer(pre))
    if not ms:
        return False
    m = max(ms, key=lambda x: x.end())
    entre = pre[m.end():]
    if "\n" in entre:  # «Your login code is below:\n\nhcpVzL»: the code starts the line right after the word's line
        resto, _n, tras = entre.partition("\n")
        return (not re.sub(r"[\s:：\-–—=>»\"'*.]", "", tras) and len(resto) <= 40
                and len(re.findall(r"[^\W\d_]+", resto)) <= 3)  # not «…code to sign in to GitHub.\nYouTube»
    return len(entre) <= 32 and len(re.findall(r"[^\W\d_]+", entre)) <= 3  # «código de acceso es 482913»


def _kw_despues(texto: str, fin: int) -> bool:
    post = texto[fin:fin + 40].split("\n", 1)[0]
    m = _KW_LAT.search(post) or _KW_OTRO.search(post)
    return bool(m) and len(re.findall(r"[^\W\d_]+", post[:m.start()])) <= 4


def _limpio(t: str) -> str:
    t = _INVISIBLES.sub("", unicodedata.normalize("NFKC", t or "")).replace("\r", "")
    return _QUITAR.sub(" ", t)


def candidatos(asunto: str, cuerpo: str) -> list[tuple[int, int, str]]:
    """[(score, order, code)] of every candidate (tests and diagnosis); extraer() keeps the best."""
    out = []
    orden = 0
    for parte, en_asunto in ((_limpio(asunto), True), (_limpio(cuerpo), False)):
        for m in _CAND.finditer(parte):
            orden += 1
            base = _forma(m.group(1))
            if base is None:
                continue
            ctx = 0
            if _kw_antes(parte, m.start()):
                ctx += 3
            elif _kw_despues(parte, m.end()):
                ctx += 2
            li = parte.rfind("\n", 0, m.start()) + 1
            lf = parte.find("\n", m.end())
            linea = parte[li:lf if lf >= 0 else len(parte)]
            if re.sub(r"[\s*\"'«»“”:：.]", "", linea) == re.sub(r"\s", "", m.group(1)):
                ctx += 2
            if re.search(r"[:：]\s*$", parte[li:m.start()]):
                ctx += 1
            if en_asunto:
                ctx += 1
            out.append((base + ctx, orden, m.group(1)))
    return out


def extraer(asunto: str, cuerpo: str) -> str | None:
    """The verification code of one mail, or None. Digits come back without their separators (123-456 -> 123456)."""
    cs = [c for c in candidatos(asunto, cuerpo) if c[0] >= MINIMO]
    if not cs:
        return None
    _s, _o, mejor = min(cs, key=lambda c: (-c[0], c[1]))
    compacto = re.sub(r"[ -]", "", mejor)
    return compacto if compacto.isdigit() else mejor.replace(" ", "")


def _fold(t: str) -> str:
    t = unicodedata.normalize("NFD", str(t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


_VACIAS = {"com", "net", "org", "www", "mail", "email", "correo", "noreply", "reply", "notify", "info", "the", "app",
           "team", "support", "accounts", "account", "login", "security"}


def claves_de(de: str) -> list[str]:
    """The words that name the service in «de» (vercel, «vercel.com», «Notion», «no-reply@notion.so»)."""
    return [w for w in re.findall(r"[a-z0-9]{3,}", _fold(de)) if w not in _VACIAS]


def del_servicio(de: str, remitente: str, asunto: str) -> bool:
    ws = claves_de(de)
    if not ws:
        return True
    pajar = _fold(f"{remitente} {asunto}")
    return any(w in pajar for w in ws)


def quien(remitente: str) -> str:
    nombre, dire = email.utils.parseaddr(remitente or "")
    dominio = dire.rsplit("@", 1)[-1] if "@" in dire else ""
    return (f"{nombre} ({dominio})" if nombre and dominio else nombre or dominio or "?")[:60]


def hace(ts: float | None) -> str:
    if not ts:
        return "hace poco"
    s = max(0, time.time() - ts)
    return "hace menos de 1 min" if s < 60 else f"hace {int(s // 60)} min"


def registrar(*valores: str) -> None:
    """Never stored, logged or shown: the store masks these values from now on (memory, recipes and the interface
    go through it)."""
    vals = {v for v in valores if v} | {re.sub(r"[ -]", "", v) for v in valores if v}
    try:
        try:
            import store
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            import store
        store.add_codes(vals)
    except Exception:  # noqa: BLE001  (no store in this process: nothing is stored either)
        pass


def utc_iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def esperar(buscar, a: dict, cancelado) -> str:
    """Look for the code now and, if the mail has not come yet, again every CADA seconds for up to «espera» (45 s by
    default, 60 at most); cancelado() stops the wait. buscar(desde_epoch) -> (code, sender, ts) | None."""
    de = str(a.get("de") or a.get("servicio") or "").strip()
    try:
        minutos = max(1, min(24 * 60, int(float(a.get("minutos") or 10))))
    except (TypeError, ValueError):
        minutos = 10
    try:
        espera = max(0.0, min(ESPERA_MAX, float(a["espera"]))) if a.get("espera") not in (None, "") else ESPERA
    except (TypeError, ValueError):
        espera = ESPERA
    desde = time.time() - minutos * 60
    fin = time.monotonic() + espera
    while True:
        hallado = buscar(desde)
        if hallado or time.monotonic() >= fin:
            break
        siguiente = min(fin, time.monotonic() + CADA)
        while time.monotonic() < siguiente:
            if cancelado():
                return "Dejé de esperar el código: me lo pediste."
            time.sleep(min(0.25, max(0.0, siguiente - time.monotonic())))
        if cancelado():
            return "Dejé de esperar el código: me lo pediste."
    nombre = f" de {de}" if de else ""
    if not hallado:
        esperado = f" (esperé {int(espera)} s)" if espera else ""
        return f"No hay ningún código{nombre} en el correo de los últimos {minutos} min{esperado}."
    code, remitente, ts = hallado
    registrar(code)
    return (f"Código: {code} (de {quien(remitente)}, {hace(ts)}). Escríbelo tú donde lo piden; no lo digas, no lo "
            f"pidas al usuario ni lo anotes.")
