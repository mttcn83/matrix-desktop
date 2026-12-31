"""Shared GTK tour for Matrix."""

from pathlib import Path
import json
import shutil
import subprocess
import sys
from threading import Thread

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import distribution as distro
from preview import preview, ROOT
from controls import Preferences, SHORTCUTS

APP_ID = 'io.github.mttcn83.MatrixTour'
PROFILE_NAMES = {'full': 'Matrix Full', 'shell': 'Shell Only'}
TOUR = [
    ('Welcome to Matrix',
     'Try typing timer 15m in the launcher. Press Enter to start it in the island. Drag the dot clock to move it or click its round display to change faces.',
     'Ctrl + K  ·  Launcher tools       F3  ·  Overview       ←  →  ·  Browse this tour'),
    ('Inside the island',
     'Click the island to control playback, read notifications or start a focus timer. Open System to check processor load, memory and temperatures.',
     ''),
    ('Choose your shortcuts', '', ''),
    ('Lyrics and timing',
     'Ctrl + click a timed lyric to loop it, or use Loop and Set B in the player. Choose which apps the reader can listen to while Lyrics is open.', ''),
    ('Explore Matrix Files',
     'Compare drives in Disks, then choose Analyze to see what fills one up. In Disk Usage, switch to Largest files and use the arrow beside a result to reveal it in its folder.',
     'Ctrl + U  ·  Disk Usage       Ctrl + Shift + D  ·  Disks       Ctrl + F  ·  Search'),
    ('Meet PicoFetch',
     'Start a Fish session to see your system details alongside the swimming koi. Type to skip the animation. The Matrix profile in Ptyxis leaves your account’s login shell unchanged.',
     'picofetch --swim  ·  Replay the koi       picofetch --mini  ·  Compact report'),
    ('Notes, Clock and QuietGuard', '', ''),
    ('Choose your wallpaper',
     'Pick a Nightshift design or skip this step. Set up daily or weekly rotation in Matrix Settings.', ''),
    ('Two ways to tune your desktop',
     'In Quick Settings, use the sliders beside the camera for Matrix and the gear for GNOME.', ''),
]

def installed_profile():
    # The standalone tour is also installed on systems without installer code.
    marker = Path(GLib.get_user_state_dir())/'matrix-setup/profile'
    try:
        name = marker.read_text(encoding='ascii').strip()
        if name in PROFILE_NAMES:
            return name
    except (OSError, UnicodeError):
        pass
    # Earlier Full installs shipped the terminal art without a profile marker.
    if Path(__file__).with_name('koi.py').is_file() or (ROOT/'terminal/koi.py').is_file():
        return 'full'
    return 'shell'


CSS = b"""
@media (prefers-contrast: no-preference) {
  window.matrix { --window-bg-color: #0b0b0b; --window-fg-color: #f5f4ef;
    --headerbar-bg-color: #0b0b0b; --card-bg-color: #171717;
    --accent-bg-color: #d82d20; --accent-fg-color: white; --accent-color: #ff746a; }
  .description { color: #c1c0bd; }
  .keys { color: #e1e0dc; }
  .matrix-hotkey .subtitle { color: #d3d1ce; opacity: 1; }
  .illustration { background: #070707; box-shadow: 0 0 0 1px #303030; }
  .steps { color: #ff6559; }
}
.matrix { font-family: Geist, Cantarell, sans-serif; }
.illustration { border-radius: 18px; }
.description { font-size: 1.05em; line-height: 1.45; }
.steps { font-weight: 600; font-feature-settings: 'tnum'; }
.keys { font-size: .93em; font-weight: 550; }
.matrix .title-1 { font-size: 1.83em; font-weight: 650; }
.footer { border-top: 1px solid rgb(127 127 127 / 20%); padding: 14px 24px; }
.footer button { min-width: 92px; min-height: 34px; }
.matrix-hotkey .subtitle { font-size: .9em; font-weight: 550; }
.night-choice { border: 2px solid transparent; border-radius: 11px; padding: 2px; }
.night-choice:checked { border-color: var(--accent-color); }
.night-choice overlay { border-radius: 7px; }
.night-caption { padding: 6px 9px; background: linear-gradient(to top, alpha(black,.96), alpha(black,.42)); color: white; font-size: .93em; }
.choose-row { min-height: 46px; padding-top: 3px; padding-bottom: 3px; }
"""


def label(content, style):
    return Gtk.Label(label=content, css_classes=[style], wrap=style!='steps', xalign=0, max_width_chars=70)


def action(title, callback, style='flat'):
    widget = Gtk.Button(label=title, css_classes=[style], valign=Gtk.Align.CENTER)
    widget.connect('clicked', lambda *_: callback())
    return widget


def page():
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                   margin_top=6, margin_bottom=20, margin_start=32, margin_end=32)


def scroll(content):
    return Gtk.ScrolledWindow(child=content, hscrollbar_policy=Gtk.PolicyType.NEVER)


def request_logout():
    # Keep GNOME's own unsaved-work confirmation and application inhibitors.
    subprocess.run(['/usr/bin/gnome-session-quit', '--logout'], check=True, timeout=15)


def apply_style():
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                              Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class TourWindow(Adw.ApplicationWindow):
    def __init__(self, application, *, welcome=False, guided=False, profile=None):
        super().__init__(application=application, title='Matrix Setup' if guided else 'Matrix Tour',
                         default_width=748, default_height=690)
        self.set_size_request(430, 360)
        self.add_css_class('matrix')
        self.guided = guided
        self.welcome = welcome
        self.profile = profile or installed_profile()
        self.data = Path(GLib.get_user_data_dir())
        self.settings_app = self.data/'gnome-shell/extensions/tubes@local/settings.js'
        self.index = 0
        self.view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.view.add_top_bar(header)
        self.set_content(self.view)
        self.pages = Gtk.Stack(transition_duration=240,
                               transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.view.set_content(self.pages)
        self.foot = Gtk.Box(spacing=10, css_classes=['footer'])
        self.view.add_bottom_bar(self.foot)

        # Keep navigation inside the tour. An arrow must never trigger logout or install.
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self.page_key)
        self.add_controller(keys)
        self.prefs = Preferences(self.data, guided, self.problem, preview='--tour' in sys.argv[1:])
        self.connect('destroy', lambda *_: self.prefs.disconnect())
        self.tour_pages = []
        self.add_tour()
        self.tour(0)
        self.load_wallpaper()

    @property
    def steps(self):
        # Use stable page IDs so switching profiles keeps every staged preference.
        return (0, 1, 2, 3, 7, len(TOUR)-1) if self.profile == 'shell' else tuple(range(len(TOUR)))

    def page_key(self, controller, key, code, state):
        if state & Gtk.accelerator_get_default_mod_mask() or self.pages.get_visible_child_name() != str(self.index):
            return False
        focus = self.get_focus()
        if focus and (focus.get_ancestor(Adw.ToggleGroup) or isinstance(focus, Gtk.CheckButton)):
            return False
        step = {Gdk.KEY_Left: -1, Gdk.KEY_Right: 1}.get(key, 0)
        target = self.steps.index(self.index) + step
        if step and 0 <= target < len(self.steps):
            self.tour(self.steps[target])
            return True
        return False

    def wallpaper_grid(self):
        root = ROOT/'desktop/tubes@local' if self.guided or self.prefs.preview_only else self.settings_app.parent
        folder = root/'nightshift'
        if not folder.exists():
            folder = self.settings_app.parent/'nightshift'
        self.wallpaper_buttons = {}
        self.wallpaper_choice = None
        try:
            designs = json.loads((folder/'catalog.json').read_text())
        except (OSError, ValueError):
            return label('Install the latest Matrix desktop to get Nightshift.', 'description')
        grid = Gtk.Grid(column_homogeneous=True, column_spacing=10, row_spacing=8)
        self.background = Gio.Settings.new('org.gnome.desktop.background')
        uri = self.background.get_string('picture-uri')

        def pick(button, design):
            surface = self.get_surface()
            screen = self.get_display().get_monitor_at_surface(surface).get_geometry()
            height = 2400 if screen.width / screen.height < 1.69 else 2160
            name = f"{design['id']}-{height}.png"
            path = folder/name
            if not path.is_file():
                button.set_active(False)
                self.problem('Picture unavailable', 'Reinstall Matrix to restore this picture.')
                return
            if self.guided:
                self.wallpaper_choice = name
                self.component_rows['wallpaper'].set_title('Nightshift · ' + design['name'])
                self.component_rows['wallpaper'].set_subtitle('Use this picture on the Matrix desktop.')
                self.toggles['wallpaper'].set_active(True)
            elif not self.prefs.preview_only:
                bg = self.background
                bg.delay()
                if not all(bg.set_string(key, value) for key, value in (
                        ('picture-uri', path.as_uri()), ('picture-uri-dark', path.as_uri()),
                        ('picture-options', 'zoom'))):
                    bg.revert()
                    button.set_active(False)
                    self.problem('Couldn’t set the wallpaper', 'Check your GNOME background settings.')
                    return
                bg.apply()
                self.prefs.shell.reset('wallpaper-cycle')
            for key, widget in self.wallpaper_buttons.items():
                widget.set_active(key == design['id'])
            self.load_wallpaper(path)

        for index, design in enumerate(designs):
            key, name = design['id'], design['name']
            tile = Gtk.Overlay(child=Gtk.Box(height_request=76))
            picture = Gtk.Picture.new_for_filename(str(folder/f'{key}.jpg'))
            picture.set_content_fit(Gtk.ContentFit.COVER)
            picture.set_can_shrink(True)
            tile.set_overflow(Gtk.Overflow.HIDDEN)
            tile.add_overlay(picture)
            caption = Gtk.Box(spacing=6, valign=Gtk.Align.END, css_classes=['night-caption'])
            caption.append(Gtk.Label(label=key, css_classes=['dim-label']))
            caption.append(Gtk.Label(label=name, hexpand=True, xalign=0, ellipsize=3))
            mark = Gtk.Image(icon_name='object-select-symbolic')
            caption.append(mark)
            tile.add_overlay(caption)
            button = Gtk.ToggleButton(child=tile, css_classes=['night-choice'], tooltip_text=name)
            button.bind_property('active', mark, 'visible', GObject.BindingFlags.SYNC_CREATE)
            button.set_active(not self.guided and uri.startswith(folder.as_uri()+'/'+key+'-'))
            button.connect('clicked', pick, design)
            self.wallpaper_buttons[key] = button
            grid.attach(button, index % 3, index // 3, 1, 1)
        return grid

    def load_wallpaper(self, path=None):
        token = self.wallpaper_token = object()
        def render():
            try:
                wallpaper = path or ROOT/'desktop/wallpaper/tubes-d.jxl'
                if not wallpaper.is_file():
                    wallpaper = self.data/'backgrounds/Matrix/tubes-d.jxl'
                texture = Gdk.Texture.new_from_filename(str(wallpaper))
            except GLib.Error:
                return
            GLib.idle_add(self.set_wallpaper, texture, token)
        Thread(target=render, daemon=True).start()

    def set_wallpaper(self, texture, token):
        if token is not self.wallpaper_token:
            return
        for widget in self.tour_pages:
            widget.set_paintable(texture)

    def add_tour(self):
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 660px'))
        for index, (title, info, keys) in enumerate(TOUR):
            if not self.guided and index not in self.steps:
                continue
            content = page()
            art_index = (0, 1, None, None, 2, 3, 5, None, 4)[index]
            if art_index is not None:
                art = preview(None, art_index, compact=index == 6 or (self.guided and index == 0))
                self.tour_pages.append(art.wallpaper)
                content.append(art)
                if self.guided and index == 0:
                    # Keep both setup options above the fold on small displays.
                    short = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-height: 654px'))
                    short.add_setter(art, 'visible', False)
                    self.add_breakpoint(short)
                    narrow.add_setter(art, 'visible', False)
            if index == 0 and self.prefs.codename:
                title += ' · ' + self.prefs.codename
            heading = label(title, 'title-1')
            heading.set_margin_top(6)
            content.append(heading)
            if index == 0 and distro.NOTICE:
                content.append(label(distro.NOTICE, 'steps'))
            if index == 0 and self.guided:
                content.append(self.profile_picker())
            if index == 7:
                if self.prefs.preview_only:
                    info = 'Preview Nightshift here. Your desktop will stay as it is.'
                elif not self.guided:
                    info = 'Pick a fixed picture now, or turn on rotation in Matrix Settings.'
            if info:
                content.append(label(info, 'description'))
            if keys:
                content.append(label(keys, 'keys'))
            if index == 1:
                content.append(self.prefs.appearance())
                mode = 'Changes apply when you install the selected components.' if self.guided else 'Changes save automatically.'
                if self.prefs.preview_only:
                    mode = 'Preview only. Run Matrix Setup to install these options.'
                content.append(label(mode, 'keys'))
            elif index == 2:
                super_key = self.prefs.super_key()
                content.append(super_key)
                narrow.add_setter(super_key, 'orientation', Gtk.Orientation.VERTICAL)
                groups = self.prefs.shortcuts()
                content.append(groups)
                narrow.add_setter(groups, 'orientation', Gtk.Orientation.VERTICAL)

                content.append(label('Force quit closes the focused app immediately. Unsaved work can be lost.', 'keys'))
                if not self.prefs.settings[SHORTCUTS]:
                    content.append(label('Install Matrix Shortcuts to use the close, force quit and screenshot keys.', 'description'))
            elif index == 3:
                options, sources = self.prefs.lyrics()
                narrow.add_setter(sources, 'orientation', Gtk.Orientation.VERTICAL)
                content.append(options)
            elif index == 6:
                content.append(self.app_rows())
                guard = Adw.PreferencesGroup()
                standalone = (Path(GLib.get_user_config_dir())/'systemd/user/quietguard.service').is_file()
                if standalone:
                    guard.add(Adw.ActionRow(title='Managed by the existing QuietGuard installation',
                                            subtitle='Matrix leaves your current protection in place.'))
                else:
                    self.prefs.switch(guard, 'quietguard-enabled', 'QuietGuard alerts',
                                      'Get a local warning when a hidden sample opens or many files move or disappear. No files are blocked.')
                content.append(guard)
            elif index == 7:
                content.append(self.wallpaper_grid())
            elif index == len(TOUR)-1:
                content.append(self.settings_rows(self.settings_app.is_file()))
                if self.welcome:
                    content.append(label('Save your work and sign back in to load the desktop. '
                                         'You can replay Matrix Tour from the launcher.', 'keys'))
            elif index == 0 and self.welcome:
                content.append(label('Installed for your account. Sign out after the tour to load the new desktop.', 'dim-label'))
            elif not self.guided:
                if index == 4 and (self.data/'matrix-files/app.py').is_file():
                    self.add_link(content, 'Open Matrix Files',
                                  lambda: self.launch('Matrix Files', ['/usr/bin/python3', '-IB', str(self.data/'matrix-files/app.py')]))
                elif index == 5 and (Path.home()/'.local/bin/picofetch').is_file() and shutil.which('ptyxis') and shutil.which('fish'):
                    self.add_link(content, 'Open Fish in Ptyxis',
                                  lambda: self.launch('Ptyxis', ['ptyxis', '--new-window', '--', 'fish']))
            self.pages.add_named(scroll(content), str(index))

        self.add_breakpoint(narrow)

    def add_link(self, content, title, callback):
        link = action(title, callback, 'pill')
        link.set_halign(Gtk.Align.START)
        content.append(link)

    def app_rows(self):
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['boxed-list'])
        for name, detail in (
            ('Notes', 'Pin a note, search its contents or restore it from the archive.'),
            ('Clock', 'Slide through the day across time zones or copy stopwatch laps.'),
        ):
            script = self.data/'matrix-apps'/(name.lower() + '.py')
            available = not self.guided and script.is_file()
            if self.guided:
                detail += ' Included in Full by default.'
            elif not available:
                detail = 'Choose Matrix ' + name + ' in guided setup to install it.'
            row = Adw.ActionRow(title='Matrix ' + name, subtitle=detail, activatable=available)
            filename = 'io.github.mttcn83.Matrix' + name + '.svg'
            icon = ROOT/'apps'/filename if self.guided else self.data/'icons/hicolor/scalable/apps'/filename
            image = Gtk.Image.new_from_file(str(icon)) if icon.is_file() else Gtk.Image(icon_name='application-x-executable-symbolic')
            image.set_pixel_size(48)
            row.add_prefix(image)
            if available:
                row.add_suffix(Gtk.Image(icon_name='go-next-symbolic'))
                row.connect('activated', lambda _, title=name, path=script:
                            self.launch('Matrix ' + title, ['/usr/bin/python3', '-IB', str(path)]))
            rows.append(row)
        return rows

    def settings_rows(self, installed):
        sliders = self.settings_app.with_name('sliders.svg')
        if not sliders.is_file():
            sliders = ROOT/'desktop/tubes@local/sliders.svg'
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['boxed-list'])
        for name, detail, icon, callback in (
            ('Matrix Settings', 'Wallpapers, rotation, dock, lyrics and updates',
             Gtk.Image.new_from_file(str(sliders)), self.open_settings if installed else None),
            ('GNOME Settings', 'Displays, sound, network and power',
             Gtk.Image(icon_name='emblem-system-symbolic'), self.open_gnome_settings if shutil.which('gnome-control-center') else None),
        ):
            if not callback:
                detail += ' · Available after setup' if name == 'Matrix Settings' else ' · GNOME Control Center unavailable'
            row = Adw.ActionRow(title=name, subtitle=detail, activatable=bool(callback))
            if name == 'Matrix Settings':
                row.add_suffix(Gtk.Label(label='Recommended', css_classes=['steps']))
            icon.set_pixel_size(22)
            row.add_prefix(icon)
            if callback:
                row.add_suffix(Gtk.Image(icon_name='go-next-symbolic'))
                row.connect('activated', lambda _, fn=callback: fn())
            rows.append(row)
        return rows

    def footer(self, *items):
        while (child := self.foot.get_first_child()) is not None:
            self.foot.remove(child)
        for item in items:
            self.foot.append(item or Gtk.Box(hexpand=True))

    def tour(self, index):
        self.index = index
        self.pages.set_visible_child_name(str(index))
        steps = self.steps
        position = steps.index(index)
        items = [label(f'{position+1}  /  {len(steps)}', 'steps')]
        if position:
            items.append(action('Back', lambda: self.tour(steps[position-1])))
        items.append(None)
        if position + 1 < len(steps):
            if self.guided:
                items.append(action('Choose components', self.choices))
            elif position < len(steps)-2:
                items.append(action('Skip to settings', lambda: self.tour(steps[-1])))
            items.append(action('Take the tour' if not index else 'Next',
                                lambda: self.tour(steps[position+1]), 'suggested-action'))
        elif self.guided:
            items.append(action('Choose components', self.choices, 'suggested-action'))
        elif self.welcome:
            items.extend((action('Later', self.close), action('Log out…', self.logout, 'suggested-action')))
        else:
            items.append(action('Finish', self.close, 'suggested-action'))
        self.footer(*items)

    def launch(self, title, argv):
        try:
            Gio.Subprocess.new(argv, Gio.SubprocessFlags.NONE)
        except GLib.Error as error:
            self.problem(f'Could not open {title}', error.message)

    def open_settings(self):
        self.launch('Matrix Settings', ['/usr/bin/gjs', '-m', str(self.settings_app)])

    def open_gnome_settings(self):
        self.launch('GNOME Settings', ['gnome-control-center'])

    def problem(self, heading, detail):
        alert = Adw.AlertDialog(heading=heading, body=detail, body_use_markup=False)
        alert.add_response('close','Close')
        alert.present(self)

    def logout(self):
        try:
            request_logout()
        except (OSError,subprocess.SubprocessError):
            self.problem('Log out from GNOME','Your setup is saved. Use the system menu to log out when ready.')
        else:
            self.close()


def main(welcome=False, profile=None):
    app = Adw.Application(application_id=APP_ID)

    def activate(application):
        window = application.get_active_window()
        if window is None:
            apply_style()
            window = TourWindow(application, welcome=welcome, profile=profile)
        window.present()

    quit_action = Gio.SimpleAction.new('quit', None)
    quit_action.connect('activate', lambda *_: app.quit())
    app.add_action(quit_action)
    app.set_accels_for_action('app.quit', ['<Control>q'])
    app.connect('activate', activate)
    app.connect('shutdown', lambda *_: Gio.Settings.sync())
    return app.run([sys.argv[0]])


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:] == ['--welcome']))
