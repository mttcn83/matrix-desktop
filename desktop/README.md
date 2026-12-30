# Matrix desktop

Matrix adds a dot clock, launcher with calculations and conversions, A–B repeat, media and lyric controls, notification inbox, focus timer and on-demand system monitor to **GNOME Shell**. The [control guide](tubes@local/NOTES.md) covers shortcuts, local files and the optional integrations. The desktop works with or without the companion, app theme and terminal.

**[Experimental](../README.md#experimental)** · Ubuntu GNOME support is experimental on 26.04 LTS (Shell 50) and 26.10 (Shell 51). Use Matrix Setup to handle the Ubuntu Dock and per-user settings.

## Install from the release

You need GNOME Shell 50 or 51, the GNOME Extensions CLI and a system `/usr/bin/python3` with PyGObject, GTK 4 and GdkPixbuf. The optional app theme also uses GTK 3. Sensor availability depends on your hardware and drivers.

1. Check the published checksums and open a terminal in the directory containing the downloaded ZIP files. Run as your desktop user. These commands install the main extension and register the bundled fonts for your account.

```bash
gnome-extensions install Matrix.shell-extension.zip
data="${XDG_DATA_HOME:-$HOME/.local/share}"
ext="$data/gnome-shell/extensions/tubes@local"
fonts="$data/fonts/Matrix"
mkdir -p "$fonts"
cp -n "$ext"/fonts/*.ttf "$ext"/fonts/*-OFL.txt "$fonts/"
fc-cache "$fonts"
```

2. For one-key-combination monitor capture, install the optional companion. Disable any earlier shortcut extension that handles the same keys first. The new companion has a separate identifier and uses its own settings. **Super + Ctrl + Q** force quits the focused application and can discard unsaved changes.

```bash
gnome-extensions install Matrix-Shortcuts.shell-extension.zip
```

3. Sign out and back in so Shell discovers the new extensions and fonts. Enable Matrix in Extensions or run the following commands. Skip the second command if you left out the companion.

```bash
gnome-extensions enable tubes@local
gnome-extensions enable shortcuts@matrix.local
```

By default, **Super** opens the launcher, **Super + W** opens Overview and **Super + Shift + U** opens System. Choose **GNOME Overview** under **Super opens** on the shortcuts page in Matrix Tour to change the solo key. Open the player and choose **Lyrics** to read local files. In Quick Settings, the sliders beside the camera open **Matrix Settings** and the gear opens **GNOME Settings**. You can also run `gnome-extensions prefs tubes@local` to change icons, island behavior and [lyrics settings](tubes@local/NOTES.md#lyrics-and-timing). For acoustic timing use the full setup bundle for your distribution.

For an upgrade, back up the previous extension directory first. The CLI normally refuses to replace an existing extension. Add `--force` to the install command only when you intend to replace that copy. The font copy step skips existing files. Check for older font versions if the dot face looks wrong.

## Optional GTK theme

From the source archive’s `desktop/` directory, check the CSS against your installed GTK versions before applying it. The installer stops if it finds different existing stylesheets. Reopen apps to see the change. GTK 4 uses the dark palette when the system requests dark mode and standard contrast. GTK 3 inherits the system palette.

```bash
python3 -B app-theme/check.py && bash app-theme/theme.sh --install
```

To remove the app theme, run `bash app-theme/theme.sh --remove` from the same directory. This preserves edited stylesheets. To stop the shell customizations, disable Matrix and Matrix Shortcuts in Extensions. Remove them there if you no longer want them. The fonts can stay installed.

## Check the sources

Run the offline tests and schema checks from `desktop/` with Python 3.11 or later and GLib tools.

```bash
python3 -B -m unittest -q test_sensors test_lyrics test_icons
gjs -m test_timing.js
glib-compile-schemas --strict --dry-run tubes@local/schemas
glib-compile-schemas --strict --dry-run shortcuts@matrix.local/schemas
```
