import Clutter from 'gi://Clutter';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {led} from './display.js';

// Local actions only. The text in the search field never becomes a command.
const tools = [
    ['calculator', 'Calculate', 'Quick calculator', 'calculator math percent ='],
    ['units', 'Convert', 'Unit converter', 'units temperature mass speed'],
    ['system', 'System', 'System monitor', 'monitor cpu gpu memory ram temperature'],
    ['timer', 'Focus timer', 'Open the focus timer', 'pomodoro clock countdown'],
    ['mail', 'Inbox', 'Notification inbox', 'messages history'],
    ['calendar', 'Calendar', 'Open the calendar', 'date month week'],
    ['music', 'Player', 'Media controls', 'music audio'],
    ['lyrics', 'Lyrics', 'Open the lyric reader', 'song words'],
    ['quiet', 'Quiet mode', 'Turn on Do Not Disturb', 'notifications silence dnd'],
    ['quick', 'Controls', 'Quick Settings', 'wireless wifi volume sound brightness bluetooth'],
    ['settings', 'Settings', 'Matrix Settings', 'preferences configuration'],
    ['visitors', 'Visitors', 'Meet the little visitors', 'koi orbit cat surprises'],
];
const friends = [
    ['cat', 'Cat', 'Pet the cat', 'Pet'],
    ['koi', 'Koi', 'Feed the koi', 'Feed'],
    ['orbit', 'Orbit', 'Launch a satellite', 'Launch'],
];

export function getTools(owner, visitors = false) {
    const list = visitors ? friends : tools;
    return list.filter(([symbol]) => {
        if (symbol === 'lyrics') return owner.drawer.lyricsEnabled;
        if (symbol === 'quiet') return owner.feedback.settings.is_writable('show-banners');
        return true;
    }).map(([symbol, title, detail, tags]) => {
        const active = symbol === 'quiet' && owner.feedback.quiet;
        if (active) detail = 'Allow notifications';
        const name = title.toLowerCase();
        return {symbol, title, name, detail, active, visitor: visitors,
            key: [name, symbol, detail, tags].join(' ').toLowerCase(),
            action: visitors ? tags : symbol === 'quiet' ? (active ? 'Allow' : 'Mute') : 'Open'};
    });
}

export function runTool(owner, symbol) {
    const drawer = owner.drawer;
    switch (symbol) {
    case 'quiet':
        owner.feedback.toggleQuiet();
        return;
    case 'calendar':
        drawer.calendar();
        return;
    case 'settings':
        owner.openPreferences();
        return;
    case 'quick':
        Main.panel.statusArea.quickSettings.menu.open();
        return;
    case 'lyrics':
    case 'music':
        if (!owner.player.selected) {
            Main.notify('Media controls', 'Start playing a song first.');
            return;
        }
        break;
    }
    if (symbol === 'lyrics') drawer.lyrics.enter();
    else {
        const page = {system: 'monitor', timer: 'focus', mail: 'inbox', music: 'media'}[symbol];
        if (!page) return;
        drawer.select(page);
        if (drawer.opened && !drawer.pinned) drawer.togglePin();
    }
    if (!drawer.opened)
        Main.notify('Matrix', 'Leave full screen or close the open menu to use the island.');
}

// Small hand-drawn masks share the visual weight of the island controls.
const masks = {
    calculator: [0, 133, 450, 133, 0, 7, 448, 7, 0],
    units: [0, 4, 254, 4, 0, 64, 254, 64, 0],
    calendar: [68, 511, 257, 511, 257, 341, 257, 337, 511],
    quick: [0, 56, 343, 56, 0, 14, 469, 14, 0],
    settings: [16, 186, 108, 198, 403, 198, 108, 186, 16],
    visitors: [0, 40, 40, 130, 146, 56, 124, 108, 0],
    cat: [257, 387, 381, 257, 325, 16, 381, 130, 124],
    koi: [0, 0, 270, 447, 507, 447, 270, 0, 0],
    orbit: [0, 29, 34, 71, 124, 452, 136, 368, 0],
};

export function toolIcon(item) {
    const rows = masks[item.symbol];
    if (!rows) return led(item.symbol, 30, item.active);
    const node = new St.DrawingArea({x_align: Clutter.ActorAlign.CENTER,
        y_align: Clutter.ActorAlign.CENTER, style: 'width: 32px; height: 32px;'});
    node.connect('repaint', () => {
        const cr = node.get_context();
        try {
            const pitch = Math.min(...node.get_surface_size()) / rows.length;
            cr.setSourceRGB(.97, .96, .93);
            rows.forEach((bits, y) => {
                for (let x = 0; x < rows.length; x++) {
                    if (bits & (1 << (rows.length - 1 - x)))
                        cr.rectangle((x + .11) * pitch, (y + .11) * pitch, .78 * pitch, .78 * pitch);
                }
            });
            cr.fill();
        } finally {
            cr.$dispose();
        }
    });
    return node;
}
