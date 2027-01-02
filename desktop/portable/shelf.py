# SPDX-License-Identifier: GPL-2.0-or-later
"""Matrix launcher and adaptive dock for GTK 3 X11 and layer-shell sessions."""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import time
import unicodedata

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from surface import Surface, text, rounded, dots, ease, icon
from shelf_icons import artwork, stamp, PREFERRED, ROLES
from shelf_windows import NativeWindows, Window


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value).casefold()
                   if not unicodedata.combining(c))


FILES = 'io.local.MatrixFiles.desktop'
ALIASES = {'fi', 'fil', 'file', 'files', 'file manager', 'file explorer', 'explorer'}
FOLDERS = ('Downloads', 'Documents', 'Desktop', 'Music', 'Pictures', 'Videos')
TOOLS = {'Utility', 'Settings', 'System', 'Development'}
SHORT = {'Disk Usage Analyzer':'Disk Usage', 'Fedora Media Writer':'Media Writer',
         'Document Scanner':'Scanner', 'Document Viewer':'PDF Viewer',
         'NVIDIA X Server Settings':'NVIDIA', 'Brave Web Browser':'Brave',
         'Color Profile Viewer':'Color Profiles', 'Parental Controls':'Family'}
PLACE_ICONS = {'SCREENSHOTS':'folder-pictures-symbolic', 'DOWNLOAD':'folder-download-symbolic', 'DESKTOP':'computer-symbolic',
               'PICTURES':'folder-pictures-symbolic', 'MUSIC':'folder-music-symbolic',
               'VIDEOS':'folder-videos-symbolic', 'DOCUMENTS':'folder-documents-symbolic'}


@dataclass
class Item:
    key: str
    title: str
    gicon: object
    info: object = None
    tags: str = ''
    tool: bool = False
    path: str = ''
    window: object = None
    role: str = ''


def app_title(key, name):
    if key.lower() == 'galculator.desktop' and name.casefold() == 'galculator':
        return 'Calculator'
    return name


def rank(item, query):
    name = normalize(item.title)
    if query in ALIASES and item.key == FILES:
        return -1
    if name.startswith(query):
        return 0
    if query in name:
        return 1
    if all(word in item.tags for word in query.split()):
        return 2
    return 3


def directories():
    seen = {GLib.get_home_dir()}
    for title in FOLDERS:
        key = 'DOWNLOAD' if title == 'Downloads' else title.upper()
        path = GLib.get_user_special_dir(getattr(GLib.UserDirectory, 'DIRECTORY_'+key))
        if path and os.path.isabs(path) and path not in seen:
            seen.add(path)
            glyph = 'user-desktop' if key == 'DESKTOP' else 'folder-' + key.lower()
            yield Item(key, title, Gio.ThemedIcon.new_with_default_fallbacks(glyph), path=path)


    pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or GLib.get_home_dir()
    path = os.path.join(pictures, 'Screenshots')
    if path not in seen and os.path.isabs(path):
        yield Item('SCREENSHOTS', 'Screenshots', Gio.ThemedIcon.new_with_default_fallbacks('folder-pictures'),
                   path=path)


def _default(info):
    return info and info.get_id()


def _installed():
    aliases = {'WebBrowser':'browser','FileManager':'files','TerminalEmulator':'terminal',
               'TextEditor':'editor','Calculator':'calc','Calendar':'calendar',
               'Archiving':'archive','AudioVideo':'player'}
    for app in Gio.AppInfo.get_all():
        key = app.get_id()
        if not key or not app.should_show() or not app.get_executable():
            continue
        short = key.removesuffix('.desktop').lower()
        # Xfce's exo-open shortcuts duplicate real handlers and include
        # choices for missing mail clients. Keep the installed apps instead.
        if app.get_executable() == 'exo-open':
            continue
        if short in ('foot', 'foot-server','footclient') and not os.environ.get('WAYLAND_DISPLAY'):
            continue
        name = app.get_display_name() or app.get_name()
        categories = (app.get_categories() or '').split(';')
        role = ROLES.get(short,'')
        if not role and not any(token in short for token in ('settings','-server','client')):
            role = next((kind for category,kind in aliases.items() if category in categories),'')
        tags = ' '.join([name, key, role, app.get_executable(), *(app.get_keywords() or ())])
        yield Item(key, app_title(key, name), app.get_icon(), app, normalize(tags),
                   bool(TOOLS.intersection(categories)), role=role)


def starters(apps, folder, browser):
    """One real app per task. Prefer native choices on mixed desktops."""
    desktop = os.environ.get('XDG_CURRENT_DESKTOP','').upper().split(':')
    priorities = {
        'XFCE': ('thunar','xfce4-terminal','xfce-settings-manager'),
        'MATE': ('caja','mate-terminal','matecc'),
        'KDE': ('org.kde.dolphin','org.kde.konsole','systemsettings'),
        'X-CINNAMON': ('nemo','cinnamon-settings'),
        'CINNAMON': ('nemo','cinnamon-settings'),
        'SWAY': ('foot',),
    }
    ids = [FILES.removesuffix('.desktop').lower()]
    for environment in desktop:
        ids.extend(priorities.get(environment,()))
    ids.extend(v.removesuffix('.desktop').lower() for v in (folder,browser) if v)
    for role, options in PREFERRED.items():
        matches = [a for a in apps.values() if a.role == role]
        if not matches:
            continue
        order = ids+options
        def score(item):
            name = item.key.removesuffix('.desktop').lower()
            return order.index(name) if name in order else len(order)
        yield min(matches,key=score).key


class Windows:
    """Use X11's real window list where available. Never mix Xwayland with Wayland."""
    def __init__(self):
        self.screen = None
        self.handle = None
        if 'X11' not in type(Gdk.Display.get_default()).__name__:
            return
        try:
            gi.require_version('Wnck', '3.0')
            from gi.repository import Wnck
        except (ValueError, ImportError):
            return
        if hasattr(Wnck, 'Handle'):
            self.handle = Wnck.Handle.new(Wnck.ClientType.PAGER)
            self.screen = self.handle.get_default_screen()
        else:
            self.screen = Wnck.Screen.get_default()
        if self.screen:
            self.screen.force_update()

    def items(self, apps, native=None):
        if not self.screen and native is None:
            return
        lookup = {}
        for item in apps.values():
            app_id = item.key.removesuffix('.desktop')
            for key in (app_id, app_id.split('.')[-1], item.info.get_startup_wm_class(),
                        os.path.basename(item.info.get_executable())):
                if key and key not in ('python', 'python3', 'gjs', 'env', 'flatpak', 'sh', 'bash'):
                    lookup.setdefault(key.lower(), item)
        if native is not None:
            for win in native.rows:
                app = lookup.get(win.app_id.lower().removesuffix('.desktop'))
                yield Item(app.key if app else str(win.ident), win.title,
                           app.gicon if app else None, tags=normalize(win.title+' '+win.app_id+' '+(app.title if app else '')),
                           window=win, role=app.role if app else '')
            return
        for win in reversed(self.screen.get_windows_stacked()):
            if win.is_skip_tasklist():
                continue
            title = win.get_name() or win.get_class_group_name()
            if not title:
                continue
            name = win.get_class_group_name() or ''
            app = lookup.get(name.lower())
            yield Item(app.key if app else str(win.get_xid()), title,
                       app.gicon if app else None, tags=normalize(title+' '+name), window=win)

    def activate(self, win, toggle=False):
        if not win or win not in self.screen.get_windows():
            return False
        if toggle and win.is_active() and not win.is_minimized():
            win.minimize()
        else:
            now = Gtk.get_current_event_time()
            ws = win.get_workspace()
            if ws and ws != self.screen.get_active_workspace():
                ws.activate(now)
            win.activate(now)
        return True


class Catalog:
    """Persist explicit pins and exclusions, with usage only for local launches."""
    def __init__(self):
        self.path = Path(GLib.get_user_config_dir()) / 'matrix-portable' / 'dock.json'
        self.listeners = []
        self.windows = Windows()
        try:
            state = json.loads(self.path.read_text())
            self.pins = list(dict.fromkeys(state['pins']))
            self.excluded = set(state['excluded'])
            self.counts = {k: int(v) for k,v in state['launches'].items()}
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            self.pins, self.excluded, self.counts = None, set(), {}
        self.refresh()
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect('changed', self.refresh)
        theme = Gtk.IconTheme.get_default()
        if theme:
            theme.connect('changed', self.refresh)

    def refresh(self, *_):
        stamp.cache_clear()
        self.apps = {a.key:a for a in sorted(_installed(), key=lambda i: normalize(i.title))}
        self.folder_handler = Gio.AppInfo.get_default_for_type('inode/directory',False)
        browser = Gio.AppInfo.get_default_for_uri_scheme('https')
        self.defaults = list(starters(self.apps,_default(self.folder_handler),_default(browser)))
        if self.pins is None:
            self.pins = self.defaults[:2]
        for callback in self.listeners:
            callback()

    def suggested(self, limit):
        pins = [k for k in self.pins if k in self.apps]
        priority = sorted(self.counts, key=self.counts.get, reverse=True)
        items = [self.apps[key] for key in pins]
        roles = {item.role for item in items if item.role}
        for key in dict.fromkeys(priority + self.defaults):
            item = self.apps.get(key)
            if not item or key in self.excluded or key in pins or item.role in roles:
                continue
            items.append(item)
            if item.role:
                roles.add(item.role)
        return items[:min(limit, max(len(pins),8))]

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            data = dict(pins=self.pins, excluded=sorted(self.excluded), launches=self.counts)
            Gio.File.new_for_path(str(self.path)).replace_contents(
                json.dumps(data).encode(), None, False, Gio.FileCreateFlags.PRIVATE, None)
        except (GLib.Error, OSError) as exc:
            print('Matrix dock preferences:', exc)
        for callback in self.listeners:
            callback()

    def pin(self, item):
        if item.key in self.pins:
            self.pins.remove(item.key)
            self.excluded.add(item.key)
        else:
            self.pins.append(item.key)
            self.excluded.discard(item.key)
        self.save()

    def new_window(self, item):
        # Only use the desktop entry's advertised new-window action.
        if item.info and 'new-window' in (item.info.list_actions() or ()):
            context = Gdk.Display.get_default().get_app_launch_context()
            context.set_timestamp(Gtk.get_current_event_time())
            item.info.launch_action('new-window', context)
            return True
        return False

    def launch(self, item, from_dock=False):
        if item.window:
            return self.windows.activate(item.window)
        if from_dock:
            for active in self.windows.items(self.apps):
                if item.key == active.key:
                    return self.windows.activate(active.window, toggle=True)
        context = Gdk.Display.get_default().get_app_launch_context()
        context.set_timestamp(Gtk.get_current_event_time())
        try:
            if item.path:
                location = Gio.File.new_for_path(item.path)
                if FILES in self.apps:
                    return self.apps[FILES].info.launch([location], context)
                return Gio.AppInfo.launch_default_for_uri(location.get_uri(), context)
            if item.info.launch([], context):
                self.counts[item.key] = self.counts.get(item.key, 0) + 1
                self.save()
                return True
        except GLib.Error as exc:
            print('Matrix launcher:', exc.message)
        return False


def collection(app):
    if not hasattr(app, 'catalog'):
        app.catalog = Catalog()
    return app.catalog


def _ramp(t, low=0, high=1):
    p = max(0, min(1, (t-low)/(high-low)))
    return p*p*(3 - 2*p)


def _ring(cr, x, y, lens=False):
    radius, count, dot = (8.5,14,1.5) if lens else (32,30,1.1)
    cr.set_source_rgb(1, .28, .24) if lens else cr.set_source_rgb(1, 1, 1)
    for i in range(count):
        angle = math.tau * (i/count+.125)
        cr.new_sub_path()
        cr.arc(x+radius*math.cos(angle), y+radius*math.sin(angle), dot, 0, math.tau)
    if lens:
        for pos in (9,12,15):
            cr.new_sub_path()
            cr.arc(x+pos,y+pos,dot,0,math.tau)
    cr.fill()


class Dock(Surface):
    def __init__(self, app):
        super().__init__(app, 'dock', app.width, 132, anchor='bottom', layer='top')
        self.app = app
        self.catalog = collection(app)
        self.catalog.listeners.append(self.refresh)
        self.focus = -1
        self.tip = ''
        self.hover_at = 0
        self.clicked = -1
        self.clicked_at = 0
        self.menu = None
        self.menu_css = Gtk.CssProvider()
        self.menu_css.load_from_data(b"""
            menu { background: #171717; border: 1px solid #393939; padding: 5px; }
            menuitem { color: #f6f5f2; padding: 7px 11px; border-radius: 5px; }
            menuitem:hover { background: #373737; color: white; }
            label { color: inherit; font: 500 13px Geist, sans-serif; }
            separator { background: #383838; margin: 4px 7px; min-height: 1px; }
        """)
        self.edge = getattr(app, 'autohide', False)
        self.motion = getattr(app, 'motion', True)
        self.amount = self.origin = self.goal = int(not self.edge)
        self.started = 0
        self.pending = None
        self.refresh()

    def shutdown(self):
        self._cancel_hide()
        self.catalog.listeners.remove(self.refresh)
        if self.menu:
            self.menu.destroy()

    def _cancel_hide(self):
        if self.pending:
            GLib.source_remove(self.pending)
            self.pending = None

    def _move(self, target):
        self.pending = None
        if self.goal != target:
            self.origin, self.goal = self.amount, target
            self.started = time.monotonic()
            self.redraw()
        return False

    def refresh(self):
        limit = max(1,(self.app.width-91)//64)
        self.items = self.catalog.suggested(limit) + [None]
        self.lifts = [0.] * len(self.items)
        self.focus = -1
        self.tip = ''
        first = round((self.app.width-64*(len(self.items)-1)-19)/2)
        self.centers = [first+i*64 for i in range(len(self.items))]
        self.centers[-1] += 19 if len(self.items)>1 else 10
        self.redraw()

    def hit(self, x, y):
        if 48 <= y <= 120:
            return next((i for i,c in enumerate(self.centers) if abs(x-c)<=30), -1)
        return -1

    def pointer(self, x, y):
        if self.edge:
            self._cancel_hide()
            self._move(1)
        new = self.hit(x,y)
        if new == self.focus:
            return
        now = time.monotonic()
        self.lifts = self._heights(now)
        self.hover_at = now
        self.focus = new
        if new >= 0:
            item = self.items[new]
            self.tip = item.title if item else 'Applications'
            self.tip_x = self.centers[new]
        self.redraw()

    def leave(self):
        self.lifts = self._heights(time.monotonic())
        self.hover_at = time.monotonic()
        self.focus = -1
        self.redraw()
        if self.edge and not self.pending and not self.menu:
            self.pending = GLib.timeout_add(220, self._hide_if_outside)

    def _hide_if_outside(self):
        self.pending = None
        if self.menu:
            return False
        point = self.pointer_position()
        if point and self.centers[0]-33 <= point[0] < self.centers[-1]+33 and 48 <= point[1] < 132:
            self.pointer(*point)
            return False
        return self._move(0)

    def _heights(self, now):
        heights = []
        for i,old in enumerate(self.lifts):
            target = 6 if i == self.focus else 1 if self.focus >= 0 and abs(i-self.focus)==1 else 0
            frame = ease((now-self.hover_at)/(.195 if target else .240)) if self.motion else 1
            heights.append(old+(target-old)*frame)
        return heights

    def press(self, x, y, button):
        if button == 1:
            self.clicked = self.hit(x,y)
            self.clicked_at = time.monotonic()
            self.redraw()

    def _menu_closed(self, menu):
        self.menu = None
        # GTK deactivates the menu before delivering the row's activate
        # signal. Destroying it synchronously here drops the user's click.
        GLib.idle_add(menu.destroy)
        self.leave()

    def window_actions(self, item):
        windows = [w for w in self.catalog.windows.items(self.catalog.apps) if w.key == item.key]
        for window in windows[:4]:
            title = ' '.join(window.title.split()) or item.title
            yield title, lambda *_, target=window: self.catalog.launch(target)
        launcher = self.app.launcher
        if launcher.native or len(windows) > 4:
            def show_windows(*_):
                if not launcher.opened:
                    launcher.open()
                launcher.change(2)
                if launcher.native:
                    launcher.query = item.title
                    launcher.refresh()
            yield ('Find windows…' if launcher.native else 'All windows…'), show_windows

    def click(self, x, y, button):
        i = self.hit(x,y)
        if i < 0:
            return
        item = self.items[i]
        if item and button == 2:
            self.catalog.new_window(item)
        elif item and button == 3:
            menu = Gtk.Menu()
            windows = list(self.window_actions(item))
            for title, activate in windows:
                row = Gtk.MenuItem(label=title)
                label = row.get_child()
                label.set_max_width_chars(38)
                label.set_ellipsize(Pango.EllipsizeMode.END)
                row.connect('activate', activate)
                menu.append(row)
            if windows:
                menu.append(Gtk.SeparatorMenuItem())
            if item.info and 'new-window' in (item.info.list_actions() or ()):
                row = Gtk.MenuItem(label='New window')
                row.connect('activate', lambda *_: self.catalog.new_window(item))
                menu.append(row)
            pinned = item.key in self.catalog.pins
            actions = [('Unpin from dock' if pinned else 'Pin to dock', lambda *_: self.catalog.pin(item))]
            if not pinned:
                def exclude(*_):
                    self.catalog.excluded.add(item.key)
                    self.catalog.save()
                actions.append(('Hide from dock', exclude))
            for label, action in actions:
                row = Gtk.MenuItem(label=label)
                row.connect('activate', action)
                menu.append(row)
            if 'highcontrast' not in Gtk.Settings.get_default().get_property('gtk-theme-name').lower():
                for widget in [menu, *menu.get_children()]:
                    widget.get_style_context().add_provider(self.menu_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
                    if isinstance(widget, Gtk.MenuItem) and widget.get_child():
                        widget.get_child().get_style_context().add_provider(
                            self.menu_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.menu = menu
            menu.connect('deactivate', self._menu_closed)
            menu.show_all()
            menu.popup_at_pointer(Gtk.get_current_event())
        elif button == 1:
            if item:
                self.catalog.launch(item, from_dock=True)
            else:
                self.app.toggle_launcher()

    def paint(self, cr, w, h, now):
        if self.amount != self.goal:
            duration = .29 if self.goal else .22
            fraction = ease((now-self.started)/duration) if self.motion else 1
            self.amount = self.origin + (self.goal-self.origin)*fraction if fraction<1 else self.goal
        # Keep a contiguous bridge from the edge to the buttons, independent of
        # the slide position, so an early pointer move cannot reverse a reveal.
        top = 48 if self.goal else 128
        self.region([(self.centers[0]-33, top, self.centers[-1]-self.centers[0]+66,
                      (132 if self.edge else 120)-top)])
        if self.amount == self.goal == 0:
            return False
        cr.translate(0, 88*(1-self.amount))
        if len(self.items)>1:
            rounded(cr,self.centers[-1]-42,69,1,30,0,'#515151')
        dt = now-self.hover_at
        for i,(x,item,lift) in enumerate(zip(self.centers, self.items, self._heights(now))):
            active = i == self.focus
            fill = ('#1c1c1c' if active else '#070707') if item else ('#444444' if active else '#242424')
            cr.save()
            cr.translate(x,84-lift)
            if self.motion and self.clicked == i:
                scale = .92+.08*ease((now-self.clicked_at)/.195)
                cr.scale(scale, scale)
            rounded(cr,-28,-28,56,56,28,fill,'#686868' if active else '#2d2d2d')
            artwork(cr,item,0,0)
            cr.restore()
        if self.tip and self.focus >= 0 and dt>.20:
            opacity = ease((dt-.20)/.175) if self.motion else 1
            cr.save()
            cr.rectangle(0,0,0,0)
            cr.clip()
            tw = min(270, max(62,text(cr,self.tip,0,0,13)+24))
            cr.restore()
            x = max(tw/2+6, min(w-tw/2-6,self.tip_x))
            cr.save()
            if opacity<1:
                cr.push_group()
            cr.translate(x,26+5*(1-opacity))
            rounded(cr,-tw/2,-15,tw,30,14,'#0b0b0b','#444444')
            text(cr,self.tip,0,0,13,align='center',max_width=tw-16)
            if opacity<1:
                cr.pop_group_to_source()
                cr.paint_with_alpha(opacity)
            cr.restore()
        return self.amount != self.goal or dt < .38 or now-self.clicked_at < .20


class Launcher(Surface):
    """Draw the same staggered launch animation while keeping hit areas still."""
    tabs = ('APPS','PINNED','FOLDERS','TOOLS')

    def __init__(self, app):
        super().__init__(app,'launcher',app.width,app.height,anchor='center',
                         layer='overlay',keyboard=True)
        self.app = app
        self.catalog = collection(app)
        self.catalog.listeners.append(self.refresh)
        self.motion = getattr(app, 'motion', True)
        self.cols = min(6,max(2,(app.width-72)//116))
        self.rows = min(3,max(1,(app.height-250)//108))
        self.slots = self.cols*self.rows
        self.width_px, self.height_px = self.cols*116+46, self.rows*108+222
        self.left = (app.width-self.width_px)//2
        self.top = round((app.height-self.height_px)*.45)
        self.opened = False
        self.hits = []
        self.hover = None
        self.progress = self.start = self.slide_at = 0
        self.duration = 1
        self.query = ''
        self.tab = self.selected = 0
        self.items = []
        self.error = ''
        self.window_signals = []
        self.native = NativeWindows.detect() if app.layer else None
        self.focus_after_close = None
        screen = self.catalog.windows.screen
        if screen or self.native:
            self.tabs = ('APPS','PINNED','WINDOWS','TOOLS')
        if screen:
            for signal in ('window-opened','window-closed'):
                self.window_signals.append(screen.connect(signal, self._window_changed))

    def shutdown(self):
        self.focus_after_close = None
        if self.native:
            self.native.clear()
        self.catalog.listeners.remove(self.refresh)
        for handle in self.window_signals:
            self.catalog.windows.screen.disconnect(handle)
        self.window_signals.clear()

    def _window_changed(self, *_):
        if self.opened and self.tab==2:
            self.refresh()

    @property
    def folder_tab(self):
        return 4 if self.tabs[2] == 'WINDOWS' else 2

    def _play(self, opening):
        self.opened = opening
        self.start = time.monotonic()
        self.initial = self.progress
        self.duration = max(.001, (.395 if opening else .295)*math.sqrt(abs(opening-self.progress)))
        self.redraw()

    def open(self):
        if self.opened:
            return
        self.focus_after_close = None
        self.query = ''
        self.tab = self.selected = 0
        self.hover = None
        self.show()
        self._play(True)
        self.refresh()

    def close(self):
        if self.opened:
            if self.native:
                self.native.clear()
            self._play(False)

    def refresh(self):
        if not self.opened:
            return
        q = normalize(' '.join(self.query.split()))
        if self.tab == 1:
            apps = self.catalog.apps
            items = [apps[k] for k in self.catalog.pins if k in apps]
        elif self.tab == self.folder_tab:
            items = list(directories())
        elif self.tab == 2:
            items = list(self.catalog.windows.items(self.catalog.apps, self.native))
        elif self.tab == 3:
            items = [a for a in self.catalog.apps.values() if a.tool]
        else:
            items = list(self.catalog.apps.values())
        if q:
            scores = [(rank(i,q),i) for i in items]
            items = [i for n,i in sorted(scores,key=lambda pair:pair[0]) if n<3]
            if self.tab == 0:
                prefix, sep, rest = q.partition(' ')
                folders = [f for f in directories() if
                           (prefix in ('file','files','folders','folder') and
                            (sep or prefix=='folders') and f.title.lower().startswith(rest))
                           or f.title.lower()==q]
                if items and items[0].title.lower()==q:
                    items.extend(folders)
                else:
                    items = folders + items
        self.items = items
        self.selected = max(0,min(len(items)-1,self.selected))
        self.error = ''
        self.redraw()

    def change(self, tab):
        self.direction = 1 if tab > self.tab else -1
        self.slide_at = time.monotonic()
        self.query = ''
        self.selected = 0
        self.tab = tab
        if self.native:
            if tab == 2:
                self.native.refresh(self.refresh)
            else:
                self.native.clear()
        self.refresh()

    def select(self, index):
        if not self.items:
            return
        index = max(0, min(index,len(self.items)-1))
        if self.selected//self.slots != index//self.slots:
            self.direction = 1 if index > self.selected else -1
            self.slide_at = time.monotonic()
        self.selected = index
        self.error = ''
        self.redraw()

    def page(self, delta):
        pages = math.ceil(len(self.items)/self.slots)
        if pages > 1:
            self.select((self.selected//self.slots+delta)%pages*self.slots)

    def scroll(self, x, y, dy):
        if dy:
            self.page(1 if dy>0 else -1)

    def action(self, kind, index=0):
        if kind == 'tab':
            self.change(index)
        elif kind == 'escape':
            self.close()
        elif kind == 'page':
            self.select(index*self.slots)
        elif kind == 'turn':
            self.page(index)
        elif self.items:
            if kind == 'tile':
                self.select(index)
            item = self.items[self.selected]
            if kind == 'pin' and item.info:
                self.catalog.pin(item)
            elif kind == 'copy' and item.path:
                clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                clip.set_text(item.path,-1)
                self.error = 'Path copied'
                self.redraw()
            elif kind in ('tile','open'):
                if self.native and isinstance(item.window, Window):
                    self.focus_after_close = item.window
                    self.close()
                elif self.catalog.launch(item):
                    self.close()
                else:
                    self.error = 'Could not open ' + item.title
                    self.redraw()

    def key(self, event):
        if not self.opened:
            return False
        key = Gdk.keyval_name(event.keyval)
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        moves = {'Right':1,'Left':-1,'Up':-self.cols,'Down':self.cols}
        if key == 'Escape':
            self.close()
        elif key in ('Return','KP_Enter'):
            self.action('open')
        elif key in moves:
            self.select(self.selected + moves[key])
        elif key in ('Home','End'):
            self.select(0 if key == 'Home' else len(self.items)-1)
        elif key in ('Page_Up','Page_Down'):
            self.page(1 if key=='Page_Down' else -1)
        elif key in ('Tab','ISO_Left_Tab'):
            self.change((self.tab + (-1 if key=='ISO_Left_Tab' else 1)) % len(self.tabs))
        elif ctrl and key == 'w' and self.tabs[2] == 'WINDOWS':
            self.change(0 if self.tab == 2 else 2)
        elif key == 'F5' and self.native and self.tab == 2:
            self.native.refresh(self.refresh)
            self.refresh()
        elif ctrl and key in ('l','k'):
            tab = self.folder_tab if key=='l' else 3
            self.change(0 if self.tab==tab else tab)
        elif ctrl and key in ('c','p'):
            self.action('copy' if key=='c' else 'pin')
        elif key == 'BackSpace' or (ctrl and key=='u'):
            self.query = '' if ctrl else self.query[:-1]
            self.selected = 0
            self.refresh()
        elif not event.state & (Gdk.ModifierType.CONTROL_MASK|Gdk.ModifierType.MOD1_MASK|
                               Gdk.ModifierType.SUPER_MASK):
            cp = Gdk.keyval_to_unicode(event.keyval)
            if cp and chr(cp).isprintable() and len(self.query)<128:
                self.query += chr(cp)
                self.selected = 0
                self.refresh()
        return True

    def _hit(self, x, y):
        x -= self.left
        y -= self.top
        for a,b,w,h,action in self.hits:
            if a<=x<a+w and b<=y<b+h:
                return action
        return None

    def pointer(self, x, y):
        action = self._hit(x,y)
        if action != self.hover:
            self.hover = action
            if action and action[0]=='tile':
                self.select(action[1])
            else:
                self.redraw()

    def leave(self):
        self.hover = None
        self.redraw()

    def click(self, x, y, button):
        if not self.opened:
            return
        if not (self.left<=x<=self.left+self.width_px and self.top<=y<=self.top+self.height_px):
            self.close()
            return
        action = self._hit(x,y)
        if action:
            if button==3 and action[0]=='tile':
                self.select(action[1])
                self.action('pin')
            elif button==1:
                self.action(*action)

    def _button(self, cr, label, x, y, width, action, run=False):
        self.hits.append((x,y-16,width,32,action))
        active = self.hover == action
        border = '#444444' if label=='Esc' else None
        if run or active or border:
            fill = ('#ffffff' if active else '#f3f1ed') if run else ('#343434' if active else '#171717')
            rounded(cr,x,y-15,width,30,8 if border else 15,fill,border)
        text(cr,label,x+width/2,y,13,'#141414' if run else '#efefeb',
             600 if run else 500,align='center',max_width=width-2)

    def _top(self, cr, w):
        _ring(cr,46,40,True)
        if self.cols>2:
            self._button(cr,'Esc',w-73,40,40,('escape',))
        if self.cols>4:
            in_folders = self.tab == self.folder_tab
            self._button(cr,'All apps   Ctrl+L' if in_folders else 'Folders   Ctrl+L',
                         w-193,40,110,('tab',0 if in_folders else self.folder_tab))
        room = w-(277 if self.cols>4 else 157 if self.cols>2 else 110)
        if self.query:
            length = text(cr,self.query,80,40,23,'#ffffff',max_width=room)
        else:
            length = 0
            hint = 'FIND FOLDER' if self.tab == self.folder_tab else (
                'SEARCH APPS','SEARCH PINNED','FIND WINDOW','SEARCH TOOLS')[self.tab]
            dots(cr,hint if self.cols>3 else 'SEARCH',84,40,2.45)
        rounded(cr,80+length,27,1,26,0,'#ffffff')
        rounded(cr,23,80,w-46,1,0,'#323232')
        x = 23
        for i, mode in enumerate(self.tabs):
            size = 1.78 if self.cols>=5 else 1.42 if self.cols>=3 else 1.08
            width = 17+len(mode)*size*6 if self.cols>=3 else 8+len(mode)*size*6
            action = ('tab',i)
            self.hits.append((x,90,width,39,action))
            color = '#f7f7f2' if self.tab==i or self.hover==action else '#a9a9a5'
            dots(cr,mode,x+width/2,110,size,color,align='center')
            if self.tab==i:
                rounded(cr,x,127,width,4,0,'#f24338')
            x += width+(7 if self.cols>=5 else 1)
        pages = math.ceil(len(self.items)/self.slots)
        if pages>1 and self.cols>=3:
            page = self.selected//self.slots
            visible = min(7, pages, max(1,int((w-x-94)//17)))
            start = max(0, min(pages-visible,page-visible//2))
            left = w-53-visible*17
            for sign, px in [(-1,left-15),(1,w-38)]:
                self.hits.append((px-15,95,30,30,('turn',sign)))
                cr.set_source_rgb(.76,.76,.75)
                cr.move_to(px-3*sign,104)
                cr.line_to(px+3*sign,110)
                cr.line_to(px-3*sign,116)
                cr.set_line_width(2)
                cr.stroke()
            for i in range(visible):
                j = i+start
                radius = 4 if j==page else 3
                cx = left+i*17+8
                self.hits.append((cx-8,95,17,30,('page',j)))
                rounded(cr,cx-radius,110-radius,radius*2,radius*2,radius,
                        '#ff473d' if j==page else '#9d9d99')

    def _grid(self, cr, w, progress, slide):
        start = self.selected//self.slots*self.slots
        for i,item in enumerate(self.items[start:start+self.slots]):
            row,col = divmod(i,self.cols)
            x,y = 81+col*116,184+row*108
            self.hits.append((x-58,y-42,116,108,('tile',start+i)))
            delay = .1 + .038*col + .095*row
            level = _ramp(progress,delay,delay+.51)*slide
            if level <= 0:
                continue
            cr.save()
            cr.translate(x+getattr(self,'direction',0)*22*(1-slide), y+16*(1-level))
            if level<1:
                cr.push_group()
            chosen = start+i == self.selected
            if chosen:
                _ring(cr,0,0)
            rounded(cr,-28,-28,56,56,28,'#050505')
            if not item.path or not icon(cr,PLACE_ICONS[item.key],0,0,28):
                artwork(cr,item,0,0)
            text(cr,SHORT.get(item.title,item.title.removeprefix('LibreOffice ')),0,49,13,
                 '#ffffff' if chosen else '#d6d6d2',align='center',max_width=106)
            if level<1:
                cr.pop_group_to_source()
                cr.paint_with_alpha(level)
            cr.restore()
        if not self.items:
            label = 'No pinned apps' if self.tab==1 and not self.query else 'No matches'
            if self.native and self.tab == 2:
                label = self.native.status or label
            text(cr,label,w/2,142+self.rows*54,15,'#d6d6d2',align='center')

    def _foot(self, cr, w, h):
        rounded(cr,23,h-67,w-46,1,0,'#303030')
        if not self.items:
            return
        item = self.items[self.selected]
        y = h-33
        if item.path:
            label = 'Copy path'
            action = 'copy'
        else:
            label = 'Unpin' if item.key in self.catalog.pins else 'Pin'
            action = 'pin'
        control = 98 if item.path else 65
        if not item.window:
            self._button(cr,label,w-112-control,y,control,(action,))
        self._button(cr,'Focus' if item.window else 'Open',w-103,y,70,('open',),True)
        detail = item.title
        if item.path:
            handler = self.catalog.apps.get(FILES)
            fallback = self.catalog.folder_handler
            if handler or fallback:
                detail += ' in ' + (handler.title if handler else fallback.get_name())
        text(cr,self.error or detail,33,y,14,'#d6d6d2',max_width=w-control-154)

    def paint(self, cr, w, h, now):
        if not self.opened and self.start==0:
            return False
        t = min(1, max(0,(now-self.start)/self.duration)) if self.motion else 1
        p = self.progress = self.initial+(self.opened-self.initial)*t
        if t==1 and not self.opened:
            self.hide()
            if self.focus_after_close:
                # Release the layer's exclusive keyboard focus before switching.
                self.win.get_display().flush()
                self.native.focus(self.focus_after_close)
                self.focus_after_close = None
            return False
        self.hits.clear()
        slide = ease((now-self.slide_at)/.19) if self.motion else 1
        opacity = _ramp(p,0,.59)
        cr.set_source_rgba(0,0,0,.35*opacity)
        cr.paint()
        cr.save()
        cr.translate(self.left,self.top+(1-_ramp(p,0,.82))*18)
        width,height = self.width_px,self.height_px
        cr.rectangle(-3,-3,width+6,height+6)
        cr.clip()
        if opacity<1:
            cr.push_group()
        rounded(cr,0,0,width,height,34,'#171717','#353535')
        self._top(cr,width)
        self._grid(cr,width,p,slide)
        self._foot(cr,width,height)
        if opacity<1:
            cr.pop_group_to_source()
            cr.paint_with_alpha(opacity)
        cr.restore()
        return t<1 or slide<1
