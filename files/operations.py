"""The window owns one foreground transfer. File writes run outside GTK."""
import os
from pathlib import Path
import subprocess
import threading

from core import Adw, Gdk, Gio, GLib, Gtk, HOME, ROOT, display, file_uri, local, protected, size
from widgets import alert, box, button, icon, label, popup, right_click
from browser import file_icon, modified
import actions
from gi.repository import GioUnix


def provider(uris, cut=False):
    listing = Gdk.FileList.new_from_list([Gio.File.new_for_uri(uri) for uri in uris])
    text = ('cut' if cut else 'copy')+'\n'+'\n'.join(uris)
    content = Gdk.ContentProvider.new_union([
        Gdk.ContentProvider.new_for_bytes('x-special/gnome-copied-files', GLib.Bytes.new(text.encode())),
        Gdk.ContentProvider.new_for_value(listing),
        Gdk.ContentProvider.new_for_bytes('text/uri-list', GLib.Bytes.new(('\r\n'.join(uris)+'\r\n').encode()))
    ])
    if cut:
        # A paste in another window must see the same cut. Only providers
        # created here can request a move, never an external list of URIs.
        content.matrix_cut = tuple(uris)
    return content


def finish_cut(clipboard, content, completed):
    """Leave any unfinished selection available to retry after a partial move."""
    if content is None or not completed or clipboard.get_content() != content:
        return
    remaining = content.matrix_cut[completed:]
    clipboard.set_content(provider(remaining, cut=True) if remaining else None)


class FileActions:
    task = None

    def open_item(self, item, choose=False):
        if protected(item.path):
            self.toast('This location is reserved for QuietGuard.')
            return
        def finished(source, result):
            try:
                if choose:
                    source.launch_finish(result)
                else:
                    Gio.AppInfo.launch_default_for_uri_finish(result)
            except GLib.Error as exc:
                if not exc.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.toast(exc.message)
        if choose:
            launcher = Gtk.FileLauncher(file=Gio.File.new_for_uri(item.uri), always_ask=True)
            launcher.launch(self, None, finished)
        else:
            # Resolve local MIME associations directly. Only Open With needs
            # the desktop chooser portal.
            context = self.get_display().get_app_launch_context()
            Gio.AppInfo.launch_default_for_uri_async(item.uri, context, None, finished)

    def external(self, path):
        if isinstance(path, Path) and protected(path):
            self.toast('This location is reserved for QuietGuard.')
            return
        # Keep special GVfs locations, including Trash recovery, in GNOME Files.
        app = GioUnix.DesktopAppInfo.new('org.gnome.Nautilus.desktop')
        try:
            if not app:
                raise ValueError('GNOME Files is unavailable.')
            uri = file_uri(path) if isinstance(path, Path) else path
            app.launch_uris([uri], self.get_display().get_app_launch_context())
        except (GLib.Error, ValueError) as exc:
            self.toast(str(exc))

    def terminal(self, path):
        if protected(path):
            self.toast('This location is reserved for QuietGuard.')
            return
        try:
            subprocess.Popen(['ptyxis', '--new-window', '--working-directory='+str(path)])
        except OSError as exc:
            self.toast(str(exc))

    def properties(self, item=None):
        item = item or next(iter(self.current.selected()), None)
        if not item:
            return
        img = Gtk.Image()
        file_icon(item, img, True)
        if not item.dir:
            img.set_pixel_size(168 if Gio.content_type_guess(item.name,None)[0].startswith('image/') else 60)
            self.thumbnails.request(img, item)
        info = box(img, vertical=True, spacing=7)
        for field, value in [('Location', display(item.path.parent)), ('Type', 'Symbolic link' if item.link
                else 'Folder' if item.dir else Gio.content_type_get_description(Gio.content_type_guess(item.name, None)[0])),
                ('Modified', modified(item.mtime))]:
            info.append(box(label(field, 'muted', width_request=82),
                            label(value, expand=True, selectable=True, tooltip_text=value), spacing=8))
        if not item.dir:
            info.append(box(label('Size', 'muted', width_request=82), label(size(item.size)), spacing=8))
        dialog = Adw.AlertDialog(heading=item.name, extra_child=info)
        if item.dir:
            dialog.add_response('usage', 'Disk Usage')
            dialog.connect('response', lambda _, result: self.current.analyze(item.path) if result == 'usage' else None)
        dialog.connect('closed', lambda *_: self.thumbnails.cancel(img))
        dialog.add_response('close', 'Close')
        dialog.set_close_response('close')
        dialog.present(self)

    def copy(self, cut=False):
        uris = [Gio.File.new_for_uri(it.uri).get_uri() for it in self.current.selected()]
        if not uris:
            return
        value = provider(uris, cut)
        if self.get_clipboard().set_content(value):
            self.toast(f"{len(uris)} ready to move" if cut else f"Copied {len(uris)} to clipboard")

    def copy_path(self):
        selected = self.current.selected()
        text = '\n'.join(display(item.path) for item in selected) if selected else display(self.current.loc.path)
        self.get_clipboard().set(text)
        self.toast('Path copied')

    def paste(self, path=None):
        if path is None and self.current.loc.kind != 'folder':
            return
        folder = path or self.current.loc.path
        clip = self.get_clipboard()
        content = clip.get_content()
        def ready(cb, res):
            try:
                listing = cb.read_value_finish(res)
                if cb.get_content() != content:
                    self.toast('Clipboard changed. Paste again.')
                    return
                if not listing:
                    raise ValueError('Copy files first.')
                uris = [f.get_uri() for f in listing.get_files()]
                if not uris:
                    raise ValueError('Copy files first.')
                if getattr(content, 'matrix_cut', None) == tuple(uris):
                    self.run_task('move', uris, folder, cut=content)
                else:
                    self.run_task('copy', uris, folder)
            except (GLib.Error, ValueError):
                self.toast('Copy files first.')
        clip.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT, None, ready)

    def drag_source(self, row, browser):
        source = Gtk.DragSource(actions=Gdk.DragAction.COPY)
        def prepare(*_):
            item = row.bound_row.get_item() if row.bound_row else None
            if not item:
                return None
            selection = browser.selected()
            if item not in selection:
                selection = [item]
            return provider([it.uri for it in selection])
        source.connect('prepare', prepare)
        row.add_controller(source)

    def drop_target(self, widget, destination):
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        def drop(_, files, x, y):
            folder = destination()
            if not folder:
                return False
            self.run_task('copy', [f.get_uri() for f in files.get_files()], folder)
            return True
        target.connect('drop', drop)
        widget.add_controller(target)

    def ask_name(self, op):
        tab = self.current
        items = tab.selected()
        rename = op == 'rename'
        if (rename and len(items) != 1) or (not rename and tab.loc.kind != 'folder'):
            return
        if rename and os.fsencode(items[0].name) != os.fsencode(items[0].path.name):
            self.toast('This name contains invalid text. Use GNOME Files to rename it.')
            return
        folder = tab.loc.path
        initial = items[0].name if rename else ''
        entry = Gtk.Entry(text=initial, activates_default=True, placeholder_text='Name')
        heading = {'mkdir':'New Folder', 'touch':'New File', 'rename':'Rename'}[op]
        dialog = Adw.AlertDialog(heading=heading, extra_child=entry)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('ok', 'Rename' if rename else 'Create')
        dialog.set_response_appearance('ok', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('ok')
        dialog.set_close_response('cancel')
        def changed(_):
            name = entry.get_text()
            valid = bool(name.strip()) and name not in ('.','..',initial) and '/' not in name
            dialog.set_response_enabled('ok', valid)
        def respond(_, response):
            if response == 'ok':
                self.run_task(op, [items[0].uri] if rename else [], None if rename else folder, entry.get_text())
        entry.connect('changed', changed)
        changed(entry)
        dialog.connect('response', respond)
        dialog.present(self)
        entry.grab_focus()
        end = initial.rfind('.') if rename and not items[0].dir else -1
        entry.select_region(0, end if end > 0 else -1)

    def trash(self):
        items = self.current.selected()
        if not items:
            return
        subject = f'“{items[0].name}”' if len(items) == 1 else f'{len(items)} items'
        dialog = Adw.AlertDialog(heading='Move '+subject+' to Trash?',
            body='Restore items from Trash in GNOME Files. If a drive lacks Trash support, this action will stop.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('trash', 'Move to Trash')
        dialog.set_close_response('cancel')
        dialog.set_response_appearance('trash', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect('response', lambda _, result: self.run_task('trash', [it.uri for it in items])
                       if result == 'trash' else None)
        dialog.present(self)

    def run_task(self, op, sources, folder=None, name=None, *, cut=None):
        if self.task:
            self.toast('Finish or stop the current operation first.')
            return
        tab = self.current
        original = tab.loc
        target = file_uri(folder) if folder else None
        self.task = cancel = Gio.Cancellable()
        self.work.set_visible(True)
        self.task_text.set_text('Working…')
        self.work_spinner.start()
        completed = 0
        def progress(done, total, name):
            nonlocal completed
            completed = done
            if done == total or done % max(1, total // 80) == 0:
                GLib.idle_add(report, f'{done:,} / {total:,}   ·   '+name)
        def report(message):
            if self.task is cancel:
                self.task_text.set_text(message)
        def execute():
            try:
                results = actions.run(op, sources, target, name, cancel, progress)
            except Exception as exc:
                cause = exc.__cause__ or exc
                stopped = isinstance(cause, GLib.Error) and cause.matches(
                    Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED)
                GLib.idle_add(finish, [], exc.message if isinstance(exc, GLib.Error) else str(exc), stopped)
            else:
                GLib.idle_add(finish, results, None)
        def finish(results, error, stopped=False):
            self.task = None
            self.work_spinner.stop()
            self.work.set_visible(False)
            if cut is not None:
                finish_cut(self.get_clipboard(), cut, completed)
            if stopped:
                self.toast(f'Stopped after {completed:,} of {len(sources):,} items' if completed else 'Operation stopped')
            elif error is not None:
                alert(self, 'Operation stopped', error)
            else:
                self.toast({'trash':'Moved to Trash', 'copy':'Copied', 'move':'Moved', 'touch':'File created',
                            'mkdir':'Folder created', 'rename':'Renamed'}[op])
            if not tab.disposed and tab.loc == original:
                tab.reload(results if original.kind == 'folder' and (not folder or original.path == folder) else None)
            if self.current and self.current is not tab and self.current.dirty:
                self.current.refresh_dirty()
        threading.Thread(target=execute, daemon=False).start()

    def context(self, tab, x, y):
        if tab.loc.kind == 'disks' or tab != self.current:
            return
        child = tab.scroller.pick(x, y, Gtk.PickFlags.DEFAULT)
        while child and child != tab.scroller and not getattr(child, 'bound_row', None):
            child = child.get_parent()
        binding = getattr(child, 'bound_row', None)
        item = binding.get_item() if binding else None
        if not item:
            tab.selection.unselect_all()
            items = [('New Folder', lambda: self.ask_name('mkdir'), 'Ctrl+Shift+N'),
                     ('New File', lambda: self.ask_name('touch')),
                     ('Paste', self.paste, 'Ctrl+V'),None] if tab.loc.kind == 'folder' else []
            items.extend([('Copy Path', self.copy_path), ('Disk Usage', tab.analyze), ('Refresh', tab.reload, 'F5')])
        else:
            pos = binding.get_position()
            if tab.store.get_item(pos) != item:
                return
            if not tab.selection.is_selected(pos):
                tab.selection.select_item(pos, True)
            single = tab.selection.get_selection().get_size() == 1
            items = []
            if single:
                items.append(('Open', lambda: tab.activate(item)))
                if item.dir:
                    items.extend([('Open in New Tab', lambda: self.new_tab(item.path)),
                                  ('Disk Usage', lambda: tab.analyze(item.path)),
                                  ('Toggle Bookmark', lambda: self.bookmark(item.path))])
                else:
                    items.append(('Open With…', lambda: self.open_item(item, True)))
                if tab.loc.kind != 'folder':
                    items.append(('Show in Folder', lambda: tab.reveal_item(item)))
                items.append(None)
            items.extend([('Cut', lambda: self.copy(True), 'Ctrl+X'), ('Copy', self.copy, 'Ctrl+C'),
                          ('Copy Path', self.copy_path, 'Ctrl+Shift+C')])
            if single:
                items.extend([('Rename…', lambda: self.ask_name('rename'), 'F2'),
                              ('Properties', lambda: self.properties(item), 'Space')])
            items.extend([None, ('Move to Trash…', self.trash, 'Del')])
        popup(tab.scroller, items, (x,y))
