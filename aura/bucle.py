"""The app's main loop, whatever draws the interface (Qt on every system; GTK as the Linux fallback, AURA_UI=gtk).

Work done on other threads (the engine, tools, the ear, the store) hops onto the interface thread with post(fn);
after(ms, fn) runs fn later on that thread (return True from fn to run it again, like GLib). The app picks the
backend once at start: usar_gtk() or usar_qt(). Without one (tests, scripts), the first call picks GTK if it can
be imported, else runs fn at once on the calling thread.

Linux with Qt: Qt's xcb loop is GLib's default main context, so GLib.idle_add (system_tools.on_main), Gdk/Wnck
events and Keybinder run on this same thread inside it; post()/after() go through Qt.
"""

from __future__ import annotations

import re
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


def on_main() -> bool:
    """True on the interface thread (the main thread)."""
    return threading.current_thread() is threading.main_thread()


def llamar(fn: Callable, *args, timeout: float = 60.0):
    """Run fn(*args) on the interface thread and return its result. Already there: at once (posting to itself and
    waiting would freeze it until the timeout). No answer in `timeout` s: TimeoutError (never a silent None)."""
    if on_main() or _b().name == "directo":
        return fn(*args)
    box: dict = {}
    done = threading.Event()

    def call():
        try:
            box["v"] = fn(*args)
        except BaseException as exc:  # noqa: BLE001
            box["e"] = exc
        finally:
            done.set()

    post(call)
    if not done.wait(timeout):
        raise TimeoutError(f"la interfaz no respondió en {timeout:.0f} s")
    if "e" in box:
        raise box["e"]
    return box.get("v")


class Vigia:
    """Watchdog of the interface thread: every `cada_ms` it posts a heartbeat; a heartbeat that waits more than
    `umbral_ms` is a stall. The interface thread's stack is taken while it is stuck (that is the culprit), and when
    the heartbeat finally runs, on_stall(ms, stack) is called from the watchdog's own thread (never the stuck one).
    Costs one tiny posted call per `cada_ms` and nothing else."""

    def __init__(self, on_stall: Callable | None = None, umbral_ms: float = 100.0, cada_ms: float = 50.0):
        self.on_stall = on_stall
        self.umbral = umbral_ms / 1000.0
        self.cada = cada_ms / 1000.0
        self.stalls: list[tuple[float, str]] = []  # (ms, stack), the last 50
        self.max_ms = 0.0
        self.beats = 0
        self._stop = threading.Event()
        self._th: threading.Thread | None = None

    def start(self) -> "Vigia":
        if _b().name == "directo":
            return self  # no interface loop: nothing can stall it
        self._th = threading.Thread(target=self._run, daemon=True, name="aura-vigia")
        self._th.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        import sys
        import time
        import traceback
        main_id = threading.main_thread().ident
        while not self._stop.is_set():
            ran = threading.Event()
            t0 = time.monotonic()
            post(ran.set)
            stack = ""
            if not ran.wait(self.umbral):
                frames = sys._current_frames()
                frame = frames.get(main_id)  # where the interface thread is stuck right now
                if frame is not None:
                    stack = "".join(traceback.format_stack(frame, limit=14))[-2500:]
                    # When it is stuck inside Qt/GTK itself (no Python frame of ours on top), the culprit is often
                    # another thread holding the GIL or the toolkit: their innermost frames of our code, by name.
                    names = {t.ident: t.name for t in threading.enumerate()}
                    busy = []
                    for ident, f in frames.items():
                        if ident in (main_id, threading.get_ident()):
                            continue
                        ours = [fs for fs in traceback.extract_stack(f, limit=30)
                                if "/aura/" in fs.filename.replace(chr(92), "/").lower()]
                        top = traceback.extract_stack(f, limit=1)
                        if top and top[-1].name in ("wait", "get", "_wait_for_tstate_lock", "select", "accept",
                                                    "readline", "read", "recv", "recv_into", "sleep"):
                            continue  # idle: waiting for work
                        if ours:
                            fs = ours[-1]
                            short = fs.filename.replace(chr(92), "/").rsplit("/", 1)[-1]
                            line = (top[-1].line or "").strip()[:70] if top else ""
                            if re.search(r"\.(get|wait|join|recv|read|readline|accept|select|sleep)\(", line):
                                continue  # blocked in C waiting for work (a SimpleQueue.get has no Python frame)
                            busy.append(f"{names.get(ident, ident)}: {short}:{fs.lineno} {fs.name}: {line}")
                    if busy:
                        stack += "\n-- otros hilos ocupados --\n" + "\n".join(busy[:8])
                while not ran.wait(0.5) and not self._stop.is_set():
                    pass
            ms = (time.monotonic() - t0) * 1000.0
            self.beats += 1
            if stack and ms >= self.umbral * 1000.0:
                self.max_ms = max(self.max_ms, ms)
                self.stalls = (self.stalls + [(ms, stack)])[-50:]
                if self.on_stall is not None:
                    try:
                        self.on_stall(ms, stack)
                    except Exception:  # noqa: BLE001
                        pass
            self._stop.wait(self.cada)


def vigilar(on_stall: Callable | None = None, umbral_ms: float = 100.0, cada_ms: float = 50.0) -> Vigia:
    """Start the interface-thread watchdog (see Vigia)."""
    return Vigia(on_stall, umbral_ms, cada_ms).start()
