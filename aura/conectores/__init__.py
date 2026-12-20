"""Conectores: Aura uses online services through their APIs (not the browser), each connected in 1–3 clicks.

One compact engine tool for every service (every token of a tool spec is paid on every call):
    conector()                                   -> which services are connected / can be connected
    conector(servicio=gmail, accion=herramientas) -> that service's actions, on demand
    conector(servicio=gmail, accion=buscar, args={"q": "is:unread"})
    conector(servicio=notion, accion=conectar)   -> opens the consent page (approval: «credenciales»)

Risky actions (send, delete, pay, publish) are classified by categoria() for tasks.needs_confirm, so Aura's three
modes decide whether she asks first. See CATALOGO.md for every service, its path and status.

Registration (aura_app, like medios/cambios): `import conectores; conectores.register(engine.desktop)`."""

from __future__ import annotations

from .nucleo import (categoria, conectados, conectar, conectado, desconectar, describir, herramienta,  # noqa: F401
                     servicio, servicios, texto_estado)
from .red import ErrorConector  # noqa: F401

__all__ = ["categoria", "conectados", "conectar", "conectado", "desconectar", "describir", "herramienta", "servicio",
           "servicios", "texto_estado", "ErrorConector", "TOOLS", "TOOL_CLASS", "register"]

DESCRIPCION = "Servicios por API (Gmail, Outlook, GitHub, Notion…): sin servicio los lista; accion=herramientas|conectar|<acción>."
PARAMS = {"type": "object", "properties": {
    "servicio": {"type": "string"}, "accion": {"type": "string"}, "args": {"type": "string", "description": "JSON"}}}

TOOLS = {"conector": (herramienta, DESCRIPCION, PARAMS)}
TOOL_CLASS = {"conector": "read"}  # no keyboard/mouse: runs in parallel with the hands


def register(desktop) -> None:
    """Add the tool to the desktop registry at startup (read class, thread-safe: it never touches the UI)."""
    desktop.TOOLS.update(TOOLS)
    getattr(desktop, "TOOL_CLASS", {}).update(TOOL_CLASS)
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("conector")
