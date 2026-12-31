"""Offline platform checks. No desktop or package manager is changed."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import mock_open, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import distribution as distro
import quick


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

    def test_vnni_required_on_all_visible_processors(self):
        for cpuinfo, expected in [
            ('flags : avx_vnni\nflags : avx512_vnni\n', True),
            ('flags : avx_vnni\nflags : avx2\n', False),
            ('flags : avx_vnni_int8\n', False),
            ('', False),
        ]:
            with self.subTest(cpuinfo=cpuinfo), patch('builtins.open', mock_open(read_data=cpuinfo)):
                self.assertEqual(distro.has_vnni(), expected)
        with patch('builtins.open', side_effect=PermissionError):
            self.assertFalse(distro.has_vnni())

    def test_unsupported_processor_keeps_regular_lyrics(self):
        with patch.object(distro, 'has_vnni', return_value=False), patch('builtins.print') as output:
            for profile in ('shell', 'full'):
                selection = quick.components(profile)
                self.assertIn('shell', selection)
                self.assertNotIn('timing', selection)
                self.assertNotIn('timing', quick.install.Plan(
                    quick.install.profile_defaults(profile), profile=profile).selected)
                self.assertIn('VNNI', output.call_args.args[0])
        self.query.assert_not_called()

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
        distro.OS = {'ID': 'fedora', 'VERSION_ID': '45'}
        distro.shutil.which.side_effect = lambda tool: None if tool == 'pw-record' else tool
        self.assertEqual(distro.missing_packages({'timing'}), ['pipewire-utils'])
        self.assertEqual(distro.install_command(['pipewire-utils']),
                         ['/usr/bin/dnf', '-y', 'install', 'pipewire-utils'])
        self.assertFalse(distro.dock_present())
        self.version.assert_not_called()
        self.query.assert_not_called()


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(distro, 'UBUNTU', False))
        self.enterContext(patch.object(distro, 'OS', {'ID': 'arch'}))
        self.enterContext(patch.object(distro, 'has_vnni', return_value=True))

    def test_family_aliases_and_commands(self):
        for system, like, manager, flags in [
            ('debian', '', 'apt-get', ['--no-remove', 'install']),
            ('pop', 'ubuntu debian', 'apt-get', ['--no-remove', 'install']),
            ('nobara', 'fedora', 'dnf', ['install']),
            ('arch', '', 'pacman', ['-S', '--needed']),
            ('cachyos', 'arch', 'pacman', ['-S', '--needed']),
            ('endeavouros', '', 'pacman', ['-S', '--needed']),
            ('opensuse-tumbleweed', 'suse', 'zypper', ['install']),
        ]:
            with self.subTest(system=system):
                distro.OS.update(ID=system, ID_LIKE=like)
                self.assertFalse(distro.tested())
                self.assertEqual(distro.install_command(['fish'], interactive=True),
                                 ['/usr/bin/' + manager, *flags, 'fish'])
                for bad in ([], ['--force'], ['fish', '--help'], ['bash -c whoami']):
                    with self.assertRaises(ValueError):
                        distro.install_command(bad)

    def test_host_gate(self):
        with patch.object(distro.platform, 'machine', return_value='x86_64'), \
                patch.dict(os.environ, XDG_CURRENT_DESKTOP='GNOME'), \
                patch.object(distro.shutil, 'which', return_value='/usr/bin/gnome-shell'), \
                patch.object(distro.subprocess, 'check_output') as version:
            for major in ('50', '51'):
                version.return_value = f'GNOME Shell {major}.2'
                distro.check_host()
            for other in ('GNOME Shell 49.51', 'GNOME Shell 52', 'GNOME Shell 510.0'):
                version.return_value = other
                with self.assertRaises(ValueError):
                    distro.check_host()

    def test_arch_tools_and_profile_boundaries(self):
        with patch.object(distro.shutil, 'which', return_value=None):
            self.assertEqual(distro.missing_packages({'timing'}), ['pipewire', 'pipewire-audio', 'wireplumber'])
            with patch('builtins.print'):
                self.assertEqual(quick.components('shell'), {'shell', 'shortcuts'})
                self.assertEqual(quick.components('full'), {
                    'files', 'defaults', 'terminal', 'profile', 'gtk', 'wallpaper', 'shell', 'shortcuts', 'notes', 'clock'})
        with patch.object(distro.shutil, 'which', return_value='/usr/bin/present'), \
                patch.object(distro, 'has_venv', return_value=True):
            self.assertEqual(distro.timing_tools(), ('python3.14',))
            self.assertIn('timing', quick.components('shell'))

    def test_minimal_gnome_tour_dependencies(self):
        absent = {'gnome-control-center', 'gnome-session-quit'}
        with patch.object(distro.shutil, 'which', side_effect=lambda cmd: None if cmd in absent else cmd):
            for name, package in [('arch', 'gnome-session'), ('debian', 'gnome-session-bin'),
                                  ('opensuse-tumbleweed', 'gnome-session'), ('fedora', 'gnome-session')]:
                with self.subTest(name=name):
                    distro.OS['ID'] = name
                    missing = distro.missing_packages({'shell'})
                    self.assertEqual(missing, ['gnome-control-center', package])
                    self.assertEqual(distro.install_command(missing)[-2:], missing)
                    self.assertEqual(distro.missing_packages({'terminal'}), [])
                    with self.assertRaisesRegex(ValueError, package):
                        distro.verify_dependencies({'shell'})

    def test_working_venv_preferred_to_missing_ensurepip(self):
        with patch.object(distro.shutil, 'which', side_effect=lambda cmd: '/usr/bin/' + cmd), \
                patch.object(distro, 'has_venv', side_effect=lambda cmd: cmd == 'python3.12'):
            self.assertEqual(distro.venv_python(), 'python3.12')
            self.assertTrue(distro.timing_available())
            self.assertIn('timing', quick.components('full'))

    def test_parallel_interpreter_on_tumbleweed_only(self):
        distro.OS['ID'] = 'opensuse-tumbleweed'
        with patch.object(distro.shutil, 'which', side_effect=lambda name: None if name.startswith('python') else name), \
                patch.object(distro, 'automatic', return_value=True) as automatic:
            self.assertTrue(distro.timing_available())
            self.assertEqual(distro.missing_packages({'timing'}), ['python314'])
            self.assertEqual(distro.install_command(['python314'], interactive=True),
                             ['/usr/bin/zypper', 'install', 'python314'])
            self.assertEqual(distro.missing_packages({'shell'}), [])
            automatic.return_value = False
            self.assertFalse(distro.timing_available())
            distro.OS['ID'] = 'opensuse-leap'
            self.assertIsNone(distro.venv_python())
            with self.assertRaises(ValueError):
                distro.install_command(['python314'])

    def test_no_previous_folder_handler_and_upgrades(self):
        from gi.repository import Gio
        from unittest.mock import Mock
        record = Mock()
        record.is_file.return_value = False
        with patch.object(Gio.AppInfo, 'get_default_for_type') as lookup:
            lookup.return_value = None
            self.assertFalse(quick.install.folder_default_available(record))
            lookup.return_value = Mock()
            lookup.return_value.get_id.return_value = 'org.gnome.Nautilus.desktop'
            self.assertTrue(quick.install.folder_default_available(record))
            lookup.return_value.get_id.return_value = quick.install.APP + '.desktop'
            self.assertFalse(quick.install.folder_default_available(record))
            record.is_file.return_value = True
            record.read_text.return_value = '{"default": "org.gnome.Nautilus.desktop"}'
            self.assertTrue(quick.install.folder_default_available(record))
            record.read_text.return_value = '{"default": "org.gnome.Nautilus.desktop", "restored": true}'
            self.assertFalse(quick.install.folder_default_available(record))

    def test_unrecognized_and_read_only_hosts(self):
        distro.OS['ID'] = 'unknown'
        self.assertIsNone(distro.manager())
        with self.assertRaises(ValueError):
            distro.install_command(['fish'])
        with patch.object(distro, 'missing_packages', return_value=[]) as missing, \
                patch.object(subprocess, 'run') as command:
            quick.dependencies({'shell'})
            missing.assert_called_once_with({'setup', 'shell'})
            missing.return_value = ['gjs']
            with self.assertRaisesRegex(ValueError, 'gjs'):
                quick.dependencies({'shell'})
            command.assert_not_called()
        distro.OS['ID'] = 'arch'
        with patch.object(Path, 'is_file', return_value=True), \
                patch.object(os, 'statvfs') as fs:
            fs.return_value.f_flag = os.ST_RDONLY
            self.assertFalse(distro.automatic())

    def test_no_install_if_dependency_transaction_failed(self):
        with patch.object(distro, 'check_host'), patch.object(os, 'geteuid', return_value=1000), \
                patch.object(distro, 'automatic', return_value=True), \
                patch.object(distro, 'timing_available', return_value=True), \
                patch.object(distro, 'missing_packages', return_value=['gjs']), \
                patch.object(distro.shutil, 'which', return_value='/usr/bin/sudo'), \
                patch('builtins.open'), patch('builtins.print'), \
                patch.object(subprocess, 'run') as command, patch.object(quick.install, 'install') as install:
            with self.assertRaisesRegex(ValueError, 'gjs'):
                quick.main('shell')
            self.assertEqual(command.call_args.args[0], ['sudo', '/usr/bin/pacman', '-S', '--needed', 'gjs'])
            command.side_effect = subprocess.CalledProcessError(1, 'pacman')
            with self.assertRaises(subprocess.CalledProcessError):
                quick.main('shell')
            install.assert_not_called()


if __name__ == '__main__':
    unittest.main()
