"""Login forms outside the browser extension's reach (private windows, desktop apps, embedded pages), for boveda.py:
this system's implementation under one name, like desktop.py.

    probar(info) -> {"kinds": {usuario|clave: field}, "why", "host", "secure", "app", "web", "xid", "pid", "title"}
    rellenar(plan, values) -> {"done": [...], "bad": [...], "error": ""}
    ventana_de(a) -> the window info (desktop._resolve) or None
"""

import importlib
import sys

_IMPL = {"win32": "formularios_windows"}.get(sys.platform, "formularios_linux")
sys.modules[__name__] = importlib.import_module(_IMPL)
