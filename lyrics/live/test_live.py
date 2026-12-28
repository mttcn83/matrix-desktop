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


def synthetic():
    import numpy as np
    import soundfile as sf
    import soxr
    raw = subprocess.check_output(["espeak-ng", "--stdout", "-s", "145", " ".join(TEXT)])
    audio, rate = sf.read(io.BytesIO(raw))
    samples = soxr.resample(audio.astype("float32"), rate, 48000)
    return np.pad(samples, (0, -len(samples) % 23040)).reshape(-1, 23040)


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


if __name__ == "__main__":
    if len(sys.argv) == 2 and Path(sys.argv[1]).is_absolute():
        check_matches(sys.argv[1])
    else:
        unittest.main()
