import {PhraseClock} from './tubes@local/phraseClock.js';
import {vocalEvent} from './tubes@local/playbackSync.js';
import {LyricSource} from './tubes@local/lyricSource.js';

function check(ok,msg) {
    if (!ok) throw Error(msg);
}
const lines=Array.from({length:7},()=>({text:'Four spoken words here'}));
const clock=new PhraseClock(lines);
check(clock.opening(0) && clock.opening(1250) && !clock.opening(9000),'preview at the opening only');
check(clock.openingUntil===2000 && !clock.opening(clock.openingUntil),'opening expires even in silence');
check(clock.cursor===null && clock.times.size===0,'preview does not invent a measured start');
const intro=new PhraseClock(lines);
check(intro.preview(0).until===2000 && !intro.preview(25000),'no stuck preview during a long intro');
intro.suggest(3,25000);
const provisional=intro.preview(25000);
intro.suggest(3,25600);
check(provisional.index===3 && !intro.preview(provisional.until) && !intro.times.size &&
    intro.cursor===null && intro.reports.size===0,'ambiguous text cannot refresh or seed timing');
intro.suggest(4,27000);
intro.accept(6,27100);
check(!intro.preview(27100),'a real match supersedes an ambiguous verse');
intro.reset();
check(!intro.preview(27100),'a seek clears speculative matches');
check(vocalEvent({provisional:3},4,0,23).provisional===3 &&
    !vocalEvent({provisional:4},4,0,23) && !vocalEvent({provisional:3,start:2},4,0,23),
    'preview messages carry no onset');
clock.measure(0,2000);
check(!clock.opening(100),'respect a measured intro on replay');
clock.measure(1,2820);
clock.voice=3580;
check(clock.forecast(3620,1)===null,'insufficient data');
clock.measure(2,3600);
check(clock.forecast(4440,2)===null,'quiet section');
clock.voice=4390;
check(clock.forecast(4440,2)===3,'short run');
clock.voice=5200;
check(clock.forecast(5220,3)===4 && !clock.times.has(3),'no synthetic anchors');
clock.voice=6000;
check(clock.forecast(6000,4)===null,'bounded projection');
check(!clock.measure(2,4300) && !clock.measure(3,3510),'late outlier and reversal');
check(clock.known(2720).current===0 && clock.known(2720).next===2820,'replay scheduling');
check(clock.known(6400).current===null,'seek beyond known region');
clock.reset();
clock.voice=4400;
check(clock.forecast(4440,2)===null && clock.known(3601).current===2,'discontinuity');
clock.measure(0,2000);
clock.measure(1,2820);
clock.measure(2,3600);
clock.lengths[3]=10;
check(clock.forecast(4440,2)===null,'long verse');
check(vocalEvent({voice:200},7,.01,.3).voice===210,'playback clock correction');
check(vocalEvent({voice:200},7,.51,.3)===null && vocalEvent({voice:3000},7,0,.5)===null,'stale voice');
const track={key:'a',player:'app',owner:':1',trackId:'/a',request:{artist:'band',duration:60}};
const item={track,data:{lines},until:Infinity};
const source=Object.assign(Object.create(LyricSource.prototype),{
    track:{...track},cache:new Map([['a',item]]),original:item.data});
source.acousticStarts().set(3,4220);
check(source.acousticStarts().get(3)===4220,'same recording');
source.track.owner=':2';
check(!source.acousticStarts().size,'different process');
source.track.owner=':1';
item.until=0;
check(!source.acousticStarts().size,'expired observation');
const bridge=new PhraseClock(lines,new Map([[1,1800],[2,2600],[4,4240]]));
check(bridge.known(2930).next===3420 && bridge.known(3550).current===3 && !bridge.times.has(3),'bounded gap');
bridge.times.set(4,9000);
check(bridge.known(3550).current===2,'no invented intro');
const run=new PhraseClock(lines);
run.measure(0,1000);
run.measure(1,1550);
run.voice=1970;
const deadline=run.boundary(1);
check(deadline>=2100 && deadline<2180,'pace established by two short lines');
check(run.forecast(deadline-1,1)===null && run.forecast(deadline,1)===2,'wake on time between reads');
check(run.atBreak(2080,1)===2 && run.atBreak(1800,1)===null,'valley corroborates a plausible entrance');
check(run.boundary(2)===Infinity && run.times.size===2,'no chained projection from just two starts');
check(run.accept(2,deadline) && !run.accept(1,deadline+1350),'old cursor cannot undo a forecast');
check(run.expiry()===deadline+1000 && !run.accept(2,deadline+1600),'no stale relight');
run.voice=deadline+1800;
check(run.expiry()<=deadline+2800,'activity cannot hold an old line indefinitely');
run.reset();
check(run.accept(0,1000) && run.atBreak(2080,1)===null,'seeks drop predictions and the old cursor');
check(!run.accept(1,1090),'no premature replay');
check(vocalEvent({edge:2060},7,.02,2.10)?.edge===2080 &&
    vocalEvent({edge:1100},7,0,2.10)===null,'corrected attack, stale read');
const bursts=new PhraseClock(lines);
bursts.voice=950;
check(bursts.atBreak(1000,null)===null,'a standalone attack cannot move the cursor');
bursts.heardLine(1,1240);
bursts.voice=1460;
check(bursts.atBreak(1540,1)===null,'one matched line is insufficient');
bursts.heardLine(2,1830);
bursts.voice=1950;
check(bursts.atBreak(2140,2)===3,'two consecutive live matches support the next attack');
check(bursts.times.size===0 && bursts.boundary(2)===Infinity,'edge hints never seed the clock');
bursts.voice=2680;
check(bursts.atBreak(2720,3)===null,'edge predictions cannot chain without new evidence');
check(bursts.accept(3,2140) && !bursts.accept(3,3700),'a forecast expires in silence');
check(bursts.measure(3,4080) && bursts.accept(3,4270),'measured entrance after a rest replaces the expired guess');
check(!bursts.measure(3,6280) && !bursts.accept(3,6300),'a rejected conflicting start cannot extend a marker');
bursts.reset();
bursts.voice=1900;
check(bursts.atBreak(2050,2)===null,'a seek forgets all edge hints');
check(bursts.accept(0,1000) && !bursts.plausible(6,1240),'isolated far match is provisional');
check(bursts.plausible(1,1440) && !bursts.plausible(6,1630),'normal line cancels a far match');
check(bursts.plausible(6,1850),'independent confirmation permits recovery');
bursts.reset();
check(bursts.plausible(6,250),'seeks allow immediate mid-verse starts');
bursts.accept(5,300);
check(!bursts.plausible(4,7100),'a single late report cannot rewind after a long break');
check(bursts.plausible(4,7300),'a second observation can correct an earlier projection');
const pickup=new PhraseClock(lines);
for (const [i,t] of [100,1400,2700].entries()) pickup.measure(i,t);
pickup.accept(2,3140);
pickup.activity(3520);
check(pickup.forecast(4000,2)===null,'no vocal at the predicted boundary');
check(pickup.expiry()>4310,'the previous line survives a short drop in confidence');
pickup.activity(4510);
check(pickup.forecast(4610,2)===3,'resume from a fresh vocal just beyond the original cue');
pickup.accept(3,4610);
check(pickup.boundary(3)>=5700,'a delayed pickup must not squeeze out the next line');
pickup.activity(4920);
pickup.activity(5350);
pickup.activity(5760);
check(pickup.forecast(5830,3)===null,'no unconfirmed cascade on a sustained sound');
pickup.heardLine(3,5980);
check(pickup.accept(3,5980) && pickup.seen===5980,'first recognition replaces projection');
pickup.heardLine(3,6930);
check(pickup.seen===5980 && !pickup.times.has(3),'repeated old reports never retrain the clock');
pickup.expired=true;
pickup.activity(7690);
check(!pickup.accept(3,7700),'new activity cannot relight an expired old report');
pickup.reset();
check(pickup.pickup===-Infinity && !pickup.reports.size,'seek drops temporary voice and cadence');
const masked=new PhraseClock(lines);
for (const [i,t] of [1000,1700,2390,3100].entries()) {
    masked.heardLine(i,t);
    masked.accept(i,t);
}
masked.activity(3740);
check(masked.forecast(3810,3)===4,'independent untimed matches can bridge one masked opening');
masked.accept(4,3810);
masked.activity(4480);
check(masked.forecast(4520,4)===null && !masked.times.size,'a report-based cue cannot chain or seed a seek');
masked.reset();
check(masked.known(3900).current===null,'estimated lines are never replayed');
const chorus=new PhraseClock(['The lights go out','We walk back home','A different melody',
    'The lights go out','We walk back home','The lights go out','A different melody'].map(text=>({text})));
chorus.heardLine(0,1500);
chorus.heardLine(1,3510);
chorus.measure(0,1100);
chorus.heardLine(3,25500);
chorus.accept(3,25500);
check(chorus.boundary(3)===27510,'an exact returning pair uses comparable reports');
check(chorus.forecast(27520,3)===null,'a repeated phrase cannot advance in silence');
chorus.activity(27450);
check(chorus.forecast(27520,3)===4 && !chorus.times.has(4),'repetition cue is display only');
chorus.measure(1,2880);
chorus.measure(3,25100);
chorus.period=3600;
check(chorus.boundary(3)===26880,'prefer measured starts to report times');
chorus.heardLine(5,31000);
check(chorus.boundary(5)===Infinity,'same opening with a different response gives no cue');
chorus.reset();
chorus.heardLine(3,25600);
check(chorus.boundary(3)===Infinity,'a seek discards the earlier performance');
const replay=new PhraseClock(lines,new Map([[1,1500],[2,3200],[3,16000]]));
replay.accept(1,1500);
check(replay.expiry()===3200,'hold during a measured handoff');
replay.accept(2,3200);
check(replay.expiry()<6000,'a long break still clears the marker');
const offbeat=new PhraseClock(lines);
for (const [i,ms] of [500,1200,1690,2390].entries()) offbeat.measure(i,ms);
check(Math.abs(offbeat.boundary(3)-2880)<65,'alternating rhythm tracks two starts');
// A group that goes long, short, long. An arithmetic mean misses the
// second entrance, even with perfect measurements of the other rows.
const pattern=new PhraseClock([5,4,3,5,4,3,5,4,3].map(n=>({text:'word '.repeat(n)})));
for (const [i,t] of [[0,300],[1,1600],[2,2350],[4,5050]]) pattern.measure(i,t);
pattern.heardLine(4,5420);
pattern.accept(4,5420);
check(pattern.boundary(4)===5800 && !pattern.forecast(5800,4),'repeat waits for active vocals');
pattern.activity(5500);
check(pattern.forecast(5799,4)===null && pattern.forecast(5800,4)===5,'transfer phase across a masked start');
pattern.accept(5,5800);
check(pattern.patternBoundary(5)===Infinity,'projected row cannot sustain the pattern');
pattern.heardLine(5,6200);
check(pattern.patternBoundary(5)===7200 && !pattern.times.has(5),'a real word can rejoin the pattern');
pattern.measure(3,3120);
check(pattern.patternBoundary(5)===Infinity,'disagreeing periods cannot establish a rhythm');
pattern.reset();
check(pattern.patternBoundary(4)===Infinity,'seek resets the pattern');
const verse=new PhraseClock([4,4,3,5,4,3,4].map((n,i)=>({text:(i+' ').repeat(n)})));
for (const [i,t] of [[0,200],[1,1600],[2,2600],[4,5800]]) verse.measure(i,t);
verse.heardLine(5,7100);
verse.accept(5,7100);
check(verse.earlyReport(6,8200),'a cursor-only vote conflicting with both fits waits');
check(!verse.earlyReport(6,8500),'a vote near the boundary is immediate');
check(!verse.earlyReport(6,7650),'an unexpected change to a faster rhythm is immediate');
verse.measure(6,8110);
check(!verse.earlyReport(6,8200),'measured opening wins over both estimates');
const section=new PhraseClock([3,3,3,6].map(n=>({text:'unit '.repeat(n)})));
for (const [i,t] of [100,1400,2700].entries()) section.measure(i,t);
section.accept(2,3000);
for (const t of [3000,3500,3970]) section.activity(t);
check(section.forecast(4000,2)===null,'a sustained vowel must not start the next long section');
section.activity(4900);
check(section.forecast(5000,2)===3,'wait for a fresh pickup when line lengths change');
const latency=new PhraseClock(lines);
for (const [i,t] of [200,1200,2200,3200].entries()) {
    latency.measure(i,t);
    latency.heardLine(i,t+[310,340,990,360][i]);
}
check(latency.reportLag(4,2000)===360 && latency.reportLag(4,800)===200,
    'an outlier cannot shift the clock and a short line caps compensation');
latency.reset();
check(latency.reportLag(4,2000)===0,'a different passage needs new observations');
const sparse=new PhraseClock(lines,new Map([[0,200],[2,1800],[4,3400]]));
check(sparse.known(2800).current===3 && !sparse.times.has(3),'independently bracketed replay');
const recording=new Map();
const firstPass=new PhraseClock(lines,recording);
for (const [i,t] of [200,1400,2800,4900].entries()) {
    firstPass.measure(i,t);
    firstPass.heardLine(i,t+[300,320,310,950][i]);
}
firstPass.heardLine(4,6800);
firstPass.heardLine(5,8500);
check(firstPass.known(6550).current===3,'a report cannot backdate the current playback');
const revisited=new PhraseClock(lines,recording);
check(revisited.known(6400).next===6480 && revisited.known(6550).current===4,
    'return to words with missing onsets using lag measured on this recording');
check(!recording.has(4) && revisited.recent.size===0 && revisited.reports.size===0,
    'replay estimates never become seek targets or independent evidence');
check(!new PhraseClock(lines,new Map(recording)).hints.size,'another recording cannot inherit reports');
revisited.measure(4,6750);
check(revisited.known(6550).current===3 && revisited.known(6770).current===4,
    'a direct measurement always supersedes a replay estimate');

const regroup=new PhraseClock([3,4,3,3,4,3,3,4,3,5,5].map(n=>({text:'word '.repeat(n)})));
for (const [i,t] of [0,950,2390,3300,4250,5690,6600,7550,8990].entries())
    regroup.measure(i,t);
check(regroup.regroupedBoundary(9)===Infinity,'no regrouping into an unheard section');
regroup.heardLine(9,10900);
check(regroup.regroupedBoundary(9)===11550 && regroup.forecast(11550,9)===null,
    'a changed layout requires both a stable period and active vocals');
regroup.activity(10800);
check(regroup.forecast(11550,9)===10 && !regroup.times.has(10),'recover the boundary after reflow');
regroup.recent.set(7,8200);
check(regroup.regroupedBoundary(9)===Infinity,'conflicting attacks discard the fit');

check(vocalEvent({period:3600},4,0,9).period===3600 &&
    vocalEvent({period:0},4,0,9).period===0,'acoustic cycle and withdrawal');
for (const event of [{period:2600},{period:7000},{period:'3600'},{period:3200,line:1}])
    check(vocalEvent(event,4,0,9)===null,'reject malformed cycle');
const slowVerse=new PhraseClock(lines);
slowVerse.period=3600;
check(!slowVerse.forecast(3600,null),'a repeating beat cannot identify lyrics');
for (const [i,t] of [100,1900,3700,5500].entries()) {
    slowVerse.measure(i,t);
    slowVerse.heardLine(i,t+400);
}
slowVerse.activity(20000);
slowVerse.heardLine(4,20700);
slowVerse.accept(4,20700);
check(slowVerse.boundary(4)===23600 && !slowVerse.forecast(23600,4),'a quiet bar cannot advance');
check(slowVerse.wakeAfterBreak(23500)===Infinity,'no wake-up for music alone');
slowVerse.activity(23580);
check(slowVerse.wakeAfterBreak(23580)===23600 && slowVerse.wakeAfterBreak(23600)===Infinity,
    'a fresh pickup arms a single wake-up even between highlights');
check(slowVerse.forecast(23600,4)===5 && !slowVerse.times.has(5),'predict one independently supported attack');
check(slowVerse.repriseBoundary(5)===Infinity,'never chain unheard sparse rows');
slowVerse.activity(24050);
slowVerse.heardLine(5,24400);
check(slowVerse.boundary(5)===27180,'another recognized phrase supports a new cycle');
for (let t=24300;t<=27180;t+=240) slowVerse.activity(t);
check(!slowVerse.forecast(27180,5),'a sustained syllable is not a new vocal attack');
slowVerse.reset();
check(!slowVerse.period && !slowVerse.entrances.size,'clear the acoustic cycle across a seek');
const response=new PhraseClock(['Take the road','Follow the stars','A different town',
    'One more street','Take the road','Follow the stars','The lights fade'].map(text=>({text})));
response.period=3800;
for (const [i,t] of [400,2250,7500,11300].entries()) {
    response.activity(t);
    response.heardLine(i,t+220);
}
response.accept(3,11520);
response.activity(15000);
check(response.forecast(15100,3)===4,'a supported cycle starts the returning refrain');
response.accept(4,15100);
for (let t=15200;t<16300;t+=300) response.activity(t);
check(!response.forecast(17000,4),'no automatic response from the beat');
response.activity(17080);
check(response.forecast(17100,4)===5 && !response.times.size,
    'only a separate vocal pickup lights the exact response');
response.accept(5,17100);
response.activity(18900);
check(!response.forecast(18950,5),'the response cannot advance by itself');
response.reset();
check(!response.forecast(17100,4),'a seek clears every repeat cue');
const mixed=new PhraseClock(lines);
mixed.period=3600;
mixed.activity(1000);
mixed.measure(0,1410);
mixed.heardLine(0,1700);
mixed.activity(4350);
mixed.heardLine(1,4950);
check(mixed.repriseBoundary(1)===7950,'compare pickup edges for an unlocalized line');
mixed.measure(1,4350);
check(mixed.repriseBoundary(1)===Infinity,'two independent starts outweigh pickup edges');
// An approved stream must start immediately even with the local-file
// worker enabled. The matcher receives plain text without reference cues.
const browser={app:'brave', request:{duration:60,localName:'sample'}};
const input={synced:true,lines:lines.map((l,i)=>({...l,time:i*780}))};
let delivery,probes=0;
const provider=Object.assign(Object.create(LyricSource.prototype),{
    track:browser,workerAvailable:true,reader:['python','-IB','/usr/bin/python3'],
    settings:{get_boolean:key=>key!=='lyrics-check-timing'},
    onChange:value=>{ delivery=value; },invoke:()=>{probes++;}});
provider.deliver(browser,input);
check(delivery.live && !delivery.synced && delivery.lines.every(l=>l.time===null) &&
    input.lines[1].time===780 && !probes,'stream is independent of reference and library');
browser.audio='file:///tmp/sample.flac';
provider.deliver(browser,input);
check(!delivery.live && probes===1,'actual local file still gets its own alignment');
const echo=new PhraseClock(["The Lights go out","I’m nearly home","A different place","The lights go out!","I'm nearly home...","The lights go out?","Different words here."].map(text=>({text})));
echo.heardLine(0,1500);
echo.heardLine(1,3510);
echo.heardLine(3,25500);
echo.accept(3,25500);
check(echo.boundary(3)===27510,'typography cannot obscure a returning pair');
check(echo.forecast(27520,3)===null,'a repeat still waits for voice');
echo.activity(27450);
check(echo.forecast(27520,3)===4 && !echo.times.has(4),'repetition is display only');
echo.heardLine(5,31000);
check(echo.boundary(5)===Infinity,'different response gives no cue');
const after=new PhraseClock(lines);
for (const [i,t] of [100,1550,2650].entries()){
    after.measure(i,t);
    after.heardLine(i,t+[500,300,550][i]);
}
after.accept(3,4200);
after.heardLine(3,5140);
check(after.boundary(3)===5968.75,'do not add reporting delay twice');
check(after.forecast(6000,3)===null,'silence still prevents advances');
after.activity(5960);
check(after.forecast(6000,3)===4,'next phrase can arrive on a fresh cue');
// The first edge after a rest may be a breath. Check the model's
// recognition lag before reusing that edge for the next distant phrase.
const returning=new PhraseClock(lines);
returning.period=3600;
for (const [i,t] of [100,1900,3700,5500].entries()) {
    returning.measure(i,t);
    returning.heardLine(i,t+400);
}
returning.activity(20000);
returning.activity(20400);
returning.heardLine(4,20800);
returning.accept(4,20800);
returning.expired=true;
check(returning.repriseBoundary(4)===24000,'bound a pickup with observed latency');
check(returning.atBreak(23900,null)===null,'a beat alone cannot end a rest');
returning.activity(23650);
check(returning.atBreak(23900,null)===5,'a fresh vocal and acoustic break can end a rest');
returning.accept(5,24000);
check(returning.atBreak(27500,null)===null,'a prediction cannot start a second prediction');

// Long, dense lines can span several seconds even in a fast verse.
const verseLines=Array.from({length:7},(_,i)=>({text:`count ${i} and the rest of this phrase`}));
const bars=new PhraseClock(verseLines);
for (const [i,t] of [500,3200,5900].entries()) {
    bars.measure(i,t);
    bars.heardLine(i,t+400);
    bars.accept(i,t+400);
    if (i<2) check(!Number.isFinite(bars.verseBoundary(i)),'wait for three measured lines');
}
check(bars.boundary(2)===8600 && bars.earlyReport(3,7800),'defer early reports during regular delivery');
check(bars.forecast(8600,2)===null,'do not advance a verse during silence');
bars.measure(2,6080);
check(bars.boundary(2)!==8600,'an acoustic correction invalidates the cached fit');
bars.measure(2,5900);
bars.activity(7950);
check(bars.forecast(8600,2)===null,'a trailing vowel cannot trigger the next line');
bars.activity(8420);
check(bars.forecast(8599,2)===null && bars.forecast(8600,2)===3 && !bars.times.has(3),
    'predict one entrance without adding a seek point');
check(bars.forecast(8960,2)===null,'ignore late wakes beyond the cue window');
bars.accept(3,8600);
bars.activity(11050);
check(!Number.isFinite(bars.verseBoundary(3)) && bars.forecast(11300,3)===null,
    'an unconfirmed line cannot extend the verse');
bars.measure(3,8790);
bars.heardLine(3,9190);
check(Number.isFinite(bars.verseBoundary(3)),'a confirmed entrance can extend the verse');
bars.measure(4,11350);
check(!Number.isFinite(bars.boundary(3)) && !bars.earlyReport(4,10400),'measured timing takes precedence');
bars.reset();
check(!Number.isFinite(bars.verseBoundary(2)),'a seek clears the recent fit');
const irregular=new PhraseClock(verseLines);
for (const [i,t] of [500,2300,6000].entries()) {
    irregular.measure(i,t);
    irregular.heardLine(i,t+400);
    irregular.accept(i,t+400);
}
check(!Number.isFinite(irregular.verseBoundary(2)),'reject unstable verse pacing');
const slowBars=new PhraseClock(verseLines);
for (const [i,t] of [300,3600,6900].entries()) {
    slowBars.measure(i,t);
    slowBars.heardLine(i,t+200);
    slowBars.accept(i,t+200);
}
check(slowBars.expiry()<10200,'no long hold from timing alone');
slowBars.activity(9990);
check(slowBars.expiry()>=10200 && slowBars.expiry()<=10550,
    'hold a voiced phrase up to its next entrance with a bounded grace period');
print('PASS: acoustic playback, silence, bounds, clock corrections and recording isolation');
