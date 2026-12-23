"""Artemis on Linux with the Qt interface (the default since 1.5.0): the whole app (aura_app.App) on Qt over X11, with
the Linux desktop tools (Wnck, Gdk, AT-SPI, Keybinder, the GTK clipboard) running inside Qt's own loop.

    DISPLAY=:91 dbus-run-session -- python3 aura/tests/test_linux_qt.py [out_dir]

Only on a virtual display (Xvfb + aura/banco/wm_minimo.py), never the user's :0 / :1. Needs a Python with PySide6
and PyGObject: the interface venv aura/install.sh makes (~/.local/share/aura/ui-venv; AURA_UI_PY overrides); started
with another Python it runs itself again with that one, and skips (exit 0) when there is none.

Nothing leaves the machine: the engine's model is the benchmark's scripted fake (banco/falso_llm.py), the LLM router
is cut off, the folders, the DB and the keys file are temporary, no microphone (AURA_SIN_MICRO) and no sound server.

Checks, in one run of the real app:
  - Qt's loop is GLib's (QXcbGlibEventDispatcher): GLib.idle_add / timeouts, Wnck and Gdk work in it (with
    QT_NO_GLIB=1 the app's fallback timer turns GLib's context instead, and the same checks must pass)
  - the tray: Qt's StatusNotifierItem registers with a watcher (what Cinnamon's xapp-sn-watcher is) and its
    Activate (left click) opens the panel
  - Ctrl+Space (Keybinder on X11) reaches app.talk
  - a request typed into the panel (real X key presses) reaches the engine, the approval card appears (modo manual)
    and is answered with a real click, and the tools fill the benchmark's test app (app_prueba.py) through AT-SPI
  - drawing goes to the Qt layer (ui_qt/dibujo.py), never GTK's overlay.py; the clipboard tool round-trips
  - Ajustes opens (with its CONECTORES section) and its PNG is saved
  - one Artemis at a time: the abstract socket GTK used too
  - the watchdog (bucle.Vigia) saw no stall over 100 ms during the run (building Ajustes when it opens has its
    own budget, 250 ms; on WSL with the code on the Windows disk, a module's first import is only noted); the app
    quits cleanly and opened no network connection
PNGs of the screen go to out_dir (default: <tmp>/aura-linux-qt)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # aura/
ROOT = HERE.parent
BANCO = HERE / "banco"
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def _ui_python() -> str:
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    for c in (os.environ.get("AURA_UI_PY", ""), str(data / "aura" / "ui-venv" / "bin" / "python")):
        if c and os.access(c, os.X_OK):
            return c
    return ""


def _preflight() -> None:
    if not sys.platform.startswith("linux"):
        print("SKIP: solo Linux")
        sys.exit(0)
    d = os.environ.get("DISPLAY", "")
    if d in ("", ":0", ":0.0", ":1", ":1.0"):
        print(f"SKIP: hace falta una pantalla virtual (DISPLAY={d!r}; usa Xvfb :91), nunca la del usuario")
        sys.exit(0)
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        print("SKIP: hace falta una sesión D-Bus propia (dbus-run-session)")
        sys.exit(0)
    try:
        import gi  # noqa: F401
        import PySide6  # noqa: F401
    except ImportError:
        py = _ui_python()
        if py and not os.environ.get("AURA_TEST_REEXEC"):  # (its python links to /usr/bin/python3: same binary)
            os.environ["AURA_TEST_REEXEC"] = "1"
            os.execv(py, [py, str(Path(__file__).resolve()), *sys.argv[1:]])
        print("SKIP: no hay un Python con PySide6 y PyGObject (aura/install.sh crea ~/.local/share/aura/ui-venv)")
        sys.exit(0)


_preflight()

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
OUT = Path(ARGS[0] if ARGS else Path(tempfile.gettempdir()) / "aura-linux-qt")
OUT.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="aura-linux-qt-"))
_EMB = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "aura" / "models" / "multilingual-e5-small"
if _EMB.is_dir() and not os.environ.get("AURA_EMBED_DIR"):
    os.environ["AURA_EMBED_DIR"] = str(_EMB)  # read only, like the benchmark: nothing is downloaded
for sub in ("config", "data", "cache", "casa", "app", "canal", "browser"):
    (TMP / sub).mkdir()
(TMP / "claves.env").write_text("DEEPSEEK_API_KEY=falsa-de-prueba\n", encoding="utf-8")  # the engine is the fake
for k in [k for k in os.environ if k.endswith("_API_KEY")]:
    os.environ.pop(k)
os.environ.update(
    XDG_CONFIG_HOME=str(TMP / "config"), XDG_DATA_HOME=str(TMP / "data"), XDG_CACHE_HOME=str(TMP / "cache"),
    HOME=str(TMP / "casa"), AURA_DB=str(TMP / "aura.db"), AURA_ENV_FILE=str(TMP / "claves.env"), AURA_SIN_MICRO="1",
    AURA_CANAL_DIR=str(TMP / "canal"), AURA_BROWSER_DIR=str(TMP / "browser"), AURA_UI="qt", GDK_BACKEND="x11",
    PULSE_SERVER="unix:/nonexistent")  # no sound server: pactl (the echo canceller) does nothing
os.environ.pop("WAYLAND_DISPLAY", None)
os.environ.pop("QT_QPA_PLATFORM", None)
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(BANCO))

FAIL: list[str] = []
PASS: list[str] = []
PROCS: list[subprocess.Popen] = []


def ok(cond, what: str) -> bool:
    (PASS if cond else FAIL).append(what)
    print(("ok    " if cond else "FALLO ") + what, flush=True)
    return bool(cond)


def wait_for(fn, timeout: float, step: float = 0.1):
    end = time.monotonic() + timeout
    while True:
        try:
            v = fn()
        except Exception:  # noqa: BLE001
            v = None
        if v or time.monotonic() >= end:
            return v
        time.sleep(step)


# ------------------------------------------------------------------ a StatusNotifierWatcher (Cinnamon has xapp-sn-watcher)
WATCHER = r'''
import sys
from gi.repository import Gio, GLib
XML = """<node><interface name="org.kde.StatusNotifierWatcher">
<method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
<method name="RegisterStatusNotifierHost"><arg type="s" direction="in"/></method>
<property name="RegisteredStatusNotifierItems" type="as" access="read"/>
<property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
<property name="ProtocolVersion" type="i" access="read"/>
<signal name="StatusNotifierItemRegistered"><arg type="s"/></signal>
<signal name="StatusNotifierHostRegistered"/>
</interface></node>"""
info = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
items = []

def call(conn, sender, path, iface, method, params, inv):
    if method == "RegisterStatusNotifierItem":
        arg = params.unpack()[0]
        svc, obj = (sender, arg) if arg.startswith("/") else (arg, "/StatusNotifierItem")
        items.append(svc + obj)
        print("ITEM", svc, obj, flush=True)
        conn.emit_signal(None, path, iface, "StatusNotifierItemRegistered", GLib.Variant("(s)", (svc + obj,)))
    inv.return_value(None)

def prop(conn, sender, path, iface, name):
    return {"RegisteredStatusNotifierItems": GLib.Variant("as", items),
            "IsStatusNotifierHostRegistered": GLib.Variant("b", True),
            "ProtocolVersion": GLib.Variant("i", 0)}[name]

def acquired(conn, name):
    try:
        conn.register_object("/StatusNotifierWatcher", info, call, prop, None)
    except TypeError:
        conn.register_object_with_closures("/StatusNotifierWatcher", info, call, prop, None)

Gio.bus_own_name(Gio.BusType.SESSION, "org.kde.StatusNotifierWatcher", Gio.BusNameOwnerFlags.NONE, acquired,
                 lambda *_: print("READY", flush=True), lambda *_: print("LOST", flush=True))
GLib.MainLoop().run()
'''


class Watcher:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, "-c", WATCHER], stdout=subprocess.PIPE, text=True)
        PROCS.append(self.p)
        self.lines: list[str] = []
        self.ready = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for ln in self.p.stdout:
            self.lines.append(ln.strip())
            if ln.startswith("READY"):
                self.ready.set()

    def item(self) -> tuple[str, str] | None:
        for ln in self.lines:
            if ln.startswith("ITEM "):
                _i, svc, obj = ln.split(" ", 2)
                return svc, obj
        return None


# ------------------------------------------------------------------ the benchmark's test app
def app_state() -> dict:
    try:
        return json.loads((TMP / "app" / "estado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def start_test_app() -> bool:
    env = {**os.environ, "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1", "QT_ACCESSIBILITY": "1"}
    p = subprocess.Popen([sys.executable, str(BANCO / "app_prueba.py"), "--dir", str(TMP / "app"), "--ventanas",
                          "formulario", "--x", "60", "--y", "60"], env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    PROCS.append(p)
    return bool(wait_for(lambda: app_state().get("listo")
                         and (app_state().get("ventanas") or {}).get("formulario", {}).get("abierta"), 20))


def task_script(task_id: str) -> tuple[str, list]:
    for ln in (BANCO / "tareas.jsonl").read_text(encoding="utf-8").splitlines():
        if ln.strip() and not ln.lstrip().startswith("#"):
            t = json.loads(ln)
            if t["id"] == task_id:
                g = t.get("guion")
                return t["pedido"], (g.get("linux") if isinstance(g, dict) else g)
    raise KeyError(task_id)


def slow_fs() -> str:
    """The code's file system when it is a slow network one (WSL's 9p view of the Windows disk), else ''."""
    best, kind = "", ""
    try:
        for ln in Path("/proc/mounts").read_text().splitlines():
            parts = ln.split()
            if len(parts) > 2:
                mnt = parts[1].replace("\\040", " ")
                if str(ROOT).startswith(mnt) and len(mnt) > len(best):
                    best, kind = mnt, parts[2]
    except OSError:
        return ""
    return f"{best} ({kind})" if kind in ("9p", "drvfs", "fuse.sshfs", "nfs", "nfs4", "cifs", "smb3") else ""


def xdo(*args: str) -> bool:
    return subprocess.run(["xdotool", *args], capture_output=True, timeout=15).returncode == 0


# ------------------------------------------------------------------ the run
def main() -> int:
    t_start = time.monotonic()
    net: list[str] = []

    def no_network(ev, args):  # every connection the app opens: only local sockets are allowed
        if ev == "socket.connect" and isinstance(args[1], tuple):
            net.append(f"{args[1][0]}:{args[1][1]}")
    sys.addaudithook(no_network)
    watcher = Watcher()
    ok(watcher.ready.wait(10), "bandeja: un StatusNotifierWatcher de prueba en la sesión D-Bus")
    ok(start_test_app(), "app de prueba (banco/app_prueba.py) abierta")

    # nothing reaches the network: the engine's connection pool is the benchmark's fake model, the router is cut
    import engine
    import falso_llm
    import router
    llm = falso_llm.FalsoLLM()
    engine.ConnPool = lambda: falso_llm.Pool(llm)

    def no_net(*_a, **_k):
        raise RuntimeError("sin red en la prueba")
    router.LLMRouter._request = no_net
    router.LLMRouter.warm = lambda *_a, **_k: None
    import memory
    import tts
    memory.download_model = lambda: None  # the embeddings model: the user's own copy if there is one (EMBED_DIR)
    tts.Speaker.warm = lambda self: None  # her voice's TLS warm-up (there is no voice key here anyway)

    import aura_app
    ok(aura_app.QT, "aura_app.QT en Linux (Qt de serie)")
    from PySide6.QtCore import QAbstractEventDispatcher, QTimer
    from PySide6.QtWidgets import QApplication, QLabel
    qapp = QApplication(["aura", "-platform", "xcb"])
    qapp.setQuitOnLastWindowClosed(False)
    import bucle
    bucle.usar_qt()
    disp = QAbstractEventDispatcher.instance().metaObject().className()
    qapp.aura_glib = aura_app._glib_en_qt()  # what main_qt does (QT_NO_GLIB=1: a timer turns GLib's context)
    if os.environ.get("QT_NO_GLIB"):
        ok(qapp.aura_glib is not None, f"QT_NO_GLIB: un temporizador hace girar GLib ({disp})")
    else:
        ok("Glib" in disp and qapp.aura_glib is None, f"el bucle de Qt es el de GLib ({disp})")

    app = aura_app.App()
    import desktop
    import system_tools as st
    from gi.repository import GLib

    talks: list[float] = []
    app.talk = lambda *a, **k: talks.append(time.monotonic())  # what Ctrl+Space calls (looked up at press time)
    result: dict = {"rc": None}

    def on_main(fn, *a):
        return bucle.llamar(fn, *a, timeout=10)

    def shot(name: str) -> None:
        """The screen to a PNG: grabbed on the interface thread, encoded and written here (the watchdog counts
        the test's own work on that thread too)."""
        on_main(lambda: QApplication.primaryScreen().grabWindow(0).toImage()).save(str(OUT / f"{name}.png"))

    def drive() -> None:
        try:
            run()
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            ok(False, f"excepción: {exc!r}")
        finally:
            bucle.post(app.quit)

    def run() -> None:
        time.sleep(1.5)  # the services thread starts (memory, a11y on the session's bus)
        # ---- the status words of the browser's newer actions (what the panel and the Drop show)
        lbl = app._tool_label
        got = (lbl("navegador", {"accion": "rellenar", "campos": {"Nombre": "Ana", "País": "México"}}),
               lbl("navegador", {"accion": "rellenar", "campos": "Nombre=Ana; País: México", "enter": "si"}),
               lbl("navegador", {"accion": "subir", "archivo": "/home/ana/Documentos/informe.pdf", "n": 4}))
        ok(got == ("Rellenando Nombre, País", "Rellenando Nombre, País", "Subiendo informe.pdf"),
           f"etiquetas del navegador: rellenar / subir ({got})")
        # ---- GLib inside Qt
        ev = threading.Event()
        GLib.timeout_add(20, lambda: (ev.set(), False)[1])
        t0 = time.monotonic()
        name = st.on_main(lambda: threading.current_thread() is threading.main_thread())
        ms = (time.monotonic() - t0) * 1000
        ok(ev.wait(2) and name, f"GLib: timeout y st.on_main en el hilo de la interfaz ({ms:.0f} ms)")
        names = st.on_main(lambda: [w.get_name() for w in st.windows()])
        ok("Formulario de prueba" in names, f"Wnck ve las ventanas ({names})")

        # ---- tray (StatusNotifierItem): left click opens the panel
        item = wait_for(watcher.item, 5)
        ok(item is not None, f"bandeja: Qt registró su icono ({item})")
        on_main(lambda: app.pop.hide())
        time.sleep(0.6)  # the panel's «just hidden» guard (a click that hides it must not reopen it)
        if item is not None:
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync(item[0], item[1], "org.kde.StatusNotifierItem", "Activate", GLib.Variant("(ii)", (10, 10)),
                          None, Gio.DBusCallFlags.NONE, 3000, None)
            ok(wait_for(lambda: on_main(app.pop.isVisible), 3), "bandeja: clic izquierdo (Activate) abre el panel")
        avail = on_main(lambda: app.indicator.available())
        ok(avail, "bandeja: QSystemTrayIcon.isSystemTrayAvailable() con el watcher")

        # ---- Ctrl+Space
        ok(app.hotkey_ok, "atajo: Ctrl+Espacio registrado (Keybinder en X11)")
        xdo("key", "ctrl+space")
        ok(wait_for(lambda: talks, 3), "atajo: Ctrl+Espacio llama a app.talk")

        # ---- a typed request: real key presses into the panel -> engine -> approval card -> tools -> test app
        pedido, guion = task_script("form_nombre_guardar")
        llm.cargar({pedido: guion}, {"casa": str(TMP / "casa"), "pruebas": str(TMP / "casa"), "url": ""})
        ok(app.engine.mode() == "manual", f"modo de serie manual ({app.engine.mode()})")

        def focus_entry():
            app.pop.present_near_tray()
            app.pop.activateWindow()
            app.pop.entry.setFocus()
            g = app.pop.entry.mapToGlobal(app.pop.entry.rect().center())
            return g.x(), g.y()
        x, y = on_main(focus_entry)
        xdo("mousemove", str(x), str(y), "click", "1")
        time.sleep(0.3)
        ok(on_main(lambda: app.pop.entry.hasFocus()), "panel: el campo tiene el teclado")
        xdo("type", "--delay", "4", "--", pedido)
        time.sleep(0.2)
        shot("linux_qt_panel_escrito")
        typed = on_main(lambda: app.pop.entry.text())
        ok(typed == pedido, f"panel: se escribió con el teclado ({typed!r})")
        xdo("key", "Return")
        approvals = 0
        end = time.monotonic() + 45
        done = False
        while time.monotonic() < end:
            st_ = app_state()
            if ((st_.get("formulario") or {}).get("guardado") or {}).get("nombre") == "Dayanne":
                done = True
                break
            card = getattr(app, "approval_card", None)
            if card is not None and on_main(lambda: card.isVisible() and card.showing):
                if approvals == 0:
                    shot("linux_qt_aprobacion")
                cx, cy = on_main(lambda: (lambda g: (g.x(), g.y()))(
                    card.btn["yes"].mapToGlobal(card.btn["yes"].rect().center())))
                xdo("mousemove", str(cx), str(cy), "click", "1")
                approvals += 1
                time.sleep(0.4)
            time.sleep(0.1)
        ok(approvals >= 1, f"aprobación: la tarjeta salió y se aprobó con un clic ({approvals})")
        ok(done, "pedido escrito en el panel: el motor y las herramientas guardaron «Dayanne» en la app de prueba")
        if not done:
            print("   estado de la app:", json.dumps(app_state().get("formulario"), ensure_ascii=False)[:400])
            print("   llamadas al modelo:", llm.llamadas)
        time.sleep(1.0)
        shot("linux_qt_tras_pedido")

        # ---- drawing goes to the Qt layer
        r = desktop.run("dibujar", {"formas": [{"forma": "rect", "x": 300, "y": 300, "w": 240, "h": 90,
                                                 "texto": "Aquí"}]}, lambda *a, **k: True)
        text = r.get("text", "") if isinstance(r, dict) else str(r)
        from ui_qt import dibujo
        ov = dibujo.get()
        ok("Dibuj" in text and on_main(lambda: ov.win is not None and ov.win.isVisible()),
           f"dibujar: la capa de Qt ({text[:60]})")
        ok("overlay" not in sys.modules, "dibujar: nunca la capa de GTK (overlay.py)")
        time.sleep(0.3)
        shot("linux_qt_dibujo")
        desktop.run("borrar_dibujos", {}, lambda *a, **k: True)

        # ---- clipboard (GTK's, inside Qt's loop)
        desktop.run("portapapeles", {"texto": "hola desde Qt"}, lambda *a, **k: True)
        r = desktop.run("portapapeles", {}, lambda *a, **k: True)
        ok("hola desde Qt" in (r.get("text", "") if isinstance(r, dict) else str(r)), "portapapeles: ida y vuelta")

        # ---- Ajustes, with Conectores
        def open_settings():
            app.open_settings()
            w = app.settings_win
            texts = [lb.text() for lb in w.findChildren(QLabel)]
            return w.isVisible(), texts, w.grab().toImage()
        t0 = time.monotonic()
        vis, texts, img = on_main(open_settings)
        print(f"   Ajustes abierto en {(time.monotonic() - t0) * 1000:.0f} ms")
        img.save(str(OUT / "linux_qt_ajustes.png"))
        ok(vis, "Ajustes: se abre")
        ok(any("CONECTORES" in t.upper() for t in texts), "Ajustes: con la sección Conectores")
        shot("linux_qt_ajustes_pantalla")
        on_main(lambda: app.settings_win.close())

        # ---- one Artemis at a time (the abstract socket GTK uses too)
        held = aura_app._una_sola()
        ok(held is not None, "una sola: el primero toma el candado")
        if held is not None:
            again = aura_app._una_sola()
            ok(again is None, "una sola: un segundo arranque ve al primero")
            got = b""
            if held[1] is not None:
                held[1].settimeout(2)
                try:
                    got = held[1].recv(16)
                except OSError:
                    pass
            ok(got == b"open", "una sola: el segundo pide abrir el panel del primero")
            for s in held:
                if s is not None:
                    s.close()

        # ---- the watchdog
        v = app.vigia
        slow = slow_fs()
        bad, notes = [], []
        for ms, stk in v.stalls:
            last = stk.strip().splitlines()[-1] if stk.strip() else ""
            if "in open_settings" in stk and ms <= 250:
                # building the whole Ajustes window when he opens it (~300 widgets; 75-200 ms on Xvfb in WSL): a
                # one-off he asked for, with its own budget; said, not failed
                notes.append((round(ms), "abrir Ajustes"))
                continue
            # WSL with the code on the Windows disk (9p): the first import of a module reads it slowly; on the
            # user's own disk that is a few ms. Said, not failed; any other stall fails.
            (notes if slow and "<frozen importlib" in last else bad).append((round(ms), last.strip()[:120]))
        if notes:
            print(f"   nota: {len(notes)} bloqueo(s) aceptados (abrir Ajustes ≤ 250 ms; importar un módulo desde "
                  f"{slow or 'un disco lento'}): {notes[:3]}")
        ok(v.beats > 50, f"vigía: {v.beats} latidos")
        ok(not bad, f"vigía: ningún bloqueo > 100 ms de la interfaz (máx {v.max_ms:.0f} ms) {bad[:3]}")
        for ms, stk in (v.stalls[:4] if bad else []):
            print(f"   bloqueo {ms:.0f} ms:\n" + "\n".join("      " + ln for ln in stk.strip().splitlines()[-12:]))
        print(f"   ({time.monotonic() - t_start:.1f} s)")

    threading.Thread(target=drive, daemon=True, name="prueba").start()
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(lambda: (ok(False, "la prueba no terminó en 150 s"), qapp.quit()))
    guard.start(150_000)
    result["rc"] = qapp.exec()
    ok(result["rc"] == 0, f"la app sale limpia (rc {result['rc']})")
    ok(not net, f"nada sale de la máquina (conexiones: {sorted(set(net))[:5]})")
    return 0


if __name__ == "__main__":
    try:
        main()
    finally:
        for p in PROCS:
            try:
                p.terminate()
                p.wait(3)
            except Exception:  # noqa: BLE001
                p.kill()
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"PNG en {OUT}")
    print(f"{len(PASS)} ok, {len(FAIL)} fallos")
    if FAIL:
        print("FAILS: " + "; ".join(FAIL))
    sys.exit(1 if FAIL else 0)
