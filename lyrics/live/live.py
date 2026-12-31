"""Rolling acoustic alignment. No audio/text files, no transcription or network."""
from collections import Counter
from difflib import SequenceMatcher
from statistics import median
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
run.prepare()
import numpy as np
import soxr
from acoustic import VocalRanker, WIDTH, features, pickup_odds
from singing.features import ASSETS, PACKED, SR, HOP
from singing.audio import emissions
from singing.sync import _check_model, _prepare
from singing.align import _characters, align, NoPathError

MAX_PICKUP_GAP = 5.0  # Seconds of context retained for a neighboring phrase.


def network():
    path = run.CPU_MANIFEST
    if ASSETS / PACKED != path.resolve():
        raise ValueError("Unexpected Pico Scribe Song CPU runtime")
    _check_model(path, None)
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.inter_op_num_threads = 1
    opts.enable_mem_pattern = False
    # Retain the low-memory export's one-stage-at-a-time lifetime.
    from singing.stages import Staged
    opts.add_session_config_entry("session.disable_prepacking", "1")
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return Staged(path, opts)


def attack_time(pcm, end, onset):
    """Refine a known phoneme only when a clean acoustic edge is visible."""
    # A frame can straddle silence and the first consonant. In a continuous
    # mix there is no unique edge, so keep the model estimate unchanged.
    ms = SR // 1000
    origin = end * 1000 - len(pcm) / ms
    center = round((onset - origin) * ms)
    lo, hi = max(0, center - 76 * ms), min(len(pcm), center + 60 * ms)
    if hi <= lo:
        return onset
    window = np.abs(pcm[lo:hi])
    sound = np.flatnonzero(window > .001)
    if not sound.size:
        return onset
    edges = sound[np.diff(sound, prepend=-1) >= 36 * ms]
    if len(edges) != 1:
        return onset
    edge = int(edges[0])
    tail = window[edge:edge + 20 * ms]
    if abs(lo + edge - center) > 40 * ms or np.count_nonzero(tail > .006) < ms:
        return onset
    return max(0, round(origin + (lo + edge) / ms))


def attacks(pcm, end):
    """Find strong relative rises, including against a continuous floor."""
    # Prefer an unambiguous onset after actual quiet. In a continuous
    # signal the preceding silence can be masked by background sound.
    recent = pcm[-SR:]
    active = np.flatnonzero(np.abs(recent) > .001)
    clean = active[np.diff(active, prepend=-1) >= round(.036 * SR)]
    if clean.size:
        return [round(1000 * (end + (i - len(recent)) / SR)) for i in clean
                if np.count_nonzero(np.abs(recent[i:i + 320]) > .006) >= 16]
    # Compare two 8 ms blocks of new energy with a 40 ms local floor.
    # A sustained rise can reinforce a weak phoneme even in a noisy mix.
    size = 128
    count = min(SR, len(pcm)) // size
    if count < 7:
        return []
    windows = pcm[-size * count:].reshape(-1, size)
    power = np.einsum("ij,ij->i", windows, windows) / size
    floor = np.lib.stride_tricks.sliding_window_view(power[:-2], 5).max(axis=1)
    rise = np.minimum(power[5:-1], power[6:])
    indices = np.flatnonzero(rise > np.maximum(.002**2, 9 * floor)) + 5
    return [round(end * 1000) - (count - int(i)) * 8 for i in indices]


def confident_letters(scores, frames, minimum=.4, average=.72):
    logits = scores[frames]
    confidence = 1 / np.exp(logits - logits.max(axis=1, keepdims=True)).sum(axis=1)
    return bool(confidence.min() >= minimum and confidence.mean() >= average)


class Follower:
    """Use distinctive CTC runs to select a line, then refine its first phoneme."""
    def __init__(self, model, lines, *, peaks=False, checking=False):
        self.model = model
        self.adjustable = any(i.name == "frame_stride" for i in model.get_inputs())
        self.lines = []
        for number, (line, _) in enumerate(lines):
            clean = _prepare(line)
            encoded = [(i, t) for i, t in _characters(clean) if t >= 5]
            if len(encoded) >= 4:
                self.lines.append((number, clean, [v for _, v in encoded],
                                   [i for i, _ in encoded]))
        # A short line may only make sense in the context of the previous
        # phrase. Bound the joint search, keeping the per-line matcher as a
        # fallback for unusually long text.
        self.tokens = None
        self.spelling = b""
        lengths = [len(seq) for _, _, seq, _ in self.lines]
        if lengths and sum(lengths) <= 16384:
            self.tokens = np.concatenate([seq for _, _, seq, _ in self.lines], dtype=np.int32)
            self.spelling = b"\0".join(bytes(seq) for _, _, seq, _ in self.lines)
            self.begins = np.r_[0, np.cumsum(lengths[:-1], dtype=np.intp)]
            self.steps = np.arange(len(self.tokens), dtype=np.int32)
        # Index distinctive openings separately from the live cursor. A fast
        # second line can win the cursor before the first onset is confirmed.
        self.openings = {}
        self.peak_index = {}
        self.check_timing = checking or peaks
        self.ranker = VocalRanker(self.lines)
        self.trigrams = Counter(tuple(seq[:3]) for _, _, seq, _ in self.lines)
        self.opening_tokens = {n: seq for n, _, seq, _ in self.lines}
        self.prefix_counts = Counter(tuple(s[:5]) for _, _, s, _ in self.lines)
        for line in self.lines:
            seq = line[2]
            if len(seq) < 6:
                continue
            pair = tuple(seq[:2])
            if peaks and line[0] not in self.ranker.repeated:
                # A shared prefix is ambiguous on its own. Keep the row
                # numbers separate so the caller can reject competing offsets.
                self.peak_index.setdefault(pair, []).append((line[0], seq[:18]))
            bucket = self.openings.setdefault(pair, {})
            prefix = tuple(seq[:12])
            # A repeated opening cannot independently identify a line.
            bucket[prefix] = None if prefix in bucket else line
        # Keep repeated openings as rivals. No search on oversized sheets.
        self.entrances = {}
        if not self.check_timing and 2 <= len(self.lines) <= 256:
            rows = [n for n, seq in self.opening_tokens.items() if len(seq) >= 10]
            if len(rows) >= 2:
                self.entrances = {n: i for i, n in enumerate(rows)}
                self.entrance_tokens = np.array([self.opening_tokens[n][:10] for n in rows], dtype=np.int32)
        self.reset()

    def recent_line(self, heard):
        """Locate the end of a phrase across line breaks using local alignment."""
        if self.tokens is None or len(heard) < 8:
            return None
        # Pico Scribe Song CPU's one-row Smith-Waterman recurrence. Prefix
        # maxima handle deletions without a Python loop over the lyrics.
        row = np.zeros(len(self.tokens) + 1, dtype=np.int32)
        for label in heard:
            diagonal = row[:-1] + 2 * (self.tokens == label).astype(np.int32) - 1
            advance = np.maximum(diagonal, row[1:] - 1)
            row[1:] = np.maximum(0, np.maximum.accumulate(advance + self.steps) - self.steps)
        # Deletions can connect two phrases inside the search, but cannot
        # identify the last phrase heard. Otherwise a perfect line ending
        # gives the next (unheard) line its score minus one, failing the
        # two-point ambiguity check even for unique text.
        scores = np.maximum.reduceat(advance, self.begins)
        best = int(scores.argmax())
        if scores[best] < 8:
            return None
        margin = scores[best] - np.partition(scores, -2)[-2] if len(scores) > 1 else scores[best]
        if margin < 2:
            return None  # Ambiguous ending, often a repeated chorus.
        # A listener can join halfway through a long line. The ranker's
        # opening only sees WIDTH letters and may have no evidence at all
        # in that case. Remember a distinctive interior *for this packet*
        # as cursor evidence only. Never infer when the phrase began.
        if scores[best] >= 9 and margin >= 3:
            first = self.begins[best]
            last = first + len(self.lines[best][2])
            if advance[first:last].argmax() >= WIDTH:
                self.interior = self.lines[best][0]
        return self.lines[best]

    def reset(self):
        self.ranker.reset()
        self.pcm = np.empty(0, dtype=np.float32)
        self.peaks = []
        self.last = None
        self.history = []
        self.probes = {}
        self.recent = None
        self.interior = None
        self.dense_until = None
        self.compact_until = None
        self.windows = 0
        self.quiet_samples = 0
        self.attack_samples = 0
        self.resume_edge = None
        self.resume_attempts = 0
        self.pending_jump = None
        self.last_change = None
        self.vote = None

    def adjacent_burst(self, heard, frames, scores, hop, end, result):
        # With a verified predecessor, the final three greedily decoded
        # letters can reveal the next line before the full token search.
        n = result["line"] + 1
        opening = self.opening_tokens.get(n)
        if not opening or len(frames) < 3 or heard[-3:] != opening[:3]:
            return False
        burst = tuple(heard[-3:])
        if (len(set(burst)) != 3 or self.trigrams[burst] != 1 or
                bytes(burst) in bytes(self.opening_tokens[n-1])):
            return False
        age = (len(self.pcm) - frames[-3] * hop) / SR
        if age > .48 or (frames[-1] - frames[-3]) * hop < .06 * SR:
            return False
        if end - age - result["start"] / 1000 < .32:
            return False
        return confident_letters(scores, frames[-3:], minimum=.30, average=.45)

    def acoustic_hint(self, scores, hop, end, context, start=None):
        """A strong isolated win or two consistent votes can move the cursor."""
        prev, self.vote = self.vote, None
        if not self.entrances or self.quiet_samples or len(scores) * hop < .32 * SR:
            return None
        n = context[0] + 1 if context else 0
        # Prevent a single audio block from carrying two successive lines.
        if n not in self.entrances or (self.last_change and end - self.last_change[1] < .48):
            return None
        if not np.isfinite(scores.max(axis=1)).all():
            return None
        odds, ages = pickup_odds(scores, hop / SR, self.entrance_tokens)
        i = self.entrances[n]
        if i != odds.argmax() or not .1 <= ages[i] <= .75:
            return None
        margin = odds[i] - np.partition(odds, -2)[-2]
        peak = end - ages[i]
        # Do not reuse the end of the previous phrase as a new opening.
        if margin <= 0 or (start is not None and peak - start / 1000 < .32):
            return None
        self.vote = (peak, end, odds[i], n)
        agreement = prev and prev[3] == n and 0 < end - prev[1] < .5 and abs(prev[0] - peak) <= .09
        if ((margin >= 1 and odds[i] >= 1) or
                (agreement and margin >= .6 and odds[i] + prev[2] >= 0)):
            return n
        return None

    def activity(self, voiced, samples):
        # A fine pass trades context for resolution. Re-arm after 1.44 s
        # of quiet audio, independent of how the capture pipe split it.
        span = round(1.44 * SR)
        if voiced:
            self.quiet_samples = 0
            self.attack_samples = max(0, self.attack_samples - samples)
        else:
            self.quiet_samples = min(span, self.quiet_samples + samples)
            if self.quiet_samples >= span:
                self.attack_samples = span

    def immediate_opening(self, heard, frames, scores, hop, end):
        """Confirm a cold-start preview from the very first voiced sounds.

        At the beginning of playback there's just one candidate. Insist on
        an exact distinctive prefix, with no preceding letters or edits.
        This is cursor evidence only, never a measurement for the timeline.
        """
        seq = self.opening_tokens.get(0)
        if not seq or end > 1.25 or len(heard) < 3:
            return False
        count = 3 if self.trigrams[tuple(seq[:3])] == 1 and len(set(seq[:3])) == 3 else 5
        if len(seq) < count or heard[:count] != seq[:count]:
            return False
        if count == 5 and self.prefix_counts[tuple(seq[:5])] != 1:
            return False
        start = end - (len(self.pcm) - frames[0] * hop) / SR
        if not 0 <= start <= .5 or not .04*SR <= (frames[count-1]-frames[0])*hop <= .6*SR:
            return False
        return confident_letters(scores, frames[:count])

    def conflicting_prefix(self, frames, hop, end, reading):
        """Check whether the candidate would discard an audible prefix."""
        start = end - len(self.pcm) / SR
        before = np.searchsorted(frames, (reading.peak / 1000 - start - .04) * SR / hop)
        if before < 2 or before >= len(frames):
            return False
        # In a dense burst a complete preceding phrase can fit inside
        # this same window. Do not discard the second row in that case.
        if before >= 8 and self.dense_until is not None and end < self.dense_until:
            return False
        return ((frames[before] - frames[0]) * hop >= .1 * SR and
                (frames[before] - frames[before-1]) * hop <= .22 * SR)

    def cold_fragment(self, heard, frames, scores, hop):
        """Locate an exact, distinctive word even halfway through a line.

        A short cold window can lack both the opening and the eight letters
        needed for local alignment. Require a recent, uninterrupted run of
        confident letters, unique even within a row. Never infer its onset.
        """
        if not self.spelling or len(heard) < 6:
            return None
        for stop in (len(heard), len(heard) - 1):
            if stop < 6 or (len(scores) - frames[stop-1]) * hop > .18 * SR:
                break
            fragment = bytes(heard[stop-6:stop])
            if len(set(fragment)) < 4:
                continue
            at = self.spelling.find(fragment)
            if at < 0 or self.spelling.find(fragment, at + 1) >= 0:
                continue
            run = frames[stop-6:stop]
            if (run[-1] - run[0]) * hop > .55 * SR or np.diff(run).max() * hop > .18 * SR:
                continue
            if confident_letters(scores, run, minimum=.35):
                return self.lines[self.spelling.count(b"\0", 0, at)][0]
        return None

    def duplicate_fragment(self, heard, frames, scores, hop):
        """Offer display text when the words are clear but their occurrence isn't."""
        if not self.ranker.copies or not self.spelling or len(heard) < 8:
            return None
        run = frames[-8:]
        if ((len(scores) - run[-1]) * hop > .18 * SR or
                (run[-1] - run[0]) * hop > .8 * SR or np.diff(run).max() * hop > .18 * SR):
            return None
        fragment = bytes(heard[-8:])
        if len(set(fragment)) < 4 or self.spelling.count(fragment) < 2:
            return None
        if not confident_letters(scores, run):
            return None
        # Preserve word boundaries. Two rows can have identical CTC spellings
        # yet say different things. Veto near ties sharing either seven-letter run.
        representative = None
        for n, text, seq, _ in self.lines:
            part = bytes(seq)
            if fragment in part:
                if n not in self.ranker.copies:
                    return None
                key = text.casefold().split()
                if representative is None:
                    representative, phrase = n, key
                elif key != phrase:
                    return None
            elif fragment[:7] in part or fragment[1:] in part:
                return None
        return representative

    def pickup(self, heard, frames, hop, end, previous, edges):
        """Reacquire the next short phrase on its first distinct consonants.

        A rest removes the previous ending from the joint decoder. Compare
        only the expected next opening, never search the whole lyric sheet
        on three or four phonemes. This can move the cursor, never the clock.
        """
        if not previous or not .9 <= end - previous[1] <= MAX_PICKUP_GAP:
            return None
        n = previous[0] + 1
        seq = self.opening_tokens.get(n)
        if not seq or not edges:
            return None
        origin = end - len(self.pcm) / SR
        for j in range(max(0, len(heard)-10), len(heard)-2):
            age = end - (origin + frames[j] * hop / SR)
            if not .06 <= age <= .6:
                continue
            if not any(abs((end-age)*1000-t) <= 70 for t in edges):
                continue
            # No trailing fragment from the preceding line and no unrelated
            # letters between the consonants. Common starts need more context.
            if j and (frames[j]-frames[j-1])*hop < .34*SR:
                continue
            span = min(6, len(heard)-j, len(seq))
            prefix = tuple(seq[:span])
            unique = self.trigrams[tuple(seq[:3])] == 1
            if span >= (3 if unique else 5) and tuple(heard[j:j+span]) == prefix:
                return n
        return None

    def resume(self, end):
        """Recover a lost consonant after a genuine break in the waveform.

        The short CTC probe can blank a whole syllable depending on how the
        capture packet cuts through the stride. Retry only the fresh fragment
        on onset-relative grids, with no future samples or invented timing.
        """
        if not self.recent or not 1 <= end - self.recent[1] <= MAX_PICKUP_GAP or not self.adjustable:
            return None
        n = self.recent[0] + 1
        seq = self.opening_tokens.get(n)
        if not seq or self.trigrams[tuple(seq[:3])] != 1:
            return None
        row = next((i for i, (k, _) in enumerate(self.ranker.rows) if k == n), None)
        if row is None:
            return None
        active = np.flatnonzero(np.abs(self.pcm) > .001)
        starts = active[np.diff(active, prepend=-1) >= round(.64 * SR)]
        if not starts.size:
            return None
        edge = int(starts[-1])
        if not .25 * SR <= len(self.pcm) - edge <= .55 * SR:
            return None
        if np.count_nonzero(np.abs(self.pcm[edge:edge + 320]) > .006) < 16:
            return None
        onset = end - (len(self.pcm) - edge) / SR
        if self.resume_edge is None or abs(self.resume_edge - onset) > .04:
            self.resume_edge, self.resume_attempts = onset, 0
        if self.resume_attempts >= 2:
            return None
        self.resume_attempts += 1
        # Use the same millisecond timebase as the waveform onset detector.
        edge = round(edge / (SR // 1000)) * (SR // 1000)
        for lead in (80, 88):
            fragment = self.pcm[edge - lead * (SR // 1000):]
            try:
                fresh = emissions(self.model, fragment, hop=160)
            except ValueError:
                continue
            x, positions, counts = features(fresh, self.ranker.tokens, .01)
            a = x[row]
            if (abs(positions[row] * 10 - lead) <= 70 and counts[row] >= 5
                    and a[0] >= 3.8 and a[1] >= 1.5 and a[2] > .15 and
                    a[4] >= 1.8 and a[8] >= 4 and a[10] <= .22):
                self.recent = (n, end)
                return {"line": n}
        return None

    def push(self, pcm, rate, end, *, compact=False):
        self.peaks = []
        if (pcm.ndim != 1 or not pcm.size or rate <= 0 or not np.isfinite(end)
                or not np.isfinite(pcm).all()):
            raise ValueError("Expected finite mono audio and a playback position")
        if self.last is not None and abs(end - self.last - len(pcm)/rate) > .18:
            self.reset()
        self.last = end
        if rate != SR:
            pcm = soxr.resample(pcm, rate, SR)
        # Lead-in silence has no phonetic context. Let the first probe see
        # a full phrase and retain the real end time for every measurement.
        silent = np.max(np.abs(pcm)) < .0001
        if silent and not self.pcm.size:
            self.activity(False, len(pcm))
            return None
        # Start at 10 ms so rapid consonants don't disappear. If the first
        # window found a distinctive but incomplete prefix, check it at the
        # model's native stride on the next block. This changes the acoustic
        # evidence without another inference or a change to the sample clock.
        probe = self.adjustable and (self.attack_samples > 0 or (self.windows < 3 and self.recent is None))
        rapid = probe or (self.dense_until is not None and end < self.dense_until)
        # After several empty probes use longer native-stride context for
        # held vowels. Preserve dense speech and timed verification windows.
        if (self.recent is None and self.windows >= 4 and not self.check_timing and
                not (self.dense_until and end < self.dense_until)):
            rapid = False
        verify_prefix = self.windows == 1 and self.recent is None and self.ranker.cold_vote is not None
        hop = 160 if rapid and not verify_prefix else HOP
        window = 1.92 if rapid else 2.88
        # Keep full context while pickup or resume can still use it, even
        # after the decoder's shorter adjacency window closes. Beyond that
        # point trim old backing sound until a fresh match restores context.
        rejoining = self.recent is not None and end - self.recent[1] > MAX_PICKUP_GAP
        tracking = self.recent and end - self.recent[1] <= .72
        dense = self.compact_until is not None and end < self.compact_until
        if compact or rejoining or (dense and tracking and len(pcm) < .4 * SR):
            window = 1.12 if rapid else 1.68
        self.pcm = np.concatenate((self.pcm, pcm))[-round(SR*window):]
        if silent:
            self.activity(False, len(pcm))
            return None
        # A full-size first packet can already contain the opening word.
        # Only try it at the start of playback after a clean attack. Keep
        # this cursor-only probe out of the stride schedule, since changing
        # the next window can erase the first measured consonant.
        short = len(self.pcm) < SR * (.44 if len(pcm) < .4 * SR else .6)
        if short:
            if (not self.adjustable or len(pcm) < .4 * SR or end > .75
                    or self.windows or not self.opening_tokens.get(0)):
                return None
            edges = attacks(self.pcm, end)
            if not edges:
                return None
        try:
            scores = emissions(self.model, self.pcm, hop=hop)
        except ValueError:
            return None
        labels = scores.argmax(axis=1)
        frames = np.flatnonzero((labels >= 5) & (labels != np.r_[-1, labels[:-1]]))
        if short:
            if self.immediate_opening(labels[frames].tolist(), frames, scores, hop, end):
                onset = 1000 * (end - (len(self.pcm) - frames[0] * hop) / SR)
                if any(abs(edge - onset) <= 65 for edge in edges):
                    return {"line": 0}
            return None
        self.windows += 1
        # Activity depends on the recent audio, independent of packet size.
        self.activity(np.count_nonzero(frames >= len(labels)-round(.48*SR/hop)) >= 3, len(pcm))
        # A very dense passage can arrive while the last slow line is
        # still recognized. Re-evaluate cadence on the newest audio only.
        tail = frames[frames >= len(labels) - round(.96*SR/hop)]
        if len(tail) >= 14:
            self.compact_until = end + .96
        losing_track = self.recent is None or end - self.recent[1] >= .96
        if self.adjustable and (
                (len(tail) >= 14 and np.median(np.diff(tail)) * hop <= 1.5 * HOP) or
                (len(tail) >= 16 and (rapid or losing_track) and not probe)):
            self.dense_until = end + 3.36
        # The best path may collapse a consonant. After a rest, let the
        # ranker inspect competing probabilities for the next row only.
        if len(frames) < 3 and not (len(frames) == 2 and self.attack_samples and
                                    self.recent and end-self.recent[1] < 3.84):
            return None if compact else self.resume(end)
        heard = labels[frames].tolist()
        context = self.recent
        previous = self.recent if self.recent and end - self.recent[1] < 3.84 else None
        # Keep only recent, clean waveform onsets as corroboration of a
        # weak phonetic boundary. An amplitude change alone never advances
        # the cursor and cannot influence the clock.
        edges = attacks(self.pcm, end)
        ranked = self.ranker.evaluate(scores, hop / SR, end - len(self.pcm) / SR, end,
                                      previous[0] if previous else None, edges)
        if self.peak_index:
            if ranked:
                peaks = [(r.score, n, r.peak, r.count) for n, r in ranked.items()
                         if r.candidate and r.count >= 8]
                self.peaks = [(n, t, size) for _, n, t, size in sorted(peaks, reverse=True)[:3]]
            else:
                self.peaks = self.prefix_peaks(heard, frames, hop, end)
        self.interior = None
        hit = self._cursor(heard, frames, scores, hop, end) if len(frames) >= 6 else None
        # Several overlapping windows can repeat the *same* bad match.
        # Reject impossible jumps before they set the decoder's search
        # floor. Allow two lost lines plus fast speech since the last hit.
        # A seek resets context and permits joining at the new position.
        row, stamp = previous or (0, 0)
        limit = row + 2 + int(max(0, end - stamp) / .22)
        if context is None and self.tokens is not None:
            # A cold match several long verses ahead can pass the row
            # count guard on a coincidental word. Budget one letter per
            # native CTC frame since playback began, still allowing two
            # missing rows. A mid-song join uses the full player position.
            budget = max(0, end) * SR / HOP
            reachable = int(self.begins.searchsorted(budget, side='right')) + 1
            if reachable < len(self.lines):
                limit = min(limit, self.lines[reachable][0])
        if not self.check_timing and previous and self.tokens is not None:
            # A partially recognized word cannot skip several full lines.
            # Allow 30 letters/s plus a full packet of reporting latency.
            remaining = (end - previous[1] + .5) * 30
            for reachable in range(previous[0] + 1, limit):
                remaining -= len(self.opening_tokens.get(reachable, ()))
                if remaining < 0:
                    limit = reachable
                    break
        if hit and hit["line"] > limit:
            self.recent = context
            anchor = hit.get("anchor")
            hit = {"line": anchor[0], "start": anchor[1]} if anchor and row <= anchor[0] <= limit else None
        if self.lines and self.lines[-1][0] > limit:
            ranked = {n: r for n, r in ranked.items() if n <= limit}
        if hit:
            n = hit["line"]
            # A weak, isolated word cannot establish a new cursor. With
            # context, disallow jumping to a repeated phrase further ahead.
            reading = ranked.get(n)
            # A strong ending can win the joint token search with just
            # one stray letter in the next line. Keep the earlier onset,
            # but require evidence for the new line itself.
            weak = ((not previous or n != previous[0]) and n != self.interior and reading
                    and reading.count < 4 and reading.score < -3 and not reading.cursor
                    and not reading.confirmed and "start" not in hit)
            # A chorus can match a second copy of words still in the
            # acoustic window. Do not leap over the intervening lines.
            repeated = previous and n > previous[0] + 1 and any(
                self.opening_tokens.get(k) == self.opening_tokens.get(n)
                for k in range(max(0, previous[0]-3), previous[0]+1))
            if weak or repeated or (previous and n > previous[0] + 1 and n in self.ranker.ambiguous):
                # Rejecting a weak guess must not erase the last known
                # verse. It can guide a new search even after its short
                # adjacency window has closed.
                self.recent = context
                if weak and "anchor" in hit and (not previous or hit["anchor"][0] == previous[0]):
                    n, onset = hit["anchor"]
                    self.recent = (n, end)
                    hit = {"line": n, "start": onset}
                else:
                    hit = None
        floor = self.recent[0] if self.recent and end - self.recent[1] < 3.84 else 0
        # A sharp drum attack after a gap can still win the adjacent
        # short-prefix check. Don't promote that weak vote on its own.
        if previous and end - previous[1] > 1.2:
            next_row = previous[0] + 1
            next_reading = ranked.get(next_row)
            if (next_reading and next_reading.cursor and next_reading.count < 5
                    and next_reading.score < -3 and not next_reading.confirmed):
                ranked[next_row] = next_reading._replace(cursor=False)
        result = self.ranker.refine(hit, ranked, end, floor)
        if result is None and previous is None:
            row = self.cold_fragment(heard, frames, scores, hop)
            if row is not None and row <= limit and (not context or row > context[0]):
                result = {"line": row}
        if result is not None and context is None and "start" not in result and "anchor" not in result:
            index = result["line"]
            reading = ranked.get(index)
            if (reading and index != self.interior and not reading.confirmed and
                    self.conflicting_prefix(frames, hop, end, reading)):
                result = None
                self.recent = None
        if result is None and context is None and (len(scores) - frames[-1]) * hop <= .32 * SR:
            # A cold join may have a missing consonant or two before an
            # exact word appears. Compare only a continuous recent burst.
            gaps = np.flatnonzero(np.diff(frames) * hop > .36 * SR)
            first = int(gaps[-1] + 1) if gaps.size else 0
            onset = end - (len(self.pcm) - frames[first] * hop) / SR
            if end - onset <= 1.3:
                row = self.ranker.cold_prefix(heard[first:first+WIDTH], onset, end)
                if row is not None and row <= limit:
                    result = {"line": row}
        if result is None and context is None and self.immediate_opening(heard, frames, scores, hop, end):
            # Keep the fine startup probes running until a full match.
            return {"line": 0}
        if result is None:
            pickup = self.pickup(heard, frames, hop, end, self.recent, edges)
            if pickup is not None:
                result = {"line": pickup}
        if context and (result is None or result["line"] == context[0]):
            origin = end - len(self.pcm) / SR
            following = self.ranker.refrain(context, scores, origin, end, hop / SR, edges)
            # After losing the verse, overlapping windows can assign the
            # same instrumental sound to two successive words. Require a
            # recent burst of letters before using a soft continuation.
            # Independent word matches above can still find a quiet singer.
            if following is None and (not rejoining or self.quiet_samples < .48 * SR):
                following = self.ranker.continuation(context, scores, origin, end, hop / SR)
            if following is None and end - context[1] <= MAX_PICKUP_GAP:
                following = self.ranker.corroborate(context, scores, end, hop / SR)
            if following is not None:
                result = {"line": following}
        # A partial match can guide the live marker. Preserve the original
        # decoder for recording verification and all of its onset votes.
        if not self.check_timing and (not result or (context and result["line"] == context[0])):
            if result and "start" in result and self.adjacent_burst(heard, frames, scores, hop, end, result):
                next_row = result["line"] + 1
            else:
                previous_start = result.get("start") if result else None
                next_row = self.acoustic_hint(scores, hop, end, context, previous_start)
            if next_row is not None:
                # Keep a genuine measurement on the preceding line. The
                # pickup is a cursor vote, never an independent timestamp.
                if result is not None and "start" in result:
                    result = {"line": next_row, "anchor": [result["line"], result["start"]]}
                elif result:
                    result["line"] = next_row
                else:
                    result = {"line": next_row}
        if (not self.check_timing and result and context is None and result["line"] > 0
                and "anchor" not in result and self.windows >= 4):
            n = result["line"]
            r = ranked.get(n)
            # A weak word from the old end of a sliding window can win
            # many times. It cannot by itself choose a verse mid-song.
            stale = r and not r.cursor and (
                    (end - r.peak / 1000 >= 1 and r.score < 1.5) or
                    (end - r.peak / 1000 >= 1.6 and not hit and r.score < 3.7) or
                    (hit and r.score < -3 and "start" not in result))
            isolated = r and not hit and r.cursor and n > 1 and not (r.confirmed or r.stable)
            if (stale or isolated) and n != self.interior and not r.transition:
                self.recent = None
                result = None
        if result and "start" in result:
            result["start"] = attack_time(self.pcm, end, result["start"])
        if result and "anchor" in result:
            n, onset = result["anchor"]
            result["anchor"] = [n, attack_time(self.pcm, end, onset)]
        if result is None and context is None and self.recent is None:
            provisional = self.duplicate_fragment(heard, frames, scores, hop)
            if provisional is not None and provisional <= limit:
                return {"provisional": provisional}
        # When returning from a long break, a lone cursor guess can
        # otherwise move the search floor several rows into the future.
        # Keep the last actual position until another block agrees.
        if result and context and not previous and "start" not in result and "anchor" not in result:
            row = result["line"]
            if row != context[0] + 1 and row != context[0]:
                prior = self.pending_jump
                if prior is None or prior[0] != row or not 0 < end - prior[1] <= .72:
                    self.pending_jump = (row, end)
                    self.recent = context
                    return None
        if result:
            self.pending_jump = None
            if not self.last_change or self.last_change[0] != result["line"]:
                self.last_change = (result["line"], end)
                self.vote = None
        if result and (not hit or self.recent is None or result["line"] > floor):
            self.recent = (result["line"], end)
        return result if result or compact else self.resume(end)

    def _cursor(self, heard, frames, scores, hop, end):
        hit = self.identify(heard, frames, scores, hop, end)
        anchor = self.opening(heard, frames, scores, hop, end)
        if anchor is None:
            return hit
        n, onset = anchor
        if hit:
            if hit["line"] == n:
                hit.setdefault("start", onset)
            elif hit["line"] > n:
                hit["anchor"] = [n, onset]
            elif n == hit["line"] + 1 and hit.get("start", -1) < onset:
                # The end of a long line can still win the token search
                # after two windows have confirmed the next opening. Pass
                # both starts in order instead of throwing the newer one away.
                self.recent = (n, end)
                newer = {"line": n, "start": onset}
                if "start" in hit:
                    newer["anchor"] = [hit["line"], hit["start"]]
                return newer
            return hit
        if self.recent and self.recent[0] > n and end - self.recent[1] < 3.84:
            return {"line": self.recent[0], "anchor": [n, onset]}
        self.recent = (n, end)
        return {"line": n, "start": onset}

    def prefix_peaks(self, heard, frames, hop, end):
        """Return partial opening evidence, never a cursor or a confirmed onset."""
        start = end - len(self.pcm) / SR
        matcher = SequenceMatcher(None, [], heard, autojunk=False)
        candidates = []
        for pair in set(zip(heard, heard[1:])):
            bucket = self.peak_index.get(pair)
            if not bucket or len(bucket) > 32:
                continue  # Bound work on very common opening syllables.
            for n, prefix in bucket:
                matcher.set_seq1(prefix)
                runs = [b for b in matcher.get_matching_blocks() if b.size >= 2]
                if not runs or runs[0].a or max(b.size for b in runs) < 4:
                    continue
                size = sum(b.size for b in runs)
                if size < 6:
                    continue
                peak = round(1000 * (start + frames[runs[0].b] * hop / SR))
                if peak >= 0:
                    candidates.append((size, n, peak))
        return [(n, peak, size) for size, n, peak in sorted(candidates, reverse=True)[:3]]

    def opening(self, heard, frames, scores, hop, end):
        """Recover split prefixes using two windows of the same inference stream."""
        # Keep at most two preceding blocks. Gaps and seeks reset the votes.
        self.probes = {n: p for n, p in self.probes.items() if end - p[0] < 1.2}
        current = self.recent[0] if self.recent and end - self.recent[1] < 3.84 else None
        choices = {}
        for j in range(len(heard) - 4):
            bucket = self.openings.get((heard[j], heard[j+1]))
            if not bucket or len(bucket) > 16:
                continue  # Too common. Keep the work per window bounded.
            for entry in bucket.values():
                if entry is None:
                    continue
                n, text, seq, indices = entry
                if current is not None and abs(n - current) > 2:
                    continue
                nearby = current is not None and abs(n - current) <= 1
                match = SequenceMatcher(None, seq[:16], heard[j:j+17], autojunk=False)
                runs = [b for b in match.get_matching_blocks() if b.size >= 2]
                if not runs or runs[0].a or runs[0].b:
                    continue
                total = sum(b.size for b in runs)
                last = runs[-1]
                quality = total / (max(last.a, last.b) + last.size)
                # A short prefix on its own is ambiguous. Recover it only
                # when the joint phrase decoder also places the cursor here
                # and another window independently heard the same onset.
                short = (total == 5 and current == n and end - self.recent[1] <= 1.2 and
                         self.prefix_counts[tuple(seq[:5])] == 1 and
                         max(last.a, last.b) + last.size <= 7)
                if ((total < 6 and not short) or max(b.size for b in runs) < 3
                        or quality < (.50 if nearby else .60)):
                    continue
                if not nearby and (total < 7 or runs[0].size < 3):
                    continue
                i, k = last.a + last.size - 1, j + last.b + last.size - 1
                candidate = (total * quality, j, k, text[:indices[i]+1], short)
                if n not in choices or candidate[0] > choices[n][0]:
                    choices[n] = candidate

        # Match the onset in the overlapping windows before doing a small
        # forced alignment. No additional network call or longer PCM history.
        start = end - len(self.pcm) / SR
        ready = []
        for n in sorted(choices, key=lambda n: choices[n][0], reverse=True)[:3]:
            _, j, k, text, short = choices[n]
            peak = start + frames[j] * hop / SR
            prior = self.probes.get(n)
            self.probes[n] = (end, peak, short)
            if prior and abs(peak - prior[1]) <= (.05 if short or prior[2] else .08):
                ready.append((n, j, k, text, peak, short))
        for n, j, k, text, peak, short in sorted(ready, reverse=True):
            low = max(0, frames[j] - 5)
            high = min(len(scores), frames[k] + 6)
            try:
                chars = align(scores[low:high], text, self.pcm[low*hop:(high-1)*hop+400],
                              offset_s=low*hop/SR, hop=hop)
            except (NoPathError, ValueError):
                continue
            if (len(chars) < 5 or chars[0]["confidence"] < .35 or
                    sum(c["confidence"] > .3 for c in chars) < 5 or
                    chars[1]["start"] - chars[0]["start"] > .22):
                continue
            if short and (chars[0]["confidence"] < .5 or
                          any(b["start"] - a["start"] > .23 for a, b in zip(chars, chars[1:]))):
                continue
            # A common opening word can attach to the preceding line.
            # Reject paths that bridge a long, unsupported gap to the rest.
            if any(b["start"] - a["start"] > .32 and min(a["confidence"], b["confidence"]) < .25
                   for a, b in zip(chars, chars[1:])):
                continue
            onset = start + chars[0]["start"]
            if onset >= 0 and abs(onset - peak) <= .12:
                return n, round(1000 * onset)

    def identify(self, heard, frames, scores, hop, end):
        matcher = SequenceMatcher(None, [], heard, autojunk=False)
        candidates = []
        start = end - len(self.pcm)/SR
        recent = self.recent_line(heard) if (len(scores)-frames[-1])*hop <= SR*.65 else None
        # A seek resets recent context. Within continuous playback avoid
        # bouncing back to an earlier line on a shared word.
        floor = self.recent[0] if self.recent and end-self.recent[1] < 3.84 else 0
        if recent and recent[0] < floor:
            return None
        for n, text, seq, indices in [recent] if recent else self.lines:
            if n < floor:
                continue
            matcher.set_seq1(seq)
            blocks = [b for b in matcher.get_matching_blocks() if b.size >= 2]
            longest = max(blocks, key=lambda v: v.size, default=None)
            if not longest or longest.size < (3 if recent else 4):
                continue
            pairs = [(a+i, b+i) for a,b,k in blocks for i in range(k)]
            # Require sustained agreement through a recent phrase. A single
            # matching word in an instrumental break is insufficient.
            i,j = pairs[-1]
            if frames[j]*hop/SR + start < end-1.3:
                continue
            a,b = pairs[0]
            span = max(i-a, j-b)+1
            quality = len(pairs)/span
            if len(pairs) < 6 or quality < (.52 if recent else .63):
                continue
            merit = len(pairs) * quality - (len(heard)-j-1)*.38
            # Repeated choruses have identical token scores. Resolve them
            # only with a recent nearby match, never a made-up timestamp.
            nearby = self.recent and end-self.recent[1] < 3.84 and n in (floor, floor+1)
            if nearby:
                merit += .75
            elif not recent and (len(pairs) < 7 or (longest.size < 5 and len(pairs) < 9)):
                continue  # A common word alone cannot establish a position.
            # A missed consonant can split an otherwise strong opening.
            # Keep a short prefix only when the next matches stay nearby.
            dense = pairs[4][0] - a < 7 and pairs[4][1] - b < 7
            prefix = blocks[0] if dense else longest
            candidates.append((merit,n,prefix.a,prefix.b,i,j,indices,text))
        if not candidates:
            if recent:
                # Context can identify a short line, but only independently
                # confirmed onsets below can move the timeline.
                self.recent = (recent[0], end)
                return {"line": recent[0]}
            return None
        candidates.sort(reverse=True)
        best,n,a,b,i,j,indices,text = candidates[0]
        if not recent and best < 2.8:
            return None
        if len(candidates)>1 and best-candidates[1][0]<.55:
            return None  # ambiguous words or repeated phrases without an anchor
        self.recent = (n, end)
        update = {"line":n}
        if a>2 or (a>0 and frames[b]<a*2):
            return update
        # Refine only the phrase prefix that has actually occurred. Forcing
        # unseen future lyrics into a short window creates false timestamps.
        low = max(0, frames[b] - (5+3*a))
        high = min(len(scores),frames[j]+6)
        try:
            chars = align(scores[low:high],text[:indices[i]+1],
                          self.pcm[low*hop:(high-1)*hop+400],offset_s=low*hop/SR,hop=hop)
        except (NoPathError,ValueError):
            return update
        if not chars or sum(c["confidence"]>.3 for c in chars)<4:
            return update
        if chars[1]["start"] - chars[0]["start"] > .22:
            return update  # First letter attached to the end of a previous word.
        if a and max(c["confidence"] for c in chars[:a]) < .08:
            return update
        observed = round(1000*(start+chars[0]["start"]))
        # Reject implausible onsets that the forced path stretched
        # into a previous phrase or an instrumental gap.
        if not -.12 < (start+frames[b]*hop/SR)-observed/1000 < .18+.14*a:
            return update
        if observed < -100 or observed > end*1000:
            return update
        # A short line can end before the next window. Accept an isolated
        # measurement only for a strong start with dense acoustic support.
        # Weaker entrances still require two overlapping windows.
        # These are unshifted positions on the player's clock. Incoming lyric
        # timestamps never participate in matching, scoring or measurement.
        observed = max(0, observed)
        self.history.append((n, observed))
        self.history = self.history[-8:]
        same = [v for number, v in self.history if number == n and abs(observed-v) <= 180]
        strong = (best >= 6.5 and chars[0]["confidence"] > .35 and
                  sum(c["confidence"] > .4 for c in chars[:8]) >= 5)
        if len(same) >= 2 or strong:
            update["start"] = round(median(same))
        return update
