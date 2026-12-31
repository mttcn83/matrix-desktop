import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {hasSongWorker,outputKeys,permitted,playbackApp,TimingCheck} from './playbackSync.js';

// Only these four fields can leave the machine. In particular, never send an
// MPRIS URL, browser origin, window title or path to the lookup process.
export function recording(entry) {
    if (!entry) return null;
    const title=entry.hasTitle ? entry.title.trim() : '';
    const artist=entry.artist.trim();
    const album=entry.album.trim();
    // Keep the player's precision when distinguishing different recordings.
    const duration=Math.round(entry.length*1000)/1000;
    const identity=JSON.stringify([artist,title,album,duration]);
    const key=GLib.compute_checksum_for_string(GLib.ChecksumType.SHA256,identity,-1);
    let localName=[artist,title].filter(Boolean).join(' - ').replace(/[\/\\\x00-\x1f]/gu,'_');
    if (!localName || new TextEncoder().encode(localName).length>240)
        localName=key;
    // The path stays outside request, which is the metadata lookup input.
    return {key,app:playbackApp(entry),audio:entry.audio ?? null,
        player:entry.name,owner:entry.proxy?.get_name_owner?.(),trackId:entry.track,session:entry.session,
        request:{title,artist,album,duration,localName}};
}

const now=()=>GLib.get_monotonic_time()/1000;
const empty=status=>({status,source:'',synced:false,lines:[]});

// The provider has no background daemon. There is at most one cancellable
// lookup, and its result can only be delivered to its original recording.
export class LyricSource {
    constructor(owner,onChange) {
        this.onChange=onChange;
        this.path=owner.dir.get_child('lyrics.py').get_path();
        this.settings=owner.config;
        this.cache=new Map();
        this.directory=GLib.build_filenamev([GLib.get_user_data_dir(),'tubes-matrix','lyrics']);
        const runtime=GLib.build_filenamev([GLib.get_user_data_dir(),'tubes-matrix','pico']);
        this.workerAvailable=hasSongWorker(runtime);
        this.reader=[runtime+'/.venv/bin/python','-IB',runtime+'/reader.py'];
        this.networkId=this.settings.connect('changed::lyrics-online',()=>{
            this.cache.clear();
            this.calibration=null;
            if (this.track) this.load(this.track,true);
        });
        // Revoking access kills a running job and restores the original cues.
        // Reuse the lookup result so this switch never triggers a web request.
        const changeTiming=()=>{
            this.calibration=null;
            this.manual=null;
            for (const item of this.cache.values()) {
                delete item.timing;
                delete item.starts;
            }
            if (!this.track || !this.original) return;
            this.cancel();
            this.deliver(this.track,this.original);
        };
        this.timingIds=['lyrics-model','lyrics-check-timing','lyrics-local-worker',...outputKeys].map(key=>
            this.settings.connect('changed::'+key,changeTiming));
    }

    watch() {
        if (this.monitor) return;
        try {
            GLib.mkdir_with_parents(this.directory,0o700);
            this.monitor=Gio.File.new_for_path(this.directory)
                .monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES,null);
            this.monitor.connect('changed',(_monitor,file,other)=>{
                const names=[file,other].map(f=>f?.get_basename()).filter(Boolean);
                const matches=t=>names.some(n=>n.startsWith(t.request.localName+'.') &&
                    /^(lrc|txt|flac|wav|mp3|ogg|opus)$/.test(n.slice(t.request.localName.length+1)));
                for (const [key,item] of this.cache)
                    if (matches(item.track)) this.cache.delete(key);
                if (!this.track || !matches(this.track)) return;
                // Coalesce a whole write/rename burst from a local aligner.
                this.cancel();
                this.original=null;
                this.pending=GLib.timeout_add(GLib.PRIORITY_DEFAULT,120,()=>{
                    this.pending=0;
                    this.load(this.track,true);
                    return GLib.SOURCE_REMOVE;
                });
            });
        } catch (e) {
            console.warn('Matrix cannot watch the local lyrics directory: '+e.message);
        }
    }

    load(track,force=false) {
        if (!track || (!force && this.track?.key===track.key && this.track.audio===track.audio &&
            this.track.owner===track.owner &&
            this.track.player===track.player && this.track.trackId===track.trackId &&
            this.track.session===track.session)) return;
        if (force || this.calibration?.session!==track.session) this.calibration=null;
        if (force || this.manual?.session!==track.session) this.manual=null;
        this.cancel();
        this.track=track;
        this.original=null;
        this.watch();
        if (force) this.cache.delete(track.key);
        const hit=this.cache.get(track.key);
        if (hit && hit.relative===this.allowRelative(track) && hit.until>now()) {
            this.deliver(track,hit.data);
            return;
        }
        if (!track.request.title) {
            this.onChange(empty('metadata'));
            return;
        }
        this.onChange(empty('loading'));
        // A burst of Next presses should only look up the last track.
        this.pending=GLib.timeout_add(GLib.PRIORITY_DEFAULT,force ? 1 : 170,()=>{
            this.pending=0;
            this.run(track);
            return GLib.SOURCE_REMOVE;
        });
    }

    invoke(command,input,timeout,receive) {
        let job;
        try {
            job=Gio.Subprocess.new(command,
                Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE);
        } catch {
            receive(null);
            return;
        }
        this.job=job;
        this.deadline=GLib.timeout_add(GLib.PRIORITY_DEFAULT,timeout,()=>{
            this.deadline=0;
            job.force_exit();
            return GLib.SOURCE_REMOVE;
        });
        job.communicate_utf8_async(JSON.stringify(input),null,(proc,res)=>{
            let data;
            try {
                const [,output]=proc.communicate_utf8_finish(res);
                if (this.job!==proc) return;
                if (proc.get_successful()) data=JSON.parse(output);
            } catch {
                // Do not print a failed response, which could include lyrics.
            }
            if (this.job!==proc) return;
            this.job=null;
            if (this.deadline) GLib.Source.remove(this.deadline);
            this.deadline=0;
            receive(data);
        });
    }

    // Reuse only confirmed time maps. A new playback has its own votes,
    // capture window and cooldown, even for a known recording.
    timing(data) {
        const session=this.track?.session;
        const prior=this.calibration;
        if (session && prior?.session===session && prior.check.lines===data.lines &&
            prior.check.timeline) {
            prior.check.observed.clear();
            prior.check.started=false;
            return prior.check;
        }
        const check=new TimingCheck(data.lines,data.relative,data.extraMs);
        if (data.relative && check.introEnd===null) return null;
        const {track}=this;
        const item=this.cache?.get(track?.key);
        const saved=item?.timing;
        if (saved && saved.session!==session && item.until>now() &&
            item.data.lines===data.lines && data.synced && !data.relative &&
            saved.owner===track.owner && saved.player===track.player &&
            saved.trackId===track.trackId && !track.audio && this.allowRelative(track)) {
            check.anchors=saved.anchors.slice();
            check.shift=saved.shift;
            check.timeline=data.lines.map((line,i)=>({...line,time:saved.times[i]}));
            check.replayed=true;
        }
        this.calibration={session,check};
        return check;
    }

    // Pair audio-only observations with the exact cached sheet, player
    // process and track. Dropping a cache entry drops the observations too.
    acousticStarts() {
        const t=this.track;
        const item=this.cache.get(t?.key);
        if (!item || item.data!==this.original || item.until<=now() ||
            !t.owner || !t.player || !t.trackId || t.trackId==='/' || t.trackId.endsWith('/NoTrack') ||
            !t.request.artist || !(t.request.duration>0) || t.audio ||
            item.track.owner!==t.owner || item.track.player!==t.player || item.track.trackId!==t.trackId)
            return new Map();
        return item.starts ??= new Map();
    }

    rememberTiming(check) {
        const t=this.track;
        const item=this.cache.get(t?.key);
        if (!item || item.until<=now() || this.calibration?.check!==check ||
            item.data.lines!==check.lines || !item.data.synced || item.data.relative ||
            !t.session || !t.owner || !t.player || !t.trackId || t.trackId==='/' ||
            t.trackId==='/org/mpris/MediaPlayer2/TrackList/NoTrack' || t.audio ||
            !t.request.artist || !t.request.title || !Number.isFinite(t.request.duration) ||
            t.request.duration<=0 || !this.allowRelative(t)) return;
        // A corrected edition supersedes any prior guess. Partial matches
        // and noisy pairs can help this play but never seed another one.
        delete item.timing;
        if (!check.timeline || !check.anchors.length || !check.anchors.every(a=>a.reusable)) return;
        item.timing={player:t.player,owner:t.owner,trackId:t.trackId,session:t.session,
            anchors:check.anchors.slice(),shift:check.shift,times:check.timeline.map(l=>l.time)};
    }

    // Keep the original timeline immutable across players and replays.
    deliver(track,data) {
        this.original=data;
        const local=this.settings.get_boolean('lyrics-local-worker');
        const live=permitted(track.app,this.settings);
        if (!this.workerAvailable || !this.settings.get_boolean('lyrics-model') || (!local && !live) || !data.lines.length) {
            this.onChange(data);
            return;
        }
        const words=data.words ?? data.lines.map(line=>line.text);
        const lines=words.filter(text=>text && !/^\[.*\]$/.test(text));
        const display=lines.length ? lines : words;
        const check=(data.synced || (live && !!data.relative)) &&
            this.settings.get_boolean('lyrics-check-timing');
        // A permitted stream already identifies the actual recording.
        // Only a file URI can override it, never a same-named Music file.
        const probe=local && ((!live && !check) || !!track.audio) && !!lines.length &&
            GLib.file_test(this.reader[2],GLib.FileTest.IS_REGULAR);
        const initial=check ? data :
            {...data,synced:false,relative:null,lines:display.map(text=>({text,time:null}))};
        this.onChange({...initial,live:live && !probe});
        if (this.track!==track || !probe) return;
        const {duration,localName}=track.request;
        const music=GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_MUSIC);
        this.invoke(this.reader,{lines,duration,localName,music,audio:track.audio},120000,times=>{
            if (this.track!==track) return;
            if (!Array.isArray(times) || times.length!==lines.length ||
                times.some((t,i)=>!Number.isSafeInteger(t) || t<0 || t>=86400000 ||
                    (duration>0 && t>=(duration+1)*1000) || (i && t<=times[i-1]))) {
                if (live) this.onChange({...initial,live:true});
                return;
            }
            this.onChange({...data,synced:true,aligned:true,
                lines:lines.map((text,i)=>({text,time:times[i]}))});
        });
    }

    allowRelative(track) {
        return this.workerAvailable && this.settings.get_boolean('lyrics-model') &&
            this.settings.get_boolean('lyrics-check-timing') && permitted(track.app,this.settings);
    }

    run(track) {
        const online=this.settings.get_boolean('lyrics-online') && !(this.limitedUntil>now());
        const relative=this.allowRelative(track);
        this.invoke(['/usr/bin/python3','-I',this.path],{...track.request,online,relative},16000,data=>{
            if (!Array.isArray(data?.lines)) data=empty('failed');
            if (data.retryAfter) this.limitedUntil=now()+1000*data.retryAfter;
            else if (data.status==='limited') this.limitedUntil=now()+60000;
            if (data.status==='local-only' && this.limitedUntil>now() && this.settings.get_boolean('lyrics-online'))
                data=empty('limited');
            const ttl=({ok:1800000,instrumental:1800000,missing:300000,limited:60000})[data.status];
            if (ttl) {
                this.cache.delete(track.key);
                if (this.cache.size>=12) this.cache.delete(this.cache.keys().next().value);
                this.cache.set(track.key,{track,data,relative,until:now()+ttl});
            }
            this.deliver(track,data);
        });
    }

    cancel() {
        for (const key of ['pending','deadline']) {
            if (this[key]) GLib.Source.remove(this[key]);
            this[key]=0;
        }
        this.job?.force_exit();
        this.job=null;
    }

    stop() {
        this.cancel();
        this.original=null;
        this.track=null;
    }

    suspend() {
        this.stop();
        this.calibration=null;
        this.manual=null;
        this.monitor?.cancel();
        this.monitor=null;
        this.cache.clear();
    }

    destroy() {
        this.suspend();
        this.settings.disconnect(this.networkId);
        for (const id of this.timingIds) this.settings.disconnect(id);
    }
}
