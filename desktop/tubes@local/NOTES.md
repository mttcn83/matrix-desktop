# Matrix for GNOME

The top edge reveals the panel over an app. Hover the centre to expand. Scroll over the island to switch activities. The small companion opens a second activity. Click the centre to open the island immediately. Right-click for the calendar. Middle-click toggles playback. Click the pin to keep the expanded view open.

* Tap Super for the launcher by default. In Matrix Tour, choose **GNOME Overview** under **Super opens** to change what a solo tap does. Super + W or the active workspace dot opens Overview, as does F3 from the launcher. Super + / also opens the launcher. Tab or Shift + Tab changes views. Use arrows and Page Up or Page Down to browse. Enter opens or switches, Ctrl + Enter requests a new window, Ctrl + P toggles a favourite and Esc closes.
* Super + Shift + / opens and pins the island or closes it.
* Click the record to switch players when more than one is available. The seek bar supports pointer, wheel and keyboard for players that implement MPRIS seeking. Available actions depend on the app.
* Choose Lyrics in the player or press Super + Shift + Y. Scroll or use the arrow keys to read ahead. Click a timed line to seek if the player allows it. Back to live or Home returns to the current line. Backspace returns to the player. Press Esc to close the island. The reader temporarily pins the island.
* Set minutes with – and +, click the timer to start, use pause or stop. The bell toggles GNOME Do Not Disturb. A red minus inside a circle means banners are off. Inbox uses GNOME's own notifications and app actions. The calendar button is always available. In the inbox, arrows browse messages, Delete dismisses and Backspace returns.
* Drag the large desktop digits to move them. Right-click resets the position. Click the circular graphic to cycle through available faces. The timer runs inside the shell extension. Ending the session or disabling the extension cancels it.
* The stable target is Fedora with GNOME Shell 51. Ubuntu GNOME support is experimental on 26.04 LTS (Shell 50) and 26.10 (Shell 51). It uses the desktop's installed Python 3, PyGObject, GTK 4 and GdkPixbuf in an on-demand subprocess. It keeps local LED grids in the XDG cache directory under tubes-matrix. Icons update when apps change and when their source files change. Unreadable icons fall back to the app initial. This affects the custom launcher and dock only.
* This folder contains the extension. The separate font files belong in the user's local fonts folder as well.

## Launcher folders

Type `files` and press **Enter** for Matrix Files when installed. Search for `nautilus` for GNOME Files. The unfiltered grid and your pin order stay the same.

Press **Ctrl + L** to show the standard folders configured on this computer. Type to narrow the results or press **Ctrl + L** again to return to Apps. You can also type `files doc` or `downloads` directly. **Enter** opens the folder in Matrix Files when available, otherwise in your system file manager. **Ctrl + C** copies the path unless you have selected text in the search box.

## Tools and passage repeat

Press **Ctrl + K** in the launcher. Enter a calculation or unit conversion and press Enter to copy the result. Type `:` to browse visitors. The Tools tab also opens the timer, monitor, settings and inbox.

To repeat part of a seekable track, choose **Loop** to mark A, then **Set B** at least a second later. Press **A–B ×** to stop. A track change or seek outside the passage clears the markers.

From Apps or Tools, type `timer` for the four presets, `timer 12m` or `focus 1h 15m`. Starting a timer also sets the island’s preferred duration. You can pause, resume or cancel an active timer from the launcher without replacing it.

In Lyrics, **Ctrl + click** a line or browse and press **Ctrl + Enter** to loop it. Both the line and its neighbor need seekable times. For lines under a second, Matrix includes the next line when its end is known and the pair lasts at least a second. Repeat the shortcut on the same line or press **A–B ×** to clear. Predicted highlights never become loop points.

## Panel height

Open **Matrix Settings → Island → Panel height**. The slider applies live from 36 to 64 logical pixels. The reset button restores 54 px. The side pills and clock scale together, while the expanded player keeps its reading size.

## Dock

If you prefer another dock, turn off **Show Matrix dock**. This releases the bottom edge and keeps your pins and launcher. During guided setup, turning off **Matrix dock** leaves Ubuntu Dock alone. If an earlier install disabled another dock, re-enable it in GNOME Extensions.

Expand **Intelligent autohide** to choose a **Dodge windows** mode on the primary display.

| Mode | When the dock hides |
| --- | --- |
| Desktop only (default) | When an app is visible |
| All windows | When a window covers the dock |
| Focused app | When a window from the focused app covers it |
| Maximized windows | When a window is maximized |
| Always on top | During fullscreen playback or apps |
| Edge only | Until you reveal it |

Enable **Reveal at bottom edge** and move to the bottom center to bring the dock back. **Allow in fullscreen** extends this to fullscreen apps. **Push to show** requires pressure against the edge. Increase **Pressure threshold** to reduce accidental reveals. **Show for urgent notifications** briefly reveals the dock when an app requests attention. Animation duration and show and hide delays are in seconds.

The dock starts with your default browser and file manager. Up to eight spots are shared by pins and your most-used apps. Other running apps follow when space permits. Suggestions use GNOME’s local app ranking and respect **Remember App Usage**. They wait until your pointer leaves the dock before changing places.

Right-click an app to **Pin to dock**, **Unpin from dock** or **Hide from dock**. Unpinned and hidden apps stay out of suggestions, even while running. To bring one back, select it in the launcher and choose **Pin** or press **Ctrl + P**. The launcher’s **Pinned** tab shares the same list. GNOME Overview keeps its own favorites.

## System activity

Hover to open the clock or player. Click **System** beside the pin to see CPU, GPU, RAM, VRAM, fan speeds and temperatures. In the player, look for the bar graph in the same spot. You can also scroll through activities to reach System. **Super + Shift + U** opens and pins System. Press it again to close.

Click a row to expand its history and click again to fold it away. White dots show utilization in percent. Red dots show temperatures in °C. The two peaks can come from different samples. The graph starts at 10 seconds and grows to one minute. The arrow returns to the previous activity. **Processes** opens GNOME System Monitor. You can use the arrow keys to focus rows, Enter to inspect, Backspace to step back and Escape to close.

Hovering starts no sensor reads. The collector starts when you open System and stops as soon as you leave that view. Samples stay in memory for that view. CPU shows the change in busy time across all threads. RAM uses available memory, and its temperature is the highest reading from the DIMMs. With Nouveau the island reads device-wide VRAM directly and shows the GPU fan speed where available. A dash means a sensor didn't report a value. NVIDIA's driver enables the NVML path for GPU use and temperature. VRAM temperature appears only if reported. The monitor skips a sleeping graphics card.

## Shortcut choices

Open **Matrix Tour** and advance to **Choose your shortcuts** to enable or disable each combination. Super + F uses GNOME’s fullscreen binding. The optional Super + Ctrl gesture opens Overview after both keys lift. It ignores extra keys and stays off with Sticky Keys. Existing modifier-only Overview bindings migrate when the extension starts. Other accelerators are preserved. Super + Ctrl + Q force quits the focused app and may discard unsaved work.

## Captures and Quick Settings

With **Matrix Shortcuts** enabled, **Super + Shift + S** and **Super + Shift + X** capture the monitor under the pointer. The Quick Settings camera takes the same shot while leaving the menu open. A camera and check mark appear on the captured screen. GNOME controls storage and clipboard policy. The shortcut excludes lock and login screens. The extension leaves the Print key at your existing setting.

The companion also binds **Super + Q** to close the window under the pointer and **Super + Alt + wheel** to move the focused window between workspaces. **Super + Ctrl + Q** force quits the focused app and may discard unsaved work. You can disable the companion independently of the main panel.

## Lyrics and timing

The reader checks local UTF-8 files first. Put `Artist - Title.lrc` or `Artist - Title.txt` in `$XDG_DATA_HOME/tubes-matrix/lyrics` (normally `~/.local/share/tubes-matrix/lyrics`). Use the MPRIS names before provider cleanup. Join multiple artists with a comma and a space. Omit the prefix when the artist is absent. Replace slashes and backslashes with underscores. Changes are detected automatically. LRC files take priority over plain text. The limit is 256 KiB and 1,200 lines.

Open **Matrix Settings** from the launcher, Quick Settings or the extension preferences. **Show lyrics** controls the reader and shortcut. **Find missing lyrics online** sends title, artist, album and duration to [LRCLIB](https://lrclib.net/docs) and may send artist and title to [lyrics.ovh](https://github.com/NTag/lyrics.ovh). Both online lookup and live player access start off. Lookup runs only in the reader and caches up to 12 results in memory.

With **Match lyrics to the vocals** off, LRC timestamps mark line starts and positive offsets advance the lyrics. Text without timestamps scrolls manually. With matching enabled, choose **Start with matching timestamps** to see timed lines immediately. The [English model](../../lyrics/README.md) checks an authorized stream for changes in the intro and later verses. A different-length reference needs two agreeing vocal starts before its timeline takes effect. Corrections apply to line clicks too. Close and reopen the reader during the same playback to pick up the confirmed timing. When you return to the same recording in the same player within 30 minutes, Matrix can start with a confirmed correction and check it again. Changing timing permissions or source cues clears remembered timing. Leave that switch off for timing from audio alone. Choose Spotify desktop, Brave or other supported players under **Audio sources**. Browser access covers an app stream that may include several tabs. Closing the reader stops live analysis.

If the recording starts early or late, **Shift + click** a timed line as you hear it start. You can also scroll to the line and press **Shift + Enter**. This moves the timeline without seeking and pauses automatic matching for this playback. **Undo timing** returns to the automatic check. Ordinary clicks still seek to the selected line.

## Appearance

**Hide over maximized windows** is on by default. Move to the top edge to reveal the panel. Turn it off to keep the panel floating over windows without changing their size. Fullscreen stays clear. Choose Matrix, Mono or Original to change both the dock and launcher. The GNOME overview retains its own icons.

## GNOME 51 integration

- Matrix intercepts Mutter’s overlay-key signal only in launcher mode. Choosing Overview or disabling the extension restores the native handler. Allow the monitor shortcut and overlay key during the launcher grab, restoring the previous modes on release.
- The tray still owns notification delivery, urgency, actions and expiry. Only the banner bin’s two animation calls are intercepted in banner.js. Retest this and the screenshot source filter in capture.js after GNOME Shell changes.
- The custom inbox reads current Shell notification objects in memory. No copy of notification content is written to disk.

## Fonts and icons

Geist and a round-axis instance of Doto ship with their respective SIL Open Font License 1.1 notices in `fonts/`. The launcher samples icons from installed applications and local themes. If no icon can be decoded, it shows the app’s initial.
