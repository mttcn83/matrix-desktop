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
        self.lines = []
        for number, (line, _) in enumerate(lines):
            clean = _prepare(line)
            encoded = [(i, t) for i, t in _characters(clean) if t >= 5]
            if len(encoded) >= 4:
                self.lines.append((number, clean, [v for _, v in encoded],
                                   [i for i, _ in encoded]))
        self.reset()

    def reset(self):
        self.pcm = np.empty(0, dtype=np.float32)
        self.last = None
        self.history = []
        self.recent = None
        self.quiet = 0

    def push(self, pcm, rate, end):
        if self.last is not None and abs(end - self.last - len(pcm)/rate) > .18:
            self.reset()
        self.last = end
        if rate != SR:
            pcm = soxr.resample(pcm, rate, SR)
        # Eight overlapping 480 ms blocks bound latency and memory on CPU.
        self.pcm = np.concatenate((self.pcm, pcm))[-round(SR*3.84):]
        if np.max(np.abs(pcm)) < .0001:
            self.quiet += 1
            return None
        self.quiet = 0
        if len(self.pcm) < SR*.9:
            return None
        try:
            scores = emissions(self.model, self.pcm)
        except ValueError:
            return None
        labels = scores.argmax(axis=1)
        frames = np.flatnonzero((labels >= 5) & (labels != np.r_[-1, labels[:-1]]))
        if len(frames) < 6:
            return None
        # Match integer IDs, never decode or save an open-ended transcript.
        heard = labels[frames].tolist()
        matcher = SequenceMatcher(None, [], heard, autojunk=False)
        candidates = []
        start = end - len(self.pcm)/SR
        for n, text, seq, indices in self.lines:
            matcher.set_seq1(seq)
            blocks = [b for b in matcher.get_matching_blocks() if b.size >= 2]
            if not blocks or max(b.size for b in blocks) < 4:
                continue
            pairs = [(a+i, b+i) for a,b,k in blocks for i in range(k)]
            # Require sustained agreement through a recent phrase. A single
            # matching word in an instrumental break is insufficient.
            i,j = pairs[-1]
            if frames[j]*HOP/SR + start < end-1.3:
                continue
            a,b = pairs[0]
            span = max(i-a, j-b)+1
            quality = len(pairs)/span
            if len(pairs) < 6 or quality < .52:
                continue
            merit = len(pairs) * quality - (len(heard)-j-1)*.38
            # Repeated choruses have identical token scores. Resolve them
            # only with a recent nearby match, never a made-up timestamp.
            if self.recent is not None:
                previous, when = self.recent
                if end - when < 8 and n in (previous, previous + 1):
                    merit += .75
            # Use a distinctive run for the onset. A two-letter word
            # may belong to the previous line, several seconds earlier.
            prefix = next(v for v in blocks if v.size >= 4)
            candidates.append((merit,n,prefix.a,prefix.b,i,j,indices,text))
        if not candidates:
            return None
        candidates.sort(reverse=True)
        best,n,a,b,i,j,indices,text = candidates[0]
        if best < 2.8:
            return None
        if len(candidates)>1 and best-candidates[1][0]<.55:
            return None  # ambiguous words or repeated phrases without an anchor
        self.recent = (n, end)
        update = {"line":n}
        if a>2 or (a>0 and frames[b]<a*2):
            return update
        # Refine only the phrase prefix that has actually occurred. Forcing
        # unseen future lyrics into a short window creates false timestamps.
        low = max(0, frames[b]-min(40,7+5*a))
        high = min(len(scores),frames[j]+6)
        try:
            chars = align(scores[low:high],text[:indices[i]+1],
                          self.pcm[low*HOP:(high-1)*HOP+400],offset_s=low*HOP/SR)
        except (NoPathError,ValueError):
            return update
        if not chars or sum(c["confidence"]>.3 for c in chars)<4:
            return update
        observed = round(1000*(start+chars[0]["start"]))
        # Reject implausible onsets that the forced path stretched
        # into a previous phrase or an instrumental gap.
        if not -.12 < (start+frames[b]*HOP/SR)-observed/1000 < .18+.14*a:
            return update
        if observed < -100 or observed > end*1000:
            return update
        # Two overlapping windows must agree about the same line entrance.
        # These are unshifted positions on the player's clock. Incoming lyric
        # timestamps never participate in matching, scoring or measurement.
        observed = max(0, observed)
        self.history.append((n, observed))
        self.history = self.history[-8:]
        same = [v for number, v in self.history if number == n and abs(observed-v) <= 180]
        if len(same) >= 2:
            update["start"] = round(median(same))
        return update
