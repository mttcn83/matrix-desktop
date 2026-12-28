#!/usr/bin/env bash
# Quick install for Fedora Workstation. Keep the release and its digest together.
set -euo pipefail

install_matrix() {
    local version=v0.1.3
    local sha256=6b47ccbc6845c8b49162a0173047954bf4c274698a6f1d72d64eea7793f828e3
    local bundle=Matrix-Setup-Fedora-x86_64.tar.gz
    local packages=(python3-gobject python3-cairo gtk4 libadwaita fish ptyxis desktop-file-utils pipewire-utils wireplumber)
    command -v uv >/dev/null || packages+=(uv)
    command -v python3.12 >/dev/null || packages+=(python3.12)

    if (( EUID == 0 )); then
        echo 'Run this command as your desktop user, without sudo.' >&2
        return 1
    fi
    if [[ ! -f /etc/fedora-release || $(uname -m) != x86_64 ]] ||
       ! LC_ALL=C gnome-shell --version | grep -Eq ' 51([.]|$)'; then
        echo 'Use Fedora Workstation on x86-64 with GNOME Shell 51.' >&2
        return 1
    fi
    if [[ -z ${WAYLAND_DISPLAY:-} && -z ${DISPLAY:-} ]]; then
        echo 'Run this command in a terminal inside your GNOME session.' >&2
        return 1
    fi

    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    echo "Downloading Matrix Desktop $version…"
    curl -qfsSL --retry 2 -o "$work/$bundle" \
        "https://github.com/mttcn83/matrix-desktop/releases/download/$version/$bundle"
    printf '%s  %s\n' "$sha256" "$work/$bundle" | sha256sum --check
    tar -xzf "$work/$bundle" -C "$work"

    if ! rpm -q "${packages[@]}" >/dev/null; then
        echo 'Fedora needs additional packages. Review the transaction before continuing.'
        sudo /usr/bin/dnf install "${packages[@]}" </dev/tty
    fi

    # Use the same component list, preflight, backups and rollback as the wizard.
    /usr/bin/python3 -IB - "$work/Matrix/setup" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from wizard import OPTIONS
from install import install

try:
    backup = install({key for key, *_ in OPTIONS}, print)
except Exception as error:
    sys.exit(f"Matrix setup failed. {error}")
print(f"Matrix is installed. Recovery folder: {backup}")
PY

    local tour="${XDG_DATA_HOME:-$HOME/.local/share}/matrix-tour/tour.py"
    echo 'Opening Matrix Tour. Search for Matrix Tour in the launcher to replay it.'
    echo 'Save your work, then log out and back in when you are ready.'
    # The tour owns the optional logout prompt. Keep stdin separate from curl | bash.
    if ! /usr/bin/python3 -IB "$tour" --welcome </dev/null; then
        echo 'Matrix is installed, but the tour could not open. Launch Matrix Tour from your desktop.' >&2
        return 1
    fi
}

# A partial download must never start an installation.
install_matrix
