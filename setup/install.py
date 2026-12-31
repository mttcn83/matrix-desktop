"""User-scoped Matrix installer. Importing and checking a plan never change settings."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import cursor
import distribution as distro
import timing
import uninstall

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / 'desktop'
TERMINAL = ROOT / 'terminal'
FILES = ROOT / 'files'
APPS = ROOT / 'apps'
TOOLS = {'notes': 'MatrixNotes', 'clock': 'MatrixClock'}
EXTENSIONS = {'shell': 'tubes@local', 'shortcuts': 'shortcuts@matrix.local'}
# New standalone tools must opt in to Full. They must never slip into Shell Only
# through the wizard’s “Select all” button or a command-line installation.
SHELL_COMPONENTS = frozenset({'shell', 'shortcuts', 'timing', 'wallpaper', 'gtk'})
APP = 'io.local.MatrixFiles'
BUNDLE = 'Matrix-Setup-Experimental-x86_64.tar.gz' if distro.OS.get('ID') != 'fedora' else 'Matrix-Setup-Fedora-x86_64.tar.gz'
# Recognize only exact, unedited files from earlier manual installations.
LEGACY = {
    'io.github.mttcn83.MatrixSettings.desktop': 'e29d46851dc9a8ff4249c9e6a0dc1a04b516dd92c70af88190b4a910145a999e',
    'matrix.fish': 'ae1ee51ff168f8ac30d134e0897490d32bda2129a5cda10ec264b267f8e4d7f5',
    'fish_prompt.fish': 'e33da06709bffffaf0a3817648c939912774158ab05d578552b66cad38ba5d2b',
    'fish_title.fish': 'a078498f95a450d000bacf6f3f1cef85faa6d9e2319842e57177c03c05b5585e',
    'picofetch': 'aeb0c3b43d533aaca5a5dea8f2e41feaee1057487cb041560f74c5029d4548df',
    'MatrixDots.ttf': '064bd1da0cbbef89811fdf2af961ac1fd3939669eb6646b6ba51286af9a09f15',
}


def profile_defaults(profile='full') -> set[str]:
    """Default components for a fresh setup. Return a private, editable set."""
    if profile == 'full':
        return {'files', 'defaults', 'terminal', *TOOLS} | SHELL_COMPONENTS
    if profile == 'shell':
        return {'shell', 'shortcuts', 'timing'}
    raise ValueError('Choose Full or Shell Only.')


def run(*args, **kwargs):
    result = subprocess.run(args, text=True, capture_output=True, timeout=90, **kwargs)
    if result.returncode:
        reason = (result.stderr or result.stdout).strip() or f'exit {result.returncode}'
        raise RuntimeError(f'{args[0]} failed. {reason}')
    return result.stdout.strip()


def validate(path):
    for p in (path, *path.parents):
        if p.is_symlink():
            raise ValueError(f'Keep the existing symbolic link at {p}.')
        if p != path and p.exists() and not p.is_dir():
            raise ValueError(f'Expected a directory at {p}.')


def desktop_entry(template, script):
    """Quote a single absolute Exec argument using desktop entry escaping."""
    if not script.is_absolute() or any(ord(c) < 32 or ord(c) == 127 for c in str(script)):
        raise ValueError('Use an absolute application path without control characters.')
    arg = ''.join('\\' + c if c in '\\\"$`' else c for c in str(script))
    arg = arg.replace('\\', '\\\\').replace('%', '%%')
    text = template.read_text()
    if text.count('"@SCRIPT@"') != 1:
        raise ValueError(f'Invalid launcher template {template.name}.')
    return text.replace('@SCRIPT@', arg).encode()


def digest(path):
    if isinstance(path, bytes):
        return hashlib.sha256(path).hexdigest()
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class Plan:
    def __init__(self, selected, *, profile='full'):
        self.selected = frozenset(selected)
        if profile not in ('full', 'shell'):
            raise ValueError('Choose Full or Shell Only.')
        if profile == 'shell' and ('shell' not in self.selected or not self.selected <= SHELL_COMPONENTS):
            raise ValueError('Shell Only requires the Matrix desktop and excludes standalone apps.')
        # Settings upgrades select the previously installed components even
        # when the new CPU model cannot run on this computer.
        self.skip_timing = {'timing', 'shell'} <= self.selected and not distro.has_vnni()
        if self.skip_timing:
            self.selected -= {'timing'}
        self.setup_profile = profile
        self.updating = False
        self.home = Path.home()
        self.data = Path(os.getenv('XDG_DATA_HOME') or self.home/'.local/share')
        self.config = Path(os.getenv('XDG_CONFIG_HOME') or self.home/'.config')
        self.state = Path(os.getenv('XDG_STATE_HOME') or self.home/'.local/state')
        self.bin = self.home/'.local/bin'
        self.fonts = self.data/'fonts/Matrix'
        self.cursor = self.data/'icons'/cursor.THEME
        self.cursor_alias = self.home/'.icons'/cursor.THEME
        self.cursor_files = None
        self.extensions = self.data/'gnome-shell/extensions'
        self.runtime = self.data/'matrix-files'
        self.appfile = self.data/f'applications/{APP}.desktop'
        self.icon = self.data/f'icons/hicolor/scalable/apps/{APP}.svg'
        self.launcher = self.bin/'matrix-files'
        self.uninstaller = self.bin/uninstall.COMMAND
        self.manifest = self.state/'matrix-setup/installed.json'
        self.tour_profile = self.manifest.with_name('profile')
        self.pico = self.data/'tubes-matrix/pico'
        self.profile = self.state/'matrix-terminal/before.json'
        self.defaults = self.state/'matrix-files/before-default/settings.json'
        self.changes = {}
        self.errors = []
        self.fastfetch_skipped = False

    def conflict(self, name, reason):
        self.errors.append(f'{reason} Move it aside or deselect {name}.')

    def file(self, name, src, dst):
        if not isinstance(src, bytes) and (src.is_symlink() or not src.is_file()):
            raise ValueError(f'Missing {src.name}. Use the extracted {BUNDLE} bundle.')
        validate(dst)
        if dst.exists():
            if not dst.is_file():
                raise ValueError(f'Unexpected item at {dst}.')
            old, new = digest(dst), digest(src)
            if old == new and (dst.name not in ('picofetch', uninstall.COMMAND) or os.access(dst, os.X_OK)):
                return
            if old not in (LEGACY.get(dst.name), self.managed.get(str(dst)), new):
                raise ValueError(f'Existing file kept at {dst}.')
        self.changes[dst] = (name, src)

    def desktop_apps(self):
        # Replay uses its own small runtime and never needs the extracted installer.
        tour = self.data/'matrix-tour'
        self.file('shell', (self.setup_profile + '\n').encode(), self.tour_profile)
        for source in (ROOT/'setup/tour.py', ROOT/'setup/controls.py', ROOT/'setup/preview.py',
                       ROOT/'setup/distribution.py'):
            self.file('shell', source, tour/source.name)
        if self.setup_profile == 'full':
            self.file('shell', TERMINAL/'koi.py', tour/'koi.py')
            self.file('shell', APPS/'quietguard.py', self.data/'matrix-apps/quietguard.py')
        for app, script in [('MatrixSettings', self.extensions/'tubes@local/settings.js'),
                            ('MatrixTour', tour/'tour.py')]:
            app_id = 'io.github.mttcn83.' + app
            icon = DESKTOP/'icons'/f'{app_id}.svg'
            self.file('shell', icon, self.data/'icons/hicolor/scalable/apps'/icon.name)
            launcher = ROOT/'setup'/f'{app_id}.desktop'
            self.file('shell', desktop_entry(launcher, script), self.data/'applications'/launcher.name)

    def check(self, name):
        if name in EXTENSIONS:
            uuid = EXTENSIONS[name]
            src, dst = DESKTOP/uuid, self.extensions/uuid
            validate(dst)
            for root in (src, dst):
                if root == dst and not root.exists():
                    continue
                meta = root/'metadata.json'
                if (not root.is_dir() or not meta.is_file() or any(p.is_symlink() for p in root.rglob('*'))
                        or not (root/'extension.js').is_file()):
                    raise ValueError(f'Unrecognized extension at {root}.')
                info = json.loads(meta.read_text())
                if info['uuid'] != uuid or info['settings-schema'] != json.loads((src/'metadata.json').read_text())['settings-schema']:
                    raise ValueError(f'Extension identifier conflict at {root}.')
            run('glib-compile-schemas', '--strict', '--dry-run', src/'schemas')
            if name == 'shell':
                self.desktop_apps()
                if not dst.exists() and cursor.defaults(self.home, self.data):
                    validate(self.cursor)
                    self.cursor_files = cursor.verified_files()
                for filename in ('Geist.ttf', 'Doto.ttf', 'Geist-OFL.txt', 'Doto-OFL.txt'):
                    self.file(name, src/'fonts'/filename, self.fonts/filename)
        elif name in TOOLS:
            # Track only shipped programs. User notes and clocks live separately.
            runtime = self.data/'matrix-apps'
            for filename in ('common.py', 'style.css', name + '.py'):
                if runtime/filename not in self.changes:
                    self.file(name, APPS/filename, runtime/filename)
            app_id = 'io.github.mttcn83.' + TOOLS[name]
            icon = APPS/f'{app_id}.svg'
            self.file(name, icon, self.data/'icons/hicolor/scalable/apps'/icon.name)
            entry = APPS/f'{app_id}.desktop'
            self.file(name, desktop_entry(entry, runtime/(name + '.py')), self.data/'applications'/entry.name)
        elif name == 'timing':
            validate(self.pico)
            python = distro.venv_python()
            if python and not distro.has_venv(python):
                raise ValueError(f'Install venv and ensurepip for {python} to enable the optional lyric model.')
            timing.check(self.pico)
        elif name == 'wallpaper':
            for filename in ('tubes-d.jxl', 'COPYING', 'CREDITS.md'):
                self.file(name, DESKTOP/'wallpaper'/filename, self.data/'backgrounds/Matrix'/filename)
        elif name == 'gtk':
            for version in ('gtk-3.0', 'gtk-4.0'):
                for filename in ('matrix.css', 'gtk.css'):
                    self.file(name, DESKTOP/'app-theme'/version/filename, self.config/version/filename)
        elif name == 'terminal':
            self.file(name, TERMINAL/'picofetch', self.bin/'picofetch')
            for script in ('conf.d/matrix', 'completions/picofetch', 'functions/fish_greeting',
                           'functions/fish_prompt', 'functions/fish_right_prompt', 'functions/fish_title'):
                src = TERMINAL/'fish'/f'{script}.fish'
                self.file(name, src, self.config/src.relative_to(TERMINAL))
            if (TERMINAL/'MatrixDots.ttf').is_file():
                self.file(name, TERMINAL/'MatrixDots.ttf', self.fonts/'MatrixDots.ttf')
            preset = self.config/'fastfetch/config.jsonc'
            if (TERMINAL/'config.jsonc').is_file():
                if any(p.is_symlink() for p in (preset, *preset.parents)) or preset.exists():
                    self.fastfetch_skipped = True
                else:
                    self.file(name, TERMINAL/'config.jsonc', preset)
        elif name == 'profile':
            validate(self.profile)
            self.file(name, TERMINAL/'matrix.palette', self.data/'org.gnome.Ptyxis/palettes/matrix.palette')
            if self.profile.exists() and not re.fullmatch('[0-9a-f]{32}', json.loads(self.profile.read_text())['uuid']):
                raise ValueError(f'Unrecognized profile record at {self.profile}.')
        elif name == 'files':
            # Browsers call FileManager1 directly instead of opening a directory.
            # Upgrades keep the existing folder choice and any third-party service.
            from gi.repository import Gio, GLib
            app = Gio.AppInfo.get_default_for_type('inode/directory', False)
            if 'defaults' in self.selected or (app and app.get_id() == APP+'.desktop'):
                bus_name = 'org.freedesktop.FileManager1'
                target = self.data/'dbus-1/services'/(bus_name+'.service')
                validate(target)
                if not target.exists() or str(target) in self.managed:
                    path = str(self.runtime/'app.py')
                    if not self.runtime.is_absolute() or any(ord(c) < 32 or ord(c) == 127 for c in path):
                        raise ValueError('Use an absolute application path without control characters.')
                    script = GLib.shell_quote(path)
                    content = (f'# Matrix Files\n[D-BUS Service]\nName={bus_name}\n'
                               f'Exec=/usr/bin/python3 -IB {script} --gapplication-service\n')
                    self.file('files', content.encode(), target)
            engine = FILES/'engine/target/release/matrix-engine'
            if not engine.is_file() or engine.is_symlink() or not os.access(engine, os.X_OK):
                raise ValueError(f'Build the Rust engine first or download {BUNDLE}.')
            if not (FILES/'engine/NOTICES.txt').is_file():
                raise ValueError('Missing Rust dependency notices.')
            for path in (self.runtime, self.appfile, self.icon, self.bin):
                validate(path)
            if self.runtime.exists():
                app = self.runtime/'app.py'
                if (not app.is_file() or any(p.is_symlink() for p in self.runtime.rglob('*'))
                        or 'Matrix Files' not in app.read_text()[:200]
                        or not (self.runtime/'matrix-engine').is_file()):
                    raise ValueError(f'Unrecognized installation at {self.runtime}.')
            if self.appfile.exists() and (not self.appfile.is_file() or not self.runtime.exists() or
                    not (self.runtime/self.appfile.name).is_file() or
                    self.appfile.read_bytes() != (self.runtime/self.appfile.name).read_bytes()):
                raise ValueError(f'Existing launcher kept at {self.appfile}.')
            if self.icon.exists() and (not self.icon.is_file() or
                    digest(self.icon) != digest(FILES/'assets'/self.icon.name)):
                raise ValueError(f'Existing icon kept at {self.icon}.')
            if self.launcher.is_symlink():
                if self.launcher.readlink() != self.runtime/'app.py':
                    raise ValueError(f'Unrelated symbolic link at {self.launcher}.')
            elif self.launcher.exists():
                raise ValueError(f'Existing command at {self.launcher}.')
        elif name == 'defaults':
            for p in (self.defaults, self.config/'mimeapps.list', self.data/'applications/mimeapps.list'):
                validate(p)

    def prepare(self):
        if not self.selected:
            return ['Select at least one component.']
        if os.geteuid() == 0:
            return ['Run Matrix Setup as your desktop user, without sudo.']
        if any(not p.is_absolute() for p in (self.home, self.config, self.data, self.state)):
            return ['Use absolute paths for HOME and XDG folders.']
        validate(self.manifest)
        self.managed = json.loads(self.manifest.read_text()) if self.manifest.exists() else {}
        if not isinstance(self.managed, dict):
            return [f'Invalid installer record at {self.manifest}.']
        self.file('restore', ROOT/'setup/uninstall.py', self.uninstaller)
        if 'profile' in self.selected and 'terminal' not in self.selected:
            self.errors.append('Select Terminal to use the Ptyxis profile.')
        if 'defaults' in self.selected and 'files' not in self.selected:
            self.errors.append('Select Matrix Files to change folder defaults.')
        if 'timing' in self.selected and 'shell' not in self.selected:
            self.errors.append('Select the Matrix desktop to use lyric timing.')
        requirements = {
            'timing': list(distro.timing_tools()) +
                      ['pw-record', 'pw-dump', 'wireplumber'],
            'shell': ['gnome-shell', 'gnome-extensions', 'gjs', 'glib-compile-schemas', 'fc-cache', 'gsettings'],
            'shortcuts': ['gnome-shell', 'glib-compile-schemas', 'gsettings'],
            'files': ['bash', 'desktop-file-validate', 'update-desktop-database'],
            'defaults': ['gsettings'], 'terminal': ['fish'], 'profile': ['ptyxis', 'gsettings'],
            'gtk': [], 'wallpaper': ['gsettings'], 'notes': [], 'clock': [],
        }
        for name in sorted(self.selected):
            if name not in requirements:
                self.errors.append(f'Unknown component {name}.')
                continue
            missing = [tool for tool in requirements[name] if not shutil.which(tool)]
            if missing:
                self.errors.append(f'Install {", ".join(missing)} or deselect {name}.')
                continue
            try:
                self.check(name)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                self.conflict(name, error)
        if self.selected.intersection(EXTENSIONS) and shutil.which('gnome-shell'):
            try:
                distro.check_host()
            except (ValueError, OSError, subprocess.SubprocessError) as error:
                self.errors.append(str(error))
        if self.selected & {'shell', 'files', 'profile'} and not distro.gtk_ready():
            self.errors.append('System Python needs PyGObject, Pycairo, GTK 4, libadwaita, PangoCairo, GdkPixbuf and GioUnix.')
        return self.errors


def preflight(selected: set[str], *, profile='full') -> list[str]:
    try:
        return Plan(selected, profile=profile).prepare()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        return [str(error)]


class Transaction:
    """Back up only touched paths and settings. Reverse changes if a later step fails."""
    def __init__(self, plan):
        parent = plan.manifest.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.backup = Path(tempfile.mkdtemp(prefix='backup-', dir=parent))
        self.paths = {}
        self.settings = {}
        self.plan = plan
        self.reset = []

    def remember(self, path, *, move=False):
        validate(path)
        original = None
        if path.exists():
            original = self.backup/f'{len(self.paths):02d}-{path.name}'
            if move:
                shutil.move(path, original)
            elif path.is_file():
                shutil.copy2(path, original)
            else:
                raise ValueError(f'Expected a regular file at {path}.')
        self.paths[path] = original

    def save(self):
        data = {'version': 2, 'files': {str(p): old.name if old else None for p, old in self.paths.items()},
                'settings': self.settings}
        (self.backup/'restore.json').write_text(json.dumps(data, indent=2))

    def gsettings(self, method, schema, key, *value):
        # install_extensions compiles these even when the source has only XML.
        uuid = uninstall.EXTENSIONS.get(schema)
        flags = ['--schemadir', self.plan.extensions/uuid/'schemas'] if uuid else []
        return run('gsettings', *flags, method, schema, key, *value)

    def get(self, schema, key):
        value = self.gsettings('get', schema, key)
        self.settings.setdefault(schema, {}).setdefault(key, value)
        return value

    def set(self, schema, key, value):
        self.get(schema, key)
        self.gsettings('set', schema, key, value)

    def restore_settings(self, *, extensions):
        failures = []
        for schema, values in self.settings.items():
            if (schema in uninstall.EXTENSIONS) != extensions:
                continue
            for key, old in values.items():
                try:
                    if old is None:
                        self.gsettings('reset', schema, key)
                    else:
                        self.gsettings('set', schema, key, old)
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    failures.append(str(error))
        return failures

    def rollback(self):
        # Restore tour choices before removing their compiled schemas. Resume
        # the previous GNOME extension list only once its files are back.
        failures = self.restore_settings(extensions=True)
        for obj, key in self.reset:
            obj.reset(key)
            obj.sync()
        for path, old in reversed(self.paths.items()):
            try:
                if path.is_symlink():
                    links = {self.plan.launcher: self.plan.runtime/'app.py',
                             self.plan.cursor_alias: self.plan.cursor}
                    if path not in links or path.readlink() != links[path]:
                        raise ValueError(f'Symbolic link appeared at {path}')
                    path.unlink()
                elif path.is_dir():
                    if path not in (self.plan.runtime, self.plan.pico, self.plan.cursor,
                                    *(self.plan.extensions/u for u in EXTENSIONS.values())):
                        raise ValueError(f'Directory appeared at {path}')
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
                if old:
                    if old.is_dir():
                        shutil.copytree(old, path, symlinks=True)
                    else:
                        shutil.copy2(old, path)
            except (OSError, ValueError) as error:
                failures.append(str(error))
        failures.extend(self.restore_settings(extensions=False))
        if self.plan.appfile in self.paths:
            try:
                run('update-desktop-database', self.plan.appfile.parent)
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                failures.append(str(error))
        return failures

    def put(self, dest, source):
        self.remember(dest)
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
            try:
                if isinstance(source, bytes):
                    out.write(source)
                else:
                    with source.open('rb') as src:
                        shutil.copyfileobj(src, out)
                out.flush()
                os.fchmod(out.fileno(), 0o700 if dest.name in ('picofetch', uninstall.COMMAND) else 0o600)
                os.replace(out.name, dest)
            finally:
                Path(out.name).unlink(missing_ok=True)
        self.plan.managed[str(dest)] = digest(source)


def install_cursor(plan, tx, progress):
    values = cursor.defaults(plan.home, plan.data)
    if not values:
        return
    progress('Installing Bibata Modern Classic')
    validate(plan.cursor)
    plan.cursor.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Record ownership only after exclusive creation. Never merge with another theme.
    plan.cursor.mkdir(mode=0o700)
    tx.paths[plan.cursor] = None
    cursor.unpack(plan.cursor_files, plan.cursor)
    # libXcursor searches ~/.local/share/icons even with a custom XDG_DATA_HOME.
    # Its fallback ~/.icons also works for native Wayland clients.
    alias = plan.cursor_alias
    if (plan.data != plan.home/'.local/share' and not alias.parent.is_symlink() and
            (not alias.parent.exists() or alias.parent.is_dir())):
        validate(alias)
        alias.parent.mkdir(mode=0o700, exist_ok=True)
        if not alias.exists():
            alias.symlink_to(plan.cursor, target_is_directory=True)
            tx.paths[alias] = None
    for key, value in values.items():
        # Restore inherited defaults on rollback, even for the same numeric size.
        tx.settings.setdefault(cursor.INTERFACE, {})[key] = None
        tx.gsettings('set', cursor.INTERFACE, key, value)


def install_files(plan, tx, tmp):
    # The packaging script creates its CLI symlink under HOME. Keep an existing
    # matching symlink intact and generate the desktop entry for the real XDG path.
    staged = tmp/'runtime'
    run('bash', 'packaging/stage.sh', staged, cwd=FILES)
    for path in (plan.runtime, plan.appfile, plan.icon):
        tx.remember(path, move=True)
    run('bash', 'packaging/install.sh', staged, cwd=FILES,
        env={**os.environ, 'HOME': str(tmp), 'XDG_DATA_HOME': str(plan.data)})
    if not plan.launcher.is_symlink():
        plan.bin.mkdir(mode=0o700, parents=True, exist_ok=True)
        tx.remember(plan.launcher)
        plan.launcher.symlink_to(plan.runtime/'app.py')


def local_settings(root):
    from gi.repository import Gio
    schema = json.loads((root/'metadata.json').read_text())['settings-schema']
    source = Gio.SettingsSchemaSource.new_from_directory(str(root/'schemas'), None, False)
    return Gio.Settings.new_full(source.lookup(schema, False), None, None)


def migrate_shortcuts(plan, tx, enabled):
    """Retain customized bindings only from the exact pre-release companion."""
    for uuid in enabled:
        if not re.fullmatch('[a-z0-9]+-shortcuts@local', uuid):
            continue
        legacy = plan.extensions/uuid
        script = legacy/'extension.js'
        if not script.is_file() or digest(script) not in distro.LEGACY_SHORTCUTS:
            continue
        from gi.repository import Gio

        old = local_settings(legacy)
        new = local_settings(plan.extensions/EXTENSIONS['shortcuts'])
        for suffix in ('close-under-pointer', 'force-quit', 'monitor-shot'):
            key = 'matrix-' + suffix
            value = old.get_user_value(uuid.split('-')[0] + '-' + suffix)
            if value is not None and new.get_user_value(key) is None:
                if not new.set_value(key, value):
                    raise RuntimeError(f'Cannot migrate {key}.')
                tx.reset.append((new, key))
        Gio.Settings.sync()
        return [item for item in enabled if item != uuid]
    return enabled


def install_extensions(plan, tx, progress, edits=()):
    ids = [uuid for key, uuid in EXTENSIONS.items() if key in plan.selected]
    if not ids:
        return
    progress('Installing GNOME extensions')
    plan.extensions.mkdir(mode=0o700, parents=True, exist_ok=True)
    for uuid in ids:
        target = plan.extensions/uuid
        tx.remember(target, move=True)
        shutil.copytree(DESKTOP/uuid, target,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'gschemas.compiled'))
        shutil.copyfile(DESKTOP/'COPYING', target/'COPYING')
        run('glib-compile-schemas', '--strict', target/'schemas')
    if plan.updating:
        return
    # Ubuntu enables its dock in the session mode even on a new profile.
    # Keep the other session extensions and back up both lists for rollback.
    matrix_dock = False
    if 'shell' in plan.selected:
        shell = 'org.gnome.shell.extensions.tubes'
        folder = plan.extensions/EXTENSIONS['shell']
        if (not tx.paths[folder] and (other := distro.active_dock()) and
                local_settings(folder).get_user_value('dock-enabled') is None and
                not any(s == shell and k == 'dock-enabled' for s, k, _, _ in edits)):
            progress(f'Kept {other}. Enable the Matrix dock later in Matrix Settings.')
            tx.set(shell, 'dock-enabled', 'false')
        matrix_dock = tx.gsettings('get', shell, 'dock-enabled') == 'true'
        # The tour is staged until the new schemas exist. Honor an explicit
        # opt-out before changing the session's enabled extension lists.
        for schema, key, _, value in edits:
            if schema == shell and key == 'dock-enabled':
                matrix_dock = value == 'true'
    replace_dock = matrix_dock and distro.dock_present()
    if replace_dock:
        progress('Switching from Ubuntu Dock to the Matrix dock for this account')
    for name in ('disabled-extensions', 'enabled-extensions'):
        before = ast.literal_eval(tx.get('org.gnome.shell', name).removeprefix('@as '))
        if name == 'disabled-extensions':
            after = [item for item in before if item not in ids]
            if replace_dock and distro.UBUNTU_DOCK not in after:
                after.append(distro.UBUNTU_DOCK)
            disabled = set(after)
        else:
            if matrix_dock:
                docks = distro.DOCKS
                for addon in set(before).difference(disabled):
                    if addon in docks:
                        progress(f'Kept {docks[addon]} enabled. To use it alone, switch off Matrix dock in Matrix Settings.')
            kept = migrate_shortcuts(plan, tx, before) if 'shortcuts' in plan.selected else before
            if replace_dock:
                kept = [item for item in kept if item != distro.UBUNTU_DOCK]
            after = kept + [item for item in ids if item not in kept]
        if after != before:
            tx.set('org.gnome.shell', name, repr(after))
    if run('gsettings', 'get', 'org.gnome.shell', 'disable-user-extensions') == 'true':
        progress('User extensions are disabled. Turn them on in Extensions when ready.')
    if 'shell' in plan.selected:
        tx.set('org.gnome.desktop.interface', 'color-scheme', "'prefer-dark'")


def apply_tour(tx, edits, has_worker):
    if not edits:
        return
    from controls import SHELL, SHORTCUTS, WINDOWS, merge_shortcut
    for schema, key, accel, value in edits:
        component = {SHELL: 'shell', SHORTCUTS: 'shortcuts', WINDOWS: 'shortcuts'}[schema]
        if component not in tx.plan.selected:
            continue
        if key == 'quietguard-enabled' and tx.plan.setup_profile != 'full':
            continue
        if schema == SHELL and key.startswith('lyrics-') and key not in (
                'lyrics-enabled', 'lyrics-online', 'lyrics-model') and not has_worker:
            continue
        if accel:
            current = ast.literal_eval(tx.get(schema, key).removeprefix('@as '))
            value = repr(merge_shortcut(current, accel, value))
        tx.set(schema, key, value)


def install(selected: set[str], progress, edits=(), *, profile='full', wallpaper=None) -> str | None:
    plan = Plan(selected, profile=profile)
    if os.geteuid() == 0:
        raise ValueError('Run Matrix Setup as your desktop user, without sudo.')
    uninstall.safe(plan.manifest.parent)
    plan.manifest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with uninstall.exclusive(plan.manifest.parent):
        return _install(plan, progress, edits, wallpaper)


def upgrade(current, progress):
    """Refresh only tools managed by Setup. Leave GNOME preferences alone."""
    if os.geteuid() == 0:
        raise ValueError('Update from your desktop account.')
    plan = Plan({'shell'})
    root = plan.manifest.parent
    uninstall.safe(root)
    if not (root/uninstall.INDEX).is_file():
        raise ValueError('This copy needs Matrix Setup. Run the installer once before updating here.')
    with uninstall.exclusive(root):
        records = uninstall.read_index(root)['files']
        shell = plan.extensions/EXTENSIONS['shell']
        uninstall.safe(plan.tour_profile)
        profile = plan.tour_profile.read_text().strip()
        if profile not in ('full', 'shell') or str(plan.tour_profile) not in records or str(shell) not in records:
            raise ValueError('Unknown installation. Open Matrix Setup to choose your edition.')
        version = json.loads((shell/'metadata.json').read_text())['version-name']
        target = json.loads((DESKTOP/EXTENSIONS['shell']/'metadata.json').read_text())['version-name']
        if version != current or version_number(target) <= version_number(current):
            raise ValueError('Matrix has changed. Reopen Settings to check the installed version.')
        progress('Checking your installed components')
        paths = {
            'shell': shell, 'shortcuts': plan.extensions/EXTENSIONS['shortcuts'], 'timing': plan.pico,
            'wallpaper': plan.data/'backgrounds/Matrix/tubes-d.jxl',
            'gtk': plan.config/'gtk-4.0/matrix.css', 'terminal': plan.bin/'picofetch',
            'files': plan.runtime, 'notes': plan.data/'matrix-apps/notes.py',
            'clock': plan.data/'matrix-apps/clock.py',
        }
        selected = set()
        for name, path in paths.items():
            if profile == 'shell' and name not in SHELL_COMPONENTS:
                continue
            if str(path) not in records or not path.exists():
                continue
            uninstall.safe(path)
            expected = records[str(path)].get('installed')
            if expected != uninstall.fingerprint(path, ignore_app_cache=(name == 'files')):
                raise ValueError(f'Local changes in {path.name}. Back them up and use Matrix Setup to continue.')
            selected.add(name)
        plan = Plan(selected, profile=profile)
        plan.updating = True
        return _install(plan, progress, ())


def version_number(tag):
    if not re.fullmatch(r'v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', tag):
        raise ValueError('Unknown Matrix version.')
    return tuple(map(int, tag[1:].split('.')))


def folder_default_available(record):
    # Check before registering Matrix Files. On minimal GNOME installations
    # it can become the only folder handler as soon as its launcher appears.
    from gi.repository import Gio
    handler = Gio.AppInfo.get_default_for_type('inode/directory', False)
    previous = handler.get_id() if handler else None
    if not previous:
        return False
    if previous != APP + '.desktop':
        return True
    if not record.is_file():
        return False
    snapshot = json.loads(record.read_text())
    return bool(snapshot.get('default') and not snapshot.get('restored'))


def _install(plan, progress, edits, wallpaper=None):
    selected = plan.selected
    errors = plan.prepare()
    if errors:
        raise ValueError('\n'.join(errors))
    if 'defaults' in selected and not folder_default_available(plan.defaults):
        progress('Kept folder preferences unchanged. There is no previous file manager to restore.')
        selected = plan.selected = selected - {'defaults'}
    original = uninstall.Snapshot(plan, DESKTOP, {EXTENSIONS[key] for key in selected & EXTENSIONS.keys()})
    # Setup is additive. Switching profiles never removes existing apps or
    # resets a user's folder handler, terminal or preferences.
    if plan.setup_profile == 'shell' and any(
            str(path) in original.data['files'] and path.exists()
            for path in (plan.runtime, plan.defaults, plan.bin/'picofetch', plan.profile,
                         plan.data/'matrix-apps/notes.py', plan.data/'matrix-apps/clock.py')):
        progress('Kept previously installed extras and their preferences. Shell Only updates the desktop.')
    tx = Transaction(plan)
    if plan.skip_timing:
        progress(distro.timing_message())
    existing_worker = plan.pico.exists()
    try:
        with tempfile.TemporaryDirectory(prefix='matrix-setup-') as temp:
            tmp = Path(temp)
            if 'timing' in selected:
                timing.stage(plan.pico, tx, progress, venv_python=distro.venv_python())
            elif 'shell' in selected and existing_worker:
                # An older managed worker must never remain runnable as a
                # fallback. Keep it in the same reversible backup as upgrades.
                validate(plan.pico)
                if timing.installed_digest(plan.pico) == timing.PREVIOUS_DIGEST:
                    progress('Backing up the previous lyric worker')
                    tx.remember(plan.pico, move=True)
            if 'files' in selected:
                progress('Installing Matrix Files')
                install_files(plan, tx, tmp)
            install_extensions(plan, tx, progress, edits)
            if 'timing' in selected and not existing_worker and not plan.updating:
                shell = local_settings(plan.extensions/EXTENSIONS['shell'])
                if shell.get_user_value('lyrics-local-worker') is None:
                    tx.set('org.gnome.shell.extensions.tubes', 'lyrics-local-worker', 'true')
            apply_tour(tx, edits, (plan.pico/timing.WEIGHTS).is_file() and distro.has_vnni())
            names = {'files': 'folder integration', 'restore': 'the offline uninstaller', 'terminal': 'PicoFetch and Fish', 'gtk': 'GTK theme', 'profile': 'terminal palette',
                     'shell': 'desktop apps and fonts', 'wallpaper': 'wallpaper',
                     'notes': 'Matrix Notes', 'clock': 'Matrix Clock'}
            previous = None
            for dst, (name, src) in plan.changes.items():
                if name != previous:
                    progress('Installing ' + names[name])
                    previous = name
                tx.put(dst, src)
            if plan.cursor_files:
                install_cursor(plan, tx, progress)
            if plan.fastfetch_skipped:
                progress('Kept the existing Fastfetch configuration')
            if any(p.parent == plan.fonts for p in plan.changes) and shutil.which('fc-cache'):
                run('fc-cache', plan.fonts)
            previous_shell = tx.paths.get(plan.extensions/EXTENSIONS['shell'])
            keep_background = previous_shell and (previous_shell/'nightshift').exists() and not wallpaper
            if 'wallpaper' in selected and not plan.updating and not keep_background:
                uri = (plan.data/'backgrounds/Matrix/tubes-d.jxl').as_uri()
                if wallpaper:
                    art = plan.extensions/EXTENSIONS['shell']/'nightshift'
                    if ('shell' not in selected or not re.fullmatch(r'[0-9]{2}-(2160|2400)\.png', wallpaper)
                            or not (art/wallpaper).is_file()):
                        raise ValueError('Invalid Nightshift wallpaper')
                    uri = (art/wallpaper).as_uri()
                    tx.set('org.gnome.shell.extensions.tubes', 'wallpaper-cycle', '(0, 0)')
                for key in ('picture-uri', 'picture-uri-dark'):
                    tx.set('org.gnome.desktop.background', key, repr(uri))
                tx.set('org.gnome.desktop.background', 'picture-options', "'zoom'")
            if 'defaults' in selected:
                progress('Applying folder preferences')
                tx.get('org.gnome.shell', 'favorite-apps')
                tx.get('org.gnome.settings-daemon.plugins.media-keys', 'home')
                for path in (plan.defaults, plan.config/'mimeapps.list', plan.data/'applications/mimeapps.list'):
                    tx.remember(path)
                run('/usr/bin/python3', '-IB', FILES/'packaging/defaults.py', 'apply')
            if 'profile' in selected:
                progress('Setting up the Ptyxis profile')
                existing = tx.get('org.gnome.Ptyxis', 'default-profile-uuid')
                if not plan.profile.exists() or ast.literal_eval(existing) != json.loads(plan.profile.read_text())['uuid']:
                    for key in ('font-name', 'use-system-font', 'interface-style', 'cursor-shape', 'audible-bell',
                                'visual-bell', 'window-size', 'default-columns', 'default-rows', 'profile-uuids'):
                        tx.get('org.gnome.Ptyxis', key)
                    tx.remember(plan.profile)
                    run('/usr/bin/python3', '-EBs', TERMINAL/'profile.py')
            if plan.changes:
                tx.remember(plan.manifest)
                plan.manifest.write_text(json.dumps(plan.managed, indent=2))
        tx.save()
        original.commit(tx)
    except Exception as error:
        failures = tx.rollback()
        if failures:
            raise RuntimeError(f'{error}\nIncomplete rollback. Check {tx.backup}.\n' + '\n'.join(failures)) from error
        raise RuntimeError(f'{error}\nPrevious files and preferences restored.') from error
    return str(tx.backup)
