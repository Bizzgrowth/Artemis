#!/bin/sh
<<<<<<< nuestro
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
=======
# Aura for Linux: everything she needs, in one command.
#
#   aura/install.sh               installs (your user only, no sudo) and says what the system still lacks
#   aura/install.sh --sistema     also installs the missing system packages (asks for your password)
#   aura/install.sh --comprobar   changes nothing: only says what is missing
#
# It builds the Python environment (.venv), downloads the voice models from their public source and checks their
# SHA-256, adds Aura to the applications menu, and connects the browsers. Running it again only does what is missing.
>>>>>>> linux
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
cd "$ROOT"
<<<<<<< nuestro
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
=======
MODE="${1:-}"
case "$MODE" in ""|--sistema|--comprobar) ;; *) echo "Uso: $0 [--sistema|--comprobar]" >&2; exit 2 ;; esac
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
MISSING=0
say() { printf '%s\n' "$*"; }

# ------------------------------------------------------------------ system packages
say "==> Sistema"
NEED=""
lacks_gi() { ! /usr/bin/python3 -c "import gi; gi.require_version('$1', '$2')" >/dev/null 2>&1; }
want() { NEED="$NEED $1"; }     # name in Debian/Ubuntu/Mint; translated below for the others
[ -x /usr/bin/python3 ] || want python3
/usr/bin/python3 -c "import gi, cairo" >/dev/null 2>&1 || want python3-gi-cairo
/usr/bin/python3 -c "import numpy" >/dev/null 2>&1 || want python3-numpy
lacks_gi Gtk 3.0 && want gir1.2-gtk-3.0
lacks_gi Wnck 3.0 && want gir1.2-wnck-3.0
lacks_gi Atspi 2.0 && want gir1.2-atspi-2.0
lacks_gi Secret 1 && want gir1.2-secret-1
lacks_gi Keybinder 3.0 && want gir1.2-keybinder-3.0
{ lacks_gi AyatanaAppIndicator3 0.1 && lacks_gi XApp 1.0; } && want gir1.2-ayatanaappindicator3-0.1
command -v xdotool >/dev/null 2>&1 || want xdotool
command -v setxkbmap >/dev/null 2>&1 || want x11-xkb-utils
command -v xprop >/dev/null 2>&1 || want x11-utils
command -v parec >/dev/null 2>&1 || want pulseaudio-utils
command -v notify-send >/dev/null 2>&1 || want libnotify-bin
command -v curl >/dev/null 2>&1 || want curl
if [ -n "$NEED" ]; then
  if command -v apt-get >/dev/null 2>&1; then
    CMD="apt-get install -y$NEED"
  elif command -v dnf >/dev/null 2>&1; then
    CMD="dnf install -y python3-gobject python3-cairo python3-numpy gtk3 libwnck3 at-spi2-core libsecret keybinder3 libayatana-appindicator-gtk3 xdotool setxkbmap xprop pulseaudio-utils libnotify curl"
  elif command -v pacman >/dev/null 2>&1; then
    CMD="pacman -S --needed --noconfirm python-gobject python-cairo python-numpy gtk3 libwnck3 at-spi2-core libsecret libkeybinder3 libayatana-appindicator xdotool xorg-setxkbmap xorg-xprop libpulse libnotify curl"
  elif command -v zypper >/dev/null 2>&1; then
    CMD="zypper install -y python3-gobject python3-cairo python3-numpy typelib-1_0-Gtk-3_0 typelib-1_0-Wnck-3_0 typelib-1_0-Atspi-2_0 typelib-1_0-Secret-1 typelib-1_0-Keybinder-3_0 xdotool setxkbmap xprop pulseaudio-utils libnotify-tools curl"
  else
    CMD=""
  fi
  say "    Falta:$NEED"
  if [ "$MODE" = "--sistema" ] && [ -n "$CMD" ]; then
    # shellcheck disable=SC2086
    sudo $CMD
  else
    MISSING=1
    [ -n "$CMD" ] && say "    Instálalo con:  sudo $CMD" || say "    Instala esos paquetes con el gestor de tu sistema."
  fi
else
  say "    completo"
fi
[ "${XDG_SESSION_TYPE:-x11}" = "wayland" ] && say "    Aviso: tu sesión es Wayland. Aura maneja el escritorio por X11: entra eligiendo una sesión «Xorg»."

# ------------------------------------------------------------------ sound priority
# Without it PipeWire loses blocks of voice when the machine is loaded (polkit refuses it to remote main sessions).
if ! /usr/bin/python3 "$HERE/prioridad.py" >/dev/null 2>&1; then
  if id -nG "$(id -un)" | grep -qw pipewire; then
    say "    Sonido: la prioridad ya está concedida; empieza cuando vuelvas a iniciar sesión."
  elif getent group pipewire >/dev/null; then
    if [ "$MODE" = "--sistema" ]; then
      sudo usermod -aG pipewire "$(id -un)" && say "    Sonido: prioridad concedida; empieza cuando vuelvas a iniciar sesión."
    else
      say "    Aviso: el sonido corre sin prioridad y con la máquina cargada se pierden trozos de voz."
      say "    Se arregla con:  $0 --sistema"
    fi
  fi
fi

# ------------------------------------------------------------------ python environment
say "==> Entorno de Python (.venv)"
if [ -x .venv/bin/python ] && .venv/bin/python -c "import numpy, onnxruntime, onnx_asr, rapidocr" >/dev/null 2>&1; then
  say "    completo"
elif [ "$MODE" = "--comprobar" ]; then
  MISSING=1; say "    falta"
else
  if command -v uv >/dev/null 2>&1; then
    uv sync --quiet --python ">=3.12,<3.14"  # the exact versions of uv.lock
  else
    /usr/bin/python3 -c 'import sys; sys.exit(not (3, 12) <= sys.version_info[:2] < (3, 14))' \
      || { say "    Hace falta Python 3.12 o 3.13, o «uv» (https://docs.astral.sh/uv/), que lo consigue solo."; exit 1; }
    [ -x .venv/bin/python ] || /usr/bin/python3 -m venv .venv
    /usr/bin/python3 -c 'import tomllib; print("\n".join(tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"]))' \
      | .venv/bin/python -m pip install --quiet -r /dev/stdin
  fi
  say "    instalado"
fi

# ------------------------------------------------------------------ models (public, checked)
say "==> Modelos de voz y memoria (unos 720 MB, una sola vez; funcionan sin conexión)"
HF=https://huggingface.co
model() {  # <folder> <file> <url> <sha256>
  F="$1/$2"
  if [ -s "$F" ]; then return 0; fi
  if [ "$MODE" = "--comprobar" ]; then MISSING=1; say "    falta $2"; return 0; fi
  mkdir -p "$1"
  say "    bajando $2"
  curl -fL --retry 3 -C - --progress-bar -o "$F.part" "$3"
  if [ -n "$4" ] && [ "$(sha256sum "$F.part" | cut -d' ' -f1)" != "$4" ]; then
    rm -f "$F.part"; say "    $2 llegó dañado o cambiado: no lo uso. Vuelve a intentarlo."; exit 1
  fi
  mv "$F.part" "$F"
}
EAR="$HOME/.local/share/aura/models"
C="$HF/istupakov/canary-180m-flash-onnx/resolve/main"
model "$EAR/canary-180m-flash" config.json "$C/config.json" ""
model "$EAR/canary-180m-flash" vocab.txt "$C/vocab.txt" ""
model "$EAR/canary-180m-flash" decoder-model.mix.onnx "$C/decoder-model.int8.onnx" ee46ef52e0c998483814808e6fac5e7bb004e1356aadd478b237fb15798fc5bd
model "$EAR/canary-180m-flash" encoder-model.mix.onnx "$C/encoder-model.onnx" 26bb3b5d51019dc52ab2896204e39544b1df38612c36a9f653db44380fa37bff
model "$EAR/silero-vad" silero_vad.onnx "$HF/istupakov/silero-vad-onnx/resolve/main/silero_vad.onnx" f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31
E5="$HOME/.local/share/aura/models/multilingual-e5-small"
model "$E5" model_quantized.onnx "$HF/Xenova/multilingual-e5-small/resolve/main/onnx/model_quantized.onnx" f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193
model "$E5" tokenizer.json "$HF/Xenova/multilingual-e5-small/resolve/main/tokenizer.json" ""
[ "$MODE" = "--comprobar" ] || say "    listos"

# ------------------------------------------------------------------ menu, browsers, keys
if [ "$MODE" != "--comprobar" ]; then
  say "==> Menú de aplicaciones y navegadores"
  mkdir -p "$DATA/icons/hicolor/scalable/apps" "$DATA/applications"
  install -m 0644 "$HERE/aura_icon.svg" "$DATA/icons/hicolor/scalable/apps/aura.svg"
  cat >"$DATA/applications/aura.desktop" <<EOF
>>>>>>> linux
[Desktop Entry]
Type=Application
Name=Aura
GenericName=Asistente de voz
<<<<<<< nuestro
Comment=Le hablas y ella lo hace en tu escritorio
Exec=$HERE/restart_aura.sh
=======
GenericName[en]=Voice assistant
Comment=Háblale y lo hace en tu computadora
Comment[en]=Talk to her and she does it on your computer
Exec="$HERE/restart_aura.sh"
>>>>>>> linux
Icon=aura
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=false
EOF
  update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
  /usr/bin/python3 "$HERE/browser_build.py" >/dev/null 2>&1 || say "    No pude preparar la extensión del navegador: vuelve a ejecutar esto."
  /usr/bin/python3 "$HERE/browser_install.py" 2>&1 | sed 's/^/    /' || true
  say "==> Filtros del micrófono (supresor de ruido y puerta)"
  /usr/bin/python3 "$HERE/mic_chain.py" instalar 2>&1 | sed 's/^/    /' || say "    No pude bajarlos: Aura oye igual, sin ellos."
  [ -f .env ] || { (umask 077; cp .env.example .env); say "    Creé .env para tus claves."; }
fi

<<<<<<< nuestro
echo
echo "Listo. Abre «Aura» desde el menú, o: $HERE/restart_aura.sh"
echo "Pon tus claves en $ROOT/.env (al menos DEEPSEEK_API_KEY y GEMINI_API_KEY)."
=======
say ""
if [ "$MISSING" = 1 ]; then
  say "Todavía no puede arrancar: falta lo que aparece arriba. Complétalo y vuelve a ejecutar esto."
  exit 1
fi
[ "$MODE" = "--comprobar" ] && { say "No falta nada."; exit 0; }
say "Siguiente paso: pon tus claves en $ROOT/.env (DEEPSEEK_API_KEY para pensar, GEMINI_API_KEY para la voz)"
say "y abre «Aura» desde el menú. Llámala por su nombre y pídele algo."
>>>>>>> linux
