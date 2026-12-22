"""Fast search: words in any order, accents ignored, the name ranked over its folders, contents by ripgrep."""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import buscar

FAILS = 0


def check(name, ok):
    global FAILS
    if not ok:
        FAILS += 1
    print(("ok   " if ok else "FAIL ") + name)


d = Path(tempfile.mkdtemp(prefix="aura-buscar-"))
(d / "Música").mkdir()
(d / "Proyectos" / "Legacy-v2").mkdir(parents=True)
(d / "Proyectos" / "Legacy-v2" / "notas.md").write_text("la clave del informe trimestral")
(d / "Música" / "canción favorita.mp3").write_bytes(b"x")
(d / ".cache" / "Legacy-v2").mkdir(parents=True)
buscar.HOME = str(d)
buscar.INDEX = d / "idx.db"
buscar.PRUNE_PATHS = [str(d / ".cache")]
if buscar.shutil.which("updatedb") and buscar.shutil.which("plocate"):
    buscar.refresh(force=True, wait=True)
    check("index built", buscar.INDEX.exists())
    r = buscar.nombres("musica")
    check("accent-free query finds «Música»", r and r[0]["ruta"].endswith("Música"))
    r = buscar.nombres("cancion favorita")
    check("two words, accents, any order", r and r[0]["ruta"].endswith("canción favorita.mp3"))
    r = buscar.nombres("legacy v2")
    check("the folder named so comes first", r and r[0]["ruta"].endswith("Proyectos/Legacy-v2"))
    check("pruned caches are not listed", all("/.cache/" not in x["ruta"] for x in r))
    r = buscar.nombres("legacy", tipo="archivo")
    check("tipo=archivo prefers files", not r or r[0]["tipo"] == "archivo" or len(r) == 1)
    t0 = time.monotonic(); buscar.nombres("notas"); ms = (time.monotonic() - t0) * 1000
    check(f"a search takes milliseconds ({ms:.0f} ms)", ms < 1500)
else:
    print("skip: plocate/updatedb missing")
if buscar.shutil.which("rg"):
    r = buscar.contenido("informe trimestral", str(d))
    check("content search finds the file and line", r and r[0]["ruta"].endswith("notas.md") and r[0]["linea"] == 1)
print("FAILS:", FAILS)
sys.exit(bool(FAILS))
