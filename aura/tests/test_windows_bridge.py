"""The browser bridge on Windows, without any browser: a fake browser speaks native messaging (4-byte length + JSON)
with browser_host.py over its stdin/stdout, and aura_browser talks to the host over the Windows transport (TCP on
127.0.0.1 + a token in a file only this user can read). Then registration: manifests, launcher and HKCU keys under a
throwaway test key (HKCU\\Software\\AuraTest\\<random>), written and removed.

    .venv\\Scripts\\python.exe aura\\tests\\test_windows_bridge.py
On Linux it skips (the Linux bridge is aura/tests/test_browser_bridge.py, with real browsers on Xvfb).
Never starts a browser, never opens a window, never touches the real browser keys or profiles.
"""
import atexit
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
AURA = HERE.parent
ROOT = AURA.parent
sys.path.insert(0, str(AURA))
TMP = Path(tempfile.mkdtemp(prefix="aura-winbridge-"))
atexit.register(shutil.rmtree, TMP, True)  # registered first: runs after store.py closes the DB
os.environ["AURA_BROWSER_DIR"] = str(TMP / "run")
os.environ.setdefault("AURA_DB", str(TMP / "aura.db"))
(TMP / "run").mkdir()
FAILS: list[str] = []
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(name: str, ok, detail="") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def wait_for(fn, timeout=10.0, step=0.05):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


class FakeBrowser:
    """Starts browser_host.py the way a browser does (pipes, no window) and answers its commands."""

    def __init__(self, name: str = "pruebanav"):
        py = ROOT / ".venv" / "Scripts" / "python.exe"
        self.p = subprocess.Popen([str(py if py.exists() else sys.executable), "-E", "-s", str(AURA / "browser_host.py"),
                                   "chrome-extension://prueba/"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=os.environ.copy(), creationflags=0x08000000)
        self.got: list[dict] = []
        self.status: list[dict] = []
        self.lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        self.send({"type": "hello", "version": "9.9.9", "browser": name})

    def send(self, obj) -> None:
        b = json.dumps(obj).encode()
        with self.lock:
            self.p.stdin.write(struct.pack("<I", len(b)) + b)
            self.p.stdin.flush()

    def _read(self) -> None:
        while True:
            raw = self.p.stdout.read(4)
            if len(raw) < 4:
                return
            m = json.loads(self.p.stdout.read(struct.unpack("<I", raw)[0]))
            if m.get("type") == "status":
                self.status.append(m)
                continue
            self.got.append(m)
            self.send({"id": m["id"], "ok": True, "data": {"eco": m.get("cmd"), "args": m.get("args"),
                                                           "text": "página de prueba ñ"}})

    def close(self) -> int:
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            return self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            return self.p.wait()


def test_transport():
    import aura_browser
    fb = FakeBrowser()
    try:
        port_file = wait_for(lambda: next(iter((TMP / "run").glob("aura-browser-pruebanav-*.port")), None), 15)
        check("host: deja su archivo .port", port_file is not None, list((TMP / "run").iterdir()))
        if not port_file:
            return
        info = json.loads(port_file.read_text(encoding="utf-8"))
        check("host: puerto y token de 256 bits", isinstance(info.get("port"), int) and len(info.get("token", "")) == 64,
              info.keys())
        acl = subprocess.run(["icacls", str(port_file)], capture_output=True, text=True, creationflags=0x08000000,
                             encoding="oem", errors="replace").stdout
        aces = [ln for ln in acl.splitlines()[:-2] if "(" in ln]
        check("host: el archivo solo lo puede abrir este usuario (una entrada, sin herencia)",
              len(aces) == 1 and "(F)" in aces[0] and "(I)" not in aces[0], acl)
        hs = aura_browser.hosts(fresh=True)
        check("aura: ve un navegador conectado", len(hs) == 1 and hs[0]["browser"] == "pruebanav", hs)
        r = aura_browser.call("host_ping", sock=hs[0]["sock"])
        check("aura: host_ping lo contesta el host", r.get("ok") and r["data"].get("hello") == "9.9.9", r)
        r = aura_browser.call("read", {"tab": 7}, sock=hs[0]["sock"])
        check("aura → host → navegador → aura: ida y vuelta", r.get("ok") and r["data"].get("eco") == "read"
              and r["data"].get("args") == {"tab": 7} and r["data"].get("text") == "página de prueba ñ", r)
        t0 = time.monotonic()
        for _ in range(20):
            aura_browser.call("ping", sock=hs[0]["sock"])
        ms = (time.monotonic() - t0) * 1000 / 20
        check(f"aura: latencia por orden {ms:.1f} ms (< 50)", ms < 50)
        check("aura: available()", aura_browser.available(fresh=True))
        n = len(fb.got)

        def raw(line: bytes) -> bytes:
            s = socket.create_connection(("127.0.0.1", info["port"]), timeout=3)
            try:
                s.sendall(line)
                buf = b""
                while b"\n" not in buf:
                    c = s.recv(4096)
                    if not c:
                        break
                    buf += c
                return buf
            finally:
                s.close()
        a = raw(json.dumps({"cmd": "read", "args": {}}).encode() + b"\n")
        b = raw(json.dumps({"token": "0" * 64, "cmd": "close", "args": {"tab": 1}}).encode() + b"\n")
        c = raw(json.dumps({"token": info["token"][:-1], "cmd": "host_ping"}).encode() + b"\n")
        d = raw(b"[1, 2, 3]\n")
        refused = all(b"no autorizado" in x and b'"ok": false' in x for x in (a, b, c, d))
        check("conexión sin token / con token falso: rechazada", refused, (a, b, c, d))
        time.sleep(0.3)
        check("rechazada: al navegador no le llegó nada", len(fb.got) == n, fb.got[n:])
        check("la extensión supo que Artemis está", wait_for(lambda: any(s.get("aura") for s in fb.status), 3),
              fb.status)
    finally:
        rc = fb.close()
    check("host: termina al cerrarse el navegador", rc == 0, rc)
    check("host: borra su archivo .port al irse", wait_for(lambda: not list((TMP / "run").glob("*.port")), 5))
    check("aura: sin navegadores → no disponible", not aura_browser.hosts(fresh=True))
    # a .port file whose host died is cleaned up, not tried forever
    stale = TMP / "run" / "aura-browser-viejo-999999.port"
    stale.write_text(json.dumps({"port": 9, "token": "x", "pid": 999999}))
    aura_browser.hosts(fresh=True)
    check("aura: limpia el .port de un host muerto", not stale.exists())


def _reg_delete_tree(path: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            subs = []
            i = 0
            while True:
                try:
                    subs.append(winreg.EnumKey(k, i))
                    i += 1
                except OSError:
                    break
        for s in subs:
            _reg_delete_tree(path + "\\" + s)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def _value(path: str):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, "")[0]
    except OSError:
        return None


def test_registration():
    import browser_install as bi
    root = rf"Software\AuraTest\{uuid.uuid4().hex[:12]}"
    home = TMP / "home"
    (home / "AppData" / "Local" / "Google" / "Chrome" / "User Data").mkdir(parents=True)
    (home / "AppData" / "Local" / "BraveSoftware" / "Brave-Browser" / "User Data").mkdir(parents=True)
    (home / "AppData" / "Roaming" / "Mozilla" / "Firefox").mkdir(parents=True)
    real_keys = [rf"{k}\NativeMessagingHosts\{bi.NAME}" for _n, (_kd, ks, _d, _e) in bi.WIN.items() for k in ks]
    before = {k: _value(k) for k in real_keys}  # the real keys: read only, must not change

    def run(*args):
        p = subprocess.run([sys.executable, str(AURA / "browser_install.py"), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60, creationflags=0x08000000,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        return p.returncode, p.stdout + p.stderr
    try:
        rc, out = run("--home", str(home), "--reg-root", root)
        check("registro: termina bien", rc == 0, out)
        data = home / "AppData" / "Local" / "Aura" / "browser"
        chrome = rf"{root}\Software\Google\Chrome\NativeMessagingHosts\{bi.NAME}"
        brave = rf"{root}\Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\{bi.NAME}"
        firefox = rf"{root}\Software\Mozilla\NativeMessagingHosts\{bi.NAME}"
        edge = rf"{root}\Software\Microsoft\Edge\NativeMessagingHosts\{bi.NAME}"
        check("registro: Chrome y Brave → manifiesto Chromium",
              _value(chrome) == _value(brave) == str(data / f"{bi.NAME}.json"), (_value(chrome), _value(brave)))
        check("registro: Firefox → manifiesto Firefox", _value(firefox) == str(data / f"{bi.NAME}.firefox.json"),
              _value(firefox))
        check("registro: Edge (no instalado) sin clave", _value(edge) is None)
        m = json.loads((data / f"{bi.NAME}.json").read_text())
        mf = json.loads((data / f"{bi.NAME}.firefox.json").read_text())
        check("manifiesto Chromium: path = el .bat, origen de la extensión",
              m["path"].endswith(".bat") and Path(m["path"]).is_file() and m["type"] == "stdio"
              and m["allowed_origins"] == [f"chrome-extension://{bi.extension_id()}/"], m)
        check("manifiesto Firefox: id de la extensión", mf["allowed_extensions"] == [bi.GECKO_ID] and
              mf["path"] == m["path"], mf)
        bat = Path(m["path"]).read_bytes().decode("oem")
        check("lanzador: python del venv + browser_host.py + argumentos",
              "browser_host.py" in bat and "python" in bat.lower() and bat.rstrip().endswith("%*")
              and bat.startswith("@echo off"), bat)
        rc, out = run("--home", str(home), "--reg-root", root)
        check("registro: idempotente (sin cambios)", rc == 0 and "nuevo" not in out and "sin cambios" in out, out)
        rc, out = run("--home", str(home), "--reg-root", root, "--list")
        check("--list: enseña las claves y adónde apuntan", rc == 0 and "Chrome" in out and "Firefox" in out
              and str(data) in out, out)
        rc, out = run("--home", str(home))
        check("--home sin --reg-root: se niega a escribir las claves reales", rc == 2, out)
        rc, out = run("--home", str(home), "--reg-root", root, "--remove")
        check("--remove: termina bien", rc == 0, out)
        check("--remove: claves borradas", all(_value(k) is None for k in (chrome, brave, firefox)))
        check("--remove: manifiestos y lanzador borrados", not any(data.glob("*")), list(data.glob("*")))
        d = TMP / "dir"
        rc, out = run("--dir", str(d))
        md = json.loads((d / f"{bi.NAME}.json").read_text()) if (d / f"{bi.NAME}.json").exists() else {}
        check("--dir (pruebas): manifiesto + lanzador, sin registro", rc == 0 and md.get("path", "").endswith(".bat")
              and (d / bi.LAUNCHER).exists(), out)
        rc, out = run("--dir", str(d), "--remove")
        check("--dir --remove", rc == 0 and not (d / f"{bi.NAME}.json").exists() and not (d / bi.LAUNCHER).exists())
    finally:
        _reg_delete_tree(root)
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\AuraTest") as k:
                empty = winreg.QueryInfoKey(k)[0] == 0
            if empty:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\AuraTest")
        except OSError:
            pass
    check("registro de prueba borrado del todo", _value(root) is None)
    check("las claves reales de los navegadores no cambiaron", {k: _value(k) for k in real_keys} == before)


def main():
    if sys.platform != "win32":
        print("SKIP: puente del navegador de Windows (esto no es Windows; el de Linux: test_browser_bridge.py) ok")
        return 0
    test_transport()
    test_registration()
    print(f"FAILS: {len(FAILS)}" + (f" {FAILS}" if FAILS else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
