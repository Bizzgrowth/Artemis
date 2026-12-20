#!/bin/sh
# Aura en Linux: todo en un comando, sin sudo.
#
#   aura/install.sh
#
# Prepara el entorno local del oído (.venv con uv), descarga los modelos que corren en este equipo (detección de
# voz y transcripción), crea el lanzador del menú y el .env de claves si falta.
# Necesita: uv (https://docs.astral.sh/uv/), curl y los paquetes del sistema
#   python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-wnck-3.0 gir1.2-atspi-2.0 gir1.2-keybinder-3.0
#   gir1.2-ayatanaappindicator3-0.1 pulseaudio-utils xdotool wmctrl
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
cd "$ROOT"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
MODELS="$DATA/aura/models"

missing=""
/usr/bin/python3 -c 'import gi; gi.require_version("Gtk", "3.0"); gi.require_version("Wnck", "3.0"); gi.require_version("Atspi", "2.0"); gi.require_version("Keybinder", "3.0"); gi.require_version("AyatanaAppIndicator3", "0.1")' 2>/dev/null \
  || missing="$missing python3-gi gir1.2-gtk-3.0 gir1.2-wnck-3.0 gir1.2-atspi-2.0 gir1.2-keybinder-3.0 gir1.2-ayatanaappindicator3-0.1"
for b in parec xdotool wmctrl curl; do command -v "$b" >/dev/null 2>&1 || missing="$missing $b"; done
if [ -n "$missing" ]; then
  echo "Faltan paquetes del sistema:$missing"
  echo "Instálalos (por ejemplo: sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-wnck-3.0 gir1.2-atspi-2.0 gir1.2-keybinder-3.0 gir1.2-ayatanaappindicator3-0.1 pulseaudio-utils xdotool wmctrl curl) y vuelve a ejecutar este script."
  exit 1
fi
command -v uv >/dev/null 2>&1 || { echo "Falta uv: https://docs.astral.sh/uv/getting-started/installation/"; exit 1; }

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
