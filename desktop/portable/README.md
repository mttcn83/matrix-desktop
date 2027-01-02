# Matrix Portable

Experimental desktop shell for composited X11 and Wayland sessions with the layer-shell protocol. On GNOME, use the original Matrix extension. This preview runs separately from the GNOME installer and updater.

## Desktop coverage

Preview builds ran in virtual machines with stock panels hidden and software rendering. The dock, launcher, folders, island and quick controls were exercised across the following sessions.

- X11 desktops included Xfce, Cinnamon, MATE, LXQt, LXDE and Budgie.
- X11 window managers included i3, Openbox, bspwm, awesome, Fluxbox, Qtile, XMonad and dwm.
- Wayland sessions included KDE Plasma, Sway, Hyprland, labwc, Wayfire and niri. The niri session ran inside Sway. Wayfire’s additional window animation was off.

The 1.2 dock changes were retested on LXDE and Sway. Physical GPUs, fractional scaling and secondary displays remain unverified. Hide stock panels yourself if they cover the screen edges. To remove the preview, quit Matrix and delete the extracted folder.

## Run the preview

Extract the archive and run these commands from the extracted Matrix-Portable folder, inside the graphical session as your regular user. Use a second terminal for the last two commands.

```sh
./portable/matrix-portable --autohide
./portable/matrix-portable --toggle
./portable/matrix-portable --quit
```

For the closest match to the recordings, hide any stock panels and docks first. Matrix does not remove them or change your login session. It does not install a shortcut. To open the launcher from a hotkey, bind the full path to the executable followed by `--toggle` in your desktop or window manager.

* Without `--autohide`, the dock stays visible. With it, move to the middle of the bottom edge and move up to the icons. On X11 with libwnck, a window covering the top edge also tucks away the panel until you point at that edge.
* On Wayland, Matrix reserves 54 logical pixels for the top controls and 90 for a permanently visible dock. Use `--overlay` to let windows fill those areas instead.
* `--keep-wallpaper` leaves the existing background visible. `--wallpaper PATH` loads a GTK-readable image. Neither option writes the session's wallpaper setting.
* On X11, use `--unmanaged` if your window manager tiles the clock. This is automatic when the desktop identifier is dwm, XMonad or Qtile.
* Exit Matrix before restarting it with different options. A second invocation toggles the existing launcher.

## Requirements

Python 3.10+, PyGObject, GTK 3 with GObject introspection, Pycairo, the GI Cairo bridge, fontconfig and a session D-Bus. Wayland requires GTK Layer Shell and a compositor that implements it. For X11, enable the window manager's compositor or run picom. X11 window switching and overlap detection use libwnck. On Debian 13 the relevant packages are available with the following command.

```sh
sudo apt install python3-gi python3-cairo python3-gi-cairo gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1 gir1.2-wnck-3.0 adwaita-icon-theme xdg-user-dirs
```

## Controls

* Click the week in the expanded clock to open the calendar. The focus timer shows a confirmation when it ends.
* Choose **Screenshot** in Quick Settings or bind `./portable/matrix-portable --screenshot` to a shortcut while Matrix is running. X11 captures the primary monitor. On Wayland this requires grim and a compositor that allows screencopy. Grim captures all outputs. The PNG goes into the Screenshots folder under Pictures, or under Home when Pictures is unset. Matrix confirms its own saves and leaves other screenshot tools alone.
* Hover over the top center to expand the island. Click to pin it, right-click to close it. The calendar, timer and system monitor are available from the island. Playing media uses the session's MPRIS player. Volume control appears when a working WirePlumber sink is available.
* Click the upper-left grid or the last dock icon. Type to search, use arrows to select, Enter to open, Tab to change sections and Escape to dismiss. Ctrl+L shows configured user folders, Ctrl+K shows tools and Ctrl+P toggles a pin. Type `screenshots` to open the Screenshots folder after your first capture.
* Right-click a dock icon to pin or hide it. On X11 with libwnck, choose a window by title. On Sway, Hyprland or niri, select **Find windows…** to search by app name. Clear the search with Ctrl+U if the app uses another name. Middle-click or choose **New window** when the desktop entry supplies that action.
* Ctrl+W opens Windows on compatible X11 desktops and on Sway, Hyprland or niri with the compositor's command-line client on PATH. F5 reloads a native Wayland window list. Buttons at the upper left switch available workspaces where supported.
* Drag the clock, right-click to reset it, middle-click to change time format or click to animate the dial. Clock position, pins, exclusions and counts of apps launched through Matrix stay in `$XDG_CONFIG_HOME/matrix-portable` (normally `~/.config/matrix-portable`).

## Scope

Matrix draws on the primary display or the first display the compositor reports. It cannot replicate every GNOME extension integration. The GNOME overview, system notification inbox, live lyrics, Matrix Settings, wallpaper rotation and Full-edition apps are outside this preview. Some minimal X11 window managers lack the desktop or window-list protocol. Plasma exposes workspace switching through KWin, with no native Windows tab in this build. Application lists, status icons, focus behavior and scaling depend on the environment. Use the recordings as compatibility examples, not hardware benchmarks.

## Build from the Matrix source tree

Run `desktop/portable/package.sh /path/to/Matrix-Portable-Experimental.tar.gz`. Building requires GNU tar and ImageMagick with JPEG XL support. The archive includes a converted wallpaper, the original font licenses, dot masks, code and tests. The original desktop extension and public archives stay untouched. Run the GUI tests only inside an isolated display, session bus and temporary account as described in the test modules.
