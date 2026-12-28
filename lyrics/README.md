# Lyric timing

The Fedora setup bundle includes Pico Scribe Song and a separate CPU worker. Select **Pico Scribe Song** in Matrix Setup. The installer verifies the compressed English model and installs [pinned wheels](requirements.lock) into a private Python 3.12 environment. The two standalone GNOME extension ZIPs contain the controls only.

1. Open **Matrix Settings** from the launcher or use the nine dots beside the camera in Quick Settings.
2. Turn on **Show lyrics**. Use your own [local lyric text](../desktop/tubes@local/NOTES.md#lyrics-and-timing) or opt into **Find missing lyrics online**.
3. With **Match lyrics to the vocals** on, choose the sources you want. Only matching local files are enabled on a new full installation. Live matching needs permission for the specific player group and local playback at normal speed.
4. Select the player in the island and press **Super + Shift + Y**. Scroll to read ahead. Click a line with a measured start to seek in supported players.

## How timing works

With matching off, the reader follows ordinary LRC times or shows plain text. With matching enabled for a source, it keeps the written order of the words and discards existing line times, inline time tags and offsets. When both formats are available, plain text is preferred for alignment because it can spell out repeated sections. Include each repetition where it is sung.

The model scores vocal activity and speech sounds. A constrained alignment step compares those scores to the supplied words. It does not generate missing lyrics. Weak matches can leave lines untimed.

- **Local files** allow a complete timeline. Use a trusted WAV, FLAC, MP3, Ogg or Opus recording. The worker tries the currently playing local file or a matching `Artist - Title.ext` in the local lyrics or Music directory. Check the edition and duration. A matching filename alone cannot distinguish different mixes. Up to 128 timing arrays are cached in the user's private cache, under `tubes-matrix/cues`. File or word changes invalidate the match.
- **[Live playback](native/README.md)** works without a browser extension. If the local worker has no match, one PipeWire stream supplies a rolling window of up to 3.84 seconds to the model. No song is downloaded, saved or uploaded. The reader can highlight a phrase before it has measured a reliable start. Live start times last for the current reading session. Pausing or leaving the reader stops live analysis.

Use only playback you have permission to analyze. Browsers may combine tabs into one stream. Pause other audio tabs and calls. An ambiguous player, remote playback, masked vocals, repeated lines or heavy CPU load can interrupt matching or delay highlights. Live matching cannot know future line times. Turn off **Match lyrics to the vocals** to return to supplied timing.

## Test the installed model

These checks use synthesized speech and simulated stream events. Install `espeak-ng` for the speech fixtures. Set `MATRIX_PICO_RUNTIME` to test a different staged runtime.

```bash
python3 -B -m unittest discover -s lyrics/worker
python3 -IB lyrics/live/test_live.py
python3 -IB lyrics/native/test_native.py
```

The original model and modifications have [separate notices](song/singing/NOTICE.txt). The installer bundles no training material or songs.
