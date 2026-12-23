"""Bringing a window to the front on Windows while another app has the foreground (foreground lock), honestly.

Everything acts ONLY on this test's own windows, each in its own process (started from this file with --ayudante):
- «usuario»: a plain Win32 window with a menu bar and a text field that plays the user's app: while it is in front
  it «types» F24 taps of its own (SendInput from ITS process, so it is the one that got the last input, as when the
  user types in their terminal). It records every key message it gets and whether its menu bar opened, to prove
  the Alt tap never reaches it as a keystroke that changes anything;
- «destino»: a Qt window (button, field, list) to bring forward and to press without the focus.

Checks: bring_to_front puts «destino» in front (GetForegroundWindow) from that state, also minimized; which step
worked and how long it took; no modifier left pressed (GetAsyncKeyState); «usuario» got no character and no menu;
if nothing works the result is honest (never «done») and the taskbar button flashes; pressing, selecting and
writing through UI Automation do not change the foreground window and take < 0.3 s (UIA's own Invoke waits ~2 s in
that state). With the session LOCKED nothing can come to the front: then it checks that bring_to_front says so at
once and sends no input, and skips the lock reproduction. The window the user had in front gets it back at the end.

Run alone with the project venv: .venv\\Scripts\\python.exe aura\\tests\\test_foco_windows.py [--pasos]
(--pasos also measures each step of the ladder on its own). Skips (exit 0) on other systems.
"""
import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import re
import time
from ctypes import wintypes as wt
from pathlib import Path

if sys.platform != "win32":
    print("SKIP: solo Windows")
    sys.exit(0)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["AURA_DB"] = str(Path(tempfile.gettempdir()) / f"aura-test-foco-{os.getpid()}.db")
TYPE_VK = 0x87  # F24: no app binds it


# ------------------------------------------------------------------ helper processes (this file with --ayudante)
def helper_main(mode: str, title: str) -> None:
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32")
    u.GetForegroundWindow.restype = wt.HWND
    u.SetForegroundWindow.argtypes = [wt.HWND]
    u.AllowSetForegroundWindow.argtypes = [wt.DWORD]
    u.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    st_ = {"hwnd": 0, "typing": False, "keys": [], "menu": 0, "taps": 0, "edit": 0, "clicks": 0}

    def say(*a):
        print(*a, flush=True)

    def common(c: list[str]) -> str | None:
        if c[0] == "allow":
            return str(u.AllowSetForegroundWindow(int(c[1])))
        if c[0] == "front":
            r = u.SetForegroundWindow(st_["hwnd"])
            time.sleep(0.1)
            return f"{r} {int(u.GetForegroundWindow() == st_['hwnd'])}"
        if c[0] == "minimize":
            u.ShowWindow(st_["hwnd"], 6)
            return "ok"
        if c[0] == "quit":
            say("bye")
            k.ExitProcess(0)
        return None

    if mode == "destino":
        from PySide6 import QtWidgets
        app = QtWidgets.QApplication(sys.argv[:1])
        w = QtWidgets.QWidget()
        w.setWindowTitle(title)
        lay = QtWidgets.QVBoxLayout(w)
        btn = QtWidgets.QPushButton("Botón destino")
        ed = QtWidgets.QLineEdit()
        ed.setAccessibleName("Campo destino")
        lst = QtWidgets.QListWidget()
        lst.addItems(["Uno", "Dos", "Tres"])
        for x in (ed, lst, btn):  # the button low: one in the top strip counts as a caption button
            lay.addWidget(x)
        btn.clicked.connect(lambda: st_.__setitem__("clicks", st_["clicks"] + 1))
        w.resize(360, 300)
        w.move(70, 70)
        w.show()
        st_["hwnd"] = int(w.winId())
        say(f"hwnd {st_['hwnd']:#x} pid {k.GetCurrentProcessId()}")

        def cmds():
            for line in sys.stdin:
                c = line.split()
                if not c:
                    continue
                r = common(c)
                if r is None and c[0] == "state":
                    sel = [i.text() for i in lst.selectedItems()]
                    r = f"clicks={st_['clicks']} text={ed.text()!r} sel={sel}"
                say(r if r is not None else "?")
        threading.Thread(target=cmds, daemon=True).start()
        app.exec()
        return

    # «usuario»: Win32 window with a menu bar and an EDIT, typing F24 while it is in front
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    u.DefWindowProcW.restype = LRESULT
    u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.CreateWindowExW.restype = wt.HWND
    u.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
    u.CreateMenu.restype = wt.HMENU
    u.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
    u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u.GetWindowTextLengthW.argtypes = [wt.HWND]
    k.GetModuleHandleW.restype = wt.HMODULE

    class KI(ctypes.Structure):
        _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class MI(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class UU(ctypes.Union):
        _fields_ = [("ki", KI), ("mi", MI)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wt.DWORD), ("u", UU)]

    u.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]

    def typer():
        while True:
            time.sleep(0.06)
            if st_["typing"] and u.GetForegroundWindow() == st_["hwnd"]:  # only into ITSELF
                arr = (INPUT * 2)()
                for i, up in enumerate((0, 2)):
                    arr[i].type = 1
                    arr[i].ki.wVk = TYPE_VK
                    arr[i].ki.dwFlags = up
                u.SendInput(2, arr, ctypes.sizeof(INPUT))
                st_["taps"] += 1

    def cmds():
        for line in sys.stdin:
            c = line.split()
            if not c:
                continue
            r = common(c)
            if r is None:
                if c[0] == "type":
                    st_["typing"] = c[1] == "on"
                    r = "ok"
                elif c[0] == "state":
                    n = u.GetWindowTextLengthW(st_["edit"])
                    b = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(st_["edit"], b, n + 1)
                    keys = sorted({f"{m:#x}:{v:#x}" for m, v in st_["keys"] if v != TYPE_VK})
                    r = (f"fg={int(u.GetForegroundWindow() == st_['hwnd'])} menu={st_['menu']} text={b.value!r} "
                         f"taps={st_['taps']} keys={','.join(keys)}")
                    st_["keys"].clear()
                    st_["menu"] = 0
                elif c[0] == "cancelmenu":
                    u.PostMessageW(st_["hwnd"], 0x001F, 0, 0)  # WM_CANCELMODE
                    r = "ok"
            say(r if r is not None else "?")

    @WNDPROC
    def proc(h, m, w, lp):
        if m == 0x0211:  # WM_ENTERMENULOOP: its menu bar opened
            st_["menu"] += 1
        if m == 0x0002:
            u.PostQuitMessage(0)
        return u.DefWindowProcW(h, m, w, lp)

    class WNDCLASS(ctypes.Structure):
        _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                    ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                    ("lpszClassName", wt.LPCWSTR)]

    hi = k.GetModuleHandleW(None)
    wc = WNDCLASS(lpfnWndProc=proc, hInstance=hi, hbrBackground=6, lpszClassName="AuraPruebaFocoUsuario")
    u.RegisterClassW(ctypes.byref(wc))
    menu, sub = u.CreateMenu(), u.CreateMenu()
    u.AppendMenuW(sub, 0, 101, "&Nuevo")
    u.AppendMenuW(menu, 0x10, sub, "&Archivo")
    h = u.CreateWindowExW(0, "AuraPruebaFocoUsuario", title, 0x10CF0000, 460, 90, 420, 220, None, menu, hi, None)
    st_["edit"] = u.CreateWindowExW(0, "EDIT", "", 0x50800000, 10, 10, 380, 24, h, None, hi, None)
    st_["hwnd"] = h
    u.SetFocus(st_["edit"])
    say(f"hwnd {h:#x} pid {k.GetCurrentProcessId()}")
    threading.Thread(target=cmds, daemon=True).start()
    threading.Thread(target=typer, daemon=True).start()
    msg = wt.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message in (0x100, 0x101, 0x102, 0x104, 0x105, 0x106):  # key, char, syskey, syschar
            st_["keys"].append((msg.message, msg.wParam))
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))


if len(sys.argv) > 2 and sys.argv[1] == "--ayudante":
    helper_main(sys.argv[2], sys.argv[3])
    sys.exit(0)


# ------------------------------------------------------------------ the test
import desktop  # noqa: E402
import system_tools as st  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, str(info)[:400].replace("\n", " | "), flush=True)
    fails += 0 if ok else 1


class Helper:
    def __init__(self, mode: str, title: str):
        self.p = subprocess.Popen([sys.executable, "-u", str(Path(__file__).resolve()), "--ayudante", mode, title],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
                                  encoding="utf-8", creationflags=0x08000000)
        line = self.p.stdout.readline().split()
        self.hwnd, self.pid = int(line[1], 16), int(line[3])

    def cmd(self, c: str) -> str:
        self.p.stdin.write(c + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().strip()

    def close(self):
        try:
            self.cmd("quit")
        except (OSError, ValueError):
            pass
        try:
            self.p.wait(3)
        except subprocess.TimeoutExpired:
            self.p.kill()


def fg() -> int:
    return st.user32.GetForegroundWindow() or 0


def user_in_front(a: Helper, b: Helper) -> bool:
    """«usuario» in front with its own recent synthetic typing (the locked state). Uses only documented rights:
    the foreground process (destino, after a success) lets usuario's process take the foreground."""
    if fg() != b.hwnd:
        if fg() == a.hwnd:
            a.cmd(f"allow {b.pid}")
        b.cmd("front")
    if fg() != b.hwnd:
        return False
    b.cmd("type on")
    time.sleep(0.4)
    b.cmd("state")  # clears its log
    return fg() == b.hwnd


def no_harm(b: Helper, what: str) -> None:
    b.cmd("type off")
    s = b.cmd("state")
    mods = st.modifiers_down()
    check(f"{what}: ninguna tecla modificadora quedó pulsada", not mods, [hex(v) for v in mods])
    check(f"{what}: la app del usuario no recibió ningún carácter ni abrió su menú",
          "menu=0" in s and "text=''" in s and "0x102" not in s and "0x106" not in s, s)
    b.cmd("cancelmenu")


user_fg = fg()
locked = st.session_locked()
print(f"sesión {'BLOQUEADA' if locked else 'desbloqueada'}; ventana delante: {user_fg:#x}", flush=True)
a = b = None
try:
    a = Helper("destino", f"Artemis prueba foco destino {os.getpid()}")
    b = Helper("usuario", f"Artemis prueba foco usuario {os.getpid()}")
    time.sleep(1.2)

    # -------------------------------------------------------------- honest results (any state)
    t0 = time.perf_counter()
    r = st.bring_to_front(0x7FFFFFF0)
    check("una ventana que no existe: falla al momento, sin decir hecho", not r["ok"] and r["why"] == "gone"
          and time.perf_counter() - t0 < 0.1, r)
    st._last_front.r = {"ok": False, "why": "refused", "flashed": True}
    msg = st.front_failure("la ventana X", "no pulsé nada")
    check("el mensaje de fallo dice por qué y que haga clic en el botón que parpadea",
          "parpadear" in msg and "haz clic" in msg and "no pulsé nada" in msg, msg)
    st._last_front.r = {"ok": False, "why": "locked", "flashed": True}
    check("con la sesión bloqueada lo dice", "bloqueada" in st.front_failure("la ventana X"),
          st.front_failure("la ventana X"))

    # -------------------------------------------------------------- acting WITHOUT the focus (any state)
    before = fg()
    els = desktop.run("elementos", {"xid": hex(a.hwnd)})
    ids = {m.group(2): m.group(1) for m in re.finditer(r"\[(\d+)\] [^«\n]*«([^»]*)»", els["text"])}
    times = []
    for n in range(2):
        t0 = time.perf_counter()
        rr = desktop.run("pulsar", {"id": ids.get("Botón destino")})
        times.append(round(time.perf_counter() - t0, 2))
    s = a.cmd("state")
    check("pulsar sin foco: el clic llega (2) y cada uno tarda < 0,3 s", "clicks=2" in s and max(times) < 0.3,
          f"{times} {s} {rr['text']}")
    t0 = time.perf_counter()
    rr = desktop.run("pulsar", {"id": ids.get("Dos")})
    dt = time.perf_counter() - t0
    s = a.cmd("state")
    check("seleccionar una fila sin foco < 0,3 s", "sel=['Dos']" in s and dt < 0.3, f"{dt:.2f} {s} {rr['text']}")
    t0 = time.perf_counter()
    rr = desktop.run("escribir", {"id": ids.get("Campo destino"), "texto": "hola foco"})
    dt = time.perf_counter() - t0
    s = a.cmd("state")
    check("escribir en un campo sin foco (su valor) < 0,3 s", "text='hola foco'" in s and dt < 0.3,
          f"{dt:.2f} {s} {rr['text']}")
    check("pulsar, seleccionar y escribir no cambiaron la ventana de delante", fg() == before,
          f"{before:#x} -> {fg():#x}")

    if locked:
        # ---------------------------------------------------------- locked session: honest at once, no input
        mods0 = st.modifiers_down()
        t0 = time.perf_counter()
        r = st.bring_to_front(a.hwnd)
        dt = time.perf_counter() - t0
        check("sesión bloqueada: no la pone delante y lo dice al momento (< 0,2 s, sin probar teclas)",
              not r["ok"] and r["why"] == "locked" and dt < 0.2 and not r["tried"], r)
        check("sesión bloqueada: ninguna tecla modificadora quedó pulsada", st.modifiers_down() == mods0)
        rr = desktop.run("enfocar", {"xid": hex(a.hwnd)})
        check("enfocar con la sesión bloqueada: honesto (no «Delante»)", not rr["ok"] and "bloqueada" in rr["text"],
              rr["text"])
        print("[SKIP] reproducir el bloqueo de primer plano: la sesión está bloqueada (pantalla de bloqueo delante); "
              "nada puede ponerse delante así. Corre la prueba con la sesión desbloqueada.", flush=True)
    else:
        # ---------------------------------------------------------- the foreground lock, reproduced
        r = st.bring_to_front(b.hwnd)
        check("la ventana «usuario» se pone delante para empezar", r["ok"], r)
        if r["ok"] and user_in_front(a, b):
            # does the lock reproduce? a bare SetForegroundWindow from here must be refused
            r = st.bring_to_front(a.hwnd, steps=[("set", st._step_set)])
            reproduced = not r["ok"]
            print(f"bloqueo reproducido con tecleo sintético: {reproduced} ({r})", flush=True)
            if reproduced:
                check("si nada funciona: honesto y su botón parpadea", r["why"] == "refused" and r["flashed"], r)
            no_harm(b, "SetForegroundWindow solo")
            if "--pasos" in sys.argv:
                for name, fn in st.FRONT_STEPS:
                    if not user_in_front(a, b):
                        check(f"paso {name}: «usuario» delante", False)
                        continue
                    r = st.bring_to_front(a.hwnd, steps=[(name, fn)])
                    print(f"  paso {name:8s} ok={r['ok']} {r['ms']} ms", flush=True)
                    no_harm(b, f"paso {name}")
            if user_in_front(a, b):
                r = st.bring_to_front(a.hwnd)
                check("la escalera la pone delante con «usuario» tecleando (GetForegroundWindow)",
                      r["ok"] and fg() == a.hwnd, r)
                print(f"  funcionó: {r['how']} en {r['ms']} ms (probó {r['tried']})", flush=True)
                no_harm(b, "escalera")
            a.cmd("minimize")
            time.sleep(0.4)
            if user_in_front(a, b):
                r = st.bring_to_front(a.hwnd)
                check("minimizada: la restaura y la pone delante", r["ok"] and fg() == a.hwnd
                      and not st.user32.IsIconic(a.hwnd), r)
                print(f"  minimizada: {r['how']} en {r['ms']} ms (probó {r['tried']})", flush=True)
                no_harm(b, "minimizada")
        else:
            print("[SKIP] no pude poner delante la ventana «usuario» (otra app tiene el foco y Windows no lo cede): "
                  "no se puede reproducir el bloqueo sin tocar las ventanas del usuario.", flush=True)
finally:
    for h in (b, a):
        if h is not None:
            h.close()
    if user_fg and st.user32.IsWindow(user_fg) and fg() != user_fg and not st.session_locked():
        st.activate_verified(user_fg)  # give the focus back where it was
    mods = st.modifiers_down()
    check("al terminar ninguna tecla modificadora está pulsada", not mods, [hex(v) for v in mods])

print("FAILS:", fails)
sys.exit(1 if fails else 0)
