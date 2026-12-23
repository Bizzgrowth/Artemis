"""Where the connectors' tokens live: the system's own keychain, never a plain file, never a log or the event store.

- Windows: Credential Manager (CredWriteW / CredReadW through ctypes), generic credentials of this user, encrypted
  by Windows with the user's own key (DPAPI) and persisted only on this machine. A value larger than one
  credential allows (2560 bytes; Microsoft tokens are bigger) is split over «name», «name/1», «name/2»…
- Linux: the Secret Service (GNOME Keyring / KWallet) through libsecret (gi.repository.Secret), when it is there.
- Otherwise (Linux without a keyring, e.g. a server or WSL): an encrypted file per entry under Aura's data folder,
  readable only by the user (0600, folder 0700). The key is a random file beside it (0600): it protects against a
  copied or backed-up file, not against someone already logged in as the user. Aura says so in Ajustes
  (backend_texto()). AES-GCM when the «cryptography» package is installed (Ubuntu/Mint ship it), else a
  stdlib construction: HMAC-SHA256 in counter mode as the stream cipher, encrypt-then-MAC with a second key.

API: guardar(nombre, texto), leer(nombre) -> str | None, borrar(nombre), backend() -> "windows"|"secret"|"archivo".
espacio= keeps two kinds of entries apart in the same keychain: "conector" (the default: connectors' tokens,
«Aura-Conector:<nombre>») and "boveda" (his saved accounts and cards, boveda.py: «Aura-Boveda:<nombre>»).
AURA_BOVEDA=archivo forces the file (tests); AURA_CONECTORES_DIR moves its folder."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
from pathlib import Path

PREFIJO = "Aura-Conector:"
PREFIJOS = {"conector": PREFIJO, "boveda": "Aura-Boveda:"}  # what the keychain lists: names nothing secret
_QUE = {"conector": "conector", "boveda": "dato de la bóveda"}
_lock = threading.Lock()
_backend: str | None = None


def _clave(nombre: str, espacio: str) -> str:
    """The entry's key in the Secret Service and in the file backend (connectors keep their old, bare names)."""
    if espacio not in PREFIJOS:
        raise ValueError(f"espacio desconocido: {espacio}")
    return nombre if espacio == "conector" else f"{espacio}:{nombre}"


def _carpeta() -> Path:
    env = os.environ.get("AURA_CONECTORES_DIR")
    if env:
        return Path(env) / "boveda"
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        import rutas
        return rutas.data("conectores", "boveda")
    except Exception:  # noqa: BLE001
        return Path.home() / ".local" / "share" / "aura" / "conectores" / "boveda"


# ------------------------------------------------------------------ Windows Credential Manager
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class _CREDENTIALW(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", _FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                    ("UserName", wintypes.LPWSTR)]

    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _adv.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
    _adv.CredWriteW.restype = wintypes.BOOL
    _adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                               ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))]
    _adv.CredReadW.restype = wintypes.BOOL
    _adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _adv.CredDeleteW.restype = wintypes.BOOL
    _adv.CredFree.argtypes = [ctypes.c_void_p]
    _adv.CredFree.restype = None
    _CRED_TYPE_GENERIC = 1
    _CRED_PERSIST_LOCAL_MACHINE = 2  # this user, this machine (never roams to other PCs)
    _MAX = 2560  # CRED_MAX_CREDENTIAL_BLOB_SIZE
    _ERROR_NOT_FOUND = 1168

    def _w_escribir(target: str, blob: bytes, comentario: str) -> None:
        buf = (ctypes.c_ubyte * max(1, len(blob))).from_buffer_copy(blob or b"\0")
        c = _CREDENTIALW()
        c.Type = _CRED_TYPE_GENERIC
        c.TargetName = target
        c.Comment = comentario
        c.CredentialBlobSize = len(blob)
        c.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
        c.Persist = _CRED_PERSIST_LOCAL_MACHINE
        c.UserName = "aura"
        if not _adv.CredWriteW(ctypes.byref(c), 0):
            raise OSError(ctypes.get_last_error(), "CredWriteW falló")

    def _w_leer(target: str) -> tuple[bytes, str] | None:
        p = ctypes.POINTER(_CREDENTIALW)()
        if not _adv.CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
            if ctypes.get_last_error() == _ERROR_NOT_FOUND:
                return None
            raise OSError(ctypes.get_last_error(), "CredReadW falló")
        try:
            c = p.contents
            blob = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize) if c.CredentialBlobSize else b""
            return blob, c.Comment or ""
        finally:
            _adv.CredFree(p)

    def _w_borrar(target: str) -> None:
        _adv.CredDeleteW(target, _CRED_TYPE_GENERIC, 0)

    def _win_guardar(nombre: str, texto: str, espacio: str = "conector") -> None:
        data = texto.encode("utf-8")
        partes = [data[i:i + _MAX] for i in range(0, len(data), _MAX)] or [b""]
        base = PREFIJOS[espacio] + nombre
        antes = _w_leer(base)
        for i, p in enumerate(partes[1:], 1):
            _w_escribir(f"{base}/{i}", p, f"Aura: parte de un {_QUE[espacio]}")
        _w_escribir(base, partes[0], f"Aura: {_QUE[espacio]} ({len(partes)} partes)")
        if antes is not None:  # drop parts the previous, longer value used
            n_antes = _partes(antes[1])
            for i in range(len(partes), n_antes):
                _w_borrar(f"{base}/{i}")

    def _partes(comentario: str) -> int:
        try:
            return int(comentario.rsplit("(", 1)[1].split()[0])
        except (IndexError, ValueError):
            return 1

    def _win_leer(nombre: str, espacio: str = "conector") -> str | None:
        base = PREFIJOS[espacio] + nombre
        r = _w_leer(base)
        if r is None:
            return None
        data = r[0]
        for i in range(1, _partes(r[1])):
            p = _w_leer(f"{base}/{i}")
            if p is None:
                return None  # incomplete: treat as missing (reconnect)
            data += p[0]
        return data.decode("utf-8")

    def _win_borrar(nombre: str, espacio: str = "conector") -> None:
        base = PREFIJOS[espacio] + nombre
        r = _w_leer(base)
        n = _partes(r[1]) if r else 1
        _w_borrar(base)
        for i in range(1, max(n, 2)):
            _w_borrar(f"{base}/{i}")


# ------------------------------------------------------------------ Linux Secret Service (libsecret)
_secret = None


def _secret_mod():
    global _secret
    if _secret is None:
        try:
            import gi
            gi.require_version("Secret", "1")
            from gi.repository import Secret
            schema = Secret.Schema.new("com.bizzgrowth.aura.Conector", Secret.SchemaFlags.NONE,
                                       {"cuenta": Secret.SchemaAttributeType.STRING})
            Secret.password_lookup_sync(schema, {"cuenta": "__aura_prueba__"}, None)  # raises with no service
            _secret = (Secret, schema)
        except Exception:  # noqa: BLE001
            _secret = False
    return _secret or None


<<<<<<< nuestro
def _sec_guardar(nombre: str, texto: str, espacio: str = "conector") -> None:
    Secret, schema = _secret_mod()
    # the label is readable while the keyring is locked: a vault entry's label names nothing
    etiqueta = f"Aura: conector {nombre}" if espacio == "conector" else f"Aura: {_QUE[espacio]}"
    ok = Secret.password_store_sync(schema, {"cuenta": _clave(nombre, espacio)}, Secret.COLLECTION_DEFAULT,
                                    etiqueta, texto, None)
=======
ESPERA_LLAVERO = 90  # seconds for him to answer the keychain's own dialog


def _sec_guardar(nombre: str, texto: str) -> None:
    from gi.repository import Gio
    Secret, schema = _secret_mod()
    c = Gio.Cancellable()
    t = threading.Timer(ESPERA_LLAVERO, c.cancel)
    t.daemon = True
    t.start()
    try:
        ok = Secret.password_store_sync(schema, {"cuenta": nombre}, Secret.COLLECTION_DEFAULT,
                                        f"Aura: conector {nombre}", texto, c)
    finally:
        t.cancel()
>>>>>>> linux
    if not ok:
        raise OSError("El llavero del sistema no guardó la clave.")


def _sec_leer(nombre: str, espacio: str = "conector") -> str | None:
    Secret, schema = _secret_mod()
    return Secret.password_lookup_sync(schema, {"cuenta": _clave(nombre, espacio)}, None)


def _sec_borrar(nombre: str, espacio: str = "conector") -> None:
    Secret, schema = _secret_mod()
    Secret.password_clear_sync(schema, {"cuenta": _clave(nombre, espacio)}, None)


# ------------------------------------------------------------------ encrypted file (last resort)
def _privada(p: Path, carpeta: bool = False) -> None:
    if sys.platform != "win32":
        os.chmod(p, 0o700 if carpeta else 0o600)


def _clave_archivo() -> bytes:
    d = _carpeta()
    d.mkdir(parents=True, exist_ok=True)
    _privada(d, True)
    f = d / "clave"
    if not f.exists():
        fd = os.open(str(f), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(secrets.token_bytes(32))
    _privada(f)
    return f.read_bytes()


def _sub(clave: bytes, uso: bytes) -> bytes:
    return hmac.new(clave, uso, hashlib.sha256).digest()


def _flujo(k: bytes, nonce: bytes, n: int) -> bytes:
    out = bytearray()
    i = 0
    while len(out) < n:
        out += hmac.new(k, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest()
        i += 1
    return bytes(out[:n])


def cifrar(clave: bytes, datos: bytes, usar_aes: bool | None = None) -> bytes:
    """b"G" + nonce + AES-GCM, or b"H" + nonce + ciphertext + tag (HMAC-SHA256 CTR, encrypt-then-MAC)."""
    if usar_aes is not False:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            nonce = secrets.token_bytes(12)
            return b"G" + nonce + AESGCM(_sub(clave, b"aes")).encrypt(nonce, datos, b"aura")
        except ImportError:
            if usar_aes:
                raise
    nonce = secrets.token_bytes(16)
    ct = bytes(a ^ b for a, b in zip(datos, _flujo(_sub(clave, b"enc"), nonce, len(datos))))
    tag = hmac.new(_sub(clave, b"mac"), b"H" + nonce + ct, hashlib.sha256).digest()
    return b"H" + nonce + ct + tag


def descifrar(clave: bytes, blob: bytes) -> bytes:
    if blob[:1] == b"G":
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM(_sub(clave, b"aes")).decrypt(blob[1:13], blob[13:], b"aura")
    if blob[:1] == b"H" and len(blob) >= 49:
        nonce, ct, tag = blob[1:17], blob[17:-32], blob[-32:]
        if not hmac.compare_digest(tag, hmac.new(_sub(clave, b"mac"), b"H" + nonce + ct, hashlib.sha256).digest()):
            raise ValueError("la entrada fue alterada")
        return bytes(a ^ b for a, b in zip(ct, _flujo(_sub(clave, b"enc"), nonce, len(ct))))
    raise ValueError("formato desconocido")


def _archivo(nombre: str) -> Path:
    return _carpeta() / (hashlib.sha256(nombre.encode("utf-8")).hexdigest()[:32] + ".bin")


def _arch_guardar(nombre: str, texto: str) -> None:
    clave = _clave_archivo()
    f = _archivo(nombre)
    tmp = f.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(cifrar(clave, json.dumps({"n": nombre, "v": texto}).encode("utf-8")))
    _privada(tmp)
    os.replace(tmp, f)


def _arch_leer(nombre: str) -> str | None:
    f = _archivo(nombre)
    if not f.exists():
        return None
    try:
        d = json.loads(descifrar(_clave_archivo(), f.read_bytes()).decode("utf-8"))
    except Exception:  # noqa: BLE001  (altered, or the key changed: as if missing; the user reconnects)
        return None
    return d.get("v") if d.get("n") == nombre else None


def _arch_borrar(nombre: str) -> None:
    try:
        _archivo(nombre).unlink()
    except FileNotFoundError:
        pass


# ------------------------------------------------------------------ public
def backend() -> str:
    global _backend
    if _backend is None:
        if os.environ.get("AURA_BOVEDA") == "archivo":
            _backend = "archivo"
        elif sys.platform == "win32":
            _backend = "windows"
        elif _secret_mod():
            _backend = "secret"
        else:
            _backend = "archivo"
    return _backend


def backend_texto() -> str:
    return {"windows": "Administrador de credenciales de Windows",
            "secret": "llavero del sistema (Secret Service)",
            "archivo": "archivo cifrado solo para tu usuario (no hay llavero del sistema; la clave está a su lado)",
            }[backend()]


def guardar(nombre: str, texto: str, espacio: str = "conector") -> None:
    with _lock:
        b = backend()
        if b == "windows":
            _win_guardar(nombre, texto, espacio)
        elif b == "secret":
<<<<<<< nuestro
            _sec_guardar(nombre, texto, espacio)
=======
            try:
                _sec_guardar(nombre, texto)
            except Exception:  # noqa: BLE001  (a keychain without its default collection, or locked and nobody there)
                _arch_guardar(nombre, texto)
            else:
                _arch_borrar(nombre)
>>>>>>> linux
        else:
            _arch_guardar(_clave(nombre, espacio), texto)


def leer(nombre: str, espacio: str = "conector") -> str | None:
    with _lock:
        b = backend()
        if b == "windows":
            return _win_leer(nombre, espacio)
        if b == "secret":
<<<<<<< nuestro
            return _sec_leer(nombre, espacio)
        return _arch_leer(_clave(nombre, espacio))
=======
            if (v := _arch_leer(nombre)) is not None:  # saved here because the keychain refused it
                return v
            return _sec_leer(nombre)
        return _arch_leer(nombre)
>>>>>>> linux


def borrar(nombre: str, espacio: str = "conector") -> None:
    with _lock:
        b = backend()
        if b == "windows":
            _win_borrar(nombre, espacio)
        elif b == "secret":
<<<<<<< nuestro
            _sec_borrar(nombre, espacio)
=======
            _arch_borrar(nombre)
            _sec_borrar(nombre)
>>>>>>> linux
        else:
            _arch_borrar(_clave(nombre, espacio))


def guardar_json(nombre: str, d: dict) -> None:
    guardar(nombre, json.dumps(d, separators=(",", ":")))


def leer_json(nombre: str) -> dict | None:
    t = leer(nombre)
    if not t:
        return None
    try:
        d = json.loads(t)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None
