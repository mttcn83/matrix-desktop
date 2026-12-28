"""Check the actual tour windows from outside the piped installer and launcher."""
import os
from pathlib import Path
import subprocess

import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, Gio, GLib


def widgets(parent):
    for index in range(parent.get_child_count()):
        child = parent.get_child_at_index(index)
        if child is not None:
            yield child
            yield from widgets(child)


def press(label, expected):
    # The outer test has a timeout. Wait for accessibility events between checks.
    while True:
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
    with subprocess.Popen(['/usr/libexec/at-spi2-registryd']) as registry:
        try:
            subprocess.run(['gdbus', 'wait', '--address', address, '--timeout=5',
                            'org.a11y.atspi.Registry'], check=True)
            check_tour(data)
        finally:
            registry.terminate()


def check_tour(data):
    Atspi.init()
    listener = Atspi.EventListener.new(lambda *_: None)
    for event in ('window', 'object:children-changed', 'object:state-changed:showing'):
        listener.register(event)
    with subprocess.Popen(['bash'], stdin=subprocess.PIPE) as proc:
        proc.stdin.write(Path('local-install.sh').read_bytes())
        proc.stdin.close()
        press('Skip to settings', {'Welcome to Matrix'})
        press('Later', {'Matrix Settings', 'GNOME Settings', 'Log out…'})
        assert proc.wait(timeout=10) == 0
    assert not any(Path(os.environ['TMPDIR']).glob('tmp.*/Matrix'))
    subprocess.run(['gio', 'launch', data/'applications/io.github.mttcn83.MatrixTour.desktop'], check=True)
    press('Take the tour', {'Welcome to Matrix'})
    press('Next', {'Inside the island', 'App icons'})
    press('Next', {'Choose your shortcuts', 'Super opens', 'Matrix Launcher', 'GNOME Overview',
                   'Toggle fullscreen', 'Close window under pointer'})
    press('Next', {'Lyrics and timing', 'Use Pico Scribe Song', 'Find missing lyrics online'})
    press('Next', {'Explore Matrix Files'})
    press('Next', {'Meet PicoFetch'})
    press('Finish', {'Matrix Settings', 'GNOME Settings'})
    print('QUICK SETUP PASS')


if __name__ == '__main__':
    main()
