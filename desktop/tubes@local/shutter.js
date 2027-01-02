import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const center=Clutter.ActorAlign.CENTER;
const pi=Math.PI;
const phase=(t,lo,hi)=>Math.clamp((t-lo)/(hi-lo),0,1);
function smooth(t,lo,hi) {
    const p=phase(t,lo,hi);
    return p*p*(3-2*p);
}
const captureKeys=new Set(['show-screenshot-ui','screenshot','screenshot-window']);

// A 15 × 15 matrix. The frame closes around the lens, then a check writes
// itself from the lower left. All positions stay on the same LED lattice.
function glyph(cr,cx,cy,pitch,t,visibility) {
    const flash=smooth(t,190,268)*(1-smooth(t,268,390));
    const change=smooth(t,365,575);
    for (let y=-7;y<=7;y++) for (let x=-7;x<=7;x++) {
        const u=Math.abs(x), v=Math.abs(y);
        const r=Math.hypot(x,y);
        const frame=(u===6 && v<=3) || (v===4 && u<=5);
        const lens=Math.abs(r-2.2)<.55;
        const camera=frame || lens || (y===-5 && u<3);
        const corner=(u===6 && v>=4 && v<7) || (v===6 && u>=4 && u<7);
        const check=x>=-4 && x<=5 && Math.abs(y-(3-Math.abs(x+1)))<1.1;
        const reveal=smooth(t,30,180);
        const lit=(camera ? reveal : 0)+(corner ? 1-reveal : 0);
        const iris=r<2 ? flash : 0;
        const stroke=check ? smooth(t,367+(x+4)*18,452+(x+4)*18) : 0;
        const energy=Math.max(lit,iris)*(1-change);
        const alpha=Math.max(energy,stroke)*visibility;
        if (!alpha) continue;
        const white=stroke>0 || lens ? flash : 0;
        cr.setSourceRGBA(1,.25+white*.75,.19+white*.81,alpha);
        const d=pitch*(.73+.13*flash);
        cr.rectangle(cx+x*pitch-d/2,cy+y*pitch-d/2,d,d);
        cr.fill();
    }
}

// A separate, non-reactive layer leaves the current grab, keyboard focus,
// hover targets, clipboard and the actual island contents untouched.
export class Shutter {
    constructor(owner,listen) {
        this.owner=owner;
        this.amount=this.count=0;
        this.requests=new Set();
        this.actor=new St.Widget({visible:false,reactive:false,can_focus:false,
            layout_manager:new Clutter.BinLayout(),accessible_name:'Screenshot taken'});
        this.background=new St.DrawingArea({x_expand:true,y_expand:true});
        this.background.connect('repaint',a=>this.paint(a));
        this.row=new St.BoxLayout({style_class:'tube-shot-row',x_align:center,y_align:center});
        this.title=new St.Label({text:'Screenshot taken',style_class:'tube-shot-title',y_align:center});
        this.resolution=new St.Label({style_class:'tube-shot-size',y_align:center});
        this.row.add_child(this.title);
        this.row.add_child(this.resolution);
        this.actor.add_child(this.background);
        this.caption=new Clutter.Clone({source:owner.panelTime,x_expand:true,y_expand:true,
            x_align:center,y_align:center});
        this.actor.add_child(this.caption);
        this.actor.add_child(this.row);
        Main.uiGroup.add_child(this.actor);
        this.actor.connect('destroy',()=>this.stop());
        listen(Main.layoutManager,'monitors-changed',()=>this.clear());
        listen(Main.sessionMode,'updated',()=>{
            if (!this.allowed()) this.clear();
        });
        listen(St.Settings.get(),'notify::enable-animations',()=>this.clear());
    }

    allowed() {
        return !Main.sessionMode.isLocked && !Main.sessionMode.isGreeter && Main.sessionMode.hasWindows;
    }

    expect(monitor,width,height) {
        const request={monitor,width,height};
        this.requests.add(request);
        // A normal thumbnail consumes this request first. Even when GNOME
        // omits the preview, a successful save deserves an acknowledgement.
        return (saved=false)=>{
            if (!this.requests.delete(request) || !saved) return;
            try { this.show(null,request); }
            catch (error) { console.error('Matrix screenshot confirmation failed',error); }
        };
    }

    show(image,completed=null) {
        if (!this.allowed()) return;
        const [px,py]=global.get_pointer();
        const [ok,w,h]=completed ? [true,completed.width,completed.height] : image.get_preferred_size();
        const request=completed ?? [...this.requests].find(q=>q.width===w && q.height===h);
        if (request) this.requests.delete(request);
        const source=Main.layoutManager.monitors.includes(request?.monitor) ? request.monitor : null;
        const m=source ?? Main.layoutManager.monitors.find(({x,y,width,height})=>
            px>=x && py>=y && px<x+width && py<y+height) ?? Main.layoutManager.primaryMonitor;
        if (!m) return;
        this.stop();
        this.count++;
        // Read only the dimensions. Never keep a full-resolution texture.
        this.resolution.text=ok ? w+' × '+h : '';
        this.resolution.visible=!!ok;
        const s=this.scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const primary=m.index===Main.layoutManager.primaryIndex;
        const {island,drawer,panelTime,phase,launcher,panelSize}=this.owner;
        const drawerOpen=primary && drawer?.opened;
        const overview=primary && Main.overview.visibleTarget;
        const osd=Main.osdWindowManager?._osdWindows?.[m.index];
        const meter=primary && osd?.visible && osd._hbox?.opacity>0;
        const panel=primary && !drawerOpen && !overview && island.mapped &&
            !this.owner.target && !this.owner.centerHidden && !m.inFullscreen && !launcher?.isOpen;
        const start=panel ? Math.max(40*s,this.owner.primaryPill.width) : 24*s;
        this.startWidth=start;
        this.startHeight=panel ? panelSize.pill*s : 8*s;
        this.endHeight=primary && Main.panel.statusArea.dateMenu.menu.isOpen ? panelSize.pill*s : 56*s;
        this.panel=!!panel;
        this.caption.visible=this.panel;
        const middle=m.x+m.width/2;
        this.origin=panel ? phase.get_transformed_position()[0]+phase.width/2-middle : 0;
        if (panel)
            this.caption.translation_x=Math.round(panelTime.get_transformed_position()[0]+panelTime.width/2-middle);
        const offsetY=Math.max((overview ? panelSize.height+4 : panelSize.top)*s,
            drawerOpen ? drawer.surface.y+drawer.surface.height-m.y+8*s : 0,
            meter ? osd._hbox.get_transformed_position()[1]-m.y+osd._hbox.height+8*s : 0);
        this.attached=!!drawerOpen;
        this.row.translation_x=22*s;
        this.owner.composePanel(true,'capture');
        this.actor.show();
        Main.uiGroup.set_child_above_sibling(this.actor,null);
        const [,textWidth]=this.row.get_preferred_width(-1);
        this.textWidth=textWidth;
        this.fullWidth=Math.min(m.width-16*s,Math.max(start+18*s,244*s,textWidth+96*s));
        const width=Math.ceil(this.fullWidth+10*s);
        this.actor.set_size(width,60*s);
        this.actor.set_position(m.x+Math.round((m.width-width)/2),m.y+Math.round(offsetY));
        // Discard the previous acknowledgement before Shell takes another
        // snapshot, including the frozen stage captured on pressing Print.
        this.filter=global.window_manager.connect('filter-keybinding',(_wm,binding)=>{
            // Mutter can check the binding again on key-up, after the PNG
            // has been delivered. Only a new press starts another capture.
            const event=Clutter.get_current_event();
            if (event?.type()!==Clutter.EventType.KEY_PRESS ||
                (event.get_flags() & Clutter.EventFlags.FLAG_REPEATED)) return false;
            if (captureKeys.has(binding.get_name())) this.clear();
            return false;
        });
        if (!St.Settings.get().enable_animations) {
            this.frame(730);
            this.hold=GLib.timeout_add_once(GLib.PRIORITY_DEFAULT,1950,()=>{
                this.hold=0;
                this.clear();
            });
            return true;
        }
        this.frame(0);
        this.animate(685,0,()=>{
            // No animation callback or repaint while the message is still.
            this.hold=GLib.timeout_add_once(GLib.PRIORITY_DEFAULT,1300,()=>{
                this.hold=0;
                this.animate(350,1250,()=>this.clear());
            });
        });
        return true;
    }

    animate(duration,start,done) {
        this.clock=new Clutter.Timeline({actor:this.actor,duration});
        this.clock.connect('new-frame',(_c,elapsed)=>this.frame(start+elapsed));
        this.clock.connect('completed',()=>{
            this.clock=null;
            this.frame(start+duration);
            done();
        });
        this.clock.start();
    }

    frame(t) {
        this.t=t;
        const out=smooth(t,1250,1600);
        const reveal=smooth(t,170,360)*(1-smooth(t,1250,1425));
        const details=smooth(t,210,435)*(1-smooth(t,1250,1400));
        this.amount=smooth(t,0,380)*(1-out);
        this.actor.opacity=this.panel ? 255 : Math.round(255*smooth(t,0,105)*(1-smooth(t,1490,1600)));
        this.actor.translation_y=this.attached ? -8*this.scale*(1-this.amount) : 0;
        if (this.panel) {
            const handoff=smooth(t,0,105)*(1-smooth(t,1495,1600));
            this.caption.opacity=Math.round(255*(1-handoff));
            this.caption.translation_y=this.startHeight/2-(30+5*handoff)*this.scale;
        }
        this.title.opacity=Math.round(reveal*255);
        this.resolution.opacity=Math.round(details*255);
        this.title.translation_y=(1-reveal)*-6*this.scale;
        this.resolution.translation_x=(1-details)*-12*this.scale;
        this.row.translation_y=this.endHeight/2-30*this.scale;
        this.background.queue_repaint();
    }

    paint(a) {
        const cr=a.get_context();
        try {
            const [w]=a.get_surface_size();
            const t=this.t,s=this.scale;
            const spread=1-(1-phase(t,0,385))**3;
            const tuck=smooth(t,1310,1600);
            const bounce=4*s*Math.sin(pi*phase(t,175,460));
            const width=this.startWidth+(this.fullWidth-this.startWidth)*spread*(1-tuck)+bounce;
            const height=this.startHeight+(this.endHeight-this.startHeight)*this.amount;
            const left=(w-width)/2+.5,right=w-left;
            const top=.5,bottom=height-.5;
            const r=Math.min((height-1)/2,(width-1)/2);
            if (r<=0) return;
            cr.arc(right-r,top+r,r,-pi/2,0);
            cr.arc(right-r,bottom-r,r,0,pi/2);
            cr.arc(left+r,bottom-r,r,pi/2,pi);
            cr.arc(left+r,top+r,r,pi,1.5*pi);
            cr.closePath();
            cr.setSourceRGB(.024,.024,.024);
            cr.fillPreserve();
            cr.setSourceRGBA(1,1,1,.19);
            cr.setLineWidth(1);
            cr.stroke();
            // Hand off the existing red light before revealing the text.
            const travel=smooth(t,0,175)*(1-smooth(t,1435,1580));
            const x=w/2+this.origin*(1-travel)-travel*(this.textWidth/2+4*s);
            const pitch=(1.28+(this.endHeight>40*s?1.17:.62)*travel)*s;
            glyph(cr,x,height/2,pitch,t,smooth(t,48,130)*(1-smooth(t,1435,1540)));
        } finally {
            cr.$dispose();
        }
    }

    stop() {
        this.clock?.stop();
        this.clock=null;
        if (this.hold) GLib.Source.remove(this.hold);
        this.hold=0;
        if (this.filter) global.window_manager.disconnect(this.filter);
        this.filter=0;
    }

    clear() {
        this.stop();
        this.actor.hide();
        this.owner.composePanel(false,'capture');
        this.amount=0;
    }

    destroy() {
        this.requests.clear();
        this.clear();
        this.actor.destroy();
    }
}
