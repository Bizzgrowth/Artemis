"""20/12 12:55: she started a self-improvement on her own during a recording and the router answered «no me
modifico por mi cuenta». The router sees the live jobs and the mode (and its rule says what to answer from them),
and a job does not start while he is talking. No API, no desktop. Run: python aura/tests/test_automejora_verdad.py"""
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(_tmp.name) / "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mejoras  # noqa: E402
import router  # noqa: E402

Q = "¡Guau! ¿Ahora te puedes automejorar sin que yo te lo pida?"
FONDO = "m6 mejora running: comando falló 2 veces con «(sin destino)»"


def test_router_sees_the_running_job_and_the_mode():
    u = router.build_user(Q, {"fondo": FONDO, "mode": "auto", "busy": False})
    assert FONDO in u and "Modo de Artemis: auto" in u, u
    u = router.build_user(Q, {"mode": "manual"})
    assert "Modo de Artemis: manual" in u and "Trabajos de fondo" not in u, u


def test_the_rule_never_denies_a_running_job():
    p = router.PROMPT
    assert "Trabajos de fondo" in p and "Nunca lo" in p and "niegues mientras una corre" in p
    for mode in ("auto", "normal", "manual"):
        assert f"{mode} =" in p, mode
    assert "nunca digas lo contrario" not in p  # the old blanket «yes», wrong in manual mode


def test_corrections_go_to_the_running_task():
    p = router.PROMPT
    assert "repite o aclara su orden" in p and "nunca new_task" in p.lower()
    assert "Una queja o corrección" in p and "nunca not_for_aura" in p


def test_silence_gate():
    now = 1_000_000.0
    assert mejoras.puede_empezar(now - 30, now, 15) is False  # spoke 30 s ago: a recording
    assert mejoras.puede_empezar(now - 15 * 60, now, 15) is True
    assert mejoras.puede_empezar(now - 10, now, 0) is True  # 0 = whenever
    assert mejoras.puede_empezar(0, now, 15) is True  # never spoke to her
    assert mejoras.puede_empezar(now - 30, now, "x") is False  # a broken setting: the default 15 min


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("ALL OK")
