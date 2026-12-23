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


def extension_id(manifest: Path | None = None) -> str:
    key = json.loads((manifest or HERE / "browser_ext" / "manifest.json").read_text())["key"]
    h = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in h)


def store_id() -> str:
    """The ID the Chrome Web Store gave the published extension (browser_ext/ids.json), or ""."""
    try:
        i = json.loads((HERE / "browser_ext" / "ids.json").read_text()).get("chrome_web_store") or ""
    except (OSError, ValueError):
        return ""
    return i if re.fullmatch(r"[a-p]{32}", i) else ""


def extension_ids() -> list[str]:
    """Every ID the host accepts: the developer build (manifest key) and the store one, once it exists."""
    return list(dict.fromkeys(x for x in (extension_id(), store_id()) if x))


def host_manifest(kind: str = "chromium") -> dict:
    m = {"name": NAME, "description": "Artemis browser bridge", "path": str(HERE / "browser_host.py"), "type": "stdio"}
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", action="append", help="NativeMessagingHosts directory to write (Chromium style)")
    ap.add_argument("--home", help="pretend this is the home folder")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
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
