"""Guides: how to drive one particular app or page well, given to her only when that app is what she is working on.

A guide is a text file in guias/ (comes with her) or ~/.local/share/aura/guias/ (this person's own; it wins when both have the
same file name). Its first line says when it applies, as names or addresses:

    cuando: MiCad | localhost:47310
    …what to do, short: it is read by the model once per task that touches the app.

{AQUI} in the text becomes the guide's folder, for a helper script kept next to it. A second line may name a command that says
what changed in the app since the guide was written; what it prints goes at the end of the guide:

    al dia: python3 {AQUI}/novedades.py

It should answer at once when nothing changed; when it needs longer it goes on alone and what it says is given the next time. Anybody can write one (she too, with her file tools): nothing to register, nothing to restart.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import threading
import unicodedata

AQUI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guias")
MAX = 9000  # characters: more than this is a manual, and it is paid (cached after the first time) on every step
_leidas: dict[str, tuple[float, list, str]] = {}  # path -> (mtime, names, text)
_orden: dict[str, str] = {}  # file name -> its «al dia» command
_dijo: dict[str, str] = {}  # that command -> the last thing it printed
ESPERA = 0.6  # seconds the task waits for it
LIMITE = 90  # and those it may take by itself


def suyas() -> str:
    return os.environ.get("AURA_GUIAS") or os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "aura", "guias")


def _llano(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFD", str(s)) if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", s)


def todas() -> dict[str, tuple[list, str]]:
    """{file name: (names, text)}; files are read again only when they change."""
    out = {}
    for d in (AQUI, suyas()):
        try:
            fs = sorted(f for f in os.listdir(d) if f.endswith(".md"))
        except OSError:
            continue
        for f in fs:
            p = os.path.join(d, f)
            try:
                m = os.stat(p).st_mtime
                if p not in _leidas or _leidas[p][0] != m:
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        cab, _, cuerpo = fh.read(4 * MAX).partition("\n")
                    k, _, v = cab.partition(":")
                    nombres = [_llano(x).strip() for x in v.split("|") if len(x.strip()) > 2] if _llano(k).strip() == "cuando" else []
                    k, _, o = cuerpo.lstrip().partition("\n")[0].partition(":")
                    if _llano(k).strip() == "al dia":
                        cuerpo = cuerpo.lstrip().partition("\n")[2]
                        _orden[f] = o.strip().replace("{AQUI}", shlex.quote(d))
                    else:
                        _orden.pop(f, None)
                    _leidas[p] = (m, nombres, cuerpo.strip().replace("{AQUI}", d)[:MAX])
            except OSError:
                continue
            if _leidas[p][1]:
                out[f] = _leidas[p][1:]
    return out


def _al_dia(orden: str) -> str:
    """What the guide's own command says of the app as it is today."""
    hecho = threading.Event()

    def corre():
        try:
            r = subprocess.run(shlex.split(orden), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=LIMITE)
            if r.returncode == 0:
                _dijo[orden] = r.stdout.strip()[:1500]
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        hecho.set()

    threading.Thread(target=corre, daemon=True).start()
    hecho.wait(ESPERA)
    return _dijo.get(orden, "")


def para(donde: str, dadas: set) -> str:
    """The guides whose app is named in `donde` (his words, the window in front, a page's title and address) and were not
    given yet in this task (`dadas`, updated)."""
    t, out = _llano(donde), []
    for f, (nombres, cuerpo) in todas().items():
        if f not in dadas and any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", t) for n in nombres):
            dadas.add(f)
            hoy = _al_dia(_orden[f]) if f in _orden else ""
            out.append(f"[Guía para {nombres[0]}: síguela]\n{cuerpo}" + (f"\n{hoy}" if hoy else ""))
    return "\n\n".join(out)
