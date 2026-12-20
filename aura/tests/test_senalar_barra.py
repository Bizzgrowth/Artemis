"""senalar finds a taskbar icon named inside a longer phrase (20/12 12:36: «Brave Web Browser en la barra de
tareas» marked the whole maximised window instead of the icon)."""
import os
import sys
from pathlib import Path

os.environ.setdefault("NO_AT_BRIDGE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import desktop  # noqa: E402

ITEMS = [{"name": n, "id": i, "x": 10 * k, "y": 1050, "w": 40, "h": 40, "pinned": True}
         for k, (n, i) in enumerate([("Archivos", "nemo.desktop"), ("Google Chrome", "google-chrome.desktop"),
                                     ("Terminal", "org.gnome.Terminal.desktop"),
                                     ("Brave Web Browser", "brave-browser.desktop"), ("Grok Bot", "grok.desktop")])]
desktop._taskbar = lambda: ITEMS
fails = 0
for q, want in [("Brave Web Browser en la barra de tareas", "Brave Web Browser"), ("Brave", "Brave Web Browser"),
                ("el icono de Google Chrome abajo", "Google Chrome"), ("Terminal", "Terminal"),
                ("la ventana de Spotify", None), ("icono de Brave en la barra de tareas", "Brave Web Browser"),
                ("marca dónde está mi icono de Brave", "Brave Web Browser"), ("el chrome", "Google Chrome")]:
    it, _items, _sim = desktop._taskbar_item(q)
    got = it["name"] if it else None
    ok = got == want
    fails += not ok
    print("[ok]  " if ok else "[FAIL]", q, "->", got)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
