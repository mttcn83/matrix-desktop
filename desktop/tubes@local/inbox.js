import {led} from './display.js';
import {isCapturePreview} from './capture.js';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import {fixMarkup} from 'resource:///org/gnome/shell/misc/util.js';
import {NotificationDestroyedReason} from 'resource:///org/gnome/shell/ui/messageTray.js';

const center=Clutter.ActorAlign.CENTER;
const vertical=Clutter.Orientation.VERTICAL;
const column=style=>new St.BoxLayout({style_class:style,orientation:vertical});
const row=style=>new St.BoxLayout({style_class:style});
const label=(style,text='')=>new St.Label({style_class:style,text,y_align:center});
const line=s=>String(s ?? '').replace(/\s+/gu,' ').trim();
const pad=n=>String(n).padStart(2,'0');
const add=(box,...items)=>items.forEach(item=>box.add_child(item));
// The shell grows to the actual message height. Reveal the lower rows
// only when there is space for them, keeping the control hitboxes fixed.
function revealRow(row,delay) {
    if (!St.Settings.get().enable_animations) return;
    row.opacity=0;
    row.translation_y=-5*St.ThemeContext.get_for_stage(global.stage).scale_factor;
    row.ease({opacity:255,translation_y:0,delay,duration:155,mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
}

function wrap(actor) {
    actor.clutter_text.line_wrap=true;
    actor.clutter_text.line_wrap_mode=Pango.WrapMode.WORD_CHAR;
    actor.clutter_text.ellipsize=Pango.EllipsizeMode.END;
    return actor;
}

function button(name,child,fn,style='tube-action') {
    const b=new St.Button({style_class:style,child,accessible_name:name,
        track_hover:true,can_focus:true,y_align:center});
    b.connect('clicked',fn);
    return b;
}

function mark(name) {
    const bits=name==='calendar' ? [34,127,65,127,85,65,127] : [0,34,20,8,20,34,0];
    const a=new St.DrawingArea({style_class:'tube-mail-mark',x_align:center,y_align:center});
    a.connect('repaint',actor=>{
        const c=actor.get_context();
        const pitch=Math.min(...actor.get_surface_size())/7;
        c.setSourceRGB(.95,.95,.95);
        for (let y=0;y<7;y++) for (let x=0;x<7;x++)
            if (bits[y] & 1<<x) c.rectangle((x+.13)*pitch,(y+.13)*pitch,pitch*.74,pitch*.74);
        c.fill();
        c.$dispose();
    });
    return a;
}

// A letter enters the same 25×25 display as the clock. The flap stays
// open when empty. There is no continuing frame callback at rest.
function envelope(empty) {
    const face=new St.DrawingArea({style_class:'tube-record',x_align:center,y_align:center});
    const motion=new Clutter.Timeline({actor:face,duration:empty ? 2180 : 465});
    motion.connect('new-frame',()=>face.queue_repaint());
    motion.connect('completed',()=>face.queue_repaint());
    face.connect('destroy',()=>motion.stop());
    face.connect('notify::mapped',()=>{
        if (!face.mapped) motion.stop();
        else if (St.Settings.get().enable_animations) motion.start();
    });
    face.connect('repaint',a=>{
        const ctx=a.get_context();
        const [w,h]=a.get_surface_size();
        const p=Math.min(w,h)/25;
        const ms=motion.is_playing() ? motion.get_elapsed_time() : 2180;
        const t=Math.min(1,ms/465);
        // One little heart floats out of the open envelope. Erase only the
        // flap behind it. The actual unread badge belongs to the other state.
        const lift=Math.clamp((ms-450)/1430,0,1);
        const beat=Math.max(0,Math.min(1,(ms-440)/250,(2120-ms)/425));
        const top=Math.round(-1-9*(1-(1-lift)**2));
        const heart=[54,127,127,62,28,8];
        const fold=Math.round(-8+10*(empty ? (1-t)**2 : t*t*(3-2*t)));
        for (let y=-12;y<=12;y++) for (let x=-12;x<=12;x++) {
            const u=Math.abs(x);
            if (x*x+y*y>153) continue;
            const edge=(u===8 && y>=-3 && y<=6) || (u<=8 && y===6);
            const flap=u<=8 && y===Math.round(fold+(-3-fold)*u/8);
            const seam=u<=7 && y===-3 && fold>=-3;
            const lower=u>=4 && u<=7 && y===u-2;
            const badge=(x-7)**2+(y+5)**2;
            const white=edge || flap || seam || lower;
            if (empty && beat && u<=3 && (heart[y-top] & (1<<(x+3)))) {
                const v=white ? .99 : .115;
                ctx.setSourceRGB(v+(1-v)*beat,v+(.25-v)*beat,v+(.18-v)*beat);
            } else if (!empty && t>.62 && badge<=10) {
                if (badge<=4) ctx.setSourceRGB(1,.25,.18);
                else ctx.setSourceRGB(.06,.06,.06);
            } else {
                const v=white ? .99 : .115;
                ctx.setSourceRGB(v,v,v);
            }
            ctx.rectangle(w/2+(x-.37)*p,h/2+(y-.37)*p,.74*p,.74*p);
            ctx.fill();
        }
        ctx.$dispose();
    });
    return face;
}

// Only the selected notification is acknowledged. The two neighboring
// previews remain unread and every operation resolves against the live tray.
export class Inbox {
    constructor(island) {
        this.island=island;
        this.root=column('tube-history');
        this.root.hide();
        this.root.can_focus=true;
        this.root.reactive=true;
        const top=row('tube-nav');
        this.back=button('Back to controls',led('back',19),()=>this.hide());
        this.index=label('tube-mail-index');
        this.index.x_expand=true;
        this.newer=button('Newer notification',led('prev',18),()=>this.navigate(-1));
        this.older=button('Older notification',led('next',18),()=>this.navigate(1));
        this.quiet=button('Do Not Disturb',led('bell',19),()=>island.feedback.toggleQuiet());
        this.calendar=button('Open calendar',mark('calendar'),()=>island.calendar());
        add(top,this.back,label('tube-mail-heading','INBOX'),this.index,
            this.newer,this.older,this.quiet,this.calendar);
        this.queue=column('tube-mail-queue');
        add(this.root,top,this.queue);
        this.root.connect('captured-event',(_,event)=>{
            if (event.type()!==Clutter.EventType.KEY_PRESS) return false;
            const key=event.get_key_symbol();
            if (key===Clutter.KEY_Left || key===Clutter.KEY_Up) this.navigate(-1);
            else if (key===Clutter.KEY_Right || key===Clutter.KEY_Down) this.navigate(1);
            else if (key===Clutter.KEY_Delete) this.run('dismiss');
            else if (key===Clutter.KEY_BackSpace) this.hide();
            else if (key===Clutter.KEY_Tab || key===Clutter.KEY_ISO_Left_Tab) {
                const reverse=!!(event.get_state() & Clutter.ModifierType.SHIFT_MASK);
                const items=[this.back,this.newer,this.older,this.quiet,this.calendar,
                    this.open,this.dismiss,...(this.message?._buttonBox.get_children() ?? []),
                    ...this.queue.get_children()].filter(a=>a?.mapped && a.can_focus);
                const i=items.indexOf(global.stage.get_key_focus());
                if (items.length) items[(Math.max(reverse?0:-1,i)+(reverse?-1:1)+items.length)%items.length].grab_key_focus();
            } else if (key===Clutter.KEY_Return && global.stage.get_key_focus()===this.root)
                this.run('open');
            else return false;
            return true;
        });
    }

    list() {
        return Array.from(this.island.feedback.sources.keys())
            .flatMap(source=>source.notifications)
            .filter(n=>!isCapturePreview(n))
            .sort((a,b)=>b.datetime.compare(a.datetime));
    }

    show() {
        this.root.show();
        this.island.refresh();
        this.navigate(0);
        this.root.grab_key_focus();
    }

    hide() {
        if (this.island.opened) this.island.select(this.island.mode,-1);
        else this.reset();
    }

    reset() {
        const focus=global.stage.get_key_focus();
        if (focus && this.root.contains(focus)) global.stage.set_key_focus(null);
        this.root.hide();
        if (this.pending) GLib.Source.remove(this.pending);
        this.pending=0;
        this.current=this.destination=this.neighbors=this.actions=null;
        this.message?.destroy();
        this.message=this.open=this.dismiss=this.emptyText=null;
        this.queue.destroy_all_children();
    }

    run(operation) {
        const n=this.current;
        if (!this.island.opened || !n || this.destination || !this.list().includes(n)) return;
        if (operation==='dismiss') n.destroy(NotificationDestroyedReason.DISMISSED);
        else if (operation==='open') n.activate();
        else if (n.actions.includes(operation)) operation.activate();
        this.sync();
    }

    time(n) {
        const time=n.datetime.to_local();
        const today=GLib.DateTime.new_now_local().format('%F')===time.format('%F');
        const format=this.island.owner.preferences.get_string('clock-format')==='12h' ? '%l:%M %p' : '%H:%M';
        return time.format(today ? format : '%e %b').trim();
    }

    makeMessage(n) {
        const message=column('tube-mail-message');
        const body=row('tube-mail-body');
        const copy=column('tube-mail-copy');
        copy.x_expand=true;
        copy.x_align=Clutter.ActorAlign.FILL;
        const meta=row('tube-mail-meta');
        const source=label('tube-mail-source');

        const date=label('tube-mail-date');
        const title=wrap(label('tube-mail-title'));
        const text=wrap(label('tube-mail-bodytext'));
        add(meta,source,new St.Widget({x_expand:true}),date);
        add(copy,meta,title,text);
        this.open=button('Open notification',copy,()=>this.run('open'),'tube-mail-open');
        this.open.x_expand=true;
        this.open.x_align=Clutter.ActorAlign.FILL;
        this.dismiss=button('Dismiss notification',mark('dismiss'),()=>this.run('dismiss'));
        this.dismiss.visible=!!n;
        this.dismiss.y_align=Clutter.ActorAlign.START;
        const app=n?.source.app ?? n?.source._app;
        const logos=this.island.owner.logos;
        const hasMark=app?.get_id && logos.records.has(app.get_id());
        const icon=hasMark ? logos.actor(app,60) : envelope(!n);
        add(body,new St.Bin({style_class:'tube-record',child:icon}),this.open,this.dismiss);
        const actions=message._buttonBox=row('tube-mail-actions');
        add(message,body,actions);
        if (!n) {
            this.actions=null;
            meta.hide();
            this.open.reactive=this.open.can_focus=false;
            this.open.accessible_name=title.text='No notifications';
            this.emptyText=text;
            actions.hide();
            return message;
        }
        this.emptyText=null;
        const update=()=>{
            if (n!==this.current) return;
            source.text=line(n.source.title).toUpperCase();
            date.text=this.time(n);
            this.open.accessible_name=title.text=line(n.title) || line(n.source.title);
            const bodyText=line(n.body);
            text.visible=!!bodyText;
            text.clutter_text.set_markup(fixMarkup(bodyText,n.useBodyMarkup));
            if (this.message===message) this.island.fit();
        };
        update();
        n.connectObject('notify::datetime',update,'notify::title',update,'notify::body',update,
            'action-added',()=>this.sync(),'action-removed',()=>this.sync(),message);
        this.actions=n.actions.slice(0,3);
        // Keep short controls under the title. Longer actions can use two
        // lines and share the full footer width for a three-action message.
        const full=this.actions.length===3 && this.actions.some(a=>line(a.label).length>10);
        if (full) actions.add_style_class_name('wide');
        if (this.actions.length===1) actions.add_style_class_name('single');
        for (const action of this.actions) {
            const caption=wrap(label('tube-mail-action-label',line(action.label)));
            caption.clutter_text.line_alignment=Pango.Alignment.CENTER;
            const control=button(action.label,caption,()=>this.run(action),'tube-mail-action');
            control.x_expand=full;
            actions.add_child(control);
        }
        actions.visible=this.actions.length>0;
        if (actions.visible) revealRow(actions,95);
        return message;
    }

    previews(list,pos) {
        const neighbors=list.filter((_,i)=>i!==pos).slice(0,2);
        if (this.neighbors?.length===neighbors.length && neighbors.every((n,i)=>this.neighbors[i]===n)) return;
        this.neighbors=neighbors;
        this.queue.destroy_all_children();
        this.queue.visible=!!neighbors.length;
        for (const n of neighbors) {
            const preview=row('tube-mail-preview');
            preview.x_expand=true;
            preview.x_align=Clutter.ActorAlign.FILL;
            const name=label('tube-mail-name',line(n.source.title));
            const title=label('tube-mail-summary',line(n.title) || line(n.body));

            const date=label('tube-mail-date',this.time(n));
            const dot=new St.Widget({y_align:center});
            add(preview,dot,name,title,new St.Widget({x_expand:true}),date);
            const b=button(title.text,preview,()=>{
                const current=this.list();
                if (current.includes(n)) this.navigate(current.indexOf(n)-Math.max(0,current.indexOf(this.current)));
            },'tube-mail-item');
            const update=()=>{
                dot.style_class=n.acknowledged?'tube-mail-seen':'tube-mail-unread';
                name.text=line(n.source.title);
                b.accessible_name=title.text=line(n.title) || line(n.body);
                date.text=this.time(n);
            };
            update();
            // connectObject releases every signal when this preview is retired.
            n.connectObject('notify::datetime',update,'notify::title',update,
                'notify::body',update,'notify::acknowledged',update,b);
            b.x_align=Clutter.ActorAlign.FILL;
            b.x_expand=true;
            this.queue.add_child(b);
            revealRow(b,145+25*neighbors.indexOf(n));
        }
    }

    navigate(step,replace=false) {
        if (!this.root.visible) return;
        const list=this.list();
        const base=list.indexOf(this.destination ?? this.current);
        const pos=list.length ? Math.clamp(Math.max(0,base)+step,0,list.length-1) : -1;
        const target=list[pos] ?? null;
        const quiet=this.island.feedback.quiet;
        this.quiet.child.setSymbol(quiet?'quiet':'bell',quiet);
        this.quiet.checked=quiet;
        this.quiet.accessible_name=quiet?'Allow notification banners':'Turn on Do Not Disturb';
        this.quiet.can_focus=this.quiet.reactive=this.island.feedback.settings.is_writable('show-banners');
        if (!replace && this.destination) {
            if (step) this.destination=target;
            return;
        }
        if (step && this.message && this.current!==target && target && St.Settings.get().enable_animations) {
            this.destination=target;
            this.message.ease({opacity:0,translation_x:-14*Math.sign(step),duration:100,
                mode:Clutter.AnimationMode.EASE_IN_QUAD,onStopped:()=>{
                    if (this.destination) this.navigate(0,true);
                }});
            return;
        }
        this.destination=null;
        this.index.text=pos<0 ? '' : pad(pos+1)+' / '+pad(list.length);
        this.newer.visible=this.older.visible=list.length>1;
        this.newer.reactive=this.newer.can_focus=pos>0;
        this.older.reactive=this.older.can_focus=pos<list.length-1;
        for (const btn of [this.newer,this.older]) {
            btn.opacity=btn.reactive?255:75;
            btn.track_hover=btn.reactive;
        }
        const updated=target && (this.actions?.length!==Math.min(3,target.actions.length) ||
            this.actions.some((action,i)=>action!==target.actions[i]));
        if (!this.message || this.current!==target || updated) {
            const offset=this.message?.translation_x ?? 0;
            const focus=global.stage.get_key_focus();
            if (focus && this.root.contains(focus)) this.root.grab_key_focus();
            this.message?.destroy();
            this.current=target;
            this.message=this.makeMessage(target);
            this.root.insert_child_at_index(this.message,1);
            if (target && !target.acknowledged) target.acknowledged=true;
            this.message.opacity=0;
            this.message.translation_x=-offset;
            this.message.translation_y=offset ? 0 : 7;
            this.message.ease({opacity:255,translation_x:0,translation_y:0,duration:245,
                mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
        } else if (replace) this.message.ease({opacity:255,translation_x:0,duration:150});
        if (this.emptyText) this.emptyText.text=quiet ? 'Do Not Disturb is on' : 'Banners are on';
        this.previews(list,pos);
        this.island.fit();
    }

    sync() {
        if (!this.root.visible || this.pending) return;
        this.pending=GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE,()=>{
            this.pending=0;
            this.navigate(0);
            return GLib.SOURCE_REMOVE;
        });
    }
}
