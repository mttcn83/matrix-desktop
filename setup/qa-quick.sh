#!/usr/bin/env bash
# Test the piped installer in a clean home using the locally built, pinned tarball.
set -euo pipefail
source_dir=$(realpath "$(dirname "$0")/..")
bundle=$(realpath "${1:?Pass the setup archive}")
export MATRIX_PROFILE="${MATRIX_PROFILE:-full}"
[[ $MATRIX_PROFILE == full || $MATRIX_PROFILE == shell ]] || exit 2
desktop=GNOME
if grep -Eq '^ID="?ubuntu"?$' /etc/os-release; then desktop=ubuntu:GNOME; fi
if grep -Eq '^ID="?fedora"?$' /etc/os-release && grep -Eq '^VERSION_ID="?45"?$' /etc/os-release; then
    rpm -q python3-gobject python3-cairo gtk4 libadwaita desktop-file-utils pipewire-utils wireplumber >/dev/null
    if [[ $MATRIX_PROFILE == full ]]; then rpm -q fish ptyxis >/dev/null; fi
    command -v uv >/dev/null
    command -v python3.12 >/dev/null
fi
script=install.sh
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

# Optional second session. Boot the actual installed extensions, then update
# and undo this disposable profile. Never connect to the host session bus.
if [[ ${MATRIX_QA_SESSION:-0} == 1 ]]; then
    [[ "$PWD" == "$RUN" && "$HOME" == "$RUN/home" && "$XDG_DATA_HOME" == "$RUN/share" &&
       "$XDG_CONFIG_HOME" == "$RUN/config" && "$XDG_STATE_HOME" == "$RUN/state" &&
       "$GSETTINGS_BACKEND" == keyfile && $(id -u) != 0 ]]
    export GTK_A11Y=none LIBGL_ALWAYS_SOFTWARE=1
    touch "$XDG_DATA_HOME/gnome-shell/lock-warning-shown"
    dbus-run-session -- bash -euc '
        export DBUS_SYSTEM_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS"
        exec dbus-run-session -- timeout -k 5 35 bash -seu
    ' >login.log 2>&1 <<'LOGIN'
gnome-shell --headless --wayland --no-x11 --virtual-monitor 1420x880 &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
gdbus wait --session --timeout 15 org.gnome.Shell
# Owning the bus name precedes extension startup. Require both active at once.
while kill -0 "$pid" 2>/dev/null; do
    if gnome-extensions list --active >active.txt &&
        grep -qx tubes@local active.txt && grep -qx 'shortcuts@matrix\.local' active.txt; then
        echo 'SHELL ACTIVE PASS'
        exit 0
    fi
    sleep 0.2
done
exit 1
LOGIN
    grep -x 'SHELL ACTIVE PASS' login.log
    if grep -E 'JS ERROR|Failed to load background|Gly.LoaderError' login.log; then exit 1; fi
    export DBUS_SESSION_BUS_ADDRESS=unix:path=/dev/null GIO_USE_VFS=local
    mkdir upgrade
    tar -xzf "$bundle" -C upgrade
    touch "$HOME/keep-me"
    /usr/bin/python3 -IB upgrade/Matrix/setup/quick.py "$MATRIX_PROFILE"
    "$HOME/.local/bin/matrix-uninstall" --dry-run >dry-run.log
    test -f "$XDG_DATA_HOME/gnome-shell/extensions/tubes@local/extension.js"
    "$HOME/.local/bin/matrix-uninstall" --yes
    for item in gnome-shell/extensions/{tubes@local,shortcuts@matrix.local} matrix-files matrix-apps/notes.py matrix-apps/clock.py \
            tubes-matrix/pico matrix-tour/tour.py; do
        test ! -e "$XDG_DATA_HOME/$item"
    done
    test ! -e "$HOME/.local/bin/picofetch"
    test -f "$HOME/keep-me"
    echo 'UPGRADE AND RESTORE PASS'
fi
