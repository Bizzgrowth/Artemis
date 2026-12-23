"""His hands on the keyboard and the mouse, told apart from Artemis's: Windows (manos.py's API: Manos, ceder).

- Escape twice, quickly, stops her at once, whatever window he is in and without taking the key from any program.
- Before a real click or real typing she waits for his hand to be still a moment (`ceder`), instead of fighting him.

Keys are read as raw input (RegisterRawInputDevices, RIDEV_INPUTSINK) on one thread with its own message loop:
Windows copies every key to that thread AFTER giving it to its window, so nothing is taken or delayed. A low-level
keyboard hook (WH_KEYBOARD_LL) would also see them, but every key of every program waits for its answer, which here
is Python code behind the interpreter's lock; a hook that answers late is removed by Windows without a word.
Raw input says where each key comes from: a keyboard (a device handle) or a program (SendInput: no device; hers
carry AURA_TAG as their extra information). A program's key counts as his only when she has not just sent something
(remote desktops and on-screen keyboards type that way too). Mouse movement is not subscribed to (a gaming mouse
sends 1000 events a second): the system's last-input time (GetLastInputInfo) already says when his hand moved.
No key is ever stored: only «was it Escape» and when the last one was.
"""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes as wt

import manos

AURA_TAG = 0x41555241  # dwExtraInfo of every input Artemis makes (system_tools_windows.AURA_TAG)
VK_ESCAPE = 0x1B
WM_INPUT, WM_CLOSE, WM_DESTROY = 0x00FF, 0x0010, 0x0002
RIM_TYPEKEYBOARD, RID_INPUT, RIDEV_INPUTSINK, RIDEV_REMOVE = 1, 0x10000003, 0x00000100, 0x00000001
RI_KEY_BREAK = 1
HWND_MESSAGE = -3

_u = ctypes.WinDLL("user32", use_last_error=True)
_k = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


class _RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wt.USHORT), ("usUsage", wt.USHORT), ("dwFlags", wt.DWORD), ("hwndTarget", wt.HWND)]


class _RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wt.DWORD), ("dwSize", wt.DWORD), ("hDevice", wt.HANDLE), ("wParam", wt.WPARAM)]


class _RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", wt.USHORT), ("Flags", wt.USHORT), ("Reserved", wt.USHORT), ("VKey", wt.USHORT),
                ("Message", wt.UINT), ("ExtraInformation", wt.ULONG)]


class _RAWINPUT(ctypes.Structure):
    _fields_ = [("header", _RAWINPUTHEADER), ("keyboard", _RAWKEYBOARD)]


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]


_u.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
_u.GetLastInputInfo.restype = wt.BOOL
_k.GetTickCount.restype = wt.DWORD
_u.RegisterRawInputDevices.argtypes = [ctypes.POINTER(_RAWINPUTDEVICE), wt.UINT, wt.UINT]
_u.RegisterRawInputDevices.restype = wt.BOOL
_u.GetRawInputData.argtypes = [wt.HANDLE, wt.UINT, ctypes.c_void_p, ctypes.POINTER(wt.UINT), wt.UINT]
_u.GetRawInputData.restype = wt.UINT
_u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
_u.DefWindowProcW.restype = LRESULT
_u.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
_u.RegisterClassExW.restype = wt.ATOM
_u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
_u.CreateWindowExW.restype = wt.HWND
_u.DestroyWindow.argtypes = [wt.HWND]
_u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
_u.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
_u.GetMessageW.restype = ctypes.c_int
_u.TranslateMessage.argtypes = _u.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
_u.PostQuitMessage.argtypes = [ctypes.c_int]
_k.GetModuleHandleW.argtypes = [wt.LPCWSTR]
_k.GetModuleHandleW.restype = wt.HMODULE


def ultima_entrada() -> float:
    """When (time.monotonic) the last key or mouse movement reached Windows, from anyone; 0.0 if unknown."""
    li = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
    if not _u.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    idle_ms = (_k.GetTickCount() - li.dwTime) & 0xFFFFFFFF
    return time.monotonic() - idle_ms / 1000


def suya() -> float:
    """When his hand last moved or typed: his keys (seen here), and the system's last input when it came after
    hers (what she sends counts there too)."""
    t = ultima_entrada()
    if manos.es_mio() or t <= manos._mio_hasta:
        t = 0.0
    return max(manos.tecla_at, manos.raton_at, t)


def ceder(maximo: float = manos.CEDE_MAX_S) -> float:
    """Wait until he is not using the mouse or the keyboard. Seconds waited. Never on the interface's thread."""
    t0 = time.monotonic()
    if threading.current_thread() is threading.main_thread():
        return 0.0
    while time.monotonic() - suya() < manos.QUIETO_S and time.monotonic() - t0 < maximo:
        time.sleep(0.04)
    return time.monotonic() - t0


class Manos:
    """on_escape(n) is called from this object's thread when he presses Escape 2, 3... times in a row, quickly."""

    def __init__(self, on_escape=None):
        self.on_escape = on_escape
        self.vivo = False
        self.listo = threading.Event()
        self.visto = 0  # keys seen (his or hers): the tests ask for it
        self._hwnd = 0
        self._esc_at, self._esc_n = 0.0, 0
        self._abajo: set[int] = set()  # keys down now: while held, Windows repeats them
        self._proc = WNDPROC(self._wndproc)  # kept alive as long as the window
        threading.Thread(target=self._run, daemon=True, name="aura-manos").start()

    def parar(self) -> None:
        if self._hwnd:
            _u.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)

    def _tecla(self, vk: int, arriba: bool, de_programa: bool, extra: int) -> None:
        """One raw key: its virtual key, released or pressed, sent by a program (no device), its extra information."""
        if arriba:
            self._abajo.discard(vk)
            return
        if vk in self._abajo:
            return  # held: the repeats are not new presses
        self._abajo.add(vk)
        self.visto += 1
        if extra == AURA_TAG or (de_programa and manos.es_mio()):
            return
        now = time.monotonic()
        manos.tecla_at = now
        if vk != VK_ESCAPE:
            self._esc_n = 0  # Escape, letter, Escape is using a program, not calling her off
            return
        self._esc_n = self._esc_n + 1 if now - self._esc_at <= manos.DOBLE_S else 1
        self._esc_at = now
        if self._esc_n >= 2 and self.on_escape is not None:
            try:
                self.on_escape(self._esc_n)
            except Exception:  # noqa: BLE001  (the app's answer must not end this thread)
                pass

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            try:
                ri, size = _RAWINPUT(), wt.UINT(ctypes.sizeof(_RAWINPUT))
                n = _u.GetRawInputData(lparam, RID_INPUT, ctypes.byref(ri), ctypes.byref(size),
                                       ctypes.sizeof(_RAWINPUTHEADER))
                if n != 0xFFFFFFFF and n >= ctypes.sizeof(_RAWINPUTHEADER) and ri.header.dwType == RIM_TYPEKEYBOARD:
                    kb = ri.keyboard
                    if kb.VKey and kb.VKey != 0xFF:  # 0xFF: half of a two-part key (Pause, some laptop keys)
                        self._tecla(kb.VKey, bool(kb.Flags & RI_KEY_BREAK), not ri.header.hDevice,
                                    kb.ExtraInformation)
            except Exception:  # noqa: BLE001
                pass
        elif msg == WM_CLOSE:
            _u.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            _u.PostQuitMessage(0)
            return 0
        return _u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _run(self) -> None:
        hwnd = 0
        try:
            inst = _k.GetModuleHandleW(None)
            name = f"AuraManos{id(self):x}"
            wc = _WNDCLASSEXW(cbSize=ctypes.sizeof(_WNDCLASSEXW), lpfnWndProc=self._proc, hInstance=inst,
                              lpszClassName=name)
            if not _u.RegisterClassExW(ctypes.byref(wc)):
                return
            hwnd = _u.CreateWindowExW(0, name, "aura-manos", 0, 0, 0, 0, 0, wt.HWND(HWND_MESSAGE), None, inst, None)
            if not hwnd:
                return
            self._hwnd = hwnd
            dev = _RAWINPUTDEVICE(1, 6, RIDEV_INPUTSINK, hwnd)  # generic desktop / keyboard, also when not in front
            if not _u.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(_RAWINPUTDEVICE)):
                _u.DestroyWindow(hwnd)
                return
            self.vivo = True
            self.listo.set()
            msg = wt.MSG()
            while _u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:  # asleep until a key arrives
                _u.TranslateMessage(ctypes.byref(msg))
                _u.DispatchMessageW(ctypes.byref(msg))
        except (OSError, AttributeError, ValueError):
            pass
        finally:
            if hwnd:
                _u.RegisterRawInputDevices(ctypes.byref(_RAWINPUTDEVICE(1, 6, RIDEV_REMOVE, None)), 1,
                                           ctypes.sizeof(_RAWINPUTDEVICE))
            self._hwnd = 0
            self.vivo = False
            self.listo.set()
