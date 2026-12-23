"""Where Artemis keeps things on each system. Stdlib only; every module takes its folders from here.

               Linux (XDG)                 Windows                         macOS
    CONFIG     ~/.config/aura              %APPDATA%\\Aura                  ~/Library/Application Support/Aura
    DATA       ~/.local/share/aura         %LOCALAPPDATA%\\Aura             ~/Library/Application Support/Aura
    CACHE      ~/.cache/aura               %LOCALAPPDATA%\\Aura\\cache       ~/Library/Caches/Aura
    MODELS     DATA/models
    RUN        $XDG_RUNTIME_DIR or /tmp    %LOCALAPPDATA%\\Aura\\run         $TMPDIR
The XDG variables are honoured on Linux, as before. Nothing is created here: callers mkdir what they write.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
LINUX = not (WINDOWS or MACOS)
HOME = Path.home()
CODE = Path(__file__).resolve().parent  # aura/
ROOT = CODE.parent


def _env_dir(name: str, default: Path) -> Path:
    v = os.environ.get(name)
    return Path(v) if v else default


if WINDOWS:
    CONFIG = _env_dir("APPDATA", HOME / "AppData" / "Roaming") / "Aura"
    DATA = _env_dir("LOCALAPPDATA", HOME / "AppData" / "Local") / "Aura"
    CACHE = DATA / "cache"
    RUN = DATA / "run"
elif MACOS:
    CONFIG = HOME / "Library" / "Application Support" / "Aura"
    DATA = CONFIG
    CACHE = HOME / "Library" / "Caches" / "Aura"
    RUN = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
else:
    CONFIG = _env_dir("XDG_CONFIG_HOME", HOME / ".config") / "aura"
    DATA = _env_dir("XDG_DATA_HOME", HOME / ".local" / "share") / "aura"
    CACHE = _env_dir("XDG_CACHE_HOME", HOME / ".cache") / "aura"
    _xrd = os.environ.get("XDG_RUNTIME_DIR")
    RUN = Path(_xrd) if _xrd and os.path.isdir(_xrd) else Path("/tmp")

MODELS = DATA / "models"

# The Python that runs the app (the system one with PyGObject on Linux; this one elsewhere) and the project's venv
# (the local models: ear, embeddings).
SYS_PY = "/usr/bin/python3" if LINUX and os.path.exists("/usr/bin/python3") else sys.executable
VENV = ROOT / ".venv"
VENV_PY = VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")


def config(*parts: str) -> Path:
    return CONFIG.joinpath(*parts)


def data(*parts: str) -> Path:
    return DATA.joinpath(*parts)


def cache(*parts: str) -> Path:
    return CACHE.joinpath(*parts)


def model(*parts: str) -> Path:
    return MODELS.joinpath(*parts)
