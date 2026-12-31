#!/bin/bash
# Run on a private bus and virtual monitor with a throwaway Downloads folder.
set -euo pipefail
cd "$(dirname "$0")/.."
source qa/environment.sh reveal
mkdir -p "$HOME/Downloads" "$XDG_DATA_HOME"/{dbus-1/services,applications}
touch "$HOME/Downloads/sample file.txt" "$HOME/Downloads/other.txt"
cp packaging/io.local.MatrixFiles.desktop "$XDG_DATA_HOME/applications/"
cat >"$XDG_CONFIG_HOME/mimeapps.list" <<END
[Default Applications]
inode/directory=io.local.MatrixFiles.desktop;
END
cat >"$XDG_DATA_HOME/dbus-1/services/org.freedesktop.FileManager1.service" <<END
# Matrix Files
[D-BUS Service]
Name=org.freedesktop.FileManager1
Exec=/usr/bin/python3 -IB '$PWD/app.py' --gapplication-service
END
export WORK="$PWD"
dbus-run-session -- timeout 30 mutter --wayland --headless --no-x11 --virtual-monitor 1440x900 -- \
    dbus-run-session -- bash -ec '
       args=(--session --dest org.freedesktop.FileManager1 --object-path /org/freedesktop/FileManager1)
       invoke() {
           gdbus call "${args[@]}" --method org.freedesktop.FileManager1."$1" "$2" ""
       }
       target="file://$HOME/Downloads/sample%20file.txt"
       invoke ShowItems "[\"$target\",\"file://$HOME/Downloads/other.txt\"]"
       invoke ShowFolders "[\"file://$HOME/Downloads\"]"
       invoke ShowItemProperties "[\"$target\"]"
       if invoke ShowFolders "[\"file://$XDG_DATA_HOME/quietguard/.decoys\"]"; then exit 1; fi
       python3 -B qa/reveal_handoff.py
       echo "FILE-REVEAL PASS"
    '
