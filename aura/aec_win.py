"""Echo cancellation on Windows: the system's own Voice Capture DSP (CWMAudioAEC, wmcodecdsp / msdmo.dll), the
same processor Windows uses for calls. In "source mode" it opens the microphone and listens to what the speakers
play, and returns the microphone with the speakers removed (Artemis's own voice, and any music or video), plus noise
suppression and automatic gain. Used by audio_win.py `captura --eco`; 16 kHz mono PCM16, 10 ms frames.

COM through comtypes (pure Python over the official DLLs).
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import POINTER, byref, c_byte, c_long, c_longlong, c_ulong, c_ushort, c_void_p, wintypes

import comtypes
import comtypes.client
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

CLSID_CWMAudioAEC = GUID("{745057C7-F353-4F2D-A7EE-58434477730E}")
MEDIATYPE_Audio = GUID("{73647561-0000-0010-8000-00AA00389B71}")
MEDIASUBTYPE_PCM = GUID("{00000001-0000-0010-8000-00AA00389B71}")
FORMAT_WaveFormatEx = GUID("{05589F81-C356-11CE-BF01-00AA0055595A}")
_AEC_KEYS = GUID("{6F52C567-0360-4BD2-9617-CCBF1421C939}")  # MFPKEY_WMAAECMA_* (wmcodecdsp.h)
PID_SYSTEM_MODE, PID_DMO_SOURCE_MODE, PID_DEVICE_INDEXES, PID_FEATURE_MODE = 2, 3, 4, 5
PID_FEATR_NS, PID_FEATR_AGC = 8, 9  # FEATR_NS (VT_I4) and FEATR_AGC (VT_BOOL), wmcodecdsp.h
SINGLE_CHANNEL_AEC = 0
DMO_OUTPUT_DATA_BUFFERF_INCOMPLETE = 0x01000000
VT_I4, VT_BOOL = 3, 11


class DMO_MEDIA_TYPE(ctypes.Structure):
    _fields_ = [("majortype", GUID), ("subtype", GUID), ("bFixedSizeSamples", wintypes.BOOL),
                ("bTemporalCompression", wintypes.BOOL), ("lSampleSize", c_ulong), ("formattype", GUID),
                ("pUnk", c_void_p), ("cbFormat", c_ulong), ("pbFormat", POINTER(c_byte))]


class IMediaBuffer(IUnknown):
    _iid_ = GUID("{59EFF8B9-938C-4A26-82F2-95CB84CDC837}")
    _methods_ = [
        COMMETHOD([], HRESULT, "SetLength", (["in"], c_ulong, "cbLength")),
        COMMETHOD([], HRESULT, "GetMaxLength", (["out"], POINTER(c_ulong), "pcbMaxLength")),
        COMMETHOD([], HRESULT, "GetBufferAndLength", (["out"], POINTER(POINTER(c_byte)), "ppBuffer"),
                  (["out"], POINTER(c_ulong), "pcbLength")),
    ]


class DMO_OUTPUT_DATA_BUFFER(ctypes.Structure):
    _fields_ = [("pBuffer", POINTER(IMediaBuffer)), ("dwStatus", c_ulong), ("rtTimestamp", c_longlong),
                ("rtTimelength", c_longlong)]


class IMediaObject(IUnknown):
    _iid_ = GUID("{D8AD0F58-5494-4102-97C5-EC798E59BCF4}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetStreamCount", (["out"], POINTER(c_ulong)), (["out"], POINTER(c_ulong))),
        COMMETHOD([], HRESULT, "GetInputStreamInfo", (["in"], c_ulong), (["out"], POINTER(c_ulong))),
        COMMETHOD([], HRESULT, "GetOutputStreamInfo", (["in"], c_ulong), (["out"], POINTER(c_ulong))),
        COMMETHOD([], HRESULT, "GetInputType", (["in"], c_ulong), (["in"], c_ulong), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetOutputType", (["in"], c_ulong), (["in"], c_ulong), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "SetInputType", (["in"], c_ulong), (["in"], c_void_p), (["in"], c_ulong)),
        COMMETHOD([], HRESULT, "SetOutputType", (["in"], c_ulong), (["in"], POINTER(DMO_MEDIA_TYPE)),
                  (["in"], c_ulong)),
        COMMETHOD([], HRESULT, "GetInputCurrentType", (["in"], c_ulong), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetOutputCurrentType", (["in"], c_ulong), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetInputSizeInfo", (["in"], c_ulong), (["in"], c_void_p), (["in"], c_void_p),
                  (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetOutputSizeInfo", (["in"], c_ulong), (["in"], c_void_p), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetInputMaxLatency", (["in"], c_ulong), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "SetInputMaxLatency", (["in"], c_ulong), (["in"], c_longlong)),
        COMMETHOD([], HRESULT, "Flush"),
        COMMETHOD([], HRESULT, "Discontinuity", (["in"], c_ulong)),
        COMMETHOD([], HRESULT, "AllocateStreamingResources"),
        COMMETHOD([], HRESULT, "FreeStreamingResources"),
        COMMETHOD([], HRESULT, "GetInputStatus", (["in"], c_ulong), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "ProcessInput", (["in"], c_ulong), (["in"], c_void_p), (["in"], c_ulong),
                  (["in"], c_longlong), (["in"], c_longlong)),
        COMMETHOD([], HRESULT, "ProcessOutput", (["in"], c_ulong), (["in"], c_ulong),
                  (["in"], POINTER(DMO_OUTPUT_DATA_BUFFER)), (["in"], POINTER(c_ulong))),
        COMMETHOD([], HRESULT, "Lock", (["in"], c_long)),
    ]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", c_ulong)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort), ("val", c_longlong),
                ("pad", c_longlong)]


class IPropertyStore(IUnknown):
    _iid_ = GUID("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_ulong))),
        COMMETHOD([], HRESULT, "GetAt", (["in"], c_ulong), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(PROPERTYKEY)), (["in"], POINTER(PROPVARIANT))),
        COMMETHOD([], HRESULT, "SetValue", (["in"], POINTER(PROPERTYKEY)), (["in"], POINTER(PROPVARIANT))),
        COMMETHOD([], HRESULT, "Commit"),
    ]


class _Buffer(comtypes.COMObject):
    """The IMediaBuffer the DSP writes its output into (our memory)."""
    _com_interfaces_ = [IMediaBuffer]

    def __init__(self, size: int):
        super().__init__()
        self.mem = (c_byte * size)()
        self.size = size
        self.length = 0

    def IMediaBuffer_SetLength(self, this, cb):
        if cb > self.size:
            return -2147024809  # E_INVALIDARG
        self.length = cb
        return 0

    def IMediaBuffer_GetMaxLength(self, this, pcb):
        if pcb:
            pcb[0] = self.size
        return 0

    def IMediaBuffer_GetBufferAndLength(self, this, ppbuf, pcb):
        if ppbuf:
            ppbuf[0] = ctypes.cast(self.mem, POINTER(c_byte))
        if pcb:
            pcb[0] = self.length
        return 0


def _set(store, pid: int, vt: int, value: int) -> None:
    key = PROPERTYKEY(_AEC_KEYS, pid)
    pv = PROPVARIANT()
    pv.vt = vt
    pv.val = value
    store.SetValue(byref(key), byref(pv))


class Canceller:
    """Microphone with the speakers removed, 16 kHz mono PCM16. read() returns what is ready (maybe b"")."""

    def __init__(self, rate: int = 16000, noise: bool = True, gain: bool = True):
        # COM is initialised by comtypes on import (this thread); the DSP lives and runs on it
        self.dmo = comtypes.client.CreateObject(CLSID_CWMAudioAEC, interface=IMediaObject)
        store = self.dmo.QueryInterface(IPropertyStore)
        _set(store, PID_DMO_SOURCE_MODE, VT_BOOL, -1)
        _set(store, PID_SYSTEM_MODE, VT_I4, SINGLE_CHANNEL_AEC)
        _set(store, PID_FEATURE_MODE, VT_BOOL, -1)  # let us choose noise suppression / gain
        _set(store, PID_FEATR_NS, VT_I4, 1 if noise else 0)
        _set(store, PID_FEATR_AGC, VT_BOOL, -1 if gain else 0)
        msdmo = ctypes.WinDLL("msdmo")
        mt = DMO_MEDIA_TYPE()
        if msdmo.MoInitMediaType(byref(mt), 18) != 0:  # sizeof(WAVEFORMATEX)
            raise OSError("MoInitMediaType falló")
        try:
            mt.majortype, mt.subtype, mt.formattype = MEDIATYPE_Audio, MEDIASUBTYPE_PCM, FORMAT_WaveFormatEx
            mt.lSampleSize, mt.bFixedSizeSamples, mt.bTemporalCompression = 0, True, False
            wfx = (ctypes.c_ubyte * 18).from_buffer_copy(
                (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + rate.to_bytes(4, "little")
                + (rate * 2).to_bytes(4, "little") + (2).to_bytes(2, "little") + (16).to_bytes(2, "little")
                + (0).to_bytes(2, "little"))
            ctypes.memmove(mt.pbFormat, wfx, 18)
            self.dmo.SetOutputType(0, byref(mt), 0)
        finally:
            msdmo.MoFreeMediaType(byref(mt))
        self.dmo.AllocateStreamingResources()  # opens the microphone and the speaker loopback
        self.buf = _Buffer(rate * 2)  # up to 1 s
        self.ibuf = self.buf.QueryInterface(IMediaBuffer)

    def read(self) -> bytes:
        out = bytearray()
        while True:
            self.buf.length = 0
            db = DMO_OUTPUT_DATA_BUFFER()
            db.pBuffer = self.ibuf
            status = c_ulong()
            self.dmo.ProcessOutput(0, 1, byref(db), byref(status))
            if self.buf.length:
                out += bytes(self.buf.mem)[:self.buf.length]
            if not db.dwStatus & DMO_OUTPUT_DATA_BUFFERF_INCOMPLETE:
                return bytes(out)

    def close(self) -> None:
        try:
            self.dmo.FreeStreamingResources()
        except comtypes.COMError:
            pass


def captura(out, rate: int = 16000, noise: bool = True, gain: bool = True) -> int:
    """Clean microphone -> out (a binary stream) until it closes. ~10 ms per frame from the DSP."""
    c = Canceller(rate, noise, gain)
    print(f"audio_win: cancelación de eco activa (procesador de voz de Windows; supresor de ruido "
          f"{'sí' if noise else 'no'}, ganancia automática {'sí' if gain else 'no'})", file=sys.stderr, flush=True)
    try:
        while True:
            data = c.read()
            if data:
                try:
                    out.write(data)
                    out.flush()
                except (BrokenPipeError, OSError, ValueError):
                    return 0
            else:
                time.sleep(0.01)
    finally:
        c.close()
