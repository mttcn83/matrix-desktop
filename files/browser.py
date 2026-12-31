"""Navigation state and virtualized, multi-select file browsers."""
from dataclasses import dataclass
from datetime import datetime
import os
import threading

from core import (Adw, Gdk, Gio, GLib, Gtk, HOME, Item, Job, Location, Pango, UsageSession,
                  ROOT, display, file_uri, local, mounts, protected, size, title)
from file_art import BADGES, document_icon
from widgets import CENTER, END, box, button, clear, icon, label, popup, right_click, scroll


@dataclass
class Step:
    location: Location
    selected: set
    offset: float
    largest: bool


@dataclass
class ClosedTab:
    position: int
    current: Step
    back: list[Step]
    forward: list[Step]
    sort_key: str
    reverse: bool


def modified(stamp):
    try:
        return datetime.fromtimestamp(stamp).strftime('%b %-d, %Y   %H:%M')
    except (OverflowError, ValueError, OSError):
        return '—'


def share_text(fraction):
    if 0 < fraction < .001:
        return '<0.1%'
    if .999 < fraction < 1:
        return '>99.9%'
    return f'{fraction:.1%}' if 0 < fraction < 1 else f'{fraction:.0%}'


def file_icon(item, image, grid, pixels=80):
    if item.dir:
        image.set_from_file(str(ROOT / 'assets/folder.svg'))
    else:
        image.set_from_gicon(document_icon(item.name))
    image.set_pixel_size(pixels if grid else 28)


class Browser(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.loc = Location('folder', HOME)
        self.back, self.forward = [], []
        self.worker = self.watch = self.scan = self.usage = None
        self.pending_refresh = self.serial = 0
        self.disposed = self.largest = self.loading = self.dirty = False
        # The view and every file action share the same visible positions.
        # Workers and sorting always operate on the unfiltered list.
        self.items = Gio.ListStore.new(Item)
        self.store = Gtk.FilterListModel.new(self.items, None)
        self.selection = Gtk.MultiSelection.new(self.store)
        self.selection.connect('selection-changed', lambda *_: self.status())
        self.sort_key, self.reverse = 'name', False
        self.extras = ''
        self.filter_entry = Gtk.Entry(placeholder_text='Name contains…', hexpand=True)
        self.filter_entry.update_property([Gtk.AccessibleProperty.LABEL], ['Filter this folder by name'])
        # Replacing text can emit "changed" for an intermediate empty string.
        # Apply the final value once to avoid rebuilding the entire grid.
        self.filter_entry.connect('notify::text', self.filter_changed)
        self.filter_entry.connect('activate', self.focus_results)
        self.filter_count = label('', 'muted')
        self.filter_bar = box(label('Filter', 'crumbtitle'), self.filter_entry, self.filter_count,
                              button('Close filter  ·  Esc', self.close_filter, 'window-close'),
                              css='subhead', spacing=12, visible=False)
        self.append(self.filter_bar)
        self.header = box(vertical=True)
        self.append(self.header)
        self.no_matches = box(label('No matching names', 'subtitle'),
                              button('Clear filter', self.close_filter, text='Clear filter', css='pill'),
                              vertical=True, spacing=12, vexpand=True, valign=CENTER, halign=CENTER,
                              visible=False)
        self.append(self.no_matches)
        self.scroller = scroll()
        self.scroller.get_hadjustment().connect('changed', self.fit_columns)
        self.append(self.scroller)
        self.footer = box(css='status', spacing=8)
        self.hint = label('', 'muted', True)
        self.spinner = Gtk.Spinner()
        self.cancel_btn = button('Stop', self.stop, 'process-stop')
        self.grid_btn = button('Grid view  ·  Ctrl+1', lambda: window.set_grid(True), 'view-grid')
        self.list_btn = button('List view  ·  Ctrl+2', lambda: window.set_grid(False), 'view-list')
        self.sort_btn = button('Sort and resize icons', self.sort_menu, 'view-sort-ascending')
        self.analyze_btn = button('Analyze this folder', self.analyze, 'usage', 'Disk Usage')
        for child in (self.spinner, self.hint, self.cancel_btn, self.analyze_btn, self.sort_btn, self.grid_btn, self.list_btn):
            self.footer.append(child)
        self.append(self.footer)
        self.view = None
        self.page = None

    def open_filter(self):
        if self.loc.kind != 'folder' or self.view is None:
            return
        if self.window.mode:
            self.window.cancel_entry()
        self.filter_bar.set_visible(True)
        self.status()
        self.filter_entry.grab_focus()
        self.filter_entry.select_region(0, -1)

    def close_filter(self):
        self.filter_entry.set_text('')
        self.filter_bar.set_visible(False)
        if self.view:
            self.view.grab_focus()

    def filter_changed(self, entry, *_):
        term = entry.get_text().casefold()
        match = Gtk.CustomFilter.new(lambda item: term in item.name.casefold()) if term else None
        self.store.set_filter(match)
        self.scroller.get_vadjustment().set_value(0)
        self.status()

    def focus_results(self, *_):
        if self.view and self.store.get_n_items():
            if not self.selection.get_selection().get_size():
                self.selection.select_item(0, True)
            self.view.grab_focus()
            self.view.scroll_to(self.selection.get_selection().get_minimum(), Gtk.ListScrollFlags.FOCUS, None)

    def visible(self):
        return self.window.current is self

    def selected(self):
        bits = self.selection.get_selection()
        return [self.store.get_item(bits.get_nth(i)) for i in range(bits.get_size())]

    def snapshot(self):
        return Step(self.loc, {i.uri for i in self.selected()}, self.scroller.get_vadjustment().get_value(), self.largest)

    def closed_tab(self, position):
        # Keep navigation data only. A closed tab must not retain a monitor,
        # a disk-usage index, or a whole directory's worth of selected paths.
        remaining = 512

        def keep(step):
            nonlocal remaining
            if len(step.selected) > remaining:
                return Step(step.location, set(), step.offset, step.largest)
            remaining -= len(step.selected)
            return step

        def history(steps):
            return [keep(step) for step in reversed(steps)][::-1]

        if self.loading:
            current = self.restore
        elif self.selection.get_selection().get_size() > remaining:
            current = Step(self.loc, set(), self.scroller.get_vadjustment().get_value(), self.largest)
        else:
            current = self.snapshot()
        return ClosedTab(position, keep(current), history(self.back), history(self.forward),
                         self.sort_key, self.reverse)

    def navigate(self, loc, select=None):
        if isinstance(loc, (os.PathLike, str)):
            from pathlib import Path
            loc = Location('folder', Path(loc))
        if loc != self.loc:
            self.back.append(self.snapshot())
            self.back = self.back[-80:]
            self.forward.clear()
        self.load(Step(loc, {select} if select else set(), 0, False), reveal=select is not None)

    def travel(self, direction):
        source, dest = (self.back, self.forward) if direction < 0 else (self.forward, self.back)
        if source:
            dest.append(self.snapshot())
            self.load(source.pop())

    def parent(self):
        if self.loc.kind == 'disks':
            return
        if self.loc.kind == 'search':
            self.navigate(self.loc.path)
        else:
            self.navigate(Location(self.loc.kind, self.loc.path.parent), file_uri(self.loc.path))

    def reload(self, uris=None):
        self.drop_usage()
        step = self.snapshot()
        if uris:
            step.selected = {file_uri(local(uri)) for uri in uris}
        self.load(step, reveal=bool(uris), keep_filter=not uris)

    def analyze(self, path=None):
        self.navigate(Location('usage', path or self.loc.path))

    def drop_usage(self):
        if self.usage:
            self.usage.cancel()
            self.usage = None

    def cancel(self):
        self.serial += 1
        if self.usage:
            if self.usage.ready:
                self.usage.detach()
            else:
                self.drop_usage()
        if self.worker:
            self.worker.cancel()
            self.worker = None
        if self.watch:
            self.watch.cancel()
            self.watch = None
        if self.pending_refresh:
            GLib.source_remove(self.pending_refresh)
            self.pending_refresh = 0
        self.dirty = False
        self.busy(False)

    def stop(self):
        self.drop_usage()
        self.cancel()
        self.extras = 'Stopped'
        if self.loc.kind == 'usage':
            clear(self.header)
        if not self.store.get_n_items():
            self.message('Stopped', 'No more files will be read.', 'media-playback-stop')
        self.status()

    def close(self):
        self.disposed = True
        self.drop_usage()
        self.cancel()
        self.view = None
        self.scroller.set_child(None)
        self.items.remove_all()

    def busy(self, working):
        self.loading = working
        self.spinner.set_spinning(working)
        self.spinner.set_visible(working)
        self.cancel_btn.set_visible(working)

    def message(self, text, detail, symbol='folder', retry=True, primary=None):
        if self.filter_bar.get_visible():
            self.close_filter()
        page = Adw.StatusPage(title=text, description=GLib.markup_escape_text(detail), icon_name=symbol+'-symbolic')
        if primary or retry:
            action = button(*(primary or ('Try Again', self.reload)), css='pill')
            action.set_halign(CENTER)
            page.set_child(action)
        self.view = None
        self.scroller.set_child(page)

    def load(self, step, reveal=False, *, keep_filter=False):
        self.cancel()
        self.restore, self.reveal = step, reveal
        self.loc, self.largest, self.scan = step.location, step.largest, None
        # Keep Back fast after revealing a large file. Ordinary browsing
        # releases the index, as does going outside the scanned subtree.
        if self.usage and ((self.loc.kind != 'usage' and not reveal)
                           or not self.loc.path.is_relative_to(self.usage.root)):
            self.drop_usage()
        self.extras = ''
        self.page.set_title(self.loc.label)
        self.view = None
        self.scroller.set_child(None)
        self.items.remove_all()
        if not keep_filter and self.filter_bar.get_visible():
            self.close_filter()
        clear(self.header)
        if self.visible():
            self.window.sync()
        self.view_options()
        self.busy(True)
        self.no_matches.set_visible(False)
        self.scroller.set_visible(True)
        self.hint.set_text('Reading…')
        self.hint.set_tooltip_text(None)
        if self.loc.kind == 'disks':
            self.load_disks()
            return
        if protected(self.loc.path):
            self.busy(False)
            self.drop_usage()
            self.hint.set_text('Protected location')
            self.message('Protected location', 'This location is reserved for QuietGuard.',
                         'changes-prevent', retry=False,
                         primary=('Go Home', lambda: self.navigate(HOME)))
            return
        if self.loc.kind == 'usage':
            self.analyzer_header()
            if self.usage:
                self.total.set_text('Opening…')
                self.hint.set_text('Reading scan…')
                self.usage.query(self.loc.path)
            else:
                self.hint.set_text('Measuring allocated space…')
                self.usage = UsageSession(self.loc.path, self.receive)
            return
        else:
            if self.loc.kind == 'search':
                args = ['search', self.loc.path, self.loc.query]
                self.header.append(box(label('Results for “'+self.loc.query+'”', 'subtitle', True),
                                       button('Close search', lambda: self.navigate(self.loc.path), 'window-close'),
                                       css='subhead'))
            else:
                args = ['list', self.loc.path]
                try:
                    self.watch = Gio.File.new_for_uri(file_uri(self.loc.path)).monitor_directory(
                        Gio.FileMonitorFlags.WATCH_MOVES, None)
                    self.watch.connect('changed', self.changed)
                except GLib.Error:
                    pass
            # A hidden result revealed by Disk Usage must still be selectable.
            self.revealing_hidden = any(local(uri).name.startswith('.') or local(uri).name.endswith('~')
                                        for uri in step.selected) and not self.window.hidden
            if self.window.hidden or self.revealing_hidden:
                args.append('--hidden')
            self.make_view()
        self.worker = Job(args, self.receive)

    def changed(self, *args):
        if self.disposed or not self.watch:
            return
        self.dirty = True
        if not self.pending_refresh and not self.loading and self.visible():
            self.pending_refresh = GLib.timeout_add(220, self.refresh_dirty)

    def refresh_dirty(self):
        self.pending_refresh = 0
        if self.dirty and self.visible() and not self.loading and not self.window.task:
            self.reload()
        return False

    def receive(self, obj):
        kind = obj['type']
        if kind == 'miss':
            # A new folder, another mount or a lost worker needs its own scan.
            self.drop_usage()
            self.load(self.restore, self.reveal)
            return
        if kind == 'progress':
            self.total.set_text(size(obj['bytes']))
            self.hint.set_text(f"Scanning   ·   {obj['count']:,} entries")
            return
        if kind == 'batch':
            self.items.splice(self.items.get_n_items(), 0, [Item(data) for data in obj['items']])
            self.status()
            return
        self.worker = None
        self.busy(False)
        self.extras = skip_note(obj)
        if kind == 'error':
            self.drop_usage()
            clear(self.header)
            self.extras = 'Could not open location'
            self.message('Unable to read this location', obj['message'], 'dialog-warning')
        elif kind == 'usage':
            if not self.usage.ready:
                self.drop_usage()
            else:
                # Never accumulate a large idle index for every open tab.
                for tab in self.window.pages():
                    if tab is not self and not tab.loading:
                        tab.drop_usage()
            self.scan = obj
            self.show_usage(self.largest, initial=True)
        elif not self.items.get_n_items():
            searching = self.loc.kind == 'search'
            if searching:
                self.message('No matches', 'Try another name or search a wider folder.',
                             'system-search', primary=('Edit search', lambda: self.window.edit(True)))
            else:
                self.message('Empty folder', 'Paste files here with Ctrl+V.',
                             primary=('New folder', lambda: self.window.ask_name('mkdir')))
        else:
            if self.revealing_hidden:
                self.extras = 'Hidden files visible for this selection'
            if self.loc.kind == 'search' or self.sort_key != 'name' or self.reverse:
                self.sort_items()
            self.restore_position()
        self.status()
        if self.dirty:
            self.changed()

    def restore_position(self):
        step, view, serial = self.restore, self.view, self.serial
        if not view:
            return
        target = None
        if step.selected:
            selection = Gtk.Bitset.new_empty()
            for pos, it in enumerate(self.store):
                if it.uri in step.selected:
                    selection.add(pos)
                    if target is None:
                        target = pos
            self.selection.set_selection(selection, selection)
        def position(_, clock):
            if self.serial != serial or self.view is not view:
                return False
            if self.reveal and target is not None:
                view.scroll_to(target, Gtk.ListScrollFlags.FOCUS, None)
            elif not step.offset:
                self.scroller.get_vadjustment().set_value(0)
            else:
                # A virtual grid's first adjustment still reflects a tentative
                # column count. Restore its pixel offset after this layout.
                def laid_out(frame):
                    frame.disconnect(handler)
                    if self.serial == serial and self.view is view:
                        self.scroller.get_vadjustment().set_value(step.offset)
                handler = clock.connect('after-paint', laid_out)
            return False
        view.add_tick_callback(position)

    def status(self):
        if self.disposed or self.loc.kind == 'disks':
            return
        count = self.store.get_n_items()
        if self.filter_bar.get_visible():
            self.filter_count.set_text(f'{count:,} of {self.items.get_n_items():,}')
            empty = not self.loading and not count and bool(self.filter_entry.get_text())
            self.no_matches.set_visible(empty)
            self.scroller.set_visible(not empty)
        chosen = self.selection.get_selection().get_size()
        if chosen:
            text = f'{chosen:,} selected'
            if chosen < 1000:
                items = self.selected()
                if not any(item.dir for item in items):
                    text += '   ·   '+size(sum(item.size for item in items))
        elif self.scan:
            total = self.scan['count']
            files = 'file' if total == 1 else 'files'
            text = f'{total:,} {files}   ·   Includes hidden items'
            if self.largest and total > count:
                text = f'Largest {count:,} files   ·   Includes hidden items'
            elif not self.largest and self.scan['child_count'] > count:
                text = f'Top {count} of {self.scan["child_count"]:,} entries'
        else:
            if self.loc.kind == 'search':
                unit = 'match' if count == 1 else 'matches'
            else:
                unit = 'item' if count == 1 else 'items'
            text = f'{count:,} {unit}'
            if self.loading:
                text = 'Reading…   '+text
        if self.extras:
            text += '   ·   '+self.extras
        self.hint.set_text(text)
        self.hint.set_tooltip_text(text)

    def view_options(self):
        self.grid = self.loc.kind == 'folder' and self.window.grid
        for btn in (self.grid_btn, self.list_btn):
            btn.set_visible(self.loc.kind == 'folder')
        self.analyze_btn.set_visible(self.loc.kind in ('folder', 'search'))
        self.sort_btn.set_visible(self.grid)
        self.grid_btn.set_css_classes(['flat', 'chosen'] if self.grid else ['flat'])
        self.list_btn.set_css_classes(['flat'] if self.grid else ['flat', 'chosen'])

    def refresh_view(self):
        # Share the existing model, selection, directory monitor and worker.
        self.view_options()
        if self.view is None:
            return
        if not self.loading:
            self.restore = self.snapshot()
            self.reveal = bool(self.restore.selected)
        self.scroller.set_child(None)
        clear(self.header)
        self.make_view()
        if not self.loading:
            self.restore_position()

    def fit_columns(self, adjustment):
        # GtkGridView prepares rows for its maximum column count, even in
        # narrow windows. Limit that work when the filter changes the model.
        if isinstance(self.view, Gtk.GridView):
            width = int(adjustment.get_page_size()) or self.window.get_width() or 1060
            self.view.set_max_columns(max(2, min(16, width // (self.window.icon_size + 38))))

    def make_view(self):
        usage = self.loc.kind == 'usage'
        if not self.grid and not usage:
            self.columns = box(css='columns', spacing=12)
            self.headings = {}
            for key, title_, width in [('name', 'Name', 0), ('mtime', 'Modified', 152), ('size', 'Size', 96)]:
                btn = button(title_, lambda k=key: self.change_sort(k))
                btn.set_hexpand(not width)
                btn.set_size_request(width, -1)
                btn.set_child(label(title_, align=1 if key == 'size' else 0))
                self.columns.append(btn)
                self.headings[key] = btn
            self.header.append(self.columns)
            self.sort_header()
        factory = Gtk.SignalListItemFactory()
        factory.connect('setup', self.setup_row)
        factory.connect('bind', self.bind_row)
        def release(_, li):
            row = li.get_child()
            self.window.thumbnails.cancel(row.image)
            row.bound_row = None
        factory.connect('unbind', release)
        cls = Gtk.GridView if self.grid else Gtk.ListView
        self.view = cls(model=self.selection, factory=factory, enable_rubberband=True)
        self.view.add_css_class('tiles' if self.grid else 'entries')
        if self.grid:
            self.view.set_min_columns(2)
            self.fit_columns(self.scroller.get_hadjustment())
        self.view.connect('activate', lambda _, pos: self.activate(self.store.get_item(pos)))
        self.scroller.set_child(self.view)

    def sort_menu(self):
        popup(self.sort_btn, [(name+('   ↓' if self.reverse else '   ↑') if self.sort_key==key else name,
                              lambda k=key: self.change_sort(k))
                              for key, name in [('name','Name'),('mtime','Modified'),('size','Size')]] +
                             [None, ('Larger icons', lambda: self.window.zoom(1), 'Ctrl++'),
                              ('Smaller icons', lambda: self.window.zoom(-1), 'Ctrl+−'),
                              ('Default size', lambda: self.window.zoom(0), 'Ctrl+0')])

    def sort_header(self):
        for key, btn in self.headings.items():
            suffix = ('   ↓' if self.reverse else '   ↑') if key == self.sort_key else ''
            btn.get_child().set_text({'name':'Name','mtime':'Modified','size':'Size'}[key]+suffix)

    def change_sort(self, key):
        self.reverse = not self.reverse if self.sort_key == key else key != 'name'
        self.sort_key = key
        if not self.grid and self.loc.kind != 'usage':
            self.sort_header()
        if not self.loading:
            self.restore = self.snapshot()
            self.restore.offset = 0
            self.sort_items()
            self.restore_position()

    def sort_items(self):
        values = list(self.items)
        values.sort(key=(lambda it: it.name.casefold()) if self.sort_key == 'name'
                    else (lambda it: getattr(it, self.sort_key)), reverse=self.reverse)
        if self.sort_key != 'mtime':
            values.sort(key=lambda it: not it.dir)
        self.items.splice(0, len(values), values)

    def setup_row(self, factory, li):
        grid, usage = self.grid, self.loc.kind == 'usage'
        row = box(vertical=grid, spacing=8 if grid else 12, css='tile' if grid else 'entryline')
        row.image = Gtk.Image()
        if grid:
            pixels = self.window.icon_size
            row.set_size_request(pixels + 38, -1)
            emblem = Gtk.Overlay(child=row.image)
            row.badge = Gtk.Image(pixel_size=round(pixels*.29), halign=CENTER, valign=CENTER,
                                  margin_top=round(pixels*.20), css_classes=['badge'])
            emblem.add_overlay(row.badge)
            row.append(emblem)
        else:
            row.append(row.image)
        row.filename = label(expand=True, align=.5 if grid else 0)
        row.filename.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        row.folder = label('', 'caption', True)
        row.folder.set_ellipsize(Pango.EllipsizeMode.START)
        names = box(row.filename, row.folder, vertical=True, spacing=2, hexpand=True, valign=CENTER)
        row.append(names)
        if not grid:
            row.value = label('', 'number', align=1, width_request=96)
            if usage:
                row.bar = Gtk.ProgressBar(valign=CENTER, width_request=120)
                row.share = label('', 'number', align=1, width_request=58)
                row.append(row.bar)
                row.append(row.share)
            else:
                row.date = label('', 'muted', width_request=152)
                row.append(row.date)
            row.append(row.value)
            if usage:
                row.append(button('Show in folder', lambda: self.reveal_item(li.get_item()), 'go-jump'))
        li.set_child(row)
        row.bound_row = None
        if not usage:
            self.window.drag_source(row, self)
            self.window.drop_target(row, lambda: li.get_item().path if li.get_item() and li.get_item().dir else None)
        middle = Gtk.GestureClick(button=2)
        middle.connect('pressed', lambda *_: self.middle(li.get_item()))
        row.add_controller(middle)

    def bind_row(self, factory, li):
        row, item = li.get_child(), li.get_item()
        row.bound_row = li
        row.filename.set_text(('↗  ' if item.link else '') + item.name)
        row.set_tooltip_text(display(item.path))
        file_icon(item, row.image, self.grid, self.window.icon_size)
        if self.grid:
            badge = (self.window.badges.get(item.path) or BADGES.get(item.name.casefold())) if item.dir else None
            row.badge.set_visible(bool(badge))
            if badge:
                row.badge.set_from_icon_name(badge+'-symbolic')
            self.window.thumbnails.request(row.image, item)
        nested = self.loc.kind == 'search' or (self.loc.kind == 'usage' and self.largest)
        row.folder.set_visible(nested)
        if nested:
            relative = os.path.relpath(item.path.parent, self.loc.path)
            row.folder.set_text(title(self.loc.path) if relative == '.' else display(relative))
        if not self.grid:
            if self.loc.kind == 'usage':
                fraction = min(1, item.size / max(1, self.scan['bytes']))
                share = share_text(fraction)
                row.bar.set_fraction(fraction)
                row.bar.set_tooltip_text(f'{share} of allocated space')
                row.share.set_text(share)
                row.value.set_text(size(item.size))
            else:
                row.value.set_text('—' if item.dir else size(item.size))
                row.date.set_text(modified(item.mtime))

    def middle(self, item):
        if item and item.dir:
            self.window.new_tab(item.path)

    def activate(self, item):
        if not item:
            return
        if item.dir:
            if self.loc.kind == 'usage':
                self.analyze(item.path)
            else:
                self.navigate(item.path)
        elif self.loc.kind == 'usage':
            self.reveal_item(item)
        else:
            self.window.open_item(item)

    def reveal_item(self, item):
        if item:
            self.navigate(item.path.parent, item.uri)

    def analyzer_header(self):
        self.total = label('Scanning…', 'total', True)
        self.switch = box(css='linked', valign=CENTER)
        self.modes = []
        for i, text in enumerate(('Breakdown', 'Largest files')):
            btn = Gtk.ToggleButton(label=text, sensitive=False)
            if i:
                btn.set_group(self.modes[0])
            btn.connect('clicked', lambda _, v=bool(i): self.show_usage(v))
            self.switch.append(btn)
            self.modes.append(btn)
        summary = box(self.total, label('Allocated space', 'caption'), vertical=True, spacing=2)
        self.rescan = button('Rescan this folder  ·  F5', self.reload, 'view-refresh')
        self.rescan.set_sensitive(False)
        self.header.append(box(summary, self.switch, self.rescan, spacing=12, css='scanhead'))

    def show_usage(self, largest, initial=False):
        if not self.scan:
            return
        self.rescan.set_sensitive(True)
        self.largest = largest
        for i, btn in enumerate(self.modes):
            btn.set_sensitive(True)
            btn.set_active(i == int(largest))
        self.total.set_text(size(self.scan['bytes']))
        items = self.scan['largest' if largest else 'children']
        self.items.remove_all()
        if items:
            self.make_view()
            self.items.splice(0, 0, [Item(item) for item in items])
            if initial:
                self.restore_position()
            else:
                self.scroller.get_vadjustment().set_value(0)
        else:
            self.message('No files to measure', 'There are no accessible files in this folder.', retry=False)
        self.status()

    def load_disks(self):
        self.header.append(box(label('Devices and drives', 'heading', True),
                               button('Refresh disks', self.reload, 'view-refresh'), css='scanhead'))
        names = self.window.volume_labels()
        serial = self.serial
        def read():
            try:
                data, err = mounts(names), None
            except OSError as exc:
                data, err = [], str(exc)
            GLib.idle_add(self.render_disks, serial, data, err)
        threading.Thread(target=read, daemon=True).start()

    def render_disks(self, serial, drives, error):
        if serial != self.serial:
            return
        self.busy(False)
        if error:
            self.hint.set_text('Disk information unavailable')
            self.message('Unable to read drives', error)
            return
        self.drives = drives
        if not drives:
            self.hint.set_text('No mounted volumes')
            self.message('No drives available', 'Connect a drive or check your mount permissions.',
                         'drive-harddisk')
            return
        stack = box(vertical=True, css='volumes', spacing=12)
        for drive in drives:
            path = drive['path']
            free = max(0, min(drive['free'], drive['total']))
            used = 1 - free/drive['total']
            read_only = drive['readonly']
            symbol = 'drive-harddisk-solidstate' if path.anchor == str(path) else (
                'media-optical' if drive['fs'] in ('iso9660', 'udf') else 'drive-removable-media')
            bar = Gtk.ProgressBar(fraction=used, hexpand=True)
            if read_only:
                bar.add_css_class('readonly')
            elif used >= .9:
                bar.add_css_class('full')
            name = label(drive['name'], 'subtitle', True, tooltip_text=drive['name'])
            capacity = size(free)+' free of '+size(drive['total'])
            bar.set_tooltip_text(f"{size(drive['total'] - free)} used · {capacity}")
            location = drive['fs'].upper()+'   ·   '+display(path)
            detail = label(location, 'caption', True, 1, tooltip_text=location)
            detail.set_ellipsize(Pango.EllipsizeMode.START)
            state = 'Read-only' if read_only else 'Low space' if used >= .9 else ''
            occupancy = label((state + '   ·   ' if state else '') + f'{used:.0%} used', 'number')
            if not read_only and used >= .9:
                occupancy.add_css_class('low-space')
            body = box(box(name, occupancy, spacing=8),
                       bar, box(label(capacity, 'muted'), detail, spacing=12),
                       vertical=True, spacing=10, hexpand=True)
            btn = button('Open '+drive['name'], lambda p=path: self.navigate(p))
            btn.set_child(box(icon(symbol, 34), body, spacing=20))
            btn.set_hexpand(True)
            btn.add_css_class('drive-action')
            inspect = button('Analyze '+drive['name'], lambda p=path: self.analyze(p), 'usage', 'Analyze')
            stack.append(box(btn, inspect, spacing=10, css='drive'))
        self.scroller.set_child(stack)
        unit = 'volume' if len(drives) == 1 else 'volumes'
        self.hint.set_text(f'{len(drives)} mounted {unit}   ·   Shared space counted once')


def skip_note(obj):
    notes = []
    if obj.get('skipped'):
        notes.append(f"{obj['skipped']:,} unreadable")
    if obj.get('mounts'):
        notes.append(f"{obj['mounts']:,} other mounts excluded")
    if obj.get('truncated'):
        notes.append('Result limit reached')
    return '   ·   '.join(notes)
