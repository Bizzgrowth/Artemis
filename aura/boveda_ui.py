"""The vault window: list, add, change and remove entries (boveda.py keeps them in the system keyring).

A saved secret is never shown again, only replaced: whatever this window displays could be read by any program that
reads the screen, Artemis included. The keyring may block (its unlock dialog), so it is only called from a thread.
"""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

import boveda  # noqa: E402
from popover import label, link  # noqa: E402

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


def _btn(text: str, cls: str, cb) -> Gtk.Button:
    b = Gtk.Button()
    b.add(label(text))
    b.get_style_context().add_class(cls)
    b.connect("clicked", lambda *_: cb())
    return b


class Ventana(Gtk.Window):
    def __init__(self, icon: str = "", on_close=None):
        super().__init__(title="Bóveda de Artemis")
        self.set_default_size(470, 560)
        self.set_position(Gtk.WindowPosition.CENTER)
        if icon:
            self.set_icon_from_file(icon)
        self.connect("destroy", lambda *_: (setattr(self, "vista", -1), on_close() if on_close else None))
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.get_style_context().add_class("au-pop")
        root.get_style_context().add_class("au-flat")
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.body.set_border_width(20)
        root.add(self.body)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.add(root)
        self.add(sc)
        self.entries: dict[str, Gtk.Entry] = {}
        self.vista = 0  # changes with every view
        self.ver_lista()

    # ------------------------------------------------------------ plumbing
    def _clear(self) -> None:
        self.vista += 1
        for e in self.entries.values():
            e.set_text("")
        self.entries = {}
        for c in self.body.get_children():
            c.destroy()

    def _fondo(self, fn, luego) -> None:
        """fn in a thread; luego(result, error) back on the GTK thread, only if the same view is still shown (a slow
        list must not paint over the form he opened meanwhile, and a save is never dropped because a list loads)."""
        vista = self.vista

        def back(res, err):
            if self.vista == vista:
                luego(res, err)
            return False

        def work():
            try:
                res, err = fn(), ""
            except ValueError as exc:
                res, err = None, str(exc)
            except Exception as exc:  # noqa: BLE001
                res, err = None, f"El llavero del sistema no respondió ({type(exc).__name__})."
            GLib.idle_add(back, res, err)

        threading.Thread(target=work, daemon=True, name="aura-boveda").start()

    def _add(self, w, top: int = 0):
        w.set_margin_top(top)
        self.body.pack_start(w, False, False, 0)
        return w

    # ------------------------------------------------------------ list
    def ver_lista(self) -> None:
        self._clear()
        self._add(label("Tus cuentas y tarjetas", "au-headline"))
        self._add(label("Se guardan cifradas en el llavero de tu sistema. Artemis las escribe por ti solo en el sitio "
                        "que toca, sin ver los valores.", "au-caption", wrap=True))
        self.filas = self._add(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8), 4)
        row = Gtk.Box(spacing=8)
        row.pack_start(_btn("Añadir cuenta", "au-primary", lambda: self.ver_ficha("cuenta")), False, False, 0)
        row.pack_start(_btn("Añadir tarjeta", "au-secondary", lambda: self.ver_ficha("tarjeta")), False, False, 0)
        self._add(row, 6)
        self.show_all()
        self._fondo(lambda: boveda.lista(fresca=True), self._llenar)

    def _llenar(self, rows, err: str) -> None:
        for c in self.filas.get_children():
            c.destroy()
        if err or not rows:
            self.filas.pack_start(label(err or "Todavía no hay nada guardado.", "au-body", wrap=True), False, False, 0)
        for m in rows or []:
            card = Gtk.Box(spacing=8)
            card.get_style_context().add_class("au-card")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            col.pack_start(label(m["nombre"], "au-body", wrap=True), False, False, 0)
            regla = "pregunta siempre" if m["preguntar"] else "sin preguntar en modo normal"
            sub = " · ".join(x for x in (boveda.TIPOS[m["tipo"]], m["pista"], ", ".join(m["sitios"]), regla) if x)
            col.pack_start(label(sub, "au-caption", wrap=True), False, False, 0)
            card.pack_start(col, True, True, 0)
            card.pack_end(link("Quitar", lambda m=m: self._quitar(m)), False, False, 0)
            card.pack_end(link("Cambiar", lambda m=m: self.ver_ficha(m["tipo"], m)), False, False, 0)
            self.filas.pack_start(card, False, False, 0)
        self.filas.show_all()

    def _quitar(self, m: dict) -> None:
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.NONE, text=f"¿Quitar «{m['nombre']}» de la bóveda?")
        d.format_secondary_text("Se borra del llavero para siempre.")
        d.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Quitar", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)

        def resp(dlg, r):
            dlg.destroy()
            if r == Gtk.ResponseType.OK:
                self._fondo(lambda: boveda.quitar(m["id"]), lambda _r, _e: self.ver_lista())
        d.connect("response", resp)
        d.show()

    # ------------------------------------------------------------ form
    def ver_ficha(self, tipo: str, m: dict | None = None) -> None:
        self._clear()
        self._add(label(("Cambiar " if m else "Añadir ") + tipo, "au-headline"))
        for key, title, hint, secret in CAMPOS[tipo]:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            box.pack_start(label(title, "au-label"), False, False, 0)
            e = Gtk.Entry()
            e.set_placeholder_text("Guardado: escribe solo si quieres cambiarlo" if m and key not in
                                   ("nombre", "sitios") else hint)
            e.get_accessible().set_name(title)
            if secret:
                e.set_visibility(False)
                e.set_input_purpose(Gtk.InputPurpose.PASSWORD)
                e.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "view-reveal-symbolic")
                e.set_icon_tooltip_text(Gtk.EntryIconPosition.SECONDARY, "Mostrar u ocultar")
                e.connect("icon-press", lambda w, *_: w.set_visibility(not w.get_visibility()))
            e.connect("activate", lambda *_: self._guardar(tipo, m))
            box.pack_start(e, False, False, 0)
            self.entries[key] = e
            self._add(box)
        self.preguntar = None
        if m:
            self.entries["nombre"].set_text(m["nombre"])
        if tipo == "cuenta":
            if m:
                self.entries["sitios"].set_text(", ".join(m["sitios"]))
            self._add(label("Artemis solo escribirá esta cuenta en esos sitios, en ninguno más.", "au-caption", wrap=True))
            row = Gtk.Box(spacing=12)
            row.pack_start(label("Preguntarme siempre antes de usarla (banco, pagos…)", "au-body", wrap=True),
                           True, True, 0)
            self.preguntar = Gtk.Switch()
            self.preguntar.set_valign(Gtk.Align.CENTER)
            self.preguntar.set_active(bool(m and m["preguntar"]))
            row.pack_end(self.preguntar, False, False, 0)
            self._add(row)
        else:
            self._add(label("Artemis siempre te pedirá permiso antes de escribirla, diciéndote en qué sitio.",
                            "au-caption", wrap=True))
        self.aviso = self._add(label("", "au-body", wrap=True))
        row = Gtk.Box(spacing=8)
        self.b_guardar = _btn("Guardar", "au-primary", lambda: self._guardar(tipo, m))
        row.pack_start(self.b_guardar, False, False, 0)
        row.pack_start(_btn("Cancelar", "au-secondary", self.ver_lista), False, False, 0)
        self._add(row, 4)
        self.show_all()
        self.entries["nombre"].grab_focus()

    def _guardar(self, tipo: str, m: dict | None) -> None:
        if not self.b_guardar.get_sensitive():
            return  # already saving (a double Enter)
        self.b_guardar.set_sensitive(False)
        self.aviso.set_text("Guardando…")
        d = {k: e.get_text() for k, e in self.entries.items()}
        d["tipo"] = tipo
        if self.preguntar is not None:
            d["preguntar"] = self.preguntar.get_active()
        if m:
            d["id"] = m["id"]

        def done(_res, err):
            if err:
                self.b_guardar.set_sensitive(True)
                self.aviso.set_text(err)
            else:
                self.ver_lista()
        self._fondo(lambda: boveda.guardar(d), done)


_win: Ventana | None = None


def abrir(icon: str = "") -> bool:
    """Open the window or bring it forward (GTK thread)."""
    global _win

    def closed():
        global _win
        _win = None
    if _win is None:
        _win = Ventana(icon, closed)
    _win.present()
    return False
