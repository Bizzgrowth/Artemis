"""Ajustes → BÓVEDA (Qt, offscreen: nothing appears on screen): the list, adding an account and a card, a saved secret
never shown again (an empty field keeps it), a refused value says why, removing asks first, the keychain is only
called off the interface thread, and «abre la bóveda» opens Ajustes on that section. Fake data, fake keychain.

Run: .venv\\Scripts\\python.exe aura\\tests\\test_boveda_qt.py      /usr/bin/python3 aura/tests/test_boveda_qt.py
(skips if PySide6 is missing)"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("AURA_DB", os.path.join(tempfile.mkdtemp(prefix="aura-bovqt-"), "t.db"))
if sys.platform == "win32" and not os.environ.get("QT_QPA_FONTDIR"):
    os.environ["QT_QPA_FONTDIR"] = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
try:
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget
except ImportError:
    print("SKIP: PySide6 no está instalado")
    sys.exit(0)

QAPP = QApplication.instance() or QApplication(sys.argv[:1])
import bucle  # noqa: E402

bucle.usar_qt()
import boveda  # noqa: E402
from ui_qt import boveda_qt, piezas, tema  # noqa: E402

FAILS = 0
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass
CLAVE, NUM = "Cl4ve-de-prueba!", "4242424242424242"


def check(name, ok, info=""):
    global FAILS
    FAILS += 0 if ok else 1
    print("[PASS]" if ok else "[FAIL]", name, "" if ok else str(info)[:300])


def esperar(cond, s: float = 10.0) -> bool:
    end = time.monotonic() + s
    while time.monotonic() < end:
        QAPP.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


class Falso:
    def __init__(self):
        self.d, self.hilos = {}, set()

    def _nota(self):
        self.hilos.add(threading.current_thread() is threading.main_thread())

    def todas(self):
        self._nota()
        return [dict(x) for x in self.d.values()]

    def poner(self, x):
        self._nota()
        self.d[x["id"]] = dict(x)

    def quitar(self, i):
        self._nota()
        return self.d.pop(i, None) is not None


class Host(QWidget):
    """What ajustes.Ajustes gives the section: section(), lay, anclas."""

    def __init__(self):
        super().__init__()
        self.setStyleSheet(tema.qss())
        self.lay = QVBoxLayout(self)
        self.anclas = {}

    def section(self, t):
        lb = piezas.label(t, "ff-section")
        self.lay.addWidget(lb)
        return lb


def textos(w) -> str:
    out = [x.text() for x in w.findChildren(QLabel) if x.isVisible()]
    out += [x.text() for x in w.findChildren(QPushButton) if x.isVisible()]
    out += [x.placeholderText() for x in w.findChildren(QLineEdit) if x.isVisible()]
    return "\n".join(out)


def boton(w, texto):
    return next(b for b in w.findChildren(QPushButton) if b.isVisible() and b.text() == texto)


def main() -> None:
    store = Falso()
    boveda._store, boveda._meta = store, None
    host = Host()
    sec = boveda_qt.seccion(host)
    host.resize(520, 900)
    host.show()
    check("the section is an anchor for «abre la bóveda»", host.anclas.get("boveda") is sec.titulo)
    check("empty list", esperar(lambda: "Todavía no hay nada guardado" in textos(host)), textos(host))

    boton(host, "Añadir cuenta").click()
    esperar(lambda: "clave" in sec.entries)
    e = sec.entries
    check("the password field hides what is typed", e["clave"].echoMode() == QLineEdit.EchoMode.Password)
    names = [x.accessibleName() for x in host.findChildren(QLineEdit) if x.isVisible()]
    check("every field has its own accessible name", len(names) == len(set(names)) == 4 and all(names), names)
    e["nombre"].setText("Correo del trabajo")
    e["usuario"].setText("ana@gmail.com")
    e["clave"].setText(CLAVE)
    sec._guardar("cuenta", None)
    check("saved: back to the list with the account", esperar(lambda: "Correo del trabajo" in textos(host)), textos(host))
    t = textos(host)
    check("the list shows a hint, never the value", CLAVE not in t and "ana@gmail.com" not in t and "an•••@gmail.com" in t
          and "gmail.com, accounts.google.com" in t, t)
    check("the keychain is only called off the interface thread", store.hilos == {False}, store.hilos)
    check("the typed values left the widgets", not any(CLAVE in x.text() for x in host.findChildren(QLineEdit)))

    boton(host, "Añadir tarjeta").click()
    esperar(lambda: "numero" in sec.entries)
    e = sec.entries
    e["nombre"].setText("Visa")
    e["numero"].setText("4242 4242 4242 4241")
    e["vencimiento"].setText("07/29")
    sec._guardar("tarjeta", None)
    check("a bad number is refused with the reason, the form stays",
          esperar(lambda: "no es válido" in sec.aviso.text()) and sec.b_guardar.isEnabled(), sec.aviso.text())
    e["numero"].setText(NUM)
    sec._guardar("tarjeta", None)
    check("the card is saved", esperar(lambda: "•••• 4242" in textos(host)), textos(host))
    check("a card always asks", "Visa · Tarjeta" not in textos(host) and "pregunta siempre" in textos(host))

    m = next(x for x in boveda.lista() if x["tipo"] == "cuenta")
    boton(host, "Cambiar")  # exists
    sec.ver_ficha("cuenta", m)
    esperar(lambda: "clave" in sec.entries)
    t = textos(host)
    check("changing: the saved secret is not shown, only «escribe solo si quieres cambiarlo»",
          sec.entries["clave"].text() == "" and "escribe solo si quieres cambiarlo" in t
          and sec.entries["nombre"].text() == "Correo del trabajo", t)
    sec.preguntar.set_active(True)
    sec._guardar("cuenta", m)
    check("an empty secret keeps the saved one; the switch is kept",
          esperar(lambda: "pregunta siempre" in textos(host).split("Visa")[0])
          and boveda._entera(m["id"])["clave"] == CLAVE and boveda.lista()[0]["preguntar"], textos(host))

    asked = []
    boveda_qt.CONFIRMAR = lambda q: asked.append(q) or False
    sec._quitar(m)
    check("removing asks first; «no» keeps it", asked and "Correo del trabajo" in asked[0] and len(boveda.lista()) == 2)
    boveda_qt.CONFIRMAR = lambda q: True
    sec._quitar(m)
    check("removed", esperar(lambda: "Correo del trabajo" not in textos(host)) and len(store.d) == 1, textos(host))

    # the tool: «abre la bóveda» -> ABRIR (the app opens Ajustes on this section)
    called = []
    boveda.ABRIR = lambda: called.append(1)
    r = boveda.boveda({"accion": "abrir"})
    check("abrir opens Ajustes - Bóveda and tells her not to ask for the values",
          r["ok"] and called and "no se los pidas" in r["text"], r)
    host.close()


main()
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
