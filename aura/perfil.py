"""Who made Aura and who uses this PC: data in ~/.config/aura/perfil.json, never names in the code.

    perfil.load() -> dict        {"empresa": str, "creadores": [{"nombre", "rol"}], "usuario": str}
    perfil.identidad() -> str    one prompt sentence: company, creators, and how to address whoever speaks
    perfil.nombres() -> list     people names (creators, user, personas.json) for the ear's vocabulary
"""
from __future__ import annotations

import json
from pathlib import Path

<<<<<<< nuestro
import rutas  # noqa: E402

DIR = rutas.CONFIG
=======
DIR = Path.home() / ".config" / "aura"
>>>>>>> linux
HOME_DIR = Path(__file__).resolve().parent.parent  # where she is installed (this file's checkout), never assumed
PATH = DIR / "perfil.json"
_cache: tuple[float, dict] = (-1.0, {})


def load() -> dict:
    global _cache
    try:
        mt = PATH.stat().st_mtime
    except OSError:
        return {"empresa": "", "creadores": [], "usuario": ""}
    if mt != _cache[0]:
        try:
            d = json.loads(PATH.read_text())
        except (OSError, ValueError):
            d = {}
        d.setdefault("empresa", "")
        d["creadores"] = [c for c in d.get("creadores") or [] if isinstance(c, dict) and c.get("nombre")]
        d.setdefault("usuario", "")
        _cache = (mt, d)
    return _cache[1]


def identidad() -> str:
    d = load()
    emp = d.get("empresa") or ""
    s = f"Eres Aura, asistente de escritorio{' de ' + emp if emp else ''}."
    if emp:
        s += f" Al presentarte di que eres de {emp}."
    if d["creadores"]:
        # the names are NOT in the prompt: a line telling the model «only when asked» was ignored (20/12,
        # she named them in every self-introduction). She looks them up only when asked: aura_diagnostico origen
        s += " Si te preguntan quién te creó o te dirige, míralo con aura_diagnostico que=origen."
    s += f" Tu propio proyecto (tu código) está en {HOME_DIR}."
    if d.get("usuario"):
        s += f" Quien usa este PC suele ser {d['usuario']}, pero otra persona puede hablarte."
    s += (" No supongas quién te habla: llama a alguien por su nombre solo si se presentó o lo sabes por tu"
          " memoria.")
    return s


def origen() -> str:
    """Who made her and who leads her (perfil.json), for the question «¿quién te creó?» only."""
    d = load()
    if not d["creadores"]:
        return "No tengo apuntado quién me creó."
    emp = d.get("empresa") or ""
    return ((f"Soy de {emp}. " if emp else "") + "Me hicieron: "
            + "; ".join(f"{c['nombre']} ({c.get('rol') or ''})".replace(" ()", "") for c in d["creadores"]) + ".")


def nombres() -> list[str]:
    d = load()
    out = [c["nombre"] for c in d["creadores"]]
    if d.get("usuario"):
        out.append(d["usuario"])
    try:
        out += json.loads((DIR / "personas.json").read_text()).get("personas") or []
    except (OSError, ValueError):
        pass
    seen, res = set(), []
    for n in out:
        if n and n.lower() not in seen:
            seen.add(n.lower())
            res.append(n)
    return res
