"""File metadata, the bounded Rust worker bridge, and mounted volume discovery."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from queue import SimpleQueue
import re
import subprocess
import threading
from urllib.parse import unquote_to_bytes

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / 'matrix-engine'
if not ENGINE.exists():
    ENGINE = ROOT / 'engine/target/release/matrix-engine'
APP_ID = 'io.local.MatrixFiles'
HOME = Path.home()
CONFIG = Path(GLib.get_user_config_dir()) / 'matrix-files/settings.json'


def prefs():
    try:
        data = json.loads(CONFIG.read_text())
        if isinstance(data, dict) and isinstance(data.get("bookmarks", []), list):
            return data
    except (ValueError, OSError):
        pass
    return {}


def save(data):
    CONFIG.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    GLib.file_set_contents(str(CONFIG), json.dumps(data, ensure_ascii=True).encode())


def size(n):
    return GLib.format_size_full(max(0, int(n)), GLib.FormatSizeFlags.IEC_UNITS)


def file_uri(path):
    return Path(path).as_uri()


def local(uri):
    if not uri.startswith('file:///'):
        raise ValueError('This action requires a local folder.')
    return Path(os.fsdecode(unquote_to_bytes(uri[7:])))


def display(path):
    return os.fsencode(path).decode('utf8', 'replace')


def title(path):
    return 'Home' if path == HOME else display(path.name) or 'File System'


@dataclass(frozen=True)
class Location:
    kind: str
    path: Path
    query: str = ''

    @property
    def label(self):
        return {'disks': 'Disks', 'usage': 'Disk Usage', 'search': 'Search'}.get(self.kind, title(self.path))


class Item(GObject.Object):

    def __init__(self, obj):
        super().__init__()
        self.uri = obj['uri']
        self.name = obj['name']
        self.dir = obj['dir']
        self.link = obj['link']
        self.size = obj['size']
        self.mtime = obj['mtime']

    @property
    def path(self):
        return local(self.uri)


class Job:
    """Drain JSON off the GUI thread. Backpressure bounds pending GTK callbacks."""
    def __init__(self, args, callback):
        self.callback = callback
        self.stop = threading.Event()
        self.slots = threading.BoundedSemaphore(4)
        self.process = None
        self.args = [str(ENGINE), *args]
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self):
        self.stop.set()
        if self.process is not None and self.process.poll() is None:
            self.process.kill()

    def _dispatch(self, obj):
        try:
            if not self.stop.is_set():
                self.callback(obj)
        finally:
            self.slots.release()
        return False

    def _send(self, obj):
        self.slots.acquire()
        if self.stop.is_set():
            self.slots.release()
            return
        GLib.idle_add(self._dispatch, obj)

    def _run(self):
        try:
            with subprocess.Popen(self.args, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL) as proc:
                self.process = proc
                if self.stop.is_set():
                    proc.kill()
                    return
                complete = False
                try:
                    for line in proc.stdout:
                        if self.stop.is_set():
                            return
                        obj = json.loads(line)
                        self._send(obj)
                        if obj['type'] in ('done', 'usage', 'error'):
                            complete = True
                finally:
                    if not complete and proc.poll() is None:
                        proc.kill()
                if not complete:
                    self._send({'type': 'error', 'message': 'The file engine stopped unexpectedly.'})
        except (ValueError, KeyError, OSError) as exc:
            self._send({'type': 'error', 'message': str(exc)})


class UsageSession(Job):
    """Keep one Rust scan open. Only the most recent navigation may update GTK."""
    def __init__(self, root, callback):
        self.root = root
        self.ready = False
        self.pending = True
        self.version = 0
        self.requests = SimpleQueue()
        self.receive = callback
        super().__init__(['usage-session', root], self._deliver)

    def cancel(self):
        super().cancel()
        self.requests.put(None)  # Wake an idle worker so it can reap the child.

    def detach(self):
        """Discard a queued reply without destroying a completed scan."""
        self.pending = False
        self.version += 1

    def query(self, path):
        self.pending = True
        self.version += 1
        self.requests.put((self.version, file_uri(path)))

    def _deliver(self, event):
        version, obj = event
        if version is None:
            # A dead session cannot answer any queued request. Only retry
            # while still showing a pending folder from this session.
            self.ready = False
            if not self.pending:
                return
        elif version != self.version:
            return
        self.pending = obj['type'] == 'progress'
        if obj['type'] == 'usage':
            self.ready = obj.get('indexed', self.ready)
        self.receive(obj)

    def _run(self):
        version = 0
        try:
            with subprocess.Popen(self.args, stdout=subprocess.PIPE, stdin=subprocess.PIPE) as proc:
                self.process = proc
                try:
                    while not self.stop.is_set():
                        line = proc.stdout.readline()
                        if not line:
                            raise OSError('The disk usage engine stopped unexpectedly.')
                        obj = json.loads(line)
                        kind = obj['type']
                        if kind not in ('usage', 'progress', 'error', 'miss'):
                            raise ValueError('Unexpected disk usage result.')
                        self._send((None if kind == 'error' else version, obj))
                        if kind == 'progress':
                            continue
                        if kind == 'error' or (kind == 'usage' and not obj.get('indexed', True)):
                            return
                        # The first answer covers the root. Later requests are
                        # served from RAM, even if the user navigates quickly.
                        while True:
                            request = self.requests.get()
                            if request is None:
                                return
                            version, uri = request
                            if version == self.version:
                                break
                        proc.stdin.write(uri.encode('ascii') + b'\n')
                        proc.stdin.flush()
                finally:
                    if proc.poll() is None:
                        proc.kill()
        except (ValueError, KeyError, OSError) as exc:
            # An evicted snapshot is not a failed folder. Try a fresh scan
            # once. Errors during that initial scan are shown to the user.
            obj = {'type': 'miss'} if version else {'type': 'error', 'message': str(exc)}
            self._send((None, obj))


def mount_table():
    """Read only mount metadata. Do not probe unknown filesystem roots."""
    with open('/proc/self/mountinfo', encoding='utf-8', errors='surrogateescape') as table:
        for line in table:
            head, sep, tail = line.partition(' - ')
            fields, details = head.split(), tail.split()
            if not sep or len(fields) < 6 or len(details) < 2:
                continue
            path = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), fields[4])
            yield path, details[0], details[1], fields[2], fields[5].split(',')


def protected_roots():
    roots = {HOME / '.local/share/quietguard/.decoys',
             Path(GLib.get_user_data_dir()) / 'quietguard/.decoys'}
    try:
        roots.update(Path(path) for path, fs, *_ in mount_table() if fs == 'fuse.quietguard')
    except OSError:
        # Without the mount table the worker cannot safely traverse any tree.
        return {Path('/')}
    return roots


def protected(path, roots=None, *, tree=False):
    """Block protected locations before adding monitors or invoking GIO.

    Resolve shortcuts component by component. realpath() would already have
    looked inside the target before we could check it.
    """
    if roots is None:
        roots = protected_roots()
    path = Path(path)
    if not path.is_absolute() or Path('/') in roots:
        return True
    pending = list(reversed(path.parts[1:]))
    resolved = Path('/')
    links = 0
    while pending:
        name = pending.pop()
        if name == '..':
            resolved = resolved.parent
            continue
        resolved = resolved / name
        if resolved in roots:
            return True
        try:
            target = Path(os.readlink(resolved))
        except OSError:
            continue
        links += 1
        if links > 40:
            return True
        resolved = resolved.parent
        pending.extend(reversed(target.parts))
    return tree and any(root.is_relative_to(resolved) for root in roots)


def storage_mounts(labels, *, sidebar=False):
    """Select actual local storage, not virtual volumes or stale GIO entries."""
    # Prefer a shorter mount path when the same drive has multiple subvolumes.
    # Never query statvfs for unknown, hidden, loop, or protected mounts.
    rows = sorted(mount_table(), key=lambda row: len(row[0]))
    private = {Path(path) for path, fs, *_ in rows if fs == 'fuse.quietguard'}
    seen = set()
    for path, fs, device, devnum, options in rows:
        if device.startswith(('/dev/loop', '/dev/zram')) or any(Path(path).is_relative_to(p) for p in private):
            continue
        if any(part.startswith('.') for part in Path(path).parts):
            continue
        if path != '/' and not (device.startswith('/dev/') and
                (path in labels or path in ('/home', '/data', '/mnt', '/media', '/var', '/srv') or
                 path.startswith(('/mnt/', '/media/', '/run/media/', '/data/')))):
            continue
        if sidebar:
            if path not in labels or path == '/':
                continue
        elif fs == 'iso9660' or (fs == 'udf' and 'ro' in options):
            continue
        identity = device if fs == 'btrfs' else devnum
        if identity not in seen:
            seen.add(identity)
            yield path, fs, device


def mounts(labels):
    """Return local user volumes, deduplicating shared Linux superblocks."""
    volumes = []
    for path, fs, device in storage_mounts(labels):
        try:
            stat = os.statvfs(path)
        except OSError:
            continue
        if not stat.f_blocks:
            continue
        name = 'Local Disk' if path == '/' else labels.get(path) or Path(path).name
        volumes.append(dict(path=Path(path), name=name, device=device, fs=fs,
                            total=stat.f_blocks * stat.f_frsize, free=stat.f_bavail * stat.f_frsize,
                            readonly=bool(stat.f_flag & os.ST_RDONLY)))
    return volumes
