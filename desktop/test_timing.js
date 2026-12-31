// gjs -m desktop/test_timing.js. No player, audio stream or network required.
import GLib from 'gi://GLib';
import {alignCue,checkedPosition,handoff,PlaybackSync,TimingCheck,vocalEvent} from './tubes@local/playbackSync.js';
import {LyricSource,recording} from './tubes@local/lyricSource.js';

function expect(actual,expected,message) {
    if (actual!==expected)
        throw new Error(message+' expected '+expected+', got '+actual);
}

const lines=['A lamp on the table','Books in a box','Another room','The same words',
    'The same words!','OK',''].map((text,i)=>({text,time:18000+i*2000}));
// Silent buffering without an MPRIS seek can advance across several dense
// cues. Ignore stale samples, but correct a reliable position in both directions.
expect(checkedPosition(6510000,2000000,7.14,.02,1),6.52,'correct for buffering and transit time');
expect(checkedPosition(9100000,2000000,8.25,0,1),9.1,'catch an unannounced forward jump');
expect(checkedPosition(6510000,2000000,6.55,.02,1),null,'avoid clock jitter');
expect(checkedPosition(0,2000000,7.14,.02,1),null,'unsupported position');
expect(checkedPosition(6510000,6510000,7.14,.02,1),null,'cached position');
expect(checkedPosition(6000000,2000000,6.84,.02,1),null,'coarse seconds');
expect(checkedPosition(6510000,2000000,7.14,.75,1),null,'stale response');
expect(checkedPosition(6400000,6200000,6.5,.005,1),null,'do not rewind a 100 ms browser step');
expect(checkedPosition(6600000,6400000,6.5,.005,1),null,'do not jump forward a browser step');
const fast=lines.slice(0,3), times=[2200,2450,2780];
const adjusted=alignCue(fast,times,1,1.5);
expect(adjusted[0].time,1250,'move previous cue by same amount');
expect(adjusted[1].time,1500,'selected cue starts now');
expect(adjusted[2].time,1830,'preserve next rapid cue');
expect(times[0],2200,'do not edit source timings');
expect(alignCue(fast,[null,null,null],1,2),null,'no fabricated cadence');
expect(alignCue(lines,lines.map(l=>l.time),6,2),null,'ignore silent marker');
const schedule=delta=>Array.from({length:10},(_,i)=>({time:2000+1100*i+delta}));
const behind=handoff(schedule(1400),3,5600);
expect(behind.index,3,'no backwards flash during positive correction');
expect(behind.until,6700,'retain row until its corrected start');
const ahead=handoff(schedule(-1400),3,6200);
expect(ahead.deadlines.join(','),'6200,6650','show both overdue lines in sequence');
expect(ahead.until,7100,'return to natural deadlines');
const denseRows=Array.from({length:14},(_,i)=>({time:2000+400*i}));
// Replaying five obsolete cues here took a full second after calibration.
expect(handoff(denseRows,1,3800),null,'immediately recover the current fast phrase');
expect(handoff(denseRows,8,3800),null,'never hold an advanced row over multiple fast phrases');
const blink=handoff(denseRows,8,3963,42);
expect(blink.index,8,'avoid a 37 ms flash when retiming just before a cue');
expect(blink.deadlines[0],4000,'wake at the actual next cue');
expect(blink.until,4000,'release the old highlight at the real cue');
expect(handoff(denseRows,-1,3963,42).until,4000,'avoid flashing the first match after a late intro');
expect(handoff(denseRows,-1,1970,42),null,'let an on-time intro light normally');
expect(handoff(denseRows,8,3963,0),null,'no deferred switch with animation off');
expect(handoff(denseRows,8,3900,42),null,'a full fade fits before the next cue');
const denseStep=handoff(denseRows,1,3180);
expect(denseStep.deadlines.join(','),'3180,3380','preserve one neighboring transition');
expect(denseStep.until,3580,'recover at the next natural cue');
expect(handoff(denseRows,1,3590),null,'no cascade through three stale cues');
expect(handoff(schedule(0),3,5800),null,'normal schedule');
expect(handoff(schedule(4200),3,5800),null,'a large edit needs an immediate re-anchor');
expect(handoff(schedule(-4200),3,5800),null,'never race through a skipped verse');
expect(handoff(schedule(-1400),-1,6200),null,'no prior highlight');

const chorusRows=['Long green curtains','Windows wide open','Long green curtains','Windows wide open']
    .map((text,i)=>({text,time:[70000,73500,160000,163500][i]}));
const chorus=new TimingCheck(chorusRows);
expect(chorus.probeLines(65000)[2].text,'','exclude unreachable later repeat');
expect(chorus.probeLines(149000)[0].text,'','exclude unreachable earlier repeat');
expect(chorus.probeLines(65000)[1].text,chorusRows[1].text,'retain row indices');
expect(chorus.probeLines(149000)[2].text,chorusRows[2].text,'retain original text');
expect(chorus.observe(0,70750),undefined,'one repeated line cannot establish timing');
expect(chorus.observe(1,74250),750,'two disambiguated lines agree');
expect(new TimingCheck(chorusRows,chorusRows.map(x=>x.time)).cues.size,0,
    'unknown edition cannot disambiguate chorus by proximity');
const nearby=new TimingCheck(chorusRows.map((r,i)=>({...r,time:1000*i})));
expect(nearby.cues.size,0,'keep adjacent refrains ambiguous');

let failures=0;
const worker=new PlaybackSync(()=>{},()=>failures++);
const selected={seekRevision:1};
worker.entry=selected;
worker.seekRevision=1;
worker.base=0;
const shortSeek={selected,position:GLib.get_monotonic_time()/1e6+.25};
expect(worker.moved(shortSeek),false,'a small clock adjustment preserves measurements');
selected.seekRevision++;
expect(worker.moved(shortSeek),true,'explicit 250 ms seek discards in-flight evidence');
worker.entry={};
worker.lines=lines;
worker.disconnect();
expect(worker.entry,null,'release failed player');
expect(worker.lines,null,'same cues can restart');
worker.stop();
expect(failures,1,'intentional close never retries');
const check=new TimingCheck(lines);
const late=new TimingCheck(lines);
expect(late.confirmationMs(19000),0,'no extra listening without evidence');
late.observe(0,18700);
expect(late.confirmationMs(19000),4100,'cover a second start across the window boundary');
expect(late.confirmationMs(30000),0,'never extend an expired match');
late.observe(1,20700);
expect(late.confirmationMs(21000),0,'no extra time after agreement');
const gap=new TimingCheck(lines.slice(0,2),[1200,21000]);
gap.observe(0,1250);
expect(gap.confirmationMs(1400),0,'no open-ended check across long gaps');
expect(check.delay(0),0,'catch a version that skips the original intro');
const longIntro=new TimingCheck(lines.map(l=>({...l,time:l.time+25000})));
expect(longIntro.delay(0),13000,'skip a long intro outside the correction range');
// A short pickup followed by a noisy verse. The first trustworthy match
// arrives after the old window would have closed, the next near the refrain.
const openingTimes=[20440,22900,24860,26580,29010,30990,32750,33610,35130,37620,41980];
for (const offset of [-1400,1400]) {
    const pickup=new TimingCheck(openingTimes.map((t,i)=>({
        text:i ? 'Opening phrase '+String.fromCharCode(97+i) : 'Bright',time:t+offset,
    })));
    for (const position of [0,17000]) {
        const window=pickup.windowMs(position);
        expect(position+window>=38800,true,'cover both delayed matches for a short pickup');
        expect(window<=42000,true,'bounded initial check');
    }
    expect(pickup.observe(6,32777),undefined,'one phrase cannot move the sheet');
    expect(pickup.observe(9,37642),25-offset,'recover early and late intro shifts');
    expect(pickup.timeline[10].time,42005,'move the next cue before its delivery');
    pickup.finish(38800,true);
    expect(pickup.windowMs(39000),18000,'no extended recheck after calibration');
}
const boundary=new TimingCheck(openingTimes.map((t,i)=>({
    text:i ? 'Distinct phrase '+String.fromCharCode(97+i) : 'Bright',time:t-4500,
})));
boundary.observe(6,32780);
boundary.observe(6,32777);
const cutoff=boundary.windowMs(0);
const grace=boundary.confirmationMs(cutoff);
expect(cutoff+grace>=38800 && grace<=8400,true,'a missed intervening cue cannot end a stable check early');
expect(check.delay(15000),0,'allow for an early entrance');
expect(check.delay(55000),null,'skip unidentifiable phrases');
expect(check.observe(0),undefined,'ignore unmeasured matches');
expect(check.observe(0,18700),undefined,'one observation');
expect(check.observe(0,18720),undefined,'same phrase twice');
expect(check.observe(3,24720),undefined,'repeated chorus');
expect(check.observe(5,28720),undefined,'short phrase');
expect(check.observe(2,22010),undefined,'different offset');
expect(check.observe(1,20760),740,'two agreeing starts');
const rapidPhrases=['Try a little sugar instead','She ran upstairs to get some water','Now the room is quiet']
    .map((text,i)=>({text,time:3000+850*i}));
const rapid=new TimingCheck(rapidPhrases);
expect(rapid.observe(0,5837),undefined,'one fast phrase is insufficient');
expect(rapid.observe(1,6648),2818,'tight independent votes on two long fast phrases');
expect(rapid.timeline[2].time,7518,'next phrase scheduled before it starts');
const disagreement=new TimingCheck(rapidPhrases);
disagreement.observe(0,5850);
expect(disagreement.observe(1,6800),undefined,'close votes need tighter agreement');
const brief=new TimingCheck(lines.slice(1,3),[1100,1850]);
brief.observe(0,1700);
expect(brief.observe(1,2450),undefined,'short words cannot bypass spacing guard');
const rapidRows=['Empty shelves','Turn the knob','Small bottle','Broken clock','Warm colors',
    'Look outside','Green suitcase','Window seat','Yellow street','Morning light',
    'Lunch at noon','Book of poems','Orange door','Paper airplane','Summer day']
    .map((text,i)=>({text,time:1300+650*i}));
const rush=new TimingCheck(rapidRows);
expect(rush.observe(0,1700),undefined,'short line alone');
expect(rush.observe(1,2350),undefined,'short pair requires independent repeat evidence');
expect(rush.observe(0,1700),400,'stable fast pair calibrates');
expect(rush.timeline[2].time,3000,'next short phrase is scheduled in advance');
rush.finish(2600,true);
expect(rush.delay(2600),4000,'recheck during fast verse');
expect(rush.delay(6600),0,'rest expires before the end of the rapid section');
const uncertainFast=new TimingCheck(rapidRows,rapidRows.map(l=>l.time));
uncertainFast.observe(0,1700);
uncertainFast.observe(0,1701);
expect(uncertainFast.observe(1,2350),undefined,'unknown edition needs more evidence');
const disputed=new TimingCheck(rapidRows);
disputed.observe(0,1700);
disputed.observe(0,1701);
expect(disputed.observe(1,2450),undefined,'reject 100 ms disagreement on a short pair');
const sameOpening=new TimingCheck(rapidRows.map(l=>({...l,text:'A repeated '+l.text})));
sameOpening.observe(0,1700);
sameOpening.observe(0,1701);
expect(sameOpening.observe(1,2350),undefined,'shared opening cannot calibrate a short pair');
const onlyTwo=new TimingCheck(rapidRows.slice(0,2));
expect(onlyTwo.delay(0),0,'two usable final phrases can start a check');
const packet={line:2,start:2800,anchor:[1,1730]};
const vocal=vocalEvent(packet,4,-.025,4);
expect(vocal.index,2,'preceding measurement never moves cursor back');
expect(vocal.start,2775,'current line uses player clock');
expect(vocal.anchor.join(','),'1,1705','earlier line uses the same clock');
expect(vocalEvent(packet,4,.45,4),null,'discard entire packet across a seek');
for (const anchor of [[2,1730],[3,1750],[-1,2200],[1,-5],[1,9100],[1,null],{}])
    expect(vocalEvent({...packet,anchor},4,0,4).anchor,null,'discard invalid prior onset');
const fragment={peaks:[[0,18550,8]]};
expect(vocalEvent(fragment,4,-.05,19).peaks[0].join(','),'0,18500,8','peak clock correction');
expect(vocalEvent(fragment,4,.45,19),null,'discard peak after seek');
for (const peaks of [[],[[0,-1,8]],[[1,2000,5]],[[1,2000,20]],[[1,2000]],[[4,2000,8]],[[1,9000,9]]])
    expect(vocalEvent({peaks},4,0,4),null,'invalid peak packet');
const fragments=new TimingCheck(lines);
fragments.observePeaks([[0,18750,6]]);
expect(fragments.observePeaks([[0,18730,8]]),undefined,'repeated partial still needs a second line');
expect(fragments.observePeaks([[1,20700,9]]),715,'two overlapping fragments and another opening');
expect(fragments.observePeaks([[2,21500,10]]),undefined,'never recalibrate using weaker evidence');
// Fragments arrive ranked by confidence, not necessarily in lyric order.
const delayedPrefix=new TimingCheck(lines);
delayedPrefix.observePeaks([[0,18740,10]]);
delayedPrefix.observePeaks([[1,20710,9]]);
expect(delayedPrefix.observePeaks([[0,18730,10]]),720,'late confirmation of the earlier onset');
const reversedPacket=new TimingCheck(lines);
reversedPacket.observePeaks([[0,18740,10]]);
expect(reversedPacket.observePeaks([[1,20710,9],[0,18730,10]]),720,'packet order is immaterial');
const duplicatePeak=new TimingCheck(lines);
expect(duplicatePeak.observePeaks([[0,18740,10],[0,18740,10],[1,20710,9]]),undefined,
    'two readings in the same packet are not independent observations');
const stalePrefix=new TimingCheck(lines);
stalePrefix.observePeaks([[0,18740,10]]);
stalePrefix.observePeaks([[0,18730,10]]);
expect(stalePrefix.observePeaks([[1,20710,9],[0,18740,10],[2,18770,9]]),undefined,
    'a contested onset in the same packet invalidates the stale fragment before locking');
const stray=new TimingCheck(lines);
stray.observe(0,18700);
stray.observe(0,18710);
expect(stray.observe(0,19500),undefined,'a stray reading cannot calibrate by itself');
expect(stray.observePeaks([[1,20710,10]]),undefined,'a fragment cannot break an onset tie');
expect(stray.observe(1,20710),710,'the next full phrase confirms the repeated start');
const uncertainStray=new TimingCheck(lines);
for (const t of [18700,18710,19500]) uncertainStray.observe(0,t);
expect(uncertainStray.observe(1,20800),undefined,'a disputed onset needs tighter agreement');
const corrected=new TimingCheck(lines);
for (const t of [18700,18710,19500,19510]) corrected.observe(0,t);
expect(corrected.observe(1,21510),1510,'a genuine repeated correction replaces the older start');
// Full line and partial opening events can arrive in either order.
const firstFull=new TimingCheck(lines);
firstFull.observe(0,18700);
firstFull.observe(0,18710);
expect(firstFull.observePeaks([[1,20730,8]]),720,'stable line supports another opening');
const firstPeak=new TimingCheck(lines);
firstPeak.observePeaks([[1,20730,8]]);
firstPeak.observePeaks([[1,20710,9]]);
expect(firstPeak.observe(0,18700),705,'stable opening supports a different line');
const alternate=new TimingCheck(lines,lines.map(l=>l.time));
alternate.observe(0,18700);
alternate.observe(0,18700);
expect(alternate.observePeaks([[1,20700,9]]),undefined,'fragments cannot time a different edition');
const weak=new TimingCheck(lines);
weak.observe(0,18700);
expect(weak.observePeaks([[1,20700,8]]),undefined,'one reading per line is insufficient');
weak.observePeaks([[1,20700,9],[2,20720,8]]);
expect(weak.observe(0,18710),undefined,'discard a contested opening');
expect(weak.observePeaks([[0,18710,9]]),undefined,'one phrase cannot corroborate itself');
expect(weak.observePeaks([[1,20700,7]]),undefined,'short fragment');
expect(weak.observePeaks([[1,20900,9]]),undefined,'inconsistent offset');
// A coherent, repeated long opening can support a full onset even for
// offsets over two seconds. Fragments alone must stay in the near window.
for (const shift of [-3800,3800]) {
    const large=new TimingCheck(lines);
    large.observePeaks([[1,20000+shift,11]]);
    large.observePeaks([[1,20010+shift,12]]);
    expect(large.observe(0,18000+shift),undefined,'large correction requires repeated full evidence');
    expect(large.observe(0,18010+shift),shift+10,'strong support for larger intro correction');
}
const conflict=new TimingCheck(lines);
conflict.observe(2,21400);
conflict.observe(0,18900);
conflict.observe(0,18910);
expect(conflict.observePeaks([[1,20920,10]]),undefined,'a lone fragment cannot overrule a conflict');
expect(conflict.observePeaks([[1,20910,10]]),910,'recover a majority despite one outlier');
const unsupported=new TimingCheck(lines);
unsupported.observePeaks([[0,21500,12]]);
unsupported.observePeaks([[0,21500,12]]);
unsupported.observePeaks([[1,23500,12]]);
expect(unsupported.observePeaks([[1,23500,12]]),undefined,'large partial-only shift rejected');
weak.finish(22000,false);
expect(weak.observe(0,18900),undefined,'never combine evidence across checks');
expect(fragments.timeline[2].time,22715,'correct following line');
for (const [reason,rows] of [
    ['neither fragment repeats',[[0,18730,8],[1,20700,9]]],
    ['offsets conflict',[[0,18730,8],[0,18710,9],[1,20900,9]]],
    ['outside reference window',[[0,20400,8],[0,20400,9],[1,22400,9]]],
    ['weak evidence',[[0,18730,7],[0,18730,6],[1,20730,9]]],
]) {
    const c=new TimingCheck(lines);
    for (const row of rows) c.observePeaks([row]);
    expect(c.timeline,undefined,reason);
}
const competing=new TimingCheck(lines);
competing.observePeaks([[0,19000,9],[1,19020,8]]);
competing.observePeaks([[0,19000,8]]);
competing.observePeaks([[1,21000,8]]);
expect(competing.timeline,undefined,'ambiguous phrase cannot count as repeated');
competing.finish(22000,false);
expect(competing.peaks.size,0,'no partial votes across listening windows');
const shortVerse=['A cupboard by the hall','Close the window','Water the fern','']
    .map((text,i)=>({text,time:[1800,3000,4070,5400][i]}));
const verse=new TimingCheck(shortVerse);
expect(verse.observe(0,200),undefined,'early first line cannot move the song');
expect(verse.observe(0,210),undefined,'a repeated vote is still just one line');
expect(verse.observe(...vocal.anchor),undefined,'early outlier blocks a bad pair');
expect(verse.observe(vocal.index,vocal.start),-1295,'recover two matching rapid lines');
expect(verse.timeline[0].time,210,'retain stable local start for rewind');
expect(verse.timeline[3].time,4105,'carry silence with the recording, never the outlier');
expect(shortVerse[0].time,1800,'a later playback keeps the unmodified cues');
const uncertain=new TimingCheck(shortVerse);
const pickup=new TimingCheck(shortVerse);
pickup.started=true;
pickup.observe(0,1470);
pickup.observe(0,1475);
expect(pickup.preview(2100),null,'an isolated pickup error must not move later rows');
const guide=new TimingCheck(shortVerse);
guide.started=true;
expect(guide.heardOpening(0,850),true,'show a recognized first phrase during the lead-in');
expect(guide.heardOpening(1,850),false,'no skipping to a later phrase on one reading');
expect(guide.heardOpening(0,1810),false,'use the actual clock once the intro ends');
expect(guide.observed.size,0,'recognition alone is never a vote');
const pickupHint=new TimingCheck(shortVerse);
pickupHint.started=true;
pickupHint.observePeaks([[0,205,11]]);
expect(pickupHint.heardOpening(undefined,810),false,'one fragment leaves the intro empty');
pickupHint.observePeaks([[0,203,11]]);
expect(pickupHint.heardOpening(undefined,820),true,'repeated distinct opening may light its own row');
expect(pickupHint.heardOpening(undefined,1750),false,'discard a stale lead-in hint');
expect(pickupHint.preview(820),null,'never project a second line from a partial opening');
expect(pickupHint.observed.size,0,'a lead-in hint cannot vote on the recording clock');
const refrainHint=new TimingCheck(shortVerse.concat({text:'A cupboard by the door',time:6300}));
refrainHint.started=true;
refrainHint.observePeaks([[0,205,11]]);
refrainHint.observePeaks([[0,203,11]]);
expect(refrainHint.heardOpening(undefined,820),false,'a shared refrain cannot start a preview');
const farOpening=new TimingCheck(lines);
farOpening.started=true;
expect(farOpening.heardOpening(0,850),false,'ignore a distant opening');
guide.observe(0,200);
expect(guide.preview(700),null,'an isolated reading cannot move the marker');
guide.observe(0,205);
expect(guide.preview(850).shift,-1595,'repeated full phrase can guide the marker');
expect(guide.timeline,undefined,'display hints do not change seek targets');
guide.observe(1,1700);
expect(guide.preview(3500).shift,-1300,'second supporting phrase outlives the first');
expect(guide.preview(4900),null,'stop predicting without fresh evidence');
guide.finish(5500,false);
expect(guide.preview(2400),null,'discard unfinished preview on close');
const disputedGuide=new TimingCheck(shortVerse);
disputedGuide.started=true;
disputedGuide.observe(0,200);
disputedGuide.observe(0,200);
disputedGuide.observe(1,2650);
expect(disputedGuide.preview(2800),null,'stop predicting on conflicting evidence');
const relativeGuide=new TimingCheck(shortVerse,shortVerse.map(l=>l.time));
relativeGuide.started=true;
expect(relativeGuide.heardOpening(0,900),false,'no lead-in shortcut on an unknown edition');
relativeGuide.observe(0,200);
relativeGuide.observe(0,200);
expect(relativeGuide.preview(900),null,'an unconfirmed edition cannot preview');
uncertain.observe(0,215);
uncertain.finish(900,false);
uncertain.observe(0,210);
uncertain.observe(1,1705);
uncertain.observe(2,2775);
expect(uncertain.timeline[0].time,505,'never pool onset stability across checks');
const reordered=new TimingCheck(shortVerse,[2000,2190,3260,4300]);
reordered.observe(0,2300);
reordered.observe(0,2310);
reordered.observe(1,2190);
reordered.observe(2,3260);
expect(reordered.timeline[0].time,2000,'local timing cannot reorder lines');
const early=new TimingCheck(lines);
expect(early.observe(0,17000),undefined,'single early start');
expect(early.observe(1,19080),-960,'two early starts');
const noisy=new TimingCheck(lines);
expect(noisy.observe(0,49000),undefined,'ignore out-of-range offsets');
expect(noisy.observe(1,19960),undefined,'first valid sample');
expect(noisy.observe(2,22030),0,'ignore small jitter');
for (const shift of [-100,80]) {
    const precise=new TimingCheck(lines);
    precise.observe(0,18000+shift-10);
    expect(precise.observe(1,20000+shift+10),shift,'resolve repeatable sub-120 ms offsets');
}
expect(lines[0].time,18000,'preserve cache');

// Same words, different intro, gradual drift and a cut in a later verse.
const reference=[10000,12000,40000,42000,70000,72000,100000,102000,130000,132000];
const words=Array.from('abcdefghij',letter=>({text:'Test phrase '+letter,time:null}));
// A clean intro can be followed by a different edit. Exercise the same
// worker lifecycle as the drawer, including anchors from overlapping reads.
const edits=new TimingCheck(words.map((line,i)=>({...line,time:1000+i*2200})));
edits.beginWindow(0);
edits.observe(0,1510);
expect(edits.observe(1,3720),515,'apply the first measurement immediately');
expect(edits.verifyFurther(),true,'verify beyond the opening pair');
edits.observe(1,3720);
expect(edits.observed.size,0,'the last opening cannot vote again');
edits.observe(2,5400);
expect(edits.preview(5800),null,'a single report cannot shift the marker');
edits.observe(2,5400);
expect(edits.preview(5900).shift,-515,'display correction is relative to the calibrated clock');
expect(edits.heardNext(4,2,9100),false,'a single cursor cannot skip a row');
expect(edits.heardNext(3,2,7700),true,'a late cue can catch up to the adjacent recognized phrase');
expect(edits.preview(9700).shift,-515,'a new row can support the next display boundary');
expect(edits.preview(10200),null,'support from words alone expires');
expect(edits.observed.size,1,'a cursor cannot vote as a measured onset');
expect(edits.timeline[2].time,5915,'a provisional marker does not move seek targets');
expect(edits.observe(3,7600),0,'recover the edited verse');
expect(edits.verifyFurther(),false,'rest after independent verification');
edits.finish(8200,true);
expect(edits.timeline[1].time,3715,'keep the opening on rewind');
expect(edits.timeline[4].time,9800,'correct subsequent lines without waiting for cooldown');
edits.beginWindow(0);
edits.observe(0,1510);
expect(edits.observed.size,1,'a new playback window releases the old fence');

// Late-recognized words and an edit just beyond the preview deadline.
const crossingEdit=new TimingCheck([0,1500,3600,5100,7000,9000].map((time,i)=>({...words[i],time})));
crossingEdit.beginWindow(0);
crossingEdit.observe(0,0);
crossingEdit.observe(1,1500);
expect(crossingEdit.verifyFurther(),true,'listen after the verified pair');
crossingEdit.observe(2,3000);
crossingEdit.observe(2,3000);
expect(crossingEdit.preview(6410),null,'ordinary preview expires without support');
crossingEdit.observe(2,3000);
expect(crossingEdit.preview(6410).shift,-600,'sustain a repeated full onset through the next boundary');
expect(crossingEdit.preview(7000),null,'release the display to the original cue');
expect(crossingEdit.timeline[4].time,7000,'display evidence never changes seek targets');
crossingEdit.observe(2,3500);
expect(crossingEdit.preview(6410),null,'a conflicting reading revokes the preview');
const legato=new TimingCheck([900,2400,4700].map((time,i)=>({...words[i],time})));
legato.beginWindow(0);
legato.observe(0,100);
legato.observe(0,100);
legato.heardNext(1,1,3100);
expect(legato.preview(4000).shift,-800,'recognition near the end of the line supports the next cue');

const sparseIntro=new TimingCheck([18000,20000,49000,51000,80000,82000].map((time,i)=>
    ({...words[i],time})));
expect(sparseIntro.windowMs(0)>=38000,true,'cover an isolated pair sixteen seconds late');
sparseIntro.beginWindow(0);
sparseIntro.observe(0,34000);
sparseIntro.observe(1,36000);
expect(sparseIntro.verifyFurther(),false,'no verification wait into a long rest');
expect(sparseIntro.restAfter(1)<41000,true,'release a stale marker during a long instrumental');
expect(sparseIntro.restAfter(0),Infinity,'sustain the line across a normal interval');
expect(sparseIntro.restAfter(5),Infinity,'no invented end for the final line');
expect(sparseIntro.restAfter(5,160000)<106000,true,'release the final row before a long instrumental outro');
expect(sparseIntro.restAfter(5,100000),Infinity,'keep the final line when the ending is close');

const localError=new TimingCheck(words.map((line,i)=>({...line,time:1000+i*2200})));
localError.observe(2,5900);
localError.observe(2,5910);
localError.observe(1,3200);
localError.observe(3,7600);
expect(localError.timeline[2].time,5910,'repeatable local half-second error');
expect(localError.timeline[4].time,9800,'keep local changes local');
// Cache hits can reuse an established measurement only within the same
// playback. A second player can have the same title, duration and track ID.
const reader={track:{session:{}}};
const reopen=(rows=words)=>LyricSource.prototype.timing.call(reader,{lines:rows,relative:reference});
const partial=reopen();
partial.observe(0,10700);
const confirmed=reopen();
expect(confirmed.observe(1,12700),undefined,'do not combine votes across opens');
expect(confirmed.observe(0,10700),700,'confirm both votes in a single window');
confirmed.finish(13400,true);
confirmed.started=true;
confirmed.observe(2,41000);
const reopened=reopen();
expect(reopened.timeline[2].time,40700,'reopening preserves the measured seek target');
expect(reopened.started,false,'no phantom worker after closing');
expect(reopened.observed.size,0,'clear incomplete live measurements');
expect(reopened.delay(13400),22300,'rest until five seconds before the corrected next verse');
reader.track.session={};
expect(reopen().timeline,undefined,'do not share timestamps across players or replays');
const measured=reopen();
measured.observe(0,10700);
measured.observe(1,12700);
expect(reopen(words.slice()).timeline,undefined,'reloaded lyric rows require new evidence');
const variant=new TimingCheck(words,reference);
const extraIntro=new TimingCheck(words,reference,8000);
expect(extraIntro.windowMs(0),24000,'do not stop listening at the later vocal entrance');
expect(extraIntro.project(10000),10000,'duration alone cannot shift a line');
expect(longIntro.windowMs(13000),42000,'limit even a very long opening check');
expect(extraIntro.windowMs(50000),18000,'opening the reader halfway through keeps the short check');
expect(variant.observe(0,18000),undefined,'never trust one vocal');
expect(variant.timeline,undefined,'only measured lines before confirmation');
expect(variant.observe(1,20000),8000,'recognize a longer intro');
expect(variant.timeline[2].time,48000,'next verse ready in advance');
variant.finish(21300,true);
expect(variant.windowMs(43300),18000,'later windows stay bounded');
expect(variant.delay(22300),21000,'worker rests between measurements');
expect(variant.delay(1000),12000,'skip the already measured part of the intro');
expect(variant.delay(15000),0,'backward seek near a vocal can recheck');
expect(variant.observe(2,48300),undefined,'new window needs two votes');
expect(variant.observe(3,50300),8300,'adapt to drift');
expect(variant.project(26000),34150,'interpolate through the earlier verse');
expect(variant.project(51000),59390,'predict gradual drift');
expect(variant.project(12000),20000,'later drift leaves confirmed first verse in place');
expect(variant.project(40000),48300,'preserve the next measured start');
expect(variant.project(11000),19000,'preserve the intro on rewind');
variant.finish(51300,true);
expect(variant.observe(4,72000),undefined,'one new line cannot move the chorus');
expect(variant.observe(5,74000),2000,'resynchronize after an edit');
expect(variant.project(101000),103000,'a jump is not a tempo change');
expect(variant.project(41000),49300,'prior section remains available for seeking');
expect(variant.project(42000),50300,'a cut does not move a measured endpoint');
expect(variant.timeline.every((l,i,a)=>!i || l.time>a[i-1].time),true,'strictly ordered');
expect(words.every(l=>l.time===null),true,'never retime the shared input');
const cut=new TimingCheck(words,reference);
expect(cut.observe(0,1000),undefined,'one early entrance');
expect(cut.observe(1,3000),-9000,'recording skips nine seconds');
cut.finish(4000,true);
cut.observe(2,41000);
cut.finish(42000,false);
expect(cut.observe(3,43000),undefined,'never combine votes across listening windows');
expect(cut.project(43000),34000,'failed probe preserves prior alignment');

const sparse=new TimingCheck(words,reference);
sparse.observe(0,12000);
sparse.observe(1,17000);
expect(sparse.observe(2,40300),undefined,'old measurements cannot select a later verse');
expect(sparse.observe(3,42300),300,'two recent matches recover from a noisy opening');
sparse.finish(43000,true);
sparse.observe(4,70390);
expect(sparse.observe(5,72560),300,'inconsistent small shifts cannot accumulate into tempo drift');
expect(sparse.project(100000),100300,'keep the last reliable correction');

const track=recording({name:'org.mpris.MediaPlayer2.brave.test',hasTitle:true,
    title:'Desk',artist:'Reader',album:'Study',length:60.418});
expect(track.request.duration,60.418,'preserve player precision');
const active=new Set(['lyrics-model','lyrics-brave-output','lyrics-check-timing']);
let current;
const source={track,workerAvailable:true,settings:{get_boolean:key=>active.has(key)},onChange:data=>current=data};
const timed={synced:true,lines};
const deliver=data=>LyricSource.prototype.deliver.call(source,track,data);
source.workerAvailable=false;
active.delete('lyrics-check-timing');
deliver(timed);
expect(current,timed,'keep supplied timing without the CPU worker');
active.add('lyrics-check-timing');
expect(LyricSource.prototype.allowRelative.call(source,track),false,'no relative cues without the worker');
source.workerAvailable=true;
deliver(timed);
expect(current.lines,lines,'start with the timeline immediately');
expect(current.live,true,'check approved playback');
deliver({synced:false,lines:words,relative:reference});
expect(current.synced,false,'variant timing never visible until confirmed');
expect(current.relative,reference,'keep spacing for authorized correction');
expect(current.live,true,'measure a different recording');
deliver({synced:false,lines:[{text:'Paper box',time:null}]});
expect(current.live,true,'keep listening when no cues exist');
expect(current.synced,false,'never invent a time');
active.delete('lyrics-check-timing');
deliver({synced:false,lines:words,relative:reference});
expect(current.relative,null,'audio-only mode discards relative cues too');
deliver(timed);
expect(current.live,true,'keep audio-only mode');
expect(current.lines.every(line=>line.time===null),true,'no borrowed cues in audio-only mode');
active.delete('lyrics-brave-output');
deliver(timed);
expect(current,timed,'revoking access restores the original timeline');
active.add('lyrics-brave-output');
active.add('lyrics-check-timing');
active.delete('lyrics-model');
deliver(timed);
expect(current,timed,'model disabled');
// Switching the permission or mode cannot reuse a result from another lookup
// mode, even if the same title and album are still cached.
const lookup=Object.create(LyricSource.prototype);
Object.assign(lookup,{workerAvailable:true,settings:source.settings,watch(){},onChange:data=>current=data,
    cache:new Map([[track.key,{relative:true,until:Infinity,data:timed}]])});
lookup.load(track);
expect(current.status,'loading','ignore cached result from live mode');
lookup.stop();
active.add('lyrics-model');
lookup.load(track);
expect(current.lines,lines,'reuse cache only with matching settings');
lookup.load(track,true);
expect(lookup.cache.has(track.key),false,'forced reload forgets the saved timeline immediately');
lookup.stop();
// An unexpired sheet may retain an automatic correction for its exact
// recording and player process. Queue identity alone is not sufficient.
const hooks=new Map();
const replay=new LyricSource({
    config:{get_boolean:key=>active.has(key),connect:(key,fn)=>hooks.set(key,fn)},
    dir:{get_child:()=>({get_path:()=>'/unused'})},
},()=>{});
replay.workerAvailable=true;
const playerTrack={...track,owner:':1.84',trackId:'/track/4',session:{}};
const item={data:timed,relative:true,until:Infinity};
replay.cache.set(track.key,item);
replay.track=playerTrack;
const remember=replay.timing(timed);
remember.observe(0,19400);
remember.observe(1,21400);
replay.rememberTiming(remember);
remember.finish(22000,true);
const replayCheck=(changes={},sheet=timed)=>{
    replay.track={...playerTrack,session:{},...changes};
    return replay.timing(sheet);
};
for (const change of [{player:'org.mpris.MediaPlayer2.spotify'},{owner:':1.99'},
    {trackId:'/track/5'},{key:'another edition'},{audio:'/local.ogg'}])
    expect(replayCheck(change).timeline,undefined,'recording identity changed');
expect(replayCheck({}, {...timed,lines:lines.slice()}).timeline,undefined,'replaced sheet');
item.until=0;
expect(replayCheck().timeline,undefined,'expired sheet');
item.until=Infinity;
const restart=replayCheck();
expect(restart.timeline[2].time,23400,'correct from the beginning of replay');
expect(restart.observed.size,0,'never reuse votes');
expect(restart.delay(19000),0,'fresh check on a replay');
restart.observe(0,18000);
expect(restart.observe(1,20000),0,'new recording replaces incorrect remembered shift');
expect(restart.timeline[2].time,22000,'different performance recovers original time');
expect(remember.timeline[2].time,23400,'fresh checks cannot mutate prior playback');
replay.stop();
hooks.get('changed::lyrics-model')();
expect(replayCheck().timeline,undefined,'permission changes clear saved timing while closed');
const weakReplay=replayCheck();
weakReplay.observe(0,19000);
weakReplay.observe(1,21160);
replay.rememberTiming(weakReplay);
expect(replayCheck().timeline,undefined,'noisy offsets cannot seed a replay');
const partialPair=replayCheck();
partialPair.observe(0,19000);
partialPair.observe(0,19000);
partialPair.observePeaks([[1,21000,10]]);
replay.rememberTiming(partialPair);
expect(replayCheck().timeline,undefined,'partial onsets cannot seed a replay');
print('Timing checks passed');
