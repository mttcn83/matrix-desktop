import {dgettext} from 'gettext';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const MATRIX_FILES = 'io.local.MatrixFiles.desktop';
export const norm = s => (s ?? '').normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();

// Only an installed, visible Files app can win a file-manager query. Do not
// reorder the unfiltered grid, window titles or unrelated keyword matches.
const fileNames = new Set(['fi', 'fil', 'file', 'files', 'file manager', 'file explorer', 'explorer']);
export function rank(item, term, words) {
    if (!term) return 0;
    if (!item.win && fileNames.has(term) && item.app?.get_id() === MATRIX_FILES) return -1;
    if (item.name.startsWith(term)) return 0;
    if (item.name.includes(term)) return 1;
    if (words.every(word => item.key.includes(word))) return 2;
    return 3;
}

const places = [
    ['Downloads', 'DOWNLOAD', 'folder-download'],
    ['Documents', 'DOCUMENTS', 'folder-documents'],
    ['Desktop', 'DESKTOP', 'computer'],
    ['Music', 'MUSIC', 'folder-music'],
    ['Pictures', 'PICTURES', 'folder-pictures'],
    ['Videos', 'VIDEOS', 'folder-videos'],
];

// Only offer configured XDG places. Disabled entries point to Home. Never
// enumerate a folder, interpret typed paths or run user input as a command.
export function folderMatches(term, directory = GLib.get_user_special_dir, home = GLib.get_home_dir()) {
    if (!term) return [];
    const match = /^(?:folders?|files?)(?:\s+(.+))?$/.exec(term);
    if (match && !match[1] && term !== 'folders') return [];
    const prefix = match ? match[1] ?? '' : term;
    const seen = new Set([home]);
    const items = [];
    for (const [title, key, icon] of places) {
        const name = title.toLowerCase();
        if (!(match ? name.startsWith(prefix) : name === prefix)) continue;
        const path = directory(GLib.UserDirectory['DIRECTORY_' + key]);
        if (!path || !GLib.path_is_absolute(path) || seen.has(path)) continue;
        seen.add(path);
        items.push({title, name, path, symbol: icon + '-symbolic'});
    }
    // Follow GNOME Shell's translated screenshot directory. Resolve it
    // only on explicit requests, without a synchronous filesystem probe.
    if (term === 'screenshots' || (match && prefix && 'screenshots'.startsWith(prefix))) {
        const pictures = directory(GLib.UserDirectory.DIRECTORY_PICTURES) || home;
        if (GLib.path_is_absolute(pictures)) {
            const path = GLib.build_filenamev([pictures, dgettext('gnome-shell', 'Screenshots')]);
            if (!seen.has(path))
                items.push({title:'Screenshots', name:'screenshots', path, symbol:'folder-pictures-symbolic'});
        }
    }
    return items;
}

export const folderMode = term => /^folders(?:\s|$)/.test(term);

// Plain app searches retain exact matches (e.g. Music). The folder picker
// has only locations, including when there is no match for the typed prefix.
export function folderResults(items, apps, term, directory) {
    const picker = folderMode(term);
    const places = folderMatches(term, directory);
    if (!places.length) return picker ? [] : items;
    const handler = apps.find(item => item.app.get_id() === MATRIX_FILES)?.app.get_app_info()
        ?? Gio.AppInfo.get_default_for_type('inode/directory', false);
    if (!handler) return picker ? [] : items;
    for (const place of places) {
        place.handler = handler;
        place.detail = place.title + ' in ' + handler.get_name();
    }
    if (picker) return places;
    return items.some(item => item.name === term) ? [...items, ...places] : [...places, ...items];
}
