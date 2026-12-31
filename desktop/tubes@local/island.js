import {matrixClock} from './matrix.js';
import {Glyph} from './glyph.js';
import {Vessel,led} from './display.js';
import {Passage} from './passage.js';
import {ribbon} from './ribbon.js';
import {Inbox} from './inbox.js';
import {Lyrics} from './lyrics.js';
import {Monitor} from './monitor.js';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Slider} from 'resource:///org/gnome/shell/ui/slider.js';

const center = Clutter.ActorAlign.CENTER;
// A dim last frame at the page boundary keeps the display from blinking off.
const pageLow = 32;
const label = (style,text='') => new St.Label({style_class:style,text,y_align:center});
const row = style => new St.BoxLayout({style_class:style});
const column = style => new St.BoxLayout({style_class:style,orientation:Clutter.Orientation.VERTICAL,x_expand:true});
const add = (parent,...children) => children.forEach(child=>parent.add_child(child));
const fmt = seconds => {
    const n = Math.max(0,Math.floor(seconds));
    return Math.floor(n/60)+':'+String(n%60).padStart(2,'0');
};
function button(name, child, action, style='tube-action') {
    const btn = new St.Button({accessible_name:name,can_focus:true,track_hover:true,
        style_class:style,child,y_align:center});
    btn.connect('clicked',action);
    return btn;
}

export class Island {
    constructor(owner,listen) {
        this.owner = owner;
        this.clock = owner.config;
        this.player = owner.player;
        this.feedback = owner.feedback;
        this.deadline = this.remaining = 0;
        this.timers = new Map();
        this.opened = false;
        this.pinned = false;
        this.surface = new St.Widget({visible:false,reactive:true,track_hover:true,
            layout_manager:new Clutter.BinLayout(),clip_to_allocation:true,accessible_name:'Matrix controls'});
        // A compositor shutdown can destroy the stage before disable().
        this.surface.connect('destroy',()=>{
            this.stopTimers();
            this.pageMotion?.stop();
            this.incomingParts=this.pageParts=this.nextPage=null;
        });
        this.content = column('tube-content');
        this.content.y_expand=true;
        this.content.y_align = Clutter.ActorAlign.START;
        this.vessel = new Vessel(this,owner);
        this.pageMotion = new Clutter.Timeline({actor:this.surface,duration:270});
        this.pageMotion.connect('new-frame',()=>this.animatePage(this.pageMotion.get_progress()));
        this.pageMotion.connect('completed',()=>this.finishPage());
        add(this.surface,this.vessel.actor,this.vessel.cover);
        // The same physical LED array stays in place across media and timer.
        this.activity = row('tube-media');
        this.media = row('tube-media');
        this.player.toggle.set_style('width: 44px; height: 44px; border-radius: 22px;');
        this.record = new Glyph();
        this.record.actor.add_style_class_name('tube-record');
        this.record.actor.reactive = false;
        this.title = label('tube-title');
        this.artist = label('tube-sub');
        const details = column('tube-track');
        details.x_expand = true;
        details.y_align = center;
        add(details,this.title,this.artist);
        this.switcher = button('Next media player',this.record.actor,()=>this.player.cycle(),'tube-switch');
        this.switcher.set_pivot_point(.5,.5);
        this.media.x_expand = true;
        add(this.media,details,this.player.actor);
        this.seek = row('tube-progress');
        this.elapsed = label('tube-stamp');
        this.duration = label('tube-stamp');
        this.slider = new Slider(0);
        this.slider.add_style_class_name('tube-slider');
        this.slider.accessible_name = 'Playback position';
        this.slider.y_align = center;
        this.slider.connect('drag-begin',()=>{this.dragging=true;});
        this.slider.connect('drag-end',()=>{
            this.dragging=false;
            this.commitSeek();
            this.maybeClose();
        });
        this.slider.connect('notify::value',()=>{
            if (this.updating) return;
            this.elapsed.text = fmt(this.slider.value*this.player.length);
            if (!this.dragging) this.after('seek',125,()=>this.commitSeek());
        });
        this.ribbon = ribbon(this.slider);
        this.loop = new Passage(this.player, this, () => this.renderLoop());
        this.loopButton = button('Mark start of loop', label('tube-loop-label','Loop'),
            () => this.loop.mark(), 'tube-loop');
        this.loopButton.connect('button-press-event', (_, event) => {
            if (event.get_button() !== 3 || this.loop.start === null) return Clutter.EVENT_PROPAGATE;
            this.loop.clear();
            return Clutter.EVENT_STOP;
        });
        add(this.seek,this.elapsed,this.ribbon,this.duration,this.loopButton);

        this.ticks = new St.DrawingArea({style:'height: 34px;',x_expand:true});
        this.ticks.connect('repaint',a=>{
            const cr=a.get_context();
            const [w,h]=a.get_surface_size();
            const elapsed=1-this.remaining/(this.clock.get_int('timer-minutes')*60);
            const pitch=w/60;
            for (let i=0;i<60;i++) {
                const count=i%5===0 ? 3 : 1;
                if (i===Math.floor(60*elapsed)) cr.setSourceRGB(1,.21,.14);
                else if (i<60*elapsed) cr.setSourceRGB(.28,.28,.28);
                else cr.setSourceRGB(.9,.9,.9);
                for (let j=0;j<count;j++) {
                    cr.newSubPath();
                    cr.arc((i+.5)*pitch,h/2+(j-(count-1)*.5)*pitch*.68,pitch*.234,0,2*Math.PI);
                }
                cr.fill();
            }
            cr.$dispose();
        });
        this.header = row('tube-header');
        this.date = label('tube-date');
        this.time = matrixClock(true);
        this.time.add_style_class_name('tube-digits');
        this.time.x_align=Clutter.ActorAlign.START;
        const readout=column('tube-readout');
        readout.y_align = center;
        add(readout,this.date,this.time);
        this.header.x_expand = true;
        this.returnMusic = button('Show player',led('music',23,false),()=>this.select('media'));
        add(this.header,readout,this.returnMusic);
        add(this.activity,this.switcher,this.header,this.media);

        this.tools = row('tube-tools');
        this.inboxLabel = label('tube-label');
        const inboxRow = row('tube-inline');
        add(inboxRow,led('mail'),this.inboxLabel);
        this.history = new Inbox(this);
        this.inbox = button('Open inbox',inboxRow,()=>this.select('inbox'),'tube-inbox');
        this.quiet = button('Do Not Disturb',led('bell'),
            ()=>this.feedback.toggleQuiet());
        this.timerText = label('tube-label');
        const timerRow = row('tube-inline');
        add(timerRow,led('timer'),this.timerText);
        this.timer = button('Start focus timer',timerRow,()=>this.toggleTimer(),'tube-timer');
        this.minus = button('Shorter timer',led('minus'),()=>this.adjust(-1));
        this.plus = button('Longer timer',led('plus'),()=>this.adjust(1));
        this.reset = button('Cancel timer',led('stop'),()=>this.stopTimer());
        this.pin = button('Pin controls',led('pin'),()=>{
            this.lyrics.temporaryPin=false;
            this.togglePin();
        });
        this.lyricsEnabled=this.clock.get_boolean('lyrics-enabled');
        this.lyrics=new Lyrics(this);
        this.monitor=new Monitor(this);
        const system=row('tube-inline');
        this.monitorLabel=label('tube-label','System');
        add(system,led('system',20),this.monitorLabel);
        this.monitorButton=button('Open system monitor',system,()=>this.select('monitor'),'tube-inbox');
        // The footer follows the case while the table already has its final
        // allocation. Keep incoming rows behind that moving boundary.
        this.tools.connect('notify::translation-y',()=>this.clipTable());
        this.monitor.root.connect('notify::allocation',()=>this.clipTable());
        const words=row('tube-inline');
        add(words,led('lyrics',18),label('tube-label','Lyrics'));
        this.lyricsButton=button('Show lyrics',words,()=>this.lyrics.enter(),'tube-inbox');
        this.utilities=row('tube-utilities');
        this.utilities.x_expand=true;
        this.mode = 'media';
        add(this.utilities,this.inbox,this.quiet,this.lyricsButton,new St.Widget({x_expand:true}),
            this.minus,this.timer,this.plus,this.reset,new St.Widget({x_expand:true}),this.monitorButton);
        add(this.tools,this.utilities,this.lyrics.footer,this.monitor.footer,this.pin);
        add(this.content,this.activity,this.seek,this.lyrics.root,this.ticks,
            this.monitor.root,this.tools,this.history.root);
        // The translating panel gets its final input region too late for
        // early clicks. Keep a stationary target below the drawer, including
        // the gap between the pill and the monitor edge.
        this.target = new St.Widget({visible:false,reactive:true,track_hover:true});
        // syncTarget owns visibility, including fullscreen. Shell otherwise
        // re-shows the hidden target when a different monitor changes state.
        Main.layoutManager.addChrome(this.target,{affectsStruts:false});
        Main.layoutManager.addChrome(this.surface,{affectsStruts:false});
        listen(owner.island,'notify::mapped',()=>this.syncTarget());
        listen(this.surface,'notify::height',()=>{
            if (this.feedback.busy && this.surface.visible) this.feedback.update();
        });
        const hover=()=>{
            if (this.disposed) return;
            if (this.hovered()) {
                this.cancel('close');
                this.cancel('peek');
                if (this.autoClosing) this.open();
                else if (!this.opened && !this.surface.visible && !this.dismissed && !this.timers.has('hover'))
                    this.after('hover',145,()=>{ if (this.hovered() && !this.dismissed) this.open(); });
            } else {
                // The top edge can reveal the panel faster than the hover
                // dwell. Continue a downward reach into the player even
                // before the moving surface is large enough to pick.
                if (owner.revealed && this.timers.has('hover') && this.reachingDown())
                    this.open();
                this.cancel('hover');
                // Leave can precede enter during the handoff. Rearm an
                // explicit dismissal only when the pointer really leaves.
                if (!this.overTarget()) this.dismissed=false;
                this.maybeClose();
                if (owner.revealed) owner.checkLeave();
            }
        };
        for (const actor of [owner.island,this.target,this.surface])
            listen(actor,'notify::hover',hover);
        const wheel = (_,event)=>{
            // A native scroll controller handles lyrics. Its companion wheel
            // event must not also advance the island to the timer.
            if (this.lyrics.root.mapped && this.lyrics.root.contains(global.stage.get_event_actor(event)))
                return true;
            if (this.slider.hover && this.slider.mapped) return false;
            // Mice and touchpads can each emit a second, emulated event.
            if (event.get_flags() & Clutter.EventFlags.FLAG_POINTER_EMULATED) return true;
            const dir = event.get_scroll_direction();
            let step = dir===Clutter.ScrollDirection.DOWN || dir===Clutter.ScrollDirection.RIGHT ? 1 : -1;
            if (dir===Clutter.ScrollDirection.SMOOTH) {
                const [dx,dy]=event.get_scroll_delta();
                const amount=Math.abs(dx)>Math.abs(dy)?dx:dy;
                if (Math.sign(this.delta)!==Math.sign(amount)) this.delta=0;
                this.delta+=amount;
                if (Math.abs(this.delta)<1) return true;
                step=Math.sign(this.delta);
                this.delta=0;
            }
            const list = this.activities();
            if (!this.opened) this.open();
            if (!this.opened || !list.length) return false;
            const current=this.nextPage ?? this.currentPage();
            const index=Math.max(0,list.indexOf(current));
            this.select(list[(index+step+list.length)%list.length],step);
            return true;
        };
        listen(this.surface,'scroll-event',wheel);
        listen(owner.island,'scroll-event',wheel);
        listen(this.target,'scroll-event',wheel);
        listen(this.surface,'key-press-event',(_,event)=>{
            if (this.monitor.root.visible && this.monitor.key(event)) return true;
            if (this.lyrics.root.visible && this.lyrics.key(event)) return true;
            if (event.get_key_symbol()!==Clutter.KEY_Escape) return false;
            this.close();
            return true;
        });
        listen(St.Settings.get(),'notify::enable-animations',settings=>{
            if (!settings.enable_animations) {
                this.finishPage();
                if (this.bodyHeight) {
                    this.surface.remove_transition('height');
                    this.surface.set_height(this.bodyHeight);
                    this.tools.remove_transition('translation-y');
                    this.tools.translation_y=0;
                }
            }
            if (!settings.enable_animations && this.vessel.motion.is_playing()) {
                this.vessel.motion.stop();
                this.vessel.finish();
            }
            this.refresh();
        });
        this.player.onUpdate = ()=>this.trackChanged();
        this.refresh();
    }

    after(name,delay,fn) {
        if (this.disposed) return;
        this.cancel(name);
        this.timers.set(name,GLib.timeout_add(GLib.PRIORITY_DEFAULT,delay,()=>{
            this.timers.delete(name);
            fn();
            return GLib.SOURCE_REMOVE;
        }));
    }

    cancel(name) {
        if (this.timers.has(name)) GLib.Source.remove(this.timers.get(name));
        this.timers.delete(name);
    }

    syncTarget() {
        if (this.disposed) return;
        const o=this.owner, m=Main.layoutManager.primaryMonitor;
        if (!m || m.inFullscreen || o.target!==0 || o.centerHidden || !o.island.mapped ||
            o.menus.size || Main.overview.visibleTarget || !o.primaryPill.width) {
            this.target.hide();
            return;
        }
        // During an automatic fold the card is still reachable at its full
        // width, including the gap above it. Contract the input region only
        // after the card is gone. Explicit dismissals still release it now.
        const expanded=(this.opened || this.autoClosing) && this.surface.visible;
        const width=expanded ? this.surface.width : o.primaryPill.width;
        const x=expanded ? this.surface.x : Math.round(o.primaryPill.get_transformed_position()[0]);
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const height=o.panelSize.top*scale+o.primaryPill.height;
        if (this.target.x!==x || this.target.y!==m.y) this.target.set_position(x,m.y);
        if (this.target.width!==width || this.target.height!==height) this.target.set_size(width,height);
        this.target.show();
    }

    overTarget() {
        const a=this.target;
        const edge=this.owner.edgeX;
        if (edge!=null && a.visible && edge>=a.x && edge<a.x+a.width) return true;
        const [x,y]=global.get_pointer();
        return a.visible && x>=a.x && x<a.x+a.width && y>=a.y && y<a.y+a.height;
    }

    reachingDown() {
        const [x,y]=global.get_pointer();
        const a=this.target;
        if (!a.visible || x<a.x || x>=a.x+a.width || y<a.y+a.height) return false;
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const [,height]=this.content.get_preferred_height(this.bodyWidth(scale));
        return y<a.y+this.owner.panelSize.top*scale+height;
    }

    overBody() {
        const a=this.surface;
        const [x,y]=global.get_pointer();
        return a.visible && x>=a.x && x<a.x+a.width && y>=a.y && y<a.y+a.height;
    }

    watchReturn(active) {
        if (this.returnSignal) {
            this.tracker.disconnect(this.returnSignal);
            this.returnSignal=0;
        }
        if (!active) return;
        // A folding card's clip shrinks its hit area too. Observe returns
        // during the fold without placing an invisible button over the app.
        this.tracker=global.backend.get_cursor_tracker();
        this.returnSignal=this.tracker.connect('position-invalidated',()=>{
            if (!this.autoClosing || !(this.overBody() || this.overTarget())) return;
            this.open();
            // The pointer can move out again before the first enter event.
            if (!this.hovered()) this.maybeClose();
        });
    }

    hovered() {
        return this.target.hover || this.surface.hover || this.owner.island.hover;
    }

    activities() {
        const list = this.player.actor.visible ? ['media'] : [];
        list.push('focus');
        list.push('monitor','inbox');
        return list;
    }

    setLyricsEnabled(enabled) {
        if (enabled===this.lyricsEnabled) return;
        this.lyricsEnabled=enabled;
        if (!enabled) {
            // The reader pins on entry, before the animated page swap.
            // Cancel that pending swap without undoing a user's own pin.
            if (this.nextPage==='lyrics') this.finishPage(false);
            if (this.lyrics.temporaryPin) {
                this.lyrics.temporaryPin=false;
                if (this.pinned) this.togglePin();
            }
            this.lyrics.stop();
            this.lyrics.source.suspend();
        }
        this.refresh();
    }

    currentPage() {
        if (this.monitor.root.visible) return 'monitor';
        if (this.lyrics.root.visible) return 'lyrics';
        return this.history.root.visible ? 'inbox' : this.media.visible ? 'media' : 'focus';
    }

    showPage(page) {
        if (page==='inbox') this.history.show();
        else {
            if (page==='monitor' && this.mode!=='monitor')
                this.monitor.returnPage=this.mode==='focus'?'focus':'media';
            this.history.reset();
            this.mode=page==='lyrics' && !this.player.selected ? 'media' : page;
            this.refresh();
        }
    }

    select(page,step=1) {
        if (page==='lyrics' && !this.lyricsEnabled) return;
        if (!this.opened) this.open();
        if (!this.opened || this.nextPage===page) return;
        const previous=this.currentPage();
        if (this.vessel.amount<1 && this.vessel.compact.opacity===0 && St.Settings.get().enable_animations) {
            // Already painted. Let the fold finish before changing its
            // layout. A reverse wheel step can cancel the pending turn.
            this.nextPage=previous===page ? null : page;
            this.pendingStep=step;
            return;
        }
        if (this.vessel.amount<1 || !St.Settings.get().enable_animations) {
            this.finishPage(false);
            this.showPage(page);
            return;
        }
        if (previous===page && !this.nextPage) return;

        // On reversal the visible face may be on either side of the swap.
        // Keep its live pose, including a partially completed entrance.
        this.pageMotion.stop();
        this.nextPage=previous===page ? null : page;
        this.pageStep=step*St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this.incomingParts=this.partsFor(previous,page);
        this.pageParts??=this.incomingParts;
        this.pageAlpha=this.pageParts[0].opacity;
        this.pageX=this.pageParts[0].translation_x;
        this.pageOut=this.nextPage ? Math.round(100*Math.sqrt(this.pageAlpha/255)) : 0;
        this.pageMotion.duration=this.pageOut+170;
        this.pageMotion.start();
    }

    partsFor(previous,page) {
        // Keep shared controls still when switching between related pages.
        if (page==='inbox' || previous==='inbox' || page==='monitor' || previous==='monitor')
            return [this.content];
        const lyrics=page==='lyrics' || previous==='lyrics';
        if (lyrics && (page==='media' || previous==='media'))
            return [this.lyrics.root,this.utilities,this.lyrics.footer];
        return [this.header,this.media,this.seek,this.ticks,this.lyrics.root,
            ...(lyrics ? [this.lyrics.footer,this.utilities] : [])];
    }

    posePage(alpha,x) {
        for (const actor of this.pageParts) {
            actor.opacity=Math.round(alpha);
            actor.translation_x=x;
        }
    }

    animatePage(t) {
        if (!this.pageParts) return;
        const elapsed=t*this.pageMotion.duration;
        if (elapsed<this.pageOut) {
            const u=(elapsed/this.pageOut)**2;
            this.posePage(this.pageAlpha*(1-u)+pageLow*u,this.pageX*(1-u)-12*this.pageStep*u);
            return;
        }
        if (this.nextPage) {
            const page=this.nextPage;
            this.nextPage=null;
            this.posePage(255,0);
            this.pageParts=this.incomingParts;
            this.pageAlpha=pageLow;
            this.pageX=17*this.pageStep;
            this.showPage(page);
        }
        if (!this.pageParts) return;
        const remaining=(1-(elapsed-this.pageOut)/(this.pageMotion.duration-this.pageOut))**3;
        this.posePage(255-(255-this.pageAlpha)*remaining,this.pageX*remaining);
    }

    finishPage(commit=true) {
        if (this.pageParts) {
            this.pageMotion.stop();
            this.posePage(255,0);
        }
        const page=this.nextPage;
        this.incomingParts=this.pageParts=this.nextPage=null;
        if (commit && page) this.showPage(page);
    }

    calendar() {
        this.close(false,true);
        Main.panel.statusArea.dateMenu.menu.open();
    }

    togglePin() {
        this.pinned = !this.pinned;
        this.pin.checked = this.pinned;
        this.pin.accessible_name = this.pinned ? 'Unpin controls' : 'Pin controls';
        if (!this.pinned) this.maybeClose();
    }

    adjust(direction) {
        const steps = [1,5,10,15,20,25,30,45,60,90,120];
        const minutes = this.clock.get_int('timer-minutes');
        const next = direction>0 ? steps.find(x=>x>minutes) : steps.reverse().find(x=>x<minutes);
        if (next) this.clock.set_int('timer-minutes',next);
        this.updateTimer();
    }

    toggleTimer() {
        const now = GLib.get_monotonic_time();
        if (this.deadline) {
            this.remaining = Math.max(1,Math.ceil((this.deadline-now)/1e6));
            this.deadline = 0;
        } else {
            this.deadline = now + (this.remaining || this.clock.get_int('timer-minutes')*60)*1e6;
        }
        this.updateTimer();
        if (this.opened) this.select('focus');
    }

    stopTimer() {
        this.deadline = this.remaining = 0;
        this.updateTimer();
        if (this.opened) this.select('media',-1);
    }

    updateTimer() {
        this.cancel('clock');
        const minutes = this.clock.get_int('timer-minutes');
        if (this.deadline) {
            this.remaining = Math.ceil((this.deadline-GLib.get_monotonic_time())/1e6);
            if (this.remaining<=0) {
                this.deadline = this.remaining = 0;
                Main.notify('Focus timer','Time for a break.');
            } else this.after('clock',1000,()=>this.updateTimer());
        }
        this.timerText.text = this.remaining ? fmt(this.remaining) : minutes+' min';
        const face = this.header.visible && this.remaining>0;
        this.time.showTime(face ? fmt(this.remaining).padStart(5,'0') :
            (this.owner.timeText ?? '').split(' ')[0],this.counting===face && this.header.visible);
        const changed=this.counting!==face;
        this.counting=face;
        this.date.text = face ? (this.deadline?'Focus timer':'Timer paused') :
            GLib.DateTime.new_now_local().format('%a %d %b').toUpperCase();
        this.record.sync(this.media.visible ? {media:true,playing:this.player.playing} :
            {night:this.owner.night,remaining:this.remaining,total:minutes*60,paused:!this.deadline});
        this.ticks.visible = face;
        if (face) this.ticks.queue_repaint();
        this.timerText.visible = !face;
        if (face) this.timer.add_style_class_name('focus-control');
        else this.timer.remove_style_class_name('focus-control');
        this.timer.accessible_name = this.deadline ? 'Pause timer' : this.remaining ? 'Resume timer' : 'Start focus timer';
        this.timer.checked = !!this.deadline;
        this.timer.child.get_first_child().setSymbol(this.deadline?'pause':this.remaining?'play':'timer');
        this.plus.visible = this.minus.visible = !this.remaining;
        this.plus.reactive = minutes < 120;
        this.minus.reactive = minutes > 1;
        this.plus.opacity = this.plus.reactive ? 255 : 90;
        this.minus.opacity = this.minus.reactive ? 255 : 90;
        this.reset.visible = !!this.remaining;
        this.owner.compact();
        if (changed && this.opened && this.surface.mapped) {
            this.fit();
            if (this.vessel.amount===1 && St.Settings.get().enable_animations) {
                for (const part of [this.timer,this.minus,this.plus,this.reset]) {
                    if (!part.visible) continue;
                    part.set_pivot_point(.5,.5);
                    part.set_scale(.84,.84);
                    part.opacity=0;
                    part.ease({opacity:part.reactive ? 255 : 90,scale_x:1,scale_y:1,
                        duration:245,mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
                }
            }
        }
    }

    trackChanged() {
        const title = this.player.title.text;
        const changed = title && title !== this.lastTitle;
        this.lastTitle = title;
        if (changed) this.cancel('seek');
        this.refresh();
        if (changed && this.player.playing && !this.opened &&
            !this.owner.overlap && !this.feedback.quiet) {
            this.open();
            if (this.opened && !this.surface.hover) this.after('peek',2900,()=>this.maybeClose());
        }
        if (changed && this.opened && this.media.visible && this.vessel.amount===1 && !this.pageParts) {
            this.title.translation_y = 7;
            this.title.opacity = 60;
            this.title.ease({opacity:255,translation_y:0,duration:245,mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
        }
    }

    renderLoop() {
        const {start, end} = this.loop;
        const btn = this.loopButton;
        btn.checked = start !== null;
        btn.child.text = start === null ? 'Loop' : end === null ? 'Set B' : 'A–B ×';
        btn.accessible_name = start === null ? 'Mark start of loop' : end === null
            ? 'Mark end of loop from ' + fmt(start) : 'Clear loop from ' + fmt(start) + ' to ' + fmt(end);
        const length = this.player.length;
        this.ribbon.setRange(start === null ? null : start / length, end === null ? null : end / length);
    }

    commitSeek() {
        this.cancel('seek');
        if (this.player.canSeek) this.player.seekTo(this.slider.value*this.player.length);
    }

    updateProgress() {
        this.cancel('progress');
        if (!this.opened || !this.media.visible) return;
        if (this.lyrics?.root.visible && this.player.playing && this.player.selected?.rate > 0)
            this.player.resync(this.player.selected, true);
        if (!this.seek.visible && !this.lyrics?.root.visible) return;
        if (this.seek.visible && !this.dragging && !this.timers.has('seek')) {
            const t = this.player.position;
            this.elapsed.text = fmt(t);
            this.loopButton.reactive = this.loopButton.can_focus =
                this.loop.start !== null || t <= this.player.length - 1;
            this.loopButton.opacity = this.loopButton.reactive ? 255 : 95;
            this.duration.text = fmt(this.player.length);
            this.updating = true;
            this.slider.value = Math.clamp(t/this.player.length,0,1);
            this.updating = false;
        }
        if (this.player.playing) this.after('progress',500,()=>this.updateProgress());
    }

    refresh() {
        const p = this.player;
        this.title.text = p.title.text || p.sourceName || 'Media';
        this.artist.text = [p.artist, p.count>1 ? p.sourceName : ''].filter(Boolean).join('  ·  ') || p.sourceName;
        const controls = !this.history.root.visible;
        this.history.sync();
        if (this.mode==='lyrics' && (!p.selected || !this.lyricsEnabled)) this.mode='media';
        const monitoring=controls && this.mode==='monitor';
        const showMusic = !!p.actor.visible && this.mode !== 'focus' && !monitoring;
        this.activity.visible = controls && !monitoring;
        this.switcher.reactive = this.switcher.can_focus = showMusic && p.count>1;
        this.switcher.accessible_name = showMusic ? (p.count>1?'Next media player':'Playback') : 'Clock and timer';
        this.header.visible = controls && !monitoring && !showMusic;
        this.returnMusic.visible = p.actor.visible;
        this.media.visible = controls && showMusic;
        const reading=this.media.visible && this.mode==='lyrics' && this.opened;
        this.utilities.visible=!reading && !monitoring;
        this.lyricsButton.visible=this.media.visible && this.lyricsEnabled;
        this.lyrics.sync(reading);
        this.monitorLabel.visible=!this.media.visible;
        this.monitor.sync(monitoring);
        this.seek.visible = this.media.visible && p.length>0;
        this.tools.visible = controls;
        this.loop.update();
        this.loopButton.visible = this.loop.available;
        if (this.loop.start !== null) this.renderLoop();
        this.slider.reactive = this.slider.can_focus = p.canSeek;
        this.ribbon.opacity = p.canSeek ? 255 : 155;
        this.ribbon.setPlaying(this.opened && this.media.visible && p.playing);
        this.inboxLabel.text = this.feedback.count ? 'Inbox  '+this.feedback.count : 'Inbox';
        this.quiet.checked = this.feedback.quiet;
        this.quiet.accessible_name = this.feedback.quiet ? 'Allow notification banners' : 'Turn on Do Not Disturb';
        this.quiet.reactive = this.feedback.settings.is_writable('show-banners');
        this.quiet.child.setSymbol(this.feedback.quiet?'quiet':'bell',this.feedback.quiet);
        this.updateTimer();
        this.updateProgress();
        if (this.opened) this.place();
    }

    bodyWidth(scale) {
        return Math.min(Math.round(476*scale),Main.layoutManager.primaryMonitor.width-24*scale);
    }

    place() {
        const m = Main.layoutManager.primaryMonitor;
        if (!m) return;
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const width = this.bodyWidth(scale);
        this.surface.set_width(width);
        this.surface.set_position(m.x+Math.floor((m.width-width)/2),m.y+this.owner.panelSize.top*scale);
        this.fit();
    }

    clipTable() {
        const table=this.monitor.root;
        if (!table.visible) return;
        const inset=Math.min(0,this.tools.translation_y);
        if (inset<0) table.set_clip(0,0,table.width,Math.max(0,table.height+inset));
        else table.remove_clip();
        this.monitor.revealTo(table.height+inset);
    }

    fit() {
        if (!this.opened || !this.surface.width || (this.history.root.visible && !this.history.message)) return;
        const [,natural]=this.content.get_preferred_height(this.surface.width);
        const target=Math.ceil(natural);
        if (!target || this.bodyHeight===target) return;
        const old=this.surface.height;
        const shift=this.footerVisible && this.tools.visible;
        this.bodyHeight=target;
        this.footerVisible=this.tools.visible;
        this.tools.remove_transition('translation-y');
        if (!this.surface.mapped || this.vessel.amount<1 || !St.Settings.get().enable_animations) {
            this.surface.remove_transition('height');
            this.surface.set_height(target);
            if (this.vessel.amount===1) this.tools.translation_y=0;
            return;
        }
        // Keep the controls attached to the lower edge as a timeline appears
        // or as we navigate between notifications of different lengths.
        const curve={duration:285,mode:target>old ?
            Clutter.AnimationMode.EASE_OUT_CUBIC : Clutter.AnimationMode.EASE_IN_OUT_CUBIC};
        this.tools.translation_y=shift ? old-target : 0;
        if (shift) this.tools.ease({translation_y:0,...curve});
        this.surface.ease({height:target,...curve});
    }

    open() {
        if (this.opened || this.feedback.coversIsland || this.owner.menus.size ||
            this.owner.launcher?.isOpen || Main.overview.visibleTarget ||
            Main.sessionMode.isLocked || !Main.layoutManager.primaryMonitor ||
            Main.layoutManager.primaryMonitor.inFullscreen) return;
        // Even if the pointer reverses an unfinished close, the monitor
        // needs an explicit selection before we start reading sensors again.
        if (!this.surface.visible || this.mode==='monitor') this.mode=this.remaining?'focus':'media';
        this.opened = true;
        this.autoClosing=false;
        this.watchReturn(false);
        this.dismissed=false;
        this.cancel('hover');
        this.cancel('close');
        this.owner.slide();
        this.refresh();
        this.surface.show();
        if (this.feedback.busy) this.feedback.update();
        this.owner.syncPanelMotion();
        this.vessel.set(true,this.owner.primaryPill.width,false,()=>{
            if (!this.nextPage) return;
            const page=this.nextPage;
            this.nextPage=null;
            this.select(page,this.pendingStep);
        });
    }

    maybeClose() {
        if (!this.opened || this.pinned || this.dragging || this.timers.has('peek')) return;
        this.after('close',165,()=>{
            if (!this.pinned && !this.dragging && !this.hovered() && !this.overTarget() && !this.overBody())
                this.close(false,false,true);
        });
    }

    close(immediate=false,handoff=false,auto=false) {
        // Mutter can emit its last fullscreen change after stage teardown.
        if (this.disposed) return;
        this.cancel('peek');
        this.cancel('hover');
        this.cancel('close');
        if (!this.opened && (!this.surface.visible || (!immediate && !handoff))) return;
        this.autoClosing=auto;
        this.watchReturn(auto);
        this.dismissed=!auto && this.overTarget();
        if (this.pageParts) this.vessel.holdPage(this.pageParts);
        this.finishPage(false);
        this.tools.remove_transition('translation-y');
        this.opened = this.pinned = this.dragging = this.pin.checked = false;
        this.owner.syncPanelMotion();
        this.pin.accessible_name = 'Pin controls';
        this.cancel('progress');
        this.monitor.stop();
        this.lyrics.stop();
        this.ribbon.setPlaying(false);
        const finish = ()=>{
            if (this.opened) return;
            this.autoClosing=false;
            this.watchReturn(false);
            this.surface.hide();
            this.lyrics.sync(false);
            this.history.reset();
            this.owner.updateCenter();
            this.owner.syncReveal();
            this.owner.slide();
        };
        this.vessel.set(false,this.owner.primaryPill.width,immediate,finish,handoff);
    }

    stopTimers() {
        this.disposed=true;
        this.watchReturn(false);
        this.monitor?.stop();
        this.player.onUpdate = null;
        for (const id of this.timers.values()) GLib.Source.remove(id);
        this.timers.clear();
    }

    destroy() {
        this.stopTimers();
        this.pageMotion.stop();
        this.lyrics.destroy();
        this.history.reset();
        this.ribbon.setPlaying(false);
        this.vessel.motion.stop();
        Main.layoutManager.removeChrome(this.target);
        this.target.destroy();
        Main.layoutManager.removeChrome(this.surface);
        this.surface.destroy();
    }
}
