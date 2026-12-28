// gjs -m desktop/test_timing.js. No player, audio stream or network required.
import {TimingCheck} from './tubes@local/playbackSync.js';
import {LyricSource,recording} from './tubes@local/lyricSource.js';

function expect(actual,expected,message) {
    if (actual!==expected)
        throw new Error(message+' expected '+expected+', got '+actual);
}

const lines=['A lamp on the table','Books in a box','Another room','The same words',
    'The same words!','OK',''].map((text,i)=>({text,time:18000+i*2000}));
const check=new TimingCheck(lines);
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
print('Timing checks passed');
