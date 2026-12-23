"""Her agents (Qt): who she sent to work (mejoras on her own code, encargos for him), with the name she gave each one,
and what each is doing, thinking, editing, asking and saying, and what she (or he, through her) tells it. He can
write to a working agent from here: it reaches the same session (mejoras.hablar), as when she does it.

    agentes.abrir(app)       # the tray's «Agentes», or «Artemis, enséñame tus agentes» (mejora accion=mostrar)

Read-only on the store, from a worker thread every 1.5 s while the window is shown (the interface thread never waits
for the disk); new events are appended, the view stays where he is reading unless he is at the bottom.
"""

from __future__ import annotations

import html
import json
import threading
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QTextBrowser, QVBoxLayout,
                               QWidget)

import bucle

from . import piezas, tema
from .piezas import box, label, set_cls

EVERY_MS = 1500
ACTIVOS = ("starting", "waiting", "running", "checking")
ESTADO = {"starting": "arrancando", "waiting": "en cola", "running": "trabajando", "checking": "comprobando",
          "done": "terminado", "failed": "falló", "reverted": "deshecho", "cancelled": "cancelado"}
# what each event is, as he reads it: (label, color of the theme)
TIPO = {"thinking": ("piensa", "ink2"), "text": ("dice", "ink"), "tool": ("usa", "ink3"), "tool_error": ("error", "#D9534F"),
        "file_edited": ("edita", "canopy"), "said": ("Artemis le dice", "sky"), "question": ("pregunta", "#D08A00"),
        "part": ("parte hecha", "canopy"), "started": ("empezó", "canopy"), "relaunched": ("sigue", "ink3"),
        "fallback": ("cambio", "#D08A00"), "checking": ("comprueba", "ink2"), "finished": ("terminó", "canopy"),
        "failed": ("falló", "#D9534F"), "restarting": ("reinicio", "ink3"), "cancelled": ("cancelado", "#D9534F"),
        "plan": ("plan", "ink3")}
RUIDO = {"system", "usage", "provider", "probe"}  # bookkeeping: not what it does


def nombre(r: dict) -> str:
    """The name she gave it (m1 for a mejora, e4 for an encargo) and who it is («Claude Code»)."""
    tag = ("m" if r.get("job", "mejora") == "mejora" else "e") + str(r["id"])
    try:
        import mejoras
        quien = mejoras.LABEL.get(r.get("provider") or "", r.get("provider") or "")
    except Exception:  # noqa: BLE001
        quien = r.get("provider") or ""
    return f"{tag} · {quien}" if quien else tag


def _hace(ts) -> str:
    try:
        s = max(0, time.time() - float(ts))
    except (TypeError, ValueError):
        return ""
    return f"hace {int(s)} s" if s < 60 else f"hace {int(s // 60)} min" if s < 3600 else f"hace {s / 3600:.1f} h"


def linea(ev: dict) -> str | None:
    """One event as a line of HTML, or None for bookkeeping."""
    try:
        d = json.loads(ev.get("data") or "{}") if not isinstance(ev.get("data"), dict) else ev["data"]
    except ValueError:
        d = {}
    k = d.get("ev")
    if k is None or k in RUIDO:
        return None
    txt = str(d.get("full") or d.get("question") or d.get("text") or ev.get("text") or "")
    if k == "tool":
        entrada = str(d.get("input") or "")
        txt = f"{d.get('tool') or ''} {entrada[:160]}".strip() or txt
    elif k == "file_edited":
        txt = str(d.get("path") or txt)
    nombre_t, color = TIPO.get(k, (k, "ink3"))
    hora = time.strftime("%H:%M:%S", time.localtime(float(ev.get("ts") or 0)))
    cuerpo = html.escape(txt[:1500]).replace("\n", "<br>")
    return (f"<div style='margin:3px 0'><span style='color:{tema.css('ink3')}'>{hora}</span> "
            f"<b style='color:{color if color.startswith('#') else tema.css(color)}'>{html.escape(nombre_t)}</b> "
            f"<span style='color:{tema.css('ink')}'>{cuerpo}</span></div>")


class Agentes(QWidget):
    def __init__(self, app):
        super().__init__(None)
        self.app = app
        self.setWindowTitle("Agentes de Artemis")
        self.setObjectName("aura-agentes")
        self.setWindowIcon(tema.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_cls(self, "ff-root")
        self.setStyleSheet(tema.qss())
        self.resize(900, 620)
        self.filas: list[dict] = []
        self.sel: dict | None = None
        self.ultimo = 0  # the last event id shown for the selected agent
        self.leyendo = False
        outer = QHBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(12)
        izq, il = box(True, 6)
        il.addWidget(label("Sus agentes", "ff-section"))
        self.lista = QListWidget()
        self.lista.setFrameShape(QFrame.Shape.NoFrame)
        self.lista.currentRowChanged.connect(self._elegir)
        il.addWidget(self.lista, 1)
        izq.setFixedWidth(280)
        outer.addWidget(izq)
        der, dl = box(True, 6)
        self.titulo = label("", "ff-title", wrap=True)
        self.que = label("", "ff-caption", wrap=True)
        dl.addWidget(self.titulo)
        dl.addWidget(self.que)
        self.vista = QTextBrowser()
        self.vista.setOpenExternalLinks(False)
        self.vista.setFrameShape(QFrame.Shape.NoFrame)
        dl.addWidget(self.vista, 1)
        fila, fl = box(False, 8)
        self.campo = QLineEdit()
        self.campo.setPlaceholderText("Escríbele a este agente (le llega en la misma sesión)…")
        self.campo.returnPressed.connect(self._enviar)
        fl.addWidget(self.campo, 1)
        self.boton = piezas.boton("Enviar", "ff-secondary", self._enviar)
        fl.addWidget(self.boton)
        dl.addWidget(fila)
        self.aviso = label("", "ff-caption", wrap=True)
        dl.addWidget(self.aviso)
        outer.addWidget(der, 1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._leer)
        self.timer.start(EVERY_MS)
        self._leer()

    # ---------------------------------------------------------------- data (worker thread -> interface thread)
    def _leer(self) -> None:
        if self.leyendo or not self.isVisible() and self.filas:
            return
        self.leyendo = True
        sel, desde = (dict(self.sel) if self.sel else None), self.ultimo

        def work():
            filas, evs = [], []
            try:
                import store
                filas = store.query("SELECT id, ts, job, state, provider, model, effort, reason, started, ended, cost_usd "
                                    "FROM improvements ORDER BY state IN ('starting', 'waiting', 'running', 'checking') DESC, id DESC "
                                    "LIMIT 40", fresh=False)  # the ones working first
                if sel:
                    evs = store.query("SELECT id, ts, kind, text, data FROM events WHERE task = ? AND id > ? "
                                      "ORDER BY id LIMIT 600", (f"{sel.get('job') or 'mejora'}:{sel['id']}", desde),
                                      fresh=False)
            except Exception:  # noqa: BLE001
                pass
            bucle.post(lambda: self._pintar(filas, sel, evs))

        threading.Thread(target=work, daemon=True, name="aura-agentes").start()

    def _pintar(self, filas: list[dict], sel: dict | None, evs: list[dict]) -> bool:
        self.leyendo = False
        try:
            self.isVisible()
        except RuntimeError:  # closed meanwhile
            return False
        if [(f["id"], f["state"]) for f in filas] != [(f["id"], f["state"]) for f in self.filas]:
            cur = self.sel["id"] if self.sel else None
            self.filas = filas
            self.lista.blockSignals(True)
            self.lista.clear()
            for f in filas:
                it = QListWidgetItem(f"{nombre(f)} — {ESTADO.get(f['state'], f['state'])}\n"
                                     f"{(f.get('reason') or '')[:70]}")
                it.setToolTip(f.get("reason") or "")
                self.lista.addItem(it)
            row = next((i for i, f in enumerate(filas) if f["id"] == cur), 0 if filas else -1)
            self.lista.setCurrentRow(row)
            self.lista.blockSignals(False)
            if self.sel is None and filas:
                self._elegir(row)
                return False
        if self.sel:
            f = next((x for x in self.filas if x["id"] == self.sel["id"]), self.sel)
            self.sel = f
            vivo = f.get("state") in ACTIVOS
            modelo = " ".join(x for x in (f.get("model") or "", f"esfuerzo {f['effort']}" if f.get("effort") else "") if x)
            coste = f" · {float(f['cost_usd']):.2f} US$" if f.get("cost_usd") else ""
            self.titulo.setText(f"{nombre(f)}  ·  {ESTADO.get(f['state'], f['state'])}  ·  {_hace(f.get('started') or f.get('ts'))}")
            self.que.setText(f"{'Mejora de su código' if (f.get('job') or 'mejora') == 'mejora' else 'Encargo'}"
                             f"{' · ' + modelo if modelo else ''}{coste}: {f.get('reason') or ''}")
            self.campo.setEnabled(vivo)
            self.boton.setEnabled(vivo)
        if sel and self.sel and sel["id"] == self.sel["id"] and evs:
            bar = self.vista.verticalScrollBar()
            abajo = bar.value() >= bar.maximum() - 4
            partes = [x for x in (linea(e) for e in evs) if x]
            if partes:
                self.vista.append("".join(partes))
            self.ultimo = max(self.ultimo, max(int(e["id"]) for e in evs))
            if abajo:
                bar.setValue(bar.maximum())
        return False

    def _elegir(self, row: int) -> None:
        if not (0 <= row < len(self.filas)):
            return
        self.sel, self.ultimo = self.filas[row], 0
        self.vista.clear()
        self.aviso.setText("")
        self._leer()

    # ---------------------------------------------------------------- he talks to it
    def _enviar(self) -> None:
        texto, f = self.campo.text().strip(), self.sel
        if not texto or not f:
            return
        self.campo.clear()
        self.aviso.setText("Enviando…")

        def work():
            try:
                import mejoras
                ok, msg = mejoras.hablar(f["id"], f"(de él) {texto}")
            except Exception as exc:  # noqa: BLE001
                ok, msg = False, f"No pude: {exc}"
            bucle.post(lambda: (self.aviso.setText(msg), False)[1])

        threading.Thread(target=work, daemon=True, name="aura-agentes-hablar").start()

    def closeEvent(self, ev) -> None:  # noqa: N802
        self.timer.stop()
        if getattr(self.app, "agentes_win", None) is self:
            self.app.agentes_win = None
        super().closeEvent(ev)


def abrir(app) -> Agentes:
    """The open window to the front, else a new one in the middle of the screen."""
    win = getattr(app, "agentes_win", None)
    if isinstance(win, Agentes):
        try:
            win.showNormal()
            win.raise_()
            win.activateWindow()
            return win
        except RuntimeError:
            pass
    win = Agentes(app)
    app.agentes_win = win
    from PySide6.QtGui import QGuiApplication
    scr = QGuiApplication.primaryScreen()
    if scr is not None:
        g = scr.availableGeometry()
        win.move(g.x() + (g.width() - win.width()) // 2, g.y() + (g.height() - win.height()) // 2)
    win.show()
    win.raise_()
    win.activateWindow()
    return win
