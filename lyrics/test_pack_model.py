"""Exercise the CPU payload allowlist without downloading any weights."""

from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pack_model as pack


class PackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "source" / pack.WEIGHTS.parent
        self.data.mkdir(parents=True)
        self.dest = self.root / "stage"
        self.manifest = self.data / pack.WEIGHTS.name
        self.archive = self.root / "source.zip"
        self.assertEqual(len(pack.PAYLOAD), 8)
        small = {}
        for name in pack.PAYLOAD:
            content = name.encode("ascii")
            (self.data / name).write_bytes(content)
            small[name] = sha256(content).hexdigest()
        self.enterContext(patch.dict(pack.PAYLOAD, small))

    def write_archive(self):
        with zipfile.ZipFile(self.archive, "w") as archive:
            for path in self.data.iterdir():
                archive.write(path, pack.WEIGHTS.parent / path.name)
            archive.writestr(f"{pack.SONG}/singing/stages.py", b"untrusted code")
            archive.writestr("../outside", b"extra")

    def test_allowlisted_files_only(self):
        (self.data / "pico_ctc.so").write_bytes(b"untrusted library")
        self.write_archive()
        for source in (self.manifest, self.archive):
            with self.subTest(source=source):
                target = self.dest / source.name
                pack.copy_checkpoint(source, target)
                files = {p.relative_to(target) for p in target.rglob("*") if p.is_file()}
                self.assertEqual(files, {pack.WEIGHTS.parent / name for name in pack.PAYLOAD})
                self.assertFalse((target.parent / "outside").exists())

    def test_damaged_weight_is_rejected_atomically(self):
        (self.data / "secondfast.weights").write_bytes(b"wrong")
        self.write_archive()
        for source in (self.manifest, self.archive):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "secondfast.weights"):
                pack.stage(source, self.dest)
            self.assertEqual(list(self.dest.iterdir()), [])

    def test_duplicate_stage_in_zip(self):
        self.write_archive()
        with zipfile.ZipFile(self.archive, "a") as archive, self.assertWarns(UserWarning):
            archive.writestr(pack.WEIGHTS.as_posix(), b"duplicate")
        with self.assertRaisesRegex(ValueError, "Expected one"):
            pack.stage(self.archive, self.dest)

    def test_refuse_other_formats_and_incomplete_sets(self):
        (self.data / "fast4.ext.onnx").unlink()
        self.write_archive()
        for source in (self.manifest, self.archive, self.manifest.with_suffix(".zst")):
            with self.subTest(source=source), self.assertRaises(ValueError):
                pack.stage(source, self.dest)


if __name__ == "__main__":
    unittest.main()
