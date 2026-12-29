import {allowLauncherKeys} from './capture.js';
import {visitor} from './cat.js';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const center = Clutter.ActorAlign.CENTER;
const vertical = Clutter.Orientation.VERTICAL;
const norm = s => (s ?? '').normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
const modes = ['APPS', 'PINNED', 'WINDOWS'];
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

function rank(item, term, words) {
    if (!term || item.name.startsWith(term)) return 0;
    if (item.name.includes(term)) return 1;
    if (words.every(word => item.key.includes(word))) return 2;
    return 3;
}

export class Launcher {
    constructor(extension) {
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
            watch(global.display, 'window-created', () => this.deferRefresh());
            watch(global.window_manager, 'destroy', () => this.deferRefresh());
        } catch (e) {
            this.close(true);
            throw e;
        }
    }

    build(m) {
        this.card = new St.BoxLayout({orientation: vertical, reactive: true,
            style_class: 'tube-launch'});
        this.root.add_child(this.card);
        const head = new St.BoxLayout({style_class: 'tl-head'});
        this.card.add_child(head);
        head.add_child(dottedRing(true));
        this.entry = new St.Entry({style_class: 'tl-search', x_expand: true,
            y_align: center, can_focus: true, accessible_name: 'Search'});
        this.entry.set_hint_actor(new St.Label({text: 'SEARCH', style_class: 'tl-hint', y_align: center}));
        head.add_child(this.entry);
        const overview = button(head, this.cols > 3 ? 'Overview   F3' : 'F3', 'tl-overview', this.overview);
        overview.accessible_name = 'Show workspaces and windows, F3';
        if (this.cols > 2) button(head, 'Esc', 'tl-escape', () => this.close());
        const bar = new St.BoxLayout({style_class: this.cols > 3 ? 'tl-tabs' : 'tl-tabs tl-narrow'});
        this.card.add_child(bar);
        this.tabs = modes.map((name, i) =>
            button(bar, name, 'tl-tab', () => this.changeMode(i)));
        bar.add_child(new St.Widget({x_expand: true}));
        this.back = button(bar, 'Previous page', 'tl-page', () => this.turn(-1), 'go-previous-symbolic');
        this.pageLabel = new St.BoxLayout({style_class: 'tl-count', y_align: center});
        bar.add_child(this.pageLabel);
        this.next = button(bar, 'Next page', 'tl-page', () => this.turn(1), 'go-next-symbolic');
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
        this.newWindow = button(windowSlot, 'New window', 'tl-command', () => this.launch(true));
        this.run = button(foot, 'Open', 'tl-run', () => this.launch(false));

        this.entry.clutter_text.connect('text-changed', () => this.search());
        this.root.connect('captured-event', (_, e) => {
            // The grab ends before the closing animation. Clutter still
            // needs both crossing events to clear hover on the outgoing grid.
            if (e.type() === Clutter.EventType.ENTER || e.type() === Clutter.EventType.LEAVE)
                return Clutter.EVENT_PROPAGATE;
            if (!this.isOpen) return Clutter.EVENT_STOP;
            if (this.cat && e.type() === Clutter.EventType.MOTION) this.cat.look(...e.get_coords());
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
            if (!info.should_show()) continue;
            const app = this.system.lookup_app(info.get_id());
            if (!app) continue;
            const title = app.get_name();
            const key = [title, info.get_id(), ...(info.get_keywords?.() ?? [])].join(' ');
            this.apps.push({app, title, name: norm(title), key: norm(key)});
        }
        this.apps.sort((a, b) => a.title.localeCompare(b.title));
        this.changeMode(this.mode, current);
    }

    changeMode(mode, current = null) {
        const direction = Math.sign(mode - this.mode);
        this.mode = mode;
        this.tabs.forEach((b, i) => b.set_style_class_name(i === mode ? 'tl-tab tl-current' : 'tl-tab'));
        this.entry.get_hint_actor().text = this.cols <= 3 ? 'SEARCH' :
            ['SEARCH APPS', 'SEARCH PINNED', 'FIND WINDOW'][mode];
        this.search(direction, current);
        this.entry.clutter_text.grab_key_focus();
    }

    windows() {
        const tracker = Shell.WindowTracker.get_default();
        return global.display.get_tab_list(Meta.TabList.NORMAL_ALL, null).map(win => {
            const app = tracker.get_window_app(win);
            const title = win.get_title() || app?.get_name() || 'Window';
            return {app, win, title, name: norm(title), key: norm(title + ' ' + (app?.get_name() ?? ''))};
        });
    }

    search(direction = 0, current = null) {
        const term = norm(this.entry.get_text()).trim();
        const words = term.split(/\s+/);
        const all = this.mode === 2 ? this.windows() : this.mode === 1 ?
            this.pins.map(app => this.apps.find(item => item.app === app)).filter(Boolean) : this.apps;
        this.items = all.map(item => ({...item, score: rank(item, term, words)}))
            .filter(item => item.score < 3).sort((a, b) => a.score - b.score);
        const same = current ? this.items.findIndex(item =>
            current.win ? item.win === current.win : item.app === current.app) : -1;
        this.selected = same >= 0 ? same : current ? Math.max(0, Math.min(this.selected, this.items.length - 1)) : 0;
        this.paint(direction);
    }

    icon(item) {
        return new St.Bin({style_class:'tl-glyph',x_align:center,y_align:center,
            child:this.logos.actor(item.app,38,item.title)});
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
        if (this.cat) this.cat.reactive=false;
        this.cat=null;
        if (!this.items.length && this.entry.get_text().trim().toLowerCase()===':cat') {
            this.cat=visitor(Math.min(230,this.rows*tileHeight-8));
            layer.add_child(this.cat);
        } else if (!this.items.length) {
            const message = this.entry.get_text().trim() ? 'No matches' :
                this.mode === 1 ? 'Select an app in Apps and choose Pin' : 'No open windows';
            layer.add_child(new St.Label({text: message, style_class: 'tl-empty',
                x_align: center, y_align: center, y_expand: true}));
        }
        let row;
        if (!reuse) this.items.slice(start, start + this.capacity).forEach((item, offset) => {
            if (offset % this.cols === 0) {
                row = new St.BoxLayout();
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
            const cell = new St.Button({accessible_name: item.title, style_class: 'tl-cell',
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

    highlight(tile, on) {
        if (on) {
            tile.cell.add_style_class_name('tl-selected');
            if (!tile.orbit) {
                tile.orbit = dottedRing();
                tile.orbit.opacity = 0;
                tile.disc.add_child(tile.orbit);
            }
        } else {
            tile.cell.remove_style_class_name('tl-selected');
        }
        const duration = on ? 175 : 140;
        tile.orbit.ease({opacity: on ? 255 : 0, duration, mode: glide});
        tile.disc.ease({translation_y: on ? -3 * this.scale : 0, duration, mode: glide});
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
        const action = this.cat ? 'Pet' : item?.win ? 'Switch' : 'Open';
        this.run.accessible_name = action;
        this.pin.visible = !!app && !app.is_window_backed() && this.cols > 2;
        this.pin.label = pinned ? 'Unpin' : 'Pin';
        this.pin.accessible_name = this.pin.label;
        this.run.label = action;
        this.run.visible = !!item || !!this.cat;
        this.newWindow.visible = !!app?.can_open_new_window() && this.cols > 3;
        const name = item?.title ?? '';
        if (name !== this.detail.text) {
            this.detail.text = name;
            if (this.progress === 1 && name && St.Settings.get().enable_animations) {
                this.detail.opacity = 100;
                this.detail.translation_y = 4 * this.scale;
                this.detail.ease({opacity: 255, translation_y: 0, duration: 165, mode: glide});
            }
        }
        this.entry.accessible_name = this.cat ? 'Press Enter to pet the cat' : item ? 'Search, ' + item.title : 'Search';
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

    launch(fresh) {
        if (this.cat) {
            this.cat.pet();
            return;
        }
        const item = this.items[this.selected];
        if (!item) return;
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
        else if (k === Clutter.KEY_Return || k === Clutter.KEY_KP_Enter) this.launch(ctrl);
        else if (k === Clutter.KEY_Tab || k === Clutter.KEY_ISO_Left_Tab)
            this.changeMode((this.mode + (event.get_state() & Clutter.ModifierType.SHIFT_MASK ? 2 : 1)) % 3);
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
        this.cat=null;
        this.active = this.retiring = this.pageView = this.bands = this.monitor = null;
        this.root = this.card = this.entry = this.grid = this.cells = this.items = this.apps = null;
        this.tabs = this.back = this.next = this.pageLabel = this.run = this.newWindow = null;
        this.signals = this.detail = this.pin = this.pins = null;
    }

    destroy() {
        this.close(true);
        this.discard();
    }
}
