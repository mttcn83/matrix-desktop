"""A per-user GTK setup and replayable feature tour for Matrix."""

from pathlib import Path
import shutil
import subprocess
import sys
from threading import Thread

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

import install
from preview import preview, ROOT, dot, RED

TOUR = [
    ('Meet Matrix', 'Bring the dot clock, launcher, dark apps and Series of Tubes wallpaper to GNOME. Drag the clock to place it. Click its round display to switch faces.',
     'Super  ·  Launcher      Super + W  ·  Workspaces      F3  ·  Overview in launcher'),
    ('At the top of your screen', 'Open the island for music, local lyrics, notifications and focus timers. Choose System to see CPU, GPU, memory and temperatures. In Quick Settings, use the nine dots beside the camera to change icons, island behavior and lyrics.',
     'Super + Shift + U  ·  System      Super + Shift + S  ·  Capture this display'),
    ('Make room with Files', 'Open Disks to compare free space, then choose Analyze. Drill into a folder or switch to Largest files to find individual items. Use the arrow beside a result to reveal it.',
     'Ctrl + U  ·  Disk usage      Ctrl + Shift + D  ·  Disks      Ctrl + F  ·  Search'),
    ('A koi in your terminal', 'Open a Fish session for the animated greeting and a local system summary. Start typing to finish the animation early. The optional Ptyxis profile leaves your login shell alone.',
     'picofetch --swim  ·  Replay the koi      picofetch --mini  ·  Compact details'),
]
OPTIONS = [
    ('shell','Matrix desktop','GNOME 51 panel, island, launcher, fonts and dark mode',True),
    ('timing','Pico Scribe Song','Generate fresh English lyric timings from local audio. Downloads Python dependencies. Choose live sources in Matrix Settings.',True),
    ('wallpaper','Series of Tubes','Dark wallpaper by Jakub Steiner for both appearance modes',True),
    ('gtk','GTK app theme','Matching colors for Settings and other GTK apps',True),
    ('shortcuts','Desktop shortcuts','Super + Shift + S captures the display under the pointer. Super + Q closes a window. Super + Ctrl + Q forces it to quit.',True),
    ('files','Matrix Files','File manager with a Rust engine, disk usage and drive views',True),
    ('defaults','Open folders in Matrix Files','Change the folder handler and adjust the GNOME dock and Home shortcut',False),
    ('terminal','PicoFetch and Fish','Animated greeting, shell prompt and dot font',True),
    ('profile','Use Matrix in Ptyxis','Select the Fish profile and adjust the font, colors, cursor, bell and window size',False),
]
PAIRS = {'timing':'shell', 'profile':'terminal', 'defaults':'files'}
CSS = b"""
@media (prefers-contrast: no-preference) {
  window.matrix { --window-bg-color: #0b0b0b; --window-fg-color: #f5f4ef;
    --headerbar-bg-color: #0b0b0b; --card-bg-color: #171717;
    --accent-bg-color: #d82d20; --accent-fg-color: white; --accent-color: #ff746a; }
  .description { color: #c1c0bd; }
  .keys { color: #e1e0dc; }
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


def completion_mark():
    canvas = Gtk.DrawingArea(content_height=108, content_width=108, halign=Gtk.Align.CENTER)
    def draw(_, c, w, h):
        for x in range(-7,8):
            for y in range(-7,8):
                if x*x + y*y > 53:
                    continue
                lit = (-5 <= x <= -2 and abs(y-x-5)<=1) or (-2 <= x <= 5 and abs(y+x-1)<=1)
                dot(c,w/2+x*7,h/2+y*7,2.7 if lit else 1.7,RED if lit else '484848')
    canvas.set_draw_func(draw)
    return canvas


class Setup(Adw.ApplicationWindow):
    def __init__(self, application, tour_only=False):
        super().__init__(application=application, title='Matrix Setup',
                         default_width=748, default_height=700)
        self.add_css_class('matrix')
        self.busy = False
        self.tour_only = tour_only
        self.index = 0
        self.toggles = {}
        self.connect('close-request', lambda *_: self.busy)
        self.view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.view.add_top_bar(header)
        self.set_content(self.view)
        self.pages = Gtk.Stack(transition_duration=240,
                               transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.view.set_content(self.pages)
        self.foot = Gtk.Box(spacing=10, css_classes=['footer'])
        self.view.add_bottom_bar(self.foot)

        self.settings_app = Path(GLib.get_user_data_dir())/'gnome-shell/extensions/tubes@local/settings.js'
        self.tour_pages = []
        self.add_tour()
        if not tour_only:
            self.add_choices()
            self.progress = Adw.StatusPage(title='Installing Matrix')
            self.pages.add_named(self.progress,'progress')
            self.done = page()
            self.done.set_valign(Gtk.Align.CENTER)
            self.done.append(completion_mark())
            self.done_title = Gtk.Label(label='Matrix is installed', css_classes=['title-1'])
            self.done.append(self.done_title)
            self.summary = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=['description'])
            self.done.append(self.summary)
            self.settings_step = Adw.ActionRow(title='Make Matrix yours',
                subtitle='Choose app icons, set island behavior and allow music players for lyrics.')
            self.settings_step.add_css_class('card')
            self.settings_step.set_margin_top(14)
            self.settings_button = action('Open Matrix Settings',self.open_settings)
            self.settings_button.set_valign(Gtk.Align.CENTER)
            self.settings_step.add_suffix(self.settings_button)
            self.settings_step.set_activatable_widget(self.settings_button)
            self.done.append(self.settings_step)
            self.recovery = action('Open recovery folder',self.show_backup)
            self.recovery.set_halign(Gtk.Align.CENTER)
            self.done.append(self.recovery)
            self.pages.add_named(self.done,'done')
        self.tour(0)
        self.load_wallpaper()

    def load_wallpaper(self):
        def render():
            try:
                texture = Gdk.Texture.new_from_filename(str(ROOT/'desktop/wallpaper/tubes-d.jxl'))
            except GLib.Error:
                return
            GLib.idle_add(self.set_wallpaper, texture)
        Thread(target=render, daemon=True).start()

    def set_wallpaper(self, texture):
        for widget in self.tour_pages:
            widget.set_paintable(texture)

    def add_tour(self):
        for index, (title, info, keys) in enumerate(TOUR):
            content = page()
            art = preview(None,index)
            self.tour_pages.append(art.wallpaper)
            content.append(art)
            heading = label(title,'title-1')
            heading.set_margin_top(10)
            content.append(heading)
            content.append(label(info,'description'))
            content.append(label(keys,'keys'))
            self.pages.add_named(scroll(content),str(index))

    def footer(self, *items):
        while (child:=self.foot.get_first_child()) is not None:
            self.foot.remove(child)
        for item in items:
            self.foot.append(item or Gtk.Box(hexpand=True))

    def tour(self, index):
        self.index = index
        self.pages.set_visible_child_name(str(index))
        items = [label(f'{index+1}  /  {len(TOUR)}','steps')]
        if index:
            items.append(action('Back',lambda: self.tour(index-1)))
        items.append(None)
        if index+1 < len(TOUR):
            if not self.tour_only:
                items.append(action('Choose components',self.choices))
            items.append(action('Take the tour' if not index else 'Next',
                                lambda: self.tour(index+1),'suggested-action'))
        elif self.tour_only:
            if self.settings_app.is_file():
                items.append(action('Matrix Settings',self.open_settings))
            items.append(action('Finish',self.close,'suggested-action'))
        else:
            items.append(action('Choose components',self.choices,'suggested-action'))
        self.footer(*items)

    def add_choices(self):
        content = page()
        heading = Gtk.Box(spacing=10)
        title = label('Choose what to install','title-1')
        title.set_hexpand(True)
        heading.append(title)
        heading.append(action('Select all',self.select_all))
        content.append(heading)
        content.append(label('Changes apply to this account. Online lookups and live audio require separate permission.','description'))
        group = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['boxed-list'])
        for key, name, summary, default in OPTIONS:
            row = Adw.ActionRow(title=name, subtitle=summary, use_markup=False)
            row.add_css_class('choose-row')
            toggle = Gtk.Switch(active=default, valign=Gtk.Align.CENTER)
            self.toggles[key] = toggle
            row.add_suffix(toggle)
            row.set_activatable_widget(toggle)
            group.append(row)
            toggle.connect('notify::active', self.changed)
        content.append(group)
        self.pages.add_named(scroll(content),'choices')
        self.apply = action('Install Matrix', self.start, 'suggested-action')
        self.changed()

    def select_all(self):
        for toggle in self.toggles.values():
            toggle.set_active(True)

    def changed(self,*_):
        for key, parent in PAIRS.items():
            enabled = self.toggles[parent].get_active()
            toggle = self.toggles[key]
            if not enabled:
                toggle.set_active(False)
            toggle.set_sensitive(enabled)
        self.apply.set_sensitive(any(x.get_active() for x in self.toggles.values()))

    def choices(self):
        self.pages.set_visible_child_name('choices')
        self.footer(action('Back',lambda: self.tour(self.index)),None,self.apply)

    def start(self):
        if self.busy:
            return
        selected = {key for key, switch in self.toggles.items() if switch.get_active()}
        if not selected:
            return
        packages = {'timing': ('uv', 'python3.12', 'pipewire-utils', 'wireplumber'), 'terminal': ('fish',), 'profile': ('ptyxis',),
                    'files': ('desktop-file-utils',)}
        missing = [p for k, packages_ in packages.items() if k in selected for p in packages_
                   if not shutil.which({'desktop-file-utils':'desktop-file-validate',
                                        'pipewire-utils':'pw-record'}.get(p,p))]
        if missing and Path('/usr/bin/dnf').is_file() and Path('/usr/bin/pkexec').is_file():
            msg = ('Fedora needs ' + ', '.join(missing) + '. Install these system packages and their '
                   'dependencies with administrator approval, then continue setup for this account? '
                   'You can also go back and switch off these components.')
            confirm = Adw.AlertDialog(heading='Install missing software?', body=msg)
            confirm.add_response('back','Go back')
            confirm.add_response('yes','Install and continue')
            confirm.set_close_response('back')
            confirm.connect('response',lambda _, r: self.run_install(selected,missing) if r=='yes' else None)
            confirm.present(self)
        else:
            self.run_install(selected,[])

    def run_install(self, selected, packages):
        self.busy = True
        self.progress.set_description('Checking your installation…')
        self.pages.set_visible_child_name('progress')
        self.footer(Gtk.Spinner(spinning=True,hexpand=True,halign=Gtk.Align.CENTER))
        def work():
            notes = []
            def report(message):
                if message.startswith(('Kept ', 'User extensions')):
                    notes.append(message)
                GLib.idle_add(self.progress.set_description, GLib.markup_escape_text(message))
            try:
                if packages:
                    report('Waiting for Fedora to install the required packages…')
                    subprocess.run(['/usr/bin/pkexec','/usr/bin/dnf','-y','install',*packages],check=True)
                backup = install.install(selected, report)
            except (Exception, SystemExit) as exc:
                GLib.idle_add(self.failed, str(exc))
            else:
                GLib.idle_add(self.finished, selected, backup, notes)
        Thread(target=work, name='matrix-install').start()

    def failed(self, detail):
        self.busy = False
        self.choices()
        self.problem('Setup could not finish', detail)

    def problem(self, heading, detail):
        alert = Adw.AlertDialog(heading=heading, body=detail, body_use_markup=False)
        alert.add_response('close','Close')
        alert.present(self)

    def finished(self, selected, backup, notes):
        self.busy = False
        instructions = ['Log out and sign back in to load the desktop changes. Save your work first.']
        if not selected.intersection({'shell','shortcuts'}):
            instructions = ['Reopen the affected apps to see your changes. Logging out is optional.']
        self.settings_step.set_visible('shell' in selected and self.settings_app.is_file())
        self.backup = backup
        self.recovery.set_visible(bool(backup))
        self.summary.set_text('\n\n'.join(instructions + notes))
        self.pages.set_visible_child_name('done')
        self.footer(None, action('Later', self.close), action('Log out…', self.logout,'suggested-action'))

    def open_settings(self):
        try:
            Gio.Subprocess.new(['/usr/bin/gjs', '-m', str(self.settings_app)],Gio.SubprocessFlags.NONE)
        except GLib.Error as error:
            self.problem('Could not open Matrix Settings',error.message)

    def show_backup(self):
        try:
            Gio.AppInfo.launch_default_for_uri(Path(self.backup).as_uri(),None)
        except GLib.Error:
            self.problem('Recovery folder',self.backup)

    def logout(self):
        try:
            request_logout()
        except (OSError,subprocess.SubprocessError):
            self.problem('Log out from GNOME','Your setup is saved. Use the system menu to log out when ready.')
        else:
            self.close()


def main():
    if len(sys.argv)>1 and sys.argv[1:] != ['--tour']:
        print('Usage: ./Matrix-Setup [--tour]')
        return 0 if sys.argv[1:] == ['--help'] else 2
    app = Adw.Application(application_id='io.github.matrixdesktop.Setup')
    def activate(application):
        if application.get_active_window():
            application.get_active_window().present()
            return
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Setup(application,'--tour' in sys.argv).present()
    app.connect('activate',activate)
    return app.run([sys.argv[0]])
