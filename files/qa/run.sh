#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
source qa/environment.sh run
export APP_ROOT=${APP_ROOT:-$PWD}
mkdir -p "$HOME"/{Pictures,Videos,Downloads,Desktop,Music,Documents,Projects,Archive}
cp assets/io.local.MatrixFiles.svg "$HOME/Pictures/Folder mark.svg"
cp README.md "$HOME/Documents/Read me.md" 2>/dev/null || echo 'Example' >"$HOME/Documents/Read me.md"
printf 'some words' > "$HOME/Notes.txt"
dd if=/dev/zero of="$HOME/Videos/Cut 04.mov" bs=1M count=13 status=none
dd if=/dev/zero of="$HOME/Archive/First edition.zip" bs=1M count=8 status=none
dd if=/dev/zero of="$HOME/Music/Practice.wav" bs=1M count=4 status=none
dd if=/dev/zero of="$HOME/Downloads/Audio tools.tar" bs=1M count=2 status=none
dbus-run-session -- bash -ec 'python3 -B qa/viewer.py
gsettings set org.gnome.desktop.interface color-scheme prefer-dark
gsettings set org.gnome.desktop.interface font-name "Geist 11"
exec timeout 42 mutter --wayland --headless --no-x11 --virtual-monitor 1440x900 -- python3 -B qa/check.py' >"$RUN/log" 2>&1 || { tail -55 "$RUN/log"; exit 1; }
tail -32 "$RUN/log"
grep -q "FILE-QA PASS" "$RUN/log"
! grep -E 'CRITICAL|Traceback|Gtk-WARNING' "$RUN/log"
