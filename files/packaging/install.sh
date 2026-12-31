#!/bin/bash
# Install only for this account. Changing folder associations is separate.
set -euo pipefail
umask 077
source_dir=$(realpath -- "${1:?Expected the staged runtime directory}")
base=${XDG_DATA_HOME:-"$HOME/.local/share"}
[[ $base == /* && $HOME == /* ]] || { echo 'Use absolute XDG and home paths.' >&2; exit 1; }
desktop=io.local.MatrixFiles
dest="$base/matrix-files"
appfile="$base/applications/$desktop.desktop"
appicon="$base/icons/hicolor/scalable/apps/$desktop.svg"
launcher="$HOME/.local/bin/matrix-files"
for path in "$dest" "$appfile" "$appicon" "$launcher"; do
    if [[ -e $path || -L $path ]]; then
        echo "Already installed or occupied: $path" >&2
        exit 1
    fi
done
command -v update-desktop-database >/dev/null
command -v desktop-file-validate >/dev/null
mkdir -p -- "$base/applications" "$(dirname "$appicon")" "$HOME/.local/bin"
runtime=$(mktemp -d "$base/.matrix-files-XXXXXXXX")
trap 'rm -rf -- "$runtime"' EXIT
mkdir "$runtime/assets"
install -m 644 "$source_dir"/{core.py,file_art.py,reveal.py,operations.py,browser.py,thumbnails.py,widgets.py,actions.py,style.css} "$runtime/"
install -m 755 "$source_dir"/{app.py,matrix-engine} "$runtime/"
install -m 644 "$source_dir/NOTICES.txt" "$runtime/"
install -m 644 "$source_dir"/assets/{folder,io.local.MatrixFiles,usage-symbolic}.svg "$runtime/assets/"

/usr/bin/python3 -IB - "$source_dir/$desktop.desktop" "$dest" "$runtime/$desktop.desktop" <<'PY'
from pathlib import Path
import sys

template, location, output = sys.argv[1:]
if any(ord(char) < 32 or ord(char) == 127 for char in location):
    raise SystemExit("Control characters are unsupported in application paths.")
# Exec is a double-quoted argument inside a desktop-entry string. Escape the
# argument first, then escape the resulting backslashes for the key file.
argument = ''.join('\\' + char if char in '\\"$`' else char for char in location)
escaped = argument.replace('\\', '\\\\').replace('%', '%%')
text = Path(template).read_text(encoding='utf-8')
if text.count('@APP@') != 1:
    raise SystemExit('Expected a portable Matrix Files desktop entry.')
Path(output).write_text(text.replace('@APP@', escaped), encoding='utf-8')
PY
desktop-file-validate "$runtime/$desktop.desktop"
mv -T --no-clobber -- "$runtime" "$dest"
[[ ! -e $runtime ]] || { echo 'Destination appeared while installing.' >&2; exit 1; }
trap - EXIT
ln -sT -- "$dest/app.py" "$launcher"
install -m 644 "$dest/assets/$desktop.svg" "$appicon"
install -m 644 "$dest/$desktop.desktop" "$appfile"
update-desktop-database "$base/applications"
echo 'Matrix Files installed. Existing folder associations were preserved.'
