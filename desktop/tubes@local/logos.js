import {appGlyphs} from './appGlyphs.js';
import St from 'gi://St';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import Clutter from 'gi://Clutter';

const center = Clutter.ActorAlign.CENTER;
// Keep the two settings controls distinct even on the first frame, before
// the icon sampler returns, or when a theme watch triggers a new scan.
const previewIcons = new Set(['org.gnome.Settings.desktop',
    'io.github.mttcn83.MatrixSettings.desktop','io.github.mttcn83.MatrixTour.desktop']);

function draw(dots, size, name, custom) {
    const area = new St.DrawingArea({style:'width: '+size+'px; height: '+size+'px;',
        x_align:center, y_align:center, accessible_name:name});
    const n = Math.sqrt(dots.length);
    // Group cells once per tile. Hovering and resizing can redraw the
    // surface without reparsing the mask or changing the LED spacing.
    const levels = Array.from({length:11},()=>[]);
    let radius = 0;
    for (let i=0;i<dots.length;i++) {
        const level = dots[i] === 'r' ? 10 : Number(dots[i]);
        if (!level) continue;
        const x = i%n-(n-1)/2;
        const y = Math.floor(i/n)-(n-1)/2;
        levels[level].push(x,y);
        radius = Math.max(radius,Math.hypot(x,y)+.36);
    }
    area.connect('repaint',a=>{
        const cr = a.get_context();
        const [w,h] = a.get_surface_size();
        // Calibrate pitch on a 46px master. Smaller launcher and dock
        // targets scale that grid uniformly and retain the side bearings.
        const pitch = Math.min(w,h)*(custom ? 1/n : Math.min(3/46,1/n,25/(46*radius)));
        const dot = pitch*(custom ? .42 : .36);
        for (let level=1;level<levels.length;level++) {
            const cells = levels[level];
            if (!cells.length) continue;
            if (level === 10) cr.setSourceRGB(1,.26,.21);
            else cr.setSourceRGBA(1,1,1,level/9);
            for (let j=0;j<cells.length;j+=2) {
                const x = w/2 + cells[j]*pitch;
                const y = h/2 + cells[j+1]*pitch;
                cr.newSubPath();
                cr.arc(x,y,dot,0,2*Math.PI);
            }
            cr.fill();
        }
        cr.$dispose();
    });
    return area;
}

function initial(name) {
    return new St.Label({text:[...name.trim()][0]?.toUpperCase() || '?',
        style_class:'matrix-initial', y_align:center, x_align:center, accessible_name:name});
}

function artwork(app, size, name, mono) {
    const gicon = app?.get_app_info()?.get_icon();
    if (!gicon || !gicon.to_string()) return null;
    // Let St resolve the active theme, scale and cache. Prefer a real
    // symbolic variant in Mono, with grayscale for full-colour assets.
    const icon = new St.Icon({gicon, icon_size:size, accessible_name:name,
        x_align:center, y_align:center, fallback_icon_name:'application-x-executable-symbolic'});
    if (mono) {
        icon.style = '-st-icon-style: symbolic; color: #f5f4ef;';
        const gray = new Clutter.DesaturateEffect({factor:1});
        const lift = new Clutter.BrightnessContrastEffect();
        lift.set_brightness(gicon instanceof Gio.FileIcon ? .36 : .16);
        icon.add_effect(gray);
        icon.add_effect(lift);
        const update = ()=>{ gray.enabled = lift.enabled = !icon.is_symbolic; };
        icon.connect('notify::is-symbolic',update);
        update();
    }
    if (!(gicon instanceof Gio.FileIcon)) return icon;
    // Preserve the original colours while separating black artwork from
    // the black well, including monochrome SVGs with no theme variant.
    if (!mono) icon.style = 'icon-shadow: 0 0 1px rgba(255,255,255,0.65);';
    // St's named fallback covers missing theme entries. Absolute file icons
    // can fail later during decoding, leaving an empty texture in GNOME 51.
    // Cover that case without reading or decoding the file a second time.
    const stack = new St.Widget({layout_manager:new Clutter.BinLayout()});
    const letter = initial(name);
    stack.add_child(letter);
    const watch = (_,texture)=>{
        const ready = ()=>{ letter.visible = !texture.content; };
        texture.connect('notify::content',ready);
        ready();
    };
    icon.connect('child-added',watch);
    if (icon.get_first_child()) watch(icon,icon.get_first_child());
    stack.add_child(icon);
    return stack;
}

// Dock and launcher tiles keep their hit areas and keyboard focus while
// switching styles. Only Matrix needs a sampling worker and file watches.
export class Logos {
    constructor(owner,listen) {
        this.script = owner.dir.get_child('led.py').get_path();
        this.tiles = new Map();
        this.records = new Map();
        this.monitors = new Map();
        this.style = owner.config.get_string('icon-style');
        listen(owner.config,'changed::icon-style',settings=>{
            const style = settings.get_string('icon-style');
            if (style === this.style) return;
            this.style = style;
            if (style === 'matrix') this.reload();
            else this.stopWatching();
            for (const {refresh} of this.tiles.values()) refresh();
        });
        listen(Shell.AppSystem.get_default(),'installed-changed',()=>{
            if (this.style === 'matrix') this.schedule();
            else for (const {refresh} of this.tiles.values()) refresh();
        });
        listen(owner.preferences,'changed::icon-theme',()=>this.schedule());
        if (this.style === 'matrix') this.reload();
    }

    actor(app, size, title='') {
        const id = app?.get_id() || '';
        const name = app?.get_name() || title || '?';
        const tile = new St.Bin({x_align:center,y_align:center});
        const refresh = ()=>{
            const glyph = appGlyphs.get(id);
            const dots = glyph ?? this.records.get(id)?.dots;
            let child;
            if (this.style === 'matrix' && dots) child = draw(dots,size,name,!!glyph);
            else if (this.style !== 'matrix' || previewIcons.has(id))
                child = artwork(app,size,name,this.style !== 'original');
            tile.get_child()?.destroy();
            tile.set_child(child || initial(name));
        };
        this.tiles.set(tile,{id,refresh});
        tile.connect('destroy',()=>this.tiles.delete(tile));
        refresh();
        return tile;
    }

    schedule() {
        if (this.pending || this.dead || this.style !== 'matrix') return;
        this.pending = GLib.timeout_add(GLib.PRIORITY_DEFAULT,200,()=>{
            this.pending = 0;
            this.reload();
            return GLib.SOURCE_REMOVE;
        });
    }

    async reload() {
        if (this.worker) { this.again=true; return; }
        try {
            this.worker = Gio.Subprocess.new(['/usr/bin/python3','-I',this.script],
                Gio.SubprocessFlags.STDOUT_PIPE);
            const output = await new Promise((resolve,reject)=>{
                this.worker.communicate_utf8_async(null,null,(worker,result)=>{
                    try { resolve(worker.communicate_utf8_finish(result)[1]); }
                    catch (e) { reject(e); }
                });
            });
            if (this.dead || this.style !== 'matrix' || !this.worker.get_successful()) return;
            const next = new Map(Object.entries(JSON.parse(output)));
            const old = this.records;
            this.records = next;
            for (const {id,refresh} of this.tiles.values())
                if (old.get(id)?.dots !== next.get(id)?.dots) refresh();
            const paths = new Set(Array.from(next.values(),r=>r.stamp[0]));
            for (const [path,monitor] of this.monitors) {
                if (paths.has(path)) continue;
                monitor.cancel();
                this.monitors.delete(path);
            }
            for (const path of paths) {
                if (this.monitors.has(path)) continue;
                try {
                    const monitor = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.NONE,null);
                    monitor.connect('changed',()=>this.schedule());
                    this.monitors.set(path,monitor);
                } catch (err) {
                    // Read-only or remote themes can lack file monitoring.
                    console.debug('Matrix icon watch unavailable',err.message);
                }
            }
        } catch (err) {
            if (!this.dead) console.warn('Matrix logo refresh failed',err.message);
        } finally {
            this.worker = null;
            if (this.again && !this.dead) { this.again=false; this.schedule(); }
        }
    }

    stopWatching() {
        if (this.pending) GLib.Source.remove(this.pending);
        this.pending = 0;
        this.again = false;
        for (const monitor of this.monitors.values()) monitor.cancel();
        this.monitors.clear();
    }

    destroy() {
        this.dead = true;
        this.stopWatching();
        this.worker?.force_exit();
        this.tiles.clear();
        this.records.clear();
    }
}
