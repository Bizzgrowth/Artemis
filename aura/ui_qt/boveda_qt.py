"""Ajustes → BÓVEDA (Qt): his saved accounts and cards (boveda.py keeps them in the system's keychain): list, add,
change, remove. «Artemis, abre la bóveda» opens Ajustes right here.

A saved secret is never shown again, only replaced: whatever this window displays could be read by any program that
reads the screen, Artemis included. The keychain may block (its unlock dialog), so it is only called from a thread and
the answer comes back through bucle.post, only if the same view is still shown.

    from ui_qt import boveda_qt
    boveda_qt.seccion(win)    # win: ui_qt.ajustes.Ajustes (uses its section(), lay)
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QMessageBox

import boveda
import bucle

from . import piezas
from .piezas import Interruptor, box, label, set_cls

CONFIRMAR = None  # tests: a function(question) -> bool instead of the dialog

CAMPOS = {
    "cuenta": (("nombre", "Nombre", "correo del trabajo", False),
               ("usuario", "Correo o usuario", "tu@correo.com", False),
               ("clave", "Contraseña", "", True),
               ("sitios", "Sitios donde se usa", "gmail.com (vacío = el de tu correo)", False)),
    "tarjeta": (("nombre", "Nombre", "Visa personal", False),
                ("titular", "Titular (como está en la tarjeta)", "", False),
                ("numero", "Número", "", True),
                ("vencimiento", "Vencimiento (MM/AA)", "", True),
                ("cvv", "CVV (opcional)", "vacío = lo escribes tú al pagar", True)),
}


def _donde() -> str:
    try:
        from conectores import boveda as llavero
        return llavero.backend_texto()
    except Exception:  # noqa: BLE001
        return "llavero del sistema"


class Seccion:
    def __init__(self, win):
        self.win = win
        self.titulo = win.section("BÓVEDA")
        anclas = getattr(win, "anclas", None)
        if isinstance(anclas, dict):
            anclas["boveda"] = self.titulo
        win.lay.addWidget(label(f"Tus cuentas y tarjetas, cifradas en el {_donde()}. Artemis las escribe por ti solo en "
                                "el sitio que toca, sin ver los valores: ni el modelo de IA, ni los registros, ni su voz "
                                "los reciben. Nunca se los dictes.", "ff-caption", wrap=True))
        self.cuerpo, self.cl = box(True, 8)
        win.lay.addWidget(self.cuerpo)
        self.entries: dict[str, QLineEdit] = {}
        self.preguntar: Interruptor | None = None
        self.vista = 0  # changes with every view
        self.ver_lista()

    # ------------------------------------------------------------ plumbing
    def _clear(self) -> None:
        self.vista += 1
        for e in self.entries.values():
            e.clear()
        self.entries = {}
        self.preguntar = None
        while self.cl.count():
            it = self.cl.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

    def _add(self, w):
        self.cl.addWidget(w)
        return w

    def _fondo(self, fn, luego) -> None:
        """fn in a thread; luego(result, error) back on the interface thread, only if the same view is still shown (a
        slow list must not paint over the form he opened meanwhile)."""
        vista = self.vista

        def back(res, err):
            if self.vista != vista:
                return
            try:
                luego(res, err)
            except RuntimeError:  # the window was closed meanwhile
                pass

        def work():
            try:
                res, err = fn(), ""
            except ValueError as exc:
                res, err = None, str(exc)
            except Exception as exc:  # noqa: BLE001  (no details: they could carry a value)
                res, err = None, f"El llavero del sistema no respondió ({type(exc).__name__})."
            bucle.post(lambda: back(res, err))

        threading.Thread(target=work, daemon=True, name="aura-boveda").start()

    # ------------------------------------------------------------ list
    def ver_lista(self) -> None:
        self._clear()
        self.filas, self.fl = box(True, 8)
        self._add(self.filas)
        self.fl.addWidget(label("Cargando…", "ff-caption"))
        row, rl = box(False, 8, (0, 4, 0, 4))
        b1 = piezas.boton("Añadir cuenta", "ff-primary", lambda: self.ver_ficha("cuenta"))
        b2 = piezas.boton("Añadir tarjeta", "ff-secondary", lambda: self.ver_ficha("tarjeta"))
        rl.addWidget(b1)
        rl.addWidget(b2)
        rl.addStretch(1)
        self._add(row)
        self._fondo(lambda: boveda.lista(fresca=True), self._llenar)

    def _llenar(self, rows, err: str) -> None:
        while self.fl.count():
            w = self.fl.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        if err or not rows:
            self.fl.addWidget(label(err or "Todavía no hay nada guardado.", "ff-body", wrap=True))
        for m in rows or []:
            card, cl = box(False, 8, (10, 8, 10, 8), cls="ff-card")
            col, vl = box(True, 0)
            vl.addWidget(label(m["nombre"], "ff-body", wrap=True))
            regla = "pregunta siempre" if m["preguntar"] else "sin preguntar en modo normal ni automático"
            sub = " · ".join(x for x in (boveda.TIPOS.get(m["tipo"], m["tipo"]), m["pista"], ", ".join(m["sitios"]),
                                         regla) if x)
            vl.addWidget(label(sub, "ff-caption", wrap=True))
            cl.addWidget(col, 1)
            cambiar = piezas.link("Cambiar", lambda m=m: self.ver_ficha(m["tipo"], m))
            cambiar.setAccessibleName(f"Cambiar {m['nombre']}")
            quitar = piezas.link("Quitar", lambda m=m: self._quitar(m))
            quitar.setAccessibleName(f"Quitar {m['nombre']}")
            cl.addWidget(cambiar, 0, Qt.AlignmentFlag.AlignVCenter)
            cl.addWidget(quitar, 0, Qt.AlignmentFlag.AlignVCenter)
            self.fl.addWidget(card)

    def _quitar(self, m: dict) -> None:
        q = f"¿Quitar «{m['nombre']}» de la bóveda? Se borra del llavero para siempre."
        if CONFIRMAR is not None:
            ok = CONFIRMAR(q)
        else:
            ok = QMessageBox.question(self.win, "Bóveda de Artemis", q, QMessageBox.StandardButton.Cancel |
                                      QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Cancel) \
                == QMessageBox.StandardButton.Yes
        if ok:
            self._fondo(lambda: boveda.quitar(m["id"]), lambda _r, _e: self.ver_lista())

    # ------------------------------------------------------------ form
    def ver_ficha(self, tipo: str, m: dict | None = None) -> None:
        self._clear()
        self._add(label(("Cambiar " if m else "Añadir ") + tipo, "ff-headline"))
        for key, title, hint, secret in CAMPOS[tipo]:
            col, vl = box(True, 3)
            vl.addWidget(label(title, "ff-label"))
            field = QFrame()
            set_cls(field, "ff-field")
            field.setFixedHeight(34)
            fl = QHBoxLayout(field)
            fl.setContentsMargins(8, 0, 8, 0)
            e = QLineEdit()
            e.setFrame(False)
            e.setPlaceholderText("Guardado: escribe solo si quieres cambiarlo" if m and key not in
                                 ("nombre", "sitios") else hint)
            e.setAccessibleName(title)
            if secret:
                e.setEchoMode(QLineEdit.EchoMode.Password)
                ver = piezas.link("Mostrar", None)
                ver.setAccessibleName(f"Mostrar u ocultar {title}")

                def toggle(_c=False, e=e, ver=ver):
                    show = e.echoMode() == QLineEdit.EchoMode.Password
                    e.setEchoMode(QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password)
                    ver.setText("Ocultar" if show else "Mostrar")
                ver.clicked.connect(toggle)
                fl.addWidget(e, 1)
                fl.addWidget(ver, 0)
            else:
                fl.addWidget(e, 1)
            e.returnPressed.connect(lambda: self._guardar(tipo, m))
            vl.addWidget(field)
            self.entries[key] = e
            self._add(col)
        if m:
            self.entries["nombre"].setText(m["nombre"])
        if tipo == "cuenta":
            if m:
                self.entries["sitios"].setText(", ".join(m["sitios"]))
            self._add(label("Artemis solo escribirá esta cuenta en esos sitios (con https), en ninguno más.",
                            "ff-caption", wrap=True))
            row, rl = box(False, 12)
            rl.addWidget(label("Preguntarme siempre antes de usarla (banco, pagos…)", "ff-body", wrap=True), 1)
            self.preguntar = Interruptor(bool(m and m["preguntar"]))
            self.preguntar.setAccessibleName("Preguntarme siempre antes de usarla")
            rl.addWidget(self.preguntar, 0, Qt.AlignmentFlag.AlignVCenter)
            self._add(row)
        else:
            self._add(label("Artemis siempre te pedirá permiso antes de escribirla, diciéndote en qué sitio.",
                            "ff-caption", wrap=True))
        self.aviso = self._add(label("", "ff-body", wrap=True))
        row, rl = box(False, 8, (0, 4, 0, 4))
        self.b_guardar = piezas.boton("Guardar", "ff-primary", lambda: self._guardar(tipo, m))
        rl.addWidget(self.b_guardar)
        rl.addWidget(piezas.boton("Cancelar", "ff-secondary", self.ver_lista))
        rl.addStretch(1)
        self._add(row)
        self.entries["nombre"].setFocus()

    def _guardar(self, tipo: str, m: dict | None) -> None:
        if not self.b_guardar.isEnabled():
            return  # already saving (a double Intro)
        self.b_guardar.setEnabled(False)
        self.aviso.set_text("Guardando…")
        d = {k: e.text() for k, e in self.entries.items()}
        d["tipo"] = tipo
        if self.preguntar is not None:
            d["preguntar"] = self.preguntar.get_active()
        if m:
            d["id"] = m["id"]

        def done(_res, err):
            if err:
                self.b_guardar.setEnabled(True)
                self.aviso.set_text(err)
            else:
                self.ver_lista()  # clears the fields: the values leave the window at once
        self._fondo(lambda: boveda.guardar(d), done)


def seccion(win) -> Seccion:
    return Seccion(win)
