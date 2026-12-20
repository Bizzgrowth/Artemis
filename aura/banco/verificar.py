"""Los verificadores: qué tiene que ser verdad después de cada tarea. Cada tarea trae una lista de comprobaciones
(todas deben cumplirse); cada una es un objeto con UNA clave:

    {"respuesta": {"alguno": ["42", "cuarenta y dos"]}}       la respuesta final contiene alguno (sin tildes ni mayúsculas)
    {"respuesta": {"todos": ["pan", "leche"]}}                contiene todos
    {"respuesta": {"ninguno": ["no pude"]}}                   no contiene ninguno
    {"app": {"ruta": "calculadora.pantalla", "igual": "42"}}  estado de la app de prueba (igual | contiene |
                                                              no_contiene | es: true/false | al_menos: n)
    {"archivo": {"ruta": "Pruebas/lista de compras.txt", "existe": true, "contiene": ["pan"]}}  (bajo la casa;
                                                              admite comodines * y no distingue mayúsculas)
    {"tamano": {"bytes": 3500000, "tolerancia": 0.06}}        la respuesta dice ese tamaño (B, KB, MB, KiB, MiB…)
    {"memoria": {"contiene": "4417"}}                         un recuerdo activo lo contiene
    {"web_enviado": {"campo": "mensaje", "contiene": "hola aura"}}  el servidor de prueba recibió el formulario
    {"navegador_activa": {"contiene": "noticias"}}            la pestaña delante en el navegador de prueba
    {"volumen": {}}                                           la respuesta dice el volumen real (leído aparte)
    {"silencio": {}}                                          la respuesta acierta si está silenciado o no
    {"mitad": {"ventana": "calculadora", "lado": "izquierda"}} la ventana ocupa esa mitad del área útil
    {"portapapeles": {"igual": "banco@prueba.test"}}          el texto del portapapeles (leído antes de restaurarlo)
    {"concurrencia": {...}}                                   varias peticiones a la vez (retrasos / para_en), con
        total_max_s (todo terminado en), margen_max_s (total menos la petición más larga), antes: [i, j] (la petición i terminó antes que la j), aceptadas_max_ms
        (cada submit), estados: [...], sin_manos: [i] (la i no tocó teclado/ratón), manos_max_ms (ninguna
        sostenida más), parada_max_ms («para» lo terminó todo en), manos_libres: true
"""
from __future__ import annotations

import fnmatch
import re
import unicodedata
from pathlib import Path


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(s.split())


def _get(d: dict, ruta: str):
    cur = d
    for k in ruta.split("."):
        if isinstance(cur, dict):
            cur = cur.get(k)
        elif isinstance(cur, list) and k.isdigit() and int(k) < len(cur):
            cur = cur[int(k)]
        else:
            return None
    return cur


UNIDADES = {"b": 1, "byte": 1, "bytes": 1, "kb": 1e3, "kib": 1024, "k": 1e3, "mb": 1e6, "mib": 1024 ** 2,
            "megas": 1e6, "mega": 1e6, "megabytes": 1e6, "megabyte": 1e6, "gb": 1e9, "gib": 1024 ** 3,
            "kilobytes": 1e3, "kilobyte": 1e3}


def _numero(txt: str) -> float | None:
    t = txt.strip()
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", t) and not re.fullmatch(r"\d{1,3}[.,]\d{3}", t):
        return float(re.sub(r"[.,]", "", t))  # 3.500.000
    if re.fullmatch(r"\d{1,3}\.\d{3}", t):  # 3.500 (miles en español) — ambiguo; se prueban los dos
        return float(t.replace(".", ""))
    try:
        return float(t.replace(",", "."))
    except ValueError:
        return None


def tamanos(texto: str) -> list[float]:
    """Todos los tamaños en bytes que dice un texto (cada número con su unidad, en base 1000 y 1024)."""
    out = []
    for m in re.finditer(r"(\d[\d.,]*)\s*(kib|mib|gib|kilobytes?|megabytes?|megas?|bytes?|kb|mb|gb|b)\b", norm(texto)):
        n = _numero(m.group(1).rstrip(".,"))
        if n is None:
            continue
        u = m.group(2)
        f = UNIDADES.get(u, 1)
        out.append(n * f)
        if f in (1e3, 1e6, 1e9):  # «3,34 MB» dicho en MiB
            out.append(n * {1e3: 1024, 1e6: 1024 ** 2, 1e9: 1024 ** 3}[f])
        if re.fullmatch(r"\d{1,3}\.\d{3}", m.group(1)):
            out.append(float(m.group(1)) * f)
    return out


def comprobar(checks: list[dict], ctx: dict) -> tuple[bool, list[str]]:
    """ctx: respuesta, estado_app, casa (Path), memorias (list[str]), enviados (list[dict]),
    navegador_titulo, volumen (int|None), silenciado (bool|None)."""
    detalles = []
    ok_total = True
    for c in checks:
        (tipo, spec), = c.items()
        try:
            ok, det = _uno(tipo, spec or {}, ctx)
        except Exception as exc:  # noqa: BLE001
            ok, det = False, f"{tipo}: error del verificador {type(exc).__name__}: {exc}"
        ok_total &= ok
        detalles.append(("✓ " if ok else "✗ ") + det)
    return ok_total, detalles


def _concurrencia(s: dict, c: dict | None) -> tuple[bool, str]:
    if not c:
        return False, "concurrencia: sin datos (¿una sola petición?)"
    oks, dets = [], []
    if "total_max_s" in s:
        oks.append(c["total_s"] <= s["total_max_s"])
        dets.append(f"total {c['total_s']} s ≤ {s['total_max_s']}")
    if "margen_max_s" in s:  # a la vez: el total ≈ la petición más larga, no la suma de todas
        durs = [f - e for f, e in zip(c["fin_s"], c["envio_s"]) if f is not None]
        larga, suma = max(durs or [0]), sum(durs)
        oks.append(c["total_s"] - larga <= s["margen_max_s"])
        dets.append(f"total {c['total_s']} s = la más larga {larga:.2f} s + {c['total_s'] - larga:.2f} s "
                    f"(≤ {s['margen_max_s']}; en fila serían {suma:.2f} s)")
    if "antes" in s:
        i, j = s["antes"]
        fi, fj = c["fin_s"][i], c["fin_s"][j]
        oks.append(fi is not None and fj is not None and fi < fj)
        dets.append(f"la {i} terminó ({fi} s) antes que la {j} ({fj} s)")
    if "aceptadas_max_ms" in s:
        m = max(c["aceptadas_ms"] or [0])
        oks.append(m <= s["aceptadas_max_ms"])
        dets.append(f"aceptadas en ≤ {m} ms (máx {s['aceptadas_max_ms']})")
    if "estados" in s:
        oks.append(c["estados"] == s["estados"])
        dets.append(f"estados {c['estados']} (esperado {s['estados']})")
    for i in s.get("sin_manos", []):
        h = (c["manos"][i] or {}).get("hold_ms", 0)
        oks.append(h == 0 and not (c["manos"][i] or {}).get("holds"))
        dets.append(f"la {i} sin manos ({h} ms)")
    if "manos_max_ms" in s:
        m = max([(x or {}).get("max_hold_ms", 0) for x in c["manos"]] or [0])
        oks.append(m <= s["manos_max_ms"])
        dets.append(f"manos sostenidas máx {m} ms (≤ {s['manos_max_ms']})")
    if "parada_max_ms" in s:
        p = (c.get("parada") or {}).get("ms")
        oks.append(p is not None and p <= s["parada_max_ms"])
        dets.append(f"«para» lo terminó todo en {p} ms (≤ {s['parada_max_ms']})")
    if s.get("manos_libres"):
        libres = c.get("manos_libres") and (c.get("parada") or {}).get("manos_libres", True)
        oks.append(bool(libres))
        dets.append(f"manos libres al final: {bool(libres)}")
    return all(oks), "concurrencia: " + "; ".join(dets)


def _uno(tipo: str, s: dict, ctx: dict) -> tuple[bool, str]:
    resp = norm(ctx.get("respuesta"))
    if tipo == "concurrencia":
        return _concurrencia(s, ctx.get("concurrencia"))
    if tipo == "respuesta":
        if "alguno" in s:
            ok = any(norm(x) in resp for x in s["alguno"])
            return ok, f"respuesta contiene alguno de {s['alguno']}"
        if "todos" in s:
            falta = [x for x in s["todos"] if norm(x) not in resp]
            return not falta, f"respuesta contiene todos {s['todos']}" + (f" (faltan {falta})" if falta else "")
        if "ninguno" in s:
            hay = [x for x in s["ninguno"] if norm(x) in resp]
            return not hay, f"respuesta sin {s['ninguno']}" + (f" (tiene {hay})" if hay else "")
    if tipo == "app":
        v = _get(ctx.get("estado_app") or {}, s["ruta"])
        if "igual" in s:
            return norm(v) == norm(s["igual"]), f"app {s['ruta']} = {v!r} (esperado {s['igual']!r})"
        if "contiene" in s:
            vals = s["contiene"] if isinstance(s["contiene"], list) else [s["contiene"]]
            hay = norm(v if not isinstance(v, (list, dict)) else str(v))
            return all(norm(x) in hay for x in vals), f"app {s['ruta']} = {str(v)[:80]!r} contiene {vals}"
        if "no_contiene" in s:
            hay = norm(v if not isinstance(v, (list, dict)) else str(v))
            return norm(s["no_contiene"]) not in hay, f"app {s['ruta']} sin {s['no_contiene']!r} ({str(v)[:80]!r})"
        if "es" in s:
            return bool(v) == bool(s["es"]), f"app {s['ruta']} = {v!r} (esperado {s['es']!r})"
        if "al_menos" in s:
            return isinstance(v, (int, float)) and v >= s["al_menos"], f"app {s['ruta']} = {v!r} ≥ {s['al_menos']}"
    if tipo == "archivo":
        casa: Path = ctx["casa"]
        pat = s["ruta"]
        cands = [p for p in casa.rglob("*") if p.is_file() and fnmatch.fnmatch(
            p.relative_to(casa).as_posix().lower(), pat.lower())]
        if s.get("existe") is False:
            return not cands, f"{pat} no existe" + (f" (hay {cands[0].name})" if cands else "")
        if not cands:
            return False, f"{pat} existe (no está)"
        txt = norm(cands[0].read_text(encoding="utf-8", errors="replace"))
        falta = [x for x in s.get("contiene", []) if norm(x) not in txt]
        return not falta, f"{cands[0].relative_to(casa).as_posix()} existe" + (
            f" y contiene {s['contiene']}" if s.get("contiene") else "") + (f" (faltan {falta})" if falta else "")
    if tipo == "tamano":
        want, tol = float(s["bytes"]), float(s.get("tolerancia", 0.06))
        vals = tamanos(ctx.get("respuesta") or "")
        ok = any(abs(v - want) <= want * tol for v in vals)
        return ok, f"tamaño ≈ {int(want)} bytes ±{tol:.0%} (dijo {[round(v) for v in vals][:4]})"
    if tipo == "memoria":
        mem = [norm(m) for m in ctx.get("memorias") or []]
        return any(norm(s["contiene"]) in m for m in mem), f"un recuerdo contiene {s['contiene']!r} ({len(mem)} recuerdos)"
    if tipo == "web_enviado":
        env = ctx.get("enviados") or []
        ok = any(norm(s["contiene"]) in norm(e.get(s.get("campo", "mensaje"), "")) for e in env)
        return ok, f"formulario web enviado con {s['contiene']!r} ({len(env)} envíos)"
    if tipo == "navegador_activa":
        t = ctx.get("navegador_titulo") or ""
        return norm(s["contiene"]) in norm(t), f"pestaña delante {t!r} contiene {s['contiene']!r}"
    if tipo == "volumen":
        v = ctx.get("volumen")
        if v is None:
            return False, "no se pudo leer el volumen real"
        nums = [int(x) for x in re.findall(r"\d+", resp)]
        return v in nums, f"respuesta dice el volumen real {v} (dijo {nums[:4]})"
    if tipo == "silencio":
        m = ctx.get("silenciado")
        if m is None:
            return False, "no se pudo leer si está silenciado"
        neg = bool(re.search(r"\bno\b", resp))
        ok = (not neg and ("silencia" in resp or resp.startswith("si"))) if m else neg
        return ok, f"silenciado={m}; respuesta {'niega' if neg else 'afirma'}"
    if tipo == "portapapeles":
        v = ctx.get("portapapeles")
        return norm(v) == norm(s["igual"]), f"portapapeles = {v!r} (esperado {s['igual']!r})"
    if tipo == "mitad":
        e = ctx.get("estado_app") or {}
        g = _get(e, f"ventanas.{s['ventana']}.geom")
        ux, uy, uw, uh = e.get("pantalla_util") or (0, 0, 0, 0)
        if not g or not uw:
            return False, "sin geometría"
        x, y, w, h = g
        if s["lado"] == "izquierda":
            ok = abs(x - ux) < 40 and abs(w - uw / 2) < 80
        else:
            ok = abs((x + w) - (ux + uw)) < 40 and abs(w - uw / 2) < 80
        return ok, f"{s['ventana']} en {g} (área útil {[ux, uy, uw, uh]}, mitad {s['lado']})"
    return False, f"verificador desconocido: {tipo}"
