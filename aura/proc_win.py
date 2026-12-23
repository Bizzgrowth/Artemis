"""Windows process plumbing for Artemis's background work (stdlib + ctypes only), used by rutinas.py, mejoras.py,
the browser bridge and their workers. Import it only on Windows (callers guard with sys.platform == "win32").

What Linux does with sessions, signals and /proc, done the official Windows way:
    Job                 a Job Object: every process a job starts (and their children) belongs to it, so
                        terminate() stops the whole tree; kill_on_close=True also stops it when Artemis dies;
                        BELOW_NORMAL priority for the whole job (the `nice -n 10` of Linux)
    spawn(argv, job)    Popen started suspended, put in the job, then resumed: not even its first child escapes
    run(argv, timeout)  subprocess.run in a kill-on-close job: a timeout stops the whole tree
    alive / start_time / wait_pid / activity / processes / exe_name   (OpenProcess, GetProcessTimes, Toolhelp32)
    downloads_dir()     FOLDERID_Downloads (SHGetKnownFolderPath)
    protect(path)       an owner-only DACL (the chmod 600/700 of Linux)
    power() / memory() / cpu_times() / foreground_pid()
Nothing here opens a window: every child gets CREATE_NO_WINDOW.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from ctypes import wintypes as W
from pathlib import Path

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("proc_win solo funciona en Windows")

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)

CREATE_SUSPENDED = 0x4
CREATE_NEW_PROCESS_GROUP = 0x200
CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY_CLASS = 0x4000
NORMAL_PRIORITY_CLASS = 0x20
BACKGROUND = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | BELOW_NORMAL_PRIORITY_CLASS

PROCESS_TERMINATE, PROCESS_SET_QUOTA, PROCESS_QUERY_LIMITED_INFORMATION = 0x1, 0x100, 0x1000
SYNCHRONIZE = 0x100000
THREAD_SUSPEND_RESUME = 0x2
JOB_OBJECT_ALL_ACCESS = 0x1F001F
JOB_OBJECT_LIMIT_PRIORITY_CLASS = 0x20
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
STILL_ACTIVE = 259
WAIT_OBJECT_0, WAIT_TIMEOUT, INFINITE = 0, 0x102, 0xFFFFFFFF
TH32CS_SNAPPROCESS, TH32CS_SNAPTHREAD = 0x2, 0x4
INVALID_HANDLE = W.HANDLE(-1).value


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount",
                                                    "OtherOperationCount", "ReadTransferCount",
                                                    "WriteTransferCount", "OtherTransferCount")]


class BASIC_LIMIT(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", W.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", W.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD)]


class EXTENDED_LIMIT(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", BASIC_LIMIT), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class BASIC_AND_IO_ACCOUNTING(ctypes.Structure):
    _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                ("TotalPageFaultCount", W.DWORD), ("TotalProcesses", W.DWORD), ("ActiveProcesses", W.DWORD),
                ("TotalTerminatedProcesses", W.DWORD), ("IoInfo", IO_COUNTERS)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", W.LONG), ("dwFlags", W.DWORD),
                ("szExeFile", W.WCHAR * 260)]


class THREADENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ThreadID", W.DWORD),
                ("th32OwnerProcessID", W.DWORD), ("tpBasePri", W.LONG), ("tpDeltaPri", W.LONG),
                ("dwFlags", W.DWORD)]


def _sig(fn, res, *args):
    fn.restype, fn.argtypes = res, list(args)
    return fn


_sig(k32.CreateJobObjectW, W.HANDLE, ctypes.c_void_p, W.LPCWSTR)
_sig(k32.OpenJobObjectW, W.HANDLE, W.DWORD, W.BOOL, W.LPCWSTR)
_sig(k32.AssignProcessToJobObject, W.BOOL, W.HANDLE, W.HANDLE)
_sig(k32.TerminateJobObject, W.BOOL, W.HANDLE, W.UINT)
_sig(k32.SetInformationJobObject, W.BOOL, W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD)
_sig(k32.QueryInformationJobObject, W.BOOL, W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD,
     ctypes.POINTER(W.DWORD))
_sig(k32.CloseHandle, W.BOOL, W.HANDLE)
_sig(k32.OpenProcess, W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
_sig(k32.GetExitCodeProcess, W.BOOL, W.HANDLE, ctypes.POINTER(W.DWORD))
_sig(k32.GetProcessTimes, W.BOOL, W.HANDLE, *[ctypes.POINTER(ctypes.c_uint64)] * 4)
_sig(k32.GetProcessIoCounters, W.BOOL, W.HANDLE, ctypes.POINTER(IO_COUNTERS))
_sig(k32.GetPriorityClass, W.DWORD, W.HANDLE)
_sig(k32.WaitForSingleObject, W.DWORD, W.HANDLE, W.DWORD)
_sig(k32.CreateToolhelp32Snapshot, W.HANDLE, W.DWORD, W.DWORD)
_sig(k32.Process32FirstW, W.BOOL, W.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
_sig(k32.Process32NextW, W.BOOL, W.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
_sig(k32.Thread32First, W.BOOL, W.HANDLE, ctypes.POINTER(THREADENTRY32))
_sig(k32.Thread32Next, W.BOOL, W.HANDLE, ctypes.POINTER(THREADENTRY32))
_sig(k32.OpenThread, W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
_sig(k32.ResumeThread, W.DWORD, W.HANDLE)
_sig(k32.QueryFullProcessImageNameW, W.BOOL, W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD))
_sig(k32.GetSystemTimes, W.BOOL, *[ctypes.POINTER(ctypes.c_uint64)] * 3)
_sig(k32.GetCurrentProcess, W.HANDLE)
_sig(k32.LocalFree, ctypes.c_void_p, ctypes.c_void_p)
_sig(adv.OpenProcessToken, W.BOOL, W.HANDLE, W.DWORD, ctypes.POINTER(W.HANDLE))
_sig(adv.GetTokenInformation, W.BOOL, W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD))
_sig(adv.ConvertSidToStringSidW, W.BOOL, ctypes.c_void_p, ctypes.POINTER(W.LPWSTR))
_sig(adv.ConvertStringSecurityDescriptorToSecurityDescriptorW, W.BOOL, W.LPCWSTR, W.DWORD,
     ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(W.ULONG))
_sig(adv.SetFileSecurityW, W.BOOL, W.LPCWSTR, W.DWORD, ctypes.c_void_p)


def _err(what: str) -> OSError:
    e = ctypes.get_last_error()
    return ctypes.WinError(e, f"{what}: {ctypes.FormatError(e).strip()}")


# ------------------------------------------------------------------ Job Objects

class Job:
    """A Job Object. name: a Local\\ name another Artemis can open again after a restart (Job.open)."""

    def __init__(self, name: str | None = None, kill_on_close: bool = False, below_normal: bool = True,
                 _handle=None):
        self.name = name
        if _handle is not None:
            self.h = _handle
            return
        self.h = k32.CreateJobObjectW(None, name)
        if not self.h:
            raise _err("CreateJobObject")
        info = EXTENDED_LIMIT()
        flags = 0
        if kill_on_close:
            flags |= JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if below_normal:
            flags |= JOB_OBJECT_LIMIT_PRIORITY_CLASS
            info.BasicLimitInformation.PriorityClass = BELOW_NORMAL_PRIORITY_CLASS
        info.BasicLimitInformation.LimitFlags = flags
        if flags and not k32.SetInformationJobObject(self.h, 9, ctypes.byref(info), ctypes.sizeof(info)):
            # priority limits can be refused inside some parent jobs: keep kill-on-close at least
            info.BasicLimitInformation.LimitFlags = flags & JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if info.BasicLimitInformation.LimitFlags:
                k32.SetInformationJobObject(self.h, 9, ctypes.byref(info), ctypes.sizeof(info))

    @classmethod
    def open(cls, name: str) -> "Job | None":
        """The named job if it still exists (some process of it is alive or a handle is open), else None."""
        h = k32.OpenJobObjectW(JOB_OBJECT_ALL_ACCESS, False, name)
        return cls(name, _handle=h) if h else None

    def assign(self, process_handle) -> None:
        if not k32.AssignProcessToJobObject(self.h, int(process_handle)):
            raise _err("AssignProcessToJobObject")

    def pids(self) -> list[int]:
        """Live processes in the job (children and grandchildren included)."""
        if not self.h:
            return []
        n = 64
        while True:
            class LIST(ctypes.Structure):
                _fields_ = [("Assigned", W.DWORD), ("InList", W.DWORD), ("Ids", ctypes.c_size_t * n)]
            buf = LIST()
            if k32.QueryInformationJobObject(self.h, 3, ctypes.byref(buf), ctypes.sizeof(buf), None):
                return [int(buf.Ids[i]) for i in range(buf.InList)]
            if ctypes.get_last_error() == 234 and n < 65536:  # ERROR_MORE_DATA
                n *= 4
                continue
            return []

    def activity(self) -> int:
        """CPU (in 10 ms ticks) + I/O (in 4 KB pages) of everything the job ran: a hung job shows no change."""
        acc = BASIC_AND_IO_ACCOUNTING()
        if not self.h or not k32.QueryInformationJobObject(self.h, 8, ctypes.byref(acc), ctypes.sizeof(acc), None):
            return 0
        return (acc.TotalUserTime + acc.TotalKernelTime) // 100000 + \
            (acc.IoInfo.ReadTransferCount + acc.IoInfo.WriteTransferCount) // 4096

    def terminate(self, code: int = 1) -> bool:
        return bool(self.h) and bool(k32.TerminateJobObject(self.h, code))

    def close(self) -> None:
        if self.h:
            k32.CloseHandle(self.h)
            self.h = None

    def __del__(self):
        try:
            self.close()
        except Exception:  # noqa: BLE001
            pass


def resume(pid: int) -> int:
    """Resume every thread of a process started with CREATE_SUSPENDED. -> threads resumed."""
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    if snap == INVALID_HANDLE:
        raise _err("CreateToolhelp32Snapshot")
    n = 0
    try:
        te = THREADENTRY32()
        te.dwSize = ctypes.sizeof(te)
        ok = k32.Thread32First(snap, ctypes.byref(te))
        while ok:
            if te.th32OwnerProcessID == pid:
                th = k32.OpenThread(THREAD_SUSPEND_RESUME, False, te.th32ThreadID)
                if th:
                    if k32.ResumeThread(th) != 0xFFFFFFFF:
                        n += 1
                    k32.CloseHandle(th)
            ok = k32.Thread32Next(snap, ctypes.byref(te))
    finally:
        k32.CloseHandle(snap)
    return n


def spawn(argv, job: Job, *, background: bool = True, **kw) -> subprocess.Popen:
    """Popen(argv) inside `job` from its very first instruction (started suspended, assigned, resumed), with no
    console window; background=True: below-normal priority and its own process group."""
    flags = kw.pop("creationflags", 0) | CREATE_SUSPENDED | CREATE_NO_WINDOW
    if background:
        flags |= CREATE_NEW_PROCESS_GROUP | BELOW_NORMAL_PRIORITY_CLASS
    p = subprocess.Popen(argv, creationflags=flags, **kw)
    try:
        job.assign(p._handle)  # noqa: SLF001  (the process handle Popen holds)
    except OSError:
        p.kill()
        p.wait()
        raise
    if not resume(p.pid):
        job.terminate(1)
        raise OSError("no pude reanudar el proceso")
    return p


def run(argv, timeout: float | None = None, **kw) -> subprocess.CompletedProcess:
    """subprocess.run in its own kill-on-close job, below normal, no window: on timeout the whole tree stops
    (subprocess.TimeoutExpired is raised as usual)."""
    job = Job(kill_on_close=True)
    capture = kw.pop("capture_output", False)
    if capture:
        kw["stdout"] = kw["stderr"] = subprocess.PIPE
    inp = kw.pop("input", None)
    try:
        p = spawn(argv, job, **kw)
        try:
            out, err = p.communicate(inp, timeout=timeout)
        except subprocess.TimeoutExpired:
            job.terminate(1)
            p.communicate()
            raise
        return subprocess.CompletedProcess(argv, p.returncode, out, err)
    finally:
        job.close()


def quiet() -> dict:
    """Popen keywords for a short helper command: no console window."""
    return {"creationflags": CREATE_NO_WINDOW}


# ------------------------------------------------------------------ processes

def _open(pid: int, access: int = PROCESS_QUERY_LIMITED_INFORMATION):
    try:
        return k32.OpenProcess(access, False, int(pid)) or None
    except (OverflowError, ValueError, TypeError):
        return None


def start_time(pid: int) -> int | None:
    """Creation time (FILETIME, 100 ns units): with the pid it names one process, even after the pid is reused."""
    h = _open(pid)
    if not h:
        return None
    try:
        c, e, k, u = (ctypes.c_uint64() for _ in range(4))
        if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
            return None
        return int(c.value)
    finally:
        k32.CloseHandle(h)


def exit_code(pid: int) -> int | None:
    """None while it runs (or if it cannot be opened); its exit code once it ended."""
    h = _open(pid)
    if not h:
        return None
    try:
        code = W.DWORD()
        if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
            return None
        return None if code.value == STILL_ACTIVE else int(code.value)
    finally:
        k32.CloseHandle(h)


def alive(pid, start: int | None = None) -> bool:
    """Is that process running (and, given its start time, is it still the same one)? Never signals anything
    (os.kill(pid, 0) on Windows would TERMINATE the process)."""
    h = _open(pid)
    if not h:
        # access denied = it exists (another user's or protected): alive as far as a lock is concerned
        return ctypes.get_last_error() == 5 and start is None
    try:
        code = W.DWORD()
        if not k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != STILL_ACTIVE:
            return False
        if start is None:
            return True
        c, e, k, u = (ctypes.c_uint64() for _ in range(4))
        k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
        return int(c.value) == int(start)
    finally:
        k32.CloseHandle(h)


def wait_pid(pid: int, timeout: float | None = None) -> bool:
    """Wait for a process that is not our child. True when it ended (or is gone), False on timeout."""
    h = _open(pid, SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION)
    if not h:
        return True
    try:
        ms = INFINITE if timeout is None else max(0, int(timeout * 1000))
        return k32.WaitForSingleObject(h, ms) != WAIT_TIMEOUT
    finally:
        k32.CloseHandle(h)


def on_exit(pid: int, fn, name: str = "aura-espera") -> threading.Thread:
    """Call fn() from a daemon thread when the process ends (the pidfd of Linux)."""
    t = threading.Thread(target=lambda: (wait_pid(pid), fn()), daemon=True, name=name)
    t.start()
    return t


def priority(pid: int) -> int | None:
    h = _open(pid)
    if not h:
        return None
    try:
        return int(k32.GetPriorityClass(h)) or None
    finally:
        k32.CloseHandle(h)


def activity(pids) -> int:
    """CPU ticks + I/O pages of these processes (a hung job shows no change)."""
    total = 0
    for pid in pids:
        h = _open(pid)
        if not h:
            continue
        try:
            c, e, k, u = (ctypes.c_uint64() for _ in range(4))
            if k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                total += (k.value + u.value) // 100000
            io = IO_COUNTERS()
            if k32.GetProcessIoCounters(h, ctypes.byref(io)):
                total += (io.ReadTransferCount + io.WriteTransferCount) // 4096
        finally:
            k32.CloseHandle(h)
    return total


def processes() -> list[tuple[int, int, str]]:
    """[(pid, parent pid, exe name)] of every process (Toolhelp32; read only)."""
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE:
        return []
    out = []
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(pe)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            out.append((int(pe.th32ProcessID), int(pe.th32ParentProcessID), pe.szExeFile))
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return out


def exe_path(pid: int) -> str:
    h = _open(pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = W.DWORD(1024)
        return buf.value if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        k32.CloseHandle(h)


class _UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", W.USHORT), ("MaximumLength", W.USHORT), ("Buffer", ctypes.c_void_p)]


def cmdline(pid: int) -> list[str] | None:
    """The process's command line, split the way Windows splits it (CommandLineToArgvW); None if it cannot be read
    (another user's process, or it is gone). Read only: NtQueryInformationProcess(ProcessCommandLineInformation)."""
    h = _open(pid)
    if not h:
        return None
    try:
        nt = ctypes.WinDLL("ntdll")
        q = nt.NtQueryInformationProcess
        q.restype, q.argtypes = ctypes.c_long, [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.ULONG,
                                                ctypes.POINTER(W.ULONG)]
        size = W.ULONG(0)
        buf = ctypes.create_string_buffer(4096)
        st = q(h, 60, buf, len(buf), ctypes.byref(size))
        if st & 0xFFFFFFFF == 0xC0000004 and size.value:  # STATUS_INFO_LENGTH_MISMATCH: the size it needs
            buf = ctypes.create_string_buffer(size.value)
            st = q(h, 60, buf, len(buf), ctypes.byref(size))
        if st != 0:
            return None
        us = _UNICODE_STRING.from_buffer(buf)
        text = ctypes.wstring_at(us.Buffer, us.Length // 2) if us.Buffer and us.Length else ""
    finally:
        k32.CloseHandle(h)
    if not text:
        return []
    sh = ctypes.WinDLL("shell32")
    sh.CommandLineToArgvW.restype = ctypes.POINTER(W.LPWSTR)
    sh.CommandLineToArgvW.argtypes = [W.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    n = ctypes.c_int(0)
    arr = sh.CommandLineToArgvW(text, ctypes.byref(n))
    if not arr:
        return [text]
    try:
        return [arr[i] for i in range(n.value)]
    finally:
        k32.LocalFree(ctypes.cast(arr, ctypes.c_void_p))


# ------------------------------------------------------------------ folders and permissions

class GUID(ctypes.Structure):
    _fields_ = [("Data1", W.DWORD), ("Data2", W.WORD), ("Data3", W.WORD), ("Data4", ctypes.c_ubyte * 8)]


def _guid(s: str) -> GUID:
    import uuid
    u = uuid.UUID(s)
    g = GUID()
    g.Data1, g.Data2, g.Data3 = u.fields[0], u.fields[1], u.fields[2]
    for i, b in enumerate(u.bytes[8:]):
        g.Data4[i] = b
    return g


FOLDERID_Downloads = "{374DE290-123F-4565-9164-39C4925E467B}"


def known_folder(folder_id: str) -> Path | None:
    try:
        sh = ctypes.WinDLL("shell32", use_last_error=True)
        ole = ctypes.WinDLL("ole32")
        sh.SHGetKnownFolderPath.restype = ctypes.HRESULT if hasattr(ctypes, "HRESULT") else ctypes.c_long
        sh.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), W.DWORD, W.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
        out = ctypes.c_wchar_p()
        sh.SHGetKnownFolderPath(ctypes.byref(_guid(folder_id)), 0, None, ctypes.byref(out))
        try:
            return Path(out.value) if out.value else None
        finally:
            ole.CoTaskMemFree(out)
    except OSError:
        return None


def downloads_dir() -> Path | None:
    p = known_folder(FOLDERID_Downloads)
    return p if p and p.is_dir() else None


_SID: list = []


def user_sid() -> str | None:
    """The current user's SID as text (S-1-5-21-...)."""
    if _SID:
        return _SID[0]
    tok = W.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x8, ctypes.byref(tok)):  # TOKEN_QUERY
        return None
    try:
        need = W.DWORD()
        adv.GetTokenInformation(tok, 1, None, 0, ctypes.byref(need))  # TokenUser
        buf = ctypes.create_string_buffer(need.value)
        if not adv.GetTokenInformation(tok, 1, buf, need, ctypes.byref(need)):
            return None
        psid = ctypes.c_void_p.from_buffer(buf).value  # TOKEN_USER.User.Sid
        s = W.LPWSTR()
        if not adv.ConvertSidToStringSidW(psid, ctypes.byref(s)):
            return None
        try:
            _SID.append(s.value)
            return s.value
        finally:
            k32.LocalFree(s)
    finally:
        k32.CloseHandle(tok)


def protect(path) -> bool:
    """Only this user (and nobody else, not even Administrators by inheritance) may open it: a protected DACL
    with one full-control entry for the user's SID. The Windows form of chmod 600 / 700."""
    sid = user_sid()
    if not sid:
        return False
    sd = ctypes.c_void_p()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(f"D:P(A;OICI;FA;;;{sid})", 1,
                                                                    ctypes.byref(sd), None):
        return False
    try:
        # DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION
        return bool(adv.SetFileSecurityW(str(path), 0x4 | 0x80000000, sd))
    finally:
        k32.LocalFree(sd)


def write_private(path, data: bytes) -> None:
    """Write a file only this user can read (DACL set before the content goes in), atomically."""
    path = Path(path)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_BINARY, 0o600)
    os.close(fd)
    protect(tmp)
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


# ------------------------------------------------------------------ system metrics

class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", W.DWORD), ("BatteryFullLifeTime", W.DWORD)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", W.DWORD), ("dwMemoryLoad", W.DWORD)] + \
        [(n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                            "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]


def battery() -> float | None:
    """Battery percent, None when charging, unknown or there is no battery (like the Linux reading)."""
    s = SYSTEM_POWER_STATUS()
    if not k32.GetSystemPowerStatus(ctypes.byref(s)):
        return None
    if s.BatteryFlag & 128 or s.BatteryFlag == 255 or s.BatteryLifePercent == 255:  # no battery / unknown
        return None
    if s.BatteryFlag & 8:  # charging
        return None
    return float(s.BatteryLifePercent)


def memory_free_pct() -> float | None:
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(m)
    if not k32.GlobalMemoryStatusEx(ctypes.byref(m)) or not m.ullTotalPhys:
        return None
    return 100.0 * m.ullAvailPhys / m.ullTotalPhys


def cpu_times() -> tuple[int, int] | None:
    """(idle, total) system times; total = kernel (which includes idle) + user."""
    i, k, u = ctypes.c_uint64(), ctypes.c_uint64(), ctypes.c_uint64()
    if not k32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)):
        return None
    return int(i.value), int(k.value + u.value)


def foreground_pid() -> int:
    """Pid of the window in front (read only)."""
    try:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.GetForegroundWindow.restype = W.HWND
        u32.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return 0
        pid = W.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)
    except OSError:
        return 0


k32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(SYSTEM_POWER_STATUS)]
k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]


_sig(k32.CreateFileW, W.HANDLE, W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, W.HANDLE)
_sig(k32.TerminateProcess, W.BOOL, W.HANDLE, W.UINT)


def open_append(path, truncate: bool = True) -> int:
    """A CRT fd whose handle may only append (FILE_APPEND_DATA): every write of the child lands at the end even
    after Artemis truncates the file, like O_APPEND on Linux (the CRT's own O_APPEND does not reach a child)."""
    import msvcrt
    if truncate:
        try:
            os.truncate(path, 0)
        except FileNotFoundError:
            pass
    # FILE_APPEND_DATA | FILE_READ_ATTRIBUTES | SYNCHRONIZE; share read/write/delete; OPEN_ALWAYS; normal
    h = k32.CreateFileW(str(path), 0x4 | 0x80 | 0x100000, 7, None, 4, 0x80, None)
    if h == INVALID_HANDLE or not h:
        raise _err("CreateFile")
    try:
        return msvcrt.open_osfhandle(h, os.O_APPEND)
    except OSError:
        k32.CloseHandle(h)
        raise


def terminate(pid: int, start: int | None, code: int = 1) -> bool:
    """TerminateProcess, only if the pid is still the process that started at `start` (never a reused pid)."""
    if start is None or not alive(pid, start):
        return False
    h = _open(pid, PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION)
    if not h:
        return False
    try:
        return bool(k32.TerminateProcess(h, code))
    finally:
        k32.CloseHandle(h)


_sig(k32.ReadFile, W.BOOL, W.HANDLE, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD), ctypes.c_void_p)


def read_shared(path, limit: int = 1 << 20) -> bytes:
    """Read a small file letting others replace or delete it meanwhile (FILE_SHARE_DELETE, which Python's open()
    does not give): an os.replace() of a lock file never fails because someone is reading it."""
    h = k32.CreateFileW(str(path), 0x80000000, 7, None, 3, 0x80, None)  # GENERIC_READ, share all, OPEN_EXISTING
    if h == INVALID_HANDLE or not h:
        e = ctypes.get_last_error()
        raise (FileNotFoundError if e in (2, 3) else OSError)(e, ctypes.FormatError(e).strip(), str(path))
    try:
        out = bytearray()
        buf = ctypes.create_string_buffer(65536)
        n = W.DWORD()
        while len(out) < limit:
            if not k32.ReadFile(h, buf, 65536, ctypes.byref(n), None):
                raise _err("ReadFile")
            if not n.value:
                break
            out += buf.raw[:n.value]
        return bytes(out)
    finally:
        k32.CloseHandle(h)


_sig(k32.SetFileInformationByHandle, W.BOOL, W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD)


def replace(src, dst) -> None:
    """os.replace() that also works while someone reads dst with FILE_SHARE_DELETE (read_shared): POSIX rename
    semantics (FileRenameInfoEx, Windows 10 1709+ on NTFS). Falls back to os.replace."""
    import struct
    full = os.path.abspath(str(dst))
    h = k32.CreateFileW(str(src), 0x10000 | 0x100000, 7, None, 3, 0, None)  # DELETE | SYNCHRONIZE, OPEN_EXISTING
    if h == INVALID_HANDLE or not h:
        return os.replace(src, dst)
    try:
        name = full.encode("utf-16-le")
        # FILE_RENAME_INFO (x64): Flags DWORD, pad, RootDirectory HANDLE, FileNameLength DWORD, FileName WCHAR[]
        head = struct.pack("<I4xQI", 0x1 | 0x2, 0, len(name))  # REPLACE_IF_EXISTS | POSIX_SEMANTICS
        buf = ctypes.create_string_buffer(head + name + b"\0\0", len(head) + len(name) + 8)
        ok = k32.SetFileInformationByHandle(h, 22, buf, ctypes.sizeof(buf))  # FileRenameInfoEx
    finally:
        k32.CloseHandle(h)
    if not ok:
        os.replace(src, dst)
