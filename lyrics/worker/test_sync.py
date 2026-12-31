"""Integration tests for the installed wrapper. Speech and silence only."""

import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
import wave


DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
RUNTIME = Path(os.environ.get("MATRIX_PICO_RUNTIME") or DATA / "tubes-matrix/pico").resolve()
SYNC = RUNTIME / "sync"
TEXT = "The blue folder is on the desk.\nThe second light is blinking now.\n"


class LocalAlignment(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory(prefix="matrix check ")
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.env = dict(HOME=str(self.root), TMPDIR=str(self.root), LANG="C.UTF-8",
                        PATH="/usr/bin:/bin")
        self.audio = self.root / "speech sample.wav"
        self.words = self.root / "words.txt"
        self.output = self.root / "output.lrc"
        self.words.write_text(TEXT, encoding="utf-8")
        self.output.write_text("original", encoding="utf-8")
        subprocess.run(["espeak-ng", "-v", "en-us", "-s", "150", "-w", self.audio,
                        "-f", self.words], check=True, env=self.env, cwd=self.root)

    def invoke(self, success, worker=SYNC):
        original = self.output.read_bytes()
        proc = subprocess.run([worker, self.audio, self.words, self.output],
                              capture_output=True, text=True, timeout=30,
                              env=self.env, cwd=self.root)
        self.assertEqual(proc.stdout, "")
        self.assertEqual(proc.returncode, 0 if success else 1, proc.stderr)
        if success:
            self.assertEqual(proc.stderr, "")
        else:
            self.assertTrue(proc.stderr)
            self.assertEqual(self.output.read_bytes(), original)
        return proc.stderr

    def test_speech(self):
        self.invoke(True)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        timed = re.findall(r"^\[00:(\d\d\.\d\d)\](.*)$", self.output.read_text(), re.M)
        self.assertEqual([s for _, s in timed], TEXT.splitlines())
        self.assertLess(float(timed[0][0]), 0.5)
        self.assertTrue(1.5 < float(timed[1][0]) < 2.8)

    def shadow_install(self):
        # Simulate an interrupted upgrade without touching the real install.
        for name in ("run.py", "sync"):
            shutil.copy2(RUNTIME / name, self.root / name)
        (self.root / ".venv").symlink_to(RUNTIME / ".venv")
        legacy = self.root / "Pico-Scribe-Song/singing"
        legacy.mkdir(parents=True)
        (legacy / "__init__.py").write_text("raise AssertionError('unexpected import')")
        cpu = self.root / "Pico-Scribe-Song-CPU"
        shutil.copytree(RUNTIME / cpu.name / "singing", cpu / "singing")
        return cpu

    def test_missing_cpu_manifest_never_loads_legacy_worker(self):
        self.shadow_install()
        self.assertIn("Missing Pico Scribe Song CPU", self.invoke(False, self.root / "sync"))

    def test_corrupt_stage_never_runs(self):
        cpu = self.shadow_install()
        assets = cpu / "dist/song"
        assets.mkdir(parents=True)
        for original in (RUNTIME / cpu.name / "dist/song").iterdir():
            path = assets / original.name
            if path.name == "firstfast.weights":
                path.write_bytes(b"truncated")
            elif path.name.startswith("song-fast."):
                shutil.copy2(original, path)
            else:
                path.symlink_to(original)
        self.assertIn("Song stage checksum mismatch", self.invoke(False, self.root / "sync"))
        shutil.copytree(RUNTIME / "live", self.root / "live")
        proc = subprocess.run([self.root / ".venv/bin/python", "-IB", "-c",
                               "import sys; sys.path.insert(0, 'live'); import live; live.network()"],
                              capture_output=True, text=True, timeout=10,
                              env=self.env, cwd=self.root)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Song stage checksum mismatch", proc.stderr)

    def test_opposite_phase_across_decoder_blocks(self):
        # An inverted stereo channel would cancel the downmix. A rewind
        # and single-channel pass should preserve the original timing.
        self.invoke(True)
        reference = self.output.read_bytes()
        with wave.open(str(self.audio), "rb") as wav:
            rate = wav.getframerate()
            speech = wav.readframes(wav.getnframes())
        with wave.open(str(self.audio), "wb") as wav:
            wav.setparams((2, 2, rate, 0, "NONE", ""))
            wav.writeframes(b"".join(struct.pack("<hh", s, min(32767, -s))
                                     for s, in struct.iter_unpack("<h", speech)))
        self.invoke(True)
        self.assertEqual(self.output.read_bytes(), reference)

    def test_reject_unrelated_text(self):
        self.words.write_text("New plates have arrived at noon.\nBring them to the front door.")
        self.invoke(False)

    def test_reject_silent_audio(self):
        with wave.open(str(self.audio), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            wav.writeframes(bytes(64000))
        self.invoke(False)

    def test_reject_symlink(self):
        original = self.root / "protected"
        self.output.rename(original)
        self.output.symlink_to(original)
        self.invoke(False)
        self.assertTrue(self.output.is_symlink())

    def test_reject_remote(self):
        self.audio = "https://example.invalid/sample"
        self.invoke(False)

    def test_reject_input_link(self):
        link = self.root / "link.wav"
        link.symlink_to(self.audio)
        self.audio = link
        self.invoke(False)

    def test_preserve_source(self):
        self.output = self.words
        self.assertIn("separate LRC destination", self.invoke(False))


if __name__ == "__main__":
    unittest.main()
