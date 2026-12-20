"""Download video/audio/images from web pages with the standard tools (no reinvented scraping).

    yt-dlp      video/audio from YouTube and ~1800 other sites, every quality; audio-only to mp3/m4a/opus
    gallery-dl  images and albums (Pinterest, Instagram, Reddit, X, Flickr, DeviantArt…)
    ffmpeg      merging/conversion (yt-dlp calls it)

Both live in ~/.local/bin, installed and kept current with `uv tool install|upgrade yt-dlp[default] gallery-dl`.
The tool `medios`: info (title, length, qualities), descargar (background: a rutina that tells her when it
ends). Files go to ~/Descargas (or `carpeta` if he asks). No API cost: everything runs on this PC.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

LOCAL_BIN = Path.home() / ".local" / "bin"


def _bin(name: str) -> str | None:
    p = LOCAL_BIN / name
    return str(p) if p.exists() else shutil.which(name)


def _dest(a: dict) -> Path:
    try:
        base = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        base = ""
    d = Path(os.path.expanduser(str(a.get("carpeta") or ""))) if a.get("carpeta") else \
        Path(base or Path.home() / "Downloads")  # Descargas itself; elsewhere only if he names a folder
    d.mkdir(parents=True, exist_ok=True)
    return d


def R(text: str, ok: bool = True, **kw) -> dict:
    return {"text": text, "ok": ok, **kw}


def _ytdlp_base() -> list[str]:
    y = _bin("yt-dlp")
    if not y:
        return []
    cmd = [y, "--no-playlist", "--no-warnings", "--restrict-filenames"]
    node = shutil.which("node") or next(iter(sorted((Path.home() / ".nvm/versions/node").glob("*/bin/node"))), None)
    if node:
        cmd += ["--js-runtimes", f"node:{node}"]
    ff = _bin("ffmpeg")
    if ff:
        cmd += ["--ffmpeg-location", ff]
    return cmd


def info(a: dict) -> dict:
    url = str(a.get("url") or "").strip()
    base = _ytdlp_base()
    if not url.startswith("http"):
        return R("Falta la url (la de la pestaña: navegador pestanas la da).", False)
    if not base:
        return R("Falta yt-dlp (uv tool install 'yt-dlp[default]').", False)
    try:
        p = subprocess.run(base + ["-J", url], capture_output=True, text=True, timeout=40)
    except subprocess.TimeoutExpired:
        return R("yt-dlp tardó demasiado en leer esa página.", False)
    if p.returncode != 0:
        return R(f"yt-dlp no reconoce esa página ({(p.stderr.strip().splitlines() or ['?'])[-1][:160]}). "
                 "Para imágenes prueba tipo=imagen (gallery-dl) o navegador descargar.", False)
    d = json.loads(p.stdout)
    hs = sorted({f.get("height") for f in d.get("formats") or [] if f.get("height") and f.get("vcodec") != "none"})
    aud = any(f.get("acodec") not in (None, "none") and f.get("vcodec") == "none" for f in d.get("formats") or [])
    dur = int(d.get("duration") or 0)
    return R(f"«{(d.get('title') or '')[:90]}» de {d.get('uploader') or d.get('extractor_key')}"
             + (f", {dur // 3600}:{dur % 3600 // 60:02d}:{dur % 60:02d}" if dur else "")
             + (f". Vídeo: {', '.join(f'{h}p' for h in hs)}" if hs else "")
             + (". Audio aparte: sí" if aud else ""))


def command(a: dict) -> tuple[list[str], str]:
    """(argv, what) for a download; argv empty = cannot."""
    url = str(a.get("url") or "").strip()
    tipo = str(a.get("tipo") or "video").lower()
    dest = _dest(a)
    if tipo.startswith("imag") or tipo in ("galeria", "album", "foto", "fotos"):
        g = _bin("gallery-dl")
        return ([g, "-d", str(dest), url] if g else []), "imágenes"
    base = _ytdlp_base()
    if not base:
        return [], ""
    out = ["-o", str(dest / "%(title).120B [%(id)s].%(ext)s"), "--newline", "--continue"]
    cal = str(a.get("calidad") or "mejor").lower().rstrip("p")
    if tipo.startswith("aud") or tipo in ("musica", "cancion", "mp3"):
        fmt = str(a.get("formato") or "mp3").lower()
        q = "0" if cal in ("mejor", "max", "alta", "") else ("5" if cal in ("media",) else cal if cal.isdigit() else "0")
        return base + out + ["-x", "--audio-format", fmt, "--audio-quality", q, url], f"audio {fmt}"
    h = cal if cal.isdigit() else ""
    sel = f"bv*[height<={h}]+ba/b[height<={h}]" if h else "bv*+ba/b"
    fmt = str(a.get("formato") or "mp4").lower()
    return base + out + ["-f", sel, "--merge-output-format", fmt, url], f"vídeo {h + 'p' if h else 'mejor calidad'}"


def _notify(kind: str, text: str, task=None) -> None:
    try:
        import rutinas
        fn = getattr(rutinas, "_NOTIFIER", None)
        if fn is not None:
            fn("descarga", kind, text, {"task": getattr(task, "id", task)})
    except Exception:  # noqa: BLE001
        pass


def _run(argv: list[str], what: str, dest: Path, task) -> None:
    """Background: the download runs to the end; she is told the file (or the error). Approval was already
    decided by the mode (tasks.classify -> "descarga"), never asked again here."""
    before = {p.name for p in dest.iterdir()} if dest.exists() else set()
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=6 * 3600)
        rc, err = p.returncode, (p.stderr.strip().splitlines() or [""])[-1]
    except (OSError, subprocess.TimeoutExpired) as exc:
        rc, err = 1, str(exc)
    new = sorted((x for x in dest.iterdir() if x.name not in before and not x.name.endswith((".part", ".ytdl"))),
                 key=lambda x: x.stat().st_mtime) if dest.exists() else []
    if rc == 0 and new:
        size = sum(x.stat().st_size for x in new if x.is_file()) / 1e6
        _notify("done", f"Descarga lista ({what}): {new[-1].name[:90]} en {dest} ({size:.1f} MB).", task)
    else:
        _notify("failed", f"La descarga ({what}) falló: {err[:160] or 'sin archivo'}.", task)


def descargar(a: dict) -> dict:
    url = str(a.get("url") or "").strip()
    if not url.startswith("http"):
        return R("Falta la url.", False)
    argv, what = command(a)
    if not argv:
        return R("Falta la herramienta (yt-dlp / gallery-dl).", False)
    dest = _dest(a)
    import threading
    threading.Thread(target=_run, args=(argv, what, dest, a.get("_task")), daemon=True, name="aura-medios").start()
    return R(f"Descargando {what} en segundo plano a {dest}; te aviso al acabar.")


def medios(a: dict) -> dict:
    acc = str(a.get("accion") or "descargar").lower()
    if acc.startswith("info") or acc.startswith("calidad") or acc == "formatos":
        return info(a)
    return descargar(a)


TOOLS = {
    "medios": (medios, "Baja vídeo/audio (YouTube y ~1800 webs, cualquier calidad, solo audio mp3) o imágenes/álbumes "
                       "de una url, en 2º plano. info = título y calidades.",
               None),
}


def register(desktop) -> None:
    P = getattr(desktop, "P", None)
    params = P(accion="?info|descargar", url="", tipo="?video|audio|imagen", calidad="?mejor|1080|720|480",
               formato="?mp4|mp3|m4a", carpeta="?") if P else None
    desktop.TOOLS["medios"] = (medios, TOOLS["medios"][1], params)
    getattr(desktop, "TOOL_CLASS", {})["medios"] = "read"  # no keyboard/mouse: runs in parallel
    ts = getattr(desktop, "THREAD_SAFE", None)
    if isinstance(ts, set):
        ts.add("medios")


def categoria(args: dict) -> str:
    acc = str((args or {}).get("accion") or "descargar").lower()
    return "lectura" if acc.startswith("info") or acc == "formatos" else "descarga"
