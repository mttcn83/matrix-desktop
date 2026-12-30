import {PhraseClock} from './tubes@local/phraseClock.js';
import {vocalEvent} from './tubes@local/playbackSync.js';
import {LyricSource} from './tubes@local/lyricSource.js';

function check(ok,msg) {
    if (!ok) throw Error(msg);
}
const lines=Array.from({length:7},()=>({text:'Four spoken words here'}));
const clock=new PhraseClock(lines);
clock.measure(0,2000);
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
const offbeat=new PhraseClock(lines);
for (const [i,ms] of [500,1200,1690,2390].entries()) offbeat.measure(i,ms);
check(Math.abs(offbeat.boundary(3)-2880)<65,'alternating rhythm tracks two starts');
const sparse=new PhraseClock(lines,new Map([[0,200],[2,1800],[4,3400]]));
check(sparse.known(2800).current===3 && !sparse.times.has(3),'independently bracketed replay');
// An approved stream must start immediately even with the local-file
// worker enabled. The matcher receives plain text without reference cues.
const browser={app:'brave', request:{duration:60,localName:'sample'}};
const input={synced:true,lines:lines.map((l,i)=>({...l,time:i*780}))};
let delivery,probes=0;
const provider=Object.assign(Object.create(LyricSource.prototype),{
    track:browser,reader:['python','-IB','/usr/bin/python3'],
    settings:{get_boolean:key=>key!=='lyrics-check-timing'},
    onChange:value=>{ delivery=value; },invoke:()=>{probes++;}});
provider.deliver(browser,input);
check(delivery.live && !delivery.synced && delivery.lines.every(l=>l.time===null) &&
    input.lines[1].time===780 && !probes,'stream is independent of reference and library');
browser.audio='file:///tmp/sample.flac';
provider.deliver(browser,input);
check(!delivery.live && probes===1,'actual local file still gets its own alignment');
print('PASS: acoustic playback, silence, bounds, clock corrections and recording isolation');
