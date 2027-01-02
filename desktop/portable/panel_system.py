# SPDX-License-Identifier: GPL-2.0-or-later
"""Event sources and portable shell controls for the compact system menu."""
from pathlib import Path
import os
import re
import shutil

from gi.repository import Gio, GLib


def run(command, callback=None):
    """Do not block the GTK frame clock or pass user text to a shell."""
    flags = Gio.SubprocessFlags.STDERR_SILENCE
    flags |= Gio.SubprocessFlags.STDOUT_PIPE if callback else Gio.SubprocessFlags.STDOUT_SILENCE
    try:
        sub = Gio.Subprocess.new(command, flags)
    except GLib.Error:
        if callback:
            callback('')
        return

    def ready(process, result):
        try:
            _, stdout, _ = process.communicate_utf8_finish(result)
        except GLib.Error:
            stdout = ''
        callback(stdout or '')

    if callback:
        sub.communicate_utf8_async(None, None, ready)


def usage():
    samples = []
    try:
        fields = dict(line.split(':',1) for line in Path('/proc/meminfo').read_text().splitlines())
        total,free = (int(fields[key].split()[0]) for key in ('MemTotal','MemAvailable'))
        samples.append(('Memory', 1-free/total, f'{(total-free)/2**20:.1f} / {total/2**20:.1f} GiB'))
    except (KeyError, OSError, ValueError, ZeroDivisionError):
        pass
    try:
        fs = shutil.disk_usage('/')
        samples.append(('Root disk', fs.used/fs.total, f'{fs.used/2**30:.1f} / {fs.total/2**30:.1f} GiB'))
    except (OSError, ZeroDivisionError):
        pass
    return samples


def cpu_ticks():
    try:
        with open('/proc/stat') as info:
            fields = list(map(int, info.readline().split()[1:9]))
        return sum(fields), sum(fields[3:5])
    except (OSError, ValueError):
        return 0,0


class System:
    def __init__(self, panel):
        self.panel = panel
        self.stopped = False
        self.monitor = Gio.NetworkMonitor.get_default()
        self.network_event = self.monitor.connect('network-changed', lambda *_: self.changed())
        self.volume = self.battery = None
        self.muted = False
        self.cpu = None
        self.loads = []
        self.last = cpu_ticks()
        self.speaker = shutil.which('wpctl')
        self.settings = self._settings()
        self.read_audio()
        self.read_battery()

    def _settings(self):
        desktop = os.getenv('XDG_CURRENT_DESKTOP', '').lower()
        choices = [('kde','systemsettings'), ('xfce','xfce4-settings-manager'),
                   ('cinnamon','cinnamon-settings'), ('mate','mate-control-center'),
                   ('lxqt','lxqt-config'), ('gnome','gnome-control-center')]
        return next((path for key,cmd in choices if key in desktop and (path:=shutil.which(cmd))), None)

    def changed(self):
        if not self.stopped:
            self.panel.redraw()

    def close(self):
        self.stopped = True
        self.monitor.disconnect(self.network_event)

    def read_audio(self):
        if not self.speaker or self.stopped:
            return

        def updated(output):
            m = re.search(r'Volume:\s*(\d+(?:\.\d+)?)',output)
            volume = max(0,min(1,float(m[1]))) if m else None
            mute = 'MUTED' in output
            if (self.volume,self.muted)!=(volume,mute):
                self.volume,self.muted = volume,mute
                self.changed()

        run([self.speaker,'get-volume','@DEFAULT_AUDIO_SINK@'],updated)

    def audio(self,volume=None):
        if self.speaker and self.volume is not None:
            op,amount = ('set-volume',f'{max(0,min(1,volume)):.2f}') if volume is not None else ('set-mute','toggle')
            run([self.speaker,op,'@DEFAULT_AUDIO_SINK@',amount],lambda _:self.read_audio())

    def read_battery(self):
        value = None
        try:
            for bat in Path('/sys/class/power_supply').glob('BAT*/capacity'):
                value = max(0,min(100,int(bat.read_text())))
                break
        except (ValueError, OSError):
            pass
        if self.battery != value:
            self.battery = value
            self.changed()

    def read_usage(self):
        total, idle = cpu_ticks()
        steps = total-self.last[0]
        if steps>0:
            self.cpu = max(0,min(1,1-(idle-self.last[1])/steps))
        self.last = total,idle
        self.loads = usage()
        if self.cpu is not None:
            self.loads.insert(0, ('CPU',self.cpu, f'{self.cpu:.0%}'))
