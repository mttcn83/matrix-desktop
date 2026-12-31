import Adw from 'gi://Adw?version=1';
import Gio from 'gi://Gio';
import {fillWindow} from './preferences.js';

const app=new Adw.Application({application_id:'io.github.mttcn83.MatrixSettings'});
app.connect('activate',()=>{
    if (app.active_window) {
        app.active_window.present();
        return;
    }
    const dir=Gio.File.new_for_uri(import.meta.url).get_parent().get_child('schemas');
    const schemas=Gio.SettingsSchemaSource.new_from_directory(dir.get_path(),
        Gio.SettingsSchemaSource.get_default(),false);
    const settings=new Gio.Settings({settings_schema:schemas.lookup('org.gnome.shell.extensions.tubes',false)});
    const window=new Adw.PreferencesWindow({application:app});
    fillWindow(window,settings);
    if (ARGV.includes('--wallpaper')) window.visible_page_name='wallpaper';
    window.present();
});
app.run([]);
