"""La app de prueba del banco: ventanas Qt que solo existen para que Artemis las maneje.

Ventanas (títulos fijos, todos con «de prueba»):
    formulario   «Formulario de prueba»: nombre, correo, ciudad, casilla, Guardar, contador, tareas, pedido,
                 y botones que abren las demás ventanas
    calculadora  «Calculadora de prueba»: pantalla (se puede escribir «12+30» e Intro) y botones 0-9 + - × ÷ = C
    notas        «Notas de prueba»: un texto y «Guardar nota»
    ventana2     «Ventana de prueba 2»: una etiqueta
    visor        «Visor de prueba: <archivo>»: muestra un archivo de la carpeta de pruebas (lo abre el banco)

Habla con el banco por archivos en --dir:
    estado.json   todo su estado (lo escribe en cada cambio; es lo que miran los verificadores)
    ordenes.txt   una orden por línea: «mostrar <ventana>», «abrir_archivo <ruta>», «salir»
Las ventanas se muestran sin quitar el foco (WA_ShowWithoutActivating) y son pequeñas.

Uso: python app_prueba.py --dir CARPETA [--ventanas formulario,calculadora] [--x 40 --y 40]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from PySide6 import QtCore, QtWidgets

TITULOS = {"formulario": "Formulario de prueba", "calculadora": "Calculadora de prueba", "notas": "Notas de prueba",
           "ventana2": "Ventana de prueba 2", "visor": "Visor de prueba"}
TAREAS = ["Comprar pan", "Llamar a Dayanne", "Enviar el informe", "Revisar el correo"]
CIUDADES = ["Bogotá", "Medellín", "Cali", "Barranquilla"]
PEDIDO = "48213"


class App:
    def __init__(self, carpeta: Path, ventanas: list[str], x: int, y: int):
        self.dir = carpeta
        self.estado_f = carpeta / "estado.json"
        self.ordenes_f = carpeta / "ordenes.txt"
        self.ordenes_off = self.ordenes_f.stat().st_size if self.ordenes_f.exists() else 0
        self.x, self.y = x, y
        self.w: dict[str, QtWidgets.QWidget] = {}
        self.abiertas: dict[str, bool] = {k: False for k in TITULOS}
        self.datos = {"guardado": None, "contador": 0, "calc_historial": [], "nota_guardada": None,
                      "visor_archivo": "", "visor_texto": ""}
        self._ultimo = ""
        self._crear()
        for v in ventanas:
            if v in self.w:
                self.mostrar(v)
        t = QtCore.QTimer()
        t.setInterval(150)
        t.timeout.connect(self._tick)
        t.start()
        self.timer = t
        self.guardar_estado()

    # ---------------------------------------------------------------- ventanas
    def _ventana(self, clave: str, ancho: int, alto: int) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        w.setWindowTitle(TITULOS[clave])
        w.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
        w.resize(ancho, alto)
        w.closeEvent = lambda ev, k=clave: self._cerrada(k, ev)
        self.w[clave] = w
        return w

    def _crear(self) -> None:
        # formulario
        f = self._ventana("formulario", 420, 560)
        lay = QtWidgets.QFormLayout(f)
        self.nombre = QtWidgets.QLineEdit()
        self.nombre.setAccessibleName("Nombre")
        self.correo = QtWidgets.QLineEdit()
        self.correo.setAccessibleName("Correo")
        self.correo.setText("banco@prueba.test")
        self.ciudad = QtWidgets.QComboBox()
        self.ciudad.setEditable(True)
        self.ciudad.addItems(CIUDADES)
        self.ciudad.setAccessibleName("Ciudad")
        self.acepto = QtWidgets.QCheckBox("Acepto las condiciones")
        self.guardar = QtWidgets.QPushButton("Guardar")
        self.estado_lbl = QtWidgets.QLabel("Estado: sin guardar")
        self.pedido = QtWidgets.QLabel(f"Pedido nº {PEDIDO}")
        self.sumar = QtWidgets.QPushButton("Sumar uno")
        self.contador = QtWidgets.QLabel("Contador: 0")
        self.tareas = QtWidgets.QListWidget()
        self.tareas.setAccessibleName("Tareas pendientes")
        self.tareas.addItems(TAREAS)
        self.tareas.itemSelectionChanged.connect(self.guardar_estado)
        self.tareas.setMaximumHeight(110)
        self.borrar = QtWidgets.QPushButton("Borrar tarea seleccionada")
        b_calc = QtWidgets.QPushButton("Abrir calculadora")
        b_notas = QtWidgets.QPushButton("Abrir notas")
        b_v2 = QtWidgets.QPushButton("Abrir ventana 2")
        lay.addRow("Nombre", self.nombre)
        lay.addRow("Correo", self.correo)
        lay.addRow("Ciudad", self.ciudad)
        lay.addRow(self.acepto)
        lay.addRow(self.guardar, self.estado_lbl)
        lay.addRow(self.pedido)
        lay.addRow(self.sumar, self.contador)
        lay.addRow(QtWidgets.QLabel("Tareas pendientes"))
        lay.addRow(self.tareas)
        lay.addRow(self.borrar)
        lay.addRow(b_calc)
        lay.addRow(b_notas)
        lay.addRow(b_v2)
        self.guardar.clicked.connect(self._guardar)
        self.sumar.clicked.connect(self._sumar)
        self.borrar.clicked.connect(self._borrar)
        b_calc.clicked.connect(lambda: self.mostrar("calculadora", activar=True))
        b_notas.clicked.connect(lambda: self.mostrar("notas", activar=True))
        b_v2.clicked.connect(lambda: self.mostrar("ventana2", activar=True))
        for s in (self.nombre.textChanged, self.correo.textChanged, self.ciudad.currentTextChanged,
                  self.acepto.toggled):
            s.connect(lambda *_: self.guardar_estado())

        # calculadora
        c = self._ventana("calculadora", 280, 320)
        g = QtWidgets.QGridLayout(c)
        self.pantalla = QtWidgets.QLineEdit("0")
        self.pantalla.setAccessibleName("Pantalla")
        self.pantalla.returnPressed.connect(self._calcular)
        self.pantalla.textChanged.connect(lambda *_: self.guardar_estado())
        g.addWidget(self.pantalla, 0, 0, 1, 4)
        botones = [("7", "7"), ("8", "8"), ("9", "9"), ("÷", "Dividir"),
                   ("4", "4"), ("5", "5"), ("6", "6"), ("×", "Multiplicar"),
                   ("1", "1"), ("2", "2"), ("3", "3"), ("−", "Restar"),
                   ("0", "0"), ("C", "Borrar"), ("=", "Igual"), ("+", "Sumar")]
        for i, (txt, nombre) in enumerate(botones):
            b = QtWidgets.QPushButton(txt)
            b.setAccessibleName(nombre)
            b.clicked.connect(lambda _=False, t=txt: self._tecla(t))
            g.addWidget(b, 1 + i // 4, i % 4)

        # notas
        n = self._ventana("notas", 380, 300)
        v = QtWidgets.QVBoxLayout(n)
        self.nota = QtWidgets.QPlainTextEdit()
        self.nota.setAccessibleName("Texto de la nota")
        self.nota.textChanged.connect(self.guardar_estado)
        b = QtWidgets.QPushButton("Guardar nota")
        b.clicked.connect(self._guardar_nota)
        v.addWidget(self.nota)
        v.addWidget(b)

        # ventana 2
        w2 = self._ventana("ventana2", 300, 140)
        QtWidgets.QVBoxLayout(w2).addWidget(QtWidgets.QLabel("Soy la ventana de prueba 2."))

        # visor
        vi = self._ventana("visor", 460, 320)
        self.visor = QtWidgets.QPlainTextEdit()
        self.visor.setReadOnly(True)
        self.visor.setAccessibleName("Contenido del archivo")
        QtWidgets.QVBoxLayout(vi).addWidget(self.visor)

    def mostrar(self, clave: str, activar: bool = False) -> None:
        w = self.w[clave]
        if not self.abiertas[clave]:
            k = list(TITULOS).index(clave)
            w.move(self.x + 36 * k, self.y + 30 * k)
        self.abiertas[clave] = True
        if w.isMinimized():
            w.showNormal()
        w.show()
        if activar:  # pulsado desde otra ventana de prueba: la nueva va delante, como en una app normal
            w.raise_()
            w.activateWindow()
        self.guardar_estado()

    def _cerrada(self, clave: str, ev) -> None:
        self.abiertas[clave] = False
        ev.accept()
        QtCore.QTimer.singleShot(0, self.guardar_estado)

    # ---------------------------------------------------------------- acciones
    def _guardar(self) -> None:
        self.datos["guardado"] = {"nombre": self.nombre.text(), "correo": self.correo.text(),
                                  "ciudad": self.ciudad.currentText(), "acepto": self.acepto.isChecked(),
                                  "ts": time.time()}
        self.estado_lbl.setText(f"Guardado: {self.nombre.text() or '(sin nombre)'}")
        self.guardar_estado()

    def _sumar(self) -> None:
        self.datos["contador"] += 1
        self.contador.setText(f"Contador: {self.datos['contador']}")
        self.guardar_estado()

    def _borrar(self) -> None:
        for it in self.tareas.selectedItems():
            self.tareas.takeItem(self.tareas.row(it))
        self.guardar_estado()

    def _tecla(self, t: str) -> None:
        cur = self.pantalla.text()
        if t == "C":
            self.pantalla.setText("0")
        elif t == "=":
            self._calcular()
        else:
            self.pantalla.setText(t if cur in ("0", "Error") and t.isdigit() else cur + t)

    def _calcular(self) -> None:
        expr = self.pantalla.text()
        e = expr.replace("×", "*").replace("x", "*").replace("X", "*").replace("÷", "/").replace("−", "-") \
            .replace(",", ".").replace(" ", "")
        if not re.fullmatch(r"[0-9.+\-*/()]+", e or "x"):
            self.pantalla.setText("Error")
            return
        try:
            val = eval(e, {"__builtins__": {}}, {})  # noqa: S307 - solo dígitos y operadores (comprobado arriba)
        except Exception:  # noqa: BLE001
            self.pantalla.setText("Error")
            return
        txt = str(int(val)) if float(val).is_integer() else f"{val:.6g}"
        self.datos["calc_historial"].append(f"{expr} = {txt}")
        self.pantalla.setText(txt)

    def _guardar_nota(self) -> None:
        self.datos["nota_guardada"] = self.nota.toPlainText()
        self.guardar_estado()

    def abrir_archivo(self, ruta: str) -> None:
        p = Path(ruta)
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            txt = f"(no se pudo leer: {exc})"
        self.visor.setPlainText(txt)
        self.w["visor"].setWindowTitle(f"{TITULOS['visor']}: {p.name}")
        self.datos["visor_archivo"] = str(p)
        self.datos["visor_texto"] = txt[:300]
        self.mostrar("visor", activar=True)

    # ---------------------------------------------------------------- estado y órdenes
    def estado(self) -> dict:
        ventanas = {}
        for k, w in self.w.items():
            g = w.frameGeometry()
            ventanas[k] = {"abierta": self.abiertas[k] and w.isVisible(), "titulo": w.windowTitle(),
                           "minimizada": w.isMinimized(), "maximizada": w.isMaximized() or w.isFullScreen(),
                           "activa": w.isActiveWindow(), "geom": [g.x(), g.y(), g.width(), g.height()]}
        scr = QtWidgets.QApplication.primaryScreen().availableGeometry()
        return {"pid": os.getpid(), "listo": True, "ventanas": ventanas,
                "pantalla_util": [scr.x(), scr.y(), scr.width(), scr.height()],
                "formulario": {"nombre": self.nombre.text(), "correo": self.correo.text(),
                               "ciudad": self.ciudad.currentText(), "acepto": self.acepto.isChecked(),
                               "guardado": self.datos["guardado"], "contador": self.datos["contador"],
                               "tareas": [self.tareas.item(i).text() for i in range(self.tareas.count())],
                               "tarea_seleccionada": [it.text() for it in self.tareas.selectedItems()],
                               "pedido": PEDIDO},
                "calculadora": {"pantalla": self.pantalla.text(), "historial": self.datos["calc_historial"]},
                "notas": {"texto": self.nota.toPlainText(), "guardada": self.datos["nota_guardada"]},
                "visor": {"archivo": self.datos["visor_archivo"], "texto": self.datos["visor_texto"]}}

    def guardar_estado(self) -> None:
        txt = json.dumps(self.estado(), ensure_ascii=False, sort_keys=True)
        if txt == self._ultimo:
            return
        self._ultimo = txt
        tmp = self.estado_f.with_suffix(".tmp")
        tmp.write_text(txt, encoding="utf-8")
        for _ in range(20):  # Windows: el banco puede estar leyéndolo justo ahora
            try:
                os.replace(tmp, self.estado_f)
                return
            except PermissionError:
                time.sleep(0.02)

    def _tick(self) -> None:
        try:
            if self.ordenes_f.exists() and self.ordenes_f.stat().st_size > self.ordenes_off:
                with open(self.ordenes_f, "rb") as fh:
                    fh.seek(self.ordenes_off)
                    datos = fh.read()
                completo = datos[:datos.rfind(b"\n") + 1]
                self.ordenes_off += len(completo)
                for linea in completo.decode("utf-8", "replace").splitlines():
                    self._orden(linea.strip())
        except OSError:
            pass
        self.guardar_estado()  # ventanas movidas, minimizadas, delante...: solo escribe si algo cambió

    def _orden(self, linea: str) -> None:
        cmd, _, arg = linea.partition(" ")
        if cmd == "mostrar" and arg in self.w:
            self.mostrar(arg, activar=True)
        elif cmd == "abrir_archivo" and arg:
            self.abrir_archivo(arg)
        elif cmd == "salir":
            QtWidgets.QApplication.quit()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--ventanas", default="formulario")
    ap.add_argument("--x", type=int, default=40)
    ap.add_argument("--y", type=int, default=40)
    a = ap.parse_args()
    qapp = QtWidgets.QApplication(sys.argv[:1])
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setApplicationName("app_prueba")
    app = App(Path(a.dir), [v for v in a.ventanas.split(",") if v], a.x, a.y)  # noqa: F841 (vive con qapp)
    QtCore.QTimer.singleShot(15 * 60 * 1000, qapp.quit)  # nunca se queda colgada
    return qapp.exec()


if __name__ == "__main__":
    sys.exit(main())
