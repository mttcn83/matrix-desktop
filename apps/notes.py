#!/usr/bin/python3 -I
"""A local notebook with instant search, plain text checklists and a reversible archive."""
import os
import re
import sqlite3
import sys
import time
from array import array
from bisect import bisect_left
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Adw, Gdk, GLib, Gtk, Window, accessible, box, button, label, run, scroll, segments

TASK = re.compile(r'^([ \t]*)(☐|☑|\[[ xX]\]) ', re.MULTILINE)
CHECKED = {'☑', '[x]', '[X]'}


def unfinished_task(text, caret, reverse=False):
    """Find the next unchecked line, wrapping once and skipping the current line."""
    start = text.rfind('\n', 0, caret) + 1
    first = last = previous = None
    for match in TASK.finditer(text):
        if match[2] in CHECKED:
            continue
        if first is None:
            first = match.end()
        if reverse and match.start() < start:
            previous = match.end()
        if not reverse and match.start() > start:
            return match.end()
        last = match.end()
    return (previous or last) if reverse else first


def next_task(line):
    match = TASK.match(line)
    if not match:
        return '☐ ' + line
    if match[2].startswith('['):
        tick = '[ ] ' if match[2] in CHECKED else '[x] '
    else:
        tick = '☐ ' if match[2] in CHECKED else '☑ '
    return match[1] + tick + line[match.end():]


def note_title(title, body):
    return title.strip() or body.lstrip().partition('\n')[0][:120] or 'Untitled'


def text_matches(buffer, term):
    """Match the notebook's Unicode folding without repeatedly scanning a long line."""
    if not term:
        return
    text = buffer.get_text(*buffer.get_bounds(), True)
    folded, needle = text.casefold(), term.casefold()
    offsets = None
    if len(folded) != len(text):
        # A letter such as ß occupies two search positions. Only match
        # complete characters and map the result back to editor offsets.
        offsets = array('i', [0])
        for i, char in enumerate(text, 1):
            offsets.extend([-1] * (len(char.casefold()) - 1))
            offsets.append(i)
    cursor = 0
    while (start := folded.find(needle, cursor)) != -1:
        end = start + len(needle)
        if offsets is None:
            yield start, end
        elif offsets[start] >= 0 and offsets[end] >= 0:
            yield offsets[start], offsets[end]
        else:
            cursor = start + 1
            continue
        cursor = end


def match_position(matches, caret, selection, direction):
    """Find from the current cursor, even if the editor moved since the last search."""
    index = bisect_left(matches, (caret,))
    if direction < 0:
        index -= 1
    elif direction > 0 and index < len(matches) and matches[index] == selection:
        index += 1
    return index % len(matches)


class FindInNote:
    def __init__(self, body):
        self.body = body
        self.buffer = body.get_buffer()
        self.entry = accessible(Gtk.SearchEntry(placeholder_text='Find in note', hexpand=True,
                                                valign=Gtk.Align.CENTER, search_delay=90), 'Find in note')
        self.count = label('', 'subtle', margin_start=6)
        self.back = button('Previous match (Shift+Enter)', lambda: self.step(-1), 'go-up')
        self.forward = button('Next match (Enter)', self.step, 'go-down')
        close = button('Close search (Esc)', self.close, 'window-close')
        self.bar = Gtk.Revealer(child=box(self.entry, self.count, self.back, self.forward, close,
                                          css='top', spacing=4),
                                transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.matches = []
        self.term = None
        self.position = None
        self.entry.connect('search-changed', self.refresh)
        self.buffer.connect('changed', self.invalidate)
        self.update_count()

    def open(self, fallback='', direction=0):
        bounds = self.buffer.get_selection_bounds()
        if bounds:
            selected = self.buffer.get_text(*bounds, False)
            if '\n' not in selected and len(selected) <= 256:
                fallback = selected
        self.bar.set_reveal_child(True)
        self.body.add_css_class('finding')
        self.entry.set_text(fallback or self.entry.get_text())
        self.entry.grab_focus()
        self.entry.select_region(0, -1)
        self.step(direction)

    def close(self, focus=True):
        self.bar.set_reveal_child(False)
        self.body.remove_css_class('finding')
        self.matches = []
        self.term = self.position = None
        if focus:
            self.body.grab_focus()
        else:
            self.entry.set_text('')

    def invalidate(self, *_):
        # No cached positions survive a text edit. Refresh on the next
        # navigation or autosave without moving the caret while typing.
        if self.term is not None:
            self.term = self.position = None
            self.matches = []
            self.update_count()

    def refresh(self, *_, navigate=True):
        term = self.entry.get_text()
        if not self.bar.get_reveal_child() or self.term == term:
            return
        if self.position is not None:
            bounds = self.buffer.get_selection_bounds()
            if tuple(it.get_offset() for it in bounds) == self.matches[self.position]:
                self.buffer.place_cursor(bounds[0])
        self.term = term
        self.matches = list(text_matches(self.buffer, term))
        self.position = None
        if self.matches and navigate:
            self.step(0)
        else:
            self.update_count()

    def update_count(self):
        n = len(self.matches)
        if self.position is not None:
            text = f'{self.position + 1} of {n}'
        elif n:
            text = f'{n} match' + ('es' if n != 1 else '')
        else:
            text = 'No matches' if self.term else ''
        self.count.set_text(text)
        self.forward.set_sensitive(bool(n))
        self.back.set_sensitive(bool(n))

    def step(self, direction=1):
        self.refresh(navigate=False)
        if not self.matches:
            return
        selection = tuple(it.get_offset() for it in self.buffer.get_selection_bounds())
        caret = selection[0] if selection else self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_offset()
        self.position = match_position(self.matches, caret, selection, direction)
        start, end = self.matches[self.position]
        self.buffer.select_range(self.buffer.get_iter_at_offset(start), self.buffer.get_iter_at_offset(end))
        self.body.scroll_to_mark(self.buffer.get_insert(), .1, True, 0, .35)
        self.update_count()


class Notebook:
    def __init__(self, directory):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / 'notes.sqlite3', timeout=0.3)
        self.db.row_factory = sqlite3.Row
        self.db.create_function('fold', 1, str.casefold)
        self.db.execute('''CREATE TABLE IF NOT EXISTS notes(
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
            updated INTEGER NOT NULL, pinned INTEGER DEFAULT 0, archived INTEGER DEFAULT 0)''')

    def write(self, note_id, title, body):
        with self.db:
            data = (title, body, time.time_ns())
            if note_id is None:
                return self.db.execute(
                    'INSERT INTO notes(title,body,updated) VALUES(?,?,?)', data).lastrowid
            self.db.execute('UPDATE notes SET title=?,body=?,updated=? WHERE id=?',
                            (*data, note_id))
            return note_id

    def flag(self, note_id, flag):
        if flag not in ('pinned', 'archived'):
            raise ValueError(flag)
        with self.db:
            self.db.execute(f'UPDATE notes SET {flag}=1-{flag} WHERE id=?', (note_id,))

    def get(self, note_id):
        return self.db.execute('SELECT * FROM notes WHERE id=?', (note_id,)).fetchone()

    def search(self, archived=False, text=''):
        sql = '''SELECT id,title,substr(body,1,180) AS preview,pinned,updated
                 FROM notes WHERE archived=?'''
        args = [archived]
        if text:
            sql += ' AND (instr(fold(title),?) OR instr(fold(body),?))'
            args += [text.casefold()] * 2
        return self.db.execute(sql + ' ORDER BY pinned DESC,updated DESC', args).fetchall()


class Notes(Window):
    def __init__(self, app):
        super().__init__(app, 'Matrix Notes', 936, 612)
        self.current = self.pending = None
        self.loading = self.dirty = False
        try:
            self.store = Notebook(Path(GLib.get_user_data_dir()) / 'matrix-notes')
            self.store.search()
        except (OSError, sqlite3.Error) as error:
            self.overlay.set_child(Adw.StatusPage(title='Could not open your notebook',
                description=GLib.markup_escape_text(str(error)), icon_name='dialog-warning-symbolic'))
            return
        self.split = Adw.OverlaySplitView(min_sidebar_width=258, max_sidebar_width=258,
                                         sidebar_width_unit=Adw.LengthUnit.PX)
        self.overlay.set_child(self.split)
        self.narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 740px'))
        self.narrow.add_setter(self.split, 'collapsed', True)
        self.add_breakpoint(self.narrow)
        self.split.set_sidebar(self.library())
        self.split.set_content(self.editor())
        self.connect('close-request', self.closing)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.add_controller(keys)
        self.reload(select_first=True)

    def library(self):
        heading = box(label('NOTES', 'brand', hexpand=True, xalign=0),
                      button('New note (Ctrl+N)', self.create, 'list-add'), css='top')
        self.query = Gtk.SearchEntry(placeholder_text='Search notes')
        self.query.connect('search-changed', lambda *_: self.reload())
        self.query.connect('activate', self.first_result)
        self.sections = segments(['Notes', 'Archive'], self.section_changed)
        self.index = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=['index'])
        self.index.set_placeholder(label('No matching notes', 'subtle', margin_top=36))
        self.index.connect('row-activated', lambda _, row: self.open_note(row.note_id))
        filters = box(self.query, self.sections, spacing=10, vertical=True, css='filters')
        return box(Gtk.WindowHandle(child=heading), filters, scroll(self.index),
                   vertical=True, css='library')

    def editor(self):
        self.pin = button('Pin note', lambda: self.flag('pinned'), 'view-pin')
        self.export = button('Export text (Ctrl+Shift+S)', self.export_note, 'document-save-as')
        self.archive = button('Archive', lambda: self.flag('archived'))
        self.task = button('Toggle checklist item (Ctrl+Enter)', self.toggle_task, 'checkbox-checked')
        self.saved = label('', 'subtle', shorten=True)
        self.saved.set_size_request(10, -1)
        self.narrow.connect('apply', lambda *_: self.saved.set_visible(False))
        self.narrow.connect('unapply', lambda *_: self.saved.set_visible(True))
        self.actions = box(self.pin, self.export, self.archive, spacing=4, halign=Gtk.Align.END, hexpand=True)
        tools = box(button('Show or hide notes (Ctrl+L)', self.sidebar, 'sidebar-show'),
                    self.task, button('Find in note (Ctrl+G)', self.find_note, 'edit-find'),
                    self.saved, self.actions, Gtk.WindowControls(side=Gtk.PackType.END),
                    spacing=5, css='top')
        self.narrow.add_setter(tools, 'spacing', 0)
        self.narrow.add_setter(self.actions, 'spacing', 0)
        self.title_entry = accessible(Gtk.Entry(placeholder_text='Untitled', css_classes=['flat', 'heading']),
                                      'Note title')
        self.body = accessible(Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, pixels_below_lines=5,
                               top_margin=2, bottom_margin=50, css_classes=['writing']), 'Note text')
        self.buffer = self.body.get_buffer()
        self.finder = FindInNote(self.body)
        self.buffer.set_enable_undo(True)
        self.buffer.set_max_undo_levels(150)
        self.done = self.buffer.create_tag('done', strikethrough=True)
        self.checked = self.buffer.create_tag('checked', foreground='#ff675a')
        self.buffer.connect('changed', self.edited)
        click = Gtk.GestureClick(button=1, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        click.connect('pressed', self.check_clicked)
        self.body.add_controller(click)
        self.body_keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        self.body_keys.connect('key-pressed', self.continue_task)
        self.body.add_controller(self.body_keys)
        self.title_entry.connect('changed', self.edited)
        self.title_entry.connect('activate', lambda *_: self.body.grab_focus())
        self.count = label('', 'subtle', shorten=True, xalign=0, hexpand=True)
        self.progress = Gtk.ProgressBar(valign=Gtk.Align.CENTER)
        self.progress.add_css_class('meter')
        self.tasks = label('', 'subtle')
        self.next_open = button('Next unfinished task (F4) · Previous (Shift+F4)',
                                self.jump_task, 'go-down')
        self.hint = label('Write here, or press Ctrl+Enter to start a checklist.', 'subtle',
                          valign=Gtk.Align.START, halign=Gtk.Align.START, margin_top=15,
                          margin_start=4, wrap=True, can_target=False)
        canvas = Gtk.Overlay(child=scroll(self.body))
        canvas.add_overlay(self.hint)
        writing = box(self.title_entry, canvas, css='editor', vertical=True)
        article = Adw.Clamp(child=writing, maximum_size=820, tightening_threshold=600)
        return box(Gtk.WindowHandle(child=tools), self.finder.bar, article,
                   box(self.count, self.progress, self.tasks, self.next_open, spacing=8, css='status'), vertical=True)

    def find_note(self, direction=0):
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        self.finder.open(self.query.get_text().strip(), direction)

    def sidebar(self):
        self.split.set_show_sidebar(not self.split.get_show_sidebar())

    def section_changed(self, index):
        if self.loading:
            return
        if self.flush():
            self.reload(select_first=True)
        else:
            self.loading = True
            self.sections.set_active(1 - index)
            self.loading = False

    def first_result(self, *_):
        self.reload()
        row = self.index.get_row_at_index(0)
        if row:
            self.open_note(row.note_id)

    def reload(self, select_first=False):
        if self.loading:
            return
        try:
            records = self.store.search(bool(self.sections.get_active()), self.query.get_text().strip())
        except sqlite3.Error as error:
            self.toast(str(error))
            return
        self.index.remove_all()
        first = records[0]['id'] if records else None
        for item in records:
            preview = item['preview'].strip().splitlines()
            if not item['title'].strip() and preview:
                preview.pop(0)
            moment = datetime.fromtimestamp(item['updated'] / 1e9)
            stamp = moment.strftime('%H:%M' if moment.date() == datetime.now().date() else '%b %d')
            title = label(note_title(item['title'], item['preview']), 'note-name',
                          shorten=True, hexpand=True)
            heading = box(title, label(stamp, 'subtle'), spacing=6)
            if item['pinned']:
                pin = Gtk.Image.new_from_icon_name('view-pin-symbolic')
                pin.add_css_class('signal')
                heading.prepend(accessible(pin, 'Pinned'))
            row = Gtk.ListBoxRow(child=box(heading, label(' '.join(preview) or 'Empty note',
                                  'snippet', shorten=True), spacing=5, vertical=True))
            row.note_id = item['id']
            self.index.append(row)
            if row.note_id == (first if select_first else self.current):
                self.index.select_row(row)
        if select_first:
            self.open_note(first, focus=False)

    def open_note(self, note_id, focus=True):
        if not self.flush():
            return
        try:
            item = self.store.get(note_id) if note_id is not None else None
        except sqlite3.Error as error:
            self.toast(str(error))
            return
        self.current = note_id
        for row in self.index:
            if getattr(row, 'note_id', None) == note_id:
                self.index.select_row(row)
                break
        self.loading = True
        self.finder.close(focus=False)
        self.title_entry.set_text(item['title'] if item else '')
        self.buffer.set_text(item['body'] if item else '')
        self.buffer.place_cursor(self.buffer.get_start_iter())
        self.loading = False
        self.pin_state(bool(item and item['pinned']))
        self.archive.set_label('Restore' if item and item['archived'] else 'Archive')
        self.actions.set_sensitive(bool(item))
        self.saved.set_text('Saved' if item else 'New note')
        self.stats()
        if focus:
            if self.split.get_collapsed():
                self.split.set_show_sidebar(False)
            (self.body if item else self.title_entry).grab_focus()

    def pin_state(self, pinned):
        self.pin.set_tooltip_text('Unpin note' if pinned else 'Pin note')
        self.pin.set_icon_name('view-pin-symbolic')
        (self.pin.add_css_class if pinned else self.pin.remove_css_class)('signal')
        (self.pin.add_css_class if pinned else self.pin.remove_css_class)('raised')

    def create(self):
        if self.flush():
            self.loading = True
            self.query.set_text('')
            self.sections.set_active(0)
            self.loading = False
            self.open_note(None)
            self.reload()

    def edited(self, *_):
        if self.loading:
            return
        self.dirty = True
        self.hint.set_visible(not self.buffer.get_char_count())
        if self.pending:
            GLib.source_remove(self.pending)
        self.pending = GLib.timeout_add(350, self.autosave)
        self.saved.set_text('Editing')

    def autosave(self):
        self.pending = None
        self.flush()
        return GLib.SOURCE_REMOVE

    def values(self):
        return self.title_entry.get_text(), self.buffer.get_text(*self.buffer.get_bounds(), False)

    def stats(self):
        _, text = self.values()
        words = len(TASK.sub('', text).split())
        self.count.set_text(f'{words:,} word' + ('' if words == 1 else 's'))
        self.hint.set_visible(not text)
        for tag in (self.done, self.checked):
            self.buffer.remove_tag(tag, *self.buffer.get_bounds())
        total = done = 0
        for match in TASK.finditer(text):
            total += 1
            if match[2] in CHECKED:
                done += 1
                check = self.buffer.get_iter_at_offset(match.start(2))
                start = self.buffer.get_iter_at_offset(match.end())
                stop = start.copy()
                if not stop.ends_line():
                    stop.forward_to_line_end()
                self.buffer.apply_tag(self.checked, check, start)
                self.buffer.apply_tag(self.done, start, stop)
        self.tasks.set_text(f'{done} of {total} done' if total else '')
        self.next_open.set_visible(done < total)
        self.progress.set_visible(bool(total))
        self.progress.set_fraction(done / total if total else 0)

    def jump_task(self, reverse=False):
        caret = self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_offset()
        target = unfinished_task(self.values()[1], caret, reverse)
        if target is None:
            self.toast('No unfinished tasks')
            return
        if self.finder.bar.get_reveal_child():
            self.finder.close(focus=False)
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)
        self.body.grab_focus()
        self.buffer.place_cursor(self.buffer.get_iter_at_offset(target))
        self.body.scroll_to_mark(self.buffer.get_insert(), 0.15, True, 0, 0.35)

    def flush(self):
        if self.pending:
            GLib.source_remove(self.pending)
            self.pending = None
        if not self.dirty:
            return True
        self.finder.refresh(navigate=False)
        title, body = self.values()
        if self.current is None and not (title or body):
            self.dirty = False
            self.saved.set_text('New note')
            self.stats()
            return True
        try:
            self.current = self.store.write(self.current, title, body)
        except sqlite3.Error as error:
            self.saved.set_text('Unsaved')
            self.saved.set_tooltip_text(str(error))
            self.toast('Could not save. Retry with Ctrl+S.')
            return False
        if not self.actions.get_sensitive():
            self.loading = True
            self.sections.set_active(0)
            self.loading = False
        self.dirty = False
        self.saved.set_text('Saved')
        self.saved.set_tooltip_text(None)
        self.actions.set_sensitive(True)
        self.stats()
        self.reload()
        return True

    def flag(self, name):
        if not self.flush() or self.current is None:
            return
        try:
            self.store.flag(self.current, name)
            if name == 'pinned':
                self.pin_state(self.store.get(self.current)['pinned'])
                self.reload()
            else:
                self.toast('Restored to Notes' if self.sections.get_active() else 'Moved to Archive')
                self.reload(select_first=True)
        except sqlite3.Error as error:
            self.toast(str(error))

    def current_line(self, where):
        start = where.copy()
        start.set_line_offset(0)
        stop = start.copy()
        if not stop.ends_line():
            stop.forward_to_line_end()
        return start, stop, self.buffer.get_text(start, stop, False)

    def check_clicked(self, gesture, count, x, y):
        coords = self.body.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
        hit, where = self.body.get_iter_at_location(*coords)
        if not hit or count != 1:
            return
        match = TASK.match(self.current_line(where)[2])
        if match and match.start(2) <= where.get_line_offset() < match.end(2):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.toggle_task(where)

    def continue_task(self, _, key, code, state):
        if (key not in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
                or state & Gtk.accelerator_get_default_mod_mask() or self.buffer.get_has_selection()):
            return False
        where = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        if not where.ends_line():
            return False
        start, stop, line = self.current_line(where)
        match = TASK.match(line)
        if not match:
            return False
        self.buffer.begin_user_action()
        if not line[match.end():].strip():
            self.buffer.delete(start, stop)
        else:
            self.buffer.insert_at_cursor('\n' + match[1] +
                                         ('[ ] ' if match[2].startswith('[') else '☐ '))
        self.buffer.end_user_action()
        self.body.scroll_mark_onscreen(self.buffer.get_insert())
        return True

    def toggle_task(self, where=None):
        if where is None:
            where = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        start, stop, line = self.current_line(where)
        replacement = next_task(line)
        self.buffer.begin_user_action()
        self.buffer.delete(start, stop)
        self.buffer.insert(start, replacement)
        self.buffer.place_cursor(start)
        self.buffer.end_user_action()
        self.stats()
        self.body.grab_focus()
        self.body.scroll_mark_onscreen(self.buffer.get_insert())

    def export_note(self):
        title, body = self.values()
        filename = re.sub(r'[^\w .-]', '_', note_title(title, body))[:60].strip('. ') or 'Note'
        dialog = Gtk.FileDialog(title='Export note', initial_name=filename + '.txt')
        content = ((title + '\n\n' if title else '') + body).encode()

        def saved(dialog, result):
            try:
                target = dialog.save_finish(result)
                if not target.get_path():
                    self.toast('Choose a local folder to export this note.')
                    return
                GLib.file_set_contents(target.get_path(), content)
                self.toast('Exported as plain text')
            except GLib.Error as error:
                if not error.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                    self.toast(str(error))
        dialog.save(self, None, saved)

    def key(self, _, key, code, state):
        if self.get_visible_dialog():
            return False
        mods = state & Gtk.accelerator_get_default_mod_mask()
        ctrl = Gdk.ModifierType.CONTROL_MASK
        shift = Gdk.ModifierType.SHIFT_MASK
        if key == Gdk.KEY_F4 and mods in (0, shift):
            self.jump_task(bool(mods & shift))
            return True
        searching = self.finder.bar.get_reveal_child()
        if searching and not mods and key == Gdk.KEY_Escape:
            self.finder.close()
            return True
        if ((key == Gdk.KEY_F3 and mods in (0, shift)) or
                (Gdk.keyval_to_lower(key) == Gdk.KEY_g and mods in (ctrl, ctrl | shift)) or
                (searching and key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and mods in (0, shift)
                 and self.get_focus() and (self.get_focus() == self.finder.entry or
                                           self.get_focus().is_ancestor(self.finder.entry)))):
            if searching:
                self.finder.step(-1 if mods & shift else 1)
            else:
                self.find_note(-1 if mods & shift else 1 if key == Gdk.KEY_F3 else 0)
            return True
        if mods == ctrl:
            if key == Gdk.KEY_f:
                self.split.set_show_sidebar(True)
                self.query.grab_focus()
                return True
            actions = {Gdk.KEY_n: self.create, Gdk.KEY_l: self.sidebar, Gdk.KEY_s: self.flush,
                       Gdk.KEY_Return: self.toggle_task, Gdk.KEY_KP_Enter: self.toggle_task}
            if key in actions:
                actions[key]()
                return True
        if mods == ctrl | Gdk.ModifierType.SHIFT_MASK and Gdk.keyval_to_lower(key) == Gdk.KEY_s:
            self.export_note()
            return True
        return False

    def closing(self, *_):
        if self.flush():
            self.store.db.close()
            return False
        if not self.get_visible_dialog():
            warning = Adw.AlertDialog(heading='This note has unsaved changes',
                body='Go back to export the text with Ctrl+Shift+S or retry saving with Ctrl+S.')
            warning.add_response('cancel', 'Keep editing')
            warning.add_response('discard', 'Discard changes')
            warning.set_response_appearance('discard', Adw.ResponseAppearance.DESTRUCTIVE)
            warning.set_default_response('cancel')
            warning.set_close_response('cancel')

            def answer(_, response):
                if response == 'discard':
                    self.dirty = False
                    self.close()

            warning.connect('response', answer)
            warning.present(self)
        return True


if __name__ == '__main__':
    os.umask(0o077)
    sys.exit(run('Notes', Notes))
