"""_goto_tab must go straight to a far tab (accessibility action, else Chromium tab search), never walk there
with ctrl+PgDn (20/12: with 114 tabs it activated every tab on the way). No real display input: all faked.

Run: DISPLAY=:91 /usr/bin/python3 aura/tests/test_goto_direct.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if sys.platform != "linux":  # the Linux tab switcher (AT-SPI + xdotool); Windows' is in test_windows_desktop.py
    print("skip: solo Linux")
    sys.exit(0)
import system_tools as st  # noqa: E402

FAILS = 0


def check(name, cond):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name)


def run(n, active, target, ax_ok):
    tabs = [{"title": f"Tab {k}", "url": f"https://t{k}.example"} for k in range(n)]
    state = {"cur": active}
    pressed, typed = [], []

    def press(*keys):
        pressed.extend(keys)
        for k in keys:
            if k.startswith("ctrl+") and k[5:].isdigit():
                d = int(k[5:])
                state["cur"] = n - 1 if d == 9 else d - 1
            elif k == "ctrl+Next":
                state["cur"] = (state["cur"] + 1) % n
            elif k == "ctrl+Prior":
                state["cur"] = (state["cur"] - 1) % n
            elif k == "Return" and typed:
                state["cur"] = target  # the tab search found it
        return True

    def fake_atspi(fn, q, *a, **k):
        if ax_ok:
            state["cur"] = target
            return {"name": tabs[target]["title"], "pid": 1, "ext": None}
        return None

    real_atspi, real_xdo = st.atspi, st.xdo
    st.atspi = fake_atspi
    st.xdo = lambda *args, **kw: (typed.append(args), True)[1]
    try:
        ok = st._goto_tab({"xid": 1, "title": ""}, tabs, active, target, press=press,
                          title=lambda: tabs[state["cur"]]["title"] + " - Brave", front=lambda: True, timeout=0.6)
    finally:
        st.atspi, st.xdo = real_atspi, real_xdo
    return ok, pressed, typed


ok, pressed, typed = run(114, 0, 30, ax_ok=True)
check("far tab via accessibility: reached", ok)
check("far tab via accessibility: no ctrl+PgDn walk", not any(k in ("ctrl+Next", "ctrl+Prior") for k in pressed))

ok, pressed, typed = run(114, 0, 30, ax_ok=False)
check("far tab via tab search: reached", ok)
check("far tab via tab search: used ctrl+shift+a + typed title", "ctrl+shift+a" in pressed and typed)
check("far tab via tab search: no ctrl+PgDn walk", not any(k in ("ctrl+Next", "ctrl+Prior") for k in pressed))

ok, pressed, typed = run(114, 0, 3, ax_ok=False)
check("tab 4: ctrl+4 directly", ok and pressed == ["ctrl+4"])

ok, pressed, typed = run(114, 0, 113, ax_ok=False)
check("last tab: ctrl+9", ok and pressed == ["ctrl+9"])

ok, pressed, typed = run(114, 40, 41, ax_ok=False)
check("neighbour tab: one ctrl+PgDn at most 2", ok and pressed.count("ctrl+Next") <= 2 and "ctrl+shift+a" not in pressed)

print("FAILS", FAILS)
sys.exit(1 if FAILS else 0)
