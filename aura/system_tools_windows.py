"""What Artemis can do on the Windows desktop without looking at the screen: the low-level layer.

Everything goes through the official Windows APIs, called from their DLLs (ctypes) or through COM (comtypes):
- windows: EnumWindows + DWM (cloaked windows skipped, unless they live on another virtual desktop), process
  image names (QueryFullProcessImageNameW), activation with SetForegroundWindow (verified)
- apps: the Start menu's own list, shell:AppsFolder (desktop shortcuts and packaged apps, with their AUMIDs),
  launched with ShellExecuteW the way the Start menu does
- browser tabs: UI Automation (the tab strip of Chromium/Edge/Firefox), URLs from the browsers' session files
- input: SendInput (KEYEVENTF_UNICODE for text); clipboard: CF_UNICODETEXT; processes: Toolhelp32
- audio: Core Audio (IMMDeviceEnumerator, IAudioEndpointVolume, IAudioSessionManager2, IAudioMeterInformation)
- virtual desktops: IVirtualDesktopManager (documented part) + the Explorer's registry list; switching with
  the standard Win+Ctrl+arrow keys
- notifications: Shell_NotifyIconW balloons from a hidden window on its own message thread

Threads: every function here may be called from any thread. COM lives on two dedicated threads: `uia(fn)` (UI
Automation, multithreaded apartment, the only thread that touches UIA elements) and `com(fn)` (shell, audio,
virtual desktops, single-threaded apartment). `on_main(fn)` runs fn on the Qt interface thread when there is one
(for the overlay), else inline. The tools return `Msg` (a str with an `ok` flag), like system_tools_linux.
"""

from __future__ import annotations

import collections
import ctypes
import fnmatch
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
import winreg
from ctypes import POINTER, byref, c_float, c_int, c_uint, c_ulong, c_void_p, sizeof
from ctypes import wintypes as wt
from pathlib import Path
from urllib.parse import quote_plus

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

import manos  # his hands: wait for a pause before using the keyboard or the mouse, tell her input from his

from system_tools_comun import (  # noqa: F401  (re-exported: st.norm, st.site_of, st.EXACT_MIN...)
    ALIASES, BROWSERS, EXACT_MIN, FILLER, FUZZY_MIN, SITES, STOP, SUFFIXES, TERMINALS, Msg, _domain, _host,
    _index_of, _tok_hit, _yes, fail, is_url, norm, partial_ok, site_of, sounds_like)
from system_tools_comun import strip_browser as _strip_common
from system_tools_comun import (  # noqa: F401
    RENDERER_A11Y, _is_secret, editor_window_text, has_a11y_flag, workspaces_from_open)

# ------------------------------------------------------------------ DLLs and prototypes
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
shell32 = ctypes.WinDLL("shell32")
ole32 = ctypes.WinDLL("ole32")
version = ctypes.WinDLL("version")
gdi32 = ctypes.WinDLL("gdi32")
try:
    shcore = ctypes.WinDLL("shcore")
except OSError:
    shcore = None

LRESULT = ctypes.c_ssize_t
LONG_PTR = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


def _proto(dll, name, res, *args):
    f = getattr(dll, name)
    f.restype = res
    f.argtypes = list(args)
    return f


_proto(user32, "EnumWindows", wt.BOOL, WNDENUMPROC, wt.LPARAM)
_proto(user32, "EnumChildWindows", wt.BOOL, wt.HWND, WNDENUMPROC, wt.LPARAM)
_proto(user32, "IsWindow", wt.BOOL, wt.HWND)
_proto(user32, "IsWindowVisible", wt.BOOL, wt.HWND)
_proto(user32, "IsIconic", wt.BOOL, wt.HWND)
_proto(user32, "IsZoomed", wt.BOOL, wt.HWND)
_proto(user32, "GetWindowTextLengthW", c_int, wt.HWND)
_proto(user32, "GetWindowTextW", c_int, wt.HWND, wt.LPWSTR, c_int)
_proto(user32, "GetClassNameW", c_int, wt.HWND, wt.LPWSTR, c_int)
_proto(user32, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, POINTER(wt.DWORD))
_proto(user32, "GetWindowLongPtrW", LONG_PTR, wt.HWND, c_int)
_proto(user32, "GetWindow", wt.HWND, wt.HWND, wt.UINT)
_proto(user32, "GetAncestor", wt.HWND, wt.HWND, wt.UINT)
_proto(user32, "GetForegroundWindow", wt.HWND)
_proto(user32, "SetForegroundWindow", wt.BOOL, wt.HWND)
_proto(user32, "BringWindowToTop", wt.BOOL, wt.HWND)
_proto(user32, "ShowWindow", wt.BOOL, wt.HWND, c_int)
_proto(user32, "AttachThreadInput", wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
_proto(user32, "AllowSetForegroundWindow", wt.BOOL, wt.DWORD)
_proto(user32, "SetActiveWindow", wt.HWND, wt.HWND)
_proto(user32, "SwitchToThisWindow", None, wt.HWND, wt.BOOL)
_proto(user32, "IsHungAppWindow", wt.BOOL, wt.HWND)
_proto(user32, "GetAsyncKeyState", ctypes.c_short, c_int)
_proto(user32, "WindowFromPoint", wt.HWND, wt.POINT)
_proto(user32, "SystemParametersInfoW", wt.BOOL, wt.UINT, wt.UINT, c_void_p, wt.UINT)
_proto(user32, "GetWindowRect", wt.BOOL, wt.HWND, POINTER(wt.RECT))
_proto(user32, "GetClientRect", wt.BOOL, wt.HWND, POINTER(wt.RECT))
_proto(user32, "ClientToScreen", wt.BOOL, wt.HWND, POINTER(wt.POINT))
_proto(user32, "SetWindowPos", wt.BOOL, wt.HWND, wt.HWND, c_int, c_int, c_int, c_int, wt.UINT)
_proto(user32, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_proto(user32, "MonitorFromWindow", wt.HMONITOR, wt.HWND, wt.DWORD)
_proto(user32, "MonitorFromPoint", wt.HMONITOR, wt.POINT, wt.DWORD)
_proto(user32, "GetCursorPos", wt.BOOL, POINTER(wt.POINT))
_proto(user32, "SetCursorPos", wt.BOOL, c_int, c_int)
_proto(user32, "FindWindowW", wt.HWND, wt.LPCWSTR, wt.LPCWSTR)
_proto(user32, "MapVirtualKeyW", wt.UINT, wt.UINT, wt.UINT)
_proto(user32, "VkKeyScanW", ctypes.c_short, wt.WCHAR)
_proto(user32, "OpenClipboard", wt.BOOL, wt.HWND)
_proto(user32, "CloseClipboard", wt.BOOL)
_proto(user32, "EmptyClipboard", wt.BOOL)
_proto(user32, "GetClipboardData", wt.HANDLE, wt.UINT)
_proto(user32, "SetClipboardData", wt.HANDLE, wt.UINT, wt.HANDLE)
_proto(user32, "IsClipboardFormatAvailable", wt.BOOL, wt.UINT)
_proto(user32, "EnumClipboardFormats", wt.UINT, wt.UINT)
_proto(user32, "RegisterClipboardFormatW", wt.UINT, wt.LPCWSTR)
_proto(user32, "DefWindowProcW", LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_proto(user32, "CreateWindowExW", wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, c_int, c_int, c_int,
       c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
_proto(user32, "GetMessageW", wt.BOOL, POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
_proto(user32, "TranslateMessage", wt.BOOL, POINTER(wt.MSG))
_proto(user32, "DispatchMessageW", LRESULT, POINTER(wt.MSG))
_proto(user32, "LoadIconW", wt.HICON, wt.HINSTANCE, c_void_p)
_proto(user32, "GetSystemMetrics", c_int, c_int)
_proto(user32, "GetDC", wt.HDC, wt.HWND)
_proto(user32, "ReleaseDC", c_int, wt.HWND, wt.HDC)
_proto(kernel32, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
_proto(kernel32, "CloseHandle", wt.BOOL, wt.HANDLE)
_proto(kernel32, "QueryFullProcessImageNameW", wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, POINTER(wt.DWORD))
_proto(kernel32, "GetProcessTimes", wt.BOOL, wt.HANDLE, POINTER(wt.FILETIME), POINTER(wt.FILETIME),
       POINTER(wt.FILETIME), POINTER(wt.FILETIME))
_proto(kernel32, "GetCurrentThreadId", wt.DWORD)
_proto(kernel32, "GlobalAlloc", wt.HGLOBAL, wt.UINT, ctypes.c_size_t)
_proto(kernel32, "GlobalLock", wt.LPVOID, wt.HGLOBAL)
_proto(kernel32, "GlobalUnlock", wt.BOOL, wt.HGLOBAL)
_proto(kernel32, "GlobalFree", wt.HGLOBAL, wt.HGLOBAL)
_proto(kernel32, "GlobalSize", ctypes.c_size_t, wt.HGLOBAL)
_proto(kernel32, "GetModuleHandleW", wt.HMODULE, wt.LPCWSTR)
_proto(kernel32, "CreateToolhelp32Snapshot", wt.HANDLE, wt.DWORD, wt.DWORD)
_proto(kernel32, "CreateJobObjectW", wt.HANDLE, c_void_p, wt.LPCWSTR)
_proto(kernel32, "AssignProcessToJobObject", wt.BOOL, wt.HANDLE, wt.HANDLE)
_proto(kernel32, "TerminateJobObject", wt.BOOL, wt.HANDLE, wt.UINT)
_proto(kernel32, "TerminateProcess", wt.BOOL, wt.HANDLE, wt.UINT)
_proto(kernel32, "K32GetProcessMemoryInfo", wt.BOOL, wt.HANDLE, c_void_p, wt.DWORD)
_proto(dwmapi, "DwmGetWindowAttribute", ctypes.c_long, wt.HWND, wt.DWORD, c_void_p, wt.DWORD)
try:
    wtsapi32 = ctypes.WinDLL("wtsapi32")
    _proto(wtsapi32, "WTSQuerySessionInformationW", wt.BOOL, wt.HANDLE, wt.DWORD, c_int, POINTER(c_void_p),
           POINTER(wt.DWORD))
    _proto(wtsapi32, "WTSFreeMemory", None, c_void_p)
except (OSError, AttributeError):  # Windows Server Core without Terminal Services
    wtsapi32 = None
_proto(shell32, "ShellExecuteW", wt.HINSTANCE, wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, c_int)
_proto(shell32, "SHCreateItemFromParsingName", ctypes.c_long, wt.LPCWSTR, c_void_p, POINTER(GUID), POINTER(c_void_p))
_proto(ole32, "CoTaskMemFree", None, c_void_p)
_proto(version, "GetFileVersionInfoSizeW", wt.DWORD, wt.LPCWSTR, POINTER(wt.DWORD))
_proto(version, "GetFileVersionInfoW", wt.BOOL, wt.LPCWSTR, wt.DWORD, wt.DWORD, c_void_p)
_proto(version, "VerQueryValueW", wt.BOOL, c_void_p, wt.LPCWSTR, POINTER(c_void_p), POINTER(wt.UINT))
try:
    _proto(kernel32, "GetApplicationUserModelId", ctypes.c_long, wt.HANDLE, POINTER(wt.UINT), wt.LPWSTR)
except AttributeError:  # older than Windows 8
    pass

# Physical pixels everywhere (UI Automation rectangles, SetCursorPos, monitors): per-monitor DPI awareness v2,
# the same that Qt asks for, so the app and these tools agree on coordinates.
try:
    user32.SetProcessDpiAwarenessContext.restype = wt.BOOL
    user32.SetProcessDpiAwarenessContext.argtypes = [c_void_p]
    user32.SetProcessDpiAwarenessContext(c_void_p(-4))
except AttributeError:
    pass

# constants
GW_OWNER = 4
GA_ROOT, GA_ROOTOWNER = 2, 3
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_TOPMOST, WS_EX_NOACTIVATE = 0x80, 0x40000, 0x8, 0x08000000
SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, SW_SHOWMINNOACTIVE = 3, 6, 9, 7
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
WM_CLOSE, WM_APP = 0x0010, 0x8000
DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_CLOAKED = 9, 14
MONITOR_DEFAULTTONEAREST, MONITOR_DEFAULTTOPRIMARY = 2, 1
PROCESS_TERMINATE, PROCESS_SET_QUOTA = 0x1, 0x100
PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_VM_READ = 0x1000, 0x10
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x2
SHELL_HOSTS = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}
CONSOLE_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "PseudoConsoleWindow",
                   "VirtualConsoleClass", "org.wezfurlong.wezterm"}
WIN_TERMINALS = {"windowsterminal", "openconsole", "conhost", "cmd", "powershell", "pwsh", "wezterm gui",
                 "alacritty", "mintty", "kitty", "tabby", "hyper", "wt"}

# ------------------------------------------------------------------ threads
MAIN = threading.main_thread()
_invoker = None
_invoker_lock = threading.Lock()


def _qt_invoker():
    """A QObject living on the Qt interface thread that runs callables posted to it (queued signal)."""
    global _invoker
    from PySide6 import QtCore  # noqa: PLC0415

    with _invoker_lock:
        if _invoker is None:
            class Invoker(QtCore.QObject):
                call = QtCore.Signal(object)

                def __init__(self):
                    super().__init__()
                    self.call.connect(self.run, QtCore.Qt.ConnectionType.QueuedConnection)

                @QtCore.Slot(object)
                def run(self, job):
                    job()

            inv = Invoker()
            inv.moveToThread(QtCore.QCoreApplication.instance().thread())
            _invoker = inv
    return _invoker


def on_main(fn, *args, timeout: float = 6.0):
    """Run fn on the Qt interface thread and return its result (inline when there is no Qt app, or already
    there). Only Qt objects need it (the overlay); the Windows APIs used here are callable from any thread."""
    qt = sys.modules.get("PySide6.QtCore")
    app = qt.QCoreApplication.instance() if qt is not None else None
    if app is None or qt.QThread.currentThread() == app.thread():
        return fn(*args)
    box: dict = {}
    done = threading.Event()

    def job():
        try:
            box["v"] = fn(*args)
        except BaseException as exc:  # noqa: BLE001
            box["e"] = exc
        finally:
            done.set()

    _qt_invoker().call.emit(job)
    if not done.wait(timeout):
        raise TimeoutError("el hilo de la interfaz no respondió")
    if "e" in box:
        raise box["e"]
    return box.get("v")


def wait(seconds: float) -> None:
    time.sleep(seconds)


class _ComThread:
    """One thread with its own COM apartment; fn(*args) runs there (every COM object it makes stays there)."""

    def __init__(self, name: str, mta: bool):
        self.name, self.mta = name, mta
        self.q: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.state: dict = {}  # objects that live on this thread (touched only from it)

    def _start(self) -> None:
        with self.lock:
            if self.thread is not None:
                return
            ready = threading.Event()

            def loop():
                comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED if self.mta else
                                        comtypes.COINIT_APARTMENTTHREADED)
                ready.set()
                while True:
                    fn, args, box, done = self.q.get()
                    try:
                        box["v"] = fn(*args)
                    except BaseException as exc:  # noqa: BLE001
                        # The traceback's frames hold COM objects: drop them HERE (released on this thread).
                        box["e"] = exc.with_traceback(None)
                        exc.__context__ = exc.__cause__ = None
                    finally:
                        done.set()

            self.thread = threading.Thread(target=loop, name=self.name, daemon=True)
            self.thread.start()
            ready.wait(5)

    def call(self, fn, *args, timeout: float = 10.0):
        self._start()
        if threading.current_thread() is self.thread:
            return fn(*args)
        box: dict = {}
        done = threading.Event()
        self.q.put((fn, args, box, done))
        if not done.wait(timeout):
            raise TimeoutError(f"{self.name} no respondió a tiempo")
        if "e" in box:
            raise box["e"]
        return box.get("v")


_UIA = _ComThread("aura-uia", mta=True)
_COM = _ComThread("aura-com", mta=False)


def uia(fn, *args, timeout: float = 10.0):
    """Run fn on the UI Automation thread (every UIA element is made and used there)."""
    return _UIA.call(fn, *args, timeout=timeout)


atspi = uia  # the Linux name (one accessibility thread), for code written against both


def com(fn, *args, timeout: float = 10.0):
    """Run fn on the shell/audio COM thread."""
    return _COM.call(fn, *args, timeout=timeout)


def UIA():
    """UIA thread only: (IUIAutomation, the generated UIAutomationClient module)."""
    st_ = _UIA.state
    if "auto" not in st_:
        import comtypes.client as cc  # noqa: PLC0415

        cc.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U  # noqa: PLC0415

        try:
            auto = cc.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation2)
            auto.ConnectionTimeout = 2000
            auto.TransactionTimeout = 6000
        except Exception:  # noqa: BLE001  (Windows 7: the first version only)
            auto = cc.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        st_["auto"], st_["U"] = auto, U
    return st_["auto"], st_["U"]


# ------------------------------------------------------------------ processes
_proc_cache: dict[int, tuple[float, str]] = {}
_desc_cache: dict[str, str] = {}


def proc_path(pid: int) -> str:
    """Full path of the process's executable ('' if it cannot be read)."""
    if not pid:
        return ""
    hit = _proc_cache.get(pid)
    now = time.monotonic()
    if hit and now - hit[0] < 30:
        return hit[1]
    path = ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if h:
        try:
            size = wt.DWORD(1024)
            buf = ctypes.create_unicode_buffer(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, byref(size)):
                path = buf.value
        finally:
            kernel32.CloseHandle(h)
    _proc_cache[pid] = (now, path)
    if len(_proc_cache) > 2000:
        _proc_cache.clear()
    return path


def proc_name(pid: int) -> str:
    """The executable's name without .exe (like the Linux process name)."""
    base = os.path.basename(proc_path(pid))
    return base[:-4] if base.lower().endswith(".exe") else base


def proc_aumid(pid: int) -> str:
    """The AppUserModelID of a packaged app's process ('' for classic desktop apps)."""
    fn = getattr(kernel32, "GetApplicationUserModelId", None)
    if fn is None or not pid:
        return ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        n = wt.UINT(256)
        buf = ctypes.create_unicode_buffer(256)
        return buf.value if fn(h, byref(n), buf) == 0 else ""
    finally:
        kernel32.CloseHandle(h)


class _UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wt.USHORT), ("MaximumLength", wt.USHORT), ("Buffer", c_void_p)]


_ntdll: list = []


def proc_cmdline(pid: int) -> list[str]:
    """Another process's command line as argv (NtQueryInformationProcess, ProcessCommandLineInformation: what Task
    Manager shows; needs only PROCESS_QUERY_LIMITED_INFORMATION). [] if it cannot be read."""
    if not pid:
        return []
    if not _ntdll:
        nt = ctypes.WinDLL("ntdll")
        _proto(nt, "NtQueryInformationProcess", ctypes.c_long, wt.HANDLE, ctypes.c_int, c_void_p, wt.ULONG,
               POINTER(wt.ULONG))
        _proto(shell32, "CommandLineToArgvW", POINTER(wt.LPWSTR), wt.LPCWSTR, POINTER(c_int))
        _proto(kernel32, "LocalFree", c_void_p, c_void_p)
        _ntdll.append(nt)
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return []
    try:
        size = wt.ULONG(0)
        line = ""
        for n in (4096, 32768, 0):
            n = n or size.value
            if not n:
                break
            buf = ctypes.create_string_buffer(n)
            st = _ntdll[0].NtQueryInformationProcess(h, 60, buf, n, byref(size))
            if st == 0:
                us = _UNICODE_STRING.from_buffer(buf)
                line = ctypes.wstring_at(us.Buffer, us.Length // 2) if us.Buffer and us.Length else ""
                break
            if st & 0xFFFFFFFF not in (0xC0000004, 0x80000005, 0xC0000023):  # too small: ask again with its size
                break
    finally:
        kernel32.CloseHandle(h)
    if not line:
        return []
    argc = c_int(0)
    arr = shell32.CommandLineToArgvW(line, byref(argc))
    if not arr:
        return line.split()
    try:
        return [arr[i] for i in range(argc.value)]
    finally:
        kernel32.LocalFree(ctypes.cast(arr, c_void_p))


def chromium_dir(exe: str) -> str | None:
    """Folder of a Chromium/Electron program (resources.pak + the V8 snapshot beside it, or in its one version
    folder: VS Code keeps them in <hash>\\). Recognised by its files, never by its name. None for anything else."""
    if not exe or not os.path.isfile(exe):
        return None
    d = os.path.dirname(exe)

    def chromium(folder: str) -> bool:
        return os.path.isfile(os.path.join(folder, "resources.pak")) and (
            os.path.isfile(os.path.join(folder, "v8_context_snapshot.bin"))
            or os.path.isfile(os.path.join(folder, "snapshot_blob.bin")))

    if chromium(d):
        return d
    try:
        subs = [e.path for e in os.scandir(d) if e.is_dir() and chromium(e.path)]
    except OSError:
        return None
    return subs[0] if len(subs) == 1 else None


def chromium_argv(pid: int) -> list[str] | None:
    """Command line of this process when it is Chromium/Electron (by its program's files). None otherwise."""
    exe = proc_path(pid)
    if not exe or chromium_dir(exe) is None:
        return None
    return proc_cmdline(pid) or [exe]


def renderer_a11y_off(pid: int) -> bool:  # noqa: ARG001
    """Linux needs Electron started with RENDERER_A11Y. Windows does not: Chromium/Electron build their tree for
    any UI Automation client (VS Code checked 21/12: the same buttons, menus and text with and without it). So an
    Electron app here is never one to close and reopen."""
    return False


def is_chromium_window(hwnd: int) -> bool:
    """A window that shows a Chromium page: a browser, or an app built on Electron/CEF/WebView2 (VS Code, Teams,
    Docker Desktop...). Its page lives in a Chrome_RenderWidgetHostHWND child."""
    try:
        return any(class_name(c).startswith("Chrome_RenderWidgetHost") for c in child_windows(hwnd))
    except OSError:
        return False


def editor_workspaces(pid: int) -> list[str]:
    """The project folders an editor (VS Code and the like) may have open, most recent first and one per folder
    name: its workspaceStorage (its own --user-data-dir if it was started with one, else every editor's under
    %APPDATA%), by the last time each project's state was saved. Paths only."""
    argv = proc_cmdline(pid) if pid else []
    udd = next((x.split("=", 1)[1] for x in argv if x.startswith("--user-data-dir=")), "")
    if not udd and "--user-data-dir" in argv[:-1]:
        udd = argv[argv.index("--user-data-dir") + 1]
    roots = [os.path.join(udd, "User", "workspaceStorage")] if udd else []
    if not roots:
        base = os.environ.get("APPDATA", "")
        try:
            roots = [os.path.join(e.path, "User", "workspaceStorage") for e in os.scandir(base) if e.is_dir()]
        except OSError:
            roots = []
    dbs = []
    for root in roots:
        try:
            for e in os.scandir(root):
                db = os.path.join(e.path, "state.vscdb")
                try:
                    dbs.append((os.stat(db).st_mtime, db))
                except OSError:
                    continue
        except OSError:
            continue
    dbs.sort(reverse=True)
    out, names = [], set()
    for f in workspaces_from_open([db for _t, db in dbs[:200]]):
        n = os.path.basename(f.rstrip("/\\")).casefold()
        if n not in names:  # the same name twice (two copies of a project): the one used last
            names.add(n)
            out.append(f)
    return out


def file_description(path: str) -> str:
    """The FileDescription of an executable's version resource ("Google Chrome", "Bloc de notas"...)."""
    if not path:
        return ""
    if path in _desc_cache:
        return _desc_cache[path]
    desc = ""
    try:
        size = version.GetFileVersionInfoSizeW(path, None)
        if size:
            data = ctypes.create_string_buffer(size)
            if version.GetFileVersionInfoW(path, 0, size, data):
                ptr, n = c_void_p(), wt.UINT()
                langs = []
                if version.VerQueryValueW(data, "\\VarFileInfo\\Translation", byref(ptr), byref(n)) and n.value:
                    arr = ctypes.cast(ptr, POINTER(wt.WORD))
                    langs = [(arr[i], arr[i + 1]) for i in range(0, n.value // 2, 2)]
                for lang, cp in langs + [(0x0409, 0x04B0), (0x0409, 0x04E4), (0x0C0A, 0x04B0)]:
                    q = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\FileDescription"
                    if version.VerQueryValueW(data, q, byref(ptr), byref(n)) and n.value > 1:
                        desc = ctypes.wstring_at(ptr, n.value - 1).strip()
                        if desc:
                            break
    except OSError:
        desc = ""
    _desc_cache[path] = desc
    return desc


def is_browser_proc(pid: int) -> bool:
    n = norm(proc_name(pid))
    return any(b in n for b in BROWSERS) and "webview" not in n


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ULONG_PTR), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", wt.WCHAR * 260)]


_proto(kernel32, "Process32FirstW", wt.BOOL, wt.HANDLE, POINTER(PROCESSENTRY32W))
_proto(kernel32, "Process32NextW", wt.BOOL, wt.HANDLE, POINTER(PROCESSENTRY32W))


def process_table() -> list[dict]:
    """Every process: {pid, ppid, exe} (Toolhelp32 snapshot)."""
    snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wt.HANDLE(-1).value:
        return []
    out = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, byref(e))
        while ok:
            out.append({"pid": e.th32ProcessID, "ppid": e.th32ParentProcessID, "exe": e.szExeFile})
            ok = kernel32.Process32NextW(snap, byref(e))
    finally:
        kernel32.CloseHandle(snap)
    return out


def _ft(ft: wt.FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def process_times(pid: int) -> tuple[int, int] | None:
    """(creation time, CPU time used) in 100 ns units, or None."""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        c, e, k, u = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
        if not kernel32.GetProcessTimes(h, byref(c), byref(e), byref(k), byref(u)):
            return None
        return _ft(c), _ft(k) + _ft(u)
    finally:
        kernel32.CloseHandle(h)


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


def working_set(pid: int) -> int:
    for access in (PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, PROCESS_QUERY_LIMITED_INFORMATION):
        h = kernel32.OpenProcess(access, False, pid)
        if not h:
            continue
        try:
            m = PROCESS_MEMORY_COUNTERS()
            m.cb = sizeof(m)
            if kernel32.K32GetProcessMemoryInfo(h, byref(m), m.cb):
                return int(m.WorkingSetSize)
        finally:
            kernel32.CloseHandle(h)
    return 0


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def total_memory() -> int:
    m = MEMORYSTATUSEX()
    m.dwLength = sizeof(m)
    kernel32.GlobalMemoryStatusEx(byref(m))
    return int(m.ullTotalPhys) or 1


def filetime_now() -> int:
    """Now on the clock process creation times are stamped with (the system time's coarse tick, 100 ns units),
    comparable with process_times()[0]: a process started after this call has a creation time >= it."""
    ft = wt.FILETIME()
    kernel32.GetSystemTimeAsFileTime(byref(ft))
    return _ft(ft)


def kill_tree(pid: int, since: int | None = None) -> None:
    """Stop a process and everything it started: its descendants (by parent pid, younger than their parent) go
    into a Job Object that is terminated at once; taskkill as the last resort. since (filetime_now() when a
    command began): only the descendants started from then on, so what a long-lived shell opened before (an app
    the user still uses) is left alone; pid itself always goes."""
    table = process_table()
    kids: dict[int, list[int]] = {}
    for p in table:
        kids.setdefault(p["ppid"], []).append(p["pid"])
    born = {}
    tree, todo = [], [pid]
    while todo:
        cur = todo.pop()
        if cur in tree:
            continue
        tree.append(cur)
        t = process_times(cur)
        born[cur] = t[0] if t else 0
        for k in kids.get(cur, []):
            kt = process_times(k)
            if since is not None and (kt is None or kt[0] < since):
                continue  # started before this command: not its doing
            if kt is None or not born[cur] or kt[0] >= born[cur]:  # a reused pid is older than its "parent"
                todo.append(k)
    job = kernel32.CreateJobObjectW(None, None)
    handles = []
    try:
        for p in tree:
            h = kernel32.OpenProcess(PROCESS_TERMINATE | PROCESS_SET_QUOTA, False, p)
            if not h:
                continue
            handles.append(h)
            if not (job and kernel32.AssignProcessToJobObject(job, h)):
                kernel32.TerminateProcess(h, 1)
        if job:
            kernel32.TerminateJobObject(job, 1)
    finally:
        for h in handles:
            kernel32.CloseHandle(h)
        if job:
            kernel32.CloseHandle(job)
    time.sleep(0.2)
    left = [p for p in tree if process_times(p)]
    if left:
        # /T would also take what the shell started before `since`: then each one of ours on its own
        targets = [["/T", "/PID", str(pid)]] if since is None else [["/PID", str(p)] for p in left]
        for t in targets:
            try:
                subprocess.run(["taskkill", "/F", *t], capture_output=True, timeout=5, creationflags=0x08000000)
            except (OSError, subprocess.TimeoutExpired):
                pass


# ------------------------------------------------------------------ windows
def _text(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _pid_of(hwnd: int) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, byref(pid))
    return pid.value


def _thread_of(hwnd: int) -> int:
    return user32.GetWindowThreadProcessId(hwnd, None)


def child_windows(hwnd: int) -> list[int]:
    out: list[int] = []

    @WNDENUMPROC
    def cb(h, _l):
        out.append(h or 0)
        return True

    user32.EnumChildWindows(hwnd, cb, 0)
    return out


_afh_pid: dict[int, int] = {}


def real_pid(hwnd: int) -> int:
    """The app's process: a packaged app's frame belongs to ApplicationFrameHost, its content to the app."""
    pid = _pid_of(hwnd)
    if hwnd in _afh_pid:
        return _afh_pid[hwnd]
    if class_name(hwnd) == "ApplicationFrameWindow":
        for c in child_windows(hwnd):
            cp = _pid_of(c)
            if cp and cp != pid and class_name(c) == "Windows.UI.Core.CoreWindow":
                _afh_pid[hwnd] = cp
                return cp
    return pid


def _rect(r: wt.RECT) -> tuple[int, int, int, int]:
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def frame_rect(hwnd: int) -> tuple[int, int, int, int]:
    """The visible frame (without Windows 10/11's invisible resize borders)."""
    r = wt.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, byref(r), sizeof(r)) == 0:
        return _rect(r)
    user32.GetWindowRect(hwnd, byref(r))
    return _rect(r)


def client_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    user32.GetClientRect(hwnd, byref(r))
    p = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, byref(p))
    return p.x, p.y, r.right - r.left, r.bottom - r.top


def cloaked(hwnd: int) -> int:
    v = c_int(0)
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, byref(v), sizeof(v)) != 0:
        return 0
    return v.value


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD),
                ("szDevice", wt.WCHAR * 32)]


_proto(user32, "GetMonitorInfoW", wt.BOOL, wt.HMONITOR, POINTER(MONITORINFOEXW))
MONITORENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, POINTER(wt.RECT), wt.LPARAM)
_proto(user32, "EnumDisplayMonitors", wt.BOOL, wt.HDC, POINTER(wt.RECT), MONITORENUMPROC, wt.LPARAM)


def _monitor_info(hmon) -> dict:
    mi = MONITORINFOEXW()
    mi.cbSize = sizeof(mi)
    user32.GetMonitorInfoW(hmon, byref(mi))
    scale = 1.0
    if shcore is not None:
        dx, dy = c_uint(), c_uint()
        try:
            if shcore.GetDpiForMonitor(hmon, 0, byref(dx), byref(dy)) == 0:
                scale = dx.value / 96
        except OSError:
            pass
    return {"rect": _rect(mi.rcMonitor), "work": _rect(mi.rcWork), "primary": bool(mi.dwFlags & 1),
            "device": mi.szDevice, "scale": scale, "handle": hmon}


def monitors() -> list[dict]:
    """Every monitor, primary first: {rect, work, primary, device, scale}."""
    out: list = []

    @MONITORENUMPROC
    def cb(hmon, _hdc, _r, _l):
        out.append(_monitor_info(hmon))
        return True

    user32.EnumDisplayMonitors(None, None, cb, 0)
    out.sort(key=lambda m: (not m["primary"], m["rect"][0], m["rect"][1]))
    return out


def monitor_of(hwnd: int) -> dict:
    return _monitor_info(user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST))


def window_on_monitor_fullscreen(hwnd: int) -> bool:
    if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
        return False
    x, y, w, h = frame_rect(hwnd)
    mx, my, mw, mh = monitor_of(hwnd)["rect"]
    return abs(x - mx) <= 2 and abs(y - my) <= 2 and abs(w - mw) <= 4 and abs(h - mh) <= 4


class Win:
    """A top-level window (HWND), with the few calls the rest of Artemis makes on a window on every system."""

    __slots__ = ("hwnd", "other_desktop")

    def __init__(self, hwnd: int, other_desktop: bool = False):
        self.hwnd = int(hwnd or 0)
        self.other_desktop = other_desktop

    def __eq__(self, other):
        return isinstance(other, Win) and other.hwnd == self.hwnd

    def __hash__(self):
        return self.hwnd

    def __repr__(self):
        return f"<Win {self.hwnd:#x} «{self.get_name()[:40]}»>"

    def get_xid(self) -> int:
        return self.hwnd

    def get_name(self) -> str:
        return _text(self.hwnd)

    def get_pid(self) -> int:
        return real_pid(self.hwnd)

    def get_class(self) -> str:
        return class_name(self.hwnd)

    def get_class_group_name(self) -> str:
        return window_app(self)

    def exists(self) -> bool:
        return bool(user32.IsWindow(self.hwnd))

    def is_minimized(self) -> bool:
        return bool(user32.IsIconic(self.hwnd))

    def is_maximized(self) -> bool:
        return bool(user32.IsZoomed(self.hwnd))

    def is_fullscreen(self) -> bool:
        return window_on_monitor_fullscreen(self.hwnd)

    def is_above(self) -> bool:
        return bool(user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)

    def get_geometry(self) -> tuple[int, int, int, int]:
        return frame_rect(self.hwnd)

    def get_client_window_geometry(self) -> tuple[int, int, int, int]:
        return client_rect(self.hwnd)


class _Screen:
    """The Linux Wnck.Screen calls the engine makes (get_active_window), on Windows."""

    def get_active_window(self) -> Win | None:
        h = user32.GetForegroundWindow() or 0
        if not h:
            return None
        root = user32.GetAncestor(h, GA_ROOTOWNER) or h
        return Win(root)

    def get_windows(self) -> list[Win]:
        return windows()

    def get_windows_stacked(self) -> list[Win]:
        """Bottom to top, like Wnck."""
        return list(reversed(windows()))

    def force_update(self) -> None:
        pass


_SCREEN = _Screen()


def _screen() -> _Screen:
    return _SCREEN


def _vd_other(hwnds: list[int]) -> set[int]:
    """COM thread: which of these (cloaked) windows live on another virtual desktop."""
    mgr = _vd_manager()
    out = set()
    if mgr is None:
        return out
    for h in hwnds:
        try:
            gid = mgr.GetWindowDesktopId(h)
            if gid == GUID() or mgr.IsWindowOnCurrentVirtualDesktop(h):
                continue
            out.add(h)
        except comtypes.COMError:
            continue
    return out


def _is_app_window(h: int) -> bool:
    if not user32.IsWindowVisible(h):
        return False
    ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE)
    app = bool(ex & WS_EX_APPWINDOW)
    if not app and (ex & WS_EX_TOOLWINDOW or user32.GetWindow(h, GW_OWNER)):
        return False
    if class_name(h) in SHELL_HOSTS:
        return False
    return user32.GetWindowTextLengthW(h) > 0


def windows() -> list[Win]:
    """The app windows a taskbar would show, front to back (any thread). Windows on another virtual desktop are
    included (other_desktop=True); hidden (cloaked) ones on this desktop are not."""
    found: list[int] = []

    @WNDENUMPROC
    def cb(h, _l):
        h = h or 0
        if _is_app_window(h):
            found.append(h)
        return True

    user32.EnumWindows(cb, 0)
    hidden = [h for h in found if cloaked(h)]
    other = set()
    if hidden:
        try:
            other = com(_vd_other, hidden, timeout=3)
        except Exception:  # noqa: BLE001
            other = set()
    return [Win(h, h in other) for h in found if h not in hidden or h in other]


def by_xid(xid: int) -> Win | None:
    if not xid or not user32.IsWindow(xid):
        return None
    return next((w for w in windows() if w.hwnd == xid), None)


def active_xid() -> int:
    w = _SCREEN.get_active_window()
    return w.hwnd if w is not None else 0


def window_app(w: Win) -> str:
    """The app's own name for this window's program (its FileDescription), else the executable's name."""
    pid = w.get_pid()
    return file_description(proc_path(pid)) or proc_name(pid)


def is_terminal(w: Win) -> bool:
    cls = w.get_class()
    if cls in CONSOLE_CLASSES:
        return True
    pn = norm(proc_name(w.get_pid()))
    if pn in WIN_TERMINALS:
        return True
    hay = norm(f"{pn} {window_app(w)}")
    return any(t in hay for t in TERMINALS)


def _score(w: Win, q: str) -> tuple[int, float]:
    """(score, coverage): coverage = share of the query words found (1.0 = all of them)."""
    name = w.get_name()
    title = norm(name)
    hay = norm(f"{window_app(w)} {proc_name(w.get_pid())} {name}")
    words, twords = hay.split(), title.split()
    toks = [t for t in q.split() if t not in STOP] or q.split()
    hits = [t for t in toks if _tok_hit(t, words)]
    s = len(hits) + sum(1 for t in toks if _tok_hit(t, twords))
    whole = f" {q} " in f" {hay} "
    if whole:
        s += 5
    if q == title:
        s += 4
    cover = 1.0 if whole else len(hits) / max(1, len(toks))
    return s, cover


def find_windows_ex(query: str) -> tuple[list[Win], float]:
    """Every window tied for the best match (more than one = ambiguous), and how sure the match is (see the
    Linux version: 1.0 = every word matched; a sound-alike is less; destructive actions need EXACT_MIN)."""
    q = norm(query)
    m = re.fullmatch(r"\s*(?:xid\s*)?(0x[0-9a-fA-F]+)\s*", query or "")
    if m:
        w = by_xid(int(m.group(1), 16))
        return ([w] if w else []), 1.0
    if not q:
        return [], 0.0
    wins = windows()
    titles = [norm(w.get_name()) for w in wins]
    scored = []
    for k, w in enumerate(wins):
        s, c = _score(w, q)
        if s and c < 1 and not partial_ok(q, norm(f"{window_app(w)} {proc_name(w.get_pid())}"), titles[k],
                                          titles[:k] + titles[k + 1:]):
            s = 0  # only words other windows share matched («de prueba»): not this window
        scored.append((s, c, w))
    best = max((s for s, _c, _w in scored), default=0)
    if best > 0:
        top = [(c, w) for s, c, w in scored if s == best]
        return [w for _c, w in top], min(c for c, _w in top)
    sims = [(sounds_like(query, [window_app(w), w.get_name() or ""]), w) for w in wins]
    top = max((x for x, _ in sims), default=0.0)
    if top < FUZZY_MIN:
        return [], 0.0
    return [w for x, w in sims if x >= top - 0.02], top


def find_windows(query: str) -> list[Win]:
    return find_windows_ex(query)[0]


def find_window(query: str) -> Win | None:
    ws = find_windows(query)
    return ws[0] if ws else None


# ------------------------------------------------------------------ input (SendInput)
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


_proto(user32, "SendInput", wt.UINT, wt.UINT, POINTER(INPUT), c_int)
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x4, 0x8
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x2, 0x4, 0x8, 0x10
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_WHEEL = 0x20, 0x40, 0x800
AURA_TAG = 0x41555241  # dwExtraInfo of every input Artemis makes ("AURA")

VK = {
    "ctrl": 0x11, "control": 0x11, "ctl": 0x11, "control_l": 0x11, "control_r": 0xA3, "alt": 0x12, "alt_l": 0x12,
    "alt_r": 0xA5, "altgr": 0xA5, "shift": 0x10, "shift_l": 0x10, "shift_r": 0xA1, "super": 0x5B, "win": 0x5B,
    "windows": 0x5B, "meta": 0x5B, "cmd": 0x5B, "super_l": 0x5B, "super_r": 0x5C,
    "return": 0x0D, "enter": 0x0D, "intro": 0x0D, "kp_enter": 0x0D, "escape": 0x1B, "esc": 0x1B, "tab": 0x09,
    "backspace": 0x08, "back_space": 0x08, "delete": 0x2E, "del": 0x2E, "supr": 0x2E, "insert": 0x2D,
    "ins": 0x2D, "home": 0x24, "inicio": 0x24, "end": 0x23, "fin": 0x23, "page_up": 0x21, "prior": 0x21,
    "pageup": 0x21, "pgup": 0x21, "page_down": 0x22, "next": 0x22, "pagedown": 0x22, "pgdn": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "arriba": 0x26, "abajo": 0x28,
    "izquierda": 0x25, "derecha": 0x27, "space": 0x20, "espacio": 0x20, "menu": 0x5D, "print": 0x2C,
    "caps_lock": 0x14, "num_lock": 0x90, "scroll_lock": 0x91, "pause": 0x13, "plus": 0xBB, "minus": 0xBD,
    "equal": 0xBB, "comma": 0xBC, "period": 0xBE, "slash": 0xBF, "kp_add": 0x6B, "kp_subtract": 0x6D,
    "xf86audioplay": 0xB3, "xf86audiopause": 0xB3, "xf86audionext": 0xB0, "xf86audioprev": 0xB1,
    "xf86audiostop": 0xB2, "xf86audiomute": 0xAD, "xf86audiolowervolume": 0xAE, "xf86audioraisevolume": 0xAF,
    "media_play_pause": 0xB3, "media_next": 0xB0, "media_prev": 0xB1, "media_stop": 0xB2,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
MODIFIERS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA1, 0xA3, 0xA5}
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x6F, 0x90, 0xA3, 0xA5,
            0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}


def _key_input(vk: int, up: bool) -> INPUT:
    i = INPUT(type=INPUT_KEYBOARD)
    i.ki.wVk = vk
    i.ki.wScan = user32.MapVirtualKeyW(vk, 0) & 0xFFFF
    i.ki.dwFlags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
    i.ki.dwExtraInfo = AURA_TAG
    return i


def _send(inputs: list[INPUT]) -> bool:
    if not inputs:
        return True
    arr = (INPUT * len(inputs))(*inputs)
    with manos.mias():  # what arrives now is hers (manos: Escape twice, and his pauses)
        return user32.SendInput(len(inputs), arr, sizeof(INPUT)) == len(inputs)


def parse_combo(combo: str) -> list[int] | None:
    """'ctrl+shift+t' / 'Return' / 'F11' / 'super' / 'a' -> virtual keys (modifiers first), None if unknown."""
    parts = [p for p in re.split(r"\+", combo.strip()) if p] if combo.strip() != "+" else ["+"]
    vks: list[int] = []
    for p in parts:
        k = p.strip().lower()
        if k in VK:
            vks.append(VK[k])
        elif len(p) == 1:
            r = user32.VkKeyScanW(p)
            if r == -1:
                return None
            vk, mods = r & 0xFF, (r >> 8) & 0xFF
            if mods & 1 and 0x10 not in vks and not p.isalpha():
                vks.insert(0, 0x10)  # a symbol that needs shift ("?", "!"); letters keep their meaning (ctrl+T)
            if mods & 6 == 6 and 0xA5 not in vks:
                vks.insert(0, 0xA5)  # AltGr symbols ("@" on a Spanish keyboard)
            vks.append(vk)
        else:
            return None
    return vks


def key_combo(*combos: str, delay: float = 0.04) -> bool:
    """Press key combos one after another (xdotool-style names). Modifiers are released at the end of each."""
    seqs = []
    for c in combos:
        vks = parse_combo(c)
        if not vks:
            return False
        seqs.append(vks)
    ok = True
    manos.ceder()  # he is typing or moving the mouse: after his pause (4 s at most)
    for n, vks in enumerate(seqs):
        ins = [_key_input(v, False) for v in vks] + [_key_input(v, True) for v in reversed(vks)]
        ok = _send(ins) and ok
        if n < len(seqs) - 1:
            time.sleep(delay)
    return ok


def type_text(text: str, per_char: float = 0.004) -> bool:
    """Type text as Unicode key events (any language, no keyboard layout involved). \\n = Enter, \\t = Tab."""
    ok = True
    chunk: list[INPUT] = []
    manos.ceder()

    def flush():
        nonlocal ok, chunk
        ok = _send(chunk) and ok
        chunk = []
        time.sleep(per_char * 10)

    for ch in text.replace("\r\n", "\n"):
        if ch in "\n\t":
            vk = 0x0D if ch == "\n" else 0x09
            chunk += [_key_input(vk, False), _key_input(vk, True)]
        else:
            units = ch.encode("utf-16-le")
            for k in range(0, len(units), 2):
                code = int.from_bytes(units[k:k + 2], "little")
                for up in (False, True):
                    i = INPUT(type=INPUT_KEYBOARD)
                    i.ki.wVk = 0
                    i.ki.wScan = code
                    i.ki.dwFlags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
                    i.ki.dwExtraInfo = AURA_TAG
                    chunk.append(i)
        if len(chunk) >= 40:
            flush()
    if chunk:
        flush()
    return ok


def pointer() -> tuple[int, int] | None:
    p = wt.POINT()
    return (p.x, p.y) if user32.GetCursorPos(byref(p)) else None


def _mouse(flags: int, data: int = 0) -> INPUT:
    i = INPUT(type=INPUT_MOUSE)
    i.mi.dwFlags = flags
    i.mi.mouseData = data & 0xFFFFFFFF
    i.mi.dwExtraInfo = AURA_TAG
    return i


def click(x: int, y: int, button: str = "1", double: bool = False, restore: bool = True) -> bool:
    """A real click at (x, y) (screen pixels); the pointer goes back where it was."""
    manos.ceder()
    before = pointer()
    if not user32.SetCursorPos(int(x), int(y)):
        return False
    time.sleep(0.03)
    down, up = {"3": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP), "2": (MOUSEEVENTF_MIDDLEDOWN,
                                                                         MOUSEEVENTF_MIDDLEUP)}.get(
        str(button), (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP))
    ok = _send([_mouse(down), _mouse(up)])
    if double:
        time.sleep(0.08)
        ok = _send([_mouse(down), _mouse(up)]) and ok
    if restore and before is not None:
        time.sleep(0.05)
        user32.SetCursorPos(*before)
    return ok


def wheel(x: int, y: int, notches: int, down: bool = True) -> bool:
    manos.ceder()
    before = pointer()
    if not user32.SetCursorPos(int(x), int(y)):
        return False
    time.sleep(0.03)
    ok = True
    for _ in range(max(1, notches)):
        ok = _send([_mouse(MOUSEEVENTF_WHEEL, -120 if down else 120)]) and ok
        time.sleep(0.015)
    if before is not None:
        user32.SetCursorPos(*before)
    return ok


def media_key(name: str) -> bool:
    """play_pause | next | prev | stop | mute | volume_up | volume_down: the keyboard's media keys (they go to
    the system's media session, not to a window)."""
    vk = {"play_pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2, "mute": 0xAD, "volume_down": 0xAE,
          "volume_up": 0xAF}[name]
    return _send([_key_input(vk, False), _key_input(vk, True)])


# xdotool-like entry point for code ported from Linux: xdo("key", "--clearmodifiers", "--", "ctrl+t")
def xdo(*args: str, timeout: float = 10) -> bool:  # noqa: ARG001
    a = [x for x in args if not x.startswith("--") or x == "--"]
    if not a:
        return False
    cmd, rest = a[0], [x for x in a[1:] if x != "--"]
    if cmd == "key":
        return key_combo(*rest)
    if cmd == "type":
        return type_text(" ".join(rest))
    return False


# ------------------------------------------------------------------ activation
# Windows only lets a process put a window in front if it is the foreground process, received the last input, or
# the user has been idle longer than ForegroundLockTimeout (here 2^31 ms: never). Artemis is a voice assistant: the
# user's last keystroke went to THEIR app, so a bare SetForegroundWindow is refused (20/12: «No pude poner delante»
# while the user typed in Windows Terminal). bring_to_front climbs the documented/standard ladder, checking
# GetForegroundWindow after each step; with the session locked nothing can work and it says so.
VK_MENU, VK_MASK = 0x12, 0xE8  # VK_MASK: unassigned virtual key (AutoHotkey's «menu mask key»)
FLASHW_ALL, FLASHW_TIMERNOFG = 0x3, 0xC
FRONT_STEP_S = 0.15  # how long each step waits for the window to be the foreground one
_last_front = threading.local()


class FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("hwnd", wt.HWND), ("dwFlags", wt.DWORD), ("uCount", wt.UINT),
                ("dwTimeout", wt.DWORD)]


_proto(user32, "FlashWindowEx", wt.BOOL, POINTER(FLASHWINFO))


def session_locked() -> bool:
    """The Windows session is locked (lock screen in front): no window can be brought forward, no input lands."""
    if wtsapi32 is None:
        return False
    buf, n = c_void_p(), wt.DWORD()
    # WTSSessionInfoEx (25) of the current session: WTSINFOEXW {DWORD Level; WTSINFOEX_LEVEL1_W at offset 8:
    # SessionId, SessionState, SessionFlags}; SessionFlags 0 = WTS_SESSIONSTATE_LOCK, 1 = UNLOCK.
    if not wtsapi32.WTSQuerySessionInformationW(None, 0xFFFFFFFF, 25, byref(buf), byref(n)) or not buf.value:
        return False
    try:
        return n.value >= 20 and ctypes.c_int32.from_address(buf.value + 16).value == 0
    finally:
        wtsapi32.WTSFreeMemory(buf)


def modifiers_down() -> list[int]:
    """Modifier keys Windows sees pressed right now (physical or injected)."""
    return [vk for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5)
            if user32.GetAsyncKeyState(vk) & 0x8000]


def _is_front(xid: int) -> bool:
    fg = user32.GetForegroundWindow() or 0
    return bool(fg) and (fg == xid or (user32.GetAncestor(fg, GA_ROOTOWNER) or 0) == xid
                         or (user32.GetAncestor(fg, GA_ROOT) or 0) == xid)


def _front_within(xid: int, seconds: float = FRONT_STEP_S) -> bool:
    t0 = time.monotonic()
    while True:
        if _is_front(xid):
            return True
        if time.monotonic() - t0 >= seconds:
            return False
        time.sleep(0.01)


def _step_set(h: int) -> None:
    user32.SetForegroundWindow(h)


def _step_attached(h: int, target_too: bool = True) -> None:
    """Join our input queue to the CURRENT foreground thread's (and the target's) around the calls, so Windows
    treats them as coming from the thread that has the foreground. Never with a hung thread (we would hang too)."""
    me = kernel32.GetCurrentThreadId()
    fg = user32.GetForegroundWindow() or 0
    threads = []
    for w in (fg, h) if target_too else (fg,):
        t = _thread_of(w) if w else 0
        if t and t != me and t not in threads and not user32.IsHungAppWindow(w):
            threads.append(t)
    attached = [t for t in threads if user32.AttachThreadInput(me, t, True)]
    try:
        user32.BringWindowToTop(h)
        user32.SetForegroundWindow(h)
        if _thread_of(h) in attached:
            user32.SetActiveWindow(h)
    finally:
        for t in attached:
            user32.AttachThreadInput(me, t, False)


def _step_alt(h: int) -> None:
    """The well-known Alt tap («the system enables SetForegroundWindow if the user presses the ALT key»,
    LockSetForegroundWindow docs). Safe for the user's app, which receives it: Alt down, an unassigned key
    (vk 0xE8: no character, no shortcut, no mnemonic) and Alt up go in ONE SendInput call, which Windows never
    interleaves with the user's own keys (so no keystroke of theirs becomes Alt+key) and which leaves no key
    pressed; the Alt is never «alone», so releasing it opens no menu bar or ribbon (the menu-mask key AutoHotkey
    uses). If the user is already holding Alt we inject nothing: it is the same state, and our release would cut
    theirs."""
    if not user32.GetAsyncKeyState(VK_MENU) & 0x8000:
        _send([_key_input(VK_MENU, False), _key_input(VK_MASK, False), _key_input(VK_MASK, True),
               _key_input(VK_MENU, True)])
    user32.SetForegroundWindow(h)
    if not _front_within(h, 0.03):  # the input thread may not have processed the tap yet
        user32.SetForegroundWindow(h)


def _step_switch(h: int) -> None:
    user32.SwitchToThisWindow(h, True)  # what Alt+Tab calls; last resort


FRONT_STEPS = (("set", _step_set), ("adjunta", _step_attached), ("alt", _step_alt), ("switch", _step_switch))


def flash(xid: int) -> bool:
    """Flash the window's taskbar button until the user brings it forward."""
    fi = FLASHWINFO(cbSize=sizeof(FLASHWINFO), hwnd=xid, dwFlags=FLASHW_ALL | FLASHW_TIMERNOFG, uCount=0,
                    dwTimeout=0)
    return bool(user32.FlashWindowEx(byref(fi)))


def bring_to_front(xid: int, steps=None) -> dict:
    """Bring a window to the front and verify it (GetForegroundWindow) after every step: restore if minimized,
    AllowSetForegroundWindow for its process, SetForegroundWindow, the same attached to the foreground thread's
    input, the Alt tap, SwitchToThisWindow. If all fail its taskbar button flashes and the result says so.
    -> {ok, how (the step that worked), ms, why ('' | gone | locked | hung | refused), flashed, tried}."""
    t0 = time.perf_counter()
    r: dict = {"ok": False, "how": "", "ms": 0, "why": "", "flashed": False, "tried": []}

    def done(**kw) -> dict:
        r.update(kw)
        r["ms"] = round((time.perf_counter() - t0) * 1000)
        _last_front.r = r
        return r

    h = int(xid or 0)
    if not h or not user32.IsWindow(h):
        return done(why="gone")
    if _is_front(h) and not user32.IsIconic(h):
        return done(ok=True, how="ya")
    if session_locked():
        return done(why="locked", flashed=flash(h))
    if user32.IsHungAppWindow(h):
        return done(why="hung")
    # Its own process may take the foreground too (the restore below runs on its thread): only granted when we
    # hold that right ourselves; harmless otherwise.
    user32.AllowSetForegroundWindow(_pid_of(h))
    if user32.IsIconic(h):
        r["tried"].append("restaurar")
        user32.ShowWindow(h, SW_RESTORE)
        t1 = time.monotonic()
        while user32.IsIconic(h) and time.monotonic() - t1 < 0.6:
            time.sleep(0.02)
        if _front_within(h, 0.05):
            return done(ok=True, how="restaurar")
    for name, fn in steps or FRONT_STEPS:
        r["tried"].append(name)
        fn(h)
        if _front_within(h):
            return done(ok=True, how=name)
    return done(why="refused", flashed=flash(h))


def last_front() -> dict:
    """The last bring_to_front result of this thread."""
    return getattr(_last_front, "r", None) or {}


def front_failure(desc: str, nothing: str = "") -> str:
    """The honest sentence for a window that could not be brought forward (from this thread's last attempt)."""
    r = last_front()
    tail = f"; {nothing}" if nothing else ""
    why = r.get("why")
    if r.get("ok"):  # it was in front: what failed came after (the keys)
        return f"No pude actuar en {desc}{tail}."
    if why == "gone":
        return f"La ventana {desc} ya no existe{tail}."
    if why == "locked":
        return (f"No pude poner delante {desc}: la sesión de Windows está bloqueada{tail}. Cuando la desbloquees, "
                "su botón parpadea en la barra de tareas.")
    if why == "hung":
        return f"No pude poner delante {desc}: la app no responde{tail}."
    flashed = " Hice parpadear su botón en la barra de tareas: haz clic en él y sigo." if r.get("flashed") else ""
    return (f"No pude poner delante {desc}: Windows no deja cambiar la ventana activa mientras usas otra app "
            f"(protección contra robo de foco){tail}.{flashed}")


def wheel_reaches(xid: int, x: int, y: int) -> bool:
    """The mouse wheel at (x, y) scrolls window xid without bringing it forward: Windows routes the wheel to the
    window under the pointer («scroll inactive windows», SPI_GETMOUSEWHEELROUTING = MOUSE_POS) and that point
    shows xid (not a window covering it)."""
    routing = wt.UINT(0)
    if not user32.SystemParametersInfoW(0x201C, 0, byref(routing), 0) or routing.value != 2:
        return False
    under = user32.WindowFromPoint(wt.POINT(int(x), int(y))) or 0
    return bool(under) and (user32.GetAncestor(under, GA_ROOT) or 0) == xid


def activate(w: Win) -> None:
    """Ask Windows to bring w to the front, without waiting or checking (any thread, cheap): restore, then
    SetForegroundWindow attached to the foreground thread's input. Tools use activate_verified."""
    h = w.hwnd if isinstance(w, Win) else int(w)
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    if (user32.GetForegroundWindow() or 0) != h:
        _step_attached(h, target_too=False)  # may run on the interface thread: no SetActiveWindow round trip


def activate_verified(xid: int, timeout: float = 1.2) -> bool:  # noqa: ARG001  (kept for callers)
    """Bring the window to the front and check that it really is the foreground one (any thread). Why it failed:
    last_front() / front_failure(). If he is typing in another one, his sentence is not cut: it waits for a pause."""
    if manos.tecla_at and not _is_front(xid):
        manos.ceder()
    return bring_to_front(xid)["ok"]


def send_keys(xid: int, *keys: str, delay: int = 40) -> bool:
    """Key combos to exactly this window: only if it is (made) the foreground one."""
    if not activate_verified(xid):
        return False
    return key_combo(*keys, delay=delay / 1000)


def close_window(xid: int) -> bool:
    """Ask the window to close (WM_CLOSE: the app may ask to save first)."""
    return bool(user32.PostMessageW(xid, WM_CLOSE, 0, 0))


def show_window(xid: int, how: str) -> bool:
    cmd = {"max": SW_MAXIMIZE, "min": SW_MINIMIZE, "restore": SW_RESTORE}[how]
    user32.ShowWindow(xid, cmd)
    return True


def set_topmost(xid: int, on: bool = True) -> bool:
    return bool(user32.SetWindowPos(xid, HWND_TOPMOST if on else HWND_NOTOPMOST, 0, 0, 0, 0,
                                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE))


def place(xid: int, rect: tuple[int, int, int, int]) -> bool:
    """Restore, then move/resize so the VISIBLE frame fills rect (the invisible borders are added); verified."""
    if user32.IsZoomed(xid) or user32.IsIconic(xid):
        user32.ShowWindow(xid, SW_RESTORE)
        t0 = time.monotonic()
        while (user32.IsZoomed(xid) or user32.IsIconic(xid)) and time.monotonic() - t0 < 0.8:
            time.sleep(0.05)
    x, y, w, h = rect
    for _ in range(2):
        wr = wt.RECT()
        user32.GetWindowRect(xid, byref(wr))
        fx, fy, fw, fh = frame_rect(xid)
        dl, dt = fx - wr.left, fy - wr.top
        dr, db = wr.right - (fx + fw), wr.bottom - (fy + fh)
        user32.SetWindowPos(xid, None, x - dl, y - dt, w + dl + dr, h + dt + db, SWP_NOZORDER | SWP_NOACTIVATE)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 0.8:
            gx, gy, gw, gh = frame_rect(xid)
            if abs(gx - x) < 40 and abs(gy - y) < 40 and abs(gw - w) < 60:
                return True
            time.sleep(0.06)
    return False


def ventanas_abiertas(_a: dict) -> str:
    active = active_xid()
    rows = []
    for w in windows():
        mark = " (delante)" if w.hwnd == active else ""
        mini = " (minimizada)" if w.is_minimized() else ""
        rows.append(f"- {window_app(w)}: «{w.get_name()}» xid {w.hwnd:#x}{mark}{mini}")
    return "Ventanas abiertas:\n" + "\n".join(rows) if rows else "No hay ventanas abiertas."


def cambiar_a_ventana(a: dict) -> str:
    ws = find_windows(a.get("nombre", ""))
    if len(ws) != 1:
        return fail(f"No hay una sola ventana que coincida con «{a.get('nombre', '')}». " + ventanas_abiertas({}))
    ok = activate_verified(ws[0].hwnd)
    name = ws[0].get_name()
    return Msg(f"Puse delante «{name}»." if ok else front_failure(f"«{name}»"), ok)


def cerrar_ventana(a: dict) -> str:
    ws = find_windows(a.get("nombre", ""))
    if len(ws) != 1:
        return fail(f"No hay una sola ventana «{a.get('nombre', '')}»; no cerré nada.")
    name = ws[0].get_name()
    close_window(ws[0].hwnd)
    return Msg(f"Pedí cerrar «{name}» (la app puede preguntar si guardar).")


# ------------------------------------------------------------------ shell COM (apps folder)
class IShellItem(IUnknown):
    _iid_ = GUID("{43826d1e-e718-42ee-bc55-a1e261c37bfe}")


IShellItem._methods_ = [
    COMMETHOD([], HRESULT, "BindToHandler", (["in"], c_void_p, "pbc"), (["in"], POINTER(GUID), "bhid"),
              (["in"], POINTER(GUID), "riid"), (["out"], POINTER(c_void_p), "ppv")),
    COMMETHOD([], HRESULT, "GetParent", (["out"], POINTER(POINTER(IShellItem)), "ppsi")),
    COMMETHOD([], HRESULT, "GetDisplayName", (["in"], c_ulong, "sigdnName"), (["out"], POINTER(c_void_p), "ppsz")),
    COMMETHOD([], HRESULT, "GetAttributes", (["in"], c_ulong, "mask"), (["out"], POINTER(c_ulong), "attrs")),
    COMMETHOD([], HRESULT, "Compare", (["in"], POINTER(IShellItem), "psi"), (["in"], c_ulong, "hint"),
              (["out"], POINTER(c_int), "order")),
]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", c_ulong)]


class IShellItem2(IShellItem):
    _iid_ = GUID("{7e9fb0d3-919f-4307-ab2e-9b1860310c93}")


IShellItem2._methods_ = [
    COMMETHOD([], HRESULT, "GetPropertyStore", (["in"], c_int, "flags"), (["in"], POINTER(GUID), "riid"),
              (["out"], POINTER(c_void_p), "ppv")),
    COMMETHOD([], HRESULT, "GetPropertyStoreWithCreateObject", (["in"], c_int, "flags"), (["in"], c_void_p, "p"),
              (["in"], POINTER(GUID), "riid"), (["out"], POINTER(c_void_p), "ppv")),
    COMMETHOD([], HRESULT, "GetPropertyStoreForKeys", (["in"], c_void_p, "keys"), (["in"], c_ulong, "n"),
              (["in"], c_int, "flags"), (["in"], POINTER(GUID), "riid"), (["out"], POINTER(c_void_p), "ppv")),
    COMMETHOD([], HRESULT, "GetPropertyDescriptionList", (["in"], POINTER(PROPERTYKEY), "key"),
              (["in"], POINTER(GUID), "riid"), (["out"], POINTER(c_void_p), "ppv")),
    COMMETHOD([], HRESULT, "Update", (["in"], c_void_p, "pbc")),
    COMMETHOD([], HRESULT, "GetProperty", (["in"], POINTER(PROPERTYKEY), "key"), (["in"], c_void_p, "pv")),
    COMMETHOD([], HRESULT, "GetCLSID", (["in"], POINTER(PROPERTYKEY), "key"), (["out"], POINTER(GUID), "clsid")),
    COMMETHOD([], HRESULT, "GetFileTime", (["in"], POINTER(PROPERTYKEY), "key"),
              (["out"], POINTER(ctypes.c_ulonglong), "ft")),
    COMMETHOD([], HRESULT, "GetInt32", (["in"], POINTER(PROPERTYKEY), "key"), (["out"], POINTER(c_int), "pi")),
    COMMETHOD([], HRESULT, "GetString", (["in"], POINTER(PROPERTYKEY), "key"), (["out"], POINTER(c_void_p), "psz")),
]


class IEnumShellItems(IUnknown):
    _iid_ = GUID("{70629033-e363-4a28-a567-0db78006e6d7}")


IEnumShellItems._methods_ = [
    COMMETHOD([], HRESULT, "Next", (["in"], c_ulong, "celt"), (["out"], POINTER(POINTER(IShellItem)), "rgelt"),
              (["out"], POINTER(c_ulong), "fetched")),
    COMMETHOD([], HRESULT, "Skip", (["in"], c_ulong, "celt")),
    COMMETHOD([], HRESULT, "Reset"),
    COMMETHOD([], HRESULT, "Clone", (["out"], POINTER(POINTER(IEnumShellItems)), "ppenum")),
]

BHID_EnumItems = GUID("{94f60519-2850-4924-aa5a-d15e84868039}")
PKEY_Link_TargetParsingPath = PROPERTYKEY(GUID("{B9B4B3FC-2B51-4A42-B5D8-324146AFCF25}"), 2)
SIGDN_NORMALDISPLAY, SIGDN_PARENTRELATIVEPARSING = 0, 0x80018001


def _co_str(ptr) -> str:
    if not ptr:
        return ""
    try:
        return ctypes.wstring_at(ptr)
    finally:
        ole32.CoTaskMemFree(c_void_p(ptr))


class App:
    """An app from the Start menu (shell:AppsFolder): what Gio.AppInfo is on Linux, the few calls Artemis makes."""

    __slots__ = ("name", "id", "target", "aumid")

    def __init__(self, name: str, app_id: str, target: str = ""):
        self.name, self.id, self.target = name, app_id, target
        self.aumid = app_id if "!" in app_id else ""

    def __repr__(self):
        return f"<App {self.name} {self.id}>"

    def get_name(self) -> str:
        return self.name

    def get_display_name(self) -> str:
        return self.name

    def get_id(self) -> str:
        return self.id

    def get_description(self) -> str:
        return ""

    def get_executable(self) -> str:
        return self.target if self.target.lower().endswith(".exe") else ""

    def should_show(self) -> bool:
        return True


NOT_APPS = re.compile(r"(^|\b)(uninstall|desinstalar|readme|read me|release notes|notas de la versi|documentation|"
                      r"documentaci|faq|homepage|website|sitio web|help|ayuda|license|licencia|manual)\b", re.I)


def _apps_folder() -> list[App]:
    """COM thread: every entry of shell:AppsFolder (what the Start menu lists), with its link target."""
    p = c_void_p()
    hr = shell32.SHCreateItemFromParsingName("shell:AppsFolder", None, byref(IShellItem._iid_), byref(p))
    if hr != 0 or not p:
        return []
    folder = ctypes.cast(p, POINTER(IShellItem))
    en = ctypes.cast(folder.BindToHandler(None, byref(BHID_EnumItems), byref(IEnumShellItems._iid_)),
                     POINTER(IEnumShellItems))
    out = []
    for _ in range(3000):
        try:
            item, n = en.Next(1)
        except comtypes.COMError:
            break
        if not n:
            break
        try:
            name = _co_str(item.GetDisplayName(SIGDN_NORMALDISPLAY)).strip()
            app_id = _co_str(item.GetDisplayName(SIGDN_PARENTRELATIVEPARSING))
        except comtypes.COMError:
            continue
        target = ""
        try:
            target = _co_str(item.QueryInterface(IShellItem2).GetString(byref(PKEY_Link_TargetParsingPath)))
        except comtypes.COMError:
            target = ""
        if not target and re.match(r"^[A-Za-z]:\\|^\{[0-9A-Fa-f-]{36}\}\\", app_id):
            target = app_id
        if not name:
            continue
        low = (target or app_id).lower()
        if (low.startswith(("http:", "https:", "file:")) or low.endswith((".html", ".htm", ".txt", ".pdf", ".chm",
                                                                         ".url", ".rtf")) or NOT_APPS.search(name)):
            continue
        out.append(App(name, app_id, target))
    return out


_apps_cache: dict = {"t": 0.0, "apps": []}
_apps_lock = threading.Lock()


def installed_apps() -> list[App]:
    """The Start menu's apps (cached for two minutes; the first call takes about a second)."""
    with _apps_lock:
        if _apps_cache["apps"] and time.monotonic() - _apps_cache["t"] < 120:
            return _apps_cache["apps"]
    try:
        apps = com(_apps_folder, timeout=15)
    except Exception as exc:  # noqa: BLE001
        print(f"system_tools_windows: no pude leer las apps: {exc}", file=sys.stderr)
        apps = []
    with _apps_lock:
        if apps:
            _apps_cache.update(t=time.monotonic(), apps=apps)
        return apps or _apps_cache["apps"]


# Spanish/English category words -> the Windows apps that play that role (first one installed wins).
CATEGORY_APPS = {
    "TerminalEmulator": ("Terminal", "Windows PowerShell", "Símbolo del sistema", "Command Prompt"),
    "FileManager": ("Explorador de archivos", "File Explorer"),
    "TextEditor": ("Bloc de notas", "Notepad"),
    "Calculator": ("Calculadora", "Calculator"),
    "Email": ("Outlook (new)", "Outlook", "Outlook (classic)", "Correo", "Mail"),
    "Audio": ("Reproductor multimedia", "Media Player", "Spotify", "Windows Media Player Legacy"),
    "Video": ("Reproductor multimedia", "Media Player", "Películas y TV", "Movies & TV", "VLC media player"),
    "Settings": ("Configuración", "Settings"),
}


def default_browser() -> tuple[str, str]:
    """(name, exe path) of the default browser, from the https UserChoice ProgId."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations"
                            r"\UrlAssociations\https\UserChoice") as k:
            progid = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + r"\shell\open\command") as k:
            cmd = winreg.QueryValueEx(k, "")[0]
    except OSError:
        return "", ""
    m = re.match(r'\s*"([^"]+)"|\s*(\S+)', cmd or "")
    exe = (m.group(1) or m.group(2)) if m else ""
    return file_description(exe) or Path(exe).stem, exe


def _app_for_exe(exe: str) -> App | None:
    stem = Path(exe).stem.lower()
    for app in installed_apps():
        if app.target and Path(app.target).stem.lower() == stem:
            return app
    return None


def find_app(query: str) -> App | None:
    return find_app_ex(query)[0]


def find_app_ex(query: str) -> tuple[App | None, bool]:
    """(app, heard_wrong): heard_wrong = found by sound (vocab.py), not by its written name."""
    q = norm(query)
    if not q:
        return None, False
    app, score, by_category = _find_app_scored(q)
    if score < 15 and not by_category:  # nothing matched the name itself: maybe the transcript mangled it
        try:
            import vocab  # noqa: PLC0415

            best, top = None, 0.75
            for x in installed_apps():
                s = vocab.similarity(query, x.name)
                if s > top:
                    best, top = x, s
        except Exception:  # noqa: BLE001
            best = None
        if best is not None and (app is None or best.id != app.id):
            return best, True
    return (app if score >= 2 else None), False


def _find_app_scored(q: str):
    category = next((c for k, c in ALIASES.items() if norm(k) == q), None)
    apps = installed_apps()
    if category == "WebBrowser":
        name, exe = default_browser()
        hit = _app_for_exe(exe) if exe else None
        if hit is not None:
            return hit, 100, True
        if exe:
            return App(name, exe, exe), 100, True
    if category in CATEGORY_APPS:
        by_name = {norm(a.name): a for a in apps}
        for want in CATEGORY_APPS[category]:
            hit = by_name.get(norm(want))
            if hit is not None:
                return hit, 100, True
    best, score = None, 0
    for app in apps:
        name = norm(app.name)
        hay = norm(f"{app.name} {Path(app.target).stem if app.target else ''} {app.id}")
        s = 0
        if q == name:
            s += 30
        elif name.startswith(q):
            s += 20
        elif q in name:
            s += 15
        elif q in hay:
            s += 3  # only in the executable or the id
        s += sum(2 for t in q.split() if t in name)
        if s > score:
            best, score = app, s
    return best, score, bool(category)


def app_identity(app: App) -> dict:
    """How to recognise this app's windows: its executable(s) and AUMID. Never by title."""
    exes = set()
    t = app.target or ""
    if t.lower().endswith(".exe"):
        stem = norm(Path(t).stem)
        if stem not in ("cmd", "powershell", "wsl", "wslg", "rundll32", "msiexec", "explorer") or \
                norm(app.name) in ("explorador de archivos", "file explorer", "simbolo del sistema",
                                   "command prompt", "windows powershell"):
            exes.add(stem)
    if app.id.lower() == "microsoft.windows.explorer":
        exes.add("explorer")
    browser = any(b in norm(f"{app.name} {Path(t).stem}") for b in BROWSERS)
    return {"exes": exes, "aumid": app.aumid, "browser": browser, "name": app.name}


def window_is_app(w: Win, ident: dict) -> bool:
    """True only if the window belongs to that app (its process's executable or AUMID), never because its title
    mentions the app's name."""
    pid = w.get_pid()
    if ident["aumid"] and proc_aumid(pid) == ident["aumid"]:
        return True
    return norm(proc_name(pid)) in ident["exes"]


def app_running(app: App) -> Win | None:
    ident = app_identity(app)
    act = active_xid()
    mine = [w for w in windows() if window_is_app(w, ident)]
    mine.sort(key=lambda w: w.hwnd != act)
    return mine[0] if mine else None


def shell_open(target: str, params: str | None = None, verb: str = "open") -> tuple[bool, str]:
    """ShellExecuteW on the shell COM thread: (ok, error text)."""
    def run():
        return shell32.ShellExecuteW(None, verb, target, params, None, 1)

    try:
        r = com(run, timeout=20)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    code = int(r or 0)
    if code > 32:
        return True, ""
    why = {2: "no existe", 3: "no existe la ruta", 5: "acceso denegado", 31: "no hay app asociada"}.get(code, "")
    return False, why or f"error {code}"


def launch_app(app: App) -> tuple[bool, str]:
    if app.id and not re.match(r"^[A-Za-z]:\\", app.id):
        return shell_open("shell:AppsFolder\\" + app.id)
    return shell_open(app.target or app.id)


def abrir_app(a: dict) -> str:
    """Open (or bring to front) an installed DESKTOP app; verified by the window's process."""
    query = a.get("nombre", "")
    app, misheard = find_app_ex(query)
    heard = f" (entendí «{query}»)" if misheard else ""
    if app is None:
        sample = ", ".join(sorted({x.name for x in installed_apps()})[:60])
        return fail(f"No encontré una app instalada que sea «{query}». Algunas instaladas: {sample}.")
    ident = app_identity(app)
    kind = "el navegador" if ident["browser"] else "la app de escritorio"
    name = f"{kind} {app.name}{heard}"
    if not (ident["exes"] or ident["aumid"]):
        ok, why = launch_app(app)
        return Msg(f"Abrí {name} (no puedo comprobar su ventana: el menú Inicio no dice qué programa es)." if ok
                   else f"No pude abrir {name}: {why}", ok)
    if not _yes(a.get("nueva")):
        running = app_running(app)
        if running is not None:
            ok = activate_verified(running.hwnd)
            front = _SCREEN.get_active_window()
            ok = ok and front is not None and window_is_app(front, ident)
            return Msg(f"{name} ya estaba abierta: " + (f"la puse delante (ventana «{running.get_name()}», xid "
                       f"{running.hwnd:#x})." if ok else front_failure(f"su ventana «{running.get_name()}»")), ok)
    before = {w.hwnd for w in windows() if window_is_app(w, ident)}
    ok, why = launch_app(app)
    if not ok:
        return fail(f"No pude abrir {name}: {why}")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 6:
        time.sleep(0.15)
        new = [w for w in windows() if window_is_app(w, ident) and w.hwnd not in before]
        if new:
            return Msg(f"Abrí {name}: su ventana es «{new[0].get_name()}» (xid {new[0].hwnd:#x}).")
    return fail(f"Lancé {name}, pero en 6 s no apareció ninguna ventana suya (puede que tarde más o que haya "
                "fallado). No digas que está abierta sin comprobarlo.")


def apps_instaladas(a: dict) -> str:
    q = norm(a.get("filtro", ""))
    names = sorted({x.name for x in installed_apps() if not q or q in norm(x.name)})
    return Msg(f"{len(names)} apps: " + ", ".join(names[:150])) if names else fail("Ninguna app con ese filtro.")


# ------------------------------------------------------------------ web
_pending_web: dict = {}  # what abrir_web just opened: {"t": monotonic, "keys": [title words]}
_BROWSER_SUFFIX = re.compile(r"\s[-—]\s(?:[^-—:]{1,40}(?::|\s[-—])\s)?(?:Microsoft[\u200b\s]*Edge|Google Chrome|"
                             r"Brave|Vivaldi|Opera|Chromium|Mozilla Firefox|LibreWolf)(?:\s[-—]\s[^-—]{1,40})?$")
_MORE_PAGES = re.compile(r"\s(?:y|and)\s\d+\s(?:páginas?|pages?)\s(?:más|more)$")


def strip_browser(title: str) -> str:
    """A browser window's title without the browser's name, Edge's profile and its «y 1 página más»: the page
    title."""
    t = _strip_common(title or "")
    if t == title:
        t = _BROWSER_SUFFIX.sub("", t)
    return _MORE_PAGES.sub("", t)


def _site_tabs(target: str) -> list[tuple]:
    """Open tabs that already show the site the user named: [(browser, window, tabs, active, i)]."""
    host = site_of(target)
    words = [w for w in norm(target).split() if w not in FILLER]
    hits = []
    for browser, w, tabs, active in _tab_windows():
        for i, t in enumerate(tabs):
            th = _host(t["url"]) if t.get("url") else ""
            same_site = bool(host) and bool(th) and (th == host or _domain(th) == _domain(host))
            by_title = (not is_url(target) and 0 < len(words) <= 2
                        and all(x in norm(t["title"]).split() for x in words))
            if same_site or by_title:
                hits.append((browser, w, tabs, active, i))
    return hits


def abrir_web(a: dict) -> str:
    target = (a.get("url_o_busqueda") or "").strip()
    if not target:
        return fail("Falta qué abrir.")
    site = site_of(target)
    if is_url(target):
        url = target if target.lower().startswith("http") else "https://" + target
    elif site:
        url = "https://" + site
    else:
        url = "https://www.google.com/search?q=" + quote_plus(target)
    home = not is_url(target) or re.fullmatch(r"(?:https?://)?[^/]+/?", target) is not None
    if home and site and str(a.get("nueva", "")).lower() not in ("si", "sí", "true", "1"):
        try:
            hits = _site_tabs(target)
        except Exception:  # noqa: BLE001  (tabs unreadable: just open it)
            hits = []
        if hits:
            hits.sort(key=lambda h: (h[1] is None, h[4] != h[3]))
            browser, w, tabs, active, i = hits[0]
            name = tabs[i]["title"][:60]
            if w is None:
                return fail(f"Ya tienes «{name}» abierto (pestaña {i + 1} de {browser}), pero no sé en qué ventana "
                            "está; no abrí otra. Usa cambiar_pestana.")
            if _goto_tab(w, tabs, active, i):
                return Msg(f"Ya tenías «{name}» abierto: me puse en esa pestaña ({i + 1} de {len(tabs)}). "
                           "Para abrir otra, nueva=si.")
            return fail(f"Ya tienes «{name}» abierto en la pestaña {i + 1}, pero no pude ponerme en ella; no abrí "
                        "otra.")
    host = _host(url)
    keys = [norm(_domain(host).split(".")[0])]
    if not is_url(target) and not site:
        keys = [t for t in norm(target).split() if len(t) > 2][:2] or keys
    _pending_web.update(t=time.monotonic(), keys=keys)
    browser = find_app(a["navegador"]) if a.get("navegador") else None
    if browser is not None and browser.get_executable():
        ok, why = shell_open(browser.target, f'"{url}"')
        name = browser.name
    else:
        ok, why = shell_open(url)
        name = default_browser()[0] or "el navegador"
    if not ok:
        return fail(f"No pude abrir {url}: {why}")
    return Msg(f"Abrí {url} en {name} (pestaña nueva).")


def _wtitle(w) -> str:
    return strip_browser(w["title"] if isinstance(w, dict) else (w.get_name() or ""))


def _browser_key(proc: str) -> str:
    import browser_tabs  # noqa: PLC0415

    return next((b for b in browser_tabs.ALL if b in proc), proc.split(" ")[0] if proc else "navegador")


def browser_windows() -> list[dict]:
    """[{xid, pid, proc, title, fs}] for every browser window (any thread)."""
    return [{"xid": w.hwnd, "pid": w.get_pid(), "proc": norm(proc_name(w.get_pid())), "title": w.get_name(),
             "fs": w.is_fullscreen()} for w in windows() if is_browser_proc(w.get_pid())]


def _session_windows() -> list[tuple]:
    """[(browser, window dict or None, tabs, active index)] from the browsers' session files (they carry the
    URLs; they may lag a few seconds behind the live tab strip)."""
    import browser_tabs  # noqa: PLC0415

    out = []
    bwins = browser_windows()
    for browser in browser_tabs.ALL:
        mine = [w for w in bwins if browser in w["proc"]]
        if not mine:
            continue
        used = set()
        try:
            sess = browser_tabs.browser_tabs(browser) or []
        except (OSError, ValueError):
            sess = []
        for sw in sess:
            tabs = sw["tabs"]
            active = next((i for i, t in enumerate(tabs) if t["active"]), 0)
            match = None
            for want_active in (True, False):
                for w in mine:
                    if w["xid"] in used:
                        continue
                    wt_ = _wtitle(w)
                    hits = [i for i, t in enumerate(tabs) if t["title"] == wt_]
                    if hits and (not want_active or active in hits):
                        match = w
                        active = active if active in hits else hits[0]
                        break
                if match:
                    break
            if match:
                used.add(match["xid"])
            out.append((browser, match, tabs, active))
    return out


# ------------------------------------------------------------------ browser tabs (UI Automation)
def _ax_tabs(hwnd: int) -> list[dict]:
    """UIA thread: the tab strip of a browser window: [{title, selected}] in order (web page tab lists, inside
    a document, are not the browser's tabs)."""
    auto, U = UIA()
    try:
        root = auto.ElementFromHandle(hwnd)
    except comtypes.COMError:
        return []
    cr = auto.CreateCacheRequest()
    for p in (U.UIA_NamePropertyId, U.UIA_ControlTypePropertyId, U.UIA_BoundingRectanglePropertyId,
              U.UIA_SelectionItemIsSelectedPropertyId):
        cr.AddProperty(p)
    try:
        items = root.FindAllBuildCache(U.TreeScope_Descendants,
                                       auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId,
                                                                    U.UIA_TabItemControlTypeId), cr)
        docs = root.FindAllBuildCache(U.TreeScope_Descendants,
                                      auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId,
                                                                   U.UIA_DocumentControlTypeId), cr)
    except comtypes.COMError:
        return []
    drects = []
    for k in range(docs.Length if docs else 0):
        r = docs.GetElement(k).CachedBoundingRectangle
        if r.right > r.left and r.bottom > r.top:
            drects.append((r.left, r.top, r.right, r.bottom))
    out = []
    for k in range(items.Length if items else 0):
        e = items.GetElement(k)
        r = e.CachedBoundingRectangle
        cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
        if any(a <= cx <= c and b <= cy <= d for a, b, c, d in drects):
            continue
        try:
            sel = bool(e.GetCachedPropertyValue(U.UIA_SelectionItemIsSelectedPropertyId))
        except (comtypes.COMError, TypeError, ValueError):
            sel = False
        out.append({"title": (e.CachedName or "").strip(), "selected": sel})
    return out


TAB_STATE = re.compile(r"\s[-–]\s(reproduciendo audio|audio silenciado|playing audio|audio muted|(el )?uso de memoria.*|"
                       r"memory usage.*|cargando|loading|.{0,30}(compartiendo|sharing).*)$", re.I)


def _clean_tab(name: str) -> str:
    return TAB_STATE.sub("", name or "").strip()


def _tab_windows() -> list[tuple]:
    """[(browser, window dict, tabs [{title, url, active}], active index)] for every browser window, live from
    its tab strip (UI Automation); URLs come from the session files where the titles agree."""
    urls: dict[str, str] = {}
    try:
        for _b, _w, tabs, _a in _session_windows():
            for t in tabs:
                urls.setdefault(t["title"], t["url"])
    except Exception:  # noqa: BLE001
        pass
    out = []
    for w in browser_windows():
        try:
            items = uia(_ax_tabs, w["xid"], timeout=6)
        except Exception:  # noqa: BLE001
            items = []
        if not items:
            continue
        cur = _wtitle(w)
        tabs = []
        for it in items:
            title = _clean_tab(it["title"])
            tabs.append({"title": title, "url": urls.get(title, ""), "active": it["selected"]})
        active = next((i for i, t in enumerate(tabs) if t["active"]), None)
        if active is None:
            active = next((i for i, t in enumerate(tabs) if t["title"] == cur), 0)
            tabs[active]["active"] = True
        out.append((_browser_key(w["proc"]), w, tabs, active))
    return out


def _find_tabs(q: str) -> list[tuple]:
    """Best-matching tabs: [(score, browser, window, tabs, active, i)], ties included. Literal scores are
    integers 1-4; a float score (< 1) is a sound-alike match."""
    qn = norm(q)
    if not qn:
        return []
    found = []
    allw = _tab_windows()
    for browser, w, tabs, active in allw:
        for i, t in enumerate(tabs):
            tn = norm(t["title"])
            hay = norm(f"{t['title']} {t['url']}")
            score = (4 if tn == qn else 3 if qn in tn else 2 if qn in hay else
                     1 if all(x in hay for x in qn.split()) else 0)
            if score:
                found.append((score, browser, w, tabs, active, i))
    if not found:
        for browser, w, tabs, active in allw:
            for i, t in enumerate(tabs):
                h = _host(t["url"]) if t["url"] else ""
                sim = sounds_like(q, [t["title"], _domain(h).split(".")[0] if "." in h else h])
                if sim >= FUZZY_MIN:
                    found.append((sim, browser, w, tabs, active, i))
        if not found:
            return []
        top = max(f[0] for f in found)
        return [f for f in found if f[0] >= top - 0.02]
    best = max(f[0] for f in found)
    return [f for f in found if f[0] == best]


def _find_tab(q: str):
    hits = _find_tabs(q)
    if not hits:
        return None
    hits.sort(key=lambda h: (h[2] is None, h[5] != h[4]))
    return hits[0]


def _ax_tab_action(hwnd: int, title: str, index: int, what: str) -> dict:
    """UIA thread: select (what="select") or close (what="close") a tab of this window, found by its title
    (the one nearest `index` if several share it). Through the tab's own patterns, no keyboard or mouse."""
    auto, U = UIA()
    try:
        root = auto.ElementFromHandle(hwnd)
        items = root.FindAll(U.TreeScope_Descendants, auto.CreatePropertyCondition(
            U.UIA_ControlTypePropertyId, U.UIA_TabItemControlTypeId))
    except comtypes.COMError:
        return {"error": "noax"}
    want = norm(title)
    cands = []
    for k in range(items.Length if items else 0):
        e = items.GetElement(k)
        try:
            if norm(_clean_tab(e.CurrentName)) == want:
                cands.append((abs(k - index), e))
        except comtypes.COMError:
            continue
    if not cands:
        return {"error": "notfound"}
    el = min(cands, key=lambda c: c[0])[1]
    if what == "close":
        try:
            btn = el.FindFirst(U.TreeScope_Descendants, auto.CreatePropertyCondition(
                U.UIA_ControlTypePropertyId, U.UIA_ButtonControlTypeId))
            if btn:
                # LegacyIAccessible first: UIA's own Invoke waits ~2 s whenever this process may not set the
                # foreground (see desktop_windows._act); the default action is the same press, at once.
                for pid, iface, call in ((U.UIA_LegacyIAccessiblePatternId, U.IUIAutomationLegacyIAccessiblePattern,
                                          "DoDefaultAction"), (U.UIA_InvokePatternId, U.IUIAutomationInvokePattern,
                                                               "Invoke")):
                    pat = btn.GetCurrentPattern(pid)
                    if pat:
                        pat = pat.QueryInterface(iface)
                        if call == "DoDefaultAction" and not pat.CurrentDefaultAction:
                            continue
                        getattr(pat, call)()
                        return {"done": True}
        except (comtypes.COMError, AttributeError, ValueError):
            pass
        return {"error": "noclose"}
    # the tab's default action (switch) first: SelectionItem.Select can wait ~2 s (see the close button above)
    for pid, iface, call in ((U.UIA_LegacyIAccessiblePatternId, U.IUIAutomationLegacyIAccessiblePattern,
                              "DoDefaultAction"),
                             (U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern, "Select"),
                             (U.UIA_InvokePatternId, U.IUIAutomationInvokePattern, "Invoke")):
        try:
            pat = el.GetCurrentPattern(pid)
            if not pat:
                continue
            pat = pat.QueryInterface(iface)
            if call == "DoDefaultAction" and not pat.CurrentDefaultAction:
                continue
            getattr(pat, call)()
            return {"done": True}
        except (comtypes.COMError, ValueError):
            continue
    return {"error": "noaction"}


def _title_now(xid: int) -> str:
    return _text(xid) if user32.IsWindow(xid) else ""


def _goto_tab(w: dict, tabs, active: int, i: int, press=None, title=None, front=None,
              timeout: float = 1.5) -> bool:
    """Switch window w to tab i and verify by its title: the tab's own accessibility action (no keys); if that
    fails, ctrl+1..8 / ctrl+9 (last) with the window in front. Never a walk with ctrl+PgDn."""
    title = title or (lambda: _title_now(w["xid"]))
    front = front or (lambda: activate_verified(w["xid"]))
    want = tabs[i]["title"]
    others = {norm(x["title"]) for k, x in enumerate(tabs) if k != i}

    def shows_target(t: str) -> bool:
        cur, w_ = norm(strip_browser(t)), norm(want)
        return bool(cur) and (cur == w_ or (len(cur) >= 4 and w_.startswith(cur) and cur not in others))

    if not front():
        return False
    if shows_target(title()):
        return True

    def settle() -> bool:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            time.sleep(0.08)
            t = title()
            if shows_target(t):
                w["title"] = t
                return True
        return False

    try:
        r = uia(_ax_tab_action, w["xid"], want, i, "select", timeout=5)
    except Exception:  # noqa: BLE001
        r = {"error": "timeout"}
    if r.get("done") and settle():
        return True
    keys = [f"ctrl+{i + 1}"] if i < 8 else ["ctrl+9"] if i == len(tabs) - 1 else []
    if keys and front() and (press or (lambda *k: key_combo(*k)))(*keys):
        return settle()
    return False


def pestanas(a: dict) -> str:
    q = norm(a.get("filtro", ""))
    allw = _tab_windows()
    out = []
    for browser, w, tabs, active in allw:
        head = f"{browser.capitalize()}, ventana «{_wtitle(w)}» xid {w['xid']:#x}: {len(tabs)} pestañas"
        rows = [f"  {i + 1}. {'(ACTIVA) ' if i == active else ''}{t['title'][:60]}"
                + (f" — {_host(t['url'])}" if t["url"] else "")
                for i, t in enumerate(tabs) if not q or q in norm(f"{t['title']} {t['url']}")]
        if q and not rows:
            continue
        out.append(head + (f" (filtradas por «{a.get('filtro')}»: {len(rows)})" if q else "") + "\n"
                   + "\n".join(rows[:150]))
    if out:
        return Msg("\n".join(out))
    if q and allw:
        return fail(f"Ninguna pestaña con «{a.get('filtro')}».")
    titles = [f"- «{w['title']}» xid {w['xid']:#x}" for w in browser_windows()]
    if not titles:
        return fail("No hay ningún navegador abierto.")
    return Msg("Solo veo la pestaña activa de cada ventana del navegador:\n" + "\n".join(titles))


def cambiar_pestana(a: dict) -> str:
    q = a.get("titulo", "")
    hits = _find_tabs(q)
    if not hits:
        return fail(f"No encontré una pestaña con «{q}». " + pestanas({}))
    live = [h for h in hits if h[2] is not None]
    if len({norm(h[3][h[5]]["title"]) for h in live}) == 1 and len(live) > 1:
        live.sort(key=lambda h: h[5] != h[4])
        live = live[:1]
    if len({(h[2]["xid"], h[5]) for h in live}) > 1:
        rows = [f"- «{h[3][h[5]]['title'][:60]}» en la ventana xid {h[2]['xid']:#x}" for h in live[:8]]
        return fail(f"Hay varias pestañas que encajan con «{q}»; no cambié. Dime cuál:\n" + "\n".join(rows))
    _s, browser, w, tabs, active, i = live[0]
    ok = _goto_tab(w, tabs, active, i)
    return Msg(f"Cambié a la pestaña {i + 1} «{tabs[i]['title'][:70]}» de {browser} (ventana xid {w['xid']:#x})."
               if ok else f"Intenté cambiar a «{tabs[i]['title'][:70]}», pero no pude comprobarlo; la ventana muestra "
               f"«{_title_now(w['xid'])[:70]}».", ok)


def cerrar_pestana(a: dict) -> str:
    """Close one specific tab (its own close button, through accessibility), and check it is gone."""
    hits = [h for h in _find_tabs(a.get("titulo", "")) if h[2] is not None]
    if not hits:
        return fail(f"No encontré una pestaña con «{a.get('titulo', '')}»; no cerré nada.")
    if isinstance(hits[0][0], float) and hits[0][0] < EXACT_MIN:
        rows = [f"- «{h[3][h[5]]['title'][:60]}»" for h in hits[:5]]
        return fail(f"Ninguna pestaña se llama «{a.get('titulo', '')}»; la más parecida:\n" + "\n".join(rows)
                    + "\nNo cerré nada: dime el título exacto.")
    if len({(h[2]["xid"], h[5]) for h in hits}) > 1:
        rows = [f"- «{h[3][h[5]]['title'][:60]}» (ventana xid {h[2]['xid']:#x})" for h in hits[:8]]
        return fail("Hay varias pestañas así; no cerré nada. Dime cuál:\n" + "\n".join(rows))
    _s, browser, w, tabs, active, i = hits[0]
    want = tabs[i]["title"]
    before = sum(1 for t in tabs if t["title"] == want)

    def count_now() -> int:
        try:
            return sum(1 for t in uia(_ax_tabs, w["xid"], timeout=5) if _clean_tab(t["title"]) == want)
        except Exception:  # noqa: BLE001
            return before

    try:
        r = uia(_ax_tab_action, w["xid"], want, i, "close", timeout=5)
    except Exception:  # noqa: BLE001
        r = {"error": "timeout"}
    if not r.get("done"):
        if not _goto_tab(w, tabs, active, i):
            return fail(f"No pude ponerme en «{want[:70]}» con seguridad; no cerré nada.")
        if active_xid() != w["xid"]:
            return fail("La ventana del navegador dejó de estar delante; no cerré nada.")
        key_combo("ctrl+w")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 1.5:
        time.sleep(0.15)
        if count_now() < before:
            return Msg(f"Cerré la pestaña «{want[:70]}» de {browser}.")
    return fail(f"Pedí cerrar la pestaña «{want[:70]}», pero sigue abierta (quizá pregunta algo).")


# ------------------------------------------------------------------ clipboard
_EXCLUDE_FORMATS = ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory",
                    "CanUploadToCloudClipboard")


def _open_clipboard() -> bool:
    owner = _msg_window()
    for _ in range(25):
        if user32.OpenClipboard(owner):
            return True
        time.sleep(0.02)
    return False


def clipboard_get() -> str | None:
    """The clipboard's text (None if it holds no text or cannot be opened)."""
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    if not _open_clipboard():
        return None
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def clipboard_formats() -> list[int]:
    if not _open_clipboard():
        return []
    try:
        out, f = [], 0
        while True:
            f = user32.EnumClipboardFormats(f)
            if not f:
                return out
            out.append(f)
    finally:
        user32.CloseClipboard()


def _global(data: bytes):
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(1, len(data)))
    if not h:
        return None
    p = kernel32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    kernel32.GlobalUnlock(h)
    return h


def clipboard_set(text: str, history: bool = True) -> bool:
    """Put text on the clipboard. history=False keeps it out of the clipboard history (Win+V) and the cloud
    clipboard (for Artemis's own temporary pastes)."""
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        h = _global((text + "\0").encode("utf-16-le"))
        ok = bool(h) and bool(user32.SetClipboardData(CF_UNICODETEXT, h))
        if not ok and h:
            kernel32.GlobalFree(h)
        if ok and not history:
            for name in _EXCLUDE_FORMATS:
                fmt = user32.RegisterClipboardFormatW(name)
                hz = _global(b"\0\0\0\0")
                if fmt and hz and not user32.SetClipboardData(fmt, hz):
                    kernel32.GlobalFree(hz)
        return ok
    finally:
        user32.CloseClipboard()


# ------------------------------------------------------------------ hidden window + message thread
class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", c_int),
                ("cbWndExtra", c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR),
                ("hIconSm", wt.HICON)]


_proto(user32, "RegisterClassExW", wt.ATOM, POINTER(WNDCLASSEXW))
_msg: dict = {"hwnd": 0, "jobs": queue.Queue(), "thread": None}
_msg_lock = threading.Lock()
WM_AURA_RUN = WM_APP + 1


def _msg_window() -> int:
    """A hidden window on Artemis's own message thread: owner of the clipboard data and of the notification icon."""
    with _msg_lock:
        if _msg["hwnd"]:
            return _msg["hwnd"]
        ready = threading.Event()

        def loop():
            def proc(hwnd, msg, wparam, lparam):
                if msg == WM_AURA_RUN:
                    while not _msg["jobs"].empty():
                        fn, box, done = _msg["jobs"].get()
                        try:
                            box["v"] = fn()
                        except BaseException as exc:  # noqa: BLE001
                            box["e"] = exc
                        finally:
                            done.set()
                    return 0
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            _msg["proc"] = WNDPROC(proc)
            wc = WNDCLASSEXW()
            wc.cbSize = sizeof(wc)
            wc.lpfnWndProc = _msg["proc"]
            wc.hInstance = kernel32.GetModuleHandleW(None)
            wc.lpszClassName = "AuraHiddenWindow"
            user32.RegisterClassExW(byref(wc))
            _msg["hwnd"] = user32.CreateWindowExW(0, "AuraHiddenWindow", "Artemis", 0, 0, 0, 0, 0, None, None,
                                                  wc.hInstance, None) or 0
            ready.set()
            m = wt.MSG()
            while user32.GetMessageW(byref(m), None, 0, 0) > 0:
                user32.TranslateMessage(byref(m))
                user32.DispatchMessageW(byref(m))

        t = threading.Thread(target=loop, name="aura-ventana-oculta", daemon=True)
        _msg["thread"] = t
        t.start()
        ready.wait(5)
        return _msg["hwnd"]


def on_msg_thread(fn, timeout: float = 5.0):
    """Run fn on the hidden window's thread (it owns the window and the notification icon)."""
    hwnd = _msg_window()
    if threading.current_thread() is _msg["thread"]:
        return fn()
    box: dict = {}
    done = threading.Event()
    _msg["jobs"].put((fn, box, done))
    user32.PostMessageW(hwnd, WM_AURA_RUN, 0, 0)
    if not done.wait(timeout):
        raise TimeoutError("la ventana oculta no respondió")
    if "e" in box:
        raise box["e"]
    return box.get("v")


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT), ("uFlags", wt.UINT),
                ("uCallbackMessage", wt.UINT), ("hIcon", wt.HICON), ("szTip", wt.WCHAR * 128),
                ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD), ("szInfo", wt.WCHAR * 256),
                ("uVersion", wt.UINT), ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
                ("guidItem", GUID), ("hBalloonIcon", wt.HICON)]


_proto(shell32, "Shell_NotifyIconW", wt.BOOL, wt.DWORD, POINTER(NOTIFYICONDATAW))
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO, NIIF_WARNING = 0x1, 0x2
_notify: dict = {"added": False, "timer": None}


def notify(title: str, body: str, urgent: bool = False) -> bool:
    """A balloon notification (Windows shows it as a toast) from Artemis's hidden window; the icon leaves after
    15 s. True = Windows accepted it (Focus assist / Do not disturb may still keep it quiet)."""
    def show():
        nid = NOTIFYICONDATAW()
        nid.cbSize = sizeof(nid)
        nid.hWnd = _msg["hwnd"]
        nid.uID = 1
        nid.uFlags = NIF_ICON | NIF_TIP | NIF_INFO
        nid.hIcon = user32.LoadIconW(None, c_void_p(32516))  # IDI_INFORMATION
        nid.szTip = "Artemis"
        nid.szInfoTitle = (title or "Artemis")[:63]
        nid.szInfo = (body or " ")[:255]
        nid.dwInfoFlags = NIIF_WARNING if urgent else NIIF_INFO
        if _notify["added"]:
            ok = shell32.Shell_NotifyIconW(NIM_MODIFY, byref(nid))
        else:
            ok = shell32.Shell_NotifyIconW(NIM_ADD, byref(nid))
            _notify["added"] = bool(ok)
        return bool(ok)

    def remove():
        def gone():
            nid = NOTIFYICONDATAW()
            nid.cbSize = sizeof(nid)
            nid.hWnd = _msg["hwnd"]
            nid.uID = 1
            shell32.Shell_NotifyIconW(NIM_DELETE, byref(nid))
            _notify["added"] = False
        try:
            on_msg_thread(gone)
        except Exception:  # noqa: BLE001
            pass

    ok = bool(on_msg_thread(show))
    if ok:
        if _notify["timer"] is not None:
            _notify["timer"].cancel()
        _notify["timer"] = threading.Timer(15.0, remove)
        _notify["timer"].daemon = True
        _notify["timer"].start()
    return ok


# ------------------------------------------------------------------ audio (Core Audio)
class IAudioEndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [
        COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint), "n")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "db"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "level"),
                  (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "db")),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "level")),
        COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint, "ch"), (["in"], c_float, "db"),
                  (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint, "ch"), (["in"], c_float, "level"),
                  (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint, "ch"), (["out"], POINTER(c_float), "db")),
        COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint, "ch"),
                  (["out"], POINTER(c_float), "level")),
        COMMETHOD([], HRESULT, "SetMute", (["in"], wt.BOOL, "mute"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(wt.BOOL), "mute")),
        COMMETHOD([], HRESULT, "GetVolumeStepInfo", (["out"], POINTER(c_uint), "step"),
                  (["out"], POINTER(c_uint), "count")),
        COMMETHOD([], HRESULT, "VolumeStepUp", (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "VolumeStepDown", (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "QueryHardwareSupport", (["out"], POINTER(wt.DWORD), "mask")),
        COMMETHOD([], HRESULT, "GetVolumeRange", (["out"], POINTER(c_float), "lo"), (["out"], POINTER(c_float), "hi"),
                  (["out"], POINTER(c_float), "inc")),
    ]


class IAudioMeterInformation(IUnknown):
    _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "peak")),
        COMMETHOD([], HRESULT, "GetMeteringChannelCount", (["out"], POINTER(c_uint), "n")),
        COMMETHOD([], HRESULT, "GetChannelsPeakValues", (["in"], c_uint, "n"), (["in"], POINTER(c_float), "peaks")),
        COMMETHOD([], HRESULT, "QueryHardwareSupport", (["out"], POINTER(wt.DWORD), "mask")),
    ]


class IAudioSessionControl(IUnknown):
    _iid_ = GUID("{F4B1A599-7266-4319-A8CA-E70ACB11E8CD}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(c_int), "state")),
        COMMETHOD([], HRESULT, "GetDisplayName", (["out"], POINTER(c_void_p), "name")),
        COMMETHOD([], HRESULT, "SetDisplayName", (["in"], wt.LPCWSTR, "name"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetIconPath", (["out"], POINTER(c_void_p), "path")),
        COMMETHOD([], HRESULT, "SetIconPath", (["in"], wt.LPCWSTR, "path"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetGroupingParam", (["out"], POINTER(GUID), "g")),
        COMMETHOD([], HRESULT, "SetGroupingParam", (["in"], POINTER(GUID), "g"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "RegisterAudioSessionNotification", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "UnregisterAudioSessionNotification", (["in"], c_void_p, "p")),
    ]


class IAudioSessionControl2(IAudioSessionControl):
    _iid_ = GUID("{bfb7ff88-7239-4fc9-8fa2-07c950be9c6d}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetSessionIdentifier", (["out"], POINTER(c_void_p), "id")),
        COMMETHOD([], HRESULT, "GetSessionInstanceIdentifier", (["out"], POINTER(c_void_p), "id")),
        COMMETHOD([], HRESULT, "GetProcessId", (["out"], POINTER(wt.DWORD), "pid")),
        COMMETHOD([], HRESULT, "IsSystemSoundsSession"),
        COMMETHOD([], HRESULT, "SetDuckingPreference", (["in"], wt.BOOL, "opt")),
    ]


class IAudioSessionEnumerator(IUnknown):
    _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_int), "n")),
        COMMETHOD([], HRESULT, "GetSession", (["in"], c_int, "i"), (["out"], POINTER(POINTER(IAudioSessionControl)),
                                                                     "session")),
    ]


class IAudioSessionManager2(IUnknown):
    _iid_ = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetAudioSessionControl", (["in"], POINTER(GUID), "g"), (["in"], wt.DWORD, "flags"),
                  (["out"], POINTER(c_void_p), "ctl")),
        COMMETHOD([], HRESULT, "GetSimpleAudioVolume", (["in"], POINTER(GUID), "g"), (["in"], wt.DWORD, "flags"),
                  (["out"], POINTER(c_void_p), "vol")),
        COMMETHOD([], HRESULT, "GetSessionEnumerator", (["out"], POINTER(POINTER(IAudioSessionEnumerator)), "en")),
        COMMETHOD([], HRESULT, "RegisterSessionNotification", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "UnregisterSessionNotification", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "RegisterDuckNotification", (["in"], wt.LPCWSTR, "s"), (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "UnregisterDuckNotification", (["in"], c_void_p, "p")),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], wt.DWORD, "ctx"),
                  (["in"], c_void_p, "params"), (["out"], POINTER(POINTER(IUnknown)), "ppv")),
        COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], wt.DWORD, "access"), (["out"], POINTER(c_void_p), "ps")),
        COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(c_void_p), "id")),
        COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(wt.DWORD), "state")),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "flow"), (["in"], wt.DWORD, "mask"),
                  (["out"], POINTER(c_void_p), "devices")),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "flow"), (["in"], c_int, "role"),
                  (["out"], POINTER(POINTER(IMMDevice)), "dev")),
        COMMETHOD([], HRESULT, "GetDevice", (["in"], wt.LPCWSTR, "id"), (["out"], POINTER(POINTER(IMMDevice)), "dev")),
        COMMETHOD([], HRESULT, "RegisterEndpointNotificationCallback", (["in"], c_void_p, "p")),
        COMMETHOD([], HRESULT, "UnregisterEndpointNotificationCallback", (["in"], c_void_p, "p")),
    ]


CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
CLSCTX_ALL = 23


def _speakers():
    """COM thread: the default output device (render, multimedia role)."""
    en = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
    return en.GetDefaultAudioEndpoint(0, 1)  # eRender, eMultimedia


def _endpoint_volume():
    return _speakers().Activate(byref(IAudioEndpointVolume._iid_), CLSCTX_ALL, None).QueryInterface(
        IAudioEndpointVolume)


def volume_get() -> tuple[int | None, bool | None]:
    """(volume % of the default speakers, muted), or (None, None) if there is no output device."""
    def run():
        ev = _endpoint_volume()
        return int(round(ev.GetMasterVolumeLevelScalar() * 100)), bool(ev.GetMute())

    try:
        return com(run, timeout=5)
    except Exception:  # noqa: BLE001
        return None, None


def volume_set(percent: int | None = None, mute: bool | None = None) -> bool:
    def run():
        ev = _endpoint_volume()
        if percent is not None:
            ev.SetMasterVolumeLevelScalar(max(0.0, min(1.0, percent / 100)), None)
        if mute is not None:
            ev.SetMute(bool(mute), None)
        return True

    try:
        return bool(com(run, timeout=5))
    except Exception:  # noqa: BLE001
        return False


def _mic_volume():
    """COM thread: the default microphone's (capture, console role: what waveIn's default opens) volume."""
    en = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
    return en.GetDefaultAudioEndpoint(1, 0).Activate(byref(IAudioEndpointVolume._iid_), CLSCTX_ALL, None) \
        .QueryInterface(IAudioEndpointVolume)  # eCapture, eConsole


def mic_volume_get() -> int | None:
    """The default microphone's volume in % (Ajustes «Volumen del micrófono»), None without a mic."""
    try:
        return com(lambda: int(round(_mic_volume().GetMasterVolumeLevelScalar() * 100)), timeout=5)
    except Exception:  # noqa: BLE001
        return None


def mic_volume_set(percent: int) -> bool:
    def run():
        _mic_volume().SetMasterVolumeLevelScalar(max(0.0, min(1.0, percent / 100)), None)
        return True

    try:
        return bool(com(run, timeout=5))
    except Exception:  # noqa: BLE001
        return False


def audio_sessions() -> list[dict]:
    """Every app playing through the default speakers: {pid, state (activa|inactiva), peak (0-1)}. peak > 0 means
    it is sounding right now."""
    def run():
        dev = _speakers()
        mgr = dev.Activate(byref(IAudioSessionManager2._iid_), CLSCTX_ALL, None).QueryInterface(
            IAudioSessionManager2)
        en = mgr.GetSessionEnumerator()
        out = []
        for k in range(en.GetCount()):
            try:
                ctl = en.GetSession(k).QueryInterface(IAudioSessionControl2)
                pid = int(ctl.GetProcessId())
                state = int(ctl.GetState())
                peak = float(ctl.QueryInterface(IAudioMeterInformation).GetPeakValue())
            except comtypes.COMError:
                continue
            if pid and state != 2:  # 2 = expired
                out.append({"pid": pid, "state": "activa" if state == 1 else "inactiva", "peak": peak})
        return out

    try:
        return com(run, timeout=5)
    except Exception:  # noqa: BLE001
        return []


def output_peak() -> float:
    """How loud the default speakers are right now (0-1): 0 = silence."""
    def run():
        return float(_speakers().Activate(byref(IAudioMeterInformation._iid_), CLSCTX_ALL, None).QueryInterface(
            IAudioMeterInformation).GetPeakValue())

    try:
        return com(run, timeout=5)
    except Exception:  # noqa: BLE001
        return 0.0


# ------------------------------------------------------------------ virtual desktops
class IVirtualDesktopManager(IUnknown):
    _iid_ = GUID("{a5cd92ff-29be-454c-8d04-d82879fb3f1b}")
    _methods_ = [
        COMMETHOD([], HRESULT, "IsWindowOnCurrentVirtualDesktop", (["in"], wt.HWND, "hwnd"),
                  (["out"], POINTER(wt.BOOL), "on")),
        COMMETHOD([], HRESULT, "GetWindowDesktopId", (["in"], wt.HWND, "hwnd"), (["out"], POINTER(GUID), "id")),
        COMMETHOD([], HRESULT, "MoveWindowToDesktop", (["in"], wt.HWND, "hwnd"), (["in"], POINTER(GUID), "id")),
    ]


CLSID_VirtualDesktopManager = GUID("{aa509086-5ca9-4c25-8f95-589d3c07b48a}")


def _vd_manager():
    """COM thread: the documented IVirtualDesktopManager (None if this Windows has none)."""
    st_ = _COM.state
    if "vdm" not in st_:
        try:
            st_["vdm"] = comtypes.CoCreateInstance(CLSID_VirtualDesktopManager, IVirtualDesktopManager,
                                                   comtypes.CLSCTX_LOCAL_SERVER | comtypes.CLSCTX_INPROC_SERVER)
        except (comtypes.COMError, OSError):
            st_["vdm"] = None
    return st_["vdm"]


VD_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops"


def desktops() -> tuple[list[str], int]:
    """([desktop GUIDs in order], current 1-based index) from the Explorer's own registry list. One desktop that
    was never split has no list: ([""], 1)."""
    ids, cur = [], b""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, VD_KEY) as k:
            try:
                raw = winreg.QueryValueEx(k, "VirtualDesktopIDs")[0] or b""
                ids = [str(uuid.UUID(bytes_le=raw[i:i + 16])) for i in range(0, len(raw) - 15, 16)]
            except OSError:
                pass
            try:
                cur = winreg.QueryValueEx(k, "CurrentVirtualDesktop")[0] or b""
            except OSError:
                pass
    except OSError:
        pass
    if not cur:
        try:
            sid = ctypes.c_ulong()
            kernel32.ProcessIdToSessionId(os.getpid(), byref(sid))
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\Explorer"
                                rf"\SessionInfo\{sid.value}\VirtualDesktops") as k:
                cur = winreg.QueryValueEx(k, "CurrentVirtualDesktop")[0] or b""
        except OSError:
            pass
    if not ids:
        return [""], 1
    cur_id = str(uuid.UUID(bytes_le=cur[:16])) if len(cur) >= 16 else ""
    return ids, (ids.index(cur_id) + 1 if cur_id in ids else 1)


def desktop_name(gid: str, n: int) -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{VD_KEY}\Desktops\{{{gid.upper()}}}") as k:
            v = winreg.QueryValueEx(k, "Name")[0]
            if v:
                return str(v)
    except OSError:
        pass
    return f"Escritorio {n}"


def window_desktop(hwnd: int) -> str:
    """The GUID of the virtual desktop a window is on ('' if unknown)."""
    def run():
        mgr = _vd_manager()
        if mgr is None:
            return ""
        try:
            g = mgr.GetWindowDesktopId(hwnd)
        except comtypes.COMError:
            return ""
        return "" if g == GUID() else str(g).strip("{}").lower()

    try:
        return com(run, timeout=3)
    except Exception:  # noqa: BLE001
        return ""


def move_to_desktop(hwnd: int, gid: str) -> tuple[bool, str]:
    """IVirtualDesktopManager.MoveWindowToDesktop: Windows only allows it for this process's own windows."""
    def run():
        mgr = _vd_manager()
        if mgr is None:
            return False, "este Windows no tiene escritorios virtuales"
        try:
            mgr.MoveWindowToDesktop(hwnd, byref(GUID("{" + gid + "}")))
            return True, ""
        except comtypes.COMError as exc:
            return False, f"Windows lo rechazó ({exc.hresult & 0xFFFFFFFF:#x})"

    try:
        return com(run, timeout=5)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


# ------------------------------------------------------------------ processes and files (tools)
def procesos(a: dict) -> str:
    """The processes using most CPU (sampled over half a second), with their memory (working set)."""
    q = norm(a.get("filtro", ""))
    table = process_table()
    if not table:
        return fail("No pude leer los procesos.")
    t0 = {p["pid"]: process_times(p["pid"]) for p in table if p["pid"]}
    s0 = time.perf_counter()
    time.sleep(0.5)
    dt = max(1e-3, time.perf_counter() - s0)
    ncpu = os.cpu_count() or 1
    total = total_memory()
    rows = []
    for p in table:
        pid = p["pid"]
        before = t0.get(pid)
        now = process_times(pid) if before else None
        cpu = 0.0
        if before and now and now[0] == before[0]:
            cpu = (now[1] - before[1]) / 1e7 / dt / ncpu * 100
        name = p["exe"][:-4] if p["exe"].lower().endswith(".exe") else p["exe"]
        if q and q not in norm(f"{pid} {name}"):
            continue
        rows.append((cpu, pid, name))
    rows.sort(key=lambda r: r[0], reverse=True)
    rows = rows[:25]
    if not rows:
        return fail("Ningún proceso así.")
    lines = [f"{pid:>6} {cpu:5.1f} {working_set(pid) / total * 100:5.1f} {name}" for cpu, pid, name in rows]
    return Msg("PID %CPU %MEM NOMBRE\n" + "\n".join(lines))


SKIP_DIRS = {"appdata", "node_modules", "$recycle.bin", "__pycache__", ".git", ".venv", "venv"}


def buscar_archivos(a: dict) -> str:
    q = (a.get("nombre") or "").strip()
    if not q:
        return fail("Falta el nombre a buscar.")
    home = Path.home()
    pat = f"*{q.lower()}*"
    res: list[str] = []
    t0 = time.monotonic()
    # breadth first, the usual folders first: shallow matches are found before the 8 s run out
    first = [str(home / d) for d in ("Desktop", "Escritorio", "Documents", "Downloads", "Pictures", "Music",
                                     "Videos", "OneDrive") if (home / d).is_dir()]
    todo = collections.deque(first + [str(home)])
    done: set[str] = set()
    while todo and time.monotonic() - t0 < 8 and len(res) < 2000:
        d = todo.popleft()
        if d in done:
            continue
        done.add(d)
        try:
            with os.scandir(d) as it:
                for e in it:
                    name = e.name
                    if name.startswith("."):
                        continue
                    try:
                        attrs = e.stat(follow_symlinks=False).st_file_attributes
                    except OSError:
                        continue
                    if attrs & 0x6:  # hidden or system
                        continue
                    if fnmatch.fnmatch(name.lower(), pat) and e.path not in res:
                        res.append(e.path)
                    if e.is_dir(follow_symlinks=False) and not attrs & 0x400 and name.lower() not in SKIP_DIRS:
                        todo.append(e.path)
        except OSError:
            continue
    if not res:
        return fail(f"No encontré archivos con «{q}» en tu carpeta personal.")
    res.sort(key=lambda p: (p.count(os.sep), len(p)))
    return Msg(f"{len(res)} resultado(s):\n" + "\n".join(res[:20]))


def abrir_archivo(a: dict) -> str:
    path = os.path.expandvars(os.path.expanduser((a.get("ruta") or "").strip().strip('"')))
    if not path or not os.path.exists(path):
        return fail(f"No existe «{path}». Usa buscar_archivos primero.")
    ok, why = shell_open(path)
    return Msg(f"Abrí {path}.") if ok else fail(f"No pude abrirlo: {why}")


# ------------------------------------------------------------------ the window a tool was about
def target_window(name: str, args: dict) -> Win | None:
    """The window a tool was about, once it exists: the next task acts there."""
    if name == "pestanas" and norm(args.get("accion") or "").startswith("camb"):
        name = "cambiar_pestana"
    if name in ("ventana", "enfocar") and norm(args.get("accion") or "enfocar") == "enfocar":
        xid = str(args.get("xid") or args.get("ventana") or "")
        if xid.lower().startswith("0x"):
            try:
                return by_xid(int(xid, 16))
            except ValueError:
                return None
        name, args = "cambiar_a_ventana", {"nombre": args.get("ventana") or args.get("nombre") or ""}
    if name == "abrir_app":
        app = find_app(args.get("nombre", ""))
        return app_running(app) if app else None
    if name in ("agente_terminal", "aura_mejorar"):
        active = _SCREEN.get_active_window()
        if active is not None and is_terminal(active):
            return active
        return None
    if name == "cambiar_a_ventana":
        ws = find_windows(args.get("nombre", ""))
        return ws[0] if len(ws) == 1 else None
    if name in ("abrir_web", "cambiar_pestana"):
        active = _SCREEN.get_active_window()
        wins = [w for w in windows() if is_browser_proc(w.get_pid())]
        if name == "abrir_web" and _pending_web and time.monotonic() - _pending_web.get("t", 0) < 8:
            keys = _pending_web.get("keys") or []
            hit = [w for w in wins if keys and any(k and k in norm(w.get_name()) for k in keys)]
            if hit:
                act = [w for w in hit if active is not None and w.hwnd == active.hwnd]
                return (act or hit)[0]
            if time.monotonic() - _pending_web["t"] < 1.5:
                return None
        if active is not None and any(w.hwnd == active.hwnd for w in wins):
            return active
        return wins[0] if wins else None
    return None


# ------------------------------------------------------------------ MSAA (Chromium's accessibility switch)
IID_IAccessible = GUID("{618736e0-3c3d-11cf-810c-00aa00389b71}")
_oleacc_dll: list = []


def accessible_object(hwnd: int) -> bool:
    """AccessibleObjectFromWindow(OBJID_CLIENT): what screen readers ask a window for. Chromium switches its page
    accessibility on when someone does; the object itself is released at once."""
    if not _oleacc_dll:
        dll = ctypes.WinDLL("oleacc")
        _proto(dll, "AccessibleObjectFromWindow", ctypes.c_long, wt.HWND, wt.DWORD, POINTER(GUID), POINTER(c_void_p))
        _oleacc_dll.append(dll)
    p = c_void_p()
    hr = _oleacc_dll[0].AccessibleObjectFromWindow(hwnd, 0xFFFFFFFC, byref(IID_IAccessible), byref(p))
    if hr == 0 and p.value:
        ctypes.cast(p, POINTER(IUnknown))  # a COM pointer: released as soon as it goes away
        return True
    return False


# ------------------------------------------------------------------ screen capture (ver_pantalla only)
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


_proto(gdi32, "CreateCompatibleDC", wt.HDC, wt.HDC)
_proto(gdi32, "CreateCompatibleBitmap", wt.HBITMAP, wt.HDC, c_int, c_int)
_proto(gdi32, "SelectObject", wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
_proto(gdi32, "BitBlt", wt.BOOL, wt.HDC, c_int, c_int, c_int, c_int, wt.HDC, c_int, c_int, wt.DWORD)
_proto(gdi32, "GetDIBits", c_int, wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, c_void_p, POINTER(BITMAPINFOHEADER),
       wt.UINT)
_proto(gdi32, "DeleteObject", wt.BOOL, wt.HGDIOBJ)
_proto(gdi32, "DeleteDC", wt.BOOL, wt.HDC)


def grab_bgra(rect: tuple[int, int, int, int]) -> bytes:
    """The pixels of a screen rectangle (GDI BitBlt), 32-bit BGRA rows top to bottom."""
    x, y, w, h = rect
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        if not gdi32.BitBlt(mem, 0, 0, w, h, screen, x, y, 0x00CC0020 | 0x40000000):  # SRCCOPY | CAPTUREBLT
            raise RuntimeError("no pude capturar la pantalla")
        bi = BITMAPINFOHEADER()
        bi.biSize = sizeof(bi)
        bi.biWidth, bi.biHeight, bi.biPlanes, bi.biBitCount = w, -h, 1, 32
        buf = ctypes.create_string_buffer(w * h * 4)
        if gdi32.GetDIBits(mem, bmp, 0, h, buf, byref(bi), 0) != h:
            raise RuntimeError("no pude leer la captura")
        return buf.raw
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)


_proto(kernel32, "ProcessIdToSessionId", wt.BOOL, wt.DWORD, POINTER(ctypes.c_ulong))
_proto(kernel32, "GlobalMemoryStatusEx", wt.BOOL, POINTER(MEMORYSTATUSEX))
if shcore is not None:
    _proto(shcore, "GetDpiForMonitor", ctypes.c_long, wt.HMONITOR, c_int, POINTER(c_uint), POINTER(c_uint))
