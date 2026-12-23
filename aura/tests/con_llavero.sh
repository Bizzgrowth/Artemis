#!/bin/bash
# con_llavero.sh <command...>: a throwaway, unlocked GNOME keyring on the current (private) D-Bus, then the command.
# Refuses on the user's own bus or data folder: the tests must never touch the real keyring.
case "$DBUS_SESSION_BUS_ADDRESS" in *"/run/user/"*) echo "bus real: no"; exit 2;; esac
case "$XDG_DATA_HOME" in /tmp/*) ;; *) echo "XDG_DATA_HOME real: no"; exit 2;; esac
mkdir -p "$XDG_DATA_HOME/keyrings"
printf 'prueba' | gnome-keyring-daemon --unlock --components=secrets >/dev/null 2>&1
exec "$@"
