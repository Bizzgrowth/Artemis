#!/usr/bin/python3
"""Builds the browser extension for every browser family from ONE source (browser_ext/: manifest.json, background.js,
content.js; the JS has a browser.*/chrome.* shim). Output:

    browser_ext/dist/chromium/   Chrome, Chromium, Brave, Edge, Vivaldi, Opera (MV3 service worker, fixed "key")
    browser_ext/dist/firefox/    Firefox, LibreWolf (MV3 event page, gecko id, no "key")
    browser_ext/dist/aura-bridge-firefox.zip   the same Firefox build zipped (what AMO signing wants)

    python3 aura/browser_build.py [--out DIR]
Idempotent; never touches any browser or profile.
"""
import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "browser_ext"
FILES = ("background.js", "content.js", "popup.html", "popup.js")
SIZES = (16, 32, 48, 128)
SVG = HERE / "aura_icon.svg"
GECKO_ID = "aura-bridge@bizzgrowth"


def make_icons(force: bool = False) -> bool:
    """browser_ext/icons/{n}.png from aura_icon.svg (light blues) and off-{n}.png (the same, grey, for 'Artemis closed').
    Needs GdkPixbuf with the SVG loader (system python); otherwise the PNGs already in the folder are used."""
    d = SRC / "icons"
    if not force and all((d / f"{p}{n}.png").exists() for n in SIZES for p in ("", "off-")):
        return True
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
    except (ImportError, ValueError):
        return False
    d.mkdir(exist_ok=True)
    for n in SIZES:
        pb = GdkPixbuf.Pixbuf.new_from_file_at_size(str(SVG), n, n)
        pb.savev(str(d / f"{n}.png"), "png", [], [])
        g = pb.copy()
        px, rs, ch = bytearray(g.get_pixels()), g.get_rowstride(), g.get_n_channels()
        for y in range(g.get_height()):
            for x in range(g.get_width()):
                i = y * rs + x * ch
                v = int(0.3 * px[i] + 0.59 * px[i + 1] + 0.11 * px[i + 2] * 1.0)
                v = int(v * 0.55 + 110 * 0.45)  # flat, dim grey
                px[i] = px[i + 1] = px[i + 2] = v
                if ch == 4:
                    px[i + 3] = int(px[i + 3] * 0.8)
        GdkPixbuf.Pixbuf.new_from_bytes(__import__("gi.repository.GLib", fromlist=["GLib"]).Bytes.new(bytes(px)),
                                        g.get_colorspace(), g.get_has_alpha(), 8, g.get_width(), g.get_height(), rs
                                        ).savev(str(d / f"off-{n}.png"), "png", [], [])
    return True


def source_manifest() -> dict:
    return json.loads((SRC / "manifest.json").read_text())


def chromium_manifest(m: dict) -> dict:
    return dict(m)


def firefox_manifest(m: dict) -> dict:
    f = {k: v for k, v in m.items() if k not in ("key", "background")}
    f["background"] = {"scripts": ["background.js"]}  # Firefox MV3 = event page (no service_worker)
    f["browser_specific_settings"] = {"gecko": {
        "id": GECKO_ID, "strict_min_version": "128.0",
        "data_collection_permissions": {"required": ["none"]}}}
    return f


def _write(dst: Path, manifest: dict) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for n in FILES:
        shutil.copy2(SRC / n, dst / n)
    shutil.copytree(SRC / "icons", dst / "icons")
    (dst / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")


def build(out: Path | None = None) -> dict[str, Path]:
    out = out or SRC / "dist"
    if not make_icons():
        raise SystemExit("faltan los iconos y no hay GdkPixbuf para generarlos")
    m = source_manifest()
    res = {"chromium": out / "chromium", "firefox": out / "firefox"}
    _write(res["chromium"], chromium_manifest(m))
    _write(res["firefox"], firefox_manifest(m))
    z = out / "aura-bridge-firefox.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(res["firefox"].rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(res["firefox"]).as_posix())
    res["firefox_zip"] = z
    # Chrome Web Store: the same Chromium build without "key" (a new item is refused with it; the store gives
    # its own ID, which goes in browser_ext/ids.json so Artemis's host accepts it)
    zc = out / "aura-navegador-chrome-web-store.zip"
    with zipfile.ZipFile(zc, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(res["chromium"].rglob("*")):
            if p.is_file():
                if p.name == "manifest.json" and p.parent == res["chromium"]:
                    zf.writestr("manifest.json", json.dumps({k: v for k, v in json.loads(p.read_text()).items()
                                                             if k != "key"}, indent=2, ensure_ascii=False) + "\n")
                else:
                    zf.write(p, p.relative_to(res["chromium"]).as_posix())
    res["chrome_store_zip"] = zc
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="output folder (default browser_ext/dist)")
    ap.add_argument("--icons", action="store_true", help="regenerate the icons from icons/aura.svg")
    a = ap.parse_args()
    if a.icons:
        make_icons(force=True)
    for k, v in build(Path(a.out).expanduser() if a.out else None).items():
        print(k, v)
    return 0


if __name__ == "__main__":
    sys.exit(main())
