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

    rewind() {
        const p = this.player;
        if (!this.available || this.session !== p.selected.session) return this.clear();
        if (this.pending || this.end === null) return;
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
        if (this.pending) {
            if (p.selected.seekRevision === this.revision) return;
            this.pending = false;
            this.scheduler.cancel('loop-ack');
        }
        // Seeking outside the range is an explicit exit, including from Lyrics.
        if (!Number.isFinite(t) || t < this.start - .25 || t >= this.end) return this.clear();
        const rate = p.selected.rate;
        if (!p.playing || !Number.isFinite(rate) || rate <= 0) return;
        const delay = Math.ceil((this.end - t) * 1000 / rate);
        this.scheduler.after('loop-end', Math.min(delay, 2147483647), () => {
            if (!p.playing || p.position < this.end) this.update();
            else this.rewind();
        });
    }
}
