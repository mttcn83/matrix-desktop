# Matrix Desktop

Matrix brings a dot clock, an app launcher and a compact activity panel to GNOME. Full adds Notes, Clock, Files, a GTK theme and a koi for your terminal. Shell Only fits into your existing setup.

**[v1.2.0 · Espelette Pepper](https://github.com/mttcn83/matrix-desktop/releases/tag/rolling-v1.2.0)** · One installer for GNOME 50 and 51 · [Experimental distributions](#experimental)

[v1.2.0 release notes](CHANGELOG.md) · [Quick install](#install-everything) · [Uninstall](#uninstall-matrix) · [Update](#update-matrix) · [Screenshots](#screenshots) · [Guided setup](#guided-setup) · [CC BY-NC 4.0](LICENSE) · [Report a vulnerability](SECURITY.md)

![Matrix Desktop with the dot clock, compact activity panel and monochrome dock over the dark Series of Tubes wallpaper](docs/screenshots/desktop.png)

**New in 1.2.0** · Dock window switching, world time, screenshot shortcuts and checklist navigation. [See what’s new](CHANGELOG.md)

Each minor series gets a spice, in alphabetical order. Patches keep the same name. Look for yours in Matrix Tour and **About Matrix**.

| 0.1.x | 0.2.x | 1.0.x | 1.1.x | 1.2.x |
| --- | --- | --- | --- | --- |
| Allspice | Black Pepper | Cardamom | Dill Seed | **Espelette Pepper** |

## Install everything

Use one command for Fedora, Ubuntu and [experimental distributions](#experimental). Run it as your regular user inside GNOME Shell 50 or 51 on x86-64 Linux with system Python 3.11 or newer.

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/main/install.sh | bash
```

The [installer](install.sh) verifies the download before running setup. Only installing missing system packages needs administrator approval.

### Choose your setup

Both profiles use the same download.

| Choice | What gets installed |
| --- | --- |
| **1 · Matrix Full** (default) | Matrix Shell and the island, plus Notes, Clock, Matrix Files, PicoFetch, Fish, wallpaper and GTK styling. Full uses Matrix Files for folders and local download reveals by default. Quick install also selects Fish in Ptyxis. Guided setup lets you choose those two changes separately. |
| **2 · Shell Only** | The island, launcher, dock, shortcuts, lyric support, Matrix Settings and a shorter tour. Keeps your file manager, terminal, wallpaper and GTK theme. You can opt into wallpaper or GTK styling in guided setup. |

In the terminal press **Enter** for Full or enter **2** for Shell Only. For unattended profile selection use `MATRIX_PROFILE=full bash install.sh` or `MATRIX_PROFILE=shell bash install.sh`. Audio analysis still requires permission. Choosing Shell Only over an existing Full installation leaves previously installed extras and preferences in place.

**Matrix Tour opens automatically when setup finishes.** Use the arrow keys to explore, or choose **Skip to settings** to open Matrix Settings and GNOME Settings. Choose **Later** to keep working. Sign out and back in when ready to load the new Shell controls. Search for **Matrix Tour** to replay it offline.

## Experimental

### Other desktops and window managers

[Download Matrix Portable for X11 and Wayland](https://github.com/mttcn83/matrix-desktop/releases/download/rolling-v1.2.0/Matrix-Portable-Experimental.tar.gz) · [Requirements and controls](desktop/portable/README.md)

Extract the archive, then run `./portable/matrix-portable` inside the Matrix-Portable folder. Add `--autohide` for bottom-edge reveal. Run `./portable/matrix-portable --quit` to exit. Your existing panels stay in place unless you hide them.

The preview includes the dock, island, clock, launcher and quick controls. It works on a single display and requires composited X11 or Wayland with layer shell. Use the GNOME installer for the full GNOME integration.

### GNOME distributions

The release checks run on Fedora Workstation 45. **Ubuntu GNOME 26.04 LTS, 26.10 and other distributions are experimental.** They use the same installer, desktop and recovery tools. The label reflects limited testing across hardware, distro updates and preinstalled extensions.

We tested the installer preview on **Arch Linux, Debian sid and openSUSE Tumbleweed** in headless GNOME 51 sessions. Full and Shell Only both passed setup, tour replay, extension startup, reinstall and removal. Other compatible distributions, including CachyOS and EndeavourOS, can use the same command. Physical display and GPU behavior still needs testing on each system.

Use the [same installation command](#install-everything). Setup checks dependencies and offers to install missing packages with APT, DNF, Pacman or Zypper. On an unfamiliar or read-only system, it lists missing dependencies for manual installation. Package availability and preinstalled extensions vary. If you already use Dash to Dock or Dash to Panel, setup leaves it enabled and warns about possible overlap.

**QuietGuard** is optional in Full. Enable **QuietGuard alerts** on the Notes, Clock and QuietGuard page of Matrix Tour or **QuietGuard → File activity alerts** in Matrix Settings. While Matrix is active and your desktop is unlocked, it watches hidden sample files and warns about bursts of file moves or removals at the top level of Documents, Downloads, Pictures and Desktop. Backup tools can also trigger alerts. Checks are local and alert only. Turning it off stops monitoring. The sample files stay in the private data folder. If you already have a standalone QuietGuard service, Matrix leaves it in charge.

Shell Only skips the file manager and terminal dependencies. On a minimal desktop with no previous folder handler to restore, Full installs Matrix Files and leaves folder preferences alone. On Tumbleweed, setup can install Python 3.14 alongside the system interpreter for audio matching. Where no compatible Python 3.12 or 3.14 environment is available, regular lyrics still work.

Installing with **Matrix dock** enabled switches off Ubuntu Dock for your account and saves the previous extension lists in the recovery folder. To switch back, disable **Matrix · Tubes** and enable **Ubuntu Dock** in Extensions.

## Update Matrix

**Coming from 1.0.x or earlier?** Use the [installation command](#install-everything) once and choose your current edition. For a custom install, select the same components in [guided setup](#guided-setup). Sign out and back in to load v1.2.0.

**On v1.1.0 or later**, open **Matrix Settings → Updates**. Choose **Check** to contact GitHub. Review the release notes and size, then choose **Download & install**. You can cancel before installation begins.

Matrix checks the download against the release asset’s SHA-256 digest and confirms its version. Setup backs up the files it replaces and restores them if installation fails. It keeps your edition, components and preferences. Save your work and sign out when you’re ready. The **About Matrix** section shows which build GNOME is running.

The updater needs a Matrix Setup installation. If you installed a standalone extension ZIP or edited installed files, back up your edits and use the [release downloads](https://github.com/mttcn83/matrix-desktop/releases/latest) instead.

[View the Updates tab](docs/screenshots/dill-seed-updates.png)

## Try it out

- Type `timer` for presets or `focus 1h 15m` for a custom session. Try `timer pause`, `timer resume` or `timer cancel` while it runs.
- Press **Ctrl + Shift + T** in Matrix Files to reopen a closed tab. In Notes, **Ctrl + G** finds text inside the current note.
- **Ctrl + click** a timed lyric to repeat it on a seekable player. Choose **A–B ×** to stop.

- Search for `files` and press **Enter** for Matrix Files, or type `nautilus` for GNOME Files. **Ctrl + L** in the launcher shows common folders. Type `files down` to open Downloads or select a folder and press **Ctrl + C** to copy its path.
- In Matrix Files, **Ctrl + I** filters names in the open folder as you type. **Esc** clears the filter. **Ctrl + F** searches subfolders.
- Open the launcher and press **Ctrl + K** for Tools. Type `18 * 7` or `2 GiB to MB` and press Enter to copy the result. A single `:` reveals a few visitors.
- On a seekable track, press **Loop**, wait at least a second and press **Set B**. Watch the red dots on the player ribbon. Press **A–B ×** to clear the loop.
- Open **Matrix Notes** and press **Ctrl + Enter** to turn a line into a checklist item. Try the time slider in **Matrix Clock** or double-click its big digits.

## Screenshots

<p align="center">
  <a href="docs/screenshots/notes.png"><img width="49%" src="docs/screenshots/notes.png" alt="Matrix Notes with a local checklist and pinned notes"></a>
  <a href="docs/screenshots/clock.png"><img width="49%" src="docs/screenshots/clock.png" alt="World clocks with local daylight markers and a shared time slider"></a>
</p>

<p align="center">
  <a href="docs/screenshots/player.png"><img width="49%" src="docs/screenshots/player.png" alt="Music controls in the expanded activity panel"></a>
  <a href="docs/screenshots/tools.png"><img width="49%" src="docs/screenshots/tools.png" alt="The launcher Tools tab"></a>
</p>

<p align="center">
  <a href="docs/screenshots/focus.png"><img width="49%" src="docs/screenshots/focus.png" alt="25-minute focus timer with a dot-matrix hourglass"></a>
  <a href="docs/screenshots/launcher.png"><img width="49%" src="docs/screenshots/launcher.png" alt="App launcher with search, pinned apps and a window switcher"></a>
</p>

<p align="center">
  <a href="docs/screenshots/files.png"><img width="49%" src="docs/screenshots/files.png" alt="Matrix Files browsing a sample Documents folder in a tab"></a>
  <a href="docs/screenshots/disk-usage.png"><img width="49%" src="docs/screenshots/disk-usage.png" alt="Disk Usage ranking folders by the space they take up"></a>
</p>

<p align="center">
  <a href="docs/screenshots/picofetch.png"><img width="49%" src="docs/screenshots/picofetch.png" alt="PicoFetch koi and sample system readings in a Fish terminal"></a>
</p>

<p align="center">
  <a href="docs/screenshots/dill-seed-timer.png"><img width="49%" src="docs/screenshots/dill-seed-timer.png" alt="Dot dials for four focus timer presets"></a>
  <a href="docs/screenshots/dill-seed-find.png"><img width="49%" src="docs/screenshots/dill-seed-find.png" alt="Finding the second match in a listening party checklist"></a>
</p>

Select any screenshot to see it at full size. Files and PicoFetch show sample data. [Wallpaper by Jakub Steiner](desktop/wallpaper/CREDITS.md).

## Guided setup

<p align="center">
  <a href="docs/screenshots/tour.png"><img width="49%" src="docs/screenshots/tour.png" alt="Matrix Full and Shell Only on the welcome screen"></a>
  <a href="docs/screenshots/tour-settings.png"><img width="49%" src="docs/screenshots/tour-settings.png" alt="Matrix Tour with separate buttons for Matrix Settings and GNOME Settings"></a>
</p>

<p align="center">
  <a href="docs/screenshots/tour-shortcuts.png"><img width="49%" src="docs/screenshots/tour-shortcuts.png" alt="Super opens Matrix Launcher or GNOME Overview, with separate switches for shortcuts"></a>
  <a href="docs/screenshots/tour-lyrics.png"><img width="49%" src="docs/screenshots/tour-lyrics.png" alt="Lyric reader, model and timing options with separate playback permissions"></a>
</p>

**[Pick a wallpaper in the tour](docs/screenshots/nightshift.png).** Full and Shell Only offer 15 Nightshift designs in 3840 × 2160 and 3840 × 2400. In **Matrix Settings → Wallpaper**, keep one fixed, rotate the collection daily or weekly, or choose a local picture. Keep that file in place. Rotation follows local midnight and catches up after sleep.

Drag the clock to save a position for that picture. Right-click to restore its suggested position. Sign out and back in after installation to load the new clock and rotation controls.

**Pages 2–4 let you set up Matrix directly.** Choose the icon style and island behavior, toggle individual shortcuts, then choose lyric matching and audio sources. Changes in the installed tour save automatically. In guided setup they wait until you choose **Install Matrix** and apply only to selected components. On a fresh setup, disabling lyrics or Pico Scribe Song also deselects the model installation.

Use the graphical installer to pick components or preview Matrix before installing.

1. On Fedora, download **Matrix-Setup-Fedora-x86_64.tar.gz** from the [latest release](../../releases/latest). On Ubuntu and experimental systems, choose **Matrix-Setup-Experimental-x86_64.tar.gz** from the corresponding release. This bundle includes the two compiled programs. The automatic GitHub source archives require a build.
2. Extract the archive. Open the **Matrix** folder, right-click **Matrix-Setup** and choose **Run as a Program**. You can also run `./Matrix-Setup` from that folder.
3. Choose a profile on the welcome screen, then take the tour or go straight to **Choose components**. **Select all** stays within your profile. Choose **Install Matrix** when ready.
4. If you selected **Matrix desktop**, choose **Matrix Settings** for icons, island behavior and lyrics or **GNOME Settings** for system preferences on the final screen.
5. Save your work. Choose **Log out…** to open GNOME’s confirmation or **Later** to keep working. Sign back in for Shell to pick up the changes.

The bundle accepts `./Matrix-Setup --profile shell` to preselect Shell Only. You can also run `./Matrix-Setup --tour` from the extracted folder. The previews use illustrative data. You can inspect the tour without installing anything.

### What you need

The installer checks for GNOME Shell 50 or 51 and x86-64 Linux. See [Experimental](#experimental) for distribution coverage. Use your regular desktop account. The wizard uses the system Python 3, PyGObject, GTK 4, libadwaita, Pycairo and the GI Cairo bridge. On a minimal Fedora installation, these packages provide the UI.

```bash
sudo dnf install python3-gobject python3-cairo gtk4 libadwaita
```

If a selected component needs Fish, Ptyxis, desktop entry utilities, uv, Python 3.12, PipeWire utilities or WirePlumber, the wizard checks which packages your distribution provides. This requires a separate approval and may need a network connection. Model setup also downloads hash-verified Python wheels from PyPI. All desktop customization happens in your account. If extensions are globally disabled, enable them in the Extensions app after signing in.

### What changes

| Component | How to use it |
| --- | --- |
| [Desktop](desktop/README.md) | By default, press **Super** for the launcher, **Super + W** for workspaces or **Super + Shift + /** to pin the island. Drag the clock to move it. |
| [Cursor](desktop/cursor/CREDITS.md) | Fresh desktop installs include Bibata Modern Classic at size 24, with no extra download. Setup keeps custom cursor preferences and existing Bibata files. Upgrades leave your cursor alone. |
| [Activity panel](desktop/tubes@local/NOTES.md) | Use the player, local lyrics, inbox and focus timer. Open System with **Super + Shift + U**. Sensor availability depends on hardware and drivers. |
| Shortcuts | **Super + Shift + S** captures the monitor under the pointer. **Super + Q** closes the window under the pointer. **Super + Ctrl + Q** force quits the focused app and can discard unsaved work. |
| [Wallpaper](desktop/wallpaper/CREDITS.md) and GTK | The wallpaper option sets the dark artwork in both appearance modes. The GTK option styles supported apps. The desktop option selects GNOME dark mode. |
| [Notes and Clock](apps/README.md) | Search, pin and export local notes. Compare world times and copy stopwatch laps. |
| [Matrix Files](files/README.md) | Use tabs, search and bookmarks. Press **Ctrl + U** to find large files and **Ctrl + Shift + D** to compare drives. Changing the folder handler is optional. |
| [Terminal](terminal/README.md) | Start Fish or run `picofetch --welcome`. The optional Ptyxis profile adjusts terminal preferences and selects Fish inside Ptyxis. Your account login shell stays unchanged. |

### Choose what stays in the dock

Your default browser and file manager start pinned. The [dock](desktop/tubes@local/NOTES.md#dock) fills the remaining spots using GNOME’s local app ranking when **Remember App Usage** is on. Right-click to pin, unpin or hide an app. Select it in the launcher and press **Ctrl + P** to bring it back.

Right-click a running app to switch to one of its windows. The menu shows up to four titles. Choose **All windows…** for the complete window list. Middle-click opens another window if the app supports it.

### World time and screenshots

In **Apps** or **Tools**, type `time Tokyo` to check the current time, `time 17:30 in Paris` to convert from your local clock, or `time 9am London to New York` to compare two cities. Enter copies the time with its date and UTC offset. Use a date such as `time 2027-03-20 9am London to New York` for a future meeting. The date is read in the source city. City names from the system time zone list, zone IDs, UTC and local time work offline.

Type `screenshot` to open GNOME’s capture controls. Type `screenshots` in Apps to open the folder after your first saved capture.

<a href="docs/screenshots/espelette-time.png"><img width="49%" src="docs/screenshots/espelette-time.png" alt="A London morning converted to New York time"></a>
<a href="docs/screenshots/espelette-tools.png"><img width="49%" src="docs/screenshots/espelette-tools.png" alt="Launcher Tools with World time and Screenshot"></a>

### Fit the panel and dock to your screen

Open **Matrix Settings → Island → Panel height**. Try 42 px on a small laptop. The clock, side controls and text scale together. Reset restores 54 px.

[See the panel on a 1366×768 display](docs/screenshots/dill-seed-panel.png) · [Explore the dock controls](docs/screenshots/dill-seed-dock.png)

Fresh installs detect enabled copies of Dash to Dock and Dash to Panel and leave **Show Matrix dock** off unless you choose otherwise. You can change this in **Matrix Settings → Dock**. The launcher and your pins stay available. You can also turn off **Matrix dock** during guided setup or in Matrix Tour.

Under **Dock → Intelligent autohide**, choose which windows the dock should dodge. For example, choose **All windows** and enable **Reveal at bottom edge** to hide the dock when a window covers it and bring it back at the bottom center. Use **Reset timing and pressure** to restore the defaults without changing the window mode. [More dock options](desktop/tubes@local/NOTES.md#dock)

### Pick your shortcuts

Search for **Matrix Tour**, choose **Take the tour** and advance to **Choose your shortcuts**. At the top, **Super opens** lets you choose **Matrix Launcher** (default) or **GNOME Overview** for a tap of Super alone. You can always open the launcher with the Applications button.

Each switch controls just the listed combination. Keep **Super + W** for Overview or enable **Super + Ctrl** and release both keys together. This gesture stays off when Sticky Keys is on. Add **Super + F** for fullscreen. Choose **Super + Shift + S**, **Super + Shift + X** or **Super + Ctrl + Shift + S** for screenshots. Your other shortcuts, including Print, stay in place.

### Matrix Settings

In **Quick Settings**, the sliders beside the camera open **Matrix Settings**. The gear opens **GNOME Settings**. You can also search for either app in the launcher. The island hides over maximized windows by default. Switch it off to keep the panel floating without resizing apps. **Reduce overlay flicker** redraws full frames for the island and dock over apps and during screenshot confirmations. You can turn it off to reduce power use. Matrix, Mono and Original switch both the launcher and dock immediately.

<img src="docs/screenshots/settings.png" width="440" alt="Matrix Settings with icon previews, island auto-hide and separate lyric controls">

Press **Super + Shift + Y** during playback. [Pico Scribe Song CPU](lyrics/README.md) can generate new English line times from a local recording or follow authorized playback through PipeWire. For automatic timing correction, select **Match lyrics to the vocals** and **Start with matching timestamps** in Matrix Settings, then allow your player under **Audio sources**. Turn off **Start with matching timestamps** to follow vocals using audio alone. On a first listen, the reader needs to hear enough words to identify the line. Short or masked phrases can arrive late or go unmarked. No browser extension is required. Both editions use the same low-RAM English model on CPUs with AVX-VNNI or AVX512-VNNI. Other CPUs can still display lyrics and follow supplied timestamps.

If the timing is off, **Shift + click** a line when you hear it begin, or select it with the arrow keys and press **Shift + Enter**. This adjusts the timeline for the current playback. Choose **Undo timing** to go back to automatic matching.

## Uninstall Matrix

Both setup profiles include an offline undo command. Run it as the account that installed Matrix.

```bash
~/.local/bin/matrix-uninstall
```

Confirm once, then sign out and back in when ready. Add `--dry-run` to preview the changes. You can delete the downloaded setup folder. Keep the private recovery folder in `~/.local/state/matrix-setup` or your custom XDG state directory.

Setup saves each component’s original settings and files before it first changes them. Updates keep those originals. Removal restores the selected components, including any previous wallpaper, folder handler, GNOME extensions, shortcuts and terminal preferences. It saves edited files under `removed-*` in the recovery folder. System packages, personal documents and unrelated file associations stay in place.

Bundles through v0.1.5 predate this command. For an earlier Setup installation, `python3 -IB setup/uninstall.py --dry-run` from this checkout checks the available recovery records. Omit `--dry-run` to restore what those records cover. Manual installs and missing backups cannot be reconstructed.

### Recovery and privacy

Setup checks for conflicting files first. Existing Matrix installations can be upgraded. It backs up the files and preferences it replaces in the user state directory, normally `~/.local/state/matrix-setup/`. Use **Open recovery folder** after installation to find the saved copies and their `restore.json` inventory. Keep that directory private. A failed installation attempts to restore the previous state. System packages approved separately stay installed.

To revert just the folder association or Ptyxis defaults, run the corresponding command from the extracted Matrix folder.

```bash
python3 -IB files/packaging/defaults.py restore
./terminal/profile.py --restore
```

The shell uses icons installed on your system. Local lyric files work offline. Online lookups and live audio sources are opt-in. The model runs locally while reading lyrics. The release contains no recordings, personal files, history or telemetry. See the [security notes](SECURITY.md) and [component notices](THIRD_PARTY.md).

## Build from a checkout

Use Linux, a Rust 2024 toolchain, GCC, Python 3.11 or later, Pycairo, fontTools and GLib development tools. Build in a clean checkout with an empty output directory outside it. Pass the original `Pico-Scribe-Song-CPU.zip` or the manifest below with all adjacent files from an extracted setup bundle.

```bash
python3 -B release.py ../matrix-release --model /path/to/Matrix/lyrics/Pico-Scribe-Song-CPU/dist/song/song-fast.json
cd ../matrix-release
sha256sum -c SHA256SUMS
```

For the experimental GNOME archive, pass `--experimental` to `release.py` and use a separate empty output directory. This creates `Matrix-Setup-Experimental-x86_64.tar.gz` with its own checksums. Build both names from the same revision and verify their SHA-256 digests match before updating the shared version and digest in `install.sh`.

The packager builds from the committed revision. It also produces two standalone extension ZIPs for manual installation. The [desktop](desktop/README.md), [file manager](files/README.md) and [terminal](terminal/README.md) have their own verification guides. Run `bash setup/qa.sh` in an extracted bundle to exercise guided setup, welcome and replay in a disposable home directory with headless Mutter. The test uses the Files QA dependencies and replaces the logout call with a test double.

To test the one-command installer, pin the build checksum in `install.sh` first. Use a disposable GNOME test account with the selected dependencies, Mutter, AT-SPI and its Python bindings installed. Run from the checkout as a regular user. The model runtime needs network access to download verified Python packages.

```bash
bundle=../matrix-experimental/Matrix-Setup-Experimental-x86_64.tar.gz
for profile in full shell; do
    MATRIX_PROFILE="$profile" MATRIX_QA_SESSION=1 bash setup/qa-quick.sh "$bundle" || break
done
```

Use the corresponding Fedora archive on Fedora. Each run creates a temporary home and private session buses. It checks the welcome tour and replay, starts a headless GNOME Shell, checks both extensions are active, then reinstalls and removes Matrix in that same temporary home. Omit `MATRIX_QA_SESSION=1` to run just the installer and tour checks.

## License

Copyright © 2026 [mttcn83](https://github.com/mttcn83). Original Matrix Desktop work, including Matrix Notes, Matrix Clock, Matrix Files, PicoFetch, setup, artwork and documentation, is licensed under [Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0)](LICENSE). For noncommercial sharing and adaptations, credit mttcn83, link to [Matrix Desktop](https://github.com/mttcn83/matrix-desktop) and the [license](https://creativecommons.org/licenses/by-nc/4.0/), and identify your changes.

The GNOME Shell extensions are GPL-2.0-or-later. Fonts, cursors, wallpaper and dependencies retain their respective licenses. See [component notices](THIRD_PARTY.md).
