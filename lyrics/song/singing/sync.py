"""Matrix adaptation of Pico Scribe Song for supplied English text."""

import re
import unicodedata
from pathlib import Path

import numpy as np

from .align import NoPathError, align, encode
from .audio import emissions, read_audio
from .features import ASSETS, HOP, PACKED, SR, session, sha

# Section headings and existing time cues have no voice of their own.
_TAG = re.compile(r"\[[^]\r\n]*\]|<\d+:\d+(?:[.:]\d+)?>")
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)*")


def _prepare(text):
    if not isinstance(text, str):
        raise ValueError("Provide plain text lyrics")
    cleaned = _TAG.sub(lambda m: " " * len(m[0]), text)

    def latin(c):
        if c in "'‘’":
            return "'"
        x = unicodedata.normalize("NFD", c)[0]
        return x if x.isascii() and (x.isalpha() or x.isspace()) else " "

    return "".join(map(latin, cleaned))


def _weak_edge(chars):
    """Detect a few unsupported characters separated from the rest of a line."""
    count = 0
    for i in range(1, min(9, len(chars))):
        before, after = chars[i - 1], chars[i]
        if before["confidence"] >= 0.35:
            break
        gap = max(after["start"] - before["end"], before["start"] - after["end"])
        if gap >= 0.6:
            count = i
    return count


def _protect_edges(scores, pcm, cleaned, segment, hop):
    """Retry weak fragments in breaks without shifting strong peaks by more than two 20 ms frames."""
    left = _weak_edge(segment)
    right = _weak_edge(segment[::-1])
    middle = segment[left : len(segment) - right]
    if not (left or right) or not any(c["confidence"] >= 0.5 for c in middle):
        return set()
    suspect = {c["index"] for c in segment[:left] + segment[len(segment) - right :]}
    # Estimate local cadence from the line, giving each weak character at
    # least 50 ms. Keep all the original support for sustained vowels.
    pace = np.median(np.diff([c["peak"] for c in middle])) if len(middle) > 1 else 0.1

    def margin(n):
        return min(0.75, max(0.2, n * float(np.clip(2 * pace, 0.05, 0.18))))

    start = max(segment[0]["start"], middle[0]["start"] - margin(left))
    end = min(segment[-1]["end"], middle[-1]["end"] + margin(right))
    edge = 200 - hop // 2
    a = round((start * SR - edge) / hop)
    b = min(len(scores), round((end * SR - edge) / hop))
    if b - a < len(segment):
        return suspect
    first = segment[0]["index"]
    line = cleaned[first : segment[-1]["index"] + 1]
    try:
        match = align(
            scores[a:b],
            line,
            pcm[a * hop : (b - 1) * hop + 400],
            offset_s=a * hop / SR,
            hop=hop,
        )
    except NoPathError:
        return suspect
    if len(match) == len(segment) and all(
        abs(c["peak"] - m["peak"]) <= 0.040001
        for c, m in zip(segment, match, strict=True)
        if c["confidence"] >= 0.5
    ):
        for char, new in zip(segment, match, strict=True):
            for k in ("start", "end", "peak", "confidence"):
                char[k] = round(new[k], 6)
    return suspect


def describe(scores, pcm, text, *, source="lyrics", hop=HOP):
    cleaned = _prepare(text)
    letters = align(scores, cleaned, pcm, hop=hop)
    if not letters:
        raise ValueError("No English letters to synchronize. Write numbers as sung.")
    for item in letters:
        item["char"] = text[item["index"]]
        for k in ("start", "end", "peak", "confidence"):
            item[k] = round(item[k], 6)
    words = []
    lines = []
    p = 0
    for line in re.finditer(r"[^\r\n]+", text):
        first_word = len(words)
        stop = p
        while stop < len(letters) and letters[stop]["index"] < line.end():
            stop += 1
        suspect = _protect_edges(scores, pcm, cleaned, letters[p:stop], hop)
        for word in _WORD.finditer(cleaned, line.start(), line.end()):
            first = p
            while p < len(letters) and letters[p]["index"] < word.end():
                p += 1
            if p == first:
                continue
            segment = letters[first:p]
            uncertain_end = any(c["index"] in suspect for c in segment)
            confidence = float(np.mean([c["confidence"] for c in segment]))
            weak = sum(c["confidence"] < 0.1 for c in segment)
            span = segment[-1]["end"] - segment[0]["start"]
            words.append(
                dict(
                    text=text[word.start() : word.end()],
                    index=word.start(),
                    start=segment[0]["start"],
                    end=segment[-1]["end"],
                    letters=[first, p],
                    confidence=round(confidence, 5),
                    review=bool(
                        uncertain_end
                        or confidence < 0.4
                        or weak * 2 >= len(segment)
                        or span > max(4.0, len(segment) * 0.8)
                    ),
                )
            )
        if len(words) == first_word:
            continue
        section = words[first_word:]
        lines.append(
            dict(
                text=line[0],
                index=line.start(),
                start=section[0]["start"],
                end=section[-1]["end"],
                words=[first_word, len(words)],
                review=any(w["review"] for w in section),
            )
        )
    if p != len(letters):
        raise ValueError("Inconsistent character positions")
    warnings = []
    if any(
        ch.isdigit() or (ch.isalpha() and c == " ")
        for ch, c in zip(
            _TAG.sub(lambda m: " " * len(m[0]), text), cleaned, strict=True
        )
    ):
        warnings.append(
            "Some numbers or non-Latin characters are untimed. Spell them out as sung."
        )
    flagged = sum(w["review"] for w in words)
    if flagged:
        warnings.append(
            f"Check {flagged} of {len(words)} words with weak or unusually long matches."
        )
    if flagged * 2 >= len(words):
        warnings.append(
            "Weak overall match. Check the language, song version and repeated sections."
        )
    return dict(
        model="Pico Scribe Song",
        language="en",
        source=source,
        lyrics=text,
        duration=round(len(pcm) / SR, 6),
        unit="seconds",
        frame_step=hop / SR,
        warnings=warnings,
        lines=lines,
        words=words,
        letters=letters,
    )


def _fast_passage(result):
    # An intro or instrumental break can mask a fast verse in track-wide
    # averages. Check local density over 24 consecutive letters instead.
    times = np.array([c["peak"] for c in result["letters"]])
    return len(times) >= 24 and np.any(times[23:] - times[:-23] < 1.0)


def _evidence(result):
    return np.mean([np.log(max(1.0e-6, c["confidence"])) for c in result["letters"]])


def align_lyrics(network, pcm, lyrics):
    """Use one network and keep the recording on its original clock."""
    adjustable = any(v.name == "frame_stride" for v in network.get_inputs())
    return _select_grid(
        pcm, lyrics, adjustable, lambda hop: emissions(network, pcm, hop=hop)
    )


def _select_grid(pcm, lyrics, adjustable, scores):
    length = len(encode(_prepare(lyrics)))

    def run(hop):
        return describe(scores(hop), pcm, lyrics, hop=hop)

    if not adjustable:
        return run(HOP)
    if length * SR >= 18 * len(pcm):
        return run(HOP // 2)
    try:
        result = run(HOP)
    except NoPathError:
        return run(HOP // 2)
    if _fast_passage(result):
        # Use finer resolution only when the lyrics are supported better.
        dense = run(HOP // 2)
        if _evidence(dense) > _evidence(result):
            return dense
    return result


def _check_model(path, previous):
    checksum = path.with_suffix(".sha256")
    if not path.is_file() or not checksum.is_file():
        raise FileNotFoundError("Missing alignment model or checksum. Reinstall lyric timing.")
    actual = sha(path)
    if actual != checksum.read_text(encoding="ascii").strip():
        raise ValueError("Alignment model checksum mismatch")
    if previous is not None and actual != previous:
        raise ValueError("Model changed. Reopen the recording.")
    return actual


def _validate(lyrics):
    if not encode(_prepare(lyrics)):
        raise ValueError("No English letters to synchronize. Write numbers as sung.")


class Recording:
    """Align successive edits to one audio snapshot. Use in a with block."""

    def __init__(self, audio, *, model=None):
        self._path = Path(model).resolve() if model is not None else ASSETS / PACKED
        self._digest = None
        self._adjustable = None
        self._grids = {}
        pcm = read_audio(audio)
        if len(pcm) < 400 or not np.isfinite(pcm).all():
            raise ValueError("Expected at least 25 ms of finite audio")
        peak = max(abs(float(pcm.min())), float(pcm.max()))
        if peak <= 1e-6 or pcm.std() < 1e-7:
            raise ValueError("The recording is silent")
        self._pcm = pcm / peak if peak > 1 else pcm

    def __enter__(self):
        if self._pcm is None:
            raise RuntimeError("Recording is closed")
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._grids.clear()
        self._pcm = None

    def sync(self, lyrics):
        """Keep PCM and at most two frame grids. Release the encoder between edits."""
        pcm = self._pcm
        if pcm is None:
            raise RuntimeError("Recording is closed")
        _validate(lyrics)
        network = None

        def load():
            nonlocal network
            if network is None:
                self._digest = _check_model(self._path, self._digest)
                network = session(str(self._path), digest=self._digest)
                self._adjustable = any(
                    v.name == "frame_stride" for v in network.get_inputs()
                )
            return network

        def scores(hop):
            if hop not in self._grids:
                values = emissions(load(), pcm, hop=hop)
                values.setflags(write=False)
                self._grids[hop] = values
            return self._grids[hop]

        try:
            if self._adjustable is None:
                load()
            result = _select_grid(pcm, lyrics, self._adjustable, scores)
        finally:
            network = None
        result["model_sha256"] = self._digest
        return result


def sync(audio, lyrics, *, model=None):
    """Align one recording and release all acoustic data on return."""
    _validate(lyrics)
    with Recording(audio, model=model) as recording:
        return recording.sync(lyrics)
