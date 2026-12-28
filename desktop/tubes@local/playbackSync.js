import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const time=()=>GLib.get_monotonic_time()/1e6;
const runtime=GLib.build_filenamev([GLib.get_user_data_dir(),'tubes-matrix','pico']);

// The local helper independently checks the audio node against this allowlist.
// A D-Bus object, URL or arbitrary app title cannot become a capture target.
const players=new Set(['spotify','brave','firefox','chromium','chrome','edge','vivaldi',
    'vlc','rhythmbox','elisa','strawberry','clementine','lollypop','audacious','mpv']);

export function playbackApp(entry) {
    const match=/^org\.mpris\.MediaPlayer2\.([a-z0-9_-]+)(?:\.|$)/i.exec(entry?.name);
    if (!match) return null;
    let app=match[1].toLowerCase();
    if (app==='microsoftedge' || app==='msedge') app='edge';
    if (app==='google-chrome') app='chrome';
    if (app==='brave-browser') app='brave';
    return players.has(app) ? app : null;
}

export const outputKeys=['lyrics-spotify-output','lyrics-brave-output','lyrics-other-outputs'];
export function permitted(app,settings) {
    return !!app && settings.get_boolean(outputKeys[app==='spotify' ? 0 : app==='brave' ? 1 : 2]);
}

// Only words go to the worker. Each listening window measures starts
// of distinctive lines independently of the reference recording.
const maxShift=30000;
export class TimingCheck {
    constructor(lines,relative=null,extraMs=0) {
        this.lines=lines;
        this.times=relative ?? lines.map(l=>l.time);
        this.anchors=[];
        this.observed=new Map();
        this.cues=new Map();
        const counts=new Map();
        const keys=lines.map(({text})=>text.normalize('NFD').toLowerCase().replace(/[^a-z]/g,''));
        for (const key of keys) counts.set(key,(counts.get(key) ?? 0)+1);
        keys.forEach((key,i)=>{
            if (key.length>=6 && counts.get(key)===1) this.cues.set(i,this.times[i]);
        });
        // A longer pressing may add silence at the beginning or at the end.
        // Duration only changes how long to listen, never the line times.
        const first=this.cues.values().next().value;
        const second=[...this.cues.values()].find(t=>t-first>=1200);
        this.introEnd=second===undefined ? null : second+Math.max(10000,extraMs+4000);
    }

    windowMs(ms) {
        if (this.anchors.length || this.ended!==undefined && ms>=this.ended-2000)
            return 18000;
        return Math.min(42000,Math.max(18000,Math.ceil(this.introEnd-ms)));
    }

    // A seek back can restart a check. Don't wake for a chorus alone.
    delay(ms) {
        let at=ms;
        if (this.ended!==undefined && ms>=this.ended-2000)
            at=Math.max(ms,this.resume);
        const margin=this.anchors.length ? 5000 : maxShift;
        let first;
        for (const [i,reference] of this.cues) {
            const cue=this.timeline?.[i].time ?? reference;
            if (cue+margin<at) continue;
            first??=cue;
            if (cue-first>=1200) return Math.max(0,Math.ceil(Math.max(at,first-margin)-ms));
        }
        return null;
    }

    finish(ms,success) {
        this.ended=ms;
        this.resume=ms+(success ? 22000 : 12000);
        this.observed.clear();
    }

    observe(index,start) {
        const cue=this.cues.get(index);
        if (cue===undefined || !Number.isSafeInteger(start) || start<0) return;
        const shift=start-cue;
        if (Math.abs(shift)>maxShift) return;
        // A different recording can need continuous matching. Old, isolated
        // votes from the intro must not block a match in a later verse.
        for (const [t,delta] of this.observed)
            if (start-(t+delta)>18000) this.observed.delete(t);
        this.observed.set(cue,shift);
        const pairs=[...this.observed].filter(([t,delta])=>
            Math.abs(shift-delta)<=200+Math.min(180,Math.abs(t-cue)*.012));
        if (pairs.length*2<=this.observed.size) return;
        const first=Math.min(...pairs.map(([t])=>t));
        const last=Math.max(...pairs.map(([t])=>t));
        if (last-first<1200) return;
        let delta=Math.round(pairs.reduce((sum,[,v])=>sum+v,0)/pairs.length);
        // Measure jitter relative to the calibration already in use. Avoid
        // adding tempo drift when one of the votes still supports it.
        const prior=this.anchors.findLast(a=>a.first<=first) ?? this.anchors[0];
        const baseline=prior?.delta ?? 0;
        if (Math.abs(delta-baseline)<120 ||
            (Math.abs(delta-baseline)<220 && pairs.some(([,d])=>Math.abs(d-baseline)<100)))
            delta=baseline;
        const point={first,last,cue:(first+last)/2,delta};
        // Keep prior measurements across seeks. Reject an update that
        // would reverse the order of lines between sections.
        const anchors=this.anchors.filter(a=>a.last<first || a.first>last);
        anchors.push(point);
        anchors.sort((a,b)=>a.cue-b.cue);
        for (let i=1;i<anchors.length;i++) {
            const a=anchors[i-1],b=anchors[i];
            if (b.first+b.delta<=a.last+a.delta) return;
        }
        this.anchors=anchors;
        this.timeline=this.lines.map((line,i)=>({text:line.text,time:this.project(this.times[i])}));
        return delta;
    }

    project(cue) {
        // Interpolate between measured sections. Continue gradual tempo
        // changes for one sampling interval, never extrapolate a sudden cut.
        let previous;
        for (const next of this.anchors) {
            if (cue<=next.last) {
                if (!previous || cue>=next.first) return cue+next.delta;
                const ratio=(cue-previous.last)/(next.first-previous.last);
                return Math.round(cue+previous.delta+ratio*(next.delta-previous.delta));
            }
            previous=next;
        }
        if (!previous) return cue;
        const prior=this.anchors.at(-2);
        let drift=0;
        if (prior && previous.cue-prior.cue>=12000) {
            const slope=(previous.delta-prior.delta)/(previous.cue-prior.cue);
            if (Math.abs(slope)<=.02)
                drift=Math.min(cue-previous.last,22000)*slope;
        }
        return Math.round(cue+previous.delta+drift);
    }
}

export class PlaybackSync {
    constructor(receive) {
        this.receive=receive;
    }

    moved(player) {
        return this.entry && (this.entry!==player.selected ||
            Math.abs(this.base-(player.position-time()))>=.4);
    }

    sync(player,lines,settings) {
        const entry=player.selected;
        const app=playbackApp(entry);
        if (!lines?.length || !player.playing || entry?.rate!==1 || !permitted(app,settings)) {
            this.stop();
            return;
        }
        const base=player.position-time();
        if (entry===this.entry && lines===this.lines && !this.moved(player)) return;
        this.stop();
        this.entry=entry;
        this.base=base;
        this.lines=lines;
        try {
            const cancel=this.cancel=new Gio.Cancellable();
            const job=this.job=Gio.Subprocess.new([runtime+'/.venv/bin/python','-IB',
                runtime+'/native/playback.py'],Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE);
            this.exchange(job.get_stdin_pipe(),job.get_stdout_pipe(),cancel,app,player);
        } catch {
            this.disconnect();
        }
    }

    exchange(output,source,cancel,app,player) {
        const fail=()=>{if (cancel===this.cancel) this.disconnect()};
        const request=JSON.stringify({player:app,lines:this.lines.map(x=>[x.text,null]),
            anchor:time(),position:player.position})+'\n';
        const bytes=new TextEncoder().encode(request);
        if (bytes.length>384*1024) {fail();return}
        const input=new Gio.DataInputStream({base_stream:source});
        const read=()=>input.read_line_async(GLib.PRIORITY_DEFAULT,cancel,(src,r)=>{
            try {
                const [line]=src.read_line_finish_utf8(r);
                if (cancel!==this.cancel) return;
                if (!line || line.length>128) {fail();return}
                const {line:index,start}=JSON.parse(line);
                if (Number.isInteger(index) && index>=0 && index<this.lines.length &&
                    (start===undefined || (Number.isSafeInteger(start) && start>=0 &&
                        start<86400000 && start<=player.position*1000+1000)))
                    this.receive(index,start);
                if (cancel===this.cancel) read();
            } catch {fail()}
        });
        output.write_all_async(bytes,GLib.PRIORITY_DEFAULT,cancel,(out,result)=>{
            try {
                out.write_all_finish(result);
                if (cancel===this.cancel) read();
            } catch {fail()}
        });
    }

    disconnect() {
        this.cancel?.cancel();
        this.cancel=null;
        this.job?.force_exit();
        this.job=null;
    }

    stop() {
        this.disconnect();
        this.lines=this.entry=null;
    }
}
