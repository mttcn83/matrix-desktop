import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const time=()=>GLib.get_monotonic_time()/1e6;
const runtime=GLib.build_filenamev([GLib.get_user_data_dir(),'tubes-matrix','pico']);

// Check the installation once when opening the reader or settings.
// The worker verifies the contents before inference. Missing models must
// leave existing LRC timestamps usable even after an interrupted upgrade.
export function hasSongWorker(root=runtime) {
    const stage=root+'/Pico-Scribe-Song-CPU/dist/song/';
    const file=path=>GLib.file_test(path,GLib.FileTest.IS_REGULAR);
    return GLib.file_test(root+'/.venv/bin/python',GLib.FileTest.IS_EXECUTABLE) &&
        file(root+'/native/playback.py') && file(stage+'song-fast.json') &&
        file(stage+'song-fast.sha256') && file(stage+'pico_ctc.so') &&
        ['fast4','firstfast','secondfast'].every(name=>
            file(stage+name+'.ext.onnx') && file(stage+name+'.weights'));
}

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

// MPRIS Position is sampled during the round trip. Some players keep returning
// zero, a cached value or whole seconds. Don't let these rewind short lines.
export function checkedPosition(microseconds,previous,estimate,roundTrip,rate) {
    if (!Number.isFinite(microseconds) || microseconds<=0 || microseconds===previous ||
        roundTrip>.2 || !(rate>0)) return null;
    const measured=microseconds/1e6+roundTrip*rate/2;
    // Chromium may hold each sample for 100 ms. Re-anchoring to the
    // bottom of every stair can light the previous line a second time.
    const resolution=microseconds%1e6===0 ? 1 : .11;
    return Math.abs(measured-estimate)>=resolution ? measured : null;
}

// A user's cue fixes the origin for this playback only. Keep the spacing
// between lines, including any drift already measured between verses.
export function alignCue(lines,times,index,position) {
    if (!lines[index]?.text.trim() || !Number.isFinite(position) || position<0 ||
        times.length!==lines.length || !times.every(Number.isSafeInteger)) return null;
    const shift=Math.round(position*1000)-times[index];
    return lines.map(({text},i)=>({text,time:times[i]+shift}));
}

// When a check finishes in the middle of a verse, the new start times
// can put the cursor on the other side of a line break. Smooth neighboring
// cues, but recover immediately if the recording is several lines ahead.
// Only the display uses these deadlines. Seek targets stay sample-aligned.
export function handoff(lines,previous,ms,fade=0) {
    if ((!lines[previous] && previous!==-1) || !Number.isFinite(ms)) return null;
    const current=lines[previous]?.time ?? -Infinity;
    const next=lines[previous+1]?.time ?? Infinity;
    if (current<=ms && ms<next) return null;
    // A correction can land in the last frames of a phrase. If there
    // isn't time to fade it in and out, move once at the next real cue.
    if (fade>0) {
        const upcoming=lines.find(line=>line.time>ms)?.time;
        if (upcoming<=ms+2*fade)
            return {index:previous,deadlines:[upcoming],until:upcoming};
    }
    if (previous===-1) return null;
    // Count phrases as well as seconds. A two-second correction may be
    // several lines of a fast verse. Never hold a future line through two
    // cues or play a queue of expired highlights after finding the voice.
    if (current>ms+2500 || next<ms-2500 ||
        lines[previous-1]?.time>ms || lines[previous+3]?.time<=ms) return null;
    if (current>ms) return {index:previous,until:current};
    let until=ms;
    const deadlines=[];
    for (let i=previous+1;i<lines.length;i++) {
        const time=lines[i].time;
        if (time>=until) break;
        deadlines.push(until);
        // Only bridge a neighboring line. If the next phrase will also be
        // overdue, use the calibrated clock directly on this frame.
        if (deadlines.length>2) return null;
        const gap=(lines[i+1]?.time ?? time)-time;
        until+=Math.min(450,gap/2);
    }
    return deadlines.length>1 ? {index:previous,deadlines,until} : null;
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
        this.measured=new Map();
        // Partial word fragments can check a trusted recording only. They
        // cannot identify a new edition, navigate plain text or retime a
        // timeline that has already been calibrated.
        this.peaks=relative ? null : new Map();
        this.cues=new Map();
        this.lengths=new Map();
        this.repeats=new Map();
        const groups=new Map();
        const keys=lines.map(({text})=>text.normalize('NFD').toLowerCase().replace(/[^a-z]/g,''));
        const prefix=keys[0]?.slice(0,10);
        this.distinctOpening=prefix?.length===10 && !keys.some((key,i)=>i && key.startsWith(prefix));
        keys.forEach((key,i)=>{
            if (!groups.has(key)) groups.set(key,[]);
            groups.get(key).push(i);
        });
        keys.forEach((key,i)=>{
            if (key.length<6) return;
            const copies=groups.get(key);
            if (copies.length>1) {
                // Two occurrences more than twice the permitted correction
                // apart can never both explain a measured onset. Keep short
                // refrains and unknown editions out of this shortcut.
                if (relative || key.length<10 ||
                    copies.some((j,k)=>k && this.times[j]-this.times[copies[k-1]]<=2*maxShift))
                    return;
                this.repeats.set(key,copies);
            }
            this.cues.set(i,this.times[i]);
            this.lengths.set(this.times[i],key.length);
        });
        // A longer pressing may add silence at the beginning or at the end.
        // Duration only changes how long to listen, never the line times.
        const first=this.cues.values().next().value;
        const second=[...this.cues.values()].find(t=>this.pairable(first,t) || this.shortPair(first,t));
        this.introEnd=second===undefined ? null : second+Math.max(10000,extraMs+4000);
        // A short pickup can be recognized in context but can't establish
        // the joint decoder's initial eight-token match. Budget a normal
        // check from the first substantial phrase, not from the pickup.
        // windowMs still caps the total and a good pair stops it early.
        if (!relative && second!==undefined && this.lengths.get(first)<8) {
            const opening=[...this.cues.values()].find(t=>this.lengths.get(t)>=8);
            if (opening!==undefined && opening<=this.introEnd)
                this.introEnd=Math.max(this.introEnd,opening+18000);
        }
    }

    // A live check is bounded in time. If only one occurrence can fit in
    // the entire window (including a possible extension), hide the others
    // from the matcher without changing row numbers or sending timestamps.
    probeLines(ms) {
        if (!this.repeats.size) return this.lines;
        const last=ms+this.windowMs(ms)+8400+maxShift;
        const lines=this.lines.slice();
        for (const copies of this.repeats.values()) {
            const possible=copies.filter(i=>this.times[i]>=ms-maxShift && this.times[i]<=last);
            if (possible.length!==1) continue;
            for (const i of copies)
                if (i!==possible[0]) lines[i]={text:''};
        }
        return lines;
    }

    // Two substantial phrases can both finish inside the usual 1.2 s
    // window. Only accept a close pair when the two offsets agree tightly.
    pairable(first,last) {
        const gap=last-first;
        if (gap>=1200) return true;
        const shortest=Math.min(this.lengths.get(first),this.lengths.get(last));
        return gap>=600 && shortest>=(gap>=1000 ? 10 : 14);
    }

    shortPair(first,last) {
        // Only trusted timings may use repeat evidence on shorter phrases.
        return !!this.peaks && last-first>=500 &&
            Math.min(this.lengths.get(first),this.lengths.get(last))>=8;
    }

    windowMs(ms) {
        if (this.anchors.length || this.ended!==undefined && ms>=this.ended-2000)
            return 18000;
        // With a sparse sheet the next pair can be an entire verse away.
        // Cover a late entrance here instead of sampling in the same gap
        // every time. Dense sheets already have another chance to lock.
        const upcoming=[...this.cues.values()].filter(t=>t>=ms);
        const sparse=!!this.peaks && upcoming.length>=3 && upcoming[2]>upcoming[1]+18000;
        const end=sparse ? Math.max(this.introEnd,upcoming[1]+maxShift) : this.introEnd;
        return Math.min(42000,Math.max(18000,Math.ceil(end-ms)));
    }

    beginWindow(ms) {
        this.started=true;
        this.peaks?.clear();
        this.observed.clear();
        this.confirmedThrough=undefined;
        this.corroboratedUntil=0;
        this.windowEnd=ms+this.windowMs(ms);
        this.verifyOpening=!!this.peaks && !this.timeline;
    }

    // Put the first correction on screen immediately. When the opening
    // is followed by another pair inside this same capture budget, check
    // that pair independently. An overlap with the intro cannot count.
    verifyFurther() {
        if (!this.verifyOpening) return false;
        const opening=this.anchors.at(-1);
        let first;
        for (const reference of this.cues.values()) {
            if (reference<=opening.last) continue;
            if (this.project(reference)>this.windowEnd) break;
            first??=reference;
            if (!this.pairable(first,reference) && !this.shortPair(first,reference)) continue;
            this.verifyOpening=false;
            this.confirmedThrough=opening.last;
            this.observed.clear();
            this.peaks.clear();
            return true;
        }
        return false;
    }

    // Some timed sheets omit blank rows during long instrumental breaks.
    // Leave the text and seek target in place but release the marker.
    restAfter(index,duration) {
        const lines=this.timeline;
        if (!lines?.[index]?.text) return Infinity;
        const next=lines[index+1];
        if (next && !next.text) return Infinity; // Explicit rests take priority.
        const start=lines[index].time;
        const end=next?.time ?? duration;
        if (!Number.isFinite(end) || end-start<10000) return Infinity;
        const spans=[];
        for (let i=index-1;i>=0 && spans.length<5;i--) {
            const span=lines[i+1].time-lines[i].time;
            if (span>=400 && span<10000 && lines[i].text) spans.push(span);
        }
        const typical=spans.sort((a,b)=>a-b)[Math.floor(spans.length/2)] ?? 3000;
        const words=lines[index].text.trim().split(/\s+/).length;
        return start+Math.min(8000,Math.max(3000,typical*1.6,words*500));
    }

    // An entrance near the end of a check can leave its confirming line
    // inside the cooldown. Budget one extension only for a plausible pair.
    confirmationMs(ms) {
        if (this.observed.size!==1) return 0;
        const [[first,{shift,stable}]]=this.observed;
        const age=ms-(first+shift);
        if (age<0 || age>8000) return 0;
        let extra=0;
        for (const reference of this.cues.values()) {
            if (!this.pairable(first,reference) && !this.shortPair(first,reference)) continue;
            const wait=reference+shift-ms;
            if (wait>6000) break;
            if (wait< -1800) continue;
            extra=Math.ceil(wait+2400);
            // A repeated onset is worth protecting through the remaining
            // candidates in this same budget. The first may already have
            // passed without producing any usable evidence.
            if (!stable) break;
        }
        return extra;
    }

    // A seek back can restart a check. Once past the intro, time checks
    // around upcoming entrances instead of listening through a long gap.
    delay(ms) {
        let at=ms;
        if (this.ended!==undefined && ms>=this.ended-2000)
            at=Math.max(ms,this.resume);
        const opening=!this.anchors.length && this.introEnd!==null && at<=this.introEnd;
        const margin=opening ? maxShift : 5000;
        let first,firstReference;
        for (const [i,reference] of this.cues) {
            const cue=this.timeline?.[i].time ?? reference;
            if (cue+margin<at) continue;
            first??=cue;
            firstReference??=reference;
            if (this.pairable(firstReference,reference) || this.shortPair(firstReference,reference))
                return Math.max(0,Math.ceil(Math.max(at,first-margin)-ms));
        }
        return null;
    }

    finish(ms,success) {
        this.confirmedThrough=undefined;
        this.verifyOpening=false;
        this.ended=ms;
        this.resume=ms+(success ? 22000 : 12000);
        // A whole fast verse can fit inside the normal break. Check it
        // near the entrance, leaving a real rest even on a dense track.
        // Count only distinctive, upcoming phrases that can supply votes.
        const upcoming=[];
        for (const [i,reference] of this.cues) {
            const cue=this.timeline?.[i].time ?? reference;
            if (cue<ms+4000) continue;
            if (cue>this.resume+5000) break;
            upcoming.push(cue);
            if (upcoming.length>=4 && cue-upcoming.at(-4)<=4200) {
                this.resume=Math.min(this.resume,Math.max(ms+4000,upcoming.at(-4)-1200));
                break;
            }
        }
        this.observed.clear();
        this.peaks?.clear();
    }

    // One full onset can arrive before or after a partial opening. Never
    // discard the stronger evidence just because both arrive in one read.
    // Keep this shortcut out of edition detection and later recalibration.
    corroborate() {
        if (!this.peaks || this.timeline || !this.observed.size || this.observed.size>2 ||
            [...this.observed.values()].some(v=>v.disputed!==undefined)) return;
        const prefix=i=>this.lines[i].text.toLowerCase().replace(/[^a-z]/g,'').slice(0,12);
        for (const [cue,vote] of this.observed) {
            if (vote.partial) continue;
            for (const [i,p] of this.peaks) {
                const other=this.cues.get(i);
                if (this.observed.has(other) || Math.abs(i-vote.index)>3 || p.size<8 ||
                    !(vote.stable || p.stable) || prefix(i)===prefix(vote.index)) continue;
                const gap=Math.abs(other-cue);
                const diff=Math.abs(p.t-other-vote.shift);
                if (gap<1000 || gap>6000 || diff>60 ||
                    !this.pairable(Math.min(other,cue),Math.max(other,cue))) continue;
                // A larger shift or a stray contradictory vote needs repeat
                // evidence on BOTH lines. A partial can't override a full
                // onset for the same row, or count again as a full vote.
                if ((this.observed.size>1 || Math.abs(p.t-other)>2000 || Math.abs(vote.shift)>2000)
                    && !(vote.stable && p.stable && p.size>=10)) continue;
                return this.record(i,p.t,true);
            }
        }
    }

    observePeaks(batch) {
        if (!this.peaks || this.timeline || this.observed.size>2) return;
        // A noisy verse can preserve the opening consonants while losing
        // the rest of each line. Require two different phrases in order,
        // both with long matches, and one heard in overlapping blocks.
        const candidates=batch.filter(([i,t])=>Math.abs(t-this.cues.get(i))<=maxShift);
        const changed=[];
        for (const [i,t,size] of candidates) {
            // One window cannot count as independent repetition. Resolve
            // collisions for the entire packet before attempting a lock.
            if (candidates.filter(([j])=>j===i).length>1 ||
                candidates.some(([j,u])=>j!==i && Math.abs(t-u)<120)) {
                this.peaks.delete(i);
                continue;
            }
            const cue=this.cues.get(i);
            const prior=this.peaks.get(i);
            const stable=prior && Math.abs(prior.t-t)<=80;
            const best=stable ? Math.max(size,prior.size) : size;
            this.peaks.set(i,{t,size:best,stable});
            if (best>=8 && !this.observed.size && Math.abs(t-cue)<=2000) changed.push(i);
        }
        // Scores determine packet order. Compare measured starts in lyric
        // order even if the earlier phrase is confirmed one packet later.
        for (const i of changed) {
            const {t,stable}=this.peaks.get(i);
            const cue=this.cues.get(i);
            for (const [j,p] of this.peaks) {
                if (i===j || Math.abs(i-j)>4 || p.size<8 || !(stable || p.stable)) continue;
                if (Math.abs(p.t-this.cues.get(j))>2000) continue;
                const gap=cue-this.cues.get(j);
                if (Math.abs(gap)<1200 || Math.abs(gap)>8000 || Math.abs(t-p.t-gap)>100) continue;
                const prefix=k=>this.lines[k].text.toLowerCase().replace(/[^a-z]/g,'').slice(0,12);
                if (prefix(i)===prefix(j)) continue;
                const first=Math.min(i,j),last=Math.max(i,j);
                this.record(first,this.peaks.get(first).t,true);
                return this.record(last,this.peaks.get(last).t,true);
            }
        }
        return this.corroborate();
    }

    observe(index,start) {
        return this.record(index,start) ?? this.corroborate();
    }

    // The phrase decoder can identify the opening before it resolves its
    // onset. Allow that exact row to replace an empty lead-in. This is
    // never an offset vote or a prediction of when the second line starts.
    heardOpening(index,ms) {
        const cue=this.cues.get(0);
        if (!this.started || !this.peaks || this.timeline || !(cue>ms && cue-ms<=2200) ||
            this.lengths.get(cue)<10 || [...this.repeats.values()].some(indices=>indices.includes(0)))
            return false;
        if (index===0) return true;
        // A repeated, unambiguous prefix may light its own row only. It
        // does not shift the next cue, even provisionally.
        const p=this.peaks.get(0);
        return index===undefined && !this.observed.size && this.distinctOpening &&
            !!p?.stable && p.size>=10 && ms>=p.t && ms-p.t<=1200 && cue-p.t<=2200;
    }

    // An identified row can arrive before its first syllable is located.
    // Let it advance its own late marker by one row. If it also agrees
    // with a measured preview, support that preview for one more boundary.
    // This never counts as a second onset in the recording check.
    heardNext(index,current,ms) {
        if (!this.started || !this.peaks || !Number.isInteger(index) || current<0 ||
            (index!==current && index!==current+1) ||
            !(this.lengths.get(this.cues.get(index))>=10)) return false;
        const timeline=this.timeline ?? this.lines;
        const time=timeline[index].time;
        const preview=this.preview(ms);
        if (preview && this.observed.size===1) {
            const vote=this.observed.values().next().value;
            const following=timeline[index+1]?.time+preview.shift;
            // Recognition often resolves on the final word of a slow line.
            // Check membership in that phrase, even when it lasts >1.2 s.
            if (index===vote.index+1 && ms>=time+preview.shift && ms<following)
                this.corroboratedUntil=following+300;
        }
        return index===current+1 && time>ms && time-ms<=700;
    }

    // During the first check, a distinctive full phrase heard twice can
    // guide the marker briefly while we wait for another phrase. Never
    // move seek targets or save a correction from this evidence alone.
    preview(ms) {
        if (!this.started || !this.peaks || this.observed.size>2) return null;
        // An independently checked verse can disagree with the intro.
        // Correct the display relative to the existing map, never add
        // the intro correction twice. Do not revise the saved anchors yet.
        if (this.timeline && this.confirmedThrough===undefined) return null;
        let latest=null;
        for (const [cue,vote] of this.observed) {
            if (vote.disputed!==undefined) return null;
            const {index,partial,stable}=vote;
            const start=cue+vote.shift;
            const shift=start-(this.timeline?.[index].time ?? cue);
            if (start>ms || ms-start>=6400 || partial) continue;
            // Up to 350 ms can be a single mistimed line (see record).
            // Never project that local error onto an unheard phrase.
            if (Math.abs(shift)<=350 || Math.abs(shift)>2200 ||
                (latest && Math.abs(shift-latest.shift)>350)) return null;
            const peak=this.peaks.get(index);
            if (!latest && !stable && !(peak?.stable && peak.size>=10 && Math.abs(peak.t-start)<=60)) continue;
            if (this.lengths.get(cue)<10 || (latest && start<=latest.start)) continue;
            let until=Math.max(start+3200,Math.min(start+4800,this.corroboratedUntil ?? 0));
            // A change of edit can put a cue just outside the preview.
            // When three full reads agree after a verified opening, carry
            // the display through one more adjacent boundary. Limit this
            // to contiguous lyrics and never use it to adjust seek times.
            if (this.timeline && vote.reads>=3 && this.observed.size===1 && shift<0) {
                const next=this.timeline[index+1], after=this.timeline[index+2];
                if (next?.text && after?.text && next.time+shift<until &&
                    after.time+shift>=until && after.time+shift<start+4800)
                    until=Math.min(after.time,start+4800,(this.timeline[index+3]?.time ?? Infinity)+shift);
            }
            latest={start,shift,until};
        }
        return latest && latest.until>ms ? latest : null;
    }

    record(index,start,partial=false) {
        const cue=this.cues.get(index);
        if (cue===undefined || cue<=this.confirmedThrough ||
            !Number.isSafeInteger(start) || start<0) return;
        const shift=start-cue;
        if (Math.abs(shift)>maxShift) return;
        // A different recording can need continuous matching. Old, isolated
        // votes from the intro must not block a match in a later verse.
        for (const [t,vote] of this.observed)
            if (start-(t+vote.shift)>18000) this.observed.delete(t);
        const previous=this.observed.get(cue);
        let stable=previous && !previous.partial && Math.abs(shift-previous.shift)<=60;
        const reads=stable && previous.disputed===undefined ? previous.reads+1 : 1;
        // One stray syllable in an overlapping window must not erase a
        // repeated full onset. A second reading can still correct it.
        if (previous?.stable && !partial && !stable) {
            if (previous.disputed===undefined || Math.abs(shift-previous.disputed)>60) {
                previous.disputed=shift;
                return;
            }
            stable=true;
        }
        this.observed.set(cue,{index,shift,stable,partial,reads});
        if (this.observed.size===1) return;
        const pairs=[...this.observed].filter(([t,{shift:delta}])=>
            Math.abs(shift-delta)<=200+Math.min(180,Math.abs(t-cue)*.012));
        if (pairs.length*2<=this.observed.size) return;
        const first=Math.min(...pairs.map(([t])=>t));
        const last=Math.max(...pairs.map(([t])=>t));
        if (last-first<1200) {
            // For short phrases on a known edition, use a repeated full
            // onset plus an independent full onset at a different time.
            // No partial matches, uncertain editions or shared openings.
            if (!this.pairable(first,last) && (!this.shortPair(first,last) ||
                !pairs.some(([,v])=>v.stable) ||
                pairs.some(([t,v])=>v.partial || this.lengths.get(t)<8))) return;
            const prefixes=pairs.map(([,v])=>this.lines[v.index].text.toLowerCase()
                .replace(/[^a-z]/g,'').slice(0,8));
            if (new Set(prefixes).size!==pairs.length) return;
        }
        const shifts=pairs.map(([,v])=>v.shift);
        const tight=Math.max(...shifts)-Math.min(...shifts)<=60;
        if (!tight && pairs.some(([,v])=>v.disputed!==undefined)) return;
        if (last-first<1200 && !tight) return;
        let delta=Math.round(pairs.reduce((sum,[,v])=>sum+v.shift,0)/pairs.length);
        // Measure jitter relative to the calibration already in use. Avoid
        // adding tempo drift when one of the votes still supports it.
        const prior=this.anchors.findLast(a=>a.first<=first) ?? this.anchors[0];
        const baseline=prior?.delta ?? 0;
        const distance=Math.abs(delta-baseline);
        // Two tightly agreeing vocal starts can resolve a small, persistent
        // offset. Keep the wider noise floor for conflicting measurements.
        if (distance<45 || (!tight && (distance<120 ||
            (distance<220 && shifts.some(s=>Math.abs(s-baseline)<100)))))
            delta=baseline;
        const reusable=tight && pairs.every(([,v])=>!v.partial);
        const point={first,last,cue:(first+last)/2,delta,reusable};
        // Keep prior measurements across seeks. Reject an update that
        // would reverse the order of lines between sections.
        // A new play may reveal a different edit despite matching metadata.
        // Do not interpolate across measurements from incompatible editions.
        const anchors=this.replayed && distance>220 ? [] :
            this.anchors.filter(a=>a.last<first || a.first>last);
        anchors.push(point);
        anchors.sort((a,b)=>a.cue-b.cue);
        for (let i=1;i<anchors.length;i++) {
            const a=anchors[i-1],b=anchors[i];
            if (b.first+b.delta<=a.last+a.delta) return;
        }
        this.anchors=anchors;
        this.replayed=false;
        this.timeline=this.lines.map((line,i)=>({text:line.text,time:this.project(this.times[i])}));
        // A single mistimed cue can disagree with a good recording match.
        // Save repeatable local starts for rewinds, never extrapolate them.
        for (const [t,vote] of this.observed)
            if (vote.stable && vote.disputed===undefined) this.measured.set(vote.index,t+vote.shift);
        for (const [i,ms] of this.measured) {
            const cue=this.timeline[i].time;
            const error=Math.abs(ms-cue);
            const gap=Math.min(cue-this.timeline[i-1]?.time,this.timeline[i+1]?.time-cue);
            const limit=Number.isFinite(gap) ? Math.max(350,Math.min(750,gap/3)) : 350;
            if (error<120 || error>limit) continue;
            if (ms>(this.timeline[i-1]?.time ?? -1) && ms<(this.timeline[i+1]?.time ?? Infinity))
                this.timeline[i].time=ms;
        }
        this.shift=delta;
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

// A rolling window can confirm a preceding onset while its last words
// already belong to the next line. Never move the cursor for that evidence.
export function vocalEvent(hit,count,delta,position) {
    const valid=i=>Number.isInteger(i) && i>=0 && i<count;
    const clock=ms=>{
        if (!Number.isSafeInteger(ms) || ms<0) return undefined;
        const corrected=ms+Math.round(delta*1000);
        return corrected>=0 && corrected<86400000 && corrected<=position*1000+1000
            ? corrected : undefined;
    };
    if (!(Math.abs(delta)<.4)) return null;
    if (hit?.period!==undefined) {
        const p=hit.period;
        return Object.keys(hit).length===1 && Number.isInteger(p) &&
            (p===0 || p>=2800 && p<=6000) ? {period:p} : null;
    }
    if (hit?.provisional!==undefined)
        return valid(hit.provisional) && Object.keys(hit).length===1
            ? {provisional:hit.provisional} : null;
    if (hit?.edge!==undefined) {
        const edge=clock(hit.edge);
        return edge===undefined || Math.abs(edge-position*1000)>200 ? null : {edge};
    }
    if (hit?.voice!==undefined) {
        const voice=clock(hit.voice);
        return voice===undefined ? null : {voice};
    }
    if (Array.isArray(hit?.peaks)) {
        if (!hit.peaks.length || hit.peaks.length>3) return null;
        const peaks=[];
        for (const row of hit.peaks) {
            if (!Array.isArray(row) || row.length!==3) return null;
            const [i,ms,size]=row;
            const t=clock(ms);
            if (!valid(i) || t===undefined || !Number.isInteger(size) || size<6 || size>18)
                return null;
            peaks.push([i,t,size]);
        }
        return {peaks};
    }
    if (!valid(hit?.line)) return null;
    const start=clock(hit.start);
    if (hit.start!==undefined && start===undefined) return null;
    const [index,onset]=Array.isArray(hit.anchor) ? hit.anchor : [];
    const measured=clock(onset);
    const anchor=valid(index) && index<hit.line && measured!==undefined
        ? [index,measured] : null;
    return {index:hit.line,start,anchor};
}

export class PlaybackSync {
    constructor(receive,onDisconnect) {
        this.receive=receive;
        this.onDisconnect=onDisconnect;
    }

    moved(player) {
        return this.entry && (this.entry!==player.selected ||
            this.seekRevision!==player.selected.seekRevision ||
            Math.abs(this.base-(player.position-time()))>=.4);
    }

    sync(player,lines,settings,peaks=false,activity=false,checking=false) {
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
        this.seekRevision=entry.seekRevision;
        this.base=base;
        this.lines=lines;
        try {
            const cancel=this.cancel=new Gio.Cancellable();
            const job=this.job=Gio.Subprocess.new([runtime+'/.venv/bin/python','-IB',
                runtime+'/native/playback.py'],Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE);
            this.exchange(job.get_stdin_pipe(),job.get_stdout_pipe(),cancel,app,player,peaks,activity,checking);
        } catch {
            this.disconnect();
        }
    }

    exchange(output,source,cancel,app,player,peaks,activity,checking) {
        const fail=()=>{if (cancel===this.cancel) this.disconnect()};
        const anchor=time();
        const request=JSON.stringify({player:app,lines:this.lines.map(x=>[x.text,null]),
            peaks,activity,checking,anchor,position:anchor+this.base})+'\n';
        const bytes=new TextEncoder().encode(request);
        if (bytes.length>384*1024) {fail();return}
        const input=new Gio.DataInputStream({base_stream:source});
        const read=()=>input.read_line_async(GLib.PRIORITY_DEFAULT,cancel,(src,r)=>{
            try {
                const [line]=src.read_line_finish_utf8(r);
                if (cancel!==this.cancel) return;
                if (!line || line.length>128) {fail();return}
                // Translate measurements back into the corrected player clock.
                // Never carry a result across a seek or a different player.
                const position=player.position;
                const event=vocalEvent(JSON.parse(line),this.lines.length,position-time()-this.base,position);
                if (event && !this.moved(player) && (peaks || !event.peaks))
                    this.receive(event.index,event.start,event.anchor,event.peaks,event.voice,event.edge,
                        event.provisional,event.period);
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
        this.stop();
        this.onDisconnect?.();
    }

    stop() {
        this.cancel?.cancel();
        this.cancel=null;
        this.job?.force_exit();
        this.job=null;
        this.lines=this.entry=null;
    }
}
