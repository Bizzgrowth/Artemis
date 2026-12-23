#!/bin/sh
# Artemis for Linux: everything she needs, in one command.
#
#   aura/install.sh               installs (your user only, no sudo) and says what the system still lacks
#   aura/install.sh --sistema     also installs the missing system packages (asks for your password)
#   aura/install.sh --comprobar   changes nothing: only says what is missing
#   aura/install.sh --interfaz    only the Qt interface (from GTK to Qt without downloading the models again)
#
# It builds the Python environment (.venv) and the interface's (Qt over the system Python), downloads the voice models
# from their public source and checks their SHA-256, the microphone filters, adds Artemis to the applications menu, and
# connects the browsers. Running it again only does what is missing.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
cd "$ROOT"
MODE="${1:-}"
case "$MODE" in ""|--sistema|--comprobar|--interfaz) ;; *) echo "Uso: $0 [--sistema|--comprobar|--interfaz]" >&2; exit 2 ;; esac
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
command -v wmctrl >/dev/null 2>&1 || want wmctrl
command -v setxkbmap >/dev/null 2>&1 || want x11-xkb-utils
command -v xprop >/dev/null 2>&1 || want x11-utils
command -v parec >/dev/null 2>&1 || want pulseaudio-utils
command -v notify-send >/dev/null 2>&1 || want libnotify-bin
command -v curl >/dev/null 2>&1 || want curl
{ command -v 7z || command -v 7za; } >/dev/null 2>&1 || want 7zip   # the noise gate (LSP) comes as .7z
if [ -n "$NEED" ]; then
  if command -v apt-get >/dev/null 2>&1; then
    CMD="apt-get install -y$NEED"
  elif command -v dnf >/dev/null 2>&1; then
    CMD="dnf install -y python3-gobject python3-cairo python3-numpy gtk3 libwnck3 at-spi2-core libsecret keybinder3 libayatana-appindicator-gtk3 xdotool wmctrl setxkbmap xprop pulseaudio-utils libnotify curl p7zip-plugins"
  elif command -v pacman >/dev/null 2>&1; then
    CMD="pacman -S --needed --noconfirm python-gobject python-cairo python-numpy gtk3 libwnck3 at-spi2-core libsecret libkeybinder3 libayatana-appindicator xdotool wmctrl xorg-setxkbmap xorg-xprop libpulse libnotify curl 7zip"
  elif command -v zypper >/dev/null 2>&1; then
    CMD="zypper install -y python3-gobject python3-cairo python3-numpy typelib-1_0-Gtk-3_0 typelib-1_0-Wnck-3_0 typelib-1_0-Atspi-2_0 typelib-1_0-Secret-1 typelib-1_0-Keybinder-3_0 xdotool wmctrl setxkbmap xprop pulseaudio-utils libnotify-tools curl 7zip"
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
[ "${XDG_SESSION_TYPE:-x11}" = "wayland" ] && say "    Aviso: tu sesión es Wayland. Artemis maneja el escritorio por X11: entra eligiendo una sesión «Xorg»."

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

# ------------------------------------------------------------------ the interface (Qt on the system Python)
# Its own environment, ~/.local/share/aura/ui-venv, made with the system Python and --system-site-packages: it sees the
# system's PyGObject (GTK, Wnck, AT-SPI, Keybinder: Artemis's hands use them and pip does not install them) and adds
# PySide6 (Qt, the version pinned in pyproject.toml). So Qt and the Linux tools live in one process and one loop (Qt's
# on X11 is GLib's). It depends on the system Python, not the project's: it lives in the data folder and is made again
# by itself when that Python changes version. Without it (or with AURA_UI=gtk) Artemis falls back to GTK.
say "==> Interfaz (Qt sobre el Python del sistema)"
UIVENV="$DATA/aura/ui-venv"
ui_ok() { "$UIVENV/bin/python" -c 'import gi, PySide6.QtWidgets' >/dev/null 2>&1; }
if [ "$MODE" = "--comprobar" ]; then
  if ui_ok; then say "    completa"; else MISSING=1; say "    falta (mientras tanto Artemis usa GTK); se instala con:  $0 --interfaz"; fi
else
  pyver="$(/usr/bin/python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
  # the Python it was made with (its bin/python is a link to /usr/bin/python3, so ask its pyvenv.cfg, not it)
  have="$(sed -n 's/^version\(_info\)\{0,1\} *= *\([0-9]*\.[0-9]*\).*/\2/p' "$UIVENV/pyvenv.cfg" 2>/dev/null | head -n 1)"
  if [ "$have" != "$pyver" ] || [ ! -f "$UIVENV/pyvenv.cfg" ]; then
    rm -rf "$UIVENV"  # its own folder: made again for this system Python
    if command -v uv >/dev/null 2>&1; then
      uv venv --quiet --no-project --python /usr/bin/python3 --system-site-packages "$UIVENV"
    else
      /usr/bin/python3 -m venv --system-site-packages "$UIVENV"
    fi
  fi
  pin="$(sed -n 's/^ *"\(pyside6-essentials==[^" ;]*\).*/\1/p' pyproject.toml | head -n 1)"
  if command -v uv >/dev/null 2>&1; then
    uv pip install --quiet --python "$UIVENV/bin/python" "${pin:-pyside6-essentials}"
  else
    "$UIVENV/bin/python" -m pip install --quiet "${pin:-pyside6-essentials}"
  fi
  ui_ok || { say "    La interfaz no quedó lista (gi o PySide6 no se importan en $UIVENV)."; exit 1; }
  say "    lista"
fi
if ui_ok; then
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
    say "    Qt no puede abrir ventanas en X11: faltan$pkgs"
    if [ "$MODE" = "--sistema" ] && command -v apt-get >/dev/null 2>&1; then
      # shellcheck disable=SC2086
      sudo apt-get install -y$pkgs
    else
      MISSING=1
      say "    Instálalos con:  sudo apt install$pkgs   (mientras tanto Artemis usa GTK)"
    fi
  fi
fi
if [ "$MODE" = "--interfaz" ]; then
  [ "$MISSING" = 1 ] && { say "La interfaz Qt todavía no puede abrir: falta lo que aparece arriba."; exit 1; }
  say "Listo: la interfaz Qt está en $UIVENV. Reinicia Artemis: $HERE/restart_aura.sh"
  exit 0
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
[Desktop Entry]
Type=Application
Name=Artemis
GenericName=Asistente de voz
GenericName[en]=Voice assistant
Comment=Háblale y lo hace en tu computadora
Comment[en]=Talk to her and she does it on your computer
Exec="$HERE/restart_aura.sh"
Icon=aura
Terminal=false
Categories=Utility;Accessibility;
StartupNotify=false
EOF
  update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
  /usr/bin/python3 "$HERE/browser_build.py" >/dev/null 2>&1 || say "    No pude preparar la extensión del navegador: vuelve a ejecutar esto."
  /usr/bin/python3 "$HERE/browser_install.py" 2>&1 | sed 's/^/    /' || true
  say "==> Filtros del micrófono (supresor de ruido y puerta)"
  /usr/bin/python3 "$HERE/mic_chain.py" instalar 2>&1 | sed 's/^/    /' || say "    No pude bajarlos: Artemis oye igual, sin ellos."
  [ -f .env ] || { (umask 077; cp .env.example .env); say "    Creé .env para tus claves."; }
fi

say ""
if [ "$MISSING" = 1 ]; then
  say "Todavía no puede arrancar: falta lo que aparece arriba. Complétalo y vuelve a ejecutar esto."
  exit 1
fi
[ "$MODE" = "--comprobar" ] && { say "No falta nada."; exit 0; }
say "Siguiente paso: pon tus claves en $ROOT/.env (DEEPSEEK_API_KEY para pensar, GEMINI_API_KEY para la voz)"
say "y abre «Artemis» desde el menú. Llámala por su nombre y pídele algo."
