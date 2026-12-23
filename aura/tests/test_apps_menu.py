"""Real apps on a private display: a file manager's right click (its icons give no position) lists the menu and extracts
an archive; the local reader remembers lines; a box with suggestions is written in its field, not in the suggestion.
Run inside a private X display (never his desktop). Apps that are not installed are skipped and said."""
import sys as _sys  # noqa: E402
if _sys.platform == "win32":
    print("solo Linux (pantalla X privada): se salta en Windows")
    _sys.exit(0)
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
if os.environ.get("DISPLAY") in (None, "", ":0"):
    sys.exit("needs a private display")
H = Path(tempfile.mkdtemp(prefix="aura-menu-"))
os.environ.update(HOME=str(H), AURA_DB=str(H / "t.db"), XDG_CONFIG_HOME=str(H / "c"), XDG_DATA_HOME=str(H / "d"))
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402
import desktop  # noqa: E402

FAILS = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  <- {str(extra)[:500]}" if not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def run(n, **a):
    return desktop.run(n, {k: str(v) for k, v in a.items()}, confirm=lambda *x: True)


def nemo():
    if not (shutil.which("nemo") and shutil.which("file-roller")):
        return print("skip nemo/file-roller not installed")
    d = H / "cosas"
    d.mkdir()
    with zipfile.ZipFile(d / "paq.zip", "w") as z:
        z.writestr("dentro.txt", "hola")
    p = subprocess.Popen(["nemo", "--no-desktop", str(d)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 25
        while time.time() < end and "cosas" not in run("ventanas")["text"]:
            time.sleep(0.3)
        time.sleep(1)
        e = run("elementos", ventana="cosas", filtro="paq.zip")
        m = re.search(r"\[(\d+)\][^\n]*paq\.zip", e["text"])
        check("the archive is listed", m, e["text"])
        if not m:
            return
        t = time.time()
        r = run("pulsar", id=m.group(1), como="derecho")
        ms = time.time() - t
        opts = re.findall(r"\[(\d+)\] «([^»]*)»", r["text"])
        check("right click tells the options of its menu", len(opts) > 5, r["text"])
        check(f"without reading the picture ({ms:.1f} s)", ms < 5, ms)
        k = next((i for i, n in opts if re.search(r"aqu[íi]|here", n, re.I)), None)
        if k:
            run("pulsar", id=k)
            end = time.time() + 12
            while time.time() < end and not list(d.rglob("dentro.txt")):
                time.sleep(0.3)
            check("and choosing one does it: extracted", list(d.rglob("dentro.txt")), list(d.rglob("*")))
        else:
            print("skip no extract option in this file manager:", r["text"][:700])
    finally:
        p.kill()


def lector():
    """The worker with a fake engine: no models, no picture."""
    import ocr_worker
    import types
    try:
        import numpy as np
    except ImportError:
        return print("skip numpy")
    mod = types.ModuleType("rapidocr.ch_ppocr_rec")

    class Out:
        imgs = txts = scores = word_results = None
    mod.TextRecOutput = Out
    sys.modules.setdefault("rapidocr", types.ModuleType("rapidocr"))
    sys.modules["rapidocr.ch_ppocr_rec"] = mod
    leidas = {"fino": 0, "ligero": 0}

    def motor(nombre, nota):
        def rec(crops):
            leidas[nombre] += len(crops)
            o = Out()
            o.txts, o.scores = tuple(f"{nombre}{int(c[0, 0, 0])}" for c in crops), tuple(nota(int(c[0, 0, 0])) for c in crops)
            return o
        return types.SimpleNamespace(recognize_txt=rec)
    e = ocr_worker.con_memoria(motor("fino", lambda k: 0.99), motor("ligero", lambda k: 0.5 if k < 3 else 0.95))
    L = [np.full((8, 20, 3), i, dtype=np.uint8) for i in range(40)]
    r = e.recognize_txt(L)
    check("a full screen goes to the light model", leidas["ligero"] == 40, leidas)
    check("and only what it doubts is read again", leidas["fino"] == 3 and r.txts[0] == "fino0" and r.txts[9] == "ligero9", (leidas, r.txts[:10]))
    r = e.recognize_txt(L[:39] + [np.full((8, 20, 3), 77, dtype=np.uint8)])
    check("a screen that changes one line reads one line", leidas == {"ligero": 40, "fino": 4} and r.txts[39] == "fino77", (leidas, r.txts[-1]))
    check("nothing to read is not an error", e.recognize_txt([]).txts == ())


def sugerencias():
    """A search box whose focus is told on the suggestion (command palettes do this)."""
    import teclado
    from gi.repository import Atspi

    class N:
        def __init__(self, role, *kids, edit=False):
            self.r, self.k, self.e, self.up, self.leido = role, kids, edit, None, 0
            for c in kids:
                c.up = self

        def get_role(self): self.leido += 1; return self.r
        def get_parent(self): return self.up
        def get_child_count(self): return len(self.k)
        def get_child_at_index(self, i): return self.k[i]
        def get_state_set(self): return self
        def contains(self, s): return s == Atspi.StateType.SHOWING or (s == Atspi.StateType.EDITABLE and self.e)
    R = Atspi.Role
    ops = [N(R.LIST_ITEM, *[N(R.LABEL) for _ in range(30)]) for _ in range(40)]
    campo, otro = N(R.ENTRY, edit=True), N(R.ENTRY, edit=True)
    N(R.DOCUMENT_WEB, N(R.SECTION, otro), N(R.PANEL, N(R.SECTION, campo), N(R.LIST_BOX, *ops)))
    check("its own field is found, not another one of the window", teclado._campo_de(ops[5]) is campo)
    check("without reading the suggestions", not any(c.leido for o in ops for c in o.k))


def atajos():
    """A menu read from its picture (VLC on a busy PC): the shortcuts took the place of the last options."""
    def t(text, x, y, w=80):
        return {"text": text, "x": x, "y": y, "w": w, "h": 14}
    padre, hijo = (100, 50, 200, 300), (300, 80, 200, 200)
    rows = [t("Efectos", 110, 60), t("Ctrl+E", 240, 61, 40), t("Preferencias", 110, 90), t("Ctrl+P", 240, 90, 40),
            t("Audio", 310, 90), t("F5", 450, 91, 20), t("fuera", 900, 90)]
    check("shortcuts are left out, a submenu beside is not",
          [r["text"] for r in desktop._sin_atajos(rows, [padre, hijo])] == ["Efectos", "Preferencias", "Audio", "fuera"],
          desktop._sin_atajos(rows, [padre, hijo]))


def body():
    try:
        for f in (lector, sugerencias, atajos, nemo):
            f()
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        FAILS.append(repr(exc))
    print("FAILS", len(FAILS), flush=True)
    os._exit(1 if FAILS else 0)


threading.Thread(target=body, daemon=True).start()
Gtk.main()
