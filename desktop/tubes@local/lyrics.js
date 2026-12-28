import St from 'gi://St';
import Clutter from 'gi://Clutter';
import Pango from 'gi://Pango';
import {PlaybackSync,TimingCheck} from './playbackSync.js';
import {led} from './display.js';
import {LyricSource,recording} from './lyricSource.js';

const center=Clutter.ActorAlign.CENTER;
const verseHeight=184;
const scale=()=>St.ThemeContext.get_for_stage(global.stage).scale_factor;
const label=(style_class,text='')=>new St.Label({style_class,text,y_align:center});
const add=(p,...items)=>items.forEach(item=>p.add_child(item));
function button(name,child,action,style_class='tube-action') {
    const b=new St.Button({accessible_name:name,style_class,child,can_focus:true,
        track_hover:true,y_align:center});
    b.connect('clicked',action);
    return b;
}

const messages={
    loading:['Finding lyrics…'],
    instrumental:['Instrumental'],
    offline:['Couldn’t load lyrics','Check your connection.'],
    metadata:['Missing song details','The player needs to share a title and artist.'],
    missing:['No lyrics found for this song'],
    invalid:['Couldn’t read the lyrics','Check the lyrics file.'],
    'local-only':['No lyrics found for this song'],
    limited:['Lyrics temporarily unavailable','Try again later.'],
    failed:['Couldn’t load lyrics'],
};

// Return -1 during the instrumental lead-in. A seek into the middle of a
// long track is no more expensive than an ordinary line advance.
function cueAt(lines,ms) {
    let a=0,b=lines.length;
    while (a<b) {
        const mid=(a+b)>>>1;
        if (lines[mid].time<=ms) a=mid+1;
        else b=mid;
    }
    return a-1;
}

export class Lyrics {
    constructor(drawer) {
        this.drawer=drawer;
        this.player=drawer.player;
        this.source=new LyricSource(drawer.owner,data=>this.receive(data));
        this.live=new PlaybackSync((index,start)=>this.onVocal(index,start));
        this.settings=drawer.owner.config;
        this.liveTimes=new Map();
        this.lines=[];
        this.index=-1;
        this.height=verseHeight;
        this.root=new St.Widget({layout_manager:new Clutter.BinLayout(),reactive:true,
            clip_to_allocation:true,can_focus:true,visible:false,x_expand:true,
            style:'height: '+this.height+'px;',
            style_class:'tube-lyrics',accessible_name:'Song lyrics'});
        this.root.connect('destroy',()=>this.stop());
        this.rows=Array.from({length:5},()=>this.makeRow());
        this.status=new St.BoxLayout({orientation:Clutter.Orientation.VERTICAL,
            x_align:center,y_align:center,style_class:'tube-lyric-status'});
        this.heading=label('tube-lyric-heading');
        this.detail=label('tube-lyric-detail');
        this.heading.x_align=this.detail.x_align=center;
        this.retry=button('Retry lyrics',label('tube-label','Try again'),()=>{
            if (this.source.track) this.source.load(this.source.track,true);
        },'tube-inbox');
        this.retry.x_align=center;
        add(this.status,this.heading,this.detail,this.retry);
        this.root.add_child(this.status);

        this.footer=new St.BoxLayout({style_class:'tube-lyric-footer',x_expand:true,visible:false});
        this.back=button('Back to player',led('back',19),()=>this.leave());
        this.resume=button('Back to live lyrics',label('tube-label','Back to live'),()=>this.follow(),'tube-inbox');
        // The drawer supplies the pin at the far right. Keep the return
        // action centered between it and the back button while browsing.
        add(this.footer,this.back,new St.Widget({x_expand:true}),this.resume,new St.Widget({x_expand:true}));

        // Mutter can send smooth and emulated discrete events for a single
        // wheel step. Use the same discrete controller as Shell's volume slider.
        const wheel=new Clutter.ScrollController({
            flags:Clutter.ScrollControllerFlags.DISCRETE | Clutter.ScrollControllerFlags.SCROLL_VERTICAL,
        });
        wheel.connect('scroll',(_c,_sprite,_source,_dx,dy)=>this.browse(dy));
        this.root.add_action(wheel);
    }

    makeRow() {
        const copy=label('tube-lyric-line');
        copy.clutter_text.line_wrap=true;
        copy.clutter_text.line_wrap_mode=Pango.WrapMode.WORD_CHAR;
        copy.clutter_text.single_line_mode=false;
        copy.clutter_text.ellipsize=Pango.EllipsizeMode.END;
        const mark=led('cue',15,true);
        const row=new St.BoxLayout({style_class:'tube-lyric-row'});
        add(row,mark,copy);
        const b=button('Lyric',row,()=>this.seek(b.line),'tube-lyric-hit');
        b.copy=copy;
        b.mark=mark;
        b.x_align=Clutter.ActorAlign.START;
        this.root.add_child(b);
        return b;
    }

    enter() {
        if (!this.drawer.opened) this.drawer.open();
        if (!this.drawer.opened || !this.player.selected) return;
        this.temporaryPin=!this.drawer.pinned;
        if (this.temporaryPin) this.drawer.togglePin();
        this.drawer.select('lyrics');
    }

    leave() {
        this.drawer.select('media',-1);
    }

    sync(visible) {
        if (!visible) {
            if (this.root.visible) {
                this.stop();
                const focus=global.stage.get_key_focus();
                if (focus && (this.root.contains(focus)||this.footer.contains(focus)))
                    global.stage.set_key_focus(null);
                this.root.hide();
                this.footer.hide();
                if (this.temporaryPin && this.drawer.pinned) this.drawer.togglePin();
                this.temporaryPin=false;
            }
            return;
        }
        if (!this.root.visible) {
            this.root.show();
            this.footer.show();
            this.root.grab_key_focus();
            // Re-anchor once on entry, including after a long buffered session.
            if (this.player.selected) this.player.resync(this.player.selected);
        }
        const track=recording(this.player.selected);
        if (!track) { this.stop(); return; }
        this.source.load(track);
        this.syncPlayback();
        this.tick();
    }

    syncPlayback() {
        this.drawer.cancel('checkStart');
        if (this.check) {
            const running=this.player.playing && this.player.selected?.rate===1;
            if (this.check.started && (!running || this.live.moved(this.player))) {
                this.drawer.cancel('checkEnd');
                this.live.stop();
                this.check.started=false;
                this.check.observed.clear();
            }
            if (this.check.started) return;
            this.useLive=false;
            if (!running) return;
            const position=this.player.position*1000;
            // No cooldown while live matches are the only source of timing.
            const delay=this.synced ? this.check.delay(position) : 0;
            if (delay===null || (this.player.length && position+delay>=this.player.length*1000)) return;
            if (delay>0) {
                this.drawer.after('checkStart',delay,()=>this.syncPlayback());
                return;
            }
            this.useLive=true;
            this.check.started=true;
            if (this.synced)
                this.drawer.after('checkEnd',this.check.windowMs(position),()=>this.finishCheck(false));
        }
        if (this.useLive) this.live.sync(this.player,this.lines,this.settings);
        else this.live.stop();
    }

    finishCheck(success) {
        this.drawer.cancel('checkEnd');
        this.live.stop();
        this.check.started=false;
        this.check.finish(this.player.position*1000,success);
        this.syncPlayback();
    }

    stopPlayback() {
        this.drawer.cancel('checkStart');
        this.drawer.cancel('checkEnd');
        this.live.stop();
        this.check=null;
        this.held=null;
        this.useLive=false;
    }

    receive(data) {
        if (!this.drawer.opened || !this.root.visible) return;
        this.stopPlayback();
        this.shift=0;
        this.useLive=!!data.live;
        if (data.live && (data.synced || data.relative)) {
            this.check=new TimingCheck(data.lines,data.relative,data.extraMs);
            if (data.relative && this.check.introEnd===null) this.check=null;
            // A local file probe returned no match. Start checking the
            // timeline already on screen without replaying its entrance.
            if (this.lines===data.lines && this.synced && data.synced) {
                this.syncPlayback();
                this.tick();
                return;
            }
        }
        this.drawer.cancel('cue');
        const browsing=(data.aligned || data.live) && (this.browsing || (this.synced && !this.following));
        const cursor=browsing ? Math.min(this.cursor,data.lines.length-1) : null;
        this.browsing=!!browsing;
        this.liveIndex=null;
        this.liveTimes.clear();
        this.lines=data.lines;
        this.synced=data.synced && this.lines.length>0;
        this.syncPlayback();
        this.following=this.synced && !browsing;
        this.index=-1;
        this.cursor=cursor;
        this.painted=null;
        if (this.retry.has_key_focus()) this.root.grab_key_focus();
        this.status.remove_all_transitions();
        this.status.opacity=255;
        this.status.visible=!this.lines.length;
        for (const b of this.rows) {
            b.line=null;
            b.hide();
        }
        if (this.status.visible) {
            const [heading,detail='']=messages[data.status] ?? messages.failed;
            this.heading.text=heading;
            this.detail.text=detail;
            this.detail.visible=!!detail;
            this.retry.visible=['offline','missing','invalid','failed'].includes(data.status);
            // Local and cached lookups usually resolve before the expanding
            // shell has room for a progress message.
            if (data.status==='loading' && St.Settings.get().enable_animations) {
                this.status.opacity=0;
                this.status.ease({opacity:255,delay:260,duration:160,
                    mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
            }
        }
        this.updateResume();
        // Keep the previous height during a lookup so a quick track skip
        // doesn't collapse the island and immediately stretch it again.
        if (this.status.visible && data.status!=='loading')
            this.setHeight(Math.max(68,this.status.get_preferred_height(-1)[1]/scale()+16));
        if (this.synced) this.tick();
        else if (this.lines.length) this.display(Math.min(2,Math.floor(this.lines.length/2)));
    }

    setHeight(height) {
        const target=Math.ceil(height);
        if (target===this.height) return;
        this.height=target;
        this.root.style='height: '+target+'px;';
        this.drawer.fit();
    }

    onVocal(index,start) {
        if (!this.root.visible || !this.drawer.opened || !this.player.playing) return;
        if (this.check) {
            const shift=this.check.observe(index,start);
            if (shift!==undefined) {
                const previous=this.synced ? this.index : -1;
                this.shift=shift;
                this.synced=true;
                this.following=!this.browsing;
                this.painted=null;
                this.finishCheck(true);
                this.updateResume();
                this.tick(previous);
            }
        }
        if (this.synced) return;
        // Identify a phrase even before its onset is known. Only offer seeking
        // to lines with a measured start during this session.
        if (start!==undefined && this.liveTimes.get(index)!==start) {
            this.liveTimes.set(index,start);
            this.painted=null;
        }
        this.liveIndex=this.index=index;
        if (!this.browsing) this.following=true;
        this.updateResume();
        this.display(this.following ? index : this.cursor);
    }

    updateResume() {
        const show=(this.synced || this.liveIndex!=null) && !this.following;
        if (!show && this.resume.has_key_focus()) this.root.grab_key_focus();
        this.resume.visible=show;
    }

    follow() {
        if (!this.synced && this.liveIndex==null) return;
        this.browsing=false;
        this.following=true;
        this.updateResume();
        if (this.synced) this.tick();
        else this.display(this.liveIndex);
    }

    tick(previous=-1) {
        this.drawer.cancel('cue');
        if (!this.synced || !this.source.track || !this.drawer.opened) return;
        const ms=this.player.position*1000;
        const timeline=this.check?.timeline ?? this.lines;
        const active=cueAt(timeline,ms);
        // A small correction can put an already visible line just ahead
        // of the clock. Avoid flashing the previous line. A seek wins.
        if (previous===active+1 && timeline[previous]?.time-ms<=300)
            this.held={index:previous,revision:this.player.selected?.revision};
        if (this.held && (active!==this.held.index-1 ||
            this.held.revision!==this.player.selected?.revision)) this.held=null;
        this.index=this.held?.index ?? active;
        this.display(this.following ? this.index : this.cursor);
        const rate=this.player.selected?.rate;
        const next=timeline[active+1];
        if (this.player.playing && rate>0 && next) {
            // One wake-up at the next cue, never a frame loop. Player signals
            // replace the deadline after pauses, rate changes and seeks.
            const wait=Math.ceil((next.time-ms)/rate);
            if (!this.player.length || next.time<=this.player.length*1000)
                this.drawer.after('cue',Math.clamp(wait,1,2147483647),()=>this.tick());
        }
    }

    browse(delta) {
        if (!this.lines.length || !delta) return;
        const next=Math.clamp(this.cursor+delta,0,this.lines.length-1);
        if (next===this.cursor) return;
        this.browsing=true;
        this.following=false;
        this.updateResume();
        this.display(next);
    }

    seekTime(index) {
        const timeline=this.check?.timeline ?? this.lines;
        const ms=this.synced ? timeline[index]?.time : this.liveTimes.get(index);
        if (!Number.isSafeInteger(ms) || ms<0 || (this.player.length && ms>=this.player.length*1000))
            return null;
        return ms/1000;
    }

    seek(index) {
        const seconds=this.seekTime(index);
        if (seconds!==null && this.player.canSeek && this.player.seekTo(seconds))
            this.follow();
    }

    // Five reusable actors instead of a scroll view of hundreds of labels.
    // Retain each line's on-screen position through a seek or quick reversal.
    display(cursor) {
        const previous=this.cursor;
        const movement=previous===null ? 0 : cursor-previous;
        const canSeek=this.player.canSeek;
        if (!movement && previous!==null && this.painted===this.index &&
            this.seekable===canSeek && this.wasFollowing===this.following) return;
        this.cursor=cursor;
        this.painted=this.index;
        this.seekable=canSeek;
        this.wasFollowing=this.following;
        const s=scale();
        const width=Math.max(130,this.drawer.surface.width/s-86);
        const anim=this.root.mapped && St.Settings.get().enable_animations;
        // Light the active text and dot while the row is moving. Leave
        // most of a rapid cue available for reading at rest.
        const cues=this.check?.timeline ?? this.lines;
        const gap=this.synced ? Math.min(
            cues[cursor]?.time-cues[cursor-1]?.time || Infinity,
            cues[cursor+1]?.time-cues[cursor]?.time || Infinity) : 480;
        const travel=Math.clamp(Math.round(gap*.23/(this.player.selected?.rate || 1)),62,190);
        const pool=this.rows.slice();
        const heights=[];
        const ordered=Array.from({length:5},(_,i)=>this.rows.find(b=>b.line===cursor+i-2));
        for (const b of ordered) if (b) pool.splice(pool.indexOf(b),1);
        this.rows=ordered.map((existing,i)=>{
            const b=existing ?? pool.pop();
            const n=cursor+i-2;
            const line=this.lines[n];
            const before=this.synced && n===-1 && this.index<0;
            b.line=n;
            b.visible=!!line || before;
            if (!b.visible) { heights.push(0); return b; }
            const active=(this.synced || this.liveIndex!=null) && n===this.index;
            b.mark.ease({opacity:active ? 255 : 0,duration:anim && existing ? 42 : 0,
                mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
            b.copy.text=line?.text || '•  •  •';
            b.copy.set_style('width: '+width+'px;');
            b.can_focus=b.reactive=canSeek && !!line && this.seekTime(n)!==null;
            b.accessible_name=b.copy.text;
            // Measure with the same finite width that BinLayout will allocate.
            // Measuring unconstrained returns a single line even for wrapped text.
            const [,height]=b.get_preferred_height(Math.round((width+31)*s));
            heights.push(Math.max(height,34*s));
            return b;
        });
        const block=heights.reduce((total,h)=>total+h,0);
        // Keep the viewport steady during playback. For very short tracks
        // all lines fit, so size the island to the text instead.
        this.setHeight(this.lines.length<=3 ? Math.clamp(block/s+12,96,verseHeight) : verseHeight);
        const half=this.height*s/2;
        let y=-block/2;
        if (block>half*2) {
            // A wrapped neighbor can be just too tall on one side. Shift
            // the cue only as far as needed to keep both neighbors intact.
            const above=heights[1]+heights[2]/2;
            const below=heights[3]+heights[2]/2;
            const shift=above+below<=half*2 ? Math.clamp(0,above-half,half-below) : 0;
            y=shift-above-heights[0];
        }
        this.rows.forEach((b,i)=>{
            if (!b.visible) return;
            const active=(this.synced || this.liveIndex!=null) && b.line===this.index;
            const opacity=active ? 255 : !this.following ? 204 : Math.abs(i-2)===1 ? 161 : 103;
            const target=Math.round(y+heights[i]/2);
            y+=heights[i];
            if (i!==2 && Math.abs(target)+heights[i]/2>half+1) {
                b.hide();
                b.line=null;
                return;
            }
            if (!ordered[i]) {
                b.remove_all_transitions();
                b.translation_y=target+(movement ? Math.sign(movement)*30 : 8)*s;
                b.opacity=0;
            }
            b.ease({translation_y:target,
                duration:anim ? (this.following ? travel : 190) : 0,
                mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
            b.ease({opacity,duration:anim ? (active ? 42 : 100) : 0,
                mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
        });
    }

    key(event) {
        const k=event.get_key_symbol();
        if (k===Clutter.KEY_Up || k===Clutter.KEY_Down) this.browse(k===Clutter.KEY_Up?-1:1);
        else if (k===Clutter.KEY_Page_Up || k===Clutter.KEY_Page_Down) this.browse(k===Clutter.KEY_Page_Up?-4:4);
        else if (k===Clutter.KEY_Home) this.follow();
        else if (k===Clutter.KEY_BackSpace) this.leave();
        else if (k===Clutter.KEY_Return && global.stage.get_key_focus()===this.root) this.seek(this.cursor);
        else if (k===Clutter.KEY_space && global.stage.get_key_focus()===this.root) this.player.toggle.perform();
        else if (k===Clutter.KEY_Tab || k===Clutter.KEY_ISO_Left_Tab) {
            const items=[this.back,this.player.prev,this.player.toggle,this.player.next,
                this.retry,this.resume,this.drawer.pin]
                .filter(b=>b.mapped && b.can_focus);
            const i=items.indexOf(global.stage.get_key_focus());
            const reverse=!!(event.get_state()&Clutter.ModifierType.SHIFT_MASK);
            if (items.length) items[(Math.max(i,reverse?0:-1)+(reverse?-1:1)+items.length)%items.length].grab_key_focus();
        } else return false;
        return true;
    }

    stop() {
        this.stopPlayback();
        this.source.stop();
        this.drawer.cancel('cue');
    }

    destroy() {
        this.stopPlayback();
        this.source.destroy();
    }
}
