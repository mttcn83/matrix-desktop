# SPDX-License-Identifier: GPL-2.0-or-later
"""On-demand native Wayland window lists. Only compositor IDs enter focus requests."""
from dataclasses import dataclass
import json
import os
import re
import shutil

from gi.repository import GLib, Gio


@dataclass(frozen=True)
class Window:
    ident: object
    app_id: str
    title: str
    focused: bool


BACKENDS = {
    'sway': ('SWAYSOCK', 'swaymsg', '-r', '-t', 'get_tree'),
    'hyprland': ('HYPRLAND_INSTANCE_SIGNATURE', 'hyprctl', '-j', 'clients'),
    'niri': ('NIRI_SOCKET', 'niri', 'msg', '--json', 'windows'),
}


def focus_args(wm, ident, lua=False):
    if wm == 'hyprland':
        if isinstance(ident, str) and re.fullmatch(r'0x[0-9a-fA-F]{1,16}', ident) and int(ident, 16):
            if lua:
                return ['dispatch', f'hl.dsp.focus({{window="address:{ident}"}})']
            return ['dispatch', 'focuswindow', 'address:' + ident]
    elif type(ident) is int and 0 < ident < 2**64:
        if wm == 'sway':
            return ['-r', '-t', 'command', f'[con_id={ident}] focus']
        if wm == 'niri':
            return ['msg', 'action', 'focus-window', '--id', str(ident)]
    raise ValueError('Invalid window ID')


def _sway_views(tree):
    pending = [tree]
    while pending:
        row = pending.pop()
        if not isinstance(row, dict) or (row.get('type') == 'workspace' and
                                         row.get('name') == '__i3_scratch'):
            continue
        for field in ('floating_nodes', 'nodes'):
            children = row.get(field)
            if isinstance(children, list):
                pending.extend(reversed(children))
        if row.get('type') not in ('con', 'floating_con'):
            continue
        props = row.get('window_properties')
        app = row.get('app_id') or (props.get('class') if isinstance(props, dict) else None)
        if app or row.get('window') or row.get('pid'):
            yield row.get('id'), app, row.get('name'), row.get('focused')


def parse_windows(wm, data):
    if wm == 'sway' and isinstance(data, dict):
        views = _sway_views(data)
    elif wm == 'hyprland' and isinstance(data, list):
        views = ((row.get('address'), row.get('class') or row.get('initialClass'),
                  row.get('title'), row.get('focusHistoryID') == 0)
                 for row in data if isinstance(row, dict) and row.get('mapped', True)
                 and not row.get('hidden'))
    elif wm == 'niri' and isinstance(data, list):
        views = ((row.get('id'), row.get('app_id'), row.get('title'), row.get('is_focused'))
                 for row in data if isinstance(row, dict))
    else:
        raise ValueError('Unexpected window list')
    result = {}
    for ident, app, title, focused in views:
        try:
            focus_args(wm, ident)
        except ValueError:
            continue
        app = app if isinstance(app, str) else ''
        title = ' '.join(title.split()) if isinstance(title, str) else ''
        if title or app:
            result[ident] = Window(ident, app, title or app, focused is True)
    return sorted(result.values(), key=lambda row: not row.focused)


class NativeWindows:
    def __init__(self, wm, command):
        self.wm = wm
        self.command = command
        self.lua = False
        if wm == 'hyprland':
            # Both config providers exist on the same compositor version.
            # Ask the active instance once, without blocking the GTK thread.
            from panel_system import run
            run([command[0], 'systeminfo'], self._provider)
        self.pending = None
        self.timer = None
        self.rows = []
        self.status = ''

    def _provider(self, output):
        self.lua = any(line.strip() == 'configProvider: lua' for line in output.splitlines())

    @classmethod
    def detect(cls):
        sessions = [k for k, (env, *_) in BACKENDS.items() if os.getenv(env)]
        desktops = os.getenv('XDG_CURRENT_DESKTOP', '').lower().split(':')
        if len(sessions) > 1:
            sessions = [k for k in sessions if k in desktops]
        if len(sessions) == 1:
            wm = sessions[0]
            _, exe, *options = BACKENDS[wm]
            if path := shutil.which(exe):
                return cls(wm, [path, *options])
        return None

    def clear(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        if self.pending:
            self.pending.force_exit()
            self.pending = None
        self.rows = []
        self.status = ''

    def _request(self, argv, callback):
        self.clear()
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE
        try:
            self.pending = Gio.Subprocess.new(argv, flags)
        except GLib.Error:
            callback(None)
            return

        def timeout():
            self.timer = None
            self.clear()
            callback(None)
            return False

        def done(proc, result):
            output = None
            try:
                _, stdout, _ = proc.communicate_utf8_finish(result)
                if proc.get_successful():
                    output = stdout
            except GLib.Error:
                pass
            if proc == self.pending:
                GLib.source_remove(self.timer)
                self.timer = None
                self.pending = None
                callback(output)

        self.timer = GLib.timeout_add(2500, timeout)
        self.pending.communicate_utf8_async(None, None, done)

    def refresh(self, redraw):
        def apply(output):
            try:
                self.rows = parse_windows(self.wm, json.loads(output))
                self.status = '' if self.rows else 'No open windows'
            except (ValueError, TypeError, RecursionError):
                self.status = 'Window list unavailable · F5 to retry'
            redraw()

        self._request(self.command, apply)
        if self.pending:
            self.status = 'Loading windows…'

    def focus(self, window):
        def finished(output):
            if output is None or (self.wm == 'hyprland' and output.strip() != 'ok'):
                print('Matrix launcher: could not focus window')

        self._request([self.command[0], *focus_args(self.wm, window.ident, self.lua)], finished)
