import {appTitle, launchable} from './dock.js';
import {folderMode, folderResults, norm, rank} from './launcherSearch.js';
import Gio from 'gi://Gio';
import {allowLauncherKeys} from './capture.js';
import {worldTime} from './worldTime.js';
import {calculate} from './calculator.js';
import {focusTools, getTools, runFocus, runTool, toolIcon} from './launcherTools.js';
import {scene} from './visitors.js';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const center = Clutter.ActorAlign.CENTER;
const vertical = Clutter.Orientation.VERTICAL;
const modes = ['APPS', 'PINNED', 'WINDOWS', 'TOOLS'];
const toolsMode = 3;
const tileWidth = 116;
const tileHeight = 108;
const glide = Clutter.AnimationMode.EASE_OUT_CUBIC;
function ramp(value, start, end) {
    const t = Math.clamp((value - start) / (end - start), 0, 1);
    return t * t * (3 - 2 * t);
}
// Only compact display titles in the grid. Retain the desktop entry's full
// name in the detail row, for type-to-search and for assistive technology.
const compactTitles = new Map([
    ['Disk Usage Analyzer', 'Disk Usage'],
    ['Fedora Media Writer', 'Media Writer'],
    ['Document Scanner', 'Scanner'],
    ['Document Viewer', 'PDF Viewer'],
    ['NVIDIA X Server Settings', 'NVIDIA'],
    ['Parental Controls', 'Family'],
    ['Brave Web Browser', 'Brave'],
]);

function dottedRing(lens = false) {
    const area = new St.DrawingArea({style_class: lens ? 'tl-lens' : 'tl-orbit',
        x_align: center, y_align: center});
    area.connect('repaint', actor => {
        const ctx = actor.get_context();
        const [width, height] = actor.get_surface_size();
        const scale = Math.min(width, height) / (lens ? 28 : 68);
        ctx.scale(scale, scale);
        const count = lens ? 14 : 30;
        const origin = lens ? 11 : 34;
        const radius = lens ? 8.5 : 32;
        const dot = (x, y, r) => {
            ctx.newSubPath();
            ctx.arc(x, y, r, 0, Math.PI * 2);
        };
        if (lens) ctx.setSourceRGB(1, 0.28, 0.24);
        else ctx.setSourceRGB(1, 1, 1);
        for (let i = 0; i < count; i++) {
            const a = Math.PI * 2 * i / count + Math.PI / 4;
            dot(origin + radius * Math.cos(a), origin + radius * Math.sin(a), lens ? 1.5 : 1.1);
        }
        if (lens) for (const pos of [20, 23, 26]) dot(pos, pos, 1.5);
        ctx.fill();
        ctx.$dispose();
    });
    return area;
}

function button(parent, name, css, fn, icon = null) {
    const b = new St.Button({
        accessible_name: name, style_class: css, y_align: center,
        ...(icon ? {child: new St.Icon({icon_name: icon, icon_size: 16})} : {label: name}),
    });
    b.connect('clicked', fn);
    if (parent instanceof St.Bin) parent.set_child(b);
    else parent.add_child(b);
    return b;
}

export class Launcher {
    constructor(extension) {
        this.owner = extension;
        this.logos = extension.logos;
        this.showDesktop = visible => extension.showDesktop(visible);
        this.overview = () => {
            this.close();
            extension.openOverview();
        };
        this.system = Shell.AppSystem.get_default();
        this.dockApps = extension.dockApps;
        this.isOpen = false;
        this.mode = 0;
    }

    toggle() {
        if (this.isOpen) this.close();
        else this.open();
    }

    open() {
        const m = Main.layoutManager.primaryMonitor;
        if (this.isOpen || !m || Main.sessionMode.isLocked) return;
        // A quick second tap reverses the current sheet and keeps the search,
        // focus and exact tile positions, including during a page transition.
        const resume = !!this.root && this.monitor === m;
        if (!resume) this.discard();
        this.monitor = m;
        this.scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this.cols = Math.max(2, Math.min(6, Math.floor((m.width / this.scale - 72) / tileWidth)));
        this.rows = Math.max(1, Math.min(3, Math.floor((m.height / this.scale - 250) / tileHeight)));
        this.capacity = this.cols * this.rows;
        this.scroll = 0;
        this.signals = [];
        const watch = (obj, signal, cb) => this.signals.push([obj, obj.connect(signal, cb)]);
        if (!resume) {
            this.root = new St.Widget({reactive: true, style_class: 'tube-launch-shade',
                width: global.stage.width, height: global.stage.height});
            // Shell can tear down the stage during the exit animation.
            this.root.connect('destroy', () => this.motion?.stop());
            Main.layoutManager.addTopChrome(this.root);
            // The sheet outlives the keyboard grab during its exit.
            St.Settings.get().connectObject('notify::enable-animations', settings => {
                if (settings.enable_animations) return;
                this.present(this.isOpen);
                if (!this.pageView) return;
                this.retiring?.destroy();
                this.retiring = null;
                this.pageView.remove_all_transitions();
                this.pageView.opacity = 255;
                this.pageView.translation_x = 0;
            }, this.root);
        }
        this.grab = Main.pushModal(this.root, {actionMode: Shell.ActionMode.POPUP});
        if (this.grab.is_revoked()) {
            Main.popModal(this.grab);
            this.discard();
            return;
        }
        this.isOpen = true;
        this.restoreKeys=allowLauncherKeys();
        this.showDesktop(false);
        try {
            if (!resume) {
                this.mode = this.selected = this.progress = 0;
                this.build(m);
            }
            this.entry.clutter_text.grab_key_focus();
            this.present(true);
            watch(Main.layoutManager, 'monitors-changed', () => this.close(true));
            watch(Main.sessionMode, 'updated', () => {
                if (Main.sessionMode.isLocked) this.close(true);
            });
            watch(this.system, 'installed-changed', () => this.refresh());
            watch(this.dockApps.settings, 'changed::dock-pins', () => this.refresh());
            const toolsChanged = () => {
                if (this.mode === toolsMode) this.search(0, this.items[this.selected]);
            };
            watch(this.owner.feedback.settings, 'changed::show-banners', toolsChanged);
            watch(this.owner.config, 'changed::lyrics-enabled', toolsChanged);
            // Reuse the island's tick. Changing the footer alone keeps the
            // current tile, keyboard focus and pointer target steady.
            const timerChanged = () => {
                const {drawer} = this.owner;
                if (!drawer.remaining && this.items.some(item => item.liveTimer))
                    this.search();
                else if (this.items[this.selected]?.liveTimer)
                    this.detail.text = this.timerDetail(this.items[this.selected]);
            };
            watch(this.owner.drawer.timerText, 'notify::text', timerChanged);
            // A quick reopen can reverse the exit animation after an action.
            // Rebuild the controls in case Start became Pause, or vice versa.
            if (resume && (this.answer?.live || this.items.some(item => item.timerVerb || item.liveTimer)))
                this.search();
            watch(global.display, 'window-created', () => this.deferRefresh());
            watch(global.window_manager, 'destroy', () => this.deferRefresh());
        } catch (e) {
            this.close(true);
            throw e;
        }
    }

    build(m) {
        this.card = new St.BoxLayout({orientation: vertical, reactive: true,
            style_class: 'tube-launch', style: 'width: ' + this.cols * tileWidth + 'px;'});
        this.root.add_child(this.card);
        const head = new St.BoxLayout({style_class: this.cols > 2 ? 'tl-head' : 'tl-head tl-compact'});
        this.card.add_child(head);
        head.add_child(dottedRing(true));
        this.entry = new St.Entry({style_class: 'tl-search', x_expand: true,
            y_align: center, can_focus: true, accessible_name: 'Search'});
        this.entry.set_hint_actor(new St.Label({text: 'SEARCH', style_class: 'tl-hint', y_align: center}));
        head.add_child(this.entry);
        if (this.cols > 2) {
            const overview = button(head, this.cols > 3 ? 'Overview   F3' : 'F3', 'tl-overview', this.overview);
            overview.accessible_name = 'Show workspaces and windows, F3';
            button(head, 'Esc', 'tl-escape', () => this.close());
        }
        const bar = new St.BoxLayout({style_class: this.cols > 4 ? 'tl-tabs' : 'tl-tabs tl-narrow'});
        this.card.add_child(bar);
        this.tabs = modes.map((name, i) =>
            button(bar, name, 'tl-tab', () => this.changeMode(i)));
        this.tabs[toolsMode].accessible_name = 'Tools, Control + K';
        bar.add_child(new St.Widget({x_expand: true}));
        if (this.cols >= 6) {
            this.foldersButton = button(bar, 'Folders   Ctrl+L', 'tl-overview', () => this.folders());
            this.foldersButton.accessible_name = 'Open folders, Control + L';
        }
        const paging = this.cols > 2 ? bar : head;
        this.back = button(paging, 'Previous page', 'tl-page', () => this.turn(-1), 'go-previous-symbolic');
        this.pageLabel = new St.BoxLayout({style_class: 'tl-count', y_align: center});
        bar.add_child(this.pageLabel);
        this.next = button(paging, 'Next page', 'tl-page', () => this.turn(1), 'go-next-symbolic');
        this.grid = new St.Widget({layout_manager: new Clutter.BinLayout(), clip_to_allocation: true,
            style_class: 'tl-grid', style: `width: ${this.cols * tileWidth}px; height: ${this.rows * tileHeight}px;`});
        this.card.add_child(this.grid);
        const foot = new St.BoxLayout({style_class: 'tl-foot'});
        this.card.add_child(foot);
        this.detail = new St.Label({style_class: 'tl-detail', y_align: center, x_expand: true,
            style: `max-width: ${this.cols * tileWidth - (this.cols > 3 ? 302 : this.cols > 2 ? 184 : 104)}px;`});
        foot.add_child(this.detail);
        // Reserve the optional action slots. Passing over an app without
        // multi-window support must not move the other click targets.
        const pinSlot = new St.Bin({style: 'width: 68px;', y_align: center, visible: this.cols > 2});
        const windowSlot = new St.Bin({style: 'width: 114px;', y_align: center, visible: this.cols > 3});
        foot.add_child(pinSlot);
        foot.add_child(windowSlot);
        this.pin = button(pinSlot, 'Pin', 'tl-command', () => this.togglePin());
        this.secondary = button(windowSlot, 'New window', 'tl-command', () => {
            if (this.items[this.selected]?.path) this.copyLocation();
            else this.launch(true);
        });
        this.run = button(foot, 'Open', 'tl-run', () => this.launch(false));

        this.entry.clutter_text.connect('text-changed', () => this.search());
        this.root.connect('captured-event', (_, e) => {
            // The grab ends before the closing animation. Clutter still
            // needs both crossing events to clear hover on the outgoing grid.
            if (e.type() === Clutter.EventType.ENTER || e.type() === Clutter.EventType.LEAVE)
                return Clutter.EVENT_PROPAGATE;
            if (!this.isOpen) return Clutter.EVENT_STOP;
            if (this.friend && e.type() === Clutter.EventType.MOTION) this.friend.look?.(...e.get_coords());
            if (e.type() === Clutter.EventType.KEY_PRESS) return this.key(e);
            if ([Clutter.EventType.BUTTON_PRESS, Clutter.EventType.TOUCH_BEGIN].includes(e.type())) {
                const [x, y] = e.get_coords();
                const [cx, cy] = this.card.get_transformed_position();
                const [w, h] = this.card.get_transformed_size();
                if (x < cx || x >= cx + w || y < cy || y >= cy + h) {
                    this.close();
                    return Clutter.EVENT_STOP;
                }
            }
            return Clutter.EVENT_PROPAGATE;
        });
        this.grid.connect('scroll-event', (_, event) => {
            // Mutter also emits a discrete copy of a smooth wheel step.
            if (event.get_flags() & Clutter.EventFlags.FLAG_POINTER_EMULATED)
                return Clutter.EVENT_STOP;
            const direction = event.get_scroll_direction();
            if (direction === Clutter.ScrollDirection.SMOOTH) {
                const [dx, dy] = event.get_scroll_delta();
                const delta = Math.abs(dx) > Math.abs(dy) ? dx : dy;
                if (this.scroll * delta < 0) this.scroll = 0;
                this.scroll += delta;
                if (Math.abs(this.scroll) < 1) return Clutter.EVENT_STOP;
                this.turn(Math.sign(this.scroll));
                this.scroll = 0;
            } else {
                this.scroll = 0;
                this.turn(direction === Clutter.ScrollDirection.UP ||
                    direction === Clutter.ScrollDirection.LEFT ? -1 : 1);
            }
            return Clutter.EVENT_STOP;
        });
        this.grid.reactive = true;
        this.bands = [head, bar, foot];
        this.refresh();
        const [, width] = this.card.get_preferred_width(-1);
        const [, height] = this.card.get_preferred_height(width);
        this.card.set_position(m.x + Math.floor((m.width - width) / 2),
            m.y + Math.floor((m.height - height) * 0.45));
    }

    // One reversible frame clock. A diagonal wave lights the matrix from the
    // search field, then travels back across it on exit. Only artwork moves,
    // so typing, clicking and hit testing work from the first frame.
    present(opening) {
        this.motion?.stop();
        const from = this.progress;
        const to = opening ? 1 : 0;
        const finish = () => {
            this.motion = null;
            if (opening) this.pose(1);
            else this.discard();
        };
        if (!St.Settings.get().enable_animations || from === to) {
            finish();
            return;
        }
        const duration = Math.max(1, Math.round((opening ? 395 : 295) * Math.sqrt(Math.abs(to - from))));
        const motion = this.motion = new Clutter.Timeline({actor: this.root, duration});
        motion.connect('new-frame', () => {
            const t = motion.get_progress();
            this.pose(from + (to - from) * t);
        });
        motion.connect('completed', finish);
        this.pose(from);
        motion.start();
    }

    pose(progress) {
        this.progress = progress;
        this.root.opacity = Math.round(255 * ramp(progress, 0, 0.59));
        this.card.translation_y = (1 - ramp(progress, 0, 0.82)) * 18 * this.scale;
        for (let i = 0; i < this.bands.length; i++) {
            const exposure = ramp(progress, 0.13 * i, 0.55 + 0.17 * i);
            this.bands[i].opacity = Math.round(exposure * 255);
            this.bands[i].translation_y = (1 - exposure) * this.scale * 7;
        }
        for (const {body, delay} of this.cells) {
            const exposure = ramp(progress, delay, delay + 0.51);
            body.opacity = Math.round(exposure * 255);
            body.translation_y = (1 - exposure) * this.scale * 16;
        }
    }

    deferRefresh() {
        if (this.pending || this.mode !== 2) return;
        this.pending = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this.pending = 0;
            if (this.isOpen && this.mode === 2) this.refresh();
            return GLib.SOURCE_REMOVE;
        });
    }

    refresh() {
        const selected = this.selected ?? 0;
        const current = this.items?.[selected];
        this.pins = this.dockApps.pins();
        this.apps = [];
        for (const info of this.system.get_installed()) {
            if (!launchable(info)) continue;
            const app = this.system.lookup_app(info.get_id());
            if (!app) continue;
            const title = appTitle(app);
            const key = [title, info.get_id(), ...(info.get_keywords?.() ?? [])].join(' ');
            this.apps.push({app, title, name: norm(title), key: norm(key)});
        }
        this.apps.sort((a, b) => a.title.localeCompare(b.title));
        this.changeMode(this.mode, current, false);
    }

    changeMode(mode, current = null, resetSpecial = true) {
        const direction = Math.sign(mode - this.mode);
        this.mode = mode;
        this.tabs.forEach((b, i) => b.set_style_class_name(i === mode ? 'tl-tab tl-current' : 'tl-tab'));
        this.entry.get_hint_actor().text = this.cols <= 3 ? 'SEARCH' :
            ['SEARCH APPS', 'SEARCH PINNED', 'FIND WINDOW', 'SEARCH TOOLS'][mode];
        if (resetSpecial && (this.answer || this.entry.get_text().trim().startsWith(':')))
            this.query('');
        else this.search(direction, current);
        if (this.grab) this.entry.clutter_text.grab_key_focus();
    }

    windows() {
        const tracker = Shell.WindowTracker.get_default();
        return global.display.get_tab_list(Meta.TabList.NORMAL_ALL, null).map(win => {
            const app = tracker.get_window_app(win);
            const title = win.get_title() || app?.get_name() || 'Window';
            return {app, win, title, name: norm(title), key: norm(title + ' ' + (app?.get_name() ?? ''))};
        });
    }

    folders() {
        if (this.mode !== 0) this.changeMode(0);
        this.query(folderMode(norm(this.entry.get_text().trim())) ? '' : 'folders ');
    }

    query(text) {
        this.entry.set_text(text);
        this.entry.clutter_text.set_cursor_position(-1);
        this.entry.clutter_text.grab_key_focus();
    }

    search(direction = 0, current = null) {
        const raw = this.entry.get_text().trim();
        let term = norm(raw);
        const visitors = term.startsWith(':');
        if (visitors) term = term.slice(1).trim();
        // App and pin notifications may arrive between pointer down and up.
        // Keep a matching scene alive so it keeps its grab and animation.
        if (visitors && this.friend && this.secret?.symbol === term) return;
        // In Windows and Pinned, prefer literal titles unless '=' was typed.
        this.answer = this.mode === 0 || this.mode === toolsMode || raw.startsWith('=')
            ? worldTime(raw) ?? calculate(raw) : null;
        // An app title can look like unit conversion text. Keep the literal
        // title searchable and reserve '=' for an explicit calculation.
        if (this.answer && !raw.startsWith('=') && this.mode === 0 &&
            this.apps.some(app => app.name === term)) this.answer = null;
        this.clearWorldClock();
        if (this.answer?.live) {
            // Refresh on minute boundaries only while the result is visible.
            const delay = 60000 - Date.now() % 60000;
            this.worldClock = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
                this.worldClock = 0;
                if (this.isOpen) this.search();
                return GLib.SOURCE_REMOVE;
            });
        }
        const words = term.split(/\s+/);
        const all = this.answer ? [] : visitors || this.mode === toolsMode ?
            getTools(this.owner, visitors) : this.mode === 2 ? this.windows() : this.mode === 1 ?
            this.pins.map(app => this.apps.find(item => item.app === app)).filter(Boolean) : this.apps;
        const timers = !visitors && (this.mode === toolsMode || this.mode === 0) &&
            focusTools(this.owner.drawer, term);
        this.items = all.map(item => ({...item, score: rank(item, term, words)}))
            .filter(item => item.score < 3).sort((a, b) => a.score - b.score);
        if (this.mode === 0 && !visitors && !this.answer)
            this.items = folderResults(this.items, this.apps, term);
        if (this.mode === 0 && term === 'screenshot' && !this.items.some(item => item.name === term))
            this.items.unshift(...getTools(this.owner).filter(item => item.symbol === 'screenshot'));
        if (this.foldersButton) {
            this.foldersButton.visible = this.mode === 0 && !visitors && !this.answer;
            const showApps = folderMode(term);
            this.foldersButton.label = showApps ? 'All apps   Ctrl+L' : 'Folders   Ctrl+L';
            this.foldersButton.accessible_name = showApps ? 'All apps, Control + L' : 'Folders, Control + L';
        }
        if (timers && (this.mode === toolsMode || !this.items.some(item => item.name === term)))
            this.items = [...timers, ...this.items.filter(item => item.symbol !== 'timer')];
        this.secret = visitors && this.items.find(item => item.symbol === term);
        if (this.secret) this.items = [];
        const same = current ? this.items.findIndex(item =>
            current.symbol ? item.symbol === current.symbol && item.minutes === current.minutes :
            current.win ? item.win === current.win : item.app === current.app) : -1;
        this.selected = same >= 0 ? same : current ? Math.max(0, Math.min(this.selected, this.items.length - 1)) : 0;
        this.paint(direction);
    }

    icon(item) {
        return new St.Bin({style_class:'tl-glyph',x_align:center,y_align:center,
            child:item.path ? new St.Icon({icon_name:item.symbol, icon_size:25}) :
                item.symbol ? toolIcon(item) : this.logos.actor(item.app,38,item.title)});
    }

    paint(direction = 0) {
        // At most two layers, including if the wheel moves faster than the
        // transition. Retiring tiles must never launch against the new list.
        const target = Math.floor(this.selected / this.capacity);
        // Reversing a wheel step can reuse the outgoing page, including its
        // live position. Search and app updates replace the list identity.
        const reuse = this.retiring?.tiles?.items === this.items &&
            this.retiring.tiles.page === target;
        const layer = reuse ? this.retiring : new St.BoxLayout({orientation: vertical,
            x_expand: true, y_expand: true});
        if (reuse) {
            layer.remove_all_transitions();
            this.grid.set_child_above_sibling(layer, this.pageView);
        } else {
            this.retiring?.destroy();
            this.grid.add_child(layer);
        }
        this.retiring = null;
        const previous = this.pageView;
        for (const {cell} of this.cells ?? []) cell.reactive = false;
        if (previous) previous.tiles.active = this.active;
        this.pageView = layer;
        layer.tiles ??= {items: this.items, page: target, cells: [], active: null};
        this.cells = layer.tiles.cells;
        for (const {cell} of this.cells) cell.reactive = true;
        const count = Math.ceil(this.items.length / this.capacity);
        this.page = target;
        const start = this.page * this.capacity;
        this.back.visible = this.next.visible = count > 1;
        this.pageLabel.visible = count > 1 && this.cols > 3;
        this.pageLabel.destroy_all_children();
        const span = this.cols < 4 ? 3 : this.cols === 4 ? 5 : 8;
        const first = Math.max(0, Math.min(count - span, this.page - Math.floor(span / 2)));
        for (let i = first; i < Math.min(count, first + span); i++) {
            const b = new St.Button({style_class: 'tl-page-dot',
                accessible_name: `Page ${i + 1} of ${count}`,
                child: new St.Widget({style_class: i === this.page ? 'tl-dot tl-active' : 'tl-dot'})});
            b.connect('clicked', () => this.focus(i * this.capacity));
            this.pageLabel.add_child(b);
        }
        this.active = layer.tiles.active;
        if (this.friend) this.friend.reactive = false;
        this.friend = null;
        if (this.secret) {
            const height = Math.min(230, this.rows * tileHeight - 8, this.cols * tileWidth / 1.6);
            this.friend = scene(this.secret.symbol, height, this.secret.detail);
            layer.add_child(this.friend);
        } else if (this.answer) {
            this.paintAnswer(layer);
        } else if (!this.items.length) {
            const message = this.entry.get_text().trim() ? 'No matches' :
                this.mode === 1 ? 'Select an app in Apps and choose Pin' : 'No open windows';
            layer.add_child(new St.Label({text: message, style_class: 'tl-empty',
                x_align: center, y_align: center, y_expand: true}));
        }
        let row;
        const centered = this.items.length <= this.cols && (this.items[0]?.visitor ||
            this.items[0]?.timerVerb || this.items[0]?.symbol === 'timer' && this.items.some(item => item.timerVerb));
        if (!reuse) this.items.slice(start, start + this.capacity).forEach((item, offset) => {
            if (offset % this.cols === 0) {
                row = new St.BoxLayout(centered ? {x_align: center, y_align: center, y_expand: true} : {});
                layer.add_child(row);
            }
            const body = new St.BoxLayout({orientation: vertical, style_class: 'tl-body'});
            const disc = new St.Widget({layout_manager: new Clutter.BinLayout(),
                style_class: 'tl-disc', x_align: center});
            disc.add_child(this.icon(item));
            body.add_child(disc);
            const short = item.win ? item.title :
                (compactTitles.get(item.title) ?? item.title.replace(/^LibreOffice /, ''));
            body.add_child(new St.Label({text: short, x_align: center, style_class: 'tl-label'}));
            const cell = new St.Button({accessible_name: item.detail ?? item.title, style_class: 'tl-cell',
                track_hover: true, child: body});
            row.add_child(cell);
            const delay = 0.1 + (offset % this.cols) * 0.038 + Math.floor(offset / this.cols) * 0.095;
            this.cells.push({cell, body, disc, delay});
            cell.connect('clicked', () => {
                if (this.pageView !== layer || !this.isOpen) return;
                this.selected = start + offset;
                this.launch(false);
            });
            cell.connect('motion-event', () => {
                if (this.pageView === layer && this.isOpen && this.selected !== start + offset)
                    this.focus(start + offset);
                return Clutter.EVENT_PROPAGATE;
            });
        });
        if (!reuse && this.mode === toolsMode && !this.entry.get_text().trim() &&
            this.cols === 6 && this.rows === 3) {
            // Keep tips inside the third row when tools fill two full rows.
            const inline = this.items.length > this.cols * 2;
            const hints = new St.BoxLayout({style_class: 'tl-tips', x_align: center, y_align: center,
                x_expand: inline, y_expand: !inline});
            const examples = [['timer 15m', 'Start focus'], ['time Tokyo', 'World time']];
            if (!inline) examples.push([':', 'Find visitors']);
            for (const [key, hint] of examples) {
                hints.add_child(new St.Label({text: key, style_class: 'tl-key'}));
                hints.add_child(new St.Label({text: hint, style_class: 'tl-tip'}));
            }
            (inline ? row : layer).add_child(hints);
        }
        this.update();
        if (this.progress < 1) this.pose(this.progress);
        if (!previous) return;
        if (!St.Settings.get().enable_animations) {
            previous.destroy();
            return;
        }
        this.retiring = previous;
        const distance = direction * 40 * this.scale;
        previous.remove_all_transitions();
        // Replace the retiring layer at its live opacity on quick reversals.
        // Matching curves keep both layers from fading to black together.
        const duration = direction ? 210 : 110;
        if (!reuse) {
            layer.opacity = 255 - previous.opacity;
            layer.translation_x = distance * previous.opacity / 255;
        }
        previous.ease({opacity: 0, translation_x: -distance, duration,
            mode: glide, onComplete: () => {
                if (this.retiring !== previous) return;
                this.retiring = null;
                previous.destroy();
            }});
        layer.ease({opacity: 255, translation_x: 0, duration, mode: glide});
    }

    clearWorldClock() {
        if (this.worldClock) GLib.Source.remove(this.worldClock);
        this.worldClock = 0;
    }

    paintAnswer(layer) {
        const {answer, guide, problem, kind} = this.answer;
        const panel = new St.BoxLayout({orientation: vertical, x_align: center, y_align: center,
            y_expand: true, style_class: this.rows > 1 ? 'tl-result' : 'tl-result tl-small'});
        layer.add_child(panel);
        const width = this.cols * tileWidth - 12;
        const label = (text, css, size = '') => {
            const node = new St.Label({text, x_align: center, style_class: css,
                style: 'max-width: ' + width + 'px;' + size});
            panel.add_child(node);
        };
        if (this.rows > 1)
            label(kind?.toUpperCase() ?? 'CALCULATOR', 'tl-kind');
        if (answer) {
            const px = Math.max(14, Math.min(this.rows > 1 ? 54 : 30,
                Math.floor(width / (answer.length * .65))));
            label(answer, 'tl-value', 'font-size: ' + px + 'px;');
            const help = this.cols > 2 ? 'Press Enter to copy the result' : 'Enter to copy';
            label(this.answer.date ?? help, 'tl-help');
        } else if (guide) {
            label('64 × 1.25', 'tl-guide');
            label('2 GiB to MB', 'tl-guide');
            if (this.rows > 1) label('Type an expression or convert units', 'tl-help');
        } else label(problem, 'tl-help');
        if (St.Settings.get().enable_animations) {
            panel.translation_y = 7 * this.scale;
            panel.ease({translation_y: 0, duration: 165, mode: glide});
        }
    }

    highlight(tile, on) {
        if (on) {
            tile.cell.add_style_class_name('tl-selected');
            if (!tile.orbit) {
                tile.orbit = dottedRing();
                tile.orbit.opacity = 0;
                tile.orbit.set_pivot_point(.5, .5);
                tile.orbit.scale_x = tile.orbit.scale_y = .8;
                tile.orbit.rotation_angle_z = -24;
                tile.disc.add_child(tile.orbit);
            }
        } else {
            tile.cell.remove_style_class_name('tl-selected');
        }
        const duration = St.Settings.get().enable_animations ? (on ? 215 : 140) : 0;
        // Shrink only the dotted halo. A fast reversal picks up its current
        // transform without shifting the input target or blurring the icon.
        tile.orbit.ease({opacity: on ? 255 : 0, rotation_angle_z: on ? 0 : -24,
            scale_x: on ? 1 : .8, scale_y: on ? 1 : .8, duration, mode: glide});
        tile.disc.ease({translation_y: on ? -3 * this.scale : 0, duration, mode: glide});
    }

    timerDetail(item) {
        return this.owner.drawer.timerText.text + ' left · ' + item.detail;
    }

    update() {
        const active = this.cells[this.selected % this.capacity];
        if (active && active !== this.active) {
            if (this.active) this.highlight(this.active, false);
            this.highlight(active, true);
            this.active = active;
        }
        const item = this.items[this.selected];
        const app = item?.app;
        const pinned = this.pins.includes(app);
        const action = this.secret?.action ?? (this.answer?.answer ? 'Copy' :
            item?.visitor ? 'Visit' : item?.action ?? (item?.win ? 'Switch' : 'Open'));
        this.run.accessible_name = action;
        this.pin.visible = !!app && !app.is_window_backed() && this.cols > 2;
        this.pin.label = pinned ? 'Unpin' : 'Pin';
        this.pin.accessible_name = this.pin.label;
        this.run.label = action;
        this.run.visible = !!item || !!this.friend || !!this.answer?.answer;
        this.secondary.visible = (!!item?.path || !!app?.can_open_new_window()) && this.cols > 3;
        this.secondary.label = item?.path ? 'Copy path' : 'New window';
        this.secondary.accessible_name = item?.path ? 'Copy path, Control + C' : 'New window';
        const name = this.secret?.detail ?? (this.answer?.world ? 'World time' : this.answer ? 'Calculator' : item?.detail ?? item?.title ?? '');
        const detail = item?.liveTimer ? this.timerDetail(item) : name;
        if (detail !== this.detail.text) {
            this.detail.text = detail;
            if (this.progress === 1 && name && St.Settings.get().enable_animations) {
                this.detail.opacity = 100;
                this.detail.translation_y = 4 * this.scale;
                this.detail.ease({opacity: 255, translation_y: 0, duration: 165, mode: glide});
            }
        }
        const result = this.answer?.answer ?? this.answer?.problem ?? name;
        this.entry.accessible_name = result ? 'Search, ' + result : 'Search';
    }

    focus(index, direction = 0) {
        if (!this.items.length) return;
        this.selected = Math.max(0, Math.min(index, this.items.length - 1));
        const page = Math.floor(this.selected / this.capacity);
        if (page !== this.page) this.paint(direction || Math.sign(page - this.page));
        else this.update();
    }

    turn(delta) {
        const pages = Math.ceil(this.items.length / this.capacity);
        if (pages > 1) this.focus(((this.page + delta + pages) % pages) * this.capacity, Math.sign(delta));
    }

    togglePin() {
        const app = this.items[this.selected]?.app;
        if (!app || app.is_window_backed()) return;
        this.dockApps.setPinned(app, !this.pins.includes(app));
    }

    copyLocation() {
        const path = this.items[this.selected]?.path;
        if (!path) return;
        St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, path);
        this.secondary.label = this.secondary.accessible_name = 'Copied';
    }

    launch(fresh) {
        if (this.friend) {
            this.friend.pet();
            return;
        }
        if (this.answer?.answer) {
            St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, this.answer.copy ?? this.answer.answer);
            this.run.label = this.run.accessible_name = 'Copied';
            if (St.Settings.get().enable_animations) {
                this.run.set_pivot_point(.5, .5);
                this.run.scale_x = this.run.scale_y = .88;
                this.run.ease({scale_x: 1, scale_y: 1, mode: glide, duration: 220});
            }
            return;
        }
        const item = this.items[this.selected];
        if (!item) return;
        if (item.path) {
            this.close();
            const context = global.create_app_launch_context(global.get_current_time(), -1);
            const folder = Gio.File.new_for_path(item.path);
            folder.query_info_async('standard::type', Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT,
                null, (file, result) => {
                    try {
                        if (file.query_info_finish(result).get_file_type() !== Gio.FileType.DIRECTORY)
                            throw new Error('This location is no longer a folder.');
                        item.handler.launch([file], context);
                    } catch (error) {
                        Main.notifyError('Could not open ' + item.title, error.message);
                    }
                });
            return;
        }
        if (item.visitor) return this.query(':' + item.symbol);
        if (item.presets) return this.query('timer');
        if (item.timerVerb) {
            if (runFocus(this.owner.drawer, item)) this.close();
            else this.search();
            return;
        }
        if (item.symbol === 'visitors') return this.query(':');
        if (item.symbol === 'calculator') return this.query('= ');
        if (item.symbol === 'world') {
            this.query('time 9am London to New York');
            this.entry.clutter_text.set_selection(5, -1);
            return;
        }
        if (item.symbol === 'units') {
            this.query('= 1 GiB to MB');
            this.entry.clutter_text.set_selection(2, -1);
            return;
        }
        if (item.symbol) {
            // Release our modal grab before GNOME opens another one.
            if (item.symbol !== 'quiet') this.close(item.symbol === 'screenshot');
            runTool(this.owner, item.symbol);
            return;
        }
        this.close();
        if (fresh && item.app?.can_open_new_window()) item.app.open_new_window(-1);
        else if (item.win) Main.activateWindow(item.win);
        else item.app.activate();
    }

    key(event) {
        const k = event.get_key_symbol();
        const ctrl = event.get_state() & Clutter.ModifierType.CONTROL_MASK;
        if (k === Clutter.KEY_Escape) this.close();
        else if (k === Clutter.KEY_F3) this.overview();
        else if (ctrl && k === Clutter.KEY_l) this.folders();
        else if (ctrl && k === Clutter.KEY_k) {
            this.query('');
            this.changeMode(this.mode === toolsMode ? 0 : toolsMode);
        } else if (ctrl && k === Clutter.KEY_c && !this.entry.clutter_text.get_selection()) {
            if (this.answer?.answer) this.launch(false);
            else if (this.items[this.selected]?.path) this.copyLocation();
            else return Clutter.EVENT_PROPAGATE;
        }
        else if (k === Clutter.KEY_Return || k === Clutter.KEY_KP_Enter) this.launch(ctrl);
        else if (k === Clutter.KEY_Tab || k === Clutter.KEY_ISO_Left_Tab)
            this.changeMode((this.mode + (event.get_state() & Clutter.ModifierType.SHIFT_MASK
                ? modes.length - 1 : 1)) % modes.length);
        else if (k === Clutter.KEY_Up) this.focus(this.selected - this.cols);
        else if (k === Clutter.KEY_Down) this.focus(this.selected + this.cols);
        else if (k === Clutter.KEY_Left && (!this.entry.get_text() || ctrl)) this.focus(this.selected - 1);
        else if (k === Clutter.KEY_Right && (!this.entry.get_text() || ctrl)) this.focus(this.selected + 1);
        else if (k === Clutter.KEY_Page_Up) this.turn(-1);
        else if (k === Clutter.KEY_Page_Down) this.turn(1);
        else if (ctrl && k === Clutter.KEY_p) this.togglePin();
        else return Clutter.EVENT_PROPAGATE;
        return Clutter.EVENT_STOP;
    }

    close(immediate = false) {
        if (!this.isOpen) {
            if (immediate) this.discard();
            return;
        }
        this.isOpen = false;
        this.clearWorldClock();
        this.restoreKeys?.();
        this.restoreKeys=null;
        this.showDesktop(true);
        for (const [obj, id] of this.signals) obj.disconnect(id);
        if (this.pending) GLib.Source.remove(this.pending);
        this.pending = 0;
        Main.popModal(this.grab);
        this.grab = null;
        if (immediate) this.discard();
        else this.present(false);
    }

    discard() {
        if (!this.root) return;
        this.motion?.stop();
        this.motion = null;
        this.root.remove_all_transitions();
        this.root.destroy();
        this.answer = this.friend = this.secret = null;
        this.active = this.retiring = this.pageView = this.bands = this.monitor = null;
        this.root = this.card = this.entry = this.grid = this.cells = this.items = this.apps = null;
        this.foldersButton = this.tabs = this.back = this.next = this.pageLabel = this.run = this.secondary = null;
        this.signals = this.detail = this.pin = this.pins = null;
    }

    destroy() {
        this.close(true);
        this.discard();
    }
}
