"""Confirm a real GIO launch reached the target directory using the app's inotify watch."""
import os,sys,time
from pathlib import Path
from gi.repository import Gio,GLib
bus = Gio.bus_get_sync(Gio.BusType.SESSION,None)
inode = os.stat(sys.argv[1]).st_ino
for _ in range(160):
    try:
        pid = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                "GetConnectionUnixProcessID", GLib.Variant("(s)", ("io.local.MatrixFiles",)),
                GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 800, None).unpack()[0]
        for fd in Path(f"/proc/{pid}/fdinfo").iterdir():
            if f' ino:{inode:x} ' in fd.read_text():
                print('opened',sys.argv[1], 'in process',pid)
                sys.exit(0)
    except (OSError,GLib.Error):
        pass
    time.sleep(.04)
raise SystemExit("Missing directory watch after launch")
