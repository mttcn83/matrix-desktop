"""Simulate switching the directory handler while the session is alive."""
import os
from pathlib import Path
import sys
sys.path.insert(0, os.environ['WORK'])
from core import GLib, Gio, HOME, file_uri
from gi.repository import GioUnix
from reveal import NAME, PATH, XML

assert HOME == Path(os.environ['RUN'])/'home'
assert Gio.AppInfo.get_default_for_type('inode/directory', False).get_id() == 'io.local.MatrixFiles.desktop'
target = GioUnix.DesktopAppInfo.new('org.gnome.Nautilus.desktop')
assert target.set_as_default_for_type('inode/directory')
loop = GLib.MainLoop()
params = GLib.Variant('(ass)', ([file_uri(HOME/'Downloads/other.txt')], 'test'))
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
seen = []

def request(conn, sender, path, interface, method, parameters, invocation):
    seen.append((method, parameters.unpack()))
    invocation.return_value(None)

def done(conn, result):
    seen.append(conn.call_finish(result).unpack())
    loop.quit()

def ready(*args):
    bus.call(NAME, PATH, NAME, 'ShowItems', params, None,
             Gio.DBusCallFlags.NONE, 5000, None, done)

spec = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
bus.register_object(PATH, spec, request, None, None)
Gio.bus_own_name_on_connection(bus, 'org.gnome.Nautilus', Gio.BusNameOwnerFlags.NONE, ready, None)
GLib.timeout_add(8000, loop.quit)
loop.run()
assert seen == [('ShowItems', params.unpack()), ()], seen
