# SPDX-License-Identifier: GPL-2.0-or-later
"""Explicit, single-shot captures. Never claim success until the PNG is saved."""
from datetime import datetime
from pathlib import Path
import shutil
import tempfile

from gi.repository import Gdk, Gio, GLib


def available(app):
    return not app.layer or bool(shutil.which('grim'))


def capture(app, done):
    # Work on the current display only on an explicit request. On Wayland
    # the compositor controls whether grim is allowed to capture the output.
    pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or GLib.get_home_dir()
    folder = Path(pictures) / 'Screenshots'
    path = None

    def finish(success):
        if not success and path:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        done('Screenshot taken' if success else 'Screenshot failed',
             'Saved to Screenshots' if success else 'Check display access or storage')

    def saved(source, result):
        try:
            success = source.wait_check_finish(result) if app.layer else source.save_to_stream_finish(result)
            if not app.layer:
                stream.close(None)
            success = success and path.stat().st_size > 0
        except (GLib.Error, OSError):
            success = False
        finish(success)

    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        prefix = datetime.now().strftime('Screenshot %Y-%m-%d %H-%M-%S ')
        fd, name = tempfile.mkstemp(prefix=prefix, suffix='.png', dir=folder)
        path = Path(name)
        if app.layer:
            launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDERR_SILENCE)
            launcher.take_stdout_fd(fd)
            proc = launcher.spawnv(['grim', '-t', 'png', '-'])
            proc.wait_check_async(None, saved)
        else:
            stream = Gio.UnixOutputStream.new(fd, True)
            g = app.monitor.get_geometry()
            image = Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(), g.x, g.y, g.width, g.height)
            if not image:
                stream.close(None)
                finish(False)
                return
            image.save_to_streamv_async(stream, 'png', [], [], None, saved)
    except (GLib.Error, OSError):
        finish(False)
