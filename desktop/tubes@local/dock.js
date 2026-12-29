import Gio from 'gi://Gio';

// Resolve starter pins through the desktop's handlers. Once the user edits
// them, even an empty list belongs to the user. Never rewrite GNOME's dash.
const defaults = {
    '@browser': () => [Gio.AppInfo.get_default_for_uri_scheme('https')?.get_id(),
        'org.mozilla.firefox.desktop', 'firefox.desktop', 'firefox_firefox.desktop',
        'brave-browser.desktop', 'org.chromium.Chromium.desktop'],
    '@files': () => [Gio.AppInfo.get_default_for_type('inode/directory', false)?.get_id(),
        'io.local.MatrixFiles.desktop', 'org.gnome.Nautilus.desktop'],
};

function visible(app) {
    return !!app?.get_app_info()?.should_show();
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
