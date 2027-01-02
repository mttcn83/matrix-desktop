// gjs -m desktop/test_dock.js. No Shell, real usage history or settings writes.
import {appTitle, launchable, DockApps, dockObstructed, exposedEdges} from './tubes@local/dock.js';

const values = new Map([['dock-pins', ['A', 'B']], ['dock-excluded', []]]);
const settings = {
    get_strv: key => [...values.get(key)],
    set_strv: (key, ids) => values.set(key, [...ids]),
};
const apps = new Map();
for (const key of 'ABCDEFGHIJKLM') {
    apps.set(key, {
        get_id: () => key,
        get_app_info: () => key === 'K' ? null : {should_show: () => key !== 'J'},
    });
}
const app = id => apps.get(id);
let running = [], ranking = [], remember = true;
const dock = new DockApps(settings, {
    lookup_app: app,
    get_running: () => running.map(app),
}, {
    get_most_used: () => {
        if (!remember) throw new Error('Read usage when disabled');
        return ranking.map(app);
    },
});
dock.privacy = {get_boolean: key => key === 'remember-app-usage' && remember};
function check(expected, limit=20) {
    const ids = dock.list(limit).map(item => item.get_id()).join('');
    if (ids !== expected) throw new Error('Expected '+expected+', got '+ids);
}
check('AB'); // Fresh profile
ranking = [...'JKKDBAZDCFEGHI'];
check('ABDCFEGH'); // No hidden, missing or duplicate entries
check('A', 1);
running = [...'DILJ'];
check('ABDCFEGHIL');
check('ABDC', 4);
dock.setPinned(app('A'), false);
check('BDCFEGHIL');
dock.setPinned(app('D'), false);
check('BCFEGHIL'); // Also exclude unpinned running apps
dock.setPinned(app('C'), true);
ranking = [...'DAFCE'];
check('BCFEIL');
dock.setPinned(app('A'), true);
check('BCAFEIL');
remember = false;
check('BCAIL');
for (const pin of dock.pins()) dock.setPinned(pin, false);
check('IL');
running = [];
check('');
remember = true;
check('FE');
ranking.reverse();
check('EF');
print('Dock ranking, pin persistence, exclusions, privacy and limits passed');

const monitor = {index: 1};
const rect = {x: 520, y: 684, width: 326, height: 72};
const focus = {app: 'editor', get_transient_for: () => null};
const window = (overrides = {}) => ({
    app: 'browser', get_monitor: () => 1, showing_on_its_workspace: () => true,
    get_transient_for: () => null, is_attached_dialog: () => false,
    get_frame_rect: () => ({x: 520, y: 600, width: 500, height: 85}), ...overrides,
});
function dodge(mode, windows, expected, focused = focus) {
    const observed = dockObstructed(mode, windows, monitor, rect, focused, win => win.app);
    if (observed !== expected) throw new Error(mode + ' should obstruct ' + expected);
}
const distant = window({get_frame_rect: () => ({x: 200, y: 500, width: 320, height: 256})});
const crossing = window({get_monitor: () => 0});
dodge('all', [distant], false); // Touching the side does not obstruct.
dodge('desktop', [distant], true);
dodge('desktop', [crossing], false);
dodge('all', [crossing], true);
dodge('focused', [window()], false);
dodge('focused', [window({app: focus.app})], true);
dodge('focused', [window({app: null})], false, null);
const dialog = window({skip_taskbar: true, app: null, is_attached_dialog: () => true,
    get_transient_for: () => focus});
dodge('all', [dialog], true);
dodge('focused', [dialog], true);
dodge('focused', [dialog], false, window());
dodge('focused', [window({app: focus.app})], true, dialog);
dodge('maximized', [window({maximized_vertically: true})], false);
dodge('maximized', [window({maximized_vertically: true, maximized_horizontally: true})], true);
dodge('all', [window({minimized: true}), window({skip_taskbar: true}),
    window({showing_on_its_workspace: () => false})], false);
dodge('always', [window()], false);
dodge('edge', [], true);
const below = [{x: 520, y: 768, width: 60}, {x: 650, y: 768, width: 20}];
if (JSON.stringify(exposedEdges(520,326,768,below)) !== '[[580,650],[670,846]]' ||
    exposedEdges(540,30,768,below).length ||
    JSON.stringify(exposedEdges(520,326,780,below)) !== '[[520,846]]')
    throw new Error('Pressure must not obstruct travel between displays');
print('Dock visibility policies and monitor boundaries passed');

const matrix = script => ({
    get_id: () => 'io.local.MatrixFiles.desktop',
    should_show: () => true,
    get_commandline: () => '/usr/bin/python3 -IB "' + script + '" -- %U',
});
if (!launchable(matrix('/usr/bin/python3')) || launchable(matrix('/dev/null/missing.py')))
    throw new Error('Stale Matrix launcher was included or an installed app was dropped');

for (const [id, name, expected] of [
    ['galculator.desktop', 'Galculator', 'Calculator'],
    ['galculator.desktop', 'Rechner', 'Rechner'],
    ['other.desktop', 'Galculator', 'Galculator'],
]) {
    if (appTitle({get_id: () => id, get_name: () => name}) !== expected)
        throw new Error('Incorrect app title for ' + id);
}
