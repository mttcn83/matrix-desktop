"""A per-user GTK setup and replayable feature tour for Matrix."""

import argparse
from pathlib import Path
import subprocess
import sys
from threading import Thread

import distribution as distro
import install
import tour
from tour import Adw, Gdk, Gio, GLib, Gtk, PROFILE_NAMES, TourWindow, action, apply_style, label, page, scroll
from preview import dot, RED

OPTIONS = [
    ('shell','Matrix desktop','Island, dock, launcher, Matrix Settings, tour, fonts, Bibata cursor and dark mode'),
    ('timing','Pico Scribe Song','Match English lyrics with the low-RAM CPU model. Downloads Python dependencies. Choose audio sources in the tour or Matrix Settings.'),
    ('wallpaper','Series of Tubes','Dark wallpaper by Jakub Steiner for both appearance modes'),
    ('gtk','GTK app theme','Matching colors for Settings and other GTK apps'),
    ('shortcuts','Desktop shortcuts','Apply your window and screenshot shortcuts. Launcher and island shortcuts are part of Matrix desktop.'),
    ('files','Matrix Files','File manager with a Rust engine, disk usage and drive views'),
    ('defaults','Open folders in Matrix Files','Change the folder handler and adjust the GNOME dock and Home shortcut'),
    ('notes','Matrix Notes','Local notes and checklists with search, pins, archive and export'),
    ('clock','Matrix Clock','Compare cities across time zones and time laps with a stopwatch'),
    ('terminal','PicoFetch and Fish','Animated greeting, shell prompt and dot font'),
    ('profile','Use Matrix in Ptyxis','Select the Fish profile and adjust the font, colors, cursor, bell and window size'),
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
    def __init__(self, application, profile='full'):
        super().__init__(application, guided=True, profile=profile)
        self.busy = False
        self.toggles = {}
        self.component_rows = {}
        self.selections = {key: install.profile_defaults(key) for key in PROFILE_NAMES}
        if not self.prefs.can_stage_model:
            for choices in self.selections.values():
                choices.discard('timing')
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
        self.summary = Gtk.Label(wrap=True, selectable=True, justify=Gtk.Justification.CENTER,
                                 css_classes=['description'])
        self.done.append(self.summary)
        self.settings_step = self.settings_rows(True)
        self.done.append(self.settings_step)
        self.recovery = action('Open recovery folder', self.show_backup)
        self.recovery.set_halign(Gtk.Align.CENTER)
        self.done.append(self.recovery)
        self.pages.add_named(scroll(self.done), 'done')

    def profile_picker(self):
        group = Adw.PreferencesGroup(title='Choose your setup')
        self.profile_buttons = {}
        for number, (name, description) in enumerate((
            ('full', 'The shell and island, plus Files, Notes, Clock, PicoFetch, Fish and the desktop theme.'),
            ('shell', 'The island, dock, launcher, shortcuts and lyrics. Keep your file manager and terminal.'),
        ), start=1):
            row = Adw.ActionRow(title=PROFILE_NAMES[name], subtitle=description)
            row.add_prefix(label(str(number), 'keys'))
            button = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if number > 1:
                button.set_group(self.profile_buttons['full'])
            self.profile_buttons[name] = button
            button.set_active(name == self.profile)
            button.connect('toggled', self.profile_changed, name)
            row.add_suffix(button)
            row.set_activatable_widget(button)
            group.add(row)
        return group

    def page_key(self, controller, key, code, state):
        if self.pages.get_visible_child_name() == '0' and not state & Gtk.accelerator_get_default_mod_mask():
            name = {Gdk.KEY_1: 'full', Gdk.KEY_2: 'shell',
                    Gdk.KEY_KP_1: 'full', Gdk.KEY_KP_2: 'shell'}.get(key)
            if name:
                self.profile_buttons[name].set_active(True)
                return True
        return super().page_key(controller, key, code, state)

    def profile_changed(self, button, profile):
        if not button.get_active() or self.profile == profile:
            return
        self.selections[self.profile] = self.selected()
        self.profile = profile
        self.apply_profile()
        self.tour(0)

    def apply_profile(self):
        shell_only = self.profile == 'shell'
        self.selection_title.set_text(PROFILE_NAMES[self.profile])
        self.shell_note.set_visible(shell_only)
        for key, row in self.component_rows.items():
            visible = not shell_only or key in install.SHELL_COMPONENTS
            row.set_visible(visible)
            self.toggles[key].set_active(visible and key in self.selections[self.profile])
        required = self.toggles['shell']
        required.set_visible(not shell_only)
        required.set_sensitive(not shell_only)
        self.required_label.set_visible(shell_only)
        self.component_rows['shell'].set_activatable_widget(None if shell_only else required)
        self.component_rows['shell'].set_activatable(not shell_only)
        self.changed()

    def selected(self):
        return {key for key, toggle in self.toggles.items()
                if self.component_rows[key].get_visible() and toggle.get_active()}

    def add_choices(self):
        content = page()
        heading = Gtk.Box(spacing=10)
        self.selection_title = label('', 'title-1')
        self.selection_title.set_hexpand(True)
        heading.append(self.selection_title)
        heading.append(action('Change setup', lambda: self.tour(0)))
        heading.append(action('Select all',self.select_all))
        content.append(heading)
        if distro.NOTICE:
            content.append(label(distro.NOTICE, 'steps'))
        content.append(label('Changes apply to this account. Online lookups and live audio require separate permission.','description'))
        self.shell_note = label('Shell Only leaves previously installed extras in place.', 'keys')
        content.append(self.shell_note)
        group = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['boxed-list'])
        for key, name, summary in OPTIONS:
            if key == 'shell' and distro.dock_present():
                summary = 'Replaces Ubuntu Dock if the Matrix dock is on. Includes the panel, launcher, settings, fonts and Bibata cursor.'
            if key == 'timing' and not self.prefs.can_stage_model:
                summary = distro.timing_message()
            row = Adw.ActionRow(title=name, subtitle=summary, use_markup=False)
            row.add_css_class('choose-row')
            self.component_rows[key] = row
            toggle = Gtk.Switch(valign=Gtk.Align.CENTER)
            self.toggles[key] = toggle
            row.add_suffix(toggle)
            if key == 'shell':
                self.required_label = label('Included', 'keys')
                row.add_suffix(self.required_label)
            row.set_activatable_widget(toggle)
            group.append(row)
            toggle.connect('notify::active', self.changed)
        content.append(group)
        self.pages.add_named(scroll(content),'choices')
        self.apply = action('Install Matrix', self.start, 'suggested-action')
        self.apply_profile()

    def model_changed(self, *_):
        active = all(self.prefs.rows[key].get_active() for key in ('lyrics-enabled', 'lyrics-model'))
        # The tour's lyric preferences are shared between both profiles.
        for defaults in self.selections.values():
            if active:
                defaults.add('timing')
            else:
                defaults.discard('timing')
        if self.toggles['shell'].get_active():
            self.toggles['timing'].set_active(active)

    def select_all(self):
        for key, toggle in self.toggles.items():
            if self.component_rows[key].get_visible():
                toggle.set_active(True)

    def changed(self,*_):
        for key, parent in PAIRS.items():
            enabled = self.toggles[parent].get_active() and (key != 'timing' or self.prefs.can_stage_model)
            toggle = self.toggles[key]
            if not enabled:
                toggle.set_active(False)
            toggle.set_sensitive(enabled)
        if self.wallpaper_choice and not self.toggles['shell'].get_active():
            self.toggles['wallpaper'].set_active(False)
        self.toggles['wallpaper'].set_sensitive(not self.wallpaper_choice or self.toggles['shell'].get_active())
        self.apply.set_sensitive(bool(self.selected()))

    def choices(self):
        self.pages.set_visible_child_name('choices')
        self.footer(action('Back',lambda: self.tour(self.index)),None,self.apply)

    def start(self):
        if self.busy:
            return
        selected = self.selected()
        if not selected:
            return
        try:
            if 'shell' in selected or 'shortcuts' in selected:
                distro.check_host()
            missing = distro.missing_packages(selected)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            self.problem('Check your desktop', str(error))
            return
        if missing:
            if not distro.automatic():
                self.problem('Install missing software', distro.manual_message(missing))
                return
            if not Path('/usr/bin/pkexec').is_file():
                self.problem('Install missing software', 'Run this in a terminal, then try again.\n\n'
                             + 'sudo ' + ' '.join(distro.install_command(missing, interactive=True)))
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
        profile = self.profile
        wallpaper = self.wallpaper_choice if {'shell', 'wallpaper'} <= selected else None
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
                    distro.verify_dependencies(selected)
                backup = install.install(selected, report, edits, profile=profile, wallpaper=wallpaper)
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
        instructions.append('To undo setup, run ~/.local/bin/matrix-uninstall in a terminal.')
        self.summary.set_text('\n\n'.join(instructions + notes))
        self.pages.set_visible_child_name('done')
        self.footer(None, action('Later', self.close), action('Log out…', self.logout,'suggested-action'))

    def show_backup(self):
        try:
            Gio.AppInfo.launch_default_for_uri(Path(self.backup).as_uri(),None)
        except GLib.Error:
            self.problem('Recovery folder',self.backup)


def main():
    parser = argparse.ArgumentParser(description='Choose a Matrix installation and review its components.')
    parser.add_argument('--profile', choices=PROFILE_NAMES, default='full', help='Preselect Matrix Full or Shell Only.')
    parser.add_argument('--tour', action='store_true', help='Preview the tour without making changes.')
    args = parser.parse_args()
    if args.tour:
        return tour.main(profile=args.profile)
    app = Adw.Application(application_id='io.github.matrixdesktop.Setup')
    def activate(application):
        if application.get_active_window():
            application.get_active_window().present()
            return
        apply_style()
        Setup(application, profile=args.profile).present()
    app.connect('activate',activate)
    return app.run([sys.argv[0]])
