"""The vault: what is accepted, where it may be used, what asks, and that no value comes back. Fake data only.
Storage: a dict for the logic; then the real keychain code (conectores/boveda.py, space «boveda»): on Linux against
a throwaway keyring (own D-Bus, own folder), never the user's; on Windows the Credential Manager under a throwaway
entry name (written, read back and deleted; the real vault entry is never touched).

    /usr/bin/python3 aura/tests/test_boveda.py
    .venv\\Scripts\\python.exe aura\\tests\\test_boveda.py
"""
import json, os, shutil, subprocess, sys, tempfile, types
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(prefix="aura-bov-"), "t.db"))
import boveda

FAILS = 0
NUM, CLAVE = "4242424242424242", "Cl4ve-de-prueba!"


def check(name, ok, info=""):
    global FAILS
    FAILS += 0 if ok else 1
    print("[PASS]" if ok else "[FAIL]", name, "" if ok else info)


def error(fn):
    try:
        fn()
    except ValueError as exc:
        return str(exc)
    return ""


if "--llavero" in sys.argv:  # child: inside its own D-Bus session
    os.environ.pop("AURA_BOVEDA", None)
    m = boveda.guardar({"tipo": "cuenta", "nombre": "correo", "usuario": "ana@gmail.com", "clave": CLAVE, "sitios": ""})
    print(json.dumps({"lista": boveda.lista(fresca=True), "clave": boveda._entera(m["id"])["clave"] == CLAVE,
                      "quitar": boveda.quitar(m["id"]), "fin": boveda.lista(fresca=True)}))
    sys.exit(0)


class Falso:
    def __init__(self): self.d = {}
    def todas(self): return [dict(x) for x in self.d.values()]
    def poner(self, x): self.d[x["id"]] = dict(x)
    def quitar(self, i): return self.d.pop(i, None) is not None


boveda._store = Falso()
c = boveda.guardar({"tipo": "cuenta", "nombre": "Correo del trabajo", "usuario": "ana@gmail.com", "clave": CLAVE, "sitios": ""})
check("the site comes from the mail, with its login host", c["sitios"] == ["gmail.com", "accounts.google.com"], c)
b = boveda.guardar({"tipo": "cuenta", "nombre": "Banco", "usuario": "ana", "clave": "Otra-clave-9", "sitios": "https://www.banco.com.co/login", "preguntar": True})
check("a pasted URL becomes its host", b["sitios"] == ["banco.com.co"], b)
t = boveda.guardar({"tipo": "tarjeta", "nombre": "Visa", "numero": "4242 4242 4242 4242", "vencimiento": "7/2029", "cvv": "735", "titular": "ANA P"})
check("no value in what is listed", not any(x in json.dumps(boveda.lista()) + boveda.boveda({"accion": "listar"})["text"]
                                            for x in (NUM, CLAVE, "735", "ana@gmail.com")))
check("bad card number refused", "válido" in error(lambda: boveda.guardar({"tipo": "tarjeta", "nombre": "x", "numero": "4242424242424241", "vencimiento": "07/29"})))
check("bad expiry refused", "MM/AA" in error(lambda: boveda.guardar({"tipo": "tarjeta", "nombre": "x", "numero": NUM, "vencimiento": "13/29"})))
check("a whole suffix is not a site", "sitio" in error(lambda: boveda.guardar({"tipo": "cuenta", "nombre": "x", "usuario": "a", "clave": "b", "sitios": "com.co"})))
check("same name refused", "Ya hay" in error(lambda: boveda.guardar({"tipo": "cuenta", "nombre": "banco", "usuario": "a", "clave": "b", "sitios": "x.com"})))
boveda.guardar({"id": c["id"], "tipo": "cuenta", "nombre": "Correo del trabajo", "usuario": "", "clave": "", "sitios": "gmail.com"})
check("an empty secret keeps the saved one", boveda._entera(c["id"])["clave"] == CLAVE and boveda._entera(c["id"])["usuario"] == "ana@gmail.com")

S = ["gmail.com", "banco.com.co"]
for h, ok in (("mail.gmail.com", 1), ("gmail.com", 1), ("gmail.com.evil.co", 0), ("evilgmail.com", 0), ("com.co", 0), ("app.banco.com.co", 1)):
    check(f"site rule: {h}", boveda.coincide(h, S) == bool(ok))

# the page, faked: what the extension answers
page, sent = {}, []
def nav(cmd, args, a):
    if cmd == "fill_probe":
        return {"ok": True, "data": {"tab": 7, **page}, "_sock": "s"}
    sent.append(args)
    return {"ok": True, "data": {"done": [k for f in args["frames"] for k in f["values"]], "bad": []}, "_sock": "s"}
boveda._navegador = nav
boveda._fuera = lambda a: None  # only the extension's way here: never look at real windows
def en(host, *frames, secure=True):
    page.clear(); page.update(host=host, secure=secure, frames=[{"id": i, "host": h, "secure": True, "kinds": k} for i, (h, k) in enumerate(frames)])

import tasks
def pide(args, modo): return tasks.needs_confirm("boveda", args, modo, "read")

en("evil.com", ("evil.com", ["usuario", "clave"]))
a = {"accion": "usar", "nombre": "correo del trabajo"}
check("an account he named on another site: always asked, with the real address", boveda.previo(a) == ""
      and all(pide(a, m) == "boveda_tarjeta" for m in ("manual", "normal", "auto")) and "evil.com" in boveda.describir(a), a)
en("accounts.google.com", ("accounts.google.com", ["usuario", "clave"]), ("ads.com", ["clave"]))
a = {"accion": "usar"}
check("without a name: the one of this site", boveda.previo(a) == "" and a["_plan"]["nombre"] == "Correo del trabajo", a)
check("only its own frame is filled", [f["host"] for f in a["_plan"]["frames"]] == ["accounts.google.com"])
check("mail asks only in manual", [bool(pide(a, m)) for m in tasks.MODES] == [True, False, False])
r = boveda.usar(a)
check("filled; the answer has no value", r["ok"] and CLAVE not in json.dumps(r) and sent[-1]["frames"][0]["values"]["clave"] == CLAVE, r)
check("the password is masked afterwards", CLAVE not in boveda.mascara(f"x {CLAVE} y"))
import aura_browser
aura_browser._learn('Entrar | accounts.google.com/signin | scroll 100%\n4 button "Siguiente" [login]\n5 input "Clave" [pw]')
check("its «Entrar» is the same action", aura_browser.categoria({"accion": "pulsar", "n": 4}) == "boveda_cuenta")
check("typing in the password box still asks", aura_browser.categoria({"accion": "escribir", "n": 5}) == "credenciales")
aura_browser._learn('Entrar | otro.com/login | scroll 100%\n4 button "Entrar" [login]')
check("a login elsewhere still asks", aura_browser.categoria({"accion": "pulsar", "n": 4}) == "credenciales")

en("banco.com.co", ("banco.com.co", ["usuario", "clave"]))
a = {"accion": "usar", "nombre": "banco"}; boveda.previo(a)
check("«ask always» asks in every mode", all(pide(a, m) for m in tasks.MODES))
en("banco.com.co", ("banco.com.co", ["usuario", "clave", "clave"]))
check("a sign-up page is not a login", "crear o cambiar" in boveda.previo({"accion": "usar", "nombre": "banco"}))
en("banco.com.co", ("banco.com.co", ["usuario", "clave"]), secure=False)
check("no https, nothing", "https" in boveda.previo({"accion": "usar", "nombre": "banco"}))

en("tienda.com", ("pagos.com", ["numero", "vencimiento", "cvv"]))
a = {"accion": "usar", "tipo": "tarjeta"}
check("card found in the payment frame", boveda.previo(a) == "")
check("a card asks in every mode, never «siempre»", all(pide(a, m) for m in tasks.MODES) and not tasks.can_always("boveda_tarjeta"))
d = boveda.describir(a)
check("the question names card, site and frame", all(x in d for x in ("Visa", "4242", "tienda.com", "pagos.com")) and NUM not in d, d)
n = len(sent); r = boveda.usar(dict(a))
check("without his yes nothing is sent", not r["ok"] and len(sent) == n)
r = boveda.usar({**a, "_aprobado": True})
check("approved: filled, no value back", r["ok"] and not any(x in r["text"] for x in (NUM, "735", "07/29")), r)
m = boveda.mascara("tarjeta 4242 4242 4242 4242 cvv 735, total 7350")
check("number and CVV masked, other numbers kept", m == "tarjeta •••• 4242 cvv •••, total 7350", m)
check("no screenshots with a card on screen", boveda.tarjeta_en_pantalla())
check("a message from Claude Code cannot use it", not tasks.claude_allowed("boveda", {"accion": "listar"}))

# the engine: underscore arguments are ours; the approval comes after the look and is what enables the card
import tasks as tasks_mod  # noqa: E402
import engine
asked = []
class T(tasks_mod.Task):  # a real task (every field the engine reads), source voz
    def __init__(self):
        super().__init__(id="t1", text="", source="voz")
        self.settle_thread = None


E = engine.Engine.__new__(engine.Engine)
E.mode = lambda: "auto"; E.log = lambda *a: None; E._emit = lambda *a, **k: None
E.allowed = lambda r: True; E._snap = (0, "")
boveda.register(engine.desktop)
def corre(args, resp):
    E._confirm_fn = lambda task: (lambda s, i=None: asked.append(s) or resp)
    k = T(); E._one_tool(k, {"id": "1", "function": {"name": "boveda", "arguments": json.dumps(args)}}, {})
    return k.messages[-1]["content"]
n = len(sent)
out = corre({"accion": "usar", "tipo": "tarjeta", "_aprobado": True}, False)
check("engine: he says no -> nothing sent, even if the model claims a yes", len(sent) == n and len(asked) == 1, out)
out = corre({"accion": "usar", "tipo": "tarjeta"}, True)
check("engine: he says yes -> filled once", len(sent) == n + 1 and "Escribí" in out and NUM not in out, out)
en("tienda.com")
out = corre({"accion": "usar", "tipo": "tarjeta"}, True)
check("engine: no form -> no question", len(asked) == 2 and "No veo campos" in out, out)
k = T(); E._one_tool(k, {"id": "1", "function": {"name": "ver_pantalla", "arguments": "{}"}}, {})
check("engine: screenshot refused", "No miro la pantalla" in k.messages[-1]["content"])

if sys.platform == "win32":
    from conectores import boveda as llavero
    class Prueba(boveda.Llavero):
        NOMBRE = f"prueba-{os.getpid()}"
    boveda._store, boveda._meta = Prueba(), None
    try:
        check("credential manager backend", llavero.backend() == "windows", llavero.backend())
        m = boveda.guardar({"tipo": "cuenta", "nombre": "correo", "usuario": "ana@gmail.com", "clave": CLAVE, "sitios": ""})
        t = boveda.guardar({"tipo": "tarjeta", "nombre": "Visa", "numero": NUM, "vencimiento": "07/29", "cvv": "735"})
        raw = llavero._w_leer(llavero.PREFIJOS["boveda"] + Prueba.NOMBRE)
        check("real keychain: save and read back", boveda._entera(m["id"])["clave"] == CLAVE and len(boveda.lista(fresca=True)) == 2)
        check("real keychain: its own space, a label that names nothing", raw is not None and "dato de la bóveda" in raw[1]
              and llavero._w_leer(llavero.PREFIJO + Prueba.NOMBRE) is None, raw and raw[1])
        check("real keychain: remove", boveda.quitar(m["id"]) and boveda.quitar(t["id"]) and boveda.lista(fresca=True) == []
              and llavero._w_leer(llavero.PREFIJOS["boveda"] + Prueba.NOMBRE) is None)
        llavero.guardar(Prueba.NOMBRE, "{roto", espacio="boveda")
        e = ""
        try:
            boveda.guardar({"tipo": "cuenta", "nombre": "x", "usuario": "a", "clave": "b", "sitios": "x.com"})
        except RuntimeError as exc:
            e = str(exc)
        check("an unreadable vault is never written over", "no se puede leer" in e and llavero.leer(Prueba.NOMBRE, espacio="boveda") == "{roto", e)
    finally:
        llavero.borrar(Prueba.NOMBRE, espacio="boveda")
elif shutil.which("dbus-run-session") and shutil.which("gnome-keyring-daemon"):
    d = tempfile.mkdtemp(prefix="aura-llavero-")
    env = {**os.environ, "HOME": d, "XDG_DATA_HOME": d + "/data", "XDG_RUNTIME_DIR": d + "/run", "XDG_CONFIG_HOME": d + "/cfg", "XDG_CACHE_HOME": d + "/cache"}
    os.makedirs(d + "/run", mode=0o700); os.makedirs(d + "/data/keyrings")
    env.pop("DBUS_SESSION_BUS_ADDRESS", None); env.pop("GNOME_KEYRING_CONTROL", None)
    sh = ('eval "$(printf prueba | gnome-keyring-daemon --unlock --components=secrets --control-directory="$XDG_RUNTIME_DIR/k")"; '
          f'sleep 1; "{sys.executable}" "{HERE}" --llavero')
    p = subprocess.run(["dbus-run-session", "--", "bash", "-c", sh], env=env, capture_output=True, text=True, timeout=60)
    try:
        r = json.loads(p.stdout.strip().splitlines()[-1])
        check("real keyring: save, read, remove", r["clave"] and r["quitar"] and len(r["lista"]) == 1 and r["fin"] == [], r)
        raw = b"".join(f.read_bytes() for f in Path(d, "data/keyrings").rglob("*") if f.is_file())
        check("real keyring: encrypted on disk", raw and CLAVE.encode() not in raw and b"ana@gmail" not in raw)
    except (IndexError, ValueError):
        check("real keyring", False, (p.stdout + p.stderr)[-600:])
    shutil.rmtree(d, ignore_errors=True)
else:
    print("skip: no keyring daemon here")
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
