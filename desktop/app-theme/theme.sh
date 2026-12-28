#!/usr/bin/env bash
# Apply or remove only the Matrix GTK files. Keep hand-edited overrides.
set -euo pipefail
base=$(cd -- "$(dirname -- "$0")" && pwd)
config=${XDG_CONFIG_HOME:-"$HOME/.config"}
versions=(gtk-4.0 gtk-3.0)
case "${1:---install}" in
    --install)
        for version in "${versions[@]}"; do
            for file in matrix.css gtk.css; do
                path=$config/$version/$file
                if [[ -L $path ]] || { [[ -e $path ]] && ! cmp -s "$path" "$base/$version/$file"; }; then
                    printf 'Kept existing %s. No files changed.\n' "$path" >&2
                    exit 1
                fi
            done
        done
        for version in "${versions[@]}"; do
            mkdir -p "$config/$version"
            for file in matrix.css gtk.css; do
                path=$config/$version/$file
                [[ -e $path ]] || install -m 0644 "$base/$version/$file" "$path"
            done
        done
        echo 'Matrix installed. Reopen GTK apps to see it.'
        ;;
    --remove)
        for version in "${versions[@]}"; do
            dir=$config/$version
            keep=no
            for file in gtk.css matrix.css; do
                if [[ -L $dir/$file ]] || { [[ -e $dir/$file ]] && ! cmp -s "$dir/$file" "$base/$version/$file"; }; then
                    keep=yes
                fi
            done
            if [[ $keep == yes ]]; then
                printf 'Keeping modified files in %s.\n' "$dir" >&2
            else
                rm -f -- "$dir/gtk.css" "$dir/matrix.css"
            fi
        done
        echo 'Reopen GTK apps to see changes.'
        ;;
    *) echo 'Usage: theme.sh [--install|--remove]' >&2; exit 2 ;;
esac
