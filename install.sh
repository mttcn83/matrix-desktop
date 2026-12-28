#!/usr/bin/env bash
# Quick install for Fedora Workstation. Keep the release and its digest together.
set -euo pipefail

install_matrix() {
    local version=v1.1.0
    local sha256=030c3a03fb6ee5373e4d3445d024135097c81ceea7edede80f2cde499cfb8ac4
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

    echo 'Open Matrix Settings in the launcher to choose icons and allow live lyric matching.'
    echo 'Save your work, then log out and back in to load Matrix.'
    local answer
    if [[ -t 1 ]] && read -r -p 'Open the GNOME logout dialog now? [y/N] ' answer </dev/tty &&
       [[ ${answer,,} == y || ${answer,,} == yes ]]; then
        /usr/bin/gnome-session-quit --logout || echo 'Use the GNOME system menu to log out.'
    fi
}

# A partial download must never start an installation.
install_matrix
