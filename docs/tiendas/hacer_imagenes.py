#!/usr/bin/python3
"""Las imágenes de las tiendas (capturas 1280x800, mosaico 440x280, marquesina 1400x560, logo 300x300) desde
fuentes/*.html, con un Edge/Chrome/Chromium SIN CABEZA y un perfil temporal propio (no toca los navegadores abiertos).

    python3 docs/tiendas/hacer_imagenes.py        # escribe docs/tiendas/imagenes/*.png
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "imagenes"
F = HERE / "fuentes"
# nombre -> (página, consulta, ancho, alto)
IMAGENES = {
    "captura-1-es": ("captura.html", "", 1280, 800),
    "captura-1-en": ("captura.html", "lang=en", 1280, 800),
    "captura-2": ("imagen.html", "src=../../aura/senala.png", 1280, 800),
    "captura-3": ("imagen.html", "src=../../aura/permiso.png", 1280, 800),
    "mosaico-440x280-es": ("promo.html", "size=tile", 440, 280),
    "mosaico-440x280-en": ("promo.html", "size=tile&lang=en", 440, 280),
    "marquesina-1400x560-es": ("promo.html", "size=marquee", 1400, 560),
    "marquesina-1400x560-en": ("promo.html", "size=marquee&lang=en", 1400, 560),
    "logo-300": ("promo.html", "size=logo", 300, 300),
}
CANDIDATOS = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "brave-browser")


def navegador() -> str:
    for c in CANDIDATOS:
        p = c if Path(c).is_file() else shutil.which(c)
        if p:
            return p
    raise SystemExit("no encontré Edge, Chrome ni Chromium")


def main() -> int:
    exe = navegador()
    OUT.mkdir(exist_ok=True)
    for nombre, (pagina, q, w, h) in IMAGENES.items():
        url = (F / pagina).as_uri() + ("?" + q if q else "")
        dst = OUT / f"{nombre}.png"
        for intento in (1, 2):  # a cold headless Edge can take a while to start on a busy PC
            with tempfile.TemporaryDirectory(prefix="aura-tiendas-", ignore_cleanup_errors=True) as perfil:
                try:
                    subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                                    "--no-default-browser-check", "--disable-extensions", "--disable-sync",
                                    "--allow-file-access-from-files", f"--user-data-dir={perfil}",
                                    "--default-background-color=00000000", f"--window-size={w},{h}",
                                    "--virtual-time-budget=3000", f"--screenshot={dst}", url],
                                   check=True, capture_output=True, timeout=180)
                    break
                except subprocess.TimeoutExpired:
                    if intento == 2:
                        raise
        print(nombre, dst)
    return 0


if __name__ == "__main__":
    sys.exit(main())
