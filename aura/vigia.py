"""Where a thread is, without holding its frames.

`sys._current_frames()` hands a live reference to the frame: when that reference is the last one, the watchdog's
thread is the one that frees the frame's locals. If they are Wnck/GObject wrappers, libwnck is finalised off the GTK
thread and the whole app dies (g_object_unref -> libwnck -> g_hash_table_remove -> SIGSEGV).
faulthandler walks the stacks in C and only writes text: nothing is referenced, nothing is freed.
"""
from __future__ import annotations

import faulthandler
import linecache
import re
import tempfile
import threading

_HEAD = re.compile(r"^(Current thread|Thread) 0x([0-9a-fA-F]+)")
_FILE = re.compile(r'^\s+File "(.+)", line (\d+) in (.+)$')


def pilas() -> dict[int, list[tuple[str, int, str]]]:
    """{thread ident: [(file, line, function), ...]}, innermost call first."""
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as f:
        faulthandler.dump_traceback(file=f, all_threads=True)
        f.seek(0)
        text = f.read()
    out: dict[int, list] = {}
    cur: list = []
    for ln in text.splitlines():
        m = _HEAD.match(ln)
        if m:
            cur = out.setdefault(int(m.group(2), 16), [])
            continue
        m = _FILE.match(ln)
        if m:
            cur.append((m.group(1), int(m.group(2)), m.group(3)))
    return out


def donde(ident: int, limite: int = 5, dumped: dict | None = None) -> str:
    """One line with the last calls of that thread (outermost first), with their source."""
    fr = (dumped if dumped is not None else pilas()).get(ident) or []
    parts = []
    for name, line, func in reversed(fr[:limite]):
        src = linecache.getline(name, line).strip()
        parts.append(f"{name.rsplit('/', 1)[-1]}:{line} {func}" + (f" «{src[:90]}»" if src else ""))
    return " | ".join(parts)


def otros(ident: int, dumped: dict | None = None) -> str:
    """What the other threads were running (not the ones asleep in a wait): one of them may be holding the GIL."""
    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for tid, fr in (dumped if dumped is not None else pilas()).items():
        if tid in (ident, threading.get_ident()) or not fr:
            continue
        name, line, func = fr[0]
        if func in ("wait", "select", "poll", "accept", "_recv", "readinto", "read", "_wait_for_tstate_lock", "get") \
                or name.endswith(("threading.py", "selectors.py", "queue.py", "socket.py")):
            continue
        out.append(f"{names.get(tid, hex(tid))}: {name.rsplit('/', 1)[-1]}:{line} {func}")
    return "; ".join(out[:4])


def dormidos_en() -> str:
    """Threads of this process that are NOT in an ordinary sleep, as the kernel sees them: «aura-vocab D
    balance_pgdat». When the interface stops without using CPU, the one holding it is here (disk, memory, no CPU)."""
    import os
    names = {t.native_id: t.name for t in threading.enumerate()}
    out, yo = [], threading.get_native_id()
    try:
        tids = os.listdir("/proc/self/task")
    except OSError:
        return ""
    for tid in tids:
        try:
            with open(f"/proc/self/task/{tid}/stat") as f:
                st = f.read().rsplit(")", 1)[1].split()[0]
            if st == "S" or int(tid) == yo:
                continue
            with open(f"/proc/self/task/{tid}/wchan") as f:
                en = f.read().strip("0\n ")
        except (OSError, IndexError, ValueError):
            continue
        out.append(f"{names.get(int(tid), tid)} {st} {en}".strip())
    return "; ".join(out[:6])
