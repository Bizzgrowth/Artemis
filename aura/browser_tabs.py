"""Every tab of every browser window, read from the browser's own session files, so it works
without accessibility or flags.

- Chromium family (Brave, Chrome, Chromium, Edge, Vivaldi): the session file is an append-only
  log of commands (SNSS); replaying it gives the live windows, their tabs in order, each tab's
  current URL and title, and the selected tab.
- Firefox (and LibreWolf): sessionstore-backups/recovery.jsonlz4, a "mozLz40" header plus one
  LZ4 block, decoded here in pure Python (no lz4 module needed). Firefox rewrites it about every
  15 s, so a tab opened seconds ago may be missing.
"""

from __future__ import annotations

import glob
import json
import os
import struct

PROFILES = {
    "brave": "~/.config/BraveSoftware/Brave-Browser",
    "chrome": "~/.config/google-chrome",
    "chromium": "~/.config/chromium",
    "edge": "~/.config/microsoft-edge",
    "vivaldi": "~/.config/vivaldi",
}

SET_TAB_WINDOW, SET_TAB_INDEX, TAB_CLOSED_OLD, WINDOW_CLOSED_OLD = 0, 2, 3, 4
PRUNED_BACK, UPDATE_NAV, SET_SEL_NAV, SET_SEL_TAB = 5, 6, 7, 8
TAB_CLOSED, WINDOW_CLOSED, SET_ACTIVE_WINDOW, PRUNED = 16, 17, 20, 24


def _pickle_nav(p: bytes):
    """UpdateTabNavigation payload: pickle(tab_id, index, url, title, ...)."""
    off = 4  # pickle header: payload size
    tab_id, index = struct.unpack_from("<ii", p, off)
    off += 8
    n = struct.unpack_from("<i", p, off)[0]
    off += 4
    url = p[off:off + n].decode("utf-8", "replace")
    off += (n + 3) & ~3
    n = struct.unpack_from("<i", p, off)[0]
    off += 4
    title = p[off:off + n * 2].decode("utf-16-le", "replace")
    return tab_id, index, url, title


def _replay(path: str) -> list[dict]:
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"SNSS":
        return []
    tabs: dict[int, dict] = {}
    windows: dict[int, dict] = {}
    off = 8
    while off + 3 <= len(data):
        size = struct.unpack_from("<H", data, off)[0]
        if size == 0 or off + 2 + size > len(data):
            break
        cid = data[off + 2]
        p = data[off + 3:off + 2 + size]
        off += 2 + size
        try:
            if cid == SET_TAB_WINDOW:
                win, tab = struct.unpack_from("<ii", p)
                tabs.setdefault(tab, {"navs": {}, "sel": 0, "index": 0})["window"] = win
                windows.setdefault(win, {"sel": 0})
            elif cid == SET_TAB_INDEX:
                tab, idx = struct.unpack_from("<ii", p)
                tabs.setdefault(tab, {"navs": {}, "sel": 0})["index"] = idx
            elif cid == UPDATE_NAV:
                tab, idx, url, title = _pickle_nav(p)
                tabs.setdefault(tab, {"navs": {}, "sel": 0, "index": 0})["navs"][idx] = (url, title)
            elif cid == SET_SEL_NAV:
                tab, idx = struct.unpack_from("<ii", p)
                tabs.setdefault(tab, {"navs": {}, "sel": 0, "index": 0})["sel"] = idx
            elif cid == SET_SEL_TAB:
                win, idx = struct.unpack_from("<ii", p)
                windows.setdefault(win, {})["sel"] = idx
            elif cid in (TAB_CLOSED, TAB_CLOSED_OLD):
                tabs.pop(struct.unpack_from("<i", p)[0], None)
            elif cid in (WINDOW_CLOSED, WINDOW_CLOSED_OLD):
                win = struct.unpack_from("<i", p)[0]
                windows.pop(win, None)
                for t in [t for t, v in tabs.items() if v.get("window") == win]:
                    tabs.pop(t)
        except struct.error:
            continue
    out = []
    for win in windows:
        mine = sorted((v.get("index", 0), t, v) for t, v in tabs.items() if v.get("window") == win)
        items = []
        for pos, (_i, _t, v) in enumerate(mine):
            nav = v["navs"].get(v.get("sel", 0)) or (v["navs"][max(v["navs"])] if v["navs"] else ("", ""))
            items.append({"url": nav[0], "title": nav[1] or nav[0], "active": pos == windows[win].get("sel", 0)})
        if items:
            out.append({"window": win, "tabs": items})
    return out


# ------------------------------------------------------------------ Firefox
FIREFOX_DIRS = {
    "firefox": ("~/.mozilla/firefox", "~/snap/firefox/common/.mozilla/firefox",
                "~/.var/app/org.mozilla.firefox/.mozilla/firefox"),
    "librewolf": ("~/.librewolf", "~/.var/app/io.gitlab.librewolf-community/.librewolf"),
}
if os.name == "nt":  # Windows: the same session files, under %LOCALAPPDATA% (Chromium) and %APPDATA% (Firefox)
    _LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
    _ROAMING = os.environ.get("APPDATA") or os.path.expanduser("~/AppData/Roaming")
    PROFILES = {k: os.path.join(_LOCAL, v, "User Data") for k, v in (
        ("brave", "BraveSoftware/Brave-Browser"), ("chrome", "Google/Chrome"), ("chromium", "Chromium"),
        ("edge", "Microsoft/Edge"), ("vivaldi", "Vivaldi"))}
    FIREFOX_DIRS = {"firefox": (os.path.join(_ROAMING, "Mozilla/Firefox/Profiles"),),
                    "librewolf": (os.path.join(_ROAMING, "librewolf/Profiles"),)}
ALL = (*PROFILES, *FIREFOX_DIRS)


def lz4_block(src: bytes, size: int | None = None) -> bytes:
    """Decode one raw LZ4 block (the format inside Mozilla's .jsonlz4 files)."""
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        dst += src[i:i + lit]
        i += lit
        if i >= n:  # the last sequence has only literals
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = token & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        start = len(dst) - off
        if off == 0 or start < 0:
            raise ValueError("bloque LZ4 corrupto")
        if off >= ml:
            dst += dst[start:start + ml]
        else:  # overlapping copy: the last `off` bytes repeat
            pat = bytes(dst[start:])
            dst += (pat * (ml // off + 1))[:ml]
    if size is not None and len(dst) != size:
        raise ValueError(f"LZ4: {len(dst)} bytes, se esperaban {size}")
    return bytes(dst)


def read_mozlz4(path: str) -> bytes:
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"mozLz40\0":
        raise ValueError("no es un archivo mozLz4")
    return lz4_block(data[12:], struct.unpack_from("<I", data, 8)[0])


def firefox_tabs(browser: str = "firefox") -> list[dict] | None:
    files = []
    for d in FIREFOX_DIRS.get(browser, ()):
        files += glob.glob(os.path.join(os.path.expanduser(d), "*", "sessionstore-backups", "recovery.jsonlz4"))
    if not files:
        return None
    sess = json.loads(read_mozlz4(max(files, key=os.path.getmtime)))
    out = []
    for wi, win in enumerate(sess.get("windows") or []):
        sel = int(win.get("selected") or 1) - 1
        items = []
        for ti, tab in enumerate(win.get("tabs") or []):
            ents = tab.get("entries") or []
            k = int(tab.get("index") or len(ents)) - 1
            e = ents[k] if 0 <= k < len(ents) else (ents[-1] if ents else {})
            url = e.get("url") or ""
            items.append({"url": url, "title": e.get("title") or url, "active": ti == sel})
        if items:
            out.append({"window": wi, "tabs": items})
    return out


def browser_tabs(browser: str = "brave") -> list[dict] | None:
    """[{window, tabs: [{url, title, active}]}] for the live session, or None if unknown."""
    if browser in FIREFOX_DIRS:
        return firefox_tabs(browser)
    base = os.path.expanduser(PROFILES.get(browser, ""))
    files = glob.glob(os.path.join(base, "*", "Sessions", "Session_*"))
    if not files:
        return None
    # Chromium rotates session files: the newest can be a fresh, still almost empty snapshot.
    for f in sorted(files, key=os.path.getmtime, reverse=True)[:3]:
        try:
            got = _replay(f)
        except OSError:
            continue
        if got:
            return got
    return []


if __name__ == "__main__":
    import sys

    for w in browser_tabs(sys.argv[1] if len(sys.argv) > 1 else "brave") or []:
        print(f"ventana {w['window']}:")
        for i, t in enumerate(w["tabs"], 1):
            print(f"  {i}. {'*' if t['active'] else ' '} {t['title'][:70]}  <{t['url'][:60]}>")
