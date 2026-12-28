#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../files"
source qa/environment.sh setup
touch "$RUN/.isolated-setup"
cd ../setup
dbus-run-session -- timeout 65 mutter --wayland --headless --no-x11 --virtual-monitor 1420x880 -- /usr/bin/python3 -IB test_setup.py >"$RUN/log" 2>&1 || { tail -45 "$RUN/log"; exit 1; }
grep 'SETUP PASS' "$RUN/log"
if grep -E 'CRITICAL|Traceback|Gtk-WARNING|TypeError|Exception|RuntimeError' "$RUN/log"; then exit 1; fi
