"""The store packages of the browser extension (browser_build --tiendas) and what a store install needs from Artemis.
No browser, no network, no real registry: builds into a temp folder.

    python3 aura/tests/test_extension_tiendas.py
"""
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
sys.path.insert(0, str(AURA))
TMP = Path(tempfile.mkdtemp(prefix="aura-tiendas-"))
os.environ.setdefault("AURA_DB", str(TMP / "aura.db"))
FAILS = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {str(detail)[:300]}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def main() -> int:
    import browser_build
    import browser_install
    src = browser_build.source_manifest()
    zips = browser_build.build_stores(TMP)
    check("tres zips", sorted(zips) == ["chrome", "edge", "firefox"], zips)
    for store, z in zips.items():
        zf = zipfile.ZipFile(z)
        names = set(zf.namelist())
        m = json.loads(zf.read("manifest.json"))
        check(f"{store}: versión del manifiesto fuente", m["version"] == src["version"] and src["version"] in z.name)
        check(f"{store}: sin \"key\" (las tiendas la rechazan)", "key" not in m)
        check(f"{store}: nombre y descripción en es y en", m["default_locale"] == "es" and {
            "_locales/es/messages.json", "_locales/en/messages.json"} <= names)
        for loc in ("es", "en"):
            msg = json.loads(zf.read(f"_locales/{loc}/messages.json"))
            check(f"{store}: descripción {loc} <= 132", len(msg["extDescription"]["message"]) <= 132)
        check(f"{store}: homepage_url", m.get("homepage_url", "").startswith("https://"))
        check(f"{store}: solo archivos de la extensión", not [n for n in names if n.endswith((".md", ".pem"))
                                                              or n.startswith("dist/")], names)
        check(f"{store}: sin relevo de pruebas", b"__auraConnect = " not in zf.read("background.js"))
        refs = [*m["icons"].values(), *m["action"]["default_icon"].values(), m["action"]["default_popup"],
                *[j for cs in m["content_scripts"] for j in cs["js"]]]
        bg = m["background"]
        refs += bg.get("scripts", []) + ([bg["service_worker"]] if "service_worker" in bg else [])
        check(f"{store}: todo lo que nombra está dentro", all(r in names for r in refs), [r for r in refs if r not in names])
        if store == "firefox":
            g = m["browser_specific_settings"]["gecko"]
            check("firefox: id fijo y event page", g["id"] == browser_install.GECKO_ID and "scripts" in bg)
            check("firefox: declara los datos que pasan a la app", g["data_collection_permissions"]["required"]
                  == ["websiteContent", "browsingActivity"])
            check("firefox: versión mínima con la declaración", tuple(map(int, g["strict_min_version"].split(".")))
                  >= (142,))
        else:
            check(f"{store}: service worker", "service_worker" in bg)

    # the unpacked build keeps the fixed key (its ID is what browser_install registers)
    dev = json.loads((browser_build.build(TMP / "dev")["chromium"] / "manifest.json").read_text())
    check("sin empaquetar: conserva la key", "key" in dev)

    # a store ID listed in STORE_IDS is accepted by the native host too
    old = browser_install.STORE_IDS
    try:
        browser_install.STORE_IDS = ("a" * 32,)
        o = browser_install.host_manifest()["allowed_origins"]
        check("STORE_IDS en allowed_origins", o == [f"chrome-extension://{browser_install.extension_id()}/",
                                                    f"chrome-extension://{'a' * 32}/"], o)
    finally:
        browser_install.STORE_IDS = old

    # auto-update: a copy that comes back with the same old version (from a store) is not reloaded again
    import aura_browser as ab
    calls = []
    real = ab.call
    ab.call = lambda cmd, args=None, timeout=3.0, sock=None: (calls.append(cmd) or
                                                              {"ok": True, "data": {"v": "0.0.1"} if cmd == "ping" else {}})
    ab._reloaded.clear()
    try:
        for i in range(3):  # three reconnections of the same browser, each a new host socket
            ab._auto_update(f"sock{i}", "edge")
        check("recarga una copia vieja una sola vez", calls.count("reload") == 1, calls)
        ab._auto_update("sock9", "firefox")
        check("otro navegador se recarga aparte", calls.count("reload") == 2, calls)
    finally:
        ab.call = real
    print("FAILS:", len(FAILS), FAILS)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
