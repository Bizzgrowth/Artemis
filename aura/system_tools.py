"""Low-level desktop actions without looking at the screen: this system's implementation, under one name.

`import system_tools` gives system_tools_windows on Windows and system_tools_linux elsewhere (macOS:
system_tools_macos, when it exists). Same functions and constants on every system.
"""

import importlib
import sys

_IMPL = {"win32": "system_tools_windows", "darwin": "system_tools_macos"}.get(sys.platform, "system_tools_linux")
sys.modules[__name__] = importlib.import_module(_IMPL)
