import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import {checkedPosition} from './playbackSync.js';

const dbus = 'org.freedesktop.DBus';
const iface = 'org.mpris.MediaPlayer2.Player';
const path = '/org/mpris/MediaPlayer2';
const prefix = 'org.mpris.MediaPlayer2.';
const read = (proxy, key) => proxy.get_cached_property(key)?.deepUnpack();

const clean = value => String(value ?? '').replace(/[\r\n]+/g,' ').slice(0,200);
const now = () => GLib.get_monotonic_time()/1e6;
const field = (data, key) => data[key]?.deepUnpack?.();

// Never keep a browser URL or pass a location to a lyrics service.
function localAudio(uri) {
    if (typeof uri !== 'string' || !uri.startsWith('file:///') || uri.length>8192) return null;
    try {
        const [path,host]=GLib.filename_from_uri(uri);
        return !host && /\.(wav|flac|mp3|ogg|opus)$/i.test(path) ? path : null;
    } catch {
        return null;
    }
}

// MPRIS positions are in microseconds. Players emit Seeked for jumps, not ticks.
function estimate(entry) {
    if (!entry) return 0;
    const elapsed = entry.status === 'Playing' ? (now()-entry.stamp)*entry.rate : 0;
    return Math.max(0,Math.min(entry.length || Infinity,entry.base+elapsed));
}

function anchor(entry, seconds, jumped=false) {
    entry.base = Number.isFinite(seconds) ? seconds : 0;
    entry.stamp = now();
    entry.revision++;
    // A pause invalidates pending D-Bus replies but leaves lyric order intact.
    if (jumped) entry.seekRevision=(entry.seekRevision ?? 0)+1;
}

// A player without a running Position clock can return zero or repeat a
// cached sample even on pause/resume. Seeked signals bypass this filter.
function freshPosition(entry, us) {
    return Number.isFinite(us) && us > 0 && us !== entry.lastSample;
}

// Each bit is a round LED. Mirror the skip stencil so both ends have equal weight.
const play = [0x20, 0x38, 0x3e, 0x3f, 0x3e, 0x38, 0x20];
const pause = Array(7).fill(0x36);
const skip = [0x41, 0x43, 0x4f, 0x5f, 0x4f, 0x43, 0x41];

function matrixControl(name, method) {
    const size = Math.round(23 * St.ThemeContext.get_for_stage(global.stage).scale_factor);
    const face = new St.DrawingArea({width:size,height:size,
        x_align:Clutter.ActorAlign.CENTER,y_align:Clutter.ActorAlign.CENTER});
    const button = new St.Button({accessible_name:name,can_focus:true,track_hover:true,
        style_class:'peak-control',y_align:Clutter.ActorAlign.CENTER,child:face});
    const settings = St.Settings.get();
    const transition = new Clutter.Timeline({actor:face,duration:190});
    let stencil = method === 'PlayPause' ? play : skip;
    let previous = stencil;
    button.showPause = playing => {
        const next = playing ? pause : play;
        if (next === stencil) return;
        transition.stop();
        previous = stencil;
        stencil = next;
        if (face.mapped && settings.enable_animations) transition.start();
        face.queue_repaint();
    };
    transition.connect('new-frame', () => face.queue_repaint());
    transition.connect('completed', () => face.queue_repaint());
    face.connect('repaint', area => {
        const ctx = area.get_context();
        const [width,height] = area.get_surface_size();
        const pitch = Math.min(width,height)/7.15;
        const progress = transition.is_playing() ? transition.get_progress() : 1;
        ctx.setSourceRGB(1,1,1);
        for (let x=0;x<7;x++) {
            const mask = 1 << (method === 'Next' ? x : 6-x);
            const t = Math.clamp((progress-.055*x)/.67,0,1);
            const blend = t*t*(3-2*t);
            for (let y=0;y<7;y++) {
                const before = previous[y] & mask ? 1 : 0;
                const after = stencil[y] & mask ? 1 : 0;
                const radius = pitch*.36*(before + (after-before)*blend);
                if (!radius) continue;
                ctx.newSubPath();
                ctx.rectangle(width/2+(x-3)*pitch-radius,height/2+(y-3)*pitch-radius,2*radius,2*radius);
            }
        }
        ctx.fill();
        ctx.$dispose();
    });

    // Animate the face alone so the target and its focus rectangle never move.
    face.set_pivot_point(.5,.5);
    const light = () => {
        const hover = button.reactive && (button.hover || button.has_key_focus());
        const motion = face.mapped && settings.enable_animations;
        const scale = motion && button.pressed ? .84 : 1;
        face.ease({opacity:hover || button.pressed ? 255 : 226,scale_x:scale,scale_y:scale,
            duration:motion ? (button.pressed ? 65 : 145) : 0,mode:Clutter.AnimationMode.EASE_OUT_CUBIC});
    };
    for (const signal of ['notify::hover','notify::pressed','key-focus-in','key-focus-out'])
        button.connect(signal,light);
    face.connect('notify::mapped',()=>{
        if (!face.mapped) transition.stop();
        light();
    });
    face.connect('destroy',()=>transition.stop());
    return button;
}

export class Player {
    constructor() {
        this.players = new Map();
        this.onUpdate = null;
        this.pinned = null;
        this.selected = null;
        this.count = this.length = 0;
        this.canSeek = this.playing = false;
        this.sourceName = this.artist = '';
        this.cancel = new Gio.Cancellable();
        this.actor = new St.BoxLayout({style_class:'peak-player', visible:false,
            x_align:Clutter.ActorAlign.START});
        // Shell also destroys actors directly on logout. A late Identity or
        // Position reply must never update controls during stage destruction.
        this.actor.connect('destroy',()=>this.detach());
        this.title = new St.Label();
        const control = (name, method) => {
            const button = matrixControl(name,method);
            button.perform=()=>button.reactive && this.current?.call(method,null,
                Gio.DBusCallFlags.NO_AUTO_START,3000,this.cancel,
                (proxy,res)=>{try { proxy.call_finish(res); } catch (e) {
                    if (!this.cancel.is_cancelled()) console.warn(e.message);
                }});
            button.connect('clicked',button.perform);
            this.actor.add_child(button);
            return button;
        };
        this.prev = control('Previous','Previous');
        this.toggle = control('Play','PlayPause');
        this.toggle.add_style_class_name('peak-play');
        this.next = control('Next','Next');
        this.bus = Gio.DBus.session;
        this.watch = this.bus.signal_subscribe(dbus,dbus,'NameOwnerChanged',
            '/org/freedesktop/DBus',null,0,(_b,_s,_p,_i,_n,params)=>{
                const [name,,owner] = params.deepUnpack();
                if (!name.startsWith(prefix)) return;
                this.remove(name);
                if (owner) this.add(name);
            });
        this.bus.call(dbus,'/org/freedesktop/DBus',dbus,'ListNames',null,null,0,3000,
            this.cancel,(conn,res)=>{
                try {
                    const [names] = conn.call_finish(res).deepUnpack();
                    for (const name of names) if (name.startsWith(prefix)) this.add(name);
                } catch (e) { if (!this.cancel.is_cancelled()) console.warn(e.message); }
            });
    }

    add(name) {
        if (this.players.has(name) || this.cancel.is_cancelled()) return;
        const app = name.slice(prefix.length).split('.')[0];
        const entry = {name, identity:app.charAt(0).toUpperCase()+app.slice(1),
            revision:0, base:0, stamp:now(), rate:1};
        this.players.set(name,entry);
        const flags = Gio.DBusProxyFlags.DO_NOT_AUTO_START | Gio.DBusProxyFlags.GET_INVALIDATED_PROPERTIES;
        Gio.DBusProxy.new(this.bus,flags,null,name,path,iface,this.cancel,(_,result)=>{
            try {
                const proxy = Gio.DBusProxy.new_finish(result);
                if (this.players.get(name)!==entry) return;
                entry.proxy = proxy;
                entry.signal = proxy.connect('g-properties-changed',(_,values)=>{
                    this.refresh(entry,values.deepUnpack());
                });
                entry.seekSignal = proxy.connect('g-signal',(_p,_sender,signal,params)=>{
                    if (signal !== 'Seeked') return;
                    entry.lastSample=null;
                    anchor(entry,params.deepUnpack()[0]/1e6,true);
                    if (entry === this.selected) this.onUpdate?.();
                });
                this.refresh(entry,null);
                this.property(entry,'org.mpris.MediaPlayer2','Identity',value=>{
                    if (!value) return;
                    entry.identity = clean(value);
                    if (entry === this.selected) this.update();
                });
            } catch (e) {
                if (!this.cancel.is_cancelled()) console.warn(e.message);
            }
        });
    }

    property(entry, service, prop, receive) {
        const args = new GLib.Variant('(ss)',[service,prop]);
        entry.proxy.call('org.freedesktop.DBus.Properties.Get',args,
            Gio.DBusCallFlags.NO_AUTO_START,2500,this.cancel,(proxy,result)=>{
                let reply;
                try {
                    reply = proxy.call_finish(result);
                } catch {
                    // Some browser players omit Identity or Position.
                    return;
                }
                if (this.players.get(entry.name)===entry)
                    receive(reply.deepUnpack()[0].deepUnpack());
            });
    }

    refresh(entry,changed) {
        const proxy = entry.proxy;
        const data = read(proxy,'Metadata') ?? {};
        const track = field(data,'mpris:trackid');
        const metadataTitle = clean(field(data,'xesam:title')).trim();
        const title = metadataTitle || 'Media';
        const artist = field(data,'xesam:artist');
        const artistName = clean(Array.isArray(artist) ? artist.join(', ') : artist);
        const album = clean(field(data,'xesam:album'));
        const status = read(proxy,'PlaybackStatus');
        const switched = entry.track !== track || entry.title !== title || entry.artist !== artistName;
        const transitioned = status !== entry.status;
        const position = !changed || 'Position' in changed ? read(proxy,'Position') : undefined;
        const previous = switched || entry.status==='Stopped' || status==='Stopped' ? 0 : estimate(entry);
        if (switched || status==='Stopped') {
            // Distinguish a replay from reopening Lyrics on the same track.
            entry.session={};
            entry.lastSample=null;
        }
        entry.track = track;
        entry.title = title;
        entry.hasTitle = !!metadataTitle;
        entry.artist = artistName;
        entry.album = album;
        entry.audio = localAudio(field(data,'xesam:url'));
        entry.status = status;
        const previousRate = entry.rate;
        entry.rate = read(proxy,'Rate') ?? 1;
        entry.length = Math.max(0,Number(field(data,'mpris:length'))/1e6 || 0);
        // Repeated Rate notifications still need Position jitter filtering.
        // Re-anchoring on each one would also defer the next clock check.
        if (switched || transitioned || entry.rate !== previousRate) {
            const fresh=freshPosition(entry,position);
            const seconds=fresh ? position/1e6 : previous;
            anchor(entry,seconds,switched || status==='Stopped' || Math.abs(seconds-previous)>=.4);
            if (fresh) entry.lastSample=position;
            if (position === undefined && (switched || transitioned) && status !== 'Stopped')
                this.resync(entry);
        } else if (freshPosition(entry,position)) {
            const seconds=status==='Playing'
                ? checkedPosition(position,entry.lastSample,previous,0,entry.rate)
                : position/1e6;
            entry.lastSample=position;
            if (seconds!==null) anchor(entry,seconds,Math.abs(seconds-previous)>=.4);
        }
        if (transitioned && status === 'Playing') entry.started = now();
        this.update();
    }

    resync(entry,verify=false,seekTarget=null) {
        // Reuse the visible progress strip, including through long intros and
        // after the last cue. A busy passage must not cause extra bus traffic.
        const sent=now();
        if (verify && sent-Math.max(entry.stamp,entry.lastProbe ?? 0)<1) return;
        entry.lastProbe=sent;
        // Ignore delayed replies when a seek or track change has already won.
        const revision = entry.revision;
        this.property(entry,iface,'Position',value=>{
            if (revision!==entry.revision || sent!==entry.lastProbe) return;
            if (!freshPosition(entry,value) && (seekTarget===null || value!==seekTarget)) return;
            const elapsed=now()-sent;
            const seconds=verify
                ? checkedPosition(value,entry.lastSample,estimate(entry),elapsed,entry.rate)
                : value/1e6+(entry.status==='Playing' && elapsed<=.2 ? elapsed*entry.rate/2 : 0);
            entry.lastSample=value;
            if (seconds===null) return;
            anchor(entry,seconds,seekTarget!==null || Math.abs(seconds-estimate(entry))>=.4);
            if (entry === this.selected) this.onUpdate?.();
        });
    }

    remove(name) {
        const entry = this.players.get(name);
        if (!entry) return;
        if (entry.signal) entry.proxy.disconnect(entry.signal);
        if (entry.seekSignal) entry.proxy.disconnect(entry.seekSignal);
        this.players.delete(name);
        if (!this.cancel.is_cancelled()) this.update();
    }

    get position() {
        return estimate(this.selected);
    }

    seekTo(seconds) {
        const entry = this.selected;
        if (!entry || !this.canSeek || !Number.isFinite(seconds)) return false;
        // The Seek method skips tracks on overflow. Keep targets within the current one.
        const us = Math.max(0,Math.min(Math.round(this.length*1e6)-1,Math.round(seconds*1e6)));
        const absolute = typeof entry.track === 'string' && GLib.Variant.is_object_path(entry.track) &&
            entry.track !== '/org/mpris/MediaPlayer2/TrackList/NoTrack';
        const args = absolute ? new GLib.Variant('(ox)',[entry.track,us])
            : new GLib.Variant('(x)',[us-Math.round(this.position*1e6)]);
        const revision = entry.revision;
        entry.proxy.call(absolute?'SetPosition':'Seek',args,Gio.DBusCallFlags.NO_AUTO_START,
            3000,this.cancel,(proxy,result)=>{
                try {
                    proxy.call_finish(result);
                } catch (e) {
                    if (!this.cancel.is_cancelled()) console.warn(e.message);
                    return;
                }
                if (this.players.get(entry.name)===entry && entry.revision===revision)
                    this.resync(entry,false,us);
            });
        return true;
    }

    activePlayers() {
        return [...this.players.values()].filter(p=>p.status==='Playing' || p.status==='Paused');
    }

    cycle() {
        const active = this.activePlayers();
        if (active.length<2) return false;
        this.pinned = active[(active.indexOf(this.selected)+1)%active.length];
        this.update();
        return true;
    }

    update() {
        const active = this.activePlayers();
        if (!active.includes(this.pinned)) this.pinned = null;
        const recent = active.filter(p=>p.status==='Playing').sort((a,b)=>b.started-a.started);
        const entry = this.pinned ?? recent[0] ?? (active.includes(this.selected)?this.selected:active[0]);
        this.selected = entry ?? null;
        this.count = active.length;
        this.current = entry?.proxy ?? null;
        this.sourceName = entry?.identity ?? '';
        this.playing = entry?.status === 'Playing';
        this.length = entry?.length ?? 0;
        this.artist = entry?.artist ?? '';
        const allowed = key => !!this.current && !!read(this.current,'CanControl') && !!read(this.current,key);
        this.canSeek = this.length > 0 && allowed('CanSeek');
        this.toggle.showPause(this.playing);
        this.toggle.accessible_name = this.playing ? 'Pause' : 'Play';
        for (const [btn,key] of [[this.prev,'CanGoPrevious'],[this.next,'CanGoNext'],
            [this.toggle,this.playing?'CanPause':'CanPlay']]) {
            btn.reactive = btn.can_focus = allowed(key);
            btn.opacity = btn.reactive ? 255 : 85;
        }
        this.actor.accessible_name = entry ? [entry.title,entry.artist || this.sourceName].join(' — ') : '';
        this.title.text = entry?.title ?? '';
        this.actor.visible = !!entry;
        this.onUpdate?.();
    }

    detach() {
        if (this.cancel.is_cancelled()) return;
        this.onUpdate = null;
        this.cancel.cancel();
        this.bus.signal_unsubscribe(this.watch);
        for (const name of this.players.keys()) this.remove(name);
    }

    destroy() {
        this.detach();
        this.title.destroy();
        this.actor.destroy();
    }
}
