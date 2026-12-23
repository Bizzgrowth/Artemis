"""senalar / dibujar mark the WINDOW asked for, on whatever monitor it is (23/12: «terminal «◑ como vamos…»» marked
the Terminal icon in the laptop's taskbar instead of the terminal on the second screen, and dibujar refused the
window's xid 0xa70864 as «elemento»); an unknown id says which ids exist. Fake windows, nothing is drawn.

    .venv\\Scripts\\python.exe aura\\tests\\test_senalar_ventana.py
"""
import os
import sys
import tempfile
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # a redirected console is cp1252 on Windows: titles carry ◑, «», ñ
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
os.environ.setdefault("AURA_DB", str(Path(tempfile.mkdtemp()) / "t.db"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if sys.platform != "win32":
    print("skip: prueba de desktop_windows")
    sys.exit(0)
import desktop as d  # noqa: E402

st = d.st
TITLE = "◑ como vamos de avance? en que estamos? (Branch)"


class W:
    def __init__(self, xid, name, geom, minimized=False):
        self.xid, self.name, self.geom, self.minimized = xid, name, geom, minimized

    def get_xid(self):
        return self.xid

    def get_name(self):
        return self.name


WINS = [W(0xA70864, TITLE, (-1800, 40, 1500, 1000)),  # Windows Terminal on the second screen (left of the laptop)
        W(0x10ABC, "Brave", (0, 0, 1920, 1128)),
        W(0x20DEF, "Notas", (100, 100, 400, 300), minimized=True)]
d._taskbar = lambda: [{"name": "Terminal", "id": "wt", "x": 1500, "y": 1150, "w": 40, "h": 40, "pinned": True},
                      {"name": "Brave", "id": "brave", "x": 1550, "y": 1150, "w": 40, "h": 40, "pinned": True}]
d._info = lambda w: {"xid": w.xid, "pid": 1, "title": w.name, "desc": f"«{w.name}» (xid {w.xid:#x})",
                     "geom": w.geom, "client": w.geom, "fs": False, "max": False, "min": w.minimized,
                     "browser": False, "terminal": "◑" in w.name}
st.windows = lambda: list(WINS)
st.by_xid = lambda x: next((w for w in WINS if w.xid == x), None)


def find(q):
    q = st.norm(q)
    hits = [w for w in WINS if q and q in st.norm(w.name)]
    if not hits and "terminal" in q:
        hits = [WINS[0]]
    return hits, 1.0


st.find_windows_ex = find
marks = []
d._mark = lambda rect, label, small: marks.append((tuple(rect), small)) or True
drawn = []
st.on_main = lambda fn: drawn.append(fn) or "d1"

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[ok]   " if ok else "[FAIL] ") + name, info)
    fails += not ok


r = d.senalar({"que": f"terminal «{TITLE}»"})
check("señalar la terminal por su título marca la ventana, no el icono",
      r["ok"] and marks[-1] == ((-1800, 40, 1500, 1000), False), (r["text"], marks[-1:]))
r = d.senalar({"que": "terminal «◐ como vamos de avance? en que estamos? (Branch)»"})  # the spinner turned
check("aunque el título haya cambiado de símbolo", r["ok"] and marks[-1][0] == (-1800, 40, 1500, 1000), r["text"])
r = d.senalar({"id": "0xa70864"})
check("señalar id=xid marca la ventana", r["ok"] and marks[-1][0] == (-1800, 40, 1500, 1000), r["text"])
r = d.senalar({"que": "Brave", "icono": "si"})  # the model says when it is the icon he wants
check("pedir el icono sigue marcando el icono", r["ok"] and marks[-1] == ((1550, 1150, 40, 40), True), r["text"])
r = d.senalar({"que": "0xdead"})
check("un xid que no existe da error claro con los válidos", not r["ok"] and "0xa70864" in r["text"], r["text"])

d.dibujar({"formas": [{"forma": "rect", "elemento": "0xa70864", "texto": "Medicina Laboral"}]})
r = d.dibujar({"formas": [{"forma": "rect", "elemento": "0xa70864", "texto": "Medicina Laboral"}]})
check("dibujar acepta el xid de una ventana como elemento", r["ok"], r["text"])
rect, _e = d._target_rect("0xa70864")
check("y encuadra su área real en su monitor", rect == (-1800, 40, 1500, 1000), str(rect))
rect, _e = d._target_rect(f"terminal «{TITLE}»")
check("o la ventana por su título", rect == (-1800, 40, 1500, 1000), str(rect))
r = d.dibujar({"formas": [{"forma": "resaltar", "caja": "0,0,1920,1080"}]})
check("caja=x,y,w,h es un rectángulo de la pantalla", r["ok"], r["text"])
r = d.dibujar({"formas": [{"forma": "rect", "elemento": "9999"}]})
check("un id que no existe: error claro con los ids válidos", not r["ok"] and "no existe" in r["text"]
      and "0xa70864" in r["text"], r["text"])
r = d.dibujar({"formas": [{"forma": "rect", "elemento": "cosa inexistente"}]})
check("algo que no es id ni ventana: error claro", not r["ok"] and "ni una ventana" in r["text"], r["text"])
r = d.dibujar({"formas": [{"forma": "rect", "elemento": "0x20def"}]})
check("una ventana minimizada no se dibuja fuera de la pantalla", not r["ok"] and "minimizada" in r["text"], r["text"])
print("FAILS:", fails)
sys.exit(1 if fails else 0)
