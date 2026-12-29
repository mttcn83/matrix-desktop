"""A per-user GTK setup and replayable feature tour for Matrix."""

from pathlib import Path
import subprocess
import sys
from threading import Thread

import distribution as distro
import install
import tour
from tour import Adw, Gio, GLib, Gtk, TourWindow, action, apply_style, label, page, scroll
from preview import dot, RED

OPTIONS = [
    ('shell','Matrix desktop','GNOME panel, launcher, Matrix Settings, tour, fonts, Bibata cursor and dark mode',True),
    ('timing','Pico Scribe Song','Match English lyrics to vocals on this computer. Downloads Python dependencies. Choose audio sources in the tour or Matrix Settings.',True),
    ('wallpaper','Series of Tubes','Dark wallpaper by Jakub Steiner for both appearance modes',True),
    ('gtk','GTK app theme','Matching colors for Settings and other GTK apps',True),
    ('shortcuts','Desktop shortcuts','Apply your window and screenshot shortcuts. Launcher and island shortcuts are part of Matrix desktop.',True),
    ('files','Matrix Files','File manager with a Rust engine, disk usage and drive views',True),
    ('defaults','Open folders in Matrix Files','Change the folder handler and adjust the GNOME dock and Home shortcut',False),
    ('terminal','PicoFetch and Fish','Animated greeting, shell prompt and dot font',True),
    ('profile','Use Matrix in Ptyxis','Select the Fish profile and adjust the font, colors, cursor, bell and window size',False),
]
PAIRS = {'timing':'shell', 'profile':'terminal', 'defaults':'files'}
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


class Setup(TourWindow):
    def __init__(self, application):
        super().__init__(application, guided=True)
        self.busy = False
        self.toggles = {}
        self.connect('close-request', lambda *_: self.busy)
        self.add_choices()
        if self.prefs.has_bundle and not self.prefs.model_available:
            for key in ('lyrics-enabled', 'lyrics-model'):
                self.prefs.rows[key].connect('notify::active', self.model_changed)
            self.model_changed()
        self.progress = Adw.StatusPage(title='Installing Matrix')
        self.pages.add_named(self.progress, 'progress')
        self.done = page()
        self.done.set_valign(Gtk.Align.CENTER)
        self.done.append(completion_mark())
        self.done_title = Gtk.Label(label='Matrix is installed', css_classes=['title-1'])
        self.done.append(self.done_title)
        self.summary = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=['description'])
        self.done.append(self.summary)
        self.settings_step = self.settings_rows(True)
        self.done.append(self.settings_step)
        self.recovery = action('Open recovery folder', self.show_backup)
        self.recovery.set_halign(Gtk.Align.CENTER)
        self.done.append(self.recovery)
        self.pages.add_named(scroll(self.done), 'done')

    def add_choices(self):
        content = page()
        heading = Gtk.Box(spacing=10)
        title = label('Choose what to install','title-1')
        title.set_hexpand(True)
        heading.append(title)
        heading.append(action('Select all',self.select_all))
        content.append(heading)
        if distro.UBUNTU:
            content.append(label(distro.NOTICE, 'steps'))
        content.append(label('Changes apply to this account. Online lookups and live audio require separate permission.','description'))
        group = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['boxed-list'])
        for key, name, summary, default in OPTIONS:
            if key == 'shell' and distro.dock_present():
                summary = 'Replaces Ubuntu Dock for this account. Includes the panel, launcher, settings, fonts and Bibata cursor.'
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

    def model_changed(self, *_):
        if self.toggles['shell'].get_active():
            self.toggles['timing'].set_active(all(self.prefs.rows[key].get_active()
                                                 for key in ('lyrics-enabled', 'lyrics-model')))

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
        try:
            missing = distro.missing_packages(selected)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            self.problem('Check your desktop', str(error))
            return
        if missing:
            if not (Path(distro.manager()).is_file() and Path('/usr/bin/pkexec').is_file()):
                self.problem('Install missing software', 'Run this in a terminal, then try again.\n\n'
                             + 'sudo ' + ' '.join(distro.install_command(missing)))
                return
            msg = (distro.NAME + ' needs ' + ', '.join(missing) + '. Install these system packages and their '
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
        edits = self.prefs.changes()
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
                    report(f'Waiting for {distro.NAME} to install the required packages…')
                    subprocess.run(['/usr/bin/pkexec', *distro.install_command(packages)],check=True)
                backup = install.install(selected, report, edits)
            except (Exception, SystemExit) as exc:
                GLib.idle_add(self.failed, str(exc))
            else:
                GLib.idle_add(self.finished, selected, backup, notes)
        Thread(target=work, name='matrix-install').start()

    def failed(self, detail):
        self.busy = False
        self.choices()
        self.problem('Setup could not finish', detail)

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

    def show_backup(self):
        try:
            Gio.AppInfo.launch_default_for_uri(Path(self.backup).as_uri(),None)
        except GLib.Error:
            self.problem('Recovery folder',self.backup)


def main():
    if len(sys.argv)>1 and sys.argv[1:] != ['--tour']:
        print('Usage: ./Matrix-Setup [--tour]')
        return 0 if sys.argv[1:] == ['--help'] else 2
    if '--tour' in sys.argv:
        return tour.main()
    app = Adw.Application(application_id='io.github.matrixdesktop.Setup')
    def activate(application):
        if application.get_active_window():
            application.get_active_window().present()
            return
        apply_style()
        Setup(application).present()
    app.connect('activate',activate)
    return app.run([sys.argv[0]])
