#!/usr/bin/python3
"""Native-messaging host for the Artemis browser extension (stdlib only), one per running browser.

The browser starts this process (stdin/stdout = native-messaging framing: 4-byte little-endian length + JSON).
When the extension says hello, the host works out which browser started it (the name of its parent process:
brave, chrome, chromium, edge, vivaldi, opera, firefox, librewolf) and listens on its own unix socket (mode 600):
    <dir>/aura-browser-<browser>-<hostpid>.sock      dir = $AURA_BROWSER_DIR, else $XDG_RUNTIME_DIR, else /tmp
Artemis sends one JSON line {"cmd", "args"} and gets one JSON line back; "host_ping" is answered here with
{host, browser, pid (the browser's), pids (it and its ancestors), hello, since}. Several browsers (or profiles) can be
connected at once: each has its own socket, Artemis chooses (see aura_browser.py).
"""
import json
import os
import re
import socket
import struct
import sys
import threading
import time

TIMEOUT = 2.8  # default: a command the extension does not answer by then fails (Artemis's limit is 3 s); a request may ask for more ("timeout", max 45 s) when it waits for the page


def run_dir() -> str:
    d = os.environ.get("AURA_BROWSER_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    return d if d and os.path.isdir(d) else "/tmp"


KINDS = (("librewolf", "librewolf"), ("brave", "brave"), ("msedge", "edge"), ("microsoft-edge", "edge"),
         ("vivaldi", "vivaldi"), ("opera", "opera"), ("chromium", "chromium"), ("chrome", "chrome"),
         ("firefox", "firefox"), ("zen", "zen"), ("safari", "safari"))


def _proc(pid: int, what: str) -> str:
    try:
        if what == "exe":
            return os.readlink(f"/proc/{pid}/exe")
        return open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
    except OSError:
        return ""


def _ppid(pid: int) -> int:
    try:
        return int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def detect(hint: str = "") -> tuple[str, int, list[int]]:
    """-> (browser name, browser pid, [pid and ancestors]) from the process that started this host."""
    pid = os.getppid()
    chain, p = [], pid
    while p > 1 and len(chain) < 5:
        chain.append(p)
        p = _ppid(p)
    for q in chain:
        probe = (os.path.basename(_proc(q, "exe")) + " " + _proc(q, "cmd").split(" ", 1)[0]).lower()
        for key, name in KINDS:
            if key in probe:
                return name, q, chain
    return (re.sub(r"[^a-z0-9]", "", hint.lower()) or "browser"), pid, chain


out_lock = threading.Lock()
pending: dict[int, tuple] = {}  # internal id -> (event, [reply])
pend_lock = threading.Lock()
counter = [0]
state = {"hello": None, "since": time.time(), "browser": "browser", "pid": 0, "pids": [], "last_client": 0.0}


def read_msg():
    raw = sys.stdin.buffer.read(4)
    if len(raw) < 4:
        return None
    n = struct.unpack("<I", raw)[0]
    data = sys.stdin.buffer.read(n)
    if len(data) < n:
        return None
    return json.loads(data.decode("utf-8"))


def send_msg(obj) -> None:
    b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    with out_lock:
        sys.stdout.buffer.write(struct.pack("<I", len(b)) + b)
        sys.stdout.buffer.flush()


def ask(cmd, args, timeout=TIMEOUT):
    with pend_lock:
        counter[0] += 1
        i = counter[0]
        ev = threading.Event()
        box: list = []
        pending[i] = (ev, box)
    try:
        send_msg({"id": i, "cmd": cmd, "args": args})
    except OSError:
        pending.pop(i, None)
        return {"ok": False, "error": "el navegador se cerró"}
    if not ev.wait(timeout):
        pending.pop(i, None)
        if cmd != "ping":
            threading.Thread(target=sigue_viva, daemon=True).start()
        return {"ok": False, "error": "el navegador no respondió"}
    return box[0]


def sigue_viva() -> None:
    """The extension did not answer: if it does not answer a plain hello either, this end is of no use (Firefox,
    30 s mute). It leaves: the extension connects again, and meanwhile Artemis reads the window without it."""
    if not _dudando.acquire(blocking=False):
        return
    try:
        if not any(ask("ping", {}, 5).get("ok") for _ in range(3)):  # patient: a loaded machine stops for seconds too
            try:
                os.unlink(state["path"])
            except (OSError, KeyError):
                pass
            os._exit(0)
    finally:
        _dudando.release()


_dudando = threading.Lock()


def serve_client(conn: socket.socket) -> None:
    try:
        conn.settimeout(5)  # reading the request only
        buf = b""
        while b"\n" not in buf and len(buf) < 65536:
            chunk = conn.recv(8192)
            if not chunk:
                break
            buf += chunk
        if not buf.strip():
            return
        req = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        state["last_client"] = time.time()  # Artemis is there (she pings every ~3 s)
        cmd = str(req.get("cmd") or "")
        if cmd == "host_ping":  # answered here: the extension is connected (this process only exists for it)
            rep = {"ok": True, "data": {"host": os.getpid(), **{k: v for k, v in state.items() if k != "last_client"}}}
        else:
            try:
                wait = min(max(float(req.get("timeout") or TIMEOUT), 1.0), 45.0)
            except (TypeError, ValueError):
                wait = TIMEOUT
            rep = ask(cmd, req.get("args") or {}, wait)
        conn.sendall((json.dumps(rep, ensure_ascii=False) + "\n").encode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        try:
            conn.sendall((json.dumps({"ok": False, "error": str(exc)}) + "\n").encode())
        except OSError:
            pass
    finally:
        conn.close()


AURA_GONE = 12.0  # s without any request from Artemis -> the extension shows "Artemis no esta abierta"


def watch_aura() -> None:
    last = None
    while True:
        up = time.time() - state["last_client"] < AURA_GONE
        if up != last:
            last = up
            try:
                send_msg({"type": "status", "aura": up, "browser": state["browser"]})
            except OSError:
                return
        time.sleep(1.0)


def listen(path: str):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    try:
        s.bind(path)
    finally:
        os.umask(old)
    os.chmod(path, 0o600)
    s.listen(8)
    ino = os.stat(path).st_ino

    def loop():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=serve_client, args=(c,), daemon=True).start()

    threading.Thread(target=loop, daemon=True, name="aura-sock").start()
    return s, ino


def main() -> None:
    path, s, ino = None, None, None
    try:
        while True:
            m = read_msg()
            if m is None:
                break
            if m.get("type") == "hello":
                name, pid, chain = detect(str(m.get("browser") or ""))
                state.update(hello=m.get("version"), browser=name, pid=pid, pids=chain)
                if path is None:
                    path = os.path.join(run_dir(), f"aura-browser-{name}-{os.getpid()}.sock")
                    s, ino = listen(path)
                    state["path"] = path
                    threading.Thread(target=watch_aura, daemon=True, name="aura-watch").start()
                continue
            i = m.get("id")
            with pend_lock:
                slot = pending.pop(i, None)
            if slot:
                slot[1].append(m)
                slot[0].set()
    finally:
        try:
            if path and os.stat(path).st_ino == ino:  # only if it is still ours
                os.unlink(path)
        except OSError:
            pass
        if s:
            s.close()


if __name__ == "__main__":
    main()
