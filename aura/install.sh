#!/bin/sh
# Artemis for Linux: everything she needs, in one command.
#
#   aura/install.sh               installs (your user only, no sudo) and says what the system still lacks
#   aura/install.sh --sistema     also installs the missing system packages (asks for your password)
#   aura/install.sh --comprobar   changes nothing: only says what is missing
#
# It builds the Python environment (.venv), downloads the voice models from their public source and checks their
# SHA-256, adds Artemis to the applications menu, and connects the browsers. Running it again only does what is missing.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
cd "$ROOT"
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
