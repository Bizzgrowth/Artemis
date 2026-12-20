"""Aura's mic chain, with knobs that act at once.

    USB mic -> echo-cancel (WebRTC: Aura's own voice out, light noise cleaning, automatic gain) = "aura_mic"
            -> RNNoise (neural noise suppressor, LADSPA, in its own PipeWire filter-chain process) = "aura_voz"
            -> the ear

The RNNoise knobs (how strict it is about what counts as voice, how long it stays open after a word) are set
LIVE on the running filter with pw-cli: no reload, no gap. The mic's own gain is the source volume (pactl):
also live. Only the WebRTC switches (echo cancellation, voice enhancement) need the echo-cancel module reloaded.

The plugin is werman/noise-suppression-for-voice (GPL-3), installed at ~/.local/share/aura/ladspa/.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

PLUGIN = Path.home() / ".local/share/aura/ladspa/librnnoise_ladspa.so"
CONF = Path.home() / ".local/share/aura/pw/aura-rnnoise.conf"
SOURCE = "aura_voz"          # what the ear hears when the suppressor is on
INPUT = "aura_voz.entrada"
UPSTREAM = "aura_mic"        # the echo-cancelled mic
CONTROLS = {"umbral": "VAD Threshold (%)", "gracia": "VAD Grace Period (ms)"}
DEFAULTS = {"mic.rn_umbral": 85, "mic.rn_gracia": 300, "mic.ganancia": 100}


def available() -> bool:
    return PLUGIN.is_file()


def _conf(umbral: float, gracia: float) -> str:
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
            node.description = "Aura-voz-limpia"
            media.name       = "Aura-voz-limpia"
            filter.graph = {{
                nodes = [
                    {{
                        type   = ladspa
                        name   = rn
                        plugin = "{PLUGIN}"
                        label  = noise_suppressor_mono
                        control = {{
                            "VAD Threshold (%)" {float(umbral):.1f}
                            "VAD Grace Period (ms)" {float(gracia):.1f}
                            "Retroactive VAD Grace (ms)" 0.0
                        }}
                    }}
                ]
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
                node.description = "Aura-voz-limpia"
                media.class = Audio/Source
            }}
        }}
    }}
]
"""


class Chain:
    """The RNNoise filter process. start() waits until its source exists (or gives up)."""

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
        CONF.write_text(_conf(settings.get("mic.rn_umbral", DEFAULTS["mic.rn_umbral"]),
                              settings.get("mic.rn_gracia", DEFAULTS["mic.rn_gracia"])))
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

    def set(self, umbral: float | None = None, gracia: float | None = None) -> bool:
        """Change a knob on the running filter, at once (pw-cli set-param on the filter node)."""
        params = []
        if umbral is not None:
            params += [f'"rn:{CONTROLS["umbral"]}"', f"{float(umbral):.1f}"]
        if gracia is not None:
            params += [f'"rn:{CONTROLS["gracia"]}"', f"{float(gracia):.1f}"]
        nid = _node_id(INPUT)
        if not params or nid is None:
            return False
        r = subprocess.run(["pw-cli", "set-param", str(nid), "Props", "{ params = [ " + " ".join(params) + " ] }"],
                           capture_output=True, text=True, timeout=5)
        return r.returncode == 0


def _kill_strays() -> None:
    """An RNNoise filter left by a crashed Aura (same config file): only ours, by its exact command line."""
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
    """The real mic under Aura's chain (its volume is the gain knob)."""
    try:
        return subprocess.run(["pactl", "get-default-source"], capture_output=True, text=True,
                              timeout=3).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def set_gain(percent: int) -> bool:
    src = mic_master()
    if not src or src.startswith(("aura_", UPSTREAM)):
        return False
    r = subprocess.run(["pactl", "set-source-volume", src, f"{int(percent)}%"], capture_output=True, timeout=3)
    return r.returncode == 0


def get_gain() -> int | None:
    src = mic_master()
    try:
        out = subprocess.run(["pactl", "get-source-volume", src], capture_output=True, text=True, timeout=3).stdout
        return int(out.split("/")[1].strip().rstrip("%"))
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None
