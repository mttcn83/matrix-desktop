"""Exercise an isolated active reader and real CPU model with synthesized speech."""
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest


DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
PICO = Path(os.environ.get("MATRIX_PICO_RUNTIME") or DATA / "tubes-matrix/pico")
TEXT = ["The blue folder is on the desk.", "The second light is blinking now.",
        "I can hear the children playing.", "Close the door behind you please."]
SHORT = ["Paper and ink.", "Read the label.", "Go red.", "Stop now.", "Find that shelf.",
         "Just one more.", "Drive past the sign.", "The doors lock.", "This is it.", "Open this box."]


FAST = ["The coffee machine is broken.", "Try a little sugar instead.",
        "She ran upstairs to get some water.", "Close the blue curtain please.",
        "Every dog in the park was barking.", "Catch the bus before the rain.",
        "Read the book from back to front.", "Check for messages in the morning."]


def synthetic():
    import numpy as np
    import soundfile as sf
    import soxr
    raw = subprocess.check_output(["espeak-ng", "--stdout", "-s", "145", " ".join(TEXT)])
    audio, rate = sf.read(io.BytesIO(raw))
    samples = soxr.resample(audio.astype("float32"), rate, 48000)
    return np.pad(samples, (0, -len(samples) % 23040)).reshape(-1, 23040)


def phrase_blocks(phrases, speed):
    import numpy as np
    import soundfile as sf
    import soxr

    # Synthesize separately to keep an independent clock for every phrase.
    parts = []
    for text in phrases:
        raw = subprocess.check_output(["espeak-ng", "--stdout", "-v", "en-us", "-s", str(speed), text])
        audio, rate = sf.read(io.BytesIO(raw))
        parts.append(soxr.resample(audio.astype("float32"), rate, 16000))
    starts = np.cumsum([0] + [len(p) for p in parts[:-1]]) / 16
    samples = np.concatenate(parts)
    blocks = np.pad(samples, (0, -len(samples) % 7680)).reshape(-1, 7680)
    return blocks, starts


def check_shifted_phrases(live, network):
    blocks, starts = phrase_blocks(SHORT, 170)
    follower = live.Follower(network, list(zip(SHORT, starts)))
    # The recording starts eight seconds later than its supplied timestamps.
    found = [hit for i, block in enumerate(blocks)
             if (hit := follower.push(block, 16000, 8 + (i + 1) * .48))]
    hits = [r["line"] for r in found]
    assert len(set(hits)) >= 7 and hits == sorted(hits), found
    measured = {r["line"]: r["start"] for r in found if "start" in r}
    assert len(measured) >= 2, measured
    assert all(abs(start - starts[i] - 8000) < 150 for i, start in measured.items()), measured

    # A backward seek clears the forward-only guard and the old onset votes.
    assert follower.push(blocks[0], 16000, .48) is None
    assert not follower.history and not follower.probes and follower.recent is None
    assert follower.push(blocks[1], 16000, .96) == {"line": 0}


def check_fast_phrases(live, network):
    blocks, starts = phrase_blocks(FAST, 240)
    follower = live.Follower(network, [(line, None) for line in FAST])
    first, recovered = {}, set()
    for i, block in enumerate(blocks):
        end = (i+1) * .48
        hit = follower.push(block, 16000, end)
        if hit and "anchor" in hit:
            previous, onset = hit["anchor"]
            assert previous < hit["line"], hit
            assert abs(onset - starts[previous]) < 150, hit
            assert onset <= end * 1000, hit
            recovered.add(previous)
        if hit and "start" in hit:
            line = hit["line"]
            assert abs(hit["start"] - starts[line]) < 150, hit
            first.setdefault(line, end * 1000 - starts[line])
    # A second 480 ms window can land well into the next phrase. Allow
    # strong openings through early, while requiring independent evidence.
    assert len(first) >= 3, first
    assert len(recovered) >= 2, recovered
    assert sum(lag < 850 for lag in first.values()) >= 2, first
    # A partial word in an unrelated passage must not provide a timing vote.
    unrelated = live.Follower(network, [(line, None) for line in SHORT])
    for i, block in enumerate(blocks):
        hit = unrelated.push(block, 16000, (i + 1) * .48)
        assert not hit or ("start" not in hit and "anchor" not in hit), hit


def check_duplicate_fragment(live, network):
    """A clear repeated passage can show a preview, never force a position."""
    from unittest.mock import patch
    import numpy as np
    first, other = "The blue folder is on the desk.", "Plants are green today."
    f = live.Follower(network, [(row, None) for row in [other, first, other, first]])
    labels = f.lines[1][2][:14]
    frames = np.arange(16, 43, 2)
    raw = np.full((47, 32), -8., dtype=np.float32)
    raw[:, 0] = 0
    raw[frames, labels] = 8
    with patch.object(live, 'emissions', return_value=raw):
        result = f.push(np.full(15360, .01, dtype=np.float32), 16000, 22.96)
        assert result == {'provisional': 1}, result
        assert f.recent is None and not f.history and not f.probes
    tied = live.Follower(network, [(s, None) for s in (first, first, first.replace('desk', 'table'))])
    assert tied.duplicate_fragment(labels, frames, raw, 320) is None
    assert f.duplicate_fragment(labels, frames, np.zeros_like(raw), 320) is None


def check_cold_join(live, network):
    # A live reader can open after the first several words. The part heard
    # is enough to locate the line, but cannot supply its missing onset.
    rows = [
        "The river turns around the corner and winds between the hills along the way",
        "Did you see the little flowers that started growing near the castle last spring",
        "Can you find the missing number in the picture when the second light starts blinking",
    ]
    for n in (1, 2):
        blocks, _ = phrase_blocks([" ".join(rows[n].split()[7:])], 188)
        follower = live.Follower(network, [(line, None) for line in rows])
        for i, block in enumerate(blocks.reshape(-1, 3840)[:6]):
            hit = follower.push(block, 16000, 23 + (i + 1) * .24)
            if hit:
                break
        assert hit == {"line": n}, (n, hit)

    # The same interior in two separate lines cannot identify either row.
    twin = rows[1].replace("Did you see the little flowers", "Listen to the tale of plants")
    tied = live.Follower(network, [(s, None) for s in (rows[1], twin)])
    assert tied.recent_line(tied.lines[0][2][-15:]) is None
    assert tied.interior is None

    # Six clear letters can locate an interior before a full alignment.
    # A rival, low confidence or a long unsupported gap blocks the hint.
    import numpy as np
    from unittest.mock import patch
    rows = ["Modern jazz", "Open curtains", "Look at thunder clouds"]
    follower = live.Follower(network, [(s, None) for s in rows])
    from acoustic import Reading
    follower.pcm = np.ones(16000, dtype=np.float32)
    reading = Reading(22300, 7, -3., False)
    assert follower.conflicting_prefix(np.array([5, 15, 22, 30, 35]), 160, 23., reading)
    assert not follower.conflicting_prefix(np.array([3, 6, 30, 35]), 160, 23., reading)
    assert not follower.conflicting_prefix(np.array([25, 30, 35]), 160, 23., reading)
    follower.reset()
    fragment = follower.opening_tokens[2][6:12]
    frames = np.arange(18, 42, 4)
    scores = np.full((46, 32), -10., dtype=np.float32)
    scores[:, 0] = 0
    scores[frames, fragment] = 10.
    assert follower.cold_fragment(fragment, frames, scores, 160) == 2
    assert follower.cold_fragment(fragment, frames, np.zeros_like(scores), 160) is None
    assert follower.cold_fragment(fragment, np.r_[1, frames[1:]], scores, 160) is None
    tied = live.Follower(network, [(s, None) for s in rows + ["Rolling thunder"]])
    assert tied.cold_fragment(fragment, frames, scores, 160) is None
    # During a long musical gap a mistaken cursor can also move the
    # decoder's search floor. A second adjacent phrase must still work.
    after = live.Follower(network, [(s, None) for s in rows])
    def cursor(row, end):
        after.recent = (row, end)
        return {"line": row}

    block = np.ones(7680, dtype=np.float32)
    with patch.object(live, 'emissions', return_value=scores), \
            patch.object(after.ranker, 'evaluate', return_value={}), \
            patch.object(after, '_cursor', side_effect=lambda *args: cursor(target, args[-1])):
        after.recent = (0, 1.)
        target = 2
        assert after.push(block, 16000, 10.) is None
        assert after.push(block, 16000, 10.48) is None and after.recent == (0, 1.)
        target = 1
        assert after.push(block, 16000, 10.96) == {"line": 1}
        assert after.pending_jump is None
        after.reset()
        after.recent = (0, 1.)
        target = 2
        after.push(block, 16000, 10.)
        assert after.push(block, 16000, 10.48) is None
        assert after.push(block, 16000, 10.96) == {"line": 2}
        assert after.recent == (2, 10.96)
    # A soft continuation across a long instrumental must see a fresh
    # burst. The old three letters are still in the overlapping window.
    after.reset()
    after.recent = (0, 1.)
    stale = np.full((96, 32), -10., dtype=np.float32)
    stale[:, 0] = 0
    stale[[3, 6, 9], [7, 8, 9]] = 10
    with patch.object(live, 'emissions', return_value=stale), \
            patch.object(after.ranker, 'evaluate', return_value={}), \
            patch.object(after.ranker, 'continuation', return_value=1) as soft:
        assert after.push(block, 16000, 10.) is None
        assert after.push(block, 16000, 10.48) is None
        assert after.recent == (0, 1.) and not soft.called
        stale[[85, 88, 91], [7, 8, 9]] = 10
        assert after.push(block, 16000, 10.96) == {"line": 1}
        assert soft.called
    with patch.object(live, 'emissions', return_value=scores):
        packet = np.ones(3840, dtype=np.float32)
        assert follower.push(packet, 16000, 22.24) is None
        assert follower.push(packet, 16000, 22.48) == {"line": 2}
        assert follower.recent == (2, 22.48)
        assert not follower.history
    # A weak first prefix gets a different view of the next block. A
    # discontinuity must discard that vote, including the stride choice.
    follower.reset()
    follower.adjustable = True
    blank = np.full_like(scores, -10.)
    blank[:, 0] = 0.
    with patch.object(live, 'emissions', return_value=blank) as probe:
        assert follower.push(packet, 16000, 22.24) is None
        assert follower.push(packet, 16000, 22.48) is None
        follower.ranker.cold_vote = (2, 22.04, 22.48, 6, 1., .75)
        assert follower.push(packet, 16000, 22.72) is None
        assert follower.push(packet, 16000, 12.24) is None
        assert follower.ranker.cold_vote is None
        assert follower.push(packet, 16000, 12.48) is None
        assert follower.push(packet, 16000, 12.72) is None
        assert [call.kwargs['hop'] for call in probe.call_args_list] == [160, live.HOP, 160, 160]
    # Discard old backing audio when the previous phrase no longer guides
    # alignment, then allow the next word to accumulate normal context.
    follower.reset()
    follower.windows = 20
    follower.recent = (0, 20. - live.MAX_PICKUP_GAP)
    follower.pcm = np.ones(2 * live.SR, dtype=np.float32)
    with patch.object(live, 'emissions', return_value=blank):
        assert follower.push(packet, live.SR, 20.) is None
        assert len(follower.pcm) == round(2.24 * live.SR)
        assert follower.push(packet, live.SR, 20.24) is None
        assert len(follower.pcm) == round(1.68 * live.SR)
        follower.recent = (1, 20.24)
        assert follower.push(packet, live.SR, 20.48) is None
        assert len(follower.pcm) == round(1.92 * live.SR)


def check_dense_recovery(live, network):
    blocks, starts = phrase_blocks(FAST, 300)
    follower = live.Follower(network, [(line, None) for line in FAST])
    if not follower.adjustable:
        return
    detected = {}
    for i, block in enumerate(blocks):
        hit = follower.push(block, 16000, (i+1)*.48)
        if hit and 'start' in hit:
            detected[hit['line']] = hit['start']
    assert 0 in detected, detected  # retain the opening, even at this pace
    assert len(detected) >= 2, detected
    assert max(detected.values()) - min(detected.values()) >= 1200, detected
    assert all(abs(start - starts[i]) < 120 for i, start in detected.items()), detected
    # A new playback position must clear the cadence and votes together.
    assert follower.push(blocks[0], 16000, .48) is None
    assert follower.dense_until is None and not follower.history
    assert follower.windows == 0

    # At this speed the initial 20 ms pass emits too few letters to infer
    # density. Acquire the voice without receiving any reference timestamps.
    blocks, starts = phrase_blocks(FAST, 360)
    follower.reset()
    hits = []
    for i, block in enumerate(blocks):
        hit = follower.push(block, 16000, (i+1)*.48)
        if i == 1:
            # The second phrase has already started at 960 ms. A match
            # should be available without waiting another 480 ms.
            assert hit and hit['line'] == 1, hit
        if hit:
            hits.append(hit)
    numbers = [hit['line'] for hit in hits]
    assert len(set(numbers)) >= 5 and numbers == sorted(numbers), hits
    measured = {hit['line']: hit['start'] for hit in hits if 'start' in hit}
    assert len(measured) >= 2, hits
    assert all(abs(start - starts[i]) < 120 for i, start in measured.items()), measured

    # Two silent packets at stream startup must not consume the first
    # high-resolution window. The acoustic clock still includes the silence.
    import numpy as np
    follower.reset()
    for end in (.48, .96):
        assert follower.push(np.zeros(7680, dtype="float32"), 16000, end) is None
    assert follower.push(blocks[0], 16000, 1.44) is None
    assert follower.windows == 0 and len(follower.pcm) == len(blocks[0])
    match = follower.push(blocks[1], 16000, 1.92)
    assert match and match['line'] == 1, match

    # Opening Lyrics during an intro must still catch the fast first verse.
    # The model receives no timestamps. Known starts are only the test oracle.
    noise = np.stack([np.random.default_rng(i).uniform(-.04, .04, 7680)
                      for i in range(10)]).astype("float32")
    for intro in (np.zeros((8, 7680), dtype="float32"), noise):
        follower.reset()
        hits = []
        for i, block in enumerate(np.concatenate([intro, blocks])):
            hit = follower.push(block, 16000, (i+1)*.48)
            if i < len(intro):
                assert hit is None, hit
            if hit:
                hits.append(hit)
        numbers = [hit["line"] for hit in hits]
        assert len(set(numbers)) >= 7 and numbers == sorted(numbers), hits
        offsets = {hit["line"]: hit["start"] - starts[hit["line"]] for hit in hits if "start" in hit}
        assert len(offsets) >= 2, offsets
        assert all(abs(v - len(intro)*480) < 120 for v in offsets.values()), offsets
        assert any(starts[b]-starts[a] >= 600 and abs(offsets[b]-offsets[a]) <= 60
                   for a in offsets for b in offsets), offsets


def check_short_openings(live, network):
    import numpy as np

    def detect(*, extra=(), recent=2., jitter=0, gap=3):
        lines = [(word, None) for word in ("planetary", *extra)]
        follower = live.Follower(network, lines)
        follower.pcm = np.full(32000, .3, dtype=np.float32)
        if recent is not None:
            follower.recent = (0, recent)
        heard = follower.lines[0][2][:5]

        def block(end, first):
            follower.pcm[:first * 320] = 0
            follower.pcm[first * 320:] = .3
            frames = np.array([0, 3, 6, 9, 9 + gap]) + first
            scores = np.full((99, 32), -12., dtype=np.float32)
            scores[:, 0] = 0
            scores[frames, heard] = 12
            return follower.opening(heard, frames, scores, 320, end)

        assert block(2., 40) is None
        return block(2.48, 16 + jitter)

    row, onset = detect()
    assert row == 0 and abs(onset - 800) < 50, onset
    assert detect(extra=("planetarium",)) is None  # shared opening
    assert detect(recent=None) is None
    assert detect(recent=1.) is None
    assert detect(jitter=3) is None  # overlapping starts differ by 60 ms
    assert detect(gap=16) is None  # don't bridge an unsupported gap


def check_prefix_peaks(live, network):
    import numpy as np

    # Two rows share the same opening. A third has a split match, while
    # a missing first token, few matches or short runs must not vote.
    lines = [(s, None) for s in ("abcdefgh", "abcdefgh", "abcdxfg", "zabcdefgh",
                                "abcdxy", "abcxdef")]
    follower = live.Follower(network, lines, peaks=True)
    follower.pcm = np.ones(16000, dtype=np.float32)
    heard = follower.lines[0][2]
    frames = np.arange(5, 5 + len(heard))
    assert follower.prefix_peaks(heard, frames, 320, 11) == [
        (1, 10100, 8), (0, 10100, 8), (2, 10100, 6)]
    # One row can contribute only once even if the first pair occurs twice.
    repeated = heard[:2] + heard
    assert follower.prefix_peaks(repeated, np.arange(len(repeated)), 160, 11) == [
        (1, 10020, 8), (0, 10020, 8), (2, 10020, 6)]
    crowded = live.Follower(network, lines[:1] * 33, peaks=True)
    assert not crowded.prefix_peaks(heard, frames, 320, 11)
    follower.peaks = [(0, 10020, 8)]
    follower.push(np.zeros(7680, dtype=np.float32), 16000, 11.48)
    assert not follower.peaks
    follower.peaks = [(0, 10020, 8)]
    follower.reset()
    assert not follower.peaks


def check_acoustic_openings(live):
    """A masked consonant can be a strong second choice on the right path."""
    import numpy as np
    from acoustic import Reading, VocalRanker

    ids = list(range(5, 21))
    lines = [(0, "", ids, []), (1, "", ids[::-1], [])]
    short = [(2, "", ids[:9], []), (7, "", ids[::-1], [])]
    cold = VocalRanker(short)
    masked = ids[:3] + ids[4:9]
    assert cold.cold_prefix(masked[:5], 22.04, 22.48) is None
    assert cold.cold_prefix(masked, 22.06, 22.72) == 2
    cold.reset()
    assert cold.cold_prefix(masked, 22.06, 22.72) is None
    assert cold.cold_prefix(masked, 22.36, 22.96) is None
    assert cold.cold_prefix(masked, 22.36, 24.00) is None
    ambiguous = VocalRanker(short + [(8, "", ids[:9], [])])
    for t in (22.48, 22.72):
        assert ambiguous.cold_prefix(masked, 22.03, t) is None
    assert VocalRanker(short * 129).cold_prefix(ids, 22.1, 22.9) is None
    for step in (.01, .02):
        ranker = VocalRanker(lines)
        scores = np.full((round(1.92 / step), 32), -8, dtype=np.float32)
        scores[:, 0] = 0
        first = round(.4 / step)
        scores[first - 2, 4] = 6
        for i, token in enumerate(ids):
            frame = first + i * round(.08 / step)
            scores[frame, token] = 6
            if i in (0, 1, 4, 9):
                scores[frame, 21] = 6.5
        assert scores[first].argmax() != ids[0]
        readings = ranker.evaluate(scores, step, 10, 11.92)
        assert readings[0].confirmed and readings[0].peak == 10400, readings
        assert not readings[1].candidate
        assert ranker.refine(None, readings, 11.92, 0) == {"line": 0, "start": 10400}
        assert ranker.refine(None, readings, 11.92, 1) is None
        ranker.reset()
        assert not ranker.evaluate(scores, step, 10, 11.92)[0].stable
        scores[:, 5:] = -np.inf
        assert not any(r.candidate for r in ranker.evaluate(scores, step, 11, 12.92).values())

    # Exclude identical openings, including one repeated inside the same row.
    assert not VocalRanker([lines[0], (1, "", ids[:12] + [30], [])]).rows
    assert not VocalRanker([(0, "", ids + ids, [])]).rows
    assert not VocalRanker(lines * 129).rows
    repeated = VocalRanker([(0, "", ids + ids[:10] + [26], [])])
    assert repeated.refine({"line": 0, "start": 810}, {}, 1.92, 0) == {"line": 0}

    # Repeated phrases can contribute a cursor only beside a known row.
    copies = VocalRanker([*lines, (2, "", ids, [])])
    clip = np.full((90, 32), -10., dtype=np.float32)
    clip[:, 0] = 0
    for k, token in enumerate(ids[:9]):
        clip[40+4*k, token] = 10.
    assert not copies.refrain(None, clip, 10, 10.9, .01, [10400])
    assert not copies.refrain((1, .5), clip, 10, 10.9, .01, [10400])
    assert copies.refrain((1, 9.), clip, 10, 10.9, .01, [10400]) == 2
    assert copies.refrain((1, 10.8), clip, 10, 10.9, .01, [10400]) is None
    assert copies.refrain((0, 9.), clip, 10, 10.9, .01, [10400]) is None
    assert not copies.evaluate(clip, .01, 10., 10.9).get(2)
    # A drum hit over a low-probability first consonant within another
    # word must not promote a five-letter snatch to the next chorus.
    short = clip[:82].copy()
    short[60:, 5:] = -10.
    short[40, 0] = 12.
    assert copies.refrain((1, 9.), short, 10, 10.82, .01, [10400]) == 2
    short[28:36:2, 30] = 10.
    assert copies.refrain((1, 9.), short, 10, 10.82, .01, [10400]) is None

    # A contradictory opening may locate the cursor, but cannot retime it.
    ranker = VocalRanker(lines)
    weak = {0: Reading(1790, 10, -6, False)}
    assert ranker.refine({"line": 0, "start": 1230}, weak, 2, 0) == {"line": 0}
    ranker.reset()
    assert ranker.refine(None, {0: Reading(1230, 10, 1, False)}, 2.48, 0) is None
    assert not ranker.pending

    # At a cold join there is no evidence favouring row zero. A single
    # distinctive hint is enough anywhere, but ties must remain unresolved.
    hint = Reading(21740, 10, 3.35, False, cursor=True)
    for row in (0, 2):
        assert ranker.refine(None, {row: hint}, 22.48, 0) == {"line": row}
    assert ranker.refine(None, {0: hint, 2: hint}, 22.48, 0) is None
    assert ranker.refine(None, {2: hint._replace(score=-1.3)}, 22.48, 0) is None
    certain = Reading(21500, 10, 4, False)
    assert ranker.refine(None, {0: hint, 2: certain}, 22.48, 0) == {"line": 2, "start": 21500}


def check_continuation():
    """Recover a masked continuation without manufacturing a seek target."""
    import numpy as np
    from acoustic import VocalRanker
    from singing.align import TOKENS

    seq = list(range(5, 21))
    rows = [(0, "", seq[::-1], []), (1, "", seq, [])]
    ranker = VocalRanker(rows)
    clip = np.full((106, 32), -10., dtype=np.float32)
    clip[:, 0] = 0
    for i, token in enumerate(seq[:9]):
        clip[40 + 4*i, token] = 10.
    # Both paths need the same opening and new evidence in the later
    # packet. Replaying an old word or seeking cannot complete a vote.
    assert ranker.corroborate((0, 29.), clip[:58], 30.58, .01) is None
    assert ranker.corroborate((0, 29.), clip[:80], 30.8, .01) == 1
    ranker.reset()
    assert ranker.corroborate((0, 29.), clip[:80], 30.8, .01) is None
    assert ranker.corroborate((0, 29.), clip, 31.06, .01) is None
    ranker.reset()
    assert ranker.corroborate((0, 29.), clip[:58], 30.58, .01) is None
    assert ranker.corroborate((0, 29.), clip[:80], 30.96, .01) is None
    ranker.reset()
    # The outgoing phrase was heard thirty seconds ago. Require agreeing
    # evidence, and never remember a vote across a seek.
    assert ranker.continuation((0, 1.), clip[:90], 30., 30.9, .01) is None
    ranker.reset()
    assert ranker.continuation((0, 1.), clip, 30., 31.06, .01) is None
    ranker.reset()
    assert ranker.continuation((0, 1.), clip[:90], 30., 30.9, .01) is None
    assert ranker.continuation((0, 1.), clip, 30., 31.06, .01) == 1

    # Cropping the context may lower the score of the second observation.
    # It can still corroborate a strong entrance by adding a new letter.
    from unittest.mock import patch

    def vote(strength, count, span):
        features = np.zeros((1, 21))
        features[0, [0, 1, 2, 8, 11, 13]] = [strength, 1.2, 1., 4, span, 3]
        return features, np.array([40]), np.array([count]), None

    for count, expected in ((6, None), (7, 1)):
        ranker.reset()
        with patch("acoustic._openings", side_effect=[vote(3.2, 6, .4), vote(2.3, count, .56)]):
            assert ranker.continuation((0, 29.), clip[:90], 30., 30.9, .01) is None
            assert ranker.continuation((0, 30.9), clip, 30., 31.06, .01) == expected

    # An old word can win several windows, even after a recognizable
    # entrance. Follow the expected copy of a repeated pair, never the
    # other occurrence or a second copy of the exact same line.
    copies = VocalRanker([*rows, (2, "", seq[::-1], []), (3, "", seq, [])])
    for packet in (58, 80):
        assert copies.corroborate((0, 29.), clip[:packet], 30 + packet*.01, .01) is None
    assert copies.continuation((0, 1.), clip, 30., 31.06, .01) is None
    for count in (90, 106):
        assert copies.continuation((0, 24.), clip[:count], 30., 30+count*.01, .01) is None
    # Losing the last pair before a break must not strand the detector.
    # The first unique phrase after that pair needs both of its own votes.
    missed = VocalRanker([(i, "", seq[::-1], []) for i in range(3)] + [(3, "", seq, [])])
    assert missed.continuation((0, 1.), clip[:90], 30., 30.9, .01) is None
    assert missed.continuation((0, 1.), clip, 30., 31.06, .01) == 3
    missed.reset()
    for count in (90, 106):
        assert missed.continuation((0, 29.), clip[:count], 30., 30+count*.01, .01) is None
    for i in (0, 2):
        assert copies.continuation((i, 29.), clip[:90], 30., 30.9, .01) is None
        assert copies.continuation((i, 30.9), clip, 30., 31.06, .01) == i+1
    # The second packet crosses the context boundary. Only an onset
    # already heard inside the window can carry across the cutoff.
    for drift, expected in ((0, 1), (.16, None)):
        copies.reset()
        assert copies.continuation((0, 27.2), clip[:90], 30., 30.9, .01) is None
        assert copies.continuation((0, 27.2), clip, 30.+drift, 31.06+drift, .01) == expected
    adjacent = VocalRanker([*rows, (2, "", seq, [])])
    for count in (90, 106):
        assert adjacent.continuation((1, 29.), clip[:count], 30., 30+count*.01, .01) is None

    # Ambiguous vowels and consonants may corroborate an established run
    # but cannot acquire a new one after a break.
    for i, token in enumerate("EDEOMEHZL"):
        clip[40 + 4*i, seq[i]] = -10.
        clip[40 + 4*i, TOKENS.index(token)] = 10.
    for stamp, expected in ((29., 1), (1., None)):
        ranker.reset()
        assert ranker.continuation((0, stamp), clip[:90], 30., 30.9, .01) is None
        assert ranker.continuation((0, stamp), clip, 30., 31.06, .01) == expected

    # A regular slow passage can outlast the local window. Spacing
    # alone, silence and a stale interval after reset must not advance.
    slow = VocalRanker([(0, "", list(range(21, 32)), []), (1, "", seq[::-1], []), (2, "", seq, [])])
    quiet = np.zeros_like(clip)
    quiet[:, 0] = 10
    assert slow.continuation((0, 22.9), quiet, 22., 23.06, .01) is None
    assert slow.continuation((1, 26.9), quiet, 29.8, 30.86, .01) is None
    assert slow.continuation((1, 26.9), clip[:90], 30., 30.9, .01) is None
    assert slow.continuation((1, 26.9), clip, 30., 31.06, .01) == 2
    slow.reset()
    for count in (90, 106):
        assert slow.continuation((1, 26.9), clip[:count], 30., 30+count*.01, .01) is None

    # A masked vowel can truncate the exact match after three letters.
    # Strong phonetic continuations can extend that seed, but a weak
    # splice inside another word cannot establish position after a rest.
    def rejoin(heard, *, rival="RUNNINGLATE", stamp=1., noise=False, shift=0):
        lines = [(i, "", [TOKENS.index(c) for c in word], [])
                 for i, word in enumerate((rival, "PLAYINGDEEP"))]
        decoder = VocalRanker(lines)
        for size, offset in ((82, 0), (96, shift)):
            scores = np.full((size, len(TOKENS)), -10., dtype=np.float32)
            scores[:, 0] = 0.
            for j, letter in enumerate(heard):
                scores[40 + offset + 4*j, TOKENS.index(letter)] = 10.
            if noise:
                scores[28:36:2, TOKENS.index("M")] = 10.
                scores[44:56:4, 0] = 12.
            result = decoder.continuation((0, stamp), scores, 30., 30. + size*.01, .01)
            if size == 82:
                assert result is None
        return result

    assert rejoin("PLAIOMKTIP") == 1
    assert rejoin("PLAIOMKTIP", shift=10) is None
    assert rejoin("PLAYINGDEP", shift=14) == 1
    assert rejoin("PLAYINGDEEP", noise=True) is None
    assert rejoin("PLAYINGDEEP", rival="PLAYUNGDEEP", stamp=29.) == 1


def check_transitions(live):
    """Confirm an abrupt change without waiting for a whole second line."""
    import numpy as np
    from acoustic import Reading, VocalRanker

    first = list(range(5, 21))
    second = list(range(21, 31))
    rows = [(0, "", first, []), (1, "", second, [])]
    for step in (.01, .02):
        def read(gap=.04, lines=rows):
            scores = np.full((round(1.44/step), 32), -10., dtype=np.float32)
            scores[:, 0] = 0
            onset = round(.96/step)
            stride = round(.04/step)
            # Only the tail of the previous phrase and four new letters.
            for i, token in enumerate(reversed(first[-9:])):
                scores[onset - round(gap/step) - i*stride, token] = 10
            for i, token in enumerate(second[:4]):
                scores[onset + i*stride, token] = 10
            return VocalRanker(lines).evaluate(scores, step, 0, 1.44)

        ranked = read()
        assert ranked[1].confirmed and ranked[1].peak == 960, ranked
        assert ranked[1].count == 4  # Do not count letters from the previous line.

        # The first consonant is masked by the mix. Three fresh letters
        # plus a distinctive ending locate the cursor without inventing a
        # timestamp, but neither the tail nor the opening can do it alone.
        partial = np.full((round(1.18 / step), 32), -10., dtype=np.float32)
        partial[:, 0] = 0
        for k, token in enumerate(first[-8:]):
            partial[round((.56 + k * .04) / step), token] = 10
        for k, token in enumerate(second[:4]):
            partial[round((.96 + k * .04) / step), token] = 10 if k else -5
        ranker = VocalRanker(rows)
        masked = ranker.evaluate(partial, step, 0, 1.18, 0)
        assert masked[1].cursor and not masked[1].candidate, masked
        assert ranker.refine({"line": 0}, masked, 1.18, 0) == {"line": 1}
        ranker.reset()
        assert not ranker.evaluate(partial, step, 0, 1.18)[1].cursor
        partial[:round(.96 / step), 5:] = -10
        assert not ranker.evaluate(partial, step, 0, 1.18, 0)[1].cursor

        assert not read(.45)[1].candidate
        assert not read(lines=[rows[0], (2, "", second, [])])[2].candidate
        rivals = rows + [(2, "", [31] + first[-9:], []),
                         (3, "", second[:4] + first[:8], [])]
        assert not any(r.transition for r in read(lines=rivals).values())

        # A unique six-letter phrase, only two letters of which have
        # arrived. The learned boundary can advance the cursor if the
        # previous line is known, but cannot make a seek target.
        short = [(0, "", first, []), (1, "", second[:6], [])]
        at, stride = round(.9 / step), round(.04 / step)
        cropped = np.full((at + 3 * stride, 32), -10., dtype=np.float32)
        cropped[:, 0] = 0
        for k, token in enumerate(first[-8:][::-1]):
            cropped[at - (k + 3) * stride, token] = 10
        for k, token in enumerate(second[:2]):
            cropped[at + k * stride, token] = 10
        end = len(cropped) * step
        ranker = VocalRanker(short)
        assert 1 not in ranker.evaluate(cropped, step, 0, end)
        hint = ranker.evaluate(cropped, step, 0, end, 0)
        assert hint[1].cursor and not hint[1].candidate, hint
        assert ranker.refine({"line": 0}, hint, end, 0) == {"line": 1}
        duplicate = VocalRanker(short + [(2, "", second[:6], [])])
        assert 1 not in duplicate.evaluate(cropped, step, 0, end, 0)
        cropped[at:, :] = -10
        cropped[at:, 0] = 0
        assert 1 not in ranker.evaluate(cropped, step, 0, end, 0)

        # A sparse entrance with no preceding tail in view. The second
        # window must contain a *new* letter at the same phrase position.
        sparse = np.full((round(1.56 / step), 32), -10., dtype=np.float32)
        sparse[:, 0] = 0
        for k, token in enumerate(second[:4]):
            sparse[round((.92 + k * .16) / step), token] = 10
        ranker = VocalRanker(rows)
        partial = sparse[:round(1.4 / step)]
        assert not ranker.evaluate(partial, step, 0, 1.4, 0)[1].cursor
        advanced = ranker.evaluate(sparse, step, 0, 1.56, 0)
        assert ranker.refine(None, advanced, 1.56, 0) == {"line": 1}
        ranker.reset()
        assert not ranker.evaluate(sparse, step, 0, 1.56, 0)[1].cursor
        assert not ranker.evaluate(sparse, step, .04, 1.60, 0)[1].cursor

        # An isolated, unique five-letter word can arrive between waveform
        # attacks. It is only a display hint beside an established row.
        isolated = np.full((round(1.2 / step), 32), -10., dtype=np.float32)
        isolated[:, 0] = 0
        for k, token in enumerate(second[:5]):
            isolated[round((.9 + k * .05) / step), token] = 10
        ranker.reset()
        assert not ranker.evaluate(isolated, step, 0, 1.2)[1].cursor
        ranked = ranker.evaluate(isolated, step, 0, 1.2, 0)
        assert ranker.refine(None, ranked, 1.2, 0) == {"line": 1}
        embedded = VocalRanker([(0, "", first + second[:5], []), rows[1]])
        assert not embedded.evaluate(isolated, step, 0, 1.2, 0)[1].cursor

    embedded = VocalRanker([(0, "", first, []), (1, "", first[3:12] + second, [])])
    assert 1 in embedded.ambiguous
    assert embedded.refine({"line": 1, "start": 960}, {}, 1.44, 0) == {"line": 1}
    ranker = VocalRanker(rows)
    votes = {0: Reading(140, 11, 4, False), 1: Reading(960, 4, -1, False, transition=True)}
    assert ranker.refine({"line": 0}, votes, 1.44, 0) == {
        "line": 1, "start": 960, "anchor": [0, 140]}
    hint = {1: Reading(980, 8, -.5, False, cursor=True)}
    assert ranker.refine({"line": 0}, hint, 1.44, 0) == {"line": 1}


class TestLive(unittest.TestCase):
    def test_matches(self):
        subprocess.run([PICO / ".venv/bin/python", "-IB", __file__, str(PICO / "live")],
                       check=True, timeout=90)


def check_pickup_votes(live, network):
    import numpy as np
    from unittest.mock import patch
    from acoustic import pickup_odds
    from singing.align import TOKENS

    sheet = [("Silver trains arrive", None), ("Bright colors shining", None),
             ("Under violet skies", None)]
    reader = live.Follower(network, sheet)
    frames = np.zeros((44, len(TOKENS)), dtype=np.float32)
    frames[:, 0] = 10
    for j, letter in enumerate(reader.entrance_tokens[1]):
        frames[15 + 2*j, letter] = 20
    odds, ages = pickup_odds(frames, .02, reader.entrance_tokens)
    assert odds.argmax() == 1 and .5 <= ages[1] <= .65
    # The same suffix with extra backing audio must produce identical votes.
    extra = np.concatenate((frames, frames))
    longer, _ = pickup_odds(extra, .02, reader.entrance_tokens)
    np.testing.assert_allclose(odds, longer)
    assert reader.acoustic_hint(frames, 320, 5, None) is None  # wrong verse
    assert reader.acoustic_hint(frames, 320, 5, (0, 4.5)) == 1
    reader.quiet_samples = 3200
    assert reader.acoustic_hint(frames, 320, 5, (0, 4.5)) is None
    reader.reset()

    def vote(age, margin=.8):
        return np.array([-1., .2, .2-margin]), np.full(3, age)

    # A weak score must win twice on the same onset. A tie cannot vote.
    with patch.object(live, "pickup_odds", side_effect=[vote(.2), vote(.2), vote(.4), vote(.5, 0.)]):
        for end, expected in [(5., None), (5.2, None), (5.4, 1), (5.5, None)]:
            assert reader.acoustic_hint(frames, 320, end, (0, 4.8)) == expected
    reader.reset()
    assert reader.vote is None and reader.last_change is None
    with patch.object(live, "pickup_odds", side_effect=[vote(.2, 0.), vote(.4)]):
        assert reader.acoustic_hint(frames, 320, 5, (0, 4.8)) is None
        assert reader.acoustic_hint(frames, 320, 5.2, (0, 4.8)) is None
    reader.reset()
    assert reader.acoustic_hint(frames, 320, 5, (0, 4.8), 4350) is None
    verifying = live.Follower(network, sheet, checking=True)
    assert not verifying.entrances and verifying.check_timing and not verifying.peak_index
    assert verifying.acoustic_hint(frames, 320, 5, (0, 4.8)) is None

    # A measured start stays on its original row across an early cursor
    # transition. No inferred time for the next phrase is emitted.
    reader.recent = (0, 4.6)
    with patch.object(live, 'emissions', return_value=frames), \
            patch.object(reader, '_cursor', return_value={'line': 0, 'start': 4450}), \
            patch.object(reader.ranker, 'evaluate', return_value={}), \
            patch.object(reader.ranker, 'refrain', return_value=None), \
            patch.object(reader.ranker, 'continuation', return_value=None), \
            patch.object(reader.ranker, 'corroborate', return_value=None), \
            patch.object(reader, 'acoustic_hint', return_value=1):
        hit = reader.push(np.ones(16000, dtype=np.float32), 16000, 5)
        assert hit == {'line': 1, 'anchor': [0, 4450]}, hit
    repeated = live.Follower(network, [sheet[1], sheet[1], sheet[2]])
    assert repeated.acoustic_hint(frames, 320, 3, None) is None

    # Skipping an interjection must not remove the cost of the next long
    # row. Reject the impossible jump, preserving the actual first onset.
    spacer = live.Follower(network, [(s, None) for s in
        ("We can walk outside", "Oh", "The morning sun is shining over the valley", "Turn around")])
    spacer.recent = (0, 2.8)
    with patch.object(live, 'emissions', return_value=frames), \
            patch.object(spacer, '_cursor', return_value={'line': 3, 'anchor': [0, 2350]}), \
            patch.object(spacer.ranker, 'evaluate', return_value={}), \
            patch.object(spacer.ranker, 'refrain', return_value=None), \
            patch.object(spacer.ranker, 'continuation', return_value=None), \
            patch.object(spacer.ranker, 'corroborate', return_value=None):
        assert spacer.push(np.ones(16000, dtype=np.float32), 16000, 3) == {'line': 0, 'start': 2350}


def check_matches(target):
    sys.path.insert(0, target)
    import live
    import numpy as np
    from unittest.mock import patch
    # Resolve a clean edge more precisely than one model frame. Keep the
    # original estimate for a continuous mix, sparse click or distant attack.
    edge = np.zeros(16000, dtype=np.float32)
    edge[8000:] = .1
    assert live.attack_time(edge, 4, 3477) == 3500
    assert live.attack_time(edge, 4, 3513) == 3500
    assert live.attack_time(edge, 4, 3420) == 3420
    assert live.attack_time(edge + .01, 4, 3477) == 3477
    edge[8001:] = 0
    assert live.attack_time(edge, 4, 3477) == 3477
    # A single click in background noise should not look like speech.
    mix = np.full(16000, .008, dtype=np.float32)
    mix[8000] = .7
    assert not live.attacks(mix, 4)
    mix[8000:] = .1
    assert any(abs(t - 3500) <= 8 for t in live.attacks(mix, 4))
    check_acoustic_openings(live)
    check_continuation()
    check_transitions(live)
    blocks = synthetic()
    network = live.network()

    # A confident first word can confirm the preview. The same fragment
    # on a mid-track join, in noise or with a competing prefix cannot.
    cold = live.Follower(network, [("Bright glass", None), ("Open wide", None)])
    cold.pcm = np.zeros(7680, dtype=np.float32)
    prefix = cold.opening_tokens[0][:3]
    at = np.array([10, 21, 34])
    scores = np.zeros((48, 32), dtype=np.float32)
    assert not cold.immediate_opening(prefix, at, scores, 160, .48)
    scores[at, prefix] = 10
    assert cold.immediate_opening(prefix, at, scores, 160, .48)
    assert not cold.immediate_opening(prefix[::-1], at, scores, 160, .48)
    assert not cold.immediate_opening(prefix, at, scores, 160, 12.48)
    shared = live.Follower(network, [("Bright glass", None), ("Bright sky", None)])
    shared.pcm = cold.pcm
    assert not shared.immediate_opening(prefix, at, scores, 160, .48)

    # The first coarse packet may already contain a complete, distinct
    # prefix. Only enable the early cursor if the waveform agrees. Never
    # advance the normal window/stride count or create a seek target.
    if cold.adjustable:
        packet = np.zeros(7680, dtype=np.float32)
        packet[1600:] = .25
        with patch.object(live, 'emissions', return_value=scores):
            cold.reset()
            assert cold.push(packet, live.SR, .48) == {'line': 0}
            assert not cold.windows and cold.recent is None and not cold.history
            shared.reset()
            assert shared.push(packet, live.SR, .48) is None
            cold.reset()
            packet[:4800] = 0
            assert cold.push(packet, live.SR, .48) is None

    # One mistaken phrase may win several overlapping reads. It must
    # never advance the search floor past a still-usable earlier anchor.
    skip = live.Follower(network, [(s, None) for s in FAST])
    skip.recent = (0, 1.2)
    def distant(*_):
        skip.recent = (7, 1.6)
        return {"line": 7, "start": 1090, "anchor": [0, 140]}

    with patch.object(live, 'emissions', return_value=np.eye(16, 32, dtype=np.float32)), \
            patch.object(skip, '_cursor', side_effect=distant), \
            patch.object(skip.ranker, 'evaluate', return_value={}):
        assert skip.push(np.ones(16000, dtype=np.float32), 16000, 1.6) == {"line": 0, "start": 140}
        assert skip.recent[0] == 0
        skip.reset()
        # Within two seconds eight short rows could be plausible. These
        # long rows cannot fit even at one letter per native frame.
        assert skip.push(np.ones(16000, dtype=np.float32), 16000, 2.) == {"line": 0, "start": 140}
        assert skip.recent == (0, 2.)
        skip.reset()
        assert skip.push(np.ones(16000, dtype=np.float32), 16000, 21.6)["line"] == 7

    # A weak four-letter pickup is useful in rapid speech. After a gap
    # a drum attack produced exactly this kind of isolated cursor vote.
    from acoustic import Reading
    for last, expected in ((1., None), (3.6, {"line": 2})):
        skip.reset()
        skip.recent = (1, last)
        weak = Reading(3720, 4, -3.4, False, cursor=True)
        with patch.object(live, 'emissions', return_value=np.eye(16, 32, dtype=np.float32)), \
                patch.object(skip, '_cursor', return_value=None), \
                patch.object(skip.ranker, 'evaluate', return_value={2: weak}):
            assert skip.push(np.ones(16000, dtype=np.float32), 16000, 4.) == expected

    # A complete phrase must not tie with the following row just because
    # the two are adjacent in the decoder's flat token array.
    ends = live.Follower(network, [(s, None) for s in TEXT + [TEXT[1]]])
    # A distinctive pickup needs acoustic evidence at the expected start.
    ends.pcm = np.ones(16000, dtype=np.float32)
    opening = ends.opening_tokens[2][:3]
    frames = np.array([40, 42, 44])
    assert ends.pickup(opening, frames, 320, 3., (1, 1.), [2800]) == 2
    assert ends.pickup(opening, frames, 320, 3., (1, 1.), []) is None
    assert ends.pickup(opening, frames, 320, 3., (0, 1.), [2800]) is None
    assert ends.pickup(opening, frames, 320, 3., None, [2800]) is None
    assert ends.pickup(ends.opening_tokens[1][:3], frames, 320, 3., (0, 1.), [2800]) is None
    ends.reset()
    # A blank packet after a genuine rest may be retried on the available
    # sound alone. Only a unique next prefix can move the cursor, never time.
    wake = live.Follower(network, [(s, None) for s in TEXT])
    wake.adjustable = True
    wake.recent = (1, 1.)
    wake.pcm = np.zeros(19200, dtype=np.float32)
    wake.pcm[-6400:] = .1
    blank = np.full((48, 32), -10., dtype=np.float32)
    blank[:, 0] = 0
    def pronounced(n):
        matrix = blank.copy()
        for i, token in enumerate(wake.opening_tokens[n][:7]):
            matrix[8 + 3*i, token] = 10.
        return matrix
    with patch.object(live, 'emissions', side_effect=[blank, pronounced(2)]) as probe:
        assert wake.resume(3.) == {"line": 2}
        assert probe.call_count == 2
        for call in probe.call_args_list:
            assert np.shares_memory(call.args[1], wake.pcm)
    wake.recent = (1, 1.)
    with patch.object(live, 'emissions', return_value=pronounced(3)) as probe:
        for _ in range(5):
            assert wake.resume(3.) is None
        assert probe.call_count == 2  # At most two packets per onset.
    wake.reset()
    wake.recent = (1, 1.)
    wake.pcm = np.zeros(12800, dtype=np.float32)
    with patch.object(live, 'emissions', return_value=blank) as probe:
        assert wake.push(np.full(6400, .1, dtype=np.float32), 16000, 3., compact=True) is None
        assert probe.call_count == 1
    for i in (0, 2, 3):
        assert ends.recent_line(ends.lines[i][2]) == ends.lines[i]
    assert ends.recent_line(ends.lines[1][2]) is None

    # The longer preceding line may win identification while the opening
    # decoder has already confirmed the next phrase in overlapping windows.
    scores = np.eye(12, 32, dtype=np.float32)
    with patch.object(live, 'emissions', return_value=scores), \
            patch.object(ends, 'identify', return_value={'line': 1, 'start': 1200}), \
            patch.object(ends, 'opening', return_value=(2, 2150)):
        hit = ends.push(np.ones(16000, dtype=np.float32), 16000, 2.4)
        assert hit == {'line': 2, 'start': 2150, 'anchor': [1, 1200]}, hit
        assert ends.recent == (2, 2.4)

    # The first copy of a repeated phrase is still in the analysis
    # window. Its later copy must wait for the intervening row.
    with patch.object(live, 'emissions', return_value=scores), \
            patch.object(ends, '_cursor', side_effect=lambda *_: {'line': 4, 'start': 1710}), \
            patch.object(ends.ranker, 'evaluate', return_value={}):
        ends.reset()
        ends.recent = (2, 1.4)
        assert ends.push(np.ones(16000, dtype=np.float32), 16000, 2.4) is None
        ends.reset()
        ends.recent = (3, 1.4)
        assert ends.push(np.ones(16000, dtype=np.float32), 16000, 2.4)['line'] == 4

    def align(lines, *, peaks=False):
        follower = live.Follower(network, lines, peaks=peaks)
        events, evidence = [], []
        for i, block in enumerate(blocks):
            event = follower.push(block, 48000, (i + 1) * .48)
            if event:
                events.append(event)
            assert len(follower.peaks) <= 3
            evidence.extend(follower.peaks)
        assert bool(evidence) == peaks
        return events

    check_prefix_peaks(live, network)
    check_short_openings(live, network)
    found = align([(s, None) for s in TEXT])
    assert found == align([(s, None) for s in TEXT], peaks=True)
    assert {r["line"] for r in found} == set(range(4)), found
    assert found == align([(s, 60000 + i * 1000) for i, s in enumerate(TEXT)])
    assert any(r["line"] == 1 and 1800 < r.get("start", 0) < 2500 for r in found)
    repeated = align([(s, None) for s in [*TEXT, TEXT[1]]])
    hits = [r["line"] for r in repeated]
    assert 1 in hits and 4 not in hits, hits
    assert not align([("Flowers bloom in early spring", None), ("Fresh vegetables are wonderful", None)])
    follower = live.Follower(network, [(s, None) for s in TEXT])
    # The sensitivity to gaps stays the same across capture cadences.
    for ms in ((480, 480, 480), (240,) * 6, (240, 480, 240, 480)):
        follower.reset()
        for duration in ms:
            assert follower.attack_samples == 0
            follower.activity(False, duration * 16)
        for duration in reversed(ms):
            assert follower.attack_samples > 0
            follower.activity(True, duration * 16)
        assert follower.attack_samples == 0
    follower.reset()
    for i in range(8):
        assert follower.push(np.zeros_like(blocks[0]), 48000, (i+1)*.48) is None
    check_pickup_votes(live, network)
    check_shifted_phrases(live, network)
    check_fast_phrases(live, network)
    check_cold_join(live, network)
    check_duplicate_fragment(live, network)
    check_dense_recovery(live, network)


if __name__ == "__main__":
    if len(sys.argv) == 2 and Path(sys.argv[1]).is_absolute():
        check_matches(sys.argv[1])
    else:
        unittest.main()
