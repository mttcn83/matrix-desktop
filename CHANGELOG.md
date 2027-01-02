# Matrix Desktop release notes

## Matrix Desktop v1.2.0 — Espelette Pepper

## New features

- Right-click a GNOME dock icon to switch between its windows. Middle-click or choose **New window** to open another one in supported apps.
- Type `time Tokyo` or `time 9am London to New York` in the launcher. Enter copies the destination time, date and UTC offset. Add a date to plan ahead, for example `time 2027-03-20 9am London to New York`.
- Type `screenshot` in the GNOME launcher to select a screen, window or area. Type `screenshots` to open the folder.
- In Matrix Notes, click the arrow beside the checklist count or press **F4** to jump to the next unfinished item. **Shift + F4** goes back.

## Improvements

- The time converter works offline and flags skipped or repeated local times at daylight-saving changes.
- Matrix Portable lists windows in the dock menu on X11 with libwnck. On Sway, Hyprland and niri, **Find windows** opens a filtered search. Apps that advertise a new-window action also support middle-click.
- Portable adds a Screenshots folder shortcut and a dark dock menu that respects high-contrast themes.

## Bug fixes

- A pause or cancel command for an expired timer now returns to the presets.
- Matrix Notes keeps the window controls visible at 390 px wide.

## Installation

On GNOME 50 or 51, open **Matrix Settings → Updates**. Sign out and back in to load build 33. Notes is included in Full.

For other desktops, download **Matrix-Portable-Experimental.tar.gz** and follow the [Portable guide](https://github.com/mttcn83/matrix-desktop/blob/rolling-v1.2.0/desktop/portable/README.md). Portable remains experimental and runs separately from the GNOME installer.

## Matrix Desktop v1.1.1 — Dill Seed

### New features

- **Matrix Portable** adds experimental support for composited X11 and Wayland desktops with layer shell. It runs separately from the GNOME installer.
- Portable includes the animated dock, launcher, clock, media controls, focus timer and system monitor. Select the week beside the clock to open the calendar.
- Portable can save screenshots from Quick Settings on X11 and supported Wayland compositors with grim.

### Improvements

- The compact island has more even spacing between the icon and date. Its day and night symbols follow local time.
- The dock and launcher display Galculator as **Calculator**. Searching for its original name still works.

### Bug fixes

- GNOME rechecks the pointer before hiding the dock and keeps it open while crossing the bottom gap.
- Closing the island or dock no longer ends compositing for a visible screenshot confirmation. **Reduce overlay flicker** now covers all three.
- Portable checks the pointer again after menus close and waits for the final menu frame before saving a screenshot.

### Installation

GNOME 50 and 51 users can update in **Matrix Settings → Updates** and sign out and back in to load build 32.

For other desktops, download **Matrix-Portable-Experimental.tar.gz**, extract it and follow the [Portable guide](https://github.com/mttcn83/matrix-desktop/blob/rolling-v1.1.1/desktop/portable/README.md). The preview uses one display. It does not include live lyrics, GNOME Overview, Matrix Settings or the Full edition apps.

## Matrix Desktop v1.1.0 — Dill Seed

### New features

- **QuietGuard** offers local file activity alerts in the Full edition. Turn it on in Matrix Tour or Matrix Settings.
- **Nightshift** adds 15 wallpapers to the setup tour in both editions. Matrix Settings can rotate them daily or weekly, keep one fixed or use a local picture.
- **Desktop clock** picks a starting position for each wallpaper and remembers where you drag it.
- **Matrix Settings → Updates** checks for stable releases, shows release notes and installs verified downloads. You choose when to sign out.
- **Panel height** adjusts the island, clock and side controls from 36 to 64 px.
- **Intelligent autohide** adds window dodging, edge pressure, fullscreen and urgency options, and adjustable animation and reveal delays.
- **Folder shortcuts** let you open common folders from the launcher with Ctrl + L. Press Ctrl + C to copy the selected path.
- **Matrix Files** filters the current folder by name with Ctrl + I. Ctrl + F still searches subfolders.
- **Launcher timers** support presets, custom durations, pause, resume and cancellation. Type `timer 15m` to start a 15-minute timer.
- **Lyrics** can repeat a timed line with Ctrl + click or Ctrl + Enter.
- **Full edition** adds Ctrl + Shift + T to reopen closed tabs in Files and Ctrl + G to find text in the current note.

### Improvements

- Searching for `files` puts Matrix Files first when installed. Search for `nautilus` to open GNOME Files.
- Matrix Files handles local “Show in folder” requests from browsers and selects downloaded files. Full setup selects it by default.
- Files adds adjustable icon sizes and new folder and document icons. Changing views preserves the selection.
- Matrix apps use dedicated dot icons in the launcher and dock.
- Lyric timing follows longer phrases in fast passages more closely.
- Full and Shell Only use the low-RAM Pico Scribe Song CPU model. Vocal matching requires AVX-VNNI or AVX512-VNNI. Supplied timestamps work on other CPUs.
- The lyric reader checks the first audio block for an opening word. A new classifier trained on singing, rap and speech helps identify the next line when a consonant is hard to hear.
- The reader recognizes repeated lines across punctuation changes. Fast passages, sustained notes and overlapping voices can still throw off the timing.
- Fresh installs keep an active Dash to Dock or Dash to Panel and leave the Matrix dock off by default.
- Each minor series has a spice codename. All 1.1.x releases use Dill Seed.

### Bug fixes

- Screenshot confirmation works when GNOME omits the preview.
- Files excludes QuietGuard folders from Storage, search and disk usage. Unavailable bookmarks stay hidden until the drive reconnects.
- Fading icons no longer bypass the dock pressure setting or stay raised after a context menu closes.
- Attached dialogs now count when the dock checks for overlapping windows.
- Confirming a predicted lyric line no longer adds the full recognition delay to the next cue.
- Files restores closed tabs even when the location field has focus. Notes search wraps in both directions.

### Installation

[Install or upgrade to v1.1.0](https://github.com/mttcn83/matrix-desktop/blob/rolling-v1.1.0/README.md#update-matrix) · GNOME 50 and 51 · Shell build 31

Use Matrix Setup to move from an earlier release to 1.1.0. Subsequent updates are available in Matrix Settings. Ubuntu GNOME support remains experimental.

## [v1.0.1](https://github.com/mttcn83/matrix-desktop/releases/tag/rolling-v1.0.1) · Live lyrics

**Live lyrics in Full and Shell Only** · GNOME Shell build 25

- Fast phrases can light between audio packets. The reader follows the pace of measured starts, checks for fresh vocals and clears a stale marker during a break. Predicted lines never become seek points.
- The decoder checks the end of one line against the beginning of the next. It can pick up short phrases after a pause and reject a later copy of words still in the audio window.
- If the opening consonant is hard to hear after silence, Matrix can recheck the sound it already has. A single stray match can no longer jump across a verse faster than playback allows.
- Two distinct phrases can correct the timing even when the model confirms them in reverse order. Duplicate fragments in a single packet cannot establish a correction.
- A permitted streaming player takes priority over similarly named files in Music. No new playback permission is required. Audio stays local and playback continues without a delay.

**Try it** · Reopen your session after updating. In Matrix Settings, enable **Match lyrics to the vocals**, allow the player, then press **Super + Shift + Y** during playback. Leave **Start with matching timestamps** on for an immediate reference when available. Turning it off uses audio alone.

This update improves the live decoder and timing logic around the existing English model. First listens can still lag or miss lines, especially with short entrances, repeated words or a loud mix. A replay can use measured starts from the same player while the sheet remains cached.

## [v1.0.0](https://github.com/mttcn83/matrix-desktop/releases/tag/rolling-v1.0.0) · Rolling

**One installer, two ways to use Matrix.** Choose **1 · Full** for the desktop and native apps or **2 · Shell Only** for the island, launcher, dock, shortcuts and lyrics with your existing tools. Installing Shell Only over Full leaves your other apps in place.

### Try these first

- Open the launcher and press **Ctrl + K**. Jump to the player, focus timer, system monitor, inbox or settings. Type `2 GiB to MB` or `18 * 7`, then press Enter to copy the result. Try a lone `:` if you're curious.
- In the island, choose **Loop**, play at least a second, then choose **Set B**. The ribbon marks the passage. Choose **A–B ×** to stop. A new track or an outside seek clears the loop. The player must support seeking.
- Check **About Matrix** in Matrix Settings to see which build GNOME is running. The update button contacts GitHub only when you click it.
- Watch the launcher selection, the loop marker and the new visitors move. Matrix respects GNOME’s reduced motion preference.

### Included with Full

- **Matrix Notes** saves locally as you type. Pin notes, search text, turn lines into checklists with **Ctrl + Enter**, archive and restore notes or export a text copy.
- **Matrix Clock** compares cities on a shared time slider. Its stopwatch remembers laps and can copy a split table. Try double-clicking the big clock digits.
- **Matrix Files** reuses a Disk Usage scan while you drill down. Mounted ISO images no longer appear as storage drives.

### Lyrics

Live matching can pick up distinctive words midway through a line. A small trained classifier checks transitions between quick phrases. The worker adapts its processing cadence to the voice and CPU load. When a recording has no usable cues, Matrix can reuse measured line starts in memory on replay and bridge short, regular runs while it hears vocals.

New installations start with matching timestamps where available and check them against authorized playback. Online lookup and live audio sources still require separate opt-in. On the first play, audio alone can still lag or miss fast or masked vocals. **Shift + click** a timed line to adjust the current playback.

### Install or update

Run inside x86-64 GNOME Shell 50 or 51 as your desktop user.

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/main/install.sh | bash
```

Sign out and back in to load the updated extensions. Fedora and Experimental setup archives contain the same verified payload. Use Experimental for Ubuntu and other supported GNOME distributions. Standalone extension ZIPs omit the apps and lyric runtime. For a recovery preview, run `~/.local/bin/matrix-uninstall --dry-run`.

This rolling series uses the tag `rolling-v1.0.0` to preserve earlier releases with overlapping version numbers.

## [v0.1.5](https://github.com/mttcn83/matrix-desktop/releases/tag/v0.1.5) · Island, dock and lyric timing

The island now stays visible when you rest the pointer against the top edge over a maximized app. This patch also changes how the dock picks apps and how Lyrics recovers after an intro, pause or seek.

### Island and dock

- Keep the player open through the end of its animation, including when paused. Returning to the island mid-close reverses the motion. **Reduce island flicker** is on by default. You can switch it off in Matrix Settings if your display works without full-frame redraws and you prefer to save power.
- Start with your default browser and file manager pinned. The dock fills spare slots from GNOME’s most-used apps when **Remember App Usage** is on. Icons stay in place while you hover.
- Right-click to pin, unpin or hide an app. To bring one back, select it in the launcher and press **Ctrl + P**. GNOME Overview keeps its own favorites.
- Fresh desktop installs include Bibata Modern Classic. Upgrades preserve your cursor settings.

### Lyrics

- Fast passages after silence or background sound get a fresh high-resolution timing check. A second vocal start can now confirm the first even when it lands just beyond the normal listening window.
- Ignore stale player positions on pause and resume, and clear the previous live highlight after a seek. Corrected timing stays available when you reopen Lyrics during the same playback.
- If the recording starts at a different time, **Shift + click** a line as you hear it start. This moves the lyrics without seeking. Choose **Undo timing** to resume automatic matching.

The English model weights are unchanged. A check needs two agreeing vocal starts. If it cannot confirm a correction, the reader keeps the available timing and offers the shortcut. Noisy mixes, repeated phrases and alternate recordings can still cause misses.

### Install or update

Use the setup archive for your platform. For a custom upgrade, update **Matrix desktop** and the **Pico Scribe Song** component together. Save your work, then sign out and back in once to load the new Shell code.

**Fedora Workstation 45 · GNOME 51 · x86-64**

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/v0.1.5/install.sh | bash
```

**Experimental · Ubuntu 26.04 LTS and 26.10 · GNOME 50 and 51 · x86-64**

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/v0.1.5/install-ubuntu.sh | bash
```

Both commands install the full suite, set Matrix Files as the folder handler and select Fish in Ptyxis. Ubuntu setup also disables Ubuntu Dock for the current user. Live audio access remains opt-in.

## [v0.1.4](https://github.com/mttcn83/matrix-desktop/releases/tag/v0.1.4) · Choose what Super opens

In **Matrix Tour → Choose your shortcuts**, use **Super opens** to pick **Matrix Launcher** or **GNOME Overview**. This changes what happens when you tap Super on its own. Matrix Launcher remains the default.

- Choose GNOME Overview to give GNOME control of the solo key again. You can still use the Applications button or enable **Super + /** to reach the launcher.
- Your individual shortcuts, including **Super + Ctrl**, **Super + W** and the screenshot keys, keep their settings.
- Guided setup saves the choice when you install **Matrix desktop**. In the installed tour the choice saves immediately. After the updated extension loads, you can switch back and forth without signing out again.

### Install or update

For an existing installation, extract **Matrix-Setup-Fedora-x86_64.tar.gz** and run **Matrix-Setup**. Only **Matrix desktop** needs updating for this change. Save your work and sign out and back in once to load the updated Shell extension.

For the full suite on Fedora Workstation 45 with GNOME Shell 51 (x86-64), run this as your regular user. Full setup selects Matrix Files as the default folder handler and Fish in Ptyxis.

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/v0.1.4/install.sh | bash
```

## [v0.1.3](https://github.com/mttcn83/matrix-desktop/releases/tag/v0.1.3) · Choose your shortcuts

Choose the keys you actually use, set up your island and decide how lyrics work without leaving **Matrix Tour**. Reopen it from the launcher to change your choices later.

### What changed

- **Inside the island** lets you choose Matrix, Mono or Original app icons and decide whether the island hides over maximized windows.
- **Choose your shortcuts** gives you 12 independent switches. Pick Super + Q for close under the pointer, Super + F for fullscreen, or Super + Ctrl + Q for force quit. Force quit can discard unsaved work. Choose between three screenshot shortcuts or keep more than one. Each captures the display under the pointer. Other bindings such as Print stay in place.
- **Super + Ctrl** can now open Overview when you release both keys. Pressing a third key cancels that gesture so longer shortcuts can still work. Super + W, launcher, island, monitor and lyrics keys have their own switches.
- **Lyrics and timing** lets you enable the reader, online lookup, Pico Scribe Song and automatic timing correction. Pick Spotify desktop, Brave, other supported players or matching local files separately. Online lookup and live playback access start off on a fresh install.
- **Guided setup** holds choices until you install the selected components. On a new setup, turning off lyrics or the model also deselects the timing component. The installed tour saves changes as you make them.

### Install or update

On Fedora Workstation 45 with GNOME Shell 51 (x86-64), run this in a desktop terminal as your regular user for the full suite.

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/v0.1.3/install.sh | bash
```

Full setup selects Matrix Files as the default folder handler and Fish in Ptyxis. For a desktop-only update, extract **Matrix-Setup-Fedora-x86_64.tar.gz**, run **Matrix-Setup** and select **Matrix desktop** and **Desktop shortcuts**. Save your work and sign out and back in to load the updated Shell extension.

## [v0.1.2](https://github.com/mttcn83/matrix-desktop/releases/tag/v0.1.2) · A tour you can come back to

The one-command installer now opens **Matrix Tour** as soon as installation finishes. You can set up your desktop before signing out and replay the tour later by searching for **Matrix Tour**.

### What changed

- **The tour survives setup.** Earlier command installs skipped the graphical tour and removed it with the temporary download. The installed tour works offline. Use **Next**, the arrow keys or **Skip to settings**.
- **Meet the apps.** Explore the launcher and island, choose lyric sources for Pico Scribe Song, open Matrix Files to check disk usage and start Fish in Ptyxis to meet the PicoFetch koi.
- **Both settings apps are one click away.** Open **Matrix Settings** for the island, app icons and lyric permissions. Open **GNOME Settings** for displays, audio, networks and power. Both are available on the last tour page and after guided desktop setup.
- **Sliders for Matrix, a gear for GNOME.** Matrix Settings now ships its own icon. This fixes the large fallback M on systems missing the former icon. Look for the sliders beside the camera in Quick Settings.

### Install or update

On Fedora Workstation 45 with GNOME Shell 51 (x86-64), run this in your desktop terminal as your regular user.

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/v0.1.2/install.sh | bash
```

The command installs the full suite, including the Matrix Files folder association and Fish profile in Ptyxis. To update just the desktop and tour, extract **Matrix-Setup-Fedora-x86_64.tar.gz**, open **Matrix-Setup** and select **Matrix desktop** only. The standalone extension ZIPs omit the tour and launcher entries.

Choose **Later** to keep working or **Log out…** to open GNOME’s confirmation. Save your work first. The new Shell controls load after you sign back in.

[Setup and recovery](https://github.com/mttcn83/matrix-desktop/blob/v0.1.2/README.md#guided-setup) · [Component licenses](https://github.com/mttcn83/matrix-desktop/blob/v0.1.2/THIRD_PARTY.md) · [Report a vulnerability](https://github.com/mttcn83/matrix-desktop/security/policy)

## [v0.1.1](https://github.com/mttcn83/matrix-desktop/releases/tag/v0.1.1) · Lyrics that follow the recording

Matrix can now start with a song’s existing line times and check them against the vocals you hear. Playback continues at normal speed while the reader adjusts.

### What changed

- **Different intros and edits.** When two distinct vocal starts agree, Matrix can correct a difference of up to 30 seconds. It checks again in later verses. Rewinding or clicking a line uses the timing measured for that section.
- **Faster passages.** The active line lights up while it moves into place. When the matcher loses its place during dense vocals, it can switch from 20 ms to 10 ms audio frames to pick out short phrases.
- **Better matches in browsers.** If the player leaves out the album, Matrix can keep a timeline when several releases agree closely on the words and line starts. A different-length reference needs confirmation from the audio before its timing takes effect.
- **Fewer freezes.** An inconclusive check could pause live matching for 12 seconds even when it was the only way to advance the lyrics. The reader now keeps following the vocals in that case. Small timing corrections also avoid flashing the previous line.

### Install or upgrade

On Fedora Workstation 45 with GNOME 51 (x86-64), extract **Matrix-Setup-Fedora-x86_64.tar.gz** and open **Matrix-Setup**. Select **Matrix desktop** and **Pico Scribe Song** to update both the reader and its worker. Log out and back in once. The standalone extension ZIPs omit the worker and model.

1. Open **Matrix Settings** and enable **Show lyrics**, **Match lyrics to the vocals** and **Start with matching timestamps**.
2. Under **Audio sources**, allow your player. Enable **Find missing lyrics online** if you want online lookup. Both online lookup and live player access start off.
3. Press **Super + Shift + Y** during playback. For audio-only matching, leave **Start with matching timestamps** off.

Matching runs locally while Lyrics is open. A browser may mix several tabs into one stream. Pause unrelated audio before matching.

### What we tested

In isolated GNOME sessions, all 12 closely spaced test lines appeared in order. Median time from a scheduled cue to a visible highlight fell from 148 ms to 45 ms between the two development builds tested. This measures screen response only.

With a reference deliberately half a second late, the reader showed all eight lines in order at both 240 and 300 words per minute on synthetic English speech. At 300 words per minute it took six lines to correct the timing. Early lines can still be off, and repeated lyrics or vocals buried in a mix can prevent a match. These tests do not measure accuracy on recorded songs.

[Timing and permissions](https://github.com/mttcn83/matrix-desktop/blob/v0.1.1/lyrics/README.md) · [Component licenses](https://github.com/mttcn83/matrix-desktop/blob/v0.1.1/THIRD_PARTY.md) · [Report a vulnerability](https://github.com/mttcn83/matrix-desktop/security/policy)

## [v0.1.0](https://github.com/mttcn83/matrix-desktop/releases/tag/v0.1.0) · Matrix Settings and on-device lyric timing

This release was previously called **v1.1.0**. The setup bundle, extension ZIPs and checksums are unchanged. If you already installed that release, you can upgrade directly to **v0.1.1**.

- **Matrix Settings** puts the island, icons and lyrics controls in one place. Open it from the launcher, Extensions or the nine dots beside the camera in Quick Settings.
- **Island and icons.** Hide the island over maximized apps or keep it floating without resizing windows. Choose Matrix, Mono or Original icons for both the launcher and dock.
- **On-device lyric timing.** The full setup bundle includes the English Pico Scribe Song model. It can align a local recording or follow one approved playback app through PipeWire without a browser extension. Press **Super + Shift + Y** to open Lyrics. Online lookup and live audio access start off.

For Fedora Workstation 45 with GNOME 51 on x86-64, extract **Matrix-Setup-Fedora-x86_64.tar.gz** and open **Matrix-Setup**. Log out and back in after setup. The standalone extension ZIPs omit the model. Live matching can lag when vocals are unclear or several browser tabs play at once.

[Timing and permissions](https://github.com/mttcn83/matrix-desktop/tree/v0.1.0/lyrics) · [Component licenses](https://github.com/mttcn83/matrix-desktop/blob/v0.1.0/THIRD_PARTY.md) · [Report a vulnerability](https://github.com/mttcn83/matrix-desktop/security/policy)
