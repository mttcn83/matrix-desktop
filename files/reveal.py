"""Local folder and selection requests from browsers and desktop applications."""
from pathlib import Path
from core import APP_ID, Gio, GLib, Item, file_uri, local, protected, protected_roots

NAME = 'org.freedesktop.FileManager1'
PATH = '/org/freedesktop/FileManager1'
METHODS = ('ShowItems', 'ShowFolders', 'ShowItemProperties')
XML = f'<node><interface name="{NAME}">' + ''.join(
    f'<method name="{method}"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>'
    for method in METHODS) + '</interface></node>'


def groups(method, uris):
    if not uris or len(uris) > 256 or method not in METHODS:
        raise ValueError('Invalid file request.')
    folders = {}
    roots = protected_roots()
    for uri in uris:
        if len(uri) > 16384:
            raise ValueError('Location is too long.')
        path = local(uri)
        if (not path.is_absolute() or '..' in path.parts or '\0' in str(path)
                or protected(path, roots)):
            raise ValueError('This location is unavailable.')
        folder = path if method == 'ShowFolders' else path.parent
        if not folder.is_dir():
            raise ValueError('Folder unavailable.')
        selected = folders.setdefault(folder, set())
        if method != 'ShowFolders':
            selected.add(file_uri(path))
        if len(folders) > 16:
            raise ValueError('Too many folders.')
    return folders


def show_properties(window, path):
    info = path.lstat()
    window.properties(Item(dict(name=path.name or '/', uri=file_uri(path),
        dir=path.is_dir(), link=path.is_symlink(), size=info.st_size, mtime=int(info.st_mtime))))


def register(app):
    bus = app.get_dbus_connection()
    if not bus:
        return
    spec = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
    def request(conn, sender, path, interface, method, parameters, invocation):
        try:
            uris, _ = parameters.unpack()
            locations = groups(method, uris)
            default = Gio.AppInfo.get_default_for_type('inode/directory', False)
            if not default or default.get_id() != APP_ID+'.desktop':
                # The user changed managers after installation. Call the
                # GNOME application's own bus name to avoid a forwarding loop.
                app.hold()
                def forwarded(connection, result):
                    try:
                        invocation.return_value(connection.call_finish(result))
                    except GLib.Error as error:
                        invocation.return_dbus_error(NAME+'.Unavailable', error.message)
                    finally:
                        app.release()
                try:
                    conn.call('org.gnome.Nautilus', PATH, NAME, method, parameters,
                              GLib.VariantType.new('()'), Gio.DBusCallFlags.NONE,
                              10000, None, forwarded)
                except Exception:
                    app.release()
                    raise
                return
            window = app.get_active_window()
            for folder, selected in locations.items():
                if window is None:
                    window = app.window(folder, selected=selected)
                else:
                    window.new_tab(folder, selected=selected)
            window.present()
            if method == 'ShowItemProperties':
                show_properties(window, local(uris[0]))
            invocation.return_value(None)
        except (OSError, ValueError, RuntimeError, GLib.Error) as error:
            invocation.return_dbus_error(NAME+'.InvalidLocation', str(error))

    # Do not displace another running manager or claim the interface for
    # installations that only opted into the standalone app.
    service = Path(GLib.get_user_data_dir())/'dbus-1/services'/f'{NAME}.service'
    if service.is_symlink() or not service.is_file():
        return
    try:
        with service.open('rb') as stream:
            if stream.readline(32) != b'# Matrix Files\n':
                return
    except OSError:
        return
    obj = bus.register_object(PATH, spec, request, None, None)
    owner = Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.NONE, None, None)
    def shutdown(*_):
        Gio.bus_unown_name(owner)
        bus.unregister_object(obj)
    app.connect('shutdown', shutdown)
