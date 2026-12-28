#!/bin/bash
set -eu
test "$HOME" = "$RUN/home"
mkdir "$HOME/Test folder Ω"
mkdir "$HOME/-Second copy"
original_dock=$(gsettings get org.gnome.shell favorite-apps)
original_home=$(gsettings get org.gnome.settings-daemon.plugins.media-keys home)
python3 -IB packaging/defaults.py apply
python3 -IB packaging/defaults.py apply
test "$(xdg-mime query default inode/directory)" = io.local.MatrixFiles.desktop
gio open "$HOME/Test folder Ω"
python3 -B qa/verify_open.py "$HOME/Test folder Ω"
gio open "$HOME/-Second copy"
python3 -B qa/verify_open.py "$HOME/-Second copy"
# A normal launcher may exit as soon as the new app window is handed off.
# Observe it after idle shutdown would have torn down a missing window.
sleep 6
python3 -B qa/verify_open.py "$HOME/-Second copy"
python3 -IB packaging/defaults.py restore
test "$(xdg-mime query default inode/directory)" = "$INITIAL_FOLDER_APP"
test "$(gsettings get org.gnome.shell favorite-apps)" = "$original_dock"
test "$(gsettings get org.gnome.settings-daemon.plugins.media-keys home)" = "$original_home"
# Starting a new cycle must respect later user customizations.
gsettings set org.gnome.settings-daemon.plugins.media-keys home "['<Super>h']"
python3 -IB packaging/defaults.py apply
python3 -IB packaging/defaults.py restore
test "$(gsettings get org.gnome.settings-daemon.plugins.media-keys home)" = "['<Super>h']"
echo 'registration test passed'
