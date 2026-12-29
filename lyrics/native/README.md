# Live timing from a local player

Matrix can follow English lyrics while a desktop app or a browser plays audio on this computer. It uses Pico Scribe Song and one local PipeWire playback stream. No browser add-on is needed. Only enable this for audio you have permission to analyze.

**Browser access covers the app.** PipeWire can't prove which tab produced a sound. Some browsers mix several tabs into one stream. Close other audio tabs and calls before enabling browser matching. Matrix stops when it detects more than one output stream for the selected app.

## Turn it on

Install Matrix and Pico Scribe Song, then sign back in. You need a local PipeWire session managed by WirePlumber and `/usr/bin/pw-dump` and `/usr/bin/pw-record` from `pipewire-utils` on Fedora or `pipewire-bin` on Ubuntu.

Choose one setting. Each is off by default.

| Setting | Players |
| --- | --- |
| `lyrics-spotify-output` | Spotify desktop |
| `lyrics-brave-output` | Brave |
| `lyrics-other-outputs` | Firefox, Chromium, Google Chrome, Microsoft Edge, Vivaldi, VLC, Rhythmbox, Elisa, Strawberry, Clementine, Lollypop, Audacious and mpv |

For example, this enables Brave for your account. Replace the setting to use a different group. Use `false` to switch it off again.

```sh
gsettings --schemadir "${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/tubes@local/schemas" set org.gnome.shell.extensions.tubes lyrics-brave-output true
```

Play locally at normal speed, select the player in Matrix, then open the lyrics reader with **Super + Shift + Y**. The model needs English text in performance order, including repeated verses. Close the reader or pause to stop.

## Scope and limits

The helper waits up to six seconds for a single running stream that matches the selected player. It targets the stream's object serial and verifies the incoming links. It never requests a microphone or the desktop mix. Matching relies on app metadata in the local session. Clients can supply their own labels. Packages with missing or conflicting labels, remote playback, and streams marked with nonmusic roles may be unavailable. If the selected stream disappears, changes or becomes ambiguous, reopen the reader once playback is stable.

The helper keeps up to 2.88 seconds of audio in memory. It receives untimed words and returns a line number and, for a reliable match, an estimated start in milliseconds. Ordinarily the model uses 20 ms frames. If it loses its place during dense vocals and the model supports a finer stride, it uses 10 ms frames over 1.92 seconds of audio. This keeps one inference per block and leaves playback unchanged. A strong opening can yield a measurement on its first pass. Weaker openings require agreement across overlapping windows.

With **Start with matching timestamps** on, the reader compares the measurements with the existing timing. When a timeline is already active, checks stop after two distinct starts agree or after 18 seconds. The first check can extend to 42 seconds for a long intro. The worker then rests for at least 22 seconds of forward playback after a match or 12 seconds after a miss. A backward seek can start a fresh check.

While the reader has no usable timeline, live matching continues without these breaks. Pausing or leaving the reader stops the worker. A repeated phrase, silence or masked vocals can still delay or prevent a match. No audio file is saved or sent over the network.

Run `python3 -IB lyrics/native/test_native.py -v` from the source tree to test the stream guard with simulated PipeWire events. This test opens no audio streams.
