#!/usr/bin/python3
"""GTK thread-safety checks for Artemis (system Python, no real desktop, no API calls).

1. STATIC (always): flags GTK / GDK / Wnck / GLib-source calls made in functions reachable from a thread
   entry point. GTK is not thread-safe: touching a widget, a Wnck window or a GLib source from a worker
   corrupts the main loop and ends in "Segmentation fault" inside Gtk.main().

   How it works (deliberately simple, name based, per module):
   - thread roots = `threading.Thread(target=f)`, `threading.Timer(_, f)` (f = name, self.method, or a lambda /
     nested def in the same function) plus the audio/worker callbacks in EXTRA_ROOTS (tts on_level etc.).
   - reachable = roots plus every function of the same module they call by `name(...)` / `self.name(...)`
     (transitively). Nested defs and lambdas count as part of their enclosing function.
   - NOT followed: anything handed to `GLib.idle_add` / `on_main` / `atspi` (those run on the right thread),
     and `# gtk-thread-ok` lines (a call that was reviewed: say why in the comment).
   - flagged calls: attribute use on `Gtk.` / `Gdk.` / `Wnck.` (except enum constants), GLib.source_remove /
     timeout_add* / MainContext.iteration, and widget-looking methods (queue_draw, set_text, show, hide,
     present, destroy, move, resize, ... see WIDGET_METHODS).
   Known limits: no cross-module calls, no dynamic dispatch; it is a net for the usual mistake, not a proof.
   Browser files (aura_browser.py, browser_*.py) are another agent's and are skipped.

2. STRESS (only with `--stress` or AURA_STRESS=1; needs Xvfb on DISPLAY=:91): drives HUD.set_aura_level /
   set_aura_spectrum / set_mode, companion level and overlay setters from threads the way tts does, for
   ~STRESS_SECONDS (default 60), with the GTK loop running. Run it under faulthandler:
       DISPLAY=:91 python3 -X faulthandler aura/tests/test_gtk_threads.py --stress
   Never use DISPLAY=:0.

Run: python3 aura/tests/test_gtk_threads.py   (exit 1 when something is flagged)
"""
from __future__ import annotations

import ast
import os
import sys
import threading
import time
from pathlib import Path

UI = Path(__file__).resolve().parent.parent
SKIP = ("aura_browser.py", "browser_", "tests")
OK_MARK = "gtk-thread-ok"

# callbacks that run on a worker thread though no Thread(target=...) names them in their own module
EXTRA_ROOTS = {
    "aura_app.py": ["_aura_level", "_hud", "_read", "_read_task", "_start_services", "_media_loop"],
    "tts.py": ["_loop", "_level_loop", "_run", "work"],
}
WIDGET_METHODS = {
    "queue_draw", "queue_resize", "set_text", "set_markup", "set_label", "show", "show_all", "hide", "present",
    "destroy", "move", "resize", "set_visible", "grab_focus", "set_opacity", "set_sensitive", "get_text",
    "set_title", "set_from_pixbuf", "set_active", "set_value", "get_window", "set_keep_above",
    "queue_draw_area", "set_size_request", "input_shape_combine_region", "get_visible", "get_allocation",
    "set_tooltip_text", "popup", "popdown", "grab_add", "grab_remove",
}
GLIB_UNSAFE = {"source_remove", "timeout_add", "timeout_add_seconds", "idle_add_full"}
GTK_ROOTS = {"Gtk", "Gdk", "Wnck", "GdkX11", "Atspi"}  # Atspi: libatspi is not thread-safe, one thread only
# accessible/AT-SPI methods: only legal inside functions run through system_tools.atspi()
AX_METHODS = {"get_child_at_index", "get_child_count", "get_state_set", "get_role", "get_process_id",
              "get_role_name", "get_toolkit_name", "get_application", "get_parent", "get_action_name"}
SINK_EXEMPT = {"atspi", "_ax_start", "on_main", "wait"}  # the marshalling helpers themselves
MAINTHREAD_WRAPPERS = {"idle_add", "on_main", "_on_main", "_main", "do", "main", "atspi", "post", "timeout_add_main"}


def _modules():
    for p in sorted(UI.glob("*.py")):
        if p.name.startswith(SKIP[1]) or p.name == SKIP[0]:
            continue
        yield p


class Mod:
    def __init__(self, path: Path):
        self.path = path
        self.src = path.read_text(encoding="utf-8").splitlines()
        self.tree = ast.parse("\n".join(self.src))
        self.funcs: dict[str, list[ast.AST]] = {}
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs.setdefault(n.name, []).append(n)

    @staticmethod
    def _name(node) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
            return node.attr
        return None

    def roots(self) -> list[ast.AST]:
        out: list[ast.AST] = []
        for n in ast.walk(self.tree):
            if not isinstance(n, ast.Call):
                continue
            f = n.func
            fname = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            tgt = None
            if fname == "Thread":
                tgt = next((k.value for k in n.keywords if k.arg == "target"), None)
            elif fname == "Timer" and len(n.args) >= 2:
                tgt = n.args[1]
            if tgt is None:
                continue
            if isinstance(tgt, ast.Lambda):
                out.append(tgt)
            else:
                nm = self._name(tgt)
                out.extend(self.funcs.get(nm or "", []))
        for nm in EXTRA_ROOTS.get(self.path.name, []):
            out.extend(self.funcs.get(nm, []))
        # tool handlers: the engine runs every tool of a TOOLS / EXTRA registry off the GTK thread
        for n in self.tree.body:
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in ("TOOLS", "EXTRA")
                                                 for t in n.targets) and isinstance(n.value, ast.Dict):
                for v in n.value.values:
                    for x in ast.walk(v):
                        if isinstance(x, ast.Name):
                            out.extend(self.funcs.get(x.id, []))
        return out

    def aliases(self) -> dict[str, str]:
        """local name -> module stem, for `import system_tools as st` / `import desktop`."""
        out = {}
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    out[a.asname or a.name] = a.name
        return out

    def _calls(self, fn) -> set[str]:
        names = set()
        for n in self._walk_threadside(fn):
            if isinstance(n, ast.Call):
                nm = self._name(n.func)
                if nm and nm not in SINK_EXEMPT:
                    names.add(nm)
        return names

    def _walk_threadside(self, fn):
        """Walk fn, but not into arguments handed to idle_add/on_main/atspi (they run elsewhere)."""
        marshalled = set()  # nested defs handed to idle_add/on_main/atspi: they run on the other thread
        for c in ast.walk(fn):
            if isinstance(c, ast.Call):
                cf = c.func
                if (cf.attr if isinstance(cf, ast.Attribute) else getattr(cf, "id", "")) in MAINTHREAD_WRAPPERS:
                    marshalled.update(a.id for a in c.args if isinstance(a, ast.Name))
        stack = [fn]
        while stack:
            n = stack.pop()
            if n is not fn and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in marshalled:
                continue
            yield n
            if isinstance(n, ast.Call):
                f = n.func
                fname = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                if fname in MAINTHREAD_WRAPPERS:
                    stack.extend(ast.iter_child_nodes(n.func))  # only the callee expression
                    continue
            stack.extend(ast.iter_child_nodes(n))

    def reachable(self) -> list[ast.AST]:
        seen: dict[int, ast.AST] = {}
        self.chain: dict[int, str] = {}
        todo = list(self.roots())
        for r in todo:
            self.chain[id(r)] = getattr(r, "name", "<lambda>")
        while todo:
            fn = todo.pop()
            if id(fn) in seen:
                continue
            seen[id(fn)] = fn
            for nm in self._calls(fn):
                for g in self.funcs.get(nm, []):
                    self.chain.setdefault(id(g), f"{self.chain[id(fn)]} -> {nm}")
                    todo.append(g)
        return list(seen.values())

    def sinks(self) -> set[str]:
        """Names of functions that touch GTK/Wnck/GLib sources unmarshalled (directly or via same-module calls)."""
        if getattr(self, "_sinks", None) is not None:
            return self._sinks
        sk: set[str] = set()
        changed = True
        while changed:
            changed = False
            for nm, fns in self.funcs.items():
                if nm in sk or nm in SINK_EXEMPT:
                    continue
                for fn in fns:
                    if self.unsafe_in(fn, cross=False) or self._calls(fn) & sk:
                        sk.add(nm)
                        changed = True
                        break
        self._sinks = sk
        return sk

    def unsafe_in(self, fn, cross: bool = True) -> list[tuple[int, str]]:
        hits = []
        al = self.aliases() if cross else {}
        for n in self._walk_threadside(fn):
            if cross and isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in al:
                mod = al[n.value.id]
                if mod in MODS and n.attr in MODS[mod].sinks() and OK_MARK not in self.src[n.lineno - 1]:
                    hits.append((n.lineno, f"{mod}.{n.attr} (main-thread only)"))
            if not isinstance(n, ast.Attribute):
                continue
            line = n.lineno
            if OK_MARK in self.src[line - 1]:
                continue
            base = n.value
            if isinstance(base, ast.Name) and base.id in GTK_ROOTS:
                if n.attr[:1].isupper() or n.attr.isupper():  # Gtk.Window / Gdk.EventMask.X: constants and types
                    continue
                hits.append((line, f"{base.id}.{n.attr}"))
            elif n.attr in AX_METHODS:
                hits.append((line, f"<accessible>.{n.attr}() outside system_tools.atspi()"))
            elif isinstance(base, ast.Name) and base.id == "GLib" and n.attr in GLIB_UNSAFE:
                hits.append((line, f"GLib.{n.attr}"))
            elif n.attr in WIDGET_METHODS and isinstance(base, (ast.Attribute, ast.Name)):
                owner = base.id if isinstance(base, ast.Name) else base.attr
                if owner in ("self", "cls", "os", "sys", "json", "time", "str", "re", "queue", "q", "subprocess",
                             "st", "store", "d", "dict", "set", "list", "stack", "path", "p", "t", "s", "m",
                             "text", "lines", "parts", "out", "cv", "_cv", "lock", "ev", "event", "tasks", "items"):
                    # self.show() could be a widget on a Gtk subclass: only flag when the class is a Gtk one
                    if owner not in ("self", "cls") or not self._gtk_class(fn):
                        continue
                hits.append((line, f"{owner}.{n.attr}()"))
        return hits

    def _gtk_class(self, fn) -> bool:
        for c in ast.walk(self.tree):
            if isinstance(c, ast.ClassDef) and any(fn is m or any(fn is x for x in ast.walk(m)) for m in c.body
                                                   if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))):
                for b in c.bases:
                    txt = ast.unparse(b)
                    if txt.startswith(("Gtk.", "Gdk.")):
                        return True
        return False


MODS: dict[str, Mod] = {}


def scan() -> list[str]:
    problems = []
    mods = []
    for p in _modules():
        try:
            m = Mod(p)
        except SyntaxError as exc:
            problems.append(f"{p.name}: does not parse: {exc}")
            continue
        MODS[p.stem] = m
        mods.append(m)
    for m in mods:
        p = m.path
        seen = set()
        for fn in m.reachable():
            for line, what in m.unsafe_in(fn):
                if (line, what) not in seen:
                    seen.add((line, what))
                    name = getattr(fn, "name", "<lambda>")
                    problems.append(f"{p.name}:{line}: {what} reachable from a thread ({m.chain[id(fn)]}); "
                                    f"marshal with GLib.idle_add or mark `# {OK_MARK}: why`")
    return sorted(problems)


# ---------------------------------------------------------------------------------------------- stress
def stress(seconds: float) -> int:
    import faulthandler
    faulthandler.enable()
    if os.environ.get("DISPLAY", "") in ("", ":0", ":0.0"):
        print("stress: set DISPLAY=:91 (Xvfb); refusing to touch the real display")
        return 2
    sys.path.insert(0, str(UI))
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk
    import hud as hudmod

    import companion as compmod
    import overlay as ovmod

    h = hudmod.Hud()
    comp = compmod.Companion(lambda ok: None, lambda: None)
    comp.tip = (400.0, 300.0)  # the app sets it on the first frame tick
    comp.show_all()
    ov = ovmod.Overlay()
    errors: list[str] = []
    stop = threading.Event()
    counts = {"hud": 0, "comp": 0, "overlay": 0}

    def spec():  # tts._level_loop: spectrum ~31/s, level ~20/s, called straight from the worker thread
        i = 0
        while not stop.is_set():
            i += 1
            try:
                h.set_aura_spectrum([(i % 16) / 16.0] * 16)
                if i % 2:
                    h.set_aura_level((i % 10) / 10.0)
                if i % 40 == 0:
                    h.set_mode("speaking" if (i // 40) % 2 else "idle")
                if i % 400 == 0:
                    h.hide_now()
                counts["hud"] += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))
            time.sleep(0.032)

    def mic():  # ear reader: levels and states reach the GUI through GLib.idle_add, as aura_app does
        i = 0
        while not stop.is_set():
            i += 1
            try:
                h.set_user_level((i % 7) / 7.0)
                h.set_user_spectrum([(i % 5) / 5.0] * 16)
                h.set_mode("listening" if i % 50 < 25 else "thinking")
                GLib.idle_add(lambda v=(i % 9) / 9.0: (comp.set_level(v), False)[1])
                if i % 30 == 0:
                    st = ("thinking", "working", "done", "idle", "listening")[(i // 30) % 5]
                    GLib.idle_add(lambda st=st: (comp.set_state(st), False)[1])
                    GLib.idle_add(lambda i=i: (comp.transcript(f"prueba {i}", live=bool(i % 2)), False)[1])
                counts["comp"] += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))
            time.sleep(0.05)

    def drawer():  # a tool thread drawing and clearing on the overlay (marshalled by Overlay._in_main)
        i = 0
        while not stop.is_set():
            i += 1
            try:
                ov.draw([{"forma": "circulo", "x": 200 + (i % 50) * 10, "y": 300, "w": 80, "h": 80, "id": f"s{i % 5}",
                          "segundos": 1.5}])
                if i % 4 == 0:
                    ov.clear()
                counts["overlay"] += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))
            time.sleep(0.4)

    def ax():  # optional (AURA_STRESS_ATSPI=1, needs a private `dbus-run-session`): the AT-SPI thread walks the tree
        import system_tools as stl
        from gi.repository import GLib as _G

        def walk():
            stack, n = [stl.Atspi.get_desktop(0)], 0
            while stack and n < 3000:
                a = stack.pop()
                n += 1
                try:
                    a.get_name()
                    a.get_state_set()
                    stack.extend(c for c in (a.get_child_at_index(i) for i in range(min(a.get_child_count(), 60)))
                                 if c is not None)
                except _G.Error:
                    pass
            return n

        while not stop.is_set():
            try:
                counts["atspi"] = counts.get("atspi", 0) + stl.atspi(walk, timeout=20)
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))
            time.sleep(0.05)

    funcs = [spec, mic, drawer] + ([ax] if os.environ.get("AURA_STRESS_ATSPI") == "1" else [])
    ths = [threading.Thread(target=f, daemon=True, name=f.__name__) for f in funcs]
    for t in ths:
        t.start()
    GLib.timeout_add(int(seconds * 1000), lambda: (Gtk.main_quit(), False)[1])
    Gtk.main()
    stop.set()
    for t in ths:
        t.join(2)
    print(f"stress: {seconds:.0f} s, calls={counts}, errors={len(errors)} {errors[:3]}")
    return 1 if errors else 0


BAD_FIXTURE = """
import threading
from gi.repository import GLib, Gtk
class W:
    def start(self):
        threading.Thread(target=self._work, daemon=True).start()
    def _work(self):
        self.helper()
    def helper(self):
        self.label.set_text("x")
        GLib.source_remove(self.tid)
        GLib.idle_add(self.fine)
    def fine(self):
        self.label.set_text("ok")
"""


def selftest() -> int:
    """The scanner must flag a worker thread touching a widget and a GLib source, and not the idle_add'd method."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bad.py"
        p.write_text(BAD_FIXTURE)
        m = Mod(p)
        hits = {(w) for fn in m.reachable() for _l, w in m.unsafe_in(fn)}
    ok = hits == {"label.set_text()", "GLib.source_remove"}
    print(f"selftest: {'ok' if ok else 'FAILED'} {sorted(hits)}")
    return 0 if ok else 1


def structure() -> list[str]:
    """Rules about HOW the code is built (cheap text checks)."""
    out = []
    st = (UI / "system_tools_linux.py").read_text(encoding="utf-8")
    for need in ("GLib.MainContext.new()", "push_thread_default()", "Atspi.set_main_context(ctx)", "GLib.MainLoop(ctx)"):
        if need not in st:
            out.append(f"system_tools.py: the AT-SPI loop must run its OWN context (missing `{need}`): libatspi "
                       "dispatched on the GTK default context corrupts the heap")
    if "_atspi_pin_context()" not in st:
        out.append("system_tools.py: _atspi_pin_context() is not called: libatspi attaches its P2P connections to "
                   "g_main_context_default() (the GTK loop) unless its import is pinned to the AT-SPI context")
    for p in _modules():
        if p.name == "gtk_safe.py":
            continue
        for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if "GLib.source_remove(" in ln and OK_MARK not in ln and not ln.lstrip().startswith("#"):
                out.append(f"{p.name}:{i}: raw GLib.source_remove: use gtk_safe.source_remove (double-remove safe)")
    return out


def main(argv: list[str]) -> int:
    if selftest():
        return 1
    probs = scan() + structure()
    for p in probs:
        print("UNSAFE", p)
    print(f"static: {len(probs)} unsafe site(s)")
    rc = 1 if probs else 0
    if "--stress" in argv or os.environ.get("AURA_STRESS") == "1":
        secs = float(os.environ.get("STRESS_SECONDS", "60"))
        rc = max(rc, stress(secs))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
