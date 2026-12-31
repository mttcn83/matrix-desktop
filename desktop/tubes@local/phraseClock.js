// Keyed by LyricSource's recording-specific onset map. Discarding the
// recording or revoking permission also discards the companion reports.
const recordedReports=new WeakMap();

// Only acoustic onsets enter the seek map. A projected highlight must never
// become evidence for the next prediction, a seek target or a replay.
export class PhraseClock {
    constructor(lines, times=new Map()) {
        this.times=times;
        if (!recordedReports.has(times)) recordedReports.set(times,new Map());
        this.history=recordedReports.get(times);
        this.lengths=lines.map(l=>l.text.trim().split(/\s+/).length);
        // A chorus can repeat at its own pace after an unrelated verse.
        // A single repeated line says nothing about what comes next.
        this.repeats=new Map();
        const pairs=new Map();
        const pairText=lines.map(l=>l.text.toLowerCase().replace(/[’‘]/g,"'")
            .replace(/[.,!?…]+(?=\s|$)/gu,'').trim().replace(/\s+/g,' '));
        for (let i=0;i+1<lines.length;i++) {
            if (Math.min(this.lengths[i],this.lengths[i+1])<3) continue;
            const a=pairText[i], b=pairText[i+1];
            if (a===b) continue;
            const pair=JSON.stringify([a,b]);
            if (pairs.has(pair)) this.repeats.set(i,pairs.get(pair));
            pairs.set(pair,i);
        }
        this.reset();
    }

    reset() {
        this.hints=this.replayHints();
        this.recent=new Map();
        this.verseFit=null;
        this.reports=new Map();
        this.entrances=new Map();
        this.voicedStarts=new Set();
        this.period=0;
        this.voice=-Infinity;
        this.pickup=-Infinity;
        this.cursor=null;
        this.expired=false;
        this.edge=-Infinity;
        this.breaks=new Map();
        this.heard=-1;
        this.pending=null;
        this.suggestion=null;
        this.seen=-Infinity;
    }

    // Revisit words that were identified on a prior pass but had no
    // reliable first phoneme. Calibrate the reporting lag with the same
    // recording. Only accept reports in sequence and keep the estimates
    // out of the onset map, clock fitting, and the pass that produced them.
    replayHints() {
        const hints=new Map(), delays=[];
        for (const [i,t] of this.times) {
            const lag=this.history.get(i)-t;
            if (lag>=0 && lag<=1200) delays.push(lag);
        }
        if (delays.length<3) return hints;
        delays.sort((a,b)=>a-b);
        const lag=delays[Math.floor(delays.length/2)];
        if (delays.filter(d=>Math.abs(d-lag)<=200).length<3) return hints;
        const start=i=>this.times.get(i) ?? this.history.get(i)-lag;
        for (const [i,report] of this.history) {
            if (this.times.has(i) || !this.lengths[i]) continue;
            const t=report-lag, before=t-start(i-1), after=start(i+1)-t;
            if (t<0 || before<240 || after<240 || !(before<=5000 || after<=5000)) continue;
            if (this.times.has(i-1) && this.bridge(i-1,this.times.get(i-1))!==null) continue;
            hints.set(i,t);
        }
        return hints;
    }

    get openingUntil() {
        return this.lengths.length && this.cursor==null && !this.times.size ? 2000 : 0;
    }

    opening(ms) {
        return ms>=0 && ms<this.openingUntil;
    }

    // Identical words in several verses are enough to read along, but
    // not to choose a verse. Overlapping windows can repeat the same
    // observation, so don't refresh its lifetime on every packet.
    suggest(index,ms) {
        if (this.cursor==null && !this.times.size && this.lengths[index] &&
            this.suggestion?.index!==index)
            this.suggestion={index,until:ms+Math.min(2200,Math.max(900,this.lengths[index]*300))};
    }

    preview(ms) {
        if (this.cursor!=null || this.times.size) return null;
        if (this.suggestion) return ms<this.suggestion.until ? this.suggestion : null;
        return this.opening(ms) ? {index:0,until:this.openingUntil} : null;
    }

    activity(ms) {
        if (ms<=this.voice) return;
        if (ms-this.voice>540) this.pickup=ms;
        this.voice=ms;
    }

    measure(i,ms) {
        if (!Number.isSafeInteger(ms) || ms<0 || !this.lengths[i]) return false;
        const old=this.times.get(i);
        if (old!==undefined && Math.abs(ms-old)>320) return false;
        if (ms-this.times.get(i-1)<150 || this.times.get(i+1)-ms<150) return false;
        // An early forecast may already have expired during a rest. Only
        // a genuinely newer measured start can reopen the same line.
        if (i===this.cursor && ms>this.seen+1000 && old===undefined) {
            this.seen=ms;
            this.expired=false;
        }
        if (this.recent.get(i)!==ms) this.verseFit=null;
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
        const reprise=this.repriseBoundary(current);
        if (Number.isFinite(reprise)) return reprise;
        const pattern=this.patternBoundary(current);
        if (Number.isFinite(pattern)) return pattern;
        const regrouped=this.regroupedBoundary(current);
        if (Number.isFinite(regrouped)) return regrouped;
        const verse=this.verseBoundary(current);
        if (Number.isFinite(verse)) return verse;
        const measured=this.measuredBoundary(current);
        if (Number.isFinite(measured) || this.heard!==current)
            return measured;
        // Compare like with like. Recognition may lag the actual onset,
        // so never subtract an onset from a report. Only the first
        // *heard* row can trigger the second, with fresh voice activity.
        const prior=this.repeats.get(current);
        if (prior!==undefined) {
            for (const source of [this.recent,this.reports]) {
                if (!source.has(current)) continue;
                const step=source.get(prior+1)-source.get(prior);
                if (step>=340 && step<=2400) {
                    const lag=source===this.reports ? this.reportLag(current,step) : 0;
                    return (this.recent.get(current) ?? source.get(current)-lag)+step;
                }
            }
        }
        // The recognizer can hear words without locating their first
        // consonant. Fit the rate of *independent* reports over several
        // rows. This can bridge one missing cue, never train another.
        const last=this.reports.get(current);
        const rates=[];
        for (let i=current-1;i>=Math.max(0,current-4);i--) {
            const previous=this.reports.get(i);
            if (previous!==undefined) rates.push((last-previous)/(current-i));
        }
        if (rates.length<3) return Infinity;
        rates.sort((a,b)=>a-b);
        const pace=rates[Math.floor(rates.length/2)];
        if (pace<320 || pace>1800 || rates.filter(t=>Math.abs(t-pace)<pace*.3).length<3)
            return Infinity;
        const lengths=this.lengths.slice(Math.max(0,current-3),current+2);
        if (Math.max(...lengths)>7 || Math.max(...lengths)>2*Math.min(...lengths)) return Infinity;
        // Keep a real start when only the intervening timestamps were
        // masked. Otherwise the time it took to recognize the words
        // would be added to every projected entrance.
        return (this.recent.get(current) ?? last-this.reportLag(current,pace))+pace;
    }

    // Estimate recognition delay from this performance only. Some rows
    // arrive as cursor reports before a later window recovers their onset.
    // Back out at most a quarter of a line, never adjust a measured cue.
    reportLag(current,pace) {
        const delays=[];
        for (let i=current-1;i>=Math.max(0,current-16) && delays.length<7;i--) {
            const lag=this.reports.get(i)-this.recent.get(i);
            if (lag>=0 && lag<1200) delays.push(lag);
        }
        if (delays.length<3) return 0;
        delays.sort((a,b)=>a-b);
        return Math.min(pace/4,delays[Math.floor(delays.length/2)]);
    }

    // A verse can fit the same number of words into fewer printed rows.
    // Find a repeating group in measured attacks, then split one group
    // by word count. Require independent recognition of the new entrance.
    // Never chain the estimate or use it as a seek target.
    regroupedBoundary(i) {
        if (i<6 || this.heard!==i || !this.lengths[i+1] || this.times.has(i+1)) return Infinity;
        const a=this.lengths[i], b=this.lengths[i+1];
        if (Math.min(a,b)<3 || Math.max(a,b)>8 || Math.max(a,b)>1.5*Math.min(a,b)) return Infinity;
        for (const size of [3,4]) {
            if (i<size*2 || !this.recent.has(i-size)) continue;
            const shape=this.lengths.slice(i-size,i);
            if (shape.some((n,j)=>n<2 || Math.abs(n-this.lengths[i-2*size+j])>1) ||
                Math.abs(shape.reduce((sum,n)=>sum+n,0)-a-b)>1) continue;
            const periods=[];
            for (let j=Math.max(size,i-2*size);j<i;j++) {
                const before=this.recent.has(j-size) ? j-size : j-size*2;
                const period=(this.recent.get(j)-this.recent.get(before))*size/(j-before);
                if (Number.isFinite(period)) periods.push(period);
            }
            if (periods.length<3) continue;
            const period=periods.sort((x,y)=>x-y)[Math.floor(periods.length/2)];
            if (period<1800 || period>5200 || periods.some(p=>Math.abs(p-period)>period*.05)) continue;
            const first=this.recent.get(i-size)+period;
            const at=first+period*a/(a+b);
            const report=this.reports.get(i);
            if (report>=first-150 && report<=at-180) return at;
        }
        return Infinity;
    }

    voiceDeadline(current,at) {
        if (Number.isFinite(at) && this.regroupedBoundary(current)===at)
            return Math.min(this.voice+800,this.reports.get(current)+800);
        return this.voice+560;
    }

    // After an instrumental, a sparse verse can have a whole backing
    // pattern between short lines. Only transfer a cycle supported by
    // earlier independent vocal entrances. The next pickup must still
    // be audible. Never chain predictions or add them to the seek map.
    repriseBoundary(i) {
        const p=this.period;
        if (!p || i!==this.heard || this.repeats.has(i) || !this.reports.has(i-1) ||
            this.lengths[i]>7 || this.lengths[i+1]>7) return Infinity;
        const onset=j=>this.recent.get(j) ?? this.entrances.get(j);
        const start=onset(i);
        if (start===undefined) return Infinity;
        const matches=span=>Math.abs(span-p)<=Math.min(450,p*.12);
        if (this.reports.get(i)-this.reports.get(i-1)>2*p) {
            // A section change needs evidence of the cycle spanning at
            // least two vocal intervals before the break.
            let support=0;
            for (let j=i-1;j>=Math.max(1,i-12);j--) {
                for (let k=j-1;k>=Math.max(0,j-5);k--) {
                    if (matches(onset(j)-onset(k))) {
                        support++;
                        break;
                    }
                }
            }
            if (support<2) return Infinity;
        } else if (!matches(start-onset(i-1))) {
            // A packet's first vocal activity and the model's first
            // localized phoneme can differ by a packet. If the current
            // line only has activity, compare the two activity edges.
            // Never override two measured starts or an unrelated edge.
            const prior=this.entrances.get(i-1);
            if (this.recent.has(i) || Math.abs(prior-onset(i-1))>480 ||
                !matches(start-prior)) return Infinity;
        }
        // After a long break a pickup can be a breath well before the
        // words. Bound the lead with observed recognition lag, without
        // ever moving the prediction past an actual measured entrance.
        if (!this.recent.has(i) && this.reports.get(i)-this.reports.get(i-1)>2*p) {
            const lag=this.reportLag(i,p);
            if (lag>0 && this.voicedStarts.has(i)) return Math.max(start,this.reports.get(i)-lag)+p;
        }
        return start+p;
    }

    // The previous marker may already be dark when the next voice
    // arrives. Arm one wake-up for a supported cue, then recheck the
    // evidence at delivery. Waiting for more speech can miss a short line.
    wakeAfterBreak(now) {
        const at=this.repriseBoundary(this.cursor);
        return Number.isFinite(at) && at>now && this.forecast(at,this.cursor)!==null ? at : Infinity;
    }

    // Phrases often repeat a short-long rhythm. Averaging all intervals
    // makes the short entries late and the long ones early. Transfer the
    // phase from the preceding group when both the line lengths and
    // the measured duration of the group agree. Never feed predictions
    // back into the fit, even when an intermediate consonant is missing.
    patternBoundary(current) {
        if (current<4 || (!this.recent.has(current) && this.heard!==current))
            return Infinity;
        const next=current+1;
        for (let size=2;size<=4 && 2*size<=next+1;size++) {
            let from=next-size;
            if (!this.recent.has(from)) from-=size;
            if (!this.recent.has(from) || this.lengths[next]!==this.lengths[from]) continue;
            const shape=this.lengths.slice(next-size+1,next+1);
            if (Math.max(...shape)>7 || shape.some((len,k)=>
                Math.abs(len-this.lengths[next-2*size+1+k])>1)) continue;
            const periods=[];
            for (let i=current;i>=Math.max(size,current-size);i--) {
                if (!this.recent.has(i)) continue;
                const j=this.recent.has(i-size) ? i-size : i-2*size;
                if (this.recent.has(j))
                    periods.push((this.recent.get(i)-this.recent.get(j))*size/(i-j));
            }
            if (!periods.length) continue;
            const period=periods.reduce((a,b)=>a+b,0)/periods.length;
            if (period/size<350 || period/size>1800 ||
                periods.some(p=>Math.abs(p-period)>Math.min(180,period*.05))) continue;
            // A single period requires a distinctive pattern. Equal
            // line lengths alone are too weak a signal.
            if (periods.length===1 && new Set(shape).size===1) continue;
            const at=this.recent.get(from)+period*(next-from)/size;
            let last=current;
            while (last>current-2 && !this.recent.has(last)) last--;
            const elapsed=at-this.recent.get(last);
            const average=elapsed/(next-last);
            if (average>=320 && average<=1900 && Math.abs(average-period/size)<period/size*.4 &&
                (this.cursor!==current || at>=this.seen+160)) return at;
        }
        return Infinity;
    }

    // A fast verse can pack many words into each *long* printed line.
    // Fit recent vocal onsets independently of worker latency. Median
    // pairwise slopes tolerate an offbeat entrance without shifting the whole run.
    // Predictions can never supply a point or trigger another prediction.
    verseBoundary(current) {
        if (current==null || current!==this.heard || current<2 || !this.recent.has(current) ||
            this.times.has(current+1) || (this.lengths[current+1] ?? 0)<5) return Infinity;
        if (this.verseFit?.index!==current)
            this.verseFit={index:current,at:this.fitVerse(current)};
        return this.verseFit.at;
    }

    fitVerse(current) {
        const points=[];
        for (let i=current;i>=0 && current-i<7;i--) {
            if (this.lengths[i]<5) break;
            const t=this.recent.get(i);
            if (t===undefined) continue;
            if (points.length) {
                const [j,last]=points.at(-1);
                const gap=(last-t)/(j-i);
                if (j-i>2 || gap<1500 || gap>3900) break;
            }
            points.push([i,t]);
        }
        if (points.length<3) return Infinity;
        const median=a=>{
            a.sort((x,y)=>x-y);
            return (a[Math.floor(a.length/2)]+a[Math.floor((a.length-1)/2)])/2;
        };
        const rates=[];
        for (let n=0;n<points.length;n++) {
            const [i,t]=points[n];
            for (let m=0;m<n;m++) {
                const [j,u]=points[m];
                rates.push((u-t)/(j-i));
            }
        }
        const pace=median(rates);
        if (pace<1800 || pace>3600) return Infinity;
        const predictions=points.map(([i,t])=>t+(current+1-i)*pace);
        const due=median(predictions);
        const tolerance=Math.min(440,pace*.16);
        if (Math.abs(this.recent.get(current)+pace-due)>tolerance ||
            predictions.filter(p=>Math.abs(p-due)>tolerance).length>Math.floor(points.length/5))
            return Infinity;
        return due;
    }

    measuredBoundary(current) {
        const last=this.recent.has(current) ? current : current-1;
        const end=this.recent.get(last);
        if (end===undefined) return Infinity;
        const gaps=[];
        let back=last, time=end;
        for (let i=last-1;i>=0 && i>=last-5;i--) {
            const t=this.recent.get(i);
            if (t===undefined) continue;
            // One complete measured interval can corroborate a wider
            // span across two masked openings. A span alone cannot.
            if (back-i>2 && !(back-i===3 && gaps.length && last-back===gaps.length)) break;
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
        const at=end+first+second+delay;
        // If the first projection waited for a vocal pickup, don't fire
        // the second almost on top of it. Never change the fitted period.
        if (last!==current && current===this.cursor)
            return Math.max(at,this.seen+second*.9-(this.heard===current ? this.reportLag(current,second) : 0));
        return at;
    }

    // A single out-of-context word during a break can resemble a later
    // verse. Ask for a second report in that neighborhood before moving
    // farther than elapsed playback could plausibly cover. A real seek
    // clears the cursor, so joining anywhere remains immediate.
    plausible(index,now) {
        const pending=this.pending;
        this.pending=null;
        // Elapsed time can justify forward progress, never a rewind.
        // Keep accepting late measurements while the backward display
        // guard in accept() is in effect. After that require confirmation.
        if (this.cursor==null) return true;
        const delta=index-this.cursor;
        if (delta<0 ? now-this.seen<3000 : delta<=2+Math.max(0,now-this.seen)/220)
            return true;
        if (pending && now>pending.now && now-pending.now<=850 &&
            Math.abs(pending.index-index)<=1) return true;
        this.pending={index,now};
        return false;
    }

    // A word in the outgoing phrase can vote for the next row well
    // before its entrance. Only defer a cursor-only vote if a measured
    // verse or a corroborated phrase pattern puts the transition ahead.
    earlyReport(index,now) {
        const i=this.cursor;
        if (i==null || this.heard!==i || index!==i+1 || this.times.has(index) ||
            this.expired || this.repeats.has(i)) return false;
        const verse=this.verseBoundary(i);
        if (verse-now>150 && verse-now<=1200 && verse===this.boundary(i)) return true;
        const phase=this.patternBoundary(i);
        if (phase-now<160 || phase-now>600) return false;
        const pace=this.measuredBoundary(i);
        return Number.isFinite(pace) && pace>now+160 && Math.abs(pace-phase)<500;
    }

    // The model can identify a short line without localizing its first
    // phoneme. Associate its first report with the preceding attack.
    // Waveform edges are transient, never replay or seek data.
    heardLine(index,now) {
        if (index<=this.heard) return;
        // The first independent recognition of a projection can arrive
        // after its estimated end. Give it one real turn on screen. Later
        // packets containing the same old words can't reset its lifetime.
        if (index===this.cursor && !this.times.has(index)) {
            this.seen=now;
            this.expired=false;
        }
        this.heard=index;
        this.reports.set(index,now);
        this.history.set(index,now);
        if (now>=this.pickup && now-this.pickup<=1500 &&
            this.pickup>(this.reports.get(index-1) ?? -Infinity))
            this.entrances.set(index,this.pickup);
        if (this.entrances.has(index) && this.voice>this.pickup) this.voicedStarts.add(index);
        if (this.lengths[index]>6) return;
        const lag=now-this.edge;
        if (lag>=75 && lag<=540) this.breaks.set(index,this.edge);
    }

    // A quiet-to-loud edge is useful only near a plausible transition.
    // Require a recent vocal, measured pace and independent recognition
    // of the current phrase. Percussion alone cannot advance the reader.
    atBreak(edge,current) {
        this.edge=edge;
        // A long instrumental can leave the preceding marker dark.
        // Only a verified cycle, a new vocal pickup and a matching level
        // edge together can bring back its immediate successor.
        if (current==null && this.cursor!=null && this.expired && this.cursor===this.heard &&
            this.lengths[this.cursor+1] && !this.times.has(this.cursor+1) &&
            this.pickup>this.reports.get(this.cursor) && this.pickup>=edge-520 &&
            this.voice<=edge+100 && Math.abs(edge-this.repriseBoundary(this.cursor))<=250)
            return this.cursor+1;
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

    // A resumed voice can lag an estimate by part of a phrase. Short
    // lines get a smaller window so we don't light a missed line twice.
    grace(current,at) {
        const start=this.recent.get(current) ?? this.reports.get(current) ?? this.seen;
        return Math.max(450,Math.min(1200,(at-start)*.8));
    }

    // When an exact two-line refrain returns after a slower verse,
    // the matcher cannot identify the copy by text alone. Require the
    // preceding verse to have landed on a verified cycle and a separate
    // vocal pickup at the response. This is never a timer or a seek cue.
    answeringPickup(now,current) {
        if (current!==this.cursor || current!==this.heard+1 || this.expired ||
            !this.period || this.times.has(current+1) || now-this.pickup>300 ||
            this.pickup<=this.seen) return false;
        const prior=this.repeats.get(current);
        if (prior===undefined || prior+1>=this.heard) return false;
        const first=this.repriseBoundary(this.heard);
        if (!Number.isFinite(first) || Math.abs(first-this.seen)>240) return false;
        const earlier=this.reports.get(prior+1)-this.reports.get(prior);
        const half=this.period/2;
        return Math.abs(earlier-half)<=half/3 && Math.abs(this.pickup-first-half)<=300;
    }

    forecast(now,current) {
        if (now-this.voice>800 || this.voice>now+100) return null;
        if (this.answeringPickup(now,current)) return current+1;
        const at=this.boundary(current);
        if (now<at) return null;
        if (at===this.repriseBoundary(current)) {
            // Continuous backing activity and a lone late vowel are
            // insufficient. Require a fresh attack near the expected cue.
            return now-at<=450 && this.voice>=at-220 && this.pickup>=at-850 &&
                this.pickup>this.reports.get(current) ? current+1 : null;
        }
        if (at===this.regroupedBoundary(current) && now<=this.voiceDeadline(current,at))
            return current+1;
        if (at===this.verseBoundary(current))
            return now-at<=350 && this.voice>=at-320 ? current+1 : null;
        if (now-this.voice>560) return null;
        // A corroborated repeating pattern can cross a brief breath
        // between two attacks. A break into silence still stops it.
        if (now-at<=180 && at===this.patternBoundary(current)) return current+1;
        if (now-this.voice>450) return null;
        // For slower phrases don't carry a final vowel over a break. A
        // fresh pickup may arrive just outside the normal prediction
        // window. Keep this exception local to the original measured run.
        const slow=this.recent.has(current) ? at-this.recent.get(current)>1000 :
            at-(this.reports.get(current) ?? this.seen)>1000;
        const change=slow && this.lengths[current+1]>=1.75*this.lengths[current];
        const resumed=this.pickup>=at-200 && now-this.pickup<=350 &&
            this.pickup-at<=(change ? 1200 : this.grace(current,at));
        // A substantially longer line often starts a different section.
        // Don't extrapolate the short run into it on a trailing vowel.
        if (change && !resumed) return null;
        if ((now-at>450 && !resumed) ||
            ((slow || !this.recent.has(current)) && this.voice<at-200)) return null;
        // A long projected phrase may have started late. Don't run
        // through a second one without words or a fresh vocal entrance.
        if (slow && this.cursor===current && !this.recent.has(current) &&
            this.heard<current && this.pickup<=this.seen && !resumed) return null;
        return current+1;
    }

    // A cursor report can arrive after a replay cue. Keep late evidence
    // for future seeks, without letting it drag the highlight backwards.
    accept(index,now) {
        if (this.cursor!=null && index<this.cursor && now-this.seen<3000) return false;
        if (this.times.get(index)>now+80) return false;
        if (this.cursor===index && (this.expired || now>=this.expiry())) return false;
        if (this.cursor!==index) {
            this.cursor=index;
            this.seen=now;
            this.expired=false;
        }
        return true;
    }

    expiry() {
        // Activity can extend a held vowel, not keep a stale line lit
        // through an instrumental break or unrelated speech.
        const due=this.boundary(this.cursor);
        // Keep the marker through the next normal reporting window when
        // there is a measured beat and recent voice. Do not prolong a line
        // on the strength of an old forecast alone.
        const inPhrase=this.voice>=this.seen-450 && (Number.isFinite(due) ||
            (this.heard===this.cursor && this.reports.has(this.cursor-1)));
        const hold=inPhrase ? Math.min(due+this.grace(this.cursor,due),this.voice+1750) : this.seen+1000;
        const next=this.times.get(this.cursor+1);
        const replay=next>this.seen && next-this.seen<=2600 ? next : -Infinity;
        const horizon=Number.isFinite(due) && due===this.verseBoundary(this.cursor)
            ? Math.max(this.seen+2800,due+350) : this.seen+2800;
        return Math.min(horizon,Math.max(replay,hold,this.seen+1000,this.voice+860));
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
        for (const [i,t] of this.hints) {
            if (this.times.has(i) || t-this.times.get(i-1)<240 || this.times.get(i+1)-t<240) continue;
            if (ms<t) next=Math.min(next,t);
            else if (ms-t<1200 && (current===null || i>current)) current=i;
        }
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
