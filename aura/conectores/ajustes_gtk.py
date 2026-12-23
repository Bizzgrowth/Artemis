"""The Conectores window (GTK): one row per service with its state and Conectar / Desconectar.

Connecting, the keyring and the disk run in threads; the row shows the progress («Esperando tu permiso en el
navegador…», GitHub's code, already copied) and the result. A personal key is pasted in a hidden field that is
emptied at once: only the keyring keeps it. GTK thread only: abrir(icon, sid)."""

from __future__ import annotations

import re
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from popover import label  # noqa: E402

from . import boveda, nativos, nucleo  # noqa: E402
from .red import ErrorConector  # noqa: E402

ABRIR_URL = None  # tests: a function instead of the system browser


def _btn(text: str, cb, cls: str = "au-secondary") -> Gtk.Button:
    b = Gtk.Button()
    b.add(label(text))
    b.get_style_context().add_class(cls)
    b.set_valign(Gtk.Align.CENTER)
    b.connect("clicked", lambda *_: cb())
    return b


def _navegador(url: str) -> None:
    threading.Thread(target=ABRIR_URL or nucleo.ABRIR, args=(url,), daemon=True, name="aura-abrir-url").start()


class Fila(Gtk.Box):
    def __init__(self, win: "Ventana", svc: dict):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.win, self.svc = win, svc
        self.hilo: threading.Thread | None = None
        self.mensaje = ""
        self.entrada: Gtk.Entry | None = None
        self.get_style_context().add_class("au-card")
        row = Gtk.Box(spacing=8)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.pack_start(label(svc["nombre"], "au-body", wrap=True), False, False, 0)
        self.estado = label("", "au-caption", wrap=True)
        col.pack_start(self.estado, False, False, 0)
        row.pack_start(col, True, True, 0)
        self.boton = _btn("Conectar", self.pulsar)
        row.pack_end(self.boton, False, False, 0)
        self.pack_start(row, False, False, 0)
        self.pintar()

    def ocupado(self) -> bool:
        return self.hilo is not None and self.hilo.is_alive()

    def pintar(self) -> None:
        svc, con = self.svc, nucleo.conectado(self.svc["id"])
        ok, _por = nucleo.disponible(svc)
        txt = self.mensaje or nucleo.texto_estado(svc)
        if ok and not con and not self.mensaje:
            txt = svc.get("puede") or txt
        self.estado.set_text(txt[:1].upper() + txt[1:])
        accion = ("Cancelar" if self.ocupado() else "Desconectar" if con else "Conectar" if ok else "Importar archivo")
        self.boton.get_child().set_text(accion)
        self.boton.get_accessible().set_name(f"{accion} {svc['nombre']}")

    def _aviso(self, texto: str) -> None:
        def f():
            self.mensaje = texto
            m = re.search(r"código (\S+)", texto)
            if m and self.win.viva:  # GitHub: he only has to paste it
                Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(m.group(1), -1)
                self.mensaje = texto + " (ya está copiado: pégalo)"
            if self.win.viva:
                self.pintar()
            return False
        GLib.idle_add(f)

    def pulsar(self) -> None:
        svc = self.svc
        if self.ocupado():
            nucleo.cancelar_conexion(svc["id"])
        elif nucleo.conectado(svc["id"]):
            self._fondo("Desconectando…", lambda: nucleo.desconectar(svc["id"]))
        elif not nucleo.disponible(svc)[0]:
            self.win.importar()
        elif nucleo.pide_clave(svc):
            if svc.get("clave_url"):
                _navegador(svc["clave_url"])
            self.pedir_clave()
        elif svc.get("via") == "local":
            carpetas = nativos.obsidian_bovedas()
            carpeta = carpetas[0] if carpetas else self.win.elegir("Carpeta de tus notas de Obsidian", carpeta=True)
            if carpeta:
                self._fondo("Conectando…", lambda: nucleo.conectar(svc["id"], carpeta=carpeta))
        else:
            self._fondo("Conectando…", lambda: nucleo.conectar(svc["id"], abrir=ABRIR_URL, avisar=self._aviso))

    def pedir_clave(self) -> None:
        if self.entrada is None:
            box = Gtk.Box(spacing=8)
            e = self.entrada = Gtk.Entry()
            e.set_visibility(False)
            e.set_input_purpose(Gtk.InputPurpose.PASSWORD)
            e.set_placeholder_text("Pega aquí la clave")
            e.get_accessible().set_name(f"Clave de {self.svc['nombre']}")
            e.connect("activate", lambda *_: self._guardar_clave())
            box.pack_start(e, True, True, 0)
            b = _btn("Guardar", self._guardar_clave, "au-primary")
            b.get_accessible().set_name(f"Guardar la clave de {self.svc['nombre']}")
            box.pack_end(b, False, False, 0)
            self.caja = box
            self.pack_start(box, False, False, 0)
        pasos = f" ({self.svc['clave_pasos']})" if self.svc.get("clave_pasos") else ""
        self.mensaje = f"Crea la clave en la página que se abre{pasos} y pégala aquí."
        self.pintar()
        self.caja.show_all()
        self.entrada.grab_focus()

    def _guardar_clave(self) -> None:
        clave = self.entrada.get_text().strip()
        self.entrada.set_text("")
        if clave and not self.ocupado():
            self.caja.hide()
            self._fondo("Comprobando la clave…", lambda: nucleo.conectar(self.svc["id"], clave=clave,
                                                                         avisar=self._aviso))

    def _fondo(self, texto: str, fn) -> None:
        def run():
            try:
                msg = fn()
            except ErrorConector as e:
                msg = str(e)
            except Exception as e:  # noqa: BLE001  (no details: they could carry a token)
                msg = f"Falló: {type(e).__name__}"

            def fin():
                self.hilo = None
                self.mensaje = "" if nucleo.conectado(self.svc["id"]) else msg
                self.win.aviso.hide()
                if self.win.viva:
                    self.pintar()
                return False
            GLib.idle_add(fin)
        self.mensaje = texto
        self.hilo = threading.Thread(target=run, daemon=True, name=f"aura-conector-{self.svc['id']}")
        self.hilo.start()
        self.pintar()


class FilaCuenta(Fila):
    """All the services of one account (Google, Microsoft) with a single consent."""

    def __init__(self, win: "Ventana", pid: str):
        self.pid = pid
        self.todos = nucleo.de_cuenta(pid)
        super().__init__(win, {"id": pid, "nombre": f"{nucleo.proveedor(pid).get('nombre', pid)} completo"})

    def pintar(self) -> None:
        con = [s for s in self.todos if nucleo.conectado(s["id"])]
        ok, por = nucleo.disponible(self.todos[0])
        nombres = ", ".join(s["nombre"].replace("Google ", "") for s in self.todos)
        self.estado.set_text(self.mensaje or (por if not ok else f"{nombres}. Un solo permiso para todo."))
        self.accion = ("Cancelar" if self.ocupado() else "Importar archivo" if not ok else
                       "Desconectar" if len(con) == len(self.todos) else "Conectar todo")
        self.boton.get_child().set_text(self.accion)
        self.boton.get_accessible().set_name(f"{self.accion} {self.svc['nombre']}")

    def pulsar(self) -> None:
        if self.ocupado():
            nucleo.cancelar_conexion(self.pid)
        elif self.accion == "Importar archivo":
            self.win.importar()
        elif self.accion == "Desconectar":
            self._fondo("Desconectando…", lambda: nucleo.desconectar_cuenta(self.pid))
        else:
            self._fondo("Conectando…", lambda: nucleo.conectar_cuenta(self.pid, abrir=ABRIR_URL, avisar=self._aviso))


class Ventana(Gtk.Window):
    def __init__(self, icon: str = ""):
        super().__init__(title="Conectores de Artemis")
        self.viva = True
        self.set_default_size(520, 680)
        self.set_position(Gtk.WindowPosition.CENTER)
        if icon:
            self.set_icon_from_file(icon)
        self.connect("destroy", self._cerrada)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.get_style_context().add_class("au-pop")
        root.get_style_context().add_class("au-flat")
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.body.set_border_width(20)
        root.add(self.body)
        self.sc = Gtk.ScrolledWindow()
        self.sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sc.add(root)
        self.add(self.sc)
        self._add(label("Conectores", "au-headline"))
        self.intro = self._add(label("", "au-caption", wrap=True))
        self._intro("llavero de tu sistema")
        threading.Thread(target=self._almacen, daemon=True, name="aura-conectores-llavero").start()
        self.buscar = Gtk.SearchEntry()
        self.buscar.set_placeholder_text("Buscar un servicio")
        self.buscar.get_accessible().set_name("Buscar un servicio")
        self.buscar.connect("search-changed", lambda *_: self._filtrar())
        self._add(self.buscar)
        self.aviso = self._add(label("", "au-body", wrap=True))
        self.aviso.set_no_show_all(True)
        self.filas: dict[str, Fila] = {}
        self.lista = self._add(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8))
        self.llenar()
        nucleo.AL_CAMBIAR.append(self._cambio)  # connected or disconnected by voice while the window is open
        self.show_all()

    def _cambio(self) -> None:
        def f():
            if self.viva:
                for fila in self.filas.values():
                    fila.pintar()
            return False
        GLib.idle_add(f)

    def _cerrada(self, *_a) -> None:
        self.viva = False
        if self._cambio in nucleo.AL_CAMBIAR:
            nucleo.AL_CAMBIAR.remove(self._cambio)
        for f in self.filas.values():
            if f.ocupado():
                nucleo.cancelar_conexion(f.svc["id"])

    def _add(self, w):
        self.body.pack_start(w, False, False, 0)
        return w

    def _intro(self, donde: str) -> bool:
        if self.viva:
            self.intro.set_text("Artemis usa estos servicios directamente, sin abrir el navegador. Pulsa Conectar y acepta "
                                "en la página del servicio. Lo que lea va solo al modelo de IA que elegiste. Los "
                                f"permisos se guardan solo en este equipo: {donde}.")
        return False

    def _almacen(self) -> None:
        GLib.idle_add(self._intro, boveda.backend_texto())  # the keyring may block: never on the GTK thread

    def llenar(self) -> None:
        for c in self.lista.get_children():
            c.destroy()
        self.filas.clear()
        todos = nucleo.servicios()
        con = [s for s in todos if nucleo.conectado(s["id"])]
        libres = [s for s in todos if s not in con and nucleo.disponible(s)[0]]
        cuentas = [p for p in dict.fromkeys(s.get("proveedor") for s in todos if s.get("via") == "oauth")
                   if len(nucleo.de_cuenta(p)) > 1 and (nucleo.proveedor(p).get("registrada")
                                                        or nucleo.disponible(nucleo.de_cuenta(p)[0])[0])]
        self.grupos = []
        for titulo, svcs in (("CUENTAS", cuentas), ("CONECTADOS", con), ("DISPONIBLES", libres)):
            if not svcs:
                continue
            t = label(titulo, "au-section", wrap=True)
            self.lista.pack_start(t, False, False, 0)
            filas = []
            for s in svcs:
                f = Fila(self, s) if isinstance(s, dict) else FilaCuenta(self, s)
                self.filas[f.svc["id"]] = f
                self.lista.pack_start(f, False, False, 0)
                filas.append(f)
            self.grupos.append((t, filas))
        otros = [s["nombre"] for s in todos if s["id"] not in self.filas and s.get("proveedor") not in cuentas]
        if otros:
            self.lista.pack_start(label("Todavía no se pueden conectar: " + ", ".join(otros) + ".", "au-caption",
                                        wrap=True), False, False, 4)
        self.lista.show_all()

    def _filtrar(self) -> None:
        q = nucleo._fold(self.buscar.get_text())
        for t, filas in self.grupos:
            vistas = 0
            for f in filas:
                s = f.svc
                hijos = [s, *getattr(f, "todos", [])]
                ok = not q or q in nucleo._fold(" ".join(y for x in hijos for y in (
                    x["nombre"], x.get("grupo") or "", *(x.get("alias") or []))))
                f.set_visible(ok)
                vistas += ok
            t.set_visible(bool(vistas))

    def elegir(self, titulo: str, carpeta: bool = False) -> str:
        d = Gtk.FileChooserNative.new(titulo, self, Gtk.FileChooserAction.SELECT_FOLDER if carpeta else
                                      Gtk.FileChooserAction.OPEN, "Elegir", "Cancelar")
        r = d.run()
        ruta = d.get_filename() if r == Gtk.ResponseType.ACCEPT else ""
        d.destroy()
        return ruta or ""

    def importar(self, ruta: str = "") -> None:
        ruta = ruta or self.elegir("Archivo de la app: conectores_clientes.json o el que descarga Google")
        if not ruta:
            return
        try:
            msg = nucleo.importar_clientes(ruta)
        except ErrorConector as e:
            msg = str(e)
        self.llenar()
        self.aviso.set_text(msg)
        self.aviso.show()

    def ir_a(self, sid: str) -> None:
        f = self.filas.get(sid) or self.filas.get((nucleo.servicio(sid) or {}).get("proveedor"))
        if f is None:
            return
        if not isinstance(f, FilaCuenta) and not nucleo.conectado(sid) and nucleo.disponible(f.svc)[0] and nucleo.pide_clave(f.svc):
            f.pedir_clave()

        def subir():
            if self.viva:
                self.sc.get_vadjustment().set_value(max(0, f.translate_coordinates(self.lista, 0, 0)[1]
                                                        + self.lista.get_allocation().y - 40))
            return False
        GLib.timeout_add(150, subir)


_win: Ventana | None = None


def abrir(icon: str = "", sid: str = "") -> bool:
    """Open the window or bring it forward, at a service if given (GTK thread)."""
    global _win
    if _win is None or not _win.viva:
        _win = Ventana(icon)
    _win.present()
    if sid:
        _win.ir_a(sid)
    return False
