"""Helper process for rutinas.py: downloads and user-level installs from a URL, run as a job.

Stdlib only; started as `/usr/bin/python3 -I rutinas_worker.py <cmd> ...` inside its own process group, so a
download survives an Artemis restart. It talks to rutinas.py through its stdout (the job log): lines that start
with "@@" are JSON events ({"progress": 25, ...}, {"done": path, ...}, {"error": text}); anything else is
plain log text. It never executes what it downloads (an AppImage is only marked executable).

    download URL --dir D [--name N] [--sha256 H] [--max-bytes B]
    fetch URL --kind appimage|tar --name N --bin ~/.local/bin --opt ~/.local/opt [--sha256 H] [--max-bytes B]
    exec --rc FILE --job NAME --timeout S [--keep-children] -- ARGV...     (Windows only, see run_job)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

CHUNK = 64 * 1024
READ_TIMEOUT = 30  # seconds without a byte -> retry (resume); never hangs
RETRIES = 4
TEMP_EXT = (".part", ".crdownload", ".download", ".tmp")


def emit(**kw) -> None:
    print("@@" + json.dumps(kw, ensure_ascii=False), flush=True)


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def safe_name(name: str) -> str:
    name = urllib.parse.unquote(name or "").replace("/", "_").replace("\\", "_").strip(" .")
    name = re.sub(r"[\x00-\x1f]", "", name)[:180]
    return name or "descarga"


def disposition_name(header: str | None) -> str | None:
    if not header:
        return None
    m = re.search(r"filename\*\s*=\s*[^']*''([^;]+)", header) or re.search(r'filename\s*=\s*"?([^";]+)"?', header)
    return safe_name(m.group(1)) if m else None


def unique(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suf = path.stem, path.suffix
    for i in range(1, 1000):
        cand = path.with_name(f"{stem} ({i}){suf}")
        if not cand.exists():
            return cand
    return path.with_name(f"{stem}-{int(time.time())}{suf}")


def hash_file(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def parse_sum(spec: str | None) -> tuple[str, str] | None:
    """'abc…' (length decides the algorithm) or 'sha256:abc…'."""
    if not spec:
        return None
    spec = spec.strip().lower()
    if ":" in spec:
        algo, hexd = spec.split(":", 1)
    else:
        hexd = spec
        algo = {32: "md5", 40: "sha1", 64: "sha256", 128: "sha512"}.get(len(spec), "sha256")
    return algo, hexd.strip()


def download(url: str, dest_dir: Path, name: str | None = None, checksum: str | None = None,
             max_bytes: int | None = None) -> Path:
    scheme = urllib.parse.urlparse(url).scheme
    if scheme not in ("http", "https"):
        raise SystemExit(emit(error=f"solo http/https, no {scheme or 'vacío'}") or 2)
    dest_dir.mkdir(parents=True, exist_ok=True)
    base = safe_name(name or Path(urllib.parse.urlparse(url).path).name)
    part = dest_dir / (base + ".part")
    have = part.stat().st_size if part.exists() else 0
    final_name = name and safe_name(name)
    total = None
    marks = [25, 50, 75]
    attempt = 0
    t0 = time.monotonic()
    print(f"Descargando {url} -> {dest_dir}" + (f" (reanudo desde {human(have)})" if have else ""), flush=True)
    while True:
        attempt += 1
        headers = {"User-Agent": "Aura/1.0 (+linux)", "Accept-Encoding": "identity"}
        if have:
            headers["Range"] = f"bytes={have}-"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=READ_TIMEOUT) as r:
                status = r.status
                if not final_name:
                    final_name = disposition_name(r.headers.get("Content-Disposition"))
                    if not final_name:
                        final_name = safe_name(Path(urllib.parse.urlparse(r.geturl()).path).name or base)
                length = r.headers.get("Content-Length")
                length = int(length) if length and length.isdigit() else None
                if have and status == 200:  # the server ignored the Range: start again
                    have = 0
                    part.unlink(missing_ok=True)
                total = (have + length) if length is not None else None
                if max_bytes and total and total > max_bytes:
                    emit(error=f"demasiado grande: {human(total)} (límite {human(max_bytes)})")
                    raise SystemExit(3)
                marks = [m for m in marks if not total or have * 100 // total < m]
                with open(part, "ab") as f:
                    while True:
                        chunk = r.read(CHUNK)
                        if not chunk:
                            break
                        f.write(chunk)
                        have += len(chunk)
                        if max_bytes and have > max_bytes:
                            emit(error=f"pasó del límite de {human(max_bytes)}")
                            raise SystemExit(3)
                        if total:
                            pct = have * 100 // total
                            while marks and pct >= marks[0]:
                                emit(progress=marks.pop(0), bytes=have, total=total)
                if total and have < total:
                    raise ConnectionError(f"cortada en {human(have)} de {human(total)}")
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and have:  # nothing left to fetch: the .part is complete
                break
            if exc.code in (408, 429, 500, 502, 503, 504) and attempt <= RETRIES:
                time.sleep(min(2 ** attempt, 20))
                continue
            emit(error=f"HTTP {exc.code} {exc.reason}")
            raise SystemExit(4)
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            if attempt <= RETRIES:
                print(f"Reintento {attempt}/{RETRIES}: {exc}", flush=True)
                time.sleep(min(2 ** attempt, 20))
                continue
            emit(error=f"red: {getattr(exc, 'reason', exc)}")
            raise SystemExit(5)
    want = parse_sum(checksum)
    digest = None
    if want:
        algo, hexd = want
        try:
            digest = hash_file(part, algo)
        except ValueError:
            emit(error=f"algoritmo de suma desconocido: {algo}")
            raise SystemExit(6)
        if digest != hexd:
            bad = part.with_name(part.name + ".corrupta")
            part.replace(bad)
            emit(error=f"la suma {algo} no coincide (esperada {hexd[:12]}…, obtenida {digest[:12]}…)")
            raise SystemExit(7)
    final = unique(dest_dir / (final_name or base))
    part.replace(final)
    emit(progress=100, bytes=have, total=total or have)
    emit(done=str(final), bytes=have, secs=round(time.monotonic() - t0, 2), checksum=digest)
    print(f"Listo: {final} ({human(have)})", flush=True)
    return final


def _inside(root: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def unpack(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if tarfile.is_tarfile(archive):
        with tarfile.open(archive) as tf:
            tf.extractall(dest, filter="data")  # no absolute paths, no "..", no devices, no setuid
    elif zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                if not _inside(dest, dest / info.filename):
                    raise SystemExit(emit(error=f"ruta peligrosa en el zip: {info.filename}") or 8)
            zf.extractall(dest)
    else:
        emit(error="no es un .tar ni un .zip")
        raise SystemExit(8)


def fetch(url: str, kind: str, name: str, bin_dir: Path, opt_dir: Path, checksum: str | None,
          max_bytes: int | None) -> None:
    name = safe_name(name)
    tmp = opt_dir / ".aura-descargas"
    got = download(url, tmp, None, checksum, max_bytes)
    if kind == "appimage":
        bin_dir.mkdir(parents=True, exist_ok=True)
        target = bin_dir / (name if name.lower().endswith(".appimage") else name + ".AppImage")
        shutil.move(str(got), target)
        if sys.platform != "win32":  # Windows: no execute bit (ACLs decide); never run here either
            target.chmod(0o755)  # marked executable; never run here
        emit(installed=str(target))
        print(f"Instalado en {target}", flush=True)
    else:
        target = opt_dir / name
        if target.exists():
            target = unique(target)
        unpack(got, target)
        got.unlink(missing_ok=True)
        entries = list(target.iterdir())
        if len(entries) == 1 and entries[0].is_dir():  # a single top folder: flatten
            inner = entries[0]
            for e in inner.iterdir():
                shutil.move(str(e), target / e.name)
            inner.rmdir()
        emit(installed=str(target))
        print(f"Extraído en {target}", flush=True)


def run_job(argv: list[str], rc_path: Path, job_name: str, timeout: float, keep_children: bool) -> int:
    """Windows: what `timeout -k 5 N sh -c '"$@"; echo $? > rc'` does on Linux. Runs argv inside a named Job Object
    (Artemis opens it by name to stop the whole tree, also after she restarts), below normal priority, no window;
    stops the tree when the time limit passes even if Artemis is gone (rc 124); writes the exit code to rc_path;
    without keep_children, stops whatever the command left running in the job once it ends."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I leaves the script's folder out
    import subprocess
    import proc_win
    job = proc_win.Job(job_name, kill_on_close=not keep_children)
    try:
        p = proc_win.spawn(argv, job, stdin=subprocess.DEVNULL)
    except OSError as exc:
        print(f"no se pudo lanzar: {exc}", flush=True)
        rc = 127
    else:
        try:
            rc = p.wait(timeout)
        except subprocess.TimeoutExpired:
            print(f"Tiempo agotado ({timeout:g} s): paro el trabajo.", flush=True)
            job.terminate(124)
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                pass
            rc = 124
    if not keep_children:
        job.terminate(rc if rc else 1)  # leftovers of a finished command (no-op when nothing is left)
    tmp = rc_path.with_name(rc_path.name + ".tmp")
    try:
        tmp.write_text(f"{rc}\n")
        os.replace(tmp, rc_path)
    except OSError:
        pass
    job.close()  # keep_children: whatever it started keeps running, outside Artemis's reach (like `setsid ... &`)
    return rc


def main(argv: list[str]) -> int:
    if argv[:1] == ["exec"]:  # exec --rc F --job N --timeout S [--keep-children] -- argv...
        sep = argv.index("--")
        e = argparse.ArgumentParser(prog="rutinas_worker exec")
        e.add_argument("--rc", required=True)
        e.add_argument("--job", required=True)
        e.add_argument("--timeout", type=float, default=None)
        e.add_argument("--keep-children", action="store_true")
        o = e.parse_args(argv[1:sep])
        return run_job(argv[sep + 1:], Path(o.rc), o.job, o.timeout, o.keep_children)
    ap = argparse.ArgumentParser(prog="rutinas_worker")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download")
    d.add_argument("url")
    d.add_argument("--dir", required=True)
    d.add_argument("--name")
    d.add_argument("--sha256")
    d.add_argument("--max-bytes", type=int)
    f = sub.add_parser("fetch")
    f.add_argument("url")
    f.add_argument("--kind", choices=("appimage", "tar"), required=True)
    f.add_argument("--name", required=True)
    f.add_argument("--bin", required=True)
    f.add_argument("--opt", required=True)
    f.add_argument("--sha256")
    f.add_argument("--max-bytes", type=int)
    a = ap.parse_args(argv)
    if a.cmd == "download":
        download(a.url, Path(os.path.expanduser(a.dir)), a.name, a.sha256, a.max_bytes)
    else:
        fetch(a.url, a.kind, a.name, Path(os.path.expanduser(a.bin)), Path(os.path.expanduser(a.opt)), a.sha256,
              a.max_bytes)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
