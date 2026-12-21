#!/bin/sh
# Aura en Linux: todo en un comando, sin sudo.
#
#   aura/install.sh               todo
#   aura/install.sh --interfaz    solo la interfaz Qt (pasar de GTK a Qt sin volver a bajar los modelos)
#
# Prepara el entorno local del oído (.venv con uv), la interfaz (Qt) sobre el Python del sistema, descarga los
# modelos que corren en este equipo (detección de voz y transcripción), crea el lanzador del menú y el .env de
# claves si falta.
# Necesita: uv (https://docs.astral.sh/uv/), curl y los paquetes del sistema
#   python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-wnck-3.0 gir1.2-atspi-2.0 gir1.2-keybinder-3.0
#   gir1.2-ayatanaappindicator3-0.1 pulseaudio-utils xdotool wmctrl libxcb-cursor0 (y 7zip: la puerta de ruido)
#
# La interfaz: un entorno propio, ~/.local/share/aura/ui-venv, hecho con el Python del sistema y
# --system-site-packages: ve PyGObject del sistema (GTK, Wnck, AT-SPI, Keybinder: los usan las manos de Aura y no se
# instalan con pip) y le suma PySide6 (Qt, la versión fijada en pyproject.toml). Así Qt y las herramientas de Linux
# viven en el mismo proceso y en el mismo bucle (el de Qt en X11 es el de GLib). Depende del Python del sistema, no
# del proyecto: por eso vive en la carpeta de datos y se rehace sola si ese Python cambia de versión.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
cd "$ROOT"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
MODELS="$DATA/aura/models"
UIVENV="$DATA/aura/ui-venv"
SOLO_INTERFAZ=""
[ "${1:-}" = "--interfaz" ] && SOLO_INTERFAZ=1

missing=""
/usr/bin/python3 -c 'import gi; gi.require_version("Gtk", "3.0"); gi.require_version("Wnck", "3.0"); gi.require_version("Atspi", "2.0"); gi.require_version("Keybinder", "3.0"); gi.require_version("AyatanaAppIndicator3", "0.1")' 2>/dev/null \
  || missing="$missing python3-gi gir1.2-gtk-3.0 gir1.2-wnck-3.0 gir1.2-atspi-2.0 gir1.2-keybinder-3.0 gir1.2-ayatanaappindicator3-0.1"
for b in parec xdotool wmctrl curl; do command -v "$b" >/dev/null 2>&1 || missing="$missing $b"; done
if [ -n "$missing" ]; then
  echo "Faltan paquetes del sistema:$missing"
  echo "Instálalos (por ejemplo: sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-wnck-3.0 gir1.2-atspi-2.0 gir1.2-keybinder-3.0 gir1.2-ayatanaappindicator3-0.1 pulseaudio-utils xdotool wmctrl libxcb-cursor0 curl) y vuelve a ejecutar este script."
  exit 1
fi
command -v uv >/dev/null 2>&1 || { echo "Falta uv: https://docs.astral.sh/uv/getting-started/installation/"; exit 1; }

echo "==> interfaz (Qt sobre el Python del sistema: $UIVENV)"
want="$(/usr/bin/python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
# the Python it was made with (its bin/python is a link to /usr/bin/python3, so ask its pyvenv.cfg, not it)
have="$(sed -n 's/^version\(_info\)\{0,1\} *= *\([0-9]*\.[0-9]*\).*/\2/p' "$UIVENV/pyvenv.cfg" 2>/dev/null | head -n 1)"
if [ "$have" != "$want" ] || [ ! -f "$UIVENV/pyvenv.cfg" ]; then
  rm -rf "$UIVENV"  # its own folder: made again for this system Python
  uv venv --quiet --no-project --python /usr/bin/python3 --system-site-packages "$UIVENV"
fi
pin="$(sed -n 's/^ *"\(pyside6-essentials==[^" ;]*\).*/\1/p' pyproject.toml | head -n 1)"
uv pip install --quiet --python "$UIVENV/bin/python" "${pin:-pyside6-essentials}"
"$UIVENV/bin/python" -c 'import gi, PySide6.QtWidgets' \
  || { echo "La interfaz no quedó lista (gi o PySide6 no se importan en $UIVENV)."; exit 1; }
# Qt's X11 plugin needs a few xcb libraries a desktop may not have (libxcb-cursor0 above all, since Qt 6.5)
qtdir="$("$UIVENV/bin/python" -c 'import os, PySide6; print(os.path.join(os.path.dirname(PySide6.__file__), "Qt"))')"
libs="$(ldd "$qtdir/plugins/platforms/libqxcb.so" "$qtdir/lib/libQt6XcbQpa.so.6" 2>/dev/null \
  | sed -n 's/^[[:space:]]*\([^ ]*\) => not found.*/\1/p' | sort -u)"
if [ -n "$libs" ]; then
  pkgs=""
  for l in $libs; do
    case "$l" in
      libxcb-cursor.so*) p=libxcb-cursor0 ;; libxkbcommon-x11.so*) p=libxkbcommon-x11-0 ;;
      libxcb-icccm.so*) p=libxcb-icccm4 ;; libxcb-keysyms.so*) p=libxcb-keysyms1 ;;
      libxcb-image.so*) p=libxcb-image0 ;; libxcb-render-util.so*) p=libxcb-render-util0 ;;
      libxcb-xkb.so*) p=libxcb-xkb1 ;; libxcb-shape.so*) p=libxcb-shape0 ;; libxcb-randr.so*) p=libxcb-randr0 ;;
      libxcb-xinput.so*) p=libxcb-xinput0 ;; libEGL.so*) p=libegl1 ;; libGL.so*) p=libgl1 ;;
      libfontconfig.so*) p=libfontconfig1 ;; *) p="$l" ;;
    esac
    pkgs="$pkgs $p"
  done
  echo "Qt no puede abrir ventanas en X11: faltan$pkgs"
  echo "Instálalos (sudo apt install$pkgs) y vuelve a ejecutar este script. Mientras tanto: AURA_UI=gtk."
  exit 1
fi
[ -n "$SOLO_INTERFAZ" ] && { echo "Listo: la interfaz Qt está en $UIVENV. Reinicia Aura: $HERE/restart_aura.sh"; exit 0; }

echo "==> entorno del oído (.venv)"
uv sync --quiet --python ">=3.12,<3.14"

echo "==> detección de voz (Silero VAD)"
mkdir -p "$MODELS/silero-vad"
[ -s "$MODELS/silero-vad/silero_vad.onnx" ] || curl -fsSL -o "$MODELS/silero-vad/silero_vad.onnx" \
  https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx

echo "==> transcripción en este equipo (Canary 180M)"
CANARY="$MODELS/canary-180m-flash"
mkdir -p "$CANARY"
for f in config.json vocab.txt encoder-model.int8.onnx decoder-model.int8.onnx; do
  [ -s "$CANARY/$f" ] || curl -fsSL -o "$CANARY/$f" "https://huggingface.co/istupakov/canary-180m-flash-onnx/resolve/main/$f"
done
# (the multilingual-e5-small embeddings download themselves at first start, ~135 MB)

echo "==> supresor de ruido (DeepFilterNet) y puerta de ruido (LSP) del micrófono"
# LADSPA plugins in $DATA/aura/ladspa, pinned releases (mic_chain.RELEASES); LSP comes as .7z (paquete 7zip)
/usr/bin/python3 "$HERE/mic_chain.py" instalar \
  || echo "No pude bajar los filtros del micrófono: Aura oye igual, sin supresor ni puerta. Reintenta: /usr/bin/python3 $HERE/mic_chain.py instalar"

echo "==> menú de aplicaciones"
ICONS="$DATA/icons/hicolor/scalable/apps"
APPS="$DATA/applications"
mkdir -p "$ICONS" "$APPS"
install -m 0644 "$HERE/aura_icon.svg" "$ICONS/aura.svg"
cat >"$APPS/aura.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Aura
GenericName=Asistente de voz
Comment=Le hablas y ella lo hace en tu escritorio
Exec=$HERE/restart_aura.sh
Icon=aura
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=false
EOF
update-desktop-database "$APPS" >/dev/null 2>&1 || true
[ -f .env ] || { cp .env.example .env; chmod 600 .env; }

echo
echo "Listo. Abre «Aura» desde el menú, o: $HERE/restart_aura.sh"
echo "Pon tus claves en $ROOT/.env (al menos DEEPSEEK_API_KEY y GEMINI_API_KEY)."
