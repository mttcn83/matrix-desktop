"""Local Matrix Files mutations. Call run() on a worker, never the GTK thread."""

import ctypes
import errno
import os
import shutil
import stat
import tempfile
from collections.abc import Callable
from urllib.parse import unquote_to_bytes, urlsplit

from gi.repository import Gio, GLib
from core import protected, protected_roots


# Linux renameat2 prevents the check-then-rename race, even across processes.
_AT_FDCWD = -100
_RENAME_NOREPLACE = 1
_renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
_renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint)
_renameat2.restype = ctypes.c_int


def _rename(src: str, dest: str) -> None:
    if _renameat2(_AT_FDCWD, os.fsencode(src), _AT_FDCWD, os.fsencode(dest),
                  _RENAME_NOREPLACE):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), dest)


def _local(uri: str) -> str:
    if not isinstance(uri, str) or any(c in uri for c in ('?', '#', '\x00', '\r', '\n', '\t')):
        raise ValueError('Expected a local file URI.')
    parts = urlsplit(uri)
    if parts.scheme != 'file' or parts.netloc.lower() not in ('', 'localhost'):
        raise ValueError('This action requires a local file.')
    if any(p in (b'.', b'..') for p in unquote_to_bytes(parts.path).split(b'/')):
        raise ValueError('Folder paths must be absolute and normalized.')
    path = Gio.File.new_for_uri(uri).get_path()
    if not path or not os.path.isabs(path):
        raise ValueError('Invalid local file URI.')
    return path


def _display(path: str) -> str:
    return os.fsencode(os.path.basename(path)).decode('utf-8', 'replace')


def _free(dest: str) -> None:
    # A broken symlink still occupies a name.
    if os.path.lexists(dest):
        raise FileExistsError(f'“{_display(dest)}” already exists. Choose another name.')


def _duplicate(parent: str, basename: str, directory: bool, reserved: set[str], cancel, roots) -> str:
    stem, ext = (basename, '') if directory else os.path.splitext(basename)
    limit = os.pathconf(parent, 'PC_NAME_MAX')
    if limit < 1:
        limit = 255
    if len(os.fsencode(ext)) > limit - 24:
        stem, ext = basename, ''
    number = 1
    while True:
        cancel.set_error_if_cancelled()
        suffix = (' (copy)' if number == 1 else f' (copy {number})') + ext
        while len(os.fsencode(stem + suffix)) > limit and stem:
            stem = stem[:-1]
        dest = os.path.join(parent, stem + suffix)
        if dest not in reserved and not protected(dest, roots) and not os.path.lexists(dest):
            return dest
        number += 1


def _plan(op, sources, target, name, cancel):
    roots = protected_roots()
    def check(path, *, tree=False):
        if protected(path, roots, tree=tree):
            raise ValueError('This location is protected by QuietGuard.')
    creating = op in ('mkdir', 'touch')
    if op not in ('copy', 'move', 'rename', 'trash', 'mkdir', 'touch'):
        raise ValueError('Unknown file action.')
    if (creating and sources) or (not creating and not sources) or (op == 'rename' and len(sources) != 1):
        raise ValueError(f'Invalid number of files for {op}.')
    if creating or op == 'rename':
        if (not isinstance(name, str) or not name.strip() or
                name in ('.', '..') or '/' in name or '\x00' in name):
            raise ValueError('Enter one file or folder name without slashes.')
    if creating or op in ('copy', 'move'):
        folder = _local(target)
        check(folder)
        if not os.path.isdir(folder):
            raise NotADirectoryError('The destination is not a folder.')
        if creating:
            dest = os.path.join(folder, name)
            check(dest)
            _free(dest)
            return [(None, dest, None)]
        real_folder = os.path.realpath(folder, strict=True)

    # Preflight the entire selection so ordinary conflicts never leave a partial batch.
    plan, seen, reserved, parents = [], set(), set(), {}
    for uri in sources:
        cancel.set_error_if_cancelled()
        src = _local(uri)
        check(src, tree=True)
        parent, base = os.path.split(src)
        if not base:
            raise ValueError('The filesystem root cannot be selected.')
        if parent not in parents:
            parents[parent] = os.path.realpath(parent, strict=True)
        real_parent = parents[parent]
        path = os.path.join(real_parent, base)  # never resolve the final symlink
        if path in seen:
            raise ValueError('The same item was selected twice.')
        seen.add(path)
        snapshot = os.lstat(src)
        identity = snapshot.st_dev, snapshot.st_ino
        directory = stat.S_ISDIR(snapshot.st_mode)
        if op == 'trash':
            plan.append((src, None, identity))
            continue
        if op == 'rename':
            dest = os.path.join(parent, name)
        elif real_parent == real_folder or os.path.samefile(real_parent, real_folder):
            if op == 'move':
                plan.append((src, src, identity))
                continue
            dest = _duplicate(folder, base, directory, reserved, cancel, roots)
        else:
            if directory and os.path.commonpath((path, real_folder)) == path:
                raise ValueError(f'Cannot {op} “{_display(src)}” into itself.')
            dest = os.path.join(folder, base)
        if src != dest:
            check(dest)
            _free(dest)
        if dest in reserved:
            raise FileExistsError(f'Two selected items are named “{_display(dest)}”.')
        reserved.add(dest)
        plan.append((src, dest, identity))
    for path in seen:
        cancel.set_error_if_cancelled()
        parent = os.path.dirname(path)
        while parent != '/':
            if parent in seen:
                raise ValueError('Select the folder or its contents separately.')
            parent = os.path.dirname(parent)
    return plan


def _signature(s):
    return s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _check_mounts(path):
    # A nested bind mount can share the same st_dev as its parent. A
    # cross-volume directory move must never remove files on such a mount.
    prefix = os.fsencode(os.path.realpath(path, strict=True))
    for char in (b'\\', b' ', b'\t', b'\n'):
        prefix = prefix.replace(char, b'\\%03o' % char[0])
    with open('/proc/self/mountinfo', 'rb') as mounts:
        for entry in mounts:
            mount = entry.split(b' ', 5)[4]
            if mount == prefix or mount.startswith(prefix + b'/'):
                raise ValueError('Cannot move a mounted drive or a folder containing one.')


def _copy_tree(src, dest, cancel, manifest):
    # Keep the incomplete copy private. Refuse a bind mount into the staging
    # folder, directory loops and device files. Never descend into symlinks.
    staging = os.stat(os.path.dirname(dest))
    ancestors = {(staging.st_dev, staging.st_ino)}
    links = {}
    origin = os.lstat(src)
    if manifest is not None and stat.S_ISDIR(origin.st_mode):
        _check_mounts(src)
    pending = [(src, dest, None)]
    while pending:
        cancel.set_error_if_cancelled()
        old, new, post = pending.pop()
        info = os.lstat(old)
        identity = info.st_dev, info.st_ino
        if post is not None:
            if _signature(info) != post:
                raise RuntimeError(f'“{_display(old)}” changed during the copy.')
            ancestors.remove(identity)
            try:
                shutil.copystat(old, new, follow_symlinks=False)
            except OSError as e:
                if e.errno not in (errno.ENOTSUP, errno.EPERM):
                    raise
            continue
        if manifest is not None:
            if info.st_dev != origin.st_dev:
                raise ValueError('A mounted drive was encountered during the move.')
            manifest[old] = _signature(info)
        if stat.S_ISDIR(info.st_mode):
            if identity in ancestors:
                raise ValueError('Cannot copy a folder into itself or follow a mount loop.')
            ancestors.add(identity)
            os.mkdir(new)
            pending.append((old, new, _signature(info)))
            with os.scandir(old) as entries:
                for entry in entries:
                    cancel.set_error_if_cancelled()
                    pending.append((entry.path, os.path.join(new, entry.name), None))
        elif stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            linked = False
            if identity in links:
                try:
                    os.link(links[identity], new)
                    linked = True
                except OSError as e:
                    # Removable filesystems like exFAT can lack hard links.
                    if e.errno not in (errno.ENOTSUP, errno.EPERM, errno.EMLINK):
                        raise
            if not linked:
                Gio.File.new_for_path(old).copy(Gio.File.new_for_path(new),
                                                Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, cancel)
                if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
                    links[identity] = new
            if _signature(os.lstat(old)) != _signature(info):
                raise RuntimeError(f'“{_display(old)}” changed during the copy.')
        else:
            raise ValueError(f'Cannot copy special file “{_display(old)}”.')


def _remove_originals(manifest):
    # Only for a cross-volume move after the complete copy has been published.
    # Never rmtree the source. New entries must survive, even on a busy drive.
    def verify(path, signature, final=False):
        actual = _signature(os.lstat(path))
        # Removing a child changes its parent's size and timestamps. Unlinking
        # one hardlink changes ctime on the remaining names.
        fields = 3 if final and stat.S_ISDIR(signature[2]) else 5 if final else 6
        if actual[:fields] != signature[:fields]:
            raise RuntimeError(f'“{_display(path)}” changed during the move.')

    for path, signature in manifest.items():
        verify(path, signature)
    for path, signature in reversed(manifest.items()):
        verify(path, signature, final=True)
        if stat.S_ISDIR(signature[2]):
            os.rmdir(path)
        else:
            os.unlink(path)


def _transfer(src, dest, move, cancel):
    if move:
        try:
            _rename(src, dest)
            return
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise

    manifest = {} if move else None
    with tempfile.TemporaryDirectory(dir=os.path.dirname(dest), prefix='.matrix-') as stage:
        payload = os.path.join(stage, 'item')
        _copy_tree(src, payload, cancel, manifest)
        cancel.set_error_if_cancelled()
        _rename(payload, dest)
    if move:
        try:
            _remove_originals(manifest)
        except (OSError, RuntimeError) as e:
            raise RuntimeError(f'Copied “{_display(dest)}”, but some originals remain. {e}') from e


def run(op: str, sources: list[str], target: str | None = None, name: str | None = None,
        cancellable: Gio.Cancellable | None = None,
        progress: Callable[[int, int, str], None] | None = None) -> list[str]:
    """Run a local operation, returning destination URIs (none for trash).

    Progress receives (completed, total, basename) on this worker. Cancel before
    committing an item or between items. A finished item is never rolled back.
    """
    cancel = cancellable or Gio.Cancellable()
    cancel.set_error_if_cancelled()
    plan = _plan(op, sources, target, name, cancel)
    results = []
    for index, (src, dest, identity) in enumerate(plan):
        label = _display(src or dest)
        try:
            if progress and index == 0:
                progress(0, len(plan), label)
            cancel.set_error_if_cancelled()
            # A previous item may have taken minutes to transfer. Do not
            # move or trash a replacement that now occupies the same path.
            if src:
                current = os.lstat(src)
                if (current.st_dev, current.st_ino) != identity:
                    raise RuntimeError(f'“{label}” was replaced. Select it again to continue.')
            if op == 'trash':
                Gio.File.new_for_path(src).trash(cancel)
            else:
                out = Gio.File.new_for_path(dest)
                if op == 'touch':
                    out.create(Gio.FileCreateFlags.NONE, cancel).close(None)
                elif op == 'mkdir':
                    out.make_directory(cancel)
                elif src != dest:
                    _transfer(src, dest, op != 'copy', cancel)
                results.append(out.get_uri())
        except (GLib.Error, OSError, RuntimeError, ValueError) as e:
            if index == 0:
                raise
            detail = e.message if isinstance(e, GLib.Error) else str(e)
            raise RuntimeError(f'Completed {index} of {len(plan)}. “{label}” failed. {detail}') from e
        if progress:
            progress(index + 1, len(plan), label)
    return results
