"""Run `python3 -B -m unittest test_actions` from the application folder."""

import errno
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gi.repository import Gio, GLib

import actions
from actions import run


def uri(path):
    return Gio.File.new_for_path(os.fspath(path)).get_uri()


class FolderIntegration(unittest.TestCase):
    def test_foreign_service_is_left_to_its_owner(self):
        import reveal
        with tempfile.TemporaryDirectory() as d, mock.patch('reveal.GLib.get_user_data_dir', return_value=d):
            service = Path(d)/'dbus-1/services/org.freedesktop.FileManager1.service'
            service.parent.mkdir(parents=True)
            original = b'[D-BUS Service]\nName=org.freedesktop.FileManager1\n'
            service.write_bytes(original)
            app = mock.Mock()
            reveal.register(app)
            app.get_dbus_connection().register_object.assert_not_called()
            self.assertEqual(service.read_bytes(), original)

    def test_disabled_and_duplicate_special_folders(self):
        import app
        with tempfile.TemporaryDirectory() as d, mock.patch('app.HOME', Path(d)), \
                mock.patch('app.GLib.get_user_special_dir', side_effect=[d, d+'/shared', d+'/shared', None, None, None]):
            (Path(d)/'shared').mkdir()
            self.assertEqual([name for name, _, _ in app.special_dirs()], ['Home', 'Documents'])


class DiskDiscovery(unittest.TestCase):
    def test_only_genuine_visible_mounts_reach_the_sidebar(self):
        from core import storage_mounts, mounts
        table = [
            ('/media/drive', 'ext4', '/dev/sdb1', '8:17', ['rw']),
            ('/media/secret', 'fuse.quietguard', 'quietguard', '0:40', ['rw']),
            ('/media/.hidden', 'ext4', '/dev/sdb2', '8:18', ['rw']),
            ('/media/installer', 'iso9660', '/dev/loop0', '7:0', ['ro']),
            ('/media/virtual', 'tmpfs', 'tmpfs', '0:99', ['rw']),
        ]
        labels = {path: 'Suggested' for path, *_ in table}
        labels['/media/unmounted'] = 'Stale'
        with mock.patch('core.mount_table', return_value=table), mock.patch('os.statvfs') as stat:
            stat.return_value = mock.Mock(f_blocks=1, f_frsize=4096, f_bavail=0, f_flag=0)
            self.assertEqual(list(storage_mounts(labels, sidebar=True)), [table[0][:3]])
            self.assertEqual(len(mounts(labels)), 1)
            stat.assert_called_once_with('/media/drive')

    def test_mixed_installer_and_storage_mounts(self):
        from core import mounts

        table = (
            '1 0 0:1 /root / rw - btrfs /dev/nvme0n1p3 rw\n'
            '2 1 0:2 /home /home rw - btrfs /dev/nvme0n1p3 rw\n'
            r'3 1 8:1 / /run/media/user/Live\040USB ro,nosuid - iso9660 /dev/sda1 ro' '\n'
            '4 1 8:3 / /run/media/user/writable rw - ext4 /dev/sda3 rw\n'
            '5 1 7:0 / /mnt/image ro - iso9660 /dev/loop0 ro\n'
            '6 1 7:1 / /mnt/video ro - udf /dev/loop1 ro\n'
            '7 1 8:17 / /mnt/archive ro - ext4 /dev/sdb1 ro\n'
            '8 1 8:18 / /mnt/data rw - udf /dev/sdb2 rw\n'
        )
        labels = {'/run/media/user/Live USB': 'Installer', '/run/media/user/writable': 'Work'}
        with mock.patch('builtins.open', mock.mock_open(read_data=table)), \
                mock.patch('os.statvfs', return_value=mock.Mock(
                    f_blocks=100, f_frsize=4096, f_bavail=25, f_flag=0)):
            drives = mounts(labels)
        self.assertCountEqual([d['device'] for d in drives],
                              ['/dev/nvme0n1p3', '/dev/sda3', '/dev/sdb1', '/dev/sdb2'])
        self.assertEqual(next(d['name'] for d in drives if d['device'] == '/dev/sda3'), 'Work')


class FileActions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'dest'
        self.folder.mkdir()
        self.target = uri(self.folder)
        self.file = self.root / 'say #Hi? % +é.txt'
        self.file.write_text('matrix')

    def test_guard_stops_before_touching_nested_mount(self):
        from core import protected
        decoy = self.root/'safe'/'protected'
        alias = self.root/'shortcut'
        alias.symlink_to(decoy)
        with mock.patch('os.readlink', wraps=os.readlink) as probe, \
                mock.patch('actions.protected_roots', return_value={decoy}):
            self.assertTrue(protected(alias/'child', {decoy}))
            self.assertFalse(protected(self.root/'safe'/'neighbor', {decoy}))
            for src in [alias, decoy, decoy.parent]:
                with self.assertRaisesRegex(ValueError, 'QuietGuard'):
                    run('copy', [uri(src)], self.target)
            self.assertNotIn(mock.call(decoy), probe.call_args_list)

    def test_creation_and_rename(self):
        folder = run('mkdir', [], self.target, 'folder')[0]
        self.assertTrue((self.folder / 'folder').is_dir())
        file = run('touch', [], folder, '.cfg')[0]
        out = self.folder / 'folder' / 'middle'
        self.assertEqual(run('rename', [file], name='middle'), [uri(out)])
        self.assertEqual(out.read_text(), '')
        self.assertFalse((out.parent / '.cfg').exists())
        with self.assertRaises(FileExistsError):
            run('touch', [], folder, 'middle')
        self.assertEqual(run('rename', [uri(out)], name='middle'), [uri(out)])

    def test_invalid(self):
        for name in ('', '.', '..', 'a/b', 'x\x00y', '  '):
            with self.subTest(name=name), self.assertRaises(ValueError):
                run('rename', [uri(self.file)], name=name)
        for source in ('/tmp', 'smb://server/', 'file://elsewhere/tmp', 'file:///tmp/../etc',
                       'file:///', 'file:///broken%00name', 'file:///private?x'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                run('copy', [source], self.target)
        for op in ('trash', 'copy', 'move', 'rename', 'unknown'):
            with self.assertRaises(ValueError):
                run(op, [], self.target)
        with self.assertRaises(NotADirectoryError):
            run('touch', [], uri(self.file), 'hello')
        with self.assertRaises(FileNotFoundError):
            run('copy', [uri(self.root / 'gone')], self.target)
        self.assertEqual(self.file.read_text(), 'matrix')
        self.assertFalse(list(self.folder.iterdir()))

    def test_same_folder(self):
        for suffix in ('copy', 'copy 2'):
            duplicate = self.root / f'{self.file.stem} ({suffix}).txt'
            self.assertEqual(run('copy', [uri(self.file)], uri(self.root)), [uri(duplicate)])
            self.assertEqual(duplicate.read_text(), 'matrix')
        self.assertEqual(run('move', [uri(self.file)], uri(self.root)), [uri(self.file)])
        self.assertEqual(run('copy', [self.target], uri(self.root)), [uri(self.root / 'dest (copy)')])

    def test_long_names(self):
        name = 'é' * 125 + '.json'
        src = self.root / name
        src.write_text('data')
        new = run('copy', [uri(src)], uri(self.root))[0]
        out = Path(Gio.File.new_for_uri(new).get_path())
        self.assertTrue(out.name.endswith(' (copy).json'))
        self.assertEqual(out.read_text(), 'data')

    def test_copy_tree_and_move(self):
        base = self.root / 'src'
        base.mkdir()
        nested = base / 'nested'
        nested.mkdir()
        hidden = nested / '.entry'
        hidden.write_text('hidden')
        hidden.chmod(0o751)
        (nested / 'broken').symlink_to('missing')
        (nested / 'up').symlink_to(base)
        (nested / 'odd\udcfe').write_text('odd')
        os.utime(nested, (1000, 1001))
        self.assertEqual(run('copy', [uri(base)], self.target), [uri(self.folder / 'src')])
        copy = self.folder / 'src' / 'nested'
        self.assertEqual((copy / '.entry').read_text(), 'hidden')
        self.assertEqual((copy / '.entry').stat().st_mode & 0o777, 0o751)
        self.assertEqual((copy / 'broken').readlink(), Path('missing'))
        self.assertEqual((copy / 'up').readlink(), base)
        self.assertEqual((copy / 'odd\udcfe').read_text(), 'odd')
        self.assertEqual(copy.stat().st_mtime, 1001)
        self.assertEqual(run('move', [uri(nested)], self.target), [uri(self.folder / 'nested')])
        self.assertFalse(nested.exists())
        self.assertTrue((self.folder / 'nested' / 'up').is_symlink())

    def test_no_collision_in_batch(self):
        other = self.root / 'other'
        other.write_text('original')
        for dangling in (True, False):
            existing = self.folder / other.name
            if dangling:
                existing.symlink_to('nowhere')
            else:
                existing.write_text('untouched')
            for op in ('copy', 'move'):
                with self.assertRaises(FileExistsError):
                    run(op, [uri(self.file), uri(other)], self.target)
                self.assertFalse((self.folder / self.file.name).exists())
                self.assertTrue(self.file.exists())
                self.assertEqual(other.read_text(), 'original')
            self.assertTrue(existing.is_symlink() if dangling else existing.read_text() == 'untouched')
            existing.unlink()
        with self.assertRaises(FileExistsError):
            run('rename', [uri(self.file)], name='other')

    def test_conflict_after_preflight(self):
        for op in ('move', 'copy'):
            dest = self.folder / self.file.name
            with self.assertRaises(FileExistsError):
                run(op, [uri(self.file)], self.target, progress=lambda *_: dest.write_text('first'))
            self.assertEqual(dest.read_text(), 'first')
            self.assertEqual(self.file.read_text(), 'matrix')
            self.assertEqual(list(self.folder.iterdir()), [dest])
            dest.unlink()

    def test_batch_keeps_replacement_at_source(self):
        later = self.root / 'later'
        later.write_text('selected')
        saved = self.root / 'saved'

        def replace_after_first(done, total, name):
            if done == 1:
                later.rename(saved)
                later.write_text('replacement')

        with self.assertRaisesRegex(RuntimeError, 'Completed 1 of 2.*was replaced'):
            run('move', [uri(self.file), uri(later)], self.target, progress=replace_after_first)
        self.assertEqual((self.folder / self.file.name).read_text(), 'matrix')
        self.assertEqual(saved.read_text(), 'selected')
        self.assertEqual(later.read_text(), 'replacement')
        self.assertFalse((self.folder / 'later').exists())

    def test_self_recursion_and_overlapping_sources(self):
        child = self.folder / 'child'
        child.mkdir()
        alias = self.root / 'alias'
        alias.symlink_to(child)
        for op in ('copy', 'move'):
            for target in (child, alias, self.folder):
                with self.assertRaises(ValueError):
                    run(op, [self.target], uri(target))
            with self.assertRaises(ValueError):
                run(op, [self.target, uri(child)], uri(self.root))
        self.assertFalse(list(child.iterdir()))

    def test_partial_failure_and_cancellation(self):
        fifo = self.root / 'fifo'
        os.mkfifo(fifo)
        with self.assertRaisesRegex(RuntimeError, 'Completed 1 of 2'):
            run('copy', [uri(self.file), uri(fifo)], self.target)
        self.assertEqual(list(self.folder.iterdir()), [self.folder / self.file.name])
        c = Gio.Cancellable()
        c.cancel()
        with self.assertRaises(GLib.Error) as cm:
            run('move', [uri(self.file)], self.target, cancellable=c)
        self.assertTrue(cm.exception.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED))

    def test_cancel_before_publication(self):
        c = Gio.Cancellable()
        original = actions._copy_tree

        def cancel_after_copy(*args):
            original(*args)
            c.cancel()

        with mock.patch.object(actions, '_copy_tree', cancel_after_copy), self.assertRaises(GLib.Error):
            run('copy', [uri(self.file)], self.target, cancellable=c)
        self.assertEqual(self.file.read_text(), 'matrix')
        self.assertFalse(list(self.folder.iterdir()))

    def test_progress(self):
        b = self.root / 'b'
        b.write_text('two')
        events = []
        run('copy', [uri(self.file), uri(b)], self.target, progress=lambda *args: events.append(args))
        self.assertEqual(events, [(0, 2, self.file.name), (1, 2, self.file.name), (2, 2, 'b')])

    def test_cancel_between_items(self):
        b = self.root / 'b'
        b.write_text('two')
        c = Gio.Cancellable()

        def progress(done, total, name):
            if done == 1:
                c.cancel()

        with self.assertRaisesRegex(RuntimeError, 'Completed 1 of 2'):
            run('move', [uri(self.file), uri(b)], self.target, progress=progress, cancellable=c)
        self.assertEqual((self.folder / self.file.name).read_text(), 'matrix')
        self.assertEqual(b.read_text(), 'two')

    def test_bind_mount_protection(self):
        path = self.root / 'a b'
        path.mkdir()
        mount = os.fsencode(path).replace(b' ', b'\\040') + b'/nested'
        mounts = b'1 2 3:4 / ' + mount + b' ro - ext4 /dev/example ro\n'
        with mock.patch('builtins.open', mock.mock_open(read_data=mounts)):
            with self.assertRaisesRegex(ValueError, 'mounted drive'):
                actions._check_mounts(path)
            actions._check_mounts(self.folder)

    def test_cross_device_move(self):
        if not os.access('/dev/shm', os.W_OK) or self.root.stat().st_dev == os.stat('/dev/shm').st_dev:
            self.skipTest('requires a second writable filesystem')
        with tempfile.TemporaryDirectory(dir='/dev/shm') as drive:
            inner = self.folder / 'inner'
            inner.mkdir()
            (inner / 'one').write_text('a')
            os.link(inner / 'one', inner / 'two')
            (inner / 'link').symlink_to('missing')
            run('move', [self.target], uri(drive))
            out = Path(drive) / 'dest' / 'inner'
            self.assertEqual((out / 'one').read_text(), 'a')
            self.assertEqual((out / 'two').read_text(), 'a')
            self.assertTrue((out / 'one').samefile(out / 'two'))
            self.assertEqual((out / 'link').readlink(), Path('missing'))
            self.assertFalse(self.folder.exists())

    def test_changed_original_kept(self):
        original = actions._remove_originals
        rename = actions._rename

        def force_cross_device(src, dest):
            if src == str(self.file):
                raise OSError(errno.EXDEV, 'cross device')
            rename(src, dest)

        def change_before_delete(manifest):
            self.file.write_text('new contents')
            original(manifest)

        with mock.patch.object(actions, '_rename', force_cross_device), \
                mock.patch.object(actions, '_remove_originals', change_before_delete), \
                self.assertRaisesRegex(RuntimeError, 'originals remain'):
            run('move', [uri(self.file)], self.target)
        self.assertEqual(self.file.read_text(), 'new contents')
        self.assertEqual((self.folder / self.file.name).read_text(), 'matrix')

    def test_real_trash_in_disposable_home(self):
        # GLib caches the first XDG lookup. Use an isolated interpreter and home
        # on the same filesystem as the file so GIO selects this private trash.
        env = dict(os.environ, HOME=str(self.root), XDG_DATA_HOME=str(self.folder),
                   GIO_USE_VFS='local', DBUS_SESSION_BUS_ADDRESS='disabled:')
        script = """
from pathlib import Path
import os, sys
from gi.repository import GLib
from actions import run
assert Path(GLib.get_user_data_dir()) == Path(os.environ['XDG_DATA_HOME'])
assert run('trash', [sys.argv[1]]) == []
"""
        subprocess.run([sys.executable, '-B', '-c', script, uri(self.file)], env=env,
                       cwd=Path(__file__).parent, check=True)
        self.assertFalse(self.file.exists())
        self.assertEqual((self.folder / 'Trash' / 'files' / self.file.name).read_text(), 'matrix')
        self.assertEqual(len(list((self.folder / 'Trash' / 'info').iterdir())), 1)


class Clipboard(unittest.TestCase):
    """Exercise the GTK clipboard callbacks without a display or a real clipboard."""
    def setUp(self):
        import operations
        self.ops = operations
        self.uris = ['file:///one', 'file:///two']
        self.clip = mock.Mock()
        self.content = operations.provider(self.uris, cut=True)
        self.clip.get_content.return_value = self.content
        self.window = mock.Mock()
        self.window.get_clipboard.return_value = self.clip
        self.clip.read_value_finish.return_value.get_files.return_value = [
            Gio.File.new_for_uri(uri) for uri in self.uris]

    def paste(self, replacement=None):
        dest = Path('/folder')
        self.ops.FileActions.paste(self.window, dest)
        if replacement is not None:
            self.clip.get_content.return_value = replacement
        callback = self.clip.read_value_async.call_args.args[-1]
        callback(self.clip, mock.Mock())
        return dest

    def test_paste_moves_from_another_window(self):
        dest = self.paste()
        self.window.run_task.assert_called_once_with('move', self.uris, dest, cut=self.content)

    def test_external_files_only_copy(self):
        self.clip.get_content.return_value = None
        dest = self.paste()
        self.window.run_task.assert_called_once_with('copy', self.uris, dest)

    def test_changed_clipboard_is_preserved(self):
        self.paste(self.ops.provider(self.uris, cut=True))
        self.window.run_task.assert_not_called()
        self.ops.finish_cut(self.clip, self.content, 2)
        self.clip.set_content.assert_not_called()

    def test_cancel_then_retry_only_unfinished_items(self):
        self.ops.finish_cut(self.clip, self.content, 0)
        self.clip.set_content.assert_not_called()
        self.ops.finish_cut(self.clip, self.content, 1)
        retry = self.clip.set_content.call_args.args[0]
        self.assertEqual(retry.matrix_cut, (self.uris[1],))
        self.clip.get_content.return_value = retry
        self.ops.finish_cut(self.clip, retry, 1)
        self.clip.set_content.assert_called_with(None)


if __name__ == '__main__':
    unittest.main()
