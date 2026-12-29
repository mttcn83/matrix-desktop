#!/usr/bin/env bash
# Test the piped installer in a clean home using the locally built, pinned tarball.
set -euo pipefail
source_dir=$(realpath "$(dirname "$0")/..")
bundle=$(realpath "${1:?Pass the setup archive}")
if [[ ${bundle##*/} == Matrix-Setup-Experimental-x86_64.tar.gz ]]; then
    script=install-ubuntu.sh
    desktop=ubuntu:GNOME
else
    script=install.sh
    desktop=GNOME
    rpm -q python3-gobject python3-cairo gtk4 libadwaita fish ptyxis desktop-file-utils pipewire-utils wireplumber >/dev/null
    command -v uv >/dev/null
    command -v python3.12 >/dev/null
fi
test -f "$source_dir/$script" && test -f "$bundle" || exit 1
# Use short paths for the compositor and accessibility sockets.
cd "$(mktemp -d)"
source "$source_dir/files/qa/environment.sh" setup
cd "$RUN"
export GTK_A11Y=atspi XDG_CURRENT_DESKTOP="$desktop" TMPDIR="$RUN/tmp"
unset AT_SPI_BUS_ADDRESS DESKTOP_STARTUP_ID XDG_ACTIVATION_TOKEN
mkdir "$TMPDIR"
/usr/bin/python3 -IB - "$source_dir/$script" "$bundle" <<'PY'
from pathlib import Path
import sys
script = Path(sys.argv[1]).read_text()
url = 'https://github.com/mttcn83/matrix-desktop/releases/download/$version/$bundle'
assert script.count(url) == 1
Path('local-install.sh').write_text(script.replace(url, Path(sys.argv[2]).as_uri()))
PY
# Substitute a private bus for system services and run a second bus for the session.
dbus-run-session -- bash -euc '
    export DBUS_SYSTEM_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS"
    exec dbus-run-session -- timeout 150 mutter --wayland --headless --no-x11 \
        --virtual-monitor 1420x880 -- /usr/bin/python3 -IBu "$1/setup/test_quick.py"
' -- "$source_dir" >session.log 2>&1 || { tail -20 session.log; exit 1; }
grep -x 'QUICK SETUP PASS' session.log
