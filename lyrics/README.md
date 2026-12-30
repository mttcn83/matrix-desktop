# Lyric timing

The full Matrix setup bundle includes Pico Scribe Song and a separate CPU worker. Select **Pico Scribe Song** in Matrix Setup. The installer verifies the compressed English model and installs [pinned wheels](requirements.lock) into a private environment. Fedora uses Python 3.12 and uv. Experimental Ubuntu GNOME support uses Python 3.14 and the distribution’s `python3.14-venv` package. The two standalone GNOME extension ZIPs contain the controls only.

1. Open **Matrix Settings** from the launcher or use the sliders beside the camera in Quick Settings.
2. Turn on **Show lyrics**. Use your own [local lyric text](../desktop/tubes@local/NOTES.md#lyrics-and-timing) or opt into **Find missing lyrics online**.
3. With **Match lyrics to the vocals** on, choose the sources you want. For automatic corrections, enable **Start with matching timestamps**. On a new full installation only matching local files are enabled as a source and matching timestamps are used when available. Live matching needs permission for the specific player group and local playback at normal speed.
4. Select the player in the island and press **Super + Shift + Y**. Scroll to read ahead. Click a line with a measured start to seek in supported players.

If the intro is off, **Shift + click** a line when it starts or scroll to it and press **Shift + Enter**. This adjusts the timing for this playback without moving the player. The reader preserves the measured spacing between lines and stops the live check until you choose **Undo timing**. This needs a timeline with known line spacing. Plain text alone has no intervals to shift.

## How timing works

With matching off, the reader follows available LRC times or shows scrollable text. Online lookup checks the artist and track including edition labels, favors the same album and compares the player’s duration with the recording. Conflicting timelines, a missing duration, a different album when one was requested or a length difference over one second leave only the text. Identical metadata can still hide different mixes.

With matching on, **Start with matching timestamps** controls how the reader uses an available timeline.

- **On** starts with the closest trustworthy timeline. A different recording can have the same duration. While the reader is open, the model checks vocal starts on an approved player. If a matching edition differs in length by more than one second, up to 30 seconds or 20% of the track, whichever is smaller, Matrix can keep the line spacing for comparison. It waits for a match before using those times for highlighting or seeking.
- **Off** uses audio alone. The model receives ordered words without any supplied times. Plain text can spell out repeated sections, so include each repetition where it is sung.

The live worker scores transitions between adjacent lines and recognizes distinctive words in the middle of long phrases. It adapts the size of each audio block to speech density and processing time. With no supplied cues, two fast measured starts can suggest the next short phrase. A longer regular run can suggest up to two. The reader uses the player clock between audio packets. A brief dip and rise in level near the expected entrance can refine a prediction while vocals are present. These hints can be early or late and never become seek targets. On replay, the reader can reuse actual onsets from the same cached lyrics, track and player process. It can also bridge a single missing short line when the adjacent spacing agrees. Access changes clear learned timing.

Browsers sometimes omit the album or supply a playlist title. If that leaves no clear album match, automatic checking can use a timing shared by several releases. The artist and song title must match, including edition labels. At the closest duration within one second, a majority of at least two distinct albums must agree on 90% of the sung lines and their starts within 220 ms. Matrix selects a single source timeline. When the nearest releases differ only in the intro, Matrix can compare the spacing of the lines instead. All releases must have the same ordered words and line spacing within 80 ms of the earliest version. The reader waits for two agreeing vocal starts before highlighting those lines. Unrelated edits and repeated uploads of one album cannot supply agreement.

When there is a real gap of at least 640 ms in the waveform, the live decoder can revisit the first sounds after it. It checks only the next distinctive opening. The extra pass uses the existing buffer, runs on at most two packets and is disabled when inference falls behind. This recovery can highlight a line but cannot set a seek time. If the voice is masked by a continuous backing track, this silence check may never fire.

After 1.44 seconds without clear vocals, compatible models switch to 10 ms frames for the next 1.44 seconds of detected voice. Shorter gaps preserve the context of the previous phrase. A very short first line may give the model too little to identify. In that case the initial check can cover 18 seconds from the first longer phrase, with a 42-second cap. If the model has one confirmed start and expects another within six seconds, it can extend the check once by up to 8.4 seconds. Once two starts agree, the worker stops for a break. An inconclusive check leaves the existing timing in place and shows a shortcut for adjusting it.

A close duration can still hide a misplaced line. During automatic checks, Matrix can use another timeline from the same album within three seconds of the player duration. This requires the same ordered words, a timing error of at least two seconds after accounting for the intro, and agreement from at least two other album labels at the closest duration. A consistent offset alone keeps the original timeline.

A correction needs two distinctive lines and a majority of the measured starts in the current check. On a trusted timeline, a long repeated line can count when the occurrences are more than a minute apart and only one is in range. Normally the starts must be at least 1.2 seconds apart. For rapid passages, phrases of at least 10 letters each can be one second apart. Phrases of at least 14 letters each can be as close as 600 ms. On a trusted recording, two complete phrases with at least eight letters each can be just 500 ms apart if one start repeats across audio windows. All pairs closer than 1.2 seconds need distinct openings and offsets within 60 ms of each other.

When offsets agree within 60 ms, a change as small as 45 ms can count. With noisier evidence, changes under 120 ms still count as jitter. Isolated measurements expire after 18 seconds. The maximum correction is 30 seconds in either direction. Matrix rechecks later verses, keeps measured sections in place when you rewind and interpolates across the gaps. It can estimate gradual changes in tempo. Rearranged sections and abrupt edits can still throw off predictions until the next match. After confirming a recording, Matrix can refine a single cue for rewinds if repeated measurements agree and preserve line order. That change only affects the measured line. A confirmed correction survives closing and reopening the reader during playback. While the reader is open, it checks the player position from the existing progress update, at most once a second during playback, to recover from buffering and unannounced jumps.

If a dense passage masks complete words on a trusted timeline, the reader can compare two distinct openings in order. Both have to match within two seconds of their cues, agree on the offset within 100 ms, and one must recur in overlapping audio blocks. A full onset and a different opening can also confirm the first correction if one repeats, their cues are one to six seconds apart and the two offsets agree within 60 ms. For shifts over two seconds or a conflicting third measurement, both must repeat and the opening needs at least ten matching letters. A five-letter opening only counts when it is unique, the phrase decoder already located that line and overlapping windows agree on the start within 50 ms. Partial matches cannot replace a previous calibration or highlight untimed text. The reader can smooth a one-line transition. A correction spanning several lines goes straight to the current phrase. If a line would flash for less than two fades during that switch, the reader waits for the next cue. The marker switches at the cue while the text scrolls smoothly. Paused positions and seek targets use the actual cue.

When the first distinctive line is recognized during an empty lead-in, the reader can light it immediately if its cue is less than 2.2 seconds away. Recognizing the line alone cannot advance the next one. On a timed recording, a distinctive phrase heard in overlapping windows can briefly guide the marker while another phrase is being checked. This preview leaves seek targets unchanged. It needs fresh support within 3.2 seconds. A single phrase cannot save a correction.

If the measured offsets agree within 60 ms using complete phrases, Matrix can remember the correction for a replay. It uses the existing in-memory lyrics cache of up to 12 entries, which expires after 30 minutes. A replay requires the same running player, track ID, artist, title, album, duration and cached lines. Matrix checks the audio again. Changing permissions, replacing the sheet or applying a manual adjustment clears the saved result. This adds no audio files or persistent listening history.

Until timing is usable, both modes follow the audio continuously while the reader is open and playback is active. Live matching needs enough of a phrase to recognize it, so highlights can arrive late. A complete local alignment takes priority when playing the actual file. A permitted stream takes priority over a similarly named file in Music, including when the lyrics have no timestamps.

The live worker compares the first 16 letters of each eligible line with the sound probabilities from Pico Scribe. Even when an instrument masks a consonant, a second-choice sound can help identify the phrase. A small model scores the sequence, the gaps between sounds and how well competing lines fit. It reuses the existing audio window and runs locally on the CPU. Neither the track name nor the supplied line times enter this model.

After a rest the decoder can compare a short opening with the next expected line. It also checks whether an apparent jump to a later repetition is a second reading of earlier audio. A stale marker expires even when no further model result arrives.

The scoring model was trained on speech mixed with instrumental backing. Singing, rapid delivery and repeated words can still leave lines unmatched. If the first eight letters repeat inside the same line, the reader can identify that line but ignores its start when correcting the recording. The worker does not generate missing lyrics.

- **Local files** allow a complete timeline. Use a trusted WAV, FLAC, MP3, Ogg or Opus recording. The worker tries the currently playing local file or a matching `Artist - Title.ext` in the local lyrics or Music directory. Check the edition and duration. A matching filename alone cannot distinguish different mixes. Up to 128 timing arrays are cached in the user's private cache, under `tubes-matrix/cues`. File or word changes invalidate the match.
- **[Live playback](native/README.md)** works without a browser extension. One approved PipeWire stream supplies a rolling window of up to 2.88 seconds to the model. No song is downloaded, saved or uploaded. The reader can highlight a phrase before it has measured a reliable start. Unconfirmed measurements expire when you close the reader. Pausing or leaving the reader stops live analysis.

Use only playback you have permission to analyze. Browsers may combine tabs into one stream. Pause other audio tabs and calls. An ambiguous player, remote playback, masked vocals, repeated lines or heavy CPU load can interrupt matching or delay highlights. Live matching cannot know future line times. Turn off **Match lyrics to the vocals** to return to supplied timing.

## Test the installed model

These checks use synthesized speech and simulated stream events. Install `espeak-ng` for the speech fixtures. Set `MATRIX_PICO_RUNTIME` to test a different staged runtime.

```bash
python3 -B -m unittest discover -s lyrics/worker
python3 -IB lyrics/live/test_live.py
python3 -IB lyrics/native/test_native.py
```

The original model and modifications have [separate notices](song/singing/NOTICE.txt). The installer bundles no training material or songs.
