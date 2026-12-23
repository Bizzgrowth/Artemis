"""The global hotkey (Ctrl+Space: talk to Artemis) without GTK's Keybinder.

    atajo.registrar(app.talk)            -> bool   # Windows: RegisterHotKey on its own thread
    atajo.registrar(fn, "Ctrl+Alt+F9")   -> bool   # any other key ("<Primary>space", GTK's form, works too)
    atajo.quitar()                                 # unregister them all (or quitar("Ctrl+Space"))

Windows: a thread with its own message queue registers the key and waits for WM_HOTKEY; each press runs fn on the
interface thread (bucle.post). Linux on X11 (Qt's xcb platform): Keybinder grabs the key on GDK's X connection; its
events come through GLib's default main context, which is Qt's own loop there (QXcbGlibEventDispatcher), so each
press also runs fn on the interface thread. Elsewhere (Wayland without X, macOS, Qt's offscreen platform) it
returns False without doing anything."""

from __future__ import annotations

import os
import sys
import threading

import bucle  # noqa: E402

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT, WM_USER, PM_NOREMOVE = 0x0312, 0x0012, 0x0400, 0x0000
_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "primary": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT,
         "win": MOD_WIN, "super": MOD_WIN, "meta": MOD_WIN}
_KEYS = {"space": 0x20, "espacio": 0x20, "enter": 0x0D, "return": 0x0D, "tab": 0x09, "escape": 0x1B, "esc": 0x1B,
         "pause": 0x13, "insert": 0x2D, "home": 0x24, "end": 0x23}
_active: dict[str, "_Hotkey"] = {}
_ids = iter(range(0xA0A0, 0xBFFF))


def parse(tecla: str) -> tuple[int, int]:
    """«Ctrl+Space», «<Primary>space», «Ctrl+Alt+F9», «Ctrl+K» -> (modifiers, virtual key)."""
    t = tecla.strip()
    mods, rest = 0, t
    if t.startswith("<"):  # GTK accelerator: <Primary><Shift>space
        while rest.startswith("<") and ">" in rest:
            name, rest = rest[1:].split(">", 1)
            mods |= _MODS.get(name.lower(), 0)
        key = rest
    else:
        parts = [p for p in t.replace("-", "+").split("+") if p]
        key = parts[-1]
        for p in parts[:-1]:
            mods |= _MODS.get(p.lower(), 0)
    k = key.strip().lower()
    if k in _KEYS:
        return mods, _KEYS[k]
    if len(k) == 1 and k.isalnum():
        return mods, ord(k.upper())
    if k.startswith("f") and k[1:].isdigit() and 1 <= int(k[1:]) <= 24:
        return mods, 0x70 + int(k[1:]) - 1
    raise ValueError(f"tecla desconocida «{key}»")


class _Hotkey:
    def __init__(self, fn, mods: int, vk: int):
        self.fn, self.mods, self.vk = fn, mods, vk
        self.id = next(_ids)
        self.ok = False
        self.thread_id = 0
        self.presses = 0
        self.error = ""
        self._ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="aura-atajo")

    def start(self, timeout: float = 3.0) -> bool:
        self.thread.start()
        self._ready.wait(timeout)
        return self.ok

    def _run(self) -> None:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
                                        wintypes.UINT]
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, WM_USER, WM_USER, PM_NOREMOVE)  # this thread's queue
        self.thread_id = kernel32.GetCurrentThreadId()
        self.ok = bool(user32.RegisterHotKey(None, self.id, self.mods | MOD_NOREPEAT, self.vk))
        if not self.ok:
            self.error = f"RegisterHotKey falló ({ctypes.get_last_error()}): otra aplicación usa esa tecla"
        self._ready.set()
        if not self.ok:
            return
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam == self.id:
                    self.presses += 1
                    bucle.post(self.fn)
        finally:
            user32.UnregisterHotKey(None, self.id)

    def stop(self) -> None:
        if self.thread_id and self.thread.is_alive():
            import ctypes
            ctypes.WinDLL("user32").PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            self.thread.join(2.0)


def accel(tecla: str) -> str:
    """«Ctrl+Space» -> «<Primary>space» (GTK's accelerator form, what Keybinder takes); GTK's form unchanged."""
    t = tecla.strip()
    if t.startswith("<"):
        return t
    parts = [p for p in t.replace("-", "+").split("+") if p]
    names = {"ctrl": "<Primary>", "control": "<Primary>", "primary": "<Primary>", "alt": "<Alt>",
             "shift": "<Shift>", "win": "<Super>", "super": "<Super>", "meta": "<Super>"}
    mods = "".join(names.get(p.lower(), "") for p in parts[:-1])
    key = parts[-1] if parts else ""
    key = {"espacio": "space", "enter": "Return", "return": "Return", "esc": "Escape"}.get(key.lower(), key)
    return mods + (key.lower() if key.lower() == "space" or len(key) == 1 else key)  # «k», not «K» (= Shift+k)


class _X11Hotkey:
    """Keybinder (X11) behind the same handle as the Windows one: .ok, .presses, .error, stop()."""

    def __init__(self, fn, tecla: str):
        self.fn, self.accel = fn, accel(tecla)
        self.ok = False
        self.presses = 0
        self.error = ""
        self.thread_id = 0
        self.thread = threading.current_thread()
        self._kb = None

    def start(self) -> bool:
        try:
            import gi
            gi.require_version("Keybinder", "3.0")
            from gi.repository import Keybinder
            Keybinder.init()
            self._kb = Keybinder
            self.ok = bool(Keybinder.bind(self.accel, self._pressed))
            if not self.ok:
                self.error = f"Keybinder no pudo tomar {self.accel}: otra aplicación usa esa tecla"
        except (ImportError, ValueError) as exc:
            self.error = f"sin Keybinder ({exc}): instala gir1.2-keybinder-3.0"
        return self.ok

    def _pressed(self, *_a) -> None:
        self.presses += 1
        bucle.post(self.fn)

    def stop(self) -> None:
        if self.ok and self._kb is not None:
            try:
                self._kb.unbind(self.accel)
            except Exception:  # noqa: BLE001
                pass
            self.ok = False


def _x11() -> bool:
    """Qt draws on X11 here (not offscreen, not Wayland): Keybinder can grab keys."""
    if not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"):
        return False
    try:
        from PySide6.QtGui import QGuiApplication
        return QGuiApplication.platformName() == "xcb"
    except ImportError:
        return False


def registrar(fn, tecla: str = "Ctrl+Space") -> bool:
    """Run fn (on the interface thread) each time the key is pressed anywhere. True if it is registered."""
    if _x11():
        quitar(tecla)
        hk = _X11Hotkey(fn, tecla)
        if not hk.start():
            print(f"atajo: {hk.error}", file=sys.stderr)
            return False
        _active[tecla] = hk
        return True
    if sys.platform != "win32":
        return False
    try:
        mods, vk = parse(tecla)
    except ValueError:
        return False
    quitar(tecla)
    hk = _Hotkey(fn, mods, vk)
    if not hk.start():
        return False
    _active[tecla] = hk
    return True


def quitar(tecla: str | None = None) -> None:
    for k in ([tecla] if tecla else list(_active)):
        hk = _active.pop(k, None)
        if hk is not None:
            hk.stop()


def activo(tecla: str = "Ctrl+Space"):
    """The registered hotkey (for tests and diagnostics): .ok, .presses, .error, .thread_id; else None."""
    return _active.get(tecla)
