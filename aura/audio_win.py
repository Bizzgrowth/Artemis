"""Sound on Windows through the system's own audio API (winmm.dll waveIn / waveOut), as small pipes that behave
like parec / pacat on Linux, so the ear and the voice keep one code path:

    python audio_win.py captura  [--rate 16000] [--device texto] [--eco]  # raw s16le mono PCM on stdout
                                   (--eco: the speakers removed by Windows' voice processor, aec_win.py)
    python audio_win.py reproduce [--rate 24000] [--device texto]  # raw s16le mono PCM from stdin, played
    python audio_win.py dispositivos                               # JSON: {"entrada": [...], "salida": [...]}

Stdlib only (ctypes). Low latency: 20 ms blocks, a few in flight. A device is picked by a part of its name
(case and accents ignored); empty = the system default.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
import threading
import os
import unicodedata
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with -I: aec_win is next to us

winmm = ctypes.WinDLL("winmm") if sys.platform == "win32" else None
kernel32 = ctypes.WinDLL("kernel32") if sys.platform == "win32" else None

WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
CALLBACK_EVENT = 0x00050000
WHDR_DONE = 0x00000001
MMSYSERR_NOERROR = 0
INFINITE = 0xFFFFFFFF


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD),
                ("wBitsPerSample", wintypes.WORD), ("cbSize", wintypes.WORD)]


class WAVEHDR(ctypes.Structure):
    pass


WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                    ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t), ("dwFlags", wintypes.DWORD),
                    ("dwLoops", wintypes.DWORD), ("lpNext", ctypes.POINTER(WAVEHDR)), ("reserved", ctypes.c_size_t)]


class WAVEINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("dwFormats", wintypes.DWORD), ("wChannels", wintypes.WORD),
                ("wReserved1", wintypes.WORD)]


class WAVEOUTCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("dwFormats", wintypes.DWORD), ("wChannels", wintypes.WORD),
                ("wReserved1", wintypes.WORD), ("dwSupport", wintypes.DWORD)]


def _fmt(rate: int) -> WAVEFORMATEX:
    return WAVEFORMATEX(WAVE_FORMAT_PCM, 1, rate, rate * 2, 2, 16, 0)


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def dispositivos() -> dict:
    ins, outs = [], []
    for i in range(winmm.waveInGetNumDevs()):
        c = WAVEINCAPSW()
        if winmm.waveInGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c)) == MMSYSERR_NOERROR:
            ins.append(c.szPname)
    for i in range(winmm.waveOutGetNumDevs()):
        c = WAVEOUTCAPSW()
        if winmm.waveOutGetDevCapsW(i, ctypes.byref(c), ctypes.sizeof(c)) == MMSYSERR_NOERROR:
            outs.append(c.szPname)
    return {"entrada": ins, "salida": outs}


def _device(names: list[str], want: str) -> int:
    if not want:
        return WAVE_MAPPER
    w = _fold(want)
    for i, n in enumerate(names):
        if w in _fold(n):
            return i
    return WAVE_MAPPER


def _check(rc: int, what: str) -> None:
    if rc != MMSYSERR_NOERROR:
        raise OSError(f"{what}: error MMSYSERR {rc}")


class _Blocks:
    """A ring of WAVEHDR blocks with their buffers (kept alive while the driver may use them)."""

    def __init__(self, n: int, size: int):
        self.bufs = [ctypes.create_string_buffer(size) for _ in range(n)]
        self.hdrs = [WAVEHDR() for _ in range(n)]
        for h, b in zip(self.hdrs, self.bufs):
            h.lpData = ctypes.cast(b, ctypes.c_void_p)
            h.dwBufferLength = size


def captura(rate: int = 16000, device: str = "", out=None) -> int:
    """Microphone -> stdout, until stdout closes. 20 ms blocks."""
    out = out or sys.stdout.buffer
    dev = _device(dispositivos()["entrada"], device)
    h = wintypes.HANDLE()
    ev = kernel32.CreateEventW(None, False, False, None)
    fmt = _fmt(rate)
    _check(winmm.waveInOpen(ctypes.byref(h), dev, ctypes.byref(fmt), ev, 0, CALLBACK_EVENT), "waveInOpen")
    size = rate // 50 * 2
    ring = _Blocks(8, size)
    try:
        for hdr in ring.hdrs:
            _check(winmm.waveInPrepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR)), "waveInPrepareHeader")
            _check(winmm.waveInAddBuffer(h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR)), "waveInAddBuffer")
        _check(winmm.waveInStart(h), "waveInStart")
        i = 0
        while True:
            hdr = ring.hdrs[i]
            while not hdr.dwFlags & WHDR_DONE:
                kernel32.WaitForSingleObject(ev, 200)
            data = ctypes.string_at(hdr.lpData, hdr.dwBytesRecorded)
            hdr.dwFlags &= ~WHDR_DONE
            _check(winmm.waveInAddBuffer(h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR)), "waveInAddBuffer")
            try:
                out.write(data)
                out.flush()
            except (BrokenPipeError, OSError, ValueError):
                return 0
            i = (i + 1) % len(ring.hdrs)
    finally:
        winmm.waveInStop(h)
        winmm.waveInReset(h)
        for hdr in ring.hdrs:
            winmm.waveInUnprepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
        winmm.waveInClose(h)
        kernel32.CloseHandle(ev)


class Reproductor:
    """PCM -> the speakers, in 20 ms blocks with at most `ahead` blocks queued (low latency: a volume change or a
    stop is heard within ~0.1 s, like pacat with a small pipe)."""

    def __init__(self, rate: int = 24000, device: str = "", ahead: int = 4):
        self.rate = rate
        self.size = rate // 50 * 2
        self.h = wintypes.HANDLE()
        self.ev = kernel32.CreateEventW(None, False, False, None)
        dev = _device(dispositivos()["salida"], device)
        fmt = _fmt(rate)
        _check(winmm.waveOutOpen(ctypes.byref(self.h), dev, ctypes.byref(fmt), self.ev, 0, CALLBACK_EVENT),
               "waveOutOpen")
        self.ring = _Blocks(ahead, self.size)
        self.busy = [False] * ahead
        self.i = 0
        self.rest = b""
        self.lock = threading.Lock()

    def _free(self, i: int) -> None:
        hdr = self.ring.hdrs[i]
        while self.busy[i] and not hdr.dwFlags & WHDR_DONE:
            kernel32.WaitForSingleObject(self.ev, 100)
        if self.busy[i]:
            winmm.waveOutUnprepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            self.busy[i] = False

    def write(self, data: bytes) -> None:
        with self.lock:
            data = self.rest + data
            n = len(data) - len(data) % self.size
            self.rest = data[n:]
            for k in range(0, n, self.size):
                self._block(data[k:k + self.size])

    def _block(self, chunk: bytes) -> None:
        i = self.i
        self._free(i)
        hdr, buf = self.ring.hdrs[i], self.ring.bufs[i]
        ctypes.memmove(buf, chunk, len(chunk))
        hdr.dwBufferLength = len(chunk)
        hdr.dwFlags = 0
        _check(winmm.waveOutPrepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR)), "waveOutPrepareHeader")
        _check(winmm.waveOutWrite(self.h, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR)), "waveOutWrite")
        self.busy[i] = True
        self.i = (i + 1) % len(self.ring.hdrs)

    def drain(self) -> None:
        """Play what is left (the partial last block too) and wait until it has sounded."""
        with self.lock:
            if self.rest:
                self._block(self.rest + b"\0" * ((-len(self.rest)) % 2))
                self.rest = b""
            for i in range(len(self.ring.hdrs)):
                self._free(i)

    def stop(self) -> None:
        winmm.waveOutReset(self.h)
        for i in range(len(self.ring.hdrs)):
            if self.busy[i]:
                winmm.waveOutUnprepareHeader(self.h, ctypes.byref(self.ring.hdrs[i]), ctypes.sizeof(WAVEHDR))
                self.busy[i] = False

    def close(self) -> None:
        self.stop()
        winmm.waveOutClose(self.h)
        kernel32.CloseHandle(self.ev)


def reproduce(rate: int = 24000, device: str = "", inp=None) -> int:
    """stdin -> speakers until stdin closes; then plays the rest and exits (as pacat does)."""
    inp = inp or sys.stdin.buffer
    r = Reproductor(rate, device)
    try:
        while True:
            chunk = inp.read1(r.size * 2) if hasattr(inp, "read1") else inp.read(r.size)
            if not chunk:
                break
            r.write(chunk)
        r.drain()
    finally:
        r.close()
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="audio_win")
    ap.add_argument("accion", choices=("captura", "reproduce", "dispositivos"))
    ap.add_argument("--rate", type=int, default=0)
    ap.add_argument("--device", default="")
    ap.add_argument("--eco", action="store_true")
    ap.add_argument("--ns", type=int, default=1, help="with --eco: the voice processor's noise suppressor (1/0)")
    ap.add_argument("--agc", type=int, default=0, help="with --eco: its automatic gain (1/0)")
    ap.add_argument("--motor", default="windows", choices=("windows", "webrtc"),
                    help="with --eco: Windows' voice processor, or WebRTC like Linux (aec_webrtc.py)")
    ap.add_argument("--ref", default="proceso", choices=("proceso", "todo"),
                    help="webrtc: the reference is Artemis's own sound (her process tree) or everything the PC plays")
    ap.add_argument("--pid", type=int, default=0, help="webrtc --ref proceso: Artemis's process")
    ap.add_argument("--hpf", type=int, default=1, help="webrtc: the low-cut (1/0)")
    a = ap.parse_args(argv)
    if a.accion == "dispositivos":
        print(json.dumps(dispositivos()))  # ASCII escapes: «Micrófono» survives any console code page
        return 0
    if a.accion == "captura":
        if a.eco and a.motor == "webrtc":
            try:
                import aec_webrtc
                why = aec_webrtc.disponible()
                if why:
                    raise RuntimeError(why)
                return aec_webrtc.captura(sys.stdout.buffer, a.rate or 16000, a.device, noise=bool(a.ns),
                                          gain=bool(a.agc), highpass=bool(a.hpf), referencia=a.ref, pid=a.pid)
            except Exception as exc:  # noqa: BLE001  (then Windows' voice processor, said loud)
                print(f"audio_win: WebRTC no arrancó ({type(exc).__name__}: {exc}); uso el procesador de voz de "
                      f"Windows", file=sys.stderr, flush=True)
        if a.eco:
            try:
                import aec_win
                # automatic gain off by default: it raised her own residual voice as much as his (measured 20/12)
                return aec_win.captura(sys.stdout.buffer, a.rate or 16000, noise=bool(a.ns), gain=bool(a.agc))
            except Exception as exc:  # noqa: BLE001  (no voice processor: the plain microphone, said loud)
                print(f"audio_win: sin cancelación de eco, sigo con el micrófono sin procesar "
                      f"({type(exc).__name__}: {exc})", file=sys.stderr, flush=True)
        return captura(a.rate or 16000, a.device)
    return reproduce(a.rate or 24000, a.device)


if __name__ == "__main__":
    try:  # the ear reads these lines as UTF-8 («cancelación de eco activa»), whatever the console code page
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(0)
