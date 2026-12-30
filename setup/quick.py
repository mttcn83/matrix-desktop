"""Quick setup entry point for a verified Matrix bundle."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import distribution as distro
import install


def components(profile):
    selected = install.profile_defaults(profile)
    if profile == 'full':
        selected.update({'defaults', 'profile'})
    if not distro.timing_available():
        selected.discard('timing')
        print('Keeping regular lyrics. Optional matching needs a compatible Python runtime and PipeWire tools.')
    return selected


def dependencies(selected):
    missing = distro.missing_packages(selected | {'setup'})
    if not missing:
        return
    if not distro.automatic():
        raise ValueError(distro.manual_message(missing))
    command = distro.install_command(missing, interactive=True)
    if not shutil.which('sudo'):
        raise ValueError('Install dependencies first and run setup again.\n' + ' '.join(command))
    print('Review the packages before continuing.', flush=True)
    with open('/dev/tty', 'rb') as terminal:
        subprocess.run(['sudo', *command], stdin=terminal, check=True)
    distro.verify_dependencies(selected | {'setup'})


def main(profile):
    if os.geteuid() == 0:
        raise ValueError('Run Matrix Setup as your desktop user, without sudo.')
    distro.check_host()
    if distro.NOTICE:
        print(distro.NOTICE)
    selected = components(profile)
    dependencies(selected)
    backup = install.install(selected, print, profile=profile)
    print(f'Matrix is installed. Recovery folder: {backup}')


if __name__ == '__main__':
    try:
        main(sys.argv[1] if len(sys.argv) == 2 else '')
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f'Matrix setup failed. {error}')
