"""Offline round trips with a temporary HOME, keyfile backend and no desktop bus."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SETUP = Path(__file__).resolve().parent
PROGRAM = SETUP/'uninstall.py'


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='matrix restore ')))
        self.home = self.base/'home'
        self.data = self.base/'data'
        self.state = self.base/'state'
        self.config = self.base/'config'
        self.root = self.state/'matrix-setup'
        self.index = self.root/'original.json'
        self.command = self.home/'.local/bin/matrix-uninstall'
        self.env = {**os.environ, 'HOME': str(self.home), 'XDG_DATA_HOME': str(self.data),
                    'XDG_CONFIG_HOME': str(self.config), 'XDG_STATE_HOME': str(self.state),
                    'XDG_RUNTIME_DIR': str(self.base/'runtime'), 'XDG_CACHE_HOME': str(self.base/'cache'),
                    'GSETTINGS_BACKEND': 'keyfile', 'GIO_USE_VFS': 'local',
                    'DBUS_SESSION_BUS_ADDRESS': 'unix:path=/dev/null'}
        for key in ('HOME', 'XDG_RUNTIME_DIR','XDG_DATA_HOME','XDG_CONFIG_HOME'):
            Path(self.env[key]).mkdir(mode=0o700)
        for key in ('WAYLAND_DISPLAY', 'DISPLAY', 'GSETTINGS_SCHEMA_DIR'):
            self.env.pop(key, None)

    def run_cmd(self, *args, reply='', fail=False):
        result = subprocess.run(args, env=self.env, text=True, input=reply,
                                capture_output=True, timeout=45)
        self.assertEqual(bool(result.returncode), fail, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def code(self, script, **kwargs):
        return self.run_cmd('/usr/bin/python3', '-IB', '-c',
                            f'import sys; sys.path.insert(0, {str(SETUP)!r}); import install, uninstall\n' + script,
                            **kwargs)

    def settings(self, method, schema, key, *args):
        return self.run_cmd('gsettings', method, schema, key, *args).strip()

    def test_profile_allowlist_before_any_writes(self):
        self.code("""
assert install.profile_defaults() == install.profile_defaults('full') == {
    'shell', 'timing', 'shortcuts', 'wallpaper', 'gtk', 'files', 'defaults', 'terminal', 'clock', 'notes'}
assert install.profile_defaults('shell') == {'shell', 'shortcuts', 'timing'}
for selection in ({'shortcuts'}, *({'shell', key} for key in
        ('terminal', 'profile', 'files', 'defaults', 'clock', 'notes', 'future-tool'))):
    assert install.preflight(selection, profile='shell')
    try:
        install.install(selection, print, profile='shell')
    except ValueError as error:
        assert 'Shell Only' in str(error)
    else:
        raise AssertionError(selection)
assert install.preflight({'shell'}, profile='unknown')
""")
        self.assertFalse(self.root.exists())

    def test_independent_utilities_and_user_data(self):
        personal = self.data/'matrix-notes/private.txt'
        personal.parent.mkdir()
        personal.write_text('keep')
        self.code("install.install({'clock'}, print)")
        app = self.data/'matrix-apps'
        self.assertTrue((app/'clock.py').is_file())
        self.assertFalse((app/'notes.py').exists())
        self.code("install.install({'notes'}, print)")
        self.assertTrue((app/'notes.py').is_file())
        self.code("install.install({'shell'}, print, profile='shell')")
        self.assertTrue((app/'clock.py').is_file())
        for name in ('Notes', 'Clock'):
            self.run_cmd('desktop-file-validate', self.data/f'applications/io.github.mttcn83.Matrix{name}.desktop')
        self.run_cmd(self.command, '--yes')
        self.assertEqual(personal.read_text(), 'keep')
        self.assertFalse(any(app.iterdir()) if app.exists() else False)

    def test_shell_only_nightshift_cleanup(self):
        bg = 'org.gnome.desktop.background'
        self.settings('set', bg, 'picture-uri', 'file:///before.png')
        self.code("install.install({'shell'}, print, profile='shell')")
        image = self.data/'gnome-shell/extensions/tubes@local/nightshift/02-2160.png'
        self.assertTrue(image.is_file())
        for key in ('picture-uri', 'picture-uri-dark'):
            self.settings('set', bg, key, image.as_uri())
        self.run_cmd(self.command, '--yes')
        self.assertEqual(self.settings('get', bg, 'picture-uri'), "'file:///before.png'")
        self.assertFalse(image.exists())

    def test_shell_only_keeps_folders_and_terminal(self):
        mime = self.config/'mimeapps.list'
        mime.write_text('[Default Applications]\ninode/directory=my.files.desktop;\n')
        fish = self.config/'fish/functions/fish_prompt.fish'
        fish.parent.mkdir(parents=True)
        fish.write_text('my prompt')
        self.settings('set', 'org.gnome.shell', 'favorite-apps', "['my.files.desktop']")
        self.code("""
from pathlib import Path
# No dependency on files/, terminal/ or downloaded model assets.
install.TERMINAL = install.FILES = Path.home()/'absent'
selected = install.profile_defaults('shell') - {'timing'}
assert not install.preflight(selected, profile='shell')
install.install(selected, print, profile='shell')
""")
        marker = self.root/'profile'
        self.assertEqual(marker.read_text().strip(), 'shell')
        for entry in ('gnome-shell/extensions/tubes@local/extension.js',
                      'gnome-shell/extensions/shortcuts@matrix.local/extension.js',
                      'matrix-tour/tour.py', 'applications/io.github.mttcn83.MatrixSettings.desktop'):
            self.assertTrue((self.data/entry).is_file(), entry)
        for entry in ('matrix-files', 'matrix-tour/koi.py', 'applications/io.local.MatrixFiles.desktop',
                      'matrix-apps/quietguard.py', 'dbus-1/services/org.freedesktop.FileManager1.service',
                      'backgrounds/Matrix', 'org.gnome.Ptyxis/palettes/matrix.palette'):
            self.assertFalse((self.data/entry).exists(), entry)
        self.assertFalse((self.config/'gtk-4.0/gtk.css').exists())
        self.assertFalse((self.home/'.local/bin/picofetch').exists())
        for installed in (True, False):
            if not installed:
                self.run_cmd(self.command, '--yes')
                self.assertFalse(marker.exists())
            self.assertEqual(mime.read_text(), '[Default Applications]\ninode/directory=my.files.desktop;\n')
            self.assertEqual(fish.read_text(), 'my prompt')
            self.assertEqual(self.settings('get', 'org.gnome.shell', 'favorite-apps'), "['my.files.desktop']")

    def test_tour_profile_survives_failed_upgrade(self):
        marker = self.root/'profile'
        self.code("""
edits = [('org.gnome.shell.extensions.tubes', 'icon-style', None, "'original'")]
install.install({'shell'}, print, edits, profile='shell')
""")
        output = self.code("""
from unittest.mock import patch
edits = [('org.gnome.shell.extensions.tubes', 'icon-style', None, "'mono'")]
with patch.object(uninstall, 'write_index', side_effect=OSError('disk full')):
    install.install({'shell'}, print, edits)
""", fail=True)
        self.assertIn('Previous files and preferences restored', output)
        self.assertEqual(marker.read_text().strip(), 'shell')
        schemas = self.data/'gnome-shell/extensions/tubes@local/schemas'
        self.assertEqual(self.run_cmd('gsettings', '--schemadir', schemas, 'get',
                                     'org.gnome.shell.extensions.tubes', 'icon-style').strip(), "'original'")
        self.assertFalse((self.data/'matrix-tour/koi.py').exists())
        self.code("install.install({'shell'}, print)")
        self.assertEqual(marker.read_text().strip(), 'full')
        self.assertTrue((self.data/'matrix-tour/koi.py').is_file())
        self.code("install.install({'shell'}, print, profile='shell')")
        self.assertEqual(marker.read_text().strip(), 'shell')
        self.run_cmd(self.command, '--yes')
        self.assertFalse(marker.exists())
        self.assertFalse((self.data/'matrix-tour/koi.py').exists())

    def test_reinstall_restore_and_fresh_start(self):
        bg = 'org.gnome.desktop.background'
        self.settings('set', bg, 'picture-uri', "'file:///original.jpg'")
        self.settings('set', bg, 'picture-options', "'centered'")
        self.code("install.install({'wallpaper'}, print)")
        self.assertTrue(os.access(self.command, os.X_OK))
        self.settings('set', bg, 'picture-uri', "'file:///between.jpg'")
        self.code("install.install({'gtk','wallpaper'}, print)")
        css = self.config/'gtk-4.0/gtk.css'
        css.write_text('my edits')
        self.assertIn('picture-uri', self.run_cmd(self.command, '--dry-run'))
        self.assertIn('Cancelled', self.run_cmd(self.command, reply='n\n'))
        self.assertTrue(css.exists())
        self.assertIn('tubes-d.jxl', self.settings('get', bg, 'picture-uri'))
        self.run_cmd(self.command, reply='yes\n')
        self.assertFalse(self.command.exists())
        self.assertEqual(self.settings('get', bg, 'picture-uri'), "'file:///original.jpg'")
        self.assertEqual(self.settings('get', bg, 'picture-options'), "'centered'")
        self.assertNotIn('picture-uri-dark=', (self.config/'glib-2.0/settings/keyfile').read_text())
        self.assertFalse(css.exists())
        self.assertEqual(next(self.root.glob('removed-*/*-gtk.css')).read_text(), 'my edits')
        self.assertIn('Nothing changed', self.run_cmd(PROGRAM, '--yes'))
        self.settings('set', bg, 'picture-uri', "'file:///second.jpg'")
        self.code("install.install({'wallpaper'}, print)")
        self.run_cmd(self.command, '--yes')
        self.assertEqual(self.settings('get', bg, 'picture-uri'), "'file:///second.jpg'")

    def test_reject_bad_records_and_symlinks_before_changes(self):
        self.code("install.install({'gtk'}, print)")
        contents = self.index.read_text()
        target = self.config/'gtk-4.0/gtk.css'
        value = target.read_bytes()
        other = self.home/'private'
        other.write_text('preserve')
        for illegal in (str(other), str(self.config/'gtk-3.0/../../home/private')):
            bad = json.loads(contents)
            bad['files'][illegal] = {'original': None}
            self.index.write_text(json.dumps(bad))
            self.assertIn('Unexpected recovery', self.run_cmd(self.command,'--yes',fail=True))
        self.index.write_text(contents)
        target.unlink()
        target.symlink_to(other)
        self.assertIn('symbolic link', self.run_cmd(self.command, '--yes', fail=True))
        self.assertEqual(other.read_text(), 'preserve')
        self.assertTrue(self.command.is_file())
        self.assertEqual((self.config/'gtk-3.0/gtk.css').read_bytes(), value)

    def test_old_file_and_failed_removal(self):
        target = self.config/'gtk-4.0/gtk.css'
        target.parent.mkdir(parents=True)
        target.write_text('my original')
        self.code("""
from pathlib import Path
import os
path = Path(os.environ['XDG_CONFIG_HOME'])/'gtk-4.0/gtk.css'
install.LEGACY['gtk.css'] = install.digest(path)
install.install({'gtk','wallpaper'}, print)
""")
        backup = next(self.root.glob('backup-*/*-gtk.css'))
        backup.write_text('wrong')
        self.assertIn('changed', self.run_cmd(self.command, '--yes', fail=True))
        self.assertNotEqual(target.read_text(), 'my original')
        backup.write_text('my original')
        self.code("""
from unittest.mock import patch
sys.argv = ['matrix-uninstall','--yes']
with patch.object(uninstall, 'write_index', side_effect=OSError('simulated disk error')):
    uninstall.main()
""", fail=True)
        self.assertTrue(self.command.is_file())
        self.assertIn('tubes-d.jxl', self.settings('get', 'org.gnome.desktop.background','picture-uri'))
        self.assertNotEqual(target.read_text(), 'my original')
        self.run_cmd(self.command, '--yes')
        self.assertEqual(target.read_text(), 'my original')

    def test_first_install_keeps_an_active_dock(self):
        shell = 'org.gnome.shell'
        before = ['dash-to-dock@micxgx.gmail.com']
        self.settings('set',shell,'enabled-extensions',repr(before))
        self.code("install.install({'shell'}, print)")
        # Read with a separate process, just like Settings after the installer exits.
        self.code("""
cfg=install.local_settings(install.Plan({'shell'}).extensions/'tubes@local')
assert not cfg.get_boolean('dock-enabled')
assert cfg.set_boolean('dock-enabled',True)
cfg.sync()
""")
        self.code("install.install({'shell'}, print)")
        self.code("assert install.local_settings(install.Plan({'shell'}).extensions/'tubes@local').get_boolean('dock-enabled')")
        self.assertEqual(self.settings('get',shell,'enabled-extensions'),repr(before+['tubes@local']))
        self.run_cmd(self.command,'--yes')
        self.assertEqual(self.settings('get',shell,'enabled-extensions'),repr(before))

    def test_files_update_recognizes_only_generated_bytecode(self):
        self.code("""
from pathlib import Path
base=Path.home()/'app'
base.mkdir()
(base/'browser.py').write_text('unchanged')
expected=uninstall.fingerprint(base)
cache=base/'__pycache__'
cache.mkdir()
file=cache/'browser.cpython-315.pyc'
file.write_bytes(b'cache')
assert uninstall.fingerprint(base,ignore_app_cache=True)==expected
assert uninstall.fingerprint(base)!=expected
extra=cache/'unknown.cpython-315.pyc'
extra.write_bytes(b'private')
assert uninstall.fingerprint(base,ignore_app_cache=True)!=expected
extra.unlink()
file.unlink()
file.symlink_to(base/'browser.py')
assert uninstall.fingerprint(base,ignore_app_cache=True)!=expected
""")

    def test_gui_update_preserves_profile_and_rolls_back(self):
        self.code("""
from unittest.mock import patch
from pathlib import Path
import shutil, json
plan=install.Plan({'shell'})
previous=plan.home/'previous'
shutil.copytree(install.DESKTOP,previous)
info=previous/'tubes@local/metadata.json'
meta=json.loads(info.read_text())
meta['version-name']='v0.1.0'
info.write_text(json.dumps(meta))
with patch.object(install,'DESKTOP',previous):
    install.install({'shell'},print,profile='shell')
shell=plan.extensions/'tubes@local'
before=uninstall.fingerprint(shell)
install.run('gsettings','set','org.gnome.desktop.interface','color-scheme','default')
install.run('gsettings','set','org.gnome.shell','disabled-extensions',"['tubes@local']")
for current,reason in [('v0.1.1','has changed'),('v0.1.0','restored')]:
    with patch.object(uninstall,'write_index',side_effect=OSError('disk error')):
        try: install.upgrade(current,print)
        except (ValueError,RuntimeError) as err: assert reason in str(err),err
        else: raise AssertionError('expected failure')
        assert uninstall.fingerprint(shell)==before
install.upgrade('v0.1.0',print)
assert uninstall.fingerprint(shell)!=before
assert plan.tour_profile.read_text().strip()=='shell'
assert not plan.pico.exists() and not plan.runtime.exists() and not (plan.extensions/'shortcuts@matrix.local').exists()
assert 'default' in install.run('gsettings','get','org.gnome.desktop.interface','color-scheme')
assert 'tubes@local' in install.run('gsettings','get','org.gnome.shell','disabled-extensions')
""")
        self.run_cmd(self.command,'--yes')
        self.assertFalse((self.data/'gnome-shell/extensions/tubes@local').exists())

    def test_retire_old_worker_without_vnni_and_restore_on_failure(self):
        self.code("""
from pathlib import Path
from unittest.mock import patch
import timing
profile='shell'
plan=install.Plan({'shell'},profile=profile)
plan.pico.mkdir(parents=True)
original=plan.pico/'reader.py'
original.write_text('previous worker')
marker=plan.pico/timing.MARKER
marker.write_text(timing.PREVIOUS_DIGEST)
with patch.object(install.distro,'has_vnni',return_value=False):
    with patch.object(uninstall,'write_index',side_effect=OSError('disk error')):
        try: install.install({'shell','timing'},print,profile=profile)
        except RuntimeError as error: assert 'restored' in str(error),error
        else: raise AssertionError('expected rollback')
    assert original.read_text()=='previous worker'
    assert timing.installed_digest(plan.pico)==timing.PREVIOUS_DIGEST
    backup=Path(install.install({'shell','timing'},print,profile=profile))
    assert not plan.pico.exists()
    assert next(backup.glob('*-pico/reader.py')).read_text()=='previous worker'
""")
        self.run_cmd(self.command, '--yes')
        self.assertEqual((self.data/'tubes-matrix/pico/reader.py').read_text(), 'previous worker')

    def test_preserve_other_docks_when_matrix_dock_is_off(self):
        shell = 'org.gnome.shell'
        docks = ['ubuntu-dock@ubuntu.com', 'dash-to-dock@micxgx.gmail.com']
        self.settings('set', shell, 'enabled-extensions', repr(docks))
        self.code("""
from unittest.mock import patch
with patch.object(install.distro, 'dock_present', return_value=True):
    install.install({'shell'}, print,
        [('org.gnome.shell.extensions.tubes', 'dock-enabled', None, 'false')])
    install.install({'shell'}, print)
""")
        self.assertEqual(self.settings('get', shell, 'enabled-extensions'), repr(docks+['tubes@local']))
        self.assertNotIn(docks[0], self.settings('get', shell, 'disabled-extensions'))
        self.run_cmd(self.command, '--yes')
        self.assertEqual(self.settings('get', shell, 'enabled-extensions'), repr(docks))

    def test_ubuntu_extension_lists_and_tour(self):
        shell = 'org.gnome.shell'
        extensions = ['ubuntu-dock@ubuntu.com','another@local']
        self.settings('set', shell, 'enabled-extensions', repr(extensions))
        self.settings('set', shell, 'disabled-extensions', "['tubes@local']")
        self.code("""
from unittest.mock import patch
with patch.object(install.distro, 'dock_present', return_value=True):
    install.install({'shell','shortcuts'}, print)
""")
        self.assertIn('tubes@local',self.settings('get',shell,'enabled-extensions'))
        self.settings('set', shell, 'enabled-extensions',
                      repr(['another@local','tubes@local','shortcuts@matrix.local','added@local']))
        self.settings('set','org.gnome.desktop.wm.keybindings','toggle-fullscreen',"['<Super>f']")
        self.run_cmd(self.command,'--yes')
        self.assertEqual(self.settings('get', shell, 'enabled-extensions'), repr(extensions + ['added@local']))
        self.assertEqual(self.settings('get', shell, 'disabled-extensions'), "['tubes@local']")
        self.assertNotIn('toggle-fullscreen=', (self.config/'glib-2.0/settings/keyfile').read_text())
        self.assertFalse((self.data/'gnome-shell/extensions/tubes@local').exists())

    def test_upgrade_of_legacy_shared_settings(self):
        # First setup changed these memberships. The second install made
        # no changes to the lists, but removal still has to unwind the first.
        shell = 'org.gnome.shell'
        self.settings('set', shell, 'enabled-extensions', "['keep@local', 'tubes@local']")
        self.settings('set', shell, 'favorite-apps', "['io.local.MatrixFiles.desktop']")
        backup = self.root/'backup-previous'
        backup.mkdir(parents=True)
        manifest = self.root/'installed.json'
        manifest.write_text('{}')
        (backup/'restore.json').write_text(json.dumps({
            'files': {str(manifest): None},
            'settings': {shell: {'enabled-extensions': "['keep@local']",
                                 'favorite-apps': "['org.gnome.Nautilus.desktop']"}}}))
        self.code("install.install({'shell'}, print)")
        self.run_cmd(self.command, '--yes')
        self.assertEqual(self.settings('get', shell, 'enabled-extensions'), "['keep@local']")
        self.assertEqual(self.settings('get', shell, 'favorite-apps'), "['org.gnome.Nautilus.desktop']")

    def test_old_bundle(self):
        wallpaper = self.data/'backgrounds/Matrix/tubes-d.jxl'
        wallpaper.parent.mkdir(parents=True)
        wallpaper.write_bytes(b'matrix')
        backup = self.root/'backup-previous'
        backup.mkdir(parents=True)
        (backup/'00-tubes-d.jxl').write_bytes(b'original')
        manifest = self.root/'installed.json'
        manifest.write_text('{}')
        (backup/'restore.json').write_text(json.dumps({
            'files': {str(wallpaper): '00-tubes-d.jxl', str(manifest): None},
            'settings': {'org.gnome.desktop.background': {'picture-uri': "'file:///old.jpg'"}}}))
        self.assertIn('Older installer',self.run_cmd(PROGRAM,'--yes'))
        self.assertEqual(wallpaper.read_bytes(), b'original')
        self.assertEqual(self.settings('get','org.gnome.desktop.background','picture-uri'),"'file:///old.jpg'")


if __name__ == '__main__':
    unittest.main()
