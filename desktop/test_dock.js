// gjs -m desktop/test_dock.js. No Shell, real usage history or settings writes.
import {DockApps} from './tubes@local/dock.js';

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
