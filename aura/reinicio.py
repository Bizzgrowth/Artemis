"""Restarting Artemis without cutting anybody off. One path for all three who ask (a finished improvement, him, Claude
Code): the request waits here, she restarts herself when nobody is talking, and tells him once she can hear him again.

20/12: «Terminé la mejora de mi código» was queued and the restart ordered 91 ms later, because she only looked
at whether her voice was SOUNDING, not at whether it still had something to say.

Files (config dir): `reinicio_pedido.json` = asked, not done yet; `reinicio_aviso.json` = what to say when back.
No GTK here; the app calls libre() on its tick."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import rutas

CALMA_S = 3.0  # nobody (he, she) has made a sound for this long before she goes
AVISO_CADUCA_S = 600  # an older notice is about another restart: not said
DIR = rutas.config()  # ~/.config/aura on Linux, %APPDATA%\Aura on Windows


def _pedido() -> Path:
    return DIR / "reinicio_pedido.json"


def _aviso() -> Path:
    return DIR / "reinicio_aviso.json"


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _read(path: Path) -> dict | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("ts"), (int, float)) else None
    except (OSError, ValueError):
        return None


def frase(texto: str, tope: int = 170) -> str:
    """The first sentence of a result, whole words, to be heard: no paths, no markdown."""
    t = re.sub(r"[`*_#]+", "", " ".join((texto or "").split()))
    t = re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡])", t)[0].strip()
    if len(t) > tope:
        t = t[:tope].rsplit(" ", 1)[0].rstrip(" ,;:(") + "…"
    return t


def pedir(por: str, decir: str = "", pronto: bool = False) -> None:
    """Ask for a restart. `decir`: what she says once she is back. `pronto`: he asked for it, so she only waits for
    her own answer, not for the time he has to go on talking."""
    old = _read(_pedido())
    if old and old.get("decir") and not decir:
        decir = old["decir"]  # two requests before the restart: the improvement's news is not lost
    _write(_pedido(), {"ts": time.time(), "por": por, "decir": decir, "pronto": bool(pronto or (old or {}).get("pronto"))})


def pendiente() -> dict | None:
    return _read(_pedido())


def al_arrancar() -> None:
    """At startup: whatever was asked before is done by now, however she was restarted."""
    d = _read(_pedido())
    _pedido().unlink(missing_ok=True)
    if d and time.time() - d["ts"] < 12 * 3600:
        _write(_aviso(), {**d, "ts": time.time()})


def aviso() -> str:
    """What to say now that she is back, once ("" = nothing)."""
    d = _read(_aviso())
    _aviso().unlink(missing_ok=True)
    if not d or time.time() - d["ts"] > AVISO_CADUCA_S:
        return ""
    return str(d.get("decir") or "")


class Espera:
    """Decides the moment. libre() is called on every tick with what is going on right now."""

    def __init__(self) -> None:
        self.desde: float | None = None  # since when everything is quiet

    def libre(self, ahora: float, ocupada: bool, hasta: float, pronto: bool = False) -> bool:
        """`ocupada`: she works, sounds or has something queued to say, or he is talking. `hasta`: until when he may
        go on without her name (monotonic, like `ahora`)."""
        if ocupada or (not pronto and ahora < hasta):
            self.desde = None
            return False
        if self.desde is None:
            self.desde = ahora
        return ahora - self.desde >= (1.0 if pronto else CALMA_S)
