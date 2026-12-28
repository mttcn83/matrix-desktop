# Matrix for GNOME 51

The top edge reveals the panel over an app. Hover the centre to expand. Scroll over the island to switch activities. The small companion opens a second activity. Click the centre to open the island immediately. Right-click for the calendar. Middle-click toggles playback. Click the pin to keep the expanded view open.

* Tap Super for the launcher. Super + W or the active workspace dot opens Overview, as does F3 from the launcher. Super + / also opens the launcher. Tab or Shift + Tab changes views. Use arrows and Page Up or Page Down to browse. Enter opens or switches, Ctrl + Enter requests a new window, Ctrl + P toggles a favourite and Esc closes.
* Super + Shift + / opens and pins the island or closes it.
* Click the record to switch players when more than one is available. The seek bar supports pointer, wheel and keyboard for players that implement MPRIS seeking. Available actions depend on the app.
* Choose Lyrics in the player or press Super + Shift + Y. Scroll or use the arrow keys to read ahead. Click a timed line to seek if the player allows it. Back to live or Home returns to the current line. Backspace returns to the player. Press Esc to close the island. The reader temporarily pins the island.
* Set minutes with – and +, click the timer to start, use pause or stop. The bell toggles GNOME Do Not Disturb. A red minus inside a circle means banners are off. Inbox uses GNOME's own notifications and app actions. The calendar button is always available. In the inbox, arrows browse messages, Delete dismisses and Backspace returns.
* Drag the large desktop digits to move them. Right-click resets the position. Click the circular graphic to cycle through available faces. The timer runs inside the shell extension. Ending the session or disabling the extension cancels it.
* This build targets GNOME Shell 51 on Fedora. It uses the desktop's installed Python 3, PyGObject, GTK 4 and GdkPixbuf in an on-demand subprocess. It keeps local LED grids in the XDG cache directory under tubes-matrix. Icons update when apps change and when their source files change. Unreadable icons fall back to the app initial. This affects the custom launcher and dock only.
* This folder contains the extension. The separate font files belong in the user's local fonts folder as well.

## System activity

Hover to open the clock or player. Click **System** beside the pin to see CPU, GPU, RAM, VRAM, fan speeds and temperatures. In the player, look for the bar graph in the same spot. You can also scroll through activities to reach System. **Super + Shift + U** opens and pins System. Press it again to close.

Click a row to expand its history and click again to fold it away. White dots show utilization in percent. Red dots show temperatures in °C. The two peaks can come from different samples. The graph starts at 10 seconds and grows to one minute. The arrow returns to the previous activity. **Processes** opens GNOME System Monitor. You can use the arrow keys to focus rows, Enter to inspect, Backspace to step back and Escape to close.

Hovering starts no sensor reads. The collector starts when you open System and stops as soon as you leave that view. Samples stay in memory for that view. CPU shows the change in busy time across all threads. RAM uses available memory, and its temperature is the highest reading from the DIMMs. With Nouveau the island reads device-wide VRAM directly and shows the GPU fan speed where available. A dash means a sensor didn't report a value. NVIDIA's driver enables the NVML path for GPU use and temperature. VRAM temperature appears only if reported. The monitor skips a sleeping graphics card.

## Captures and Quick Settings

With **Matrix Shortcuts** enabled, **Super + Shift + S** and **Super + Shift + X** capture the monitor under the pointer. The Quick Settings camera takes the same shot while leaving the menu open. A camera and check mark appear on the captured screen. GNOME controls storage and clipboard policy. The shortcut excludes lock and login screens. The extension leaves the Print key at your existing setting.

The companion also binds **Super + Q** to close the window under the pointer and **Super + Alt + wheel** to move the focused window between workspaces. **Super + Ctrl + Q** force quits the focused app and may discard unsaved work. You can disable the companion independently of the main panel.

## Lyrics and timing

The reader checks local UTF-8 files first. Put `Artist - Title.lrc` or `Artist - Title.txt` in `$XDG_DATA_HOME/tubes-matrix/lyrics` (normally `~/.local/share/tubes-matrix/lyrics`). Use the MPRIS names before provider cleanup. Join multiple artists with a comma and a space. Omit the prefix when the artist is absent. Replace slashes and backslashes with underscores. Changes are detected automatically. LRC files take priority over plain text. The limit is 256 KiB and 1,200 lines.

Each LRC timestamp marks the start of a line. For example, `[00:01.250]Rain reaches the station` appears at 1.25 seconds. A timestamp on its own marks silence. Positive LRC offsets advance the lyrics. Plain text scrolls manually.

Three independent options default to off on new installs. An upgrade preserves existing user settings. Run only the command for a feature you want, from the installed `tubes@local` directory. Change `true` to `false` to turn it off.

* **Online lookup** can send the title, artist, album and duration to [LRCLIB](https://lrclib.net/docs), then artist and title to [lyrics.ovh](https://github.com/NTag/lyrics.ovh) if needed. Lookup runs only while the reader is open and sends no audio. The reader caches up to 12 results in memory.

```sh
gsettings --schemadir "$PWD/schemas" set org.gnome.shell.extensions.tubes lyrics-online true
```

* **Local timing** runs a separately installed worker with lyric text and available local audio paths. Only enable this if you already have a trusted compatible worker. A timed local file always takes precedence.

```sh
gsettings --schemadir "$PWD/schemas" set org.gnome.shell.extensions.tubes lyrics-local-worker true
```

* **Browser timing** sends lyric lines, timestamps and playback position to a compatible local browser bridge for Brave. Only enable this if you have installed and trust the bridge.

```sh
gsettings --schemadir "$PWD/schemas" set org.gnome.shell.extensions.tubes lyrics-tab-bridge true
```

Neither optional timing tool ships with Matrix. Closing the reader cancels pending lookups, stops the worker and disconnects from the bridge.

## GNOME 51 integration

- A standalone Mutter overlay-key signal opens the launcher. The original handler is unblocked on disable. Allow the monitor shortcut and overlay key during the launcher grab, restoring the previous modes on release.
- The tray still owns notification delivery, urgency, actions and expiry. Only the banner bin’s two animation calls are intercepted in banner.js. Retest this and the screenshot source filter in capture.js after GNOME Shell changes.
- The custom inbox reads current Shell notification objects in memory. No copy of notification content is written to disk.

## Fonts and icons

Geist and a round-axis instance of Doto ship with their respective SIL Open Font License 1.1 notices in `fonts/`. The launcher samples icons from installed applications and local themes. If no icon can be decoded, it shows the app’s initial.
