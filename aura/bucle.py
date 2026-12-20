"""The app's main loop, whatever draws the interface (GTK on Linux today, Qt on every system).

Work done on other threads (the engine, tools, the ear, the store) hops onto the interface thread with post(fn);
after(ms, fn) runs fn later on that thread (return True from fn to run it again, like GLib). The app picks the
backend once at start: usar_gtk() or usar_qt(). Without one (tests, scripts), the first call picks GTK if it can
be imported, else runs fn at once on the calling thread.
"""

from __future__ import annotations

import threading
from typing import Callable

_backend = None


class _Directo:
    """No interface: post() runs at once; after() uses a timer thread."""
    name = "directo"

    def post(self, fn: Callable) -> None:
        fn()

    def after(self, ms: int, fn: Callable):
        def run():
            if fn():
                t[0] = threading.Timer(ms / 1000, run)
                t[0].daemon = True
                t[0].start()
        t = [threading.Timer(ms / 1000, run)]
        t[0].daemon = True
        t[0].start()
        return t

    def cancel(self, handle) -> None:
        if handle:
            handle[0].cancel()

    def iterate(self) -> None:
        threading.Event().wait(0.05)

    def on_main(self) -> bool:
        return threading.current_thread() is threading.main_thread()


class _Gtk:
    name = "gtk"

    def __init__(self):
        from gi.repository import GLib
        self.GLib = GLib

    def post(self, fn: Callable) -> None:
        self.GLib.idle_add(lambda: (fn(), False)[1])

    def after(self, ms: int, fn: Callable):
        return self.GLib.timeout_add(ms, lambda: bool(fn()))

    def cancel(self, handle) -> None:
        import gtk_safe  # double-remove safe, from any thread
        gtk_safe.source_remove(handle)

    def iterate(self) -> None:
        self.GLib.MainContext.default().iteration(True)

    def on_main(self) -> bool:
        return threading.current_thread() is threading.main_thread()


class _Handle:
    """A Qt timer handle: always true, like a GLib source id."""
    t = None

    def __bool__(self) -> bool:
        return True


class _Qt:
    name = "qt"

    def __init__(self):
        from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, Signal, Slot

        class Hop(QObject):
            run = Signal(object)

            @Slot(object)
            def _call(self, fn):
                fn()

        self.QTimer, self.QEventLoop, self.QCoreApplication = QTimer, QEventLoop, QCoreApplication
        self.hop = Hop()  # created on the interface thread: its slot runs there
        self.hop.run.connect(self.hop._call)
        self.timers: set = set()

    def post(self, fn: Callable) -> None:
        self.hop.run.emit(fn)

    def after(self, ms: int, fn: Callable):
        holder = _Handle()

        def start():
            t = self.QTimer()
            t.setInterval(ms)

            def tick():
                if not fn():
                    t.stop()
                    self.timers.discard(t)
            t.timeout.connect(tick)
            self.timers.add(t)
            holder.t = t
            t.start()
        if self.on_main():
            start()
        else:
            self.post(start)
        return holder

    def cancel(self, handle) -> None:
        t = getattr(handle, "t", None)
        if t is not None:
            def stop():
                t.stop()
                self.timers.discard(t)
            self.post(stop) if not self.on_main() else stop()

    def iterate(self) -> None:
        self.QCoreApplication.processEvents(self.QEventLoop.WaitForMoreEvents, 50)

    def on_main(self) -> bool:
        return threading.current_thread() is threading.main_thread()


def usar_gtk() -> None:
    global _backend
    _backend = _Gtk()


def usar_qt() -> None:
    """Call on the interface thread, after creating the QApplication."""
    global _backend
    _backend = _Qt()


def _b():
    global _backend
    if _backend is None:
        try:
            _backend = _Gtk()
        except Exception:  # noqa: BLE001 - no GTK here
            _backend = _Directo()
    return _backend


def post(fn: Callable) -> None:
    """Run fn on the interface thread (soon, in order)."""
    _b().post(fn)


def after(ms: int, fn: Callable):
    """Run fn on the interface thread in ms; again every ms while it returns True. Returns a handle for cancel()."""
    return _b().after(ms, fn)


def cancel(handle) -> int:
    """Stop a pending after(); safe twice and with 0/None. Returns 0, so `self.timer = bucle.cancel(self.timer)`."""
    if handle:
        _b().cancel(handle)
    return 0


def iterate() -> None:
    """Process pending interface events once (for a wait on the interface thread that must keep it alive)."""
    _b().iterate()


def nombre() -> str:
    return _b().name
