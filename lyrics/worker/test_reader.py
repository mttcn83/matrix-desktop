"""Black-box tests of Matrix's installed local reader with generated speech."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
import wave

from test_sync import RUNTIME, TEXT
NAME = "Speech test - Two sentences"

# Execute the real entrypoint under a Python audit hook. Fail the test even
# if the reader catches an attempted operation and returns its normal fallback.
GUARD = """
import os, runpy, sys
no_model = sys.argv.pop() == 'cold'
def audit(event, args):
    if event.startswith('socket.') or event == 'subprocess.Popen':
        os._exit(80)
    if no_model:
        if event == 'import' and args[0].split('.')[0] in ('singing', 'onnxruntime'):
            os._exit(81)
        if event == 'open' and str(args[0]).endswith(('.zst', '.onnx', '.weights', 'song-fast.json')):
            os._exit(82)
sys.addaudithook(audit)
runpy.run_path(sys.argv[1], run_name='__main__')
"""


class IslandReader(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix="island reader ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.music = self.home / "My Music"
        self.music.mkdir(parents=True)
        self.library = self.root / "share/tubes-matrix/lyrics"
        self.library.mkdir(parents=True)
        self.cache = self.root / "cache/tubes-matrix/cues"
        self.audio = self.music / (NAME + ".wav")
        self.env = dict(HOME=str(self.home), XDG_DATA_HOME=str(self.root / "share"),
                        XDG_CACHE_HOME=str(self.root / "cache"), PATH="/usr/bin:/bin",
                        LANG="C.UTF-8", TMPDIR=str(self.root))
        subprocess.run(["espeak-ng", "-v", "en-us", "-s", "150", "-w", self.audio, "--stdin"],
                       input=TEXT, text=True, check=True, cwd=self.root, env=self.env)

    def invoke(self, *, cold=False, expected=0, **params):
        request = dict(localName=NAME, music=str(self.music), audio=None, duration=4,
                       lines=TEXT.splitlines())
        request.update(params)
        command = [RUNTIME / ".venv/bin/python", "-IB", "-c", GUARD, RUNTIME / "reader.py",
                   "cold" if cold else "align"]
        result = subprocess.run(command, input=json.dumps(request), env=self.env, cwd=self.root,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertEqual(result.stderr, "")
        if expected:
            self.assertEqual(result.stdout, "")
            return None
        return json.loads(result.stdout)

    def test_browser_track_and_private_cache(self):
        times = self.invoke()
        self.assertEqual(len(times), 2)
        self.assertTrue(0 <= times[0] < 500 and 1500 < times[1] < 2800)
        file, = self.cache.iterdir()
        self.assertRegex(file.name, r"^[0-9a-f]{64}\.json$")
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(file.read_text()), times)
        self.assertEqual(self.invoke(cold=True), times)
        self.assertIsNone(self.invoke(duration=19, cold=True))
        self.invoke(lines=["New plates have arrived at noon.", "Bring them to the front door."],
                    expected=1)
        self.assertEqual(list(self.cache.iterdir()), [file])

    def test_replaced_recording_invalidates_cache(self):
        original = self.invoke()
        with wave.open(str(self.audio), "rb") as reader:
            params = reader.getparams()
            pcm = reader.readframes(reader.getnframes())
        with wave.open(str(self.audio), "wb") as writer:
            writer.setparams(params)
            writer.writeframes(bytes((params.framerate // 2) * params.sampwidth * params.nchannels))
            writer.writeframes(pcm)
        updated = self.invoke()
        self.assertEqual(len(list(self.cache.iterdir())), 2)
        self.assertAlmostEqual(updated[1] - original[1], 500, delta=150)

    def test_previous_model_cache_is_not_reused(self):
        info = self.audio.stat()
        legacy = ["song-v1", info.st_dev, info.st_ino, info.st_size,
                  info.st_mtime_ns, info.st_ctime_ns, 4, TEXT.rstrip()]
        key = sha256(json.dumps(legacy).encode()).hexdigest()
        self.cache.mkdir(mode=0o700, parents=True)
        (self.cache / (key + ".json")).write_text("[1, 2]")
        actual = self.invoke()
        self.assertTrue(1500 < actual[1] < 2800)
        self.assertEqual(self.invoke(cold=True), actual)

    def test_private_copy_and_explicit_playing_file(self):
        other = self.library / self.audio.name
        self.audio.rename(other)
        times = self.invoke()
        self.assertEqual(len(times), 2)
        self.assertEqual(self.invoke(audio=str(other), localName="Different title", cold=True),
                         times)

    def test_wrong_edition_does_not_hide_valid_music_copy(self):
        times = self.invoke()
        other = self.library / self.audio.name
        with wave.open(str(other), "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", ""))
            w.writeframes(bytes(16000))
        self.assertEqual(self.invoke(cold=True), times)
        self.assertIsNone(self.invoke(audio=str(other), cold=True))
        other.write_bytes(b"unreadable audio")
        self.assertEqual(self.invoke(cold=True), times)

    def test_missing_audio_symlinks_and_remote_urls(self):
        outside = self.root / "outside.wav"
        self.audio.rename(outside)
        self.assertIsNone(self.invoke(cold=True))
        self.assertIsNone(self.invoke(audio="https://example.invalid/stream.wav", cold=True))
        self.assertIsNone(self.invoke(audio=str(outside), cold=True))
        self.audio.symlink_to(outside)
        self.assertIsNone(self.invoke(cold=True))
        self.assertIsNone(self.invoke(audio=str(self.audio), cold=True))
        self.assertFalse(self.cache.exists())

    def test_cache_symlink_cannot_supply_or_receive_timings(self):
        original = self.invoke()
        file, = self.cache.iterdir()
        replacement = self.root / "protected"
        replacement.write_text("[1, 2]")
        file.unlink()
        file.symlink_to(replacement)
        self.assertEqual(self.invoke(), original)
        self.assertTrue(file.is_symlink())
        self.assertEqual(replacement.read_text(), "[1, 2]")

    def test_private_cache_cannot_be_redirected(self):
        other = self.root / "other"
        other.mkdir(mode=0o700)
        self.cache.parent.mkdir(parents=True)
        self.cache.symlink_to(other, target_is_directory=True)
        self.assertEqual(len(self.invoke()), 2)
        self.assertFalse(list(other.iterdir()))

    def test_invalid_requests_need_no_model(self):
        for params in (dict(localName="../track"), dict(lines=[]), dict(lines="words"),
                       dict(lines=["123"]), dict(lines=["two\nlines"]), dict(duration=-1),
                       dict(duration=3600), dict(lines=["a" * (96 * 1024 + 1)])):
            self.assertIsNone(self.invoke(cold=True, **params))
        self.invoke(cold=True, expected=1, lines=["a" * (384 * 1024)])
        self.assertFalse(self.cache.exists())

    def test_bad_cached_cues_are_recomputed(self):
        times = self.invoke()
        file, = self.cache.iterdir()
        file.write_text("[1000, 500]")
        self.assertEqual(self.invoke(), times)
        self.assertEqual(self.invoke(cold=True), times)


if __name__ == "__main__":
    unittest.main()
