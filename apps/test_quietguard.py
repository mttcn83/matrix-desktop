"""Run with python3 -IB apps/test_quietguard.py as a regular Linux user."""
import os
from pathlib import Path
import select
import stat
import subprocess
import sys
import tempfile
import unittest


HELPER = Path(__file__).resolve().with_name('quietguard.py')


@unittest.skipUnless(sys.platform == 'linux' and os.getuid() != 0,
                     'QuietGuard requires an unprivileged Linux session')
class QuietGuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.data = self.home / 'data'
        self.place = self.home / 'Documents'
        self.data.mkdir(mode=0o700)
        self.place.mkdir(mode=0o700)
        self.samples = self.data / 'quietguard' / '.decoys' / 'matrix'
        self.invoice = self.samples / 'Invoices.csv'

    def launch(self, *places):
        child = subprocess.Popen(
            [sys.executable, '-IB', HELPER, self.data, *places],
            cwd=self.home,
            env={'HOME': str(self.home), 'XDG_DATA_HOME': str(self.data)},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            bufsize=0)
        self.addCleanup(self.cleanup_child, child)
        return child

    @staticmethod
    def cleanup_child(child):
        if child.poll() is None:
            child.kill()
        child.communicate()

    def expect(self, child, message):
        self.assertTrue(select.select([child.stdout], [], [], 5)[0],
                        f'No {message} event from QuietGuard')
        self.assertEqual(child.stdout.readline(), message.encode() + b'\n')

    def stop(self, child):
        # communicate closes the shell's end of stdin, just like disabling
        # the feature. Any extra event or diagnostic fails the check.
        self.assertEqual(child.communicate(timeout=5), (b'', b''))
        self.assertEqual(child.returncode, 0)

    def initialize(self):
        child = self.launch()
        self.expect(child, 'ready')
        self.stop(child)

    def expect_refusal(self):
        child = self.launch()
        output, _ = child.communicate(timeout=5)
        self.assertNotEqual(child.returncode, 0)
        self.assertEqual(output, b'')

    def test_open_change_and_shutdown(self):
        self.initialize()
        child = self.launch()
        self.expect(child, 'ready')
        self.assertEqual(stat.S_IMODE(self.samples.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.invoice.stat().st_mode), 0o600)
        self.invoice.read_bytes()
        self.expect(child, 'opened')
        self.invoice.read_bytes()
        self.invoice.write_bytes(b'synthetic edit')
        self.expect(child, 'changed')
        self.stop(child)

    def test_marker_read_ignored_and_sample_rename_reported(self):
        child = self.launch()
        self.expect(child, 'ready')
        (self.samples / '.trackerignore').read_bytes()
        self.invoice.rename(self.samples / 'renamed.csv')
        self.expect(child, 'changed')
        self.stop(child)

    def test_burst_threshold_and_scope(self):
        ignored = self.home / 'Other'
        ignored.mkdir()
        link = self.home / 'Link'
        link.symlink_to(ignored)
        child = self.launch(self.place, self.place, self.home, link)
        self.expect(child, 'ready')
        for folder, count in [(self.home, 26), (ignored, 26), (self.place, 24)]:
            for i in range(count):
                item = folder / f'item-{i}'
                item.write_bytes(b'example')
                item.unlink()
        # All watches share one inotify stream. The open acts as an
        # ordering barrier so a premature burst fails without a sleep.
        self.invoice.read_bytes()
        self.expect(child, 'opened')
        for i in range(8):
            item = self.place / f'next-{i}'
            item.touch()
            item.unlink()
            if i == 0:
                self.expect(child, 'burst')
        # A second barrier also catches duplicate burst notifications.
        self.invoice.write_bytes(b'example')
        self.expect(child, 'changed')
        self.stop(child)

    def test_changed_file_preserved_on_restart(self):
        self.initialize()
        self.invoice.write_bytes(b'keep this data')
        self.expect_refusal()
        self.assertEqual(self.invoice.read_bytes(), b'keep this data')

    def test_sample_symlink_refused_even_with_matching_contents(self):
        self.initialize()
        contents = self.invoice.read_bytes()
        target = self.home / 'original'
        self.invoice.rename(target)
        self.invoice.symlink_to(target)
        self.expect_refusal()
        self.assertTrue(self.invoice.is_symlink())
        self.assertEqual(target.read_bytes(), contents)

    def test_directory_symlink_refused_before_creating_samples(self):
        (self.data / 'quietguard').symlink_to(self.place)
        self.expect_refusal()
        self.assertEqual(list(self.place.iterdir()), [])

    def test_linked_file_preserved(self):
        self.initialize()
        other = self.home / 'original'
        other.hardlink_to(self.invoice)
        contents = other.read_bytes()
        self.expect_refusal()
        self.assertTrue(other.samefile(self.invoice))
        self.assertEqual(other.read_bytes(), contents)

    def test_shared_directory_refused(self):
        folder = self.data / 'quietguard'
        folder.mkdir()
        folder.chmod(0o755)
        self.expect_refusal()
        self.assertEqual(list(folder.iterdir()), [])

    def test_unrelated_file_preserved(self):
        self.initialize()
        existing = self.samples / 'other.txt'
        existing.write_bytes(b'untouched')
        self.expect_refusal()
        self.assertEqual(existing.read_bytes(), b'untouched')


if __name__ == '__main__':
    unittest.main()
