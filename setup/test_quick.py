"""Check the actual tour windows from outside the piped installer and launcher."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import distribution as distro
import timing

import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, Gio, GLib, GLibUnix


def widgets(parent):
    for index in range(parent.get_child_count()):
        child = parent.get_child_at_index(index)
        if child is not None:
            yield child
            yield from widgets(child)


def press(label, expected, installer=None):
    # The outer test has a timeout. Wait for accessibility events between checks.
    while True:
        if installer and installer.poll() is not None:
            raise RuntimeError(f'Installer exited before the tour reached {label} (status {installer.returncode})')
        try:
            for app in widgets(Atspi.get_desktop(0)):
                if app.get_role() != Atspi.Role.FRAME or app.get_name() != 'Matrix Tour':
                    continue
                if not app.get_state_set().contains(Atspi.StateType.SHOWING):
                    continue
                children = list(widgets(app))
                if not expected.issubset({w.get_name() for w in children}):
                    continue
                for widget in children:
                    if widget.get_role() == Atspi.Role.BUTTON and widget.get_name() == label:
                        assert widget.do_action(0)
                        return
        except GLib.Error:
            # Accessible objects can disappear in a page transition.
            pass
        GLib.MainContext.default().iteration(True)


def main():
    run = Path(os.environ['RUN'])
    assert Path.cwd() == run and Path.home() == run/'home'
    assert os.environ['GSETTINGS_BACKEND'] == 'keyfile'
    assert os.environ['DBUS_SYSTEM_BUS_ADDRESS'] != os.environ['DBUS_SESSION_BUS_ADDRESS']
    data = Path(os.environ['XDG_DATA_HOME'])
    assert data == run/'share' and not (data/'matrix-tour').exists()
    # A nested session has no user service manager to start the registry.
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    address, = bus.call_sync('org.a11y.Bus', '/org/a11y/bus', 'org.a11y.Bus', 'GetAddress',
                             None, None, Gio.DBusCallFlags.NONE, 5000, None).unpack()
    os.environ['AT_SPI_BUS_ADDRESS'] = address
    # The registry lives in different lib and libexec directories across
    # distributions. Use the installed bus service, without session flags.
    service = GLib.KeyFile()
    service.load_from_file('/usr/share/dbus-1/accessibility-services/org.a11y.atspi.Registry.service',
                           GLib.KeyFileFlags.NONE)
    executable = shlex.split(service.get_string('D-BUS Service', 'Exec'))[0]
    with subprocess.Popen([executable]) as registry:
        try:
            subprocess.run(['gdbus', 'wait', '--address', address, '--timeout=5',
                            'org.a11y.atspi.Registry'], check=True)
            check_tour(data)
        finally:
            registry.terminate()


def check_tour(data):
    metadata = json.loads((Path(__file__).resolve().parents[1]/'desktop/tubes@local/metadata.json').read_text())
    series = metadata['version-name'].removeprefix('v').rsplit('.', 1)[0]
    welcome = 'Welcome to Matrix · ' + metadata['matrix-codenames'][series]
    profile = os.environ.get('MATRIX_PROFILE', 'full')
    assert profile in ('full', 'shell')
    Atspi.init()
    listener = Atspi.EventListener.new(lambda *_: None)
    for event in ('window', 'object:children-changed', 'object:state-changed:showing'):
        listener.register(event)
    handler = Gio.AppInfo.get_default_for_type('inode/directory', False)
    before = handler.get_id() if handler else None
    with subprocess.Popen(['bash'], stdin=subprocess.PIPE) as proc:
        proc.stdin.write(Path('local-install.sh').read_bytes())
        proc.stdin.close()
        # An early installer exit may be the last event in a headless session.
        # Wake the GTK loop immediately so failures keep their original cause.
        fd = os.pidfd_open(proc.pid)
        watch = GLibUnix.fd_add_full(GLib.PRIORITY_DEFAULT, fd, GLib.IOCondition.IN, lambda *_: True)
        try:
            press('Skip to settings', {welcome}, proc)
            press('Later', {'Matrix Settings', 'GNOME Settings', 'Log out…'}, proc)
        finally:
            GLib.source_remove(watch)
            os.close(fd)
        assert proc.wait(timeout=10) == 0
    assert not any(Path(os.environ['TMPDIR']).glob('tmp.*/Matrix'))
    for name in ('matrix-files/matrix-engine', 'matrix-tour/koi.py', 'backgrounds/Matrix/tubes-d.jxl',
                 'matrix-files/reveal.py', 'matrix-files/file_art.py', 'matrix-apps/quietguard.py',
                 'dbus-1/services/org.freedesktop.FileManager1.service',
                 'matrix-apps/clock.py', 'matrix-apps/notes.py', 'matrix-apps/common.py',
                 'applications/io.github.mttcn83.MatrixClock.desktop',
                 'applications/io.github.mttcn83.MatrixNotes.desktop'):
        assert (data/name).is_file() == (profile == 'full'), name
    assert (Path.home()/'.local/bin/picofetch').is_file() == (profile == 'full')
    record = Path(os.environ['XDG_STATE_HOME'])/'matrix-files/before-default/settings.json'
    if profile == 'full' and before:
        assert json.loads(record.read_text())['default'] == before
    else:
        assert not record.exists(), 'Setup saved a folder association it cannot restore'
    if profile == 'full':
        subprocess.run([Path.home()/'.local/bin/picofetch', '--help'], check=True, capture_output=True)
        listing = subprocess.check_output([data/'matrix-files/matrix-engine', 'list', data/'applications'])
        assert json.loads(listing.splitlines()[-1])['type'] == 'done'
    worker = data/'tubes-matrix/pico/native/playback.py'
    assert worker.is_file() == distro.timing_available(), worker
    runtime = data/'tubes-matrix/pico'
    assert not (runtime/'Pico-Scribe-Song').exists()
    if worker.is_file():
        timing.verify_payload(runtime)
        assert timing.installed_digest(runtime) == timing.DIGEST
    subprocess.run(['gio', 'launch', data/'applications/io.github.mttcn83.MatrixTour.desktop'], check=True)
    press('Take the tour', {welcome})
    press('Next', {'Inside the island', 'App icons', 'Matrix dock'})
    press('Next', {'Choose your shortcuts', 'Super opens', 'Matrix Launcher', 'GNOME Overview',
                   'Toggle fullscreen', 'Close window under pointer'})
    press('Next', {'Lyrics and timing', 'Use Pico Scribe Song', 'Find missing lyrics online'})
    if profile == 'full':
        press('Next', {'Explore Matrix Files'})
        press('Next', {'Meet PicoFetch'})
        press('Next', {'Notes, Clock and QuietGuard', 'Matrix Notes', 'Matrix Clock', 'QuietGuard alerts'})
    press('Next', {'Choose your wallpaper'})
    press('Finish', {'Matrix Settings', 'GNOME Settings'})
    print('QUICK SETUP PASS')


if __name__ == '__main__':
    main()
