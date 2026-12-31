"""Run from qa.sh inside an isolated GNOME session with a temporary home."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tour
from controls import SHELL, SHORTCUTS, WINDOWS, extension_settings
from tour import Adw, GLib, Gtk
import wizard
from wizard import Setup
import cursor
import distribution as distro

out=Path(os.environ['RUN'])
if Path.home()!=out/'home' or not (out/'.isolated-setup').is_file() or os.environ.get('GSETTINGS_BACKEND')!='keyfile':
    raise SystemExit('Use qa.sh from a built setup bundle.')
app=Adw.Application(application_id='io.local.MatrixSetup.Test')
success=False


def capture(win,name):
    paint=Gtk.WidgetPaintable.new(win)
    # A finished Gtk.Stack transition can precede the first painted frame.
    # Require a real, nonempty render node before saving the screenshot.
    node=None
    def ready():
        nonlocal node
        if not win.get_mapped() or not win.get_width() or not win.get_height():
            return False
        snap=Gtk.Snapshot()
        paint.snapshot(snap,win.get_width(),win.get_height())
        node=snap.to_node()
        return node is not None

    yield from wait_for(ready)
    texture=win.get_renderer().render_texture(node,None)
    assert texture.save_to_png(str(out/(name+'.png')))


def wait_for(check):
    until=time.monotonic()+35
    while not check():
        assert time.monotonic()<until, 'Timed out waiting for UI'
        yield 40


def suite():
    global success
    w=app.get_active_window()
    assert isinstance(w,Setup)
    if distro.dock_present():
        before = {'enabled-extensions': [distro.UBUNTU_DOCK, 'keep@local'],
                  'disabled-extensions': ['off@local', 'tubes@local']}
        for key, values in before.items():
            subprocess.run(['gsettings','set','org.gnome.shell',key,repr(values)], check=True)
        # A partial install and subsequent upgrade must leave session extensions
        # alone until the desktop itself is selected.
        wizard.install.install({'files', 'terminal'}, lambda message: None)
        def check_original_extensions():
            for key, values in before.items():
                value = subprocess.check_output(['gsettings','get','org.gnome.shell',key],text=True)
                assert ast.literal_eval(value) == values
        check_original_extensions()
        # Fail after switching docks to verify the rollback restores both lists.
        with patch.object(wizard.install, 'apply_tour', side_effect=RuntimeError('tour failure')):
            try:
                wizard.install.install({'shell'}, lambda message: None)
            except RuntimeError as error:
                assert 'tour failure' in str(error) and 'Previous files and preferences restored' in str(error)
            else:
                raise AssertionError('Setup did not reach the simulated failure')
        check_original_extensions()
        assert not (Path(os.environ['XDG_DATA_HOME'])/'gnome-shell/extensions/tubes@local').exists()
    cursor_defaults = cursor.defaults(Path.home(), Path(os.environ['XDG_DATA_HOME']))
    yield from wait_for(lambda: w.tour_pages[0].get_paintable() is not None)
    assert len(tour.TOUR)==9
    assert w.prefs.codename
    dock = w.prefs.rows['dock-enabled']
    assert dock.get_active()
    dock.set_active(False)
    assert (SHELL, 'dock-enabled', None, 'false') in w.prefs.changes()
    dock.set_active(True)
    assert not any(key == 'dock-enabled' for _, key, _, _ in w.prefs.changes())
    assert w.profile_buttons['full'].get_active()
    assert w.selected() == wizard.install.profile_defaults('full')
    # Exercise both keyboard and row selection, and make sure the shell-only
    # preview skips standalone apps even after a full Select all operation.
    assert w.page_key(None,tour.Gdk.KEY_2,0,0)
    assert w.profile_buttons['shell'].get_active()
    assert w.selected() == {'shell', 'timing', 'shortcuts'}
    assert not w.toggles['shell'].get_sensitive()
    assert w.steps == (0,1,2,3,7,8)
    assert w.foot.get_first_child().get_label() == '1  /  6'
    for n in w.steps[1:]:
        w.foot.get_last_child().emit('clicked')
        assert w.index == n
    assert w.foot.get_first_child().get_label() == '6  /  6'
    assert w.page_key(None,tour.Gdk.KEY_Left,0,0) and w.index == 7
    assert w.page_key(None,tour.Gdk.KEY_Right,0,0) and w.index == 8
    w.foot.get_last_child().emit('clicked')
    assert w.pages.get_visible_child_name() == 'choices'
    yield from wait_for(lambda: not w.pages.get_transition_running())
    yield from capture(w,'shell-choices')
    w.select_all()
    assert w.selected() == wizard.install.SHELL_COMPONENTS
    for key in ('files', 'defaults', 'terminal', 'profile', 'notes', 'clock'):
        assert not w.component_rows[key].get_visible()
        assert not w.toggles[key].get_active()
    with patch.object(wizard.distro, 'missing_packages', return_value=[]), \
            patch.object(wizard.install, 'install', return_value=None) as backend:
        w.apply.emit('clicked')
        yield from wait_for(lambda: not w.busy)
        backend.assert_called_once()
        assert backend.call_args.args[0] == wizard.install.SHELL_COMPONENTS
        assert backend.call_args.kwargs == {'profile': 'shell','wallpaper':None}
    w.tour(0)
    w.profile_buttons['full'].get_ancestor(Adw.ActionRow).activate()
    assert w.selected() == wizard.install.profile_defaults('full')
    assert w.toggles['shell'].get_sensitive()
    assert w.steps == tuple(range(len(tour.TOUR)))
    assert w.prefs.changes()==[]
    live=extension_settings(tour.ROOT/'desktop/tubes@local', SHELL)
    hotkeys=extension_settings(tour.ROOT/'desktop/shortcuts@matrix.local', SHORTCUTS)
    native=tour.Gio.Settings.new(WINDOWS)
    # The guided tour is a preview until Install is pressed.
    guard=w.prefs.rows['quietguard-enabled']
    assert not guard.get_active()
    guard.set_active(True)
    assert (SHELL,'quietguard-enabled',None,'true') in w.prefs.changes()
    assert not live.get_boolean('quietguard-enabled')
    icon=w.prefs.rows['icon-style']
    icon.set_selected(1)
    assert live.get_string('icon-style')=='matrix'
    assert (SHELL,'icon-style',None,"'mono'") in w.prefs.changes()
    icon.set_selected(0)
    super_key=w.prefs.rows['super-opens-overview']
    assert super_key.get_active_name()=='launcher'
    super_key.set_active_name('overview')
    assert (SHELL,'super-opens-overview',None,'true') in w.prefs.changes()
    assert not live.get_boolean('super-opens-overview')
    assert live.get_strv('tubes-launcher')==['<Super>slash']
    assert live.get_strv('tubes-overview')==['<Super>w']
    w.prefs.rows['Super + Q'].set_active(False)
    w.prefs.rows['Super + F'].set_active(True)
    w.prefs.rows['Super + Ctrl'].set_active(True)
    correction=w.prefs.rows['lyrics-check-timing']
    assert correction.get_active() and live.get_boolean('lyrics-check-timing')
    correction.set_active(False)
    assert (SHELL,'lyrics-check-timing',None,'false') in w.prefs.changes()
    assert hotkeys.get_strv('matrix-close-under-pointer')==['<Super>q']
    assert '<Super>f' not in native.get_strv('toggle-fullscreen')
    assert live.get_boolean('lyrics-check-timing')
    w.prefs.rows['lyrics-enabled'].set_active(False)
    assert not w.toggles['timing'].get_active()
    w.prefs.rows['lyrics-enabled'].set_active(True)
    assert w.toggles['timing'].get_active()
    w.prefs.rows['lyrics-model'].set_active(False)
    assert not w.toggles['timing'].get_active()
    for n in (tour.Gdk.KEY_2, tour.Gdk.KEY_1):
        assert w.page_key(None,n,0,0)
        assert 'timing' not in w.selected()
    w.prefs.rows['lyrics-model'].set_active(True)
    assert w.toggles['timing'].get_active()
    for n in range(len(tour.TOUR)):
        yield 350
        assert w.pages.get_visible_child_name()==str(n)
        if n==7:
            before=w.background.get_string('picture-uri')
            w.wallpaper_buttons['02'].emit('clicked')
            assert w.background.get_string('picture-uri')==before
            assert w.wallpaper_choice=='02-2400.png', w.wallpaper_choice
        yield from capture(w,'tour-'+str(n))
        w.foot.get_last_child().emit('clicked')
    yield 340
    assert w.pages.get_visible_child_name()=='choices'
    w.select_all()
    assert all(s.get_active() for s in w.toggles.values())
    for child, parent in wizard.PAIRS.items():
        w.toggles[child].set_active(True)
        w.toggles[parent].set_active(False)
        assert not w.toggles[child].get_sensitive() and not w.toggles[child].get_active()
        w.toggles[parent].set_active(True)
        w.toggles[child].set_active(True)
    yield 230
    w.toggles['wallpaper'].set_active(True)
    yield from capture(w,'choices')
    w.apply.emit('clicked')
    yield from wait_for(lambda: not w.busy)
    if w.get_visible_dialog():
        raise RuntimeError(w.get_visible_dialog().get_body())
    assert w.pages.get_visible_child_name()=='done'
    yield 400
    yield from capture(w,'done')
    data=Path(os.environ['XDG_DATA_HOME'])
    for path in ('matrix-files/matrix-engine','fonts/Matrix/MatrixDots.ttf',
                 'matrix-files/reveal.py', 'matrix-files/file_art.py', 'matrix-apps/quietguard.py',
                 'dbus-1/services/org.freedesktop.FileManager1.service',
                 'gnome-shell/extensions/tubes@local/schemas/gschemas.compiled',
                 'gnome-shell/extensions/shortcuts@matrix.local/schemas/gschemas.compiled',
                 'backgrounds/Matrix/tubes-d.jxl',
                 'applications/io.github.mttcn83.MatrixSettings.desktop',
                 'applications/io.github.mttcn83.MatrixTour.desktop',
                 'icons/hicolor/scalable/apps/io.github.mttcn83.MatrixSettings.svg',
                 'icons/hicolor/scalable/apps/io.github.mttcn83.MatrixTour.svg',
                 'matrix-tour/controls.py','matrix-tour/tour.py','matrix-tour/preview.py','matrix-tour/koi.py',
                 'matrix-tour/distribution.py', 'matrix-apps/notes.py', 'matrix-apps/clock.py',
                 'matrix-apps/common.py', 'matrix-apps/style.css',
                 'gnome-shell/extensions/tubes@local/prefs.js',
                 'gnome-shell/extensions/tubes@local/settings.js',
                 'tubes-matrix/pico/Pico-Scribe-Song-CPU/dist/song/song-fast.json',
                 'tubes-matrix/pico/.venv/bin/python', 'tubes-matrix/pico/reader.py',
                 'tubes-matrix/pico/live/live.py', 'tubes-matrix/pico/live/acoustic.py',
                 'tubes-matrix/pico/native/playback.py'):
        assert (data/path).is_file(),path
    wizard.install.timing.verify_payload(data/'tubes-matrix/pico')
    assert not (data/'tubes-matrix/pico/Pico-Scribe-Song').exists()
    for app_name in ['MatrixSettings','MatrixTour','MatrixClock','MatrixNotes']:
        path=data/f'applications/io.github.mttcn83.{app_name}.desktop'
        subprocess.run(['desktop-file-validate',path],check=True)
        assert str(data) in path.read_text()
    assert w.settings_step.get_visible()
    with patch.object(w,'launch') as launch:
        for row in w.settings_step:
            row.emit('activated')
        assert [call.args[0] for call in launch.call_args_list]==['Matrix Settings','GNOME Settings']
        assert launch.call_args_list[0].args[1][-1]==str(w.settings_app)
        assert launch.call_args_list[1].args[1]==['gnome-control-center']
    schemas=data/'gnome-shell/extensions/tubes@local/schemas'
    def read(schema,key):
        directory=data/'gnome-shell/extensions/shortcuts@matrix.local/schemas' if schema==SHORTCUTS else schemas
        return subprocess.check_output(['gsettings','--schemadir',directory,'get',schema,key],text=True).strip()
    if distro.dock_present():
        saved = json.loads((Path(w.backup)/'restore.json').read_text())['settings']['org.gnome.shell']
        assert {k: ast.literal_eval(saved[k]) for k in before} == before
        assert ast.literal_eval(read('org.gnome.shell','disabled-extensions')) == ['off@local', distro.UBUNTU_DOCK]
        assert ast.literal_eval(read('org.gnome.shell','enabled-extensions')) == [
            'keep@local', 'tubes@local', 'shortcuts@matrix.local']
    if distro.UBUNTU:
        worker = data/'tubes-matrix/pico/.venv/bin/python'
        subprocess.run([worker, '-IB', '-c', 'import sys, onnxruntime, numpy, soundfile, soxr; '
                        'assert sys.version_info[:2] == (3,14) and sys.prefix != sys.base_prefix'], check=True)
    if cursor_defaults:
        theme = data/'icons'/cursor.THEME
        assert (theme/'cursors/left_ptr').read_bytes()[:4] == b'Xcur'
        if data != Path.home()/'.local/share':
            assert (Path.home()/'.icons'/cursor.THEME).resolve(strict=True) == theme
        for key, value in cursor_defaults.items():
            assert read(cursor.INTERFACE, key) == value
        for path in (theme/'cursors').iterdir():
            assert path.resolve().parent == theme/'cursors' and path.is_file()
        for name in ('COPYING', 'CREDITS.md', cursor.SOURCE):
            assert (theme/name).read_bytes() == (cursor.FILES/name).read_bytes()
    assert read(SHORTCUTS,'matrix-close-under-pointer')=='@as []'
    assert read(WINDOWS,'toggle-fullscreen')=="['<Super>f']"
    assert read(SHELL,'overview-modifier-chord')=='true'
    assert read(SHELL,'super-opens-overview')=='true'
    assert read(SHELL,'lyrics-check-timing')=='false'
    assert read(SHELL,'quietguard-enabled')=='true'
    dry=tour.Preferences(data, False, w.problem, preview=True)
    dry.super_key()
    dry.rows['super-opens-overview'].set_active_name('launcher')
    assert read(SHELL,'super-opens-overview')=='true'
    dry.shortcuts()
    dry.rows['Super + F'].set_active(False)
    assert read(WINDOWS,'toggle-fullscreen')=="['<Super>f']"
    dry.disconnect()
    missing=tour.Preferences(data, False, w.problem)
    missing.model_available=False
    missing.shortcuts()
    missing.lyrics()
    assert not missing.rows['lyrics-model'].get_sensitive()
    assert not missing.rows['lyrics-model'].get_active()
    assert read(SHELL,'lyrics-model')=='true'
    missing.disconnect()
    with patch.object(distro, 'has_vnni', return_value=False):
        unsupported=tour.Preferences(data, True, w.problem)
        unsupported.shortcuts()
        unsupported.lyrics()
        assert not unsupported.has_bundle and not unsupported.model_available
        assert not unsupported.rows['lyrics-model'].get_sensitive()
        assert 'VNNI' in unsupported.rows['lyrics-model'].get_subtitle()
        assert not unsupported.rows['lyrics-check-timing'].get_visible()
        assert not unsupported.changes()
        unsupported.disconnect()
    for key, expected in {'lyrics-local-worker':'true','lyrics-online':'false',
                          'lyrics-spotify-output':'false','lyrics-brave-output':'false',
                          'lyrics-other-outputs':'false','lyrics-model':'true','lyrics-enabled':'true',
                          'island-hide-maximized':'true','island-full-redraw':'true',
                          'icon-style':"'matrix'"}.items():
        assert subprocess.check_output(['gsettings','--schemadir',schemas,'get',
            'org.gnome.shell.extensions.tubes',key],text=True).strip()==expected,key
    assert (Path.home()/'.local/bin/picofetch').is_file()
    for key in ('picture-uri','picture-uri-dark'):
        assert '02-2400.png' in subprocess.check_output(['gsettings','get','org.gnome.desktop.background',key],text=True)
    for welcome in (True,False):
        viewer=tour.TourWindow(app,welcome=welcome)
        viewer.present()
        yield from wait_for(lambda: viewer.tour_pages[0].get_paintable() is not None)
        if welcome:
            rows=viewer.prefs.rows
            super_key=rows['super-opens-overview']
            assert super_key.get_active_name()=='overview'
            super_key.set_active_name('launcher')
            assert rows['Super + W'].get_active() and rows['Super + /'].get_active()
            assert not rows['Super + Q'].get_active() and rows['Super + F'].get_active()
            assert rows['Super + Ctrl'].get_active()
            capture_key='matrix-monitor-shot'
            actual=viewer.prefs.settings[SHORTCUTS]
            actual.set_strv(capture_key, ['Print','<Shift><Super>s','<Super><Shift>x'])
            rows['Super + Shift + S'].set_active(False)
            assert actual.get_strv(capture_key)==['Print','<Super><Shift>x']
            assert rows['Super + Shift + X'].get_active()
            rows['Super + Shift + S'].set_active(True)
            assert actual.get_strv(capture_key)==['Print','<Super><Shift>x','<Super><Shift>s']
            rows['lyrics-enabled'].set_active(False)
            assert not rows['lyrics-model'].get_visible() and not rows['Super + Shift + Y'].get_visible()
            rows['lyrics-enabled'].set_active(True)
            rows['lyrics-model'].set_active(False)
            assert not rows['lyrics-check-timing'].get_visible()
            rows['lyrics-model'].set_active(True)
            assert rows['lyrics-check-timing'].get_visible()
            rows['Super + Q'].set_active(True)
            rows['Super + F'].set_active(False)
            rows['Super + Ctrl'].set_active(False)
            assert not rows['lyrics-check-timing'].get_active()
            rows['lyrics-check-timing'].set_active(True)
            assert read(SHELL,'lyrics-check-timing')=='true'
            rows['icon-style'].set_selected(2)
            rows['island-hide-maximized'].set_active(False)
            assert rows['island-full-redraw'].get_active()
            rows['island-full-redraw'].set_active(False)
            tour.Gio.Settings.sync()
            assert read(SHELL,'island-full-redraw')=='false'
            assert read(SHELL,'icon-style')=="'original'"
            assert read(SHELL,'super-opens-overview')=='false'
            assert read(WINDOWS,'toggle-fullscreen')=='@as []'
            assert read(SHORTCUTS,'matrix-close-under-pointer')=="['<Super>q']"
            for n in range(len(tour.TOUR)):
                yield from wait_for(lambda: not viewer.pages.get_transition_running())
                if n==7:
                    viewer.wallpaper_buttons['15'].emit('clicked')
                    assert viewer.background.get_string('picture-uri').endswith('15-2400.png')
                yield from capture(viewer, f'welcome-{n}')
                if n+1 < len(tour.TOUR):
                    viewer.foot.get_last_child().emit('clicked')
            with patch.object(tour, 'request_logout') as confirm:
                assert viewer.foot.get_last_child().get_label()=='Log out…'
                viewer.foot.get_last_child().get_prev_sibling().emit('clicked')
                confirm.assert_not_called()
        else:
            assert viewer.prefs.rows['super-opens-overview'].get_active_name()=='launcher'
            assert viewer.prefs.rows['icon-style'].get_selected()==2
            assert not viewer.prefs.rows['island-hide-maximized'].get_active()
            assert not viewer.prefs.rows['island-full-redraw'].get_active()
            assert not viewer.prefs.rows['lyrics-online'].get_active()
            assert not viewer.prefs.rows['lyrics-brave-output'].get_active()
            assert viewer.page_key(None,tour.Gdk.KEY_Right,0,0) and viewer.index==1
            assert viewer.page_key(None,tour.Gdk.KEY_Left,0,0) and viewer.index==0
            jump=viewer.foot.get_last_child().get_prev_sibling()
            assert jump.get_label()=='Skip to settings'
            jump.emit('clicked')
            assert viewer.index==len(tour.TOUR)-1
            assert viewer.foot.get_last_child().get_label()=='Finish'
            viewer.foot.get_last_child().emit('clicked')
        assert not viewer.get_visible()
    with patch.object(tour,'request_logout') as ask:
        assert not ask.called
        w.foot.get_last_child().emit('clicked')
        ask.assert_called_once_with()
    # Test the installed command after the standalone tour has changed preferences.
    # No external account paths may be used by this harness.
    command = Path.home()/'.local/bin/matrix-uninstall'
    assert os.access(command, os.X_OK)
    preview = subprocess.check_output([command, '--dry-run'], text=True)
    assert 'picture-uri' in preview and str(data/'matrix-files') in preview
    assert (data/'matrix-files/matrix-engine').is_file()
    config = Path(os.environ['XDG_CONFIG_HOME'])
    mime = config/'mimeapps.list'
    mime.write_text(mime.read_text().replace('[Default Applications]',
                    '[Default Applications]\ntext/plain=org.gnome.TextEditor.desktop;'))
    subprocess.run([command, '--yes'], check=True)
    assert not command.exists()
    for path in ('matrix-files','tubes-matrix/pico','gnome-shell/extensions/tubes@local',
                 'dbus-1/services/org.freedesktop.FileManager1.service', 'matrix-apps/quietguard.py',
                 'gnome-shell/extensions/shortcuts@matrix.local','backgrounds/Matrix/tubes-d.jxl',
                 'matrix-tour/tour.py','org.gnome.Ptyxis/palettes/matrix.palette'):
        assert not (data/path).exists(), path
    assert not (Path.home()/'.local/bin/matrix-files').is_symlink()
    assert 'io.local.MatrixFiles.desktop' not in mime.read_text()
    assert 'text/plain=org.gnome.TextEditor.desktop;' in mime.read_text()
    assert 'picture-uri=' not in (config/'glib-2.0/settings/keyfile').read_text()
    if cursor_defaults:
        assert not (data/'icons'/cursor.THEME).exists()
        assert not (Path.home()/'.icons'/cursor.THEME).is_symlink()
    if distro.dock_present():
        check_original_extensions()
    success=True
    print('SETUP PASS',flush=True)


def start(*_):
    seq=suite()
    def tick():
        try:
            GLib.timeout_add(next(seq),tick)
        except StopIteration:
            app.quit()
        except Exception:
            traceback.print_exc()
            app.quit()
        return False
    GLib.idle_add(tick)


def activate(a):
    tour.apply_style()
    Setup(a).present()
    start()

app.connect('activate',activate)
with patch.object(tour, 'request_logout', side_effect=AssertionError('Unexpected logout')):
    app.run(['setup-test'])
sys.exit(0 if success else 1)
