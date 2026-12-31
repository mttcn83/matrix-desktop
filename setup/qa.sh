#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../files"
source qa/environment.sh setup
touch "$RUN/.isolated-setup"
cd ../setup
dbus-run-session -- timeout 65 mutter --wayland --headless --no-x11 --virtual-monitor 1420x880 -- /usr/bin/python3 -IB test_setup.py >"$RUN/log" 2>&1 || { tail -45 "$RUN/log"; exit 1; }
grep 'SETUP PASS' "$RUN/log"
if grep -E 'CRITICAL|Traceback|Gtk-WARNING|TypeError|Exception|RuntimeError' "$RUN/log"; then exit 1; fi

# The setup test ends by uninstalling. Stage the Full profile for Settings.
mkdir -p "$XDG_STATE_HOME/matrix-setup" "$XDG_DATA_HOME/matrix-apps"
cp ../apps/quietguard.py "$XDG_DATA_HOME/matrix-apps/"
echo full > "$XDG_STATE_HOME/matrix-setup/profile"
mkdir "$RUN/schemas"
cp ../desktop/tubes@local/schemas/*.xml "$RUN/schemas"
glib-compile-schemas --strict "$RUN/schemas"
dbus-run-session -- timeout 18 mutter --wayland --headless --no-x11 --virtual-monitor 1366x768 -- gjs -m test_updates.js >"$RUN/updates.log" 2>&1 || { tail -25 "$RUN/updates.log"; exit 1; }
grep 'UPDATE UI PASS' "$RUN/updates.log" || { tail -25 "$RUN/updates.log"; exit 1; }
if grep -E 'CRITICAL|Gtk-WARNING|JS ERROR|JS WARNING' "$RUN/updates.log"; then exit 1; fi
