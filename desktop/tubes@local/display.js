import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';

const center = Clutter.ActorAlign.CENTER;
const tau = Math.PI * 2;
const masks = {
    mail: [0,127,99,85,73,65,127],
    system: [0,4,4,20,21,85,85],
    // A bell and a minus enclosed by a ring. The red state remains legible
    // in monochrome and cannot be mistaken for the idle crescent.
    bell: [16,56,68,130,130,130,511,0,56],
    quiet: [56,198,130,257,381,257,130,198,56],
    plus: [0,8,8,62,8,8,0],
    minus: [0,0,0,62,0,0,0],
    pin: [124,40,40,40,68,254,16,16,16],
    timer: [62,34,20,8,20,34,62],
    pause: [0,54,54,54,54,54,0],
    play: [32,48,60,63,60,48,32],
    stop: [0,62,62,62,62,62,0],
    back: [8,16,32,127,32,16,8],
    prev: [8,20,34,65,0,0,0],
    next: [0,0,0,65,34,20,8],
    more: [0,0,0,73,0,0,0],
    music: [7,31,17,17,19,51,48],
    lyrics: [0,119,119,51,34,68,0],
    cue: [0,32,56,62,56,32,0],
    night: [12,24,48,48,57,31,14],
    out: [31,3,5,9,16,32,64],
};
export function led(symbol,size=20,red=false) {
    const a = new St.DrawingArea({style:'width: '+size+'px; height: '+size+'px;',
        x_align:center,y_align:center});
    const settings=St.Settings.get();
    // Only a mapped, moving equalizer needs a frame callback.
    let wave=null, active=true, time=0;
    function sync() {
        if (symbol==='wave' && !settingId)
            settingId=settings.connect('notify::enable-animations',sync);
        if (active && a.mapped && symbol==='wave' && settings.enable_animations) {
            if (!wave) {
                wave=new Clutter.Timeline({actor:a,duration:4000,repeat_count:-1});
                wave.connect('new-frame',()=>a.queue_repaint());
                wave.start();
            }
        } else if (wave) {
            wave.stop();
            wave=null;
            a.queue_repaint();
        }
    }
    let settingId=0;
    a.connect('notify::mapped',sync);
    a.setActive=value=>{
        if (active===value) return;
        active=value;
        sync();
    };
    a.setSymbol=(icon,accent=false)=>{
        const changed = icon!==symbol || accent!==red;
        symbol=icon;
        red=accent;
        sync();
        if (changed) a.queue_repaint();
    };
    a.connect('destroy',()=>{
        if (settingId) settings.disconnect(settingId);
        wave?.stop();
    });
    a.connect('repaint',canvas=>{
        const ctx=canvas.get_context();
        const [w,h]=canvas.get_surface_size();
        const mask=masks[symbol]??masks.music;
        const size=mask.length;
        const p=Math.min(w,h)/size;
        if (wave) time=GLib.get_monotonic_time()/1e6;
        const color=canvas.get_theme_node().get_foreground_color();
        if (red) ctx.setSourceRGB(1,.22,.16);
        else ctx.setSourceRGB(color.red/255,color.green/255,color.blue/255);
        for (let x=0;x<size;x++) {
            const amplitude=1.55+1.03*Math.cos(5.2*time+x*1.3)+.67*Math.sin(8*time-x*.7);
            for (let y=0;y<size;y++) {
                if (symbol==='wave') {
                    const alpha=Math.clamp(1+amplitude-Math.abs(y-3),0,1);
                    if (!alpha) continue;
                    ctx.setSourceRGBA(1,.22,.16,alpha);
                    ctx.rectangle((x+.13)*p,(y+.13)*p,p*.74,p*.74);
                    ctx.fill();
                    continue;
                }
                if (!(mask[y] & 1<<(size-1-x))) continue;
                ctx.newSubPath();
                ctx.rectangle((x+.13)*p,(y+.13)*p,p*.74,p*.74);
            }
        }
        ctx.fill();
        ctx.$dispose();
    });
    return a;
}

function smoothstep(low,high,value) {
    const t=Math.clamp((value-low)/(high-low),0,1);
    return t*t*(3-2*t);
}

// One reversible frame clock, with separate paths for the casing, the
// display and each row. Type is always rasterized at its final size.
export class Vessel {
    constructor(drawer,owner) {
        this.drawer=drawer;
        this.owner=owner;
        this.actor=new St.DrawingArea({x_expand:true,y_expand:true});
        this.cover=new St.Widget({layout_manager:new Clutter.BinLayout(),x_expand:true,y_expand:true});
        this.cover.add_child(drawer.content);
        // Keep the actual panel glyph moving independently of its caption.
        const clone = source => new Clutter.Clone({source,x_expand:true,y_expand:true,
            x_align:center,y_align:Clutter.ActorAlign.START});
        this.compact=clone(owner.panelTime);
        this.light=clone(owner.phase);
        this.light.set_pivot_point(.5,.5);
        this.cover.add_child(this.compact);
        this.cover.add_child(this.light);
        this.amount=this.velocity=0;
        this.motion=new Clutter.Timeline({actor:this.actor,duration:500});
        this.motion.connect('new-frame',(_,elapsed)=>this.advance(elapsed));
        this.motion.connect('completed',()=>this.finish());
        this.actor.connect('destroy',()=>this.motion.stop());
        this.actor.connect('repaint',a=>this.paint(a));
    }
    finish() {
        this.velocity=0;
        this.frame(this.to);
        const done=this.done;
        this.done=null;
        done?.();
    }
    set(expanded,startWidth,immediate,done=null,handoff=false) {
        this.motion.stop();
        this.done=done;
        this.to=expanded ? 1 : 0;
        this.from=this.amount;
        this.startWidth=startWidth;
        this.handoff=handoff;
        const {satellite,panelTime,phase}=this.owner;
        const monitor=Main.layoutManager.primaryMonitor;
        const middle=monitor ? monitor.x+monitor.width/2 : 0;
        this.sideOffset=satellite.visible && monitor ?
            Math.round(panelTime.get_transformed_position()[0]+panelTime.width/2-middle) : 0;
        this.hasLight=!!(phase.mapped && phase.width && panelTime.width && monitor);
        if (this.hasLight) {
            this.origin=phase.get_transformed_position()[0]+phase.width/2-middle;
            const edge=phase.x+phase.width;
            this.compact.set_clip(edge,0,Math.max(0,panelTime.width-edge),panelTime.height);
        } else {
            this.origin=0;
            this.compact.remove_clip();
        }
        if (immediate || !St.Settings.get().enable_animations || this.from===this.to) {
            this.finish();
            return;
        }
        // Preserve the instantaneous speed on reversal. Spend at most four
        // frames at 60 Hz absorbing the old motion, with a shorter arc near
        // either end. Even a second interruption starts from the live pose.
        this.initialSpeed=this.velocity;
        const room=this.velocity>0 ? 1-this.from : this.from;
        this.brake=this.velocity ? Math.min(60,1.7*room/Math.abs(this.velocity)) : 0;
        this.turn=this.from+this.initialSpeed*this.brake/2;
        const ms=expanded ? 460 : handoff ? 185 : 339;
        this.motion.duration=Math.ceil(this.brake+ms*Math.sqrt(Math.abs(this.to-this.turn)));
        this.frame(this.from);
        this.motion.start();
    }
    advance(ms) {
        if (ms<this.brake) {
            const t=ms/this.brake;
            this.velocity=this.initialSpeed*(1-t);
            this.frame(this.from+this.initialSpeed*ms*(1-t/2));
            return;
        }
        const duration=this.motion.duration-this.brake;
        const t=Math.min(1,(ms-this.brake)/duration);
        const u=1-t;
        // Opening gives more time to the last few pixels. The lower edge
        // picks up the controls first on the quicker return stroke.
        const blend=this.to ? 1-u**4*(1+4*t) : t*t*(3-2*t);
        this.velocity=(this.to-this.turn)*(this.to ? 20*t*u**3 : 6*t*u)/duration;
        this.frame(this.turn+(this.to-this.turn)*blend);
    }
    // Widen first on opening. On dismissal, the lower edge collects the
    // controls and the ends of the capsule follow the returning light.
    bounds(w,h) {
        const q=this.amount;
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const start=Math.clamp(this.startWidth,Math.min(w,40*scale),w);
        const width=w-(w-start)*(1-q)**3;
        const height=h-(h-Math.min(h,36*scale))*(1-q)**1.45;
        return {width,height,scale};
    }
    frame(q) {
        this.amount=q;
        const d=this.drawer;
        const w=this.actor.width, h=this.actor.height;
        const {width,height,scale}=this.bounds(w,h);
        const fill=this.sideOffset ? smoothstep(0,.14,q) : 1;
        const visible=this.handoff ? smoothstep(.30,1,q/Math.max(.001,this.from)) : 1;
        this.actor.opacity=Math.round(255*fill*visible);
        this.cover.opacity=Math.round(255*visible);
        if (q===1 || !w || !h) d.surface.remove_clip();
        else d.surface.set_clip((w-width)/2,0,width,height);
        // The small red symbol traces a curved path into the record, moon
        // or hourglass. Both actors share an optical centre during the blend.
        const travel=1-(1-q)**2.65;
        const rise=smoothstep(0,.84,q);
        const mix=smoothstep(.07,.43,q);
        const faceX=d.activity.visible ? d.activity.x+d.switcher.x+d.switcher.width/2-w/2 : this.origin;
        const faceY=d.activity.visible ? d.activity.y+d.switcher.y+d.switcher.height/2 : 18*scale;
        const x=this.origin+(faceX-this.origin)*travel;
        const y=18*scale+(faceY-18*scale)*rise;
        const size=.28+.72*smoothstep(0,.77,q);
        this.light.opacity=this.hasLight ? Math.round(255*fill*(1-mix)) : 0;
        this.light.translation_x=x;
        this.light.translation_y=y-this.owner.phase.height/2;
        this.light.set_scale(1+mix*.65,1+mix*.65);
        this.compact.opacity=Math.round(255*fill*(1-smoothstep(.08,.39,q)));
        this.compact.translation_x=this.sideOffset*(1-q);
        this.compact.translation_y=Math.round(18*scale-this.owner.panelTime.height/2)-smoothstep(.10,.39,q)*8*scale;
        d.switcher.opacity=Math.round(255*mix);
        d.switcher.translation_x=x-faceX;
        d.switcher.translation_y=y-faceY;
        d.switcher.set_scale(size,size);
        d.content.opacity=q===0 ? 0 : 255;
        const reveal=(actor,low,high,dy,dx=0)=>{
            const t=smoothstep(low,high,q);
            actor.opacity=Math.round(255*t);
            actor.translation_y=dy*scale*(1-t);
            if (dx) actor.translation_x=dx*scale*(1-t);
        };
        reveal(d.media,.24,.61,-13);
        reveal(d.header,.24,.61,-13);
        reveal(d.player.actor,.46,.79,0,-18);
        reveal(d.returnMusic,.46,.79,0,-18);
        reveal(d.seek,.52,.83,-16);
        reveal(d.lyrics.root,.59,.93,-18);
        reveal(d.ticks,.52,.83,-16);
        reveal(d.monitor.root,.30,.80,-12);
        reveal(d.tools,.66,.96,-24);
        reveal(d.history.root,.49,.88,-18);
        this.actor.queue_repaint();
    }
    paint(a) {
        const ctx=a.get_context();
        const [w,h]=a.get_surface_size();
        const {width,height,scale}=this.bounds(w,h);
        const x=(w-width)/2+.5, y=.5;
        const right=w-x, bottom=height-.5;
        const q=this.amount;
        const r=Math.max(0,Math.min((height-1)/2,(18+16*Math.sqrt(q)+6*Math.sin(q*Math.PI))*scale));
        ctx.arc(right-r,y+r,r,-tau/4,0);
        ctx.arc(right-r,bottom-r,r,0,tau/4);
        ctx.arc(x+r,bottom-r,r,tau/4,tau/2);
        ctx.arc(x+r,y+r,r,tau/2,tau*.75);
        ctx.closePath();
        ctx.setSourceRGB(.022,.022,.022);
        ctx.fillPreserve();
        ctx.setSourceRGBA(1,1,1,.19);
        ctx.setLineWidth(1);
        ctx.stroke();
        ctx.$dispose();
    }
}

// All nine lights stay on the same button. After a short dwell the top
// corners become eyes and the remaining five lights trace a smile.
export function appGrid() {
    const face=new St.DrawingArea({style:'width: 26px; height: 26px;',
        x_align:center,y_align:center});
    const targets=[[-6,-6],[6,-6],[6,-2],[-6,-2],[0,8],[9,3],[-9,3],[-5,7],[5,7]];
    const settings=St.Settings.get();
    const motion=new Clutter.Timeline({actor:face,duration:1640});
    let pending=0,elapsed=0;
    function reset() {
        if (pending) GLib.Source.remove(pending);
        pending=elapsed=0;
        motion.stop();
    }
    face.greet=hover=>{
        if (pending) GLib.Source.remove(pending);
        pending=0;
        if (!hover || !settings.enable_animations || motion.is_playing()) return;
        pending=GLib.timeout_add_once(GLib.PRIORITY_DEFAULT,440,()=>{
            pending=0;
            if (face.mapped && settings.enable_animations) motion.start();
        });
    };
    motion.connect('new-frame',(_,ms)=>{
        elapsed=ms;
        face.queue_repaint();
    });
    motion.connect('completed',()=>{elapsed=0;face.queue_repaint();});
    face.connect('notify::mapped',()=>{if (!face.mapped) reset();});
    face.connect('destroy',reset);
    settings.connectObject('notify::enable-animations',()=>{reset();face.queue_repaint();},face);
    face.connect('repaint',()=>{
        const cr=face.get_context();
        try {
            const [w,h]=face.get_surface_size();
            const s=Math.min(w,h)/24;
            const smile=smoothstep(0,285,elapsed)*(1-smoothstep(1340,1640,elapsed));
            const wink=smoothstep(540,645,elapsed)*(1-smoothstep(805,950,elapsed));
            for (let i=0;i<9;i++) {
                const x0=(i%3-1)*7,y0=(Math.floor(i/3)-1)*7;
                const [x1,y1]=targets[i];
                const eye=i===1||i===2;
                const blink=eye ? wink : 0;
                const x=x0+smile*(x1-x0)+blink*(i===1?-1.9:1.9);
                const y=y0+smile*(y1-y0)+blink*(-4-y1);
                cr.setSourceRGB(.98,.97-.70*blink,.96-.75*blink);
                cr.arc(w/2+x*s,h/2+y*s,(2-.23*smile)*s,0,tau);
                cr.fill();
            }
        } finally { cr.$dispose(); }
    });
    return face;
}
