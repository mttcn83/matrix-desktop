# Matrix Desktop release notes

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
