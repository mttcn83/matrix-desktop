"""Interactive Matrix Tour preferences. Guided setup stages changes until Install."""
import hashlib
import json
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

import distribution as distro

SHELL = 'org.gnome.shell.extensions.tubes'
SHORTCUTS = 'org.gnome.shell.extensions.matrix-shortcuts'
WINDOWS = 'org.gnome.desktop.wm.keybindings'
ICON_STYLES = ('matrix', 'mono', 'original')
OVERVIEW_KEYS = ('<Super>Control_L', '<Super>Control_R', '<Control>Super_L', '<Control>Super_R')

WINDOW_KEYS = (
    ('Close window under pointer', 'Super + Q', SHORTCUTS, 'matrix-close-under-pointer', '<Super>q'),
    ('Toggle fullscreen', 'Super + F', WINDOWS, 'toggle-fullscreen', '<Super>f'),
    ('Force quit focused app', 'Super + Ctrl + Q', SHORTCUTS, 'matrix-force-quit', '<Super><Control>q'),
    ('Capture display at pointer', 'Super + Shift + S', SHORTCUTS, 'matrix-monitor-shot', '<Super><Shift>s'),
    ('Capture display at pointer', 'Super + Shift + X', SHORTCUTS, 'matrix-monitor-shot', '<Super><Shift>x'),
    ('Capture display at pointer', 'Super + Ctrl + Shift + S', SHORTCUTS, 'matrix-monitor-shot', '<Super><Control><Shift>s'),
)
DESKTOP_KEYS = (
    ('Open Overview on release', 'Super + Ctrl', SHELL, 'overview-modifier-chord', None),
    ('Open Overview', 'Super + W', SHELL, 'tubes-overview', '<Super>w'),
    ('Open the launcher', 'Super + /', SHELL, 'tubes-launcher', '<Super>slash'),
    ('Pin or close the island', 'Super + Shift + /', SHELL, 'tubes-island', '<Super><Shift>slash'),
    ('Show the system monitor', 'Super + Shift + U', SHELL, 'tubes-monitor', '<Super><Shift>u'),
    ('Show lyrics', 'Super + Shift + Y', SHELL, 'tubes-lyrics', '<Super><Shift>y'),
)


def shortcut_id(accel):
    ok, key, mods = Gtk.accelerator_parse(accel)
    return (key, int(mods)) if ok else accel


def merge_shortcut(existing, accelerator, active):
    """Leave all other bindings, spelling and order intact, including Print."""
    match = shortcut_id(accelerator)
    if not active:
        return [a for a in existing if shortcut_id(a) != match]
    return existing if any(shortcut_id(a) == match for a in existing) else existing + [accelerator]


def extension_settings(folder, schema_id):
    directory = folder/'schemas'
    if not (directory/'gschemas.compiled').is_file():
        return None
    source = Gio.SettingsSchemaSource.new_from_directory(
        str(directory), Gio.SettingsSchemaSource.get_default(), False)
    schema = source.lookup(schema_id, False)
    return Gio.Settings.new_full(schema, None, None) if schema else None


def legacy_shortcuts(extensions):
    enabled = Gio.Settings.new('org.gnome.shell').get_strv('enabled-extensions')
    for folder in extensions.glob('*-shortcuts@local'):
        if folder.name not in enabled:
            continue
        try:
            if hashlib.sha256((folder/'extension.js').read_bytes()).hexdigest() != (
                    'e160e9f2a81e6b270583357f8d1324b145509a732bb8a033e9a3cc7fde466e7a'):
                continue
            name = json.loads((folder/'metadata.json').read_text())['settings-schema']
            return extension_settings(folder, name), folder.name.split('-')[0]
        except (OSError, ValueError, KeyError, GLib.Error):
            continue
    return None, 'matrix'


class Preferences:
    def __init__(self, data, guided, problem, preview=False):
        self.problem = problem
        installed = data/'gnome-shell/extensions'
        self.preview_only = preview or (not guided and not (installed/'tubes@local/schemas/gschemas.compiled').is_file())
        roots = Path(__file__).resolve().parents[1]/'desktop' if guided or self.preview_only else installed
        self.codename = ''
        try:
            metadata = json.loads((roots/'tubes@local/metadata.json').read_text())
            series = metadata['version-name'].removeprefix('v').rsplit('.', 1)[0]
            self.codename = metadata['matrix-codenames'][series]
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            pass  # Tours can run alongside a previous installation.
        self.shell = extension_settings(roots/'tubes@local', SHELL)
        shortcuts = extension_settings(roots/'shortcuts@matrix.local', SHORTCUTS)
        self.prefix = 'matrix'
        if not shortcuts and not guided:
            shortcuts, self.prefix = legacy_shortcuts(installed)
        self.settings = {SHELL: self.shell, SHORTCUTS: shortcuts, WINDOWS: Gio.Settings.new(WINDOWS)}
        self.initial = {}
        self.edited = set()
        self.bindings = {}
        self.rows = {}
        self.watches = []
        if guided or self.preview_only:
            for settings in self.settings.values():
                if settings:
                    settings.delay()
        if guided and shortcuts:
            # Match install.py's migration before the user edits individual accelerators.
            old, prefix = legacy_shortcuts(installed)
            if old:
                for key in ('close-under-pointer', 'force-quit', 'monitor-shot'):
                    value = old.get_user_value(prefix+'-'+key)
                    if value is not None and shortcuts.get_user_value('matrix-'+key) is None:
                        shortcuts.set_value('matrix-'+key, value)
        runtime = data/'tubes-matrix/pico'
        model = Path('Pico-Scribe-Song-CPU/dist/song/song-fast.json')
        self.model_available = distro.has_vnni() and all((runtime/file).is_file() for file in (
            '.venv/bin/python', 'native/playback.py', model))
        self.can_stage_model = distro.timing_available() if guided else distro.has_vnni()
        weights = roots.parent/'lyrics'/model
        self.has_bundle = self.can_stage_model and (guided or self.preview_only) and weights.is_file()

        self.other_dock = distro.active_dock()
        if (guided and self.other_dock and self.shell and not (installed/'tubes@local').exists() and
                self.shell.get_user_value('dock-enabled') is None):
            self.shell.set_boolean('dock-enabled', False)
        # Match the first-install default without changing a running profile.
        if guided and self.shell:
            if self.has_bundle and not runtime.exists() and self.shell.get_user_value('lyrics-local-worker') is None:
                self.shell.set_boolean('lyrics-local-worker', True)
            if (self.shell.props.settings_schema.has_key('overview-modifier-chord') and
                    self.shell.get_user_value('overview-modifier-chord') is None and
                    any(a in OVERVIEW_KEYS for a in self.shell.get_strv('tubes-overview'))):
                self.shell.set_boolean('overview-modifier-chord', True)

    def track(self, schema, key, row, read, write):
        settings = self.settings[schema]
        if settings is None or not settings.props.settings_schema.has_key(key):
            row.set_sensitive(False)
            return
        self.initial[schema, key] = settings.get_value(key)
        updating = False

        def update(*_):
            nonlocal updating
            updating = True
            try:
                read(settings, key)
            finally:
                updating = False

        def changed(*_):
            if updating:
                return
            if write(settings, key):
                self.edited.add((schema, key))
            else:
                update()
                self.problem('Could not save preference', row.get_title())

        update()
        self.watches.append((settings, settings.connect('changed::'+key, update)))
        row.set_sensitive(settings.is_writable(key))
        row.connect('notify::selected' if isinstance(row, Adw.ComboRow) else 'notify::active', changed)

    def disconnect(self):
        for settings, watch in self.watches:
            settings.disconnect(watch)
        self.watches.clear()

    def changes(self):
        """Only serialize edits made in this wizard, never the entire profile."""
        edits = []
        for (schema, key), old in self.initial.items():
            value = self.settings[schema].get_value(key)
            if value == old or (schema, key) not in self.edited:
                continue
            if (schema, key) in self.bindings:
                # Merge into the latest list after any legacy binding migration.
                before = {shortcut_id(a) for a in old.unpack()}
                after = {shortcut_id(a) for a in value.unpack()}
                for accel in self.bindings[schema, key]:
                    if shortcut_id(accel) in before ^ after:
                        edits.append((schema, key, accel, shortcut_id(accel) in after))
            else:
                edits.append((schema, key, None, value.print_(True)))
        return edits

    def switch(self, parent, key, title, subtitle='', available=True):
        row = Adw.SwitchRow(title=title, subtitle=subtitle, use_markup=False)
        parent.add(row)
        self.rows[key] = row
        if not available:
            row.set_sensitive(False)
            return row
        self.track(SHELL, key, row,
                   lambda s, k: row.set_active(s.get_boolean(k)),
                   lambda s, k: s.set_boolean(k, row.get_active()))
        return row

    def appearance(self):
        group = Adw.PreferencesGroup()
        row = Adw.ComboRow(title='App icons', subtitle='Launcher and dock',
                           model=Gtk.StringList.new(['Matrix', 'Mono', 'Original']))
        group.add(row)
        self.rows['icon-style'] = row
        self.track(SHELL, 'icon-style', row,
                   lambda s, k: row.set_selected(ICON_STYLES.index(s.get_string(k))),
                   lambda s, k: s.set_string(k, ICON_STYLES[row.get_selected()]))
        self.switch(group, 'island-hide-maximized', 'Hide over maximized windows',
                    'Move the pointer to the top edge to bring it back.')
        self.switch(group, 'dock-enabled', 'Matrix dock',
                    f'{self.other_dock} is enabled. Leave this off to keep a single dock.'
                    if self.other_dock else 'Turn off to use another dock. Adjust hiding and panel height in Matrix Settings.')
        self.switch(group, 'island-full-redraw', 'Reduce island flicker',
                    'Redrawing the full screen can use more power while the island is visible over apps.')
        return group

    def super_key(self):
        key = 'super-opens-overview'
        choices = Adw.ToggleGroup(homogeneous=True, valign=Gtk.Align.CENTER)
        choices.add(Adw.Toggle(name='launcher', label='Matrix Launcher'))
        choices.add(Adw.Toggle(name='overview', label='GNOME Overview'))
        choices.update_property([Gtk.AccessibleProperty.LABEL], ['Super opens'])
        self.rows[key] = choices
        self.track(SHELL, key, choices,
                   lambda s, k: choices.set_active_name('overview' if s.get_boolean(k) else 'launcher'),
                   lambda s, k: s.set_boolean(k, choices.get_active_name() == 'overview'))
        row = Gtk.Box(spacing=8)
        row.append(Gtk.Label(label='Super opens', xalign=0, hexpand=True,
                             css_classes=['heading'], mnemonic_widget=choices))
        row.append(choices)
        return row

    def shortcut(self, group, title, label, schema, key, accelerator):
        if schema == SHORTCUTS:
            key = key.replace('matrix-', self.prefix+'-', 1)
        if not accelerator:
            def read_chord(s, k):
                legacy = s.get_user_value(k) is None and any(a in OVERVIEW_KEYS for a in s.get_strv('tubes-overview'))
                row.set_active(s.get_boolean(k) or legacy)
            row = Adw.SwitchRow(title=title, subtitle=label)
            self.track(schema, key, row, read_chord, lambda s, k: s.set_boolean(k, row.get_active()))
        else:
            row = Adw.SwitchRow(title=title, subtitle=label, use_markup=False)
            self.bindings.setdefault((schema, key), []).append(accelerator)
            match = shortcut_id(accelerator)
            self.track(schema, key, row,
                       lambda s, k: row.set_active(any(shortcut_id(a) == match for a in s.get_strv(k))),
                       lambda s, k: s.set_strv(k, merge_shortcut(s.get_strv(k), accelerator, row.get_active())))
        row.add_css_class('matrix-hotkey')
        self.rows[label] = row
        group.add(row)

    def shortcuts(self):
        columns = Gtk.Box(spacing=16, homogeneous=True)
        for name, bindings in [('Windows and screenshots', WINDOW_KEYS), ('Launcher and island', DESKTOP_KEYS)]:
            group = Adw.PreferencesGroup(title=name)
            columns.append(group)
            for binding in bindings:
                self.shortcut(group, *binding)
        return columns

    def lyrics(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        reader = Adw.PreferencesGroup()
        box.append(reader)
        enabled = self.switch(reader, 'lyrics-enabled', 'Show lyrics', 'Include the reader and its shortcut.')
        online = self.switch(reader, 'lyrics-online', 'Find missing lyrics online',
                             'Send track details to lyric providers. Audio stays on your computer.')
        available = self.has_bundle or self.model_available
        model = self.switch(reader, 'lyrics-model', 'Use Pico Scribe Song',
                            'Match English lyrics on this computer with the low-RAM CPU model.' if available else
                            'Install Pico Scribe Song in Matrix Setup to enable matching.' if self.can_stage_model else
                            distro.timing_message(), available=available)
        check = self.switch(reader, 'lyrics-check-timing', 'Start with matching timestamps',
                            'Check the intro against playback and adjust as the song plays.')
        sources = Gtk.Box(spacing=14, homogeneous=True)
        live = Adw.PreferencesGroup(title='Streaming apps')
        other = Adw.PreferencesGroup(title='Other audio')
        sources.append(live)
        sources.append(other)
        box.append(sources)
        for key, title, desc in (
            ('lyrics-spotify-output', 'Spotify desktop', ''),
            ('lyrics-brave-output', 'Brave', 'Browser audio can include other tabs.'),
            ('lyrics-other-outputs', 'Other players', 'Firefox, Chromium, VLC and Rhythmbox.'),
            ('lyrics-local-worker', 'Matching local files', 'Use a matching local recording when available.'),
        ):
            self.switch(live if key in ('lyrics-spotify-output', 'lyrics-brave-output') else other, key, title, desc)

        def refresh(*_):
            online.set_visible(enabled.get_active())
            model.set_visible(enabled.get_active())
            check.set_visible(enabled.get_active() and available and model.get_active())
            sources.set_visible(check.get_visible())
            self.rows['Super + Shift + Y'].set_visible(enabled.get_active())

        enabled.connect('notify::active', refresh)
        model.connect('notify::active', refresh)
        refresh()
        return box, sources
