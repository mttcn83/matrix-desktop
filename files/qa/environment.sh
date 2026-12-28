# Shared disposable profile for integration tests. Caller supplies the tools on PATH.
umask 077
mkdir -p .scratch
RUN=$(mktemp -d "$PWD/.scratch/$1-XXXXXXXX")
export RUN
echo "$RUN"
export HOME="$RUN/home" XDG_CONFIG_HOME="$RUN/config" XDG_CACHE_HOME="$RUN/cache"
export XDG_STATE_HOME="$RUN/state" XDG_RUNTIME_DIR="$RUN/run" XDG_DATA_HOME="$RUN/share"
export XDG_CONFIG_DIRS=/etc/xdg XDG_DATA_DIRS=/usr/local/share:/usr/share
export GSETTINGS_BACKEND=keyfile GTK_A11Y=none GSK_RENDERER=cairo LANG=C.UTF-8 LC_ALL=C.UTF-8
unset WAYLAND_DISPLAY DISPLAY DBUS_SESSION_BUS_ADDRESS SESSION_MANAGER XAUTHORITY
unset DBUS_STARTER_ADDRESS DBUS_STARTER_BUS_TYPE FONTCONFIG_FILE FONTCONFIG_PATH
unset PYTHONHOME PYTHONPATH GTK_THEME GTK_PATH G_APPLICATION_SERVICE XDG_CURRENT_DESKTOP
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$XDG_STATE_HOME" "$XDG_RUNTIME_DIR" "$XDG_DATA_HOME"
if [[ $1 != setup && -d ../desktop/tubes@local/fonts ]]; then
    mkdir -p "$XDG_DATA_HOME/fonts"
    cp ../desktop/tubes@local/fonts/*.ttf "$XDG_DATA_HOME/fonts/"
fi
if [[ $1 != setup && -d ../desktop/app-theme/gtk-4.0 ]]; then
    cp -r ../desktop/app-theme/gtk-4.0 "$XDG_CONFIG_HOME/"
fi
