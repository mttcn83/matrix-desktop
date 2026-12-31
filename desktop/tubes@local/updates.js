import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const repository = 'mttcn83/matrix-desktop';
export const releases = 'https://github.com/' + repository + '/releases/latest';

export function localBuild() {
    const file = Gio.File.new_for_uri(import.meta.url).get_parent().get_child('metadata.json');
    const [, contents] = file.load_contents(null);
    return JSON.parse(new TextDecoder().decode(contents));
}

export function describeBuild(build, running) {
    if (!running) return 'Could not read the running Shell version.';
    if (running.state !== 1) return 'The extension is inactive. Check GNOME Extensions.';
    if (running.version !== build.version)
        return 'Shell is running build ' + running.version + '. Sign out and back in to load build ' + build.version + '.';
    return 'Build ' + build.version + ' is active in GNOME Shell.';
}

// The numeric tag stays suitable for GitHub, installers and update comparisons.
// GNOME's extension revision advances independently of the Matrix minor series.
export function releaseLabel(build, tag=build['version-name']) {
    const series = parts(tag).slice(0, 2).join('.');
    const name = build['matrix-codenames']?.[series];
    const version=tag.replace(/^rolling-/, '');
    return name ? version+' · '+name : version;
}

export function runningBuild(id, cancel) {
    return new Promise((resolve, reject) => {
        Gio.DBus.session.call('org.gnome.Shell.Extensions', '/org/gnome/Shell/Extensions',
            'org.gnome.Shell.Extensions', 'GetExtensionInfo', new GLib.Variant('(s)', [id]),
            new GLib.VariantType('(a{sv})'), Gio.DBusCallFlags.NONE, 3000, cancel, (bus, result) => {
                try {
                    const [info] = bus.call_finish(result).deepUnpack();
                    resolve({state: info.state?.unpack(), version: info.version?.unpack()});
                } catch (e) {
                    reject(e);
                }
            });
    });
}

function parts(tag) {
    const match = /^(?:rolling-)?v(\d{1,6})\.(\d{1,6})\.(\d{1,6})$/.exec(tag);
    if (!match) throw Error('Unknown release format');
    return match.slice(1).map(Number);
}

export function newerVersion(current, tag) {
    // The historical pre-reset tags predate the rolling channel.
    if (tag === 'v1.0.0' || tag === 'v1.1.0') return null;
    const installed = parts(current), latest = parts(tag);
    for (let i = 0; i < latest.length; i++) {
        if (latest[i] > installed[i]) return 'v' + latest.join('.');
        if (latest[i] < installed[i]) break;
    }
    return null;
}

// This is the sole network call, made on an explicit press in Settings.
export async function latestTag(cancel) {
    const {default: Soup} = await import('gi://Soup?version=3.0');
    const session = new Soup.Session({timeout: 10, user_agent: 'Matrix-Desktop-Update-Check'});
    const message = Soup.Message.new('GET', 'https://api.github.com/repos/' + repository + '/releases/latest');
    const response = await new Promise((resolve, reject) => {
        session.send_and_read_async(message, GLib.PRIORITY_DEFAULT, cancel, (source, result) => {
            try { resolve(source.send_and_read_finish(result)); }
            catch (e) { reject(e); }
        });
    });
    if (message.status_code !== 200) throw Error('Release check failed');
    const data = JSON.parse(new TextDecoder().decode(response.get_data()));
    if (data.draft || data.prerelease || typeof data.tag_name !== 'string') throw Error('No stable release');
    return data.tag_name;
}
