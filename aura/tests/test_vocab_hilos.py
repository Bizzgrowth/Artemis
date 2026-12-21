#!/usr/bin/python3
"""Linux: the names list (vocab.py) never keeps the interface (GTK) thread busy.

The engine refreshes it on the GTK thread (Wnck lives there). Now only the window list is read there; installed
apps, taskbar (a gdbus call to Cinnamon, up to 4 s), browser tabs (session files) and the first-word names are built
by a worker thread that then replaces the cache. Measured on a test display (Xvfb + banco/wm_minimo.py) with many
windows (AURA_TEST_VENTANAS, default 80), with the app's own watchdog (bucle.Vigia) beating on the GTK loop:
    - interface-thread part of each refresh < 20 ms, and how long the old all-on-GTK build took (for the record);
    - no watchdog stall > 100 ms during the refreshes (the app's threshold);
    - the cache ends up complete (windows + apps / tabs), built by the worker, not by the GTK thread;
    - a refresh from another thread (hint() before the first build) still sees the windows (short hop).
Windows: nothing to check here (the whole build already runs off the interface thread): SKIP.
Needs DISPLAY of a test screen (wsl_tests.sh: :91 with wm_minimo); never :0.

    DISPLAY=:91 dbus-run-session -- python3 aura/tests/test_vocab_hilos.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
sys.path.insert(0, str(AURA))
os.environ.setdefault("AURA_DB", str(Path(tempfile.mkdtemp(prefix="aura-vocab-")) / "aura.db"))
FAILS: list[str] = []
N = int(os.environ.get("AURA_TEST_VENTANAS", "80"))

CHILD = r"""
import sys, gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
n = int(sys.argv[1])
ws = []
for i in range(n):
    w = Gtk.Window(title=f"Ventana de prueba vocab {i} documento {i * 7}")
    w.set_default_size(160, 90)
    w.move(20 + (i % 10) * 40, 20 + (i // 10) * 30)
    w.show_all()
    ws.append(w)
print("listo", flush=True)
GLib.timeout_add_seconds(120, Gtk.main_quit)
Gtk.main()
"""


def check(name: str, ok, detail="") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""), flush=True)
    if not ok:
        FAILS.append(name)
    return bool(ok)


def main() -> int:
    if not sys.platform.startswith("linux"):
        print("SKIP: solo Linux (en Windows la lista se arma entera fuera de la interfaz) ok")
        return 0
    d = os.environ.get("DISPLAY", "")
    if d in ("", ":0", ":0.0", ":1", ":1.0"):
        print("SKIP: hace falta una pantalla de prueba (DISPLAY=:91 con banco/wm_minimo.py); nunca la del usuario ok")
        return 0
    os.environ["GDK_BACKEND"] = "x11"  # Wnck only sees X11 (WSLg sets WAYLAND_DISPLAY)
    os.environ.pop("WAYLAND_DISPLAY", None)
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Wnck", "3.0")
    from gi.repository import GLib, Gtk
    Gtk.init_check()
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(N)], stdout=subprocess.PIPE, text=True,
                             start_new_session=True)
    try:
        import bucle
        bucle.usar_gtk()
        import system_tools as st
        import vocab
        loop = GLib.MainLoop()
        res: dict = {}

        def driver():
            try:
                res.update(run(st, vocab, bucle))
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"sin excepciones: {type(exc).__name__}: {exc}", False)
            finally:
                GLib.idle_add(loop.quit)

        threading.Thread(target=driver, daemon=True, name="prueba").start()
        loop.run()
    finally:
        child.kill()
        child.wait(5)
    print(f"FAILS: {len(FAILS)}" + (f" {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


def run(st, vocab, bucle) -> dict:
    # the child's windows, as Wnck sees them (asked on the GTK thread, like the app)
    t0 = time.monotonic()
    n = 0
    while time.monotonic() - t0 < 30:
        n = st.on_main(lambda: sum(1 for w in st.windows() if "Ventana de prueba vocab" in (w.get_name() or "")))
        if n >= N:
            break
        time.sleep(0.2)
    if not check(f"{N} ventanas de prueba abiertas (Wnck ve {n})", n >= N):
        return {}

    import desktop  # noqa: F401  (loaded as in the app: its first import alone takes seconds, not the build's)
    # the old way, for the record: everything on the GTK thread
    def todo():
        t = time.perf_counter()
        vocab._finish(vocab._rest_now() + vocab._windows_now())
        return (time.perf_counter() - t) * 1000
    antes = sorted(st.on_main(todo, timeout=30) for _ in range(3))

    stalls: list[float] = []
    vig = bucle.vigilar(lambda ms, _pila: stalls.append(ms), umbral_ms=100.0, cada_ms=20.0)
    ui_ms = []
    for _ in range(10):  # like engine._vocab_refresh: the build is posted to the GTK thread
        box = {}

        def on_gtk():
            t = time.perf_counter()
            box["items"] = vocab._gather()
            box["ms"] = (time.perf_counter() - t) * 1000
            box["hilo"] = threading.current_thread().name
        st.on_main(on_gtk, timeout=10)
        ui_ms.append(box["ms"])
        vocab._cache.update(items=box["items"], t=time.monotonic())  # what the engine does with the result
        check_worker = vocab.wait_rest(15)
        if not check_worker:
            break
        time.sleep(0.1)  # the watchdog beats meanwhile (a refresh every 20 s in the app)
    latidos = vig.beats
    vig.stop()
    ui_ms.sort()
    print(f"  hilo de la interfaz por refresco: mediana {ui_ms[len(ui_ms) // 2]:.2f} ms, máx {ui_ms[-1]:.2f} ms "
          f"({len(ui_ms)} refrescos, {N} ventanas); antes (todo en GTK): mediana {antes[1]:.1f} ms, máx {antes[-1]:.1f} ms; "
          f"resto en el hilo de fondo: {vocab.stats.get('resto_ms')} ms")
    check("el trabajador terminó cada vez", check_worker)
    check("parte en la interfaz < 20 ms en cada refresco", ui_ms[-1] < 20.0, f"máx {ui_ms[-1]:.2f} ms")
    check(f"vigía: 0 bloqueos > 100 ms ({latidos} latidos)", not stalls and latidos > 10, f"{stalls}")
    items = vocab._cache["items"]
    kinds = {k for _n, k in items}
    check("la caché tiene las ventanas", any("Ventana de prueba vocab 7" in nm for nm, _k in items))
    check("el resto lo armó el hilo de fondo", vocab.stats.get("hilo_resto") == "aura-vocab-resto", vocab.stats)
    try:
        from gi.repository import Gio
        hay_apps = any((a.get_name() or "") for a in Gio.AppInfo.get_all())
    except Exception:  # noqa: BLE001
        hay_apps = False
    if hay_apps:
        check("y trae las apps instaladas", "app instalada" in kinds, sorted(kinds))
    # a build from another thread (hint() before the first refresh): the windows come through a short hop
    otra = vocab._gather()
    check("desde otro hilo también ve las ventanas", any("Ventana de prueba vocab 3" in nm for nm, _k in otra))
    return {}


if __name__ == "__main__":
    sys.exit(main())
