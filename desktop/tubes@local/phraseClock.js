// Only acoustic onsets enter this map. A projected highlight must never
// become evidence for the next prediction, a seek target or a replay.
export class PhraseClock {
    constructor(lines, times=new Map()) {
        this.times=times;
        this.lengths=lines.map(l=>l.text.trim().split(/\s+/).length);
        this.reset();
    }

    reset() {
        this.recent=new Map();
        this.voice=-Infinity;
        this.cursor=null;
        this.edge=-Infinity;
        this.breaks=new Map();
        this.heard=-1;
        this.pending=null;
        this.seen=-Infinity;
    }

    measure(i,ms) {
        if (!Number.isSafeInteger(ms) || ms<0 || !this.lengths[i]) return false;
        const old=this.times.get(i);
        if (old!==undefined && Math.abs(ms-old)>320) return false;
        if (ms-this.times.get(i-1)<150 || this.times.get(i+1)-ms<150) return false;
        // An early forecast may already have expired during a rest. Only
        // a genuinely newer measured start can reopen the same line.
        if (i===this.cursor && ms>this.seen+1000 && old===undefined)
            this.seen=ms;
        this.recent.set(i,ms);
        this.times.set(i,ms);
        return ms!==old;
    }

    // Fit the most recent run of measured starts. Schedule its next
    // boundary on the player clock instead of waiting for another packet.
    // At most two unmeasured rows may follow a fit. A pair on its own
    // predicts just one short line, and only at a fast pace.
    boundary(current) {
        if (current==null || !this.lengths[current+1] || this.times.has(current+1)) return Infinity;
        const last=this.recent.has(current) ? current : current-1;
        const end=this.recent.get(last);
        if (end===undefined) return Infinity;
        const gaps=[];
        let back=last, time=end;
        for (let i=last-1;i>=0 && i>=last-5;i--) {
            const t=this.recent.get(i);
            if (t===undefined) continue;
            if (back-i>2) break;
            const gap=(time-t)/(back-i);
            if (gap<310 || gap>1800 || (gaps.length && Math.abs(gap-gaps[0])>gaps[0]*.65)) break;
            gaps.push(gap);
            back=i;
            time=t;
        }
        if (!gaps.length) return Infinity;
        const step=(end-time)/(last-back);
        const lengths=this.lengths.slice(back,current+2);
        if (Math.max(...lengths)>7 || Math.max(...lengths)>2*Math.min(...lengths)) return Infinity;
        const single=gaps.length===1;
        if (single && (step>950 || last!==current || back!==last-1 ||
            this.lengths[current]!==this.lengths[back])) return Infinity;
        const spread=Math.max(...gaps.map(g=>Math.abs(g-step)));
        if (spread>step*.32) return Infinity;
        // Some lines alternate short and long entrances. Avoid compounding
        // the swing by measuring the period over *pairs* of starts.
        const swing=gaps.length>=3 && last-back===gaps.length &&
            Math.abs(gaps[0]-gaps[2])<step*.14 && Math.abs(gaps[0]-gaps[1])>step*.16;
        // A sparse second estimate compounds timing uncertainty. Bias
        // uneven passages toward waiting for evidence instead of skipping.
        const delay=single ? 45 : (swing || spread<=40) ? 0 :
            Math.min(180,spread*.8)*(last===current ? 1 : 2);
        const first=swing ? gaps[1] : step;
        const second=last===current ? 0 : swing ? gaps[0] : step;
        return end+first+second+delay;
    }

    // A single out-of-context word during a break can resemble a later
    // verse. Ask for a second report in that neighborhood before moving
    // farther than elapsed playback could plausibly cover. A real seek
    // clears the cursor, so joining anywhere remains immediate.
    plausible(index,now) {
        const pending=this.pending;
        this.pending=null;
        if (this.cursor==null || Math.abs(index-this.cursor)<=
            2+Math.max(0,now-this.seen)/220) return true;
        if (pending && now>pending.now && now-pending.now<=850 &&
            Math.abs(pending.index-index)<=1) return true;
        this.pending={index,now};
        return false;
    }

    // The model can identify a short line without localizing its first
    // phoneme. Associate its first report with the preceding attack.
    // These hints are transient, never replay or seek data.
    heardLine(index,now) {
        if (index<=this.heard || this.lengths[index]>6) return;
        this.heard=index;
        const lag=now-this.edge;
        if (lag>=75 && lag<=540) this.breaks.set(index,this.edge);
    }

    // A quiet-to-loud edge is useful only near a plausible transition.
    // Require a recent vocal, measured pace and independent recognition
    // of the current phrase. Percussion alone cannot advance the reader.
    atBreak(edge,current) {
        this.edge=edge;
        if (current==null || this.voice<edge-520 || this.voice>edge+100 ||
            !this.lengths[current+1] || this.times.has(current+1)) return null;
        const onset=i=>this.recent.get(i) ?? this.breaks.get(i);
        const gap=edge-onset(current);
        const last=onset(current)-onset(current-1);
        // Two independently recognized neighbors at a brisk pace can
        // corroborate a third attack between model reads. An unconfirmed
        // marker cannot propagate the sequence by itself.
        if (gap>=340 && gap<=950 && last>=340 && last<=950 &&
            Math.abs(last-gap)<=Math.min(230,last*.4) &&
            Math.max(...this.lengths.slice(current-1,current+2))<=6 &&
            this.lengths[current]<=this.lengths[current-1]+2) return current+1;
        if (!this.recent.has(current)) return null;
        const start=this.recent.get(current);
        const expected=this.boundary(current);
        const duration=expected-start;
        if (!Number.isFinite(duration) || edge-start<310 ||
            Math.abs(expected-edge)>Math.min(300,duration*.3)) return null;
        return current+1;
    }

    forecast(now,current) {
        if (now-this.voice>450 || this.voice>now+100) return null;
        const at=this.boundary(current);
        if (now<at || now-at>450 || (!this.recent.has(current) && this.voice<at-200)) return null;
        return current+1;
    }

    // A cursor report can arrive after a replay cue. Keep late evidence
    // for future seeks, without letting it drag the highlight backwards.
    accept(index,now) {
        if (this.cursor!=null && index<this.cursor && now-this.seen<3000) return false;
        if (this.times.get(index)>now+80) return false;
        if (this.cursor===index && now>=this.expiry()) return false;
        if (this.cursor!==index) {
            this.cursor=index;
            this.seen=now;
        }
        return true;
    }

    expiry() {
        // Activity can extend a held vowel, not keep a stale line lit
        // through an instrumental break or unrelated speech.
        const due=this.boundary(this.cursor);
        const hold=Number.isFinite(due) ? Math.min(due,this.seen+1550) : this.seen+1000;
        return Math.min(this.seen+2800,Math.max(hold,this.seen+1000,this.voice+860));
    }

    // On replay, bridge a single masked short line only when the adjacent
    // spacing agrees. A bridge never enters the seek map or trains the pace.
    bridge(i,t) {
        if (this.times.has(i+1) || !this.times.has(i+2)) return null;
        const after=this.times.get(i+2);
        const step=(after-t)/2;
        if (step<340 || step>1800 || Math.max(...this.lengths.slice(i,i+3))>7) return null;
        const neighbors=[t-this.times.get(i-1),this.times.get(i+3)-after,
            (t-this.times.get(i-2))/2,(this.times.get(i+4)-after)/2];
        return neighbors.some(g=>Math.abs(g-step)<=step*.35) ? t+step : null;
    }

    known(ms) {
        let current=null, next=Infinity;
        for (const [i,t] of this.times) {
            if (t>ms) {
                next=Math.min(next,t);
                continue;
            }
            if (ms-t<=2600 && (current===null || i>current)) current=i;
            if (ms-t>3600) continue;
            const mid=this.bridge(i,t);
            if (mid===null) continue;
            if (ms<mid) next=Math.min(next,mid);
            else if (ms<this.times.get(i+2) && (current===null || i+1>current)) current=i+1;
        }
        return {current,next};
    }
}
