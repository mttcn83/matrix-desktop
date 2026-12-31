import Gio from 'gi://Gio';
import Clutter from 'gi://Clutter';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {State} from 'resource:///org/gnome/shell/ui/messageTray.js';

const ease=(q,a,b)=>{
    const t=Math.clamp((q-a)/(b-a),0,1);
    return t*t*(3-2*t);
};

// GNOME 50 and 51 animate opacity, then y, on this one bin. Keep its message,
// queue, interaction model, urgency, focus and completion callbacks. Take
// over just these two transitions so the message never travels from offstage.
export class BannerMotion {
    constructor(owner,listen) {
        this.owner=owner;
        this.tray=Main.messageTray;
        const bin=this.bin=this.tray._bannerBin;
        this.original=bin.ease;
        this.own=Object.hasOwn(bin,'ease');
        this.hook=params=>{
            const state=this.tray._notificationState;
            if (this.message && this.tray._banner===this.message &&
                (state===State.SHOWING || state===State.HIDING)) {
                if ('y' in params) {
                    this.transition(state===State.SHOWING,params);
                    return;
                }
                if ('opacity' in params && !params.onStopped && !params.onComplete) return;
            }
            this.original.call(bin,params);
        };
        bin.ease=this.hook;
        listen(bin,'child-added',(_,actor)=>{
            if (actor.has_style_class_name?.('notification-banner')) this.prepare(actor);
        });
        listen(bin,'child-removed',(_,actor)=>{
            if (actor===this.message) this.clear();
        });
        listen(St.Settings.get(),'notify::enable-animations',settings=>{
            if (settings.enable_animations || !this.clock) return;
            this.clock.stop();
            this.finish?.();
        });
    }

    prepare(message) {
        if (this.message) this.clear();
        this.message=message;
        this.q=0;
        this.startWidth=this.compactWidth();
        this.face=new St.DrawingArea({x_expand:true,y_expand:true});
        // During stage teardown the bin can destroy the backdrop before
        // removing the notification. Don't destroy a disposed actor twice.
        this.face.connect('destroy',()=>{
            this.clock?.stop();
            this.clock=null;
            this.face=null;
        });
        this.face.connect('repaint',actor=>this.paint(actor));
        this.icon=message._header?.get_first_child();
        if (this.icon) this.icon.opacity=0;
        // Keep real thumbnails. A generic symbolic app icon next to a
        // second symbolic header icon would repeat the same information.
        this.hideIcon=message._icon?.gicon instanceof Gio.ThemedIcon && message._icon.visible;
        if (this.hideIcon) message._icon.hide();
        message.add_style_class_name('matrix-banner');
        message.opacity=0;
        this.bin.insert_child_below(this.face,message);
    }

    compactWidth() {
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        return Math.max(92*scale,this.owner.primaryPill.width);
    }

    transition(open,params) {
        this.clock?.stop();
        this.clock=null;
        this.bin.y=0;
        this.bin.set_scale(1,1);
        this.bin.opacity=255;
        const from=this.q, to=open ? 1 : 0;
        this.returning=!open;
        this.owner.updateCenter();
        if (!open) this.startWidth=this.compactWidth();
        const finish=this.finish=()=>{
            this.finish=null;
            this.clock=null;
            if (this.message) this.frame(to);
            params.onStopped?.(true);
            params.onComplete?.();
        };
        // Lock and session changes must remove private content immediately.
        if (from===to || !St.Settings.get().enable_animations ||
            Main.sessionMode.isLocked || !Main.sessionMode.hasNotifications) {
            finish();
            return;
        }
        const duration=Math.max(1,Math.round((open?475:350)*Math.sqrt(Math.abs(to-from))));
        this.frame(from);
        const clock=this.clock=new Clutter.Timeline({actor:this.face,duration});
        clock.connect('new-frame',()=>{
            const t=clock.get_progress();
            this.frame(from+(to-from)*t);
        });
        clock.connect('completed',finish);
        clock.start();
    }

    frame(q) {
        this.q=q;
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const reveal=ease(q,.54,.90);
        this.face.opacity=Math.round(255*ease(q,0,.19));
        const buttons=this.message._buttonBox;
        if (buttons) {
            buttons.opacity=Math.round(255*ease(q,.68,.99));
            buttons.translation_y=6*scale*(1-ease(q,.67,1));
        }
        this.message.opacity=Math.round(255*reveal);
        this.message.translation_y=-8*scale*(1-reveal);
        this.face.queue_repaint();
    }

    paint(a) {
        const cr=a.get_context();
        try {
            const [w,h]=a.get_surface_size();
            const s=St.ThemeContext.get_for_stage(global.stage).scale_factor;
            const top=this.owner.panelSize.top*s;
            const pill=this.owner.panelSize.pill*s;
            if (w<2 || h<top+2) return;
            const q=this.q;
            const spread=ease(q,.04,.64);
            const grow=ease(q,.08,.77);
            const width=Math.min(w,this.startWidth+(w-this.startWidth)*spread);
            const height=Math.min(h-top,pill+(h-top-pill)*grow);
            const l=(w-width)/2+.5,r=w-l,y=top+.5,b=top+height-.5;
            const radius=Math.min((height-1)/2,pill/2+(29*s-pill/2)*spread);
            const pi=Math.PI;
            cr.arc(r-radius,y+radius,radius,-pi/2,0);
            cr.arc(r-radius,b-radius,radius,0,pi/2);
            cr.arc(l+radius,b-radius,radius,pi/2,pi);
            cr.arc(l+radius,y+radius,radius,pi,pi*1.5);
            cr.closePath();
            cr.setSourceRGB(.025,.025,.025);
            cr.fillPreserve();
            cr.setSourceRGBA(1,1,1,.19);
            cr.setLineWidth(1);
            cr.stroke();

            // A short pulse widens into an envelope and docks at the source
            // icon. During the reveal the native labels keep their final size.
            let destX=30*s,destY=top+25*s;
            if (this.icon?.mapped && this.icon.width) {
                const [ax,ay]=a.get_transformed_position();
                const [ix,iy]=this.icon.get_transformed_position();
                destX=ix-ax+this.icon.width/2;
                destY=iy-ay+this.icon.height/2-this.message.translation_y;
            }
            const travel=ease(q,.14,.61);
            const cx=w/2+(destX-w/2)*travel;
            const cy=top+pill/2+(destY-top-pill/2)*travel;
            const pitch=(2.25+.48*Math.sin(pi*travel))*s;
            for (let x=-4;x<=4;x++) {
                const step=Math.abs(x);
                const lit=ease(q,step*.025,.21+step*.025);
                for (let j=-3;j<=3;j++) {
                    const edge=step===4 || Math.abs(j)===3;
                    const fold=j===1-step;
                    const alpha=(edge||fold ? lit:0)+(j===0 ? 1-lit : 0);
                    if (alpha===0) continue;
                    cr.setSourceRGBA(1,.24,.18,alpha);
                    cr.rectangle(cx+(x-.38)*pitch,cy+(j-.38)*pitch,.76*pitch,.76*pitch);
                    cr.fill();
                }
            }
        } finally {
            cr.$dispose();
        }
    }

    clear() {
        this.clock?.stop();
        this.clock=this.finish=null;
        this.returning=false;
        this.message=null;
        this.icon=null;
        this.face?.destroy();
        this.face=null;
    }

    destroy() {
        if (this.bin.ease===this.hook) {
            if (this.own) this.bin.ease=this.original;
            else delete this.bin.ease;
        }
        if (this.message) {
            this.clock?.stop();
            this.message.remove_style_class_name('matrix-banner');
            if (this.icon) this.icon.opacity=255;
            if (this.hideIcon) this.message._icon.show();
            if (this.message._buttonBox) {
                this.message._buttonBox.opacity=255;
                this.message._buttonBox.translation_y=0;
            }
            this.message.translation_y=0;
            this.message.opacity=255;
            const finish=this.finish;
            this.clear();
            finish?.();
        }
    }
}
