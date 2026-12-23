"""Why the keyboard «does not work»: another program holds it, or a modifier stayed down.

With the keyboard held (a menu, a half-closed dialog, a hung program) every key of the user AND of Artemis goes to that
program: nothing is typed, no shortcut works, and the device, its permissions and its settings all look fine
(five minutes of diagnosis blamed /dev/input and the group «input»). The X server knows who holds it.
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import time
from pathlib import Path

# These hold it on purpose, for safety or because it is their job: they are named, never made to let go.
RESPETAR = re.compile(r"(?i)screensaver|screenlock|i3lock|slock|xsecurelock|light-?locker|gcr-prompter|polkit|pinentry|askpass|"
                      r"ssh-askpass|virt-manager|virt-viewer|remote-viewer|qemu|virtualbox|vmware|vncviewer|remmina|rdesktop|xfreerdp|"
                      r"wine|steam|java|gamescope")
_NOMBRES = {"Super_L": "Windows", "Super_R": "Windows", "Control_L": "Ctrl", "Control_R": "Ctrl", "Shift_L": "Mayús",
            "Shift_R": "Mayús", "Alt_L": "Alt", "Alt_R": "Alt", "ISO_Level3_Shift": "AltGr", "Meta_L": "Meta"}
_lib = None


def _x():
    global _lib
    if _lib is None:
        x = ctypes.CDLL("libX11.so.6")
        x.XOpenDisplay.restype = x.XkbKeycodeToKeysym.restype = x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.argtypes = x.XCloseDisplay.argtypes = [ctypes.c_ulong]
        x.XGrabKeyboard.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        x.XUngrabKeyboard.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
        x.XSync.argtypes = [ctypes.c_ulong, ctypes.c_int]
        x.XQueryKeymap.argtypes = [ctypes.c_ulong, ctypes.c_char_p]
        x.XkbKeycodeToKeysym.argtypes = [ctypes.c_ulong, ctypes.c_uint, ctypes.c_int, ctypes.c_int]
        x.XKeysymToString.argtypes, x.XKeysymToString.restype = [ctypes.c_ulong], ctypes.c_char_p
        _lib = x
    return _lib


def mirar() -> dict:
    """{"tomado": another program holds the keyboard, "pulsadas": modifiers that are down}. ~1 ms, its own connection."""
    out = {"tomado": False, "pulsadas": []}
    try:
        x = _x()
        d = x.XOpenDisplay(None)
    except (OSError, AttributeError):
        return out
    if not d:
        return out
    try:
        r = x.XGrabKeyboard(d, x.XDefaultRootWindow(d), 1, 1, 1, 0)  # async, and given back at once
        if r == 0:
            x.XUngrabKeyboard(d, 0)
        x.XSync(d, 0)
        out["tomado"] = r == 1  # AlreadyGrabbed
        km = ctypes.create_string_buffer(32)
        x.XQueryKeymap(d, km)
        for code in range(8, 256):
            if km.raw[code // 8] >> (code % 8) & 1:
                n = (x.XKeysymToString(x.XkbKeycodeToKeysym(d, code, 0, 0)) or b"").decode()
                if n in _NOMBRES and _NOMBRES[n] not in out["pulsadas"]:
                    out["pulsadas"].append(_NOMBRES[n])
    finally:
        x.XCloseDisplay(d)
    return out


def _xdo(*a: str) -> None:
    try:
        subprocess.run(["xdotool", *a], timeout=4, capture_output=True)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _registro() -> Path | None:
    if os.environ.get("AURA_XORG_LOG"):
        return Path(os.environ["AURA_XORG_LOG"])
    n = (os.environ.get("DISPLAY") or ":0").rsplit(":", 1)[-1].split(".")[0]
    fs = [f for f in (Path(f"/var/log/Xorg.{n}.log"), Path.home() / f".local/share/xorg/Xorg.{n}.log") if f.exists()]
    return max(fs, key=lambda f: f.stat().st_mtime) if fs else None


def quien() -> dict | None:
    """{"pid", "orden", "nombre"} of who holds the keyboard, told by the X server itself (it writes it in its log)."""
    f = _registro()
    if f is None:
        return None
    try:
        pos = f.stat().st_size
        _xdo("key", "XF86LogGrabInfo")
        for _ in range(20):
            time.sleep(0.05)
            with open(f, "rb") as fh:
                fh.seek(pos)
                txt = fh.read().decode(errors="replace")
            if "End list of active device grabs" in txt:
                break
    except OSError:
        return None
    m = re.search(r"Active grab [^\n]*Virtual core keyboard[^\n]*\n[^\n]*client pid (\d+) ([^\n]*)", txt)
    if not m:
        return None
    orden = m.group(2).strip()
    try:
        nombre = Path(f"/proc/{m.group(1)}/comm").read_text().strip()
    except OSError:
        nombre = os.path.basename(orden.split()[0]) if orden else "?"
    return {"pid": int(m.group(1)), "orden": orden, "nombre": nombre}


def _quitar() -> None:
    """X takes the keyboard back from whoever holds it (the program goes on). Its key for that only works with one
    option of the keyboard map, set for a moment and put back as it was."""
    def mapa(*a: str) -> str:
        try:
            return subprocess.run(["setxkbmap", *a], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""
    m = re.search(r"(?m)^options:\s*(\S+)", mapa("-query"))
    mapa("-option", "grab:break_actions")
    try:
        _xdo("key", "XF86Ungrab")
    finally:
        mapa("-option", "", *(["-option", m.group(1)] if m else []))


def soltar() -> tuple[bool, str]:
    """Give the keyboard back to everybody. -> (it works now, what happened in one sentence, "" if nothing was wrong)."""
    e = mirar()
    dicho = []
    if e["pulsadas"]:
        time.sleep(0.4)  # he may be pressing it right now
        fijas = [k for k in mirar()["pulsadas"] if k in e["pulsadas"]]
        if fijas:
            _xdo("keyup", "ctrl", "shift", "alt", "super", "ISO_Level3_Shift")
            dicho.append(f"la tecla {' y '.join(fijas)} se había quedado pulsada; la solté")
    if not e["tomado"]:
        return True, "; ".join(dicho)
    q = quien()
    quien_es = f"«{q['nombre']}» (pid {q['pid']})" if q else "otro programa"
    if q and RESPETAR.search(q["orden"] + " " + q["nombre"]):
        dicho.append(f"el teclado lo tiene {quien_es} a propósito: ciérralo o contéstale y vuelve a funcionar")
        return False, "; ".join(dicho)
    for paso in ("Escape", "Escape", _quitar):  # a forgotten menu closes with Escape; else X takes it back
        if callable(paso):
            if q is None:
                break  # nobody knows who it is: it could be the lock screen
            paso()
        else:
            _xdo("key", paso)
        time.sleep(0.15)
        if not mirar()["tomado"]:
            dicho.append(f"{quien_es} se había quedado con el teclado y no dejaba escribir en ningún sitio; ya está libre")
            return True, "; ".join(dicho)
    dicho.append(f"{quien_es} tiene cogido el teclado y no lo suelta"
                 + (f": hay que cerrarlo (kill {q['pid']})" if q else ""))
    return False, "; ".join(dicho)


def asegurar(pid: int | None = None) -> str:
    """Before typing in a window of `pid`: if another program holds the keyboard, take it back. What happened, or ""."""
    if not mirar()["tomado"]:
        return ""
    q = quien()
    if q and q["pid"] == pid:  # its own open menu: the keys are for it
        return ""
    return soltar()[1]


def frase() -> str:
    """For her diagnosis: the state of the keyboard, without touching anything but the X server's own log."""
    e = mirar()
    if e["tomado"]:
        q = quien()
        return ("TECLADO: lo tiene cogido " + (f"«{q['nombre']}» (pid {q['pid']}: {q['orden'][:80]})" if q else "otro programa")
                + "; por eso no escribe nadie. Suéltalo con teclas(soltar).")
    if e["pulsadas"]:
        return f"TECLADO: {' y '.join(e['pulsadas'])} pulsada ahora; si nadie la pulsa, suéltala con teclas(soltar)."
    return "TECLADO: libre, ningún programa lo tiene cogido y ninguna tecla está atascada."


if os.name == "nt":  # Windows has no keyboard grab: a stuck modifier, a menu that kept the keys (agarre_win.py)
    from agarre_win import asegurar, frase, mirar, quien, soltar  # noqa: E402,F811
