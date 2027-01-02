// gjs -m desktop/test_launcher_search.js
import GLib from 'gi://GLib';
import {folderMatches, folderResults, norm, rank} from './tubes@local/launcherSearch.js';

const app = (id, name, tags = '') => ({
    name: norm(name), key: norm([id, name, tags].join(' ')),
    app: {get_id: () => id, get_app_info: () => ({get_name: () => name})},
});
const files = app('io.local.MatrixFiles.desktop', 'Matrix Files', 'folders');
const nautilus = app('org.gnome.Nautilus.desktop', 'Files');
const search = (items, query) => {
    const term = norm(query.trim());
    const score = item => rank(item, term, term.split(/\s+/));
    return items.filter(item => score(item) < 3).sort((a, b) => score(a) - score(b));
};
function check(ok, message) {
    if (!ok) throw new Error(message);
}

for (const query of ['fi', 'FIL', 'File', ' files ', 'File Manager', 'file explorer', 'explorer']) {
    check(search([nautilus, files], query)[0] === files, query);
}
check(search([nautilus, files], 'files')[1] === nautilus, 'keep the native file manager');
check(search([nautilus, files], 'nautilus')[0] === nautilus, 'explicit app');
check(search([nautilus], 'files')[0] === nautilus, 'no synthetic app on Shell Only');
check(search([nautilus, files], '')[0] === nautilus, 'keep grid and pin order');
check(search([{...nautilus, win:{}}, {...files, win:{}}], 'files')[0].win &&
    rank({...files, win:{}}, 'files', ['files']) === 1, 'window titles stay literal');

const dirs = GLib.UserDirectory;
const lookup = key => ({
    [dirs.DIRECTORY_DOWNLOAD]: '/sample/My Downloads',
    [dirs.DIRECTORY_DOCUMENTS]: '/sample/Docs',
    [dirs.DIRECTORY_PICTURES]: '/sample/Docs',
    [dirs.DIRECTORY_DESKTOP]: '/sample',
    [dirs.DIRECTORY_MUSIC]: 'relative',
})[key];
const places = term => folderMatches(term, lookup, '/sample');
check(places('folders').map(item => item.title).join() === 'Downloads,Documents', 'skip disabled and duplicate places');
check(places('files d').length === 2 && places('folders do').length === 2, 'folder prefixes');
check(places('downloads')[0].path === '/sample/My Downloads', 'configured directory');
for (const term of ['files', '', 'd', 'files /tmp', 'files ..', 'folders ../../docs', 'folder x;date'])
    check(!places(term).length, term);
check(places('screenshots')[0].path.startsWith('/sample/Docs/'), 'screenshots under Pictures');
check(places('folders scr')[0].symbol === 'folder-pictures-symbolic', 'screenshots prefix');
check(!places('screenshot').length, 'singular reserved for selection UI');
const docs = app('org.example.Docs.desktop', 'Documents');
const results = term => folderResults([docs, files], [docs, files], term, lookup);
check(results('documents')[0] === docs, 'preserve literal app matches');
check(results('files doc')[0].handler.get_name() === 'Matrix Files', 'use installed Matrix Files');
check(!results('folders zz').length && results('folders doc').length === 1, 'picker contains only folders');
print('Launcher order, folder shortcuts, explicit app names and missing locations passed');
