"""A sound server of its own for tests: PipeWire + pipewire-pulse + WirePlumber in the private XDG_RUNTIME_DIR of
aislado.sh, with one null sink and no driver for real hardware (the ALSA/Bluetooth plugins are not even mapped), so
nothing is heard and his sound is never touched. encender() -> [processes]; apagar(them)."""
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

CONF = """context.properties = { core.daemon = true core.name = pipewire-0 default.clock.rate = 48000 }
context.spa-libs = { audio.convert.* = audioconvert/libspa-audioconvert support.* = support/libspa-support }
context.modules = [
  { name = libpipewire-module-protocol-native } { name = libpipewire-module-metadata }
  { name = libpipewire-module-spa-node-factory } { name = libpipewire-module-client-node }
  { name = libpipewire-module-client-device } { name = libpipewire-module-access  }
  { name = libpipewire-module-adapter } { name = libpipewire-module-link-factory }
  { name = libpipewire-module-session-manager } ]
context.objects = [
  { factory = spa-node-factory args = { factory.name = support.node.driver node.name = Dummy-Driver node.group = pipewire.dummy priority.driver = 20000 } }
  { factory = adapter args = { factory.name = support.null-audio-sink node.name = "nulo" node.description = "Nulo" media.class = "Audio/Sink" audio.position = "FL,FR" object.linger = true } } ]
"""


def encender() -> list:
    run = Path(os.environ["XDG_RUNTIME_DIR"])
    assert str(run).startswith("/tmp/aura-"), "only inside aislado.sh: never his own sound server"
    os.environ.pop("PULSE_SERVER", None)
    d = run / "sonido"
    wp = d / "wp"
    wp.mkdir(parents=True)
    (d / "pipewire.conf").write_text(CONF)
    src = Path("/usr/share/wireplumber")
    for n in ("main.lua.d", "policy.lua.d", "common", "scripts"):
        shutil.copytree(src / n, wp / n)
    for p in (wp / "main.lua.d").glob("*"):
        if any(k in p.name for k in ("alsa", "v4l2", "libcamera")):
            p.unlink()
    (wp / "main.lua.d" / "90-enable-all.lua").write_text("load_module(\"metadata\")\ndefault_access.enable()\ndevice_defaults.enable()\nstream_defaults.enable()\nload_script(\"sm-objects.lua\")\n")
    t = (src / "wireplumber.conf").read_text()
    t = "\n".join(ln for ln in t.splitlines() if not any(k in ln for k in ("api.alsa", "api.bluez5", "api.v4l2", "api.libcamera", "bluetooth.lua")))
    (wp / "wireplumber.conf").write_text(t)
    env = {**os.environ, "WIREPLUMBER_CONFIG_DIR": str(wp), "WIREPLUMBER_DATA_DIR": str(wp), "XDG_STATE_HOME": str(d / "state"),
           "PIPEWIRE_RUNTIME_DIR": str(run)}
    log = open(d / "log", "wb")
    ps = []
    for cmd in (["pipewire", "-c", str(d / "pipewire.conf")], ["wireplumber"], ["pipewire-pulse"]):
        ps.append(subprocess.Popen(cmd, env=env, stdout=log, stderr=log, start_new_session=True))
        time.sleep(0.5)
    for _ in range(40):
        r = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True)
        if r.returncode == 0 and "nulo" in r.stdout:
            return ps
        time.sleep(0.2)
    apagar(ps)
    raise RuntimeError("the private sound server did not start: " + (d / "log").read_text()[-800:])


def apagar(ps) -> None:
    for p in reversed(ps):
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass
