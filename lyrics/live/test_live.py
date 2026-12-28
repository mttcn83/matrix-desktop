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
    assert not follower.history and follower.recent is None
    assert follower.push(blocks[1], 16000, .96) == {"line": 0}


def check_fast_phrases(live, network):
    blocks, starts = phrase_blocks(FAST, 240)
    follower = live.Follower(network, [(line, None) for line in FAST])
    first = {}
    for i, block in enumerate(blocks):
        end = (i+1) * .48
        hit = follower.push(block, 16000, end)
        if hit and "start" in hit:
            line = hit["line"]
            assert abs(hit["start"] - starts[line]) < 150, hit
            first.setdefault(line, end * 1000 - starts[line])
    # A second 480 ms window can land well into the next phrase. Allow
    # strong openings through early, while requiring independent evidence.
    assert len(first) >= 3, first
    assert sum(lag < 850 for lag in first.values()) >= 2, first
    # A partial word in an unrelated passage must not provide a timing vote.
    unrelated = live.Follower(network, [(line, None) for line in SHORT])
    for i, block in enumerate(blocks):
        hit = unrelated.push(block, 16000, (i + 1) * .48)
        assert not hit or "start" not in hit, hit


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
    assert len(detected) >= 2, detected
    assert max(detected.values()) - min(detected.values()) >= 1200, detected
    assert all(abs(start - starts[i]) < 120 for i, start in detected.items()), detected
    # A new playback position must clear the cadence and votes together.
    assert follower.push(blocks[0], 16000, .48) is None
    assert follower.dense_until is None and not follower.history


class TestLive(unittest.TestCase):
    def test_matches(self):
        subprocess.run([PICO / ".venv/bin/python", "-IB", __file__, str(PICO / "live")],
                       check=True, timeout=90)


def check_matches(target):
    sys.path.insert(0, target)
    import live
    import numpy as np
    blocks = synthetic()
    network = live.network()

    def align(lines):
        follower = live.Follower(network, lines)
        return [r for i, b in enumerate(blocks) if
                (r := follower.push(b, 48000, (i + 1) * .48))]

    found = align([(s, None) for s in TEXT])
    assert {r["line"] for r in found} == set(range(4)), found
    assert found == align([(s, 60000 + i * 1000) for i, s in enumerate(TEXT)])
    assert any(r["line"] == 1 and 1800 < r.get("start", 0) < 2500 for r in found)
    repeated = align([(s, None) for s in [*TEXT, TEXT[1]]])
    hits = [r["line"] for r in repeated]
    assert 1 in hits and 4 not in hits, hits
    assert not align([("Flowers bloom in early spring", None), ("Fresh vegetables are wonderful", None)])
    follower = live.Follower(network, [(s, None) for s in TEXT])
    for i in range(8):
        assert follower.push(np.zeros_like(blocks[0]), 48000, (i+1)*.48) is None
    check_shifted_phrases(live, network)
    check_fast_phrases(live, network)
    check_dense_recovery(live, network)


if __name__ == "__main__":
    if len(sys.argv) == 2 and Path(sys.argv[1]).is_absolute():
        check_matches(sys.argv[1])
    else:
        unittest.main()
