// gjs -m desktop/test_timing.js. No player, audio stream or network required.
import {alignCue,checkedPosition,PlaybackSync,TimingCheck} from './tubes@local/playbackSync.js';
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
let failures=0;
const worker=new PlaybackSync(()=>{},()=>failures++);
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
const early=new TimingCheck(lines);
expect(early.observe(0,17000),undefined,'single early start');
expect(early.observe(1,19080),-960,'two early starts');
const noisy=new TimingCheck(lines);
expect(noisy.observe(0,49000),undefined,'ignore out-of-range offsets');
expect(noisy.observe(1,19960),undefined,'first valid sample');
expect(noisy.observe(2,22030),0,'ignore small jitter');
expect(lines[0].time,18000,'preserve cache');

// Same words, different intro, gradual drift and a cut in a later verse.
const reference=[10000,12000,40000,42000,70000,72000,100000,102000,130000,132000];
const words=Array.from('abcdefghij',letter=>({text:'Test phrase '+letter,time:null}));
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
const source={track,settings:{get_boolean:key=>active.has(key)},onChange:data=>current=data};
const timed={synced:true,lines};
const deliver=data=>LyricSource.prototype.deliver.call(source,track,data);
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
Object.assign(lookup,{settings:source.settings,watch(){},onChange:data=>current=data,
    cache:new Map([[track.key,{relative:true,until:Infinity,data:timed}]])});
lookup.load(track);
expect(current.status,'loading','ignore cached result from live mode');
lookup.stop();
active.add('lyrics-model');
lookup.load(track);
expect(current.lines,lines,'reuse cache only with matching settings');
lookup.stop();
print('Timing checks passed');
