#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
dest="${1:?Give a fresh staging directory}"
test -x engine/target/release/matrix-engine || {
    echo 'Build the release engine before staging.' >&2
    exit 1
}
mkdir -p -- "$(dirname -- "$dest")"
mkdir -- "$dest"
mkdir -- "$dest/assets"
install -m 644 core.py file_art.py reveal.py operations.py browser.py thumbnails.py widgets.py actions.py style.css "$dest/"
install -m 755 app.py engine/target/release/matrix-engine "$dest/"
install -m 644 engine/NOTICES.txt "$dest/"
install -m 644 assets/{folder,io.local.MatrixFiles,usage-symbolic}.svg "$dest/assets/"
# Leave the template relocatable. The installer binds it to the target account.
install -m 644 packaging/io.local.MatrixFiles.desktop "$dest/"
desktop-file-validate "$dest/io.local.MatrixFiles.desktop"
