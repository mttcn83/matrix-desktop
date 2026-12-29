#!/usr/bin/env bash
# Ubuntu GNOME is experimental. Run the same per-user transaction as Matrix Setup.
set -euo pipefail

install_matrix_ubuntu() {
    local version=v0.1.5
    local bundle=Matrix-Setup-Experimental-x86_64.tar.gz
    local sha256=55f5c3fdf222895720f94843ac82a659ff14ce5516eab7cb0482375c5a03afaf

    if (( EUID == 0 )); then
        echo 'Run this command as your desktop user, without sudo.' >&2
        return 1
    fi
    if [[ -z ${WAYLAND_DISPLAY:-} && -z ${DISPLAY:-} ]]; then
        echo 'Open a terminal inside your Ubuntu GNOME desktop session.' >&2
        return 1
    fi
    if ! grep -Eq '^ID="?ubuntu"?$' /etc/os-release || [[ $(uname -m) != x86_64 ]] ||
       ! grep -Eq '^VERSION_ID="?(26\.04|26\.10)"?$' /etc/os-release; then
        echo 'Experimental setup supports Ubuntu GNOME 26.04 LTS and 26.10 on x86-64.' >&2
        return 1
    fi

    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    echo "Downloading Matrix Desktop $version for Ubuntu GNOME (experimental)…"
    curl -qfsSL --retry 2 -o "$work/$bundle" \
        "https://github.com/mttcn83/matrix-desktop/releases/download/$version/$bundle"
    printf '%s  %s\n' "$sha256" "$work/$bundle" | sha256sum --check
    tar -xzf "$work/$bundle" -C "$work"

    # Check the desktop and packages before importing GTK. Only APT runs as root.
    /usr/bin/python3 -IB - "$work/Matrix/setup" <<'PY'
import subprocess
import sys
sys.path.insert(0, sys.argv[1])
import distribution as distro

try:
    if not distro.UBUNTU:
        sys.exit('This installer requires Ubuntu GNOME.')
    missing = distro.missing_packages(distro.APT)
    if missing:
        print('Review the Ubuntu packages before continuing.', flush=True)
        with open('/dev/tty', 'rb') as terminal:
            subprocess.run(['sudo', '/usr/bin/apt-get', '--no-remove', 'install', *missing],
                           stdin=terminal, check=True)

    from wizard import OPTIONS
    from install import install
    backup = install({key for key, *_ in OPTIONS}, print)
except Exception as error:
    sys.exit(f'Matrix setup failed. {error}')
print(f'Matrix is installed. Recovery folder: {backup}')
PY

    local tour="${XDG_DATA_HOME:-$HOME/.local/share}/matrix-tour/tour.py"
    echo 'Opening Matrix Tour. Save your work and sign out when ready.'
    if ! /usr/bin/python3 -IB "$tour" --welcome </dev/null; then
        echo 'Matrix is installed. Reopen Matrix Tour from the launcher.' >&2
        return 1
    fi
}

# Start only after the complete function has arrived over the pipe.
install_matrix_ubuntu
