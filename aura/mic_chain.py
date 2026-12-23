"""Artemis's mic chain, with knobs that act at once.

    USB mic -> echo-cancel (WebRTC: Artemis's own voice out, light noise cleaning, automatic gain) = "aura_mic"
            -> neural noise suppressor (DeepFilterNet; RNNoise when it is missing)
            -> noise gate (LSP Gate: what is quieter than the threshold is cut: the TV, people farther away)
            = "aura_voz" -> the ear

A noise suppressor keeps anything that sounds like a voice, a TV or a video included; the gate is what
cuts a voice that is not close to the mic, by its level. Every knob is set LIVE on the running filter with
pw-cli: no reload, no gap. The mic's own gain is the source volume (pactl): also live.

Plugins (in ~/.local/share/aura/ladspa/): DeepFilterNet LADSPA (MIT/Apache-2.0, Rikorose/DeepFilterNet),
LSP Plugins (LGPL-3), werman/noise-suppression-for-voice RNNoise (GPL-3). `python3 mic_chain.py instalar`
(install.sh runs it) downloads the first two from their GitHub releases (pinned versions; LSP comes as .7z: `7z`).
Linux only: Windows runs the same suppressor and gate inside the ear (supresor.py), with these same settings keys.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rutas  # noqa: E402

LADSPA = rutas.data("ladspa")
RNNOISE = LADSPA / "librnnoise_ladspa.so"
DEEPFILTER = LADSPA / "libdeep_filter_ladspa.so"
LSP = LADSPA / "lsp-plugins-ladspa.so"
PLUGIN = RNNOISE  # kept for older callers
CONF = rutas.data("pw", "aura-rnnoise.conf")
SOURCE = "aura_voz"          # what the ear hears when the chain is on
INPUT = "aura_voz.entrada"
UPSTREAM = "aura_mic"        # the echo-cancelled mic
GATE = "http://lsp-plug.in/plugins/ladspa/gate_mono"

# Ajustes keys -> defaults. All live.
DEFAULTS = {
    "mic.supresor": 85,           # % strength of the suppressor
    "mic.rn_gracia": 300,         # ms the RNNoise voice detector stays open (only with RNNoise)
    "mic.puerta": True,           # the gate is on
    "mic.puerta_umbral": -24,     # dBFS: quieter than this is cut (-32 let the TV through: 20/12)
    "mic.puerta_ataque": 5,       # ms to open
    "mic.puerta_mantener": 250,   # ms it stays open after the voice drops
    "mic.puerta_soltar": 300,     # ms to close
    "mic.puerta_reduccion": 60,   # dB lower for what is cut
    "mic.ganancia": 100,
}
LIVE_KEYS = tuple(k for k in DEFAULTS if k != "mic.ganancia")
# Windows (supresor.py, inside the ear, after the system's voice processor): measured on his saved Windows turns
# (21/12), Canary got WORSE with DeepFilterNet at 85 (word errors 44 % -> 68 %, empty texts 6 -> 14 of 30) and the
# -24 dB gate silenced all his quieter turns (his level there goes from -14 to -56 dBFS with the Windows mic gain).
# So with that processor both start off; he can turn them on in Ajustes (intensity 15 was about neutral).
# Since 21/12 Windows runs WebRTC like Linux (aec_webrtc.py: its gain brings his voice to the level the gate
# expects), and then the Linux values apply; WINDOWS_DEFAULTS only with mic.motor = "windows".
WINDOWS_DEFAULTS = {"mic.supresor": 0, "mic.puerta": False}
# Windows with WebRTC: the gate's -24 dBFS was tuned for his USB mic at home (Linux). His laptop's array mic
# brings his voice at about -26 dBFS (median, after WebRTC's gain; quiet phrases -35): -24 cut most of it and he
# heard himself chopped (21/12 08:43-08:52, up to 3.6 s of a 12 s turn gated). -45 passes his voice, cuts the hiss.
WINDOWS_WEBRTC_DEFAULTS = {"mic.puerta_umbral": -45}


def defaults(platform: str | None = None, motor: str = "webrtc") -> dict:
    """This system's defaults for the mic.* keys: the PipeWire chain he tuned on Linux, also on Windows with the
    WebRTC processor; off with Windows' own voice processor (see above)."""
    out = dict(DEFAULTS)
    if (platform or sys.platform) == "win32":
        out.update(WINDOWS_DEFAULTS if motor == "windows" else WINDOWS_WEBRTC_DEFAULTS)
    return out


def available() -> bool:
    return DEEPFILTER.is_file() or RNNOISE.is_file()


def engine() -> str:
    return "deepfilter" if DEEPFILTER.is_file() else ("rnnoise" if RNNOISE.is_file() else "")


def _db_to_g(db: float) -> float:
    return 10 ** (float(db) / 20.0)


def _get(settings: dict, key: str):
    v = settings.get(key)
    return DEFAULTS[key] if v is None else v


def controls(settings: dict, eng: str | None = None) -> dict:
    """{"node:Control name": value} for every knob, from the settings."""
    eng = eng or engine()
    out = {}
    strength = max(0.0, min(100.0, float(_get(settings, "mic.supresor"))))
    if eng == "deepfilter":
        out["dn:Attenuation Limit (dB)"] = strength  # 0 = no cleaning, 100 = everything that is not voice
    elif eng == "rnnoise":
        out["dn:VAD Threshold (%)"] = min(99.0, strength)
        out["dn:VAD Grace Period (ms)"] = float(_get(settings, "mic.rn_gracia"))
    if LSP.is_file():
        out["gate:Bypass"] = 0.0 if _get(settings, "mic.puerta") else 1.0
        out["gate:Curve threshold (G)"] = min(1.0, _db_to_g(_get(settings, "mic.puerta_umbral")))
        out["gate:Attack (ms)"] = float(_get(settings, "mic.puerta_ataque"))
        out["gate:Hold time (ms)"] = float(_get(settings, "mic.puerta_mantener"))
        out["gate:Release (ms)"] = float(_get(settings, "mic.puerta_soltar"))
        out["gate:Reduction (G)"] = _db_to_g(-abs(float(_get(settings, "mic.puerta_reduccion"))))
    return out


def _conf(settings: dict) -> str:
    eng = engine()
    ctl = controls(settings, eng)

    def block(prefix: str, fixed: dict | None = None) -> str:
        items = dict(fixed or {})
        items.update({k.split(":", 1)[1]: v for k, v in ctl.items() if k.startswith(prefix + ":")})
        return " ".join(f'"{k}" {float(v):.6f}' for k, v in items.items())

    nodes = []
    if eng == "deepfilter":
        nodes.append(f'{{ type = ladspa name = dn plugin = "{DEEPFILTER}" label = deep_filter_mono\n'
                     f'  control = {{ {block("dn")} }} }}')
        dn_in, dn_out = "dn:Audio In", "dn:Audio Out"
    else:
        nodes.append(f'{{ type = ladspa name = dn plugin = "{RNNOISE}" label = noise_suppressor_mono\n'
                     f'  control = {{ {block("dn", {"Retroactive VAD Grace (ms)": 0.0})} }} }}')
        dn_in, dn_out = "dn:Input", "dn:Output"
    links, out = "", dn_out
    if LSP.is_file():
        fixed = {"Curve zone size (G)": 0.5, "Hysteresis": 0.0, "Input gain (G)": 1.0, "Output gain (G)": 1.0,
                 "Makeup gain (G)": 1.0, "Dry gain (G)": 0.0, "Wet gain (G)": 1.0, "Dry/Wet balance (%)": 100.0}
        nodes.append(f'{{ type = ladspa name = gate plugin = "{LSP}" label = "{GATE}"\n'
                     f'  control = {{ {block("gate", fixed)} }} }}')
        links = f'links = [ {{ output = "{dn_out}" input = "gate:Input" }} ]'
        out = "gate:Output"
    return f"""context.properties = {{ log.level = 0 }}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt args = {{ }} flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "Artemis-voz-limpia"
            media.name       = "Artemis-voz-limpia"
            filter.graph = {{
                nodes = [
                    {chr(10).join(nodes)}
                ]
                {links}
                inputs = [ "{dn_in}" ]
                outputs = [ "{out}" ]
            }}
            audio.rate = 48000
            audio.position = [ MONO ]
            capture.props = {{
                node.name = "{INPUT}"
                node.passive = true
                target.object = "{UPSTREAM}"
                stream.dont-remix = true
            }}
            playback.props = {{
                node.name = "{SOURCE}"
                node.description = "Artemis-voz-limpia"
                media.class = Audio/Source
            }}
        }}
    }}
]
"""


class Chain:
    """The filter process (suppressor + gate). start() waits until its source exists (or gives up)."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, settings: dict, timeout: float = 4.0) -> bool:
        if not available():
            return False
        self.stop()
        _kill_strays()
        CONF.parent.mkdir(parents=True, exist_ok=True)
        CONF.write_text(_conf(settings))
        try:
            self.proc = subprocess.Popen(["pipewire", "-c", str(CONF)], stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            self.proc = None
            return False
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if not self.running():
                return False
            if _node_id(SOURCE) is not None:
                return True
            time.sleep(0.1)
        return False

    def stop(self) -> None:
        if self.running():
            self.proc.terminate()
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def set(self, settings: dict, keys=None) -> bool:
        """Change knobs on the running filter, at once (pw-cli set-param on the filter node)."""
        ctl = controls(settings)
        if keys is not None:
            want = set()
            for k in keys:
                want |= {c for c in ctl if _KEY_CONTROLS.get(k, ()) and c.split(":", 1)[1] in _KEY_CONTROLS[k]}
            ctl = {c: v for c, v in ctl.items() if c in want}
        nid = _node_id(INPUT)
        if not ctl or nid is None:
            return False
        params = " ".join(f'"{c}" {float(v):.6f}' for c, v in ctl.items())
        r = subprocess.run(["pw-cli", "set-param", str(nid), "Props", "{ params = [ " + params + " ] }"],
                           capture_output=True, text=True, timeout=5)
        return r.returncode == 0


_KEY_CONTROLS = {
    "mic.supresor": ("Attenuation Limit (dB)", "VAD Threshold (%)"),
    "mic.rn_gracia": ("VAD Grace Period (ms)",),
    "mic.puerta": ("Bypass",),
    "mic.puerta_umbral": ("Curve threshold (G)",),
    "mic.puerta_ataque": ("Attack (ms)",),
    "mic.puerta_mantener": ("Hold time (ms)",),
    "mic.puerta_soltar": ("Release (ms)",),
    "mic.puerta_reduccion": ("Reduction (G)",),
}


def _kill_strays() -> None:
    """An RNNoise filter left by a crashed Artemis (same config file): only ours, by its exact command line."""
    try:
        out = subprocess.run(["pgrep", "-f", f"pipewire -c {CONF}"], capture_output=True, text=True,
                             timeout=3).stdout.split()
        for pid in out:
            if int(pid) != os.getpid():
                os.kill(int(pid), 15)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass


def _node_id(name: str) -> int | None:
    try:
        dump = json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=5).stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    for o in dump:
        props = ((o.get("info") or {}).get("props") or {})
        if o.get("type", "").endswith(":Node") and props.get("node.name") == name:
            return o.get("id")
    return None


def mic_master() -> str:
    """The real mic under Artemis's chain (its volume is the gain knob)."""
    try:
        return subprocess.run(["pactl", "get-default-source"], capture_output=True, text=True,
                              timeout=3).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def set_gain(percent: int) -> bool:
    """The mic's volume (Ajustes «Volumen del micrófono»). Linux: the real source in PulseAudio/PipeWire (up to 150 %).
    Windows: the default microphone's endpoint volume up to 100 %; above that the ear adds the rest in software
    before the gate (supresor.Cadena, the same `mic.ganancia` key)."""
    if sys.platform == "win32":
        import system_tools_windows
        return system_tools_windows.mic_volume_set(min(100, int(percent)))
    src = mic_master()
    if not src or src.startswith(("aura_", UPSTREAM)):
        return False
    r = subprocess.run(["pactl", "set-source-volume", src, f"{int(percent)}%"], capture_output=True, timeout=3)
    return r.returncode == 0


def get_gain() -> int | None:
    if sys.platform == "win32":  # the endpoint's own %, at most 100 (the software part is in settings)
        import system_tools_windows
        return system_tools_windows.mic_volume_get()
    src = mic_master()
    try:
        out = subprocess.run(["pactl", "get-source-volume", src], capture_output=True, text=True, timeout=3).stdout
        return int(out.split("/")[1].strip().rstrip("%"))
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


# Pinned releases (bumped deliberately, like pyproject.toml): what install.sh downloads.
RELEASES = {
    "deepfilter": ("https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/"
                   "libdeep_filter_ladspa-0.5.6-x86_64-unknown-linux-gnu.so", DEEPFILTER),
    "lsp": ("https://github.com/lsp-plugins/lsp-plugins/releases/download/1.2.38/"
            "lsp-plugins-1.2.38-Linux-x86_64.7z", LSP),
}


def instalar(force: bool = False) -> list[str]:
    """Download DeepFilterNet's LADSPA and LSP Plugins' LADSPA (their GitHub releases) into LADSPA. A plugin that
    is already there is kept (force: download again). LSP comes as .7z: without `7z` it is skipped and said."""
    done = []
    LADSPA.mkdir(parents=True, exist_ok=True)
    for name, (url, dest) in RELEASES.items():
        if dest.is_file() and dest.stat().st_size > 0 and not force:
            done.append(f"{name}: ya estaba")
            continue
        seven = shutil.which("7z") or shutil.which("7za")
        if url.endswith(".7z") and not seven:
            done.append(f"{name}: falta 7z (sudo apt install 7zip); sin la puerta de ruido por ahora")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / url.rsplit("/", 1)[1]
            urllib.request.urlretrieve(url, f)
            if f.suffix == ".7z":
                subprocess.run([seven, "x", "-y", f"-o{tmp}/x", str(f)], check=True, capture_output=True)
                f = next(Path(tmp, "x").rglob("lsp-plugins-ladspa.so"))
            shutil.copy2(f, dest.with_suffix(".tmp"))
            os.replace(dest.with_suffix(".tmp"), dest)
        done.append(f"{name}: {url.rsplit('/', 1)[1]}")
    return done


if __name__ == "__main__":
    if sys.argv[1:2] == ["instalar"]:
        print("\n".join(instalar(force="--forzar" in sys.argv)))
    elif sys.argv[1:2] == ["conf"]:
        print(_conf({}))
