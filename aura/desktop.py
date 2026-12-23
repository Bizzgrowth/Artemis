"""Artemis's hands and eyes: this system's implementation, under one name.

`import desktop` gives desktop_windows on Windows and desktop_linux elsewhere (macOS: desktop_macos, when it
exists). Every implementation offers the same tools with the same names, arguments and results (TOOLS, specs(),
run(), tool_class(), THREAD_SAFE...), so the engine and the rest of Artemis never ask which system they run on.
"""

import importlib
import sys

_IMPL = {"win32": "desktop_windows", "darwin": "desktop_macos"}.get(sys.platform, "desktop_linux")
sys.modules[__name__] = importlib.import_module(_IMPL)
