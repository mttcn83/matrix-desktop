#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
build=$(realpath "${1:?Expected the staged runtime directory}")
source qa/environment.sh association
export XDG_DATA_HOME="$RUN/share test 100% & Ω"
mkdir -p "$XDG_DATA_HOME"
initial=$(xdg-mime query default inode/directory)
[[ "$initial" != io.local.MatrixFiles.desktop ]]
export INITIAL_FOLDER_APP="$initial"
bash packaging/install.sh "$build"
[[ "$(xdg-mime query default inode/directory)" == "$initial" ]]
# A second install must keep the existing runtime intact.
if bash packaging/install.sh "$build"; then
    echo 'Unexpected overwrite of an existing installation' >&2
    exit 1
fi
cmp "$XDG_DATA_HOME/matrix-files/app.py" "$build/app.py"
dbus-run-session -- timeout 26 mutter --wayland --headless --no-x11 --virtual-monitor 1366x768 -- dbus-run-session -- bash -eu qa/launch.sh >"$RUN/log" 2>&1 || { tail -32 "$RUN/log"; exit 1; }
grep -E '^Folders|^Dock|^Home shortcut|opened |registration test' "$RUN/log"
grep -q "registration test passed" "$RUN/log"
! grep -E 'CRITICAL|Traceback|Gtk-WARNING' "$RUN/log"
