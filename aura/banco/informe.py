"""El resumen de una corrida: el JSON completo y una tabla corta en español (.md), con la comparación con otros
agentes (banco/referencias.json: solo números con fuente citable; si no hay, «sin datos publicados»)."""
from __future__ import annotations

import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 2) if xs else None


def resumen(tareas: list[dict]) -> dict:
    cuenta = [t for t in tareas if not t.get("preparacion") and t.get("estado") != "omitida"]
    ok = [t for t in cuenta if t.get("exito")]
    s = {"tareas": len(cuenta), "aciertos": len(ok), "acierto_pct": round(100 * len(ok) / len(cuenta), 1) if cuenta else None,
         "omitidas": sum(1 for t in tareas if t.get("estado") == "omitida"),
         "tiempo_mediana_s": _med([t.get("tiempo_s") for t in cuenta]),
         "tiempo_total_s": round(sum(t.get("tiempo_s") or 0 for t in cuenta), 1),
         "primera_accion_mediana_s": _med([t.get("primera_accion_s") for t in cuenta]),
         "llamadas_llm_media": round(statistics.mean([t["llm"]["llamadas"] for t in cuenta]), 2) if cuenta else None,
         "tokens_entrada": sum(t["llm"]["entrada"] for t in cuenta),
         "tokens_cache": sum(t["llm"]["cache"] for t in cuenta),
         "tokens_salida": sum(t["llm"]["salida"] for t in cuenta),
         "tokens_entrada_media": round(statistics.mean([t["llm"]["entrada"] for t in cuenta])) if cuenta else None,
         "coste_usd": round(sum(t["llm"].get("coste_usd") or 0 for t in cuenta), 6),
         "capturas": sum(t["herramientas"]["capturas"] for t in cuenta),
         "herramientas": sum(t["herramientas"]["total"] for t in cuenta),
         "fallidas": sum(t["herramientas"]["fallidas"] for t in cuenta),
         "bloqueadas": sum(t["herramientas"]["bloqueadas"] for t in cuenta),
         "una_llamada": sum(1 for t in cuenta if t.get("una_llamada"))}
    por_cat: dict[str, dict] = {}
    for t in cuenta:
        c = por_cat.setdefault(t["categoria"], {"tareas": 0, "aciertos": 0, "tiempos": [], "tokens": []})
        c["tareas"] += 1
        c["aciertos"] += bool(t.get("exito"))
        c["tiempos"].append(t.get("tiempo_s"))
        c["tokens"].append(t["llm"]["entrada"])
    s["por_categoria"] = {k: {"tareas": v["tareas"], "aciertos": v["aciertos"], "tiempo_mediana_s": _med(v["tiempos"]),
                              "tokens_entrada_mediana": round(_med(v["tokens"]) or 0)} for k, v in por_cat.items()}
    return s


def _f(x, nd=1):
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:.{nd}f}".replace(".", ",")
    return f"{x:,}".replace(",", ".") if isinstance(x, int) else str(x)


def markdown(run: dict) -> str:
    s = run["resumen"]
    seco = run["modo"] == "seco"
    L = [f"# Banco de pruebas de Artemis — {run['fecha']} ({run['modo']}, {run['plataforma']})", ""]
    if seco:
        L += ["> Modo **seco**: modelo de mentira con guion; las herramientas, la app de prueba y los verificadores son "
              "reales. Tokens ESTIMADOS (caracteres/3,5) y tiempos sin la latencia del modelo: sirve para probar el "
              "banco y medir el coste de las herramientas, no para comparar con otros agentes.", ""]
    L += [f"Motor: {run['motor']['proveedor']} / {run['motor']['modelo']} · modo de Artemis: {run['motor']['modo_aura']} · "
          f"herramientas que ve el modelo: {run['prompt']['herramientas']} ({_f(run['prompt']['chars_herramientas'])} "
          f"caracteres) · prompt de sistema: {_f(run['prompt']['chars_sistema'])} caracteres", "",
          "## Resumen", "",
          f"- Aciertos: **{s['aciertos']}/{s['tareas']}** ({_f(s['acierto_pct'])} %)"
          + (f" · omitidas: {s['omitidas']}" if s["omitidas"] else ""),
          f"- Tiempo hasta la respuesta final: mediana **{_f(s['tiempo_mediana_s'], 2)} s** (total {_f(s['tiempo_total_s'])} s); "
          f"hasta la primera acción: mediana {_f(s['primera_accion_mediana_s'], 2)} s",
          f"- Llamadas al modelo por tarea: media {_f(s['llamadas_llm_media'], 2)}; resueltas en una sola llamada: "
          f"{s['una_llamada']}",
          f"- Tokens: entrada {_f(s['tokens_entrada'])} (de caché {_f(s['tokens_cache'])}), salida {_f(s['tokens_salida'])}; "
          f"media de entrada por tarea {_f(s['tokens_entrada_media'])}" + (" (estimados)" if seco else ""),
          f"- Coste estimado: {s['coste_usd']:.4f} USD".replace(".", ",") + (" (precios de engine.PRICES)" if not seco else ""),
          f"- Herramientas: {s['herramientas']} llamadas, {s['fallidas']} fallidas, {s['bloqueadas']} bloqueadas por el "
          f"banco; capturas de pantalla: **{s['capturas']}**", "",
          "## Tareas", "",
          "| tarea | categoría | ok | tiempo s | 1.ª acción s | llamadas LLM | tokens in (caché) / out | herr. (fall./bloq.) | capt. | respuesta |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for t in run["tareas"]:
        if t.get("estado") == "omitida":
            L.append(f"| {t['id']} | {t['categoria']} | omitida | | | | | | | {t.get('motivo', '')} |")
            continue
        h, m = t["herramientas"], t["llm"]
        resp = (t.get("respuesta") or "").replace("|", "/").replace("\n", " ")
        L.append(f"| {t['id']}{' (prep.)' if t.get('preparacion') else ''} | {t['categoria']} | "
                 f"{'✓' if t.get('exito') else '✗'} | {_f(t.get('tiempo_s'), 2)} | {_f(t.get('primera_accion_s'), 2)} | "
                 f"{m['llamadas']} | {_f(m['entrada'])} ({_f(m['cache'])}) / {_f(m['salida'])} | "
                 f"{h['total']} ({h['fallidas']}/{h['bloqueadas']}) | {h['capturas']} | {resp[:90]} |")
    L += ["", "## Por categoría", "", "| categoría | aciertos | tiempo mediana s | tokens entrada mediana |", "|---|---|---|---|"]
    for k, v in s["por_categoria"].items():
        L.append(f"| {k} | {v['aciertos']}/{v['tareas']} | {_f(v['tiempo_mediana_s'], 2)} | {_f(v['tokens_entrada_mediana'])} |")
    fallos = [t for t in run["tareas"] if t.get("estado") != "omitida" and not t.get("exito")]
    if fallos:
        L += ["", "## Fallos", ""]
        for t in fallos:
            L.append(f"- **{t['id']}**: " + "; ".join(d for d in t.get("verificacion", []) if d.startswith("✗"))
                     + (f" — error: {t['error']}" if t.get("error") else ""))
    lentas = sorted([t for t in run["tareas"] if t.get("tiempo_s") is not None and not t.get("preparacion")],
                    key=lambda t: -t["tiempo_s"])[:5]
    if lentas:
        L += ["", "## Las más lentas (dónde se va el tiempo)", "",
              "| tarea | tiempo s | modelo s | herramientas s | resto s | herramienta más lenta |", "|---|---|---|---|---|---|"]
        for t in lentas:
            lenta = t["herramientas"].get("mas_lenta") or {}
            L.append(f"| {t['id']} | {_f(t['tiempo_s'], 2)} | {_f(t['llm']['ms'] / 1000, 2)} | "
                     f"{_f(t['herramientas']['ms'] / 1000, 2)} | {_f(t.get('resto_s'), 2)} | "
                     f"{lenta.get('nombre', '—')} {_f((lenta.get('ms') or 0) / 1000, 2)} s |")
    bloq = [(t["id"], c) for t in run["tareas"] for c in t.get("herramientas", {}).get("secuencia", [])
            if c.get("bloqueada")]
    if bloq:
        L += ["", "## Llamadas que el banco bloqueó", "",
              "Cuentan como herramientas fallidas y suelen costar un turno más del modelo; si la regla era demasiado "
              "estricta para lo que Artemis haría de verdad, es un coste del banco, no de Artemis.", ""]
        for tid, c in bloq:
            L.append(f"- {tid}: `{c['nombre']}` {json.dumps(c.get('args', {}), ensure_ascii=False)[:120]} — "
                     f"{c['bloqueada']}")
    L += ["", "## Comparación", ""] + comparacion(run)
    L += ["", "Métricas: ver `aura/banco/resultados/README.md`."]
    return "\n".join(L) + "\n"


def comparacion(run: dict) -> list[str]:
    s = run["resumen"]
    try:
        refs = json.loads((HERE / "referencias.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        refs = {"agentes": []}
    L = ["| agente | tareas | acierto | tiempo por tarea | llamadas al modelo | tokens por tarea | capturas | fuente |",
         "|---|---|---|---|---|---|---|---|",
         f"| Artemis ({run['modo']}, {run['plataforma']}) | {s['tareas']} cotidianas de este banco | {_f(s['acierto_pct'])} % | "
         f"mediana {_f(s['tiempo_mediana_s'], 2)} s | {_f(s['llamadas_llm_media'], 2)} | "
         f"{_f(s['tokens_entrada_media'])} entrada{' (estim.)' if run['modo'] == 'seco' else ''} | {s['capturas']} | "
         f"esta corrida |"]
    notas = []
    for a in refs.get("agentes", []):
        v = a.get("valores") or {}
        sd = "sin datos publicados"
        L.append(f"| {a['nombre']} | {v.get('tareas', sd)} | {v.get('acierto', sd)} | {v.get('tiempo_por_tarea', sd)} | "
                 f"{v.get('llamadas_al_modelo', sd)} | {v.get('tokens_por_tarea', sd)} | {v.get('capturas', sd)} | "
                 + (", ".join(f"[{f['titulo']}]({f['url']})" for f in a.get("fuentes", [])) or sd) + " |")
        if a.get("nota"):
            notas.append(f"- {a['nombre']}: {a['nota']}")
    return L + ([""] + notas if notas else [])


def escribir(run: dict, carpeta: Path) -> tuple[Path, Path]:
    carpeta.mkdir(parents=True, exist_ok=True)
    base = carpeta / f"{run['fecha'].replace(':', '').replace(' ', '_')}_{run['modo']}_{run['plataforma']}"
    j, m = base.with_suffix(".json"), base.with_suffix(".md")
    j.write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    m.write_text(markdown(run), encoding="utf-8", newline="\n")
    return j, m


if __name__ == "__main__":  # volver a escribir el .md de una corrida: python informe.py resultados/<archivo>.json
    import sys
    for a in sys.argv[1:]:
        j = Path(a)
        run = json.loads(j.read_text(encoding="utf-8"))
        run["resumen"] = resumen(run["tareas"])
        j.with_suffix(".md").write_text(markdown(run), encoding="utf-8", newline="\n")
        print(j.with_suffix(".md"))
