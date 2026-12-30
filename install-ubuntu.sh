#!/usr/bin/env bash
# One GNOME entry point. Both archive names refer to the same verified payload.
set -euo pipefail

install_matrix() {
    local version=rolling-v1.0.0
    local sha256=3cb1e8cf138f44b1fef390fe493c455a9ef188a9d1b74cfb25cb9764d4be69e5
    local bundle=Matrix-Setup-Fedora-x86_64.tar.gz
    if (( EUID == 0 )); then
        echo 'Run this command as your desktop user, without sudo.' >&2
        return 1
    fi
    if [[ -z ${WAYLAND_DISPLAY:-} && -z ${DISPLAY:-} ]]; then
        echo 'Open a terminal in your GNOME desktop session.' >&2
        return 1
    fi
    if [[ $(uname -m) != x86_64 ]] || ! LC_ALL=C gnome-shell --version | grep -Eq '^GNOME Shell (50|51)([.]|$)'; then
        echo 'Matrix requires x86-64 Linux with GNOME Shell 50 or 51.' >&2
        return 1
    fi
    if ! /usr/bin/python3 -IB -c 'import sys; sys.exit(sys.version_info < (3,11))'; then
        echo 'Install system Python 3.11 or later and run setup again.' >&2
        return 1
    fi
    if ! grep -Eq '^ID="?fedora"?$' /etc/os-release; then
        bundle=Matrix-Setup-Experimental-x86_64.tar.gz
    fi

    # The script itself can arrive on stdin via curl. Read only the terminal.
    local profile=${MATRIX_PROFILE:-} answer
    if [[ -z $profile ]]; then
        printf '%s\n' 'Choose a Matrix installation' \
            '  1  Full (default)   Shell, island, wallpaper, GTK theme, Notes, Clock, Matrix Files as default, Fish and PicoFetch in Ptyxis' \
            '  2  Shell Only       Shell, island, dock, launcher, shortcuts and lyric support. Keep your file manager, terminal, wallpaper and GTK theme.'
        while true; do
            printf 'Choose 1 or 2 [1]  '
            if ! IFS= read -r answer 2>/dev/null </dev/tty; then
                echo 'No choice received. Run in a terminal or set MATRIX_PROFILE=full or MATRIX_PROFILE=shell.' >&2
                return 1
            fi
            case "$answer" in
                1|'') profile=full; break ;;
                2) profile=shell; break ;;
                *) echo 'Enter 1 or 2.' ;;
            esac
        done
    fi
    if [[ $profile != full && $profile != shell ]]; then
        echo 'MATRIX_PROFILE must be full or shell.' >&2
        return 1
    fi

    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    echo "Downloading Matrix Desktop $version…"
    curl -qfsSL --retry 2 -o "$work/$bundle" \
        "https://github.com/mttcn83/matrix-desktop/releases/download/$version/$bundle"
    printf '%s  %s\n' "$sha256" "$work/$bundle" | sha256sum --check
    tar -xzf "$work/$bundle" -C "$work"

    /usr/bin/python3 -IB "$work/Matrix/setup/quick.py" "$profile" </dev/null

    if [[ -x "$HOME/.local/bin/matrix-uninstall" ]]; then
        echo 'To undo setup later, run ~/.local/bin/matrix-uninstall'
    fi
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
