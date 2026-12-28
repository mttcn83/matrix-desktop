#!/usr/bin/python3 -I
"""Set or restore local folder handling without disturbing unrelated defaults."""
import json
from pathlib import Path
import sys
from gi.repository import Gio, GLib, GioUnix

DESKTOP = "io.local.MatrixFiles.desktop"
FILES = "org.gnome.Nautilus.desktop"
TYPE = "inode/directory"
backup = Path(GLib.get_user_state_dir()) / 'matrix-files' / 'before-default'
record = backup / 'settings.json'


def settings(schema):
    source = Gio.SettingsSchemaSource.get_default()
    if not source or not source.lookup(schema, True):
        raise SystemExit(f'Missing GNOME settings schema {schema}. No defaults changed.')
    return Gio.Settings.new(schema)


shell = settings('org.gnome.shell')
media = settings('org.gnome.settings-daemon.plugins.media-keys')
shortcut = ['<Super>e']


def default():
    app = Gio.AppInfo.get_default_for_type(TYPE, False)
    return app.get_id() if app else None


def setting(settings, key):
    return {'value':settings.get_strv(key), 'has_user':settings.get_user_value(key) is not None}


def read_snapshot():
    if not record.exists():
        return None
    try:
        data = json.loads(record.read_text())
        if ('default' in data and all(isinstance(data[key]['value'], list)
                and isinstance(data[key]['has_user'], bool) for key in ('home', 'favorites'))):
            return data
    except (OSError, ValueError, TypeError, KeyError):
        pass
    raise SystemExit('Cannot read the previous defaults. No changes made.')


def save_snapshot(data):
    backup.mkdir(mode=0o700, exist_ok=True, parents=True)
    GLib.file_set_contents(str(record), json.dumps(data, indent=2).encode('utf-8'))


def apply():
    app = GioUnix.DesktopAppInfo.new(DESKTOP)
    if not app or not Path(GLib.get_user_data_dir(), 'matrix-files', 'app.py').is_file():
        raise SystemExit('Install Matrix Files first.')
    old = read_snapshot()
    if not old or old.get('restored'):
        previous = default()
        if not previous or previous == DESKTOP:
            raise SystemExit('Select a different file manager first so it can be restored later.')
        save_snapshot({'default': previous, 'favorites': setting(shell, 'favorite-apps'),
                       'home': setting(media, 'home')})
    app.set_as_default_for_type(TYPE)
    if default() != DESKTOP:
        raise SystemExit('The directory association did not take effect.')
    pins = shell.get_strv('favorite-apps')
    if FILES in pins and DESKTOP not in pins:
        shell.set_strv('favorite-apps', [DESKTOP if x == FILES else x for x in pins])
    if not any(media.get_strv('home')):
        media.set_strv('home', shortcut)


def reset_setting(settings, key, original):
    if original['has_user']:
        settings.set_strv(key, original['value'])
    else:
        settings.reset(key)


def restore():
    old = read_snapshot()
    if not old or old.get('restored'):
        print('No pending defaults to restore.')
        return
    if default() == DESKTOP:
        previous = GioUnix.DesktopAppInfo.new(old.get('default') or FILES)
        if not previous:
            raise SystemExit('Previous file manager unavailable. No defaults changed.')
        previous.set_as_default_for_type(TYPE)
        if default() != previous.get_id():
            raise SystemExit('Cannot restore the previous folder association.')
    before = old['favorites']['value']
    pins = shell.get_strv('favorite-apps')
    if FILES in before and DESKTOP not in before and DESKTOP in pins:
        if pins == [DESKTOP if x == FILES else x for x in before]:
            reset_setting(shell, 'favorite-apps', old['favorites'])
        elif FILES not in pins:
            shell.set_strv('favorite-apps', [FILES if x == DESKTOP else x for x in pins])
    if media.get_strv('home') == shortcut and not any(old['home']['value']):
        reset_setting(media, 'home', old['home'])
    Gio.Settings.sync()
    save_snapshot({**old, 'restored': True})


if __name__ == '__main__':
    if sys.argv[1:] == ['apply']:
        apply()
    elif sys.argv[1:] == ['restore']:
        restore()
    else:
        raise SystemExit('Use apply or restore.')
    Gio.Settings.sync()
    print('Folders', default())
    print('Home shortcut', media.get_strv('home'))
