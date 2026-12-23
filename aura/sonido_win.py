"""Windows half of sonido.py: the same witnesses as on Linux, by Windows' own means.

- Every app's sound: its WASAPI audio sessions, per process, on every output device (IAudioSessionManager2 ->
  IAudioSessionControl2 for the process and state, ISimpleAudioVolume for its own volume and mute,
  IAudioMeterInformation for whether anything is heard). The same rows as `pactl list sink-inputs` on Linux.
- What players say they play: the system media sessions (Global System Media Transport Controls, the panel of the
  volume flyout), through raw WinRT vtables (no extra package). The same rows as MPRIS on Linux.
- The browser windows the extension does not see (a private window, a profile without it).

Read freely; act only on the one session or player asked for: never the general volume, never the focus.
Everything runs on one MTA thread of its own (aura-sonido)."""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import POINTER, byref, c_float, c_int, c_uint, c_void_p
from ctypes import wintypes as wt

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

import system_tools_windows as st

_SON = st._ComThread("aura-sonido", mta=True)
OYE = 0.0005  # a session meter above this is sound, not silence (its peak is 0.0 exactly when nothing plays)


# ------------------------------------------------------------------ Core Audio: every app's sessions
class IMMDeviceCollection(IUnknown):
    _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_uint), "n")),
        COMMETHOD([], HRESULT, "Item", (["in"], c_uint, "i"), (["out"], POINTER(POINTER(st.IMMDevice)), "dev")),
    ]


class _Enumerador(IUnknown):  # IMMDeviceEnumerator, with the collection typed (system_tools leaves it a pointer)
    _iid_ = st.IMMDeviceEnumerator._iid_
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "flow"), (["in"], wt.DWORD, "mask"),
                  (["out"], POINTER(POINTER(IMMDeviceCollection)), "devices")),
    ]


class ISimpleAudioVolume(IUnknown):
    _iid_ = GUID("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "SetMasterVolume", (["in"], c_float, "level"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetMasterVolume", (["out"], POINTER(c_float), "level")),
        COMMETHOD([], HRESULT, "SetMute", (["in"], wt.BOOL, "mute"), (["in"], POINTER(GUID), "ctx")),
        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(wt.BOOL), "mute")),
    ]


_shlwapi = ctypes.WinDLL("shlwapi")
_shlwapi.SHLoadIndirectString.argtypes = [wt.LPCWSTR, wt.LPWSTR, c_uint, c_void_p]
_shlwapi.SHLoadIndirectString.restype = ctypes.HRESULT


def _cadena_com(addr) -> str:
    """A string Core Audio gave (CoTaskMem): read and freed."""
    if not addr:
        return ""
    try:
        return ctypes.wstring_at(addr)
    finally:
        st.ole32.CoTaskMemFree(addr)


def _nombre_visible(s: str) -> str:
    if not s.startswith("@"):
        return s
    buf = ctypes.create_unicode_buffer(260)
    try:
        _shlwapi.SHLoadIndirectString(s, buf, 260, None)
        return buf.value
    except OSError:
        return ""


def _cada(visita) -> None:
    """aura-sonido thread: visita(ctl2, sid, pid, state) for every live session of every active output device."""
    en = comtypes.CoCreateInstance(st.CLSID_MMDeviceEnumerator, _Enumerador, comtypes.CLSCTX_INPROC_SERVER)
    col = en.EnumAudioEndpoints(0, 1)  # eRender, DEVICE_STATE_ACTIVE
    for d in range(col.GetCount()):
        try:
            dev = col.Item(d)
            mgr = dev.Activate(byref(st.IAudioSessionManager2._iid_), st.CLSCTX_ALL, None).QueryInterface(
                st.IAudioSessionManager2)
            ses = mgr.GetSessionEnumerator()
            n = ses.GetCount()
        except comtypes.COMError:
            continue
        for k in range(n):
            try:
                ctl = ses.GetSession(k).QueryInterface(st.IAudioSessionControl2)
                state = int(ctl.GetState())
                pid = int(ctl.GetProcessId())
                sid = _cadena_com(ctl.GetSessionInstanceIdentifier())
            except (comtypes.COMError, OSError):
                continue
            if state == 2 or not pid or not sid:  # expired, or the system sounds (no process of its own)
                continue
            visita(ctl, sid, pid, state)


def _crudas() -> list[dict]:
    def run():
        out = []

        def visita(ctl, sid, pid, state):
            try:
                vol = ctl.QueryInterface(ISimpleAudioVolume)
                v, mu = float(vol.GetMasterVolume()), bool(vol.GetMute())
                peak = float(ctl.QueryInterface(st.IAudioMeterInformation).GetPeakValue())
                name = _nombre_visible(_cadena_com(ctl.GetDisplayName()))
            except (comtypes.COMError, OSError):
                return
            out.append({"id": sid, "pid": pid, "state": state, "vol": int(round(v * 100)), "mudo": mu, "peak": peak,
                        "display": name})
        _cada(visita)
        return out
    return _SON.call(run, timeout=6)


def flujos_so() -> list[dict] | None:
    """Every app stream going to the speakers: [{id, app, pid, mudo, vol, parado, nombre, exe, quieta}]; None = it cannot
    be known. parado = quieta: the session is open but sends nothing (Windows' «inactive»). Unlike a paused stream on
    Linux it says nothing more: an app keeps its session long after it last sounded."""
    try:
        rows = _crudas()
    except Exception:  # noqa: BLE001
        try:
            rows = _crudas()  # a busy PC: it answers the second time
        except Exception:  # noqa: BLE001
            return None
    res, vivos = [], _padres()
    for r in rows:
        if r["pid"] not in vivos:
            continue  # a session left behind by a process that has ended
        path, exe = st.proc_path(r["pid"]), st.proc_name(r["pid"])
        app = r["display"] or st.file_description(path) or exe or f"pid {r['pid']}"
        res.append({"id": r["id"], "app": app, "exe": exe, "pid": r["pid"], "mudo": r["mudo"], "vol": r["vol"],
                    "parado": r["state"] != 1, "nombre": "", "quieta": r["state"] != 1})
    return res


def cambiar_so(sid, op: str, val: str = "") -> bool:
    """One app stream (session): op mute | unmute | volume (val «50%», «+10%», «-10%»). The other apps are not touched."""
    v = str(val or "").strip().rstrip("%")

    def run():
        done = []

        def visita(ctl, s, pid, state):
            if s != sid:
                return
            vol = ctl.QueryInterface(ISimpleAudioVolume)
            if op == "volume":
                cur = float(vol.GetMasterVolume()) * 100
                new = cur + float(v) if v[:1] in ("+", "-") else float(v)
                vol.SetMasterVolume(max(0.0, min(1.0, new / 100)), None)
            else:
                vol.SetMute(op == "mute", None)
            done.append(True)
        _cada(visita)
        return bool(done)
    try:
        return bool(_SON.call(run, timeout=6))
    except Exception:  # noqa: BLE001
        return False


_niv: dict = {"t": -9.0, "picos": {}}
_niv_lock = threading.Lock()


def _muestrear(secs: float) -> dict:
    """aura-sonido thread: the loudest peak of every session over secs (only a level: nothing is kept)."""
    def run():
        meters = []
        _cada(lambda ctl, sid, pid, state: meters.append((sid, ctl.QueryInterface(st.IAudioMeterInformation))))
        top = {sid: 0.0 for sid, _m in meters}
        end = time.monotonic() + secs
        while True:
            for sid, m in meters:
                try:
                    top[sid] = max(top[sid], float(m.GetPeakValue()))
                except comtypes.COMError:
                    pass
            if time.monotonic() >= end:
                return top
            time.sleep(0.03)
    return _SON.call(run, timeout=secs + 5)


def pasa_sonido(sid, secs: float = 0.3) -> bool | None:
    """Is anything but silence going through that session now? (Many apps keep it open when they are quiet.) One
    measuring serves every stream asked at the same time. None = it cannot be measured."""
    with _niv_lock:
        if time.monotonic() - _niv["t"] > secs:
            try:
                _niv["picos"] = _muestrear(secs)
            except Exception:  # noqa: BLE001
                _niv["picos"] = {}
            _niv["t"] = time.monotonic()
        picos = _niv["picos"]
    return None if sid not in picos else picos[sid] > OYE


def general_mudo() -> bool:
    return bool(st.volume_get()[1])


_tabla: dict = {"t": -9.0, "padre": {}}


def _padres() -> dict[int, int]:
    """{pid: parent pid} of every process now (one snapshot serves for a second)."""
    if time.monotonic() - _tabla["t"] > 1.0:
        _tabla["padre"] = {p["pid"]: p["ppid"] for p in st.process_table()}
        _tabla["t"] = time.monotonic()
    return _tabla["padre"]


def cadena(pid: int) -> list[int]:
    """The process and its parents (a parent number Windows gave to a newer process is not its parent)."""
    padre = _padres()
    import proc_win
    out, born = [], None
    while pid and pid not in out and len(out) < 12 and pid in padre:
        t = proc_win.start_time(pid)
        if born is not None and t is not None and t > born:
            break
        out.append(pid)
        born = t if t is not None else born
        pid = padre[pid]
    return out


def suyo(f: dict) -> bool:
    """Artemis's own voice and chimes: her process, or a process of her own interpreter that she started (her voice's
    player). What she opened for him (another program) is his."""
    me = os.getpid()
    if f["pid"] == me:
        return True
    ch = cadena(f["pid"]) if f["pid"] else []
    return me in ch and st.proc_path(f["pid"]).lower() == st.proc_path(me).lower()


# ------------------------------------------------------------------ media sessions (what players say they play)
_combase = ctypes.WinDLL("combase")
_combase.WindowsCreateString.argtypes = [wt.LPCWSTR, c_uint, POINTER(c_void_p)]
_combase.WindowsCreateString.restype = ctypes.HRESULT
_combase.WindowsDeleteString.argtypes = [c_void_p]
_combase.WindowsGetStringRawBuffer.argtypes = [c_void_p, POINTER(c_uint)]
_combase.WindowsGetStringRawBuffer.restype = c_void_p
_combase.RoGetActivationFactory.argtypes = [c_void_p, POINTER(GUID), POINTER(c_void_p)]
_combase.RoGetActivationFactory.restype = ctypes.HRESULT

IID_STATICS = GUID("{2050C4EE-11A0-57DE-AED7-C97C70338245}")  # ...SessionManagerStatics
IID_ASYNC_INFO = GUID("{00000036-0000-0000-C000-000000000046}")
CLASE = "Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager"
ESTADO = {3: "Stopped", 4: "Playing", 5: "Paused"}  # Closed 0, Opened 1, Changing 2: nothing playing
# vtable slots of IGlobalSystemMediaTransportControlsSession (IInspectable takes 0-5)
METODO = {"Play": 10, "Pause": 11, "Stop": 12, "Next": 16, "Previous": 17, "PlayPause": 20}


def _vt(p: int, i: int, *argtypes):
    """Method i of the COM object at address p (raw: WinRT generic interfaces have no fixed IID to declare)."""
    vtbl = ctypes.cast(c_void_p(p), POINTER(POINTER(c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *argtypes)(vtbl[i])
    return lambda *a: fn(p, *a)


def _suelta(p) -> None:
    if p:
        ctypes.WINFUNCTYPE(c_uint, c_void_p)(ctypes.cast(c_void_p(p), POINTER(POINTER(c_void_p))).contents[2])(p)


def _obj(p: int, i: int, *args) -> int:
    out = c_void_p()
    _vt(p, i, *([type(a) for a in args] + [POINTER(c_void_p)]))(*args, byref(out))
    return out.value or 0


def _hs(s: str) -> c_void_p:
    h = c_void_p()
    _combase.WindowsCreateString(s, len(s), byref(h))
    return h


def _texto(p: int, i: int) -> str:
    h = c_void_p()
    try:
        _vt(p, i, POINTER(c_void_p))(byref(h))
    except OSError:
        return ""
    if not h.value:
        return ""
    try:
        n = c_uint()
        raw = _combase.WindowsGetStringRawBuffer(h, byref(n))
        return ctypes.wstring_at(raw, n.value) if raw else ""
    finally:
        _combase.WindowsDeleteString(h)


def _espera(op: int, secs: float, entero: bool = False):
    """An IAsyncOperation<T> to its result (polled: no callbacks on this thread). None if it did not finish."""
    info = c_void_p()
    try:
        _vt(op, 0, POINTER(GUID), POINTER(c_void_p))(byref(IID_ASYNC_INFO), byref(info))
        st_ = c_int(0)
        end = time.monotonic() + secs
        while True:
            _vt(info.value, 7, POINTER(c_int))(byref(st_))  # IAsyncInfo.Status: 0 started, 1 done, 2/3 failed
            if st_.value or time.monotonic() > end:
                break
            time.sleep(0.01)
        if st_.value != 1:
            return None
        if entero:
            b = ctypes.c_ubyte(0)
            _vt(op, 8, POINTER(ctypes.c_ubyte))(byref(b))
            return bool(b.value)
        r = c_void_p()
        _vt(op, 8, POINTER(c_void_p))(byref(r))
        return r.value or 0
    finally:
        _suelta(info.value)
        _suelta(op)


def _gestor() -> int:
    """aura-sonido thread: the media session manager (made once)."""
    if not _SON.state.get("gsmtc"):
        f = c_void_p()
        h = _hs(CLASE)
        try:
            _combase.RoGetActivationFactory(h, byref(IID_STATICS), byref(f))
        finally:
            _combase.WindowsDeleteString(h)
        try:
            _SON.state["gsmtc"] = _espera(_obj(f.value, 6), 3.0) or 0  # RequestAsync
        finally:
            _suelta(f.value)
    if not _SON.state["gsmtc"]:
        raise OSError("no hay gestor de sesiones de medios")
    return _SON.state["gsmtc"]


def _sesiones() -> list[tuple[str, int]]:
    """aura-sonido thread: [(bus, session)] (the caller releases the sessions). bus = the app's id, #n when repeated."""
    try:
        view = _obj(_gestor(), 7)  # GetSessions -> IVectorView<Session>
    except OSError:  # the manager went away with the shell (Explorer restarted): a new one
        _suelta(_SON.state.pop("gsmtc", 0))
        view = _obj(_gestor(), 7)
    out = []
    try:
        n = c_uint()
        _vt(view, 7, POINTER(c_uint))(byref(n))
        for i in range(n.value):
            s = _obj(view, 6, c_uint(i))
            if not s:
                continue
            aumid = _texto(s, 6)
            k = sum(1 for b, _s in out if b.split("#")[0] == aumid)
            out.append((aumid + (f"#{k + 1}" if k else ""), s))
    finally:
        _suelta(view)
    return out


def _datos(s: int) -> dict:
    info = _obj(s, 9)  # GetPlaybackInfo
    try:
        code = c_int(0)
        _vt(info, 7, POINTER(c_int))(byref(code))
    finally:
        _suelta(info)
    props = _espera(_obj(s, 7), 1.0)  # TryGetMediaPropertiesAsync
    title = artist = ""
    if props:
        try:
            title, artist = _texto(props, 6), _texto(props, 9)
        finally:
            _suelta(props)
    return {"status": ESTADO.get(code.value, "Stopped"), "title": title, "artist": artist}


def _crudos() -> list[dict]:
    def run():
        out = []
        for bus, s in _sesiones():
            try:
                out.append({"bus": bus, **_datos(s)})
            except OSError:
                continue
            finally:
                _suelta(s)
        return out
    return _SON.call(run, timeout=8)


def players() -> list[dict]:
    """What every media session says: [{bus, pid, identity, status, title, artist}] (like MPRIS on Linux)."""
    try:
        rows = _crudos()
    except Exception:  # noqa: BLE001
        return []
    if not rows:
        return rows
    ids = _apps_de_ventana()
    tabla = st.process_table()
    try:
        activas = [x["pid"] for x in _crudas() if x["state"] == 1]
    except Exception:  # noqa: BLE001
        activas = []
    for r in rows:
        aumid = r["bus"].split("#")[0]
        pid = _pid_de(aumid, ids, tabla, activas if r["status"] == "Playing" else [])
        r["pid"] = pid
        r["identity"] = (st.file_description(st.proc_path(pid)) or st.proc_name(pid)) if pid else _nombre_aumid(aumid)
    return rows


def _nombre_aumid(aumid: str) -> str:
    """An app id without a process here: its readable part (Spotify.exe -> Spotify, Pkg_x!App -> App)."""
    s = aumid.rsplit("!", 1)[-1].rsplit("\\", 1)[-1]
    return s[:-4] if s.lower().endswith(".exe") else s


def _pid_de(aumid: str, ids: dict, tabla: list[dict], activas: list[int]) -> int:
    """The process behind an app id: a window that carries that id (browsers, packaged apps), or the program whose
    file is that name (classic apps say their .exe, others their name without it): the top one of its family (the
    browser, not its helpers). Two of the same program (two browsers, two profiles): the one whose sound session is
    playing, when the player says it plays."""
    low = aumid.lower()
    cands = [p for p, a in ids.items() if a.lower() == low]
    base = low.rsplit("\\", 1)[-1]
    exe = {p["pid"]: p["exe"].lower() for p in tabla}
    for b in (base, base + ".exe"):
        cands += [p["pid"] for p in tabla if p["exe"].lower() == b and exe.get(p["ppid"]) != b and p["pid"] not in cands]
    if len(cands) > 1 and activas:
        suenan = {q for a in activas for q in cadena(a)}
        cands = [p for p in cands if p in suenan] or cands
    return cands[0] if cands else 0


_PKEY_AUMID = (GUID("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"), 5)


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wt.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", wt.USHORT), ("r1", wt.USHORT), ("r2", wt.USHORT), ("r3", wt.USHORT), ("p", c_void_p),
                ("p2", c_void_p)]


_IID_PROPSTORE = GUID("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
_shell32 = ctypes.WinDLL("shell32")
_shell32.SHGetPropertyStoreForWindow.argtypes = [wt.HWND, POINTER(GUID), POINTER(c_void_p)]
_shell32.SHGetPropertyStoreForWindow.restype = ctypes.HRESULT
_ole = ctypes.WinDLL("ole32")
_ole.PropVariantClear.argtypes = [POINTER(_PROPVARIANT)]


def _aumid_ventana(hwnd: int) -> str:
    """aura-sonido thread: the app id a window carries (System.AppUserModel.ID), '' if none."""
    ps = c_void_p()
    try:
        _shell32.SHGetPropertyStoreForWindow(hwnd, byref(_IID_PROPSTORE), byref(ps))
    except OSError:
        return ""
    try:
        key = _PROPERTYKEY(_PKEY_AUMID[0], _PKEY_AUMID[1])
        pv = _PROPVARIANT()
        try:
            _vt(ps.value, 5, POINTER(_PROPERTYKEY), POINTER(_PROPVARIANT))(byref(key), byref(pv))  # IPropertyStore.GetValue
        except OSError:
            return ""
        try:
            return ctypes.wstring_at(pv.p) if pv.vt == 31 and pv.p else ""  # VT_LPWSTR
        finally:
            _ole.PropVariantClear(byref(pv))
    finally:
        _suelta(ps.value)


def _apps_de_ventana() -> dict[int, str]:
    """{pid: app id} of the windows a taskbar shows (what groups them there)."""
    ws = st.windows()

    def run():
        out = {}
        for w in ws:
            a = _aumid_ventana(w.get_xid()) or st.proc_aumid(w.get_pid())
            if a:
                out.setdefault(w.get_pid(), a)
        return out
    try:
        return _SON.call(run, timeout=5) or {}
    except Exception:  # noqa: BLE001
        return {}


def _una(bus: str, fn):
    def run():
        ss = _sesiones()
        try:
            s = next((s for b, s in ss if b == bus), 0)
            return fn(s) if s else None
        finally:
            for _b, s in ss:
                _suelta(s)
    try:
        return _SON.call(run, timeout=6)
    except Exception:  # noqa: BLE001
        return None


def player_status(bus: str) -> str:
    r = _una(bus, lambda s: _datos(s)["status"])
    return r or ""


def player_call(bus: str, method: str, args=None) -> bool:
    """One session's own control (Play, Pause, PlayPause, Next, Previous, Stop): only that app, no keys, no focus."""
    i = METODO.get(method)
    if i is None:
        return False
    return bool(_una(bus, lambda s: _espera(_obj(s, i), 2.0, entero=True)))


# ------------------------------------------------------------------ browser windows
def ventanas() -> list[dict]:
    """Every browser window, front first: {xid, pid, kind, title, front, priv} (priv None: not known here)."""
    act = st._screen().get_active_window()
    ax = act.get_xid() if act is not None else 0
    out = [{"xid": w.get_xid(), "pid": w.get_pid(), "kind": st.proc_name(w.get_pid()).lower(), "title": w.get_name() or "",
            "front": w.get_xid() == ax, "priv": None} for w in st.windows() if st.is_browser_proc(w.get_pid())]
    out.sort(key=lambda w: not w["front"])
    return out


def ocultas(ws: list[dict], pest: list[dict]) -> list[dict]:
    """Of one browser's windows, those the extension does not tell (each window shows its active tab's title)."""
    vistas = {t.get("w") for t in pest}
    if len(ws) <= len(vistas):
        return []
    import sonido
    tit = [t.get("title") or "" for t in pest if t.get("active")]
    return [w for w in ws if not any(sonido._parecido(st.strip_browser(w["title"]), x) for x in tit)]
