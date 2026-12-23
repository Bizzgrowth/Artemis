"""Render the panel's conversation feed (Tú / Artemis / Omitido) on a test display: python3 tests/snap_feed.py out.png"""
import os, sys, time
os.environ.setdefault("NO_AT_BRIDGE", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gdk
import popover

css = Gtk.CssProvider(); css.load_from_data(popover.CSS.encode())
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
fake = type("F", (), {})()
fake.recent_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
fake.recent_box = Gtk.Box()
win = Gtk.Window(); win.set_default_size(380, 10)
root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); root.get_style_context().add_class("ff-root")
root.get_style_context().add_class("ff-pop"); root.set_border_width(14)
root.pack_start(popover.label("Conversación", "ff-section"), False, False, 0); root.pack_start(fake.recent_list, False, False, 0)
win.add(root)
now = time.time()
popover.Popover.set_feed(fake, [
    {"who": "aura", "text": "Sí: estás en Netflix con From abierto en el reproductor.", "at": now - 20},
    {"who": "omit", "text": "Dursando y bailando.", "why": "semantic", "at": now - 60},
    {"who": "tu", "text": "Okay, Artemis, vamos a mi Netflix, vamos a ver mi serie de From.", "at": now - 90},
])
assert len(fake.recent_list.get_children()) == 3
win.show_all()
out = sys.argv[1] if len(sys.argv) > 1 else "feed.png"
def snap():
    w = win.get_window(); W, H = w.get_width(), w.get_height()
    Gdk.pixbuf_get_from_window(w, 0, 0, W, H).savev(out, "png", [], [])
    print(out, W, H); Gtk.main_quit()
GLib.timeout_add(700, snap); Gtk.main()
