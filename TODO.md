# Matrix Desktop checklist

[Version 1.0.0](https://github.com/mttcn83/matrix-desktop/releases/tag/rolling-v1.0.0) starts the rolling release series.

## Next up

- [ ] Check panel height, edge pressure and dock reveal on a physical multi-monitor setup with mixed display scales. Verify coexistence with Dash to Dock when the Matrix dock is off.
- [ ] Compare first-play lyric timing on unseen recordings. Count wrong and blank time separately, including the first verse after a long instrumental.

- [ ] Test English singing with authorized playback in Brave and the Spotify desktop app. Compare measured line starts with the vocals through a long intro, repeated chorus, pause and seek.
- [ ] Measure live highlighting under CPU load on authorized singing. Compare audio-only timing with **Start with matching timestamps**.
- [ ] Recheck peak and steady memory on longer sessions. Confirm the worker exits after pausing, closing Lyrics or revoking playback access.
- [ ] Verify the native audio decoder's patch status for the pinned SoundFile wheel. Use trusted recordings for local matching.

## Espelette Pepper · 1.2.0

- [x] Switch windows from the dock and test window selection in nested GNOME, LXDE and Sway.
- [x] Add offline launcher time conversions, handle daylight-saving transitions and open screenshot controls.
- [x] Jump between unchecked tasks in Notes and fit window controls on narrow displays.

## Dill Seed · 1.1.0

- [x] Add on-demand updates to both editions. Verify the release, preserve installed components, back up replaced files and test an interrupted install.
- [x] Recognize active third-party docks on first installation and restore default timing and pressure independently of the reveal mode.

- [x] Scale the island and side controls together. Make the dock optional and support window dodging and bottom-edge reveal.
- [x] Add launcher timers and repeat a timed lyric. Handle masked words, changed edits and re-entry after instrumental sections.
- [x] Reopen closed tabs in Files and find text in the current note.

## Shipped in 1.0.1

- [x] Schedule near-term audio-only highlights on the player clock and clear stale selections.
- [x] Check short entrances, overlapping phrases, repeated text and out-of-order confirmations.
- [x] Prioritize authorized streaming audio over same-name library matches.

## Shipped in 1.0.0

- [x] Offer Full and Shell Only, a tailored tour and an offline undo command.
- [x] Add Notes, Clock, launcher tools, visitors, passage repeat and a manual update check.
- [x] Reuse Disk Usage scans, filter disc images and check lyric timing during fast passages.

## Shipped in 0.1.5

- [x] Keep the island visible during top-edge hover and make full-frame redraws optional.
- [x] Share pins between the launcher and the adaptive dock. Respect GNOME app usage preferences.
- [x] Cover rapid voice entrances after silence and noise, stale player clocks and manual lyric adjustment.
- [x] Bundle Bibata Modern Classic for fresh installs while preserving existing cursor choices.

## Shipped in 0.1.4

- [x] Choose the action for Super alone in Matrix Tour and preserve all other shortcuts.

## Shipped in 0.1.3

- [x] Make shortcuts, icon style, island hiding and lyric controls selectable in the tour.
- [x] Preserve unrelated accelerators and keep guided edits pending until installation.
- [x] Open Overview on release of Super + Ctrl and leave longer key combinations alone.

## Shipped in 0.1.2

- [x] Open the installed tour after command setup and replay it after the download folder is gone.
- [x] Introduce the apps and open both Matrix Settings and GNOME Settings.
- [x] Verify distinct settings icons on a clean profile and preserve existing icon preferences on upgrade.

## Shipped in 0.1.1

- [x] Test adaptive timing with synthetic fixtures for different intros, conflicting cues, later edits, seeking back and worker timeouts.
- [x] Test dense cues, conflicting release metadata, noisy openings and recovery with synthetic speech at 240 and 300 words per minute.

## Shipped in 0.1.0

- [x] Open Matrix Settings from Quick Settings, the launcher, Extensions or the setup tour.
- [x] Hide the panel over maximized windows by default. Allow a floating panel without resizing windows.
- [x] Switch dock and launcher icons between Matrix, Mono and Original.
- [x] Control the lyric reader, online lookup, model and playback access separately.
- [x] Bundle the English Pico Scribe Song model and generate new line timings from ordered lyrics and matching audio.
- [x] Support local PipeWire playback without a browser extension. Verify stream selection and shutdown using synthetic speech.
- [x] Verify the public installer and checksums, publish [license notices](THIRD_PARTY.md) and enable [private security reports](SECURITY.md).

The automated tests use synthetic speech. They verify the matching and playback controls, but singing accuracy still needs a listening test.
