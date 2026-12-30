#!/usr/bin/python3 -IB
"""Offline, user-scoped restore. Setup also installs this file as matrix-uninstall."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

COMMAND = 'matrix-uninstall'
INDEX = 'original.json'
EXTENSIONS = {'org.gnome.shell.extensions.tubes': 'tubes@local',
              'org.gnome.shell.extensions.matrix-shortcuts': 'shortcuts@matrix.local'}
SHELL = 'org.gnome.shell'
WINDOWS = 'org.gnome.desktop.wm.keybindings'
INTERFACE = 'org.gnome.desktop.interface'
WALLPAPER = 'org.gnome.desktop.background'
MEDIA = 'org.gnome.settings-daemon.plugins.media-keys'
PTYXIS = 'org.gnome.Ptyxis'
PROFILE = PTYXIS + '.Profile'
SHARED = ('favorite-apps', 'enabled-extensions', 'disabled-extensions', 'profile-uuids')
KEYS = {
    SHELL: ('enabled-extensions', 'disabled-extensions', 'favorite-apps'),
    WINDOWS: ('toggle-fullscreen',),
    INTERFACE: ('color-scheme', 'cursor-theme', 'cursor-size'),
    WALLPAPER: ('picture-uri', 'picture-uri-dark', 'picture-options'),
    MEDIA: ('home',),
    PTYXIS: ('default-profile-uuid', 'profile-uuids', 'font-name', 'use-system-font',
             'interface-style', 'cursor-shape', 'audible-bell', 'visual-bell', 'window-size',
             'default-columns', 'default-rows'),
    PROFILE: ('label', 'palette', 'custom-command', 'use-custom-command', 'cell-height-scale',
              'scrollback-lines', 'bold-is-bright', 'opacity'),
}


@contextmanager
def exclusive(root):
    """Do not race a second setup or uninstall. The directory itself is the lock."""
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Matrix setup or removal is already running.') from None
        yield
    finally:
        os.close(fd)


def safe(path):
    if not path.is_absolute() or '..' in path.parts or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError(f'Unsafe path or symbolic link at {path}.')


def fingerprint(path):
    """Check saved originals and recognize unchanged payloads without following links."""
    digest = hashlib.sha256()
    def visit(p):
        digest.update(os.fsencode(str(p.relative_to(path))) + b'\0')
        if p.is_symlink():
            digest.update(b'L' + os.fsencode(os.readlink(p)) + b'\0')
        elif p.is_file():
            with p.open('rb') as stream:
                digest.update(b'F' + hashlib.file_digest(stream, 'sha256').digest())
        elif p.is_dir():
            digest.update(b'D')
            for child in sorted(p.iterdir()):
                visit(child)
        else:
            raise ValueError(f'Unexpected item at {p}.')
    visit(path)
    return digest.hexdigest()


def prefs(schema, extensions):
    from gi.repository import Gio
    source = Gio.SettingsSchemaSource.get_default()
    path = None
    if schema in EXTENSIONS:
        directory = extensions/EXTENSIONS[schema]/'schemas'
        safe(directory/'gschemas.compiled')
        if (directory/'gschemas.compiled').is_file():
            source = Gio.SettingsSchemaSource.new_from_directory(str(directory), source, False)
        else:
            # A source checkout need not have the release's compiled schemas.
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run(['glib-compile-schemas', '--strict', '--targetdir', tmp, directory],
                               check=True, timeout=30)
                source = Gio.SettingsSchemaSource.new_from_directory(tmp, source, False)
    elif schema.startswith(PROFILE + ':'):
        schema, token = schema.split(':', 1)
        if not re.fullmatch('[a-f0-9]{32}', token):
            raise ValueError('Invalid terminal profile identifier.')
        path = f'/org/gnome/Ptyxis/Profiles/{token}/'
    elif schema not in KEYS or schema == PROFILE:
        raise ValueError(f'Unexpected settings schema {schema}.')
    spec = source.lookup(schema, True)
    if not spec or (spec.get_path() is None) != (path is not None):
        raise ValueError(f'Missing settings schema {schema}.')
    return Gio.Settings.new_full(spec, None, path)


def user_value(obj, key):
    value = obj.get_user_value(key)
    return None if value is None else value.print_(True)


def locations():
    home = Path.home()
    config = Path(os.getenv('XDG_CONFIG_HOME') or home/'.config')
    data = Path(os.getenv('XDG_DATA_HOME') or home/'.local/share')
    state = Path(os.getenv('XDG_STATE_HOME') or home/'.local/state')
    return home, config, data, state


def targets():
    """Never trust an arbitrary destination in a recovery file, even in a dry run."""
    home, config, data, state = locations()
    binary = home/'.local/bin'
    theme = data/'icons/Bibata-Modern-Classic'
    trees = {theme, data/'matrix-files', data/'tubes-matrix/pico',
             *(data/'gnome-shell/extensions'/name for name in EXTENSIONS.values())}
    links = {binary/'matrix-files': data/'matrix-files/app.py',
             home/'.icons/Bibata-Modern-Classic': theme}
    mime = {config/'mimeapps.list', data/'applications/mimeapps.list'}
    files = {binary/COMMAND, binary/'picofetch', state/'matrix-setup/installed.json', state/'matrix-setup/profile',
             state/'matrix-terminal/before.json', state/'matrix-files/before-default/settings.json',
             data/'org.gnome.Ptyxis/palettes/matrix.palette', config/'fastfetch/config.jsonc'}
    for app in ('io.local.MatrixFiles', 'io.github.mttcn83.MatrixTour', 'io.github.mttcn83.MatrixSettings',
                'io.github.mttcn83.MatrixNotes', 'io.github.mttcn83.MatrixClock'):
        files.update((data/f'applications/{app}.desktop', data/f'icons/hicolor/scalable/apps/{app}.svg'))
    for folder, names in (
        (data/'matrix-apps', ('common.py', 'style.css', 'notes.py', 'clock.py')),
        (data/'backgrounds/Matrix', ('tubes-d.jxl', 'COPYING', 'CREDITS.md')),
        (data/'matrix-tour', ('tour.py', 'controls.py', 'preview.py', 'distribution.py', 'koi.py')),
        (data/'fonts/Matrix', ('Geist.ttf', 'Doto.ttf', 'Geist-OFL.txt', 'Doto-OFL.txt', 'MatrixDots.ttf')),
        (config/'fish', ('conf.d/matrix.fish', 'completions/picofetch.fish', 'functions/fish_greeting.fish',
                         'functions/fish_prompt.fish', 'functions/fish_right_prompt.fish', 'functions/fish_title.fish')),
        (config/'gtk-3.0', ('matrix.css', 'gtk.css')), (config/'gtk-4.0', ('matrix.css', 'gtk.css')),
    ):
        files.update(folder/name for name in names)
    return files | trees | set(links) | mime, trees, links, mime


def read_index(root):
    index = root/INDEX
    safe(index)
    if index.exists():
        data = json.loads(index.read_text())
        if data.get('version') != 1 or not all(isinstance(data.get(k), dict) for k in ('files','settings')):
            raise ValueError('Unrecognized Matrix recovery inventory.')
        return data
    # Older public Setup bundles recorded effective values per install. Import
    # only recognizable setup transactions, never ad-hoc patch directories.
    data = {'version': 1, 'files': {}, 'settings': {}}
    allowed = targets()[0]
    for file in sorted(root.glob('backup-*/restore.json'), key=lambda p: p.lstat().st_mtime_ns):
        safe(file)
        record = json.loads(file.read_text())
        if 'version' in record:
            # Current Setup uses the atomic index. An interrupted transaction
            # must never be mistaken for an older successful installation.
            continue
        paths = record['files']
        settings = record['settings']
        if not (set(map(Path, paths)) <= allowed and
                (str(root/'installed.json') in paths or 'enabled-extensions' in settings.get(SHELL, {}))):
            continue
        data['legacy'] = True
        for path, name in paths.items():
            data['files'].setdefault(path, {'original': [file.parent.name, name] if name else None})
        for schema, values in settings.items():
            for key, value in values.items():
                data['settings'].setdefault(schema, {}).setdefault(key, value)
    if data.get('legacy'):
        import_legacy(data, root.parent)
    return data


def import_legacy(data, state):
    # Legacy Setup recorded the already-applied lists when an update ran.
    # Account for the members that the FIRST install replaced as well.
    settings = data['settings']
    extensions = [*EXTENSIONS.values(), 'ubuntu-dock@ubuntu.com']
    members = data['members'] = {
        'enabled-extensions': extensions,
        'disabled-extensions': extensions,
        'favorite-apps': ['io.local.MatrixFiles.desktop', 'org.gnome.Nautilus.desktop'],
    }

    def created_record(path):
        if str(path) in data['files'] and data['files'][str(path)]['original'] is None:
            safe(path)
            if path.is_file():
                return json.loads(path.read_text())
        return None

    # The standalone helpers saved more precise user/default information.
    profile = created_record(state/'matrix-terminal/before.json')
    if profile and PTYXIS in settings:
        token = profile['uuid']
        if not re.fullmatch('[a-f0-9]{32}', token):
            raise ValueError('Invalid saved Matrix profile identifier.')
        members['profile-uuids'] = [token]
        settings[PROFILE + ':' + token] = dict.fromkeys(KEYS[PROFILE])
        for key, value in profile['settings'].items():
            if key in KEYS[PTYXIS]:
                settings[PTYXIS][key] = value
    folders = created_record(state/'matrix-files/before-default/settings.json')
    if folders:
        for schema, key, field in ((SHELL, 'favorite-apps', 'favorites'), (MEDIA, 'home', 'home')):
            if key in settings.get(schema, {}) and not folders[field]['has_user']:
                settings[schema][key] = None


class Snapshot:
    """Keep the first settings and original file references across upgrades."""
    def __init__(self, plan, desktop, extension_ids):
        self.root = plan.manifest.parent
        self.data = read_index(self.root)
        self.plan = plan
        self.lists = {}
        selected = plan.selected
        def remember(schema, keys=None):
            obj = prefs(schema, desktop)
            saved = self.data['settings'].setdefault(schema, {})
            for key in keys if keys is not None else obj.props.settings_schema.list_keys():
                saved.setdefault(key, user_value(obj, key))
                if key in SHARED:
                    self.lists[schema, key] = obj.get_strv(key)
        if selected & {'shell','shortcuts'}:
            remember(SHELL, ('enabled-extensions','disabled-extensions'))
            remember(WINDOWS, KEYS[WINDOWS])
            for schema, uuid in EXTENSIONS.items():
                if uuid in extension_ids:
                    remember(schema)
        if 'shell' in selected:
            remember(INTERFACE, ('color-scheme',))
        if plan.cursor_files:
            remember(INTERFACE, ('cursor-theme','cursor-size'))
        if 'wallpaper' in selected:
            remember(WALLPAPER, KEYS[WALLPAPER])
        if 'defaults' in selected:
            remember(SHELL, ('favorite-apps',))
            remember(MEDIA, KEYS[MEDIA])
        if 'profile' in selected:
            remember(PTYXIS, KEYS[PTYXIS])
            if plan.profile.exists():
                token = json.loads(plan.profile.read_text())['uuid']
                remember(PROFILE + ':' + token, KEYS[PROFILE])

    def commit(self, tx):
        files = self.data['files']
        allowed, _, _, mime = targets()
        for path, old in tx.paths.items():
            if path not in allowed:
                raise ValueError(f'Unexpected installation target {path}.')
            if str(path) not in files:
                files[str(path)] = {'original': [tx.backup.name, old.name] if old else None,
                                    'checksum': fingerprint(old) if old else None}
            if path.exists() or path.is_symlink():
                entry = files[str(path)]
                if path not in mime or 'installed' not in entry:
                    entry['installed'] = fingerprint(path)
        for (schema, key), before in self.lists.items():
            # Record only memberships changed by Setup, including Ubuntu Dock
            # and the generated terminal profile. Preserve unrelated later additions.
            from gi.repository import GLib
            after = GLib.Variant.parse(GLib.VariantType.new('as'),
                                       tx.gsettings('get', schema, key), None, None).unpack()
            lists = self.data.setdefault('members', {})
            lists[key] = sorted(set(lists.get(key, [])) | (set(before) ^ set(after)))
        if self.plan.profile in tx.paths:
            token = json.loads(self.plan.profile.read_text())['uuid']
            self.data['settings'].setdefault(PROFILE + ':' + token, dict.fromkeys(KEYS[PROFILE]))
        write_index(self.root, self.data)


def write_index(root, data):
    with tempfile.NamedTemporaryFile('w', dir=root, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(data, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(tmp, root/INDEX)
        finally:
            tmp.unlink(missing_ok=True)


def validate_files(root, inventory):
    allowed, trees, links, mime = targets()
    for dest, entry in inventory.items():
        path = Path(dest)
        if path not in allowed or str(path) != dest:
            raise ValueError(f'Unexpected recovery destination {path}.')
        safe(path.parent)
        if path in links:
            if (path.is_symlink() and path.readlink() != links[path]) or (path.exists() and not path.is_symlink()):
                raise ValueError(f'Unrelated item now occupies {path}.')
        else:
            safe(path)
            if path.exists() and not (path.is_dir() if path in trees else path.is_file()):
                raise ValueError(f'Unexpected file type at {path}.')
        old = None
        if entry['original'] is not None:
            folder, name = entry['original']
            if (path in links or not re.fullmatch(r'backup-[a-zA-Z0-9_-]+', folder)
                    or not re.fullmatch(r'\d+-' + re.escape(path.name), name)):
                raise ValueError(f'Invalid recovery reference for {path}.')
            old = root/folder/name
            safe(old)
            if not (old.is_dir() if path in trees else old.is_file()):
                raise ValueError(f'Missing original at {old}.')
            if 'checksum' in entry and fingerprint(old) != entry['checksum']:
                raise ValueError(f'Original backup was changed at {old}.')
        yield path, old, entry.get('installed'), path in mime


def settings_plan(data, directory):
    from gi.repository import GLib
    for schema, values in data['settings'].items():
        settings = prefs(schema, directory)
        spec = settings.props.settings_schema
        for key, value in values.items():
            if not spec.has_key(key) or (schema not in EXTENSIONS and key not in KEYS[schema.split(':')[0]]):
                raise ValueError(f'Unknown preference {schema} {key}.')
            previous = settings.get_user_value(key)
            target = None
            if value is not None:
                target = GLib.Variant.parse(spec.get_key(key).get_value_type(), value, None, None)
                if not spec.get_key(key).range_check(target):
                    raise ValueError(f'Invalid preference {schema} {key}.')
            if key in SHARED and key in data.get('members', {}):
                original = (target if target is not None else settings.get_default_value(key)).unpack()
                managed = data['members'][key]
                live = settings.get_strv(key)
                merged = [item for item in live if item not in managed]
                for n, item in enumerate(original):
                    if item in managed:
                        merged.insert(n, item)
                if merged != original:
                    if merged == live:
                        continue
                    target = GLib.Variant('as', merged)
            if previous == target:
                continue
            if not settings.is_writable(key):
                raise ValueError(f'Locked preference {schema} {key}.')
            yield settings, schema, key, target, previous


def apply(obj, key, value):
    if value is None:
        obj.reset(key)
    elif not obj.set_value(key, value):
        raise RuntimeError(f'Could not restore {key}.')
    obj.sync()
    if obj.get_user_value(key) != value:
        raise RuntimeError(f'Could not verify {key}.')


def merge_mime(before, current):
    """If other file associations changed since setup, restore just folder handling."""
    from gi.repository import GLib
    original, live = GLib.KeyFile(), GLib.KeyFile()
    flags = GLib.KeyFileFlags.KEEP_COMMENTS | GLib.KeyFileFlags.KEEP_TRANSLATIONS
    if before:
        original.load_from_file(str(before), flags)
    live.load_from_file(str(current), flags)
    for group in ('Default Applications', 'Added Associations', 'Removed Associations'):
        key = 'inode/directory'
        if original.has_group(group) and key in original.get_keys(group)[0]:
            live.set_value(group, key, original.get_value(group, key))
        elif live.has_group(group) and key in live.get_keys(group)[0]:
            live.remove_key(group, key)
    text = live.to_data()[0]
    return text if text.strip() else None


def restore(root, paths, settings):
    # Hold the replaced copies until *all* changes succeed. Preserve anything
    # modified since setup (including new files inside Matrix-owned folders).
    saved = Path(tempfile.mkdtemp(prefix='removed-', dir=root))
    snapshot = {}
    for _, schema, key, _, previous in settings:
        snapshot.setdefault(schema, {})[key] = None if previous is None else previous.print_(True)
    journal = {'files': {}, 'settings': snapshot}
    jobs = []
    for n, (path, old, known, mime) in enumerate(paths):
        exists = path.is_symlink() or path.exists()
        copy = saved/f'{n:02d}-{path.name}' if exists else None
        changed = exists and (not known or fingerprint(path) != known)
        merged = merge_mime(old, path) if changed and mime else None
        jobs.append((path, old, copy, changed, merged))
        if changed:
            journal['files'][str(path)] = copy.name
    (saved/'recovery.json').write_text(json.dumps(journal, indent=2))
    changed_settings, moved = [], []
    try:
        # Restore preferences while the extension schemas still exist.
        for obj, schema, key, target, previous in settings:
            changed_settings.append((obj, key, previous))
            apply(obj, key, target)
        for path, old, copy, _, merged in jobs:
            if copy:
                shutil.move(path, copy)
            moved.append((path, copy))
            if old or merged is not None:
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                if merged is not None:
                    path.write_text(merged)
                elif old.is_dir():
                    shutil.copytree(old, path, symlinks=True)
                else:
                    shutil.copy2(old, path)
        # A completed removal ends this installation generation. Never reuse
        # old snapshots when the user later tries Matrix again.
        write_index(root, {'version': 1, 'files': {}, 'settings': {}})
    except BaseException:
        failures = []
        for number, (path, copy) in enumerate(reversed(moved)):
            try:
                if path.exists() or path.is_symlink():
                    shutil.move(path, saved/f'partial-{number}')
                if copy:
                    shutil.move(copy, path)
            except OSError as error:
                failures.append(str(error))
        for obj, key, previous in reversed(changed_settings):
            try:
                apply(obj, key, previous)
            except Exception as error:
                failures.append(str(error))
        if failures:
            raise RuntimeError(f'Incomplete rollback. Check {saved}. ' + ' '.join(failures))
        raise
    for _, _, copy, changed, _ in jobs:
        if copy and not changed:
            try:
                if copy.is_symlink() or copy.is_file():
                    copy.unlink()
                else:
                    shutil.rmtree(copy)
            except OSError:
                print(f'Kept a temporary copy at {copy}.', file=sys.stderr)
    data_dir = locations()[2]
    for name, directory in (('update-desktop-database', data_dir/'applications'),
                            ('fc-cache', data_dir/'fonts')):
        if shutil.which(name) and any(directory in p.parents for p, *_ in paths) and directory.is_dir():
            try:
                subprocess.run([name, directory], timeout=60, check=True)
            except (OSError, subprocess.SubprocessError) as error:
                print(f'Cache refresh failed. {error}', file=sys.stderr)
    print(f'Restored your pre-install settings. Recovery copies are in {saved}.')
    print('Save your work and log out and back in to refresh GNOME.')


def main():
    parser = argparse.ArgumentParser(description='Remove Matrix and restore this account’s pre-install settings.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='Preview without changing files or settings')
    mode.add_argument('--yes', action='store_true', help='Skip the confirmation prompt')
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error('Run this command as your desktop user, without sudo.')
    os.umask(0o077)
    root = locations()[3]/'matrix-setup'
    safe(root)
    if not root.is_dir():
        sys.exit('No Matrix setup records found. Nothing changed.')
    with exclusive(root):
        data = read_index(root)
        if not data['files'] and not data['settings']:
            print('No active Matrix setup snapshot. Nothing changed.')
            return
        paths = list(validate_files(root, data['files']))
        settings = list(settings_plan(data, locations()[2]/'gnome-shell/extensions'))
        print(f'Matrix will restore {len(settings)} preferences and undo {len(paths)} installation paths.')
        if data.get('legacy'):
            print('Older installer records only cover saved settings. Unrecorded preferences cannot be recovered.')
        print('Later edits to these settings will be replaced. Edited files are saved privately. System packages stay installed.')
        if args.dry_run:
            for path, old, *_ in paths:
                print('Restore' if old else 'Remove', path)
            for _, schema, key, *_ in settings:
                print('Restore', schema, key)
            return
        if not args.yes and input('Remove Matrix now? [y/N] ').strip().lower() not in ('y','yes'):
            print('Cancelled. Nothing changed.')
            return
        restore(root, paths, settings)


if __name__ == '__main__':
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit('Cancelled.')
    except Exception as error:
        sys.exit(f'Matrix uninstall failed. {error}')
