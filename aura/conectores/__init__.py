"""Conectores: Artemis uses online services through their APIs (not the browser), each connected in 1–3 clicks.

One compact engine tool for every service (every token of a tool spec is paid on every call):
    conector()                                   -> which services are connected / can be connected
    conector(servicio=gmail, accion=herramientas) -> that service's actions, on demand
    conector(servicio=gmail, accion=buscar, args={"q": "is:unread"})
    conector(servicio=notion, accion=conectar)   -> opens the consent page (approval: «credenciales»)

Risky actions (send, delete, pay, publish) are classified by categoria() for tasks.needs_confirm, so Artemis's three
modes decide whether she asks first. See CATALOGO.md for every service, its path and status.

Registration (aura_app, like medios/cambios): `import conectores; conectores.register(engine.desktop)`."""

from __future__ import annotations

from .nucleo import (categoria, conectados, conectar, conectado, desconectar, describir, herramienta,  # noqa: F401
                     servicio, servicios, texto_estado)
from .red import ErrorConector  # noqa: F401

__all__ = ["categoria", "conectados", "conectar", "conectado", "desconectar", "describir", "herramienta", "servicio",
           "servicios", "texto_estado", "ErrorConector", "TOOLS", "TOOL_CLASS", "register"]

import re as _re

from . import nativos as _nativos, nucleo as _nucleo

DESCRIPCION = "Servicios por API (Gmail, Outlook, GitHub, Notion…): sin servicio los lista; accion=herramientas|conectar|<acción>."
PARAMS = {"type": "object", "properties": {
    "servicio": {"type": "string"}, "accion": {"type": "string"}, "args": {"type": "string", "description": "JSON"}}}

TOOLS = {"conector": (herramienta, DESCRIPCION, PARAMS)}
TOOL_CLASS = {"conector": "read"}  # no keyboard/mouse: runs in parallel with the hands
# Only while a mailbox with `codigo` is connected (Gmail, Outlook): a sign-in that e-mails a code is finished by her.
CODIGO = (" Si una web o app que manejas pide un código que llegó por correo: codigo(de=servicio) y escríbelo tú; no "
          "lo pidas, digas ni anotes.")


def _params_cortos(p: str) -> str:
    p = _re.sub(r"\s*\((?!AAAA)[^)]*\)", "", p)  # examples go; a date's format stays
    return ",".join(x.strip().replace(" | ", "|") for x in p.split(",") if x.strip())


NINGUNO = (" AHORA NINGUNO ESTÁ CONECTADO: todavía no puedes leer su Gmail, códigos, Drive ni agenda por aquí; dilo así y "
           "ofrece conectarlo (accion=conectar).")


def descripcion() -> str:
    """The spec's text: the base, plus each connected service with its actions and their arguments, so
    «¿cuántos correos sin leer tengo?» is one call (gmail contar), not list → actions → call. It changes only when a
    service is connected or disconnected (the provider's prompt cache is rebuilt once then); with nothing connected
    it says so: she told him she could already read his Gmail with no account linked."""
    partes = []
    codigo = False
    try:
        for svc in conectados():
            tabla = _nativos.ACCIONES.get(svc.get("adaptador") or "") or {}
            codigo = codigo or "codigo" in tabla
            if tabla:
                acc = " ".join(f"{k}({_params_cortos(f[2])})" for k, f in tabla.items())
                partes.append(f"{svc['id']}: {acc}")
            else:
                partes.append(f"{svc['id']}: accion=herramientas")
    except Exception:  # noqa: BLE001  (a broken state file never takes the tool away)
        partes = []
    if not partes:
        return DESCRIPCION + NINGUNO
    return (DESCRIPCION + " args JSON. Conectados (úsalos, no el navegador) → " + "; ".join(partes) + "."
            + (CODIGO if codigo else ""))


def register(desktop) -> None:
    """Add the tool to the desktop registry at startup (read class, thread-safe: it never touches the UI); its
    description follows what is connected (see descripcion)."""
    def actualizar() -> None:
        desktop.TOOLS["conector"] = (herramienta, descripcion(), PARAMS)

    actualizar()
    _nucleo.AL_CAMBIAR[:] = [f for f in _nucleo.AL_CAMBIAR if getattr(f, "__name__", "") != "actualizar"]
    _nucleo.AL_CAMBIAR.append(actualizar)
    getattr(desktop, "TOOL_CLASS", {}).update(TOOL_CLASS)
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("conector")
