import Gio from 'gi://Gio';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

// Keep every native control and its signal handlers. This is a separate
// preferences button beside the existing camera and Settings shortcuts.
export function installSettingsButton(owner) {
    const quick=Main.panel.statusArea.quickSettings;
    const bar=quick?._system?.quickSettingsItems?.[0]?.child;
    const camera=bar?.get_children().find(child=>child.icon_name==='screenshooter-symbolic');
    if (!camera) return null;
    const button=new St.Button({style_class:'icon-button',can_focus:true,track_hover:true,
        accessible_name:'Matrix Settings',child:new St.Icon({icon_size:16,
            gicon:new Gio.FileIcon({file:owner.dir.get_child('sliders.svg')})})});
    button.connect('clicked',()=>{
        quick.menu.close();
        owner.openPreferences();
    });
    bar.insert_child_above(button,camera);
    return ()=>button.destroy();
}
