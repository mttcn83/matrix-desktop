"""Monotonic English character timing from 16 kHz Wav2Vec2 CTC emissions."""

import math
import string

import numpy as np
from numpy.fft import irfft, rfft

from ._ctc import advance as _native_advance

# The ordered vocabulary of the pinned English CTC graph. Runtime validation
# in the test suite compares it against the upstream vocabulary when installed.
TOKENS = ("<pad>", "<s>", "</s>", "<unk>", "|", *"ETAONIHSRDLUMWCFGYPBVK'XJQZ")
_ID = {s: i for i, s in enumerate(TOKENS)}
_SEP = _ID["|"]
_RATE = 16000
_HOP = 320
_CENTER = 200
_TRACE_BYTES = 128 * 1024


class NoPathError(ValueError):
    """The current frame grid cannot contain this sequence."""


def _characters(text):
    """Yield (input index, token ID), collapsing leading and repeated spaces."""
    seen = False
    space = None
    for i, ch in enumerate(text):
        if ch.isspace() or ch == "|":
            if seen and space is None:
                space = i
            continue
        if ch == "'":
            if not (
                0 < i < len(text) - 1
                and text[i - 1] in string.ascii_letters
                and text[i + 1] in string.ascii_letters
            ):
                continue
        elif ch not in string.ascii_letters:
            continue
        if space is not None:
            yield space, _SEP
            space = None
        yield i, _ID[ch.upper()]
        seen = True


def encode(text: str) -> list[int]:
    """Encode ASCII English words for CTC, preserving repeated letters."""
    return [token for _, token in _characters(text)]


def _advance(rows, states, skip, prior, trace=None):
    # Two left padding cells replace bounds checks on predecessors.
    score = np.full(len(states) + 2, -np.inf)
    score[2:] = prior
    if _native_advance(rows, states, skip, score, trace):
        return score[2:]
    best = np.empty_like(prior)
    jumped = np.empty_like(prior)
    for t, row in enumerate(rows):
        stay, step = score[2:], score[1:-1]
        np.maximum(stay, step, out=best)
        np.add(score[:-2], skip, out=jumped)
        if trace is not None:
            trace[t] = step > stay
            trace[t, jumped > best] = 2
        np.maximum(best, jumped, out=best)
        np.add(best, row[states], out=stay)
    return score[2:]


def _line_boundaries(x, states, line_breaks):
    """Allow a lyric line boundary to absorb a digital pause.

    Silence already permits a separator or blank. A separate separator column
    gives a mild preference to line breaks over arbitrary spaces in that case.
    Bound the reward per pause so an extended break cannot dominate the song.
    """
    silent = np.isneginf(x[:, 5:]).all(axis=1)
    changes = np.flatnonzero(np.diff(np.r_[False, silent, False])).reshape(-1, 2)
    pauses = [(a, b) for a, b in changes if b - a >= 5 and a > 0 and b < len(x)]
    if not pauses:
        return x
    augmented = np.column_stack((x, x[:, _SEP]))
    for a, b in pauses:
        augmented[a:b, -1] += 10.0 / (b - a)
    states[2 * np.asarray(line_breaks) + 1] = x.shape[1]
    return augmented


def viterbi(logits: np.ndarray, labels, *, line_breaks=()) -> np.ndarray:
    """Best CTC state path. Odd states emit labels and even states emit blank."""
    x = np.asarray(logits)
    if (
        x.ndim != 2
        or x.shape[1] != len(TOKENS)
        or not len(x)
        or x.dtype.kind not in "fiu"
    ):
        raise ValueError("Expected nonempty [frames, 32] CTC scores")
    if np.isnan(x).any() or np.isposinf(x).any():
        raise ValueError("Invalid CTC scores")
    if not len(labels):
        raise ValueError("Expected at least one label")
    y = np.asarray(labels)
    if (
        y.ndim != 1
        or y.dtype.kind not in "iu"
        or y.min() < _SEP
        or y.max() >= len(TOKENS)
    ):
        raise ValueError("Invalid English CTC label")
    frames = len(x)
    if len(y) + np.count_nonzero(y[1:] == y[:-1]) > frames:
        raise NoPathError(
            "Too few acoustic frames for these lyrics and repeated letters"
        )
    states = np.zeros(2 * len(y) + 1, dtype=np.intp)
    states[1::2] = y
    if line_breaks:
        x = _line_boundaries(x, states, line_breaks)
    # Adjacent emissions can skip the intervening blank only for unequal labels.
    skip = np.full(len(states), -np.inf)
    skip[3::2] = np.where(y[1:] != y[:-1], 0.0, -np.inf)
    score = np.full(len(states), -np.inf)
    score[0] = 0.0

    # Short clips need one byte per cell. Long recordings checkpoint the scores
    # instead. Backtrace rebuilds only the reachable predecessor cone per block,
    # avoiding a song-length frame x lyric table or a diagonal timing prior.
    small = frames * len(states) <= _TRACE_BYTES
    interval = frames if small else min(1024, math.ceil(math.sqrt(8 * frames)))
    saved = []
    trace = np.empty((frames, len(states)), dtype=np.uint8) if small else None
    for start in range(0, frames, interval):
        saved.append(score)
        score = _advance(x[start : start + interval], states, skip, score, trace)
    pos = len(states) - 2 + int(score[-1] > score[-2])
    if not np.isfinite(score[pos]):
        raise NoPathError("No finite CTC path for these lyrics")
    path = np.empty(frames, dtype=np.int32)
    for block in reversed(range(len(saved))):
        start = interval * block
        end = min(start + interval, frames)
        left = 0
        if not small:
            left = max(0, pos - 2 * (end - start))
            window = slice(left, pos + 1)
            trace = None  # Release the old block before allocating the next.
            trace = np.empty((end - start, pos + 1 - left), dtype=np.uint8)
            _advance(
                x[start:end], states[window], skip[window], saved[block][window], trace
            )
        for t in range(end - 1, start - 1, -1):
            path[t] = pos
            pos -= int(trace[t - start, pos - left])
    return path


def _support(pcm, frames, hop):
    """Find active audio and periodic sound capable of supporting a held vowel."""
    # Keep a 20 ms pitch window on either grid. Shortening this window
    # along with the stride would discard low pitches in fast passages.
    boundary = _CENTER - _HOP // 2
    windows = np.lib.stride_tricks.sliding_window_view(pcm[boundary:], _HOP)[::hop][
        :frames
    ]
    power = np.einsum("ij,ij->i", windows, windows, dtype=np.float64) / _HOP
    floor, high = np.quantile(power, (0.1, 0.95))
    threshold = max(1e-10, high * 1e-4, min(high * 0.10, floor * 2))
    active = power > threshold
    voiced = np.zeros(frames, dtype=bool)
    # The autocorrelation peak at 80–800 Hz rejects steady broadband noise.
    # Keep FFT scratch bounded independently of the recording duration.
    indices = np.flatnonzero(active)
    for begin in range(0, len(indices), 256):
        batch = indices[begin : begin + 256]
        chunk = windows[batch].astype(np.float32)
        chunk -= chunk.mean(axis=1, keepdims=True)
        spectrum = rfft(chunk, n=2 * _HOP)
        ac = irfft(np.abs(spectrum) ** 2)
        voiced[batch] = ac[:, 20:201].max(axis=1) > 0.35 * ac[:, 0]
    voiced[1:-1] |= voiced[:-2] & voiced[2:]
    return active, voiced & active


def align(
    logits: np.ndarray,
    text: str,
    pcm: np.ndarray,
    *,
    offset_s: float = 0.0,
    hop: int = _HOP,
) -> list[dict]:
    """Assign an interval to each supported input character in text order.

    Times are seconds from the start of the recording plus offset_s. The peak
    marks the strongest frame assigned to the letter. Its local softmax score
    is descriptive, not a calibrated confidence in letter onset or duration.
    """
    audio = np.asarray(pcm)
    scores = np.asarray(logits)
    if (
        audio.ndim != 1
        or audio.dtype.kind != "f"
        or not len(audio)
        or not np.isfinite(audio).all()
    ):
        raise ValueError("Expected nonempty, finite mono floating-point PCM")
    if not math.isfinite(offset_s) or offset_s < 0:
        raise ValueError("Invalid time offset")
    if (
        hop not in (160, 320)
        or scores.ndim != 2
        or not len(scores)
        or (len(scores) - 1) * hop + _CENTER + _HOP // 2 > len(audio)
    ):
        raise ValueError("CTC frames do not fit the supplied audio")
    chars = list(_characters(text))
    if not chars:
        return []
    labels = [label for _, label in chars]
    line_breaks = [
        i
        for i, label in enumerate(labels)
        if label == _SEP
        and any(c in "\r\n" for c in text[chars[i - 1][0] + 1 : chars[i + 1][0]])
    ]
    path = viterbi(scores, labels, line_breaks=line_breaks)
    emit = np.arange(1, 2 * len(labels), 2)
    starts = np.searchsorted(path, emit)
    ends = np.searchsorted(path, emit, side="right")
    # Compute posterior peaks across label runs, independently of the duration
    # expansion below. In particular, a long blank gap is never high confidence.
    active, voiced = _support(audio, len(scores), hop)
    edge = _CENTER - hop // 2
    last = 0
    result = []
    for j, (index, label) in enumerate(chars):
        start, end = int(starts[j]), int(ends[j])
        if label == _SEP:
            last = end
            continue
        part = scores[start:end].astype(np.float64)
        part -= part.max(axis=1, keepdims=True)
        np.exp(part, out=part)
        probability = part[:, label] / part.sum(axis=1)
        p = int(probability.argmax())
        peak = start + p
        # CTC generally emits brief spikes with blanks between them. Grow only
        # through active adjacent frames. Never cross a word boundary, a silent
        # frame, or another letter's emission. Reserve long holds for vowels.
        before = max(last, start - 3 * _HOP // hop)
        while start > before and active[start - 1]:
            start -= 1
        limit = int(starts[j + 1]) if j + 1 < len(chars) else len(path)
        vowel = TOKENS[label] in "AEIOUY"
        short = end + 4 * _HOP // hop
        while end < limit and active[end] and (end < short or (vowel and voiced[end])):
            end += 1
        last = end
        result.append(
            dict(
                index=index,
                char=text[index],
                start=offset_s + (hop * start + edge) / _RATE,
                end=offset_s + min(len(audio), hop * end + edge) / _RATE,
                peak=offset_s + (hop * peak + _CENTER) / _RATE,
                confidence=float(probability[p]),
            )
        )
    return result
