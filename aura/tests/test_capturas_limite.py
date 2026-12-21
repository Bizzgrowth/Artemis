"""ver_pantalla's budget: per task and per day, from Ajustes («capturas_max», «capturas_dia»), live. No screen, no
API. Run: python aura/tests/test_capturas_limite.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["AURA_DB"] = str(Path(tempfile.mkdtemp()) / "t.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import desktop_comun as D  # noqa: E402


def allowed(task, tries=300):
    """How many captures a task gets before it is refused."""
    for n in range(tries):
        if D.vision_budget(task):
            return n
    return tries


def fresh(**settings):
    D._vision.update(day="", today=0, tasks={})
    D.SETTINGS = settings


fresh()
assert allowed("a") == D.VISION_PER_TASK == 20, "default per task"
assert allowed("b") == 20, "each task has its own budget"

fresh(capturas_max=7)
assert allowed("a") == 7
assert "máximo 7" in D.vision_budget("a") and "Ajustes" in D.vision_budget("a")
D.SETTINGS["capturas_max"] = 9  # changed in Ajustes with the task running: applies at once
assert allowed("a") == 2

fresh(capturas_max=0, capturas_dia=30)
assert allowed("a") == 30, "0 = no limit per task; the daily one still holds"
assert "30 capturas hoy" in D.vision_budget("b")

fresh(capturas_max=0, capturas_dia=0)
assert allowed("a") == 300, "no limits at all"

fresh(capturas_max="x", capturas_dia=None)
assert allowed("a") == 20, "a broken setting falls back to the default"
fresh()
print("ok")
