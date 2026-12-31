import {BannerMotion} from './banner.js';
import {directCamera,watchCapturePreviews,isCapturePreview} from './capture.js';
import {osdLevelDisplay} from './controls.js';
import {Shutter} from './shutter.js';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Urgency} from 'resource:///org/gnome/shell/ui/messageTray.js';

export class Feedback {
    constructor(owner, listen) {
        this.owner = owner;
        this.settings = new Gio.Settings({schema_id:'org.gnome.desktop.notifications'});
        this.tray = Main.messageTray;
        this.capture=new Shutter(owner,listen);
        // Bind only while the menu is open. Its row is created asynchronously
        // and the companion shortcut extension can be disabled independently.
        const menu=Main.panel.statusArea.quickSettings.menu;
        const syncCamera=()=>{
            this.restoreCamera?.();
            this.restoreCamera=menu.isOpen ? directCamera(this.capture) : null;
        };
        listen(menu,'open-state-changed',syncCamera);
        listen(Main.extensionManager,'extension-state-changed',(_manager,extension)=>{
            if (extension.uuid==='shortcuts@matrix.local') syncCamera();
        });
        syncCamera();
        this.stopPreviews=watchCapturePreviews(this.tray,listen,image=>this.capture.show(image));
        this.sources = new Map();
        this.osds = new Map();
        this.busy = this.coversIsland = false;
        const changed = () => owner.drawer?.refresh();
        const watch = source => {
            if (!this.sources.has(source))
                this.sources.set(source,[
                    source.connect('notify::count',changed),
                    source.connect('notification-added',(_source,notification)=>{
                        if (notification.urgency===Urgency.CRITICAL)
                            owner.dockVisibility?.attention();
                    }),
                ]);
            changed();
        };
        listen(this.tray,'source-added',(_,source)=>watch(source));
        listen(this.tray,'source-removed',(_,source)=>{
            for (const id of this.sources.get(source) ?? []) source.disconnect(id);
            this.sources.delete(source);
            changed();
        });
        for (const source of this.tray.getSources()) watch(source);
        listen(this.settings,'changed::show-banners',changed);
        listen(this.tray,'notify::visible',()=>this.update());
        this.banner=new BannerMotion(owner,listen);
        this.bindOsds();
        listen(Main.layoutManager,'monitors-changed',()=>this.bindOsds());
        this.update();
    }

    get count() {
        let total = 0;
        for (const s of this.sources.keys())
            for (const n of s.notifications)
                if (!isCapturePreview(n)) total++;
        return total;
    }

    get quiet() { return !this.settings.get_boolean('show-banners'); }
    toggleQuiet() { this.settings.set_boolean('show-banners',this.quiet); }

    bindOsds() {
        const primary = Main.layoutManager.primaryIndex;
        const osd = Main.osdWindowManager?._osdWindows?.[primary];
        for (const win of this.osds.keys()) {
            if (win !== osd) this.releaseOsd(win);
        }
        if (!osd || this.osds.has(osd)) {
            this.update();
            return;
        }
        const ids = [
            osd.connect('notify::visible',()=>this.update()),
            // The tray can already be gone during compositor teardown.
            // bindOsds() refreshes placement on a monitor change.
            osd.connect('destroy',()=>{this.osds.delete(osd);}),
        ];
        this.osds.set(osd,{ids,reset:osdLevelDisplay(osd._level,osd._hbox),
            align:osd.y_align,oldOpacity:osd._hbox.opacity,oldY:osd._hbox.translation_y});
        osd.y_align = Clutter.ActorAlign.START;
        osd._hbox.add_style_class_name('matrix-osd');
        this.update();
    }

    releaseOsd(win) {
        const {ids,reset,align,oldOpacity,oldY} = this.osds.get(win);
        reset?.();
        for (const id of ids) win.disconnect(id);
        win.y_align = align;
        win._hbox.opacity = oldOpacity;
        win._hbox.translation_y = oldY;
        win._hbox.remove_style_class_name('matrix-osd');
        this.osds.delete(win);
    }

    update() {
        const drawer=this.owner.drawer;
        let covers=this.tray.visible;
        this.busy=covers;
        for (const [win,state] of this.osds) {
            win._hbox.opacity = this.tray.visible ? 0 : 255;
            // Keep a volume/brightness meter below the live controls.
            // Preserve its position if the user closes the drawer first.
            const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
            if (!win.visible) state.offset=0;
            else if (drawer?.surface.visible) {
                state.offset=drawer.surface.height+8*scale;
            }
            win._hbox.translation_y=this.owner.panelSize.top*scale+(state.offset || 0);
            if (win.visible) {
                this.busy=true;
                if (!state.offset) covers=true;
            }
        }
        if (this.coversIsland===covers) return;
        this.coversIsland=covers;
        if (covers) drawer?.close(false,true);
        this.owner.updateCenter();
    }

    destroy() {
        this.banner.destroy();
        this.stopPreviews();
        this.restoreCamera?.();
        this.capture.destroy();
        for (const [s,ids] of this.sources) for (const id of ids) s.disconnect(id);
        this.sources.clear();
        for (const win of this.osds.keys()) this.releaseOsd(win);
        this.owner = null;
    }
}
