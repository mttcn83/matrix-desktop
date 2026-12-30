// Run with gjs -m desktop/test_passage.js. The scheduler never touches a user session.
import {Passage} from './tubes@local/passage.js';

function expect(condition, why) {
    if (!condition) throw Error(why);
}
const scheduled = new Map();
const seeks = [];
const p = {position: 0, canSeek: true, length: 180, playing: true,
    selected: {session: {}, rate: 1, seekRevision: 0},
    seekTo(t) { seeks.push(t); return true; }};
const loop = new Passage(p, {
    after(name, ms, fn) { scheduled.set(name, {ms, fn}); },
    cancel(name) { scheduled.delete(name); },
}, () => {});
function tick(name) {
    const {fn} = scheduled.get(name);
    scheduled.delete(name);
    fn();
}
function setPair() {
    p.position = 0;
    loop.mark();
    p.position = 5;
    loop.mark();
    expect(loop.pending && seeks.at(-1) === 0, 'Return immediately to A, even at zero');
}
function confirm() {
    p.position = 0;
    p.selected.seekRevision++;
    loop.update();
}
setPair();
loop.update();
expect(!scheduled.has('loop-end'), 'Wait for seek confirmation');
confirm();
expect(scheduled.get('loop-end').ms === 5000, 'Arm exactly one deadline');
p.position = 2;
p.selected.rate = 2;
loop.update();
expect(scheduled.get('loop-end').ms === 1500, 'Account for playback speed');
p.playing = false;
loop.update();
expect(!scheduled.size && loop.end === 5, 'Pause suspends the deadline');
p.playing = true;
loop.update();
p.position = 5;
tick('loop-end');
expect(seeks.length === 2 && loop.pending, 'Return automatically');
confirm();
p.position = 8;
p.selected.seekRevision++;
loop.update();
expect(!scheduled.size && loop.start === null, 'External seek leaves loop');
setPair();
tick('loop-ack');
expect(!scheduled.size && loop.start === null, 'Ignored seek expires without retry');
setPair();
confirm();
p.selected.session = {};
loop.update();
expect(!scheduled.size && loop.end === null, 'New session cancels repeat');
setPair();
p.canSeek = false;
loop.update();
expect(!scheduled.size && !loop.available && loop.start === null, 'Lost capability cancels repeat');
p.canSeek = true;
p.position = 12;
loop.mark();
loop.mark();
expect(loop.start === null, 'Double click cancels partial mark');
setPair();
confirm();
loop.mark();
expect(!scheduled.size && loop.start === null, 'Manual exit');
print('PASS: A–B loop scheduling, pause, rate, cancellation and ignored requests');
