"""What the PC plays, as the echo canceller's reference (Windows): WASAPI loopback, 16 kHz mono s16le.

    proceso  only the audio of one process tree (Windows 10 2004+, AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK):
             Artemis's own voice, like the Linux canceller whose reference is only Artemis's sink (aura_out). Music and
             videos stay out of the reference: with them always in it WebRTC treats every moment as double talk
             and suppresses his voice too (Linux, 20/12).
    todo     everything on the default speaker (Ajustes «Quitar también la música y los vídeos del PC»).

Loopback hands out packets only while something plays: the reader (Referencia) keeps the frames in a queue and the
canceller takes one per 10 ms of microphone, silence when there is none, so the reference never runs ahead of or
behind the mic by more than the queue (old frames are dropped).
"""

from __future__ import annotations

import ctypes
import queue
import struct
import sys
import threading
import time
from ctypes import HRESULT, POINTER, byref, c_uint32, c_uint64, c_void_p, wintypes

import comtypes
from comtypes import COMMETHOD, GUID, IUnknown

RATE = 16000
FRAME = RATE // 100  # 10 ms

CLSCTX_ALL = 23
AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000
AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY = 0x08000000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
VT_BLOB = 65
PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0
AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1
VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback"
WAVE_FORMAT_PCM = 1


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                ("cbSize", wintypes.WORD)]


class IAudioClient(IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Initialize", (["in"], wintypes.DWORD, "mode"), (["in"], wintypes.DWORD, "flags"),
                  (["in"], c_uint64, "dur"), (["in"], c_uint64, "period"), (["in"], POINTER(WAVEFORMATEX), "fmt"),
                  (["in"], c_void_p, "session")),
        COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "n")),
        COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(c_uint64), "lat")),
        COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "n")),
        COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], wintypes.DWORD, "mode"),
                  (["in"], POINTER(WAVEFORMATEX), "fmt"), (["out"], POINTER(c_void_p), "closest")),
        COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(POINTER(WAVEFORMATEX)), "fmt")),
        COMMETHOD([], HRESULT, "GetDevicePeriod", (["out"], POINTER(c_uint64), "d"), (["out"], POINTER(c_uint64), "m")),
        COMMETHOD([], HRESULT, "Start"),
        COMMETHOD([], HRESULT, "Stop"),
        COMMETHOD([], HRESULT, "Reset"),
        COMMETHOD([], HRESULT, "SetEventHandle", (["in"], wintypes.HANDLE, "h")),
        COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"), (["out"], POINTER(c_void_p), "ppv")),
    ]


class IAudioCaptureClient(IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(c_void_p), "data"), (["out"], POINTER(c_uint32), "n"),
                  (["out"], POINTER(wintypes.DWORD), "flags"), (["out"], POINTER(c_uint64), "pos"),
                  (["out"], POINTER(c_uint64), "qpc")),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "n")),
        COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "n")),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], wintypes.DWORD, "ctx"),
                  (["in"], c_void_p, "params"), (["out"], POINTER(POINTER(IUnknown)), "ppv")),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], wintypes.DWORD, "flow"), (["in"], wintypes.DWORD, "st"),
                  (["out"], POINTER(c_void_p), "devs")),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], wintypes.DWORD, "flow"),
                  (["in"], wintypes.DWORD, "role"), (["out"], POINTER(POINTER(IMMDevice)), "dev")),
    ]


CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")


class IActivateAudioInterfaceAsyncOperation(IUnknown):
    _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetActivateResult", (["out"], POINTER(HRESULT), "hr"),
                  (["out"], POINTER(POINTER(IUnknown)), "iface")),
    ]


class IActivateAudioInterfaceCompletionHandler(IUnknown):
    _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
    _methods_ = [
        COMMETHOD([], HRESULT, "ActivateCompleted",
                  (["in"], POINTER(IActivateAudioInterfaceAsyncOperation), "op")),
    ]


class IAgileObject(IUnknown):
    _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
    _methods_ = []


class _Done(comtypes.COMObject):
    _com_interfaces_ = [IActivateAudioInterfaceCompletionHandler, IAgileObject]

    def __init__(self):
        super().__init__()
        self.event = threading.Event()

    def ActivateCompleted(self, this, op):  # noqa: N802 (COM)
        self.event.set()
        return 0


class _ActParams(ctypes.Structure):
    _fields_ = [("ActivationType", wintypes.DWORD), ("TargetProcessId", wintypes.DWORD),
                ("ProcessLoopbackMode", wintypes.DWORD)]


class _Blob(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.ULONG), ("pBlobData", c_void_p)]


class _PropVariant(ctypes.Structure):
    _fields_ = [("vt", wintypes.USHORT), ("r1", wintypes.WORD), ("r2", wintypes.WORD), ("r3", wintypes.WORD),
                ("blob", _Blob)]


def _fmt(rate: int, channels: int) -> WAVEFORMATEX:
    return WAVEFORMATEX(WAVE_FORMAT_PCM, channels, rate, rate * 2 * channels, 2 * channels, 16, 0)


def _client_process(pid: int) -> IAudioClient:
    params = _ActParams(AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK, pid,
                        PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE)
    pv = _PropVariant(VT_BLOB, 0, 0, 0, _Blob(ctypes.sizeof(params), ctypes.cast(byref(params), c_void_p)))
    done = _Done()
    op = POINTER(IActivateAudioInterfaceAsyncOperation)()
    fn = ctypes.windll.Mmdevapi.ActivateAudioInterfaceAsync
    fn.argtypes = [wintypes.LPCWSTR, POINTER(GUID), c_void_p, c_void_p, POINTER(c_void_p)]
    fn.restype = HRESULT
    handler = done.QueryInterface(IActivateAudioInterfaceCompletionHandler)
    raw_op = c_void_p()
    fn(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK, byref(IAudioClient._iid_), ctypes.cast(byref(pv), c_void_p),
       ctypes.cast(handler, c_void_p), byref(raw_op))
    if not done.event.wait(5):
        raise OSError("la captura del audio de Artemis no se activó")
    op = ctypes.cast(raw_op, POINTER(IActivateAudioInterfaceAsyncOperation))
    hr, iface = op.GetActivateResult()
    if hr < 0:
        raise OSError(f"la captura del audio de Artemis falló (0x{hr & 0xFFFFFFFF:08X})")
    return iface.QueryInterface(IAudioClient)


def _client_system() -> IAudioClient:
    en = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, CLSCTX_ALL)
    dev = en.GetDefaultAudioEndpoint(0, 1)  # eRender, eMultimedia
    return dev.Activate(byref(IAudioClient._iid_), CLSCTX_ALL, None).QueryInterface(IAudioClient)


class Referencia:
    """The reference stream in a thread: frame() gives 10 ms (FRAME samples, int16 bytes), silence if nothing
    played. modo 'proceso' (pid's process tree) or 'todo' (the default speaker)."""

    def __init__(self, modo: str = "proceso", pid: int = 0, max_ms: int = 300):
        self.modo, self.pid = modo, pid
        self.q: queue.Queue[bytes] = queue.Queue()
        self.max_frames = max_ms // 10
        self.error = ""
        self.alive = True
        self._buf = b""
        self._ready = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="aura-referencia").start()
        self._ready.wait(6)

    def _run(self) -> None:
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            if self.modo == "todo":
                client = _client_system()
                mix = client.GetMixFormat().contents
                ch = mix.nChannels
                fmt = _fmt(RATE, ch)
                flags = (AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM
                         | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY)
            else:
                client = _client_process(self.pid)
                ch = 1
                fmt = _fmt(RATE, 1)
                flags = AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM
            client.Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 200_000, 0, byref(fmt), None)  # 20 ms buffer
            cap_p = client.GetService(byref(IAudioCaptureClient._iid_))
            cap = ctypes.cast(cap_p, POINTER(IAudioCaptureClient))
            client.Start()
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
            self._ready.set()
            return
        self._ready.set()
        width = 2 * ch
        try:
            while self.alive:
                n = cap.GetNextPacketSize()
                if not n:
                    time.sleep(0.004)
                    continue
                data, frames, flg, _pos, _qpc = cap.GetBuffer()
                if flg & AUDCLNT_BUFFERFLAGS_SILENT or not data:
                    raw = b"\0" * (frames * width)
                else:
                    raw = ctypes.string_at(data, frames * width)
                cap.ReleaseBuffer(frames)
                if ch > 1:  # to mono: the first channel is enough for a reference
                    raw = b"".join(raw[i:i + 2] for i in range(0, len(raw), width))
                self._push(raw)
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                client.Stop()
            except Exception:  # noqa: BLE001
                pass

    def _push(self, raw: bytes) -> None:
        self._buf += raw
        step = FRAME * 2
        while len(self._buf) >= step:
            self.q.put(self._buf[:step])
            self._buf = self._buf[step:]
        while self.q.qsize() > self.max_frames:  # the reference may not lag the mic: oldest out
            try:
                self.q.get_nowait()
            except queue.Empty:
                break

    def frame(self) -> bytes:
        try:
            return self.q.get_nowait()
        except queue.Empty:
            return b"\0" * (FRAME * 2)

    def close(self) -> None:
        self.alive = False


if __name__ == "__main__":  # python loopback_win.py proceso <pid> | todo  -> seconds of reference to stdout
    modo = sys.argv[1] if len(sys.argv) > 1 else "todo"
    ref = Referencia(modo, int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    if ref.error:
        print(ref.error, file=sys.stderr)
        sys.exit(1)
    end = time.monotonic() + float(sys.argv[3] if len(sys.argv) > 3 else 3)
    while time.monotonic() < end:
        sys.stdout.buffer.write(ref.frame())
        time.sleep(0.01)
    sys.stdout.buffer.flush()
