"""Session-only QuietGuard alerts for Matrix Full. Never open watched files."""
from collections import deque
import ctypes
import os
from pathlib import Path
import select
import stat
import struct
import sys
import time

# linux/inotify.h
OPEN, CHANGE = 0x20, 0x02 | 0x04 | 0x08 | 0x100
REPLACE = 0x40 | 0x80 | 0x200
LOST, OVERFLOW = 0x400 | 0x800 | 0x2000 | 0x8000, 0x4000
DIRECTORY, ONLY_DIR, NO_FOLLOW = 0x40000000, 0x01000000, 0x02000000
HEADER = struct.Struct('iIII')
SAMPLES = {'.trackerignore': b'', 'Invoices.csv': b'No,Date,Amount\n504,2025-06-26,305.20\n',
           'Accounts.csv': b'Service,User\nWorkspace,sample@example.invalid\n'}


def directory(data):
    path = data
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Invalid data directory')
    for component in ('quietguard', '.decoys', 'matrix'):
        path /= component
        path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or path.is_mount()):
            raise ValueError('Unsafe QuietGuard directory')
    return path


def check_file(folder, name, content):
    # Never truncate an existing file or follow a replacement link.
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=folder)
    except FileExistsError:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                    or os.read(fd, len(content)+1) != content):
                raise ValueError('QuietGuard sample changed')
        finally:
            os.close(fd)
    else:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(content)


class Monitor:
    def __init__(self, data, places):
        self.last = {}
        self.history = {}
        self.api = ctypes.CDLL(None, use_errno=True)
        self.fd = self.api.inotify_init1(os.O_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), 'Cannot start file monitoring')
        try:
            path = directory(data)
            folder = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                if not set(os.listdir(folder)) <= SAMPLES.keys():
                    raise ValueError('Unexpected files in QuietGuard directory')
                for name, contents in SAMPLES.items():
                    check_file(folder, name, contents)
                self.bait = self.watch(f'/proc/self/fd/{folder}', OPEN | CHANGE)
            finally:
                os.close(folder)
            for place in set(places):
                if place != Path.home() and place.is_dir() and not place.is_symlink():
                    wd = self.watch(place, NO_FOLLOW)
                    if wd != self.bait:
                        self.history[wd] = deque(maxlen=25)
        except BaseException:
            os.close(self.fd)
            raise

    def watch(self, path, extra):
        wd = self.api.inotify_add_watch(self.fd, os.fsencode(path),
                                        ONLY_DIR | 0xc00 | REPLACE | extra)
        if wd < 0:
            raise OSError(ctypes.get_errno(), 'Cannot watch folder')
        return wd

    def emit(self, event, now):
        if now - self.last.get(event, -600) >= 60:
            print(event, flush=True)
            self.last[event] = now

    def process(self, buf, now):
        offset = 0
        while offset < len(buf):
            wd, mask, _, size = HEADER.unpack_from(buf, offset)
            offset += HEADER.size
            name = buf[offset:offset+size].split(b'\0', 1)[0]
            offset += size
            if mask & OVERFLOW:
                self.emit('overflow', now)
            elif mask & LOST:
                raise RuntimeError('A watched directory is no longer available')
            elif name and not mask & DIRECTORY:
                if wd == self.bait and name != b'.trackerignore':
                    self.emit('changed' if mask & (CHANGE | REPLACE) else 'opened', now)
                elif wd in self.history and mask & REPLACE:
                    events = self.history[wd]
                    events.append(now)
                    if len(events) == 25 and now - events[0] < 8:
                        self.emit('burst', now)

    def run(self):
        # Shell owns the write end. Lock, disable and logout close it.
        try:
            print('ready', flush=True)
            while True:
                readers = select.select([0, self.fd], [], [])[0]
                if 0 in readers:
                    return
                self.process(os.read(self.fd, 65536), time.monotonic())
        finally:
            os.close(self.fd)


if __name__ == '__main__':
    os.umask(0o077)
    if os.getuid() == 0 or len(sys.argv) < 2:
        sys.exit(2)
    Monitor(Path(sys.argv[1]), map(Path, sys.argv[2:])).run()
