"""The vault in real browsers (throwaway profiles on Xvfb :91, local pages, fake data): two-step login, card in a
frame of another host, a masked input, selects, hidden traps, a page that changes after the approval.

    AURA_TEST_ONLY=brave,firefox /usr/bin/python3 aura/tests/test_boveda_navegador.py
"""
import os, sys, tempfile, time, unittest
os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "aura.db")  # never his log
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_browser_bridge as tb
import boveda

L, I = f"http://localhost:{tb.PORT}", f"http://127.0.0.1:{tb.PORT}"
SHOW = "<div id=out>-</div><script>const f=()=>{document.getElementById('out').textContent='VE:'+[...document.querySelectorAll('input,select')].map(e=>e.name+'='+e.value.split('').reverse().join('')).join('|')};document.addEventListener('input',f);document.addEventListener('change',f)</script>"
PAGES = {
    "login.html": "<title>Entrar</title><form onsubmit='event.preventDefault()'><input name=busca type=search placeholder=Buscar><input name=u type=email><input name=p type=password><button>Entrar</button></form><div style='opacity:0'><input name=trampa autocomplete=cc-number></div>" + SHOW,
    "codigo.html": "<title>Codigo</title>" + "".join(f"<input maxlength=1 size=1 aria-label='caja {i}'>" for i in range(1, 7)) + "<div id=o>-</div><script>const b=[...document.querySelectorAll('input')];b.forEach((e,i)=>e.addEventListener('input',()=>{if(e.value&&b[i+1])b[i+1].focus();o.textContent='COD:'+b.map(x=>x.value||'_').join('')}))</script>",
    "tarde.html": "<title>Tarde</title><button onclick=\"setTimeout(()=>document.getElementById('d').textContent='tres',700)\">Página 3</button><button>Nada</button><div id=d>uno</div>",
    "correo.html": "<title>Correo</title><table><tr tabindex=0><td>Servicio de Cuentas</td><td>Tu codigo de un solo uso para entrar en la cuenta que pediste hace un momento, no lo compartas con nadie</td><td>23:09</td></tr></table>",
    "paso1.html": "<title>Paso uno</title><form><input name=identifier type=email aria-label='Correo'></form>" + SHOW,
    "alta.html": "<title>Alta</title><form><input name=u type=email><input name=p type=password><input name=p2 type=password></form>",
    "pago.html": f"<title>Pago</title><h1>Pagar</h1><iframe src='{I}/marco.html' width=600 height=300></iframe>",
    "marco.html": "<title>m</title><input name=cardnumber id=n placeholder='Numero de tarjeta' maxlength=19><input name=exp placeholder='MM / AA'><input name=cvc type=password><input name=nombre aria-label='Nombre en la tarjeta'><script>n.addEventListener('input',()=>{const d=n.value.replace(/\\D/g,'').slice(0,16);n.value=d.replace(/(.{4})(?=.)/g,'$1 ')})</script>" + SHOW,
    "pago2.html": "<title>Pago dos</title><form><input name=num autocomplete=cc-number><select name=mm autocomplete=cc-exp-month><option value=''>Mes</option><option value=1>01</option><option value=7>07</option></select><select name=aa autocomplete=cc-exp-year><option>2028</option><option>2029</option></select><input name=codigo autocomplete=cc-csc><button>Pagar</button></form>" + SHOW,
}


class Falso:
    d = {"1": {"id": "1", "tipo": "cuenta", "nombre": "Correo", "usuario": "ana@localhost.test", "clave": "Clave-ñ-1!", "sitios": ["localhost"]},
         "2": {"id": "2", "tipo": "tarjeta", "nombre": "Visa", "numero": "4242424242424242", "vencimiento": "07/29", "cvv": "735", "titular": "ANA P"}}
    def todas(self): return [dict(x) for x in self.d.values()]


class Vault(tb.Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for n, h in PAGES.items():
            (tb.SCRATCH / "site" / n).write_text("<!doctype html><meta charset=utf-8>" + h)
        boveda._store, boveda._meta = Falso(), None
        boveda._fuera = lambda a: None  # only the extension's way here: never look at real windows

    def go(self, url):
        r = self.ab.navegador({"accion": "abrir", "url": url, "nueva": "si"}); self.assertTrue(r["ok"], r); time.sleep(0.6)

    def leer(self): return self.ab.navegador({"accion": "leer"})["text"]

    def usar(self, **a):
        a = {"accion": "usar", **a}; why = boveda.previo(a)
        return ({"ok": False, "text": why} if why else boveda.usar({**a, "_aprobado": True})), a

    def test_login(self):
        self.go(L + "/login.html"); r, a = self.usar()
        self.assertTrue(r["ok"], r); self.assertEqual(a["_plan"]["frames"][0]["kinds"], ["clave", "usuario"])
        t = self.leer()
        self.assertIn("VE:busca=|u=" + "ana@localhost.test"[::-1] + "|p=" + "Clave-ñ-1!"[::-1] + "|trampa=", t)
        self.assertNotIn("Clave-ñ-1!", t)
        n = next(k for k, v in self.ab._labels.items() if v == "Entrar")
        self.assertEqual(self.ab.categoria({"accion": "pulsar", "n": n}), "boveda_cuenta")

    def test_first_step_only_user(self):
        self.go(L + "/paso1.html"); r, _ = self.usar(nombre="correo")
        self.assertTrue(r["ok"], r); self.assertIn("vuelve a usarla", r["text"])

    def test_other_site_and_signup_refused(self):
        self.go(I + "/login.html"); r, _ = self.usar(); self.assertFalse(r["ok"], r)
        a = {"accion": "usar", "nombre": "correo"}  # he named it: asked every time, with the real address
        self.assertEqual(boveda.previo(a), ""); self.assertEqual(boveda.categoria(a), "boveda_tarjeta")
        self.assertIn("127.0.0.1", boveda.describir(a)); self.assertFalse(boveda.usar(dict(a))["ok"])
        self.assertNotIn("ana@", self.leer())
        self.go(L + "/alta.html"); r, _ = self.usar(nombre="correo"); self.assertIn("crear o cambiar", r["text"])

    def n_of(self, label, text): return int(next(ln for ln in text.splitlines() if label in ln).split(" ", 1)[0])

    def test_code_boxes(self):
        self.go(L + "/codigo.html"); t = self.leer()
        r = self.ab.navegador({"accion": "escribir", "n": self.n_of("caja 3", t), "texto": "482913"})
        self.assertTrue(r["ok"], r); self.assertIn("6 de 6", r["text"]); self.assertIn("COD:482913", self.leer())

    def test_late_change_is_seen(self):
        self.go(L + "/tarde.html"); t = self.leer()
        r = self.ab.navegador({"accion": "pulsar", "n": self.n_of('"Página 3"', t)}); self.assertIn("cambió", r["text"])
        r = self.ab.navegador({"accion": "pulsar", "n": self.n_of('"Nada"', self.leer())}); self.assertIn("sin cambios", r["text"])

    def test_row_ends_with_its_time(self):
        self.go(L + "/correo.html"); self.assertIn("23:09", self.leer())

    def test_dictated_password_leaves_no_trace(self):
        import store
        self.go(L + "/login.html"); t = self.leer(); n = next(k for k, v in self.ab._facts.items() if "pw" in v[1])
        store.event("utterance", {"text": "es Secreta-9x"}, "es Secreta-9x")
        r = self.ab.navegador({"accion": "escribir", "n": n, "texto": "Secreta-9x"}); self.assertTrue(r["ok"], r)
        self.assertFalse([x for x in store.query("SELECT text, data FROM events") if "Secreta-9x" in f"{x['text']}{x['data']}"])

    def test_card_in_foreign_frame(self):
        self.go(L + "/pago.html"); r, a = self.usar(tipo="tarjeta")
        self.assertTrue(r["ok"], r); self.assertIn("127.0.0.1", boveda.describir(a))
        self.assertIn("cvv, numero, titular, vencimiento", r["text"])

    def test_card_selects_and_hidden_in_leer(self):
        self.go(L + "/pago2.html"); r, _ = self.usar(tipo="tarjeta"); self.assertTrue(r["ok"], r)
        t = self.leer()
        self.assertIn("VE:num=" + "4242424242424242"[::-1] + "|mm=7|aa=9202|codigo=537", t)
        self.assertNotIn("4242424242424242\"", t); self.assertNotIn('"735"', t); self.assertIn("(oculto)", t)

    def test_page_changed_after_approval(self):
        self.go(L + "/pago2.html"); a = {"accion": "usar", "tipo": "tarjeta"}; self.assertEqual(boveda.previo(a), "")
        self.ab.navegador({"accion": "abrir", "url": I + "/pago2.html", "nueva": "no"}); time.sleep(0.8)
        self.ab.call("activate", {"tab": a["_plan"]["tab"]})
        t = self.ab.call("tabs")["data"]; url = next(x["url"] for x in t if x["id"] == a["_plan"]["tab"])
        if "127.0.0.1" not in url: self.skipTest("the browser opened another tab")
        r = boveda.usar({**a, "_aprobado": True}); self.assertFalse(r["ok"], r); self.assertIn("cambió de sitio", r["text"])


# only the vault here, not the bridge's own scenarios
for t in [n for n in dir(tb.Base) if n.startswith("test_")]:
    setattr(Vault, t, None)
SUITES = [type("Vault_" + k, (Vault,), {"KINDS": (k,), "__test__": True}) for k in ("brave", "chrome", "firefox") if k in tb.ONLY]

if __name__ == "__main__":
    s = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in SUITES)
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(s).wasSuccessful())
