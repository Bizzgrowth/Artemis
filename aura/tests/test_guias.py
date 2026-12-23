"""Guides per app: given once per task, only when that app is what is being worked on; and text typed from a file."""
import os
import sys
import tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
T = tempfile.mkdtemp()
os.environ["AURA_GUIAS"] = T
import aura_browser as ab  # noqa: E402
import guias  # noqa: E402

mal = 0


def check(que, ok, ver=""):
    global mal
    mal += not ok
    print(f"[{'PASS' if ok else 'FAIL'}] {que}", "" if ok else ver)


def pon(n, t):
    with open(os.path.join(T, n), "w") as f:
        f.write(t)


pon("cad.md", "cuando: MiCad | Mí Cad | localhost:9\nEscribe en {AQUI}/x.\n")
pon("sin.md", "Esto no dice cuándo\n")
d = set()
check("his words name it", "[Guía para micad" in guias.para("dibuja una casa en MICAD, por favor", d), d)
check("once per task", guias.para("MiCad", d) == "")
check("by its address", "Escribe" in guias.para("Dibujo – http://localhost:9/", set()))
check("without accents", bool(guias.para("abre mi cad", set())))
check("not inside another word", guias.para("micadena localhost:90", set()) == "")
check("its folder is filled in", f"{T}/x" in guias.para("micad", set()))
check("a guide without «cuando» is ignored", list(guias.todas()) == ["cad.md"], guias.todas())
pon("cad.md", "cuando: MiCad\nNueva versión, más larga que antes.\n")
os.utime(os.path.join(T, "cad.md"), (1, 1))
check("changed on disk: read again, no restart", "Nueva versión" in guias.para("micad", set()))
check("a missing folder is not an error", (os.environ.__setitem__("AURA_GUIAS", T + "/no"), guias.para("micad", set()))[1] == "")

p = os.path.join(T, "ordenes.txt")
with open(p, "w") as f:
    f.write("uno 1\n\ndos 2\n")
check("with Enter: line by line", ab._de_archivo({"archivo": p, "enter": "si"}) == (["uno 1", "dos 2"], ""))
check("without: whole", ab._de_archivo({"archivo": p}) == (["uno 1\n\ndos 2\n"], ""))
for n in (".env", "id_rsa", ".ssh/config", ".config/x.json"):
    q = os.path.join(T, n)
    os.makedirs(os.path.dirname(q), exist_ok=True)
    with open(q, "w") as f:
        f.write("clave")
    check(f"{n} is never typed into a page", ab._de_archivo({"archivo": q})[0] == [])
os.symlink(os.path.join(T, ".env"), os.path.join(T, "inocente.txt"))
check("nor through a link", ab._de_archivo({"archivo": os.path.join(T, "inocente.txt")})[0] == [])
check("missing file: said", "No pude leer" in ab._de_archivo({"archivo": T + "/nada"})[1])
print(f"FAILS: {mal}")
sys.exit(bool(mal))
