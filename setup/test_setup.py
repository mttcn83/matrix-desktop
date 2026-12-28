"""Run from qa.sh inside an isolated GNOME session with a temporary home."""
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wizard
from wizard import Adw, GLib, Gtk, Gdk, Setup, ROOT

out=Path(os.environ['RUN'])
if Path.home()!=out/'home' or not (out/'.isolated-setup').is_file() or os.environ.get('GSETTINGS_BACKEND')!='keyfile':
    raise SystemExit('Use qa.sh from a built setup bundle.')
app=Adw.Application(application_id='io.local.MatrixSetup.Test')
success=False


def capture(win,name):
    paint=Gtk.WidgetPaintable.new(win)
    snap=Gtk.Snapshot()
    paint.snapshot(snap,win.get_width(),win.get_height())
    texture=win.get_renderer().render_texture(snap.to_node(),None)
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
    yield from wait_for(lambda: w.tour_pages[0].get_paintable() is not None)
    for n in range(4):
        yield 350
        assert w.pages.get_visible_child_name()==str(n)
        capture(w,'tour-'+str(n))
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
    capture(w,'choices')
    w.apply.emit('clicked')
    yield from wait_for(lambda: not w.busy)
    if w.get_visible_dialog():
        raise RuntimeError(w.get_visible_dialog().get_body())
    assert w.pages.get_visible_child_name()=='done'
    yield 400
    capture(w,'done')
    data=Path(os.environ['XDG_DATA_HOME'])
    for path in ('matrix-files/matrix-engine','fonts/Matrix/MatrixDots.ttf',
                 'gnome-shell/extensions/tubes@local/schemas/gschemas.compiled',
                 'gnome-shell/extensions/shortcuts@matrix.local/schemas/gschemas.compiled',
                 'backgrounds/Matrix/tubes-d.jxl',
                 'applications/io.github.mttcn83.MatrixSettings.desktop',
                 'gnome-shell/extensions/tubes@local/prefs.js',
                 'gnome-shell/extensions/tubes@local/settings.js',
                 'tubes-matrix/pico/Pico-Scribe-Song/dist/song/song-v1.zst',
                 'tubes-matrix/pico/.venv/bin/python', 'tubes-matrix/pico/reader.py',
                 'tubes-matrix/pico/live/live.py', 'tubes-matrix/pico/native/playback.py'):
        assert (data/path).is_file(),path
    assert w.settings_step.get_visible()
    schemas=data/'gnome-shell/extensions/tubes@local/schemas'
    for key, expected in {'lyrics-local-worker':'true','lyrics-online':'false',
                          'lyrics-spotify-output':'false','lyrics-brave-output':'false',
                          'lyrics-other-outputs':'false','lyrics-model':'true','lyrics-enabled':'true',
                          'island-hide-maximized':'true','icon-style':"'matrix'"}.items():
        assert subprocess.check_output(['gsettings','--schemadir',schemas,'get',
            'org.gnome.shell.extensions.tubes',key],text=True).strip()==expected,key
    assert (Path.home()/'.local/bin/picofetch').is_file()
    for key in ('picture-uri','picture-uri-dark'):
        assert 'tubes-d.jxl' in subprocess.check_output(['gsettings','get','org.gnome.desktop.background',key],text=True)
    with patch.object(wizard,'request_logout') as ask:
        assert not ask.called
        w.foot.get_last_child().emit('clicked')
        ask.assert_called_once_with()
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
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    provider=Gtk.CssProvider()
    provider.load_from_data(wizard.CSS)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(),provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    Setup(a).present()
    start()

app.connect('activate',activate)
with patch.object(wizard, 'request_logout', side_effect=AssertionError('Unexpected logout')):
    app.run(['setup-test'])
sys.exit(0 if success else 1)
