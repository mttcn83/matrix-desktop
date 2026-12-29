"""Verify the bundled Bibata release and install its XCursor files offline."""
import hashlib
import io
from pathlib import Path
import re
import shutil
import tarfile
import tempfile

THEME = 'Bibata-Modern-Classic'
ARCHIVE = THEME + '.tar.xz'
SOURCE = 'Bibata_Cursor-v2.0.6-source.tgz'
FILES = Path(__file__).resolve().parents[1]/'desktop/cursor'
PINNED = {
    ARCHIVE: '4cfe5256374d7a465e05d6590dbc10745dc9d362bf955eaa2ac79b4070b0f3aa',
    SOURCE: 'a358b53564d419186b27d148590c726a759107e8c552f7d43c024cc84106880e',
    'COPYING': 'fe92c7ac268ce17193b98298336d3793a843a94eba9efc7ad112f9f48ad9b214',
}
INTERFACE = 'org.gnome.desktop.interface'


def defaults(home, data):
    """Only offer a fresh theme when the user has left GNOME's choice alone."""
    from gi.repository import Gio, GLib

    prefs = Gio.Settings.new(INTERFACE)
    if (prefs.get_user_value('cursor-theme') is not None or
            prefs.get_string('cursor-theme') not in ('Adwaita', 'Yaru', 'default', '') or
            not prefs.is_writable('cursor-theme')):
        return {}
    roots = {home/'.icons', home/'.local/share/icons', data/'icons',
             *(Path(p)/'icons' for p in GLib.get_system_data_dirs())}
    for root in roots:
        path = root/THEME
        if path.is_symlink() or path.exists():
            return {}
    values = {'cursor-theme': repr(THEME)}
    if prefs.get_user_value('cursor-size') is None and prefs.is_writable('cursor-size'):
        values['cursor-size'] = '24'
    return values


def verified_files():
    # Hold the verified bytes through extraction so a replaced path cannot
    # change the archive between validation and use.
    files = {}
    for name in (*PINNED, 'CREDITS.md'):
        path = FILES/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
            raise ValueError(f'Invalid cursor bundle file {name}.')
        files[name] = path.read_bytes()
        if name in PINNED and hashlib.sha256(files[name]).hexdigest() != PINNED[name]:
            raise ValueError(f'Cursor bundle checksum mismatch for {name}.')
    return files


def unpack(files, target):
    """Populate a new, private directory without honoring archive paths or modes."""
    icons = target/'cursors'
    icons.mkdir()
    aliases = {}
    with tarfile.open(fileobj=io.BytesIO(files[ARCHIVE]), mode='r|xz') as archive:
        for member in archive:
            if member.isdir() and member.name in (THEME, THEME+'/cursors'):
                continue
            if member.name in (THEME+'/cursor.theme', THEME+'/index.theme'):
                dest = target/Path(member.name).name
            elif re.fullmatch(THEME + '/cursors/[a-zA-Z0-9_-]+', member.name):
                dest = icons/Path(member.name).name
                if member.issym():
                    if not re.fullmatch('[a-zA-Z0-9_-]+', member.linkname):
                        raise ValueError('Invalid Bibata cursor alias.')
                    aliases[dest] = icons/member.linkname
                    continue
            else:
                raise ValueError('Unexpected Bibata archive path.')
            if not member.isreg():
                raise ValueError('Unexpected Bibata archive member.')
            with archive.extractfile(member) as source, dest.open('xb') as output:
                shutil.copyfileobj(source, output)
    # Only link to real files that have just been written under cursors/.
    for alias, original in aliases.items():
        if original.is_symlink() or not original.is_file():
            raise ValueError('Missing Bibata cursor target.')
        alias.symlink_to(original.name)
    for name in (SOURCE, 'COPYING', 'CREDITS.md'):
        (target/name).write_bytes(files[name])


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        unpack(verified_files(), Path(folder))
