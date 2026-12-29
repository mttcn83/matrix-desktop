"""Rolling acoustic alignment. No audio/text files, no transcription or network."""
from difflib import SequenceMatcher
from statistics import median
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
run.prepare()
import numpy as np
import soxr
from singing.features import ASSETS, PACKED, SR, HOP, session
from singing.audio import emissions
from singing.sync import _check_model, _prepare
from singing.align import _characters, align, NoPathError


def network():
    path = ASSETS / PACKED
    return session(path, threads=4, digest=_check_model(path, None))


class Follower:
    """Use distinctive CTC runs to select a line, then refine its first phoneme."""
    def __init__(self, model, lines):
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
        scores = np.maximum.reduceat(row[1:], self.begins)
        best = int(scores.argmax())
        if scores[best] < 8:
            return None
        if len(scores) > 1 and scores[best] - np.partition(scores, -2)[-2] < 2:
            return None  # Ambiguous ending, often a repeated chorus.
        return self.lines[best]

    def reset(self):
        self.pcm = np.empty(0, dtype=np.float32)
        self.last = None
        self.history = []
        self.recent = None
        self.dense_until = None
        self.windows = 0
        self.quiet = 0
        self.attack = 0

    def activity(self, voiced):
        # Background sound or silence before the voice can exhaust the
        # initial fine pass. Re-arm on a gap and count only voiced blocks.
        if voiced:
            self.quiet = 0
            self.attack = max(0, self.attack-1)
        else:
            self.quiet += 1
            if self.quiet >= 3:
                self.attack = 3

    def push(self, pcm, rate, end):
        if (pcm.ndim != 1 or not pcm.size or rate <= 0 or not np.isfinite(end)
                or not np.isfinite(pcm).all()):
            raise ValueError("Expected finite mono audio and a playback position")
        if self.last is not None and abs(end - self.last - len(pcm)/rate) > .18:
            self.reset()
        self.last = end
        if rate != SR:
            pcm = soxr.resample(pcm, rate, SR)
        # The first two windows are short enough to sample at 10 ms without
        # sacrificing context. At 20 ms rapid consonants can disappear,
        # delaying the first match and hiding the very density we need to
        # measure. Keep to one inference per block, including after seeks.
        probe = self.adjustable and (self.attack > 0 or (self.windows < 2 and self.recent is None))
        rapid = probe or (self.dense_until is not None and end < self.dense_until)
        hop = 160 if rapid else HOP
        window = 1.92 if rapid else 2.88
        self.pcm = np.concatenate((self.pcm, pcm))[-round(SR*window):]
        if np.max(np.abs(pcm)) < .0001:
            self.activity(False)
            return None
        if len(self.pcm) < SR*.9:
            return None
        try:
            scores = emissions(self.model, self.pcm, hop=hop)
            self.windows += 1
        except ValueError:
            return None
        labels = scores.argmax(axis=1)
        frames = np.flatnonzero((labels >= 5) & (labels != np.r_[-1, labels[:-1]]))
        self.activity(np.count_nonzero(frames >= len(labels)-round(len(pcm)/hop)) >= 3)
        # A fine probe resolves more letters even at ordinary speeds. Keep
        # it only if the typical spacing is at most 1.5 coarse frames, or
        # we lose useful context for longer phrases. Once acquired, allow
        # brief gaps in a dense verse.
        losing_track = self.recent is None or end - self.recent[1] >= .96
        if (self.adjustable and (rapid or losing_track) and
                np.count_nonzero(frames >= len(labels) - round(.96*SR/hop)) >= 16 and
                (not probe or np.median(np.diff(frames)) * hop <= 1.5 * HOP)):
            self.dense_until = end + 3.36
        if len(frames) < 6:
            return None
        # Match integer IDs, never decode or save an open-ended transcript.
        heard = labels[frames].tolist()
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
