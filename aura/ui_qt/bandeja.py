"""Artemis's tray icon (Qt): left click opens her panel, right click shows the short menu (Abrir Artemis, Hablar,
Detener, the three modes as radio items, Ajustes, Salir). Same items and app calls as aura_app._tray_menu (GTK).

    tray = Bandeja(app)       # sets app.mode_items (get_active/set_active, what app.set_modo uses)
    tray.set_status(busy)     # True / False, or AppIndicator's ACTIVE / ATTENTION: the busy icon and tooltip
"""

from __future__ import annotations

from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import tema

DEFAULT_MODES = ("manual", "normal", "auto")
MODE_LABELS = {"manual": "Modo manual (pregunta todo)", "normal": "Modo normal (pregunta lo sensible)",
               "auto": "Modo automático (casi no pregunta)"}


class ModeItem:
    """A mode radio item with GTK's RadioMenuItem API (get_active / set_active)."""

    def __init__(self, action: QAction):
        self.action = action

    def get_active(self) -> bool:
        return self.action.isChecked()

    def set_active(self, on: bool) -> None:
        self.action.setChecked(bool(on))


class Bandeja:
    def __init__(self, app, modes=None):
        self.app = app
        self.icons = {False: tema.tray_icon(False), True: tema.tray_icon(True)}
        self.busy = False
        self.icon = QSystemTrayIcon(self.icons[False])
        self.icon.setToolTip("Artemis")
        self.menu = QMenu()
        self.menu.setStyleSheet(tema.qss())
        self.menu.setObjectName("aura-bandeja")
        if modes is None:
            try:
                from .ajustes import _mod
                modes = getattr(_mod(app, "tasks_mod", "tasks", load=True), "MODES", DEFAULT_MODES)
            except Exception:  # noqa: BLE001
                modes = DEFAULT_MODES
        labels = dict(MODE_LABELS)
        own = getattr(type(app), "MODE_LABELS", None)  # aura_app.App.MODE_LABELS
        if isinstance(own, dict):
            labels.update(own)
        self.actions: dict[str, QAction] = {}
        for text, fn in (("Abrir Artemis", lambda: app.pop.toggle()), ("Hablar (Ctrl+Espacio)", lambda: app.talk()),
                         ("Detener", lambda: app.stop_all()), ("Agentes", lambda: app.open_agentes()),
                         (None, None), ("MODOS", None), (None, None),
                         ("Ajustes", lambda: app.open_settings()), ("Salir", lambda: app.quit())):
            if text is None:
                self.menu.addSeparator()
                continue
            if text == "MODOS":
                self._modes(modes, labels)
                continue
            act = self.menu.addAction(text)
            act.triggered.connect(lambda _c=False, f=fn: f())
            self.actions[text] = act
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self.icon.show()

    def _modes(self, modes, labels) -> None:
        self.group = QActionGroup(self.menu)
        self.group.setExclusive(True)
        self.mode_items: dict[str, ModeItem] = {}
        try:
            current = self.app.engine.mode()
        except Exception:  # noqa: BLE001
            current = None
        for m in modes:
            act = QAction(labels.get(m, m), self.menu)
            act.setCheckable(True)
            act.setChecked(current == m)
            self.group.addAction(act)
            act.toggled.connect(lambda on, mm=m: on and self.app.set_modo(mm))
            self.menu.addAction(act)
            self.mode_items[m] = ModeItem(act)
        self.app.mode_items = self.mode_items

    def _activated(self, reason) -> None:
        if reason != QSystemTrayIcon.ActivationReason.Trigger:
            return
        pop = getattr(self.app, "pop", None)
        if pop is not None:
            pop.tray_rect = self.icon.geometry()
        click = getattr(self.app, "_tray_click", None)
        if callable(click):
            click()  # the click that hid the panel (focus out) must not reopen it at once
        elif pop is not None:
            pop.toggle()

    def set_status(self, status) -> None:
        busy = status if isinstance(status, bool) else "ATTENTION" in str(status).upper()
        if busy != self.busy:
            self.busy = busy
            self.icon.setIcon(self.icons[busy])
            self.icon.setToolTip("Artemis trabajando" if busy else "Artemis")

    @staticmethod
    def available() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def hide(self) -> None:
        self.icon.hide()
