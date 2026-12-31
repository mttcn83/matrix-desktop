// Run only on the disposable desktop created by setup/qa.sh.
import {background,collection,dayNumber,advance,selected,position,savePosition,folder,layout,applyImage} from '../desktop/tubes@local/wallpapers.js';
import {useLocal} from '../desktop/tubes@local/wallpaperPage.js';
import Adw from 'gi://Adw?version=1';
import Gio from 'gi://Gio';
import Gtk from 'gi://Gtk?version=4.0';
import GLib from 'gi://GLib';
import {fillWindow} from '../desktop/tubes@local/preferences.js';

const root = GLib.getenv('RUN');
if (!root || GLib.get_home_dir() !== root+'/home' || GLib.getenv('GSETTINGS_BACKEND') !== 'keyfile' ||
    !GLib.file_test(root+'/.isolated-setup',GLib.FileTest.EXISTS)) throw Error('Use setup/qa.sh');
const schemas = Gio.SettingsSchemaSource.new_from_directory(root+'/schemas', Gio.SettingsSchemaSource.get_default(), false);
const settings = new Gio.Settings({settings_schema:schemas.lookup('org.gnome.shell.extensions.tubes',false)});
const app = new Adw.Application({application_id:'io.github.mttcn83.MatrixUpdateTest'});
function* walk(w) {
    yield w;
    for (let n=w.get_first_child(); n; n=n.get_next_sibling()) yield* walk(n);
}
function assert(test, label) { if (!test) throw Error(label); }
const tick = () => new Promise(resolve => GLib.timeout_add_once(GLib.PRIORITY_DEFAULT, 15, resolve));

async function test() {
    const win = new Adw.PreferencesWindow({application:app});
    const find = (klass, key, label) => [...walk(win)].find(w => w instanceof klass && w[key] === label);
    const press = label => {
        const button = [...walk(win)].find(w => w instanceof Gtk.Button && w.label === label && w.visible && w.sensitive);
        assert(button, 'Missing button '+label);
        button.emit('clicked');
    };
    const waitFor = async title => {
        const end = GLib.get_monotonic_time()+4000000;
        while (!find(Adw.ActionRow,'title',title)) {
            assert(GLib.get_monotonic_time()<end, 'Missing state '+title);
            await tick();
        }
    };
    let checks = 0, starts = 0;
    const build = {uuid:'tubes@local',version:1,'version-name':'v1.0.0'};
    const check = async () => {
        checks++;
        if (checks === 1) throw Error('offline');
        if (checks === 2) return null;
        return {tag:'rolling-v1.1.0', version:'v1.1.0', digest:'test', size:900, notes:'<b>Untrusted</b>'};
    };
    const start = () => {
        // Use actual pipes. The child refuses to apply until the UI confirms.
        const payload = `import json,sys
print(json.dumps(dict(event='download',received=240)))
print(json.dumps(dict(event='ready')))
if sys.stdin.readline()=='apply\\n':
    if sys.argv[1]=='2':
        print(json.dumps(dict(event='error', message='Failed verification')))
        sys.exit(1)
    print(json.dumps(dict(event='done',build=2)))
else: print(json.dumps(dict(event='cancelled')))`;
        return Gio.Subprocess.new(['/usr/bin/python3','-IBu','-c',payload,String(++starts)],
            Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE);
    };
    fillWindow(win, settings, {check,start,build});
    const guard=find(Adw.SwitchRow,'title','File activity alerts');
    assert(guard && guard.active===settings.get_boolean('quietguard-enabled'),'Full edition guard availability');
    guard.active=!guard.active;
    assert(guard.active===settings.get_boolean('quietguard-enabled'),'Guard preference saved');
    guard.active=!guard.active;
    win.present();
    win.visible_page_name='wallpaper';
    const bg=background(), wide={width:1920,height:1080};
    const choose=i=>find(Gtk.ToggleButton,'tooltip_text',collection[i].name).emit('clicked');
    const frequency=find(Adw.ComboRow,'title','Change wallpaper');
    const original=position(settings,null);
    choose(0);
    assert(selected(bg)===collection[0],'Pick Nightshift');
    const first=selected(bg);
    assert(position(settings,first)===first.clock,'Initial clock layout');
    savePosition(settings,first,[.22,.51]);
    frequency.selected=1;
    const today=dayNumber();
    advance(settings,bg,wide,today+1);
    assert(selected(bg)===collection[1] && position(settings,selected(bg))===collection[1].clock,'Daily position');
    advance(settings,bg,wide,today+15);
    assert(selected(bg)===first && position(settings,first)[0]===.22,'Saved position after sleep');
    savePosition(settings,first,null);
    assert(position(settings,first)===first.clock && position(settings,null).join()===original.join(),'Reset one position');
    frequency.selected=2;
    advance(settings,bg,wide,today+6);
    assert(selected(bg)===first,'Weekly hold');
    advance(settings,bg,wide,today+15);
    assert(selected(bg)===collection[2],'Weekly rotation');
    for (let i=0;i<28;i++) await tick();
    const paint=Gtk.WidgetPaintable.new(win), snap=Gtk.Snapshot.new();
    paint.snapshot(snap,win.get_width(),win.get_height());
    win.get_renderer().render_texture(snap.to_node(),null).save_to_png(root+'/wallpaper.png');
    const custom=folder.get_child('02.jpg');
    await new Promise((resolve,reject)=>useLocal(custom,settings,bg,wide,new Gio.Cancellable(),
        error=>error ? reject(error) : resolve()));
    const item=layout(settings,bg);
    assert(item?.clock.every(v=>v>0 && v<1) && frequency.selected===0,'Custom image and layout');
    savePosition(settings,item,[.51,.32]);
    choose(2);
    applyImage(bg,custom);
    advance(settings,bg,wide,today+30);
    assert(position(settings,layout(settings,bg))[1]===.32,'Custom position restored and rotation stopped');
    const mode = find(Adw.ComboRow,'title','Dodge windows');
    const reveal = find(Adw.SwitchRow,'title','Reveal at bottom edge');
    reveal.active=false;
    mode.selected=5;
    assert(reveal.active, 'Choosing Edge only also enables reveal');
    settings.set_double('dock-hide-delay',1.5);
    press('Reset');
    assert(settings.get_double('dock-hide-delay')===settings.get_default_value('dock-hide-delay').unpack(), 'reset delay');
    assert(settings.get_string('dock-dodge')==='edge','keep dodge preference');
    win.set_visible_page(find(Adw.PreferencesPage,'title','Updates'));
    assert(!checks, 'No automatic requests');
    press('Check');
    await waitFor('Couldn’t check for updates');
    press('Retry');
    await waitFor('You’re up to date');
    press('Check again');
    await waitFor('v1.1.0 is available');
    press('Download & install');
    press('Cancel');
    await waitFor('Download cancelled');
    press('Try again');
    await waitFor('Couldn’t install the update');
    press('Check again');
    await waitFor('v1.1.0 is available');
    press('Download & install');
    await waitFor('Update installed');
    press('Sign out…');
    const dialog = win.get_visible_dialog();
    assert(dialog instanceof Adw.AlertDialog && dialog.default_response==='later','safe logout prompt');
    dialog.close();
    win.close();
    print('UPDATE UI PASS');
}
app.connect('activate', () => test().catch(e=>{logError(e);app.quit();}));
app.run([]);
