#!/usr/bin/python3
"""Builds the browser extension for every browser family from ONE source (browser_ext/: manifest.json, background.js,
content.js; the JS has a browser.*/chrome.* shim). Output:

    browser_ext/dist/chromium/   Chrome, Chromium, Brave, Edge, Vivaldi, Opera (MV3 service worker, fixed "key")
    browser_ext/dist/firefox/    Firefox, LibreWolf (MV3 event page, gecko id, no "key")
    browser_ext/dist/aura-bridge-firefox.zip   the same Firefox build zipped (what AMO signing wants)

    python3 aura/browser_build.py [--out DIR]
    python3 aura/browser_build.py --tiendas [--out DIR]   # the three store uploads (default <repo>/dist/extension/):
        aura-navegador-chrome-<v>.zip, aura-navegador-edge-<v>.zip (no "key": the stores refuse it and give their own
        ID) and aura-navegador-firefox-<v>.zip (gecko id, event page). Steps per store: docs/tiendas/README.md.
Idempotent; never touches any browser or profile.

Tests only: build(out, relay="ws://127.0.0.1:PORT/") puts RELAY_SHIM in front of background.js, so the extension
reaches browser_host.py through a local WebSocket relay instead of native messaging (Windows browsers find native
hosts only through the real HKCU keys, which a test must not write). Release builds never contain it.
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
DIRS = ("icons", "_locales")
STORES_OUT = HERE.parent / "dist" / "extension"  # git-ignored (dist/)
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
    return json.loads((SRC / "manifest.json").read_text(encoding="utf-8"))


def chromium_manifest(m: dict) -> dict:
    return dict(m)


def firefox_manifest(m: dict) -> dict:
    f = {k: v for k, v in m.items() if k not in ("key", "background")}
    f["background"] = {"scripts": ["background.js"]}  # Firefox MV3 = event page (no service_worker)
    f["browser_specific_settings"] = {"gecko": {
        "id": GECKO_ID, "strict_min_version": "142.0",  # 140: data_collection_permissions; 142: same on Android (lint)
        # AMO counts what goes to a native app as transmitted (add-on policies, native messaging): the page text and
        # forms Artemis reads, and the tab URLs/titles it lists. Nothing else; nothing goes to BizzGrowth.
        "data_collection_permissions": {"required": ["websiteContent", "browsingActivity"]}}}
    return f


# test builds: a Port-like object over a WebSocket (same messages as native messaging, JSON per frame)
RELAY_SHIM = """// TEST BUILD: native messaging replaced by a local WebSocket relay (browser_build relay=...)
globalThis.__auraConnect = () => {
  const ws = new WebSocket(%s), q = [], onM = [], onD = [];
  let open = false, dead = false;
  const bye = () => { if (dead) return; dead = true; onD.forEach(f => { try { f(); } catch (e) { /* ignore */ } }); };
  ws.onopen = () => { open = true; while (q.length) ws.send(q.shift()); };
  ws.onmessage = e => { let m; try { m = JSON.parse(e.data); } catch (x) { return; } onM.forEach(f => f(m)); };
  ws.onclose = bye; ws.onerror = bye;
  return { onMessage: { addListener: f => onM.push(f) }, onDisconnect: { addListener: f => onD.push(f) },
    postMessage: m => { const s = JSON.stringify(m); if (open) ws.send(s); else q.push(s); }, disconnect: () => ws.close() };
};
"""


def _write(dst: Path, manifest: dict, relay: str | None = None) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for n in FILES:
        shutil.copy2(SRC / n, dst / n)
    if relay:
        bg = dst / "background.js"
        src = bg.read_text(encoding="utf-8")
        if "__auraConnect" not in src:  # a background.js without the test hook: the shim takes its connectNative
            src = src.replace("B.runtime.connectNative(HOST)",
                              "(globalThis.__auraConnect || (h => B.runtime.connectNative(h)))(HOST)", 1)
        bg.write_bytes((RELAY_SHIM % json.dumps(relay) + src).encode("utf-8"))
    for d in DIRS:
        if d == "_locales" and "default_locale" not in manifest:
            continue  # translations without a default_locale: the browser refuses to load the extension at all
        shutil.copytree(SRC / d, dst / d)
    (dst / "manifest.json").write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def build(out: Path | None = None, relay: str | None = None) -> dict[str, Path]:
    """relay: tests only (see RELAY_SHIM); never for a build anyone installs."""
    if relay and not out:
        raise ValueError("a relay build goes to its own folder, never to browser_ext/dist")
    out = out or SRC / "dist"
    if not make_icons():
        raise SystemExit("faltan los iconos y no hay GdkPixbuf para generarlos")
    m = source_manifest()
    res = {"chromium": out / "chromium", "firefox": out / "firefox"}
    _write(res["chromium"], chromium_manifest(m), relay)
    _write(res["firefox"], firefox_manifest(m), relay)
    z = out / "aura-bridge-firefox.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(res["firefox"].rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(res["firefox"]).as_posix())
    res["firefox_zip"] = z
    if not relay:  # the Chrome Web Store upload too, without "key" (--tiendas makes the three stores' zips)
        d, zc = out / "chrome-store", out / "aura-navegador-chrome-web-store.zip"
        _write(d, store_manifest(m, "chrome"))
        _zip(d, zc)
        res["chrome_store_zip"] = zc
    return res


def store_manifest(m: dict, store: str) -> dict:
    """What each store gets: Chrome Web Store and Edge Add-ons refuse the "key" field (they assign the ID; the
    unpacked build keeps it so its ID stays maachmcdaljkbapfgccpjbdafeohcfao); AMO gets the Firefox manifest."""
    if store == "firefox":
        return firefox_manifest(m)
    return {k: v for k, v in m.items() if k != "key"}


def _zip(folder: Path, z: Path) -> None:
    """Deterministic zip (sorted, fixed dates, forward slashes): the same source gives the same bytes."""
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                zi = zipfile.ZipInfo(p.relative_to(folder).as_posix(), (2026, 1, 1, 0, 0, 0))
                zi.compress_type, zi.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
                zf.writestr(zi, p.read_bytes())


def build_stores(out: Path | None = None) -> dict[str, Path]:
    """-> {store: zip} for chrome, edge and firefox, ready to upload (release code only, never the relay)."""
    out = out or STORES_OUT
    if not make_icons():
        raise SystemExit("faltan los iconos y no hay GdkPixbuf para generarlos")
    m = source_manifest()
    res = {}
    for store in ("chrome", "edge", "firefox"):
        d = out / store
        _write(d, store_manifest(m, store))
        z = out / f"aura-navegador-{store}-{m['version']}.zip"
        z.unlink(missing_ok=True)
        _zip(d, z)
        res[store] = z
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="output folder (default browser_ext/dist; with --tiendas <repo>/dist/extension)")
    ap.add_argument("--icons", action="store_true", help="regenerate the icons from icons/aura.svg")
    ap.add_argument("--tiendas", action="store_true", help="the zips for Chrome Web Store, Edge Add-ons and AMO")
    a = ap.parse_args()
    if a.icons:
        make_icons(force=True)
    if a.tiendas:
        for k, v in build_stores(Path(a.out).expanduser() if a.out else None).items():
            print(k, v)
        return 0
    for k, v in build(Path(a.out).expanduser() if a.out else None).items():
        print(k, v)
    return 0


if __name__ == "__main__":
    sys.exit(main())
