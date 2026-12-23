"""What must answer at once stays in memory, and the sound gets there on time.

- `quieta()`: this process and its workers in their own systemd group that never goes to swap (after a night
  with the machine full, 1 GB of the ear and the interface's own pages came back from disk while he was talking: the
  first sentence late, the pointer still 0.8 s). What Artemis opens for him must not inherit that: `suelta(pid)`.
- `sonido_sin_prioridad()`: PipeWire's threads run without realtime priority, so blocks of his voice are lost when the
  machine is loaded. PipeWire asks for it by itself, but polkit refuses it to a user whose main session is remote
  (Chrome Remote Desktop); being in the group «pipewire» gives it always.
Everything here is best effort: without systemd or cgroups it does nothing.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

CG = Path("/sys/fs/cgroup")
OIDO_MIN_GB = 7  # with less memory than this the ear may go to swap: the rest of the machine needs it more
_antes: list[str] = []  # the group this process came from: what she opens for him goes back there


def ram_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except (ValueError, OSError):
        return 0.0


def _grupo(pid: int | str = "self") -> str:
    try:
        for ln in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
            if ln.startswith("0::"):
                return ln[3:].strip()
    except OSError:
        pass
    return ""


def quieta(nombre: str = "aura") -> bool:
    """This process, out of swap. A few ms over D-Bus; any failure leaves it as it was."""
    if _antes or not os.environ.get("DBUS_SESSION_BUS_ADDRESS") or not (CG / "cgroup.controllers").exists():
        return bool(_antes)
    era = _grupo()
    try:
        from gi.repository import Gio, GLib
        pid = os.getpid()
        props = [("PIDs", GLib.Variant("au", [pid])), ("MemorySwapMax", GLib.Variant("t", 0)),
                 ("CollectMode", GLib.Variant("s", "inactive-or-failed"))]
        Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            "org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager",
            "StartTransientUnit", GLib.Variant("(ssa(sv)a(sa(sv)))", (f"{nombre}-{pid}.scope", "fail", props, [])),
            None, 0, 2000)
    except Exception:  # noqa: BLE001
        return False
    end = time.monotonic() + 1.0
    while _grupo() == era:  # systemd answers first and moves it a few ms later
        if time.monotonic() > end:
            return False
        time.sleep(0.005)
    _antes.append(era)
    return True


def suelta(pid: int | None) -> bool:
    """A program opened for him leaves Artemis's group: it may use swap like any other. Instant, any thread."""
    if not pid or not _antes:
        return False
    try:
        (CG / _antes[0].lstrip("/") / "cgroup.procs").write_text(str(pid))
        return True
    except OSError:
        return False


def sin_swap() -> list[str]:
    """systemd-run options for the ear."""
    return ["-p", "MemorySwapMax=0"] if ram_gb() >= OIDO_MIN_GB else []


def sonido_sin_prioridad() -> list[str]:
    """The user's sound servers whose data thread has no realtime priority ([] = fine, or no PipeWire)."""
    out = []
    for d in Path("/proc").glob("[0-9]*"):
        try:
            if d.stat().st_uid != os.getuid() or (d / "comm").read_text().strip() not in ("pipewire", "pipewire-pulse"):
                continue
            for t in (d / "task").iterdir():
                if (t / "comm").read_text().strip().startswith(("pw-data-loop", "data-loop")) and \
                        os.sched_getscheduler(int(t.name)) & 0xFF not in (os.SCHED_FIFO, os.SCHED_RR):
                    out.append((d / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip())
        except (OSError, ValueError):
            continue
    return out


def gastos(tid: int) -> tuple[int, int, int]:
    """(ms of CPU used, ms waiting for a CPU, reads from disk) of a thread of this process so far."""
    try:
        run, wait, _ = Path(f"/proc/self/task/{tid}/schedstat").read_text().split()
        faults = Path(f"/proc/self/task/{tid}/stat").read_text().rsplit(")", 1)[1].split()[9]
        return int(run) // 1_000_000, int(wait) // 1_000_000, int(faults)
    except (OSError, ValueError, IndexError):
        return 0, 0, 0


if __name__ == "__main__":  # install.sh asks here
    import sys
    malos = sonido_sin_prioridad()
    print("\n".join(malos))
    sys.exit(1 if malos else 0)
