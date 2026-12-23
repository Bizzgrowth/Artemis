"""AI agents in a terminal he sees (Claude Code, Grok, Codex… any of them), without her keyboard and without guessing.

`agente_terminal` opens the terminal running THIS file, which runs the agent inside a pseudo-terminal and passes
everything through untouched. In between it knows what is on the screen and can type into that agent alone, whatever
window is in front: a question asked at the start (trust this folder? accept this mode?) is found by its shape and
answered, a message is known to have arrived, and «dile también…» goes to the same session later.

    en la terminal:  python3 terminal_ia.py --run <id> <agente> -- <orden>
    Artemis:            abiertas(), arranque(id, msg), responder(id, opcion), decir(id, texto), ver()

One Unix socket per terminal, in a folder only the user can enter; nothing of the screen is written to disk. Works
where Python has `pty` (Linux, macOS). On Windows the pseudo-terminal is a ConPTY (pty_win.py) and the socket a local
TCP port that only answers whoever shows the key written beside it (tN.json, in that same private folder).
"""

from __future__ import annotations

import codecs
import hmac
import json
import os
import re
import secrets
import select
import signal
import socket
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

try:
    import fcntl
    import pty
    import struct
    import termios
    import tty
    DISPONIBLE = hasattr(socket, "AF_UNIX")
except ImportError:  # Windows: ConPTY
    try:
        import pty_win
        DISPONIBLE = pty_win.DISPONIBLE
    except (ImportError, OSError):
        DISPONIBLE = False
WINDOWS = sys.platform == "win32"


def base() -> Path:
    d = os.environ.get("AURA_TERMINALES_DIR")
    if d:
        return Path(d)
    run = os.environ.get("XDG_RUNTIME_DIR")
    return Path(run) / "aura-terminales" if run and os.path.isdir(run) else \
        Path(tempfile.gettempdir()) / f"aura-terminales-{os.getuid() if hasattr(os, 'getuid') else 'yo'}"


def _carpeta() -> Path:
    b = base()
    if WINDOWS:  # the user's own temp folder; made owner-only when it is new
        if not b.is_dir():
            b.mkdir(parents=True, exist_ok=True)
            import proc_win
            proc_win.protect(b)
        return b
    b.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = b.stat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise RuntimeError(f"la carpeta {b} no es solo mía")
    return b


# ------------------------------------------------------------------ what is on the screen

class Pantalla:
    """The text a terminal would show for these bytes: enough of a terminal for full-screen programs."""
    RX = re.compile(r"\x1b(?:\[([?>=<!]?)([0-9;:]*)[ -/]*([@-~])|\]([^\x07\x1b]*)(?:\x07|\x1b\\)|[P_^X][^\x1b]*\x1b\\|"
                    r"[()*+#%][0-9A-Za-z@]|([^\[\]P_^X()*+#%]))")

    def __init__(self, filas: int = 24, cols: int = 80):
        self.dec = codecs.getincrementaldecoder("utf-8")("replace")
        self.resto, self.y, self.x, self.guardado, self.inv = "", 0, 0, (0, 0), False
        self.pegado = self.flechas_app = False
        self.f, self.c = filas, cols
        self.arriba, self.abajo = 0, filas - 1
        self.g = [self._vacia() for _ in range(filas)]
        self.ido: list = []  # the last rows that went out by the top (a menu taller than the window starts there)

    def _vacia(self) -> list:
        return [(" ", False)] * self.c

    def talla(self, filas: int, cols: int) -> None:
        self.g = [(r + [(" ", False)] * cols)[:cols] for r in self.g]
        while len(self.g) > filas:
            self.g.pop(0 if self.y >= filas else -1)
            self.y = min(self.y, filas - 1)
        self.f, self.c = filas, cols
        self.g += [self._vacia() for _ in range(filas - len(self.g))]
        self.arriba, self.abajo, self.x = 0, filas - 1, min(self.x, cols - 1)

    def _baja(self) -> None:
        if self.y == self.abajo:
            fila = self.g.pop(self.arriba)
            if self.arriba == 0:
                self.ido = [*self.ido[-19:], fila]
            self.g.insert(self.abajo, self._vacia())
        else:
            self.y = min(self.y + 1, self.f - 1)

    def come(self, data: bytes) -> None:
        s = self.resto + self.dec.decode(data)
        self.resto, i = "", 0
        while i < len(s):
            ch = s[i]
            if ch == "\x1b":
                m = self.RX.match(s, i)
                if not m:
                    if len(s) - i < 4096:
                        self.resto = s[i:]
                        return
                    i += 1
                    continue
                i = m.end()
                if m.group(3):
                    self._csi(m.group(1), m.group(2), m.group(3))
                elif m.group(5) == "7":
                    self.guardado = (self.y, self.x)
                elif m.group(5) == "8":
                    self.y, self.x = self.guardado
                elif m.group(5) == "M":
                    if self.y == self.arriba:
                        self.g.pop(self.abajo)
                        self.g.insert(self.arriba, self._vacia())
                    else:
                        self.y = max(0, self.y - 1)
                elif m.group(5) in ("D", "E"):
                    self._baja()
                    self.x = 0 if m.group(5) == "E" else self.x
                elif m.group(5) == "c":
                    self.__init__(self.f, self.c)
                continue
            i += 1
            if ch == "\n":
                self._baja()
            elif ch == "\r":
                self.x = 0
            elif ch == "\b":
                self.x = max(0, self.x - 1)
            elif ch == "\t":
                self.x = min(self.c - 1, (self.x // 8 + 1) * 8)
            elif ch >= " " and ch != "\x7f":
                if unicodedata.combining(ch) or ch in "\u200d\ufe0f\ufe0e":
                    continue
                w = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
                if self.x + w > self.c:
                    self.x = 0
                    self._baja()
                self.g[self.y][self.x] = (ch, self.inv)
                if w == 2 and self.x + 1 < self.c:
                    self.g[self.y][self.x + 1] = ("", self.inv)
                self.x += w

    def _csi(self, priv: str, args: str, fin: str) -> None:
        n = [int(p) if p.isdigit() else 0 for p in args.split(";")]
        a = max(1, n[0])
        x = min(self.x, self.c - 1)
        if fin in "hl" and priv == "?":
            for k in n:
                if k == 2004:
                    self.pegado = fin == "h"
                elif k == 1:
                    self.flechas_app = fin == "h"
                elif k in (47, 1047, 1049):
                    self.g, self.y, self.x, self.ido = [self._vacia() for _ in range(self.f)], 0, 0, []
        elif priv:
            return
        elif fin == "A":
            self.y = max(0, self.y - a)
        elif fin in "Be":
            self.y = min(self.f - 1, self.y + a)
        elif fin in "Ca":
            self.x = min(self.c - 1, x + a)
        elif fin == "D":
            self.x = max(0, x - a)
        elif fin == "E":
            self.y, self.x = min(self.f - 1, self.y + a), 0
        elif fin == "F":
            self.y, self.x = max(0, self.y - a), 0
        elif fin in "G`":
            self.x = min(self.c, a) - 1
        elif fin == "d":
            self.y = min(self.f, a) - 1
        elif fin in "Hf":
            self.y, self.x = min(self.f, a) - 1, min(self.c, max(1, n[1] if len(n) > 1 else 1)) - 1
        elif fin == "J":
            if n[0] == 0:
                self.g[self.y][x:] = self._vacia()[x:]
                for k in range(self.y + 1, self.f):
                    self.g[k] = self._vacia()
            elif n[0] == 1:
                for k in range(self.y):
                    self.g[k] = self._vacia()
                self.g[self.y][:x + 1] = self._vacia()[:x + 1]
            else:  # 2: the window; 3: what went out of it
                self.ido = []
                if n[0] == 2:
                    self.g = [self._vacia() for _ in range(self.f)]
        elif fin == "K":
            if n[0] == 0:
                self.g[self.y][x:] = self._vacia()[x:]
            elif n[0] == 1:
                self.g[self.y][:x + 1] = self._vacia()[:x + 1]
            else:
                self.g[self.y] = self._vacia()
        elif fin == "X":
            self.g[self.y][x:x + a] = self._vacia()[x:x + a]
        elif fin == "P":
            self.g[self.y] = (self.g[self.y][:x] + self.g[self.y][x + a:] + self._vacia())[:self.c]
        elif fin == "@":
            self.g[self.y] = (self.g[self.y][:x] + self._vacia()[:a] + self.g[self.y][x:])[:self.c]
        elif fin in "LMST":
            y = self.y if fin in "LM" else self.arriba
            for _ in range(min(a, self.f)):
                if fin in "LT":
                    self.g.pop(self.abajo)
                    self.g.insert(y, self._vacia())
                else:
                    self.g.pop(y)
                    self.g.insert(self.abajo, self._vacia())
        elif fin == "r":
            self.arriba = min(self.f, a) - 1
            self.abajo = (min(self.f, n[1]) if len(n) > 1 and n[1] else self.f) - 1
            if self.arriba >= self.abajo:
                self.arriba, self.abajo = 0, self.f - 1
            self.y = self.x = 0
        elif fin == "s":
            self.guardado = (self.y, self.x)
        elif fin == "u":
            self.y, self.x = self.guardado
        elif fin == "m":
            for k in n:
                self.inv = True if k == 7 else False if k in (0, 27) else self.inv

    def lineas(self) -> list[str]:
        return ["".join(c for c, _ in r).rstrip() for r in [*self.ido, *self.g]]

    def marcadas(self) -> list[int]:
        """Rows whose text is shown in reverse video (another way menus have of saying «this one»)."""
        out = []
        for i, r in enumerate([*self.ido, *self.g]):
            letras = [inv for c, inv in r if c.strip()]
            if len(letras) >= 2 and sum(letras) > 0.6 * len(letras):
                out.append(i)
        return out


PUNTERO = re.compile(r"^([\s│┃|]*)([❯›»>▶►▸➤➜→●◉⏵*])(\s+)(?=\S)")
RX_LINEA = re.compile(r"^[\s─━═▔▁╭╮╰╯│┃|┌┐└┘├┤+=_-]*$")


def menu(filas: list[str], marcadas=(), ignora: str = "") -> dict | None:
    """The question a program is waiting on, by its shape: options one under the other in the same column, one of them
    pointed at (a glyph in front, or reverse video). -> {"pregunta", "opciones", "actual", "filas"} or None.
    ignora: text that is ours (a message with a list in it looks like a menu once it is on the screen)."""
    nuestra = " ".join(ignora.split())
    for y in range(len(filas) - 1, -1, -1):
        m = PUNTERO.match(filas[y])
        if m:
            col = m.end()
        elif y in marcadas:
            col = len(filas[y]) - len(filas[y].lstrip())
        else:
            continue
        texto = filas[y][col:].strip(" │┃|")
        if not texto or (nuestra and texto[:60] in nuestra):
            continue

        def opcion(k: int) -> str | None:
            f = filas[k]
            if len(f) <= col or f[:col].strip(" │┃|") or f[col] == " " or RX_LINEA.match(f):
                return None
            return f[col:].strip(" │┃|")
        ops = {y: texto}
        for paso in (-1, 1):
            k, huecos = y + paso, 0
            while 0 <= k < len(filas) and huecos < 2:
                o = opcion(k)
                if o:
                    ops[k], huecos = o, 0
                elif not filas[k].strip(" │┃|") or len(filas[k]) > col and not filas[k][:col + 1].strip(" │┃|"):
                    huecos += 1  # a blank row, or an option's description further in
                else:
                    break
                k += paso
        orden = sorted(ops)
        num = [k for k in orden if re.match(r"\(?\d{1,2}[.):]\s", ops[k])]
        if y in num and len(num) > 1:
            orden = num  # numbered: whatever else shares the column (a title, a hint) is not an option
        else:  # not numbered: only what is together with the pointed one
            i = j = orden.index(y)
            while i and orden[i] - orden[i - 1] == 1:
                i -= 1
            while j + 1 < len(orden) and orden[j + 1] - orden[j] == 1:
                j += 1
            orden = orden[i:j + 1]
        if len(orden) < 2:
            continue
        antes = [f.strip(" │┃|") for f in filas[max(0, orden[0] - 14):orden[0]] if not RX_LINEA.match(f)]
        return {"pregunta": " ".join(" ".join(antes).split())[-420:], "actual": orden.index(y), "filas": orden,
                "opciones": [re.sub(r"^\(?\d{1,2}[.):]\s+", "", ops[k]) for k in orden]}
    return None


# ------------------------------------------------------------------ inside the terminal

def _talla(fd: int) -> tuple[int, int]:
    try:
        f, c = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))[:2]
        return (f or 24), (c or 80)
    except OSError:
        return 24, 80


def correr(tid: str, agente: str, orden: str) -> int:
    """Run the agent in a pseudo-terminal: his keys go in, its output comes out, and Artemis may look and type."""
    if WINDOWS:
        return _correr_win(tid, agente, orden)
    filas, cols = _talla(0)
    pant, t0 = Pantalla(filas, cols), time.time()
    est = {"id": tid, "agente": agente, "cwd": os.getcwd(), "orden": orden, "desde": t0, "uso": t0, "cambios": 0,
           "salida": 0.0, "suya": 0.0, "borrador": 0, "fin": None}
    pid, amo = pty.fork()
    if pid == 0:
        os.execvp("bash", ["bash", "-c", orden])
    est["pid"] = pid
    fcntl.ioctl(amo, termios.TIOCSWINSZ, struct.pack("HHHH", filas, cols, 0, 0))
    ruta = _carpeta() / f"{tid}.sock"
    ruta.unlink(missing_ok=True)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(ruta))
    os.chmod(ruta, 0o600)
    srv.listen(8)
    wlock = threading.Lock()

    def escribe(b: bytes) -> None:
        with wlock:
            while b:
                b = b[os.write(amo, b[:1024]):]

    def atiende(con: socket.socket) -> None:
        with con:
            con.settimeout(5)
            try:
                p = json.loads(con.makefile("rb").readline() or b"{}")
                if p.get("teclas"):
                    escribe(p["teclas"].encode())
                    est["uso"] = time.time()
                r = {**est, "filas": pant.lineas(), "marcadas": pant.marcadas(), "pegado": pant.pegado,
                     "flechas_app": pant.flechas_app}
                con.sendall((json.dumps(r, ensure_ascii=False) + "\n").encode())
            except (OSError, ValueError):
                pass

    def oye() -> None:
        while True:
            try:
                con, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=atiende, args=(con,), daemon=True).start()
    threading.Thread(target=oye, daemon=True).start()

    def cambia(*_a) -> None:
        f, c = _talla(0)
        fcntl.ioctl(amo, termios.TIOCSWINSZ, struct.pack("HHHH", f, c, 0, 0))
        try:
            pant.talla(f, c)
        except Exception:  # noqa: BLE001
            pass
    signal.signal(signal.SIGWINCH, cambia)
    try:
        viejo = termios.tcgetattr(0)
        tty.setraw(0)
    except termios.error:
        viejo = None
    entra = [0, amo]
    try:
        while True:
            listos = select.select(entra, [], [], 1.0)[0]
            if not listos and hasattr(os, "waitid") and os.waitid(os.P_PID, pid, os.WSTOPPED | os.WNOHANG):
                os.killpg(pid, signal.SIGCONT)  # Ctrl+Z: there is no shell here to bring it back with fg
            for fd in listos:
                try:
                    d = os.read(fd, 65536)
                except OSError:
                    d = b""
                if fd == amo:
                    if not d:
                        raise EOFError
                    vista = d
                    while vista:
                        vista = vista[os.write(1, vista):]
                    try:
                        antes = pant.lineas()
                        pant.come(d)
                        est["cambios"] += pant.lineas() != antes
                        est["salida"] = time.time()
                    except Exception:  # noqa: BLE001  (what he sees never depends on this)
                        pass
                elif d:
                    escribe(d)
                    if not d.startswith(b"\x1b"):  # what he has written and not sent
                        est["borrador"] = 0 if d[-1:] in b"\r\n\x03\x15" else est["borrador"] + len(d)
                        est["suya"] = est["uso"] = time.time()
                else:
                    entra.remove(0)
    except EOFError:
        pass
    finally:
        if viejo:
            termios.tcsetattr(0, termios.TCSADRAIN, viejo)
        srv.close()
        ruta.unlink(missing_ok=True)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


RX_WIN32_TECLA = re.compile(r"\x1b\[(\d*);(\d*);(\d*);(\d*);(\d*);(\d*)_")
RX_ESC = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|O.|.)?")


def _escritas(d: bytes) -> str:
    """The characters in a chunk of his keys: Windows Terminal may send each key as a win32-input sequence
    (ESC [ Vk;Sc;Uc;Kd;Cs;Rc _, asked for by the pseudo console); arrows, focus and other sequences are not text."""
    s = d.decode("utf-8", "replace")
    s = RX_WIN32_TECLA.sub(lambda m: chr(int(m.group(3))) if m.group(4) == "1" and (m.group(3) or "0") != "0" else "", s)
    return RX_ESC.sub("", s)


def _marca(tid: str) -> Path:
    """The file that says a terminal is open: its socket (Linux) or its port and key (Windows)."""
    return base() / f"{tid}.{'json' if WINDOWS else 'sock'}"


def _correr_win(tid: str, agente: str, orden: str) -> int:
    """correr() on Windows: the agent in a ConPTY inside this console window, Artemis on a local port with a key."""
    con = pty_win.Consola()
    filas, cols = con.talla()
    pant, t0 = Pantalla(filas, cols), time.time()
    est = {"id": tid, "agente": agente, "cwd": os.getcwd(), "orden": orden, "desde": t0, "uso": t0, "cambios": 0,
           "salida": 0.0, "suya": 0.0, "borrador": 0, "fin": None, "runner": os.getpid()}
    try:
        p = pty_win.Pty(orden, os.getcwd(), filas, cols)
    except OSError as exc:
        con.restaura()
        print(f"No pude abrir {agente}: {exc}", flush=True)
        return 1
    est["pid"] = p.pid
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    clave = secrets.token_hex(24)
    ruta = _carpeta() / f"{tid}.json"
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps({"puerto": srv.getsockname()[1], "clave": clave, "pid": os.getpid()}), encoding="utf-8")
    os.replace(tmp, ruta)
    wlock = threading.Lock()

    def escribe(b: bytes) -> None:
        with wlock:
            p.write(b)

    def atiende(c: socket.socket) -> None:
        with c:
            c.settimeout(5)
            try:
                q = json.loads(c.makefile("rb").readline() or b"{}")
                if not hmac.compare_digest(str(q.get("clave") or ""), clave):
                    return
                if q.get("teclas"):
                    escribe(q["teclas"].encode())
                    est["uso"] = time.time()
                r = {**est, "filas": pant.lineas(), "marcadas": pant.marcadas(), "pegado": pant.pegado,
                     "flechas_app": pant.flechas_app}
                c.sendall((json.dumps(r, ensure_ascii=False) + "\n").encode())
            except (OSError, ValueError):
                pass

    def oye() -> None:
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=atiende, args=(c,), daemon=True).start()

    def sale() -> None:  # what the agent shows: to his window untouched, and to the screen Artemis reads
        for d in iter(p.read, b""):
            con.escribe(d)
            try:
                antes = pant.lineas()
                pant.come(d)
                est["cambios"] += pant.lineas() != antes
                est["salida"] = time.time()
            except Exception:  # noqa: BLE001  (what he sees never depends on this)
                pass

    def entra() -> None:  # his keys
        for d in iter(con.lee, b""):
            try:
                escribe(d)
            except OSError:
                return
            s = _escritas(d)
            if s:  # what he has written and not sent
                est["borrador"] = 0 if s[-1] in "\r\n\x03\x15" else est["borrador"] + len(s)
                est["suya"] = est["uso"] = time.time()
    threading.Thread(target=oye, daemon=True).start()
    hilo = threading.Thread(target=sale, daemon=True)
    hilo.start()
    threading.Thread(target=entra, daemon=True).start()
    try:
        while (code := p.wait(0.3)) is None:
            t = con.talla()
            if t != (pant.f, pant.c):
                p.resize(*t)
                try:
                    pant.talla(*t)
                except Exception:  # noqa: BLE001
                    pass
    finally:
        srv.close()
        ruta.unlink(missing_ok=True)
        p.close()
        hilo.join(3)
        con.restaura()
    if con.es_in and con.es_out:  # like Linux («; exec bash»): the window stays, with a shell in that folder
        import subprocess
        subprocess.call([os.environ.get("ComSpec") or "cmd.exe"])
    return code


def lanzador(tid: str, agente: str, argv: list[str]) -> list[str]:
    """Windows: what the terminal window runs for agente_terminal. The agent's own command line goes in a file next
    to the terminal's mark (no quoting through wt.exe or cmd.exe can spoil the message); the window runs this file."""
    import proc_win
    proc_win.write_private(_carpeta() / f"{tid}.orden", pty_win.linea(argv).encode("utf-8"))
    py = Path(sys.executable)
    if py.name.lower() == "pythonw.exe" and (py.parent / "python.exe").exists():
        py = py.parent / "python.exe"  # the window needs a console program
    return [str(py), str(Path(__file__).resolve()), "--run", tid, agente, "--dir", str(base()), "--"]


def _orden_guardada(tid: str) -> str:
    f = base() / f"{tid}.orden"
    try:
        return f.read_text(encoding="utf-8")
    finally:
        f.unlink(missing_ok=True)


def _pids(e: dict) -> list[int]:
    """The agent's process and, on Windows, those it started (a .cmd shim runs node; Claude Code may run under it)."""
    if WINDOWS:
        try:
            return pty_win.descendientes(int(e["pid"]))
        except Exception:  # noqa: BLE001
            pass
    return [int(e["pid"])]


# ------------------------------------------------------------------ Artemis's side

_dichos: dict[str, str] = {}  # terminal -> the message it was opened with


def R(text: str, ok: bool = True, **kw) -> dict:
    return {"text": text, "ok": ok, **kw}


def _pide(tid: str, teclas: str = "") -> dict | None:
    """Look at a terminal (and type into it). None = it is not there any more."""
    if not DISPONIBLE or not re.fullmatch(r"t\d+", tid or ""):
        return None
    if WINDOWS:
        try:
            d = json.loads(_marca(tid).read_text(encoding="utf-8"))
            with socket.create_connection(("127.0.0.1", int(d["puerto"])), timeout=3) as s:
                s.settimeout(3)
                s.sendall((json.dumps({"clave": d["clave"], "teclas": teclas}) + "\n").encode())
                return json.loads(s.makefile("rb").readline() or b"null")
        except (OSError, ValueError, KeyError, TypeError):
            return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(3)
            s.connect(str(base() / f"{tid}.sock"))
            s.sendall((json.dumps({"teclas": teclas}) + "\n").encode())
            return json.loads(s.makefile("rb").readline() or b"null")
    except (OSError, ValueError):
        return None


def abiertas() -> list[dict]:
    """The agent terminals she opened that are still running, the last used at the end."""
    out = []
    for f in base().glob(_marca("t*").name) if DISPONIBLE and base().is_dir() else []:
        e = _pide(f.stem)
        if e:
            out.append(e)
        elif time.time() - f.stat().st_mtime > 60:
            f.unlink(missing_ok=True)
    return sorted(out, key=lambda e: e["uso"])


def nueva_id() -> str:
    b = _carpeta()
    n = 1
    while _marca(f"t{n}").exists() or f"t{n}" in _dichos:
        n += 1
    _dichos[f"t{n}"] = ""
    return f"t{n}"


def _facts(e: dict) -> dict | None:
    """What the agent itself records about its session, if it does (Claude Code: working, idle or waiting)."""
    import sesiones_claude
    for p in _pids(e):
        h = sesiones_claude.de_pid(p)
        if h:
            return h
    return None


def _resto(e: dict, n: int = 6) -> str:
    fs = [" ".join(f.split()) for f in e["filas"] if f.strip() and not RX_LINEA.match(f)]
    return " / ".join(fs[-n:])[:420]


def _pregunta(tid: str, e: dict, m: dict) -> dict:
    return R(f"{e['agente']} ({tid}) aún no empezó: pregunta «{m['pregunta'][-300:]}». Opciones: "
             + "; ".join(f"{i}) {o}" for i, o in enumerate(m["opciones"], 1))
             + f". Él ya pidió abrirlo ahí: contesta tú ahora la que deja seguir, agente_terminal(modo=responder, id={tid}, "
             "mensaje=<número>). Solo si es entrar con una cuenta o pagar lo decide él: díselo y no contestes.", id=tid, opciones=m["opciones"])


def arranque(tid: str, msg: str = "", tope: float = 25.0, desde: float = 0.0, visto: dict | None = None) -> dict:
    """Follow an agent until it is really at work on the message (or ready, without one), it asks something, or it
    ends. Says which; never «done» without having seen it."""
    msg = msg or _dichos.get(tid, "")
    _dichos[tid] = msg
    fin, igual, antes, mov, m0 = time.time() + tope, 0, None, [], None
    clave = " ".join(msg.split())[:30]
    while time.time() < fin:
        time.sleep(0.25)
        e = _pide(tid)
        if e is None:
            if visto is None and time.time() < fin - tope + 8:
                continue
            _dichos.pop(tid, None)
            return R("La terminal se abrió pero el agente no llegó a arrancar." if visto is None else
                     f"{visto['agente']} se cerró sin ponerse a trabajar. Lo último que mostró: {_resto(visto)}", False)
        visto = e
        m = menu(e["filas"], e["marcadas"], msg)
        h = _facts(e)
        if m and not (h and h.get("status") == "busy"):
            if m == m0:
                return _pregunta(tid, e, m)
            m0 = m
            continue
        m0 = None
        lleno = any(f.strip() for f in e["filas"])
        igual = igual + 1 if e["filas"] == antes and lleno else 0
        if e["filas"] != antes:
            mov.append(time.time())
        antes = e["filas"]
        quien = f"{e['agente']} ({tid}) en {e['cwd']}"
        if h:
            if msg and h.get("status") == "busy" and float(h.get("promptedAt") or h.get("statusUpdatedAt") or 0) / 1000 >= desde - 1:
                return R(f"{quien}: le llegó el mensaje y ya está trabajando. Para seguir con él: modo=decir, id={tid}.", id=tid)
            if not msg and h.get("status") == "idle":
                return R(f"{quien}: listo, esperando que le digan algo.", id=tid)
        elif msg and clave in " ".join(" ".join(e["filas"]).split()):  # it shows the message and goes on writing after it
            mov = [t for t in mov if time.time() - t < 4]
            if len(mov) >= 4 and mov[-1] - mov[0] > 1.2:
                return R(f"{quien}: tiene el mensaje y está trabajando. Para seguir con él: modo=decir, id={tid}.", id=tid)
        elif not msg and igual >= 6:
            return R(f"{quien}: abierto y quieto, listo para escribirle. Muestra: {_resto(e, 3)}", id=tid)
    e = visto or {"agente": "el agente", "filas": []}
    return R(f"Abrí {e['agente']} ({tid}), pero no pude comprobar que {'esté trabajando en el mensaje' if msg else 'esté listo'}. "
             f"En pantalla: {_resto(e)}", False, id=tid)


def responder(tid: str, cual: str) -> dict:
    """Answer the question it is waiting on: move to the option looking at where the pointer is, then Enter."""
    e = _pide(tid)
    if e is None:
        return R(f"La terminal {tid} ya no está abierta.", False)
    msg = _dichos.get(tid, "")
    m = menu(e["filas"], e["marcadas"], msg)
    cual = str(cual or "").strip()
    if not cual:
        return R("Falta qué contestar (mensaje = número de la opción).", False)
    t0 = time.time()
    if m is None:  # a plain question («[y/N]»): the answer is written
        _pide(tid, cual)
        time.sleep(0.15)
        _pide(tid, "\r")
        return arranque(tid, desde=t0, visto=e)
    n = re.match(r"\(?(\d{1,2})\b", cual)
    ops = [" ".join(o.casefold().split()) for o in m["opciones"]]
    dest = int(n.group(1)) - 1 if n else next((i for i, o in enumerate(ops) if cual.casefold() in o or o in cual.casefold()), -1)
    if not 0 <= dest < len(ops):
        return R(f"No hay opción «{cual}»: " + "; ".join(f"{i}) {o}" for i, o in enumerate(m["opciones"], 1)), False)

    def ahora() -> tuple[dict | None, dict | None]:
        x = _pide(tid)
        return x, menu(x["filas"], x["marcadas"], msg) if x else None

    def espera(cond, s: float = 1.2):
        fin = time.time() + s
        while True:
            x, mm = ahora()
            if cond(mm) or time.time() > fin:
                return x, mm
            time.sleep(0.05)
    for _ in range(2 * len(ops)):
        if m["actual"] == dest:
            break
        era = m["actual"]
        _pide(tid, ("\x1bO" if e["flechas_app"] else "\x1b[") + ("B" if dest > era else "A"))
        _x, mm = espera(lambda z: z is None or z["actual"] != era)
        if mm is None or mm["actual"] == era:
            break
        m = mm
    if m["actual"] != dest:  # the arrows do not move it: menus of this kind also take the number
        _pide(tid, str(dest + 1))
        _x, mm = espera(lambda z: z is None or z["actual"] == dest)
        if mm is not None and mm["actual"] != dest:
            return R(f"No conseguí mover la selección a «{m['opciones'][dest]}»; no confirmé nada.", False)
        m = mm
    if m is not None:
        q = m["opciones"]
        _pide(tid, "\r")
        _x, mm = espera(lambda z: z is None or z["opciones"] != q, 4)
        if mm is not None and mm["opciones"] == q:
            return R(f"Elegí «{q[dest]}» y pulsé Enter, pero la pregunta sigue en pantalla.", False)
    return arranque(tid, desde=t0, visto=e)


def decir(tid: str, texto: str) -> dict:
    """Say something to the agent of an open terminal, in its session, and check that it took it."""
    texto = str(texto or "").strip()
    e = _pide(tid)
    if not texto:
        return R("Falta qué decirle.", False)
    if e is None:
        return R(f"La terminal {tid} ya no está abierta. Para retomar su conversación: agente_terminal(modo=continuar, carpeta=…).", False)
    m = menu(e["filas"], e["marcadas"], _dichos.get(tid, ""))
    if m:
        return _pregunta(tid, e, m)
    if e["borrador"]:
        return R(f"No escribí: él tiene algo a medio escribir en esa terminal ({tid}).", False)
    t0, ocupado = time.time(), (_facts(e) or {}).get("status") == "busy"
    _pide(tid, f"\x1b[200~{texto}\x1b[201~" if e["pegado"] else " ".join(texto.split()))
    for _ in range(20):
        time.sleep(0.1)
        x = _pide(tid)
        if x is None or x["filas"] != e["filas"]:
            break
    else:
        return R(f"{e['agente']} ({tid}) no muestra lo que le escribí; no lo envié.", False)
    time.sleep(0.15)
    _pide(tid, "\r")
    _dichos[tid] = texto
    if ocupado:  # it was working: it reads it when it can
        return R(f"Se lo escribí a {e['agente']} en la misma sesión ({tid}); está trabajando y lo lee a continuación.", id=tid)
    r = arranque(tid, texto, 12, t0, e)
    return {**r, "text": r["text"] + " Es la misma sesión: conserva lo hablado."} if r["ok"] else r


def misma_carpeta(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _en_su_ventana(h: dict, n: int) -> str:
    """Windows: what his own terminal of that Claude Code session shows (the window whose title is the session's
    name), read through UI Automation inside Artemis; nothing is typed or focused. "" when not found or elsewhere."""
    dw, st = sys.modules.get("desktop_windows"), sys.modules.get("system_tools_windows")
    if not WINDOWS or dw is None or st is None or not h.get("name"):
        return ""
    import sesiones_claude
    try:
        w = next((w for w in st.windows() if st.is_terminal(w) and
                  sesiones_claude._clave(w.get_name() or "") == sesiones_claude._clave(h["name"])), None)
        txt = dw.texto_terminal(w.get_xid()) if w is not None else ""
    except Exception:  # noqa: BLE001
        return ""
    fs = [" ".join(f.split()) for f in txt.splitlines() if f.strip() and not RX_LINEA.match(f)]
    return f" En su ventana: {' / '.join(fs[-n:])[:600]}" if fs else ""


def ver(tid: str = "", carpeta: str = "") -> dict:
    """Every AI open in a terminal, hers or his: folder, working or not, the last thing he wrote and what it said."""
    import sesiones_claude
    lista = abiertas()
    mias = {p: e for e in lista for p in _pids(e)}
    out, vistos = [], set()
    dentro = lambda c: not carpeta or misma_carpeta(c, carpeta)  # noqa: E731
    estado = {"busy": "trabajando", "idle": "esperando que le digan algo", "waiting": "esperando una respuesta"}
    for h in sesiones_claude.vivas():
        e = mias.get(h["pid"])
        vistos.add(h["pid"])
        if not dentro(h["cwd"]) or (tid and (not e or e["id"] != tid)):
            continue
        u = sesiones_claude.ultimo(h["sessionId"])
        n = 900 if tid or carpeta else 220
        out.append(f"{e['id'] if e else 'suya'}: Claude Code «{(h.get('name') or '')[:50]}» en {h['cwd']}, "
                   f"{estado.get(h.get('status'), h.get('status') or 'abierto')}. Lo último que se le escribió: «{u['pidio'][:n]}». "
                   f"Lo último que dijo: «{u['dijo'][:n]}»" + ("" if e else _en_su_ventana(h, 12 if tid or carpeta else 3)))
    for e in lista:
        if not vistos.intersection(_pids(e)) and dentro(e["cwd"]) and (not tid or e["id"] == tid):
            out.append(f"{e['id']}: {e['agente']} en {e['cwd']}. En pantalla: {_resto(e, 12 if tid else 4)}")
    return R("\n".join(out) if out else "No hay ninguna IA abierta en una terminal" + (" con esos datos." if tid or carpeta else "."))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--run"] and "--" in a:
        cab, resto = a[:a.index("--")], a[a.index("--") + 1:]
        if "--dir" in cab:  # Windows: the folder comes as an argument (a new tab does not take Artemis's environment)
            os.environ["AURA_TERMINALES_DIR"] = cab[cab.index("--dir") + 1]
        sys.exit(correr(cab[1], cab[2], resto[0] if resto else _orden_guardada(cab[1])))
    print(__doc__)
    sys.exit(2)
