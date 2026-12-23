"""Hear Artemis and talk to her from another computer, through Chrome Remote Desktop (no port, no other account).

Chrome Remote Desktop runs its OWN PipeWire on this PC (/run/user/<uid>/crd_audio): what plays in it is heard by the
person who is connected, and their microphone appears in it as the source `crd_audio_input`. It knows nothing of the
real desktop, so the PC's sound never reached them. While somebody is connected, this module:

    out   copies what the PC plays (her voice, videos: the monitor of the default speaker) into it: parec | pacat
    in    tells the ear (ear_worker, {"remoto": server}) to listen to that microphone too. The ear uses it while it
          brings sound and the mic of the house the rest of the time: nothing has to be switched by hand.

Nobody connected: no process, one cheap look at /proc every few seconds. `python3 remoto.py` says how it is;
`python3 remoto.py micro` prepares the microphone where Chrome Remote Desktop cannot open it (see `falta_puente`).
"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CRD = Path(os.environ.get("AURA_CRD_DIR") or f"/run/user/{os.getuid()}/crd_audio")
APP = Path("/opt/google/chrome-remote-desktop")
LIB = "libpipewire-0.3.so.0"
MIC, SINK = "crd_audio_input", "chrome_remote_desktop_session"
CADA_S = 2.0
NOMBRE = "--client-name=Artemis (a distancia)"
DEFAULTS = {"remoto.sonido": True, "remoto.micro": True}


def servidor() -> str:
    """The address of Chrome Remote Desktop's own sound server, or '' where there is none."""
    s = CRD / "native"
    return f"unix:{s}" if s.exists() else ""


def _anfitrion() -> int | None:
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                if (p / "cmdline").read_bytes().split(b"\0", 1)[0].endswith(b"/chrome-remote-desktop-host"):
                    return int(p.name)
            except OSError:
                continue
    return None


def _udp_libres(pid: int) -> int:
    """How many UDP sockets without a fixed peer the host has: it opens them for a session (ICE) and only then."""
    mios = set()
    try:
        for f in os.listdir(f"/proc/{pid}/fd"):
            try:
                mios.add(os.readlink(f"/proc/{pid}/fd/{f}"))
            except OSError:  # closed meanwhile: the others still count
                continue
    except OSError:
        return 0
    n = 0
    for tabla in ("udp", "udp6"):
        try:
            filas = Path(f"/proc/net/{tabla}").read_text().splitlines()[1:]
        except OSError:
            continue
        for f in filas:
            c = f.split()
            if len(c) > 9 and c[3] == "07" and f"socket:[{c[9]}]" in mios:
                n += 1
    return n


class Remoto:
    """on_mic(server or ''): the ear must listen there too / stop. on_change(dict): somebody arrived or left."""

    def __init__(self, settings: dict, on_mic, on_change=None):
        self.settings, self.on_mic, self.on_change = settings, on_mic, on_change or (lambda _d: None)
        self.cliente = self.micro = False
        self._pid: int | None = None
        self._pid_at = 0.0
        self._salida: list[subprocess.Popen] = []
        self._fin = threading.Event()

    def start(self) -> None:
        if servidor() or APP.exists():  # without the program there is nothing to watch
            _huerfanos()
            threading.Thread(target=self._loop, daemon=True, name="aura-remoto").start()

    def stop(self) -> None:
        self._fin.set()
        self._sonido(False)

    def quiere(self, k: str) -> bool:
        return bool(self.settings.get(k, DEFAULTS[k]))

    def conectado(self) -> bool:
        if self._pid is None or not Path(f"/proc/{self._pid}").exists():
            if time.monotonic() - self._pid_at < 10 and self._pid_at:
                return False
            self._pid, self._pid_at = _anfitrion(), time.monotonic()
        return bool(self._pid and _udp_libres(self._pid))

    def _loop(self) -> None:
        while not self._fin.is_set():
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001
                print(f"remoto: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            self._fin.wait(CADA_S)

    def tick(self) -> None:
        srv = servidor()
        cliente = bool(srv) and self.conectado()
        self._sonido(cliente and self.quiere("remoto.sonido"))
        micro = cliente and self.quiere("remoto.micro") and hay_micro(srv)
        if micro != self.micro:
            self.micro = micro
            self.on_mic(srv if micro else "")
            cambio = True
        else:
            cambio = False
        if cliente != self.cliente or cambio:
            self.cliente = cliente
            self.on_change({"cliente": cliente, "micro": micro, "sonido": bool(self._salida)})

    def _sonido(self, on: bool) -> None:
        if on and self._salida and all(p.poll() is None for p in self._salida):
            return
        for p in self._salida:
            if p.poll() is None:
                p.kill()
            p.wait()
        self._salida = []
        if not on:
            return
        fmt = ["--rate=48000", "--channels=2", "--format=s16le"]
        # @DEFAULT_MONITOR@: whatever is the PC's speaker now, also after a change. The monitor is taken before the
        # speaker's volume: the house can be silent and he still hears.
        a = subprocess.Popen(["parec", "-d", "@DEFAULT_MONITOR@", *fmt, "--latency-msec=30", NOMBRE],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        b = subprocess.Popen(["pacat", "--raw", f"--server={servidor()}", "-d", SINK, *fmt, "--latency-msec=60",
                              "--client-name=Artemis"], stdin=a.stdout, stderr=subprocess.DEVNULL)
        a.stdout.close()  # b owns it: if one ends, the other ends too
        self._salida = [a, b]


def _huerfanos() -> None:
    """The copy of an Artemis that was killed would go on, and everything would be heard twice."""
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                if NOMBRE.encode() in (p / "cmdline").read_bytes().split(b"\0"):
                    os.kill(int(p.name), 15)  # parec; its pacat ends with it
            except OSError:
                continue


def hay_micro(srv: str) -> bool:
    try:
        out = subprocess.run(["pactl", f"--server={srv}", "list", "short", "sources"], capture_output=True, text=True,
                             timeout=4).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(ln.split("\t")[1:2] == [MIC] for ln in out.splitlines())


# ------------------------------------------------------------------ the microphone where the host cannot open it
def falta_puente() -> bool:
    """Chrome Remote Desktop switches its microphone off, without a word, if libpipewire lacks ONE of the functions it
    looks for; before 1.2 pw_core_get_registry was only in the headers. True = the bridge library is needed."""
    if not APP.is_dir() or (APP / LIB).exists():
        return False
    try:
        return not hasattr(ctypes.CDLL(LIB), "pw_core_get_registry")
    except OSError:
        return False  # no PipeWire at all: nothing to bridge


def compila(dest: Path) -> str:
    """Build the bridge library into dest; '' or what failed. Linked to the real library by its full path."""
    if not shutil.which("gcc"):
        return "falta gcc"
    real = next((ln.split("=>")[1].strip() for ln in subprocess.run(["/sbin/ldconfig", "-p"], capture_output=True, text=True).stdout.splitlines()
                 if LIB in ln and "x86-64" in ln), "")
    if not real:
        return f"no encuentro {LIB}"
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "s.c").write_text("void aura_stub(void){}\n")
        for cmd in (["gcc", "-shared", "-fPIC", f"-Wl,-soname,{real}", "-o", f"{d}/s.so", f"{d}/s.c"],
                    ["gcc", "-O2", "-shared", "-fPIC", "-Wl,--no-as-needed", "-Wl,-soname,libaura-crd-pipewire.so",
                     "-o", str(dest), str(HERE / "nativo" / "crd_pipewire.c"), f"{d}/s.so"]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode:
                return r.stderr[-300:]
    return ""


def estado() -> str:
    """One line for her and for the terminal; '' where there is no Chrome Remote Desktop."""
    srv = servidor()
    if not srv:
        return ""
    if not Remoto({}, lambda _s: None).conectado():
        return "A distancia (Chrome Remote Desktop): nadie conectado."
    mic = ("su micrófono está disponible y lo escucho" if hay_micro(srv) else
           "su micrófono no: aquí falta la biblioteca puente (python3 aura/remoto.py micro)" if falta_puente() else
           "su micrófono no: aquí está listo, falta activarlo en el panel lateral de su ventana de Chrome Remote Desktop, si lo ofrece")
    return f"A distancia (Chrome Remote Desktop): hay alguien conectado; oye este PC; {mic}."


def main() -> int:
    if sys.argv[1:] == ["micro"]:
        if not falta_puente():
            print("El micrófono a distancia no necesita nada.")
            return 0
        dest = Path(tempfile.mkdtemp()) / LIB
        mal = compila(dest)
        if mal:
            print(f"No pude preparar el micrófono a distancia: {mal}")
            return 1
        print("Listo. Para activarlo (corta un momento la conexión remota):\n"
              f"  sudo install -m 644 {dest} {APP / LIB} && sudo systemctl restart chrome-remote-desktop@$USER")
        return 0
    print(estado() or "No hay Chrome Remote Desktop en marcha.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
