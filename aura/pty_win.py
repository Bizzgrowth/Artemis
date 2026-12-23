"""A pseudo-terminal on Windows (ConPTY: CreatePseudoConsole, stdlib + ctypes only) and the console of the window
it runs in, for terminal_ia.py. Import it only on Windows.

    Pty(orden, cwd, filas, cols)   runs a command line inside a pseudo console: .read() its output (VT bytes),
                                   .write(bytes) as if typed, .resize(), .wait(s), .close()
    Consola()                      this process's own console (or pipes, when it has none): raw VT keys in,
                                   bytes out untouched, its size
    linea(argv)                    the command line for CreateProcess; a .cmd/.bat goes through cmd.exe
    descendientes(pid)             that process and everything it started
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from ctypes import wintypes as W

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("pty_win solo funciona en Windows")

k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class COORD(ctypes.Structure):
    _fields_ = [("X", W.SHORT), ("Y", W.SHORT)]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", W.SHORT), ("Top", W.SHORT), ("Right", W.SHORT), ("Bottom", W.SHORT)]


class CSBI(ctypes.Structure):
    _fields_ = [("dwSize", COORD), ("dwCursorPosition", COORD), ("wAttributes", W.WORD),
                ("srWindow", SMALL_RECT), ("dwMaximumWindowSize", COORD)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR), ("lpTitle", W.LPWSTR),
                ("dwX", W.DWORD), ("dwY", W.DWORD), ("dwXSize", W.DWORD), ("dwYSize", W.DWORD),
                ("dwXCountChars", W.DWORD), ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
                ("dwFlags", W.DWORD), ("wShowWindow", W.WORD), ("cbReserved2", W.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE),
                ("hStdError", W.HANDLE)]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE), ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]


def _sig(fn, res, *args):
    fn.restype, fn.argtypes = res, list(args)


_sig(k32.CreatePipe, W.BOOL, ctypes.POINTER(W.HANDLE), ctypes.POINTER(W.HANDLE), ctypes.c_void_p, W.DWORD)
_sig(k32.CloseHandle, W.BOOL, W.HANDLE)
_sig(k32.ReadFile, W.BOOL, W.HANDLE, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p)
_sig(k32.WriteFile, W.BOOL, W.HANDLE, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p)
_sig(k32.InitializeProcThreadAttributeList, W.BOOL, ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.POINTER(ctypes.c_size_t))
_sig(k32.UpdateProcThreadAttribute, W.BOOL, ctypes.c_void_p, W.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
     ctypes.c_void_p, ctypes.c_void_p)
_sig(k32.DeleteProcThreadAttributeList, None, ctypes.c_void_p)
_sig(k32.CreateProcessW, W.BOOL, W.LPCWSTR, W.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, W.BOOL, W.DWORD, ctypes.c_void_p,
     W.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(PROCESS_INFORMATION))
_sig(k32.WaitForSingleObject, W.DWORD, W.HANDLE, W.DWORD)
_sig(k32.GetExitCodeProcess, W.BOOL, W.HANDLE, ctypes.POINTER(W.DWORD))
_sig(k32.GetStdHandle, W.HANDLE, W.DWORD)
_sig(k32.GetConsoleMode, W.BOOL, W.HANDLE, ctypes.POINTER(W.DWORD))
_sig(k32.SetConsoleMode, W.BOOL, W.HANDLE, W.DWORD)
_sig(k32.GetConsoleScreenBufferInfo, W.BOOL, W.HANDLE, ctypes.POINTER(CSBI))
_sig(k32.ReadConsoleW, W.BOOL, W.HANDLE, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p)
_sig(k32.SetConsoleCtrlHandler, W.BOOL, ctypes.c_void_p, W.BOOL)
_sig(k32.GetConsoleCP, W.UINT)
_sig(k32.GetConsoleOutputCP, W.UINT)
_sig(k32.SetConsoleCP, W.BOOL, W.UINT)
_sig(k32.SetConsoleOutputCP, W.BOOL, W.UINT)
_sig(k32.TerminateProcess, W.BOOL, W.HANDLE, W.UINT)
try:
    _sig(k32.CreatePseudoConsole, ctypes.c_long, COORD, W.HANDLE, W.HANDLE, W.DWORD, ctypes.POINTER(W.HANDLE))
    _sig(k32.ResizePseudoConsole, ctypes.c_long, W.HANDLE, COORD)
    _sig(k32.ClosePseudoConsole, None, W.HANDLE)
    DISPONIBLE = True
except AttributeError:  # Windows older than 10 1809
    DISPONIBLE = False

EXTENDED_STARTUPINFO_PRESENT = 0x80000
CREATE_UNICODE_ENVIRONMENT = 0x400
PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x20016
STARTF_USESTDHANDLES = 0x100
INFINITE, WAIT_TIMEOUT = 0xFFFFFFFF, 0x102
# console modes
ENABLE_PROCESSED_INPUT, ENABLE_LINE_INPUT, ENABLE_ECHO_INPUT, ENABLE_MOUSE_INPUT = 0x1, 0x2, 0x4, 0x10
ENABLE_VIRTUAL_TERMINAL_INPUT = 0x200
ENABLE_PROCESSED_OUTPUT, ENABLE_VIRTUAL_TERMINAL_PROCESSING, DISABLE_NEWLINE_AUTO_RETURN = 0x1, 0x4, 0x8


def _cmd_arg(s: str) -> str:
    """An argument that goes through cmd.exe (a .cmd shim): one line, no double quote of its own."""
    return " ".join(str(s).replace('"', "”").split())


def linea(argv: list[str]) -> str:
    """The command line that runs argv: the program found in PATH (PATHEXT too); a .cmd/.bat shim (npm's) runs in
    cmd.exe, which cannot take a line break or a double quote inside an argument."""
    exe = shutil.which(argv[0]) or argv[0]
    if os.path.splitext(exe)[1].lower() in (".cmd", ".bat"):
        com = os.environ.get("ComSpec") or "cmd.exe"
        return f'"{com}" /d /s /c "{subprocess.list2cmdline([exe, *map(_cmd_arg, argv[1:])])}"'
    return subprocess.list2cmdline([exe, *argv[1:]])


def _rd(h, n: int = 65536) -> bytes:
    buf, got = ctypes.create_string_buffer(n), W.DWORD()
    if not k32.ReadFile(h, buf, n, ctypes.byref(got), None) or not got.value:
        return b""
    return buf.raw[:got.value]


def _wr(h, b: bytes) -> None:
    while b:
        got = W.DWORD()
        if not k32.WriteFile(h, b, min(len(b), 65536), ctypes.byref(got), None):
            raise OSError(ctypes.get_last_error(), "WriteFile")
        b = b[got.value:]


class Pty:
    """A command line running in a pseudo console of filas x cols."""

    def __init__(self, orden: str, cwd: str | None = None, filas: int = 24, cols: int = 80):
        if not DISPONIBLE:
            raise OSError("este Windows no tiene pseudoconsola (ConPTY)")
        a_r, a_w, d_r, d_w = (W.HANDLE() for _ in range(4))
        if not k32.CreatePipe(ctypes.byref(a_r), ctypes.byref(a_w), None, 0) or \
                not k32.CreatePipe(ctypes.byref(d_r), ctypes.byref(d_w), None, 0):
            raise OSError(ctypes.get_last_error(), "CreatePipe")
        self.hpc = W.HANDLE()
        hr = k32.CreatePseudoConsole(COORD(cols, filas), a_r, d_w, 0, ctypes.byref(self.hpc))
        if hr != 0:
            raise OSError(hr, "CreatePseudoConsole")
        self.entrada, self.salida = a_w, d_r
        size = ctypes.c_size_t()
        k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        self._attrs = ctypes.create_string_buffer(size.value)
        if not k32.InitializeProcThreadAttributeList(self._attrs, 1, 0, ctypes.byref(size)) or \
                not k32.UpdateProcThreadAttribute(self._attrs, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, self.hpc,
                                                  ctypes.sizeof(W.HANDLE), None, None):
            raise OSError(ctypes.get_last_error(), "ProcThreadAttribute")
        si = STARTUPINFOEXW()
        si.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEXW)
        # Its standard handles are the pseudo console's, never ours (ours may be pipes: it would write there)
        si.StartupInfo.dwFlags = STARTF_USESTDHANDLES
        si.lpAttributeList = ctypes.cast(self._attrs, ctypes.c_void_p)
        pi = PROCESS_INFORMATION()
        cl = ctypes.create_unicode_buffer(orden)
        ok = k32.CreateProcessW(None, cl, None, None, False, EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT,
                                None, cwd, ctypes.byref(si), ctypes.byref(pi))
        err = ctypes.get_last_error()
        k32.CloseHandle(a_r)  # the pseudo console keeps its own ends
        k32.CloseHandle(d_w)
        if not ok:
            self.close()
            raise OSError(err, f"CreateProcess {orden[:80]}")
        k32.CloseHandle(pi.hThread)
        self.hproc, self.pid = pi.hProcess, int(pi.dwProcessId)

    def read(self) -> bytes:
        """What it shows, as it comes (blocks); b"" once the pseudo console is closed."""
        return _rd(self.salida)

    def write(self, b: bytes) -> None:
        _wr(self.entrada, b)

    def resize(self, filas: int, cols: int) -> None:
        k32.ResizePseudoConsole(self.hpc, COORD(cols, filas))

    def wait(self, s: float | None = None) -> int | None:
        """Its exit code once it ended; None while it runs (after waiting up to s seconds)."""
        if k32.WaitForSingleObject(self.hproc, INFINITE if s is None else int(s * 1000)) == WAIT_TIMEOUT:
            return None
        code = W.DWORD()
        k32.GetExitCodeProcess(self.hproc, ctypes.byref(code))
        return int(code.value)

    def close(self) -> None:
        """Close the pseudo console (whatever still runs in it is told to close); read() then ends."""
        if getattr(self, "hpc", None) and self.hpc.value:
            k32.ClosePseudoConsole(self.hpc)
            self.hpc = W.HANDLE()
        if getattr(self, "entrada", None):
            k32.CloseHandle(self.entrada)
            self.entrada = None


class Consola:
    """The console this process runs in: keys come raw (VT, Ctrl+C included), output goes through untouched.
    Without a console (pipes) it reads and writes them as they are."""

    def __init__(self):
        self.hin, self.hout = k32.GetStdHandle(-10 & 0xFFFFFFFF), k32.GetStdHandle(-11 & 0xFFFFFFFF)
        mi, mo = W.DWORD(), W.DWORD()
        self.es_in = bool(k32.GetConsoleMode(self.hin, ctypes.byref(mi)))
        self.es_out = bool(k32.GetConsoleMode(self.hout, ctypes.byref(mo)))
        self._antes = (mi.value, mo.value, k32.GetConsoleCP(), k32.GetConsoleOutputCP())
        if self.es_in:
            k32.SetConsoleMode(self.hin, (mi.value & ~(ENABLE_PROCESSED_INPUT | ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT |
                                                       ENABLE_MOUSE_INPUT)) | ENABLE_VIRTUAL_TERMINAL_INPUT)
            k32.SetConsoleCP(65001)
            k32.SetConsoleCtrlHandler(None, True)  # Ctrl+C is a key for the agent, not a signal for us
        if self.es_out:
            k32.SetConsoleMode(self.hout, mo.value | ENABLE_PROCESSED_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING |
                               DISABLE_NEWLINE_AUTO_RETURN)
            k32.SetConsoleOutputCP(65001)

    def talla(self) -> tuple[int, int]:
        info = CSBI()
        if self.es_out and k32.GetConsoleScreenBufferInfo(self.hout, ctypes.byref(info)):
            r = info.srWindow
            return max(1, r.Bottom - r.Top + 1), max(1, r.Right - r.Left + 1)
        return 24, 80

    def lee(self) -> bytes:
        """His keys, as they come (blocks); b"" when there is no more input."""
        if not self.es_in:
            return _rd(self.hin)
        buf, got = ctypes.create_unicode_buffer(4096), W.DWORD()
        if not k32.ReadConsoleW(self.hin, buf, 4096, ctypes.byref(got), None):
            return b""
        return buf[:got.value].encode("utf-16", "surrogatepass").decode("utf-16", "replace").encode("utf-8")

    def escribe(self, b: bytes) -> None:
        try:
            _wr(self.hout, b)
        except OSError:
            pass

    def restaura(self) -> None:
        mi, mo, cp, ocp = self._antes
        if self.es_in:
            k32.SetConsoleMode(self.hin, mi)
            k32.SetConsoleCP(cp)
        if self.es_out:
            k32.SetConsoleMode(self.hout, mo)
            k32.SetConsoleOutputCP(ocp)


def descendientes(pid: int) -> list[int]:
    """pid and every process it started (and those theirs), from one Toolhelp snapshot."""
    import proc_win
    hijos: dict[int, list[int]] = {}
    for p, pp, _exe in proc_win.processes():
        if p != pp:
            hijos.setdefault(pp, []).append(p)
    out, cola = [], [int(pid)]
    while cola and len(out) < 200:
        p = cola.pop(0)
        if p not in out:
            out.append(p)
            cola += hijos.get(p, [])
    return out
