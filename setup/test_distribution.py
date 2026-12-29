"""Offline platform checks. No desktop or package manager is changed."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import distribution as distro


class PlatformTests(unittest.TestCase):
    def setUp(self):
        for override in (
            patch.object(distro, 'UBUNTU', True),
            patch.object(distro, 'OS', {'ID': 'ubuntu', 'VERSION_ID': '26.04'}),
            patch.dict(os.environ, XDG_CURRENT_DESKTOP='ubuntu:GNOME'),
            patch.object(distro.platform, 'machine', return_value='x86_64'),
            patch.object(distro.shutil, 'which', side_effect=lambda tool: '/usr/bin/' + tool),
        ):
            self.enterContext(override)
        self.version = self.enterContext(patch.object(subprocess, 'check_output',
                                                      return_value='GNOME Shell 50.1\n'))
        self.query = self.enterContext(patch.object(subprocess, 'run'))

    def test_selected_ubuntu_components(self):
        for version, major in distro.UBUNTU_SHELL.items():
            with self.subTest(version=version):
                distro.OS['VERSION_ID'] = version
                self.version.return_value = f'GNOME Shell {major}.0'
                self.query.return_value = subprocess.CompletedProcess(
                    [], 1, stdout='fish installed\nptyxis config-files\n')
                self.assertEqual(distro.missing_packages({'terminal', 'profile'}), ['ptyxis'])
                self.assertEqual(self.query.call_args.args[0][-2:], ['fish', 'ptyxis'])
                self.assertEqual(distro.install_command(['ptyxis']),
                                 ['/usr/bin/apt-get', '-y', '--no-remove', 'install', 'ptyxis'])
                self.assertEqual(distro.missing_packages({'gtk'}), [])

    def test_unsupported_before_package_query(self):
        for version, arch, session, shell in [
            ('24.04', 'x86_64', 'ubuntu:GNOME', '46.0'),
            ('26.04', 'x86_64', 'ubuntu:GNOME', '51.50'),
            ('26.04', 'aarch64', 'ubuntu:GNOME', '50.1'),
            ('26.10', 'x86_64', 'KDE', '51.0'),
        ]:
            with self.subTest(version=version, arch=arch, session=session, shell=shell):
                distro.OS['VERSION_ID'] = version
                distro.platform.machine.return_value = arch
                os.environ['XDG_CURRENT_DESKTOP'] = session
                self.version.return_value = 'GNOME Shell ' + shell
                with self.assertRaises(ValueError):
                    distro.missing_packages({'shell'})
        self.query.assert_not_called()

    def test_stop_on_broken_package_database(self):
        self.query.return_value = subprocess.CompletedProcess([], 2, stdout='', stderr='failed')
        with self.assertRaisesRegex(RuntimeError, 'failed'):
            distro.missing_packages({'shell'})

    def test_only_known_package_names(self):
        for invalid in ([], ['fish', '--help'], ['python3.12'], ['other']):
            with self.assertRaises(ValueError):
                distro.install_command(invalid)

    def test_fedora(self):
        distro.UBUNTU = False
        distro.shutil.which.side_effect = lambda tool: None if tool == 'pw-record' else tool
        self.assertEqual(distro.missing_packages({'timing'}), ['pipewire-utils'])
        self.assertEqual(distro.install_command(['pipewire-utils']),
                         ['/usr/bin/dnf', '-y', 'install', 'pipewire-utils'])
        self.assertFalse(distro.dock_present())
        self.version.assert_not_called()
        self.query.assert_not_called()


if __name__ == '__main__':
    unittest.main()
