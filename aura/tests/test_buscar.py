"""Her file index (buscar.py): words in any order, accents ignored, the name ranked over its folders, contents.
Both kinds of index: her own SQLite walk (Windows, and Linux without plocate) and plocate (Linux). A temp home,
no desktop, no API. Run: python aura/tests/test_buscar.py"""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["AURA_DB"] = str(Path(tempfile.mkdtemp()) / "t.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import buscar  # noqa: E402
import desktop_comun  # noqa: E402

FAILS = 0


def check(name, ok, extra=""):
    global FAILS
    if not ok:
        FAILS += 1
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  -> {extra}"))


d = Path(tempfile.mkdtemp(prefix="aura-buscar-"))
(d / "Música").mkdir()
(d / "Proyectos" / "Legacy-v2").mkdir(parents=True)
(d / "Proyectos" / "Legacy-v2" / "notas.md").write_text("la clave del informe trimestral\n", encoding="utf-8")
(d / "Música" / "canción favorita.mp3").write_bytes(b"x")
(d / ".cache" / "Legacy-v2").mkdir(parents=True)
(d / "node_modules" / "legacy-v2-lib").mkdir(parents=True)
old = d / "viejo informe.txt"
old.write_text("nada", encoding="utf-8")
os.utime(old, (time.time() - 400 * 86400,) * 2)
(d / "nuevo informe.txt").write_text("nada", encoding="utf-8")
buscar.HOME = str(d)
buscar.INDEX = d / "idx" / "idx.db"
buscar.OWN_INDEX = d / "idx" / "idx.sqlite"
buscar.PRUNE_PATHS = [str(d / ".cache"), str(d / "idx")]


def suite(kind):
    t0 = time.monotonic()
    buscar.refresh(force=True, wait=True)
    check(f"{kind}: index built ({time.monotonic() - t0:.2f} s)", buscar.index_age() < 60)
    r = buscar.nombres("musica")
    check(f"{kind}: accent-free query finds «Música»", r and r[0]["ruta"].endswith("Música"), r)
    r = buscar.nombres("cancion favorita")
    check(f"{kind}: two words, accents, any order", r and r[0]["ruta"].endswith("canción favorita.mp3"), r)
    r = buscar.nombres("favorita cancion")
    check(f"{kind}: the other order too", r and r[0]["ruta"].endswith("canción favorita.mp3"), r)
    r = buscar.nombres("legacy v2")
    check(f"{kind}: the folder named so comes first", r and r[0]["ruta"].endswith(os.path.join("Proyectos", "Legacy-v2")), r)
    check(f"{kind}: pruned caches are not listed", all(f"{os.sep}.cache{os.sep}" not in x["ruta"] for x in r), r)
    check(f"{kind}: build/dependency folders go last", "node_modules" not in r[0]["ruta"], r)
    r = buscar.nombres("legacy", tipo="archivo")
    check(f"{kind}: tipo=archivo prefers files", not r or r[0]["tipo"] == "archivo" or len(r) == 1, r)
    r = buscar.nombres("informe")
    check(f"{kind}: recent first", r and r[0]["ruta"].endswith("nuevo informe.txt"), r)
    r = buscar.nombres("notas", en=str(d / "Música"))
    check(f"{kind}: en= limits the folder", r == [], r)
    t0 = time.monotonic()
    buscar.nombres("notas")
    ms = (time.monotonic() - t0) * 1000
    check(f"{kind}: a search takes milliseconds ({ms:.0f} ms)", ms < 1500)
    txt = buscar.texto("cancion favorita")
    first = txt.splitlines()[1]
    check(f"{kind}: a line starts with the path (memory reads it)", buscar.path_of(first).endswith("canción favorita.mp3")
          and txt.startswith("1 resultado(s):\n"), txt)
    r = desktop_comun.buscar_archivos({"buscar": "musica"}, lambda a: {"text": "walk", "ok": True})
    check(f"{kind}: the tool answers from the index", r["ok"] and "Música" in r["text"], r)


buscar._plocate_mode = lambda: False  # her own SQLite walk (what Windows always uses)
suite("own")
r = buscar.contenido("INFORME trimestral", str(d))
check("content search finds the file and line (any case)", r and r[0]["ruta"].endswith("notas.md") and r[0]["linea"] == 1, r)
r = desktop_comun.buscar_archivos({"contiene": "informe trimestral", "en": str(d)}, None)
check("archivos(contiene=…) answers", r["ok"] and "notas.md:1:" in r["text"], r)

# the very first search does not block: the tool falls back to the bounded walk while the index is built
buscar.OWN_INDEX = d / "idx" / "nuevo.sqlite"
slow = buscar._walk_own
buscar._walk_own = lambda dest: (time.sleep(1.0), slow(dest))[1]
buscar.FIRST_WAIT_S = 0.2
r = desktop_comun.buscar_archivos({"buscar": "musica"}, lambda a: {"text": "walk " + a["nombre"], "ok": True})
check("first search while building: the old walk answers", r["text"] == "walk musica", r)
time.sleep(1.5)
buscar._walk_own = slow

if sys.platform == "win32":
    # a cloud-only file (OneDrive placeholder) is listed by name but never opened for its content
    import ctypes
    f = d / "Proyectos" / "nube.md"
    f.write_text("informe trimestral en la nube\n", encoding="utf-8")
    ctypes.windll.kernel32.SetFileAttributesW(str(f), 0x1000)  # FILE_ATTRIBUTE_OFFLINE (cloud placeholders carry it)
    buscar.OWN_INDEX = d / "idx" / "idx.sqlite"
    buscar.refresh(force=True, wait=True)
    check("a cloud placeholder is found by name", any(x["ruta"].endswith("nube.md") for x in buscar.nombres("nube")))
    r = buscar.contenido("informe trimestral", str(d))
    check("its content is never read (no download)", all(not x["ruta"].endswith("nube.md") for x in r), r)
    ctypes.windll.kernel32.SetFileAttributesW(str(f), 0x80)
    # a junction (Windows has loops such as «Application Data») is never followed
    import subprocess
    subprocess.run(["cmd", "/c", "mklink", "/J", str(d / "Bucle"), str(d)], capture_output=True)
    if (d / "Bucle").exists():
        buscar.refresh(force=True, wait=True)
        r = buscar.nombres("notas")
        check("a junction is not followed", r and all("Bucle" not in x["ruta"] for x in r), r)
        os.rmdir(d / "Bucle")
elif buscar.shutil.which("updatedb") and buscar.shutil.which("plocate"):
    buscar._plocate_mode = lambda: True
    suite("plocate")
else:
    print("skip: plocate/updatedb missing (Linux uses her own index then, tested above)")
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
