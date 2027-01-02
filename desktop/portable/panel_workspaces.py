# SPDX-License-Identifier: GPL-2.0-or-later
"""Workspace rail. Consume WM events only when the current session supports them."""
import json
import os
from pathlib import Path
import shutil
import re
from gi.repository import Gio, GLib, Gtk

KWIN_DESKTOPS = 'org.kde.KWin.VirtualDesktopManager'
PROPERTIES = 'org.freedesktop.DBus.Properties'


def kwin_desktops(props):
    # KWin can reorder or rename desktops. Only the UUID is stable.
    current = props.get('current')
    ids = [row[1] for row in sorted(props.get('desktops', []))]
    return (ids, ids.index(current)) if current in ids else ([], 0)


def niri_desktops(rows, focused=None):
    # niri's IPC uses stable IDs for events and output-local indices for actions.
    target = next((r for r in rows if (r['id'] == focused if focused is not None
                                       else r.get('is_focused'))), None)
    if target is None:
        return [], 0
    ids = sorted(r['idx'] for r in rows if r['output'] == target['output'])
    return ids, ids.index(target['idx'])


def numbered(payload, active=None):
    """Never feed workspace names or shell syntax back to a compositor."""
    current = active
    ids = []
    for row in payload:
        number = row.get('num', row.get('id'))
        if type(number) is not int or not 0 <= number <= 2147483647:
            continue
        ids.append(number)
        if row.get('focused'):
            current = number
    ids = sorted(set(ids))
    return (ids, ids.index(current)) if current in ids else ([],0)


class Workspaces:
    def __init__(self, panel):
        self.panel = panel
        self.ids = [0]
        self.active = 0
        self.events = []
        self.overlap = getattr(panel.app, 'image', True) is None
        self.covered = False
        self.windows = {}
        self.queued = None
        self.desktop = None
        self.wm = self.sway = self.hypr = None
        self.niri = None
        self.niri_rows = []
        self.kwin = None
        self.kwin_signal = None
        self.shell = self.connection = None
        self.cancel = Gio.Cancellable()
        self.generation = 0
        self.pending = set()
        if not panel.app.layer:
            catalog = getattr(panel.app,'catalog',None)
            self.desktop = getattr(getattr(catalog,'windows',None),'screen',None)
            if self.desktop:
                for signal in ('active-workspace-changed','active-window-changed',
                               'workspace-created','workspace-destroyed',
                               'window-opened','window-closed'):
                    self.events.append(self.desktop.connect(signal,self.refresh))
            else:
                self.wm = shutil.which('wmctrl')
        elif os.getenv('NIRI_SOCKET') and shutil.which('niri'):
            self.niri = shutil.which('niri')
            try:
                self.shell = Gio.Subprocess.new(
                    [self.niri, 'msg', '--json', 'event-stream'],
                    Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
                self._watch(self.shell.get_stdout_pipe())
            except GLib.Error:
                self.shell = None
        elif os.getenv('SWAYSOCK'):
            self.sway = shutil.which('swaymsg')
            if self.sway:
                try:
                    self.shell = Gio.Subprocess.new(
                        [self.sway,'-r','-m','-t','subscribe','["workspace"]'],
                        Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
                    self._watch(self.shell.get_stdout_pipe())
                except GLib.Error:
                    self.shell = None
        elif signature := os.getenv('HYPRLAND_INSTANCE_SIGNATURE'):
            self.hypr = shutil.which('hyprctl')
            if self.hypr and re.fullmatch('[a-zA-Z0-9._-]+',signature):
                path = Path(GLib.get_user_runtime_dir())/'hypr'/signature/'.socket2.sock'
                client = Gio.SocketClient.new()
                client.connect_async(Gio.UnixSocketAddress.new(str(path)),self.cancel,self._connected)
        elif 'KDE' in os.getenv('XDG_CURRENT_DESKTOP', '').upper().split(':'):
            Gio.DBusProxy.new_for_bus(Gio.BusType.SESSION,
                Gio.DBusProxyFlags.DO_NOT_AUTO_START | Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
                None, 'org.kde.KWin', '/VirtualDesktopManager', KWIN_DESKTOPS,
                self.cancel, self._kwin_ready)
        self.refresh()

    def _kwin_ready(self, _, result):
        try:
            proxy = Gio.DBusProxy.new_for_bus_finish(result)
        except GLib.Error:
            return
        if not self.cancel.is_cancelled():
            self.kwin = proxy
            self.kwin_signal = proxy.connect('g-signal', self.refresh)
            self.refresh()

    def _kwin_state(self, proxy, result, epoch):
        try:
            properties, = proxy.call_finish(result).unpack()
            if epoch == self.generation and not self.cancel.is_cancelled():
                self._update(*kwin_desktops(properties))
        except GLib.Error:
            return

    def close(self):
        self.cancel.cancel()
        if self.kwin_signal:
            self.kwin.disconnect(self.kwin_signal)
        if self.queued:
            GLib.source_remove(self.queued)
        for win, events in self.windows.items():
            for token in events:
                win.disconnect(token)
        self.windows.clear()
        for event in self.events:
            self.desktop.disconnect(event)
        if self.shell:
            self.shell.force_exit()
        if self.connection:
            self.connection.close(None)
        for sub in list(self.pending):
            sub.force_exit()

    def _connected(self,client,result):
        try:
            self.connection = client.connect_finish(result)
        except GLib.Error:
            return
        self._watch(self.connection.get_input_stream())

    def _watch(self,stream):
        stream = Gio.DataInputStream.new(stream)
        stream.read_line_async(GLib.PRIORITY_DEFAULT,self.cancel,self._event)

    def _event(self,stream,result):
        try:
            line,_ = stream.read_line_finish_utf8(result)
        except GLib.Error:
            return
        if line is None or self.cancel.is_cancelled():
            return
        if self.niri:
            try:
                event = json.loads(line)
                if 'WorkspacesChanged' in event:
                    self.niri_rows = event['WorkspacesChanged']['workspaces']
                    self._update(*niri_desktops(self.niri_rows))
                elif event.get('WorkspaceActivated', {}).get('focused'):
                    self._update(*niri_desktops(self.niri_rows, event['WorkspaceActivated']['id']))
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        elif self.sway or line.startswith(('workspace','createworkspace','destroyworkspace',
                                         'focusedmon','moveworkspace')):
            self.refresh()
        stream.read_line_async(GLib.PRIORITY_DEFAULT,self.cancel,self._event)

    def _request(self,args,cb):
        epoch = self.generation
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE
        try:
            sub = Gio.Subprocess.new(args,flags)
        except GLib.Error:
            return
        self.pending.add(sub)

        def finish(sub,result):
            self.pending.discard(sub)
            try:
                _,output,_ = sub.communicate_utf8_finish(result)
                if sub.get_successful() and epoch==self.generation and not self.cancel.is_cancelled():
                    cb(json.loads(output))
            except (ValueError,TypeError,AttributeError,GLib.Error):
                return

        sub.communicate_utf8_async(None,self.cancel,finish)

    def _update(self,ids,current):
        if ids and (ids,current)!=(self.ids,self.active) and not self.cancel.is_cancelled():
            self.ids, self.active = ids,current
            self.panel.redraw()

    def _queue_visibility(self, *_):
        if not self.queued:
            self.queued = GLib.idle_add(self._visibility)

    def _visibility(self):
        self.queued = None
        # Some tilers stack newly mapped clients over override-redirect
        # windows. Restore our order only in response to a real client change.
        app = self.panel.app
        focused = self.desktop.get_active_window()
        if focused and not focused.is_fullscreen() and not focused.is_skip_tasklist():
            for surface in (self.panel, app.dock, app.launcher):
                if surface.win.get_mapped():
                    surface.win.get_window().raise_()
        active = self.desktop.get_active_workspace()
        if not active:
            return False
        monitor = self.panel.app.monitor
        g, scale = monitor.get_geometry(), monitor.get_scale_factor()
        overlap = False
        for win in self.windows:
            if win.is_skip_tasklist() or win.is_minimized() or not win.is_visible_on_workspace(active):
                continue
            x, y, w, h = win.get_geometry()
            if (x < (g.x + g.width)*scale and x+w > g.x*scale
                    and y < (g.y + 54)*scale and y+h > g.y*scale):
                overlap = True
                break
        if overlap != self.covered:
            self.covered = overlap
            self.overlap = overlap or app.image is None
            self.panel.redraw()
        return False

    def refresh(self,*_):
        if self.cancel.is_cancelled():
            return
        self.generation += 1
        if self.desktop:
            live = set(self.desktop.get_windows())
            for win in self.windows.keys() - live:
                for token in self.windows.pop(win):
                    win.disconnect(token)
            for win in live - self.windows.keys():
                self.windows[win] = [win.connect(event, self._queue_visibility) for event in
                                     ('geometry-changed', 'state-changed', 'workspace-changed')]
            self._queue_visibility()
            active = self.desktop.get_active_workspace()
            if active:
                self._update(list(range(self.desktop.get_workspace_count())),active.get_number())
        elif self.kwin:
            self.kwin.call(PROPERTIES+'.GetAll', GLib.Variant('(s)', (KWIN_DESKTOPS,)),
                           Gio.DBusCallFlags.NONE, 1500, self.cancel, self._kwin_state,
                           self.generation)
        elif self.wm:
            screen = self.panel.win.get_screen()
            if hasattr(screen,'get_number_of_desktops') and hasattr(screen,'get_current_desktop'):
                count = min(512,max(1,screen.get_number_of_desktops()))
                self._update(list(range(count)),min(count-1,max(0,screen.get_current_desktop())))
        elif self.sway:
            self._request([self.sway,'-r','-t','get_workspaces'],
                          lambda data:self._update(*numbered(data)))
        elif self.hypr:
            def workspaces(active):
                self._request([self.hypr,'-j','workspaces'],
                              lambda data:self._update(*numbered(data,active.get('id'))))
            self._request([self.hypr,'-j','activeworkspace'],workspaces)

    def switch(self,index):
        if not 0<=index<len(self.ids):
            return
        n = self.ids[index]
        if self.kwin and isinstance(n, str):
            self.kwin.call(PROPERTIES+'.Set', GLib.Variant('(ssv)',
                (KWIN_DESKTOPS, 'current', GLib.Variant('s', n))),
                Gio.DBusCallFlags.NONE, 1500, self.cancel, None)
            return
        if self.desktop:
            target = self.desktop.get_workspace(n)
            if target:
                target.activate(Gtk.get_current_event_time())
            return
        if self.niri:
            args = [self.niri, 'msg', 'action', 'focus-workspace', str(n)]
        elif self.sway:
            args = [self.sway,'workspace','number',str(n)]
        elif self.hypr:
            native = getattr(self.panel.app.launcher, 'native', None)
            if native and native.lua and type(n) is int:
                args = [self.hypr,'dispatch',f'hl.dsp.focus({{workspace={n}}})']
            else:
                args = [self.hypr,'dispatch','workspace',str(n)]
        elif self.wm:
            args = [self.wm,'-s',str(n)]
        else:
            return
        def done(process,result):
            try:
                process.wait_finish(result)
                if self.wm:
                    self.refresh()
            except GLib.Error:
                pass
        try:
            sub = Gio.Subprocess.new(args,Gio.SubprocessFlags.STDOUT_SILENCE|Gio.SubprocessFlags.STDERR_SILENCE)
            sub.wait_async(self.cancel,done)
        except GLib.Error:
            return
