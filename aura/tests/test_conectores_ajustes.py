"""Ajustes → CONECTORES (Qt, offscreen: nothing appears on screen): one row per service, Conectar runs in the
background (the window keeps answering), the row shows the progress and the result, a personal key is pasted in a
hidden field and leaves the widget at once, Desconectar, Obsidian's folder, accessible names all distinct.
Uses the fake authorization/MCP/REST server of test_conectores (127.0.0.1 only; no browser, no real account).

Run: .venv\\Scripts\\python.exe aura\\tests\\test_conectores_ajustes.py   (skips if PySide6 is missing)"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
if sys.platform == "win32" and not os.environ.get("QT_QPA_FONTDIR"):
    os.environ["QT_QPA_FONTDIR"] = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
try:
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
except ImportError:
    print("SKIP: PySide6 no está instalado")
    sys.exit(0)

import test_conectores as T  # noqa: E402  (fake server, temp folders, test catalogue; its tests do not run)

QAPP = QApplication.instance() or QApplication(sys.argv[:1])
import bucle  # noqa: E402

bucle.usar_qt()
from conectores import ajustes_qt, boveda, nativos, nucleo  # noqa: E402
from ui_qt import interfaz, piezas, tema  # noqa: E402

check = T.check


def pump(ms: int = 50) -> None:
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QAPP.processEvents()
        time.sleep(0.005)


def esperar(cond, s: float = 20.0) -> bool:
    end = time.monotonic() + s
    while time.monotonic() < end:
        QAPP.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


class Host(QWidget):
    """What ajustes.Ajustes gives the section: section() and lay."""

    def __init__(self):
        super().__init__()
        self.setStyleSheet(tema.qss())
        self.lay = QVBoxLayout(self)
        self.titulos = []

    def section(self, t):
        self.titulos.append(t)
        lb = piezas.label(t, "ff-section")
        self.lay.addWidget(lb)
        return lb


def main() -> None:
    abiertas = []
    ajustes_qt.ABRIR_URL = lambda url: (abiertas.append(url), T.navegador(url) if url.startswith(T.B + "/authorize")
                                        else None)
    nucleo.ABRIR = lambda url: None
    host = Host()
    sec = ajustes_qt.seccion(host)
    host.resize(520, 900)
    host.show()
    pump(80)
    check("ajustes: section CONECTORES", host.titulos == ["CONECTORES"])
    pend = {s["id"] for s in sec.pendientes}
    check("ajustes: one row per service that can be connected, the rest named in one line",
          set(sec.filas) | pend == {s["id"] for s in nucleo.servicios()} and not set(sec.filas) & pend,
          f"{len(sec.filas)} filas, {len(pend)} pendientes")
    gm = sec.filas["gmail"]
    check("ajustes: Gmail (Google app configured) → Conectar", gm.boton.text() == "Conectar"
          and gm.boton.isEnabled())
    textos = [w.get_text() for w in host.findChildren(piezas.Etiqueta)]
    check("ajustes: Outlook (no Microsoft app yet) and Keep listed as pending", "outlook" in pend and "gkeep" in pend
          and any("Pendientes" in t and "Outlook (correo)" in t and "Google Keep" in t for t in textos))
    rows = interfaz.controles(host)
    labels = [r["label"] for r in rows]
    check("ajustes: every control named and distinct", len(labels) == len(set(labels)) and "(sin nombre)" not in labels,
          str([x for x in labels if labels.count(x) > 1][:4]))

    # OAuth + DCR in the background: the click returns at once, the row follows the progress
    f = sec.filas["falso_mcp"]
    t0 = time.monotonic()
    f.boton.click()
    dt_click = time.monotonic() - t0
    check("ajustes: Conectar returns at once (background thread)", dt_click < 0.3, f"{dt_click:.3f}s")
    check("ajustes: while connecting the button is Cancelar", f.boton.text() == "Cancelar")
    ok = esperar(lambda: nucleo.conectado("falso_mcp") and f.hilo is None)
    pump(50)
    check("ajustes: connected → Desconectar, row says so", ok and f.boton.text() == "Desconectar" and
          "conectado" in f.estado.get_text().lower(), f.estado.get_text())
    check("ajustes: the consent page went to the (fake) browser", any("/authorize" in u for u in abiertas))
    f.boton.click()
    ok = esperar(lambda: not nucleo.conectado("falso_mcp") and f.hilo is None)
    pump(50)
    check("ajustes: Desconectar → Conectar again", ok and f.boton.text() == "Conectar", f.estado.get_text())

    # a personal key: the page opens, a hidden field appears, the key leaves the widget at once
    r = sec.filas["render"]
    r.boton.click()
    pump(30)
    check("ajustes: key service opens the page where the key is made", abiertas[-1] == nucleo.servicio("render")["clave_url"])
    check("ajustes: key field shown, password echo", r.clave_box.isVisibleTo(host) and
          r.clave.echoMode() == r.clave.EchoMode.Password)
    r.clave.setText("clave-buena")
    r.guardar.click()
    check("ajustes: the key is cleared from the field at once", r.clave.text() == "" and not r.clave_box.isVisibleTo(host))
    ok = esperar(lambda: nucleo.conectado("render") and r.hilo is None)
    pump(50)
    check("ajustes: key checked and connected", ok and r.boton.text() == "Desconectar", r.estado.get_text())
    check("ajustes: the key is in the vault, not in the state file", boveda.leer_json("render") is not None and
          "clave-buena" not in (Path(os.environ["AURA_CONECTORES_DIR"]) / "conectores.json").read_text("utf-8"))
    r.boton.click()
    esperar(lambda: not nucleo.conectado("render") and r.hilo is None)

    # Obsidian: no vault known → the folder picker (here a function)
    v = Path(tempfile.mkdtemp()) / "Notas"
    v.mkdir()
    nativos.obsidian_bovedas = lambda: []
    ajustes_qt.ELEGIR_CARPETA = lambda: str(v)
    o = sec.filas["obsidian"]
    o.boton.click()
    ok = esperar(lambda: nucleo.conectado("obsidian") and o.hilo is None)
    check("ajustes: Obsidian connects to the chosen folder", ok and nucleo._st("obsidian").get("carpeta") == str(v))
    o.boton.click()
    esperar(lambda: not nucleo.conectado("obsidian") and o.hilo is None)

    # a refusal shows the reason in the row
    T.S["auth_mode"] = "deny"
    f.boton.click()
    esperar(lambda: f.hilo is None)
    pump(50)
    check("ajustes: a refusal is shown in the row", "Cancelaste" in f.estado.get_text() and f.boton.text() == "Conectar",
          f.estado.get_text())
    T.S["auth_mode"] = "ok"
    # the real Ajustes window builds this section
    src = (HERE.parent / "ui_qt" / "ajustes.py").read_text("utf-8")
    check("ajustes.py: builds the CONECTORES section (and never breaks without it)",
          "ajustes_qt.seccion(self)" in src and "conectores no disponibles" in src)
    host.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        check(f"main raised {type(exc).__name__}: {exc}", False)
    T.SRV.shutdown()
    print("FAILS:", T.FAILS)
    sys.exit(1 if T.FAILS else 0)
