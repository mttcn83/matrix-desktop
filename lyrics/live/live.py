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
from acoustic import VocalRanker, WIDTH, features
from singing.features import ASSETS, PACKED, SR, HOP
from singing.audio import emissions
from singing.sync import _check_model, _prepare
from singing.align import _characters, align, NoPathError


def network():
    path = ASSETS / PACKED
    digest = _check_model(path, None)
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.inter_op_num_threads = 1
    opts.enable_mem_pattern = False
    if path.suffix != ".json":
        # A live session reuses its projection weights on every packet.
        # Prepare them once while the verified model is still in memory,
        # then drop the unpacked graph and temporary activation storage.
        from singing.features import _packed_session, release_scratch
        opts.enable_cpu_mem_arena = False
        opts.add_session_config_entry("session.force_spinning_stop", "1")
        opts.add_session_config_entry("session.intra_op.spin_duration_us", "1000")
        opts.add_session_config_entry("session.intra_op.spin_backoff_max", "8")

        def load(source):
            return ort.InferenceSession(source, opts, providers=["CPUExecutionProvider"])

        model = _packed_session(path, load, digest=digest)
        release_scratch()
        return model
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


class Follower:
    """Use distinctive CTC runs to select a line, then refine its first phoneme."""
    def __init__(self, model, lines, *, peaks=False):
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
        lengths = [len(seq) for _, _, seq, _ in self.lines]
        if lengths and sum(lengths) <= 16384:
            self.tokens = np.concatenate([seq for _, _, seq, _ in self.lines], dtype=np.int32)
            self.begins = np.r_[0, np.cumsum(lengths[:-1], dtype=np.intp)]
            self.steps = np.arange(len(self.tokens), dtype=np.int32)
        # Index distinctive openings separately from the live cursor. A fast
        # second line can win the cursor before the first onset is confirmed.
        self.openings = {}
        self.peak_index = {}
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

    def pickup(self, heard, frames, hop, end, previous, edges):
        """Reacquire the next short phrase on its first distinct consonants.

        A rest removes the previous ending from the joint decoder. Compare
        only the expected next opening, never search the whole lyric sheet
        on three or four phonemes. This can move the cursor, never the clock.
        """
        if not previous or end - previous[1] < .9 or end - previous[1] > 5:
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
        if not self.recent or not 1 <= end - self.recent[1] <= 5 or not self.adjustable:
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
        # The first three windows are short enough to sample at 10 ms without
        # sacrificing context. At 20 ms rapid consonants can disappear,
        # delaying the first match and hiding the very density we need to
        # measure. Keep to one inference per block, including after seeks.
        probe = self.adjustable and (self.attack_samples > 0 or (self.windows < 3 and self.recent is None))
        rapid = probe or (self.dense_until is not None and end < self.dense_until)
        hop = 160 if rapid else HOP
        window = 1.92 if rapid else 2.88
        # A fast transition can fit in a short window. Keep the surrounding
        # words for drawn-out vowels and sparse singing even after a match.
        # Under CPU pressure bound the next pass regardless of density.
        tracking = self.recent and end - self.recent[1] <= .72
        dense = self.compact_until is not None and end < self.compact_until
        if compact or (dense and tracking and len(pcm) < .4 * SR):
            window = 1.12 if rapid else 1.68
        self.pcm = np.concatenate((self.pcm, pcm))[-round(SR*window):]
        if silent:
            self.activity(False, len(pcm))
            return None
        # With small blocks, hear a second 240 ms packet immediately.
        # Keep the first coarse packet for context after a seek.
        if len(self.pcm) < SR * (.44 if len(pcm) < .4 * SR else .6):
            return None
        try:
            scores = emissions(self.model, self.pcm, hop=hop)
            self.windows += 1
        except ValueError:
            return None
        labels = scores.argmax(axis=1)
        frames = np.flatnonzero((labels >= 5) & (labels != np.r_[-1, labels[:-1]]))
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
                self.recent = previous
                if weak and "anchor" in hit and (not previous or hit["anchor"][0] == previous[0]):
                    n, onset = hit["anchor"]
                    self.recent = (n, end)
                    hit = {"line": n, "start": onset}
                else:
                    hit = None
        floor = self.recent[0] if self.recent and end - self.recent[1] < 3.84 else 0
        result = self.ranker.refine(hit, ranked, end, floor)
        if result is None:
            pickup = self.pickup(heard, frames, hop, end, self.recent, edges)
            if pickup is not None:
                result = {"line": pickup}
        if context and (result is None or result["line"] == context[0]):
            copy = self.ranker.refrain(context, scores, end-len(self.pcm)/SR, end, hop/SR, edges)
            if copy is not None:
                result = {"line": copy}
        if result and "start" in result:
            result["start"] = attack_time(self.pcm, end, result["start"])
        if result and "anchor" in result:
            n, onset = result["anchor"]
            result["anchor"] = [n, attack_time(self.pcm, end, onset)]
        if result and (not hit or result["line"] > floor):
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
