"""One picture of every browser (browsers -> windows normal / private, which is in front -> tabs, with or without
Artemis's extension) and the hands for the windows the extension does not reach: this system's implementation under
one name, like desktop.py.

`import browser_map` gives browser_map_windows on Windows (UI Automation, Win32) and browser_map_linux elsewhere
(AT-SPI, Wnck). Both offer the same functions and data: ventanas() / asegurar() / refrescar() / privada() /
resumen() / elegir() / donde() / lanzar() / por_extension() / hosts_de() / pestanas_ax() / pagina() / cargada() /
ax() and the shared state _info, _wins, _apps, ctx, _ultima, _abiertas.
"""

import importlib
import sys

_IMPL = {"win32": "browser_map_windows"}.get(sys.platform, "browser_map_linux")
sys.modules[__name__] = importlib.import_module(_IMPL)
