"""Small things the app asks of the operating system, one function each, for Linux and Windows (macOS later):
open a file with its app, play a recorded utterance, restart Artemis, which players are sounding.

Everything here is cheap and never raises: a failure returns False / an empty result.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"


def abrir(path: str) -> bool:
    """Open a file or folder with the user's default app."""
    try:
        if WINDOWS:
            os.startfile(path)  # noqa: S606  (ShellExecute "open")
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def reproducir_wav(path: str, device: str = "") -> bool:
    """Play a .wav once, in the background (Settings > MICRÓFONO: «repetir mi última frase»)."""
    try:
        if WINDOWS:
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        else:
            args = ["paplay", path] + ([f"--device={device}"] if device else [])
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, RuntimeError):
        return False


def reiniciar() -> bool:
    """Restart Artemis the way the launcher does (checks the code compiles first; keeps the last logs).
    AURA_NO_REINICIO=1 (tests): nothing is launched, the real Artemis is never restarted from a test."""
    if os.environ.get("AURA_NO_REINICIO"):
        return True
    try:
        if WINDOWS:
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([sys.executable, str(HERE / "arrancar.py"), "reiniciar"], creationflags=flags,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["bash", str(HERE / "restart_aura.sh")], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def sonando() -> tuple:
    """The players that are sounding now (names), for the ear's «is it a video talking?» check. Linux: MPRIS
    (D-Bus, read-only). Windows: the audio sessions with signal (Core Audio), through system_tools."""
    if WINDOWS or sys.platform == "darwin":
        try:
            import system_tools as st
            fn = getattr(st, "sonando", None)
            return tuple(fn()) if fn else ()
        except Exception:  # noqa: BLE001
            return ()
    try:
        from gi.repository import Gio, GLib
    except ImportError:
        return ()
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        names = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                              None, None, Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
    except Exception:  # noqa: BLE001
        return ()
    out = []
    for name in names:
        if not name.startswith("org.mpris.MediaPlayer2."):
            continue
        try:
            st_ = bus.call_sync(name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "Get",
                                GLib.Variant("(ss)", ("org.mpris.MediaPlayer2.Player", "PlaybackStatus")), None,
                                Gio.DBusCallFlags.NONE, 800, None).unpack()[0]
        except GLib.Error:
            continue
        if st_ == "Playing":
            out.append(name.split(".")[3])
    return tuple(out)


# ------------------------------------------------------------------ start with the session (Ajustes)
def _autostart_path() -> Path:
    if WINDOWS:
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Artemis.lnk"
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return cfg / "autostart" / "aura.desktop"


def _autostart_viejo() -> Path | None:
    """The Startup shortcut of when she was called Aura (until 2.4): it still counts, and leaves when it is set."""
    return _autostart_path().with_name("Aura.lnk") if WINDOWS else None


def arranque_con_sesion() -> bool:
    """Does Artemis start when the user logs in?"""
    viejo = _autostart_viejo()
    return _autostart_path().exists() or bool(viejo and viejo.exists())


def fijar_arranque_con_sesion(on: bool) -> bool:
    """Start Artemis at login (or not): a shortcut in the Startup folder on Windows, an XDG autostart entry on Linux.
    Returns the state it ended in."""
    p, viejo = _autostart_path(), _autostart_viejo()
    if viejo is not None:
        try:
            viejo.unlink()
        except OSError:
            pass
    if not on:
        try:
            p.unlink()
        except OSError:
            pass
        return p.exists()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if WINDOWS:
            import rutas
            crear_acceso(p, rutas.VENV / "Scripts" / "pythonw.exe", f'"{HERE / "arrancar.py"}"', rutas.ROOT,
                         HERE / "aura.ico")
        else:
            p.write_text("[Desktop Entry]\nType=Application\nName=Artemis\nComment=Asistente de voz\n"
                         f'Exec="{HERE / "restart_aura.sh"}"\nIcon=aura\nTerminal=false\n'
                         "X-GNOME-Autostart-enabled=true\n", encoding="utf-8")
    except Exception:  # noqa: BLE001  (OSError, COM errors)
        pass
    return p.exists()


def crear_acceso(lnk: Path, target: Path, args: str, cwd: Path, icon: Path) -> None:
    """A Windows shortcut (.lnk) through the shell's own COM object (WScript.Shell)."""
    import comtypes.client
    sh = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    s = sh.CreateShortcut(str(lnk))
    s.TargetPath, s.Arguments, s.WorkingDirectory = str(target), args, str(cwd)
    s.IconLocation, s.Description = str(icon), "Artemis"
    s.Save()
