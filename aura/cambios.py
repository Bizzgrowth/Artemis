"""Her own change log: CAMBIOS.md next to this file (newest first). Tool `novedades`: what changed lately,
so she can say what she can do now and, if one of those fails, ask for the fix with `mejora iniciar`."""
from __future__ import annotations

import re
from pathlib import Path

PATH = Path(__file__).resolve().parent / "CAMBIOS.md"


def entries() -> list[tuple[str, str]]:
    """[(«version · date», line)] newest first."""
    out, day = [], ""
    try:
        for ln in PATH.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^##\s+(.+)$", ln)
            if m:
                day = m.group(1).strip()
            elif ln.startswith("- ") and day:
                out.append((day, ln[2:].strip()))
    except OSError:
        pass
    return out


def version() -> str:
    """The newest version heading of CAMBIOS.md (the code on disk now)."""
    for d, _t in entries():
        m = re.match(r"(\d+\.\d+\.\d+)", d)
        if m:
            return m.group(1)
    return "?"


RUNNING = version()  # read once when Artemis starts: the version this process runs


def novedades(a: dict) -> dict:
    rows = entries()
    area = str(a.get("area") or "").strip().lower()
    if area:
        rows = [r for r in rows if area in r[1].lower()]
    desde = str(a.get("desde") or "").strip()
    if desde:
        rows = [r for r in rows if r[0].split("· ")[-1] >= desde]
    try:
        n = max(1, min(40, int(a.get("n") or 25)))
    except ValueError:
        n = 25
    now = version()
    head = (f"Versión en marcha: {RUNNING}; en el código: {now}"
            + (" (hay cambios nuevos: se activan al reiniciarme)." if now != RUNNING else " (al día).") + "\n")
    if not rows:
        return {"text": head + "No hay cambios registrados con eso.", "ok": True}
    text = head + "\n".join(f"{d} {t}" for d, t in rows[:n])
    return {"text": text + ("\n(si algo de esto falla, pide la mejora con mejora iniciar)"), "ok": True}


def register(desktop) -> None:
    P = getattr(desktop, "P", None)
    params = P(area="?voz|oído|navegador|descargas|memoria…", desde="?AAAA-MM-DD", n="?") if P else None
    desktop.TOOLS["novedades"] = (novedades, "Tus cambios recientes y tu versión (en marcha y en el código).", params)
    getattr(desktop, "TOOL_CLASS", {})["novedades"] = "read"
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("novedades")
