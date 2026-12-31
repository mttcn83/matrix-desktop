"""GNOME compatibility and the package adapters shared by both installers."""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

try:
    OS = platform.freedesktop_os_release()
except OSError:
    OS = {}

UBUNTU = OS.get('ID') == 'ubuntu'
NAME = {'ubuntu': 'Ubuntu', 'fedora': 'Fedora'}.get(OS.get('ID'), OS.get('NAME', 'Linux'))
UBUNTU_SHELL = {'26.04': '50', '26.10': '51'}
UBUNTU_DOCK = 'ubuntu-dock@ubuntu.com'
SUPPORTED = ('50', '51')
# The tour and upgrade must agree on which pre-release shortcut builds can migrate.
LEGACY_SHORTCUTS = frozenset({
    'e160e9f2a81e6b270583357f8d1324b145509a732bb8a033e9a3cc7fde466e7a',
    'c2360acc318c59cbca7fc9bf176e4de569023c2bab3335ac9c5117b8ef82ef17',
})


def tested():
    return ((OS.get('ID') == 'fedora' and OS.get('VERSION_ID') == '45') or
            (UBUNTU and OS.get('VERSION_ID') in UBUNTU_SHELL))


NOTICE = '' if tested() else f'Experimental GNOME support on {NAME}.'


def backend():
    # Respect the host's own ID before trying its declared family. A package
    # manager installed as a secondary tool does not identify the host OS.
    for name in [OS.get('ID', ''), *OS.get('ID_LIKE', '').split()]:
        if name in ('ubuntu', 'debian'):
            return 'apt-get'
        if name in ('arch', 'cachyos', 'endeavouros', 'manjaro'):
            return 'pacman'
        if name in ('suse', 'opensuse') or name.startswith('opensuse-'):
            return 'zypper'
        if name in ('fedora', 'rhel', 'centos'):
            return 'dnf'
    return None


def check_host():
    """Check compatibility before requesting privileges or changing settings."""
    if platform.machine() != 'x86_64':
        raise ValueError('The Matrix setup bundle requires x86-64.')
    if sys.version_info < (3, 11):
        raise ValueError('Matrix Setup requires system Python 3.11 or later.')
    desktop = os.environ.get('XDG_CURRENT_DESKTOP', '')
    if (desktop and 'gnome' not in desktop.lower().split(':')) or not shutil.which('gnome-shell'):
        raise ValueError('Open Matrix Setup in a GNOME desktop session.')
    try:
        shell = subprocess.check_output(['gnome-shell', '--version'], text=True, timeout=10,
                                        env={**os.environ, 'LC_ALL': 'C'})
    except subprocess.SubprocessError as error:
        raise ValueError('Could not check the GNOME Shell version.') from error
    match = re.search(r'\bGNOME Shell (\d+)(?:\.|\s|$)', shell)
    if not match or match[1] not in SUPPORTED:
        raise ValueError('Matrix requires GNOME Shell 50 or 51.')
    version = OS.get('VERSION_ID')
    if UBUNTU and version in UBUNTU_SHELL and match[1] != UBUNTU_SHELL[version]:
        raise ValueError(f'Ubuntu {version} needs GNOME Shell {UBUNTU_SHELL[version]} for this build.')


# Package names are fixed here, never taken from os-release or user input.
GTK_PACKAGES = ('python3-gi', 'python3-cairo', 'python3-gi-cairo', 'gir1.2-gtk-4.0',
                'gir1.2-adw-1', 'gir1.2-glib-2.0', 'gir1.2-gdkpixbuf-2.0')
GTK = {
    'apt-get': GTK_PACKAGES,
    'dnf': ('python3-gobject', 'python3-cairo', 'gtk4', 'libadwaita'),
    'pacman': ('python-gobject', 'python-cairo', 'gtk4', 'libadwaita'),
    'zypper': ('python3-gobject', 'python3-gobject-cairo', 'python3-cairo',
               'typelib-1_0-Gtk-4_0', 'typelib-1_0-Adw-1'),
}
# Preserve the extra Ubuntu providers, including image loaders and typelibs.
APT = {
    'setup': GTK_PACKAGES,
    'clock': ('tzdata',),
    'shell': ('gjs', 'libglib2.0-bin', 'fontconfig', 'desktop-file-utils',
              'gnome-control-center', 'gnome-session-bin'),
    'shortcuts': ('libglib2.0-bin',),
    'wallpaper': ('libjxl-gdk-pixbuf', 'glycin-loaders'),
    'files': ('desktop-file-utils', 'gir1.2-gnomedesktop-4.0'),
    'defaults': ('gnome-settings-daemon-common',),
    'timing': ('python3.14-venv', 'ca-certificates', 'pipewire-bin', 'wireplumber'),
    'terminal': ('fish',), 'profile': ('ptyxis',),
}
TOOLS = {
    'shell': ('gjs', 'glib-compile-schemas', 'gsettings', 'fc-cache',
              'gnome-control-center', 'gnome-session-quit'),
    'shortcuts': ('glib-compile-schemas', 'gsettings'),
    'files': ('desktop-file-validate', 'update-desktop-database'),
    'timing': ('pw-record', 'pw-dump', 'wireplumber'),
    'terminal': ('fish',), 'profile': ('ptyxis',),
}
# GLib tooling and PipeWire utilities have different package splits.
PROVIDERS = {
    'apt-get': ('libglib2.0-bin', 'pipewire-bin', 'pipewire-bin'),
    'dnf': ('glib2', 'pipewire-utils', 'pipewire-utils'),
    'pacman': ('glib2', 'pipewire-audio', 'pipewire'),
    'zypper': ('glib2-tools', 'pipewire-tools', 'pipewire-tools'),
}


def tool_packages():
    kind = backend()
    glib, record, dump = PROVIDERS.get(kind, ('glib-compile-schemas', 'pw-record', 'pw-dump'))
    return {'fc-cache': 'fontconfig', 'desktop-file-validate': 'desktop-file-utils',
            'update-desktop-database': 'desktop-file-utils', 'glib-compile-schemas': glib,
            'gnome-session-quit': 'gnome-session-bin' if kind == 'apt-get' else 'gnome-session',
            'python3.14': 'python314' if kind == 'zypper' else 'python3.14',
            'gsettings': glib, 'pw-record': record, 'pw-dump': dump}


def venv_python():
    """Use only interpreter versions covered by the pinned wheel hashes."""
    if UBUNTU and tested():
        return 'python3.14'
    if OS.get('ID') == 'fedora' and tested():
        return None  # Fedora uses uv and Python 3.12.
    candidates = [name for name in ('python3.14', 'python3.12') if shutil.which(name)]
    # A second interpreter may have a working venv even when the newer
    # interpreter lacks ensurepip. Prefer it over a system package change.
    if len(candidates) > 1 and not has_venv(candidates[0]) and has_venv(candidates[1]):
        return candidates[1]
    # Tumbleweed supplies a parallel interpreter. Its system Python and
    # PyGObject bindings stay on the distribution's default version.
    if not candidates and OS.get('ID') == 'opensuse-tumbleweed':
        return 'python3.14'
    return candidates[0] if candidates else None


def timing_tools():
    python = venv_python()
    return (python,) if python else ('uv', 'python3.12')


def gtk_ready():
    return subprocess.run(['/usr/bin/python3', '-IB', '-c',
        "import gi; gi.require_foreign('cairo'); gi.require_version('Gtk','4.0'); "
        "gi.require_version('Adw','1'); gi.require_version('PangoCairo','1.0'); "
        "from gi.repository import Gtk, Adw, GdkPixbuf, GioUnix, PangoCairo"],
        capture_output=True, timeout=15).returncode == 0


def missing_packages(selected):
    if UBUNTU:
        check_host()
    if UBUNTU and tested():
        wanted = sorted({p for key in selected for p in APT.get(key, ())})
        if not wanted:
            return []
        query = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f=${Package} ${db:Status-Status}\\n',
                                *wanted], capture_output=True, text=True, timeout=15)
        if query.returncode not in (0, 1):
            raise RuntimeError('Could not check installed Ubuntu packages. ' + query.stderr.strip())
        installed = {line.split()[0] for line in query.stdout.splitlines() if line.endswith(' installed')}
        return [p for p in wanted if p not in installed]

    providers = tool_packages()
    required = {tool for key in selected for tool in TOOLS.get(key, ())}
    if 'timing' in selected and (tested() or OS.get('ID') == 'opensuse-tumbleweed'):
        required.update(timing_tools())
    missing = {providers.get(tool, tool) for tool in required if not shutil.which(tool)}
    if 'setup' in selected and not gtk_ready():
        missing.update(GTK.get(backend(), ('PyGObject', 'Pycairo', 'GTK4', 'libadwaita')))
    if 'timing' in selected and backend() == 'apt-get':
        python = venv_python()
        if python and not has_venv(python):
            missing.add(python + '-venv')
    return sorted(missing)


def has_venv(python):
    try:
        return subprocess.run([python, '-IB', '-c', 'import venv, ensurepip'],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def manager():
    name = backend()
    return '/usr/bin/' + name if name else None


def automatic():
    path = manager()
    return bool(path and Path(path).is_file() and not Path('/run/ostree-booted').exists()
                and not os.statvfs('/usr').f_flag & os.ST_RDONLY)


def install_command(packages, *, interactive=False):
    kind = backend()
    if not kind:
        raise ValueError('Install missing dependencies with your system package manager.')
    providers = tool_packages()
    if UBUNTU and tested():
        allowed = {p for group in APT.values() for p in group}
    else:
        allowed = set(GTK[kind]) | {providers.get(t, t) for group in TOOLS.values() for t in group}
        if kind == 'dnf':
            allowed.update(('uv', 'python3.12'))
        if kind == 'apt-get':
            allowed.update(('python3.12-venv', 'python3.14-venv'))
        if OS.get('ID') == 'opensuse-tumbleweed':
            allowed.add('python314')
    if not packages or not set(packages).issubset(allowed):
        raise ValueError('Unexpected package request.')
    if kind == 'pacman':
        return [manager(), '-S', '--needed', *([] if interactive else ['--noconfirm']), *packages]
    if kind == 'zypper':
        return [manager(), *([] if interactive else ['--non-interactive']), 'install', *packages]
    return [manager(), *([] if interactive else ['-y']),
            *(['--no-remove'] if kind == 'apt-get' else []), 'install', *packages]


DOCKS = {'dash-to-dock@micxgx.gmail.com': 'Dash to Dock',
         'dash-to-panel@jderose9.github.com': 'Dash to Panel'}


def active_dock():
    from gi.repository import Gio
    shell = Gio.Settings.new('org.gnome.shell')
    if shell.get_boolean('disable-user-extensions'):
        return None
    enabled = set(shell.get_strv('enabled-extensions')) - set(shell.get_strv('disabled-extensions'))
    return next((label for uuid, label in DOCKS.items() if uuid in enabled), None)


def dock_present():
    return UBUNTU and (Path('/usr/share/gnome-shell/extensions')/UBUNTU_DOCK/'metadata.json').is_file()


def manual_message(missing):
    return ('Install these dependencies with your system tools and try again, '
            'or deselect the corresponding components in Matrix Setup.\n\n' + ', '.join(missing))


def verify_dependencies(selected):
    # A successful transaction can leave some dependencies unresolved.
    missing = missing_packages(selected)
    if missing:
        raise ValueError(manual_message(missing))


def has_vnni():
    """Match the CPU worker's requirement on every visible processor."""
    try:
        with open('/proc/cpuinfo', encoding='ascii', errors='replace') as info:
            flags = [set(line.split()) for line in info if line.startswith('flags')]
    except OSError:
        return False
    return bool(flags) and all(row & {'avx_vnni', 'avx512_vnni'} for row in flags)


def timing_message():
    if not has_vnni():
        return 'Pico Scribe Song needs an AVX-VNNI or AVX-512 VNNI processor. Regular lyrics still work.'
    return 'Check Python 3.12 or 3.14 and PipeWire tools. Regular lyrics still work.'


def timing_available():
    """Known builds can install the interpreter. Else use an existing venv-capable Python."""
    if not has_vnni() or (not automatic() and missing_packages({'timing'})):
        return False
    if tested():
        return True
    python = venv_python()
    if OS.get('ID') == 'opensuse-tumbleweed' and not shutil.which(python):
        return automatic()
    return bool(python and (has_venv(python) or (backend() == 'apt-get' and automatic())))
