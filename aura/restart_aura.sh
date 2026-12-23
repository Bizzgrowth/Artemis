#!/bin/bash
# Restart Artemis (used by Artemis herself and by Claude Code after changing her code). The supervisor picks her Python:
# the interface venv (Qt) when install.sh made it, else the system one (GTK); AURA_UI=gtk forces GTK.
cd "$(dirname "$0")/.." || exit 1
/usr/bin/python3 -m py_compile aura/*.py aura/ui_qt/*.py || { echo "Hay errores de sintaxis: no reinicio."; exit 1; }
pkill -TERM -f "aura/aura_supervisor.sh"
pkill -TERM -f "aura/aura_app.py"
for _ in 1 2 3 4 5 6 7 8 9 10; do pgrep -f "aura/aura_app.py" >/dev/null || break; sleep 0.3; done
pkill -KILL -f "aura/aura_app.py" 2>/dev/null
# Keep the previous runs' logs (a crash trace must survive the restart): gui.log -> gui.log.1 -> .2 -> .3
LOGDIR="${XDG_CONFIG_HOME:-$HOME/.config}/aura"
mkdir -p "$LOGDIR"
for i in 2 1; do [ -f "$LOGDIR/gui.log.$i" ] && mv -f "$LOGDIR/gui.log.$i" "$LOGDIR/gui.log.$((i + 1))"; done
[ -s "$LOGDIR/gui.log" ] && mv -f "$LOGDIR/gui.log" "$LOGDIR/gui.log.1"
setsid bash aura/aura_supervisor.sh > /dev/null 2>&1 < /dev/null &  # restarts her after a crash
echo "Artemis reiniciada."
