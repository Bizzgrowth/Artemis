"""Guards for GTK / GLib code that several threads can reach (see tests/test_gtk_threads.py).

GTK, GDK, Wnck and the default GLib main context belong to the main thread: Artemis's workers (tts, ear readers,
tools, memory, canal ...) hop onto it with GLib.idle_add. These helpers make that hard to get wrong:

    source_remove(sid)   remove a timeout/idle by id; 0/None, an id that already fired and an id removed twice are
                         all fine. `self._timer = gtk_safe.source_remove(self._timer)` (always returns 0)
"""
from __future__ import annotations

import threading

from gi.repository import GLib

_MAIN = threading.main_thread()


def on_main_thread() -> bool:
    return threading.current_thread() is _MAIN


def source_remove(sid) -> int:
    """Remove the GLib source `sid` if it still exists. Returns 0 so the caller can reset its bookkeeping."""
    if not sid:
        return 0
    if not on_main_thread():
        GLib.idle_add(lambda: (source_remove(sid), False)[1])
        return 0
    try:
        if GLib.MainContext.default().find_source_by_id(sid) is not None:
            GLib.source_remove(sid)
    except Exception:  # noqa: BLE001  a stale id is not worth an error
        pass
    return 0
