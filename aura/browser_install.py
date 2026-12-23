#!/usr/bin/python3
"""Register the Artemis native-messaging host for every browser installed for this user (idempotent).

    python3 browser_install.py                 # detect and write for the browsers found
    python3 browser_install.py --list          # what it would do, writes nothing
    python3 browser_install.py --dir DIR       # tests: write only DIR/com.aura.browser.json (Chromium style)
    python3 browser_install.py --home HOME     # tests: act as if HOME were the home folder (and its .config)
    python3 browser_install.py --remove        # delete the manifests
Chromium family (Chrome, Chromium, Brave, Edge, Vivaldi, Opera): allowed_origins = the extension ID computed from the
fixed "key" in browser_ext/manifest.json, file in <config>/NativeMessagingHosts/.
Firefox / LibreWolf: allowed_extensions = the gecko id, file in ~/.mozilla/native-messaging-hosts/ (LibreWolf:
~/.librewolf/native-messaging-hosts/). Only these small manifests are written: profiles are never touched.

Windows: the manifests and a launcher (aura_browser_host.bat: the venv's python + browser_host.py; Chrome wants an
executable path there) go to %LOCALAPPDATA%\\Aura\\browser, and each browser finds the manifest through the default
value of HKCU\\<its key>\\NativeMessagingHosts\\com.aura.browser (winreg; nothing under HKLM, no admin rights).
    python browser_install.py --reg-root Software\\AuraTest\\x --home DIR   # tests: keys under that HKCU key, files in DIR
--list shows each key and where it points; --remove deletes the keys, the manifests and the launcher.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "com.aura.browser"
GECKO_ID = "aura-bridge@bizzgrowth"
# IDs the Chrome Web Store and Edge Add-ons give the published extension (they refuse the fixed "key", so theirs differ
# from the unpacked one): listed here, a copy installed from a store reaches the host too. Fill in after publishing
# (docs/tiendas/README.md) and re-run this script; the Chrome Web Store one may also live in browser_ext/ids.json
# (store_id). Firefox keeps GECKO_ID everywhere.
STORE_IDS: tuple[str, ...] = ()
# browser -> (config dir under $XDG_CONFIG_HOME, executables). Verified on Brave 156: the user-level host dir follows
# XDG_CONFIG_HOME, NOT --user-data-dir.
CHROMIUM = {
    "Brave": ("BraveSoftware/Brave-Browser", ("brave-browser", "brave")),
    "Chrome": ("google-chrome", ("google-chrome", "google-chrome-stable")),
    "Chromium": ("chromium", ("chromium", "chromium-browser")),
    "Edge": ("microsoft-edge", ("microsoft-edge", "microsoft-edge-stable")),
    "Vivaldi": ("vivaldi", ("vivaldi", "vivaldi-stable")),
    "Opera": ("opera", ("opera",)),
}
# browser -> (host dir relative to home, executables, profile dir that proves it was used)
GECKO = {
    "Firefox": (".mozilla/native-messaging-hosts", ("firefox", "firefox-esr"), ".mozilla"),
    "LibreWolf": (".librewolf/native-messaging-hosts", ("librewolf",), ".librewolf"),
}
BROWSERS = {k: v[0] for k, v in CHROMIUM.items()}  # kept for callers that read it
WINDOWS = sys.platform == "win32"
# Windows: browser -> (kind, HKCU keys whose NativeMessagingHosts it reads, (env var, user data folder) proving it is
# installed, executable for App Paths). Opera reads Chrome's key; Vivaldi and LibreWolf get their own key and the
# one of the browser they are built on.
WIN = {
    "Chrome": ("chromium", (r"Software\Google\Chrome",), ("LOCALAPPDATA", r"Google\Chrome\User Data"), "chrome.exe"),
    "Edge": ("chromium", (r"Software\Microsoft\Edge",), ("LOCALAPPDATA", r"Microsoft\Edge\User Data"), "msedge.exe"),
    "Brave": ("chromium", (r"Software\BraveSoftware\Brave-Browser",),
              ("LOCALAPPDATA", r"BraveSoftware\Brave-Browser\User Data"), "brave.exe"),
    "Chromium": ("chromium", (r"Software\Chromium",), ("LOCALAPPDATA", r"Chromium\User Data"), "chromium.exe"),
    "Vivaldi": ("chromium", (r"Software\Vivaldi", r"Software\Google\Chrome"), ("LOCALAPPDATA", r"Vivaldi\User Data"),
                "vivaldi.exe"),
    "Opera": ("chromium", (r"Software\Google\Chrome",), ("APPDATA", r"Opera Software\Opera Stable"), "opera.exe"),
    "Firefox": ("firefox", (r"Software\Mozilla",), ("APPDATA", r"Mozilla\Firefox"), "firefox.exe"),
    "LibreWolf": ("firefox", (r"Software\LibreWolf", r"Software\Mozilla"), ("APPDATA", "librewolf"), "librewolf.exe"),
}
LAUNCHER = "aura_browser_host.bat"


def extension_id(manifest: Path | None = None) -> str:
    key = json.loads((manifest or HERE / "browser_ext" / "manifest.json").read_text())["key"]
    h = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in h)


def store_id() -> str:
    """The ID the Chrome Web Store gave the published extension (browser_ext/ids.json), or ""."""
    try:
        i = json.loads((HERE / "browser_ext" / "ids.json").read_text(encoding="utf-8")).get("chrome_web_store") or ""
    except (OSError, ValueError):
        return ""
    return i if re.fullmatch(r"[a-p]{32}", i) else ""


def extension_ids() -> list[str]:
    """Every ID the host accepts: the developer build (manifest key) and the store ones, once they exist."""
    return list(dict.fromkeys(x for x in (extension_id(), *STORE_IDS, store_id()) if x))


def host_manifest(kind: str = "chromium", path: str | None = None) -> dict:
    m = {"name": NAME, "description": "Artemis browser bridge", "path": path or str(HERE / "browser_host.py"),
         "type": "stdio"}
    if kind == "firefox":
        m["allowed_extensions"] = [GECKO_ID]
    else:
        m["allowed_origins"] = [f"chrome-extension://{i}/" for i in extension_ids()]
    return m


def _write(p: Path, manifest: dict) -> str:
    """-> 'nuevo' | 'actualizado' | 'sin cambios'."""
    text = json.dumps(manifest, indent=2) + "\n"
    old = p.read_text() if p.exists() else None
    if old == text:
        return "sin cambios"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text)
    os.replace(tmp, p)
    return "nuevo" if old is None else "actualizado"


def install(dirs: list[Path], kind: str = "chromium") -> list[Path]:
    wrote = []
    for d in dirs:
        _write(Path(d) / f"{NAME}.json", host_manifest(kind))
        wrote.append(Path(d) / f"{NAME}.json")
    return wrote


def detect(home: Path | None = None, cfg: Path | None = None) -> list[tuple[str, str, Path]]:
    """-> [(browser, kind, NativeMessagingHosts dir)] for the browsers present (executable on PATH or config dir)."""
    home = home or Path.home()
    cfg = cfg or Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    out = []
    for name, (sub, exes) in CHROMIUM.items():
        if (cfg / sub).exists() or any(shutil.which(e) for e in exes):
            out.append((name, "chromium", cfg / sub / "NativeMessagingHosts"))
    for name, (sub, exes, prof) in GECKO.items():
        if (home / prof).exists() or any(shutil.which(e) for e in exes):
            out.append((name, "firefox", home / sub))
    return out


def real_dirs() -> list[Path]:  # kept for callers
    return [d for _, k, d in detect() if k == "chromium"]


# ------------------------------------------------------------------ Windows (manifest files + HKCU registry keys)

def _bat_path(p: str) -> str:
    """A path a .bat can hold: cmd.exe reads batch files in the OEM code page and expands %."""
    try:
        p.encode("oem")
    except UnicodeEncodeError:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(p, buf, 1024):
            p = buf.value
    return p.replace("%", "%%")


def win_launcher(folder: Path, python: str | None = None) -> Path:
    """The .bat the manifests point at: the venv's python (else this one) running browser_host.py, every argument
    the browser passes (origin, parent window) handed on. -E -s: no PYTHON* variables, no user site."""
    sys.path.insert(0, str(HERE))
    import rutas
    py = python or (str(rutas.VENV_PY) if rutas.VENV_PY.exists() else sys.executable)
    text = f'@echo off\r\n"{_bat_path(py)}" -E -s "{_bat_path(str(HERE / "browser_host.py"))}" %*\r\n'
    p = Path(folder) / LAUNCHER
    old = p.read_bytes() if p.exists() else None
    data = text.encode("oem", errors="replace")
    if old != data:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)
    return p


def win_data(home: Path | None = None) -> Path:
    if home:
        return home / "AppData" / "Local" / "Aura" / "browser"
    sys.path.insert(0, str(HERE))
    import rutas
    return rutas.data("browser")


def _app_path(exe: str) -> bool:
    """Is the browser registered in App Paths (HKCU or HKLM; read only)?"""
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            winreg.CloseKey(winreg.OpenKey(root, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}"))
            return True
        except OSError:
            continue
    return False


def win_detect(home: Path | None = None) -> list[tuple[str, str, tuple[str, ...]]]:
    """-> [(browser, kind, HKCU keys)] for the browsers installed for this user (user data folder, or App Paths when
    not pretending another home). Read only: profiles are not opened."""
    env = {"LOCALAPPDATA": home / "AppData" / "Local", "APPDATA": home / "AppData" / "Roaming"} if home else {
        "LOCALAPPDATA": Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"),
        "APPDATA": Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")}
    out = []
    for name, (kind, keys, (var, sub), exe) in WIN.items():
        if (env[var] / sub).exists() or (not home and _app_path(exe)):
            out.append((name, kind, keys))
    return out


def _reg_key(root: str, key: str) -> str:
    return "\\".join(x for x in (root.strip("\\"), key, "NativeMessagingHosts", NAME) if x)


def win_register(key_path: str, manifest: Path) -> str:
    """HKCU\\key_path (default value) = manifest. -> 'nuevo' | 'actualizado' | 'sin cambios'."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
            old = winreg.QueryValueEx(k, "")[0]
    except OSError:
        old = None
    if old == str(manifest):
        return "sin cambios"
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_WRITE) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(manifest))
    return "nuevo" if old is None else "actualizado"


def win_unregister(key_path: str) -> bool:
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
        return True
    except OSError:
        return False


def win_value(key_path: str) -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as k:
            return winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None


def main_windows(a) -> int:
    home = Path(a.home).expanduser() if a.home else None
    if a.dir:  # tests: the Chromium manifest and its launcher in each folder, no registry
        for d in a.dir:
            d = Path(d).expanduser()
            p = d / f"{NAME}.json"
            if a.list:
                print(f"(dir): {p} ({'existe' if p.exists() else 'falta'})")
            elif a.remove:
                p.unlink(missing_ok=True)
                (d / LAUNCHER).unlink(missing_ok=True)
                print(f"(dir): quitado {p}")
            else:
                print(f"(dir): {_write(p, host_manifest('chromium', str(win_launcher(d))))} {p}")
        return 0
    if home and not a.reg_root and not a.list:  # never touch the real keys for a pretend home
        print("--home en Windows necesita --reg-root (las claves de prueba no van a las reales)")
        return 2
    root = a.reg_root or ""
    data = win_data(home)
    files = {"chromium": data / f"{NAME}.json", "firefox": data / f"{NAME}.firefox.json"}
    targets = win_detect(home)
    if a.remove:  # every key we may have written (also of browsers uninstalled since), then the files
        keys = {_reg_key(root, k) for _n, (_kind, ks, _d, _e) in WIN.items() for k in ks}
        for key in sorted(keys):
            if win_value(key) is not None and win_unregister(key):
                print(f"quitada HKCU\\{key}")
        for p in [*files.values(), data / LAUNCHER]:
            if p.exists():
                p.unlink()
                print(f"quitado {p}")
        return 0
    for name, kind, keys in targets:
        for k in keys:
            key = _reg_key(root, k)
            if a.list:
                v = win_value(key)
                print(f"{name}: HKCU\\{key} -> {v or 'falta'}")
            else:
                print(f"{name}: {win_register(key, files[kind])} HKCU\\{key}")
    if not targets:
        print("no encontré ningún navegador")
    if not a.list:
        bat = win_launcher(data)
        for kind in sorted({k for _n, k, _ks in targets} or {"chromium"}):
            print(f"manifiesto {kind}: {_write(files[kind], host_manifest(kind, str(bat)))} {files[kind]}")
        print("ID de la extensión (Chromium):", extension_id(), "| id Firefox:", GECKO_ID)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", action="append", help="NativeMessagingHosts directory to write (Chromium style)")
    ap.add_argument("--home", help="pretend this is the home folder")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--reg-root", help="Windows tests: write the HKCU keys under this key instead of HKCU itself")
    a = ap.parse_args()
    if WINDOWS:
        return main_windows(a)
    if a.dir:
        targets = [("(dir)", "chromium", Path(d).expanduser()) for d in a.dir]
    elif a.home:
        h = Path(a.home).expanduser()
        targets = detect(h, h / ".config")
    else:
        targets = detect()
    for name, kind, d in targets:
        p = d / f"{NAME}.json"
        if a.list:
            print(f"{name}: {p} ({'existe' if p.exists() else 'falta'})")
        elif a.remove:
            p.unlink(missing_ok=True)
            print(f"{name}: quitado {p}")
        else:
            print(f"{name}: {_write(p, host_manifest(kind))} {p}")
    if not targets:
        print("no encontré ningún navegador")
    if not (a.remove or a.list):
        print("ID de la extensión (Chromium):", extension_id(), "| id Firefox:", GECKO_ID)
    return 0


if __name__ == "__main__":
    sys.exit(main())
