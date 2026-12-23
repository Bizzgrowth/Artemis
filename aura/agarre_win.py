"""Why the keyboard «does not work» on Windows: a modifier stayed down, or a menu kept the keys (agarre.py's API).

Windows has no keyboard grab like X: no program can take every key from the others (a low-level hook can eat keys,
but nobody can ask who has one). What does happen: a Ctrl, Shift, Alt or Windows key that a program pressed and
never released (every key then becomes a shortcut), and a menu left open in the window in front (its own menu loop
takes the keys until it closes). Both are seen without touching anything; only soltar() changes something.
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes as wt

_u = ctypes.WinDLL("user32", use_last_error=True)

# left/right virtual keys: GetAsyncKeyState tells them apart, the generic ones (0x10-0x12) are their sum
_MODS = ((0xA2, "Ctrl"), (0xA3, "Ctrl"), (0xA0, "Mayús"), (0xA1, "Mayús"), (0xA4, "Alt"), (0xA5, "AltGr"),
         (0x5B, "Windows"), (0x5C, "Windows"))
GUI_INMENUMODE, GUI_POPUPMENUMODE, GUI_SYSTEMMENUMODE = 0x4, 0x10, 0x8
AURA_TAG = 0x41555241


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hwndActive", wt.HWND), ("hwndFocus", wt.HWND),
                ("hwndCapture", wt.HWND), ("hwndMenuOwner", wt.HWND), ("hwndMoveSize", wt.HWND),
                ("hwndCaret", wt.HWND), ("rcCaret", wt.RECT)]


_u.GetAsyncKeyState.argtypes = [ctypes.c_int]
_u.GetAsyncKeyState.restype = ctypes.c_short
_u.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(_GUITHREADINFO)]
_u.GetForegroundWindow.restype = wt.HWND
_u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
_u.GetWindowThreadProcessId.restype = wt.DWORD


def _pulsadas() -> list[str]:
    out: list[str] = []
    for vk, name in _MODS:
        if _u.GetAsyncKeyState(vk) & 0x8000 and name not in out:
            out.append(name)
    return out


def _menu() -> tuple[int, int]:
    """(thread, pid) of the window in front when its thread is inside a menu, else (0, 0)."""
    fg = _u.GetForegroundWindow()
    if not fg:
        return 0, 0
    pid = wt.DWORD()
    tid = _u.GetWindowThreadProcessId(fg, ctypes.byref(pid))
    gi = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    if not tid or not _u.GetGUIThreadInfo(tid, ctypes.byref(gi)):
        return 0, 0
    return (tid, pid.value) if gi.flags & (GUI_INMENUMODE | GUI_POPUPMENUMODE | GUI_SYSTEMMENUMODE) else (0, 0)


def mirar() -> dict:
    """{"tomado": a menu of the window in front keeps the keys, "pulsadas": modifiers that are down}. Microseconds."""
    return {"tomado": bool(_menu()[0]), "pulsadas": _pulsadas()}


def quien() -> dict | None:
    """{"pid", "orden", "nombre"} of the program whose open menu keeps the keys, or None."""
    _tid, pid = _menu()
    if not pid:
        return None
    try:
        import system_tools as st  # noqa: PLC0415
        nombre = st.proc_name(pid) or "?"
        orden = st.proc_path(pid) or nombre
    except Exception:  # noqa: BLE001
        nombre = orden = "?"
    return {"pid": pid, "orden": orden, "nombre": nombre}


def _teclas(vks: list[int], arriba: bool = True) -> None:
    import system_tools as st  # noqa: PLC0415
    ins = []
    for vk in vks:
        i = st.INPUT(type=st.INPUT_KEYBOARD)
        i.ki.wVk = vk
        i.ki.dwFlags = (st.KEYEVENTF_KEYUP if arriba else 0) | (st.KEYEVENTF_EXTENDEDKEY if vk in (0xA3, 0xA5, 0x5B, 0x5C) else 0)
        i.ki.dwExtraInfo = AURA_TAG
        ins.append(i)
    st._send(ins)


def soltar() -> tuple[bool, str]:
    """Give the keyboard back. -> (it works now, what happened in one sentence, "" if nothing was wrong)."""
    e = mirar()
    dicho = []
    if e["pulsadas"]:
        time.sleep(0.4)  # he may be pressing it right now
        fijas = [k for k in _pulsadas() if k in e["pulsadas"]]
        if fijas:
            _teclas([vk for vk, name in _MODS if name in fijas])
            time.sleep(0.05)
            quedan = [k for k in _pulsadas() if k in fijas]
            dicho.append(f"la tecla {' y '.join(fijas)} se había quedado pulsada; la solté" if not quedan else
                         f"la tecla {' y '.join(quedan)} sigue pulsada aunque la solté: quizá la tienes apretada")
    if not e["tomado"]:
        return not any("sigue" in d for d in dicho), "; ".join(dicho)
    q = quien()
    quien_es = f"«{q['nombre']}» (pid {q['pid']})" if q else "la ventana de delante"
    for _ in range(2):  # a forgotten menu closes with Escape
        import system_tools as st  # noqa: PLC0415
        st.key_combo("Escape")
        time.sleep(0.15)
        if not mirar()["tomado"]:
            dicho.append(f"un menú de {quien_es} se había quedado abierto y se llevaba las teclas; lo cerré")
            return True, "; ".join(dicho)
    dicho.append(f"un menú de {quien_es} sigue abierto y se lleva las teclas: ciérralo con un clic fuera de él")
    return False, "; ".join(dicho)


def asegurar(pid: int | None = None) -> str:
    """Before typing in a window of `pid`: if a menu of another program keeps the keys, close it. What happened."""
    if not mirar()["tomado"]:
        return ""
    q = quien()
    if q and q["pid"] == pid:  # its own open menu: the keys are for it
        return ""
    return soltar()[1]


def frase() -> str:
    """For her diagnosis: the state of the keyboard, without touching anything."""
    e = mirar()
    if e["tomado"]:
        q = quien()
        return ("TECLADO: un menú de " + (f"«{q['nombre']}» (pid {q['pid']})" if q else "la ventana de delante")
                + " está abierto y se lleva las teclas. Ciérralo con teclas(soltar).")
    if e["pulsadas"]:
        return f"TECLADO: {' y '.join(e['pulsadas'])} pulsada ahora; si nadie la pulsa, suéltala con teclas(soltar)."
    return ("TECLADO: libre, ninguna tecla está atascada y ningún menú se lleva las teclas (en Windows ningún "
            "programa puede quedarse con todo el teclado como en Linux).")
