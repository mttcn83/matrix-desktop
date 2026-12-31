"""Score supplied phrase openings against the acoustic posterior, without a clock."""
from typing import NamedTuple

import numpy as np

from singing.align import TOKENS

WIDTH = 16


def _phonetic_weights():
    # Allow nearby sounds as weaker alternatives in sung words. Only
    # the display cursor uses these scores. Timing still uses raw logits.
    weights = np.zeros((len(TOKENS), len(TOKENS)), dtype=np.float32)
    for group in ("AEIOU", "NM", "CKGQ", "BP", "DT", "SZ", "FV", "LR", "IY", "VW"):
        ids = [TOKENS.index(c) for c in group]
        weights[np.ix_(ids, ids)] = .5
    np.fill_diagonal(weights[5:, 5:], 1)
    return weights


_PHONETIC = _phonetic_weights()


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


def _openings(scores, tokens, step, *, phonetic=False):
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
    if phonetic:
        logp = np.log(np.maximum(np.exp(logp) @ _PHONETIC, 1e-7))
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
        self.contexts = {}
        self.distinct = set()
        self.unique_prefixes = set()
        self.cold_tokens = None
        if len(lines) > 256:
            return
        if len(lines) >= 2:
            # Include duplicate rows and near-neighbors as competitors,
            # even when they cannot independently identify a verse.
            self.cold_tokens = encode([line[2] for line in lines])
            self.cold_rows = [line[0] for line in lines]
        parts = [bytes(line[2]) for line in lines]
        song = b'\0'.join(parts)
        for (number, _, seq, _), part in zip(lines, parts):
            if len(seq) < 5:
                continue
            # Count internal occurrences too. A word at the end of the
            # current line cannot independently identify the next line.
            if song.find(part[:5]) == song.rfind(part[:5]):
                self.unique_prefixes.add(number)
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
        # Only a known neighboring phrase can disambiguate a refrain.
        # Adjacent identical lines still require a separate audible attack.
        apostrophe = TOKENS.index("'")
        reduced = [(n, [v for v, prior in zip(seq, [0] + seq) if v != prior and v != apostrophe])
                   for n, _, seq, _ in lines]
        for pos, (n, seq) in enumerate(reduced):
            if not pos or len(seq) < 7 or seq == reduced[pos-1][1]:
                continue
            rivals = [s for _, s in reduced[max(0, pos-2):pos+3] if s != seq]
            self.contexts[n] = encode([seq, *rivals])
        if self.rows:
            self.distinct = {n for n, _ in self.rows}
            self.tokens = encode([seq for _, seq in self.rows])
            # An abrupt transition can have only a few letters on its right.
            # Pair each distinctive opening with the *adjacent* ending only.
            by_number = {n: seq for n, _, seq, _ in lines}
            self.tails = encode([by_number.get(n-1, [])[-10:][::-1] for n, _ in self.rows])[:, :10]

    def reset(self):
        self.cold_vote = None
        self.previous = {}
        self.pending = {}
        self.pickup = None
        self.adjacent = None
        self.active = None
        self.interval = None
        self.transition_votes = {}
        self.paired = {}

    def cold_prefix(self, heard, onset, end):
        """Vote for a distinctive row after joining mid-song, never a time.

        Compare the whole heard prefix with all row openings in parallel.
        Missing sounds cost less than a substitution, and vowels or related
        consonants receive partial credit. A shared word in the middle of
        another row cannot by itself win this prefix competition.
        """
        prior, self.cold_vote = self.cold_vote, None
        tokens = self.cold_tokens
        if tokens is None or not 5 <= len(heard) <= WIDTH or len(set(heard)) < 4:
            return None
        gaps = np.arange(WIDTH + 1, dtype=np.float32) * .8
        cost = np.broadcast_to(gaps, (len(tokens), WIDTH + 1)).copy()
        for i, letter in enumerate(heard):
            best = np.minimum(cost[:, 1:] + .8, cost[:, :-1] + 1 - _PHONETIC[letter, tokens])
            cost[:, 0] = .8 * (i + 1)
            # Prefix minima allow any number of deleted letters in one step.
            cost[:, 1:] = np.minimum.accumulate(best - gaps[1:], axis=1) + gaps[1:]
        errors = np.where(tokens, cost[:, 1:], np.inf)
        scores = errors.min(axis=1)
        first, second = scores.argsort()[:2]
        row = self.cold_rows[first]
        width = int(errors[first].argmin()) + 1
        margin = float(scores[second] - scores[first])
        quality = 1 - float(scores[first]) / len(heard)
        if row not in self.unique_prefixes or width < 5 or margin < .49 or quality < .59:
            return None
        self.cold_vote = row, onset, end, width, margin, quality
        if (len(heard) < 7 or width < 6 or tokens[first, 0] != heard[0] or
                width * 3 < 2 * np.count_nonzero(tokens[first])):
            return None
        if width >= 11 and quality >= .77 and margin >= 1.8:
            return row
        if prior is not None:
            n, start, stamp, count, lead, score = prior
            if (n == row and 0 < end - stamp <= .5 and abs(start - onset) <= .08 and
                    width >= count and lead + margin >= 1.65 and
                    quality + score >= 1.3 and max(quality, score) >= .68):
                return row
        return None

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
            # A short row can finish before a second window arrives.
            # Allow one missing sound only with an isolated attack, near
            # complete coverage and clear separation from every rival.
            # This places the cursor, never a measured onset.
            if (previous is None and n in self.unique_prefixes and score >= -1 and
                    count >= max(8, len(self.rows[i][1])-1) and .2 <= age <= 1 and
                    min(x[i, 1], x[i, 2]) >= 2 and x[i, 5] >= .4 and
                    x[i, 11] >= age - .22 and x[i, 13] >= 4 and x[i, 16] < .5):
                cursor = True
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
                # A distinct first word can be clear without an amplitude
                # spike or a surviving tail from the previous line. Require
                # all five opening letters in order, no close rival, and
                # a real boundary before it. This never certifies a time.
                if (n in self.unique_prefixes and x[i, 8] == 5 and
                        x[i, 0] >= 3.3 and x[i, 1] >= 1.2 and x[i, 2] >= 1 and
                        x[i, 5] >= .35 and x[i, 13] >= 2 and x[i, 9] <= .16 and
                        x[i, 11] >= age - .25 and x[i, 12] < 1.5 and
                        (x[i, 15] >= .45 or x[i, 16] < .5)):
                    cursor = True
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

    def continuation(self, previous, scores, origin, end, step):
        """Recover a masked continuation using only already observed frames.

        Overlapping windows can keep reporting an old line well into a new
        one. Start looking from the first report of the outgoing line. Never
        feed these softer readings back into the clock or seek map.
        """
        if previous is None:
            return None
        row, latest = previous
        if self.active is None or self.active[0] != row:
            self.interval = (latest - self.active[1]
                             if self.active and row == self.active[0] + 1 else None)
            self.active = previous
            self.transition_votes.clear()
        # A missed line before a break must not block the rest of the
        # song. After the local context expires, allow up to two skipped
        # phrases. Only a unique, independently corroborated opening may
        # re-establish position. Votes never cross candidate boundaries.
        stale = end - latest > 3.84
        for n in range(row + 1, row + (4 if stale else 2)):
            if stale and n not in self.distinct:
                # The first packet can locate a refrain just before context
                # expires. Let its second packet verify that same entrance.
                # A new copy still cannot start after the cutoff.
                vote = self.transition_votes.get(n)
                if not (n == row + 1 and n in self.copies and vote
                        and vote[1] <= latest + 3.84 and 0 < end - vote[1] <= .52):
                    continue
            if self._transition(n, row, latest, scores, origin, end, step) is not None:
                return n
        return None

    def corroborate(self, previous, scores, end, step):
        """Compare the spelling and sound paths on consecutive packets.

        When the singer is masked, two passes can locate exactly the same
        opening yet disagree on which letters survived. Score both paths
        on a short tail so an old word cannot win the entire window. Only
        accept an extending path, never two sightings of the same fragment.
        This evidence is for locating text only, never for setting a clock.
        """
        prior, self.paired = self.paired, {}
        row, last = previous
        tail = scores[-round(.84 / step):]
        for n in (row + 1, row + 2):
            tokens = self.contexts.get(n)
            if tokens is None or n not in self.unique_prefixes:
                continue
            # If one whole phrase was lost, require a much stronger new
            # opening and never step past a recently observed line.
            skipped = n == row + 2
            if skipped and (end - last < 1.2 or n not in self.distinct):
                continue
            exact, frames, _, _ = _openings(tail, tokens, step)
            e = exact[0]
            age = (len(tail) - frames[0]) * step
            peak = end - age
            if (not .08 <= age <= .8 or peak < last - .15 or
                    e[0] < 1.35 or e[1] < .3 or e[2] <= .1 or
                    e[5] < .05 or e[8] < 3 or e[9] > .2):
                continue
            sounds, starts, _, _ = _openings(tail, tokens, step, phonetic=True)
            p = sounds[0]
            onset = end - (len(tail) - starts[0]) * step
            if (abs(peak - onset) > .06 or p[0] < 2.2 or
                    p[1] < .15 or p[8] < 3 or p[13] < 2):
                continue
            self.paired[n] = (peak, onset, end, e, p)
            if n not in prior:
                continue
            first, other, stamp, spelling, phonetic = prior[n]
            points = (first, other, peak, onset)
            if (not .08 <= end - stamp <= .4 or max(points) - min(points) > .06
                    or p[11] < age - .32 or p[11] < phonetic[11] + .05):
                continue
            # A strong new word must beat its neighbours in both searches
            # and add sounds to the previous packet's partial opening.
            if (p[8] == 5 and p[3] > phonetic[3] and p[0] >= 3.5 and
                    p[2] >= 2 and e[2] >= 1.5 and phonetic[2] >= .5):
                return n
            # With established adjacency the two spellings may disagree.
            # Both windows need a sustained path through the same word.
            if (not skipped and min(e[8], spelling[8], p[8], phonetic[8]) >= 4
                    and min(p[3], phonetic[3]) >= 6
                    and min(p[3] + e[3], phonetic[3] + spelling[3]) >= 11
                    and max(p[2] + e[2], phonetic[2] + spelling[2]) >= .5):
                return n
        return None

    def _transition(self, n, row, latest, scores, origin, end, step):
        tokens = self.contexts.get(n)
        if tokens is None or end - self.active[1] < .8:
            return None
        first = max(0, round((max(self.active[1] + .24, end - 1.16) - origin) / step))
        if len(scores) - first < round(.32 / step):
            return None
        copy = n in self.copies
        # Slow phrases can each be longer than the acoustic window.
        # Allow phonetic agreement around the expected next entrance,
        # only for distinct lyrics. The interval cannot trigger a match.
        regular = (n == row + 1 and n in self.distinct and row in self.distinct and
                   self.interval is not None and 3.2 <= self.interval <= 6 and
                   abs(end - self.active[1] - self.interval) <= .85)
        stale = not copy and (row in self.copies or (end - latest > 3.2 and not regular))
        soft = not stale and (not copy or row in self.copies)
        x, starts, counts, _ = _openings(scores[first:], tokens, step, phonetic=soft)
        peak = origin + (first + starts[0]) * step
        strength, margin, rival = x[0, :3]
        age = end - peak
        if copy and end - latest > 3.84:
            vote = self.transition_votes.get(n)
            if not vote or abs(peak - vote[0]) > .08:
                return None
        if not (.12 <= age <= 1.18 and age - x[0, 11] <= (.68 if stale else .55) and
                counts[0] >= 3 and x[0, 8] >= 3 and strength >= 1.1):
            return None
        # Don't join a faint first consonant in the outgoing phrase
        # to unrelated sounds after a gap to manufacture a refrain.
        if copy and not soft and x[0, 9] > .15 and x[0, 5] < .5:
            return None
        # A stronger, older syllable can win the full-window comparison.
        # Accept a fresh, isolated opening in the local window only beside
        # a known row. The next line must explain all five initial sounds
        # decisively better than its neighbours and other possible starts.
        if (not stale and not copy and n in self.unique_prefixes and
                age <= .65 and age - x[0, 11] <= .15 and x[0, 8] == 5 and
                strength >= 3 and margin >= 1.4 and rival >= 1.4 and
                x[0, 5] >= .4 and x[0, 9] <= .15 and x[0, 12] <= 1.25 and
                x[0, 16] < .5):
            return n
        vote = self.transition_votes.get(n)
        self.transition_votes[n] = (peak, end, strength, counts[0], rival, soft)
        # An exact, isolated opening of five sounds can identify the first
        # copy in one window. Weaker readings need two agreeing windows.
        if (copy and not soft and strength >= 2.3 and margin >= 1.4 and rival >= 1.2
                and x[0, 8] >= 5 and x[0, 5] >= .35 and age < .65):
            return n
        if not vote:
            return None
        prior, stamp, support, count, lead, was_soft = vote
        # Similar-sounding rivals can win the phonetic competition in
        # both windows, even when the exact spelling is unambiguous.
        # Recheck only the expected phrase and require the exact path
        # to concur with both phonetic onsets.
        if (soft and was_soft and n in self.unique_prefixes and
                min(count, counts[0]) >= 7 and min(support, strength) >= 3 and
                min(lead, rival) < .4 and abs(prior - peak) <= .08 and
                0 < end - stamp <= .52):
            exact, positions, lengths, _ = _openings(scores[first:], tokens, step)
            a = exact[0]
            if (abs(positions[0] - starts[0]) * step <= .05 and
                    lengths[0] >= 7 and a[0] >= 4 and min(a[1], a[2]) >= 1.5 and
                    a[5] >= .5 and a[13] >= 3 and a[12] < 2):
                return n
        # Two votes for the same instant are not corroboration when
        # a different phrase was a substantially better first match.
        if not copy and lead < -.4 and rival < 1:
            return None
        # Two strong sightings can disagree on which repeated syllable
        # was the first. Resolve the row only, never report either time.
        close = .16 if soft else .08
        # A masked consonant can move the second exact path onto the
        # following syllable. Accept that drift only when both exact
        # sequences are long, distinctive and strongly preferred.
        if (stale and min(count, counts[0]) >= 7 and min(support, strength) >= 3.5
                and min(lead, rival) >= 1 and x[0, 13] >= 3):
            close = .16
        if (copy and soft and min(lead, rival) >= .4 and min(strength, support) >= 3 and
                min(count, counts[0]) >= 6 and x[0, 13] >= 4):
            close = .32
        if (was_soft != soft or abs(prior - peak) > close
                or not 0 < end - stamp <= .52):
            return None
        if stale:
            # A few scattered consonants inside another word can win
            # the local competition. With no quiet boundary, require
            # evidence for the rest of the opening syllable as well.
            if x[0, 16] > 1 and x[0, 6] < .5:
                return None
            if (strength >= 3 and support >= 1.8 and counts[0] >= 6 and
                    margin >= .6 and rival >= .1 and x[0, 5] >= .5 and x[0, 13] >= 2):
                return n
            # Both windows independently heard the same opening, but
            # its exact spelling can stop at a substituted vowel. Only
            # extend a distinctive exact seed at that same acoustic
            # instant. Never start a search from phonetic similarity.
            if (n in self.unique_prefixes and min(support, strength) >= 2.2 and
                    min(lead, rival) >= .65 and x[0, 5] >= .5 and age < .9):
                extended, positions, lengths, _ = _openings(
                    scores[first:], tokens, step, phonetic=True)
                a = extended[0]
                if (abs(positions[0] - starts[0]) * step <= .05 and
                        lengths[0] >= 8 and a[0] >= 4 and a[2] >= .5 and
                        a[13] >= 4 and a[12] < 2 and age - a[11] <= .25):
                    return n
        elif soft:
            if (regular and min(counts[0], count) >= 5 and min(lead, rival) > .25
                    and support >= 1.8 and strength >= 2.3 and margin >= .5
                    and x[0, 8] >= 5 and x[0, 11] >= .3):
                return n
            # Re-scoring a cropped window can weaken an already clear
            # entrance. Let the earlier, stronger vote lead if the second
            # pass adds letters at the same entrance and beats its rivals.
            growing = (not copy and support >= 3 and strength >= 2.2 and
                       counts[0] > count >= 5 and min(lead, rival, margin) >= .8 and
                       abs(prior - peak) <= .1 and age - x[0, 11] <= .2)
            # A path stitched across several skipped consonants without
            # an opening sound usually belongs to the outgoing phrase.
            if not copy and x[0, 5] < .01 and x[0, 12] > 3:
                return None
            if ((growing or (strength >= 3 and support >= 2.4)) and
                    min(counts[0], count) >= 5 and margin >= .25 and rival >= .4 and x[0, 13] >= 2):
                return n
            if (copy and min(count, counts[0]) >= 7 and strength >= 3.1 and
                    margin >= .9 and rival >= -1 and x[0, 13] >= 3):
                return n
        elif (rival > .25 and lead >= .1 and margin >= .3 and
              x[0, 5] >= .25 and age <= .85):
            return n
        return None

    def refrain(self, previous, scores, origin, end, step, edges):
        """Resolve an exact repeat by its place after a known phrase.

        The global matcher deliberately excludes indistinguishable rows.
        Use only the expected next copy and return a display hint, never
        a timestamp. Skip a second identical line until a new attack.
        """
        if previous is None or end-previous[1] > 3.84:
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
        # Percussive attacks can coincide with a stray consonant in
        # the outgoing line. A short refrain needs a real first sound
        # or an isolated entrance before an edge can corroborate it.
        if (clear and counts[0] >= 5 and strength >= 3 and x[0, 13] >= 2
                and (x[0, 5] >= .3 or x[0, 16] < 1)):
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
        elif not hit and not measurements:
            if self.adjacent is None:
                # With no previous line, zero is only a search floor. A
                # unique cursor vote can locate any row after a cold join.
                # Competing partial readings must wait for more evidence.
                hints = [n for n, r in ranked.items() if n >= floor and r.cursor]
                if len(hints) == 1 and ranked[hints[0]].score >= -1:
                    hit = {"line": hints[0]}
            elif floor in ranked and ranked[floor].cursor:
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


# Single hidden layer trained on speech mixtures, singing and rap.
# The normalization is folded into the input matrix and bias. These votes
# move the display cursor only. Seek targets require independent onsets.
_PICKUP_INPUT = np.array([
    [
        0.144134, -0.177599, 0.219476, -0.349054, -0.127301, 0.284186,
        0.123142, 0.320089, 0.178475, 0.416341, 0.144016, 0.153932,
    ],
    [
        -0.116886, 0.107255, -0.388138, -0.048683, 0.043311, 0.006057,
        0.175342, -0.07276, -0.036136, 0.005079, -0.039952, 0.161054,
    ],
    [
        0.080765, -0.210277, 0.203694, 0.274717, 0.013791, 0.27439,
        -0.128186, -0.026902, -0.232059, 0.015559, 0.013964, -0.11561,
    ],
    [
        -1.153083, 0.748909, -0.802033, -0.413122, -0.444542, 0.175145,
        -1.034996, -0.687486, -0.934604, -0.031443, 0.001124, 0.060729,
    ],
    [
        0.174043, -0.731922, -0.084826, 0.541622, 0.474751, 0.133876,
        -0.093551, 0.072282, 0.104877, -0.27087, -0.006927, -0.179398,
    ],
    [
        0.230937, -1.306109, -0.086315, 0.342573, -0.174176, 0.437833,
        -0.728678, 1.011062, -0.371137, -0.045227, 0.070637, -0.695742,
    ],
    [
        -4.101147, -3.092155, 2.646444, 0.94051, 1.194137, -0.800109,
        -0.970831, 0.45786, 3.891488, 0.402321, -0.690623, 0.515196,
    ],
    [
        -1.631265, 1.597706, -0.54794, -1.877002, -0.731201, -0.65205,
        -0.059329, -0.509002, -2.586894, -0.834282, 0.871968, -1.179909,
    ],
    [
        0.217478, -2.775201, -1.215047, 0.522569, -0.367255, 0.409773,
        0.548726, -0.029751, -1.11571, 0.488744, -0.016745, 0.338234,
    ],
    [
        -0.02929, 0.361017, 0.185464, 0.027349, 0.257547, 0.031638,
        0.00118, 0.03382, 0.14398, 0.050235, 0.07899, 0.131731,
    ],
    [
        -0.043211, 0.037851, -0.000261, -0.123526, 0.237687, -0.109462,
        -0.050068, 0.090847, -0.102554, 0.010696, 0.254516, -0.079587,
    ],
    [
        0.287673, 0.54824, -0.077494, 0.459364, -0.970586, 0.499218,
        1.102549, -0.138494, 0.164103, 0.066281, 0.015734, 0.522828,
    ],
    [
        -0.329521, 0.523971, -0.467915, -0.417258, -0.084076, -0.129985,
        0.327285, -0.115961, -0.221136, -0.442353, 0.039828, 0.135916,
    ],
    [
        -2.571609, 4.28751, -0.361935, 1.989708, -0.559411, 2.30157,
        -0.025395, -0.651144, -5.743254, 1.678708, -2.833042, 0.601317,
    ],
    [
        3.154827, 1.584387, 2.445387, 1.811607, -1.196937, -0.283572,
        0.009628, -2.324543, -2.009129, 0.667579, -1.514671, 0.021577,
    ],
    [
        -9.173901, 5.432492, -0.655606, 3.238899, 1.493044, 0.009643,
        -4.453881, -9.658545, -13.182693, 15.472294, 1.55202, 1.410872,
    ],
    [
        4.43368, -5.0818, -5.131156, -2.060682, -0.246625, 2.276202,
        4.17703, 10.806501, 19.24646, 2.56236, -8.477212, 0.943077,
    ],
    [
        -0.025135, 0.110605, 0.017927, 0.138135, 0.002988, 0.167944,
        -0.194562, -0.437458, -0.048481, 0.122187, 0.053493, 0.032812,
    ],
])
_PICKUP_OFFSET = np.array([
        2.859693, -0.754994, 1.411077, 1.571318, 0.464264, -4.180452,
        -2.005139, -0.41793, 0.005078, -4.22861, 1.605852, -3.091052,
    ])
_PICKUP_OUTPUT = np.array([
        1.247423, -1.076271, 1.060509, -1.64294, -1.006771, 0.986427,
        0.841429, -0.908922, 1.167767, 1.380816, -0.797498, 0.997644,
    ])
_PICKUP_BIAS = -0.909975


def pickup_odds(scores, step, tokens):
    """Rank ten-letter prefixes using at most 880 ms of the most recent audio."""
    scores = scores[-round(.88 / step):]
    prob = np.exp(scores - scores.max(axis=1, keepdims=True))
    prob /= prob.sum(axis=1, keepdims=True)
    sound = prob[:, 5:].sum(axis=1)
    exact = prob.T[tokens]
    soft = (prob @ _PHONETIC).T[tokens]
    # Walk backwards through each prefix. Repeated letters require an
    # intervening frame. Keep paths that skip a masked consonant, but
    # penalize them and score the literal acoustic support separately.
    t = np.arange(len(scores))
    cost = np.cumsum(1.7 * step + .46 * sound)
    states = np.zeros((len(tokens), len(t) + 2), dtype=np.float32)
    best = []
    for j in reversed(range(tokens.shape[1])):
        follow = states[:, 1:-1]
        if j + 1 < tokens.shape[1]:
            repeated = tokens[:, j] == tokens[:, j+1]
            follow = np.where(repeated[:, None], states[:, 2:], follow)
        take = 1.8 + .57 * np.log(np.maximum(soft[:, j], 1e-6)) + follow
        best.append(take)
        suffix = np.maximum.accumulate((take - cost)[:, ::-1], axis=1)[:, ::-1]
        states[:, :-2] = np.maximum(0, np.maximum(states[:, :-2] - .9, suffix + cost))

    paths = np.stack(best[::-1], axis=1)
    start = paths[:, :3] - np.array([0., .95, 1.9])[None, :, None]
    i = np.arange(len(tokens))
    first, frame = np.divmod(start.reshape(len(tokens), -1).argmax(axis=1), len(t))
    peak = start[i, first, frame]
    outside = np.abs(t - frame[:, None]) * step > .12
    alternate = np.where(outside, start.max(axis=1), -9).max(axis=1)
    later = paths[:, 3:].max(axis=(1, 2))
    word = (t <= frame[:, None]) & (t >= frame[:, None] - .14 / step)
    pre = (t < frame[:, None]) & (t >= frame[:, None] - .16 / step)
    after = t >= frame[:, None]
    voice = (after * sound).sum(axis=1)
    mass = exact[:, :4].max(axis=2)
    support = np.where(after[:, None, :], exact[:, :4], 0).max(axis=2)
    age = (len(t) - frame) * step
    features = np.column_stack((
        peak, peak - alternate, peak - later, peak - paths[:, 0].max(axis=1),
        np.minimum(peak, 5), first, exact[i, first, frame], soft[i, first, frame],
        (word * prob[:, 4]).max(axis=1), (pre * sound).sum(axis=1), voice,
        support.sum(axis=1), mass.sum(axis=1), age,
        peak / (voice + 1), frame == 0, np.minimum(age, .32),
        np.full(len(i), sound[-max(1, round(.16 / step)):].sum()),
    ))
    hidden = np.tanh(features @ _PICKUP_INPUT + _PICKUP_OFFSET)
    return hidden @ _PICKUP_OUTPUT + _PICKUP_BIAS, age
