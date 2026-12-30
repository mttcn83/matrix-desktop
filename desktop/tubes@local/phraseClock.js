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
    }

    measure(i,ms) {
        if (!Number.isSafeInteger(ms) || ms<0 || !this.lengths[i]) return false;
        const old=this.times.get(i);
        if (old!==undefined && Math.abs(ms-old)>320) return false;
        if (ms-this.times.get(i-1)<150 || this.times.get(i+1)-ms<150) return false;
        this.recent.set(i,ms);
        this.times.set(i,ms);
        return ms!==old;
    }

    // A short, regular run can get ahead of the decoder. Bridge at most
    // two entrances, only with fresh acoustic evidence and similar phrasing.
    // Slow passages, instrumental breaks and late joins wait for recognition.
    forecast(now,current) {
        if (current==null || now-this.voice>450 || this.voice>now+100) return null;
        const last=this.recent.has(current) ? current : current-1;
        const end=this.recent.get(last);
        if (end===undefined) return null;
        // Fit a local tempo even if a single short middle word was masked.
        const gaps=[];
        let back=last, time=end;
        for (let i=last-1;i>=0 && i>=last-5;i--) {
            const t=this.recent.get(i);
            if (t===undefined) continue;
            if (back-i>2) break;
            const gap=(time-t)/(back-i);
            if (gap<340 || gap>1800) break;
            gaps.push(gap);
            back=i;
            time=t;
        }
        if (gaps.length<2) return null;
        const step=(end-time)/(last-back);
        const spread=Math.max(...gaps.map(g=>Math.abs(g-step)));
        if (spread>step*.3) return null;
        const lengths=this.lengths.slice(back,current+2);
        if (!this.lengths[current+1] || Math.max(...lengths)>7 ||
            Math.max(...lengths)>2*Math.min(...lengths)) return null;
        const next=current+1;
        // More variable entrances need a little more of the next phrase.
        const boundary=end+(next-last)*step+Math.min(spread,240);
        if (this.times.has(next) || now<boundary || now-boundary>step*.75 ||
            now-end>Math.min(3600,step*2.6)) return null;
        return next;
    }

    // On replay, bridge a single masked short line only when the adjacent
    // spacing agrees. A bridge never enters the seek map or trains the pace.
    bridge(i,t) {
        if (this.times.has(i+1) || !this.times.has(i+2)) return null;
        const after=this.times.get(i+2);
        const step=(after-t)/2;
        if (step<340 || step>1800 || Math.max(...this.lengths.slice(i,i+3))>7) return null;
        const neighbors=[t-this.times.get(i-1),this.times.get(i+3)-after];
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
