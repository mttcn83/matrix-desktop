import GLib from 'gi://GLib';
import Gio from 'gi://Gio';

export function appTitle(app) {
    const name = app.get_name();
    return app.get_id().toLowerCase() === 'galculator.desktop' && /^galculator$/i.test(name)
        ? 'Calculator' : name;
}

// GNOME can omit attached confirmation dialogs from the taskbar. Treat
// those as part of their parent app, while leaving panels and desktop
// icon surfaces out of overlap tests.
export function canCoverDock(win) {
    return !win.skip_taskbar || win.is_attached_dialog();
}

// Use the resting dock rectangle, never its animated position. A window
// spanning two displays may cover the dock even if its center is elsewhere.
export function dockObstructed(mode, windows, monitor, bounds, focus, appFor) {
    if (mode === 'always') return false;
    if (mode === 'edge') return true;
    const app = win => appFor(win.get_transient_for() ?? win);
    const focusedApp = mode === 'focused' && focus && app(focus);
    return windows.some(win => {
        if (!canCoverDock(win) || win.minimized || !win.showing_on_its_workspace()) return false;
        if (mode === 'desktop') return win.get_monitor() === monitor.index;
        if (mode === 'maximized')
            return win.get_monitor() === monitor.index && win.maximized_horizontally && win.maximized_vertically;
        const r = win.get_frame_rect();
        if (r.x >= bounds.x + bounds.width || r.x + r.width <= bounds.x ||
            r.y >= bounds.y + bounds.height || r.y + r.height <= bounds.y) return false;
        return mode !== 'focused' || win === focus || (focusedApp && app(win) === focusedApp);
    });
}

// A pressure barrier must never block travel to a display below the primary.
export function exposedEdges(x, width, bottom, monitors) {
    let spans = [[x, x + width]];
    for (const m of monitors) {
        if (m.y !== bottom) continue;
        spans = spans.flatMap(([left, right]) => [
            [left, Math.min(right, m.x)],
            [Math.max(left, m.x + m.width), right],
        ]).filter(([left, right]) => right > left);
    }
    return spans;
}

// Resolve starter pins through the desktop's handlers. Once the user edits
// them, even an empty list belongs to the user. Never rewrite GNOME's dash.
const defaults = {
    '@browser': () => [Gio.AppInfo.get_default_for_uri_scheme('https')?.get_id(),
        'org.mozilla.firefox.desktop', 'firefox.desktop', 'firefox_firefox.desktop',
        'brave-browser.desktop', 'org.chromium.Chromium.desktop'],
    '@files': () => [Gio.AppInfo.get_default_for_type('inode/directory', false)?.get_id(),
        'io.local.MatrixFiles.desktop', 'org.gnome.Nautilus.desktop'],
};

// The interpreter can still be installed when an optional app has gone.
// Only inspect Matrix's own script launchers, never arbitrary Exec arguments.
const scripts = new Set(['io.local.MatrixFiles.desktop','local.matrix.Pad.desktop',
    ...['Clock','Notes','Settings','Tour'].map(name=>'io.github.mttcn83.Matrix'+name+'.desktop')]);

export function launchable(info) {
    if (!info?.should_show()) return false;
    if (!scripts.has(info.get_id?.())) return true;
    try {
        const [,argv] = GLib.shell_parse_argv(info.get_commandline() || '');
        if (!/^(python3|gjs)$/.test(GLib.path_get_basename(argv[0]))) return true;
        const script = argv.slice(1).find(arg=>!arg.startsWith('-'));
        return !!script && GLib.path_is_absolute(script) && GLib.file_test(script,GLib.FileTest.IS_REGULAR);
    } catch { return false; }
}

function visible(app) {
    return launchable(app?.get_app_info());
}

export class DockApps {
    constructor(settings, system, usage) {
        this.settings = settings;
        this.system = system;
        this.usage = usage;
        this.privacy = new Gio.Settings({schema_id: 'org.gnome.desktop.privacy'});
    }

    pinIds() {
        const ids = new Set();
        for (const id of this.settings.get_strv('dock-pins')) {
            if (Object.hasOwn(defaults, id)) {
                const match = defaults[id]().find(key => key && visible(this.system.lookup_app(key)));
                if (match) ids.add(match);
            } else {
                ids.add(id);
            }
        }
        return ids;
    }

    pins() {
        return [...this.pinIds()].map(id => this.system.lookup_app(id)).filter(visible);
    }

    setPinned(app, pinned) {
        const id = app.get_id();
        const pins = this.pinIds();
        const excluded = new Set(this.settings.get_strv('dock-excluded'));
        if (pinned) {
            pins.add(id);
            excluded.delete(id);
        } else {
            // An unpinned app must not pop right back in as a suggestion.
            pins.delete(id);
            excluded.add(id);
        }
        this.settings.set_strv('dock-excluded', [...excluded]);
        this.settings.set_strv('dock-pins', [...pins]);
    }

    list(limit) {
        const pins = this.pins();
        const result = new Map();
        const skip = new Set(this.settings.get_strv('dock-excluded'));
        const add = (app, max) => {
            if (result.size >= max || !app) return;
            const id = app.get_id();
            if (!skip.has(id) && !result.has(id) && visible(app)) result.set(id, app);
        };
        for (const app of pins) add(app, limit);
        // The Shell can still return old scores when history is disabled.
        // Consult its existing ranking only when the privacy setting permits it.
        const slots = Math.min(8, limit);
        if (this.privacy.get_boolean('remember-app-usage') && result.size < slots) {
            for (const app of this.usage.get_most_used()) {
                add(app, slots);
                if (result.size >= slots) break;
            }
        }
        for (const app of this.system.get_running()) add(app, limit);
        return [...result.values()];
    }
}
