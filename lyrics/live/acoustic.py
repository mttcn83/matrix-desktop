"""Score supplied phrase openings against the acoustic posterior, without a clock."""
from typing import NamedTuple

import numpy as np

WIDTH = 16


def encode(sequences):
    """Padding is masked in the recurrence, never matched against CTC blank."""
    tokens = np.zeros((len(sequences), WIDTH), dtype=np.int32)
    for row, seq in zip(tokens, sequences):
        row[:len(seq)] = seq[:WIDTH]
    return tokens


def _paths(logp, letters, tokens, step):
    """Score every possible first frame, retaining the winning continuations."""
    rows, frames = len(tokens), len(logp)
    t = np.arange(frames, dtype=np.int16)
    cost = np.cumsum(step * 2.4 + .38 * letters)
    gain = 1.5 + .46 * np.maximum(logp.T, -8)
    following = np.zeros((rows, frames + 2), dtype=np.float32)
    # Backpointers also distinguish a deletion from a low-ranked acoustic hit.
    take = []
    where = []
    for i in reversed(range(tokens.shape[1])):
        label = tokens[:, i]
        match = gain[label] + following[:, 1:frames+1]
        if i < tokens.shape[1] - 1:
            repeat = (label == tokens[:, i+1]) & (label != 0)
            match[repeat] = gain[label[repeat]] + following[repeat, 2:]
        if i == 0:
            break  # The opening itself must have acoustic evidence.
        omit = following[:, :frames] - 1.15
        # Best start at or after each frame, with a cumulative gap cost.
        suffix = match - cost
        best = np.maximum.accumulate(suffix[:, ::-1], axis=1)[:, ::-1]
        pos = np.minimum.accumulate(np.where(suffix == best, t, frames)[:, ::-1],
                                    axis=1)[:, ::-1]
        best += cost
        take.append(np.where(best >= omit, best > 0, -(omit > 0).astype(np.int8)))
        where.append(pos)
        following[:, :frames] = np.where(label[:, None], np.maximum(0, np.maximum(best, omit)), 0)
    return match, take, where


def _trace(tokens, frames, onset, take, where):
    index = np.arange(len(tokens))
    at = onset + 1 + (tokens[:, 0] == tokens[:, 1])
    path = [onset]
    for i in range(1, tokens.shape[1]):
        j = np.minimum(at, frames - 1)
        action = take[-i][index, j]
        used = (at < frames) & (action == 1) & (tokens[:, i] != 0)
        at = np.where(action == 0, frames, at)
        k = where[-i][index, j]
        path.append(np.where(used, k, -1))
        repeat = tokens[:, i] == tokens[:, i+1] if i+1 < tokens.shape[1] else False
        at = np.where(used, k + 1 + repeat, at)
    return np.stack(path, axis=1)


def features(scores, tokens, step):
    """Feature interface used during training."""
    return _openings(scores, tokens, step)[:3]


def _openings(scores, tokens, step):
    """Find one local path per opening. Return features, onset frames and support.

    Work backwards from any observed prefix length. A path may stop before
    unseen words, skip a masked consonant, or cross a gap in the vocal. Passing
    over other recognizable letters costs more than passing over silence.
    """
    rows, frames = len(tokens), len(scores)
    index = np.arange(rows)
    t = np.arange(frames, dtype=np.int16)
    logp = scores - scores.max(axis=1, keepdims=True)
    logp -= np.log(np.exp(logp).sum(axis=1, keepdims=True))
    letters = np.exp(logp[:, 5:]).sum(axis=1)
    match, take, where = _paths(logp, letters, tokens, step)
    onset = match.argmax(axis=1)
    strength = match[index, onset]
    alternate = np.where(abs(t - onset[:, None]) * step > .12, match, -10).max(axis=1)
    # A different row fitting the same syllable is evidence of ambiguity.
    best_two = np.partition(match, -2, axis=0)[-2:] if rows > 1 else None
    rival = np.zeros(rows)
    if rows > 1:
        competitors = np.where(match == best_two[1], best_two[0], best_two[1])
        rival = np.where(abs(t - onset[:, None]) * step < .1, competitors, -10).max(axis=1)
    path = _trace(tokens, frames, onset, take, where)
    raw = np.where(path >= 0, logp[path, tokens], -np.inf)
    supported = raw > -3.25
    count = supported.sum(axis=1)
    conf = np.exp(raw)
    positions = np.maximum.accumulate(path, axis=1)
    gaps = np.diff(positions, axis=1) * step
    duration = (positions[:, -1] - onset) * step
    skipped = np.maximum(0, letters.cumsum()[positions[:, -1]] -
                         letters.cumsum()[onset] - supported[:, 1:].sum(axis=1))
    # Word boundary support and strength of a rival consonant just before
    # this entrance help separate a pickup from a repeated word mid-phrase.
    before = onset[:, None] - np.arange(1, min(frames, round(.16 / step)) + 1)
    boundary = np.max(np.where(before >= 0, np.exp(logp[before, 4]), 0), axis=1)
    prior = np.sum(np.where(before >= 0, letters[before], 0), axis=1)
    x = np.column_stack((
        strength, strength - np.maximum(0, alternate), strength - np.maximum(0, rival),
        count, conf.sum(axis=1), conf[:, 0], conf[:, 1:4].sum(axis=1),
        np.maximum(raw[:, 0], -8), supported[:, :5].sum(axis=1),
        gaps[:, :3].max(axis=1), gaps.max(axis=1), duration, skipped,
        (raw > -.69).sum(axis=1), (path >= 0).sum(axis=1) - count,
        boundary, prior, (onset * step < .1), np.minimum(1., duration),
        np.maximum(0, gaps[:, 0]-.16), np.minimum(5, strength),
    ))
    return x, onset, count, (logp, letters, match, take, where)


# Logistic head fitted on 10,762 cropped vocal windows with competing lyrics,
# including late listening starts and compressed gaps. Coefficients use the
# unscaled features above. No track identity or timestamp is an input.
WEIGHTS = np.array([
    .608236, .387802, .479415, -.312018, -.623425, -.499606, .359457,
    .149792, .459859, -.349273, -4.431417, 3.501933, -.06764, .045343,
    .043697, .784394, -.249757, -6.314965, 4.128682, -.028569, .015384,
])
BIAS = -6.363954


# A separate logistic head trained on 6,891 candidate boundaries in
# speech mixtures, including partial words and negative pairs that share
# only the head or tail. It scores the transition, not the next line alone.
BOUNDARY_WEIGHTS = np.array([
    .05054, -.155445, -.071625, .333483, .469081, .230239, .389566,
    .319072, .262708, .226223, .106513, .206916, .056127, 10.376365,
    -.650008, -2.677956, .015856, .125244,
])
BOUNDARY_BIAS = -6.97291


class Reading(NamedTuple):
    peak: int
    count: int
    score: float
    stable: bool
    transition: bool = False
    cursor: bool = False

    @property
    def candidate(self):
        return self.transition or (
            self.peak >= 0 and self.count >= 8 and
            (self.score >= 1.5 or (self.stable and self.count >= 12)))

    @property
    def confirmed(self):
        # A single pass needs much higher log odds than two agreeing windows.
        return self.transition or (self.candidate and (self.score >= 3.7 or self.stable))

    def supports(self, onset):
        # A forced phoneme alignment supplies independent evidence and can
        # rescue a shorter phrase. Never move it to a different syllable.
        return (abs(self.peak - onset) <= 120 and
                ((self.count >= 8 and self.score >= -2) or
                 (self.count >= 6 and self.score >= 1.5)))


class VocalRanker:
    """Find distinctive sung prefixes, independently of the live cursor."""

    def __init__(self, lines):
        # Bound the search even for book-length text. Identical openings
        # cannot distinguish a chorus or a repeated phrase within one line.
        self.reset()
        self.rows = []
        self.ambiguous = set()
        self.short = set()
        self.repeated = set()
        self.copies = {}
        if len(lines) > 256:
            return
        parts = [bytes(line[2]) for line in lines]
        song = b'\0'.join(parts)
        for (number, _, seq, _), part in zip(lines, parts):
            if len(seq) < 5:
                continue
            if len(seq) < 8:
                # A unique short line can be heard across a boundary.
                # It still cannot independently vote on the song clock.
                self.short.add(number)
                if song.find(part) == song.rfind(part):
                    self.rows.append((number, seq))
                continue
            # A prefix repeated within its own row cannot even cast a
            # partial vote. A prefix embedded in another row may still
            # appear among alternatives, but cannot set the clock alone.
            if part.find(part[:8], 1) >= 0:
                self.repeated.add(number)
            if any(text.find(part[:8], 1) >= 0 for text in parts):
                self.ambiguous.add(number)
            elif song.find(part[:12]) == song.rfind(part[:12]):
                self.rows.append((number, seq))
        # For repeated text compare the expected copy with its nearby
        # alternatives. A repeated opening by itself has no unique clock.
        for row, (n, _, seq, _) in enumerate(lines):
            if len(seq) >= 5 and parts.count(parts[row]) > 1:
                rivals = [v for _, _, v, _ in lines[max(0, row-2):row+3] if v != seq]
                self.copies[n] = encode([seq, *rivals])
        if self.rows:
            self.tokens = encode([seq for _, seq in self.rows])
            # An abrupt transition can have only a few letters on its right.
            # Pair each distinctive opening with the *adjacent* ending only.
            by_number = {n: seq for n, _, seq, _ in lines}
            self.tails = encode([by_number.get(n-1, [])[-10:][::-1] for n, _ in self.rows])[:, :10]

    def reset(self):
        self.previous = {}
        self.pending = {}
        self.pickup = None
        self.adjacent = None

    def evaluate(self, scores, step, origin, end, previous=None, edges=()):
        """Return acoustic peak, supported letter count, log odds and agreement."""
        if not self.rows or len(scores) * step < .32 or not np.isfinite(scores.max(axis=1)).all():
            return {}
        x, frames, counts, paths = _openings(scores, self.tokens, step)
        odds = x @ WEIGHTS + BIAS
        current = {}
        self.adjacent = previous + 1 if previous is not None else None
        occupied_until = None
        pickup = self.pickup
        self.pickup = None
        for i, (n, _) in enumerate(self.rows):
            peak = round(1000 * (origin + int(frames[i]) * step))
            count = int(counts[i])
            prior = self.previous.get(n)
            stable = (prior is not None and 0 < end - prior[0] <= 1.05
                      and abs(prior[1] - peak) <= 60 and odds[i] >= -1
                      and odds[i] + prior[2] >= 1)
            # A truncated first word can still fit the rest of its line.
            # Do not promote an edge reading from a single partial window.
            score = float(odds[i])
            if frames[i] * step < .16 and not stable:
                score = min(score, 0.)
            # A short, distinctive burst can locate the words before the
            # onset is reliable. Never use this flag to change the clock.
            cursor = (0 <= end*1000 - peak < 950 and count >= 8 and score >= -2 and
                      x[i, 0] >= 5 and x[i, 1] >= 1.2 and x[i, 2] >= 2.6 and
                      x[i, 8] >= 4 and x[i, 11] < .8)
            # Drawn-out syllables may take seconds to reach eight letters.
            # Once the preceding line is known, let a distinct, recently
            # heard prefix move only the highlight. Require two overlapping
            # windows at the same position and fresh evidence in the second.
            age = end - peak / 1000
            if (previous == n - 1 and .08 <= age <= 1.1 and count >= 3 and
                    x[i, 0] >= 2.6 and x[i, 1] >= 1 and x[i, 2] >= 1 and
                    x[i, 5] >= .25 and x[i, 8] >= 3 and x[i, 10] < .4 and
                    x[i, 11] >= age - .35 and x[i, 13] >= 2):
                self.pickup = (n, peak, end, count)
                if (pickup and pickup[0] == n and abs(pickup[1] - peak) <= 60
                        and 0 < end - pickup[2] <= .5 and count >= 4
                        and count > pickup[3] and x[i, 0] >= 3.6):
                    cursor = True
            # A partial opening can independently locate a continued line.
            # Reject stale runs, a tied row, or a peak embedded in the
            # preceding word. These cues never vote on an onset.
            expected = n == self.adjacent
            if expected and .07 <= age < .8:
                clear = any(abs(peak - at) <= 70 for at in edges)
                # After a rest the new word can be clear in the posterior
                # even when the best path only contains two letters. Require
                # a clean onset, no rival and support for four initial sounds.
                if (clear and x[i, 16] < .5 and x[i, 0] >= 3.3 and
                        x[i, 1] >= 1.5 and x[i, 2] > 0 and x[i, 5] >= .45 and
                        x[i, 8] >= 4 and x[i, 13] >= 2 and x[i, 11] >= age - .3):
                    cursor = True
                if (clear and x[i, 11] >= age - .28
                        and x[i, 0] >= 2.2 and x[i, 1] >= .4
                        and x[i, 2] >= .8 and x[i, 8] >= 3 and x[i, 13] >= 2
                        and x[i, 10] <= .3 and x[i, 12] < 1.5):
                    cursor = True
            if n == previous and count >= 8 and score >= 2:
                occupied_until = peak + 1000 * x[i, 11]
            if expected and occupied_until is not None and peak < occupied_until - 60:
                cursor = False
            current[n] = Reading(peak, count, score, bool(stable), cursor=bool(cursor))
        if len(self.rows) > 1 and np.count_nonzero(paths[1] > .5) >= 10:
            self._transitions(current, step, origin, previous, edges, *paths)
        self.previous = {n: (end, r.peak, r.score) for n, r in current.items()
                         if not r.transition and r.count >= 8 and r.score >= -1}
        return {n: r for n, r in current.items()
                if n not in self.short or r.transition or r.cursor}

    def _transitions(self, current, step, origin, previous, edges, logp, letters, match, take, where):
        """Use evidence on both sides of a fast line break in the same packet."""
        frames = len(letters)
        idx = np.arange(len(self.rows))
        t = np.arange(frames, dtype=np.int16)
        # Read the last letters of the preceding line backwards. The two
        # paths must be disjoint, even if the last and first words rhyme.
        back, left_take, left_where = _paths(logp[::-1], letters[::-1], self.tails, step)
        back[self.tails[:, 0] == 0] = -100
        # A boundary can have a short pause, but words between the two
        # paths make the transition unlikely.
        cost = np.cumsum(5 * step + .65 * letters)
        values = back[:, ::-1] + cost
        best = np.maximum.accumulate(values, axis=1)
        ends = np.maximum.accumulate(np.where(values == best, t, -1), axis=1)
        sep = 1 + (self.tails[:, 0] == self.tokens[:, 0])
        at = t - sep[:, None]
        joint = np.where(at >= 0, best[idx[:, None], at] - cost[at] + match, -100)
        onset = joint.argmax(axis=1)
        finish = ends[idx, onset-sep]
        strength = joint[idx, onset]
        # Reject both a second possible time for the same transition and
        # another line that can explain the very same acoustic boundary.
        alternate = np.where(abs(t - onset[:, None]) * step > .12, joint, -100).max(axis=1)
        rival = np.partition(joint, -2, axis=0)[-2, onset]
        margin = strength - np.maximum(alternate, rival)
        right = _trace(self.tokens, frames, onset, take, where)
        left = _trace(self.tails, frames, frames-1-finish, left_take, left_where)
        right_logp = np.where(right >= 0, logp[right, self.tokens], -np.inf)
        left_logp = np.where(left >= 0, logp[::-1][left, self.tails], -np.inf)
        head_hits = right_logp > -3.25
        tail_hits = left_logp > -3.25
        support = head_hits.sum(axis=1) + tail_hits.sum(axis=1)
        head = match[idx, onset]
        tail = back[idx, frames-1-finish]
        span = (onset - finish) * step
        # Only a known adjacent line may bridge on shorter evidence.
        adjacent = np.array([n-1 == previous for n, _ in self.rows])
        enough = ((strength >= 12) & (support >= 12)) | (
            adjacent & (strength >= 11) & (support >= 10))
        ok = (enough & (margin >= 1.3) &
              (head >= 4.) & (tail >= 4.) &
              (head_hits[:, :5].sum(axis=1) >= 3) & (tail_hits[:, :6].sum(axis=1) >= 3) &
              (logp[onset, self.tokens[:, 0]] >= -2.) & tail_hits[:, 0] &
              (span <= .3))

        # Some consonants never win their first CTC frame. A distinctive
        # outgoing tail paired with an active, matching continuation can
        # still identify a transition. Score existing paths only.
        for i in np.flatnonzero(adjacent & ~ok):
            n = self.rows[i][0]
            age = (frames - onset[i])*step
            if not (.04 <= age <= .62 and .04 <= span[i] <= .32):
                continue
            first = np.flatnonzero(head_hits[i])
            last = np.flatnonzero(tail_hits[i])
            if len(first) < 2 or len(last) < 3 or first[0] > 1 or last[0] > 1 or first[1] > 4:
                continue
            peak = (origin + onset[i] * step) * 1000
            clear = any(abs(peak - at) <= 75 for at in edges)
            # In a mix, a clear attack agreeing with the first phoneme
            # can separate it from low-level letters in the backing.
            sharp = clear and right_logp[i, 0] >= -.45 and margin[i] >= 1
            if ((frames - right[i, first[-1]]) * step > .2 or
                    letters[finish[i]+1:onset[i]].sum() > (2.1 if sharp else 1.1)):
                continue
            if not ((head[i] >= 1.35 and tail[i] >= 1.8 and margin[i] >= .55 and
                     support[i] >= 8 and strength[i] >= 4.5) or
                    (clear and head[i] >= .75 and tail[i] >= 1.0 and
                     margin[i] >= .1 and support[i] >= 6 and strength[i] >= 2.5)):
                continue
            current[n] = current[n]._replace(cursor=True)

        # Score near misses only for the line immediately after a known
        # cursor. An unrelated word or a break cannot open a new search.
        nearby = (adjacent & ~ok & (head >= 2.4) & (tail >= 3.2) & (span <= .28) &
                  (margin >= .75) & (head_hits[:, :5].sum(axis=1) >= 2) &
                  (tail_hits[:, :6].sum(axis=1) >= 3) &
                  (right_logp[:, 0] > -2) & (left_logp[:, 0] > -2))
        for i in np.flatnonzero(nearby):
            n = self.rows[i][0]
            if current[n].confirmed:
                continue
            skipped = letters[finish[i]+1:onset[i]].sum()
            age = (frames - onset[i]) * step
            features = np.array([
                head[i], tail[i], strength[i], strength[i] - alternate[i], strength[i] - rival[i],
                head_hits[i].sum(), tail_hits[i].sum(),
                head_hits[i, :4].sum(), tail_hits[i, :4].sum(),
                np.exp(right_logp[i, 0]), np.exp(left_logp[i, 0]),
                np.exp(right_logp[i, 1:4]).sum(), np.exp(left_logp[i, 1:4]).sum(),
                span[i], min(skipped, 4), min(.8, age), min(5., head[i]), min(5., tail[i]),
            ])
            odds = features @ BOUNDARY_WEIGHTS + BOUNDARY_BIAS
            if odds > 5.3 and head_hits[i].sum() >= 3 and support[i] >= 9:
                ok[i] = True
            elif odds > 2 and age < .6:
                # Early cursor hint only. Never reuse the combined score
                # to confirm a provisional opening or to seek.
                current[n] = current[n]._replace(cursor=True)
        for i in np.flatnonzero(ok):
            n = self.rows[i][0]
            peak = round(1000 * (origin + int(onset[i])*step))
            if not current[n].confirmed and peak >= 0:
                # Peak transport counts the new opening only. Letters from
                # the preceding line are never an independent vote for it.
                current[n] = Reading(peak, int(head_hits[i].sum()), current[n].score,
                                     False, transition=True)

    def refrain(self, previous, scores, origin, end, step, edges):
        """Resolve an exact repeat by its place after a known phrase.

        The global matcher deliberately excludes indistinguishable rows.
        Use only the expected next copy and return a display hint, never
        a timestamp. Skip a second identical line until a new attack.
        """
        if previous is None or end-previous[1] > 9:
            return None
        n = previous[0]+1
        tokens = self.copies.get(n)
        if tokens is None:
            return None
        x, starts, counts, _ = _openings(scores, tokens, step)
        peak = origin + starts[0]*step
        if not .08 <= end-peak <= .78 or peak < previous[1]-.18:
            return None
        clear = any(abs(peak*1000-at) <= 65 for at in edges)
        if previous[0] in self.copies and np.array_equal(
                self.copies[previous[0]][0], tokens[0]) and (not clear or peak<=previous[1]):
            return None
        strength, margin, rival = x[0, :3]
        if margin < .8 or rival < .5 or x[0, 11] < end-peak-.30:
            return None
        if counts[0] >= 6 and strength >= 5 and x[0, 13] >= 3:
            return n
        if clear and counts[0] >= 5 and strength >= 3 and x[0, 13] >= 2:
            return n
        return None

    def refine(self, hit, ranked, end, floor):
        """Combine measured openings with a separate, forward-moving cursor."""
        if not ranked and not self.ambiguous:
            return hit
        measurements = {n: r.peak for n, r in ranked.items() if r.confirmed}
        # A distinctive line independently selected by the cursor can
        # confirm a strong prefix before the next 480 ms packet arrives.
        if hit and hit["line"] in ranked:
            current = ranked[hit["line"]]
            if current.candidate and current.score >= 3:
                measurements[hit["line"]] = current.peak
        pending = self.pending
        self.pending = {}
        if hit:
            if "anchor" in hit:
                i, t = hit.pop("anchor")
                self.pending[i] = (t, end)
            if "start" in hit:
                self.pending[hit["line"]] = (hit.pop("start"), end)

        # Recheck an incomplete forced alignment once as the rest of the
        # phrase arrives. Never carry a vote across a seek or a capture gap.
        for n, (t, seen) in (pending | self.pending).items():
            if end - seen > .65 or n in self.ambiguous:
                continue
            if n not in ranked:
                # Short and non-unique prefixes still use the phrase decoder.
                if end == seen:
                    measurements[n] = t
            elif ranked[n].supports(t):
                measurements[n] = t
        # A provisional reading is only a display hint. Keep it separate
        # from measurements so a swallowed first letter cannot retime a song.
        if (floor or hit or self.adjacent == floor + 1) and floor + 1 in ranked and ranked[floor + 1].cursor:
            hit = {"line": floor + 1}
        elif not hit and floor in ranked and ranked[floor].cursor:
            hit = {"line": floor}
        if not measurements:
            return hit
        if hit and hit['line'] + 1 in measurements:
            n = hit['line'] + 1
            if measurements[n] > measurements.get(n - 1, -1):
                hit = {"line": n}
        if hit is None:
            n = max(measurements)
            if n < floor:
                return None
            hit = {"line": n}
        n = hit["line"]
        if n in measurements:
            hit["start"] = measurements[n]
        earlier = [i for i, t in measurements.items()
                   if i < n and t < hit.get("start", end * 1000)]
        if earlier:
            prev = max(earlier)
            hit["anchor"] = [prev, measurements[prev]]
        return hit
