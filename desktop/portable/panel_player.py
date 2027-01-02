# SPDX-License-Identifier: GPL-2.0-or-later
"""Event-driven local MPRIS support. No player subprocesses or album downloads."""
import time
from gi.repository import Gio, GLib

PLAYER = 'org.mpris.MediaPlayer2.Player'
PREFIX = 'org.mpris.MediaPlayer2.'
PATH = '/org/mpris/MediaPlayer2'
BUS = 'org.freedesktop.DBus'


class Player:
    def __init__(self, proxy, changed):
        self.proxy = proxy
        self.changed = changed
        self.name = proxy.get_name().removeprefix(PREFIX).split('.')[0]
        self._events = [proxy.connect('g-properties-changed', self._updated),
                        proxy.connect('g-signal', self._signal)]
        self.track = None
        self.position = self.started = self.last_play = 0
        self.playing = False
        self.rate = 1
        self._read(True)

    def close(self):
        for event in self._events:
            self.proxy.disconnect(event)

    def _get(self, key, default=None):
        value = self.proxy.get_cached_property(key)
        return default if value is None else value.unpack()

    def _read(self, fresh=False):
        now = time.monotonic()
        meta = self._get('Metadata', {})
        self.title = str(meta.get('xesam:title') or self.name)
        artist = meta.get('xesam:artist') or []
        self.artist = ', '.join(map(str,artist)) if isinstance(artist, list) else str(artist)
        track = meta.get('mpris:trackid')
        self.duration = max(0, meta.get('mpris:length',0)/1e6)
        playing = self._get('PlaybackStatus') == 'Playing'
        if track != self.track or fresh:
            self.position = max(0, self._get('Position',0)/1e6)
        elif self.playing:
            self.position += (now-self.started)*self.rate
        if playing and not self.playing:
            self.last_play = now
        self.playing, self.track, self.started = playing, track, now
        self.rate = self._get('Rate',1.)
        self.seekable = (self.duration > 0 and self._get('CanSeek',False)
                         and isinstance(track,str) and GLib.Variant.is_object_path(track))

    def _updated(self, proxy, props, invalidated):
        last = self.track
        self._read('Position' in props.unpack())
        if last != self.track and self.track:
            self.refresh_position()
        self.changed()

    def _signal(self, proxy, sender, name, args):
        if name == 'Seeked':
            self.position = args.unpack()[0]/1e6
            self.started = time.monotonic()
            self.changed()

    def elapsed(self, now):
        position = self.position + ((now-self.started)*self.rate if self.playing else 0)
        return max(0, min(position,self.duration) if self.duration else position)

    def refresh_position(self):
        track, start = self.track, self.started

        def reply(proxy, result):
            try:
                position, = proxy.call_finish(result).unpack()
            except GLib.Error:
                return
            if self.track == track and self.started == start:
                self.position, self.started = position/1e6, time.monotonic()
                self.changed()

        self.proxy.call('org.freedesktop.DBus.Properties.Get', GLib.Variant('(ss)',(PLAYER,'Position')),
                        Gio.DBusCallFlags.NO_AUTO_START, 1500, None, reply)

    def command(self, action, args=None):
        self.proxy.call(action, args, Gio.DBusCallFlags.NO_AUTO_START, 1800, None, None)

    def seek(self, fraction):
        if self.seekable:
            usec = int(max(0,min(1,fraction))*self.duration*1e6)
            self.command('SetPosition', GLib.Variant('(ox)',(self.track,usec)))
            self.position, self.started = usec/1e6, time.monotonic()
            self.changed()


class Players:
    def __init__(self, changed):
        self.changed = changed
        self.current = None
        self.clients, self.loading = {}, {}
        self.cancel = Gio.Cancellable()
        self.bus = None
        self.subscription = None
        Gio.bus_get(Gio.BusType.SESSION, self.cancel, self._ready)

    def close(self):
        self.cancel.cancel()
        if self.bus and self.subscription:
            self.bus.signal_unsubscribe(self.subscription)
        for client in self.clients.values():
            client.close()
        self.clients.clear()
        self.current = None

    def _ready(self, _, result):
        try:
            self.bus = Gio.bus_get_finish(result)
        except GLib.Error:
            return
        if self.cancel.is_cancelled():
            return
        self.subscription = self.bus.signal_subscribe(
            BUS, BUS, 'NameOwnerChanged', '/org/freedesktop/DBus', 'org.mpris.MediaPlayer2',
            Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE, self._owner)
        self.bus.call(BUS, '/org/freedesktop/DBus', BUS, 'ListNames', None,
                      GLib.VariantType.new('(as)'), Gio.DBusCallFlags.NONE, 2000,
                      self.cancel, self._names)

    def _names(self, bus, result):
        try:
            names, = bus.call_finish(result).unpack()
        except GLib.Error:
            return
        for name in names:
            if name.startswith(PREFIX):
                self._add(name)

    def _owner(self, bus, sender, path, interface, method, args):
        name, before, after = args.unpack()
        if not name.startswith(PREFIX):
            return
        if before:
            self.loading.pop(name,None)
            old = self.clients.pop(name,None)
            if old:
                old.close()
                self._select()
        if after:
            self._add(name)

    def _add(self, name):
        if name in self.loading or name in self.clients or self.cancel.is_cancelled():
            return
        token = self.loading[name] = object()

        def ready(_, result):
            if self.loading.get(name) is not token or self.cancel.is_cancelled():
                return
            del self.loading[name]
            try:
                proxy = Gio.DBusProxy.new_finish(result)
            except GLib.Error:
                return
            if proxy.get_name_owner():
                self.clients[name] = Player(proxy,self._select)
                self._select()

        Gio.DBusProxy.new(self.bus, Gio.DBusProxyFlags.DO_NOT_AUTO_START, None,
                          name, PATH, PLAYER, self.cancel, ready)

    def _select(self):
        self.current = max(self.clients.values(), key=lambda c: (c.playing,c.last_play), default=None)
        if not self.cancel.is_cancelled():
            self.changed()

    def cycle(self):
        players = list(self.clients.values())
        if len(players)>1:
            self.current = players[(players.index(self.current)+1)%len(players)]
            self.changed()
