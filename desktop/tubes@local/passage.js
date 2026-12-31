// A repeat belongs to a single MPRIS playback session, never a song title.
// One deadline at B replaces periodic position checks, even with the drawer shut.
export class Passage {
    constructor(player, scheduler, changed) {
        this.player = player;
        this.scheduler = scheduler;
        this.changed = changed;
        this.start = this.end = this.session = null;
        this.pending = false;
    }

    get available() {
        const p = this.player;
        return !!p.selected?.session && p.canSeek && Number.isFinite(p.length) && p.length > 1;
    }

    clear() {
        this.scheduler.cancel('loop-end');
        this.scheduler.cancel('loop-ack');
        this.armed = false;
        this.start = this.end = this.session = null;
        this.pending = false;
        this.changed();
    }

    mark() {
        const p = this.player;
        const t = p.position;
        if (!this.available || this.end !== null || !Number.isFinite(t)) {
            this.clear();
        } else if (this.start === null) {
            if (t > p.length - 1) return;
            this.session = p.selected.session;
            this.start = t;
            this.changed();
        } else if (p.selected.session !== this.session || t < this.start + 1) {
            // Clicking twice immediately cancels an accidental first mark.
            this.clear();
        } else {
            this.end = t;
            this.changed();
            this.rewind();
        }
    }

    // Use adjacent, seekable timestamps only. A sub-second line gets
    // one companion line so the player has time to acknowledge the seek.
    lyric(session, start, next, after) {
        if (!this.available || session !== this.player.selected.session ||
            !Number.isFinite(start) || start < 0 || !Number.isFinite(next) || next <= start)
            return false;
        const end = next - start < 1 ? after : next;
        if (!Number.isFinite(end) || end - start < 1 || end > this.player.length) return false;
        if (this.session === session && this.start === start && this.end === end) {
            this.clear();
            return true;
        }
        if (this.pending) return false;
        this.scheduler.cancel('loop-end');
        this.session = session;
        this.start = start;
        this.end = end;
        this.changed();
        this.rewind();
        return this.start !== null;
    }

    rewind() {
        const p = this.player;
        if (!this.available || this.session !== p.selected.session) return this.clear();
        if (this.pending || this.end === null) return;
        this.armed = false;
        this.pending = true;
        this.revision = p.selected.seekRevision;
        // A browser may advertise seeking but ignore SetPosition. Never retry
        // until a Seeked signal or position readback confirms the return.
        this.scheduler.after('loop-ack', 3000, () => this.clear());
        if (!p.seekTo(this.start)) this.clear();
    }

    update() {
        if (this.start === null) return;
        const p = this.player;
        if (!this.available || this.session !== p.selected.session ||
            this.start > p.length - 1 || this.end > p.length) return this.clear();
        if (this.end === null) return;
        this.scheduler.cancel('loop-end');
        const t = p.position;
        // An ordinary player update can win the race with the timer at B.
        // A real seek increments the revision and must still exit the loop.
        const crossing = this.armed && p.selected.seekRevision === this.armedRevision;
        this.armed = false;
        if (this.pending) {
            if (p.selected.seekRevision === this.revision) return;
            this.pending = false;
            this.scheduler.cancel('loop-ack');
        }
        // Seeking outside the range is an explicit exit, including from Lyrics.
        if (!Number.isFinite(t) || t < this.start - .25) return this.clear();
        if (t >= this.end) return crossing && p.playing ? this.rewind() : this.clear();
        const rate = p.selected.rate;
        if (!p.playing || !Number.isFinite(rate) || rate <= 0) return;
        this.armedRevision = p.selected.seekRevision;
        this.armed = true;
        const delay = Math.ceil((this.end - t) * 1000 / rate);
        this.scheduler.after('loop-end', Math.min(delay, 2147483647), () => {
            if (!p.playing || p.position < this.end) this.update();
            else this.rewind();
        });
    }
}
