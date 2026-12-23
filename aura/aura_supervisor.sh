#!/bin/bash
# Keeps Artemis alive: if she dies by a crash (segfault, abort), she is started again within 2 s, at most 5 times in
# 10 minutes. A normal exit (Salir) or a restart/kill (TERM, INT, KILL) ends the supervisor too.
# Started by restart_aura.sh; each run's log is rotated so the crash trace survives (gui.log.1..3).
cd "$(dirname "$0")/.." || exit 1
LOGDIR="${XDG_CONFIG_HOME:-$HOME/.config}/aura"
rotate() {
    for i in 2 1; do [ -f "$LOGDIR/gui.log.$i" ] && mv -f "$LOGDIR/gui.log.$i" "$LOGDIR/gui.log.$((i + 1))"; done
    [ -s "$LOGDIR/gui.log" ] && mv -f "$LOGDIR/gui.log" "$LOGDIR/gui.log.1"
}
trap 'kill -TERM "$child" 2>/dev/null; exit 0' TERM INT
n=0; since=$(date +%s)
while :; do
    /usr/bin/python3 -X faulthandler aura/aura_app.py > "$LOGDIR/gui.log" 2>&1 < /dev/null &
    child=$!
    wait "$child"; rc=$?
    case $rc in 0|130|137|143) exit 0 ;; esac
    now=$(date +%s)
    if [ $((now - since)) -gt 600 ]; then n=0; since=$now; fi
    n=$((n + 1))
    [ $n -gt 5 ] && exit 1
    echo "supervisor: Artemis se cayó (código $rc), la arranco de nuevo" >> "$LOGDIR/gui.log"
    rotate
    export AURA_MENU=0  # back after a crash: her menu stays closed
    sleep 2
done
