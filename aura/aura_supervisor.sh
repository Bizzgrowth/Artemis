#!/bin/bash
# Keeps Aura alive: if she dies by a crash (segfault, abort), she is started again within 2 s, at most 5 times in
# 10 minutes. A normal exit (Salir) or a restart/kill (TERM, INT, KILL) ends the supervisor too.
# Started by restart_aura.sh; each run's log is rotated so the crash trace survives (gui.log.1..3).
# The interface: Qt, on the interface venv install.sh makes (the system Python + PySide6: ~/.local/share/aura/ui-venv;
# AURA_UI_PY overrides). AURA_UI=gtk, or no such venv: GTK on the system Python (the fallback for one release). If Qt
# dies within 20 s of starting (its X11 plugin cannot load, say), the next starts are GTK.
cd "$(dirname "$0")/.." || exit 1
LOGDIR="${XDG_CONFIG_HOME:-$HOME/.config}/aura"
<<<<<<< nuestro
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
=======
>>>>>>> linux
rotate() {
    for i in 2 1; do [ -f "$LOGDIR/gui.log.$i" ] && mv -f "$LOGDIR/gui.log.$i" "$LOGDIR/gui.log.$((i + 1))"; done
    [ -s "$LOGDIR/gui.log" ] && mv -f "$LOGDIR/gui.log" "$LOGDIR/gui.log.1"
}
pick_python() {
    UIPY="${AURA_UI_PY:-$DATA/aura/ui-venv/bin/python}"
    if [ "${AURA_UI:-qt}" != gtk ] && [ -x "$UIPY" ]; then PY="$UIPY"; else PY=/usr/bin/python3; fi
}
trap 'kill -TERM "$child" 2>/dev/null; exit 0' TERM INT
n=0; since=$(date +%s)
while :; do
<<<<<<< nuestro
    pick_python
    started=$(date +%s)
    "$PY" -X faulthandler aura/aura_app.py > "$LOGDIR/gui.log" 2>&1 < /dev/null &
=======
    /usr/bin/python3 -X faulthandler aura/aura_app.py > "$LOGDIR/gui.log" 2>&1 < /dev/null &
>>>>>>> linux
    child=$!
    wait "$child"; rc=$?
    case $rc in 0|130|137|143) exit 0 ;; esac
    now=$(date +%s)
    if [ "$PY" != /usr/bin/python3 ] && [ $((now - started)) -lt 20 ]; then
        export AURA_UI=gtk
        echo "supervisor: la interfaz Qt no arrancó (código $rc); sigo con GTK (aura/install.sh --interfaz la repara)" >> "$LOGDIR/gui.log"
    fi
    if [ $((now - since)) -gt 600 ]; then n=0; since=$now; fi
    n=$((n + 1))
    [ $n -gt 5 ] && exit 1
    echo "supervisor: Aura se cayó (código $rc), la arranco de nuevo" >> "$LOGDIR/gui.log"
    rotate
    sleep 2
done
