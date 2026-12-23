"""Ajustes → CONECTORES (Qt): one row per service with its state and a Conectar / Desconectar button. Connecting runs
in a background thread (the window never freezes); the row shows the progress («Esperando tu permiso en el
navegador…», the GitHub code) and the result. Services connected with a personal key open the page where it is
made and show a hidden field to paste it (never read aloud, never through the model).

    from conectores import ajustes_qt
    ajustes_qt.seccion(win)    # win: ui_qt.ajustes.Ajustes (uses its section(), lay)
"""

from __future__ import annotations

import re
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLineEdit, QWidget

import bucle
from ui_qt import piezas
from ui_qt.piezas import box, label, set_cls

from . import boveda, nativos, nucleo
from .red import ErrorConector

ABRIR_URL = None  # tests: a function instead of the system browser
ELEGIR_CARPETA = None  # tests: a function instead of the folder dialog


def _abrir(url: str) -> None:
    if ABRIR_URL is not None:
        ABRIR_URL(url)
    else:
        QDesktopServices.openUrl(QUrl(url))


class Fila:
    def __init__(self, sec: "Seccion", svc: dict):
        self.sec, self.svc = sec, svc
        self.row, rl = box(False, 12)
        col, cl = box(True, 0)
        self.nombre = label(svc["nombre"], "ff-body", wrap=True)
        self.estado = label("", "ff-caption", wrap=True)
        cl.addWidget(self.nombre)
        cl.addWidget(self.estado)
        rl.addWidget(col, 1)
        self.boton = piezas.boton("Conectar", "ff-secondary", self._pulsar)
        self.boton.setAccessibleName(f"Conectar {svc['nombre']}")
        rl.addWidget(self.boton, 0, Qt.AlignmentFlag.AlignVCenter)
        sec.lay.addWidget(self.row)
        self.clave_box: QWidget | None = None  # the key field, built only when needed (Ajustes stays light)
        self.hilo: threading.Thread | None = None
        self.mensaje = ""
        self.pintar()

    def _campo_clave(self) -> None:
        """The field to paste a personal key, right under the row."""
        if self.clave_box is not None:
            return
        svc = self.svc
        self.clave_box = QWidget()
        kl = QHBoxLayout(self.clave_box)
        kl.setContentsMargins(0, 0, 0, 4)
        kl.setSpacing(8)
        field = QFrame()
        set_cls(field, "ff-field")
        field.setFixedHeight(34)
        fl = QHBoxLayout(field)
        fl.setContentsMargins(8, 0, 8, 0)
        self.clave = QLineEdit()
        self.clave.setFrame(False)
        self.clave.setEchoMode(QLineEdit.EchoMode.Password)
        self.clave.setPlaceholderText("Pega aquí la clave")
        self.clave.setAccessibleName(f"Clave de {svc['nombre']}")
        self.clave.returnPressed.connect(self._guardar_clave)
        fl.addWidget(self.clave, 1)
        kl.addWidget(field, 1)
        self.guardar = piezas.boton("Guardar", "ff-secondary", self._guardar_clave)
        self.guardar.setAccessibleName(f"Guardar la clave de {svc['nombre']}")
        kl.addWidget(self.guardar, 0)
        lay = self.sec.lay
        lay.insertWidget(lay.indexOf(self.row) + 1, self.clave_box)

    # ------------------------------------------------------------ state
    def pintar(self) -> None:
        svc = self.svc
        ocupado = self.hilo is not None and self.hilo.is_alive()
        con = nucleo.conectado(svc["id"])
        ok, _por = nucleo.disponible(svc)
        txt = self.mensaje or nucleo.texto_estado(svc)
        if not con and ok and not ocupado and not self.mensaje:
            txt = f"{txt} · {svc.get('puede', '')}".strip(" ·")
        self.estado.set_text(txt)
        if ocupado:
            self.boton.setText("Cancelar")
            self.boton.setEnabled(True)
        elif con:
            self.boton.setText("Desconectar")
            self.boton.setEnabled(True)
        elif ok:
            self.boton.setText("Conectar")
            self.boton.setEnabled(True)
        else:
            self.boton.setText("No disponible")
            self.boton.setEnabled(False)
        self.boton.setAccessibleName(f"{self.boton.text()} {svc['nombre']}")

    def _aviso(self, texto: str) -> None:
        def f():
            self.mensaje = texto
            m = re.search(r"código (\S+)", texto)
            if m:  # device flow (GitHub): the code is already on the clipboard, the user only pastes it
                cb = QGuiApplication.clipboard()
                if cb is not None:
                    cb.setText(m.group(1))
                self.mensaje = texto + " (ya está copiado: pégalo)"
            self.pintar()
        bucle.post(f)

    # ------------------------------------------------------------ actions
    def _pulsar(self) -> None:
        svc = self.svc
        if self.hilo is not None and self.hilo.is_alive():
            nucleo.cancelar_conexion(svc["id"])
            return
        if nucleo.conectado(svc["id"]):
            self._en_fondo(lambda: nucleo.desconectar(svc["id"]))
            return
        if nucleo.pide_clave(svc):
            if svc.get("clave_url"):
                _abrir(svc["clave_url"])
            self._campo_clave()
            self.clave_box.show()
            self.clave.setFocus()
            pasos = f" ({svc['clave_pasos']})" if svc.get("clave_pasos") else ""
            self.mensaje = (f"Crea la clave en la página que se abrió{pasos} y pégala aquí (se guarda en el "
                            f"{boveda.backend_texto()}).")
            self.pintar()
            return
        if svc.get("via") == "local":
            vs = nativos.obsidian_bovedas()
            carpeta = vs[0] if vs else ""
            if not carpeta:
                elegir = ELEGIR_CARPETA or (lambda: QFileDialog.getExistingDirectory(
                    self.row.window(), "Carpeta de tu bóveda de Obsidian", str(Path.home())))
                carpeta = elegir() or ""
                if not carpeta:
                    return
            self._en_fondo(lambda: nucleo.conectar(svc["id"], carpeta=carpeta))
            return
        self._en_fondo(lambda: nucleo.conectar(svc["id"], abrir=_abrir if ABRIR_URL else None, avisar=self._aviso))

    def _guardar_clave(self) -> None:
        clave = self.clave.text().strip()
        if not clave:
            return
        self.clave.clear()  # the key leaves the widget at once; only the keychain keeps it
        self.clave_box.hide()
        self._en_fondo(lambda: nucleo.conectar(self.svc["id"], clave=clave, avisar=self._aviso))

    def _en_fondo(self, fn) -> None:
        def run():
            try:
                msg = fn()
            except ErrorConector as e:
                msg = str(e)
            except Exception as e:  # noqa: BLE001  (no details: they could carry a token)
                msg = f"Falló: {type(e).__name__}"
            self._aviso(msg)
            bucle.post(lambda: setattr(self, "hilo", None) or self.pintar())
        self.mensaje = "Conectando…" if not nucleo.conectado(self.svc["id"]) else "Desconectando…"
        self.hilo = threading.Thread(target=run, daemon=True, name=f"aura-conector-{self.svc['id']}")
        self.hilo.start()
        self.pintar()


class Seccion:
    def __init__(self, win):
        self.win = win
        self.lay = win.lay
        self.filas: dict[str, Fila] = {}
        win.section("CONECTORES")
        self.lay.addWidget(label("Artemis usa estos servicios por su API, sin abrir el navegador. Pulsa Conectar y "
                                 "aprueba en la página del servicio. Lo que lea de ellos va solo al modelo de IA que "
                                 "elegiste, para hacer lo que le pides; BizzGrowth no lo recibe ni lo guarda. Los "
                                 f"permisos quedan solo en este equipo, en el {boveda.backend_texto()}. Enviar, borrar "
                                 "o pagar pasa siempre por tus modos de aprobación.", "ff-caption", wrap=True))
        grupo = None
        todos = nucleo.servicios()
        con = [s for s in todos if nucleo.conectado(s["id"])]
        libres = [s for s in todos if not nucleo.conectado(s["id"]) and nucleo.disponible(s)[0]]
        self.pendientes = [s for s in todos if s not in con and s not in libres]
        for g, lista in (("Conectados", con), ("Disponibles", libres)):
            for svc in lista:
                if g != grupo:
                    grupo = g
                    self.lay.addWidget(label(g, "ff-caption", wrap=True))
                self.filas[svc["id"]] = Fila(self, svc)
        if self.pendientes:  # no button to press yet: one line, not a row each
            self.lay.addWidget(label("Pendientes (lo que falta está en conectores/CATALOGO.md): " + ", ".join(
                s["nombre"] for s in self.pendientes) + ".", "ff-caption", wrap=True))


def seccion(win) -> Seccion:
    s = Seccion(win)
    win.conectores = s
    return s
