#!/usr/bin/python3 -IB
"""Matrix Files, a native GTK4 file manager for GNOME."""
import os
import sys
from collections import deque
from pathlib import Path

# -I ignores PYTHONPATH, the current directory and site packages in the home folder.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import (APP_ID, HOME, ROOT, Adw, Gdk, Gio, GLib, Gtk, Location, Pango,
                  display, file_uri, local, prefs, protected, protected_roots, save, storage_mounts, title)
from browser import Browser, Step
from operations import FileActions
from thumbnails import Thumbnails
from widgets import CENTER, alert, box, button, clear, icon, label, popup, right_click, scroll

ICON_SIZES = (52, 64, 80, 100, 120)
PLACES = [('Downloads', 'folder-download'), ('Documents', 'folder-documents'),
          ('Desktop', 'user-desktop'), ('Music', 'folder-music'),
          ('Pictures', 'folder-pictures'), ('Videos', 'folder-videos')]


def special_dirs():
    roots = protected_roots()
    seen = {HOME}
    yield 'Home', 'user-home', HOME
    for name, symbol in PLACES:
        key = getattr(GLib.UserDirectory, 'DIRECTORY_'+name.upper(), None)
        if name == "Downloads":
            key = GLib.UserDirectory.DIRECTORY_DOWNLOAD
        configured = GLib.get_user_special_dir(key) if key is not None else None
        path = Path(configured) if configured else HOME / name
        if path.is_absolute() and path not in seen and not protected(path, roots) and path.is_dir():
            seen.add(path)
            yield name, symbol, path


class Window(Adw.ApplicationWindow, FileActions):
    def __init__(self, app):
        super().__init__(application=app, title='Matrix Files', default_width=1060, default_height=704,
                         width_request=620, height_request=380)
        self.preferences = prefs()
        self.thumbnails = Thumbnails()
        self.badges = {p: ('computer' if symbol == 'user-desktop' else symbol)
                       for _, symbol, p in special_dirs()}
        self.grid = self.preferences.get('grid', True)
        pixels = self.preferences.get('icon_size')
        self.icon_size = pixels if type(pixels) is int and pixels in ICON_SIZES else 80
        self.hidden = self.preferences.get('hidden', False)
        self.bookmarks = []
        for uri in self.preferences.get('bookmarks', []):
            if isinstance(uri, str) and uri.startswith('file:///') and '%00' not in uri and '\x00' not in uri:
                path = local(uri)
                if path not in self.bookmarks:
                    self.bookmarks.append(path)
        self.volumes = Gio.VolumeMonitor.get()
        self.volume_ids = [self.volumes.connect(signal, self.volume_changed)
                           for signal in ('mount-added','mount-removed','mount-changed')]
        self.tabs = Adw.TabView(vexpand=True)
        self.closed_tabs = deque(maxlen=8)
        self.tabs.connect('notify::selected-page', self.tab_changed)
        self.tabs.connect('page-detached', self.detach)
        self.bar = Adw.TabBar(view=self.tabs, autohide=True, expand_tabs=False)
        self.split = Adw.OverlaySplitView(min_sidebar_width=210, max_sidebar_width=210,
                                          sidebar_width_unit=Adw.LengthUnit.PX)
        self.side = box(vertical=True, css='places')
        self.split.set_sidebar(self.side)
        self.build_sidebar()
        self.work_spinner = Gtk.Spinner()
        self.task_text = label('', expand=True)
        self.work = box(self.work_spinner, self.task_text,
                        button('Stop operation', lambda: self.task and self.task.cancel(), 'process-stop'),
                        spacing=12, css='work', visible=False)
        self.split.set_content(box(self.toolbar(), self.bar, self.work, self.tabs, vertical=True))
        self.overlay = Adw.ToastOverlay(child=self.split)
        self.set_content(self.overlay)
        small = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 860px'))
        small.add_setter(self.split, 'collapsed', True)
        self.add_breakpoint(small)
        self.connect('close-request', self.on_close)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.key)
        self.add_controller(keys)
        mouse = Gtk.GestureClick(button=0)
        mouse.connect('pressed', lambda gesture,*_: self.history_button(gesture.get_current_button()))
        self.add_controller(mouse)

    def history_button(self, number):
        if number in (8,9):
            self.current.travel(-1 if number == 8 else 1)

    @property
    def current(self):
        page = self.tabs.get_selected_page()
        return page.get_child() if page else None

    def pages(self):
        return [self.tabs.get_nth_page(i).get_child() for i in range(self.tabs.get_n_pages())]

    def toast(self, message):
        if getattr(self, 'last_toast', None):
            self.last_toast.dismiss()
        self.last_toast = Adw.Toast(title=message, use_markup=False, timeout=2)
        self.last_toast.connect('dismissed', self.dismissed)
        self.overlay.add_toast(self.last_toast)

    def dismissed(self, toast):
        if self.last_toast == toast:
            self.last_toast = None

    def remember(self):
        try:
            save({'grid': self.grid, 'icon_size': self.icon_size, 'hidden': self.hidden,
                  'bookmarks': [file_uri(p) for p in self.bookmarks]})
        except (OSError,GLib.Error) as exc:
            self.toast(str(exc))

    def volume_labels(self):
        return {v.get_root().get_path(): v.get_name() for v in self.volumes.get_mounts()
                if not v.is_shadowed() and v.get_root().is_native()}

    def build_sidebar(self):
        clear(self.side)
        self.places = {}
        heading = box(label('Files', 'sidebar-title', True), button('New tab  ·  Ctrl+T',
                      lambda: self.new_tab(self.current.loc.path), 'tab-new'), css='side-title')
        self.side.append(Gtk.WindowHandle(child=heading))
        nav = box(vertical=True, css='navigation', spacing=2)
        def place(text, symbol, action, key=None, path=None):
            def choose():
                if self.split.get_collapsed():
                    self.split.set_show_sidebar(False)
                action()
            b = button(text, choose)
            b.set_child(box(icon(symbol, 17), label(text, expand=True), spacing=13))
            b.add_css_class('place')
            nav.append(b)
            if key:
                self.places[key] = b
            if path:
                self.drop_target(b, lambda: path)
                b.set_tooltip_text(display(path))
            return b
        for text, symbol, path in special_dirs():
            place(text, symbol, lambda p=path: self.current.navigate(p), path, path)
        place('Trash', 'user-trash', lambda: self.external('trash:///')).set_tooltip_text('Recover files in GNOME Trash')
        nav.append(label('Storage', 'section'))
        place('Disks', 'drive-harddisk', self.disks, 'disks')
        place('Disk Usage', 'usage', lambda: self.current.analyze(), 'usage')
        place('File System', 'computer', lambda: self.current.navigate('/'), Path('/'), Path('/'))
        volumes = self.volume_labels()
        try:
            drives = sorted(storage_mounts(volumes, sidebar=True), key=lambda d: volumes[d[0]].casefold())
        except OSError:
            drives = []
        for root, fs, _device in drives:
            path = Path(root)
            if path in self.places:
                continue
            symbol = 'media-optical' if fs in ('iso9660', 'udf') else 'drive-removable-media'
            place(volumes[root], symbol, lambda p=path: self.current.navigate(p), path, path)
        roots = protected_roots()
        # Keep unavailable bookmarks in settings so reconnecting a drive restores them.
        bookmarks = [p for p in self.bookmarks
                     if p not in self.places and not protected(p, roots) and p.is_dir()]
        if bookmarks:
            nav.append(label('Bookmarks', 'section'))
            for path in bookmarks:
                b = place(title(path), 'user-bookmarks', lambda p=path: self.current.navigate(p), None, path)
                self.places.setdefault(path, b)
                right_click(b, lambda x,y,w=b,p=path: popup(w, [('Remove Bookmark', lambda: self.bookmark(p))]))
        self.side.append(scroll(nav))
        self.sidebar_state()

    def sidebar_state(self):
        if self.current:
            loc = self.current.loc
            key = loc.kind if loc.kind in ('usage','disks') else loc.path
            for value, btn in self.places.items():
                if value == key:
                    btn.add_css_class('active')
                else:
                    btn.remove_css_class('active')

    def volume_changed(self, *_):
        self.build_sidebar()
        for tab in self.pages():
            if tab.loc.kind == 'disks':
                tab.reload()

    def bookmark(self, path=None):
        path = path or self.current.loc.path
        if path in self.bookmarks:
            self.bookmarks.remove(path)
            self.toast('Bookmark removed')
        elif path in self.places:
            self.toast('Already in the sidebar')
            return
        else:
            self.bookmarks.append(path)
            self.toast('Folder bookmarked')
        self.remember()
        self.build_sidebar()

    def toolbar(self):
        self.back_btn = button('Back  ·  Alt+Left', lambda: self.current.travel(-1), 'go-previous')
        self.forward_btn = button('Forward  ·  Alt+Right', lambda: self.current.travel(1), 'go-next')
        self.up_btn = button('Parent folder  ·  Alt+Up', lambda: self.current.parent(), 'go-up')
        self.crumbs = box(spacing=2, hexpand=True, css='crumbs')
        self.entry = Gtk.Entry(hexpand=True)
        self.entry.connect('activate', self.submit)
        self.entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, 'window-close-symbolic')
        self.entry.connect('icon-release', lambda *_: self.cancel_entry())
        self.entry_stack = Gtk.Stack(hexpand=True)
        self.entry_stack.add_named(self.crumbs, 'path')
        self.entry_stack.add_named(self.entry, 'edit')
        self.add_btn = button('Create', self.create_menu, 'list-add')
        self.menu_btn = button('More options', self.more, 'open-menu')
        self.search_btn = button('Search this folder  ·  Ctrl+F', lambda: self.edit(True), 'system-search')
        self.mode = None
        bar = box(button('Toggle sidebar  ·  F9', self.toggle_sidebar, 'sidebar-show'),
                  self.back_btn, self.forward_btn, self.up_btn, self.entry_stack,
                  self.search_btn, self.add_btn, self.menu_btn,
                  Gtk.WindowControls(side=Gtk.PackType.END, decoration_layout=':minimize,maximize,close'),
                  spacing=2, css='toolbar')
        return Gtk.WindowHandle(child=bar)

    def toggle_sidebar(self):
        self.split.set_show_sidebar(not self.split.get_show_sidebar())

    def sync(self):
        if not self.current:
            return
        tab, loc = self.current, self.current.loc
        self.set_title(loc.label+' — Matrix Files')
        self.mode = None
        self.entry_stack.set_visible_child_name('path')
        self.back_btn.set_sensitive(bool(tab.back))
        self.forward_btn.set_sensitive(bool(tab.forward))
        self.up_btn.set_sensitive(loc.kind != 'disks' and (loc.kind == 'search' or loc.path != loc.path.parent))
        self.add_btn.set_sensitive(loc.kind == 'folder')
        self.search_btn.set_sensitive(loc.kind != 'disks')
        self.sidebar_state()
        clear(self.crumbs)
        if loc.kind == 'disks':
            self.crumbs.append(label('Disks', 'crumbtitle', expand=True))
            return
        path = loc.path
        start = HOME if path.is_relative_to(HOME) else Path('/')
        chain = [path]
        while chain[0] != start and chain[0] != chain[0].parent:
            chain.insert(0, chain[0].parent)
        def jump(part):
            if loc.kind == 'usage':
                tab.analyze(part)
            else:
                tab.navigate(part)
        if len(chain) > 3:
            ancestors = chain[:-2]
            def show_ancestors():
                choices = [(title(p), lambda parent=p: jump(parent)) for p in reversed(ancestors)]
                popup(overflow, choices, scrollable=True)
            overflow = button('Show parent folders', show_ancestors, text='…')
            self.crumbs.append(overflow)
            self.crumbs.append(icon('go-next', 11))
            chain = chain[-2:]
        for index, part in enumerate(chain):
            if index:
                self.crumbs.append(icon('go-next', 11))
            last = part == path
            part_btn = button(display(part), lambda p=part: self.edit() if p == path else jump(p))
            text = label(title(part), 'crumbtitle' if last else 'muted', max_width_chars=21)
            part_btn.set_hexpand(False)
            text.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            part_btn.set_child(text)
            self.crumbs.append(part_btn)
        edit = button('Enter path  ·  Ctrl+L', self.edit)
        edit.set_child(Gtk.Box())
        edit.set_hexpand(True)
        self.crumbs.append(edit)

    def edit(self, search=False):
        loc = self.current.loc
        if search and loc.kind == 'disks':
            return
        if self.current.filter_bar.get_visible():
            self.current.close_filter()
        self.mode = 'search' if search else 'path'
        self.entry_stack.set_visible_child_name('edit')
        self.entry.set_placeholder_text('Search subfolders · Enter to search' if search else 'Enter a path')
        self.entry.set_text((loc.query if search else display(loc.path)))
        self.entry.grab_focus()
        self.entry.select_region(0,-1)

    def cancel_entry(self):
        self.mode = None
        self.entry_stack.set_visible_child_name('path')
        if self.current.view:
            self.current.view.grab_focus()

    def submit(self, entry):
        value = entry.get_text()
        if not value:
            return
        if self.mode == 'search':
            self.current.navigate(Location('search', self.current.loc.path, value))
        else:
            try:
                p = local(value) if value.startswith('file://') else Path(value).expanduser()
                if not p.is_absolute():
                    p = self.current.loc.path / p
                self.current.navigate(Path(os.path.abspath(p)))
            except (ValueError, OSError, RuntimeError) as exc:
                self.toast(str(exc))

    def disks(self):
        self.current.navigate(Location('disks', HOME))

    def create_menu(self):
        popup(self.add_btn, [('New Folder', lambda: self.ask_name('mkdir'), 'Ctrl+Shift+N'),
                             ('New File', lambda: self.ask_name('touch')), ('Paste',self.paste,'Ctrl+V')])

    def more(self):
        loc = self.current.loc
        entries = [('New Tab', lambda: self.new_tab(loc.path), 'Ctrl+T')]
        if self.closed_tabs:
            entries.append(('Reopen Closed Tab', self.reopen_tab, 'Ctrl+Shift+T'))
        entries.append(('New Window', lambda: self.get_application().window(loc.path), 'Ctrl+N'))
        if loc.kind == 'folder' and self.current.view:
            entries.append(('Filter This Folder', self.current.open_filter, 'Ctrl+I'))
        entries.extend([('Refresh', self.current.reload, 'F5'), None, ('Disks', self.disks, 'Ctrl+Shift+D')])
        if loc.kind != 'disks':
            entries.extend([('Disk Usage', self.current.analyze, 'Ctrl+U'),
                 ('Remove Bookmark' if loc.path in self.bookmarks else 'Bookmark Folder', self.bookmark, 'Ctrl+D'),
                 ('Hide Hidden Files' if self.hidden else 'Show Hidden Files', self.toggle_hidden, 'Ctrl+H'),
                 None, ('Open in Terminal', lambda: self.terminal(loc.path)),
                 ('Open in GNOME Files', lambda: self.external(loc.path))])
        entries.append(('Keyboard Shortcuts', self.shortcuts, 'Ctrl+?'))
        popup(self.menu_btn, entries)

    def shortcuts(self):
        alert(self, 'Keyboard Shortcuts', 'Ctrl+L    Edit path\nCtrl+I    Filter this folder\n'
              'Ctrl+F    Search including subfolders\nCtrl+U    Disk usage\n'
              'Ctrl+Shift+D    Disks\nCtrl+D    Bookmark folder\nCtrl+H    Hidden files\nCtrl+1 / 2    Grid / list\n'
              'Ctrl++ / −    Resize grid icons\nCtrl+0    Reset icon size\n'
              'Ctrl+T / W    New / close tab\nCtrl+Shift+T    Reopen closed tab\n'
              'Alt+← / →    Back / forward\nAlt+↑    Parent folder\n'
              'Ctrl+Shift+N    New folder\nCtrl+C / X / V    Copy / cut / paste\nCtrl+Shift+C    Copy path\n'
              'F2    Rename\nSpace    Properties\nDelete    Move to Trash\nF9    Toggle sidebar')

    def toggle_hidden(self):
        self.hidden = not self.hidden
        self.remember()
        for tab in self.pages():
            if tab.loc.kind in ('folder','search'):
                tab.reload()

    def zoom(self, delta):
        index = ICON_SIZES.index(self.icon_size)
        size = ICON_SIZES[max(0, min(len(ICON_SIZES)-1, index+delta))] if delta else 80
        self.set_grid(True, size)

    def set_grid(self, grid, pixels=None):
        pixels = pixels or self.icon_size
        if self.grid == grid and self.icon_size == pixels:
            return
        self.grid = grid
        self.icon_size = pixels
        self.remember()
        for tab in self.pages():
            if tab.loc.kind == 'folder':
                tab.refresh_view()

    def reopen_tab(self):
        if not self.closed_tabs:
            self.toast('No closed tabs in this window')
            return
        self.new_tab(restore=self.closed_tabs.pop())

    def new_tab(self, path=HOME, *, restore=None, selected=None):
        tab = Browser(self)
        if restore:
            tab.back, tab.forward = restore.back, restore.forward
            tab.sort_key, tab.reverse = restore.sort_key, restore.reverse
            page = self.tabs.insert(tab, min(restore.position, self.tabs.get_n_pages()))
        else:
            page = self.tabs.append(tab)
        tab.page = page
        self.tabs.set_selected_page(page)
        right_click(tab.scroller, lambda x,y: self.context(tab, x,y))
        self.drop_target(tab.scroller, lambda: tab.loc.path if tab.loc.kind == 'folder' else None)
        tab.load(restore.current if restore else Step(Location('folder', path), selected or set(), 0, False),
                 reveal=bool(selected))
        return tab

    def tab_changed(self, *_):
        tab = self.current
        if tab and tab.page:
            self.sync()
            tab.refresh_dirty()

    def detach(self, _, page, pos):
        tab = page.get_child()
        if self.tabs.get_n_pages() and not tab.disposed:
            self.closed_tabs.append(tab.closed_tab(pos))
        tab.close()
        if not self.tabs.get_n_pages():
            self.close()

    def close_tab(self):
        if self.tabs.get_n_pages() <= 1:
            self.close()
        else:
            self.tabs.close_page(self.tabs.get_selected_page())

    def on_close(self, *_):
        if self.task:
            self.toast('Finish or stop the file operation before closing.')
            return True
        for sig in self.volume_ids:
            self.volumes.disconnect(sig)
        self.volume_ids.clear()
        self.closed_tabs.clear()
        for tab in self.pages():
            tab.close()
        return False

    def key(self, controller, key, code, mods):
        if self.get_visible_dialog() or not self.current:
            return False
        focus = self.get_focus()
        if focus and focus.get_ancestor(Gtk.Popover):
            return False
        if self.mode and key == Gdk.KEY_Escape:
            self.cancel_entry()
            return True
        lower = Gdk.keyval_to_lower(key)
        ctrl = bool(mods & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(mods & Gdk.ModifierType.ALT_MASK)
        shift = bool(mods & Gdk.ModifierType.SHIFT_MASK)
        if self.current.filter_bar.get_visible() and key == Gdk.KEY_Escape:
            self.current.close_filter()
            return True
        if ctrl and not alt and not shift and lower == Gdk.KEY_i and self.current.loc.kind == 'folder':
            self.current.open_filter()
            return True
        if ctrl and lower in (Gdk.KEY_l, Gdk.KEY_f):
            self.edit(lower == Gdk.KEY_f)
            return True
        # Reopening a tab is window-wide, including while typing in the
        # location or search bar. Leave text editing shortcuts to the entry.
        if ctrl and shift and lower == Gdk.KEY_t:
            if alt:
                return False
            self.reopen_tab()
            return True
        if isinstance(focus, Gtk.Editable):
            return False
        tab = self.current
        if ctrl and not alt and tab.loc.kind == 'folder':
            if lower in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self.zoom(1)
                return True
            if lower in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract, Gdk.KEY_0):
                self.zoom(0 if lower == Gdk.KEY_0 else -1)
                return True
        if ctrl:
            actions = {Gdk.KEY_t:lambda: self.new_tab(tab.loc.path),
                       Gdk.KEY_w:self.close_tab,
                       Gdk.KEY_n:lambda: self.ask_name('mkdir') if shift else self.get_application().window(tab.loc.path),
                       Gdk.KEY_h:self.toggle_hidden, Gdk.KEY_d:self.disks if shift else self.bookmark,
                       Gdk.KEY_u:tab.analyze, Gdk.KEY_r:tab.reload, Gdk.KEY_1:lambda: self.set_grid(True),
                       Gdk.KEY_2:lambda: self.set_grid(False), Gdk.KEY_a:tab.selection.select_all,
                       Gdk.KEY_c:self.copy_path if shift else self.copy, Gdk.KEY_x:lambda: self.copy(True),
                       Gdk.KEY_v:self.paste, Gdk.KEY_question:self.shortcuts}
        elif alt:
            actions = {Gdk.KEY_Left: lambda: tab.travel(-1), Gdk.KEY_Right: lambda: tab.travel(1),
                       Gdk.KEY_Up:tab.parent, Gdk.KEY_Home:lambda: tab.navigate(HOME),Gdk.KEY_Return:self.properties}
        else:
            actions = {Gdk.KEY_F2:lambda: self.ask_name('rename'), Gdk.KEY_F5:tab.reload,
                       Gdk.KEY_Delete:self.trash, Gdk.KEY_BackSpace:lambda: tab.travel(-1), Gdk.KEY_F9:self.toggle_sidebar}
            if tab.selection.get_selection().get_size():
                actions[Gdk.KEY_space] = self.properties
            if key == Gdk.KEY_Escape:
                if tab.loading:
                    tab.stop()
                elif tab.loc.kind == 'search':
                    tab.travel(-1)
                else:
                    tab.selection.unselect_all()
                return True
        if not ctrl and not alt and not self.mode and tab.loc.kind == 'folder':
            char = chr(Gdk.keyval_to_unicode(key))
            if char.isalnum():
                self.edit(True)
                self.entry.set_text(char)
                self.entry.set_position(-1)
                return True
        if lower in actions:
            actions[lower]()
            return True
        return False


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.get_style_manager().set_color_scheme(Adw.ColorScheme.PREFER_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_path(str(ROOT / 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.Window.set_default_icon_name(APP_ID)

        from reveal import register
        register(self)

    def window(self, path=HOME, *, selected=None):
        w = Window(self)
        w.new_tab(path, selected=selected)
        w.present()
        return w

    def do_activate(self):
        self.window()

    def do_open(self, files, count, hint):
        window = self.get_active_window()
        for f in files:
            path = f.get_path()
            if not path:
                if window is None:
                    window = self.window()
                if f.get_uri_scheme() in {'trash','network','smb','sftp','dav','davs','mtp','afc','recent','admin'}:
                    window.external(f.get_uri())
                else:
                    window.toast('This location needs a local folder.')
                continue
            target = Path(path)
            selected = None
            if not protected(target) and target.is_file():
                # An application can pass a local download directly via %U.
                selected = {file_uri(target)}
                target = target.parent
            if window is None:
                window = self.window(target, selected=selected)
            else:
                window.new_tab(target, selected=selected)
        if window:
            window.present()


if __name__ == '__main__':
    GLib.set_application_name('Matrix Files')
    sys.exit(Application().run(sys.argv))
