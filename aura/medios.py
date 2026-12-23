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
        try:
            n = max(1, int(a.get("n") or TOPE_GALERIA))
        except (TypeError, ValueError):
            n = TOPE_GALERIA
        # a board has thousands: up to n; a site that says «too many» is not waited for minutes, what came is told
        return ([g, "-D", str(dest), "--range", f"1-{n}", "-R", "1", "-o", "sleep-429=15", url] if g else []), f"imágenes, {n} como mucho"
    base = _ytdlp_base()
    if not base:
        return [], ""
    # a bare stream has no title of its own: the page's one
    name = str(a.get("nombre") or "").replace("/", "-").replace("%", "%%").strip(". ")[:100]
    out = ["-o", str(dest / ((name or "%(title).120B") + " [%(id)s].%(ext)s")), "--continue", "--print", "after_move:filepath"]
    cal = str(a.get("calidad") or "mejor").lower().rstrip("p")
    if tipo.startswith("aud") or tipo in ("musica", "cancion", "mp3"):
        fmt = str(a.get("formato") or "mp3").lower()
        q = "0" if cal in ("mejor", "max", "alta", "") else ("5" if cal in ("media",) else cal if cal.isdigit() else "0")
        return base + out + ["-x", "--audio-format", fmt, "--audio-quality", q, url], f"audio {fmt}"
    h = cal if cal.isdigit() else ""
    sel = f"bv*[height<={h}]+ba/b[height<={h}]" if h else "bv*+ba/b"
    fmt = str(a.get("formato") or "mp4").lower()
    return base + out + ["-f", sel, "--merge-output-format", fmt, url], f"vídeo, {'hasta ' + h + 'p' if h else 'mejor calidad'}"


def _notify(kind: str, text: str, task=None) -> None:
    try:
        import rutinas
        fn = getattr(rutinas, "_NOTIFIER", None)
        if fn is not None:
            fn("descarga", kind, text, {"task": getattr(task, "id", task)})
    except Exception:  # noqa: BLE001
        pass


def peso(n: float) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"


TOPE_GALERIA = 50
TIEMPO_GALERIA = 300
FIRMAS = ((b"\x89PNG", "PNG"), (b"\xff\xd8\xff", "JPEG"), (b"GIF8", "GIF"), (b"%PDF", "PDF"), (b"PK\x03\x04", "ZIP u Office"),
          (b"\x1a\x45\xdf\xa3", "WebM/MKV"), (b"OggS", "Ogg"), (b"ID3", "MP3"), (b"BM", "BMP"))


def que_es(head: bytes) -> str:
    """What a file really is, by its first bytes (its name and the server may lie)."""
    if head[:4] == b"RIFF":
        return {b"WEBP": "WebP", b"WAVE": "WAV", b"AVI ": "AVI"}.get(head[8:12], "RIFF")
    if head[4:8] == b"ftyp":
        return "AVIF" if head[8:12] in (b"avif", b"avis") else "HEIC" if head[8:11] == b"hei" else "MP4"
    s = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if s.startswith((b"<!doctype html", b"<html", b"<head", b"<body")):
        return "HTML"
    if b"<svg" in s[:400]:
        return "SVG"
    return next((k for f, k in FIRMAS if head.startswith(f)), "")


def comprobar(path: str, media: bool) -> tuple[bool, str]:
    """(is it there and what was asked for, «152 KB, PNG 320x240»). A web page saved as a picture is deleted."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            k = que_es(f.read(512))
    except OSError:
        return False, "el navegador dijo que lo bajó, pero el archivo no está en el disco"
    if not size or media and k == "HTML":
        os.unlink(path)
        return False, "lo que llegó " + ("está vacío" if not size else "es una página web, no una imagen ni un vídeo") + ": lo borré"
    dims = ""
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        i = GdkPixbuf.Pixbuf.get_file_info(path) if k in ("PNG", "JPEG", "GIF", "WebP", "AVIF", "BMP") else (None,)
        dims = f" {i[1]}x{i[2]}" if i[0] else ""
    except Exception:  # noqa: BLE001  (only a detail)
        pass
    return True, peso(size) + (f", {k}{dims}" if k else "")


def _libre(d: Path, name: str) -> Path:
    p, i = d / name, 1
    while p.exists():
        p, i = d / f"{Path(name).stem} ({i}){Path(name).suffix}", i + 1
    return p


def directo(url: str, pagina: str, a: dict, nombre: str = "", tope: float = 200e6) -> tuple[str, str]:
    """A plain file by its address saying which page it comes from (servers that refuse a picture asked from outside
    its page). No session. -> (path, why not)."""
    import re
    import urllib.error
    import urllib.parse
    import urllib.request
    try:
        q = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/156 Safari/537.36",
                                                 "Referer": pagina, "Accept": "image/*,video/*,*/*;q=0.8"})
        with urllib.request.urlopen(q, timeout=12) as r:  # noqa: S310  (http/https only: the caller checks)
            ct, head = r.headers.get_content_type(), r.read(512)
            k = que_es(head)
            if k == "HTML" or ct == "text/html":
                return "", "el servidor dio una página web en su lugar"
            name = nombre or urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1]) or "aura"
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", name).lstrip(".")[:90] or "aura"
            if "." not in name[-6:]:
                name += {"PNG": ".png", "JPEG": ".jpg", "GIF": ".gif", "WebP": ".webp", "AVIF": ".avif", "SVG": ".svg", "MP4": ".mp4", "WebM/MKV": ".webm"}.get(k, "")
            p = _libre(_dest(a), name)
            n = len(head)
            with open(p, "wb") as f:
                f.write(head)
                while (b := r.read(1 << 18)) and n <= tope:
                    n += f.write(b)
        if n > tope:
            p.unlink()
            return "", "es demasiado grande para esta vía"
        return str(p), ""
    except urllib.error.HTTPError as exc:
        return "", f"sin la sesión tampoco (HTTP {exc.code})"
    except (OSError, ValueError) as exc:
        return "", f"sin conexión con ese servidor ({type(exc).__name__})"


def _archivos(salida: str) -> list[Path]:
    """The files a tool says it left (one path per line; gallery-dl marks with «# » the ones that were already there)."""
    ps = [Path(ln[2:] if ln.startswith("# ") else ln) for ln in salida.splitlines() if ln.lstrip("# ").startswith("/")]
    return [p for p in dict.fromkeys(ps) if p.is_file()]


def _run(argvs: list[list[str]], what: str, dest: Path, task) -> None:
    """Background: the download runs to the end; she is told the file (or the error). Approval was already
    decided by the mode (tasks.classify -> "descarga"), never asked again here."""
    err = ""
    for argv in argvs:  # the page, then the player inside it, then its stream
        rc = 1
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=TIEMPO_GALERIA if "gallery-dl" in argv[0] else 6 * 3600)
            new, e, rc = _archivos(p.stdout), (p.stderr.strip().splitlines() or [""])[-1], p.returncode
        except subprocess.TimeoutExpired as exc:  # what came until now is his
            new, e = _archivos((exc.stdout or b"").decode(errors="replace")), "el sitio va muy lento o frena las descargas"
        except OSError as exc:
            new, e = [], str(exc)
        if new:
            size = peso(sum(x.stat().st_size for x in new))
            falta = f" Algo faltó: {e[:120]}" if rc else ""
            _notify("done", f"Descarga lista ({what}): " + (f"{len(new)} archivos, " if len(new) > 1 else "") + f"{new[-1].name[:90]} en {new[-1].parent} ({size}).{falta}", task)
            return
        err = e if "DRM" in e or not err else err
    _notify("failed", f"La descarga ({what}) falló: {err[:160] or 'sin archivo'}.", task)


def descargar(a: dict) -> dict:
    url = str(a.get("url") or "").strip()
    if not url.startswith("http"):
        return R("Falta la url.", False)
    argv, what = command(a)
    argvs = [argv, *(command({**a, "url": u, "nombre": a.get("nombre") or a.get("titulo")})[0] for u in a.get("alternas") or [])]
    if not argv:
        return R("Falta la herramienta (yt-dlp / gallery-dl).", False)
    dest = _dest(a)
    import threading
    threading.Thread(target=_run, args=(argvs, what, dest, a.get("_task")), daemon=True, name="aura-medios").start()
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
