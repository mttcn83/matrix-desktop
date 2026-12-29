# Lyric timing

The full Matrix setup bundle includes Pico Scribe Song and a separate CPU worker. Select **Pico Scribe Song** in Matrix Setup. The installer verifies the compressed English model and installs [pinned wheels](requirements.lock) into a private environment. Fedora uses Python 3.12 and uv. Experimental Ubuntu GNOME support uses Python 3.14 and the distribution’s `python3.14-venv` package. The two standalone GNOME extension ZIPs contain the controls only.

1. Open **Matrix Settings** from the launcher or use the sliders beside the camera in Quick Settings.
2. Turn on **Show lyrics**. Use your own [local lyric text](../desktop/tubes@local/NOTES.md#lyrics-and-timing) or opt into **Find missing lyrics online**.
3. With **Match lyrics to the vocals** on, choose the sources you want. For automatic corrections, enable **Start with matching timestamps**. On a new full installation only matching local files are enabled as a source and automatic checks start off. Live matching needs permission for the specific player group and local playback at normal speed.
4. Select the player in the island and press **Super + Shift + Y**. Scroll to read ahead. Click a line with a measured start to seek in supported players.

If the intro is off, **Shift + click** a line when it starts or scroll to it and press **Shift + Enter**. This adjusts the timing for this playback without moving the player. The reader preserves the measured spacing between lines and stops the live check until you choose **Undo timing**. This needs a timeline with known line spacing. Plain text alone has no intervals to shift.

## How timing works

With matching off, the reader follows available LRC times or shows scrollable text. Online lookup checks the artist and track including edition labels, favors the same album and compares the player’s duration with the recording. Conflicting timelines, a missing duration, a different album when one was requested or a length difference over one second leave only the text. Identical metadata can still hide different mixes.

With matching on, **Start with matching timestamps** controls how the reader uses an available timeline.

- **On** starts with the closest trustworthy timeline. A different recording can have the same duration. While the reader is open, the model checks vocal starts on an approved player. If a matching edition differs in length by more than one second, up to 30 seconds or 20% of the track, whichever is smaller, Matrix can keep the line spacing for comparison. It waits for a match before using those times for highlighting or seeking.
- **Off** keeps the original audio-only behavior. The model receives ordered words without any supplied times. Plain text can spell out repeated sections, so include each repetition where it is sung.

Browsers sometimes omit the album or supply a playlist title. If that leaves no clear album match, automatic checking can use a timing shared by several releases. The artist and song title must match, including edition labels. At the closest duration within one second, a majority of at least two distinct albums must agree on 90% of the sung lines and their starts within 220 ms. Matrix selects a single source timeline. When the nearest releases differ only in the intro, Matrix can compare the spacing of the lines instead. All releases must have the same ordered words and line spacing within 80 ms of the earliest version. The reader waits for two agreeing vocal starts before highlighting those lines. Unrelated edits and repeated uploads of one album cannot supply agreement.

After a gap in the vocals, the first three blocks with fresh speech evidence use 10 ms frames on compatible models. If a single confirmed start comes in near the end of a check and another distinct line is expected within six seconds, Matrix can extend that check once by up to 8.4 seconds. An inconclusive check leaves the existing timing in place and shows a shortcut for adjusting it.

A correction needs two distinctive, unrepeated lines and a majority of the measured starts in the current check. Normally the starts must be at least 1.2 seconds apart. For rapid passages, two phrases of at least 14 letters each can be as close as 600 ms if their measured offsets agree within 60 ms. Small changes under 120 ms from an existing correction count as jitter. Isolated measurements expire after 18 seconds. The maximum correction is 30 seconds in either direction. Matrix rechecks later verses, keeps measured sections in place when you rewind and interpolates across the gaps. It can estimate gradual changes in tempo. Rearranged sections and abrupt edits can still throw off predictions until the next match. A confirmed correction stays in memory when you close the reader and reopen it during the same playback. A new track, a change to the source cues or a change in timing permissions clears that correction. While the reader is open, it checks the player position from the existing progress update, at most once a second during playback, to recover from buffering and unannounced jumps.

Until timing is usable, both modes follow the audio continuously while the reader is open and playback is active. Live matching needs enough of a phrase to recognize it, so highlights can arrive late. A complete local alignment takes priority when playing the actual file. When checking a timed stream, Matrix skips similarly named files in Music.

The model scores vocal activity and speech sounds. A constrained alignment step compares those scores to the supplied words. It does not generate missing lyrics. Weak matches can leave lines untimed.

- **Local files** allow a complete timeline. Use a trusted WAV, FLAC, MP3, Ogg or Opus recording. The worker tries the currently playing local file or a matching `Artist - Title.ext` in the local lyrics or Music directory. Check the edition and duration. A matching filename alone cannot distinguish different mixes. Up to 128 timing arrays are cached in the user's private cache, under `tubes-matrix/cues`. File or word changes invalidate the match.
- **[Live playback](native/README.md)** works without a browser extension. If the local worker has no match, one PipeWire stream supplies a rolling window of up to 2.88 seconds to the model. No song is downloaded, saved or uploaded. The reader can highlight a phrase before it has measured a reliable start. Unconfirmed measurements expire when you close the reader. Pausing or leaving the reader stops live analysis.

Use only playback you have permission to analyze. Browsers may combine tabs into one stream. Pause other audio tabs and calls. An ambiguous player, remote playback, masked vocals, repeated lines or heavy CPU load can interrupt matching or delay highlights. Live matching cannot know future line times. Turn off **Match lyrics to the vocals** to return to supplied timing.

## Test the installed model

These checks use synthesized speech and simulated stream events. Install `espeak-ng` for the speech fixtures. Set `MATRIX_PICO_RUNTIME` to test a different staged runtime.

```bash
python3 -B -m unittest discover -s lyrics/worker
python3 -IB lyrics/live/test_live.py
python3 -IB lyrics/native/test_native.py
```

The original model and modifications have [separate notices](song/singing/NOTICE.txt). The installer bundles no training material or songs.
