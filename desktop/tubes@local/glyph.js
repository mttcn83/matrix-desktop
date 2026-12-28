import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import St from 'gi://St';

const TAU = Math.PI * 2;
const STEPS = 48;
const smooth = value => {
    const x = Math.max(0, Math.min(1, value));
    return x*x*(3 - 2*x);
};

// Feather the two boundaries of a moving reflection over roughly two LEDs.
// The angular width contracts toward the rim to keep the falloff in cell units.
function reflection(arc, center, halfWidth, radius) {
    const d = Math.abs(arc-center);
    const distance = Math.min(d, Math.PI-d);
    return smooth(.5 + (halfWidth-distance)*radius*.55);
}

// All faces share the same circular mask. Polar data is static even on the disc.
const dots = [];
for (let y = -12; y <= 12; y++) {
    for (let x = -12; x <= 12; x++) {
        const r = Math.hypot(x, y);
        if (x*x + y*y > 153) continue; // 489 addressable LEDs
        const angle = (Math.atan2(x, -y) + TAU) % TAU;
        dots.push({x, y, r, angle});
    }
}

// Tilt the plane of the rings. The little moon passes behind the planet
// along the far arc, then crosses the front along the near arc.
const orbit=dots.map(({x,y,r})=>{
    const u=.8944*x-.4472*y, v=.4472*x+.8944*y;
    const distance=Math.hypot(u,v*3.1);
    const near=v>0 && Math.abs(distance-10)<2.9;
    const star=(Math.abs(x+6)+Math.abs(y+7)<=1) || (x===7 && y===7);
    let base=star?3:0;
    if (Math.abs(distance-10)<1.5 && (r>6.4 || near)) base=2.6;
    else if (r<5.9 && !near) base=r>4.9 || u+v<-.5 ? 3 : .65;
    return {u,v,r,base,star};
});

function light(face, {x, y, r, angle}, turn) {
    const u = Math.abs(x);
    const v = Math.abs(y);
    switch (face.mode) {
    case 'Focus':
        if (r > 10.45 && r < 11.8) {
            const delta = (angle - TAU * face.fraction + TAU) % TAU;
            if (Math.min(delta, TAU - delta) < .12) return 3;
            return angle <= TAU * face.fraction ? 3 : 1;
        }
        if (v === 7 && u <= 5) return 3;
        if (v <= 6 && u === Math.min(4, v)) return 3;
        if (face.paused) return u === 1 && v <= 3 ? 3 : 0;
        if (y < -1 && y >= -Math.round(6 * face.fraction) && u < Math.min(4,v)) return 2;
        if (y > 0 && y <= 6) {
            const sand = Math.floor((1-face.fraction)*5);
            if (y >= 6-sand && u < Math.min(4,v) && u<=y-5+sand) return 3;
            if (x===0 && y%2===0) return 2;
        }
        return 0;
    case 'Inbox': {
        const badge = Math.hypot(x - 7, y + 6);
        if (badge < 3.5) return badge <= 2.25 ? 3 : 0;
        if ((u === 8 && v < 5) || (v === 5 && u < 8)) return 3;
        if (u <= 7 && y === 1 - Math.round(u * .75)) return 3;
        if (y > 0 && u >= 4 && u <= 7 && y === u - 3) return 2;
        return 0;
    }
    case 'Playing':
    case 'Paused': {
        if (r > 10.4) return 0;
        if (r > 9.25) return 3;
        if (face.mode === 'Paused' && r <= 4.5)
            return (u === 1 || u === 2) && v <= 3 ? 3 : 0;
        if (r <= 3.4) return r >= 1.2 ? 3 : 0;
        const arc = (angle - turn + TAU) % Math.PI;
        const edge = smooth(r-4)*smooth(8.9-r);
        const shine = reflection(arc,.29,.285,r);
        const echo = reflection(arc,.91,.105,r)*smooth(r-5.1);
        return edge*(3*shine + 2*echo);
    }
    case 'Night':
        if (Math.abs(x - 6) + Math.abs(y + 5) <= 2 && (x === 6 || y === -5)) return 3;
        if (Math.abs(x - 2) + Math.abs(y) <= 1) return 3;
        if (x === 8 && y === 1) return 2;
        return Math.hypot(x+1,y-1) <= 8.6 && Math.hypot(x-3,y+3) >= 8.6 ? 3 : 0;
    default:
        if (r < 4.65) return 3;
        if (r >= 6.5 && r < 10.6 && Math.abs(Math.sin(angle*6)) * r < 3) return 3;
        return 0;
    }
}

export class Glyph {
    constructor() {
        this.actor = new St.DrawingArea({reactive:true});
        this.settings = St.Settings.get();
        // Reuse intensity buffers and a linked list per shade on every frame.
        this.levels = new Float32Array(dots.length);
        this.before = new Float32Array(dots.length);
        this.next = new Int16Array(dots.length);
        this.head = new Int16Array(STEPS+1);
        this.turn = 0;
        this.spin = new Clutter.Timeline({actor:this.actor, duration:4800, repeat_count:-1});
        this.spin.connect('new-frame',(_,elapsed)=>{
            this.turn = TAU*elapsed/4800;
            this.actor.queue_repaint();
        });
        this.reveal = new Clutter.Timeline({actor:this.actor, duration:440});
        this.reveal.connect('new-frame', () => this.actor.queue_repaint());
        this.reveal.connect('completed', () => this.actor.queue_repaint());
        this.actor.connect('repaint', () => this.paint());
        this.actor.connect('notify::mapped', () => this.motion());
        this.settingId = this.settings.connect('notify::enable-animations', () => this.motion());
        this.actor.connect('destroy', () => {
            this.settings.disconnect(this.settingId);
            this.endOrbit();
            this.reveal.stop();
            this.spin.stop();
        });
        this.index = 0;
        this.sync({});
    }

    sync({night, playing, media, count=0, remaining=0, total=0, paused, quiet}) {
        this.modes = [];
        if (remaining > 0) this.modes.push('Focus');
        if (count > 0 && !quiet) this.modes.push('Inbox');
        if (media || playing) this.modes.push(playing ? 'Playing' : 'Paused');
        this.modes.push(night ? 'Night' : 'Day');
        const key = [this.modes.join('/'), quiet ? 0 : count, !!paused].join(':');
        if (key !== this.key) this.index = 0;
        this.key = key;
        this.count = count;
        this.paused = !!paused;
        this.fraction = total > 0 ? Math.min(1,Math.max(0,remaining/total)) : 0;
        this.show();
    }

    cycle() {
        const returning=!!this.flyby || !!this.still;
        this.endOrbit();
        this.index = (this.index + 1) % this.modes.length;
        this.show(true);
        if (!returning && this.settings.enable_animations && ['Night','Day'].includes(this.face.mode))
            this.visit(this.face.mode);
    }

    visit(scene='Planet') {
        if (this.flyby || this.still || !this.actor.mapped || this.covered) return;
        this.scene=scene;
        if (!this.settings.enable_animations) {
            this.still=GLib.timeout_add_once(GLib.PRIORITY_DEFAULT,3000,()=>{
                this.still=0;
                this.actor.queue_repaint();
            });
            this.actor.queue_repaint();
            return;
        }
        const duration=scene==='Planet' ? 4300 : scene==='Day' ? 2750 : 1850;
        this.flyby=new Clutter.Timeline({actor:this.actor,duration});
        this.flyby.connect('new-frame',()=>this.actor.queue_repaint());
        this.flyby.connect('completed',()=>{
            this.flyby=null;
            this.actor.queue_repaint();
        });
        this.flyby.start();
    }

    endOrbit() {
        this.flyby?.stop();
        this.flyby=null;
        if (this.still) GLib.Source.remove(this.still);
        this.still=0;
    }

    show(force = false) {
        const mode = this.modes[this.index];
        const face = {mode, paused:this.paused, fraction:this.fraction};
        const changed = mode !== this.face?.mode || (mode === 'Focus' && this.paused !== this.face.paused);
        if (changed) this.endOrbit();
        this.actor.accessible_name = mode === 'Inbox' ? 'Notifications, '+this.count : mode;
        if (!force && !changed && (mode !== 'Focus' || face.fraction === this.face.fraction)) return;
        if (changed || force) {
            this.reveal.stop();
            if (this.face && this.actor.mapped && this.settings.enable_animations) {
                // Interrupting a transition picks up from the actual display.
                this.before.set(this.levels);
                this.reveal.start();
            }
        }
        this.face = face;
        this.motion();
    }

    motion() {
        const moving = this.actor.mapped && !this.covered && this.settings.enable_animations;
        if (!moving) {
            this.reveal.stop();
            this.endOrbit();
        }
        // Pause rather than rewind so toggling playback never jumps back to zero.
        if (moving && this.face?.mode === 'Playing') {
            if (!this.spin.is_playing()) this.spin.start();
        } else if (this.spin.is_playing()) {
            this.spin.pause();
        }
        if (this.actor.mapped) this.actor.queue_repaint();
    }

    paint() {
        const ctx = this.actor.get_context();
        const [w,h] = this.actor.get_surface_size();
        const pitch = Math.min(w,h)/25;
        const t = this.reveal.is_playing() ? this.reveal.get_progress() : 1;
        const p=this.still ? .32 : this.flyby?.get_progress() ?? 0;
        const alpha=smooth(Math.min(p,1-p)*10);
        const moonX=10*Math.cos(TAU*p),moonY=3.3*Math.sin(TAU*p);
        const twinkle=2+Math.cos(TAU*3*p);
        this.head.fill(-1);
        for (let i=0; i<dots.length; i++) {
            const dot = dots[i];
            let level = light(this.face,dot,this.turn);
            if (t < 1) {
                const mix = smooth((t - dot.r*.039)/.51);
                const wave = 4*mix*(1-mix);
                // Crossfade through a soft radial dip, keeping the physical
                // LED shapes fixed instead of resizing or snapping the cells.
                level = (this.before[i]*(1-mix) + level*mix)*(1-.47*wave);
            }
            if (alpha && this.scene==='Night') {
                const trail=dot.x-(14-31*p);
                const d=Math.abs(dot.y+4+dot.x*.54);
                const head=smooth(2.1-Math.hypot(trail,d));
                const tail=trail>0 ? smooth(1.3-d)*smooth(1-trail/8) : 0;
                level=Math.max(level,3*alpha*Math.max(head,tail));
            } else if (alpha && this.scene==='Day') {
                const offset=30*(p-.5);
                const r=Math.hypot(dot.x-offset,dot.y-offset*.3);
                const rim=smooth(1.7-Math.abs(dot.r-5))*smooth(1-Math.abs(offset)/6);
                level=Math.max(level*smooth(r-4.6),rim*3);
            } else if (alpha) {
                const {base,u,v,r,star}=orbit[i];
                const distance=Math.hypot(u-moonX,v-moonY);
                const moon=(moonY>0 || r>6.3) ? smooth(1.75-distance) : 0;
                const surface=(star ? twinkle : base)*smooth(distance-1.2);
                level+=alpha*(surface+3*moon-level);
            }
            this.levels[i] = level;
            const shade = Math.round(level*(STEPS/3));
            this.next[i] = this.head[shade];
            this.head[shade] = i;
        }
        const radius = pitch*.371;
        for (let shade=0; shade<=STEPS; shade++) {
            if (this.head[shade] === -1) continue;
            const white = .11 + .89*shade/STEPS;
            ctx.setSourceRGB(white,white,white);
            for (let i=this.head[shade]; i!==-1; i=this.next[i]) {
                const {x,y} = dots[i];
                ctx.rectangle(w/2+x*pitch-radius,h/2+y*pitch-radius,2*radius,2*radius);
            }
            ctx.fill();
        }
        ctx.$dispose();
    }

    destroy() {
        this.actor.destroy();
    }
}
