#!/usr/bin/python3 -I
"""World time comparisons and a stopwatch using the suspend-aware Linux clock."""
import json
import math
import os
from pathlib import Path
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Adw, Gdk, GLib, Gtk, Window, accessible, box, button, label, run, scroll, segments


def boot_time():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def boot_id():
    try:
        return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except OSError:
        return None


def duration(ns):
    seconds, hundredths = divmod(ns // 10_000_000, 100)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    prefix = f'{hours:02d}:' if hours else ''
    return f'{prefix}{minutes:02d}:{seconds:02d}.{hundredths:02d}'


def offset(delta):
    minutes = int(delta.total_seconds() / 60)
    hours, remainder = divmod(abs(minutes), 60)
    tail = f':{remainder:02d}' if remainder else ''
    return ('−' if minutes < 0 else '+') + str(hours) + tail


def city(zone):
    return zone.rsplit('/', 1)[-1].replace('_', ' ')


def get_zones(keys):
    zones = {}
    for key in keys:
        if not isinstance(key, str):
            continue
        try:
            zones[key] = ZoneInfo(key)
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return zones


class Stopwatch:
    def __init__(self, source=boot_time):
        self.now = source
        self.reset()

    def reset(self):
        self.elapsed = 0
        self.started = None
        self.laps = []

    def read(self):
        if self.started is None:
            return self.elapsed
        return self.elapsed + self.now() - self.started

    def toggle(self):
        if self.started is None:
            self.started = self.now()
        else:
            self.elapsed = self.read()
            self.started = None

    def lap(self):
        if self.started is not None:
            self.laps.append(self.read())

    def snapshot(self):
        tick = self.now()
        running = self.started is not None
        elapsed = self.elapsed + (tick - self.started if running else 0)
        return {'elapsed': elapsed, 'laps': self.laps, 'running': running, 'at': tick, 'boot': boot_id()}

    def restore(self, data):
        if not isinstance(data, dict):
            return
        elapsed, laps, tick = (data.get(k) for k in ('elapsed', 'laps', 'at'))
        if not isinstance(elapsed, int) or elapsed < 0 or not isinstance(laps, list):
            return
        if not all(isinstance(lap, int) and 0 <= lap <= elapsed for lap in laps) or laps != sorted(laps):
            return
        self.elapsed = elapsed
        self.laps = laps
        self.started = None
        if (data.get('running') and data.get('boot') and data['boot'] == boot_id()
                and isinstance(tick, int) and 0 <= tick <= self.now()):
            self.started = tick


# A 5×7 face with a one-column signal separator. Each integer is a lit row.
DIGITS = {
    '0': (14, 17, 17, 17, 17, 17, 14), '1': (4, 12, 4, 4, 4, 4, 14),
    '2': (14, 17, 1, 2, 4, 8, 31), '3': (30, 1, 1, 14, 1, 1, 30),
    '4': (2, 6, 10, 18, 31, 2, 2), '5': (31, 16, 16, 30, 1, 1, 30),
    '6': (14, 16, 16, 30, 17, 17, 14), '7': (31, 1, 2, 4, 8, 8, 8),
    '8': (14, 17, 17, 14, 17, 17, 14), '9': (14, 17, 17, 15, 1, 1, 14),
    ':': (0, 0, 1, 0, 1, 0, 0), '.': (0, 0, 0, 0, 0, 0, 1),
}
FISH = ('       ##    ', '#    ######  ', '##  ###@#### ',
        ' ###@#@@## ##', '##  #@@##### ', '#    ######  ', '       ##    ')


def dot(cr, x, y, radius):
    cr.new_sub_path()
    cr.arc(x, y, radius, 0, math.tau)


class Display(Gtk.DrawingArea):
    def __init__(self, roll=False):
        super().__init__(content_height=100, hexpand=True, css_classes=['clock-readout'])
        self.digits = ''
        self.swim = None
        self.previous = ''
        self.roll = roll
        self.rolling_since = None
        self.set_draw_func(self.draw)
        click = Gtk.GestureClick(button=1)
        click.connect('pressed', self.visit)
        self.add_controller(click)

    def show_time(self, digits):
        if self.digits == digits:
            return
        if (self.roll and self.digits and self.get_mapped() and
                self.get_settings().get_property('gtk-enable-animations')):
            self.previous = self.digits
            if self.rolling_since is None:
                self.add_tick_callback(self.roll_digits)
            self.rolling_since = time.monotonic()
        if self.digits.partition('.')[0] != digits.partition('.')[0]:
            accessible(self, digits.partition('.')[0])
        self.digits = digits
        self.queue_draw()

    def roll_digits(self, *_):
        if time.monotonic() - self.rolling_since >= .175:
            self.rolling_since = None
        self.queue_draw()
        return self.rolling_since is not None

    def visit(self, _, count, x, y):
        if count == 2 and self.swim is None:
            self.swim = time.monotonic()
            if self.get_settings().get_property('gtk-enable-animations'):
                self.add_tick_callback(self.animate)
            else:
                self.queue_draw()
                GLib.timeout_add(1400, self.finish)

    def animate(self, *_):
        if time.monotonic() - self.swim >= 2.4:
            return self.finish()
        self.queue_draw()
        return GLib.SOURCE_CONTINUE

    def finish(self):
        self.swim = None
        self.queue_draw()
        return GLib.SOURCE_REMOVE

    def draw(self, area, cr, width, height):
        if not self.digits:
            return
        color = self.get_color()
        ink = color.red, color.green, color.blue
        cols = sum(6 if c.isdigit() else 2 for c in self.digits) - 1
        pitch = min((width - 16) / cols, height / 7, 13)
        cr.translate(width / 2 - (cols - 1) * pitch / 2, height / 2 - pitch * 3)
        cr.scale(pitch, pitch)
        if self.swim is not None:
            moving = self.get_settings().get_property('gtk-enable-animations')
            t = (time.monotonic() - self.swim) / 2.4 if moving else 0.5
            cr.translate((cols + 13) * t - 13, .35 * math.sin(t * math.tau * 2))
            for y, row in enumerate(FISH):
                for x, c in enumerate(row):
                    if c != ' ':
                        cr.set_source_rgb(*((1, .26, .21) if c == '@' else ink))
                        dot(cr, x, y, .4)
                        cr.fill()
            return
        progress = 1.0
        if self.rolling_since is not None:
            progress = 1 - max(0, 1 - (time.monotonic() - self.rolling_since) / .175) ** 3
        x = 0
        for index, char in enumerate(self.digits):
            if progress < 1 and self.previous[index] != char:
                cr.save()
                cr.rectangle(x - .5, -.5, 5, 7)
                cr.clip()
                self.symbol(cr, self.previous[index], x, -progress * 8, ink)
                self.symbol(cr, char, x, (1 - progress) * 8, ink)
                cr.restore()
            else:
                self.symbol(cr, char, x, 0, ink)
            x += 6 if char.isdigit() else 2

    @staticmethod
    def symbol(cr, char, x, y, ink):
        size = 5 if char.isdigit() else 1
        cr.set_source_rgb(*(ink if size == 5 else (1, .26, .21)))
        for row, bits in enumerate(DIGITS[char]):
            for col in range(size):
                if bits & (1 << (size - 1 - col)):
                    dot(cr, x + col, row + y, .39)
        cr.fill()


class CityRow(Gtk.Box):
    def __init__(self, key, remove):
        super().__init__(spacing=16, css_classes=['clock-row'])
        self.day = Gtk.Image(pixel_size=21)
        self.offset = label('', 'subtle', xalign=0, shorten=True)
        self.time = label('', 'clock-time')
        self.ribbon = Gtk.DrawingArea(content_width=130, hexpand=True,
                                      valign=Gtk.Align.CENTER, content_height=24)
        self.ribbon.set_draw_func(self.draw)
        self.ribbon.set_tooltip_text('Midnight to midnight. Bright dots mark 06:00 to 18:00.')
        self.info = box(label(city(key), 'city', shorten=True), self.offset, vertical=True,
                        spacing=2, width_request=142)
        self.info.set_tooltip_text(key)
        self.minutes = 0
        self.append(self.day)
        self.append(self.info)
        self.append(self.ribbon)
        self.append(self.time)
        self.append(button('Remove ' + city(key), lambda: remove(key), 'window-close'))

    def update(self, local, there):
        key = (there.date(), there.hour, there.minute, there.utcoffset(), local.utcoffset())
        if getattr(self, 'last', None) == key:
            return
        self.last = key
        self.time.set_text(there.strftime('%H:%M'))
        self.minutes = there.hour * 60 + there.minute
        self.day.set_from_icon_name(('weather-clear' if 6 <= there.hour < 18
                                     else 'weather-clear-night') + '-symbolic')
        delta = there.utcoffset() - local.utcoffset()
        difference = offset(delta) + ' h' if delta else 'Same time'
        self.offset.set_text(f"{there.strftime('%a %d')}   ·   {difference}")
        self.ribbon.queue_draw()

    def draw(self, area, cr, width, height):
        # Local midnight on the left, noon at the center, midnight on the right.
        gap = width / 48
        color = area.get_color()
        for i in range(48):
            cr.set_source_rgba(color.red, color.green, color.blue, .67 if 12 <= i < 36 else .2)
            dot(cr, (i + .5) * gap, height / 2, min(2, gap * .34))
            cr.fill()
        cr.set_source_rgb(1, .26, .21)
        x = max(1.5, min(width - 1.5, self.minutes / 1440 * width))
        for dy in (-5, 0, 5):
            dot(cr, x, height / 2 + dy, 1.5)
        cr.fill()


class Clock(Window):
    def __init__(self, app):
        super().__init__(app, 'Matrix Clock', 720, 596)
        self.file = Path(GLib.get_user_config_dir()) / 'matrix-clock' / 'clocks.json'
        self.watch = Stopwatch()
        self.wake = self.ticker = None
        self.restore_watch = False
        self.writable = True
        self.rows = {}
        self.zones = get_zones(['Europe/London', 'Asia/Kathmandu', 'Asia/Tokyo', 'America/New_York'])
        self.load()
        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                               transition_duration=160, vexpand=True)
        self.pages.add_named(self.world(), 'world')
        self.pages.add_named(self.stopwatch(), 'watch')
        self.section = segments(['World', 'Stopwatch'], self.switch)
        self.add_city = button('Add a city or time zone (Ctrl+N)', self.choose, 'list-add')
        self.copy = button('Copy times', self.copy_times, 'edit-copy')
        self.copy.set_visible(False)
        self.brand = label('CLOCK', 'brand')
        heading = Gtk.CenterBox(start_widget=self.brand, center_widget=self.section,
            end_widget=box(self.add_city, self.copy, Gtk.WindowControls(side=Gtk.PackType.END)),
            css_classes=['top'])
        self.overlay.set_child(box(Gtk.WindowHandle(child=heading), self.pages, vertical=True))
        self.narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 530px'))
        self.narrow.add_setter(self.brand, 'visible', False)
        self.narrow.connect('apply', lambda *_: self.compact(True))
        self.narrow.connect('unapply', lambda *_: self.compact(False))
        self.add_breakpoint(self.narrow)
        self.reload()
        self.rebuild_laps()
        if self.restore_watch:
            self.section.set_active(1)
        self.connect('map', self.schedule)
        self.connect('unmap', self.cancel)
        self.connect('close-request', self.closing)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.add_controller(keys)

    def load(self):
        try:
            data = json.loads(self.file.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or not isinstance(data.get('zones'), list):
                raise ValueError('Invalid clock settings')
            self.zones = get_zones(data['zones'])
            self.watch.restore(data.get('stopwatch'))
            self.restore_watch = data.get('tab') == 'stopwatch'
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.writable = False
            self.toast('Could not read saved clocks. Changes are temporary.')

    def save(self):
        if not self.writable:
            return
        try:
            self.file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            data = {'zones': list(self.zones), 'stopwatch': self.watch.snapshot(),
                    'tab': 'stopwatch' if self.section.get_active() else 'world'}
            GLib.file_set_contents(str(self.file), json.dumps(data).encode())
        except (OSError, GLib.Error) as error:
            self.toast(f'Could not save clocks. {error}')

    def world(self):
        self.local = label('', 'clock-title', shorten=True, halign=Gtk.Align.CENTER)
        self.face = Display(roll=True)
        self.slider = accessible(Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -48, 48, 1),
                                 'Compare time zones in 15-minute steps')
        self.slider.set_tooltip_text('Compare up to 12 hours either way in 15-minute steps')
        self.slider.set_round_digits(0)
        self.slider.set_hexpand(True)
        self.slider.set_value(0)
        self.slider.set_has_origin(False)
        self.slider.connect('value-changed', self.refresh)
        self.shift = label('Compare', 'subtle', width_chars=8)
        self.now = button('Now', lambda: self.slider.set_value(0))
        self.cities = box(vertical=True)
        return box(self.local, self.face, box(self.shift, self.slider, self.now, spacing=6),
                   scroll(self.cities), vertical=True, css='clocks')

    def compact(self, compact):
        for row in self.rows.values():
            row.ribbon.set_visible(not compact)
            row.info.set_hexpand(compact)
            row.info.set_size_request(70 if compact else 142, -1)

    def reload(self):
        for row in self.rows.values():
            self.cities.remove(row)
        self.rows = {}
        for key in self.zones:
            self.rows[key] = CityRow(key, self.remove_city)
            self.cities.append(self.rows[key])
        if not hasattr(self, 'empty'):
            self.empty = label('Use + to add a city or time zone', 'subtle', margin_top=35)
            self.cities.append(self.empty)
        self.empty.set_visible(not self.zones)
        self.compact(0 < self.get_width() <= 530)
        self.refresh()

    def remove_city(self, key):
        self.zones.pop(key)
        self.reload()
        self.save()

    def choose(self):
        dialog = Adw.Dialog(title='Add a city', content_width=400, content_height=480)
        query = Gtk.SearchEntry(placeholder_text='City or time zone', margin_top=8, margin_bottom=8)
        choices = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['index'])
        choices.set_placeholder(label('No more matches', 'subtle', margin_top=12))
        keys = [z for z in available_timezones() if (z == 'UTC' or z.startswith(
            ('Africa/', 'America/', 'Antarctica/', 'Arctic/', 'Asia/', 'Atlantic/', 'Australia/',
             'Europe/', 'Indian/', 'Pacific/'))) and z not in self.zones]
        for key in sorted(keys, key=city):
            row = Gtk.ListBoxRow(child=box(label(city(key), 'city', shorten=True, hexpand=True),
                                           label(key.partition('/')[0], 'subtle'), spacing=10))
            row.key = key
            row.search = key.replace('_', ' ').casefold()
            row.set_tooltip_text(key)
            choices.append(row)
        choices.set_filter_func(lambda row: query.get_text().strip().replace('_', ' ').casefold()
                                in row.search)
        changed = query.connect('search-changed', lambda *_: choices.invalidate_filter())

        def select(_, row):
            try:
                self.zones[row.key] = ZoneInfo(row.key)
            except (ZoneInfoNotFoundError, ValueError):
                self.toast('This time zone is unavailable')
            self.reload()
            self.save()
            dialog.close()

        def accept(*_):
            for row in choices:
                if query.get_text().strip().replace('_', ' ').casefold() in row.search:
                    select(choices, row)
                    break

        selected = choices.connect('row-activated', select)
        accepted = query.connect('activate', accept)

        def closed(*_):
            # Detach the search closures so reopening a picker does not retain its rows.
            choices.disconnect(selected)
            query.disconnect(accepted)
            query.disconnect(changed)
            choices.set_filter_func(None)
            choices.remove_all()

        dialog.connect('closed', closed)
        query.set_margin_start(15)
        query.set_margin_end(15)
        dialog.set_child(box(Adw.HeaderBar(), query, scroll(choices), vertical=True))
        dialog.present(self)
        query.grab_focus()

    def refresh(self, *_):
        skew = timedelta(minutes=self.slider.get_value() * 15)
        local = (datetime.now(timezone.utc) + skew).astimezone()
        self.face.show_time(local.strftime('%H:%M:%S'))
        text = local.strftime('Local   ·   %A, %d %B    %Z')
        if self.local.get_text() != text:
            self.local.set_text(text)
        self.shift.set_text(offset(skew) + ' h' if skew else 'Compare')
        self.now.set_sensitive(bool(skew))
        for key, zone in self.zones.items():
            self.rows[key].update(local, local.astimezone(zone))

    def stopwatch(self):
        self.counter = Display()
        self.state = label('', 'clock-title')
        self.start = button('Start', self.toggle, css='suggested-action')
        self.step = button('Lap', self.lap_or_reset, css='raised')
        self.laps = box(vertical=True)
        self.summary = label('', 'subtle', hexpand=True, xalign=0)
        return box(self.state, self.counter,
                   box(self.step, self.start, spacing=12, css='lap-actions', halign=Gtk.Align.CENTER),
                   box(self.summary, label('Split', 'subtle', width_request=108, xalign=1),
                       label('Elapsed', 'subtle', width_request=120, xalign=1), css='lap-header'),
                   scroll(self.laps), vertical=True, css='clocks')

    def rebuild_laps(self):
        while child := self.laps.get_first_child():
            self.laps.remove(child)
        splits = [t - start for t, start in zip(self.watch.laps, [0] + self.watch.laps)]
        best = splits.index(min(splits)) if len(splits) > 1 else None
        self.summary.set_text(f'Laps   ·   {len(splits)}')
        for i, split in enumerate(splits):
            lap_name = f'Lap {i+1:02d}' + ('    Fastest' if i == best else '')
            title = label(lap_name, 'signal' if i == best else 'city', shorten=True, hexpand=True)
            row = box(title, label(duration(split), 'laps', width_request=108, xalign=1),
                      label(duration(self.watch.laps[i]), 'laps', width_request=120, xalign=1),
                      css='clock-row')
            self.laps.prepend(row)
        self.watch_controls()

    def watch_controls(self):
        running = self.watch.started is not None
        self.state.set_text('Running' if running else ('Paused' if self.watch.elapsed else 'Ready'))
        self.start.set_label('Pause' if running else ('Resume' if self.watch.elapsed else 'Start'))
        self.step.set_label('Lap' if running else 'Reset')
        self.step.set_sensitive(running or self.watch.elapsed > 0)
        self.copy.set_sensitive(running or self.watch.elapsed > 0)
        self.start.set_tooltip_text('Pause or continue timing (Space)')
        self.step.set_tooltip_text('Mark a lap (L)' if running else 'Reset stopwatch')
        self.tick()

    def toggle(self):
        self.watch.toggle()
        self.watch_controls()
        self.schedule()
        self.save()

    def lap_or_reset(self):
        if self.watch.started is None:
            self.watch.reset()
        else:
            self.watch.lap()
        self.rebuild_laps()
        self.save()

    def copy_times(self):
        lines = ['Lap\tSplit\tElapsed']
        previous = 0
        for i, value in enumerate(self.watch.laps, 1):
            lines.append(f'{i}\t{duration(value - previous)}\t{duration(value)}')
            previous = value
        lines.append('Total\t\t' + duration(self.watch.read()))
        self.get_clipboard().set('\n'.join(lines))
        self.toast('Copied times')

    def switch(self, index):
        self.pages.set_visible_child_name('watch' if index else 'world')
        self.add_city.set_visible(index == 0)
        self.copy.set_visible(index == 1)
        if index == 1 and self.get_mapped():
            self.start.grab_focus()
        self.schedule()

    def cancel(self, *_):
        if self.wake:
            GLib.source_remove(self.wake)
            self.wake = None
        if self.ticker:
            self.counter.remove_tick_callback(self.ticker)
            self.ticker = None

    def tick(self, *_):
        self.counter.show_time(duration(self.watch.read()))
        return GLib.SOURCE_CONTINUE

    def schedule(self, *_):
        self.cancel()
        if not self.get_mapped():
            return
        if self.section.get_active() == 0:
            self.refresh()
            self.wake = GLib.timeout_add(1001 - int(time.time() * 1000) % 1000, self.second)
        else:
            self.tick()
            if self.watch.started is not None:
                self.ticker = self.counter.add_tick_callback(self.tick)

    def second(self):
        self.wake = None
        self.schedule()
        return GLib.SOURCE_REMOVE

    def key(self, _, key, code, state):
        if self.get_visible_dialog():
            return False
        modifiers = state & Gtk.accelerator_get_default_mod_mask()
        if modifiers == Gdk.ModifierType.CONTROL_MASK:
            if key == Gdk.KEY_n and not self.section.get_active():
                self.choose()
                return True
            if key in (Gdk.KEY_1, Gdk.KEY_2):
                self.section.set_active(int(key == Gdk.KEY_2))
                return True
        if not modifiers and self.section.get_active():
            if key == Gdk.KEY_l and self.watch.started is not None:
                self.lap_or_reset()
                return True
            if key == Gdk.KEY_space and self.get_focus() in (None, self.start, self.counter):
                self.toggle()
                return True
        return False

    def closing(self, *_):
        self.cancel()
        self.save()
        return False


if __name__ == '__main__':
    os.umask(0o077)
    sys.exit(run('Clock', Clock))
