import St from 'gi://St';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import Clutter from 'gi://Clutter';

const center = Clutter.ActorAlign.CENTER;
function draw(dots, size, name) {
    const area = new St.DrawingArea({style:'width: '+size+'px; height: '+size+'px;',
        x_align:center, y_align:center, accessible_name:name});
    const n = Math.sqrt(dots.length);
    // Group cells once per tile. Hovering and resizing can redraw the
    // surface without reparsing the mask or changing the LED spacing.
    const levels = Array.from({length:10},()=>[]);
    let radius = 0;
    for (let i=0;i<dots.length;i++) {
        const level = Number(dots[i]);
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
        const pitch = Math.min(w,h)*Math.min(3/46,1/n,25/(46*radius));
        const dot = pitch*.36;
        for (let level=1;level<levels.length;level++) {
            const cells = levels[level];
            if (!cells.length) continue;
            cr.setSourceRGBA(1,1,1,level/9);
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

// Keep disk access and decoding out of the shell. All visible instances of
// one app use the same LED data. Refresh existing actors without losing focus.
export class Logos {
    constructor(owner,listen) {
        this.script = owner.dir.get_child('led.py').get_path();
        this.tiles = new Map();
        this.records = new Map();
        this.monitors = new Map();
        listen(Shell.AppSystem.get_default(),'installed-changed',()=>this.schedule());
        listen(owner.preferences,'changed::icon-theme',()=>this.schedule());
        this.reload();
    }

    actor(app, size, title='') {
        const id = app?.get_id() || '';
        const name = app?.get_name() || title || '?';
        const tile = new St.Bin({x_align:center,y_align:center});
        const refresh = ()=>{
            const dots = this.records.get(id)?.dots;
            tile.get_child()?.destroy();
            tile.set_child(dots ? draw(dots,size,name) : new St.Label({
                text:[...name.trim()][0]?.toUpperCase() || '?',style_class:'matrix-initial',
                y_align:center,x_align:center, accessible_name:name}));
        };
        this.tiles.set(tile,{id,refresh});
        tile.connect('destroy',()=>this.tiles.delete(tile));
        refresh();
        return tile;
    }

    schedule() {
        if (this.pending || this.dead) return;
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
            if (this.dead || !this.worker.get_successful()) return;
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

    destroy() {
        this.dead = true;
        if (this.pending) GLib.Source.remove(this.pending);
        this.worker?.force_exit();
        for (const monitor of this.monitors.values()) monitor.cancel();
        this.tiles.clear();
        this.monitors.clear();
    }
}
