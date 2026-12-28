# Matrix Desktop checklist

[Version 1.1.0](https://github.com/mttcn83/matrix-desktop/releases/tag/v1.1.0) is available for Fedora Workstation 45 with GNOME Shell 51.

## Next up

- [ ] Test English singing with authorized playback in Brave and the Spotify desktop app. Compare measured line starts with the vocals through a long intro, repeated chorus, pause and seek.
- [ ] Measure how far live highlighting falls behind under CPU load. Compare it with supplied timestamps by switching off **Match lyrics to the vocals** while leaving **Show lyrics** on.
- [ ] Recheck peak and steady memory on longer sessions. Confirm the worker exits after pausing, closing Lyrics or revoking playback access.
- [ ] Verify the native audio decoder's patch status for the pinned SoundFile wheel. Use trusted recordings for local matching.

## Shipped in 1.1.0

- [x] Open Matrix Settings from Quick Settings, the launcher, Extensions or the setup tour.
- [x] Hide the panel over maximized windows by default. Allow a floating panel without resizing windows.
- [x] Switch dock and launcher icons between Matrix, Mono and Original.
- [x] Control the lyric reader, online lookup, model and playback access separately.
- [x] Bundle the English Pico Scribe Song model and generate new line timings from ordered lyrics and matching audio.
- [x] Support local PipeWire playback without a browser extension. Verify stream selection and shutdown using synthetic speech.
- [x] Verify the public installer and checksums, publish [license notices](THIRD_PARTY.md) and enable [private security reports](SECURITY.md).

The automated tests use synthetic speech. They verify the matching and playback controls, but singing accuracy still needs a listening test.
