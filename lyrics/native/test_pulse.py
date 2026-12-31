"""Run with the model runtime's Python. No audio devices or recordings."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playback import PhrasePulse


class PulseTests(unittest.TestCase):
    def feed(self, pulse, pcm):
        changes = []
        for i in range(0, len(pcm), 3571):  # deliberately split 10 ms frames
            period = pulse.push(pcm[i:i+3571])
            if period is not None:
                changes.append(period)
            self.assertLess(len(pulse.tail), 320)
            self.assertLessEqual(len(pulse.history), 1400)
        return changes

    def test_noise_and_silence(self):
        rng = np.random.default_rng(3)
        pulse = PhrasePulse()
        self.assertEqual(self.feed(pulse, np.zeros(16*16000, dtype='f')), [])
        self.assertEqual(self.feed(pulse, rng.normal(0, .1, 16*16000).astype('f')), [])

    def test_recurring_attacks_and_loss_of_evidence(self):
        rng = np.random.default_rng(99)
        for length in (3200, 4800):
            pulse = PhrasePulse()
            phrase = np.zeros(length*16, dtype='f')
            for i in range(8):
                start = i*len(phrase)//8
                phrase[start:start+640] = rng.normal(0, .08, 640)
            phrase[1600:3200] = rng.normal(0, .3, 1600)
            pcm = np.tile(phrase, 6)
            self.assertEqual(self.feed(pulse, pcm), [length])
            self.assertEqual(self.feed(pulse, np.zeros_like(pcm)), [0])


if __name__ == '__main__':
    unittest.main()
