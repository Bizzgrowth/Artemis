#!/usr/bin/python3
"""Native-messaging host for the Aura browser extension (stdlib only), one per running browser.

The browser starts this process (stdin/stdout = native-messaging framing: 4-byte little-endian length + JSON).
When the extension says hello, the host works out which browser started it (the name of its parent process:
brave, chrome, chromium, edge, vivaldi, opera, firefox, librewolf) and listens on its own unix socket (mode 600):
    <dir>/aura-browser-<browser>-<hostpid>.sock      dir = $AURA_BROWSER_DIR, else $XDG_RUNTIME_DIR, else /tmp
Aura sends one JSON line {"cmd", "args"} and gets one JSON line back; "host_ping" is answered here with
{host, browser, pid (the browser's), pids (it and its ancestors), hello, since}. Several browsers (or profiles) can be
connected at once: each has its own socket, Aura chooses (see aura_browser.py).

Windows (Python has no AF_UNIX there): the host listens on 127.0.0.1, on a port the system picks, and writes
    <dir>/aura-browser-<browser>-<hostpid>.port     {"port", "token", "pid"}     dir = %LOCALAPPDATA%\\Aura\\run
with a DACL that lets only this user open it. Every request must carry that 256-bit random token ("token" in the
JSON line, compared in constant time) or it is refused before anything reaches the browser: another local user or
program can reach the port, but not the file.
"""
import hmac
import json
import os

import rutas  # noqa: E402
import re
import secrets
import socket
import struct
import sys
import threading
import time

WINDOWS = sys.platform == "win32"
MAX_REQ = 1 << 20  # one request line: a file for «subir» comes in pieces of ~700 KB (a native message to the browser is at most 1 MB)
TIMEOUT = 2.8  # default: a command the extension does not answer by then fails (Aura's limit is 3 s); a request may ask for more ("timeout", max 45 s) when it waits for the page


def run_dir() -> str:
    d = os.environ.get("AURA_BROWSER_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    return d if d and os.path.isdir(d) else str(rutas.RUN)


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


def _detect_win(hint: str) -> tuple[str, int, list[int]]:
    """Windows: the browser is an ancestor (it starts cmd.exe /c the launcher .bat, which starts the venv's python,
    which may start the base python): one Toolhelp snapshot, read only."""
    import proc_win
    tree = {pid: (ppid, exe) for pid, ppid, exe in proc_win.processes()}
    chain, p = [], os.getppid()
    while p > 4 and p in tree and p not in chain and len(chain) < 6:
        chain.append(p)
        p = tree[p][0]
    for q in chain:
        probe = tree[q][1].lower()
        for key, name in KINDS:
            if key in probe:
                return name, q, chain
    return (re.sub(r"[^a-z0-9]", "", hint.lower()) or "browser"), os.getppid(), chain


def detect(hint: str = "") -> tuple[str, int, list[int]]:
    """-> (browser name, browser pid, [pid and ancestors]) from the process that started this host."""
    if WINDOWS:
        return _detect_win(hint)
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


<<<<<<< nuestro
def serve_client(conn: socket.socket, token: str | None = None) -> None:
=======
def sigue_viva() -> None:
    """The extension did not answer: if it does not answer a plain hello either, this end is of no use (Firefox,
    30 s mute). It leaves: the extension connects again, and meanwhile Aura reads the window without it."""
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
>>>>>>> linux
    try:
        conn.settimeout(5)  # reading the request only
        buf = b""
        while b"\n" not in buf and len(buf) < MAX_REQ:
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
        if not buf.strip():
            return
        req = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        if token is not None and not (isinstance(req, dict) and isinstance(req.get("token"), str)
                                      and hmac.compare_digest(req["token"].encode(), token.encode())):
            conn.sendall(b'{"ok": false, "error": "no autorizado"}\n')  # Windows TCP: no token, nothing happens
            return
        state["last_client"] = time.time()  # Aura is there (she pings every ~3 s)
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


AURA_GONE = 12.0  # s without any request from Aura -> the extension shows "Aura no esta abierta"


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


def listen_tcp(path: str):
    """Windows: 127.0.0.1 on an ephemeral port (exclusive: nobody can bind it over us); port + a random token go
    to `path`, readable only by this user. -> (socket, token)."""
    import proc_win
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    s.bind(("127.0.0.1", 0))
    s.listen(8)
    token = secrets.token_hex(32)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    proc_win.write_private(path, json.dumps({"port": s.getsockname()[1], "token": token,
                                             "pid": os.getpid()}).encode())

    def loop():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            threading.Thread(target=serve_client, args=(c, token), daemon=True).start()

    threading.Thread(target=loop, daemon=True, name="aura-sock").start()
    return s, token


def _still_ours(path: str, token: str) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("token") == token
    except (OSError, ValueError, AttributeError):
        return False


def main() -> None:
    if WINDOWS:
        return main_windows()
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


def main_windows() -> None:
    """main() over the Windows transport (TCP 127.0.0.1 + token file)."""
    path, s, token = None, None, None
    try:
        while True:
            m = read_msg()
            if m is None:
                break
            if m.get("type") == "hello":
                name, pid, chain = detect(str(m.get("browser") or ""))
                state.update(hello=m.get("version"), browser=name, pid=pid, pids=chain)
                if path is None:
                    path = os.path.join(run_dir(), f"aura-browser-{name}-{os.getpid()}.port")
                    s, token = listen_tcp(path)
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
            if path and _still_ours(path, token):  # only if it is still ours
                os.unlink(path)
        except OSError:
            pass
        if s:
            s.close()


if __name__ == "__main__":
    main()
