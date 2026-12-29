# Matrix Desktop

Matrix brings a dot clock, an app launcher and a compact activity panel to GNOME. The suite includes a matching GTK theme, Matrix Files and a koi for your terminal.

**[Experimental](#experimental)** · Ubuntu GNOME support for 26.04 LTS and 26.10 on x86-64

[v0.1.5 release notes](CHANGELOG.md) · [Quick install](#install-everything) · [Update](#update-matrix) · [Screenshots](#screenshots) · [Guided setup](#guided-setup) · [CC BY-NC 4.0](LICENSE) · [Report a vulnerability](SECURITY.md)

![Matrix Desktop with the dot clock, compact activity panel and monochrome dock over the dark Series of Tubes wallpaper](docs/screenshots/desktop.png)

## Install everything

On **Fedora Workstation 45 · x86-64 · GNOME 51**, run this in your desktop terminal as your regular user.

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/main/install.sh | bash
```

The [installer](install.sh) verifies the release bundle and installs the full suite, including the wallpaper and English lyric model. It makes Matrix Files your default file manager and selects Fish in Ptyxis. Approve any missing Fedora packages when prompted.

**Matrix Tour opens automatically when setup finishes.** Use the arrow keys to explore, or choose **Skip to settings** to open Matrix Settings and GNOME Settings. Choose **Later** to keep working. Sign out and back in when ready to load the new Shell controls. Search for **Matrix Tour** to replay it offline.

## Experimental

**Ubuntu GNOME support is experimental.** Version 0.1.5 supports Ubuntu 26.04 LTS (GNOME 50) and 26.10 (GNOME 51) on x86-64. Run this in your Ubuntu desktop terminal as your regular user.

```bash
curl -fsSL https://raw.githubusercontent.com/mttcn83/matrix-desktop/main/install-ubuntu.sh | bash
```

The [Ubuntu installer](install-ubuntu.sh) verifies the download, asks before installing missing APT packages and opens Matrix Tour after setup. It installs the full suite, sets Matrix Files as the default folder handler and selects Fish in Ptyxis. Save your work and sign out and back in when ready.

For a preview or a custom install, download the [experimental archive](https://github.com/mttcn83/matrix-desktop/releases/download/v0.1.5/Matrix-Setup-Experimental-x86_64.tar.gz) and its [SHA-256 checksum](https://github.com/mttcn83/matrix-desktop/releases/download/v0.1.5/Matrix-Setup-Experimental-x86_64.tar.gz.sha256). Verify the file, extract it and open **Matrix-Setup**. Choose **Take the tour** or **Choose components**.

Selecting **Matrix desktop** switches off Ubuntu Dock for your account and saves the previous extension lists in the recovery folder. To switch back, disable **Matrix · Tubes** and enable **Ubuntu Dock** in Extensions.

## Update Matrix

For a full installation, rerun the command for [Fedora](#install-everything) or [Ubuntu GNOME](#experimental). If you installed only some components, open the matching setup archive and select them again. Setup backs up the files it replaces. Sign out and back in to load the updated GNOME extensions.

## Screenshots

<p align="center">
  <a href="docs/screenshots/player.png"><img width="49%" src="docs/screenshots/player.png" alt="Music controls in the expanded activity panel"></a>
  <a href="docs/screenshots/focus.png"><img width="49%" src="docs/screenshots/focus.png" alt="25-minute focus timer with a dot-matrix hourglass"></a>
</p>

<p align="center">
  <a href="docs/screenshots/launcher.png"><img width="49%" src="docs/screenshots/launcher.png" alt="App launcher with search, pinned apps and a window switcher"></a>
  <a href="docs/screenshots/files.png"><img width="49%" src="docs/screenshots/files.png" alt="Matrix Files browsing a sample Documents folder in a tab"></a>
</p>

<p align="center">
  <a href="docs/screenshots/disk-usage.png"><img width="49%" src="docs/screenshots/disk-usage.png" alt="Disk Usage ranking folders by the space they take up"></a>
  <a href="docs/screenshots/picofetch.png"><img width="49%" src="docs/screenshots/picofetch.png" alt="PicoFetch koi and sample system readings in a Fish terminal"></a>
</p>

Select any screenshot to see it at full size. Files and PicoFetch show sample data. [Wallpaper by Jakub Steiner](desktop/wallpaper/CREDITS.md).

## Guided setup

<p align="center">
  <a href="docs/screenshots/tour.png"><img width="49%" src="docs/screenshots/tour.png" alt="Welcome page with the animated island, dot clock and shortcut to settings"></a>
  <a href="docs/screenshots/tour-settings.png"><img width="49%" src="docs/screenshots/tour-settings.png" alt="Matrix Tour with separate buttons for Matrix Settings and GNOME Settings"></a>
</p>

<p align="center">
  <a href="docs/screenshots/tour-shortcuts.png"><img width="49%" src="docs/screenshots/tour-shortcuts.png" alt="Super opens Matrix Launcher or GNOME Overview, with separate switches for shortcuts"></a>
  <a href="docs/screenshots/tour-lyrics.png"><img width="49%" src="docs/screenshots/tour-lyrics.png" alt="Lyric reader, model and timing options with separate playback permissions"></a>
</p>

**Pages 2–4 let you set up Matrix directly.** Choose the icon style and island behavior, toggle individual shortcuts, then choose lyric matching and audio sources. Changes in the installed tour save automatically. In guided setup they wait until you choose **Install Matrix** and apply only to selected components. On a fresh setup, disabling lyrics or Pico Scribe Song also deselects the model installation.

Use the graphical installer to pick components or preview Matrix before installing.

1. On Fedora, download **Matrix-Setup-Fedora-x86_64.tar.gz** from the [latest release](../../releases/latest). For Ubuntu, use the [experimental archive](#experimental). This bundle includes the two compiled programs. The automatic GitHub source archives require a build.
2. Extract the archive. Open the **Matrix** folder, right-click **Matrix-Setup** and choose **Run as a Program**. You can also run `./Matrix-Setup` from that folder.
3. Take the seven-page tour or go straight to **Choose components**. Use **Select all** for the full setup, including the folder handler and the Ptyxis profile. Then choose **Install Matrix**.
4. If you selected **Matrix desktop**, choose **Matrix Settings** for icons, island behavior and lyrics or **GNOME Settings** for system preferences on the final screen.
5. Save your work. Choose **Log out…** to open GNOME’s confirmation or **Later** to keep working. Sign back in for Shell to pick up the changes.

You can also run `./Matrix-Setup --tour` from the extracted folder. The previews use illustrative data. You can inspect the tour without installing anything.

### What you need

The stable binary bundle targets Fedora Workstation 45 on x86-64 with GNOME Shell 51. For Ubuntu, see [Experimental](#experimental). Use your regular desktop account. The wizard uses the system Python 3, PyGObject, GTK 4, libadwaita, Pycairo and the GI Cairo bridge. On a minimal Fedora installation, these packages provide the UI.

```bash
sudo dnf install python3-gobject python3-cairo gtk4 libadwaita
```

If a selected component needs Fish, Ptyxis, desktop entry utilities, uv, Python 3.12, PipeWire utilities or WirePlumber, the wizard offers to install the missing Fedora packages. This requires a separate approval and may need a network connection. Model setup also downloads hash-verified Python wheels from PyPI. All desktop customization happens in your account. If extensions are globally disabled, enable them in the Extensions app after signing in.

### What changes

| Component | How to use it |
| --- | --- |
| [Desktop](desktop/README.md) | By default, press **Super** for the launcher, **Super + W** for workspaces or **Super + Shift + /** to pin the island. Drag the clock to move it. |
| [Cursor](desktop/cursor/CREDITS.md) | Fresh desktop installs include Bibata Modern Classic at size 24, with no extra download. Setup keeps custom cursor preferences and existing Bibata files. Upgrades leave your cursor alone. |
| [Activity panel](desktop/tubes@local/NOTES.md) | Use the player, local lyrics, inbox and focus timer. Open System with **Super + Shift + U**. Sensor availability depends on hardware and drivers. |
| Shortcuts | **Super + Shift + S** captures the monitor under the pointer. **Super + Q** closes the window under the pointer. **Super + Ctrl + Q** force quits the focused app and can discard unsaved work. |
| [Wallpaper](desktop/wallpaper/CREDITS.md) and GTK | The wallpaper option sets the dark artwork in both appearance modes. The GTK option styles supported apps. The desktop option selects GNOME dark mode. |
| [Matrix Files](files/README.md) | Use tabs, search and bookmarks. Press **Ctrl + U** to find large files and **Ctrl + Shift + D** to compare drives. Changing the folder handler is optional. |
| [Terminal](terminal/README.md) | Start Fish or run `picofetch --welcome`. The optional Ptyxis profile adjusts terminal preferences and selects Fish inside Ptyxis. Your account login shell stays unchanged. |

### Choose what stays in the dock

Your default browser and file manager start pinned. The [dock](desktop/tubes@local/NOTES.md#dock) fills the remaining spots using GNOME’s local app ranking when **Remember App Usage** is on. Right-click to pin, unpin or hide an app. Select it in the launcher and press **Ctrl + P** to bring it back.

### Pick your shortcuts

Search for **Matrix Tour**, choose **Take the tour** and advance to **Choose your shortcuts**. At the top, **Super opens** lets you choose **Matrix Launcher** (default) or **GNOME Overview** for a tap of Super alone. You can always open the launcher with the Applications button.

Each switch controls just the listed combination. Keep **Super + W** for Overview or enable **Super + Ctrl** and release both keys together. This gesture stays off when Sticky Keys is on. Add **Super + F** for fullscreen. Choose **Super + Shift + S**, **Super + Shift + X** or **Super + Ctrl + Shift + S** for screenshots. Your other shortcuts, including Print, stay in place.

### Matrix Settings

In **Quick Settings**, the sliders beside the camera open **Matrix Settings**. The gear opens **GNOME Settings**. You can also search for either app in the launcher. The island hides over maximized windows by default. Switch it off to keep the panel floating without resizing apps. **Reduce island flicker** redraws full frames while the panel is visible over apps. You can turn it off to reduce power use. Matrix, Mono and Original switch both the launcher and dock immediately.

<img src="docs/screenshots/settings.png" width="440" alt="Matrix Settings with icon previews, island auto-hide and separate lyric controls">

Press **Super + Shift + Y** during playback. [Pico Scribe Song](lyrics/README.md) can generate new English line times from a local recording or follow authorized playback through PipeWire. For automatic timing correction, select **Match lyrics to the vocals** and **Start with matching timestamps** in Matrix Settings, then allow your player under **Audio sources**. Loose timing, masked vocals and mixed browser tabs can affect recognition. No browser extension is required.

If the timing is off, **Shift + click** a line when you hear it begin, or select it with the arrow keys and press **Shift + Enter**. This adjusts the timeline for the current playback. Choose **Undo timing** to go back to automatic matching.

### Recovery and privacy

Setup checks for conflicting files first. Existing Matrix installations can be upgraded. It backs up the files and preferences it replaces in the user state directory, normally `~/.local/state/matrix-setup/`. Use **Open recovery folder** after installation to find the saved copies and their `restore.json` inventory. Keep that directory private. A failed installation attempts to restore the previous state. System packages approved separately stay installed.

To revert just the folder association or Ptyxis defaults, run the corresponding command from the extracted Matrix folder.

```bash
python3 -IB files/packaging/defaults.py restore
./terminal/profile.py --restore
```

The shell uses icons installed on your system. Local lyric files work offline. Online lookups and live audio sources are opt-in. The model runs locally while reading lyrics. The release contains no recordings, personal files, history or telemetry. See the [security notes](SECURITY.md) and [component notices](THIRD_PARTY.md).

## Build from a checkout

Use Linux, a Rust 2024 toolchain, GCC, Python 3.11 or later, Pycairo, fontTools and GLib development tools. Build in a clean checkout with an empty output directory outside it. Point `--model` at the unchanged checkpoint in the extracted setup bundle.

```bash
python3 -B release.py ../matrix-release --model /path/to/Matrix/lyrics/Pico-Scribe-Song/dist/song/song-v1.zst
cd ../matrix-release
sha256sum -c SHA256SUMS
```

For the Ubuntu GNOME preview, pass `--experimental` to `release.py` and use a separate empty output directory. This creates `Matrix-Setup-Experimental-x86_64.tar.gz` with its own checksums.

The packager builds from the committed revision. It also produces two standalone extension ZIPs for manual installation. The [desktop](desktop/README.md), [file manager](files/README.md) and [terminal](terminal/README.md) have their own verification guides. Run `bash setup/qa.sh` in an extracted bundle to exercise guided setup, welcome and replay in a disposable home directory with headless Mutter. The test uses the Files QA dependencies and replaces the logout call with a test double.

To test the one-command path from the checkout on Fedora, run `bash setup/qa-quick.sh ../matrix-release/Matrix-Setup-Fedora-x86_64.tar.gz` after pinning the build checksum in `install.sh`. This uses a temporary profile, headless Mutter and AT-SPI to check that the tour opens and reopens after cleanup. Install the full suite’s Fedora dependencies first. The model runtime still needs network access for its Python packages.

On Ubuntu GNOME, run `bash setup/qa-quick.sh ../matrix-experimental/Matrix-Setup-Experimental-x86_64.tar.gz` with the pinned archive, all setup packages, Mutter, AT-SPI and `gir1.2-atspi-2.0` installed.

## License

Copyright © 2026 [mttcn83](https://github.com/mttcn83). Original Matrix Desktop work, including Matrix Files, PicoFetch, setup, artwork and documentation, is licensed under [Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0)](LICENSE). For noncommercial sharing and adaptations, credit mttcn83, link to [Matrix Desktop](https://github.com/mttcn83/matrix-desktop) and the [license](https://creativecommons.org/licenses/by-nc/4.0/), and identify your changes.

The GNOME Shell extensions are GPL-2.0-or-later. Fonts, cursors, wallpaper and dependencies retain their respective licenses. See [component notices](THIRD_PARTY.md).
