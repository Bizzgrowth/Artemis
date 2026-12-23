#!/bin/bash
# Restart Artemis.  Now: restart_aura.sh  (the menu icon, and Artemis herself once nobody is talking)
#   restart_aura.sh --cuando-libre ["what she says when she is back"]  (Claude Code, after changing her code): she
#   restarts herself when it cuts nobody off. Ends 0 = restarted, 3 = still talking: it will happen on its own.
cd "$(dirname "$0")/.." || exit 1
/usr/bin/python3 -m py_compile aura/*.py || { echo "Hay errores de sintaxis: no reinicio."; exit 1; }
if [ "${1:-}" = "--cuando-libre" ]; then
    vieja=$(pgrep -f "^/usr/bin/python3 -X faulthandler aura/aura_app" | head -1)
    if [ -n "$vieja" ]; then
        /usr/bin/python3 -c 'import sys; sys.path.insert(0, "aura"); import reinicio; reinicio.pedir("claude-code", sys.argv[1])' "${2:-}"
        for _ in $(seq 1 "${ESPERA:-90}"); do
            nueva=$(pgrep -f "^/usr/bin/python3 -X faulthandler aura/aura_app" | head -1)
            [ -n "$nueva" ] && [ "$nueva" != "$vieja" ] && { echo "Artemis reiniciada."; exit 0; }
            sleep 1
        done
        echo "Está hablando o trabajando: se reiniciará sola en cuanto quede libre."; exit 3
    fi
fi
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
