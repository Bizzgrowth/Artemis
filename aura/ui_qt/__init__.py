"""Artemis's interface in Qt (PySide6): the same widgets as the GTK ones, for Linux, Windows and macOS.

    popover.Popover(app)            the command box (tray menu window)       (popover.py)
    gota.Companion(on_confirm, on_stop)   the Drop near the pointer           (companion.py)
    ondas.Hud()                     voice waves at the top centre              (hud.py)
    dibujo.get() -> Overlay         full-screen drawing layer: draw()/clear()  (overlay.py)
    aprobacion.ApprovalCard(on_answer)                                         (aura_app.ApprovalCard)
    ajustes.abrir(app) / Ajustes(app)   the Ajustes window                     (aura_app.open_settings)
    bandeja.Bandeja(app)            tray icon + menu with the modes            (aura_app._build_tray)
    atajo.registrar(fn)             global Ctrl+Space (Windows; X11: Keybinder)  (Keybinder)
    interfaz                        her own menu/Ajustes as a tool             (aura_ui.py)

Everything here runs on the interface thread; other threads hop with bucle.post(fn) (call bucle.usar_qt() right
after creating the QApplication)."""

from __future__ import annotations

import sys
from pathlib import Path

_AURA = str(Path(__file__).resolve().parent.parent)
if _AURA not in sys.path:  # theme.py, bucle.py live next to this package
    sys.path.insert(0, _AURA)
