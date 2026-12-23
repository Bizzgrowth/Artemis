#!/usr/bin/env bash
# Banco de Artemis en Linux, sobre una pantalla virtual (nunca la del usuario):
#   Xvfb :93 (si no está) + sesión D-Bus propia (AT-SPI) + gestor de ventanas mínimo + correr.py con el Python del
#   sistema (GTK, Wnck, AT-SPI). La app de prueba usa un Python con PySide6 (AURA_BANCO_PY_QT, o ~/aura-venv).
# Uso: aura/banco/linux.sh [opciones de correr.py]      p. ej.  aura/banco/linux.sh --seco
set -u
AQUI="$(cd "$(dirname "$0")" && pwd)"
PANTALLA="${AURA_BANCO_DISPLAY:-:93}"
case "$PANTALLA" in :0|:0.0|:1|:1.0) echo "No: $PANTALLA es una pantalla del usuario." >&2; exit 2;; esac
PUSE_XVFB=""
if ! xdpyinfo -display "$PANTALLA" >/dev/null 2>&1 && ! pgrep -f "Xvfb $PANTALLA" >/dev/null; then
  Xvfb "$PANTALLA" -screen 0 1600x900x24 -nolisten tcp >/dev/null 2>&1 &
  PUSE_XVFB=$!
  sleep 1
fi
if [ -z "${AURA_BANCO_PY_QT:-}" ] && [ -x "$HOME/aura-venv/bin/python" ]; then
  export AURA_BANCO_PY_QT="$HOME/aura-venv/bin/python"
fi
export DISPLAY="$PANTALLA" GDK_BACKEND=x11 AURA_BANCO_DIR="$AQUI"
unset WAYLAND_DISPLAY
dbus-run-session -- bash -c '
  python3 "$AURA_BANCO_DIR/wm_minimo.py" 2>/dev/null & WM=$!
  sleep 0.5
  /usr/bin/python3 "$AURA_BANCO_DIR/correr.py" "$@"; R=$?
  kill $WM 2>/dev/null
  exit $R' banco "$@"
R=$?
[ -n "$PUSE_XVFB" ] && kill "$PUSE_XVFB" 2>/dev/null
exit $R
