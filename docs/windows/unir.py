"""Brings what is new in this repository into the Windows one (three-way merge; it changes no branch and pushes nothing).

    python docs/windows/unir.py <folder of the Windows repository> [base commit here, default 0029cd4 = 2.1.0]

Run it with a clean new branch checked out there. The base is the last version of this repository that the Windows one
already has. Both sides are renamed (Aura -> Artemis, only where it is her name) before comparing: without that there are
twice as many conflicts. Clean files are written; the others carry <<<<<<< windows / >>>>>>> artemis marks."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parents[2]
NO_TOCA = ("CAMBIOS.md", "wake.py", "nombre.py", "CATALOGO.md", "rutas.py")  # history, and where the old name still counts
# Keys, addresses and folders in use: with another name she would start without her memory, her settings or her shortcut
DEJA = re.compile(r"co\.bizzgrowth\.Aura|Aura-\w+:|github\.io/Aura|github\.com/\S*Aura|(?i:appdata)|[\\/]+\s*[\"']?Aura[\"'\\/]"
                  r"|Aura\.(lnk|exe|ico)|Application Support|Library.*Caches|AuraHiddenWindow|Local\\")
RUTA = re.compile(r"Artemis-\w+:|(?i:appdata).*Artemis|[\\/]+\s*[\"']?Artemis[\\/\"']|Artemis\.(lnk|exe)")
TEXTO = {".py", ".js", ".json", ".jsonl", ".md", ".html", ".css", ".sh", ".ps1", ".toml", ".txt"}


def git(repo: Path, *a: str) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, check=True).stdout


def nombre(f: str, b: bytes) -> bytes:
    if any(x in f for x in NO_TOCA):
        return b
    out = []
    for ln in b.decode("utf-8").splitlines(keepends=True):
        if not DEJA.search(ln) or "catalogo" in f:
            ln = re.sub(r"(?<![\w/.-])Aura(?![\w])|(?<=[\"'«(])Aura(?=[-/])", "Artemis", ln)
        out.append(re.sub(r"\bAURA\b(?!_)", "ARTEMIS", ln) if f.endswith("textos.py") else ln)
    return "".join(out).encode("utf-8")


def main() -> int:
    win, base = Path(sys.argv[1]).resolve(), sys.argv[2] if len(sys.argv) > 2 else "0029cd4"
    if git(win, "status", "--porcelain", "--untracked-files=no").strip():
        print("That repository has uncommitted changes: commit them or use a fresh worktree.")
        return 1
    tiene = set(git(win, "ls-files", "aura").decode().splitlines())
    antes = set(git(AQUI, "ls-tree", "-r", "--name-only", base, "aura").decode().splitlines())
    cambiados = [x for x in git(AQUI, "diff", "--name-only", "--diff-filter=AM", base, "HEAD", "--", "aura").decode().splitlines()
                 if Path(x).suffix in TEXTO]
    limpios, nuevos, faltan, choques = 0, [], [], []
    for f in cambiados:
        aqui = git(AQUI, "show", f"HEAD:{f}")
        if f not in tiene:
            if f in antes:
                faltan.append(f)  # the Windows side split or dropped it: by hand
                continue
            (win / f).parent.mkdir(parents=True, exist_ok=True)
            (win / f).write_bytes(aqui)
            nuevos.append(f)
            continue
        if f not in antes:
            choques.append((99, f + "  (both sides created it)"))
            continue
        with tempfile.TemporaryDirectory() as d:
            w, b, n = Path(d) / "w", Path(d) / "b", Path(d) / "n"
            w.write_bytes(nombre(f, git(win, "show", f"HEAD:{f}")))
            b.write_bytes(nombre(f, git(AQUI, "show", f"{base}:{f}")))
            n.write_bytes(aqui)
            r = subprocess.run(["git", "merge-file", "-L", "windows", "-L", "base", "-L", "artemis", str(w), str(b), str(n)],
                               capture_output=True)
            (win / f).write_bytes(w.read_bytes())
        if r.returncode:
            choques.append((r.returncode, f))
        else:
            limpios += 1
    renombrados = 0
    for f in tiene - set(cambiados):  # what only Windows has (ui_qt, *_windows.py…) gets the new name too
        if Path(f).suffix in TEXTO and (win / f).is_file():
            v = git(win, "show", f"HEAD:{f}")
            if (x := nombre(f, v)) != v:
                (win / f).write_bytes(x)
                renombrados += 1
    malas = [f"{f}:{i}: {ln.strip()[:120]}" for f in sorted(tiene) if (win / f).is_file() and f.endswith((".py", ".ps1"))
             for i, ln in enumerate((win / f).read_text("utf-8", "replace").splitlines(), 1) if RUTA.search(ln)]
    print("data folders or vault keys renamed by mistake (put «Aura» back):", "\n  ".join(["", *malas]) if malas else "none")
    print(f"clean: {limpios} · new: {len(nuevos)} · only renamed: {renombrados}")
    print("new files:", ", ".join(nuevos) or "-")
    print("not there any more (bring by hand):", ", ".join(faltan) or "-")
    print(f"with conflicts: {len(choques)} files, {sum(n for n, _ in choques if n < 99)} places")
    for n, f in sorted(choques, reverse=True):
        print(f"  {n:3} {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
