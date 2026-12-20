"""Render the approval card on a test display (DISPLAY=:91) to a PNG: python3 tests/snap_approval.py out.png"""
import os, sys
os.environ.setdefault("NO_AT_BRIDGE", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gdk
import popover
from aura_app import ApprovalCard

class _App:  # popover only needs to load its CSS
    pass

css = Gtk.CssProvider(); css.load_from_data(popover.CSS.encode())
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
card = ApprovalCard(lambda ok, always: None)
card.show_for("Navegador: pulsar «Página del Pin Artificial Intelligence Face View»",
              "cuentas, contraseñas o inicio de sesión", True, 28)
out = sys.argv[1] if len(sys.argv) > 1 else "approval.png"
def snap():
    w = card.get_window(); W, H = w.get_width(), w.get_height()
    Gdk.pixbuf_get_from_window(w, 0, 0, W, H).savev(out, "png", [], [])
    print(out, W, H); Gtk.main_quit()
GLib.timeout_add(700, snap); Gtk.main()
