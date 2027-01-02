#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Make a stand-alone preview, independently of Matrix's GNOME installer.
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
output=$(realpath -m -- "${1:-Matrix-Portable-Experimental.tar.gz}")
assets="$src/../tubes@local"
wall="$src/../wallpaper"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
base="$scratch/Matrix-Portable"
mkdir -p "$base"/{portable,tubes@local/fonts,wallpaper}
install -m755 "$src/matrix-portable" "$base/portable/"
install -m644 "$src"/{clock,panel,panel_art,panel_player,panel_system,panel_workspaces,shelf,shelf_icons,shelf_windows,snapshot,surface,test_panel,test_shelf}.py "$base/portable/"
install -m644 "$assets"/appGlyphs.js "$base/tubes@local/"
install -m644 "$assets"/fonts/{Doto,Geist}{.ttf,-OFL.txt} "$base/tubes@local/fonts/"
install -m644 "$wall/COPYING" "$base/wallpaper/"
install -m644 "$src/README.md" "$src/../COPYING" "$base/"
magick "$wall/tubes-d.jxl" -depth 8 -resize 2560x2560 -sampling-factor 4:4:4 -quality 97 "$base/wallpaper/Tubes.jpg"
cat > "$base/wallpaper/CREDITS.md" <<'CREDITS'
# Series of Tubes
Dark wallpaper © 2026 Jakub Steiner, from GNOME Backgrounds 51.0.1.
The portable build resizes the image to 2560 px and converts JPEG XL to JPEG for GTK 3.
It retains the same Creative Commons Attribution-ShareAlike 3.0 license.
https://creativecommons.org/licenses/by-sa/3.0/
https://gitlab.gnome.org/GNOME/gnome-backgrounds/-/tree/51.0.1/backgrounds
See COPYING for the original notice. No endorsement is implied.
CREDITS
tar -C "$scratch" --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -czf "$output" Matrix-Portable
