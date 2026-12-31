import St from 'gi://St';
import {PhraseClock} from './phraseClock.js';
import Clutter from 'gi://Clutter';
import Pango from 'gi://Pango';
import {alignCue,handoff,PlaybackSync} from './playbackSync.js';
import {led} from './display.js';
import {LyricSource,recording} from './lyricSource.js';

const center=Clutter.ActorAlign.CENTER;
const verseHeight=184;
const cueFadeMs=42;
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
        this.live=new PlaybackSync((...args)=>this.onVocal(...args),()=>this.disconnected());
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
        this.reset=button('Undo lyric timing',label('tube-label','Undo timing'),()=>this.undoTiming(),'tube-inbox');
        this.hint=label('tube-lyric-detail','Shift + click a line as it starts');
        this.hint.hide();
        // The drawer supplies the pin at the far right. Keep the return
        // action centered between it and the back button while browsing.
        add(this.footer,this.back,new St.Widget({x_expand:true}),this.resume,this.reset,
            this.hint,new St.Widget({x_expand:true}));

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
        // Use the line under the pointer at press time, before row recycling
        // or the button's normal click-to-seek handler can move it.
        b.connect('captured-event',(_actor,event)=>{
            if (event.type()!==Clutter.EventType.BUTTON_PRESS || event.get_button()!==1)
                return Clutter.EVENT_PROPAGATE;
            if (event.get_state()&Clutter.ModifierType.SHIFT_MASK) this.align(b.line);
            else if (event.get_state()&Clutter.ModifierType.CONTROL_MASK) this.loopLine(b.line);
            else return Clutter.EVENT_PROPAGATE;
            return Clutter.EVENT_STOP;
        });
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
            if (this.player.selected) this.player.resync(this.player.selected,this.player.playing);
        }
        const track=recording(this.player.selected);
        if (!track) { this.stop(); return; }
        this.source.load(track);
        this.syncPlayback();
        this.tick();
    }

    syncPlayback() {
        this.drawer.cancel('checkStart');
        if (this.manual) return;
        const pausedSeek=this.pausedAt!=null && Math.abs(this.player.position-this.pausedAt)>=.4;
        this.pausedAt=this.player.playing ? null : this.player.position;
        const revision=this.player.selected?.seekRevision ?? 0;
        const sought=this.lastSeek!==undefined && revision!==this.lastSeek;
        this.lastSeek=revision;
        const moved=sought || this.live.moved(this.player);
        if (moved || pausedSeek) {
            this.phrases?.reset();
            this.previewing=false;
            if (this.check) {
                this.check.observed.clear();
                this.check.peaks?.clear();
                // A seek can land in a new verse during a rest period.
                this.check.ended=undefined;
            }
            // An untimed line belongs to the audio heard before the seek.
            // Clear its marker even when the next section is silent or paused.
            if (!this.synced && this.index>=0) {
                this.liveIndex=null;
                this.index=-1;
                this.following=false;
                this.updateResume();
                this.display(this.cursor);
            }
        }
        if (sought || pausedSeek || !this.player.playing || this.player.selected?.rate!==1)
            this.resetRecovery();
        if (this.recovering || this.failures>=2) return;
        if (this.check) {
            const running=this.player.playing && this.player.selected?.rate===1;
            if (this.check.started && (!running || moved)) {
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
            this.check.beginWindow(position);
            if (this.synced) {
                this.drawer.after('checkEnd',this.check.windowMs(position),()=>{
                    if (this.check.confirmedThrough!==undefined) {
                        this.finishCheck(true);
                        return;
                    }
                    const extra=this.check.confirmationMs(this.player.position*1000);
                    if (extra>0) this.drawer.after('checkEnd',extra,()=>this.finishCheck(false));
                    else this.finishCheck(false);
                });
            }
        }
        if (this.useLive) {
            const lines=this.synced && this.check
                ? this.check.probeLines(this.player.position*1000) : this.lines;
            const peaks=!!this.check?.peaks && !this.check.timeline;
            this.live.sync(this.player,lines,this.settings,peaks,!!this.phrases && !this.synced,!!this.check);
        }
        else this.live.stop();
    }

    disconnected() {
        this.drawer.cancel('checkEnd');
        this.progressAt=undefined;
        if (this.check) {
            this.check.started=false;
            this.check.observed.clear();
        }
        // A stream can be replaced while the audio graph reconnects. Give it
        // one retry per outage. A seek, new play or successful recovery
        // starts a fresh attempt, even if the track never changes.
        if (++this.failures>=2 || !this.player.playing) {
            if (!this.synced && this.previewing) {
                this.previewing=false;
                this.index=-1;
                this.following=false;
                this.display(this.cursor);
            }
            this.updateResume();
            return;
        }
        this.recovering=true;
        this.drawer.after('checkRetry',1200,()=>{
            this.recovering=false;
            this.syncPlayback();
        });
    }

    resetRecovery() {
        this.drawer.cancel('checkRetry');
        this.recovering=false;
        this.failures=0;
        this.progressAt=undefined;
    }

    finishCheck(success) {
        this.drawer.cancel('checkEnd');
        this.live.stop();
        this.check.started=false;
        this.check.finish(this.player.position*1000,success);
        this.updateResume();
        this.syncPlayback();
    }

    stopPlayback() {
        this.resetRecovery();
        this.drawer.cancel('checkStart');
        this.drawer.cancel('checkEnd');
        this.live.stop();
        this.check=null;
        this.lastSeek=undefined;
        this.previewing=false;
        this.resting=false;
        this.pausedAt=null;
        this.held=null;
        this.useLive=false;
    }

    receive(data) {
        if (!this.drawer.opened || !this.root.visible) return;
        this.stopPlayback();
        this.shift=0;
        const saved=this.source.manual;
        this.manual=saved && saved.lines===data.lines && saved.session===this.source.track?.session
            ? saved.timeline : null;
        this.useLive=!!data.live;
        const session=this.source.track?.session;
        const sameSession=!!session && session===this.displaySession;
        this.displaySession=session;
        if (data.live && (data.synced || data.relative)) {
            this.check=this.source.timing(data);
            this.shift=this.check?.shift ?? 0;
            // A local file probe returned no match. Start checking the
            // timeline already on screen without replaying its entrance.
            if (sameSession && this.lines===data.lines && this.synced && data.synced && !this.manual) {
                this.syncPlayback();
                this.tick();
                return;
            }
        }
        this.drawer.cancel('cue');
        const browsing=sameSession && (data.aligned || data.live) &&
            (this.browsing || (this.synced && !this.following));
        const cursor=browsing ? Math.min(this.cursor,data.lines.length-1) : null;
        this.browsing=!!browsing;
        this.liveIndex=null;
        this.lines=data.lines;
        this.synced=!!(data.synced || this.check?.timeline || this.manual) && this.lines.length>0;
        // A different edition still needs the audio clock while the
        // reference is unverified. Its rows may include extra spacers.
        this.phrases=data.live && !this.synced ? new PhraseClock(data.lines,
            data.relative ? new Map() : this.source.acousticStarts()) : null;
        this.liveTimes=this.phrases?.times ?? new Map();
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
        else if (this.lines.length) {
            // Keep a wrapped first line in view while the model warms up.
            this.display(this.phrases && this.player.position<2 ? 0 :
                Math.min(2,Math.floor(this.lines.length/2)));
            this.tick();
        }
    }

    setHeight(height) {
        const target=Math.ceil(height);
        if (target===this.height) return;
        this.height=target;
        this.root.style='height: '+target+'px;';
        this.drawer.fit();
    }

    onVocal(index,start,anchor,peaks,voice,edge,provisional,period) {
        if (this.manual || !this.root.visible || !this.drawer.opened || !this.player.playing) return;
        if (period!==undefined) {
            if (this.phrases && !this.synced) this.phrases.period=period;
            return;
        }
        if (provisional!==undefined) {
            if (!this.phrases || this.synced) return;
            this.phrases.suggest(provisional,this.player.position*1000);
            this.tick();
            return;
        }
        // A retry that resumes useful output must not count against an
        // unrelated future dropout. A single packet or edge isn't recovery.
        if (this.failures && (index!==undefined || voice!==undefined || peaks?.length)) {
            const at=this.player.position;
            this.progressAt ??= at;
            if (at-this.progressAt>=.3) this.resetRecovery();
        }
        if (edge!==undefined) {
            const next=this.phrases?.atBreak(edge,this.liveIndex);
            if (next!=null && !this.synced) {
                this.light(next);
                this.tick();
            }
            return;
        }
        if (voice!==undefined) {
            if (!this.phrases || this.synced) return;
            this.phrases.activity(voice);
            this.tick();
            return;
        }
        if (peaks && (!this.check || !this.synced)) return;
        if (this.check) {
            const earlier=anchor ? this.check.observe(...anchor) : undefined;
            const shift=peaks ? this.check.observePeaks(peaks) : earlier ?? this.check.observe(index,start);
            if (shift!==undefined) {
                const previous=this.synced ? this.index : null;
                this.source.rememberTiming(this.check);
                this.shift=shift;
                this.synced=true;
                this.phrases=null;
                this.liveIndex=null;
                this.following=!this.browsing;
                this.painted=null;
                if (!this.check.verifyFurther()) this.finishCheck(true);
                this.updateResume();
                this.tick(previous);
            } else if (this.synced && (!this.check.timeline || this.check.confirmedThrough!==undefined)) {
                const ms=this.player.position*1000;
                if (this.index===-1 && this.check.heardOpening(index,ms)) {
                    this.index=0;
                    this.previewing=true;
                } else if (this.check.heardNext(index,this.index,ms)) {
                    this.index=index;
                    this.previewing=true;
                }
                if (this.previewing || this.check.observed.size) this.tick();
            }
        }
        if (this.synced) return;
        // Identify a phrase even before its onset is known. Only offer seeking
        // to lines with a measured start during this session.
        if (this.phrases) {
            const now=this.player.position*1000;
            if (!this.phrases.plausible(index,now)) return;
            if (anchor && this.phrases.measure(...anchor)) this.painted=null;
            if (this.phrases.measure(index,start)) this.painted=null;
            if (this.phrases.earlyReport(index,now)) {
                this.tick();
                return;
            }
            this.phrases.heardLine(index,now);
        } else if (start!==undefined && this.liveTimes.get(index)!==start) {
            this.liveTimes.set(index,start);
            this.painted=null;
        }
        this.light(index);
        if (this.phrases) this.tick();
    }

    light(index) {
        const position=this.player.position;
        if (this.phrases && !this.phrases.accept(index,position*1000)) return;
        if (this.liveIndex!=null && index<this.liveIndex && position>=this.lastVocalAt &&
            position-this.lastVocalAt<1.2) return;
        this.lastVocalAt=position;
        if (this.previewing) {
            this.previewing=false;
            this.painted=null;
        }
        this.liveIndex=this.index=index;
        if (!this.browsing) this.following=true;
        this.updateResume();
        this.display(this.following ? index : this.cursor);
    }

    updateResume() {
        const show=(this.synced || this.liveIndex!=null || this.previewing) && !this.following;
        if (!show && this.resume.has_key_focus()) this.root.grab_key_focus();
        this.resume.visible=show;
        this.reset.visible=!!this.manual && !show;
        // Only offer a manual adjustment when a real attempt was inconclusive.
        this.hint.visible=!!(this.check && !this.check.timeline && !show && !this.manual &&
            (this.check.ended!==undefined || this.failures>=2));
    }

    follow() {
        if (!this.synced && this.liveIndex==null && !this.previewing) return;
        this.browsing=false;
        this.following=true;
        this.updateResume();
        if (this.synced) this.tick();
        else this.display(this.index);
    }

    tick(previous=null) {
        this.drawer.cancel('cue');
        if (!this.source.track || !this.drawer.opened) return;
        if (!this.synced) {
            const clock=this.phrases;
            if (!clock || !this.player.playing || this.player.selected?.rate!==1) return;
            const ms=this.player.position*1000;
            const {current,next}=clock.known(ms);
            // Show the opening words immediately. A preview never becomes
            // a cursor, timestamp or seek target, including on a long intro.
            const hint=this.live.job && clock.preview(ms);
            if (this.previewing!==!!hint || (hint && this.index!==hint.index)) {
                this.previewing=!!hint;
                this.index=hint?.index ?? -1;
                this.following=!!hint && !this.browsing;
                this.updateResume();
                this.display(this.following ? this.index : this.cursor);
            }
            if (current!==null && (clock.cursor==null || current>clock.cursor))
                this.light(current);
            // Expiry removes the marker, not our place. A fresh vocal
            // after a brief gap can still catch the next bounded cue.
            const cue=clock.forecast(ms,clock.cursor);
            if (cue!==null) this.light(cue);
            // A silent intro may produce no other events. The preview
            // needs its own wake-up even if the model never locks.
            let deadline=hint ? Math.min(next,hint.until) : next;
            if (this.liveIndex!=null) {
                const expiry=clock.expiry();
                if (ms>=expiry) {
                    clock.expired=true;
                    this.liveIndex=null;
                    this.index=-1;
                    this.updateResume();
                    this.display(this.cursor);
                } else {
                    const at=clock.boundary(this.liveIndex);
                    deadline=Math.min(next,expiry,at>ms && at<=clock.voiceDeadline(this.liveIndex,at) ? at : Infinity);
                }
            }
            if (this.liveIndex==null && clock.cursor!=null)
                deadline=Math.min(deadline,clock.wakeAfterBreak(ms));
            if (Number.isFinite(deadline))
                this.drawer.after('cue',Math.max(1,Math.ceil(deadline-ms)),()=>this.tick());
            return;
        }
        // Switch the marker at the actual cue. Starting the fade early left
        // a gap with neither phrase lit, especially visible on short lines.
        const rate=this.player.selected?.rate;
        const playing=this.player.playing && rate>0;
        const ms=this.player.position*1000;
        const timeline=this.timeline;
        const preview=playing ? this.check?.preview(ms) : null;
        const revision=this.player.selected?.seekRevision ?? 0;
        if (previous!==null) {
            const fade=playing && this.root.mapped && St.Settings.get().enable_animations
                ? cueFadeMs*rate : 0;
            this.held=handoff(timeline,previous,ms,fade);
            if (this.held) this.held.revision=revision;
        }
        if (this.held && (ms>=this.held.until || revision!==this.held.revision))
            this.held=null;
        let deadline;
        if (this.held) {
            this.previewing=false;
            const {index,deadlines=[]}=this.held;
            const pending=deadlines.findIndex(t=>t>ms);
            // A pause can report a position just before the last deadline.
            // Only a seek may replay a row we have already advanced past.
            this.index=Math.max(this.index,index+(pending<0 ? deadlines.length : pending));
            deadline=deadlines[this.index-index];
        } else {
            const row=cueAt(timeline,ms-(preview?.shift ?? 0));
            // Two provisional starts can differ slightly. A new estimate
            // must not replay a syllable already highlighted while listening.
            const crossing=this.previewing && playing && this.check?.started && row<this.index;
            this.index=crossing ? this.index : row;
            this.previewing=!!preview || crossing;
        }
        const rest=this.held ? Infinity : this.check?.restAfter(this.index,this.player.length*1000) ?? Infinity;
        const resting=ms>=rest;
        if (resting!==this.resting) {
            this.resting=resting;
            this.painted=null;
        }
        this.display(this.following ? this.index : this.cursor);
        let next=deadline ?? timeline[this.index+1]?.time;
        if (!resting && Number.isFinite(rest)) next=Math.min(next ?? Infinity,rest);
        if (preview) next=Math.min(preview.until,(next ?? Infinity)+preview.shift);
        if (playing && next!==undefined) {
            // One wake-up at the next cue, never a frame loop. Player signals
            // replace the deadline after pauses, rate changes and seeks. Read
            // position again so measuring wrapped rows doesn't add latency.
            const wait=Math.ceil((next-this.player.position*1000)/rate);
            if (!this.player.length || next<=this.player.length*1000)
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
        const timeline=this.timeline;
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

    loopLine(index) {
        if (!this.lines[index]?.text) return;
        if (this.drawer.loop.lyric(this.source.track?.session,this.seekTime(index),
            this.seekTime(index+1),this.seekTime(index+2))) this.follow();
    }

    get timeline() {
        return this.manual ?? this.check?.timeline ?? this.lines;
    }

    align(index) {
        const session=this.source.track?.session;
        if (!session || session!==this.player.selected?.session) return;
        const times=this.synced ? this.timeline.map(l=>l.time) : this.check?.times;
        if (!times) return;
        const timeline=alignCue(this.lines,times,index,this.player.position);
        if (!timeline) return;
        this.stopPlayback();
        // An explicit correction is a reason not to trust the previous
        // automatic estimate on the next play. Manual edits stay local.
        const item=this.source.cache.get(this.source.track.key);
        if (item) delete item.timing;
        this.manual=timeline;
        this.source.manual={session,lines:this.lines,timeline};
        this.synced=true;
        this.painted=null;
        this.follow();
    }

    undoTiming() {
        if (!this.manual) return;
        this.source.manual=this.manual=null;
        this.synced=false;
        this.root.grab_key_focus();
        if (this.source.track && this.source.original)
            this.source.deliver(this.source.track,this.source.original);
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
        const cues=this.timeline;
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
            const active=!this.resting && (this.synced || this.liveIndex!=null || this.previewing) && n===this.index;
            b.mark.opacity=active ? (this.previewing && !this.synced ? 120 : 255) : 0;
            b.copy.text=line?.text || '•  •  •';
            b.copy.set_style('width: '+width+'px;');
            b.can_focus=canSeek && !!line && this.seekTime(n)!==null;
            b.reactive=b.can_focus || !!(line?.text && (this.synced || this.check?.times));
            b.accessible_name=b.can_focus && this.seekTime(n+1)!==null
                ? b.copy.text+' · Ctrl + click to loop' : b.copy.text;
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
            const active=!this.resting && (this.synced || this.liveIndex!=null || this.previewing) && b.line===this.index;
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
            b.ease({opacity,duration:anim && !active ? cueFadeMs : 0,
                mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
        });
    }

    key(event) {
        const k=event.get_key_symbol();
        if (k===Clutter.KEY_Up || k===Clutter.KEY_Down) this.browse(k===Clutter.KEY_Up?-1:1);
        else if (k===Clutter.KEY_Page_Up || k===Clutter.KEY_Page_Down) this.browse(k===Clutter.KEY_Page_Up?-4:4);
        else if (k===Clutter.KEY_Home) this.follow();
        else if (k===Clutter.KEY_BackSpace) this.leave();
        else if (k===Clutter.KEY_Return && global.stage.get_key_focus()===this.root) {
            if (event.get_state()&Clutter.ModifierType.SHIFT_MASK) this.align(this.cursor);
            else if (event.get_state()&Clutter.ModifierType.CONTROL_MASK) this.loopLine(this.cursor);
            else this.seek(this.cursor);
        }
        else if (k===Clutter.KEY_space && global.stage.get_key_focus()===this.root) this.player.toggle.perform();
        else if (k===Clutter.KEY_Tab || k===Clutter.KEY_ISO_Left_Tab) {
            const items=[this.back,this.player.prev,this.player.toggle,this.player.next,
                this.retry,this.resume,this.reset,this.drawer.pin]
                .filter(b=>b.mapped && b.can_focus);
            const i=items.indexOf(global.stage.get_key_focus());
            const reverse=!!(event.get_state()&Clutter.ModifierType.SHIFT_MASK);
            if (items.length) items[(Math.max(i,reverse?0:-1)+(reverse?-1:1)+items.length)%items.length].grab_key_focus();
        } else return false;
        return true;
    }

    stop() {
        this.displaySession=null;
        this.stopPlayback();
        this.source.stop();
        this.drawer.cancel('cue');
    }

    destroy() {
        this.stopPlayback();
        this.source.destroy();
    }
}
