#!/usr/bin/python3
"""What is taken out of her answers and what is not. «1) — o con el título de esa pestaña»: her written answer lost every
order it named. No API, no desktop.

    /usr/bin/python3 aura/tests/test_texto_escrito.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["AURA_DB"] = str(Path(tempfile.mkdtemp(prefix="aura-te-")) / "a.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import engine  # noqa: E402
import self_tools  # noqa: E402

fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else f"  -> {str(extra)[:500]}"))


T = "1) `media(accion=pause, pestana=otras)` y luego `print(x=1)`.\n[acciones: media ok]"
d = engine.clean_speech(T)
check("aloud: her own calls go, the code he asked for stays", "media(" not in d and "print(x=1)" in d and "acciones" not in d and "`" not in d, d)
e = engine.clean_speech(T, True)
check("written: whole, without the internal notes", "media(accion=pause, pestana=otras)" in e and "print(x=1)" in e and "acciones" not in e, e)
check("print() stays", "print()" in engine.clean_speech("Usa print() y ya."), "")
r = self_tools._show_file({"archivo": "mejoras.py", "buscar": "worktree|aura-base"})
check("two words with | in her own code", r["ok"] and "aura-base" in r["text"] and "no aparece" not in r["text"], r)
print("FAILS:", fails)
sys.exit(bool(fails))
