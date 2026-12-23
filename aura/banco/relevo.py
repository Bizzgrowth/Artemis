"""El relevo WebSocket de las pruebas: la extensión de prueba (browser_build.build(relay=...)) habla con el
browser_host.py REAL por un WebSocket local en vez de por mensajería nativa. Así un navegador desechable tiene a
Artemis conectada sin escribir las claves de registro (Windows) ni los manifiestos nativos del usuario: todo lo que
viene después (host, socket o TCP + token, aura_browser, la extensión, la página) es el camino de producción.

Lo usan el banco (entorno.py) y tests/test_navegador_windows.py. Solo biblioteca estándar.
Diagnóstico: AURA_RELEVO_LOG=<archivo> anota, con su hora, cada conexión (#n), lo que va a la extensión (->), lo que
ella contesta (<-) y cuándo el banco abre y cierra su navegador (#0).
"""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import struct
import subprocess
import sys
import threading
import time

WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WINDOWS = sys.platform == "win32"


def _exact(c, n):
    b = b""
    while len(b) < n:
        x = c.recv(n - len(b))
        if not x:
            raise ConnectionError
        b += x
    return b


class Relay:
    """Cada WebSocket que abre la extensión de prueba = un browser_host.py, con el marco de la mensajería nativa
    (4 bytes de longitud + JSON) por su stdin/stdout."""

    def __init__(self, argv, env):
        self.argv, self.env, self.hosts, self.conns = argv, env, [], 0
        self.vivas: dict[int, tuple] = {}  # conexión -> (socket, host) mientras sigue abierta
        self.log = os.environ.get("AURA_RELEVO_LOG", "")  # diagnóstico: cada conexión y cada mensaje, con su hora
        self.s = socket.socket()
        self.s.bind(("127.0.0.1", 0))
        self.s.listen(4)
        self.url = f"ws://127.0.0.1:{self.s.getsockname()[1]}/"
        threading.Thread(target=self._accept, daemon=True, name="relevo-ws").start()

    def nota(self, n, text) -> None:
        if self.log:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} #{n} {text[:160]}\n")

    def _accept(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    @staticmethod
    def _send(c, text: bytes, lock):
        n = len(text)
        head = bytes([0x81]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n) if n < 65536
                                else bytes([127]) + struct.pack(">Q", n))
        with lock:
            c.sendall(head + text)

    @staticmethod
    def _recv(c):
        buf, op0 = b"", None
        while True:
            b0, b1 = _exact(c, 2)
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", _exact(c, 2))[0]
            elif n == 127:
                n = struct.unpack(">Q", _exact(c, 8))[0]
            mask = _exact(c, 4) if b1 & 0x80 else b"\0\0\0\0"
            data = bytes(x ^ mask[i & 3] for i, x in enumerate(_exact(c, n))) if n < 4096 else \
                (int.from_bytes(_exact(c, n), "big") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big")
            if op >= 8:
                return op, data
            op0 = op or op0
            buf += data
            if fin:
                return op0, buf

    def _serve(self, c):
        try:
            req = b""
            while b"\r\n\r\n" not in req:
                x = c.recv(4096)
                if not x:
                    return
                req += x
            key = next((ln.split(b":", 1)[1].strip() for ln in req.split(b"\r\n")
                        if ln.lower().startswith(b"sec-websocket-key:")), b"")
            acc = base64.b64encode(hashlib.sha1(key + WS_GUID).digest()).decode()
            c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
        except OSError:
            c.close()
            return
        self.conns += 1
        n = self.conns
        self.nota(n, "abierta")
        kw = {"creationflags": 0x08000000} if WINDOWS else {"start_new_session": True}  # sin consola
        h = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             env=self.env, **kw)
        self.hosts.append(h)
        self.vivas[n] = (c, h)
        lock = threading.Lock()

        def out():
            try:
                while True:
                    raw = h.stdout.read(4)
                    if len(raw) < 4:
                        break
                    msg = h.stdout.read(struct.unpack("<I", raw)[0])
                    self.nota(n, "-> " + msg.decode("utf-8", "replace"))
                    self._send(c, msg, lock)
            except (OSError, ValueError):
                pass
            try:
                c.close()
            except OSError:
                pass
        threading.Thread(target=out, daemon=True).start()
        try:
            while True:
                op, data = self._recv(c)
                if op == 8:
                    break
                if op == 9:
                    with lock:
                        c.sendall(bytes([0x8A, len(data)]) + data)
                elif op == 1:
                    self.nota(n, "<- " + data.decode("utf-8", "replace"))
                    h.stdin.write(struct.pack("<I", len(data)) + data)
                    h.stdin.flush()
        except (OSError, ConnectionError, ValueError) as exc:
            self.nota(n, f"cortada: {type(exc).__name__}")
        finally:
            self.nota(n, "cerrada")
            self.vivas.pop(n, None)
            try:
                h.stdin.close()
            except OSError:
                pass

    def cortar(self) -> None:
        """Corta ya cada conexión abierta y espera a que su host se vaya (borra su socket o .port): al cerrar el
        navegador de prueba. Matarlo no basta: con el PC cargado sus procesos tardan hasta ~50 s en soltar el
        WebSocket, y mientras tanto su host seguía «conectado» y la tarea siguiente le hablaba a un navegador muerto."""
        for n, (c, h) in list(self.vivas.items()):
            self.nota(n, "cortada por el banco")
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                c.close()
            except OSError:
                pass
            try:
                h.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                h.wait(5)
            except subprocess.TimeoutExpired:
                h.kill()

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass
        for h in self.hosts:
            try:
                h.stdin.close()
            except OSError:
                pass
            try:
                h.wait(5)
            except subprocess.TimeoutExpired:
                h.kill()
