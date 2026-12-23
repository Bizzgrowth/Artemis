#!/bin/bash
# aura/tests/aislado.sh <N> <orden...>: runs a command away from the user's session: private Xvfb :10N with a window manager,
# private D-Bus (so accessibility cannot see or press his windows), throwaway config/data/runtime/db, no API keys, no sound.
N=$1; shift; B=$(mktemp -d /tmp/aura-ag$N-XXXX)
case "$B" in /tmp/aura-ag$N-????) [ -d "$B" ] || exit 9 ;; *) echo "aislado.sh: no temp folder" >&2; exit 9 ;; esac  # nothing below may run without it
mkdir -m700 $B/run $B/conf $B/data $B/canal $B/nav
for k in $(env | cut -d= -f1 | grep -E "KEY|TOKEN|SECRET|PASSW|CREDENTIAL"); do unset $k; done
unset WAYLAND_DISPLAY PULSE_SERVER XAUTHORITY AT_SPI_BUS_ADDRESS DBUS_SESSION_BUS_ADDRESS
export DISPLAY=:10$N AURA_TEST_DISPLAY=:10$N AURA_TEST_PORT=$((20000+N*20)) AURA_TEST_MARIONETTE=$((40000+N*20)) AURA_TEST_DIR=$B/bb
export AURA_INTENT_DIR=$B/intent AURA_EMBED_DIR=$HOME/.local/share/aura/models/multilingual-e5-small
export XDG_RUNTIME_DIR=$B/run XDG_CONFIG_HOME=$B/conf XDG_DATA_HOME=$B/data AURA_DB=$B/aura.db AURA_CANAL_DIR=$B/canal AURA_BROWSER_DIR=$B/nav GDK_BACKEND=x11 NO_AT_BRIDGE=
unset NO_AT_BRIDGE
Xvfb $DISPLAY -screen 0 1366x900x24 >/dev/null 2>&1 & X=$!
suyos() { grep -lzxF "XDG_RUNTIME_DIR=$B/run" /proc/[0-9]*/environ 2>/dev/null | cut -d/ -f3 | grep -vx "$$" | xargs -r kill 2>/dev/null; }  # daemons that do not name the folder (pipewire-pulse)
trap 'pkill -f "$B/" 2>/dev/null; suyos; kill $M $X 2>/dev/null; [ -n "$GUARDA" ] || { sleep 0.5; rm -rf --one-file-system -- "$B" 2>/dev/null; }' EXIT  # only processes that carry this run's own random folder; the folder goes too, unless GUARDA=1
for _ in $(seq 60); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.25; done; metacity --no-composite >/dev/null 2>&1 & M=$!; sleep 0.7
nice -n 5 timeout ${LIMITE:-150} dbus-run-session -- "$@"
