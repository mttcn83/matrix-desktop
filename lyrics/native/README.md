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

In audio-only mode the worker also checks for a repeating pattern between 2.8 and 6 seconds. It keeps up to 14 seconds of changes across 20 frequency bands in memory. A period must repeat across estimates with evidence at a subdivision. Losing the pattern clears the hint. This adds no model invocation, recording or network request.

Run `python3 -IB lyrics/native/test_pulse.py` from the source root with the model environment’s Python and NumPy to check pulse detection and rejection.

The helper waits up to six seconds for a single running stream that matches the selected player. It targets the stream's object serial and verifies the incoming links. It never requests a microphone or the desktop mix. Matching relies on app metadata in the local session. Clients can supply their own labels. Packages with missing or conflicting labels, remote playback, and streams marked with nonmusic roles may be unavailable.

If the player replaces its stream, the helper discards pending audio and verifies the new route. It allows up to five seconds from the last verified audio for a brief interruption. It stops using audio while the source is ambiguous. Repeated interruptions or a longer outage can end the worker. The reader retries once per outage and restores that retry after sustained recovery. If matching remains unavailable, pause other tabs and reopen the reader once playback is stable.

The helper starts with 240 ms of new audio per block. After three consecutive inferences under 90 ms it can listen in 160 ms steps. A step taking 130 ms or longer returns it to 240 ms blocks. At 180 ms it backs off to 480 ms blocks. Moderate sustained load allows a 320 ms recovery step. Three consecutive inferences under 150 ms restore the 240 ms cadence. Late reads can be combined into one pass over up to 960 ms of new audio. Playback runs at its original speed.

The model uses up to 2.88 seconds of audio context. It receives untimed words and returns a line number and, for a reliable match, an estimated start in milliseconds. Ordinarily the model uses 20 ms frames. If it loses its place during dense vocals and the model supports a finer stride, it uses 10 ms frames over up to 1.92 seconds of audio. When tracking dense vocals in smaller blocks, recovering after more than five seconds without a match or running short of CPU time, it can narrow the window to 1.12 seconds at 10 ms resolution or 1.68 seconds at 20 ms resolution. On a fresh start, compatible models listen at 10 ms resolution. If the first window produces a plausible but incomplete prefix, the next block checks it at 20 ms instead. This uses one pass per block. After a clear silence, if a normal pass misses the next consonant, the worker can retry the short fragment at two offsets on up to two blocks per attack. It skips those retries under load. If listening starts halfway through a line, a distinctive run of words can identify that line without guessing when it began. A strong opening can yield a measurement on its first pass. Weaker openings require agreement across overlapping windows. When a fast passage crosses a line break, the same pass can report the previous start separately from the current line. This lets the reader check the timing without moving the highlight backward.

A small classifier scores the boundary between two adjacent phrases using the same acoustic output. It checks how well the previous ending and new opening match, competing readings and the gap between them. It can advance the marker on a distinctive short phrase while waiting for stronger evidence. Only a more confident match can supply a seek target. The classifier was trained on speech mixtures. Singing, similar words and heavy accompaniment remain harder to recognize.

With **Start with matching timestamps** on, the reader compares the measurements with the existing timing. Two distinct starts can correct the display immediately. On the first check, a second pair of upcoming lines can verify the correction independently within the same listening window. This catches changes in timing after an intro. The normal window lasts up to 18 seconds. The first check can extend to 42 seconds for a long intro or widely spaced verses. The worker normally rests for 22 seconds of forward playback after a match or 12 seconds after a miss. If four distinctive cues fall within 4.2 seconds, it can start another check just before that passage, after at least four seconds of rest. Seeking clears pending evidence and can start a fresh check immediately.

During an initial check against trusted cues, the helper can also report up to three partial openings from the same model output. Each report contains just a row number, a playback time and a match length. The reader checks for agreement across [two different phrases](../README.md#how-timing-works) before accepting a correction. The helper receives no reference timestamps. Partial matches alone never navigate the text.

Without a usable timeline, the worker can report a recent vocal or a short change in the audio level. Each message contains only a playback time in milliseconds. The reader can use these signals near a predicted boundary. Neither can establish a phrase identity, a correction or a seek point on its own.

While the reader has no usable timeline, live matching continues without these breaks. Pausing or leaving the reader stops the worker. A repeated phrase, silence or masked vocals can still delay or prevent a match. No audio file is saved or sent over the network.

Run `python3 -IB lyrics/native/test_native.py -v` from the source tree to test the stream guard with simulated PipeWire events. This test opens no audio streams.
