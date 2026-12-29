"""Platform checks and package names shared by the desktop setup entry points."""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess

try:
    OS = platform.freedesktop_os_release()
except OSError:
    OS = {}

UBUNTU = OS.get('ID') == 'ubuntu'
NAME = {'ubuntu': 'Ubuntu', 'fedora': 'Fedora'}.get(OS.get('ID'), OS.get('NAME', 'Linux'))
UBUNTU_SHELL = {'26.04': '50', '26.10': '51'}
UBUNTU_DOCK = 'ubuntu-dock@ubuntu.com'
NOTICE = 'Ubuntu GNOME support is experimental.'

# Use the system interpreter for GTK and a separate virtual environment for
# model wheels. The Ubuntu images have neither Fedora's Python 3.12 nor DNF.
GTK_PACKAGES = ('python3-gi', 'python3-cairo', 'python3-gi-cairo', 'gir1.2-gtk-4.0',
                'gir1.2-adw-1', 'gir1.2-glib-2.0', 'gir1.2-gdkpixbuf-2.0')
APT = {
    'setup': GTK_PACKAGES,
    'shell': ('gjs', 'libglib2.0-bin', 'fontconfig', 'desktop-file-utils'),
    'shortcuts': ('libglib2.0-bin',),
    'wallpaper': ('libjxl-gdk-pixbuf', 'glycin-loaders'),
    'files': ('desktop-file-utils', 'gir1.2-gnomedesktop-4.0'),
    'defaults': ('gnome-settings-daemon-common',),
    'timing': ('python3.14-venv', 'ca-certificates', 'pipewire-bin', 'wireplumber'),
    'terminal': ('fish',),
    'profile': ('ptyxis',),
}
FEDORA = {
    'timing': ('uv', 'python3.12', 'pipewire-utils', 'wireplumber'),
    'terminal': ('fish',), 'profile': ('ptyxis',), 'files': ('desktop-file-utils',),
}


def check_host():
    """Check Ubuntu before starting a package transaction or writing files."""
    if not UBUNTU:
        return
    version = OS.get('VERSION_ID')
    expected = UBUNTU_SHELL.get(version)
    if not expected or platform.machine() != 'x86_64':
        raise ValueError('Experimental setup supports Ubuntu 26.04 LTS and 26.10 on x86-64.')
    desktop = os.environ.get('XDG_CURRENT_DESKTOP', '')
    if (desktop and 'gnome' not in desktop.lower().split(':')) or not shutil.which('gnome-shell'):
        raise ValueError('Open Matrix Setup in an Ubuntu GNOME desktop session.')
    try:
        shell = subprocess.check_output(['gnome-shell', '--version'], text=True, timeout=10,
                                        env={**os.environ, 'LC_ALL': 'C'})
    except subprocess.SubprocessError as error:
        raise ValueError('Could not check the GNOME Shell version.') from error
    if not re.search(rf'\bGNOME Shell {expected}(?:\.|\s|$)', shell):
        raise ValueError(f'Ubuntu {version} needs GNOME Shell {expected} for this experimental build.')


def missing_packages(selected):
    if not UBUNTU:
        tools = {'desktop-file-utils': 'desktop-file-validate', 'pipewire-utils': 'pw-record'}
        return [p for key, packages in FEDORA.items() if key in selected
                for p in packages if not shutil.which(tools.get(p, p))]
    check_host()
    wanted = sorted({p for key in selected for p in APT.get(key, ())})
    if not wanted:
        return []
    # dpkg-query returns 1 if any requested package is missing.
    query = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f=${Package} ${db:Status-Status}\n',
                            *wanted], capture_output=True, text=True, timeout=15)
    if query.returncode not in (0, 1):
        raise RuntimeError('Could not check installed Ubuntu packages. ' + query.stderr.strip())
    installed = {line.split()[0] for line in query.stdout.splitlines() if line.endswith(' installed')}
    return [p for p in wanted if p not in installed]


def manager():
    return '/usr/bin/apt-get' if UBUNTU else '/usr/bin/dnf'


def install_command(packages):
    allowed = APT if UBUNTU else FEDORA
    if not packages or not set(packages).issubset({p for group in allowed.values() for p in group}):
        raise ValueError('Unexpected package request.')
    args = [manager(), '-y']
    if UBUNTU:
        args.append('--no-remove')
    return [*args, 'install', *packages]


def dock_present():
    return UBUNTU and (Path('/usr/share/gnome-shell/extensions')/UBUNTU_DOCK/'metadata.json').is_file()
