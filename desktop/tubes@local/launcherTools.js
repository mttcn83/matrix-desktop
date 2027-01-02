import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {led} from './display.js';
import {focusMinutes} from './calculator.js';

// Local actions only. The text in the search field never becomes a command.
const tools = [
    ['calculator', 'Calculate', 'Quick calculator', 'calculator math percent ='],
    ['units', 'Convert', 'Unit converter', 'units temperature mass speed'],
    ['system', 'System', 'System monitor', 'monitor cpu gpu memory ram temperature'],
    ['timer', 'Focus timer', 'Open timer or type “timer 15m”', 'pomodoro clock countdown'],
    ['mail', 'Inbox', 'Notification inbox', 'messages history'],
    ['calendar', 'Calendar', 'Open the calendar', 'date month week'],
    ['music', 'Player', 'Media controls', 'music audio'],
    ['lyrics', 'Lyrics', 'Open the lyric reader', 'song words'],
    ['quiet', 'Quiet mode', 'Turn on Do Not Disturb', 'notifications silence dnd'],
    ['quick', 'Controls', 'Quick Settings', 'wireless wifi volume sound brightness bluetooth'],
    ['settings', 'Settings', 'Matrix Settings', 'preferences configuration'],
    ['world', 'World time', 'Type “time Tokyo” or “time 9am London to NYC”', 'clock timezone cities'],
    ['screenshot', 'Screenshot', 'Select a screen, window or area', 'capture screen snip'],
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
        if (symbol === 'screenshot') return owner.feedback.capture.allowed();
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

// A typed duration is a preview. Only activation changes the island timer.
export function focusTools(drawer, term) {
    const match = /^(?:timer|focus)(?:\s+(.+))?$/.exec(term);
    if (!match) return null;
    const arg = match[1] === 'stop' ? 'cancel' : (match[1] ?? '');
    const open = {symbol: 'timer', title: 'Focus timer', action: 'Open',
        detail: 'Open timer or type “timer 15m”'};
    const minutes = focusMinutes(arg);
    const request = ['pause', 'resume', 'cancel'].includes(arg);
    if (arg && !minutes && !request && !/^\d/.test(arg)) return null;
    if (arg && !minutes && !request)
        return [{...open, detail: 'Use 1–120 whole minutes'}];
    if (drawer.remaining || drawer.deadline) {
        const running = !!drawer.deadline;
        const toggle = running ? 'Pause' : 'Resume';
        const controls = [
            {symbol: running ? 'pause' : 'play', title: toggle, action: toggle, liveTimer: true,
                timerVerb: toggle.toLowerCase(), detail: toggle + ' focus timer'},
            {symbol: 'stop', title: 'Cancel', action: 'Cancel', liveTimer: true,
                timerVerb: 'cancel', detail: 'Cancel focus timer'},
        ];
        const control = controls.find(item => item.timerVerb === arg);
        if (control) return [control];
        open.liveTimer = true;
        open.detail = running ? (minutes ? 'Focus timer already running' : 'Focus timer') : 'Timer paused';
        return [open, ...controls];
    }
    if (request) return [{...open, detail: 'No active focus timer', action: 'Presets', presets: true}];
    const canStart = n => drawer.clock.is_writable('timer-minutes') || n === drawer.clock.get_int('timer-minutes');
    const start = n => ({symbol: 'timer', title: n + ' min', detail: 'Set and start a ' + n + ' min focus timer',
        action: 'Start', timerVerb: 'start', minutes: n});
    if (minutes) return canStart(minutes) ? [start(minutes)] : [{...open, detail: 'Timer length is locked'}];
    return [open, ...[5, 15, 25, 50].filter(canStart).map(start)];
}

export function runFocus(drawer, item) {
    // A timer can expire while the launcher is open. Never turn a stale
    // pause or resume into a fresh countdown, or overwrite a running one.
    const {timerVerb, minutes} = item;
    if (drawer.deadline && drawer.deadline <= GLib.get_monotonic_time()) {
        drawer.updateTimer();
        return false;
    }
    if (timerVerb === 'start') {
        if (drawer.deadline || drawer.remaining) return false;
        if (drawer.clock.get_int('timer-minutes') !== minutes &&
            !drawer.clock.set_int('timer-minutes', minutes)) return false;
        drawer.toggleTimer();
    } else if (timerVerb === 'cancel' && (drawer.deadline || drawer.remaining)) {
        drawer.stopTimer();
    } else if ((timerVerb === 'pause' && drawer.deadline) ||
        (timerVerb === 'resume' && !drawer.deadline && drawer.remaining)) {
        drawer.toggleTimer();
    } else return false;
    return true;
}

export function runTool(owner, symbol) {
    const drawer = owner.drawer;
    switch (symbol) {
    case 'quiet':
        owner.feedback.toggleQuiet();
        return;
    case 'screenshot':
        if (owner.feedback.capture.allowed())
            Main.screenshotUI.open().catch(error => Main.notifyError('Screenshot unavailable', error.message));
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
    world: [56, 198, 325, 325, 511, 325, 325, 198, 56],
    screenshot: [0, 56, 511, 257, 313, 297, 313, 257, 511],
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
    if (item.minutes) return timerDial(item.minutes);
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

// One turn per hour. The hand and lit dots distinguish the presets
// before reading a label, without another clock or animation source.
function timerDial(minutes) {
    const node = new St.DrawingArea({x_align: Clutter.ActorAlign.CENTER,
        y_align: Clutter.ActorAlign.CENTER, style: 'width: 36px; height: 36px;'});
    node.connect('repaint', () => {
        const cr = node.get_context();
        try {
            const [w, h] = node.get_surface_size();
            cr.translate(w / 2, h / 2);
            cr.scale(w / 36, h / 36);
            const dot = (angle, distance, radius) => {
                cr.arc(Math.sin(angle) * distance, -Math.cos(angle) * distance, radius, 0, 2 * Math.PI);
                cr.fill();
            };
            const step = Math.PI / 30;
            for (let i = 0; i < 60; i += 3) {
                cr.setSourceRGBA(.97, .96, .93, i < minutes ? 1 : .34);
                dot(i * step, 15, i % 15 ? 1.2 : 1.65);
            }
            cr.setSourceRGB(1, .28, .24);
            for (let r = 0; r <= 12; r += 4) dot(minutes * step, r, r ? 1.35 : 2);
        } finally {
            cr.$dispose();
        }
    });
    return node;
}
